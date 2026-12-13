"""Audit the exported artifact against source reports, then check policy replay."""

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import decide
from contract import decode, encode
from policy import cents, shared
from store import HEADER, ROOT, Store, requests

HERE = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def audit(e, row, t):
    encode(row)
    key, alloc, left, metrics, creatives, tests, refs, text = row
    r = e["request"]
    cut = r["as_of"]
    ds = {d["delivery_id"]: d for d in e["records"]}
    ids = {key, r["campaign_id"]} | set(ds) | {p["ad_id"] for p in e["peers"]}
    require(
        key == r["case_id"] == t["case_id"]
        and t["cutoff"] == cut
        and t["brief"] == e["brief"].splitlines()[0],
        "request or brief",
    )
    require(t["retrieved"] == list(ds), "wrong delivery set")
    arms = defaultdict(set)
    for d in ds.values():
        require(
            d["delivery_date"] <= cut
            and (d["scope"]["case_id"] == key or d["delivery_id"] in r["question"]),
            "delivery leakage",
        )
        ids.update([d["scope_id"], d["ad_id"]])
        for k, col in [
            ("limits", "limit_id"),
            ("secondary_reports", "report_id"),
            ("outcome_reports", "report_id"),
            ("video_segment_metrics", "segment_report_id"),
            ("ab_tests", "comparison_id"),
        ]:
            for rec in d[k]:
                require(
                    rec["reported_on"] <= cut and rec.get("effective_on", cut) <= cut,
                    "future report",
                )
                ids.add(rec[col])
                if k == "ab_tests":
                    arms[rec[col]].add(rec["arm_id"])
    cited = {x["source_id"] for x in refs}
    require(
        cited <= ids and len(cited) == len(refs) and set(ds) <= cited,
        "invalid citation",
    )
    require(
        t["selected"] == alloc
        and t["unallocated"] == left
        and [c["metric"] for c in t["candidates"]] == metrics,
        "output/trace divergence",
    )
    spent = sum(cents(a["allocation_usd"]) for a in alloc)
    require(
        spent + cents(left) == cents(r["budget_usd"]) and spent <= shared(r), "budget"
    )
    require(
        r["objective"] in text
        and r["success_event"] in text
        and r["secondary_metric"] in text,
        "objective rationale",
    )
    use = Counter()
    pairs = set()
    for a in alloc:
        ad = a["ad_variant_id"]
        scope = a["scope"]["scope_id"]
        amount = a["allocation_usd"]
        pair = (ad, scope)
        require(
            pair not in pairs and amount > 0 and ad in text,
            "duplicate or unsupported allocation",
        )
        pairs.add(pair)
        c = next(
            c
            for c in t["candidates"]
            if c["metric"]["ad_variant_id"] == ad and c["metric"]["scope"] == a["scope"]
        )
        m = c["metric"]
        require(
            not c["blocks"] and c["media"]["ok"] and cents(amount) <= c["cap"],
            "policy gate",
        )
        lines = [ds[i] for i in m["delivery_ids"]]
        n = num = den = 0
        cost = 0
        for d in lines:
            s = d["scope"]
            require(
                s["case_id"] == key
                and s["eligible"] == 1
                and d["ad_id"] == ad
                and d["scope_id"] == scope
                and d["campaign_id"] == r["campaign_id"]
                and d["ad_source"] == "campaign",
                "ineligible",
            )
            require(not d["media_path"] or c["media"]["scans"], "uninspected media")
            if d["limits"]:
                l = max(
                    d["limits"], key=lambda l: (l["effective_on"], l["reported_on"])
                )
                require(
                    l["limit_id"] in cited
                    and l["max_spend_usd"] >= amount
                    and l["remaining_capacity"] != 0,
                    "limit",
                )
            eligible = [
                o
                for o in d["outcome_reports"]
                if o["event"] == r["success_event"]
                and o["stage"] == "outcome"
                and not (o["measurement_definition"] or "").startswith(
                    ("Dashboard", "Planning", "Operational", "Provisional")
                )
            ]
            o = max(eligible, key=lambda o: o["reported_on"])
            b = max(
                (
                    b
                    for b in d["secondary_reports"]
                    if b["metric"] == r["secondary_metric"]
                ),
                key=lambda b: b["reported_on"],
            )
            require(
                {o["report_id"], b["report_id"]} <= cited
                and o["count"] is not None
                and (o["settles_on"] or cut) <= cut,
                "missing primary evidence",
            )
            cost += cents(d["spend_usd"])
            n += o["count"]
            den += b["denominator"]
            if b["numerator"] is None:
                import re

                match = re.search(
                    r"records (\d+) misroutes among the (\d+)", r["question"]
                )
                require(
                    match and m["secondary"]["status"] == "partial_window",
                    "unsettled review",
                )
                num += int(match[1]) + b["denominator"] - int(match[2])
            else:
                require((b["settles_on"] or cut) <= cut, "open window")
                num += b["numerator"]
        use[scope] += cents(amount)
        require(
            s["max_spend_usd"] is None or use[scope] <= cents(s["max_spend_usd"]),
            "scope cap",
        )
        limit = float(r["secondary_limit_pct"])
        op = r["secondary_operator"]
        b = m["secondary"]
        rate = 100 * num / den
        require(
            (rate <= limit if op == "<=" else rate >= limit)
            and b["meets_limit"] is True
            and b["limit"] == limit
            and b["operator"] == op
            and b["name"] == r["secondary_metric"]
            and b["unit"] == "percent"
            and abs(b.get("worst_case_pct", b["value"]) - rate) < 0.0001,
            "secondary check",
        )
        value = cost / 100 / n if r["objective"] == "cost_per_outcome" else n
        if r["objective"] == "net_value":
            value = (
                n * (m["outcome_value_usd"] - float(r["incentive_cost_usd"] or 0))
                - cost / 100
            )
        require(
            n == m["qualifying_outcomes"]
            and m["primary"]["name"] == r["objective"]
            and abs(value - m["primary"]["value"]) < 0.0001,
            "primary calculation",
        )
    require(
        {b["comparison_id"] for b in tests if b["status"] == "analyzed"}
        == {k for k, v in arms.items() if len(v) > 1},
        "comparison coverage",
    )
    for b in tests:
        require(
            len(b["arms"]) >= 2 and b["held_fixed"] and b["varied"], "comparison design"
        )
        if b["status"] == "analyzed":
            require(
                set(b["arms"]) == arms[b["comparison_id"]]
                and all(i in b["finding"] for i in b["arms"]),
                "arm findings",
            )
        else:
            require(
                r["secondary_metric"] in b["decision_rule"]
                and r["objective"] in b["decision_rule"],
                "decision rule",
            )
            if "estimated_cost_usd" in b:
                require(
                    b["available_for_test_usd"] == left
                    and b["fits_budget"] == (b["estimated_cost_usd"] <= left),
                    "test cost",
                )
            if "fits_deadline" in b:
                require(
                    b["fits_inventory"]
                    == (b["available_per_arm"] >= b["required_per_arm"])
                    and b["delivery_days"] * b["daily_per_arm"]
                    >= b["required_per_arm"],
                    "inventory",
                )
    for rec in creatives:
        require(
            rec["ad_variant_id"] in cited or rec["ad_variant_id"] is None,
            "creative source",
        )
    from reviewer import validate

    def replay(e, c, options):
        validate({"choice": t["review"]["choice"]})
        return t["review"]

    expected, trace = decide(e, replay)
    require(
        expected == row and trace["candidates"] == t["candidates"], "replay discrepancy"
    )
    return f"{len(ds)} deliveries by {cut}; {len(cited)} citations; {len(tests)} comparisons; ${spent / 100:g} to {', '.join(a['ad_variant_id'] for a in alloc) or 'none'}, ${left:g} held. {r['objective']}; {r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%."


def evaluate(sample=False):
    db = Store()
    req = requests(sample)
    path = ROOT / ("sample_run.csv" if sample else "output.csv")
    log = ROOT / "sample_trace.jsonl" if sample else HERE / "traces.jsonl"
    with path.open(newline="") as f:
        reader = csv.reader(f, strict=True)
        require(next(reader) == HEADER, "header")
        rows = list(reader)
    traces = [json.loads(line) for line in log.read_text().splitlines()]
    require(
        len(rows) == len(req) == len(traces) == (37 if sample else 500)
        and [y[0] for y in rows] == [r["case_id"] for r in req],
        "coverage",
    )
    require(b"\r" not in path.read_bytes(), "non LF")
    failures = 0
    verdicts = []
    counts = Counter()
    for r, raw, t in zip(req, rows, traces):
        try:
            row = decode(raw)
            reason = audit(db.evidence(r), row, t)
            status = "PASS"
            counts.update(b["status"] for b in row[5])
            counts["holds"] += not row[1]
            counts["allocations"] += len(row[1])
            counts["creative"] += len(row[4])
            counts["visual"] += sum(bool(c["media"]["scans"]) for c in t["candidates"])
        except Exception as err:
            reason = f"{type(err).__name__}: {str(err)[:180]}"
            status = "FAIL"
            failures += 1
            print(r["case_id"], reason)
        verdicts.append(f"- {r['case_id']} **{status}**: {reason}")
    print(len(rows), "reviewed", failures, "failures", counts)
    if not sample:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        calls = sum(t["intent_calls"] for t in traces)
        hits = sum(t["cache_hit"] for t in traces)
        (HERE / "evaluation.md").write_text(
            f"""# Scored run review

CSV SHA-256: `{digest}`. {len(rows)} unique ordered requests; {failures} failed automated audits. Counts on passing rows: {dict(counts)}. Visual counts are campaign ad/scope groups with decoded pixels, not unique files.

Parsed the exact template and JSON schema, then re-queried the brief, dated delivery and report sets. For each funded pair checked client ownership, scope, cumulative caps, current limit, outcome numerator, spend, settlement, review denominator, direction and threshold (including explicit adverse bounds). Checked trace actions, rationale objective, citation membership, assigned arms, experiment rule, budget and inventory. Replayed decisions and media cues to check reproducibility, including unfunded alternatives. Regression checks compare the 37 worked allocations; see tests for corruption probes.

Corrections during development: nullable copy, scope OS, language vs button, bundle count parsing and placement-specific cropping. Limitations: replay shares retrieval and policy code; it cannot independently establish semantic correctness, placement interpretation, counterfactual lift or statistical power. Timed quotes rely on the published day-zero convention. Frame tags are reviewed samples, not continuous audio/video transcripts. PASS denotes these checks only, not a challenge score.

## Case verdicts

"""
            + "\n".join(verdicts)
            + "\n"
        )
        api = [
            call
            for t in traces
            if not t["cache_hit"]
            for call in t.get("review", {}).get("calls", [])
        ]
        usage = f"""# Scored run usage

CSV SHA-256: `{digest}`. {len(rows)} requests; {hits} checkpoint hits. Local scikit-learn TF-IDF creative retrieval: {calls} query transforms ({calls / len(rows):.3f}/request), one vocabulary fit. No hosted model calls, failures or retries. No token-metered models: billed input, output and total tokens 0, average 0/request. Estimated provider cost USD 0 total and USD 0/request. CPU cost and lexical feature counts are not billed tokens. Visual annotations made during development and coding assistant usage are not inference in this run. No Gemini calls.
"""
        if api:
            usage = (
                usage.split("No hosted")[0]
                + "External pricing unavailable; total and average cost unavailable.\n"
            )
            for name in sorted({x["model"] for x in api}) + ["Overall"]:
                group = [x for x in api if name == "Overall" or x["model"] == name]
                totals = {
                    k: sum(x[k] for x in group)
                    if all(x.get(k) is not None for x in group)
                    else None
                    for k in ("input", "output", "total")
                }
                usage += f"\nGoogle {name}: {len(group)} calls; {sum('error' in x for x in group)} failed; {sum(x['retry'] for x in group)} retries; tokens {totals} (None unavailable), average total per request {totals['total'] / len(rows) if totals['total'] is not None else 'unavailable'}.\n"
        (HERE / "usage_report.md").write_text(usage)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    evaluate("--sample" in sys.argv)
