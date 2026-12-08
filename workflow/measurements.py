"""Preregistered, paired observations for numerical studies across research domains."""
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path, PureWindowsPath
import re


def check(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def number(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def file_at(root, name):
    check(text(name) and not Path(name).is_absolute() and not PureWindowsPath(name).anchor,
          "artifact path must be run-relative")
    root = Path(root).resolve()
    path = (root / name).resolve()
    check(path.is_relative_to(root) and path.is_file(), f"missing or external artifact: {name}")
    return path


def verify_frozen(root, protocol):
    for name, expected in protocol["frozen_files"].items():
        path = file_at(root, name)
        check(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected),
              f"invalid SHA-256 for {name}")
        digest = sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        check(digest.hexdigest() == expected, f"frozen file changed: {name}")


def validate_protocol(root, protocol):
    check(isinstance(protocol, dict), "register a study_protocol object")
    for key in ("question", "hypothesis", "design", "baseline"):
        check(text(protocol.get(key)), f"study protocol needs {key}")
    candidates = protocol.get("candidates")
    check(isinstance(candidates, list) and candidates and all(text(c) for c in candidates)
          and len(set(candidates)) == len(candidates) and protocol["baseline"] not in candidates,
          "register distinct candidate identifiers and a separate baseline")
    metrics = protocol.get("metrics")
    check(isinstance(metrics, dict) and metrics and text(protocol.get("primary_metric"))
          and protocol["primary_metric"] in metrics, "register metrics and choose one primary metric")
    for name, spec in metrics.items():
        check(text(name) and isinstance(spec, dict)
              and spec.get("direction") in ("minimize", "maximize")
              and isinstance(spec.get("unit"), str), f"invalid metric specification: {name}")
        for bound in ("min_mean", "max_mean"):
            check(bound not in spec or number(spec[bound]), f"{name} {bound} must be finite")
        if "min_mean" in spec and "max_mean" in spec:
            check(spec["min_mean"] <= spec["max_mean"], f"inverted mean bounds for {name}")
    check(number(protocol.get("good_delta")) and protocol["good_delta"] > 0
          and number(protocol.get("bad_delta")) and protocol["bad_delta"] < 0,
          "thresholds use absolute primary metric units; good_delta > 0 > bad_delta")
    check(isinstance(protocol.get("frozen_files"), dict) and protocol["frozen_files"],
          "pin the study input files and experimental implementation before data collection")
    verify_frozen(root, protocol)


def unique_keys(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate key in measurement JSON")
    return result


def observations(root, protocol, task, receipt):
    """Read and validate the actual artifact, even when the receipt already includes rows."""
    verify_frozen(root, protocol)
    check(receipt.get("model") == task["model"] and receipt.get("split") == task["split"],
          "recorded model or split differs from the task")
    raw = receipt.get("raw_artifact")
    artifacts = receipt.get("artifacts")
    check(isinstance(artifacts, list) and raw in artifacts, "cite raw_artifact in artifacts")
    for path in artifacts:
        file_at(root, path)
    content = file_at(root, raw).read_bytes()
    check(sha256(content).hexdigest() == receipt.get("raw_sha256"), "raw artifact hash mismatch")
    rows = json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    check(isinstance(rows, list) and rows, "expected a nonempty JSON array of observations")
    seen = set()
    for row in rows:
        check(isinstance(row, dict) and text(row.get("unit")) and row["unit"] not in seen,
              "observation has no stable unique unit ID")
        seen.add(row["unit"])
        values = row.get("metrics")
        check(isinstance(values, dict) and values.keys() == protocol["metrics"].keys()
              and all(number(v) for v in values.values()), "observation metrics differ from protocol")
    rows = sorted(rows, key=lambda row: row["unit"])
    if "observations" in receipt:
        check(receipt["observations"] == rows, "embedded observations differ from raw artifact")
    return rows


def averages(rows, names):
    return {name: sum((Fraction(str(row["metrics"][name])) for row in rows), Fraction(0)) / len(rows)
            for name in names}


def comparison(root, protocol, baseline, candidate):
    left = observations(root, protocol, baseline, baseline["result"])
    right = observations(root, protocol, candidate, candidate["result"])
    check(file_at(root, baseline["result"]["raw_artifact"]) !=
          file_at(root, candidate["result"]["raw_artifact"]), "models must have separate raw artifacts")
    check([row["unit"] for row in left] == [row["unit"] for row in right],
          "comparison requires the same observed units for both models")
    a = averages(left, protocol["metrics"])
    b = averages(right, protocol["metrics"])
    primary = protocol["primary_metric"]
    direction = protocol["metrics"][primary]["direction"]
    gain = b[primary] - a[primary] if direction == "maximize" else a[primary] - b[primary]
    good = Fraction(str(protocol["good_delta"]))
    bad = Fraction(str(protocol["bad_delta"]))
    verdict = "Good" if gain >= good else "Bad" if gain <= bad else "Engineer"
    violations = []
    for metric, spec in protocol["metrics"].items():
        mean = b[metric]
        for bound in ("min_mean", "max_mean"):
            if bound not in spec:
                continue
            limit = Fraction(str(spec[bound]))
            if (bound == "min_mean" and mean < limit) or (bound == "max_mean" and mean > limit):
                violations.append({"metric": metric, "bound": bound,
                                   "limit": spec[bound], "observed": float(mean)})
    if verdict == "Good" and violations:
        verdict = "Engineer"
    return {
        "constraint_violations": violations,
        "candidate_model": candidate["model"], "evidence": [baseline["id"], candidate["id"]],
        "primary_metric": primary, "direction": direction, "paired_units": len(left),
        "baseline_metrics": {k: float(v) for k, v in a.items()},
        "candidate_metrics": {k: float(v) for k, v in b.items()},
        "delta": float(gain), "good_delta": float(good), "bad_delta": float(bad),
        "expected_verdict": verdict,
    }
