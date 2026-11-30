"""Versioned P05 SciPy DOP853 execution and byte-preserving record readback."""

from __future__ import annotations

import platform
import re
import sys
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
import scipy
from numpy.typing import NDArray
from scipy.integrate import solve_ivp

import fenix

from ._execution import _grid
from ._model import (
    FIR,
    Design,
    Experiment,
    _reference,
    compile_experiment,
    obj_snapshot,
)
from ._records import _grid_bits
from ._wire import (
    RECORD_VERSION,
    VERSION,
    array,
    digest,
    emit,
    equal,
    fail,
    integer,
    match,
    number,
    obj,
    parse,
    sha,
)

PROFILE = "python-scipy-dop853-p05/0.1.0"
_SPEC_HEADER = {"kind": "P05ODEExecutionSpec", "schema_version": RECORD_VERSION}
_RESULT_HEADER = {
    "kind": "P05ODEResult",
    "schema_version": RECORD_VERSION,
    "time_unit": "s",
    "count_unit": "molecule",
}
_MANIFEST_HEADER = {
    "kind": "P05ODERunManifest",
    "schema_version": RECORD_VERSION,
    "status": "success",
}
_OPTIONS = {
    "method": "DOP853",
    "first_step": None,
    "vectorized": False,
    "dense_output": False,
    "events": False,
}
_ENVIRONMENT = (
    "fenix_version scipy_version numpy_version python_version numerical_environment"
)


@dataclass(frozen=True, slots=True, kw_only=True)
class P05ODEExecutionSpec:
    observation_times: tuple[float, ...]
    rtol: float
    atol: float
    max_step: float
    max_nfev: int
    profile: str = PROFILE

    def __post_init__(self) -> None:
        equal(self.profile, PROFILE, "capability")
        if type(self.observation_times) is not tuple or any(
            type(value) is not float for value in self.observation_times
        ):
            fail("expected a tuple of binary64 observation times")
        _grid(self.observation_times)
        for value in (self.rtol, self.atol, self.max_step):
            if type(value) is not float:
                fail("expected binary64 tolerance and step settings")
            number(value, positive=True)
        if self.rtol < 100 * 2.0**-52:
            fail("relative tolerance below SciPy's admissible floor")
        integer(self.max_nfev, 1)

    def to_dict(self) -> dict[str, Any]:
        return _SPEC_HEADER | {
            "profile": self.profile,
            "observation_times": list(self.observation_times),
            "rtol": self.rtol,
            "atol": self.atol,
            "max_step": self.max_step,
            "max_nfev": self.max_nfev,
        }


class P05ODEExecutionError(RuntimeError):
    def __init__(
        self, category: str, spec: P05ODEExecutionSpec, nfev: int, message: str
    ) -> None:
        self.category = category
        self.spec = spec
        self.nfev = nfev
        super().__init__(f"{category} ({spec.profile}, RHS calls={nfev}): {message}")


@dataclass(frozen=True, slots=True)
class P05ODERunRecord:
    manifest_bytes: bytes
    result_bytes: bytes

    @property
    def manifest(self) -> dict[str, Any]:
        value = obj_snapshot(self.manifest_bytes)
        value["execution"] = _settings(
            parse(self.manifest_bytes)["execution"]
        ).to_dict()
        return value

    @property
    def result(self) -> dict[str, Any]:
        # A portable producer may use the integer spelling -0 in a float field.
        value = obj_snapshot(self.result_bytes)
        raw = parse(self.result_bytes)
        value["observation_times"] = [number(v) for v in raw["observation_times"]]
        for key in ("counts", "observables"):
            value[key] = [[number(v) for v in row] for row in raw[key]]
        return value


def _settings(value: Any) -> P05ODEExecutionSpec:
    value = obj(
        value,
        "kind schema_version profile observation_times rtol atol max_step max_nfev",
    )
    equal(value["kind"], _SPEC_HEADER["kind"])
    equal(value["schema_version"], RECORD_VERSION, "capability")
    return P05ODEExecutionSpec(
        observation_times=_grid(array(value["observation_times"])),
        rtol=number(value["rtol"], positive=True),
        atol=number(value["atol"], positive=True),
        max_step=number(value["max_step"], positive=True),
        max_nfev=integer(value["max_nfev"], 1),
        profile=value["profile"],
    )


def read_p05_ode_execution_spec(raw: str | bytes) -> P05ODEExecutionSpec:
    return _settings(parse(raw))


def _verified(
    design: Design, experiment: Experiment, fir: FIR, spec: P05ODEExecutionSpec
) -> dict[str, Any]:
    if type(fir) is not FIR or type(spec) is not P05ODEExecutionSpec:
        fail("verified P05 FIR and ODE execution settings required", "capability")
    expected = compile_experiment(design, experiment)
    equal(fir, expected, "source-identity")
    model = fir.model
    if model["capabilities"] != {"ode": True, "ssa": True} or model["interventions"]:
        fail("P05 ODE requires an unscheduled dual-capability FIR", "capability")
    return model


@dataclass(frozen=True, slots=True)
class _Layout:
    states: tuple[str, ...]
    initial: tuple[float, ...]
    observables: tuple[str, ...]
    columns: tuple[int, ...]

    @classmethod
    def from_model(cls, model: dict[str, Any]) -> _Layout:
        states = tuple(state["id"] for state in model["states"])
        index = {name: i for i, name in enumerate(states)}
        return cls(
            states,
            tuple(float(row["initial_count"]) for row in model["states"]),
            tuple(row["id"] for row in model["observables"]),
            tuple(index[row["state"]] for row in model["observables"]),
        )


def _integrate(
    model: dict[str, Any], layout: _Layout, spec: P05ODEExecutionSpec
) -> tuple[list[list[float]], int]:
    if spec.observation_times[-1] == 0:
        return [list(layout.initial)], 0
    states = {name: i for i, name in enumerate(layout.states)}
    params = {row["id"]: float(row["value"]) for row in model["parameters"]}
    reactions = {row["id"]: i for i, row in enumerate(model["reactions"])}
    channels: list[tuple[float, int | None]] = []
    for row in model["reactions"]:
        flux = row["deterministic_flux"]
        channels.append((params[flux["parameter"]], states.get(flux.get("state"))))
    equations = [
        [(reactions[t["reaction"]], t["weight"]) for t in equation["terms"]]
        for equation in model["equations"]
    ]
    calls = 0

    def rhs(_time: float, counts: NDArray[np.float64]) -> NDArray[np.float64]:
        nonlocal calls
        if calls == spec.max_nfev:
            raise P05ODEExecutionError(
                "WORK_LIMIT", spec, calls, "RHS budget exhausted"
            )
        calls += 1
        fluxes = [
            rate if state is None else rate * counts[state] for rate, state in channels
        ]
        if not np.isfinite(fluxes).all():
            raise FloatingPointError("nonfinite flux")
        derivative = np.empty(len(equations), dtype=np.float64)
        for i, equation in enumerate(equations):
            value = np.float64(0)
            for reaction, weight in equation:
                value = value + weight * fluxes[reaction]
            derivative[i] = value
        if not np.isfinite(derivative).all():
            raise FloatingPointError("nonfinite derivative")
        return derivative

    try:
        with np.errstate(over="raise", invalid="raise", divide="raise", under="ignore"):
            result = solve_ivp(
                rhs,
                (0.0, spec.observation_times[-1]),
                layout.initial,
                method="DOP853",
                t_eval=spec.observation_times,
                rtol=spec.rtol,
                atol=spec.atol,
                max_step=spec.max_step,
                first_step=None,
                vectorized=False,
                dense_output=False,
                events=None,
            )
    except FloatingPointError as exc:
        raise P05ODEExecutionError("NONFINITE", spec, calls, str(exc)) from exc
    except (ValueError, OverflowError, np.linalg.LinAlgError) as exc:
        raise P05ODEExecutionError("SOLVER_FAILURE", spec, calls, str(exc)) from exc
    if not result.success or result.status != 0:
        raise P05ODEExecutionError("SOLVER_FAILURE", spec, calls, str(result.message))
    times, values = np.asarray(result.t), np.asarray(result.y)
    if (
        times.dtype != np.float64
        or not np.array_equal(times, spec.observation_times)
        or values.shape != (len(layout.states), len(spec.observation_times))
        or values.dtype != np.float64
        or calls < 1
    ):
        raise P05ODEExecutionError(
            "INVALID_OUTPUT", spec, calls, "misaligned or malformed output"
        )
    if not np.isfinite(values).all():
        raise P05ODEExecutionError("NONFINITE", spec, calls, "nonfinite sampled count")
    if (values < 0).any():
        raise P05ODEExecutionError(
            "NEGATIVE_STATE", spec, calls, "negative sampled count"
        )
    if spec.observation_times[0] == 0 and not np.array_equal(
        values[:, 0], layout.initial
    ):
        raise P05ODEExecutionError(
            "INVALID_OUTPUT", spec, calls, "incorrect initial sample"
        )
    return [[float(value) for value in row] for row in values.T], calls


def _backend() -> dict[str, Any]:
    package_file = fenix.__file__
    if package_file is None:
        fail("loaded FENIX package source is unavailable")
    try:
        root = Path(package_file).resolve().parent
        paths = {
            path.relative_to(root).as_posix().encode(): path
            for path in root.rglob("*.py")
        }
        loaded_paths = {
            Path(filename).resolve()
            for name, module in sys.modules.copy().items()
            if (name == "fenix" or name.startswith("fenix."))
            and isinstance(filename := getattr(module, "__file__", None), str)
        }
        if not loaded_paths.issubset(paths.values()):
            fail("loaded FENIX producer source is missing or outside the package root")
        framed = b"".join(
            key + b"\0" + sha(paths[key].read_bytes()).encode("ascii") + b"\n"
            for key in sorted(paths)
        )
        fenix_version = version("fenix-bio")
    except OSError as exc:
        fail(f"cannot fingerprint loaded FENIX producer sources: {exc}")
    return _OPTIONS | {
        "engine_build": f"fenix-bio/{fenix_version} sha256:{sha(framed)}",
        "fenix_version": fenix_version,
        "scipy_version": scipy.__version__,
        "numpy_version": np.__version__,
        "python_version": sys.version,
        "numerical_environment": f"{platform.platform()}; {sys.implementation.name}; libc={platform.libc_ver()}",
    }


def _fir_reference(fir: FIR) -> dict[str, str]:
    return {
        "schema_version": VERSION,
        "canonicalization_version": VERSION,
        "digest": fir.digest,
    }


def run_p05_ode(
    design: Design, experiment: Experiment, fir: FIR, spec: P05ODEExecutionSpec
) -> P05ODERunRecord:
    """Run the DOP853 profile on an original, verified dual P05 FIR."""
    model = _verified(design, experiment, fir, spec)
    backend = _backend()
    layout = _Layout.from_model(model)
    counts, calls = _integrate(model, layout, spec)
    payload = emit(
        _RESULT_HEADER
        | {
            "fir_digest": fir.digest,
            "observation_times": spec.observation_times,
            "state_ids": layout.states,
            "observable_ids": layout.observables,
            "counts": counts,
            "observables": [[row[i] for i in layout.columns] for row in counts],
        }
    )
    return P05ODERunRecord(
        emit(
            _MANIFEST_HEADER
            | {
                "sources": fir.sources,
                "fir": _fir_reference(fir),
                "execution": spec.to_dict(),
                "backend": backend,
                "rhs_evaluations": calls,
                "result_sha256": sha(payload),
            }
        ),
        payload,
    )


def _validate_backend(value: Any) -> None:
    backend = obj(value, " ".join(_OPTIONS) + " engine_build " + _ENVIRONMENT)
    for name, expected in _OPTIONS.items():
        equal(backend[name], expected)
    for name in _ENVIRONMENT.split():
        if type(backend[name]) is not str or not backend[name]:
            fail(f"invalid backend {name}")
    match(
        backend["engine_build"],
        rf"fenix-bio/{re.escape(backend['fenix_version'])} sha256:[0-9a-f]{{64}}",
    )


def _validate_result(
    raw: bytes, fir: FIR, spec: P05ODEExecutionSpec, layout: _Layout
) -> None:
    record = obj(
        parse(raw),
        "kind schema_version time_unit count_unit fir_digest observation_times state_ids observable_ids counts observables",
    )
    for name, expected in _RESULT_HEADER.items():
        equal(record[name], expected)
    equal(digest(record["fir_digest"]), fir.digest, "source-identity")
    times = _grid(array(record["observation_times"]))
    equal(_grid_bits(times), _grid_bits(spec.observation_times), "source-identity")
    equal(record["state_ids"], list(layout.states))
    equal(record["observable_ids"], list(layout.observables))
    counts, observables = array(record["counts"]), array(record["observables"])
    if len(counts) != len(times) or len(observables) != len(times):
        fail("incomplete observation coverage")
    for time, state, observed in zip(times, counts, observables, strict=True):
        row = tuple(number(value) for value in array(state))
        values = tuple(number(value) for value in array(observed))
        if len(row) != len(layout.states):
            fail("incorrect state row width")
        equal(_grid_bits(values), _grid_bits(tuple(row[i] for i in layout.columns)))
        if time == 0:
            equal(row, layout.initial)


def _raw_bytes(raw: str | bytes) -> bytes:
    try:
        if type(raw) is str:
            return raw.encode("utf-8")
    except UnicodeError as exc:
        fail(str(exc))
    if type(raw) is not bytes:
        fail("expected UTF-8 JSON text or bytes")
    return raw


def read_p05_ode_run_record(
    manifest_raw: str | bytes,
    result_raw: str | bytes,
    *,
    design: Design,
    experiment: Experiment,
    fir: FIR,
    spec: P05ODEExecutionSpec,
) -> P05ODERunRecord:
    """Verify a successful record against locally verified inputs and preserve its bytes."""
    model = _verified(design, experiment, fir, spec)
    manifest, payload = _raw_bytes(manifest_raw), _raw_bytes(result_raw)
    value = obj(
        parse(manifest),
        "kind schema_version status sources fir execution backend rhs_evaluations result_sha256",
    )
    for name, expected in _MANIFEST_HEADER.items():
        equal(value[name], expected)
    sources = obj(value["sources"], "design experiment")
    for name, ref in sources.items():
        checked = _reference(ref)
        sources[name] = checked | {"revision": integer(checked["revision"], 1)}
    equal(sources, fir.sources, "source-identity")
    equal(value["fir"], _fir_reference(fir), "source-identity")
    settings = _settings(value["execution"])
    equal(settings, spec, "source-identity")
    equal(
        _grid_bits(settings.observation_times),
        _grid_bits(spec.observation_times),
        "source-identity",
    )
    _validate_backend(value["backend"])
    if spec.observation_times[-1] == 0:
        integer(value["rhs_evaluations"], 0, 0)
    else:
        integer(value["rhs_evaluations"], 1, spec.max_nfev)
    equal(sha(payload), digest(value["result_sha256"]), "source-identity")
    _validate_result(payload, fir, spec, _Layout.from_model(model))
    return P05ODERunRecord(manifest, payload)
