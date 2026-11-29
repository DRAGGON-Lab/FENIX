"""P09 SciPy count-space execution in canonical P10 state order."""

from __future__ import annotations

import math
from dataclasses import dataclass
from operator import index
from typing import Any, Literal, Never

import numpy as np
import scipy
from numpy.typing import NDArray
from scipy.integrate import solve_ivp

from fenix.execution import ODEExecutionError, ODEExecutionSpec, ODETrajectory

from ._binding import INDICES
from ._documents import FIR
from ._wire import THREE


@dataclass(frozen=True)
class _Gate:
    mrna: int
    protein: int
    sensor: int
    volume: float
    threshold: float
    exponent: int
    basal: float
    induced: float
    mrna_decay: float
    translation: float
    protein_decay: float


@dataclass(frozen=True)
class _Exchange:
    pool: int
    synthase: int
    population: float
    volume: float
    synthesis: float
    loss: float
    export: float
    inward: float


@dataclass(frozen=True)
class _Signal:
    medium: int
    volume: float
    decay: float
    exchanges: tuple[_Exchange, ...]


def _fraction(numerator: tuple[float, ...], denominator: tuple[float, ...]) -> float:
    """Scale a derivative product without overflowing intermediate factors."""
    value, exponent = 1.0, 0
    for factor in numerator:
        mantissa, power = math.frexp(factor)
        value *= mantissa
        exponent += power
    for factor in denominator:
        mantissa, power = math.frexp(factor)
        value /= mantissa
        exponent -= power
    return math.ldexp(value, exponent)


class Kernel:
    """Bound native RHS and exact Jacobian callbacks for one oscillator model."""

    def __init__(self, model: FIR, spec: ODEExecutionSpec) -> None:
        data = model.normalized_model()
        self.spec, self.calls = spec, 0
        self.state_ids = tuple(row["id"] for row in data["states"])
        columns = {name: i for i, name in enumerate(self.state_ids)}
        p = {row["id"]: float(row["value"]) for row in data["parameters"]}
        volumes = {
            key: float(value["value"]) for key, value in data["geometry"].items()
        }
        populations = {key: float(value) for key, value in data["populations"].items()}
        community = data["template"] == THREE
        gates = []
        for i in INDICES:
            prev = (i + 1) % 3 + 1
            gates.append(
                _Gate(
                    columns[f"m{i}"],
                    columns[f"p{i}"],
                    columns[f"a{i}{prev}" if community else f"p{prev}"],
                    volumes[f"strain{i}" if community else "cell"],
                    p[f"K{i}"],
                    int(p[f"n{i}"]),
                    p[f"b{i}"],
                    p[f"h{i}"],
                    p[f"gm{i}"],
                    p[f"beta{i}"],
                    p[f"gp{i}"],
                )
            )
        self.gates = tuple(gates)
        self.signals = (
            tuple(
                _Signal(
                    columns[f"e{k}"],
                    volumes["medium"],
                    p[f"ge{k}"],
                    tuple(
                        _Exchange(
                            columns[f"a{j}{k}"],
                            columns[f"p{k}"],
                            populations[f"strain{j}"],
                            volumes[f"strain{j}"],
                            p[f"sigma{k}"] if j == k else 0.0,
                            p[f"ga{j}{k}"],
                            p[f"out{j}{k}"],
                            p[f"in{j}{k}"],
                        )
                        for j in INDICES
                    ),
                )
                for k in INDICES
            )
            if community
            else ()
        )

    def fail(self, category: str, message: str) -> Never:
        raise ODEExecutionError(category, self.spec, self.calls, message)

    def domain(self, time: float, values: NDArray[np.float64]) -> None:
        if not math.isfinite(time) or not np.isfinite(values).all():
            self.fail("NONFINITE", "nonfinite stage")
        for gate in self.gates:
            if values[gate.sensor] < 0:
                self.fail(
                    "STAGE_DOMAIN",
                    f"negative sensing stage for {self.state_ids[gate.sensor]} at {time!r}",
                )

    def _ratio(self, count: float, gate: _Gate) -> tuple[bool, float]:
        density = count / gate.volume
        if not math.isfinite(density):
            self.fail("NONFINITE", "nonfinite sensing density")
        if density <= gate.threshold:
            return True, density / gate.threshold
        return False, gate.threshold / density

    def rhs(self, t: float, values: NDArray[np.float64]) -> NDArray[np.float64]:
        if self.calls >= self.spec.max_nfev:
            self.fail("WORK_LIMIT", "RHS evaluation budget exhausted")
        self.calls += 1
        self.domain(t, values)
        output = np.empty(len(self.state_ids))
        for gate in self.gates:
            low, ratio = self._ratio(float(values[gate.sensor]), gate)
            power = ratio**gate.exponent
            repression = (1.0 if low else power) / (1.0 + power)
            mrna, protein = float(values[gate.mrna]), float(values[gate.protein])
            output[gate.mrna] = (
                gate.basal + gate.induced * repression - gate.mrna_decay * mrna
            )
            output[gate.protein] = (
                gate.translation * mrna - gate.protein_decay * protein
            )
        for signal in self.signals:
            medium = float(values[signal.medium])
            density = medium / signal.volume
            if not math.isfinite(density):
                self.fail("NONFINITE", "nonfinite medium density")
            exported, imported = [], []
            for exchange in signal.exchanges:
                count = float(values[exchange.pool])
                outward = exchange.export * count
                inward = exchange.inward * (exchange.volume * density)
                synthesis = exchange.synthesis * float(values[exchange.synthase])
                output[exchange.pool] = (synthesis + inward) - (
                    outward + exchange.loss * count
                )
                exported.append(exchange.population * outward)
                imported.append(exchange.population * inward)
            outward_total = (exported[0] + exported[1]) + exported[2]
            inward_total = (imported[0] + imported[1]) + imported[2]
            output[signal.medium] = outward_total - (
                inward_total + signal.decay * medium
            )
        if not np.isfinite(output).all():
            self.fail("NONFINITE", "nonfinite RHS arithmetic")
        return output

    def jacobian(self, t: float, values: NDArray[np.float64]) -> NDArray[np.float64]:
        self.domain(t, values)
        matrix = np.zeros((len(self.state_ids), len(self.state_ids)))
        for gate in self.gates:
            count = float(values[gate.sensor])
            low, ratio = self._ratio(count, gate)
            scale = 1.0 + ratio**gate.exponent
            # Differentiate the stable low/high ratio formulas with respect to
            # count. The low formula includes the n=1 limit at count zero.
            if low:
                numerator = (count,) * (gate.exponent - 1)
                denominator = (gate.volume, gate.threshold) * gate.exponent
            else:
                numerator = (gate.volume, gate.threshold) * gate.exponent
                denominator = (count,) * (gate.exponent + 1)
            derivative = _fraction(
                (gate.induced, float(gate.exponent)) + numerator,
                (scale, scale) + denominator,
            )
            matrix[gate.mrna, gate.sensor] = -derivative
            matrix[gate.mrna, gate.mrna] = -gate.mrna_decay
            matrix[gate.protein, gate.mrna] = gate.translation
            matrix[gate.protein, gate.protein] = -gate.protein_decay
        for signal in self.signals:
            imported = []
            for exchange in signal.exchanges:
                inward = _fraction((exchange.inward, exchange.volume), (signal.volume,))
                matrix[exchange.pool, exchange.pool] = -exchange.export - exchange.loss
                matrix[exchange.pool, signal.medium] = inward
                matrix[exchange.pool, exchange.synthase] = exchange.synthesis
                matrix[signal.medium, exchange.pool] = (
                    exchange.population * exchange.export
                )
                imported.append(exchange.population * inward)
            matrix[signal.medium, signal.medium] = -sum(imported) - signal.decay
        if not np.isfinite(matrix).all():
            self.fail("NONFINITE", "nonfinite Jacobian arithmetic")
        return matrix


def solve_ode(model: FIR, spec: ODEExecutionSpec) -> ODETrajectory:
    """Integrate a P10 FIR exclusively on the supplied requested sample grid."""
    if type(model) is not FIR or type(spec) is not ODEExecutionSpec:
        raise TypeError("require verified oscillator FIR and ODEExecutionSpec")
    if spec.profile != "ode":
        raise ODEExecutionError(
            "UNSUPPORTED_PROFILE", spec, 0, "P10 supports deterministic ode only"
        )

    model_data = model.normalized_model()
    states = tuple(row["id"] for row in model_data["states"])
    initial = tuple(float(row["initial"]) for row in model_data["states"])
    kernel = Kernel(model, spec)
    njev = nlu = 0
    rows: tuple[tuple[float, ...], ...]
    if spec.time_grid[-1] == 0.0:
        rows = (initial,)
    else:
        method: Literal["DOP853", "Radau"] = (
            "Radau" if spec.method == "Radau" else "DOP853"
        )
        options: dict[str, Any] = {"jac": kernel.jacobian} if method == "Radau" else {}
        try:
            with np.errstate(
                over="raise", invalid="raise", divide="raise", under="ignore"
            ):
                result = solve_ivp(
                    kernel.rhs,
                    (0.0, spec.time_grid[-1]),
                    initial,
                    method=method,
                    t_eval=spec.time_grid,
                    rtol=spec.rtol,
                    atol=spec.atol,
                    max_step=spec.max_step,
                    first_step=None,
                    vectorized=False,
                    dense_output=False,
                    events=None,
                    **options,
                )
            if not result.success or result.status != 0:
                kernel.fail("INTEGRATION_FAILURE", "backend did not complete")
            samples = np.asarray(result.y)
            if not np.array_equal(result.t, spec.time_grid) or samples.shape != (
                len(states),
                len(spec.time_grid),
            ):
                kernel.fail(
                    "INCOMPLETE_OUTPUT",
                    "backend returned incomplete grid or state columns",
                )
            if samples.dtype != np.dtype(np.float64):
                kernel.fail(
                    "INCOMPLETE_OUTPUT", "backend did not return binary64 counts"
                )
            if not np.isfinite(samples).all():
                kernel.fail("NONFINITE", "nonfinite returned counts")
            if np.any(samples < 0):
                kernel.fail("NEGATIVE_OUTPUT", "negative returned counts")
            if spec.time_grid[0] == 0.0 and not np.array_equal(samples[:, 0], initial):
                kernel.fail(
                    "INCOMPLETE_OUTPUT",
                    "zero-time output differs from the initial state",
                )
            if kernel.calls == 0:
                kernel.fail(
                    "INTEGRATION_FAILURE",
                    "backend reported success without an RHS evaluation",
                )
            if isinstance(result.njev, (bool, np.bool_)) or isinstance(
                result.nlu, (bool, np.bool_)
            ):
                kernel.fail(
                    "INTEGRATION_FAILURE", "backend returned noninteger work counters"
                )
            njev, nlu = index(result.njev), index(result.nlu)
            if njev < 0 or nlu < 0:
                kernel.fail(
                    "INTEGRATION_FAILURE", "backend returned negative work counters"
                )
            rows = tuple(tuple(float(value) for value in row) for row in samples.T)
        except ArithmeticError as error:
            raise ODEExecutionError(
                "NONFINITE", spec, kernel.calls, str(error)
            ) from error
        except (ValueError, TypeError, np.linalg.LinAlgError) as error:
            raise ODEExecutionError(
                "INTEGRATION_FAILURE", spec, kernel.calls, str(error)
            ) from error

    observations = model_data["observables"]
    columns = {state: i for i, state in enumerate(states)}
    indices = tuple(columns[obs["state"]] for obs in observations)
    return ODETrajectory(
        times=spec.time_grid,
        state_ids=states,
        state_values=rows,
        state_units=tuple(row["unit"] for row in model_data["states"]),
        observable_ids=tuple(obs["id"] for obs in observations),
        observable_values=tuple(
            tuple(row[column] for column in indices) for row in rows
        ),
        observable_units=tuple(obs["unit"] for obs in observations),
        time_unit="s",
        fir_digest=model.digest,
        spec=spec,
        nfev=kernel.calls,
        njev=njev,
        nlu=nlu,
        backend_versions=(("numpy", np.__version__), ("scipy", scipy.__version__)),
    )
