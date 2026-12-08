"""Fixed-budget one-dimensional integration study. Import measurements to run a method."""

import json
import math
from pathlib import Path
from random import Random


def measurements(method, group="main"):
    """Return one measured error and actual call count for each planned function/seed."""
    design = json.loads(Path(__file__).with_name("design.json").read_text(encoding="utf-8"))
    if method not in (design["baseline"], *design["candidates"]):
        raise ValueError(f"Unknown integration method: {method}")
    if group not in design["groups"]:
        raise ValueError(f"Unknown study group: {group}")

    n = design["n"]
    functions = {
        "square": (lambda x: x * x, 1 / 3),
        "arch": (lambda x: 4 * x * (1 - x), 2 / 3),
        "step037": (lambda x: float(x >= 0.37), 0.63),
        "grid_cosine": (lambda x: math.cos(math.tau * n * x), 0.0),
    }
    rows = []
    for name in design["groups"][group]:
        integrand, exact = functions[name]
        first_seed = design["functions"][name]["seed_start"]
        for seed in range(first_seed, first_seed + design["replicates"]):
            rng = Random(seed)
            calls = 0

            def counted(x):
                nonlocal calls
                calls += 1
                return integrand(x)

            if method == "iid_uniform":
                nodes = (rng.random() for _ in range(n))
            else:
                nodes = ((index + rng.random()) / n for index in range(n))
            estimate = math.fsum(counted(x) for x in nodes) / n
            if calls != n:
                raise ValueError(f"Unexpected function-call count for {name}/{seed}: {calls}")
            rows.append({
                "unit": f"{name}/{seed}",
                "metrics": {"mean_absolute_error": abs(estimate - exact), "calls": calls},
            })
    return rows
