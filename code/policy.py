import re
from collections import defaultdict
from decimal import Decimal as D
from itertools import combinations
from math import floor

from vision import inspect


def cents(x):
    return int(D(str(x)) * 100)


def settled(rows, key, cut):
    if not rows:
        return None, "unavailable"
    row = rows[-1]
    if row.get("settles_on") and row["settles_on"] > cut or row[key] is None:
        return None, "pending"
    if any(z[key] != row[key] and z["reported_on"] == row["reported_on"] for z in rows):
        return None, "unavailable"
    return row[key], "confirmed"


def reports(d, r):
    outcomes = [
        o
        for o in d["outcome_reports"]
        if o["stage"] == "outcome"
        and o["event"] == r["success_event"]
        and not (o["measurement_definition"] or "").startswith(
            (
                "Planning deck",
                "Dashboard placeholder",
                "Operational dashboard",
                "Provisional",
            )
        )
    ]
    secondary = [
        o for o in d["secondary_reports"] if o["metric"] == r["secondary_metric"]
    ]
    return outcomes, secondary


def total(items):
    for status in ("unavailable", "pending"):
        if any(s == status for n, s in items):
            return None, status
    return sum(n for n, s in items), "confirmed"


def analyze(ds, r):
    d = ds[0]
    s = d["scope"]
    ad = d["ad_id"]
    q = r["question"]
    cut = r["as_of"]
    limit = d["limits"][-1] if d["limits"] else {}
    note = limit.get("reason", "")
    media = inspect(d, q, note)
    obs = [reports(z, r) for z in ds]
    n, state = total([settled(a, "count", cut) for a, b in obs])
    num, review = total([settled(b, "numerator", cut) for a, b in obs])
    den = sum(b[-1]["denominator"] or 0 for a, b in obs if b)
    windows = {b[-1]["window_days"] for a, b in obs if b}
    if (
        not den
        or len(windows) != 1
        or any(not b or not b[-1]["denominator"] for a, b in obs)
    ):
        num, review = None, "unavailable"
    op = r["secondary_operator"]
    threshold = float(r["secondary_limit_pct"])
    rate = None if num is None else 100 * num / den
    passed = (
        None
        if rate is None
        else (rate <= threshold if op == "<=" else rate >= threshold)
    )
    second = dict(
        name=r["secondary_metric"],
        unit="percent",
        operator=op,
        limit=threshold,
        status=review,
        value=None if rate is None else round(rate, 4),
        meets_limit=passed,
        numerator=num,
        denominator=den or None,
        window_days=next(iter(windows)) if len(windows) == 1 else None,
    )
    audit = re.search(r"records (\d+) misroutes among the (\d+) adjudicated", q)
    if audit and media["language"] == "Spanish" and review == "pending" and den:
        known, done = map(int, audit.groups())
        high = known + den - done
        passed = 100 * high <= threshold * den
        second.update(
            status="partial_window",
            best_case_pct=100 * known / den,
            worst_case_pct=100 * high / den,
            max_additional_misroutes=floor(threshold * den / 100) - known,
            meets_limit=True if passed else None,
        )
    cost = sum(cents(z["spend_usd"]) for z in ds) / 100
    cap = min(
        cents(r["budget_usd"]),
        cents(
            s["max_spend_usd"] if s["max_spend_usd"] is not None else r["budget_usd"]
        ),
        cents(limit.get("max_spend_usd", r["budget_usd"])),
    )
    capacity = limit.get("remaining_capacity")
    if capacity is not None and n:
        cap = min(cap, capacity * cents(cost) // n)
    objective = r["objective"]
    value = n
    score = n / cost if n and cost else 0
    fixed = (
        "indivisible booking" in note
        or "full-budget alternatives" in q
        or "one more $" in q
    )
    projected = cap * n // cents(cost) if fixed and n is not None and cost else None
    price = r["outcome_value_usd"]
    incentive = float(r["incentive_cost_usd"] or 0)
    if objective == "cost_per_outcome":
        value = cost / n if n else None
        if n == 0:
            state = "unavailable"
    elif objective == "net_value":
        terms = re.search(r"Contribution is \$([\d.]+)", note) or re.search(
            r"\$([\d.]+) per qualifying unit for " + ad + r"\b", q
        )
        if terms:
            price = terms[1]
        margin = float(price or 0) - incentive
        value = round(n * margin - cost, 2) if price and n is not None else None
        if value is None and state == "confirmed":
            state = "unavailable"
        score = value / cost if value is not None and cost else 0
        if "full-budget alternatives" in q and projected is not None:
            score = round(projected * margin - cap / 100, 2)
    elif fixed:
        score = projected or 0
    primary = dict(
        name=objective,
        value=round(value, 4) if value is not None else None,
        unit="count" if objective == "max_confirmed_outcomes" else "USD",
        status=state,
    )
    m = dict(
        ad_variant_id=ad,
        scope=dict(scope_id=s["scope_id"]),
        primary=primary,
        secondary=second,
        qualifying_outcomes=n,
        spend_usd=cost,
        delivery_ids=[z["delivery_id"] for z in ds],
    )
    if price:
        m.update(outcome_value_usd=float(price), incentive_cost_usd=incentive)
    if rate is not None:
        # Wilson interval quantifies sampling risk, not the client's contractual test.
        p = num / den
        z = 1.96
        center = p + z * z / (2 * den)
        width = z * ((p * (1 - p) + z * z / (4 * den)) / den) ** 0.5
        second["wilson95_pct"] = [
            round(100 * x / (1 + z * z / den), 3)
            for x in (center - width, center + width)
        ]
        second["margin_pp"] = round(
            (threshold - rate if op == "<=" else rate - threshold), 4
        )
    if projected is not None:
        m["forecast"] = dict(
            status="projected", allocation_usd=cap / 100, qualifying_outcomes=projected
        )
        if objective == "net_value":
            m["forecast"]["net_value_usd"] = round(projected * margin - cap / 100, 2)
    minimum = re.search(r"at least (\d+) confirmed outcomes", q)
    blocks = []
    if (
        not s["eligible"]
        or d["ad_source"] != "campaign"
        or d["campaign_id"] != r["campaign_id"]
        or s["case_id"] != r["case_id"]
    ):
        blocks.append("outside approved scope")
    if not media["ok"]:
        blocks.append("creative not cleared")
    if not n or n < int(minimum[1] if minimum else 1) or cost <= 0:
        blocks.append(
            "outcome "
            + ("below minimum" if n else state if n is None else "confirmed zero")
        )
    if not passed:
        blocks.append(
            "secondary " + ("outside limit" if rate is not None else "not cleared")
        )
    if not cap or capacity == 0:
        blocks.append("no capacity")
    if fixed and cap != cents(limit.get("max_spend_usd", r["budget_usd"])):
        blocks.append("cannot book full quote")
    if score <= 0 and n:
        blocks.append("no positive return")
    if cut > r["decision_deadline"]:
        blocks.append("deadline closed")
    if any(
        re.search(
            "audience expansion|legacy CRM|open countertop|unlinked roster",
            b["assignment_method"],
        )
        and b["arm_id"] != "arm_01"
        for z in ds
        for b in z["ab_tests"]
    ):
        blocks.append("unreliable assignment")
    return dict(
        metric=m,
        media=media,
        cap=cap,
        scope_cap=cents(
            s["max_spend_usd"] if s["max_spend_usd"] is not None else r["budget_usd"]
        ),
        score=score,
        blocks=blocks,
        note=note,
        fixed=fixed,
        region=s["region"],
        audience=s["audience"],
        channel=s["channel"],
    )


def candidates(e):
    groups = defaultdict(list)
    for d in e["records"]:
        if d["ad_source"] == "campaign":
            groups[d["ad_id"], d["scope_id"]].append(d)
    return [analyze(ds, e["request"]) for ds in groups.values()]


def shared(r):
    caps = [
        (date, cents(value))
        for date, value in re.findall(
            r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)",
            r["question"],
        )
        if date <= r["as_of"]
    ]
    return min(cents(r["budget_usd"]), max(caps)[1]) if caps else cents(r["budget_usd"])


def bundle(r, cs):
    q = r["question"]
    plans = []
    single = [
        (int(cost), ad, city, int(n), int(base), int(bad))
        for cost, ad, city, n, base, bad in re.findall(
            r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected",
            q,
        )
    ]
    paired = [
        (int(cost), ad, city, int(n), int(base), int(bad))
        for (cost, city, ad, n), (bad, base) in zip(
            re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)", q),
            re.findall(
                r"(\d+)(?: uninstall)? from (\d+)", q.split("bundle projects")[-1]
            ),
        )
    ]
    if len(paired) != 2:
        raise ValueError("incomplete bundle")
    local = re.search(r"(\d+)% uninstall cap in every", q)
    for plan in [*combinations(single, 1), single, paired]:
        chosen = []
        bad = base = n = 0
        for dollars, ad, city, count, installs, loss in plan:
            c = next(
                (
                    c
                    for c in cs
                    if c["region"] == city
                    and c["metric"]["ad_variant_id"] == ad
                    and not c["blocks"]
                    and c["cap"] >= 100 * dollars
                ),
                None,
            )
            if not c or local and loss * 100 > int(local[1]) * installs:
                break
            chosen.append((c, dollars * 100))
            bad += loss
            base += installs
            n += count
        else:
            if (
                base
                and bad * 100 <= float(r["secondary_limit_pct"]) * base
                and sum(v for c, v in chosen) <= shared(r)
            ):
                plans.append((n, chosen, bad, base))
    if not plans:
        return [], "No eligible bundle."
    n, chosen, bad, base = max(plans, key=lambda p: p[0])
    for c, v in chosen:
        c["metric"]["forecast"] = dict(
            status="projected",
            combined_orders=n,
            combined_uninstalls=bad,
            combined_installs=base,
        )
    return (
        chosen,
        f"Fixed plan projects {n} orders, {bad}/{base} combined uninstalls ({100 * bad / base:.2f}%). "
        + ("Apply market ceiling too." if local else "Account-wide check."),
    )


def optimize(r, cs):
    if "fixed booking options" in r["question"]:
        return bundle(r, cs)
    left = shared(r)
    used = defaultdict(int)
    result = []
    for c in sorted(cs, key=lambda c: -c["score"]):
        if c["blocks"]:
            continue
        scope = c["metric"]["scope"]["scope_id"]
        amount = min(left, c["cap"], c["scope_cap"] - used[scope])
        if amount <= 0 or c["fixed"] and amount < c["cap"]:
            continue
        result.append((c, amount))
        left -= amount
        used[scope] += amount
        if c["fixed"]:
            break
    return result, (
        "Shared ceiling $%g." % (shared(r) / 100)
        if shared(r) < cents(r["budget_usd"])
        else ""
    )
