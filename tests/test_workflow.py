from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workflow import Ledger


def outcome(model, correct, split="validation", offset=0):
    total = 100
    return {
        "model": model, "split": split, "accuracy": correct / total,
        "correct": correct, "total": total,
        "data_sha256": "a" * 64, "protocol_sha256": "b" * 64,
        "code_sha256": "c" * 64, "split_sha256": ("d" if split == "test" else "e") * 64,
        "predictions": [{"row_id": i + offset, "y_true": 0, "y_pred": int(i >= correct)}
                        for i in range(total)],
    }


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.w = Ledger(self.folder.name)
        self.w.configure(protocol_sha256="b" * 64)
        self.w.issue("b", "baseline", model="raw")
        self.w.issue("c", "candidate", model="scaled")
        self.w.issue("judge", "critique", depends=["b", "c"])

    def finish(self, key, result):
        worker = f"worker-{key}"
        self.w.claim(key, worker)
        return self.w.submit(key, worker, result)

    def complete_judge(self, score):
        self.finish("b", outcome("raw", 60))
        self.finish("c", outcome("scaled", score))
        verdict = self.w.compare("judge")["expected_verdict"]
        self.finish("judge", {"verdict": verdict, "evidence": ["b", "c"], "reason": "test"})
        return verdict

    def test_holdout_gate_and_diagnostics(self):
        with self.assertRaises(ValueError):
            self.w.issue("test", "holdout", model="scaled", depends=["judge"])
        self.assertEqual(self.complete_judge(63), "Good")
        with self.assertRaises(ValueError):
            self.w.issue("test", "holdout", model="raw", depends=["judge"])
        self.w.issue("test", "holdout", model="scaled", depends=["judge"])
        self.w.claim("test", "final-run")
        with self.assertRaises(ValueError):
            self.w.submit("test", "final-run", outcome("scaled", 64, "test"))
        self.w.submit("test", "final-run", outcome("scaled", 64, "test", 100))
        with self.assertRaises(ValueError):
            self.w.issue("test-again", "holdout", model="scaled", depends=["judge"])
        with self.assertRaises(ValueError):
            self.w.issue("tune-after-test", "candidate", model="scaled")
        self.w.issue("ablation", "ablation_plan", depends=["judge", "test"])
        self.assertEqual(self.w.get("ablation")["role"], "ablation_planner")
        self.w.export()
        state = json.loads((Path(self.folder.name) / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state, Ledger(self.folder.name).snapshot())

    def test_zero_gain_needs_engineering(self):
        self.assertEqual(self.complete_judge(60), "Engineer")
        with self.assertRaises(ValueError):
            self.w.issue("test", "holdout", model="scaled", depends=["judge"])

    def test_negative_threshold(self):
        self.assertEqual(self.complete_judge(57), "Bad")

    def test_idempotent_tasks_and_worker_failure(self):
        original = self.w.get("b")
        self.assertEqual(self.w.issue("b", "baseline", model="raw"), original)
        with self.assertRaises(ValueError):
            self.w.issue("b", "candidate", model="raw")
        self.w.claim("b", "worker-1")
        self.w.fail("b", "worker-1", "simulated OOM")
        self.assertEqual(self.w.get("b")["status"], "execution_error")
        with self.assertRaises(ValueError):
            self.w.claim("judge", "reviewer")
        self.w.retry("b", "more RAM")
        self.w.claim("b", "worker-2")
        with self.assertRaises(ValueError):
            self.w.submit("b", "worker-1", outcome("raw", 50))
        expected = self.w.submit("b", "worker-2", outcome("raw", 50))
        self.assertEqual(self.w.submit("b", "worker-2", outcome("raw", 50)), expected)
        with self.assertRaises(ValueError):
            self.w.submit("b", "worker-2", outcome("raw", 49))

    def test_concurrent_claims_and_mismatched_outputs(self):
        def compete(worker):
            try:
                Ledger(self.folder.name).claim("b", worker)
                return worker
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            winners = [w for w in pool.map(compete, ["one", "two"]) if w]
        self.assertEqual(len(winners), 1)
        worker, = winners
        for problem in [{"model": "scaled"}, {"split": "test"}, {"accuracy": 0.99},
                        {"protocol_sha256": "a" * 64}, {"total": 99}]:
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                self.w.submit("b", worker, outcome("raw", 60) | problem)
        self.w.submit("b", worker, outcome("raw", 60))
        self.finish("c", outcome("scaled", 75) | {"split_sha256": "0" * 64})
        with self.assertRaises(ValueError):
            self.w.compare("judge")

    def test_registered_asymmetric_margins(self):
        for good, bad in [(0, -0.03), (2, -0.03), (0.03, True), (0.03, 0)]:
            with self.assertRaises(ValueError):
                self.w.issue("invalid", "critique", depends=["b", "c"],
                             inputs={"good_delta": good, "bad_delta": bad})
        self.w.issue("alternate", "critique", depends=["b", "c"],
                     inputs={"good_delta": 0.10, "bad_delta": -0.05})
        self.finish("b", outcome("raw", 50))
        self.finish("c", outcome("scaled", 54))
        self.assertEqual(self.w.compare("judge")["expected_verdict"], "Good")
        self.assertEqual(self.w.compare("alternate")["expected_verdict"], "Engineer")

    def test_refinement_and_independent_audit(self):
        self.complete_judge(64)

        def extension(key, stage, deps, verdict=None):
            self.w.issue(key, stage, depends=deps)
            payload = {"summary": "fixture", "evidence": deps}
            if verdict:
                payload["verdict"] = verdict
            self.finish(key, payload)

        extension("plan", "ablation_plan", ["judge"])
        extension("ablate", "ablation_run", ["plan"])
        extension("needs-refine", "ablation_review", ["ablate"], "Refine")
        self.w.issue("draft-early", "draft", depends=["needs-refine"])
        with self.assertRaises(ValueError):
            self.w.claim("draft-early", "author")
        extension("ok", "ablation_review", ["ablate"], "Good")
        self.w.issue("unneeded", "refinement", depends=["ok"])
        with self.assertRaises(ValueError):
            self.w.claim("unneeded", "engineer")
        extension("draft", "draft", ["ok"])
        extension("peer", "peer_review", ["draft"])
        extension("meta", "meta_review", ["peer", "draft"], "Accept")
        self.w.issue("audit", "audit", depends=["meta"])
        with self.assertRaises(ValueError):
            self.w.claim("audit", "worker-draft")
        self.w.claim("audit", "independent")

    def test_full_development_then_holdout(self):
        self.complete_judge(67)
        directions = {"accuracy": "maximize", "seconds": "minimize"}
        self.w.issue("full", "full_evaluation", model="scaled", depends=["judge"],
                     inputs={"benchmark": "dev-v1", "metric_directions": directions})
        self.w.claim("full", "full-engineer")
        raw = Path(self.folder.name) / "full-metrics.json"
        raw.write_text('{"version":1}', encoding="utf-8")
        measured = {"model": "scaled", "split": "full_development", "split_sha256": "e" * 64,
                    "benchmark": "dev-v1", "metrics": {
                        "accuracy": {"baseline": .62, "candidate": .72},
                        "seconds": {"baseline": 4, "candidate": 3}},
                    "artifacts": [raw.name], "evidence": ["judge"], "summary": "measurements"}
        for override in [{"split": "test"}, {"artifacts": []}, {"artifacts": ["missing.json"]},
                         {"metrics": {}}, {"model": "other"}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.w.submit("full", "full-engineer", measured | override)
        self.w.submit("full", "full-engineer", measured)
        self.w.issue("full-review", "full_review", depends=["full"])
        with self.assertRaises(ValueError):
            self.w.claim("full-review", "full-engineer")
        self.finish("full-review", {"verdict": "Good", "summary": "both improved", "evidence": ["full"]})
        with self.assertRaises(ValueError):
            self.w.issue("test", "holdout", depends=["judge"], model="scaled")
        self.w.issue("winner", "selection", depends=["full-review"])
        self.w.claim("winner", "selector")
        choice = {"summary": "best candidate", "evidence": ["full-review"]}
        with self.assertRaises(ValueError):
            self.w.submit("winner", "selector", choice | {"selected_review": "foreign"})
        self.w.submit("winner", "selector", choice | {"selected_review": "full-review"})
        self.w.issue("test", "holdout", depends=["winner"], model="scaled")
        self.finish("test", outcome("scaled", 70, "test", 100))
        for key, stage, deps, model, inputs in [
                ("full2", "full_evaluation", ["judge"], "scaled",
                 {"benchmark": "dev", "metric_directions": directions}),
                ("review2", "full_review", ["full"], None, {}),
                ("selection2", "selection", ["full-review"], None, {}),
                ("evolve2", "evolution", ["full-review"], None, {})]:
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                self.w.issue(key, stage, depends=deps, model=model, inputs=inputs)
        self.w.issue("plan", "ablation_plan", depends=["winner"])
        self.w.claim("plan", "planner")
        receipt = {"summary": "diagnostic on dev", "evidence": ["winner"]}
        with self.assertRaises(ValueError):
            self.w.submit("plan", "planner", receipt)
        self.w.submit("plan", "planner", receipt | {"mode": "diagnostic"})
        self.w.issue("run", "ablation_run", depends=["plan"])
        self.w.claim("run", "ablation-engineer")
        receipt = {"summary": "remove scaling", "evidence": ["plan"], "mode": "diagnostic"}
        with self.assertRaises(ValueError):
            self.w.submit("run", "ablation-engineer", receipt | {"split": "test"})
        self.w.submit("run", "ablation-engineer", receipt | {"split": "full_development"})
        self.w.issue("analyze", "ablation_review", depends=["run"])
        self.finish("analyze", {"summary": "change method", "evidence": ["run"], "mode": "diagnostic",
                                "verdict": "Refine"})
        with self.assertRaises(ValueError):
            self.w.issue("amend", "refinement", depends=["analyze"])

    def test_failed_subset_cannot_enter_full(self):
        self.complete_judge(50)
        self.w.issue("full", "full_evaluation", depends=["judge"], model="scaled",
                     inputs={"benchmark": "dev", "metric_directions": {"accuracy": "maximize"}})
        with self.assertRaises(ValueError):
            self.w.claim("full", "engineer")
