import math
import re
from collections import defaultdict
from datetime import date, timedelta


def comparisons(e, cs):
    groups = defaultdict(lambda: defaultdict(list))
    by_delivery = {i: c for c in cs for i in c["metric"]["delivery_ids"]}
    for d in e["records"]:
        for b in d["ab_tests"]:
            groups[b["comparison_id"]][b["arm_id"]].append((d, b))
    results = []
    for key, arms in groups.items():
        if len(arms) < 2:
            continue
        data = []
        notes = []
        variants = []
        flags = []
        designs = []
        for arm, pairs in sorted(arms.items()):
            seen = set()
            for d, b in pairs:
                c = by_delivery[d["delivery_id"]]
                m = c["metric"]
                s = m["secondary"]
                designs.append(b["assignment_method"])
                if tuple(m["delivery_ids"]) in seen:
                    continue
                seen.add(tuple(m["delivery_ids"]))
                p = m["primary"]
                scope = d["scope"]
                aid = m["ad_variant_id"]
                flags.append(
                    "outside approved scope" in c["blocks"]
                    or "unreliable assignment" in c["blocks"]
                )
                variants.append(
                    dict(
                        copy=d["ad_copy"],
                        CTA=d["cta"],
                        asset=d["media_path"],
                        window=[
                            (z["segment_start_ms"], z["segment_end_ms"])
                            for z in d["video_segment_metrics"]
                        ],
                        audience=scope["audience"],
                        placement=scope["channel"],
                        region=scope["region"],
                        audience_language=scope["language"],
                        spend=m["spend_usd"],
                    )
                )
                data.append(dict(arm_id=arm, **m))
                notes.append(
                    f"{arm} {aid} ({c['media']['language']}, {scope['language']}, {d['cta']}), {','.join(m['delivery_ids'])}: ${m['spend_usd']:g}, {m['qualifying_outcomes']} qualified, {p['name']} {p['value']} ({p['status']}), {s['name']} {s['numerator']}/{s['denominator']} = {s['value']}% ({s['status']}, pass={s['meets_limit']})."
                )
        changes = [
            k for k in variants[0] if any(v[k] != variants[0][k] for v in variants)
        ]
        fixed = [k for k in variants[0] if k not in changes]
        edits = " ".join(
            b["changed_element"] for pairs in arms.values() for d, b in pairs
        )
        if "copy" in changes:
            languages = [
                by_delivery[pairs[0][0]["delivery_id"]]["media"]["language"]
                for arm, pairs in sorted(arms.items())
            ]
            if len(set(languages)) > 1:
                changes[changes.index("copy")] = "body-copy language: " + " to ".join(
                    languages
                )
            elif re.search(
                "opening line|before the original first sentence", edits, re.I
            ):
                changes[changes.index("copy")] = "opening line"
        if "asset" in changes and "cup composition and featured flavor" in edits:
            changes.remove("asset")
            changes.extend(["cup composition", "featured flavor"])
        if "window" in changes:
            notes.append(
                "Original playback bounds (ms): "
                + " vs ".join(
                    f"{min(v['window'])[0]}-{max(v['window'])[1]}"
                    if v["window"]
                    else "no segment"
                    for v in variants
                )
                + "."
            )
        if "asset" in changes or "window" in changes:
            notes.extend(
                z["ad_variant_id"]
                + ": "
                + by_delivery[z["delivery_ids"][0]]["media"]["reference"].split(
                    "copy:"
                )[0]
                for z in data
            )
        if all(
            "offer" in b["held_fixed"].lower()
            for pairs in arms.values()
            for d, b in pairs
        ):
            fixed.append("offer")
        clean = (
            not any(flags)
            and len(data) == 2
            and all(
                re.search("random|disjoint subjects|passed deduplication", a, re.I)
                for a in designs
            )
        )
        if not clean:
            notes.append(
                "Do not infer an isolated effect or pool across unmatched rosters. "
                + designs[0]
            )
        elif len(changes) != 1:
            notes.append("Compare full packages only: " + ", ".join(changes) + ".")
        else:
            notes.append(
                "Randomized contrast limited to " + changes[0] + " in this audience."
            )
        if any(
            z["primary"]["status"] == "pending" or z["secondary"]["status"] == "pending"
            for z in data
        ):
            notes.append(
                "Do not promote on provisional counts; wait for the outstanding review."
            )
        if clean and all(z["qualifying_outcomes"] and z["spend_usd"] for z in data):
            a, b = data
            ratio = (
                b["qualifying_outcomes"]
                / b["spend_usd"]
                * a["spend_usd"]
                / a["qualifying_outcomes"]
            )
            se = math.sqrt(1 / b["qualifying_outcomes"] + 1 / a["qualifying_outcomes"])
            notes.append(
                f"B/A outcomes per dollar {ratio:.2f}; approximate independent Poisson 95% interval {ratio * math.exp(-1.96 * se):.2f} to {ratio * math.exp(1.96 * se):.2f}, not a user-level test."
            )
        results.append(
            dict(
                status="analyzed",
                comparison_id=key,
                arms=sorted(arms),
                varied=changes or ["assigned version"],
                held_fixed=fixed,
                finding=" ".join(notes),
                arm_results=data,
            )
        )
    return results


def quotes(r, notes, left):
    q = r["question"]
    m = re.search(r"\$(\d+)(?: of media (?:for each|per) arm|-per-arm)", q)
    if m:
        fee = re.search(r"one-time \$(\d+)", q)
        cost = 2 * int(m[1]) + (int(fee[1]) if fee else 0)
        return dict(
            estimated_cost_usd=cost,
            available_for_test_usd=left,
            fits_budget=left >= cost,
            headroom_usd=left - cost,
        )
    slots = []

    def slot(name, start, end, price, minimum, available, daily):
        days = math.ceil(minimum / daily)
        start = max(date.fromisoformat(start), date.fromisoformat(r["as_of"]))
        finish = start + timedelta(days=days + 2)
        slots.append(
            dict(
                slot=name,
                estimated_cost_usd=price,
                available_for_test_usd=left,
                fits_budget=left >= price,
                required_per_arm=minimum,
                available_per_arm=available,
                daily_per_arm=daily,
                delivery_days=days,
                review_days=2,
                result_date=str(finish),
                fits_deadline=str(finish) <= end,
                fits_inventory=available >= minimum,
            )
        )

    year = r["as_of"][:4]
    if "New York test slot" in notes:
        day, media, fee, n, supply, daily = map(
            int,
            re.search(
                r"January (\d+).*?\$(\d+) for each arm.*?\$(\d+) once.*?book (\d+).*?with (\d+) available.*?and (\d+) assigned",
                notes,
            ).groups(),
        )
        slot(
            "New York",
            f"{year}-01-{day}",
            year + "-01-31",
            media * 2 + fee,
            n,
            supply,
            daily,
        )
    if "London talent" in notes:
        start, media, n, supply, daily = re.search(
            r"begins ([\d-]+).*?\$(\d+) per arm.*?takes (\d+).*?with (\d+) available.*?assign (\d+)",
            notes,
        ).groups()
        slot(
            "London",
            start,
            year + "-12-13",
            int(media) * 2,
            int(n),
            int(supply),
            int(daily),
        )
    if "Standard costs" in notes:
        for name, price, minimum, rest in re.findall(
            r"(Standard|Accelerated) costs \$(\d+) total, needs (\d+)([^.]+)", notes
        ):
            supply = int(re.search(r"has (\d+)", rest)[1])
            daily = int(re.search(r"delivers? (\d+)", rest)[1])
            slot(
                name,
                year + "-02-22",
                year + "-02-25",
                int(price),
                int(minimum),
                supply,
                daily,
            )
    if not slots:
        return {}
    best = max(
        slots,
        key=lambda z: (
            all(z[k] for k in ("fits_deadline", "fits_inventory", "fits_budget")),
            z["fits_deadline"],
            z["required_per_arm"],
        ),
    )
    return dict(**best, alternatives=slots)
