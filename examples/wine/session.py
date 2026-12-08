"""Host-neutral task operations. The native main agent dispatches each worker separately."""
from hashlib import sha256
from pathlib import Path
import json
import platform

from workflow import Ledger
from .experiment import evaluate

HERE = Path(__file__).resolve().parent
PROTOCOL = "examples/wine/protocol.json"


def prepare(run):
    """Freeze inputs and issue two validation jobs, without running either model."""
    w = Ledger(run)
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    def fingerprint(name):
        return sha256((HERE / name).read_bytes()).hexdigest()
    w.configure(protocol_sha256=fingerprint("protocol.json"),
                code_sha256=fingerprint("experiment.py"),
                data_sha256=fingerprint(protocol["source"]["file"]))
    common = {"protocol": PROTOCOL, "entrypoint": "examples.wine.experiment.evaluate",
              "question": protocol["question"], "max_successful_submissions": 1}
    for task_id in ("baseline", "candidate"):
        w.issue(task_id, task_id, model=protocol[task_id], inputs=common)
    w.export()
    return w


def issue_critique(run):
    w = Ledger(run)
    task_ids = ["baseline", "candidate"]
    if any(w.get(key)["status"] != "done" for key in task_ids):
        raise ValueError("Both validation runs must finish before requesting a critique")
    protocol_bytes = (HERE / "protocol.json").read_bytes()
    if sha256(protocol_bytes).hexdigest() != w.snapshot()["pins"].get("protocol_sha256"):
        raise ValueError("The registered validation protocol changed before critique")
    rule = json.loads(protocol_bytes)["decision"]
    w.issue("judge", "critique", depends=task_ids,
            inputs={"protocol": PROTOCOL, "good_delta": rule["good_if_delta_at_least"],
                    "bad_delta": rule["bad_if_delta_at_most"], "metric": "accuracy"})
    w.export()
    return w.get("judge")


def run_experiment(run, task_id, worker):
    """For the assigned engineer only. Evaluate one task in its own native session."""
    w = Ledger(run)
    task = w.get(task_id)
    if task["stage"] not in {"baseline", "candidate", "holdout"}:
        raise ValueError("Task does not authorize an experiment")
    if task["status"] == "done":
        if task["worker"] != worker:
            raise ValueError("Task already completed by another worker")
        return task["result"]
    task = w.claim(task_id, worker)
    try:
        result = evaluate(task["model"], task["split"])
        result["python_version"] = platform.python_version()
        w.submit(task_id, worker, result)
    except Exception as exc:
        w.fail(task_id, worker, f"{type(exc).__name__}: {exc}")
        w.export()
        raise
    w.export()
    return result


def route_decision(run):
    """For the native coordinator. Read the committed decision before selecting a branch."""
    w = Ledger(run)
    decision = w.get("judge")
    if decision["status"] != "done":
        raise ValueError("A completed independent critique is required")
    verdict = decision["result"]["verdict"]
    if verdict == "Good":
        task = w.issue("holdout", "holdout", model=w.get("candidate")["model"], depends=["judge"],
                       inputs={"protocol": PROTOCOL, "purpose": "final report only; freeze selected model"})
    elif verdict == "Engineer":
        task = w.issue("revise-hypothesis", "evolution", depends=["judge"],
                       inputs={"purpose": "propose a revised hypothesis for a new validation task"})
    else:
        task = None  # Bad ends this single-candidate demonstration.
    w.export()
    return task


def queue_ablation(run):
    w = Ledger(run)
    if w.get("holdout")["status"] != "done":
        raise ValueError("Complete the final holdout report before this demonstration hand-off")
    task = w.issue("ablation", "ablation_plan", depends=["judge"],
                   inputs={"development_evidence": ["baseline", "candidate", "judge"],
                           "split": "validation", "mode": "diagnostic",
                           "purpose": "propose component comparisons on development data only"})
    w.export()
    return task
