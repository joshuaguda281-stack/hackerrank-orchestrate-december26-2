import csv
import json
import unittest
from copy import deepcopy

from agent import decide
from contract import decode, encode
from evaluation.main import audit
from jsonschema import ValidationError
from policy import candidates, settled
from reviewer import validate
from store import DATA, Store, requests
from vision import inspect


class Challenge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Store()
        cls.sample = requests(True)
        cls.scored = requests()

    def setUp(self):
        self.e = self.db.evidence(self.sample[0])

    def test_data(self):
        self.assertEqual(len(self.db.briefs), 30)
        self.assertEqual(len({r["case_id"] for r in self.scored}), 500)
        for r in self.scored + self.sample:
            self.assertIn(r["campaign_id"], self.db.briefs[r["campaign_id"]])
            for d in self.db.evidence(r)["records"]:
                self.assertEqual(d["campaign_id"], r["campaign_id"])
                for table in (
                    "outcome_reports",
                    "secondary_reports",
                    "ab_tests",
                    "video_segment_metrics",
                ):
                    for z in d[table]:
                        self.assertEqual(z["delivery_id"], d["delivery_id"])
                        self.assertLessEqual(z["reported_on"], r["as_of"])
        for row in self.db.query("select media_path from ads"):
            for p in row["media_path"].splitlines():
                self.assertTrue((DATA / p).is_file())

    def test_cutoff(self):
        r = dict(self.sample[0], as_of="1900-01-01")
        self.assertFalse(self.db.evidence(r)["records"])
        r = dict(self.sample[0], as_of="2026-05-26")
        self.assertTrue(self.db.evidence(r)["records"])
        self.assertFalse(decide(self.db.evidence(r))[0][1])

    def test_missing_pending_zero_conflict(self):
        z = dict(count=0, reported_on="2026-01-01")
        cut = "2026-01-03"
        self.assertEqual(settled([z], "count", cut), (0, "confirmed"))
        self.assertEqual(settled([], "count", cut), (None, "unavailable"))
        self.assertEqual(
            settled([dict(z, settles_on="2026-01-04")], "count", cut), (None, "pending")
        )
        self.assertEqual(
            settled([z, dict(z, count=3)], "count", cut), (None, "unavailable")
        )

    def test_samples(self):
        with (DATA / "sample_output.csv").open() as f:
            expected = {
                r["case_id"]: json.loads(r["allocations_json"])
                for r in csv.DictReader(f)
            }
        self.assertEqual(len(expected), 37)
        for r in self.sample:
            with self.subTest(case=r["case_id"]):
                e = self.db.evidence(r)
                y, t = decide(e)
                audit(e, y, t)
                self.assertCountEqual(y[1], expected[y[0]])

    def test_budget(self):
        for budget in ("0", "0.01", "25.57"):
            self.e["request"]["budget_usd"] = budget
            y, _ = decide(self.e)
            self.assertAlmostEqual(
                y[2] + sum(a["allocation_usd"] for a in y[1]), float(budget)
            )
        for d in self.e["records"]:
            d["scope"]["eligible"] = 0
        self.assertFalse(decide(self.e)[0][1])

    def test_deadline_and_limits(self):
        self.e["request"]["decision_deadline"] = "2000-01-01"
        self.assertFalse(decide(self.e)[0][1])
        e = self.db.evidence(self.sample[0])
        e["request"]["secondary_limit_pct"] = "0"
        self.assertFalse(decide(e)[0][1])
        for d in self.e["records"]:
            d["scope"]["max_spend_usd"] = 0
        self.assertTrue(all(c["cap"] == 0 for c in candidates(self.e)))

    def test_creative(self):
        d = self.e["records"][0]
        d["media_path"] = "media/not-present.jpg"
        d["ad_copy"] = None
        self.assertFalse(inspect(d, "", "")["ok"])
        for r in self.scored:
            if "placement review" in r["question"] or "rollout-ready" in r["question"]:
                self.assertEqual(
                    sum(
                        c["media"]["ok"] and "outside approved scope" not in c["blocks"]
                        for c in candidates(self.db.evidence(r))
                    ),
                    1,
                )

    def test_bundle_and_bounds(self):
        for r in self.scored:
            if "fixed booking options" in r["question"]:
                y, t = decide(self.db.evidence(r))
                self.assertEqual(len(y[1]), 2)
                self.assertIn(
                    "17 orders"
                    if "every funded market" in r["question"]
                    else "20 orders",
                    y[-1],
                )
            if "unresolved checkout" in r["question"]:
                y, t = decide(self.db.evidence(r))
                m = next(m for m in y[3] if "worst_case_pct" in m["secondary"])
                self.assertEqual(
                    m["secondary"]["worst_case_pct"] <= 2,
                    m["ad_variant_id"] in [a["ad_variant_id"] for a in y[1]],
                )

    def test_experiments(self):
        self.assertEqual(decide(self.e)[0][5][0]["arms"], ["arm_01", "arm_02"])
        for d in self.e["records"]:
            d["ab_tests"] = []
        self.assertFalse(any(b["status"] == "analyzed" for b in decide(self.e)[0][5]))
        for r in self.scored:
            if "February 25" in r["question"]:
                b = decide(self.db.evidence(r))[0][5][-1]
                self.assertEqual(
                    b["fits_inventory"], b["available_per_arm"] >= b["required_per_arm"]
                )
                self.assertTrue(b["fits_deadline"])

    def test_validation(self):
        for bad in (
            {},
            {"choice": True},
            {"choice": 3},
            {"choice": 1, "ad_id": "invented"},
            None,
        ):
            with self.assertRaises(ValueError):
                validate(bad)
        y, t = decide(self.e)
        self.assertEqual(decode([str(v) for v in encode(y)]), y)
        for i, v in [(2, -1), (1, [{}]), (6, []), (7, "unsupported"), (3, [])]:
            altered = deepcopy(y)
            altered[i] = v
            with self.assertRaises((ValueError, ValidationError)):
                audit(self.e, altered, t)
        for field in ("retrieved", "selected", "brief"):
            with self.assertRaises(ValueError):
                audit(self.e, y, dict(t, **{field: []}))
        y[6][0]["source_id"] = "not-a-source"
        with self.assertRaises(ValueError):
            audit(self.e, y, t)
