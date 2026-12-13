import re
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset"
HEADER = (DATA / "output.csv").read_text().strip().split(",")
TABLES = dict(
    ads="ad_id",
    case_scopes="case_id",
    delivery_report="scope_id",
    outcome_reports="delivery_id",
    secondary_reports="delivery_id",
    ab_tests="delivery_id",
    video_segment_metrics="delivery_id",
    ad_limits="scope_id",
)


def requests(sample=False):
    path = DATA / (
        "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
    )
    rows = pd.read_csv(path, dtype=str, keep_default_na=False)
    if rows.case_id.duplicated().any():
        raise ValueError("duplicate requests")
    return rows.to_dict("records")


class Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        for table, key in TABLES.items():
            self.db.execute("attach ? as src", (f"file:{DATA}/{table}.sqlite?mode=ro",))
            self.db.execute(f"create table {table} as select * from src.{table}")
            self.db.execute(f"create index idx_{table} on {table}({key})")
            self.db.execute("detach src")
        self.briefs = {}
        for f in (DATA / "campaign_briefs").glob("*.md"):
            text = f.read_text()
            self.briefs[re.search(r"campaign_\d+", text)[0]] = text

    def query(self, sql, *args):
        return [dict(r) for r in self.db.execute(sql, args)]

    def evidence(self, r: dict) -> dict:
        cut = r["as_of"]
        scopes = self.query("select * from case_scopes where case_id=?", r["case_id"])
        refs = re.findall(r"delivery_\d+", r["question"])
        for ref in refs:
            scopes.extend(
                self.query(
                    "select s.* from case_scopes s join delivery_report using(scope_id) where delivery_id=? and case_id is null and delivery_date<=?",
                    ref,
                    cut,
                )
            )
        records = []
        for s in scopes:
            for d in self.query(
                "select * from delivery_report join ads using(ad_id) where scope_id=? and delivery_date<=?",
                s["scope_id"],
                cut,
            ):
                if s["case_id"] is None and d["delivery_id"] not in refs:
                    continue
                for table in (
                    "outcome_reports",
                    "secondary_reports",
                    "video_segment_metrics",
                    "ab_tests",
                ):
                    d[table] = self.query(
                        f"select * from {table} where delivery_id=? and reported_on<=? order by reported_on",
                        d["delivery_id"],
                        cut,
                    )
                d["limits"] = self.query(
                    "select * from ad_limits where scope_id=? and ad_id=? and effective_on<=? and reported_on<=? order by effective_on, reported_on",
                    s["scope_id"],
                    d["ad_id"],
                    cut,
                    cut,
                )
                d["scope"] = s
                records.append(d)
        peers = []
        if re.search(
            "peer|Ford Pro|Meesho|competitor", r["question"], re.I
        ) and not any(d["ad_source"] == "peer" for d in records):
            peers = self.query(
                "select * from ads where campaign_id=? and ad_source='peer'",
                r["campaign_id"],
            )
        return dict(
            request=r.copy(),
            brief=self.briefs[r["campaign_id"]],
            records=records,
            peers=peers,
        )
