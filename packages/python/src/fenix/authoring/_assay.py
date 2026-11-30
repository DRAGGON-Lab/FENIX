"""Preflight, execute and atomically publish a single M0 sample."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field
from threading import Lock
from types import MappingProxyType

from .. import results
from ..bioir import ExperimentDocument
from ..compiler import compile_experiment
from ..execution import ODEExecutionSpec
from ..fir import FIRDocument
from ._definitions import Observation, Sample
from ._m0 import commit_design, commit_experiment


@dataclass(frozen=True, slots=True, kw_only=True)
class Simulation:
    times: Sequence[float]
    backend: str
    method: str
    rtol: float | None = None
    atol: float | None = None
    max_step: float | None = None
    max_nfev: int | None = None
    replicates: int = 1
    root_seed: int | None = None
    max_events: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "times", tuple(self.times))

    def _execution_spec(self) -> ODEExecutionSpec:
        if self.backend != "scipy":
            raise ValueError("M0 simulation backend must be 'scipy'")
        if type(self.replicates) is not int or self.replicates != 1:
            raise ValueError("M0 simulation requires one replicate")
        if self.root_seed is not None or self.max_events is not None:
            raise ValueError("M0 simulation does not support root_seed or max_events")
        rtol, atol, max_step, max_nfev = (
            self.rtol,
            self.atol,
            self.max_step,
            self.max_nfev,
        )
        if rtol is None or atol is None or max_step is None or max_nfev is None:
            raise ValueError(
                "M0 simulation requires explicit rtol, atol, max_step and max_nfev"
            )
        return ODEExecutionSpec(
            time_grid=tuple(self.times),
            method=self.method,
            rtol=rtol,
            atol=atol,
            max_step=max_step,
            max_nfev=max_nfev,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Measurement:
    sample_id: str
    replicate: int
    time_s: float
    observable_id: str
    state_id: str
    value: float
    unit: str
    count_basis: str


@dataclass(frozen=True, slots=True, kw_only=True)
class RunResult:
    """Successful rows and native sources, FIR and records keyed by sample ID.

    Native manifests retain execution provenance and diagnostics.
    """

    measurements: tuple[Measurement, ...]
    experiments: Mapping[str, ExperimentDocument]
    firs: Mapping[str, FIRDocument]
    records: Mapping[str, results.RunRecord]

    def __post_init__(self) -> None:
        object.__setattr__(self, "measurements", tuple(self.measurements))
        object.__setattr__(
            self, "experiments", MappingProxyType(dict(self.experiments))
        )
        object.__setattr__(self, "firs", MappingProxyType(dict(self.firs)))
        object.__setattr__(self, "records", MappingProxyType(dict(self.records)))


class AssayRunError(RuntimeError):
    """A failed run with its sample, stage and original exception."""

    def __init__(self, sample_id: str, stage: str, diagnostic: Exception) -> None:
        self.sample_id = sample_id
        self.stage = stage
        self.diagnostic = diagnostic
        super().__init__(f"sample {sample_id!r}, {stage}: {diagnostic}")


@dataclass(frozen=True, slots=True, eq=False)
class Assay:
    id: str
    _: KW_ONLY
    samples: Sequence[Sample]
    observations: Sequence[Observation]
    simulation: Simulation
    _run_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _last_run: RunResult | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        samples = tuple(self.samples)
        if len(samples) != 1:
            raise ValueError("M0 authoring requires exactly one sample per assay")
        object.__setattr__(self, "samples", samples)
        object.__setattr__(self, "observations", tuple(self.observations))

    @property
    def last_run(self) -> RunResult | None:
        return self._last_run

    @property
    def measurements(self) -> tuple[Measurement, ...]:
        published = self.last_run
        return () if published is None else published.measurements

    def run(self) -> tuple[Measurement, ...]:
        """Execute the validated assay and publish a single successful snapshot."""
        sample = self.samples[0]
        if not self._run_lock.acquire(blocking=False):
            diagnostic = RuntimeError("this assay is already running")
            raise AssayRunError(sample.id, "concurrency", diagnostic) from diagnostic
        stage = "design"
        try:
            design = commit_design(sample)
            stage = "experiment"
            experiment = commit_experiment(
                sample, design=design, observations=self.observations
            )
            stage = "execution_settings"
            spec = self.simulation._execution_spec()
            stage = "compilation"
            fir = compile_experiment(experiment)
            fir.model.require_capability(spec.profile)
            stage = "execution"
            record = results.run_experiment(experiment, spec)
            stage = "measurements"
            result = record.result
            columns = {id: index for index, id in enumerate(result.observable_ids)}
            # The native result follows normalized FIR order. Restore assay order.
            ordered = tuple(
                (observation.id, columns[observation.id])
                for observation in self.observations
            )
            measurements = tuple(
                Measurement(
                    sample_id=sample.id,
                    replicate=0,
                    time_s=time,
                    observable_id=observable_id,
                    state_id=result.observable_state_ids[column],
                    value=values[column],
                    unit=result.observable_units[column],
                    count_basis="representative_cell",
                )
                for time, values in zip(
                    result.times, result.observable_values, strict=True
                )
                for observable_id, column in ordered
            )
            published = RunResult(
                measurements=measurements,
                experiments={sample.id: experiment},
                firs={sample.id: fir},
                records={sample.id: record},
            )
            object.__setattr__(self, "_last_run", published)
            return published.measurements
        except Exception as diagnostic:
            raise AssayRunError(sample.id, stage, diagnostic) from diagnostic
        finally:
            self._run_lock.release()
