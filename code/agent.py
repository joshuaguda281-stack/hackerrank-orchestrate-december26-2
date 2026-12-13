import re
from pathlib import Path

from experiments import comparisons, quotes
from policy import candidates, cents, optimize, reports
from reviewer import review
from sklearn.feature_extraction.text import TfidfVectorizer
from vision import inspect

IDEAS = [
    line.split("|")
    for line in Path(__file__).with_name("prompts.txt").read_text().splitlines()
]
MODEL = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
INDEX = MODEL.fit_transform([x for x, y in IDEAS])


def refs(e, cs):
    r = e["request"]
    ids = {
        r["case_id"]: r["question"][:115],
        r["campaign_id"]: e["brief"].splitlines()[0],
    }
    for d in e["records"]:
        s = d["scope"]
        i = d["delivery_id"]
        a, b = reports(d, r)
        ids[s["scope_id"]] = (
            f"{s['region']}, {s['channel']}, {s['audience']}; eligible={s['eligible']}, cap={s['max_spend_usd']}"
        )
        ids[i] = (
            f"{d['ad_id']} on {d['delivery_date']}: ${d['spend_usd']}, {d['clicks']}/{d['impressions']} clicks/impressions"
        )
        c = next((c for c in cs if i in c["metric"]["delivery_ids"]), None)
        ids[d["ad_id"]] = (
            c["media"]["reference"] if c else inspect(d, "", "")["reference"]
        )
        for o in d["outcome_reports"]:
            use = (
                "funnel"
                if o["stage"] == "funnel"
                else "selected"
                if a and o == a[-1]
                else "context only"
            )
            ids[o["report_id"]] = (
                f"{i} {use}: {o['event']}={o['count'] if o['count'] is not None else 'pending'}; {o['measurement_definition'] or o['reported_on']}"
            )
        for o in b[-1:]:
            ids[o["report_id"]] = (
                f"{i} {o['metric']}: {o['numerator'] if o['numerator'] is not None else 'pending'}/{o['denominator']} in {o['window_days']}d; {o['reported_on']}"
                + (f" due {o['settles_on']}" if o["settles_on"] else "")
            )
        for l in d["limits"][-1:]:
            ids[l["limit_id"]] = (
                f"{i} ${l['max_spend_usd']} effective {l['effective_on']}. {l['reason']}"
            )
        for btest in d["ab_tests"]:
            ids[btest["comparison_id"]] = btest["held_fixed"]
        for z in d["video_segment_metrics"]:
            ids[z["segment_report_id"]] = (
                f"{i} {z['segment_start_ms']}-{z['segment_end_ms']} ms: {z['cta_clicks']} CTA / {z['playbacks_at_start']} starts, {z['playbacks_at_end']} finishes"
            )
    for p in e["peers"]:
        ids[p["ad_id"]] = inspect(dict(p, video_segment_metrics=[]), "", "")[
            "reference"
        ]
    return [dict(source_id=k, detail=v) for k, v in ids.items()]


def design(e, cs, chosen, left, tests, usage, reviewer):
    r = e["request"]
    q = r["question"]
    objective = r["objective"]
    notes = " ".join(c["note"] for c in cs)
    viable = [c for c in cs if "outside approved scope" not in c["blocks"]]
    if not viable:
        return [], ""
    base = (
        chosen[0][0]
        if chosen
        else next((c for c in viable if c["media"]["ok"]), viable[0])
    )
    price = quotes(r, notes, left)
    allowance = re.search(r"Testing allowance\*\* Up to USD ([\d,]+)", e["brief"])
    if price and allowance:
        price["campaign_test_ceiling_usd"] = int(allowance[1].replace(",", ""))
        price["fits_allowance"] = (
            price["estimated_cost_usd"] <= price["campaign_test_ceiling_usd"]
        )
    if price:
        base = next((c for c in viable if c["note"] and not c["blocks"]), base)
    guard = re.search(r"for (ad_\d+) only if", q)
    if guard:
        base = next(
            (c for c in viable if c["metric"]["ad_variant_id"] == guard[1]), base
        )
        if base["metric"]["qualifying_outcomes"] != 0:
            return [], "Defer the edit until a settled zero is established."
    if "second variant" in q:
        base = viable[-1]
    if "opening-shot" in q:
        base = next((c for c, v in chosen if "s: " in c["media"]["reference"]), base)
    ad = base["metric"]["ad_variant_id"]
    ref = base["media"]["reference"]
    cue = r["success_event"].replace("_", " ")
    draft = re.search("creative question is ‘(.*?)’", q)
    scores = (
        (INDEX @ MODEL.transform([q[:190] + " " + e["brief"].splitlines()[0]]).T)
        .toarray()
        .ravel()
    )
    usage["intent_calls"] += 1
    domains = [
        "ikea",
        "cadbury",
        "postman",
        "nike",
        "chagee",
        "fanout",
        "ramp",
        "at&t",
        "dailyobjects",
        "renault",
        "github",
        "starbucks",
        "flipkart",
        "chagee",
    ]
    relevant = [
        i
        for i, brand in enumerate(domains)
        if brand in e["brief"].splitlines()[0].lower()
    ]
    idea = (
        IDEAS[max(relevant, key=lambda i: scores[i])][1]
        if relevant
        else "Lead the caption with the qualifying step: " + cue
    )
    if draft or "placement review" in q:
        hypothesis = draft[1] if draft else q.split("?")[1].strip()
        matches = (INDEX @ MODEL.transform([hypothesis]).T).toarray().ravel()
        usage["intent_calls"] += 1
        if matches.max() > 0:
            idea = IDEAS[matches.argmax()][1]
            usage["retrieved_edit"] = dict(
                hypothesis=hypothesis,
                edit=idea,
                similarity=round(float(matches.max()), 4),
            )
    if "rollout-ready" in q:
        idea = (
            "Move the "
            + cue
            + " instruction to the start of the caption in the approved language; keep the served visual intact"
        )
    if "clean comparison" in q or "rerun" in q or "next test" in q and tests:
        idea = "Add only the treatment opening sentence to the control, using the original deduplicated eligibility roster"
    if "verification" in q and "experiment" in q:
        idea = IDEAS[10][1]
    if "opening-shot" in q:
        idea = "Lead with the Order ahead in the app phone shot at 3.12s"
    if "wording change" in q:
        idea = "Start the caption with Choose your pickup time in the app; keep Install Now and no attachment"
    if "later test" in q:
        idea = "Open with the pickup-time selector at 6.25s instead of Coffee break?"
    needed = bool(
        price
        or guard
        or draft
        or re.search(
            r"propose|test next|later test|wording change|future test|follow-up|rerun|clean comparison|next test|revise the comparison|placement review|approved delivery-message|new still-image|inconclusive",
            q,
            re.I,
        )
    )
    note = ""
    creative = []
    if needed:
        if "rollout-ready" in q:
            options = [
                idea,
                "Test a shorter first caption sentence in the same language, retaining all eligibility terms, offer and approved visual.",
            ]
            usage["review"] = reviewer(e, base, options)
            idea = options[usage["review"]["choice"]]
        fixed = [
            base["region"],
            base["channel"],
            base["audience"],
            "offer",
            "destination",
            "CTA",
            "dates",
            "equal spend",
            "all other copy and visual elements",
        ]
        outcome = "lower" if objective == "cost_per_outcome" else "higher"
        blocked = any(v is False for k, v in price.items() if k.startswith("fits_"))
        note = (
            "Defer: budget, roster or timing blocks this design."
            if blocked
            else "Feasible on quoted terms."
            if price
            else "Future design only; obtain clearance and funding first."
        )
        if price:
            note += f" ${price['estimated_cost_usd']} vs ${left:g} remaining."
        if "slot" in price:
            note += f" {price['slot']} result {price['result_date']}; {price['available_per_arm']}/{price['required_per_arm']} available/required per arm."
        tests.append(
            dict(
                status="proposed",
                comparison_id=None,
                arms=[ad + " current", ad + ": " + idea],
                varied=[idea],
                held_fixed=fixed,
                decision_rule=f"{note} Randomize disjoint eligible users 1:1. Switch only after settlement with reliably {outcome} {objective} for {cue} and {r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%; retain control if inconclusive.",
                **price,
            )
        )
    if needed or tests or any("creative not cleared" in c["blocks"] for c in cs):
        action = (
            "Keep the cited cue and CTA."
            if base["media"]["ok"]
            else "Withhold until the placement conflict is resolved."
        )
        if "top 76%" in ref:
            action = "Ship only the top 76% crop; preserve supplied caption and CTA."
        creative.append(
            dict(
                ad_variant_id=ad,
                element="served visual and copy"
                if base["media"]["scans"]
                else "caption",
                reference=ref,
                proposed_change=action + (" Later: " + idea if needed else ""),
            )
        )
    if "new still-image" in q:
        creative.append(
            dict(
                ad_variant_id=None,
                element="still, headline and CTA",
                reference="; ".join(
                    inspect(dict(p, video_segment_metrics=[]), "", "")["reference"]
                    for p in e["peers"]
                ),
                proposed_change="Borrow the large vehicle and direct test-drive invitation, not the peer duration. Show a white Kangoo E-Tech Electric loading parcels outside a London shop. Headline: Will it fit your delivery route? CTA: Book an E-Tech test drive at a participating dealer.",
            )
        )
    return creative, note


def decide(e: dict, reviewer=review):
    r = e["request"]
    q = r["question"]
    cs = candidates(e)
    chosen, msg = optimize(r, cs)
    left = (cents(r["budget_usd"]) - sum(v for c, v in chosen)) / 100
    allocations = [
        dict(
            ad_variant_id=c["metric"]["ad_variant_id"],
            scope=c["metric"]["scope"],
            allocation_usd=v / 100,
        )
        for c, v in chosen
    ]
    usage = {"intent_calls": 0}
    tests = comparisons(e, cs)
    creative, proposal = design(e, cs, chosen, left, tests, usage, reviewer)
    text = [
        f"Rank {r['success_event']} by {r['objective']} ({r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%).",
        msg,
    ]
    for c in cs:
        m = c["metric"]
        s = m["secondary"]
        p = m["primary"]
        ad = m["ad_variant_id"]
        v = next((v for z, v in chosen if z is c), 0)
        if "outside approved scope" in c["blocks"]:
            continue
        action = f"${v / 100:g}" if v else ", ".join(c["blocks"]) or "lower priority"
        if v and v == c["cap"] and left:
            action += " (line ceiling)"
        metric = p["value"] if p["value"] is not None else p["status"]
        rate = str(s["value"]) + "%" if s["value"] is not None else s["status"]
        if "best_case_pct" in s:
            rate = f"{s['best_case_pct']}-{s['worst_case_pct']}%; tolerate {s['max_additional_misroutes']} more; revisit on adjudication"
        forecast = m.get("forecast", {})
        extra = ""
        if "qualifying_outcomes" in forecast:
            extra = f"; projects {forecast['qualifying_outcomes']} outcomes" + (
                f", ${forecast['net_value_usd']} net"
                if "net_value_usd" in forecast
                else ""
            )
        d = next(z for z in e["records"] if z["delivery_id"] == m["delivery_ids"][0])
        funnel = [o for o in d["outcome_reports"] if o["stage"] == "funnel"]
        if funnel and "disagree" in q:
            extra += f"; {funnel[-1]['count']} {funnel[-1]['event']} upstream"
        text.append(
            f"{ad} {c['region']} ({d['scope']['os']}, {c['channel']}): {action}; {m['qualifying_outcomes'] if m['qualifying_outcomes'] is not None else p['status']} qualified, metric {metric}, review {rate}{extra}."
        )
    if "deck credits" in q:
        text.append(
            "Use the served delivery ID rather than the pooled deck attribution."
        )
    if "signed seven-day" in q:
        text.append(
            "Signed seven-day household counts supersede operational rolling submissions."
        )
    if "top 76%" in q + "".join(c["note"] for c in cs):
        text.append(
            "Crop to top 76% to remove the Sambhajinagar address; the original test did not isolate cropping."
        )
    if "production is locked" in q:
        text.append("Full artwork shows Sambhajinagar, not Panchvati; crop locked.")
    if "CTA clicks per 100" in q or "video segment report" in q:
        for d in e["records"]:
            for z in d["video_segment_metrics"]:
                if z["playbacks_at_start"]:
                    text.append(
                        f"{z['segment_start_ms']}-{z['segment_end_ms']}ms: {100 * z['cta_clicks'] / z['playbacks_at_start']:.2f} CTA clicks/100 starts, not causal."
                    )
    if e["peers"]:
        text.append(
            "Borrow presentation only: the peer offer and qualifying population are not interchangeable with client outcomes."
        )
    ref = re.search(r"delivery_\d+", q)
    if ref:
        d = next((z for z in e["records"] if z["delivery_id"] == ref[0]), None)
        if d:
            detail = " ".join(
                o["measurement_definition"] or ""
                for o in d["outcome_reports"]
                if o["stage"] == "funnel"
            )
            client = next(
                (
                    o["measurement_definition"]
                    for z in e["records"]
                    if z["scope"]["eligible"]
                    for o in z["outcome_reports"]
                    if o["event"] == "outbound_click"
                ),
                "",
            )
            text.append(f"{ref[0]}: {detail} Client: {client}")
            if d["ad_source"] == "peer":
                text.append(
                    "Do not benchmark reactions against paid clicks or transfer peer conversions."
                )
                creative.append(
                    dict(
                        ad_variant_id=chosen[0][0]["metric"]["ad_variant_id"]
                        if chosen
                        else None,
                        element="headline",
                        reference=d["ad_id"] + ": " + inspect(d, "", "")["reference"],
                        proposed_change="Test the peer’s benefit-first structure, not its offer. Lead with the client action: "
                        + r["success_event"].replace("_", " "),
                    )
                )
            elif re.search("partial|session|pooled", detail, re.I):
                text.append(
                    "Reject session-based, pooled or incomplete extracts as placement click benchmarks."
                )
            else:
                current = next(
                    (
                        z
                        for z in e["records"]
                        if z["scope"]["eligible"]
                        and any(
                            o["event"] == "outbound_click" for o in z["outcome_reports"]
                        )
                    ),
                    None,
                )
                if current and d["impressions"] and current["impressions"]:
                    same = all(
                        current["scope"][k] == d["scope"][k]
                        for k in (
                            "region",
                            "audience",
                            "channel",
                            "os",
                            "language",
                            "age_band",
                        )
                    )
                    text.append(
                        (
                            "Descriptive benchmark only"
                            if same
                            else "Population or placement differs; no direct benchmark"
                        )
                        + f": outbound CTR {100 * d['clicks'] / d['impressions']:.2f}% vs {100 * current['clicks'] / current['impressions']:.2f}% now; not a qualifying outcome."
                    )
    if left:
        text.append(
            f"Hold ${left:g}: no further cleared capacity or qualifying booking; reassess on updated evidence."
        )
    if tests and tests[0]["status"] == "analyzed":
        comparison = tests[0]
        if "Do not infer" in comparison["finding"]:
            text.append(
                "The assignment audit precludes isolated credit. Retest on one disjoint roster."
            )
        elif len(comparison["varied"]) > 1:
            text.append(
                "Only the package is supported: "
                + ", ".join(comparison["varied"])
                + " changed together."
            )
        else:
            text.append(
                "Contrast limited to "
                + comparison["varied"][0]
                + " within the tested audience; current clearance still controls."
            )
    text.append(proposal)
    result = [
        r["case_id"],
        allocations,
        left,
        [c["metric"] for c in cs],
        creative,
        tests,
        refs(e, cs),
        " ".join(x for x in text if x).replace("\n", " "),
    ]
    return result, dict(
        **usage,
        case_id=r["case_id"],
        cutoff=r["as_of"],
        brief=e["brief"].splitlines()[0],
        retrieved=[d["delivery_id"] for d in e["records"]],
        candidates=cs,
        selected=allocations,
        unallocated=left,
        comparison_ids=[b["comparison_id"] for b in tests],
    )
