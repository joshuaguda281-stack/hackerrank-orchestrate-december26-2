import argparse
import csv
import hashlib
import json
import os

from agent import decide
from contract import compact, encode
from store import DATA, HEADER, ROOT, Store, requests


def run(sample=False, resume=False):
    db = Store()
    rows = requests(sample)
    folder = ROOT / "code/evaluation"
    cache = ROOT / ".checkpoints"
    cache.mkdir(exist_ok=True)
    out = ROOT / ("sample_run.csv" if sample else "output.csv")
    trace = ROOT / "sample_trace.jsonl" if sample else folder / "traces.jsonl"
    files = sorted((ROOT / "code").glob("*.py")) + [ROOT / "code/prompts.txt"]
    version = hashlib.sha256(
        b"".join(f.read_bytes() for f in files)
        + compact(
            [
                (p.name, p.stat().st_mtime_ns)
                for p in sorted((DATA / "media").rglob("*"))
            ]
        ).encode()
    ).hexdigest()
    hits = 0
    with (
        out.with_suffix(".tmp").open("w", encoding="utf8", newline="") as f,
        trace.with_suffix(".tmp").open("w", encoding="utf8") as tf,
    ):
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADER)
        for r in rows:
            e = db.evidence(r)
            key = hashlib.sha256(
                (
                    version
                    + os.getenv("CAMPAIGN_REVIEW", "")
                    + os.getenv("GEMINI_MODEL", "")
                    + compact(e)
                ).encode()
            ).hexdigest()
            cp = cache / key
            hit = resume and cp.exists()
            if hit:
                y, t = json.loads(cp.read_text())
                hits += 1
                t["intent_calls"] = 0
            else:
                y, t = decide(e)
                cp.with_suffix(".tmp").write_text(compact([y, t]))
                cp.with_suffix(".tmp").replace(cp)
            t["cache_hit"] = hit
            w.writerow(encode(y))
            tf.write(compact(t) + "\n")
    out.with_suffix(".tmp").replace(out)
    trace.with_suffix(".tmp").replace(trace)
    print(out, len(rows), "cases;", hits, "cache hits")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--sample", action="store_true")
    p.add_argument("--resume", action="store_true")
    run(**vars(p.parse_args()))
