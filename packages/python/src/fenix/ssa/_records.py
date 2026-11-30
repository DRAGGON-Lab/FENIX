"""Capture and verify P05 records without replaying trajectories."""

from __future__ import annotations

import math
import platform
import struct
import sys
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

from ._execution import (
    SSAExecutionError,
    SSAExecutionSpec,
    _apply,
    _binary64_environment,
    _grid,
    _kernel,
    _spec,
    read_execution_spec,
    solve_ssa,
)
from ._model import (
    FIR,
    Design,
    Experiment,
    _reference,
    compile_experiment,
    obj_snapshot,
    read_design,
    read_experiment,
    read_fir,
)
from ._wire import (
    MAX_U64,
    PROFILE,
    PROFILES,
    RECORD_VERSION,
    STREAM,
    SSAError,
    array,
    digest,
    emit,
    equal,
    fail,
    integer,
    number,
    obj,
    parse,
    sha,
)

_HEADER = {"kind": "SSARunManifest", "schema_version": RECORD_VERSION}
_COMMON = "kind schema_version status sources fir_digest execution backend"
_FAILURE = (
    "phase category completed_replicates failed_replicate last_clock applied_events"
)
_PREFLIGHT = ("input", "capability", "source-identity")
_EXECUTION = (
    *_PREFLIGHT,
    "count-range",
    "numerical-arithmetic",
    "resource-exhaustion",
    "rng-exhaustion",
)


@dataclass(frozen=True, slots=True)
class SSARunRecord:
    manifest_bytes: bytes
    result_bytes: bytes | None

    @property
    def manifest(self) -> dict[str, Any]:
        return obj_snapshot(self.manifest_bytes)

    @property
    def result(self) -> dict[str, Any] | None:
        return None if self.result_bytes is None else obj_snapshot(self.result_bytes)


def _backend() -> dict[str, str]:
    # Builds with an unchanged provisional package version still identify their
    # loaded SSA implementation. Record the interpreter's linked math environment.
    source = Path(__file__).parent
    build = sha(
        b"".join(
            (source / name).read_bytes()
            for name in ("_execution.py", "_model.py", "_records.py", "_wire.py")
        )
    )
    return {
        "profile": PROFILE,
        "engine_build": f"fenix-bio/{version('fenix-bio')} sha256:{build}",
        "numerical_environment": (
            f"{sys.implementation.name} {sys.version}; {platform.platform()}; "
            f"libc={platform.libc_ver()}; math={math.__spec__.origin if math.__spec__ else 'unknown'}; "
            "binary64 nearest-even, gradual underflow, no reassociation"
        ),
        "rng": "philox4x32-10",
        "rng_version": "fenix-native/0.1.0",
        "stream_policy": STREAM,
    }


def _base(
    sources: dict[str, Any] | None, fir: FIR | None, spec: SSAExecutionSpec | None
) -> dict[str, Any]:
    return _HEADER | {
        "sources": sources,
        "fir_digest": fir.digest if fir else None,
        "execution": spec.to_dict() if spec else None,
        "backend": _backend(),
    }


def _preflight(base: dict[str, Any], error: SSAError) -> SSARunRecord:
    return SSARunRecord(
        emit(
            base
            | {
                "status": "failure",
                "phase": "preflight",
                "category": error.category,
                "completed_replicates": 0,
                "failed_replicate": None,
                "last_clock": None,
                "applied_events": None,
            }
        ),
        None,
    )


def _capture(fir: FIR, spec: SSAExecutionSpec) -> SSARunRecord:
    base = _base(fir.sources, fir, spec)
    try:
        result = solve_ssa(fir, spec)
    except SSAExecutionError as exc:
        return SSARunRecord(
            emit(
                base
                | {
                    "status": "failure",
                    "phase": "execution",
                    "category": exc.category,
                    "completed_replicates": exc.replicate,
                    "failed_replicate": exc.replicate,
                    "last_clock": exc.last_clock,
                    "applied_events": exc.applied_events,
                }
            ),
            None,
        )
    payload = emit(result.to_dict())
    return SSARunRecord(
        emit(
            base
            | {
                "status": "success",
                "result_sha256": sha(payload),
                "reaction_counts": result.reaction_counts,
            }
        ),
        payload,
    )


def run_experiment(
    design: Design, experiment: Experiment, spec: SSAExecutionSpec
) -> SSARunRecord:
    fir = compile_experiment(design, experiment)
    if type(spec) is not SSAExecutionSpec or spec.profile != PROFILE:
        fail("native Python SSA execution settings required", "capability")
    return _capture(fir, spec)


def _inputs(
    design_raw: str | bytes,
    experiment_raw: str | bytes,
    execution_raw: str | bytes,
    fir_raw: str | bytes | None,
    profile: str,
) -> tuple[dict[str, Any] | None, FIR | None, SSAExecutionSpec | None, SSAError | None]:
    sources, fir, spec, error = None, None, None, None
    try:
        design = read_design(design_raw)
        experiment = read_experiment(experiment_raw, design)
        sources = {"design": design.reference, "experiment": experiment.reference}
        fir = (
            compile_experiment(design, experiment)
            if fir_raw is None
            else read_fir(fir_raw, design=design, experiment=experiment)
        )
    except SSAError as exc:
        error = exc
    try:
        checked = read_execution_spec(execution_raw)
        if checked.profile != profile:
            fail("execution settings must match the producing profile", "capability")
        spec = checked
    except SSAError as exc:
        if error is None:
            error = exc
    return sources, fir, spec, error


def run_experiment_json(
    design_raw: str | bytes,
    experiment_raw: str | bytes,
    execution_raw: str | bytes,
    *,
    fir_raw: str | bytes | None = None,
) -> SSARunRecord:
    sources, fir, spec, error = _inputs(
        design_raw, experiment_raw, execution_raw, fir_raw, PROFILE
    )
    if error is None:
        try:
            _binary64_environment()
        except SSAError as exc:
            error = exc
    if error is not None:
        return _preflight(_base(sources, fir, spec), error)
    assert fir is not None and spec is not None
    return _capture(fir, spec)


def _manifest(raw: str | bytes) -> dict[str, Any]:
    value = parse(raw)
    if type(value) is not dict:
        fail("expected manifest object")
    success = value.get("status") == "success"
    obj(
        value,
        _COMMON + (" result_sha256 reaction_counts" if success else " " + _FAILURE),
    )
    for name, expected in _HEADER.items():
        equal(value[name], expected)
    if value["sources"] is not None:
        for source in obj(value["sources"], "design experiment").values():
            _reference(source)
    if value["fir_digest"] is not None:
        digest(value["fir_digest"])
    if value["execution"] is not None:
        value["execution"] = _spec(value["execution"])
    backend = obj(
        value["backend"],
        "profile engine_build numerical_environment rng rng_version stream_policy",
    )
    if backend["profile"] not in PROFILES:
        fail("unknown backend profile", "capability")
    equal(backend["rng"], "philox4x32-10")
    equal(backend["stream_policy"], STREAM)
    for field in ("engine_build", "numerical_environment", "rng_version"):
        if type(backend[field]) is not str or not backend[field]:
            fail(f"invalid backend {field}")
    spec = value["execution"]
    if spec is not None:
        equal(backend["profile"], spec.profile, "source-identity")
    if success:
        digest(value["result_sha256"])
        value["reaction_counts"] = [
            integer(item, 0, MAX_U64) for item in array(value["reaction_counts"])
        ]
    else:
        equal(value["status"], "failure")
        value["completed_replicates"] = integer(value["completed_replicates"])
        categories: tuple[str, ...]
        if value["phase"] == "preflight":
            equal(value["completed_replicates"], 0)
            for field in ("failed_replicate", "last_clock", "applied_events"):
                equal(value[field], None)
            categories = _PREFLIGHT
        else:
            equal(value["phase"], "execution")
            value["failed_replicate"] = integer(value["failed_replicate"])
            value["last_clock"] = number(value["last_clock"])
            value["applied_events"] = integer(value["applied_events"], 0, MAX_U64)
            categories = _EXECUTION
        if value["category"] not in categories:
            fail("invalid failure category")
    return value


def _grid_bits(grid: tuple[float, ...]) -> bytes:
    return struct.pack(f">{len(grid)}d", *grid)


def _bindings(
    value: dict[str, Any],
    sources: dict[str, Any] | None,
    fir: FIR | None,
    spec: SSAExecutionSpec | None,
) -> None:
    equal(value["sources"], sources, "source-identity")
    equal(value["fir_digest"], None if fir is None else fir.digest, "source-identity")
    equal(value["execution"], spec, "source-identity")
    if spec is not None:
        equal(
            _grid_bits(value["execution"].observation_times),
            _grid_bits(spec.observation_times),
            "source-identity",
        )


def _result(
    raw: bytes, spec: SSAExecutionSpec, fir: FIR, reaction_counts: list[int]
) -> None:
    value = obj(
        parse(raw),
        "kind schema_version observation_times state_ids observable_ids replicates",
    )
    equal(value["kind"], "SSAResult")
    equal(value["schema_version"], RECORD_VERSION)
    equal(
        _grid_bits(_grid(array(value["observation_times"]))),
        _grid_bits(spec.observation_times),
        "source-identity",
    )
    kernel = _kernel(fir)
    equal(value["state_ids"], list(kernel.state_ids))
    equal(value["observable_ids"], list(kernel.observable_ids))
    rows = array(value["replicates"])
    if (
        len(rows) != spec.replicate_count
        or len(reaction_counts) != spec.replicate_count
    ):
        fail("incomplete replicate or event count coverage")
    for i, row in enumerate(rows):
        row = obj(row, "id counts observables")
        equal(integer(row["id"]), i)
        counts, observed = array(row["counts"]), array(row["observables"])
        if len(counts) != len(spec.observation_times) or len(observed) != len(counts):
            fail("incorrect sample coverage")
        if reaction_counts[i] > spec.max_events:
            fail("reaction count exceeds budget")
        no_events = reaction_counts[i] == 0
        if spec.observation_times[-1] == 0 and not no_events:
            fail("zero horizon cannot have applied reactions")
        expected = list(kernel.initial)
        schedule_index = 0
        for t, count_row, obs_row in zip(
            spec.observation_times, counts, observed, strict=True
        ):
            sampled = [integer(item) for item in array(count_row)]
            if len(sampled) != len(kernel.state_ids):
                fail("incorrect sample width")
            equal(
                [integer(item) for item in array(obs_row)],
                [sampled[j] for j in kernel.observed],
            )
            if no_events:
                while (
                    schedule_index < len(kernel.schedule)
                    and kernel.schedule[schedule_index][0] <= t
                ):
                    _apply(expected, kernel.schedule[schedule_index][1])
                    schedule_index += 1
            if no_events or t == 0:
                equal(sampled, expected)


def read_run_record(
    manifest_raw: str | bytes,
    result_raw: str | bytes | None,
    *,
    design: Design,
    experiment: Experiment,
    fir: FIR,
    spec: SSAExecutionSpec,
) -> SSARunRecord:
    expected = compile_experiment(design, experiment)
    if type(fir) is not FIR or type(spec) is not SSAExecutionSpec:
        fail("verified FIR and execution settings required")
    equal(fir, expected, "source-identity")
    manifest_bytes = (
        manifest_raw.encode() if isinstance(manifest_raw, str) else manifest_raw
    )
    result_bytes = result_raw.encode() if isinstance(result_raw, str) else result_raw
    value = _manifest(manifest_bytes)
    _bindings(value, fir.sources, fir, spec)
    if value["status"] == "success":
        if type(result_bytes) is not bytes:
            fail("success requires result bytes")
        equal(sha(result_bytes), value["result_sha256"], "source-identity")
        _result(result_bytes, spec, fir, value["reaction_counts"])
    else:
        equal(result_bytes, None)
        equal(value["phase"], "execution")
        completed = value["completed_replicates"]
        if (
            value["failed_replicate"] != completed
            or completed >= spec.replicate_count
            or value["last_clock"] >= spec.observation_times[-1]
            or value["applied_events"] > spec.max_events
        ):
            fail("invalid failed replicate progress")
        if value["last_clock"] == 0 and value["applied_events"] != 0:
            fail("reactions cannot occur at initial time")
        if (
            value["category"] == "resource-exhaustion"
            and value["applied_events"] != spec.max_events
        ):
            fail("reaction budget must be exhausted")
    return SSARunRecord(manifest_bytes, result_bytes)


def read_preflight_record(
    manifest_raw: str | bytes,
    *,
    design_raw: str | bytes,
    experiment_raw: str | bytes,
    execution_raw: str | bytes,
    fir_raw: str | bytes | None = None,
) -> SSARunRecord:
    """Verify portable input failures against the recorded producer profile.

    Numerical-environment checks are replayed only for a matching native build
    and numerical environment.
    """
    raw = manifest_raw.encode() if isinstance(manifest_raw, str) else manifest_raw
    value = _manifest(raw)
    equal(value.get("phase"), "preflight")
    backend = value["backend"]
    sources, fir, spec, error = _inputs(
        design_raw, experiment_raw, execution_raw, fir_raw, backend["profile"]
    )
    if error is None and backend == _backend():
        try:
            _binary64_environment()
        except SSAError as exc:
            error = exc
    if error is None:
        fail("supplied inputs passed preflight")
    _bindings(value, sources, fir, spec)
    equal(value["category"], error.category)
    return SSARunRecord(raw, None)
