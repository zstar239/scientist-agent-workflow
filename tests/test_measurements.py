import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workflow import Ledger


def digest(content):
    return hashlib.sha256(content).hexdigest()


class MeasurementTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = Ledger(self.root)
        self.outputs = self.root / "outputs"
        self.outputs.mkdir()
        self.fixture = self.root / "study.txt"
        self.fixture.write_text("frozen task fixture", encoding="utf-8")
        self.spec = {
            "question": "Does the method use fewer resources?", "hypothesis": "Caching improves latency.",
            "design": "Pair each frozen input across both methods.",
            "baseline": "default", "candidates": ["cache", "alternate"],
            "metrics": {"latency": {"direction": "minimize", "unit": "ms"},
                        "quality": {"direction": "maximize", "unit": "points"}},
            "primary_metric": "latency", "good_delta": 2, "bad_delta": -1.5,
            "frozen_files": {"study.txt": digest(self.fixture.read_bytes())},
        }
        for task, stage, parents in [
            ("l", "limitations", []), ("v", "verify_limitations", ["l"]),
            ("h", "hypothesis", ["v"]), ("n", "novelty", ["h"])
        ]:
            self.w.issue(task, stage, depends=parents)
            self.finish(task, {"summary": "fixture", "evidence": parents})

    def finish(self, key, obj):
        worker = "worker-" + key
        self.w.claim(key, worker)
        return self.w.submit(key, worker, obj)

    def protocol(self, key="p", **changes):
        self.w.issue(key, "protocol", depends=["n"], inputs={"study_protocol": self.spec | changes})
        self.finish(key, {"summary": "frozen", "evidence": ["n"], "artifacts": ["study.txt"]})

    def setup_pair(self):
        self.w.issue("b", "baseline", model="default", depends=["p"])
        self.w.issue("c", "candidate", model="cache", depends=["p"])
        self.w.issue("j", "critique", depends=["b", "c"])

    def raw(self, key, model, latencies, ids=("one","two"), split="validation"):
        rows = [{"unit": u, "metrics": {"latency": lat, "quality": 10}} for u, lat in zip(ids, latencies)]
        raw = self.outputs / (key + ".json")
        raw.write_text(json.dumps(rows), encoding="utf-8")
        name = raw.relative_to(self.root).as_posix()
        return {"model": model, "split": split, "raw_artifact": name,
                "raw_sha256": digest(raw.read_bytes()), "artifacts": [name]}

    def test_numeric_handoff_then_clean_holdout(self):
        self.protocol()
        self.setup_pair()
        base = self.raw("b", "default", [10, 6])
        self.finish("b", base)
        self.assertEqual(self.w.submit("b", "worker-b", base), self.w.get("b"))
        self.finish("c", self.raw("c", "cache", [4, 8], ids=("two","one")))
        self.w = Ledger(self.root)
        comparison = self.w.compare("j")
        self.assertEqual(comparison["delta"], 2.0)
        self.assertEqual(comparison["baseline_metrics"], {"latency": 8., "quality": 10.})
        self.assertEqual(comparison["expected_verdict"], "Good")
        self.assertEqual(comparison["direction"], "minimize")
        self.finish("j", {"verdict": "Good", "evidence": ["b","c"], "reason": "preregistered delta"})
        self.w.issue("test", "holdout", model="cache", depends=["j"])
        self.w.claim("test", "tester")
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.w.submit("test", "tester", self.raw("test", "cache", [6,4], split="test"))
        self.w.submit("test", "tester", self.raw("test", "cache", [6,4], ("hold-1","hold-2"), "test"))
        self.w.export()
        state = json.loads((self.root / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["tasks"]["test"]["result"]["observations"]), 2)

    def test_maximize_boundary_and_negative_report(self):
        self.protocol(primary_metric="quality")
        self.setup_pair()
        self.finish("b", self.raw("b", "default", [4,5]))
        c = self.raw("c", "cache", [4,5])
        name = self.root / c["raw_artifact"]
        rows = json.loads(name.read_text())
        for r in rows:
            r["metrics"]["quality"] = 8.5
        name.write_text(json.dumps(rows), encoding="utf-8")
        c["raw_sha256"] = digest(name.read_bytes())
        self.finish("c", c)
        self.assertEqual(self.w.compare("j")["expected_verdict"], "Bad")
        self.finish("j", {"evidence": ["b","c"], "reason": "below margin", "verdict": "Bad"})
        self.w.issue("report", "negative_report", depends=["j"])
        self.finish("report", {"evidence": ["j"], "summary": "No improvement."})

    def test_reject_outside_artifacts_tampering_and_unpaired_rows(self):
        self.protocol()
        self.setup_pair()
        base = self.raw("b", "default", [10,6])
        self.w.claim("b", "engineer")
        for override in [{"raw_sha256": "0"*64}, {"observations": []}, {"artifacts":[]},
                         {"raw_artifact":"../external.json","artifacts":["../external.json"]}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.w.submit("b", "engineer", base | override)
        self.w.submit("b", "engineer", base)
        self.finish("c", self.raw("c", "cache", [8,4], ids=("one","different")))
        with self.assertRaisesRegex(ValueError, "same observed units"):
            self.w.compare("j")
        (self.root / base["raw_artifact"]).write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "hash"):
            self.w.compare("j")
        self.fixture.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frozen file changed"):
            self.w.compare("j")

    def test_registration_and_lineage(self):
        with self.assertRaises(ValueError):
            self.protocol(key="invalid", frozen_files={})
        self.protocol()
        self.protocol(key="p2")
        with self.assertRaises(ValueError):
            self.w.issue("bypass", "baseline", model="default")
        with self.assertRaises(ValueError):
            self.w.issue("unknown", "candidate", depends=["p"], model="unregistered")
        self.w.issue("b", "baseline", model="default", depends=["p"])
        self.w.issue("c", "candidate", model="cache", depends=["p2"])
        with self.assertRaisesRegex(ValueError, "same registered protocol"):
            self.w.issue("mix", "critique", depends=["b","c"])
        self.w.issue("c2", "candidate", model="alternate", depends=["p"])
        with self.assertRaisesRegex(ValueError, "thresholds"):
            self.w.issue("tweak", "critique", depends=["b","c2"], inputs={"good_delta": .1})

    def test_bad_observations(self):
        self.protocol()
        self.setup_pair()
        self.w.claim("b", "worker-b")
        for rows in [[{"unit":"one", "metrics":{"quality":1}}], [],
                     [{"unit":"one", "metrics":{"latency":False,"quality":1}}],
                     [{"unit":"one", "metrics":{"latency":float("inf"),"quality":1}}],
                     [{"unit":"one", "metrics":{"latency":1,"quality":1}}] * 2]:
            b = self.raw("b", "default", [1,2])
            path = self.root/b["raw_artifact"]
            path.write_text(json.dumps(rows), encoding="utf-8")
            b["raw_sha256"] = digest(path.read_bytes())
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.w.submit("b", "worker-b", b)

    def test_source_evidence_study_and_review_controls(self):
        for key, stage, deps in [("plan", "evidence_protocol", ["n"]),
                                 ("analysis", "source_analysis", ["plan"])]:
            self.w.issue(key, stage, depends=deps)
            self.finish(key, {"summary": "study fixture", "evidence": deps})
        self.w.issue("review", "evidence_review", depends=["analysis"])
        with self.assertRaises(ValueError):
            self.w.claim("review", "worker-analysis")
        self.finish("review", {"summary": "not enough source support", "evidence": ["analysis"],
                               "verdict": "Revise"})
        self.w.issue("draft-too-soon", "draft", depends=["review"])
        with self.assertRaises(ValueError):
            self.w.claim("draft-too-soon", "writer")
        self.w.issue("analysis2", "source_analysis", depends=["plan", "review"])
        self.finish("analysis2", {"summary": "bounded claim", "evidence": ["plan", "review"]})
        self.w.issue("review2", "evidence_review", depends=["analysis2"])
        self.finish("review2", {"summary": "Limited evidence", "verdict": "Limited",
                                "evidence": ["analysis2"]})
        self.w.issue("draft", "draft", depends=["review2"])
        self.finish("draft", {"summary": "Describe evidence limits.", "evidence": ["review2"]})
        self.w.issue("peer", "peer_review", depends=["draft"])
        self.w.claim("peer", "reviewer")
        with self.assertRaises(ValueError):
            self.w.submit("peer", "reviewer", {"summary": "typo", "verdict": "accepted",
                                              "evidence": ["draft"]})
        self.w.issue("limited", "negative_report", depends=["review2"])
        self.finish("limited", {"summary": "remaining gap", "evidence": ["review2"]})

    def test_unblock_must_address_a_real_blocker(self):
        with self.assertRaises(ValueError):
            self.w.issue("wrong", "unblock", depends=["l"])
        self.w.issue("blocked", "limitations")
        self.finish("blocked", {"summary": "We need a data dictionary", "evidence": [],
                                "blocking_reason": "missing data dictionary"})
        self.w.issue("resumed", "unblock", depends=["blocked"])
        self.assertEqual(self.w.get("resumed")["role"], "limitation_verifier")
        self.finish("resumed", {"summary": "Dictionary supplied; verified", "evidence": ["blocked"],
                                "resolution": "provided dictionary", "artifacts": ["study.txt"]})
        self.assertEqual(self.w.get("blocked")["status"], "queued")

    def test_secondary_metric_mean_constraint_downgrades_good(self):
        metrics = {"latency": {"direction": "minimize", "unit": "ms", "max_mean": 6},
                   "quality": {"direction": "maximize", "unit": "points", "min_mean": 11}}
        self.protocol(metrics=metrics)
        self.setup_pair()
        self.finish("b", self.raw("b", "default", [10,6]))
        self.finish("c", self.raw("c", "cache", [8,4]))
        c = self.w.compare("j")
        self.assertEqual(c["delta"], 2)
        self.assertEqual(c["expected_verdict"], "Engineer")
        self.assertEqual(c["constraint_violations"], [
            {"metric": "quality", "bound": "min_mean", "limit": 11, "observed": 10.0}
        ])  # latency mean equals the inclusive upper bound, which passes.
        with self.assertRaises(ValueError):
            self.finish("j", {"verdict":"Good", "evidence":["b","c"], "reason":"ignores quality"})
