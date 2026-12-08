"""Deterministic offline experiment. Call evaluate("scaled_centroid", "validation")."""

import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import fmean, pstdev

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_rows(source):
    data = (HERE / source["file"]).read_bytes()
    if digest(data) != source["sha256"]:
        raise ValueError("UCI Wine data fingerprint mismatch")
    rows = []
    for row_id, fields in enumerate(csv.reader(data.decode("ascii").splitlines()), 1):
        if len(fields) != source["features"] + 1:
            raise ValueError(f"Unexpected feature count on row {row_id}")
        rows.append((row_id, int(fields[0]), tuple(map(float, fields[1:]))))
    if len(rows) != source["rows"]:
        raise ValueError("Unexpected Wine row count")
    return rows


def split_rows(rows, config):
    groups = defaultdict(list)
    for row in rows:
        groups[row[1]].append(row)
    splits = {"train": [], "validation": [], "test": []}
    seed = config["seed"]
    for group in groups.values():
        ranked = sorted(group, key=lambda r: (digest(f"{seed}:{r[0]}".encode("ascii")), r[0]))
        n = round(len(group) / 5)
        splits["validation"].extend(ranked[:n])
        splits["test"].extend(ranked[n : 2 * n])
        splits["train"].extend(ranked[2 * n :])
    for name, part in splits.items():
        part.sort(key=lambda r: r[0])
        if len(part) != config["counts"][name]:
            raise ValueError(f"Unexpected split size for {name}")
    return splits


def classify(train, samples, standardize):
    columns = list(zip(*(features for _, _, features in train)))
    if standardize:
        offsets = [fmean(column) for column in columns]
        scales = [pstdev(column) or 1.0 for column in columns]
    else:
        offsets = [0.0] * len(columns)
        scales = [1.0] * len(columns)

    def transform(features):
        return [(x - m) / s for x, m, s in zip(features, offsets, scales)]

    grouped = defaultdict(list)
    for _, label, features in train:
        grouped[label].append(transform(features))
    centers = {label: list(map(fmean, zip(*group))) for label, group in grouped.items()}
    predictions = []
    for row_id, label, features in samples:
        transformed = transform(features)
        distances = ((math.fsum((x - y) ** 2 for x, y in zip(transformed, center)), key)
                     for key, center in centers.items())
        _, predicted = min(distances)
        predictions.append({"row_id": row_id, "y_true": label, "y_pred": predicted})
    return predictions


def evaluate(model, split):
    """Fit on train and evaluate exactly one named model and one requested split."""
    if model not in {"raw_centroid", "scaled_centroid"}:
        raise ValueError(f"Unknown Wine model: {model}")
    if split not in {"validation", "test"}:
        raise ValueError(f"Unknown evaluation split: {split}")
    protocol_bytes = (HERE / "protocol.json").read_bytes()
    protocol = json.loads(protocol_bytes)
    source = protocol["source"]
    splits = split_rows(load_rows(source), protocol["split"])
    train = splits["train"]
    samples = splits[split]
    membership = {"train": [r[0] for r in train], split: [r[0] for r in samples]}
    split_bytes = json.dumps(membership, sort_keys=True, separators=(",", ":")).encode("ascii")
    predictions = classify(train, samples, standardize=(model == "scaled_centroid"))
    correct = sum(p["y_true"] == p["y_pred"] for p in predictions)
    return {
        "model": model,
        "split": split,
        "accuracy": correct / len(samples),
        "correct": correct,
        "total": len(samples),
        "train_total": len(train),
        "predictions": predictions,
        "data_sha256": source["sha256"],
        "split_sha256": digest(split_bytes),
        "code_sha256": digest(Path(__file__).read_bytes()),
        "protocol_sha256": digest(protocol_bytes),
    }
