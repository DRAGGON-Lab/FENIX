"""Compare strict study outputs to pinned P09 trajectories and analytical cases."""

import argparse
import csv
import gzip
import hashlib
import io
import json
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from itertools import pairwise
from zipfile import ZipFile

import jacobian
import numpy as np
from strict import HERE, inputs, reference, study, write_json

SPEC = HERE.parents[2] / "spec/oscillators"
CATALOG = SPEC / "examples/positive-time/catalog.json"
LIMIT = 1e-5


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def trace(raw, expected_columns):
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    stream = io.StringIO(raw.decode("ascii"))
    header = next(csv.reader([stream.readline()]))
    if header != ["# time_s", *expected_columns]:
        raise ValueError("trace column mismatch")
    rows = np.loadtxt(stream, delimiter=",", ndmin=2)
    if not np.all(np.isfinite(rows)) or np.any(rows < 0):
        raise ValueError("invalid trace samples")
    return rows[:, 0], dict(zip(expected_columns, rows[:, 1:].T, strict=True))


def windows(times, proteins, case, protocol):
    horizon = protocol["horizon_s"]
    result = []
    for start, end in (
        (protocol["transient_s"], horizon),
        (horizon + protocol["transient_s"], 2 * horizon),
    ):
        window = (times >= start) & (times <= end)
        grid = times[window]
        rows, crossings = {}, {}
        for i, (role, column) in enumerate(proteins.items()):
            values = column[window]
            midpoint = float((max(values) + min(values)) / 2)
            up = np.flatnonzero((values[:-1] < midpoint) & (values[1:] >= midpoint))
            crossing_times = grid[up] + (grid[up + 1] - grid[up]) * (
                (midpoint - values[up]) / (values[up + 1] - values[up])
            )
            cycles = [
                values[a + 1 : b + 1]
                for a, b in pairwise(up)
                if len(values[a + 1 : b + 1])
            ]
            count = protocol["min_peaks"]
            periods = np.diff(crossing_times)[-count:]
            amplitudes = np.array([np.ptp(cycle) for cycle in cycles[-count:]])
            levels = [
                (float(max(cycle)) + float(min(cycle))) / 2 for cycle in cycles[-count:]
            ]
            volume = case.get("cell_volumes_L", [case.get("cell_volume_L")] * 3)[i]
            prominence = (
                protocol["min_prominence_threshold_fraction"]
                * volume
                * case["parameters"]["threshold_density"][i]
            )
            rows[role] = {
                "crossings_s": crossing_times.tolist(),
                "period_s": float(periods.mean()) if len(periods) else None,
                "amplitude": float(amplitudes.mean()) if len(amplitudes) else None,
                "level": float(np.mean(levels)) if levels else None,
                "stable": bool(
                    len(periods) >= count
                    and np.all(periods >= protocol["min_peak_distance_s"])
                    and periods.std() <= periods.mean() * protocol["max_period_cv"]
                    and np.all(amplitudes >= prominence)
                    and amplitudes.std()
                    <= amplitudes.mean() * protocol["max_amplitude_cv"]
                ),
            }
            crossings[role] = crossing_times[-count:]
        phases = None
        separated = False
        if all(row["stable"] for row in rows.values()):
            period = rows["p1"]["period_s"]
            # Clock phase over the last complete p1 cycles, measured from p1.
            ref = crossings["p1"][0]
            raw = {
                role: float(
                    np.angle(np.mean(np.exp(2j * np.pi * (time - ref) / period)))
                    / (2 * np.pi)
                )
                for role, time in crossings.items()
            }
            phases = {role: (phase - raw["p1"]) % 1 for role, phase in raw.items()}
            sorted_values = sorted(phases.values())
            spacing = np.diff([*sorted_values, sorted_values[0] + 1])
            separated = bool(
                np.max(np.abs(spacing - 1 / 3)) <= protocol["max_phase_spacing_error"]
            )
        result.append(
            {"proteins": rows, "phase_cycles": phases, "phase_separated": separated}
        )
    return result


def sustained(windows, protocol):
    first, late = windows
    if not all(window["phase_separated"] for window in windows):
        return False
    for role, initial in first["proteins"].items():
        current = late["proteins"][role]
        for metric, limit in (
            ("period_s", "max_extension_period_drift"),
            ("amplitude", "max_extension_amplitude_drift"),
            ("level", "max_extension_level_drift"),
        ):
            if abs(current[metric] - initial[metric]) > protocol[limit] * max(
                1, abs(initial[metric])
            ):
                return False
    return True


def compare_cycles(actual, expected, protocol):
    result = []
    for found, gold in zip(actual, expected, strict=True):
        values = {}
        for role, ref in gold["proteins"].items():
            observed = found["proteins"][role]
            if found["phase_cycles"] is None or gold["phase_cycles"] is None:
                return {"status": "FAIL", "condition": "missing sustained-cycle phase"}
            phase = found["phase_cycles"][role] - gold["phase_cycles"][role]
            values[role] = {
                "period": abs(observed["period_s"] / ref["period_s"] - 1),
                "amplitude": abs(observed["amplitude"] / ref["amplitude"] - 1),
                "phase": abs((phase + 0.5) % 1 - 0.5),
            }
        result.append(values)
    limits = {
        "period": protocol["max_method_period_drift"],
        "amplitude": protocol["max_method_amplitude_drift"],
        "phase": protocol["max_method_phase_drift_cycles"],
    }
    passed = all(
        value <= limits[key]
        for window in result
        for row in window.values()
        for key, value in row.items()
    )
    return {"status": "PASS" if passed else "FAIL", "windows": result}


def balance(case, grid, actual, expected, bounds):
    rows = {}
    rates = case["parameters"]
    populations = case["populations"]
    for k in range(1, 4):
        pools = [f"a{j}{k}" for j in range(1, 4)] + [f"e{k}"]
        weights = [*populations, 1]
        inventory = sum(
            w * expected[pool] for w, pool in zip(weights, pools, strict=True)
        )
        candidate = sum(
            w * actual[pool] for w, pool in zip(weights, pools, strict=True)
        )
        net = populations[k - 1] * rates["signal_synthesis"][k - 1] * expected[f"p{k}"]
        for j in range(3):
            net -= (
                populations[j]
                * rates["intracellular_signal_decay"][j][k - 1]
                * expected[pools[j]]
            )
        net -= rates["medium_signal_decay"][k - 1] * expected[pools[-1]]
        integral = np.r_[0.0, np.cumsum(np.diff(grid) * (net[:-1] + net[1:]) / 2)]
        residual = inventory - inventory[0] - integral
        error = candidate - candidate[0] - integral
        endpoint_bound = 2 * sum(
            w * bounds[p] for w, p in zip(weights, pools, strict=True)
        )
        envelope = np.abs(residual) + endpoint_bound
        rows[f"signal{k}"] = {
            "max_reference_quadrature_residual": float(np.max(np.abs(residual))),
            "final_reference_quadrature_residual": float(residual[-1]),
            "trajectory_endpoint_contribution": endpoint_bound,
            "max_candidate_to_envelope": float(np.max(np.abs(error) / envelope)),
            "status": "PASS" if np.all(np.abs(error) <= envelope) else "FAIL",
        }
    return rows


def components(job, grid, actual):
    case = job["case"]
    worst = 0
    conservation = []
    for seconds in job["reference_times"]:
        row = int(np.flatnonzero(grid == seconds).item())
        expected = reference.state(case["id"], seconds)
        found = [
            Decimal.from_float(float(actual[name][row])) for name in job["columns"]
        ]
        with localcontext() as ctx:
            ctx.prec = 80
            bounds = [Decimal("1e-9") + Decimal("1e-8") * abs(x) for x in expected]
            worst = max(
                worst,
                *(
                    float(abs(a - b) / bound)
                    for a, b, bound in zip(found, expected, bounds, strict=True)
                ),
            )
            if case["id"] == "community-closed-transport":
                exact_start = reference.state(case["id"], 0)
                for k in range(3):
                    positions = (6 + k, 9 + k, 12 + k, 15 + k)
                    weights = (*case["populations"], 1)
                    initial = sum(
                        w * exact_start[i]
                        for w, i in zip(weights, positions, strict=True)
                    )
                    observed = sum(
                        w * found[i] for w, i in zip(weights, positions, strict=True)
                    )
                    bound = sum(
                        w * bounds[i] for w, i in zip(weights, positions, strict=True)
                    )
                    conservation.append(
                        {
                            "signal": k + 1,
                            "time_s": seconds,
                            "error_to_bound": float(abs(observed - initial) / bound),
                        }
                    )
    passed = worst <= 1 and all(row["error_to_bound"] <= 1 for row in conservation)
    return {
        "status": "PASS" if passed else "FAIL",
        "max_error_to_bound": worst,
        "analytical_conservation": conservation,
    }


def state_ids(case):
    ids = [f"{role}{i}" for role in ("m", "p") for i in range(1, 4)]
    if "populations" in case:
        ids += [f"a{j}{k}" for j in range(1, 4) for k in range(1, 4)]
        ids += [f"e{k}" for k in range(1, 4)]
    return ids


def lift(value):
    if isinstance(value, dict):
        return {key: lift(item) for key, item in value.items()}
    if isinstance(value, list):
        return [lift(item) for item in value]
    return Decimal.from_float(value) if isinstance(value, float) else value


def centered(case, step, precision):
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = precision, ROUND_HALF_EVEN
        state = [jacobian.exact(value) for value in case["initial_counts"]]
        columns = []
        for i, value in enumerate(state):
            h = max(Decimal(1), abs(value)) * step
            lo, hi = state.copy(), state.copy()
            lo[i], hi[i] = value - h, value + h
            below, above = reference.rhs(case, lo), reference.rhs(case, hi)
            columns.append(
                [(b - a) / (2 * h) for a, b in zip(below, above, strict=True)]
            )
        return list(zip(*columns, strict=True))


def max_gap(first, second):
    return max(
        abs(a - b)
        for left, right in zip(first, second, strict=True)
        for a, b in zip(left, right, strict=True)
    )


def indexed_probes(report, probes, backend):
    indexed = {row["case"]: row for row in report["jacobians"]}
    if len(indexed) != len(report["jacobians"]) or set(indexed) != {
        probe["id"] for probe in probes
    }:
        raise ValueError(f"{backend} Jacobian probes differ")
    return indexed


def jacobians(sciml, *, scipy=None):
    probes = json.loads((SPEC / "equation-probes.json").read_bytes())["cases"]
    julia = indexed_probes(sciml, probes, "SciML")
    if scipy is not None:
        python = indexed_probes(scipy, probes, "SciPy")
        return compare_jacobians(
            probes,
            {
                case["id"]: {"SciPy": python[case["id"]], "SciML": julia[case["id"]]}
                for case in probes
            },
        )
    scipy_roles = {
        case["template"]: {
            label: state for state, label in case["reference_state_by_fir_id"].items()
        }
        for case in json.loads(CATALOG.read_bytes())["cases"]
    }
    observed = {}
    for case in probes:
        _, jac = study.field(case)
        mapping = scipy_roles[case["id"].removeprefix("asymmetric-")]
        scipy_ids = [mapping[label] for label in study.labels(case)]
        observed[case["id"]] = {
            "SciPy": {
                "row_state_ids": scipy_ids,
                "column_state_ids": scipy_ids,
                "matrix": jac(
                    0, np.array(case["initial_counts"], dtype=float)
                ).tolist(),
            },
            "SciML": julia[case["id"]],
        }
    return compare_jacobians(probes, observed)


def compare_jacobians(probes, observed):
    rows = {}
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = 160, ROUND_HALF_EVEN
        for case in probes:
            ids = state_ids(case)
            lifted = lift(case)
            coarse = centered(lifted, Decimal("1e-20"), 160)
            refined = centered(lifted, Decimal("1e-22"), 160)
            lower_precision = centered(lifted, Decimal("1e-22"), 80)
            rows[case["id"]] = {
                "row_state_ids": ids,
                "column_state_ids": ids,
                "reference": [[str(value) for value in row] for row in refined],
                "max_refinement_gap": str(max_gap(refined, coarse)),
                "max_precision_gap": str(max_gap(refined, lower_precision)),
                "backends": {
                    name: matrix | jacobian.compare(ids, refined, matrix)
                    for name, matrix in observed[case["id"]].items()
                },
            }
    return {
        "absolute_s_inverse": str(jacobian.ABSOLUTE),
        "relative": str(jacobian.RELATIVE),
        "probes": rows,
    }


def report(folder, archive):
    plan = inputs()
    if json.loads((folder / "inputs.json").read_bytes()) != plan:
        raise ValueError("study inputs differ")
    scipy, sciml = [
        json.loads((folder / filename).read_bytes())
        for filename in ("scipy.json", "sciml.json")
    ]
    if sciml["input_sha256"] != digest((folder / "inputs.json").read_bytes()):
        raise ValueError("SciML inputs fingerprint mismatch")

    def read_trace(receipt, job):
        raw = (folder / receipt["trace"]).read_bytes()
        if digest(raw) != receipt["sha256"]:
            raise ValueError("study trace fingerprint mismatch")
        return trace(raw, job["columns"])

    return {
        "trajectory_limit": LIMIT,
        "jacobians": jacobians(sciml),
        "runs": compare_runs(plan, scipy["runs"] + sciml["runs"], archive, read_trace),
    }


def compare_runs(plan, receipts, archive, read_trace):
    protocol = json.loads((HERE.parent / "cases.json").read_bytes())["protocol"]
    catalog = json.loads(CATALOG.read_bytes())
    if digest(archive.read_bytes()) != catalog["source_artifact_sha256"]:
        raise ValueError("P09 archive fingerprint mismatch")
    references = {}
    with ZipFile(archive) as full:
        for case in catalog["cases"]:
            raw = full.read("independent-rk4/" + case["trace_file"])
            if digest(raw) != case["trace_sha256"]:
                raise ValueError("P09 trace fingerprint mismatch")
            mapping = case["reference_state_by_fir_id"]
            job = next(x for x in plan["runs"] if x["case"]["id"] == case["template"])
            grid, cells = trace(raw, job["columns"])
            references[case["template"]] = (
                grid,
                mapping,
                {role: cells[column] for role, column in mapping.items()},
            )

    keyed = {(row["case"]["id"], row["setting"]): row for row in plan["runs"]}
    recorded = {(row["case"], row["setting"], row["method"]) for row in receipts}
    expected_rows = {
        (case, setting, method)
        for case, setting in keyed
        for method in ("DOP853", "Radau", "Tsit5", "Rodas5P")
    }
    if recorded != expected_rows or len(receipts) != len(expected_rows):
        raise ValueError("missing, extra or duplicate method run")
    results = []
    for receipt in receipts:
        job = keyed[receipt["case"], receipt["setting"]]
        case = job["case"]
        row = {"run": receipt, "role": job["role"]}
        results.append(row)
        if receipt["status"] != "PASS":
            row["status"] = "FAIL"
            continue
        grid, cells = read_trace(receipt, job)
        if not np.array_equal(
            grid,
            np.arange(0, job["end_s"] + job["sample_step_s"] / 2, job["sample_step_s"]),
        ):
            raise ValueError("study trace grid mismatch")
        if job["role"] == "component":
            row.update(components(job, grid, cells))
            continue
        proteins = {f"p{i}": cells[f"protein_{i}"] for i in range(1, 4)}
        metrics = windows(grid, proteins, case, protocol)
        row.update(windows=metrics, sustained=sustained(metrics, protocol))
        if job["role"] == "control":
            row["status"] = "FAIL" if row["sustained"] else "PASS"
            continue
        ref_grid, mapping, reference_cells = references[case["id"]]
        if not np.array_equal(grid, ref_grid):
            raise ValueError("reference grid mismatch")
        actual = {role: cells[column] for role, column in mapping.items()}
        bounds = {
            role: LIMIT * max(1, float(np.max(np.abs(reference_cells[role]))))
            for role in mapping
        }
        row["trajectory_error_to_bound"] = {
            role: float(
                np.max(np.abs(actual[role] - reference_cells[role])) / bounds[role]
            )
            for role in mapping
        }
        ref_metrics = windows(
            grid, {role: reference_cells[role] for role in proteins}, case, protocol
        )
        row["reference_windows"] = ref_metrics
        row["cycle_comparison"] = compare_cycles(metrics, ref_metrics, protocol)
        row["balance"] = (
            balance(case, grid, actual, reference_cells, bounds)
            if "populations" in case
            else {}
        )
        passed = (
            row["sustained"]
            and sustained(ref_metrics, protocol)
            and max(row["trajectory_error_to_bound"].values()) <= 1
            and row["cycle_comparison"]["status"] == "PASS"
            and all(signal["status"] == "PASS" for signal in row["balance"].values())
        )
        row["status"] = "PASS" if passed else "FAIL"
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=type(HERE))
    parser.add_argument("p09_archive", type=type(HERE))
    args = parser.parse_args()
    result = report(args.folder, args.p09_archive)
    write_json(args.folder / "comparison.json", result)
    failures = [row["run"] for row in result["runs"] if row["status"] == "FAIL"]
    print(f"{len(result['runs']) - len(failures)} PASS / {len(failures)} FAIL")
    for run in failures:
        print(
            run["case"],
            run["method"],
            run["setting"],
            run.get("condition", "comparison gate"),
        )
    jacobian_failures = []
    for probe, row in result["jacobians"]["probes"].items():
        for backend, comparison in row["backends"].items():
            worst = comparison["worst_entry"]
            print(
                f"{probe} {backend} Jacobian {comparison['status']}: "
                f"{worst['row_state_id']}/{worst['column_state_id']} "
                f"error/bound={float(worst['error_to_bound']):.6g}"
            )
            if comparison["status"] == "FAIL":
                jacobian_failures.append((probe, backend))
    if failures or jacobian_failures:
        raise SystemExit(1)
