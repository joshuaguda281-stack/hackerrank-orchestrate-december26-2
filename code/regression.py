import csv
import json
from collections import Counter

from policy import candidates, optimize
from store import DATA, Store, requests


def check():
    s = Store()
    holds = Counter()
    diffs = []
    with (DATA / "sample_output.csv").open() as f:
        worked = {y["case_id"]: y for y in csv.DictReader(f)}
    for r in requests(True) + requests():
        cs = candidates(s.evidence(r))
        chosen, msg = optimize(r, cs)
        ok = [
            c
            for c in cs
            if c["media"]["ok"] and "outside approved scope" not in c["blocks"]
        ]
        if r["case_id"] in worked:
            y = worked[r["case_id"]]
            actual = sorted(
                (
                    c["metric"]["ad_variant_id"],
                    c["metric"]["scope"]["scope_id"],
                    v / 100,
                )
                for c, v in chosen
            )
            expected = sorted(
                (a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                for a in json.loads(y["allocations_json"])
            )
            if actual != expected:
                diffs.append((r["case_id"], actual, expected))
        elif not chosen:
            holds[r["question"][:22]] += 1
        if (
            "placement review" in r["question"]
            or any("trafficking" in c["note"] for c in cs)
        ) and len(ok) != 1:
            print(r["case_id"], len(ok), cs[0]["note"][:155])
        if "Fixed" in msg:
            print(msg)
    print("Sample differences:", diffs, "Scored holds:", holds)
    return diffs


if __name__ == "__main__":
    check()
