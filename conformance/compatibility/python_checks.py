"""Run P06 production and readback checks with the installed wheel."""

import argparse
import json
import sys
from dataclasses import replace
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from runpy import run_path

import fenix
from fenix import community, oscillators, results, ssa
from fenix.bioir import BioIRValidationError, DesignDocument, ExperimentDocument
from fenix.compiler import compile_experiment
from fenix.execution import (
    ExecutionValidationError,
    ODEExecutionError,
    ODEExecutionSpec,
    solve_ode,
)
from fenix.fir import FIRDocument, FIRValidationError
from fenix.ssa.ode import (
    read_p05_ode_execution_spec,
    read_p05_ode_run_record,
    run_p05_ode,
)

ROOT = Path(__file__).resolve().parents[2]
MATRIX = json.loads(
    (ROOT / "spec/compatibility/compatibility-matrix.json").read_bytes()
)
SSA_EXAMPLE = ROOT / "packages/python/examples/p05/ssa_example.py"
FIXTURES = {
    "m1": (community, "community/wire-candidates/two-strain-transient"),
    "p10-single-cell": (oscillators, "oscillators/examples/single-cell"),
    "p10-three-strain": (oscillators, "oscillators/examples/three-strain"),
}
UNKNOWN = "999.0.0"


def dump(value):
    return json.dumps(value).encode()


def changed(raw, path, value=UNKNOWN):
    data = json.loads(raw)
    target = data
    for name in path[:-1]:
        target = target[name]
    assert target[path[-1]] != value
    target[path[-1]] = value
    return dump(data)


def reject(error, category, read, *args, **kwargs):
    try:
        read(*args, **kwargs)
    except error as failure:
        assert failure.category in category, str(failure)
    else:
        raise AssertionError(f"{read} accepted an unsupported input")


def write(folder, **documents):
    folder.mkdir(parents=True, exist_ok=False)
    for name, raw in documents.items():
        (folder / f"{name}.json").write_bytes(
            raw.encode() if isinstance(raw, str) else raw
        )


def produce(row, method, out):
    family = row["family"]
    if family == "m0":
        example = run_path(str(ROOT / "examples/m0/production_decay.py"))
        case = "baseline-five"
        experiment = example["build_experiment"](case)
        spec = example["execution_settings"](case, method)
        reject(
            FIRValidationError,
            {"UNSUPPORTED_PROFILE"},
            solve_ode,
            compile_experiment(experiment).model,
            replace(spec, profile="ssa"),
        )
        example["save_run"](experiment, spec, out)
        return
    if family == "p05-direct-ssa":
        run_path(str(SSA_EXAMPLE))["run"]("immigration-death", out, 2)
        return
    if family == "p05-python-ode":
        packet = run_path(str(ROOT / "conformance/p05_python_ode/installed.py"))
        matrix, _ = packet["packet"]()
        case = next(
            item for item in matrix["cases"] if item["id"] == "immigration-death"
        )
        design, experiment, fir = packet["authored"](case)
        options = matrix["settings"]
        raw = dump(
            {
                "kind": "P05ODEExecutionSpec",
                "schema_version": "0.1.0",
                "profile": row["profile"],
                "observation_times": [float.fromhex(t) for t in case["grid"]],
                "rtol": float.fromhex(options["rtol"]),
                "atol": float.fromhex(options["atol"]),
                "max_step": float.fromhex(options["max_step"]),
                "max_nfev": options["max_nfev"],
            }
        )
        spec = read_p05_ode_execution_spec(raw)
        record = run_p05_ode(design, experiment, fir, spec)
        write(
            out,
            design=design.to_json(),
            experiment=experiment.to_json(),
            fir=fir.to_json(),
            execution=raw,
            manifest=record.manifest_bytes,
            result=record.result_bytes,
        )
        return
    api, relative = FIXTURES[family]
    fixture = ROOT / "spec" / relative
    design = (fixture / "design.json").read_bytes()
    experiment = (fixture / "experiment.json").read_bytes()
    source = api.Experiment.from_json(experiment, design=api.Design.from_json(design))
    fir = api.compile_experiment(source)
    spec = ODEExecutionSpec(
        time_grid=(0.0, 1.0),
        method=method,
        rtol=1e-10,
        atol=1e-12,
        max_step=1.0,
        max_nfev=100_000,
    )
    reject(
        ODEExecutionError,
        {"UNSUPPORTED_PROFILE"},
        api.solve_ode,
        fir,
        replace(spec, profile="ssa"),
    )
    record = api.run_experiment(source, spec)
    write(
        out,
        design=design,
        experiment=experiment,
        fir=fir.to_json(),
        manifest=record.manifest_bytes,
        result=record.result_bytes,
    )


def verify(row, folder):
    family = row["family"]
    wire = MATRIX["wire_sets"][MATRIX["families"][family]["wire_set"]]
    design, experiment, fir, manifest, result = (
        (folder / f"{name}.json").read_bytes()
        for name in ("design", "experiment", "fir", "manifest", "result")
    )
    header = json.loads(manifest)
    profile_header = "execution" if family == "p05-python-ode" else "backend"
    assert header[profile_header]["profile"] == row["profile"]
    assert header["schema_version"] == wire["manifest"]
    assert json.loads(result)["schema_version"] == wire["result"]
    assert json.loads(fir)["model"]["schema_version"] == wire["fir"]
    assert all(
        json.loads(raw)["content"]["schema_version"] == wire[key]
        for raw, key in ((design, "design"), (experiment, "experiment"))
    )
    if family.startswith("p05"):
        source_design = ssa.read_design(design)
        source_experiment = ssa.read_experiment(experiment, source_design)
        source_fir = ssa.read_fir(
            fir, design=source_design, experiment=source_experiment
        )
        assert (
            json.loads(source_fir.identity_bytes)["canonicalization_version"]
            == wire["canonicalization"]
        )
        bridge = family == "p05-python-ode"
        spec_reader = read_p05_ode_execution_spec if bridge else ssa.read_execution_spec
        spec_raw = (folder / "execution.json").read_bytes()
        spec = spec_reader(spec_raw)
        reader = read_p05_ode_run_record if bridge else ssa.read_run_record
        context = {
            "design": source_design,
            "experiment": source_experiment,
            "fir": source_fir,
            "spec": spec,
        }
        record = reader(manifest, result, **context)
        assert (record.manifest_bytes, record.result_bytes) == (manifest, result)
        for key in ("schema_version", "profile"):
            reject(ssa.SSAError, {"capability"}, spec_reader, changed(spec_raw, (key,)))
        reject(
            ssa.SSAError,
            {"capability"},
            ssa.read_design,
            changed(design, ("content", "schema_version")),
        )
        reject(
            ssa.SSAError,
            {"capability"},
            ssa.read_fir,
            changed(fir, ("model", "schema_version")),
        )
        reject(
            ssa.SSAError,
            {"capability", "input"},
            reader,
            changed(manifest, ("schema_version",)),
            result,
            **context,
        )
        changed_result = changed(result, ("schema_version",))
        reject(
            ssa.SSAError,
            {"capability", "input"},
            reader,
            changed(manifest, ("result_sha256",), sha256(changed_result).hexdigest()),
            changed_result,
            **context,
        )
        profile_key = ("execution" if bridge else "backend", "profile")
        reject(
            ssa.SSAError,
            {"capability", "input"},
            reader,
            changed(manifest, profile_key),
            result,
            **context,
        )
        return

    assert header["fir"]["canonicalization_version"] == wire["canonicalization"]
    if family == "m0":
        source_design = DesignDocument.from_json(design)
        source = ExperimentDocument.from_json(experiment, designs=(source_design,))
        FIRDocument.from_json(fir, design=source_design, experiment=source)
        reader = results.RunRecord.from_json
        if "python" not in row["readers"]:
            reject(
                results.ResultValidationError,
                {"UNSUPPORTED_PROFILE"},
                reader,
                manifest,
                result,
                experiment=source,
            )
            return
        record = reader(manifest, result, experiment=source)
        error = results.ResultValidationError
        reject(
            BioIRValidationError,
            {"SCHEMA"},
            DesignDocument.from_json,
            changed(design, ("content", "schema_version")),
        )
        reject(
            FIRValidationError,
            {"SCHEMA"},
            FIRDocument.from_json,
            changed(fir, ("model", "schema_version")),
        )
        assert record.result_bytes == result
        assert record.manifest.to_json().encode() == manifest

        def read_pair(manifest, result):
            return reader(manifest, result, experiment=source)
    else:
        api, _ = FIXTURES[family]
        source = api.Experiment.from_json(
            experiment, design=api.Design.from_json(design)
        )
        api.FIR.from_json(fir, experiment=source)
        reader = api.RunRecord.from_json
        error = (
            api.CommunityValidationError
            if api is community
            else api.OscillatorValidationError
        )
        record = reader(result, manifest, experiment=source)
        assert (record.manifest_bytes, record.result_bytes) == (manifest, result)
        reject(
            error,
            {"SCHEMA", "UNSUPPORTED_VERSION"},
            api.Design.from_json,
            changed(design, ("content", "schema_version")),
        )
        reject(
            error,
            {"SCHEMA", "UNSUPPORTED_VERSION"},
            api.FIR.from_json,
            changed(fir, ("model", "schema_version")),
            experiment=source,
        )

        def read_pair(manifest, result):
            return reader(result, manifest, experiment=source)

    for key, categories in (
        (("schema_version",), {"SCHEMA", "UNSUPPORTED_VERSION"}),
        (
            ("backend", "profile"),
            {"SCHEMA", "UNSUPPORTED_PROFILE", "UNSUPPORTED_BACKEND"},
        ),
        (
            ("fir", "canonicalization_version"),
            {"SCHEMA", "IDENTITY", "UNSUPPORTED_VERSION"},
        ),
    ):
        reject(error, categories, read_pair, changed(manifest, key), result)
    changed_result = changed(result, ("schema_version",))
    reject(
        error,
        {"SCHEMA", "UNSUPPORTED_VERSION"},
        read_pair,
        changed(manifest, ("output", "sha256"), sha256(changed_result).hexdigest()),
        changed_result,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("produce", "read"))
    parser.add_argument("exchange", type=Path)
    args = parser.parse_args()
    package = MATRIX["packages"]["python"]
    assert MATRIX["status"] == "ratified"
    assert (
        version(package["distribution"])
        == fenix.__version__
        == package["candidate_version"]
    )
    assert Path(fenix.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    assert sys.prefix != sys.base_prefix
    reject(
        ExecutionValidationError,
        {"UNSUPPORTED_METHOD"},
        ODEExecutionSpec,
        time_grid=(0.0,),
        rtol=1e-10,
        atol=1e-12,
        max_step=1.0,
        max_nfev=1,
        method="unknown",
    )
    for row in MATRIX["execution"]:
        if args.mode == "produce" and row["producer"] != "python":
            continue
        for method in row["methods"]:
            folder = args.exchange / row["id"] / method
            if args.mode == "produce":
                folder.parent.mkdir(parents=True, exist_ok=True)
                produce(row, method, folder)
            verify(row, folder)
            print(f"PASS {args.mode} {row['id']}/{method}", flush=True)


if __name__ == "__main__":
    main()
