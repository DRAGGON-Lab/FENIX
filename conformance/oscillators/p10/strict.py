"""Study-only strict P09 integrations and independent P10 comparison inputs."""

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path

import numpy as np
import scipy
from scipy.integrate import solve_ivp

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "references")]

import reference
import study
from compare_study import PROTOCOL


class Failure(RuntimeError):
    def __init__(self, condition, time=None, state_id=None, value=None):
        self.details = {
            "condition": condition,
            "time_s": time,
            "state_id": state_id,
            "value": value,
        }
        super().__init__(condition)


def write_json(path, data):
    with path.open("x") as out:
        json.dump(data, out, indent=2, allow_nan=False)
        out.write("\n")


def inputs():
    catalog_path = HERE.parent / "cases.json"
    catalog_raw = catalog_path.read_bytes()
    fingerprint = hashlib.sha256(catalog_raw).hexdigest()
    if (
        fingerprint
        != "70932f56c47cddb7fd502b165580c65f8a34431721972fbf11a2588ab5c15d25"
    ):
        raise ValueError("pinned P09 primary catalog differs")
    catalog = json.loads(catalog_raw)
    study.validate_catalog(catalog)
    reference.catalog()
    components = json.loads((reference.HERE / "cases.json").read_bytes())["cases"]
    primary = catalog["cases"]
    runs = []
    for case in primary + study.controls(primary) + components:
        component = "times" in case
        protocol = PROTOCOL if component else catalog["protocol"]
        model = {k: v for k, v in case.items() if k not in {"times", "state_ids"}}
        ids = study.labels(model)
        if component and [name.replace("_", "") for name in ids] != case["state_ids"]:
            raise ValueError("component column mismatch")
        for refined in (True,) if component else (False, True):
            end = protocol["horizon_s"] * (1 if component else 2)
            runs.append(
                {
                    "case": model,
                    "columns": ids,
                    "role": "component"
                    if component
                    else "primary"
                    if case in primary
                    else "control",
                    "setting": "refined" if refined else "baseline",
                    "rtol": protocol["refined_rtol" if refined else "rtol"],
                    "atol": protocol["refined_atol" if refined else "atol"],
                    "max_step_s": protocol["max_step_s"],
                    "max_nfev": protocol["max_nfev"],
                    "end_s": end,
                    "sample_step_s": protocol["sample_step_s"],
                    "reference_times": case.get("times", []),
                }
            )
    return {
        "primary_catalog_sha256": fingerprint,
        "component_catalog_sha256": reference.CATALOG_SHA256,
        "runs": runs,
    }


def solve(job, method):
    ids = job["columns"]
    case = job["case"]
    rhs, jacobian = study.field(case)
    sensor_indices = [8, 9, 13] if "populations" in case else [5, 3, 4]
    grid = np.arange(0.0, job["end_s"] + job["sample_step_s"] / 2, job["sample_step_s"])
    calls = 0

    def checked(time, state):
        for index in np.flatnonzero(~np.isfinite(state)):
            raise Failure("NONFINITE_STAGE", float(time), ids[index], str(state[index]))
        for index in sensor_indices:
            if state[index] < 0:
                raise Failure(
                    "NEGATIVE_SENSOR_STAGE",
                    float(time),
                    ids[index],
                    float(state[index]),
                )

    def counted(time, state):
        nonlocal calls
        if calls == job["max_nfev"]:
            raise Failure("RHS_BUDGET", float(time))
        calls += 1
        checked(time, state)
        return rhs(time, state)

    def derivative(time, state):
        checked(time, state)
        return jacobian(time, state)

    def stats():
        return {"rhs_calls": calls}

    try:
        sol = solve_ivp(
            counted,
            (0.0, job["end_s"]),
            case["initial_counts"],
            method=method,
            t_eval=grid,
            rtol=job["rtol"],
            atol=job["atol"],
            max_step=job["max_step_s"],
            **({"jac": derivative} if method == "Radau" else {}),
        )
        if not sol.success:
            raise Failure(
                "SOLVER_FAILURE",
                float(sol.t[-1]) if len(sol.t) else None,
                value=sol.message,
            )
        if sol.y.shape != (len(ids), len(grid)) or not np.array_equal(sol.t, grid):
            mismatch = next(
                (t for t, actual in zip(grid, sol.t, strict=False) if t != actual), None
            )
            if mismatch is None and len(sol.t) < len(grid):
                mismatch = grid[len(sol.t)]
            raise Failure(
                "REQUESTED_GRID", float(mismatch) if mismatch is not None else None
            )
        for row, column in np.argwhere(~np.isfinite(sol.y.T) | (sol.y.T < 0))[:1]:
            value = sol.y[column, row]
            condition = (
                "NEGATIVE_RETURNED_COUNT"
                if np.isfinite(value)
                else "NONFINITE_RETURNED_COUNT"
            )
            raise Failure(condition, float(grid[row]), ids[column], str(value))
    except Failure as failure:
        return {"status": "FAIL", **failure.details, **stats()}, None
    return {
        "status": "PASS",
        **stats(),
        "nfev": sol.nfev,
        "njev": sol.njev,
        "nlu": sol.nlu,
    }, np.column_stack((grid, sol.y.T))


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    plan = inputs()
    write_json(output / "inputs.json", plan)
    report = {
        "python": platform.python_version(),
        "scipy": scipy.__version__,
        "numpy": np.__version__,
        "runs": [],
    }
    for job in plan["runs"]:
        for method in ("DOP853", "Radau"):
            case = job["case"]["id"]
            outcome, trajectory = solve(job, method)
            receipt = {
                "case": case,
                "setting": job["setting"],
                "method": method,
                **outcome,
            }
            if trajectory is not None:
                path = output / f"{case}-{method}-{job['setting']}.csv.gz"
                np.savetxt(
                    path,
                    trajectory,
                    delimiter=",",
                    header="time_s," + ",".join(job["columns"]),
                )
                receipt.update(
                    trace=path.name,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            report["runs"].append(receipt)
            print(
                case,
                method,
                job["setting"],
                outcome["status"],
                outcome.get("condition", ""),
                flush=True,
            )
    write_json(output / "scipy.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
