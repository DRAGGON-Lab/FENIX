"""P10 source-verified capture and byte-preserving portable readback."""

from __future__ import annotations

import hashlib
import platform
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from time import monotonic_ns
from typing import Any

from fenix import __version__
from fenix.execution import ODEExecutionSpec
from fenix.results import _bits

from ._documents import FIR, Blob, Experiment, compile_experiment
from ._execution import solve_ode
from ._wire import (
    JULIA,
    PYTHON,
    VERSION,
    OscillatorValidationError,
    decode,
    encode,
    require,
    same,
    text,
    validate,
)


def _versioned(raw: str | bytes, artifact: str) -> dict[str, Any]:
    if artifact == "ODEResult":
        value = decode(raw, "result")
    else:
        value = decode(raw, "manifest")
    require(type(value) is dict, "SCHEMA", "")
    require(value.get("kind") == artifact, "SCHEMA", "/kind")
    require(
        value.get("schema_version") == VERSION, "UNSUPPORTED_VERSION", "/schema_version"
    )
    return dict(value)


def _grid(values: list[float], path: str) -> None:
    require(all(a < b for a, b in zip(values, values[1:], strict=False)), "GRID", path)


def _columns(model: dict[str, Any]) -> dict[str, list[str]]:
    return {
        "state_ids": [state["id"] for state in model["states"]],
        "state_units": [state["unit"] for state in model["states"]],
        "state_owners": [state["owner"] for state in model["states"]],
        "state_scopes": [state["scope"] for state in model["states"]],
        "observable_ids": [obs["id"] for obs in model["observables"]],
        "observable_state_ids": [obs["state"] for obs in model["observables"]],
        "observable_units": [obs["unit"] for obs in model["observables"]],
        "observable_owners": [obs["owner"] for obs in model["observables"]],
        "observable_scopes": [obs["scope"] for obs in model["observables"]],
    }


def _result(raw: str | bytes, fir: FIR) -> dict[str, Any]:
    if type(fir) is not FIR:
        raise TypeError("fir must be a validated P10 FIR")
    data = _versioned(raw, "ODEResult")
    validate("ode-result", data)
    require(data["fir_digest"] == fir.digest, "FIR_LINK", "/fir_digest")
    _grid(data["times"], "/times")
    model = fir.normalized_model()
    columns = _columns(model)
    for name, expected in columns.items():
        require(data[name] == expected, "SCHEMA", "/" + name)

    time_grid = data["times"]
    for name in ("state_values", "observable_values"):
        require(len(data[name]) == len(time_grid), "DIMENSIONS", "/" + name)
    state_indices = {state: i for i, state in enumerate(columns["state_ids"])}
    observed = [state_indices[state] for state in columns["observable_state_ids"]]
    for i, (time, states, observations) in enumerate(
        zip(time_grid, data["state_values"], data["observable_values"], strict=True)
    ):
        require(
            len(states) == len(state_indices) and len(observations) == len(observed),
            "DIMENSIONS",
            f"/observable_values/{i}",
        )
        for j, index in enumerate(observed):
            require(
                _bits(observations[j]) == _bits(states[index]),
                "OBSERVABLE_COPY",
                f"/observable_values/{i}/{j}",
            )
        if time == 0.0:
            for j, (state, value) in enumerate(
                zip(model["states"], states, strict=True)
            ):
                require(
                    value == state["initial"],
                    "INITIAL_SAMPLE",
                    f"/state_values/{i}/{j}",
                )
    return data


def _manifest(raw: str | bytes) -> dict[str, Any]:
    data = _versioned(raw, "RunManifest")
    backend = data.get("backend")
    if type(backend) is not dict:
        raise OscillatorValidationError("SCHEMA", "/backend")
    require(
        backend.get("profile") in (PYTHON, JULIA),
        "UNSUPPORTED_BACKEND",
        "/backend/profile",
    )
    validate("run-manifest", data)
    execution = data["execution"]
    grid = execution["time_grid"]
    _grid(grid, "/execution/time_grid")
    calls = data["evaluations"]["nfev"]
    require(calls <= execution["max_nfev"], "WORK_COUNT", "/evaluations/nfev")
    zero = len(grid) == 1 and grid[0] == 0
    require(
        data["integration"] == ("skipped_zero_grid" if zero else "performed"),
        "INTEGRATION",
        "/integration",
    )
    if zero:
        require(
            calls == 0
            and all(counter == 0 for counter in backend["evaluations"].values()),
            "WORK_COUNT",
            "/evaluations",
        )
    else:
        require(calls > 0, "WORK_COUNT", "/evaluations/nfev")
    if backend["profile"] == JULIA:
        require(
            backend["solver"]["options"]["save_start"] == (grid[0] == 0.0),
            "BACKEND_OPTIONS",
            "/backend/solver/options/save_start",
        )

    for key in ("started_at_utc", "finished_at_utc"):
        try:
            datetime.strptime(data["timing"][key], "%Y-%m-%dT%H:%M:%S.%fZ")
        except ValueError as error:
            raise OscillatorValidationError("TIMESTAMP", "/timing/" + key) from error
    return data


@dataclass(frozen=True, slots=True, init=False)
class ODEResult(Blob):
    """One P10 sampled result with scoped columns bound to the supplied FIR."""

    @classmethod
    def from_json(cls, raw: str | bytes, *, fir: FIR) -> ODEResult:
        return cls._store(raw, _result(raw, fir))


@dataclass(frozen=True, slots=True, init=False)
class RunManifest(Blob):
    """A validated P10 manifest preserving the original backend observations."""

    @classmethod
    def from_json(cls, raw: str | bytes) -> RunManifest:
        return cls._store(raw, _manifest(raw))


def _raw_bytes(raw: str | bytes) -> bytes:
    if type(raw) is bytes:
        return raw
    try:
        return text(raw).encode("utf-8", errors="strict")
    except UnicodeEncodeError as error:
        raise OscillatorValidationError("INVALID_UNICODE", "") from error


@dataclass(frozen=True, slots=True, init=False)
class RunRecord:
    """Verified pair of result and manifest with their exact transport bytes."""

    result: ODEResult
    manifest: RunManifest
    result_bytes: bytes
    manifest_bytes: bytes

    def __init__(self) -> None:
        raise TypeError("use run_experiment or RunRecord.from_json")

    @classmethod
    def _create(
        cls,
        result_raw: bytes,
        manifest_raw: bytes,
        experiment: Experiment,
        fir: FIR,
    ) -> RunRecord:
        manifest = _manifest(manifest_raw)
        require(
            manifest["output"]["sha256"] == hashlib.sha256(result_raw).hexdigest(),
            "RESULT_CHECKSUM",
            "/output/sha256",
        )
        require(manifest["fir"]["digest"] == fir.digest, "FIR_LINK", "/fir/digest")
        for name, document in (
            ("design", experiment.design),
            ("experiment", experiment),
        ):
            expected = {"schema_version": VERSION, **document.reference}
            require(
                same(manifest["sources"][name], expected),
                "SOURCE_LINK",
                "/sources/" + name,
            )
        result = _result(result_raw, fir)
        grid, times = manifest["execution"]["time_grid"], result["times"]
        require(
            len(grid) == len(times)
            and all(_bits(a) == _bits(b) for a, b in zip(grid, times, strict=True)),
            "GRID",
            "/execution/time_grid",
        )
        record = object.__new__(cls)
        object.__setattr__(record, "result", ODEResult._store(result_raw, result))
        object.__setattr__(
            record, "manifest", RunManifest._store(manifest_raw, manifest)
        )
        object.__setattr__(record, "result_bytes", result_raw)
        object.__setattr__(record, "manifest_bytes", manifest_raw)
        return record

    @classmethod
    def from_json(
        cls,
        result_raw: str | bytes,
        manifest_raw: str | bytes,
        *,
        experiment: Experiment,
        expected_manifest_sha256: str | None = None,
    ) -> RunRecord:
        """Recompile the exact supplied sources and verify original bytes offline."""
        result, manifest = _raw_bytes(result_raw), _raw_bytes(manifest_raw)
        if expected_manifest_sha256 is not None:
            require(
                hashlib.sha256(manifest).hexdigest() == expected_manifest_sha256,
                "MANIFEST_CHECKSUM",
                "",
            )
        return cls._create(result, manifest, experiment, compile_experiment(experiment))


def run_experiment(
    experiment: Experiment,
    spec: ODEExecutionSpec,
    *,
    build_id: str | None = None,
) -> RunRecord:
    """Recompile once, solve once, and atomically return a verified run record."""
    if type(spec) is not ODEExecutionSpec:
        raise TypeError("spec must be an ODEExecutionSpec")
    require(
        build_id is None or type(build_id) is str and bool(build_id),
        "SCHEMA",
        "/producer/build_id",
    )
    if build_id is not None:
        try:
            build_id.encode("utf-8", errors="strict")
        except UnicodeEncodeError as error:
            raise OscillatorValidationError(
                "INVALID_UNICODE", "/producer/build_id"
            ) from error

    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    start = monotonic_ns()
    fir = compile_experiment(experiment)
    trajectory = solve_ode(fir, spec)
    result_raw = encode(
        {
            "kind": "ODEResult",
            "schema_version": VERSION,
            "fir_digest": fir.digest,
            "time_unit": trajectory.time_unit,
            "times": list(trajectory.times),
            **_columns(fir.normalized_model()),
            "state_values": [list(row) for row in trajectory.state_values],
            "observable_values": [list(row) for row in trajectory.observable_values],
        }
    ).encode("utf-8")
    checksum = hashlib.sha256(result_raw).hexdigest()
    elapsed = (monotonic_ns() - start) / 1e9
    finished = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    manifest = {
        "kind": "RunManifest",
        "schema_version": VERSION,
        "status": "success",
        "repeatability": "bounded_numerical_agreement",
        "sources": {
            "design": {"schema_version": VERSION, **experiment.design.reference},
            "experiment": {"schema_version": VERSION, **experiment.reference},
        },
        "fir": {
            "schema_version": VERSION,
            "canonicalization_version": VERSION,
            "digest": fir.digest,
        },
        "execution": {
            "profile": "ode",
            "time_grid": list(spec.time_grid),
            "rtol": spec.rtol,
            "atol": spec.atol,
            "max_step": spec.max_step,
            "max_nfev": spec.max_nfev,
        },
        "randomness": {"rng": "none", "seed": None},
        "evaluations": {"nfev": trajectory.nfev},
        "timing": {
            "started_at_utc": started,
            "finished_at_utc": finished,
            "elapsed_seconds": elapsed,
        },
        "integration": "skipped_zero_grid"
        if spec.time_grid[-1] == 0.0
        else "performed",
        "output": {
            "schema_version": VERSION,
            "media_type": "application/json",
            "encoding": "utf-8",
            "sha256": checksum,
        },
        "producer": {"name": "fenix-bio", "version": __version__, "build_id": build_id},
        "backend": {
            "profile": PYTHON,
            "solver": {
                "name": "scipy.integrate.solve_ivp",
                "method": spec.method,
                "options": {
                    "first_step": None,
                    "vectorized": False,
                    "dense_output": False,
                    "events": None,
                    "jacobian": "state_dependent_exact"
                    if spec.method == "Radau"
                    else "not_supplied",
                },
            },
            "environment": {
                "python_implementation": platform.python_implementation(),
                "python_version": platform.python_version(),
                "rfc8785_version": version("rfc8785"),
                "numpy_version": dict(trajectory.backend_versions)["numpy"],
                "scipy_version": dict(trajectory.backend_versions)["scipy"],
            },
            "evaluations": {"njev": trajectory.njev, "nlu": trajectory.nlu},
        },
    }
    return RunRecord._create(
        result_raw, encode(manifest).encode("utf-8"), experiment, fir
    )
