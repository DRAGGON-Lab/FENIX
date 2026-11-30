"""Use the installed Python public APIs to verify P05 artifacts."""

import hashlib
import json
import math
import platform
import struct
import sys
from importlib.metadata import version
from pathlib import Path

from fenix import ssa

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages/python/tests_native_ssa"))
from study import PROFILE, cases, execution, sources

OUTPUT = Path(sys.argv[2])
PEER = "julia-direct-ssa/0.1.0"
SPECIALS = (
    "transport",
    "multi-state",
    "signed-grid",
    "execution-failure",
    "malformed",
    "stale-source",
)


def encode(value):
    return json.dumps(value, allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def receipt():
    module = Path(ssa.__file__).resolve()
    assert module.is_relative_to(Path(sys.prefix).resolve()), module
    assert sys.prefix != sys.base_prefix
    expected = ROOT / "packages/python/src/fenix/ssa"
    files = ("_execution.py", "_model.py", "_records.py", "_wire.py")
    loaded = [(module.parent / name).read_bytes() for name in files]
    assert loaded == [(expected / name).read_bytes() for name in files]
    build = sha(b"".join(loaded))
    data = {
        "path": str(module),
        "files": dict(zip(files, map(sha, loaded), strict=True)),
        "backend": {
            "profile": PROFILE,
            "engine_build": f"fenix-bio/{version('fenix-bio')} sha256:{build}",
            "numerical_environment": (
                f"{sys.implementation.name} {sys.version}; {platform.platform()}; "
                f"libc={platform.libc_ver()}; math={math.__spec__.origin}; "
                "binary64 nearest-even, gradual underflow, no reassociation"
            ),
            "rng": "philox4x32-10",
            "rng_version": "fenix-native/0.1.0",
            "stream_policy": "fenix.p05.philox4x32-10.v1",
        },
    }
    (OUTPUT / "python-installation.json").write_bytes(encode(data))


def reject(call, expected):
    try:
        call()
    except ssa.SSAError as error:
        assert error.category == expected, (expected, error.category, str(error))
        return error.category
    raise AssertionError(f"expected {expected} rejection")


def identity_checks():
    case = cases()[-1]
    design, exp = sources(case)
    fir = ssa.compile_experiment(design, exp)
    d = design.content
    for key in ("states", "parameters", "reactions"):
        d[key].reverse()
    reordered = ssa.Design(d)
    e = exp.content
    e["design"] = reordered.reference
    for key in ("initial_counts", "parameters", "observables"):
        e[key].reverse()
    reordered_exp = ssa.Experiment(e, reordered)
    reordered_fir = ssa.compile_experiment(reordered, reordered_exp)
    assert (
        reordered.reference != design.reference
        and reordered_exp.reference != exp.reference
    )
    assert (
        reordered_fir.identity_bytes == fir.identity_bytes
        and reordered_fir.digest == fir.digest
    )
    assert reordered_fir.sources != fir.sources
    revised = ssa.Experiment(exp.content | {"revision": 2}, design)
    reject(
        lambda: ssa.read_fir(fir.to_json(), design=design, experiment=revised),
        "source-identity",
    )

    # A valid mathematical envelope can still claim the wrong producers.
    e = exp.content
    e["parameters"][0]["value"] = 0.5
    changed = ssa.compile_experiment(design, ssa.Experiment(e, design))
    assert changed.digest != fir.digest and changed.identity_bytes != fir.identity_bytes
    wrong = json.loads(changed.to_json()) | {"provenance": fir.sources}
    assert ssa.read_fir(encode(wrong)).digest == changed.digest
    reject(
        lambda: ssa.read_fir(encode(wrong), design=design, experiment=exp),
        "source-identity",
    )
    wrong["model"]["reactions"][0]["updates"][0]["delta"] = 1
    reject(lambda: ssa.read_fir(encode(wrong)), "source-identity")

    baseline = {
        "observation_times": [0.0],
        "replicate_count": 1,
        "max_events": 0,
        "root_seed": "0" * 32,
        "profile": PROFILE,
    }
    settings = {
        "grid": {"observation_times": [0.0, 1.0]},
        "replicate-count": {"replicate_count": 2},
        "budget": {"max_events": 99},
        "seed": {"root_seed": "1" * 32},
        "profile": {"profile": PEER},
    }
    reference = ssa.run_experiment(design, exp, ssa.SSAExecutionSpec(**baseline))
    for name, variant in settings.items():
        spec = ssa.SSAExecutionSpec(**(baseline | variant))
        if name == "profile":
            reject(
                lambda spec=spec: ssa.run_experiment(design, exp, spec), "capability"
            )
            record = ssa.run_experiment_json(
                design.to_json(), exp.to_json(), encode(spec.to_dict())
            )
            assert record.manifest["category"] == "capability"
        else:
            record = ssa.run_experiment(design, exp, spec)
        assert (
            record.manifest["fir_digest"]
            == reference.manifest["fir_digest"]
            == fir.digest
        )
    return {
        "design": design.reference,
        "reordered_design": reordered.reference,
        "experiment": exp.reference,
        "reordered_experiment": reordered_exp.reference,
        "fir": fir.digest,
        "reordered_fir": reordered_fir.digest,
        "changed_fir": changed.digest,
        "settings": list(settings),
        "rejections": [
            "stale-revision",
            "wrong-producer",
            "malformed-FIR",
            "foreign-execution",
        ],
    }


def special(name, profile):
    by_id = {case["id"]: case for case in cases()}
    if name == "execution-failure":
        case = by_id["birth"]
        case["channels"][0]["rate"] = 1
        spec = ssa.SSAExecutionSpec([0, 1], 2, 1, "0" * 30 + "dc", profile=profile)
    elif name == "signed-grid":
        case = by_id["absorption"]
        spec = ssa.SSAExecutionSpec([-0.0], 1, 2**64 - 1, "0" * 32, profile=profile)
    elif name == "multi-state":
        case = by_id["competing-conversion"]
        spec = ssa.SSAExecutionSpec([0], 1, 0, "0" * 32, profile=profile)
    elif name == "transport":
        case = by_id["absorption"]
        spec = ssa.SSAExecutionSpec([0, 1, 3], 3, 0, "0" * 32, profile=profile)
    else:
        case = by_id["birth"]
        spec = execution(case, profile)
    return (*sources(case), spec)


def preflight_inputs(name, design, exp, spec):
    design_raw, exp_raw = design.to_json(), exp.to_json()
    if name == "malformed":
        design_raw = b'{ "kind": "Design", '
    else:
        design_raw = ssa.Design(design.content | {"revision": 2}).to_json()
    return {
        "design_raw": design_raw,
        "experiment_raw": exp_raw,
        "execution_raw": encode(spec.to_dict()),
    }


def write_record(folder, name, record):
    (folder / f"{name}.manifest.json").write_bytes(record.manifest_bytes)
    if record.result_bytes is not None:
        (folder / f"{name}.result.json").write_bytes(record.result_bytes)


def produce_controls():
    folder = OUTPUT / "transport" / "python"
    folder.mkdir(parents=True)
    (OUTPUT / "python-identity.json").write_bytes(encode(identity_checks()))
    for name in SPECIALS:
        design, exp, spec = special(name, PROFILE)
        if name in ("malformed", "stale-source"):
            inputs = preflight_inputs(name, design, exp, spec)
            for field, value in inputs.items():
                (folder / f"{name}.{field}").write_bytes(value)
            record = ssa.run_experiment_json(**inputs)
        else:
            record = ssa.run_experiment(design, exp, spec)
        write_record(folder, name, record)


def read_record(folder, name, design, exp, spec, *, preflight=False, exported=False):
    fir = ssa.compile_experiment(design, exp)
    if exported:
        supplied_design = ssa.read_design((folder / f"{name}.design.json").read_bytes())
        supplied_exp = ssa.read_experiment(
            (folder / f"{name}.experiment.json").read_bytes(),
            supplied_design,
        )
        assert (
            supplied_design.reference == design.reference
            and supplied_exp.reference == exp.reference
        )
        supplied = ssa.read_fir(
            (folder / f"{name}.fir.json").read_bytes(), design=design, experiment=exp
        )
        assert supplied.digest == fir.digest
        assert fir.identity_bytes == (folder / f"{name}.fir.jcs").read_bytes()
        raw_spec = ssa.read_execution_spec(
            (folder / f"{name}.execution.json").read_bytes()
        )
        assert raw_spec == spec
        assert grid_bits(raw_spec.observation_times) == grid_bits(
            spec.observation_times
        )
    raw = (folder / f"{name}.manifest.json").read_bytes()
    path = folder / f"{name}.result.json"
    payload = path.read_bytes() if path.exists() else None
    if preflight:
        checked = ssa.read_preflight_record(
            raw,
            **{
                field: (folder / f"{name}.{field}").read_bytes()
                for field in ("design_raw", "experiment_raw", "execution_raw")
            },
        )
        assert checked.manifest["execution"] == spec.to_dict()
    else:
        checked = ssa.read_run_record(
            raw, payload, design=design, experiment=exp, fir=fir, spec=spec
        )
    assert checked.manifest_bytes == raw and checked.result_bytes == payload
    producer = spec.profile.split("-", 1)[0]
    installation = json.loads((OUTPUT / f"{producer}-installation.json").read_bytes())
    assert checked.manifest["backend"] == installation["backend"]
    return checked, {
        "id": name,
        "producer": producer,
        "reader": "python",
        "route": "read_preflight_record" if preflight else "read_run_record",
        "manifest_sha256": sha(raw),
        "result_sha256": None if payload is None else sha(payload),
        "status": checked.manifest["status"],
        "grid_bits": grid_bits(spec.observation_times),
    }


def grid_bits(grid):
    return [struct.pack(">d", value).hex() for value in grid]


def read_all():
    receipts = []
    try:
        for producer in ("python", "julia"):
            profile = f"{producer}-direct-ssa/0.1.0"
            for case in cases():
                name = case["id"]
                record, row = read_record(
                    OUTPUT / producer,
                    name,
                    *sources(case),
                    execution(case, profile),
                    exported=True,
                )
                assert record.manifest["status"] == "success"
                receipts.append(row)
            case = cases()[-1]
            record, row = read_record(
                OUTPUT / "allocation" / producer,
                case["id"],
                *sources(case),
                execution(case, profile),
            )
            assert record.manifest["status"] == "success"
            receipts.append(row | {"id": "balanced-allocation"})
            for name in SPECIALS:
                preflight = name in ("malformed", "stale-source")
                record, row = read_record(
                    OUTPUT / "transport" / producer,
                    name,
                    *special(name, profile),
                    preflight=preflight,
                )
                if name == "execution-failure":
                    m = record.manifest
                    assert (
                        m["phase"] == "execution"
                        and m["category"] == "resource-exhaustion"
                    )
                    assert (
                        m["completed_replicates"]
                        == m["failed_replicate"]
                        == m["applied_events"]
                        == 1
                    )
                    assert 0 < m["last_clock"] < 1 and record.result_bytes is None
                elif preflight:
                    assert record.manifest["category"] == (
                        "input" if name == "malformed" else "source-identity"
                    )
                else:
                    assert record.manifest["status"] == "success"
                receipts.append(row)
        mutations = json.loads((OUTPUT / "mutations" / "index.json").read_bytes())
        for item in mutations:
            folder = OUTPUT / "mutations" / item["producer"] / item["id"]
            profile = f"{item['producer']}-direct-ssa/0.1.0"
            design, exp, spec = special(item["base"], profile)
            fir = ssa.compile_experiment(design, exp)
            raw = (folder / "manifest.json").read_bytes()
            result = folder / "result.json"
            payload = result.read_bytes() if result.exists() else None

            def read(
                raw=raw, payload=payload, design=design, exp=exp, fir=fir, spec=spec
            ):
                return ssa.read_run_record(
                    raw, payload, design=design, experiment=exp, fir=fir, spec=spec
                )

            if item["layer"] == "installation provenance":
                record = read()
                installation = json.loads(
                    (OUTPUT / f"{item['producer']}-installation.json").read_bytes()
                )
                assert record.manifest["backend"] != installation["backend"]
                observed = "provenance"
            else:
                observed = reject(read, item["expected"])
            receipts.append(
                item
                | {"reader": "python", "route": "read_run_record", "observed": observed}
            )
    finally:
        (OUTPUT / "python-readback.json").write_bytes(encode(receipts))


if __name__ == "__main__":
    {"receipt": receipt, "controls": produce_controls, "read": read_all}[sys.argv[1]]()
