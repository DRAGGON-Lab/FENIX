"""Optional receipts from the installed P05 witness suite."""

import json
import os
from pathlib import Path
from typing import Any


def witness(kind: str, name: str, route: str, expected: Any, observed: Any) -> None:
    filename = os.environ.get("FENIX_SSA_WITNESSES")
    if filename:
        with Path(filename).open("a") as stream:
            stream.write(
                json.dumps(
                    {
                        "kind": kind,
                        "id": name,
                        "route": route,
                        "expected": expected,
                        "observed": observed,
                    }
                )
                + "\n"
            )


def rejection_route(name: str) -> str:
    if name.endswith("count") or name.endswith("count-token"):
        return "read_experiment"
    if name in {
        "birth-at-count-limit",
        "conversion-at-product-limit",
        "addition-overflow",
        "total-overflow",
        "waiting-time-overflow",
    }:
        return "solve_ssa"
    if name in {"no-propensity-from-ode", "p08-ssa-ineligible", "p10-ssa-ineligible"}:
        return "solve_ssa and read_fir"
    if name in {"unsupported-intervention", "duplicate-addition-time"}:
        return "Experiment"
    return {
        "growth": "Design",
        "truncated-replicates": "read_run_record",
        "rng-wrap": "Philox stream",
    }.get(name, "read_fir")
