"""Application-level contract tests. All topic data here are test fixtures."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workflow import Ledger, research


class TopicStudyTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name)
        self.spec = {
            "question": "Does a different scheduler reduce queueing delay for a fixed workload?",
            "hypothesis": "Batching reduces the arithmetic mean delay per observed job.",
            "design": "Pair job IDs across all three schedulers on one archived workload.",
            "baseline": "fifo", "candidates": ["batch-small", "batch-large"],
            "metrics": {"queue_ms": {"direction": "minimize", "unit": "ms"},
                        "quality": {"direction": "maximize", "unit": "points"}},
            "primary_metric": "queue_ms", "good_delta": 2.0, "bad_delta": -2.0,
        }
        (self.run / "design.txt").write_text("Immutable study fixture.", encoding="utf-8")

    def start(self, **options):
        return research.start(self.run, self.spec["question"], materials=["design.txt"], **options)

    def task(self, key):
        # Every call reopens the persisted project, independent of the last session.
        return Ledger(self.run).get(key)

    def note(self, key, *, artifact=False, **fields):
        w = Ledger(self.run)
        worker = "fixture-" + key
        w.claim(key, worker)
        artifacts = []
        if artifact:
            relative = "notes/" + key + ".md"
            absolute = self.run / relative
            absolute.parent.mkdir(exist_ok=True)
            absolute.write_text("Fixture artifact for " + key, encoding="utf-8")
            artifacts.append(relative)
        research.submit_note(self.run, key, worker, "Result of " + key,
                             artifacts=artifacts, **fields)

    def next(self, *expected):
        state = research.advance(self.run)
        self.assertEqual(state["status"], "dispatch", state)
        self.assertEqual(set(state["tasks"]), set(expected), state)
        return state

    def intake(self, **options):
        self.start(**options)
        for key in ("scope", "verify", "hypotheses", "novelty"):
            self.next(key)
            self.note(key, artifact=True)
        self.assertEqual(research.advance(self.run)["status"], "needs_protocol")

    def protocol(self, number=1, **extras):
        return research.freeze_protocol(self.run, self.spec | extras,
                                        files=["design.txt"], round_number=number)

    def measurement(self, key, values):
        w = Ledger(self.run)
        w.claim(key, key + "-engineer")
        raw = self.run / (key + ".json")
        rows = [{"unit": f"job-{j}", "metrics": {"queue_ms": v, "quality": q}}
                for j, (v, q) in enumerate(values)]
        raw.write_text(json.dumps(rows), encoding="utf-8")
        research.submit_measurement(self.run, key, key + "-engineer", raw.name)

    def judge(self, key, expected):
        w = Ledger(self.run)
        w.claim(key, key + "-critic")
        c = w.compare(key)
        self.assertEqual(c["expected_verdict"], expected)
        w.submit(key, key + "-critic", {"reason": "Checked the signed paired difference",
                                        "verdict": expected, "evidence": c["evidence"]})
        w.export()
        return c

    def trials(self, number=1, passes=True):
        prefix = f"r{number}-"
        b, c1, c2 = [prefix + s for s in ("baseline", "candidate-1", "candidate-2")]
        j1, j2 = [prefix + s for s in ("judge-1", "judge-2")]
        self.next(b, c1, c2)
        self.measurement(b, [(9, 1), (11, 5)])
        self.measurement(c1, [(6, 2), (8, 6)] if passes else [(10, 1), (11, 5)])
        self.measurement(c2, [(2, 2), (4, 4)] if passes else [(12, 1), (15, 5)])
        self.next(j1, j2)
        first = self.judge(j1, "Good" if passes else "Engineer")
        second = self.judge(j2, "Good" if passes else "Bad")
        self.assertEqual(first["baseline_metrics"], {"queue_ms": 10, "quality": 3})
        self.assertEqual(second["direction"], "minimize")

    def full(self, idx):
        base = f"r1-judge-{idx}-full"
        w = Ledger(self.run)
        task = w.claim(base, "full-engineer-" + str(idx))
        relative = base + ".json"
        obj = {"queue_ms": {"baseline": 11, "candidate": 11-2*idx},
               "quality": {"baseline": 3, "candidate": 4}}
        data = json.dumps(obj).encode("utf-8")
        (self.run / relative).write_bytes(data)
        research.submit_note(self.run, base, task["worker"], "Full development workload",
                             artifacts=[relative], metrics=obj, model=task["model"],
                             split="full_development", split_sha256=sha256(b"full workload").hexdigest(),
                             benchmark="full workload", development_units=["full-1", "full-2"])

    def test_topic_to_full_benchmark_ablation_rebuttal_and_audit(self):
        self.intake(max_rounds=1, max_candidates=2, review_rounds=2)
        # Same registration and inputs preserve already completed work across sessions.
        again = self.start(max_rounds=1, max_candidates=2, review_rounds=2)
        self.assertEqual(again.get("scope")["attempt"], 1)
        self.protocol(full_benchmark="full workload")
        self.trials()
        self.next("r1-judge-1-full", "r1-judge-2-full")
        self.full(1)
        self.full(2)
        reviews = ["r1-judge-1-full-review", "r1-judge-2-full-review"]
        self.next(*reviews)
        for name in reviews:
            self.note(name, verdict="Good")
        self.next("r1-selection")
        self.assertEqual(set(self.task("r1-selection")["depends"]), set(reviews))
        self.note("r1-selection", selected_review=reviews[1], artifact=True)
        for key, fields in [
            ("r1-ablation-plan", {}), ("r1-ablation-run", {}),
            ("r1-ablation-review", {"verdict": "Good"}), ("r1-draft", {}),
            ("r1-peer-1", {"verdict": "Revise"}), ("r1-rebuttal-1", {"needs_experiment": True}),
            ("r1-supplement-1", {}), ("r1-revision-1", {}),
            ("r1-peer-2", {"verdict": "Accept"}), ("r1-meta", {"verdict": "Accept"}),
            ("r1-audit", {"verdict": "Pass"})
        ]:
            self.next(key)
            self.note(key, artifact=True, **fields)
        complete = research.advance(self.run)
        self.assertEqual(complete["status"], "complete")
        self.assertEqual(complete["audit"], "r1-audit")
        self.assertEqual(complete["report_artifacts"], ["notes/r1-revision-1.md"])
        self.assertEqual(complete, research.advance(self.run))
        self.assertTrue((self.run / complete["report_artifacts"][0]).is_file())

    def test_unsuccessful_evolution_then_budget_conclusion(self):
        self.intake(max_rounds=2, max_candidates=2)
        self.protocol()
        self.trials(passes=False)
        self.next("r1-evolve")
        self.note("r1-evolve", artifact=True)
        self.assertEqual(research.advance(self.run)["round"], 2)
        self.protocol(number=2)
        self.trials(number=2, passes=False)
        self.next("conclusion")
        self.note("conclusion", artifact=True)
        final = research.advance(self.run)
        self.assertEqual(final["status"], "concluded_with_limits")
        self.assertTrue((self.run / final["report_artifacts"][0]).is_file())
        with self.assertRaises(ValueError):
            self.protocol(number=3)

    def test_blocked_and_reopen(self):
        self.start()
        self.next("scope")
        self.note("scope", blocking_reason="The named source dataset needs user-provided access.")
        blocked = research.advance(self.run)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["task"], "scope")
        self.assertEqual(blocked, research.advance(self.run))

    def test_execution_error_is_distinct_from_a_failed_hypothesis(self):
        self.intake(max_candidates=2)
        self.protocol()
        self.next("r1-baseline", "r1-candidate-1", "r1-candidate-2")
        for name in ("r1-baseline", "r1-candidate-1", "r1-candidate-2"):
            w = Ledger(self.run)
            w.claim(name, name + "-first-attempt")
            w.fail(name, name + "-first-attempt", "interrupted process")
        self.assertEqual(research.advance(self.run)["status"], "execution_error")
        w.retry("r1-baseline", "worker available")
        self.next("r1-baseline")

    def test_evidence_study_revises_the_analysis_and_checks_report_integrity(self):
        self.intake(max_rounds=2, review_rounds=1)
        research.freeze_evidence_plan(self.run, "Which claims are in the fixture?",
                                      "Check each claim against its source location.")
        self.next("analysis-1")
        self.note("analysis-1", sources=["design.txt"], artifact=True)
        self.next("evidence-review-1")
        self.note("evidence-review-1", verdict="Revise", artifact=True)
        self.next("analysis-2")
        self.note("analysis-2", derivation="A smaller supported claim.", artifact=True)
        self.next("evidence-review-2")
        self.note("evidence-review-2", verdict="Limited", artifact=True)
        # Read stage and dependency labels at runtime; source-mode may namespace publication by round.
        for stage, fields in [("draft", {}), ("peer_review", {"verdict": "Accept"}),
                              ("meta_review", {"verdict": "Accept"}), ("audit", {"verdict": "Pass"})]:
            pending = research.advance(self.run)
            self.assertEqual(pending["status"], "dispatch")
            key, = pending["tasks"]
            self.assertEqual(self.task(key)["stage"], stage)
            self.note(key, artifact=True, **fields)
        final = research.advance(self.run)
        self.assertEqual(final["status"], "complete")
        (self.run / final["report_artifacts"][0]).write_text("replaced", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed evidence"):
            research.advance(self.run)

    def test_resume_with_new_evidence(self):
        self.start()
        self.note("scope", blocking_reason="The data description is missing.")
        self.assertEqual(research.advance(self.run)["status"], "blocked")
        with self.assertRaises(ValueError):
            research.resolve_block(self.run, "scope", "verifier", "now available")
        resumed = research.resolve_block(self.run, "scope", "verifier", "dictionary received",
                                         artifacts=["design.txt"])
        self.assertEqual(resumed["status"], "dispatch")
        self.assertEqual(resumed["tasks"], ["scope"])
        without_outcome = self.task("scope")
        self.assertEqual(without_outcome["status"], "queued")
        self.assertIsNone(without_outcome["result"])
        self.assertFalse((self.run / "tasks/scope/result.json").exists())
        same = research.resolve_block(self.run, "scope", "verifier", "dictionary received",
                                      artifacts=["design.txt"])
        self.assertEqual(same, resumed)
        w = Ledger(self.run)
        history = [e for e in w.snapshot()["events"] if e["action"] == "reopen_blocked"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["detail"]["previous_result"]["blocking_reason"],
                         "The data description is missing.")
        with self.assertRaises(ValueError):
            w.claim("scope", "fixture-scope")  # stale worker from the blocked attempt
        with self.assertRaises(ValueError):
            w.claim("verify", "too-early")
        w.claim("scope", "fresh-scope")
        research.submit_note(self.run, "scope", "fresh-scope", "Reviewed the supplied dictionary.",
                             artifacts=["design.txt"])
        self.next("verify")

    def test_source_meta_refinement_concludes_with_limits(self):
        self.check_source_negative("meta_review")

    def test_source_audit_failure_concludes_with_limits(self):
        self.check_source_negative("audit")

    def check_source_negative(self, failure_stage):
        self.intake(max_rounds=2)
        research.freeze_evidence_plan(self.run, "What does the fixture justify?",
                                      "Trace claims to named source locations.")
        stages = [("source_analysis", {"sources": ["design.txt"]}),
                  ("evidence_review", {"verdict": "Supported"}), ("draft", {}),
                  ("peer_review", {"verdict": "Accept"}),
                  ("meta_review", {"verdict": "Refine" if failure_stage == "meta_review" else "Accept"})]
        if failure_stage == "audit":
            stages.append(("audit", {"verdict": "Fail"}))
        for stage, fields in stages:
            pending = research.advance(self.run)
            key, = pending["tasks"]
            self.assertEqual(self.task(key)["stage"], stage)
            self.note(key, artifact=True, **fields)
        self.next("conclusion")
        dependency, = self.task("conclusion")["depends"]
        self.assertEqual(self.task(dependency)["stage"], failure_stage)
        self.note("conclusion", artifact=True)
        self.assertEqual(research.advance(self.run)["status"], "concluded_with_limits")

    def test_source_analysis_blocker_reopens_and_delivers_missing_artifact(self):
        self.intake()
        research.freeze_evidence_plan(self.run, "What does the fixture document?",
                                      "Follow source citations")
        self.next("analysis-1")
        self.note("analysis-1", blocking_reason="Missing source for the claim.")
        w = Ledger(self.run)
        w.issue("manual-review", "evidence_review", depends=["analysis-1"])
        with self.assertRaisesRegex(ValueError, "blocked"):
            w.claim("manual-review", "independent-reviewer")
        self.assertEqual(research.advance(self.run)["status"], "blocked")
        task = research.resolve_block(self.run, "analysis-1", "verifier", "source obtained",
                                      artifacts=["design.txt"])
        self.assertEqual(task["tasks"], ["analysis-1"])
        w.claim("analysis-1", "new-analyst")
        research.submit_note(self.run, "analysis-1", "new-analyst", "Second missing source clarified.",
                             blocking_reason="Need a second source to disambiguate.")
        old = research.resolve_block(self.run, "analysis-1", "verifier", "source obtained",
                                     artifacts=["design.txt"])
        self.assertEqual(old["status"], "blocked")  # replay must not resolve a *new* blocker
        research.resolve_block(self.run, "analysis-1", "verifier-2", "Source table amended",
                               sources=["source registry row 2"], attempt=2)
        w.claim("analysis-1", "final-analyst")
        research.submit_note(self.run, "analysis-1", "final-analyst", "Analysis completed",
                             sources=["design.txt"], artifacts=["design.txt"])
        self.assertEqual(self.task("analysis-1")["attempt"], 3)
        self.assertEqual(self.task("analysis-1")["result"]["artifacts"], ["design.txt"])
        self.assertEqual(w.claim("manual-review", "independent-reviewer")["status"], "running")
