"""Run a research project from a question. Native host sessions perform the research."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from workflow import Ledger, require


INTAKE = (
    ("scope", "limitations", (), "Find primary sources, define an answerable question and identify limitations."),
    ("verify", "verify_limitations", ("scope",), "Check the sources, proposed scope, feasible evidence and resource gaps."),
    ("hypotheses", "hypothesis", ("verify",), "Propose testable hypotheses and the comparisons capable of falsifying them."),
    ("novelty", "novelty", ("hypotheses", "scope"), "Compare hypotheses with primary work and distinguish replication from novelty."),
)


def start(run, topic, *, materials=(), max_rounds=3, max_candidates=3, review_rounds=2):
    """Start or resume the same topic; topic is the only scientific input required."""
    require(isinstance(topic, str) and topic.strip(), "supply a research topic")
    require(isinstance(materials, (tuple, list)) and all(isinstance(p, str) and p.strip() for p in materials),
            "materials must be a list of file paths or source URLs")
    for limit in (max_rounds, max_candidates, review_rounds):
        require(type(limit) is int and limit > 0, "budgets must be positive integers")
    w = Ledger(run)
    tasks = w.snapshot()["tasks"]
    require(not tasks or "scope" in tasks, "choose an unused research directory")
    for key, stage, parents, assignment in INTAKE:
        inputs = {"assignment": assignment}
        if key == "scope":
            inputs.update(topic=topic.strip(), materials=list(materials), study_version=2,
                          max_rounds=max_rounds, max_candidates=max_candidates, review_rounds=review_rounds)
        w.issue(key, stage, depends=list(parents), inputs=inputs)
    w.export()
    return w


def _ledger(run):
    require((Path(run) / "ledger.sqlite3").is_file(), "start a study first")
    w = Ledger(run)
    require(w.get("scope")["inputs"].get("study_version") == 2, "not a topic study")
    return w


def _artifact(w, name):
    root = w.directory.resolve()
    require(isinstance(name, str) and name, "expected an artifact path")
    relative = Path(name)
    require(not relative.is_absolute() and ".." not in relative.parts, "expected a run-relative path")
    path = (root / relative).resolve()
    require(path.is_relative_to(root) and path.is_file(), f"missing or external artifact: {name}")
    return path


def submit_note(run, task_id, worker, summary, *, artifacts=(), **findings):
    """Commit a native worker's original written result after it has claimed its task."""
    w = _ledger(run)
    task = w.get(task_id)
    require(not set(findings).intersection({"summary", "evidence", "artifacts", "artifact_sha256"}),
            "reserved result field")
    stage = task["stage"]
    if not findings.get("blocking_reason"):
        if stage in {"draft", "revision", "negative_report", "ablation_run", "supplementary_run"}:
            require(bool(artifacts), f"{stage} must attach its report or observed evidence")
        if stage == "peer_review":
            require(findings.get("verdict") in {"Accept", "Revise"}, "peer verdict must be Accept or Revise")
        if stage == "selection":
            require(findings.get("selected_review") in task["depends"], "identify a passing comparison")
        if stage == "source_analysis":
            require(bool(artifacts) and bool(findings.get("sources") or findings.get("derivation")),
                    "attach the source analysis and cite sources or an explicit derivation")
    hashes = {name: sha256(_artifact(w, name).read_bytes()).hexdigest() for name in artifacts}
    result = {"summary": summary, "evidence": task["depends"], "artifacts": list(hashes),
              "artifact_sha256": hashes, **findings}
    w.submit(task_id, worker, result)
    w.export()
    return result


def freeze_protocol(run, specification, *, files, round_number=1):
    """Register the experiment chosen for this topic before observing its results."""
    w = _ledger(run)
    config = w.get("scope")["inputs"]
    require("evidence-plan" not in w.snapshot()["tasks"], "this run already has a registered evidence-synthesis plan")
    require(type(round_number) is int and 1 <= round_number <= config["max_rounds"], "round exceeds budget")
    require(isinstance(specification, dict), "expected a protocol")
    candidates = specification.get("candidates")
    require(isinstance(candidates, list) and 0 < len(candidates) <= config["max_candidates"],
            "choose a nonempty candidate list within the per-round budget")
    require(isinstance(files, (tuple, list)) and files, "freeze the actual study design and implementation")
    files = {name: sha256(_artifact(w, name).read_bytes()).hexdigest() for name in files}
    protocol = {**specification, "frozen_files": files}
    full = protocol.get("full_benchmark")
    if full is not None:
        require(isinstance(full, str) and full.strip(), "full_benchmark must name the development evaluation")
    prefix = f"r{round_number}"
    parent = "novelty" if round_number == 1 else f"r{round_number - 1}-evolve"
    key = prefix + "-protocol"
    require(w.get(parent)["status"] == "done", "complete literature and hypothesis work before registration")
    t = w.issue(key, "protocol", depends=[parent], inputs={"study_protocol": protocol})
    if t["status"] != "done":
        w.claim(key, "coordinator")
        submit_note(run, key, "coordinator", protocol["hypothesis"], artifacts=list(files))
    return w.get(key)


def issue_experiments(run, round_number=1):
    """Issue separate baseline, candidate and independent comparison tasks."""
    w = _ledger(run)
    prefix = f"r{round_number}"
    key = prefix + "-protocol"
    t = w.get(key)
    require(t["status"] == "done", "freeze the protocol first")
    p = t["inputs"]["study_protocol"]
    base = prefix + "-baseline"
    w.issue(base, "baseline", model=p["baseline"], depends=[key])
    judges = []
    for index, model in enumerate(p["candidates"], 1):
        candidate = f"{prefix}-candidate-{index}"
        judge = f"{prefix}-judge-{index}"
        w.issue(candidate, "candidate", model=model, depends=[key])
        w.issue(judge, "critique", depends=[base, candidate])
        judges.append(judge)
    w.export()
    return judges


def submit_measurement(run, key, worker, raw_artifact):
    """Submit the measurements produced by a real method or an identified source."""
    w = _ledger(run)
    task = w.get(key)
    require(task["stage"] in {"baseline", "candidate", "holdout"}, "expected a measurement task")
    payload = {"model": task["model"], "split": task["split"], "raw_artifact": raw_artifact,
               "raw_sha256": sha256(_artifact(w, raw_artifact).read_bytes()).hexdigest(),
               "artifacts": [raw_artifact]}
    result = w.submit(key, worker, payload)
    w.export()
    return result


def _pending(w):
    tasks = w.snapshot()["tasks"]
    unfinished = [t for t in tasks.values() if t["status"] != "done"]
    if not unfinished:
        return None
    ready = [t for t in unfinished if t["status"] == "queued"
             and all(tasks[k]["status"] == "done" for k in t["depends"])]
    if ready:
        return {"status": "dispatch", "tasks": [t["id"] for t in ready],
                "roles": {t["id"]: t["role"] for t in ready}}
    return {"status": "execution_error" if any(t["status"] == "execution_error" for t in unfinished)
            else "waiting", "tasks": [t["id"] for t in unfinished]}


def _queue(w, key, stage, deps, **inputs):
    w.issue(key, stage, depends=deps, inputs=inputs)
    w.export()
    return _pending(w)


def _end_or_evolve(w, round_number, critics, trigger, reason):
    config = w.get("scope")["inputs"]
    deps = list(dict.fromkeys([*critics, trigger]))
    if round_number < config["max_rounds"]:
        key = f"r{round_number}-evolve"
        if key in w.snapshot()["tasks"]:
            return {"status": "needs_protocol", "round": round_number + 1, "evidence": [key]}
        return _queue(w, key, "evolution", deps, assignment=reason)
    return _queue(w, "conclusion", "negative_report", deps,
                  assignment="Report the findings, limits and stopping reason.", reason=reason)


def _publication(w, tasks, prefix, number, critics, ablation):
    def add(key, stage, deps, assignment):
        return _queue(w, key, stage, deps, assignment=assignment)

    draft = prefix + "-draft"
    if draft not in tasks:
        return add(draft, "draft", [ablation], "Write a research report with citations, measurements and limits; attach its path.")
    cap = w.get("scope")["inputs"]["review_rounds"]
    for i in range(1, cap + 1):
        review = f"{prefix}-peer-{i}"
        if review not in tasks:
            return add(review, "peer_review", [draft], "Independently review methods and evidence; return verdict Accept or Revise.")
        if tasks[review]["result"].get("verdict") == "Accept":
            break
        if i == cap:
            return _queue(w, "conclusion", "negative_report", [review],
                          assignment="Report measured results with outstanding review concerns and the exhausted budget.")
        plan = f"{prefix}-rebuttal-{i}"
        if plan not in tasks:
            return add(plan, "rebuttal_plan", [review], "Map each concern to evidence; set needs_experiment true or false.")
        deps = [plan]
        if tasks[plan]["result"].get("needs_experiment", True):
            extra = f"{prefix}-supplement-{i}"
            if extra not in tasks:
                return add(extra, "supplementary_run", deps, "Execute the requested additional experiment; attach raw evidence.")
            deps = [plan, extra]
        revised = f"{prefix}-revision-{i}"
        if revised not in tasks:
            return add(revised, "revision", deps, "Update the manuscript and attach the revised report.")
        draft = revised
    meta = prefix + "-meta"
    if meta not in tasks:
        return add(meta, "meta_review", [draft, review], "Consider the evidence and peer review; return Accept or Refine.")
    if tasks[meta]["result"]["verdict"] == "Refine":
        if not critics:
            return _queue(w, "conclusion", "negative_report", [meta],
                          assignment="Document the unresolved objections and the limits of this synthesis.")
        return _end_or_evolve(w, number, critics, meta, "Address the meta-review or document the remaining weakness.")
    audit = prefix + "-audit"
    if audit not in tasks:
        return add(audit, "audit", [meta], "Independently reproduce evidence and check sources and manuscript; return Pass or Fail.")
    if tasks[audit]["result"]["verdict"] != "Pass":
        return _queue(w, "conclusion", "negative_report", [audit], assignment="Document unresolved audit findings.")
    return _finish(w, tasks, draft, "complete", audit=audit)


def advance(run):
    """Route one checkpoint. The native coordinator dispatches the returned task IDs."""
    w = _ledger(run)
    tasks = w.snapshot()["tasks"]
    for t in tasks.values():
        if t["status"] == "done" and t["result"].get("blocking_reason"):
            return {"status": "blocked", "task": t["id"], "reason": t["result"]["blocking_reason"]}
    waiting = _pending(w)
    if waiting:
        return waiting
    if "conclusion" in tasks:
        return _finish(w, tasks, "conclusion", "concluded_with_limits")
    if "evidence-plan" in tasks:
        return _evidence_path(w, tasks)
    cap = tasks["scope"]["inputs"]["max_rounds"]
    for number in range(1, cap + 1):
        prefix = f"r{number}"
        protocol = prefix + "-protocol"
        if protocol not in tasks:
            parent = "novelty" if number == 1 else f"r{number - 1}-evolve"
            return {"status": "needs_protocol", "round": number, "evidence": [parent]}
        if prefix + "-evolve" in tasks:
            continue
        # Idempotent if an interrupted session issued only some of the tasks.
        critics = issue_experiments(run, number)
        waiting = _pending(w)
        if waiting:
            return waiting
        tasks = w.snapshot()["tasks"]
        for key in critics:
            w.compare(key)  # Validate the original paired measurements before routing.
        passed = [k for k in critics if tasks[k]["result"]["verdict"] == "Good"]
        design = tasks[protocol]["inputs"]["study_protocol"]
        if passed and design.get("full_benchmark"):
            full_reviews = []
            for key in passed:
                full, review = key + "-full", key + "-full-review"
                model = w.compare(key)["candidate_model"]
                w.issue(full, "full_evaluation", model=model, depends=[key],
                        inputs={"benchmark": design["full_benchmark"],
                                "metric_directions": {k: v["direction"] for k, v in design["metrics"].items()}})
                w.issue(review, "full_review", depends=[full])
                full_reviews.append(review)
            w.export()
            waiting = _pending(w)
            if waiting:
                return waiting
            tasks = w.snapshot()["tasks"]
            critics = [*critics, *full_reviews]
            passed = [k for k in full_reviews if tasks[k]["result"]["verdict"] == "Good"]
        if not passed:
            return _end_or_evolve(w, number, critics, critics[-1], "No candidate passed; use the failures to revise the hypothesis.")
        winner = prefix + "-selection"
        if winner not in tasks:
            return _queue(w, winner, "selection", passed, assignment="Compare passing candidates and name selected_review.")
        sequence = [
            ("-ablation-plan", "ablation_plan", "Design a test of the proposed mechanism, with a control or sensitivity analysis."),
            ("-ablation-run", "ablation_run", "Run the test and attach its observations and reproducible code."),
            ("-ablation-review", "ablation_review", "Judge what the evidence establishes; return Good or Refine."),
        ]
        parent = winner
        for suffix, stage, assignment in sequence:
            key = prefix + suffix
            if key not in tasks:
                return _queue(w, key, stage, [parent], assignment=assignment)
            parent = key
        if tasks[parent]["result"]["verdict"] == "Refine":
            return _end_or_evolve(w, number, critics, parent, "The ablation calls for a revised method.")
        return _publication(w, tasks, prefix, number, critics, parent)
    raise ValueError("no active research round")



def _finish(w, tasks, report_id, status, **extra):
    for t in tasks.values():
        result = t.get("result") or {}
        for name, registered in result.get("artifact_sha256", {}).items():
            require(sha256(_artifact(w, name).read_bytes()).hexdigest() == registered,
                    f"changed evidence: {name}")
        if t["stage"] == "critique" and t["status"] == "done":
            comparison = w.compare(t["id"])
            require(comparison["expected_verdict"] == result["verdict"], "measurement decision changed")
    report = tasks[report_id]["result"]
    require(report.get("artifacts"), "a final conclusion needs an attached report")
    for name in report["artifacts"]:
        _artifact(w, name)
    return {"status": status, "report_artifacts": report["artifacts"], **extra}


def resolve_block(run, task_id, worker, resolution, *, artifacts=(), sources=(), attempt=None):
    """Verify new evidence and requeue the interrupted task for a fresh worker.

    Supply attempt when the same evidence explicitly resolves a later blocker on this task.
    """
    w = _ledger(run)
    tasks = w.snapshot()["tasks"]
    original = w.get(task_id)
    require(isinstance(resolution, str) and resolution.strip() and (artifacts or sources),
            "record a resolution and its evidence")
    require(all(isinstance(s, str) and s.strip() for s in sources), "identify each resolution source")
    hashes = {name: sha256(_artifact(w, name).read_bytes()).hexdigest() for name in artifacts}
    prior = [t for t in tasks.values() if t["stage"] == "unblock" and t["depends"] == [task_id]
             and t["status"] == "done"]
    for item in prior:
        r = item["result"]
        if (r.get("resolution") == resolution and r.get("sources", []) == list(sources)
                and r.get("artifact_sha256", {}) == hashes
                and (attempt is None or attempt == item["inputs"].get("blocked_attempt"))):
            return advance(run)
    require(original["status"] == "done" and original["result"].get("blocking_reason"),
            "no matching recorded blocker")
    current = original["attempt"]
    require(attempt is None or attempt == current, "resolution belongs to a different attempt")
    key = "unblock-" + sha256(f"{task_id}:{current}".encode()).hexdigest()[:16]
    task = w.issue(key, "unblock", depends=[task_id], inputs={
        "blocked_attempt": current, "resolution": resolution, "sources": list(sources),
        "artifact_sha256": hashes,
    })
    if task["status"] != "done":
        w.claim(key, worker)
        submit_note(run, key, worker, resolution, artifacts=artifacts,
                    resolution=resolution, sources=list(sources))
    return advance(run)


def freeze_evidence_plan(run, question, method):
    """Preregister source inclusion or proof checks for a non-experimental research question."""
    w = _ledger(run)
    require(isinstance(question, str) and question.strip() and isinstance(method, str) and method.strip(),
            "describe the question and evidence-selection or derivation method")
    require(w.get("novelty")["status"] == "done", "finish question and source checks first")
    require("r1-protocol" not in w.snapshot()["tasks"], "this run already has a numerical protocol")
    key = "evidence-plan"
    t = w.issue(key, "evidence_protocol", depends=["novelty"], inputs={"question": question, "method": method})
    if t["status"] != "done":
        w.claim(key, "coordinator")
        submit_note(run, key, "coordinator", method)
    return w.get(key)


def _evidence_path(w, tasks):
    limit = tasks["scope"]["inputs"]["max_rounds"]
    deps = ["evidence-plan"]
    for i in range(1, limit + 1):
        analysis = f"analysis-{i}"
        review = f"evidence-review-{i}"
        if analysis not in tasks:
            return _queue(w, analysis, "source_analysis", deps,
                          assignment="Apply the registered method; attach a source-to-claim table or a checkable derivation.")
        if review not in tasks:
            return _queue(w, review, "evidence_review", [analysis],
                          assignment="Independently check sources or derivation; return Supported, Limited or Revise.")
        verdict = tasks[review]["result"]["verdict"]
        if verdict in {"Supported", "Limited"}:
            return _publication(w, tasks, "synthesis", i, [], review)
        deps = ["evidence-plan", review]
    return _queue(w, "conclusion", "negative_report", [review],
                  assignment="Report the unresolved evidentiary problems and explicit scope limits.")
