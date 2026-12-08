"""Portable, transactional research task ledger for native agent hand-offs."""
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
import json
import math
import os
import re
import sqlite3
import tempfile
import time

from . import measurements


# Every listed group requires at least one completed input from that group.
# Loops use fresh task IDs; previous attempts and findings stay addressable.
EXTENSIONS = {
    "ablation_plan": ({"critique", "selection", "refinement"},),
    "ablation_run": ({"ablation_plan"},),
    "ablation_review": ({"ablation_run"},),
    "refinement": ({"ablation_review", "meta_review"},),
    "draft": ({"ablation_review", "evidence_review"},),
    "peer_review": ({"draft", "revision"},),
    "rebuttal_plan": ({"peer_review"},),
    "supplementary_run": ({"rebuttal_plan"},),
    "revision": ({"rebuttal_plan", "supplementary_run"},),
    "meta_review": ({"peer_review"}, {"draft", "revision"}),
    "audit": ({"meta_review"},),
    "limitations": (),
    "verify_limitations": ({"limitations"},),
    "hypothesis": ({"verify_limitations"},),
    "novelty": ({"hypothesis"},),
    "evolution": ({"critique", "full_review"},),
    "selection": ({"critique", "full_review"},),
    "protocol": ({"novelty", "evolution"},),
    "evidence_protocol": ({"novelty"},),
    "source_analysis": ({"evidence_protocol"},),
    "evidence_review": ({"source_analysis"},),
    "unblock": (),
    "negative_report": ({"critique", "full_review", "peer_review", "meta_review", "audit",
                          "protocol", "novelty", "evolution", "ablation_review", "baseline",
                          "candidate", "full_evaluation", "holdout", "evidence_review"},),
    "full_evaluation": ({"critique"},),
    "full_review": ({"full_evaluation"},),
}
ROLES = {
    "baseline": "experiment_engineer", "candidate": "experiment_engineer",
    "holdout": "experiment_engineer", "critique": "experiment_critic",
    "protocol": "hypothesis_generator", "negative_report": "writer",
    "evidence_protocol": "hypothesis_generator", "source_analysis": "limitation_extractor",
    "evidence_review": "experiment_critic", "unblock": "limitation_verifier",
    "full_evaluation": "experiment_engineer", "full_review": "experiment_critic",
    "limitations": "limitation_extractor", "verify_limitations": "limitation_verifier",
    "hypothesis": "hypothesis_generator", "novelty": "novelty_checker",
    "evolution": "hypothesis_evolver", "selection": "selector",
    "ablation_plan": "ablation_planner", "ablation_run": "experiment_engineer",
    "ablation_review": "ablation_critic", "refinement": "experiment_engineer",
    "draft": "writer", "peer_review": "peer_reviewer", "rebuttal_plan": "rebuttal_planner",
    "supplementary_run": "experiment_engineer", "revision": "writer",
    "meta_review": "meta_reviewer", "audit": "integrity_auditor",
}
EXPERIMENTS = {"baseline", "candidate", "holdout"}
TUNING = {"baseline", "candidate", "critique", "full_evaluation", "full_review",
          "selection", "evolution", "refinement", "protocol"}
HASHES = ("data_sha256", "code_sha256", "protocol_sha256", "split_sha256")
FIELDS = ("depends", "inputs", "result", "error")


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def margins(inputs):
    good = inputs.get("good_delta", 0.03)
    bad = inputs.get("bad_delta", -0.03)
    require(type(good) in (float, int) and 0 < good <= 1, "good_delta must be in (0, 1]")
    require(type(bad) in (float, int) and -1 <= bad < 0, "bad_delta must be in [-1, 0)")
    return Fraction(str(good)), Fraction(str(bad))


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    try:
        if path.read_bytes() == content:
            return
    except FileNotFoundError:
        pass
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(content)
        except BaseException:
            temp.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        # Windows scanners and readers may briefly hold a completed file open.
        for attempt in range(5):
            try:
                os.replace(temp_path, path)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 4:
                    raise
                time.sleep(0.025 * (2 ** attempt))
    finally:
        temp_path.unlink(missing_ok=True)


class Ledger:
    """One directory per research run. SQLite is canonical; JSON is a readable export."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db_path = self.directory / "ledger.sqlite3"
        with self._tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS config (k TEXT PRIMARY KEY,v TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,stage TEXT NOT NULL,model TEXT,split TEXT,
                depends TEXT NOT NULL,inputs TEXT NOT NULL,status TEXT NOT NULL,
                worker TEXT,result TEXT,error TEXT,attempt INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY, at TEXT NOT NULL,task TEXT,action TEXT NOT NULL,
                detail TEXT NOT NULL
            )""")

    @contextmanager
    def _tx(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _event(self, db, task, action, detail):
        db.execute("INSERT INTO events(at,task,action,detail) VALUES(?,?,?,?)",
                   (now(), task, action, packed(detail)))

    def configure(self, **hashes):
        """Pin hashes before any task starts. Identical repeats are safe."""
        require(hashes and set(hashes) <= set(HASHES[:3]), "unknown or empty protocol pins")
        with self._tx() as db:
            for k, v in hashes.items():
                require(isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v),
                        "expected lower-case SHA-256")
                old = db.execute("SELECT v FROM config WHERE k=?", (k,)).fetchone()
                if old:
                    require(v == old["v"], f"{k} already pinned")
                    continue
                require(not db.execute("SELECT 1 FROM tasks WHERE attempt>0").fetchone(),
                        "pin protocol before any execution")
                db.execute("INSERT INTO config VALUES (?,?)", (k, v))
                self._event(db, None, "pin", {k: v})

    def _task(self, db, key):
        row = db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
        require(row is not None, f"unknown task: {key}")
        task = dict(row)
        for name in FIELDS:
            if task[name] is not None:
                task[name] = json.loads(task[name])
        task["role"] = ROLES[task["stage"]]
        return task

    def get(self, key):
        with self._tx() as db:
            return self._task(db, key)

    def issue(self, key, stage, *, model=None, depends=(), inputs=None):
        require(isinstance(key, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", key),
                "task ID must be a portable lowercase slug")
        require(stage in ROLES, f"unsupported stage: {stage}")
        require(isinstance(depends, (list, tuple)) and len(set(depends)) == len(depends),
                "expected distinct task IDs")
        inputs = {} if inputs is None else inputs
        require(isinstance(inputs, dict), "inputs must be a JSON object")
        require(stage not in EXPERIMENTS or isinstance(model, str) and model.strip(),
                "experiment needs a model")
        split = {"baseline": "validation", "candidate": "validation",
                 "holdout": "test", "full_evaluation": "full_development"}.get(stage)
        spec = (key, stage, model, split, packed(list(depends)), packed(inputs))
        with self._tx() as db:
            old = db.execute("SELECT id,stage,model,split,depends,inputs FROM tasks WHERE id=?",
                             (key,)).fetchone()
            if old is not None:
                require(tuple(old) == spec, "task ID reused with different specification")
                return self._task(db, key)
            parents = [self._task(db, dep) for dep in depends]
            stages = [parent["stage"] for parent in parents]
            if stage == "unblock":
                require(len(parents) == 1 and parents[0]["status"] == "done"
                        and parents[0]["result"].get("blocking_reason"),
                        "unblock requires a completed task with a recorded blocker")
                require(inputs.get("blocked_attempt", parents[0]["attempt"]) == parents[0]["attempt"],
                        "task attempt changed")
                other = db.execute("SELECT 1 FROM tasks WHERE stage='unblock' AND depends=? "
                                   "AND status IN ('queued','running')", (packed(list(depends)),)).fetchone()
                require(not other, "this task already has a pending resolution")
            if stage == "protocol":
                measurements.validate_protocol(self.directory, inputs.get("study_protocol"))
                for prior in db.execute("SELECT id FROM tasks WHERE stage IN ('baseline','candidate')"):
                    require(self._study(db, self._task(db, prior["id"])) is not None,
                            "start a separate run for a preregistered study")
            if stage in {"baseline", "candidate"} and self._has_protocol(db):
                require(stages == ["protocol"] and parents[0]["status"] == "done"
                        and not parents[0]["result"].get("blocking_reason"),
                        "study experiments depend directly on one completed protocol")
                spec_data = parents[0]["inputs"]["study_protocol"]
                allowed = [spec_data["baseline"]] if stage == "baseline" else spec_data["candidates"]
                require(model in allowed, "model not registered for this task")
            if stage == "critique":
                require(sorted(stages) == ["baseline", "candidate"],
                        "critique needs exactly one baseline and one candidate")
                study = self._same_study(db, *parents)
                if study is None:
                    margins(inputs)
                else:
                    require(not {"good_delta", "bad_delta"}.intersection(inputs),
                            "study decision thresholds are set by the registered protocol")
            if stage == "full_evaluation":
                require(stages == ["critique"] and isinstance(model, str) and model.strip(),
                        "full development evaluation needs one subset decision and candidate model")
                require(isinstance(inputs.get("benchmark"), str) and inputs["benchmark"].strip(),
                        "register a development benchmark")
                directions = inputs.get("metric_directions")
                require(isinstance(directions, dict) and directions and
                        all(isinstance(k, str) and k.strip() and v in ("maximize", "minimize")
                            for k, v in directions.items()), "register each development metric direction")
            if stage == "full_review":
                require(stages == ["full_evaluation"], "full review needs one development result")
            if stage == "selection":
                require(set(stages) in ({"critique"}, {"full_review"}),
                        "select among decisions at the same evaluation stage")
            if stage in TUNING or stage == "holdout":
                require(not db.execute("SELECT 1 FROM tasks WHERE stage='holdout'").fetchone(),
                        "candidate is frozen: no further tuning or holdout tasks in this run")
            if stage == "holdout":
                require(len(parents) == 1 and parents[0]["status"] == "done"
                        and not parents[0]["result"].get("blocking_reason"),
                        "holdout needs one completed decision")
                decision = self._freeze_decision(db, parents[0])
                comp = self._comparison(db, decision)
                require(comp["candidate_model"] == model, "holdout model differs from frozen candidate")
                outstanding = db.execute(
                    "SELECT stage FROM tasks WHERE status IN ('queued', 'running')"
                )
                require(not any(row["stage"] in TUNING for row in outstanding),
                        "settle outstanding development tasks before freeze")
            for group in EXTENSIONS.get(stage, ()):
                require(group.intersection(stages), f"{stage} needs a prior task in {sorted(group)}")
            db.execute("""INSERT INTO tasks(id,stage,model,split,depends,inputs,status)
                        VALUES(?,?,?,?,?,?,'queued')""", spec)
            self._event(db, key, "issue", {"role": ROLES[stage], "depends": list(depends)})
            return self._task(db, key)

    def _has_protocol(self, db):
        return db.execute("SELECT 1 FROM tasks WHERE stage='protocol'").fetchone() is not None

    def _study(self, db, task):
        """Resolve protocol by lineage. Legacy classification jobs have no protocol task."""
        if task["stage"] == "holdout":
            decision = self._freeze_decision(db, self._task(db, task["depends"][0]))
            task = self._task(db, decision["depends"][0])
        if task["stage"] not in {"baseline", "candidate"} or len(task["depends"]) != 1:
            return None
        upstream = self._task(db, task["depends"][0])
        return upstream if upstream["stage"] == "protocol" else None

    def _same_study(self, db, first, second):
        p, q = self._study(db, first), self._study(db, second)
        require((p is None and q is None) or (p and q and p["id"] == q["id"]),
                "both models must use the same registered protocol")
        return p

    def _freeze_decision(self, db, parent):
        """Resolve the selected full review back to its subset experiment evidence."""
        has_full = db.execute("SELECT 1 FROM tasks WHERE stage='full_evaluation'").fetchone()
        if has_full:
            require(parent["stage"] == "selection", "full pathway needs a completed selection")
            selected = parent["result"].get("selected_review")
            require(selected in parent["depends"], "selection must identify the winning full_review")
            review = self._task(db, selected)
            require(review["stage"] == "full_review" and review["result"]["verdict"] == "Good",
                    "select a successful full development review")
            evaluation = self._task(db, review["depends"][0])
            parent = self._task(db, evaluation["depends"][0])
        require(parent["stage"] == "critique" and parent["result"]["verdict"] == "Good",
                "holdout needs a completed Good validation decision")
        return parent

    def _authors(self, db, keys):
        seen = set()
        authors = set()
        pending = list(keys)
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            t = self._task(db, key)
            authors.add(t["worker"])
            pending.extend(t["depends"])
        return authors

    def claim(self, key, worker):
        require(isinstance(worker, str) and worker.strip(), "worker ID required")
        with self._tx() as db:
            t = self._task(db, key)
            if t["status"] == "running" and t["worker"] == worker:
                return t
            require(t["status"] == "queued", "task is not available")
            prior_claims = db.execute(
                "SELECT detail FROM events WHERE task=? AND action='claim'", (key,)
            )
            require(all(json.loads(r["detail"])["worker"] != worker for r in prior_claims),
                    "use a fresh worker ID on retry so stale results cannot be submitted")
            if t["stage"] == "audit":
                require(worker not in self._authors(db, t["depends"]),
                        "auditor must be independent from upstream workers")
            for dep in t["depends"]:
                p = self._task(db, dep)
                complete = p["status"] == "done"
                report_error = t["stage"] == "negative_report" and p["status"] == "execution_error"
                require(complete or report_error, f"dependency not completed: {dep}")
                if complete and p["result"].get("blocking_reason"):
                    require(t["stage"] == "unblock", f"dependency is blocked: {dep}")
                if (t["stage"] in {"ablation_plan", "selection", "full_evaluation"}
                        and p["stage"] in {"critique", "full_review"}):
                    require(p["result"]["verdict"] == "Good", "requires a Good candidate")
                if t["stage"] == "full_evaluation":
                    require(t["model"] == self._comparison(db, p)["candidate_model"],
                            "model differs from accepted subset candidate")
                if t["stage"] in {"critique", "full_review", "evidence_review"}:
                    require(worker != p["worker"], "independent critic required")
                if t["stage"] == "draft" and p["stage"] == "evidence_review":
                    require(p["result"]["verdict"] != "Revise",
                            "revise the source analysis before drafting")
                if t["stage"] == "draft" and p["stage"] == "ablation_review":
                    require(p["result"]["verdict"] == "Good", "ablation review requires refinement")
                if t["stage"] == "refinement" and p["stage"] in {"ablation_review", "meta_review"}:
                    require(p["result"]["verdict"] == "Refine", "a request for refinement is required")
                if t["stage"] == "peer_review" and p["stage"] in {"draft", "revision"}:
                    require(worker != p["worker"], "reviewer must be independent from the author")
                if t["stage"] == "audit" and p["stage"] == "meta_review":
                    require(p["result"].get("verdict") == "Accept", "meta-review has not accepted")
            db.execute("UPDATE tasks SET status='running',worker=?,attempt=attempt+1 WHERE id=?",
                       (worker, key))
            self._event(db, key, "claim", {"worker": worker, "attempt": t["attempt"] + 1})
            return self._task(db, key)

    def fail(self, key, worker, reason):
        require(isinstance(reason, str) and reason.strip(), "supply diagnostic")
        with self._tx() as db:
            t = self._task(db, key)
            if t["status"] == "execution_error" and t["worker"] == worker and t["error"] == reason:
                return
            require(t["status"] == "running" and t["worker"] == worker, "not the current worker")
            db.execute("UPDATE tasks SET status='execution_error',error=? WHERE id=?", (packed(reason),key))
            self._event(db, key, "execution_error", {"reason": reason, "worker": worker})

    def retry(self, key, reason):
        """Coordinator explicitly requeues a failed or interrupted validation job."""
        require(isinstance(reason,str) and reason.strip(), "supply retry reason")
        with self._tx() as db:
            t = self._task(db, key)
            require(t["status"] in {"execution_error","running"}, "only interrupted jobs can be retried")
            require(t["stage"] != "holdout", "holdout already started: manual investigation required")
            if t["stage"] in TUNING:
                require(not db.execute("SELECT 1 FROM tasks WHERE stage='holdout'").fetchone(),
                        "cannot retry tuning after holdout freeze")
            db.execute("UPDATE tasks SET status='queued',worker=NULL,error=NULL WHERE id=?", (key,))
            self._event(db, key, "retry", {"reason": reason,"previous_worker": t["worker"]})

    def _comparison(self, db, task):
        require(task["stage"] == "critique", "not a validation comparison")
        parents = [self._task(db, dep) for dep in task["depends"]]
        require(all(p["status"] == "done" and not p["result"].get("blocking_reason") for p in parents),
                "validation results incomplete or blocked")
        baseline, candidate = sorted(parents, key=lambda p:p["stage"])
        protocol = self._same_study(db, baseline, candidate)
        if protocol:
            return measurements.comparison(self.directory, protocol["inputs"]["study_protocol"],
                                           baseline, candidate)
        a, b = baseline["result"], candidate["result"]
        for k in ("data_sha256","protocol_sha256","split_sha256"):
            require(a[k] == b[k], f"incomparable validation runs: {k}")
        labels_a = {p["row_id"]:p["y_true"] for p in a["predictions"]}
        labels_b = {p["row_id"]:p["y_true"] for p in b["predictions"]}
        require(labels_a == labels_b, "different validation sample IDs or labels")
        delta = Fraction(b["correct"],b["total"]) - Fraction(a["correct"],a["total"])
        good, bad = margins(task["inputs"])
        verdict = "Good" if delta >= good else "Bad" if delta <= bad else "Engineer"
        return {"evidence":[baseline["id"],candidate["id"]], "candidate_model":candidate["model"],
                "baseline_accuracy":a["accuracy"], "candidate_accuracy":b["accuracy"],
                "delta":float(delta), "threshold":float(good), "good_delta":float(good),
                "bad_delta":float(bad), "expected_verdict":verdict}

    def compare(self, key):
        with self._tx() as db:
            return self._comparison(db, self._task(db,key))

    def _measured_receipt(self, db, task, receipt, protocol):
        rows = measurements.observations(self.directory, protocol, task, receipt)
        if task["stage"] == "holdout":
            decision = self._freeze_decision(db, self._task(db, task["depends"][0]))
            self._comparison(db, decision)
            test_units = {row["unit"] for row in rows}
            previous = db.execute("SELECT id FROM tasks WHERE status='done' AND "
                                  "stage IN ('baseline','candidate','full_evaluation')")
            for previous_row in previous:
                result = self._task(db, previous_row["id"])["result"]
                units = set(result.get("development_units", []))
                units.update(row["unit"] for row in result.get("observations", []))
                require(test_units.isdisjoint(units), "holdout and development observation units overlap")
        return {**receipt, "observations": rows}

    def _check_experiment(self, db, t, r):
        require(r.get("model") == t["model"] and r.get("split") == t["split"], "model or split mismatch")
        for k in HASHES:
            require(isinstance(r.get(k), str) and re.fullmatch("[a-f0-9]{64}",r[k]), f"invalid {k}")
        for k,v in db.execute("SELECT k,v FROM config"):
            require(r[k] == v, f"result differs from pinned {k}")
        preds = r.get("predictions")
        require(isinstance(preds,list) and preds, "missing predictions")
        ids = set()
        correct = 0
        for p in preds:
            require(isinstance(p,dict) and {"row_id","y_true","y_pred"} <= p.keys(),
                    "prediction missing row ID or label")
            require(type(p["row_id"]) in (int,str) and p["row_id"] not in ids, "invalid or duplicate row ID")
            require(all(type(p[k]) in (str,int) for k in ("y_true","y_pred")), "invalid class label")
            ids.add(p["row_id"])
            correct += p["y_true"] == p["y_pred"]
        require(type(r.get("correct")) is int and r["correct"] == correct, "incorrect numerator")
        require(type(r.get("total")) is int and r["total"] == len(ids), "incorrect denominator")
        require(type(r.get("accuracy")) in (int,float)
                and math.isclose(r["accuracy"],correct/len(ids),abs_tol=1e-12,rel_tol=0),
                "accuracy does not match predictions")
        if t["stage"] == "holdout":
            decision = self._task(db,t["depends"][0])
            c = self._comparison(db, self._freeze_decision(db, decision))
            prior = self._task(db,c["evidence"][1])["result"]
            require(all(prior[k] == r[k] for k in HASHES[:3]), "holdout uses a different frozen version")
            require(not ids.intersection(p["row_id"] for p in prior["predictions"]),
                    "test and validation rows overlap")

    def _check_full_metrics(self, task, result):
        require(result.get("split") == task["split"] and result.get("model") == task["model"],
                "must measure the registered model on full development data")
        require(result.get("benchmark") == task["inputs"]["benchmark"], "wrong benchmark")
        require(isinstance(result.get("split_sha256"), str)
                and re.fullmatch("[a-f0-9]{64}", result["split_sha256"]),
                "record the development split fingerprint")
        metrics = result.get("metrics")
        require(isinstance(metrics, dict) and metrics.keys() == task["inputs"]["metric_directions"].keys(),
                "supply every registered development metric")
        for name, scores in metrics.items():
            require(isinstance(scores, dict) and all(type(scores.get(k)) in (int, float)
                    and math.isfinite(scores[k]) for k in ("baseline", "candidate")),
                    f"{name} needs measured baseline and candidate values")
        paths = result.get("artifacts")
        require(isinstance(paths, list) and paths, "cite raw development output files")
        root = self.directory.resolve()
        for item in paths:
            require(isinstance(item, str) and not Path(item).is_absolute(),
                    "use run-relative artifact paths")
            path = (root / item).resolve()
            require(path.is_relative_to(root) and path.is_file(), "development artifact not found")

    def submit(self, key, worker, result):
        require(isinstance(result, dict), "result must be a JSON object")
        with self._tx() as db:
            t = self._task(db,key)
            require(t["status"] in {"running", "done"} and t["worker"] == worker,
                    "not the current worker")
            study = self._study(db, t) if t["stage"] in EXPERIMENTS else None
            blocked = "blocking_reason" in result
            if blocked:
                require(t["stage"] != "unblock" and measurements.text(result["blocking_reason"])
                        and measurements.text(result.get("summary")) and result.get("evidence") == t["depends"],
                        "supply a blocking reason, task summary, and upstream evidence")
                require(not {"raw_artifact", "observations", "predictions", "verdict"}.intersection(result),
                        "a blocking notice cannot also submit a scientific outcome")
            if study and not blocked:
                result = self._measured_receipt(db, t, result, study["inputs"]["study_protocol"])
            payload = packed(result)
            if t["status"] == "done":
                require(t["worker"] == worker and packed(t["result"]) == payload,
                        "submission conflicts with existing result")
                return t
            if blocked:
                pass  # A blocker is a recorded work interruption, not a scientific outcome.
            elif t["stage"] in EXPERIMENTS:
                if not study:
                    self._check_experiment(db,t,result)
            elif t["stage"] == "critique":
                c = self._comparison(db,t)
                require(result.get("verdict") == c["expected_verdict"], "verdict differs from rule")
                require(result.get("evidence") == c["evidence"], "cite baseline and candidate in order")
                require(isinstance(result.get("reason"), str) and result["reason"].strip(), "reason required")
            else:
                require(isinstance(result.get("summary"),str) and result["summary"].strip(), "summary required")
                require(result.get("evidence") == t["depends"], "cite all source task IDs in order")
                if t["stage"] in {"ablation_plan", "ablation_run", "ablation_review"}:
                    frozen = db.execute("SELECT 1 FROM tasks WHERE stage='holdout'").fetchone()
                    if frozen:
                        require(result.get("mode") == "diagnostic",
                                "post-holdout ablations are diagnostic only")
                        if t["stage"] == "ablation_run":
                            require(result.get("split") in {"validation", "full_development"},
                                    "use development data for diagnostic ablations")
                if t["stage"] == "unblock":
                    self._resume_blocked(db, t, result)
                if t["stage"] == "protocol":
                    measurements.validate_protocol(self.directory, t["inputs"]["study_protocol"])
                if t["stage"] == "full_evaluation":
                    self._check_full_metrics(t, result)
                    if self._has_protocol(db):
                        units = result.get("development_units")
                        require(isinstance(units, list) and units and all(measurements.text(u) for u in units)
                                and len(set(units)) == len(units), "record all unique development unit IDs")
                if t["stage"] == "selection":
                    if self._has_protocol(db) or any(
                            self._task(db, dep)["stage"] == "full_review" for dep in t["depends"]):
                        require(result.get("selected_review") in t["depends"],
                                "identify the winning review by its task ID")
                if t["stage"] == "peer_review" and "verdict" in result:
                    require(result["verdict"] in ("Accept", "Revise"), "invalid peer review verdict")
                allowed = {"evidence_review": {"Supported", "Limited", "Revise"},
                           "full_review": {"Good", "Engineer", "Bad"}, "meta_review": {"Accept","Refine"}, "ablation_review": {"Good","Refine"},
                           "audit": {"Pass","Fail"}}
                if t["stage"] in allowed:
                    require(result.get("verdict") in allowed[t["stage"]], "invalid review verdict")
            db.execute("UPDATE tasks SET status='done',result=? WHERE id=?", (payload,key))
            self._event(db,key,"submit",{"worker":worker,"verdict":result.get("verdict")})
            return self._task(db,key)

    def _resume_blocked(self, db, resolution_task, resolution):
        original = self._task(db, resolution_task["depends"][0])
        require(original["status"] == "done" and original["result"].get("blocking_reason"),
                "the recorded task is no longer blocked")
        require(resolution_task["inputs"].get("blocked_attempt", original["attempt"]) == original["attempt"],
                "resolution belongs to a previous attempt")
        require(measurements.text(resolution.get("resolution"))
                and (resolution.get("artifacts") or resolution.get("sources")),
                "include a resolution and the evidence used to verify it")
        registered_hashes = resolution_task["inputs"].get("artifact_sha256")
        if registered_hashes is not None:
            require(registered_hashes == resolution.get("artifact_sha256"),
                    "resolution evidence changed after registration")
            measurements.verify_frozen(self.directory, {"frozen_files": registered_hashes})
        for artifact in resolution.get("artifacts", []):
            measurements.file_at(self.directory, artifact)
        self._event(db, original["id"], "reopen_blocked", {
            "attempt": original["attempt"], "previous_worker": original["worker"],
            "previous_result": original["result"], "resolution_task": resolution_task["id"],
            "resolution": resolution,
        })
        db.execute("UPDATE tasks SET status='queued',worker=NULL,result=NULL,error=NULL WHERE id=?",
                   (original["id"],))

    def _snapshot(self, db):
        tasks = {r["id"]:self._task(db,r["id"]) for r in db.execute("SELECT id FROM tasks ORDER BY rowid")}
        events = [dict(r) for r in db.execute("SELECT * FROM events ORDER BY seq")]
        for e in events:
            e["detail"] = json.loads(e["detail"])
        return {"schema_version":1, "pins":dict(db.execute("SELECT k,v FROM config")),
                "tasks":tasks, "events":events}

    def snapshot(self):
        with self._tx() as db:
            return self._snapshot(db)

    def export(self):
        """Materialize a self-contained, UTF-8 view under the run directory."""
        with self._tx() as db:
            state = self._snapshot(db)
            for key,t in state["tasks"].items():
                folder = self.directory/"tasks"/key
                atomic_json(folder/"task.json",{k:v for k,v in t.items() if k != "result"})
                name = "decision.json" if t["stage"] in {"critique", "full_review"} else "result.json"
                if t["result"] is not None:
                    atomic_json(folder/name, t["result"])
                elif t["attempt"]:
                    # Historical blocked receipts live in events. This view holds current results only.
                    (folder/name).unlink(missing_ok=True)
            atomic_json(self.directory/"state.json",state)
        return self.directory/"state.json"