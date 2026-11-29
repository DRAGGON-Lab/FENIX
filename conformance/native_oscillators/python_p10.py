"""Run the P10 public API through an isolated installation of the Python wheel."""

import argparse
import copy
import hashlib
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fenix import oscillators as p10
from fenix.bioir import BioIRValidationError, DesignDocument
from fenix.oscillators import _execution, _results

METHODS = {"python": ("DOP853", "Radau"), "julia": ("Tsit5", "Rodas5P")}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def write_report(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, allow_nan=False, indent=2)
        handle.write("\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sources(contents):
    design = p10.Design.from_content(contents["design"])
    content = copy.deepcopy(contents["experiment"])
    content["design"] = {
        key: design.reference[key] for key in ("id", "revision", "digest")
    }
    return design, p10.Experiment.from_content(content, design=design)


def experiment_from(folder):
    design = p10.Design.from_json((folder / "design.json").read_bytes())
    return p10.Experiment.from_json(
        (folder / "experiment.json").read_bytes(), design=design
    )


def settings(job, method, *, grid=None):
    return p10.ODEExecutionSpec(
        time_grid=tuple(
            map(
                float,
                np.arange(
                    0.0, job["end_s"] + job["sample_step_s"] / 2, job["sample_step_s"]
                ),
            )
        )
        if grid is None
        else tuple(grid),
        method=method,
        rtol=job["rtol"],
        atol=job["atol"],
        max_step=job["max_step_s"],
        max_nfev=job["max_nfev"],
    )


def captured(experiment, spec):
    with (
        patch.object(
            _results, "compile_experiment", wraps=p10.compile_experiment
        ) as compile_call,
        patch.object(_results, "solve_ode", wraps=p10.solve_ode) as solve_call,
    ):
        record = p10.run_experiment(experiment, spec)
    require(
        (compile_call.call_count, solve_call.call_count) == (1, 1),
        "capture call counts",
    )
    return record, compile_call.call_count, solve_call.call_count


def readback(folder, experiment):
    raw = (folder / "result.json").read_bytes()
    manifest = (folder / "manifest.json").read_bytes()
    with (
        patch.object(
            _results, "compile_experiment", wraps=p10.compile_experiment
        ) as compile_call,
        patch.object(
            _results, "solve_ode", side_effect=AssertionError("readback solved")
        ) as solve_call,
    ):
        record = p10.RunRecord.from_json(raw, manifest, experiment=experiment)
    require(
        (compile_call.call_count, solve_call.call_count) == (1, 0),
        "readback call counts",
    )
    require(
        record.result_bytes == raw and record.manifest_bytes == manifest,
        "transport bytes changed",
    )
    return record, compile_call.call_count, solve_call.call_count


def jacobians(plan, probes):
    solve_backend = _execution.solve_ivp
    results = []
    for name, contents in probes.items():
        _, experiment = sources(contents)
        fir = p10.compile_experiment(experiment)
        ids = [state["id"] for state in fir.normalized_model()["states"]]
        initial = np.array([contents["initial"][state] for state in ids])
        matrices = []

        def instrument(
            rhs, interval, y0, *, initial=initial, matrices=matrices, **kwargs
        ):
            callback = kwargs["jac"]
            matrix = callback(0.0, initial.copy()).tolist()
            matrices.append(matrix)
            return solve_backend(rhs, interval, y0, **kwargs)

        with patch.object(_execution, "solve_ivp", instrument):
            p10.solve_ode(fir, settings(plan["runs"][0], "Radau", grid=(0.0, 0.01)))
        (matrix,) = matrices
        results.append(
            {
                "case": name,
                "row_state_ids": ids,
                "column_state_ids": ids,
                "matrix": matrix,
            }
        )
    return results


def run(mode, output, revision):
    plan = load(output / "inputs.json")
    contents = load(output / "source-contents.json")
    runtime = "python" if mode == "produce" else "julia"
    rows = []
    for job in plan["runs"]:
        case = job["case"]["id"]
        for method in METHODS[runtime]:
            folder = output / case / job["setting"] / method
            if mode == "produce":
                design, experiment = sources(contents["runs"][case])
                folder.mkdir(parents=True)
                record, compiles, solves = captured(experiment, settings(job, method))
                fir = p10.compile_experiment(experiment)
                for name, raw in (
                    ("design.json", design.to_bytes()),
                    ("experiment.json", experiment.to_bytes()),
                    ("model.jcs", fir.model_bytes()),
                    ("identity.jcs", fir.identity_bytes()),
                    ("result.json", record.result_bytes),
                    ("manifest.json", record.manifest_bytes),
                ):
                    (folder / name).write_bytes(raw)
            else:
                experiment = experiment_from(folder)
                record, compiles, solves = readback(folder, experiment)
                fir = p10.compile_experiment(experiment)
                require(
                    fir.model_bytes() == (folder / "model.jcs").read_bytes(),
                    "peer model bytes differ",
                )
                require(
                    fir.identity_bytes() == (folder / "identity.jcs").read_bytes(),
                    "peer identity bytes differ",
                )
            rows.append(
                {
                    "case": case,
                    "setting": job["setting"],
                    "method": method,
                    "status": "PASS",
                    "compiles": compiles,
                    "solves": solves,
                    "result_sha256": sha(record.result_bytes),
                    "manifest_sha256": sha(record.manifest_bytes),
                    "fir_digest": fir.digest,
                    **{
                        field: sha((folder / filename).read_bytes())
                        for field, filename in (
                            ("design_sha256", "design.json"),
                            ("experiment_sha256", "experiment.json"),
                            ("model_sha256", "model.jcs"),
                        )
                    },
                }
            )
    report = {
        "runtime": "python",
        "mode": mode,
        "source_revision": revision,
        "input_sha256": sha((output / "inputs.json").read_bytes()),
        "source_contents_sha256": sha((output / "source-contents.json").read_bytes()),
        "package": str(Path(p10.__file__).resolve()),
        "runs": rows,
    }
    if mode == "produce":
        report["jacobians"] = jacobians(plan, contents["probes"])
    write_report(output / f"python-{mode}.json", report)


def catalog_entry(row, catalog):
    path = catalog / row["input"]
    raw = path.read_bytes()
    companions = {key: catalog / value for key, value in row["companions"].items()}
    operation = row["operation"]

    def original_design():
        return p10.Design.from_json(
            (catalog / "../examples/single-cell/design.json").read_bytes()
        )

    def pair():
        design = p10.Design.from_json(companions["design"].read_bytes())
        return p10.Experiment.from_json(
            companions["experiment"].read_bytes(), design=design
        )

    if operation == "legacy":
        DesignDocument.from_json(raw)
    elif operation == "design":
        kwargs = {}
        if "predecessor" in companions:
            kwargs["previous"] = p10.Design.from_json(
                companions["predecessor"].read_bytes()
            )
        require(
            p10.Design.from_json(raw, **kwargs).to_bytes() == raw,
            "source bytes changed",
        )
    elif operation == "experiment":
        design = p10.Design.from_json(companions["design"].read_bytes())
        previous = None
        if "predecessor" in companions:
            previous = p10.Experiment.from_json(
                companions["predecessor"].read_bytes(), design=original_design()
            )
        require(
            p10.Experiment.from_json(raw, design=design, previous=previous).to_bytes()
            == raw,
            "source bytes changed",
        )
    elif operation == "fir":
        context = pair() if "experiment" in companions else None
        fir = p10.FIR.from_json(raw, experiment=context)
        if "identity" in row:
            expected = row["identity"]
            require(
                fir.model_bytes() == (catalog / expected["model"]).read_bytes(),
                "literal model bytes differ",
            )
            require(
                fir.identity_bytes() == (catalog / expected["identity"]).read_bytes(),
                "literal identity bytes differ",
            )
            require(fir.digest == expected["digest"], "literal FIR digest differs")
        if row["id"] == "standalone-rebound":
            model = (catalog / "expected/three-strain.model.jcs").read_bytes()
            require(
                fir.model_bytes() != model,
                "changed parameter did not change model bytes",
            )
            require(
                fir.identity_bytes()
                != (catalog / "expected/three-strain.identity.jcs").read_bytes(),
                "changed parameter did not change identity bytes",
            )
    elif operation == "ode-result":
        fir = p10.FIR.from_json(companions["fir"].read_bytes())
        p10.ODEResult.from_json(raw, fir=fir)
    elif operation == "run-manifest":
        result = companions["result"].read_bytes()
        record = p10.RunRecord.from_json(result, raw, experiment=pair())
        require(
            record.result_bytes == result and record.manifest_bytes == raw,
            "literal transport changed",
        )
    else:
        raise ValueError(f"unknown catalog operation {operation}")


def audit_catalog(output, catalog):
    results = []
    for row in load(output / "catalog-routes.json"):
        operation = row["operation"]
        if operation in ("study", "independent_reference") or (
            operation == "legacy" and row["runtime"] != "Python"
        ):
            continue
        observed = ("accept", None, None)
        try:
            catalog_entry(row, catalog)
        except (p10.OscillatorValidationError, BioIRValidationError) as error:
            observed = ("reject", error.category, error.path)
        expected = row["expected"]
        target = (expected["outcome"], expected["category"], expected["pointer"])
        require(
            observed == target, f"{row['id']}: observed {observed}; expected {target}"
        )
        results.append(
            {
                "id": row["id"],
                "outcome": observed[0],
                "category": observed[1],
                "pointer": observed[2],
            }
        )
    write_report(output / "python-catalog.json", results)


def corrupt(output):
    original = output / "single-cell" / "baseline" / "DOP853"
    result = load(original / "result.json")
    manifest = load(original / "manifest.json")
    state = "p1"
    index = result["state_ids"].index(state)
    result["state_values"][1][index] += 10_000
    for column, state_id in enumerate(result["observable_state_ids"]):
        if state_id == state:
            result["observable_values"][1][column] = result["state_values"][1][index]
    raw = (json.dumps(result, allow_nan=False) + "\n").encode()
    manifest["output"]["sha256"] = sha(raw)
    folder = output / "corruption-control"
    folder.mkdir()
    (folder / "result.json").write_bytes(raw)
    (folder / "manifest.json").write_text(json.dumps(manifest, allow_nan=False) + "\n")
    record, compiles, solves = readback(folder, experiment_from(original))
    write_report(
        folder / "readback.json",
        {
            "status": "PASS",
            "compiles": compiles,
            "solves": solves,
            "result_sha256": sha(record.result_bytes),
            "manifest_sha256": sha(record.manifest_bytes),
        },
    )


def supplemental_report(output):
    reports = {}
    for kind, pattern in (("budgets", "*"), ("examples", "*/*")):
        reports[kind] = []
        for folder in sorted((output / kind).glob(pattern)):
            experiment = experiment_from(folder)
            record, _, _ = readback(folder, experiment)
            fir = p10.FIR.from_json(
                (folder / "fir.json").read_bytes(), experiment=experiment
            )
            result = record.result.to_dict()
            require(
                fir.digest == result["fir_digest"], "supplemental FIR identity differs"
            )
            reports[kind].append(
                {
                    "path": folder.relative_to(output).as_posix(),
                    "result_sha256": sha(record.result_bytes),
                    "manifest_sha256": sha(record.manifest_bytes),
                    "fir_digest": fir.digest,
                    "source_sha256": {
                        filename: sha((folder / filename).read_bytes())
                        for filename in ("design.json", "experiment.json", "fir.json")
                    },
                    "model": fir.normalized_model(),
                }
            )
    write_report(output / "supplemental-read.json", reports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("produce", "read", "catalog", "corrupt", "supplemental")
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--catalog", type=Path)
    args = parser.parse_args()
    require(
        sys.prefix != sys.base_prefix
        and Path(p10.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()),
        "P10 must load from the isolated wheel",
    )
    require(
        not os.environ.get("PYTHONPATH"), "clear PYTHONPATH for installed verification"
    )
    if args.mode == "catalog":
        audit_catalog(args.output, args.catalog)
    elif args.mode == "corrupt":
        corrupt(args.output)
    elif args.mode == "supplemental":
        supplemental_report(args.output)
    else:
        run(args.mode, args.output, args.revision)
