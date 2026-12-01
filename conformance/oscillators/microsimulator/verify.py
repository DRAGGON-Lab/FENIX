"""Verify two exported Runs with MicroSimulator and the accepted P09 archive."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from copy import deepcopy
from itertools import pairwise
from pathlib import Path
from zipfile import ZipFile

import microsimulator as ms
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "spec/oscillators/examples"
SINGLE = EXAMPLES / "single-cell"
STATES = ("m1", "m2", "m3", "p1", "p2", "p3")
GROUPS = {
    "basal": "b",
    "induced": "h",
    "mrna_decay": "gm",
    "translation": "beta",
    "protein_decay": "gp",
    "threshold_density": "K",
    "hill_n": "n",
}
TIMES = np.arange(0, 40_001, 5)
U = 2**-24


def require(condition, description):
    if not condition:
        raise ValueError(description)


def load(path):
    return json.loads(path.read_bytes())


def source_case(design, experiment):
    """Read the verified documents independently of the exporter and FENIX."""
    (owner,) = design["content"]["owners"]
    roles = {row["role"]: row["id"] for row in owner["species"]}
    declarations = {row["role"]: row["id"] for row in design["content"]["parameters"]}
    amounts = {
        row["target"]["species"]: row["value"]
        for row in experiment["content"]["initial_counts"]
    }
    values = {
        row["parameter"]: row["value"] for row in experiment["content"]["parameters"]
    }
    return roles, {
        "cell_volume_L": owner["volume"]["value"],
        "initial_counts": [amounts[roles[role]] for role in STATES],
        "parameters": {
            key: [values[declarations[f"{prefix}{i}"]] for i in (1, 2, 3)]
            for key, prefix in GROUPS.items()
        },
    }


def reference(archive):
    catalog = load(EXAMPLES / "positive-time/catalog.json")
    entry = next(row for row in catalog["cases"] if row["template"] == "single-cell")
    with archive.open("rb") as stream:
        archive_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    require(archive_sha == catalog["source_artifact_sha256"], "P09 archive digest")
    with ZipFile(archive) as source:
        raw = source.read(f"independent-rk4/{entry['trace_file']}")
    require(
        hashlib.sha256(raw).hexdigest() == entry["trace_sha256"], "P09 trace digest"
    )
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
        stream = io.TextIOWrapper(compressed, encoding="ascii")
        header = next(csv.reader([stream.readline()]))
        columns = [
            header.index(entry["reference_state_by_fir_id"][state]) for state in STATES
        ]
        rows = np.loadtxt(stream, delimiter=",", usecols=[0, *columns])
    window = rows[rows[:, 0] <= TIMES[-1]]
    require(np.array_equal(window[:, 0], TIMES), "P09 reference sample grid")
    return window[:, 1:], {
        "archive_sha256": archive_sha,
        "trace_sha256": entry["trace_sha256"],
    }


def open_cpu(document):
    issues = ms.validate_document(document)
    require(not issues, f"MicroSimulator validation failed: {issues}")
    model = ms.Model.from_definition(document)
    require(model.backend.kind == ms.BackendKind.CPU, "expected the CPU backend")
    require(model.cell_count == 1, "expected one cell")
    return model


def levels(model, species):
    return np.array([model.levels(symbol)[0] for symbol in species], dtype=np.float64)


def derivative_terms(case):
    mrna, protein = np.reshape(case["initial_counts"], (2, 3))
    p = {key: np.array(values) for key, values in case["parameters"].items()}
    sensor = protein[[2, 0, 1]] / case["cell_volume_L"]
    regulated = p["induced"] / (1 + (sensor / p["threshold_density"]) ** p["hill_n"])
    zero = np.zeros(3)
    return np.column_stack(
        (
            np.concatenate((p["basal"], p["translation"] * mrna)),
            np.concatenate((regulated, zero)),
            -np.concatenate((p["mrna_decay"] * mrna, p["protein_decay"] * protein)),
        )
    )


def check_initial(document, design, experiment, case, roles):
    model = open_cpu(document)
    model_spec = document["spec"]["model"]["spec"]
    ext = model_spec["extensions"]["FENIX_p10_export"]
    for kind, source in (("design", design), ("experiment", experiment)):
        content = source["content"]
        expected = {key: content[key] for key in ("id", "revision", "schema_version")}
        require(
            ext[kind] == {**expected, "digest": source["digest"]}, f"{kind} reference"
        )
    require(ext["state_to_species"] == roles, "source species mapping")
    require(ext["source_volume_l"] == case["cell_volume_L"], "source volume")
    radius, length = float(model.radii()[0]), float(model.lengths()[0])
    volume = math.pi * radius**2 * (length + 2 * radius)
    require(ext["conversion_volume_um3"] == volume, "loaded founder conversion volume")
    require(length == 4 * radius, "founder geometry ratio")
    species = [ms.Species(roles[state]) for state in STATES]
    initial = np.array(case["initial_counts"])
    observed = levels(model, species)
    require(
        np.array_equal(observed, (initial / volume).astype(np.float32)),
        "initial concentrations",
    )

    dt = document["spec"]["timeStep"]
    terms = derivative_terms(case)
    expected_rhs = terms.sum(axis=1)
    model.step(dt)
    count_step = volume * levels(model, species)
    update_error = abs(count_step - (initial + dt * expected_rhs))
    bound = 32 * U * (abs(initial) + dt * abs(terms).sum(axis=1))
    require(
        np.all(update_error <= bound),
        "initial Euler update differs from the independent RHS",
    )
    return {
        "fir_digest": ext["fir_digest"],
        "conversion_volume_um3": volume,
        "initial_counts": dict(zip(STATES, volume * observed, strict=True)),
        "expected_derivative_count_per_s": dict(zip(STATES, expected_rhs, strict=True)),
        "observed_first_step_slope_count_per_s": dict(
            zip(STATES, (count_step - volume * observed) / dt, strict=True)
        ),
        "first_step_abs_count_error": dict(zip(STATES, update_error, strict=True)),
    }


def gfp_control(document, volume):
    """Run the independent GFP affine case through the same native loader."""
    control = deepcopy(document)
    spec = control["spec"]["model"]["spec"]
    del spec["extensions"]
    (strain,) = spec["strains"]
    (founder,) = strain["founders"]
    production, decay, starting = 10 / volume, 0.1, 5 / volume
    species = ms.Species("GFP")
    founder["species"] = [{"name": "GFP", "value": starting}]
    strain["expression"] = [
        {
            "name": "GFP",
            "value": {
                "op": "Subtract",
                "args": [
                    production,
                    {"op": "Multiply", "args": [decay, {"species": "GFP"}]},
                ],
            },
        }
    ]
    model = open_cpu(control)
    dt = control["spec"]["timeStep"]
    factor = 1 - dt * decay
    steady = production / decay
    budget = U * abs(starting)
    measurements = []
    observed = float(model.levels(species)[0])
    max_error = 0.0
    for step in range(int(100 / dt) + 1):
        time = step * dt
        exact_euler = steady + (starting - steady) * factor**step
        error = abs(observed - exact_euler)
        require(error <= budget, f"GFP rounding budget at {time} s")
        max_error = max(error, volume * error)
        if time in (0, 1, 10, 100):
            exact_ode = steady + (starting - steady) * math.exp(-decay * time)
            measurements.append(
                {
                    "time_s": time,
                    "cpu_count": volume * observed,
                    "euler_count": volume * exact_euler,
                    "continuous_count": volume * exact_ode,
                }
            )
        if time < 100:
            budget = abs(factor) * budget + 8 * U * (
                abs(observed) + dt * (abs(production) + abs(decay * observed))
            )
            model.step(dt)
            observed = float(model.levels(species)[0])
    return {"max_abs_count_error_from_euler": max_error, "samples": measurements}


def cycles(values):
    time = TIMES[TIMES >= 10_000]
    values = values[TIMES >= 10_000]
    midpoint = (values.max() + values.min()) / 2
    up = np.flatnonzero((values[:-1] < midpoint) & (values[1:] >= midpoint))
    crossings = time[up] + (time[up + 1] - time[up]) * (
        (midpoint - values[up]) / (values[up + 1] - values[up])
    )
    complete = max(0, len(up) - 1)
    if not complete:
        return {"cycles": 0, "period_s": None, "amplitude_count": None}
    ranges = [np.ptp(values[a + 1 : b + 1]) for a, b in pairwise(up[-7:])]
    return {
        "cycles": complete,
        "period_s": float(np.diff(crossings)[-6:].mean()),
        "amplitude_count": float(np.mean(ranges)),
    }


def compare(document, expected, ext, denominator):
    document = deepcopy(document)
    dt = 1 / denominator
    document["spec"]["timeStep"] = dt
    document["spec"]["stop"]["steps"] = int(TIMES[-1] / dt)
    model = open_cpu(document)
    species = [ms.Species(ext["state_to_species"][key]) for key in STATES]
    observed = np.empty(expected.shape)
    observed[0] = levels(model, species)
    for row, time in enumerate(TIMES[1:], 1):
        model.run(5 * denominator, dt)
        require(
            model.time == time and model.completed_steps == time * denominator,
            f"CPU grid at {time} s",
        )
        observed[row] = levels(model, species)
    require(model.cell_count == 1, "the founder count changed")
    observed *= ext["conversion_volume_um3"]
    require(
        np.all(np.isfinite(observed) & (observed >= 0)), "invalid reconstructed counts"
    )
    errors = np.max(abs(observed - expected), axis=0) / np.maximum(
        1, np.max(abs(expected), axis=0)
    )
    metrics = {}
    for state, expected_state, observed_state in zip(
        STATES, expected.T, observed.T, strict=True
    ):
        ref, cpu = cycles(expected_state), cycles(observed_state)
        differences = {
            key: (
                cpu[key] - ref[key]
                if cpu[key] is not None and ref[key] is not None
                else None
            )
            for key in ("period_s", "amplitude_count")
        }
        metrics[state] = {
            "reference": ref,
            "cpu": cpu,
            "cpu_minus_reference": differences,
        }
    return {
        "step_s": dt,
        "samples_per_state": len(TIMES),
        "max_peak_scaled_error": float(max(errors)),
        "state_peak_scaled_errors": dict(zip(STATES, errors, strict=True)),
        "cycles": metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("changed", type=Path)
    parser.add_argument("changed_experiment", type=Path)
    parser.add_argument("reference_archive", type=Path)
    parser.add_argument("--microsimulator-revision", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    design = load(SINGLE / "design.json")
    baseline_source = load(SINGLE / "experiment.json")
    roles, case = source_case(design, baseline_source)
    catalog = load(ROOT / "conformance/oscillators/cases.json")
    accepted = next(row for row in catalog["cases"] if row["id"] == "single-cell")
    require(
        case == {key: accepted[key] for key in case},
        "baseline inputs differ from the accepted case",
    )

    baseline = ms.read_document(args.baseline)
    baseline_initial = check_initial(baseline, design, baseline_source, case, roles)
    changed_source = load(args.changed_experiment)
    changed_roles, changed_case = source_case(design, changed_source)
    require(changed_case["parameters"] != case["parameters"], "changed rates required")
    require(
        changed_case["initial_counts"] != case["initial_counts"],
        "changed initial counts required",
    )
    require(
        np.all(derivative_terms(changed_case).sum(axis=1) != 0),
        "changed derivatives must all be nonzero",
    )
    changed_initial = check_initial(
        ms.read_document(args.changed),
        design,
        changed_source,
        changed_case,
        changed_roles,
    )
    ext = baseline["spec"]["model"]["spec"]["extensions"]["FENIX_p10_export"]
    expected, pins = reference(args.reference_archive)
    runs = [
        compare(baseline, expected, ext, denominator) for denominator in (16, 32, 64)
    ]
    coarse, middle, fine = (row["max_peak_scaled_error"] for row in runs)
    passed = coarse > middle > fine and fine <= 0.05
    report = {
        "status": "PASS" if passed else "FAIL",
        "microsimulator_revision": args.microsimulator_revision,
        "reference": pins,
        "initial": {"baseline": baseline_initial, "changed": changed_initial},
        "gfp_control": gfp_control(baseline, ext["conversion_volume_um3"]),
        "runs": runs,
    }
    with args.report.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")
    print(
        f"{report['status']}: maximum peak-scaled errors {coarse:.5%}, {middle:.5%}, {fine:.5%}"
    )
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
