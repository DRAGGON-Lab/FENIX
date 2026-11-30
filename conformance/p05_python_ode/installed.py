"""Capture and check the seven affine cases from an installed runtime-only wheel."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import struct
import sys
from decimal import Decimal, localcontext
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile

import fenix
from fenix import ssa
from fenix.ssa.ode import P05ODEExecutionSpec, read_p05_ode_run_record, run_p05_ode

PACKET = Path(__file__).resolve().parent
ROOT = PACKET.parents[1]
PACKET_DIGEST = "938795f8bd312eee468f95c7f0eec0820d323695048bac5f427f790e8df01c58"
CHANNELS = {
    "birth": (None, "x"),
    "death": ("x", None),
    "x_to_y": ("x", "y"),
    "x_to_z": ("x", "z"),
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, allow_nan=False).encode()


def packet():
    checksums = (PACKET / "SHA256SUMS").read_bytes()
    assert sha(checksums) == PACKET_DIGEST
    for line in checksums.decode("ascii").splitlines():
        expected, path = line.split("  ")
        assert sha((ROOT / path).read_bytes()) == expected, path
    matrix = json.loads((PACKET / "matrix.json").read_bytes())
    expected = json.loads((PACKET / "expected.json").read_bytes())
    assert matrix["protocol"] == expected["protocol"]
    return matrix, expected["cases"]


def installation(wheel, requirements):
    source = Path(fenix.__file__).resolve().parent
    assert (
        source.is_relative_to(Path(sys.prefix).resolve())
        and sys.prefix != sys.base_prefix
    )
    with ZipFile(wheel) as archive:
        hashes = {
            name.removeprefix("fenix/").encode(): sha(archive.read(name))
            for name in archive.namelist()
            if name.startswith("fenix/") and name.endswith(".py")
        }
    assert hashes == {
        path.relative_to(source).as_posix().encode(): sha(path.read_bytes())
        for path in source.rglob("*.py")
    }
    frames = (
        key + b"\0" + hashes[key].encode("ascii") + b"\n" for key in sorted(hashes)
    )
    dependencies = {}
    for name in ("scipy", "numpy", "rfc8785"):
        installed = distribution(name)
        record = installed.read_text("RECORD")
        assert record is not None
        dependencies[name] = {
            "version": installed.version,
            "record_sha256": sha(record.encode()),
        }
    return {
        "path": str(source),
        "wheel_sha256": sha(wheel.read_bytes()),
        "lock_sha256": sha((ROOT / "packages/python/uv.lock").read_bytes()),
        "requirements_sha256": sha(requirements.read_bytes()),
        "dependencies": dependencies,
        "engine_build": f"fenix-bio/{distribution('fenix-bio').version} sha256:{sha(b''.join(frames))}",
        "source_hashes": {key.decode(): hashes[key] for key in sorted(hashes)},
    }


def authored(case):
    state_ids = sorted(case["initial"])
    rates = sorted(case["rates"])

    def participants(state):
        return [] if state is None else [{"state": state, "count": 1}]

    design = ssa.Design(
        {
            "kind": "Design",
            "schema_version": "0.4.0",
            "id": "affine_design",
            "revision": 1,
            "compartment": {"volume": 1, "unit": "L"},
            "capabilities": {"ode": True, "ssa": True},
            "states": [{"id": state, "unit": "molecule"} for state in state_ids],
            "parameters": [
                {"id": rate, "unit": "events/s" if rate == "birth" else "1/s"}
                for rate in rates
            ],
            "reactions": [
                {
                    "id": rate,
                    "microscopic_rate": rate,
                    "reactants": participants(CHANNELS[rate][0]),
                    "products": participants(CHANNELS[rate][1]),
                }
                for rate in rates
            ],
        }
    )
    experiment = ssa.Experiment(
        {
            "kind": "Experiment",
            "schema_version": "0.4.0",
            "id": "affine_experiment",
            "revision": 1,
            "design": design.reference,
            "parameters": [
                {"id": rate, "value": float.fromhex(case["rates"][rate])}
                for rate in rates
            ],
            "initial_counts": [
                {"state": state, "count": case["initial"][state]} for state in state_ids
            ],
            "observables": [
                {"id": name, "state": state}
                for name, state in case["observables"].items()
            ],
            "interventions": [],
        },
        design,
    )
    fir = ssa.compile_experiment(design, experiment)
    return design, experiment, fir


def shared(witness):
    raw = (ROOT / witness["path"]).read_bytes()
    assert sha(raw) == witness["sha256"]
    data = json.loads(raw)
    design = ssa.read_design(encode(data["design"]))
    exp = ssa.read_experiment(encode(data["experiment"]), design)
    fir = ssa.read_fir(
        encode(data["fir"]),
        design=design,
        experiment=exp,
        expected_digest=witness["fir_digest"],
    )
    assert design.digest == witness["design_digest"]
    assert exp.digest == witness["experiment_digest"]
    assert fir.identity_bytes == (ROOT / witness["identity_bytes_path"]).read_bytes()
    return design, exp, fir


def compare(result, expected, bound):
    for field in ("state_ids", "observable_ids"):
        assert result[field] == expected[field]
    categories = ("counts", "observables")
    ratios = []
    with localcontext() as ctx:
        ctx.prec = 75
        for i, row in enumerate(expected["rows"]):
            t = result["observation_times"][i]
            assert struct.pack(">d", t) == struct.pack(">d", float.fromhex(row["time"]))
            for field in categories:
                for measured, reference in zip(
                    result[field][i], row[field], strict=True
                ):
                    exact = Decimal(reference)
                    error = abs(Decimal.from_float(measured) - exact)
                    limit = Decimal(bound["absolute"]) + Decimal(
                        bound["relative"]
                    ) * abs(exact)
                    assert error <= limit, (
                        expected["id"],
                        t,
                        field,
                        measured,
                        reference,
                    )
                    ratios.append(error / limit)
    return {"samples": len(ratios), "max_error_ratio": str(max(ratios))}


def shared_ssa(output, inputs, spec, witness):
    design, exp, fir = inputs
    settings = witness["ssa"]
    sspec = ssa.SSAExecutionSpec(
        spec.observation_times,
        settings["replicates"],
        settings["budget"],
        settings["root_seed"],
        profile=settings["profile"],
    )
    # The JSON entry point verifies and executes the supplied, original FIR.
    original = json.loads((ROOT / witness["path"]).read_bytes())
    record = ssa.run_experiment_json(
        encode(original["design"]),
        encode(original["experiment"]),
        encode(sspec.to_dict()),
        fir_raw=encode(original["fir"]),
    )
    assert record.manifest["status"] == "success" and record.result_bytes is not None
    assert (
        ssa.read_run_record(
            record.manifest_bytes,
            record.result_bytes,
            design=design,
            experiment=exp,
            fir=fir,
            spec=sspec,
        )
        == record
    )
    assert (
        record.manifest["fir_digest"] == fir.digest
        and record.manifest["sources"] == fir.sources
    )
    (output / "birth.ssa.manifest.json").write_bytes(record.manifest_bytes)
    (output / "birth.ssa.result.json").write_bytes(record.result_bytes)
    rows = record.result["replicates"]
    result = []
    for i, time in enumerate(spec.observation_times):
        samples = [row["counts"][i][0] for row in rows]
        variance = statistics.variance(samples)
        result.append(
            {
                "time": time,
                "mean": statistics.mean(samples),
                "sample_variance": variance,
                "mean_standard_error": math.sqrt(variance / len(samples)),
            }
        )
    return result


def run(args):
    matrix, references = packet()
    output = args.output
    output.mkdir()
    receipt = installation(args.wheel, args.requirements)
    (output / "installation.json").write_bytes(encode(receipt))
    reports, uncertainty = [], None
    witness = matrix["shared_witness"]
    settings = matrix["settings"]
    for case, reference in zip(matrix["cases"], references, strict=True):
        name = case["id"]
        assert reference["id"] == name
        is_shared = name == witness["positive_horizon_case"]
        inputs = shared(witness) if is_shared else authored(case)
        design, exp, fir = inputs
        original = fir.to_json(), fir.identity_bytes, fir.digest, fir.sources
        spec = P05ODEExecutionSpec(
            observation_times=tuple(map(float.fromhex, case["grid"])),
            rtol=float.fromhex(settings["rtol"]),
            atol=float.fromhex(settings["atol"]),
            max_step=float.fromhex(settings["max_step"]),
            max_nfev=settings["max_nfev"],
            profile=matrix["profile"],
        )
        record = run_p05_ode(*inputs, spec)
        (output / f"{name}.design.json").write_bytes(design.to_json())
        (output / f"{name}.experiment.json").write_bytes(exp.to_json())
        (output / f"{name}.fir.json").write_bytes(fir.to_json())
        (output / f"{name}.fir.jcs").write_bytes(fir.identity_bytes)
        (output / f"{name}.ode.manifest.json").write_bytes(record.manifest_bytes)
        (output / f"{name}.ode.result.json").write_bytes(record.result_bytes)
        assert record.manifest["backend"]["engine_build"] == receipt["engine_build"]
        assert (
            record.manifest["backend"]["scipy_version"]
            == receipt["dependencies"]["scipy"]["version"]
        )
        assert (
            record.manifest["backend"]["numpy_version"]
            == receipt["dependencies"]["numpy"]["version"]
        )
        assert (
            record.manifest["fir"]["digest"] == fir.digest
            and record.manifest["sources"] == fir.sources
        )
        assert (
            read_p05_ode_run_record(
                record.manifest_bytes,
                record.result_bytes,
                design=design,
                experiment=exp,
                fir=fir,
                spec=spec,
            )
            == record
        )
        numerical = compare(record.result, reference, matrix["error_bound"])
        if is_shared:
            assert (
                spec.observation_times[-1] > 0
                and record.manifest["rhs_evaluations"] > 0
            )
            uncertainty = shared_ssa(output, inputs, spec, witness)
        assert (fir.to_json(), fir.identity_bytes, fir.digest, fir.sources) == original
        reports.append(
            {
                "id": name,
                "status": "PASS",
                "fir_digest": fir.digest,
                "rhs_evaluations": record.manifest["rhs_evaluations"],
                **numerical,
            }
        )
    assert uncertainty is not None and len(reports) == 7
    (output / "report.json").write_bytes(
        encode(
            {
                "status": "PASS",
                "revision": args.revision,
                "tree": args.tree,
                "reference_checksums_sha256": PACKET_DIGEST,
                "cases": reports,
                "shared_fir_ssa_uncertainty": uncertainty,
            }
        )
    )
    print(
        "PASS: seven installed affine cases, portable records, and the shared positive-horizon FIR"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--tree", required=True)
    run(parser.parse_args())
