"""Preflight, execute and atomically publish a single ODE sample."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field
from threading import Lock
from types import MappingProxyType
from typing import TYPE_CHECKING

from .. import oscillators, results
from ..bioir import ExperimentDocument
from ..compiler import compile_experiment
from ..execution import ODEExecutionSpec
from ..fir import FIRDocument
from ._commit import commit_design, commit_experiment
from ._definitions import Observation, Sample
from ._oscillator import OscillatorSample

if TYPE_CHECKING:
    from ..analysis import ExperimentAnalysis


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
            raise ValueError("ODE simulation backend must be 'scipy'")
        if type(self.replicates) is not int or self.replicates != 1:
            raise ValueError("ODE simulation requires one replicate")
        if self.root_seed is not None or self.max_events is not None:
            raise ValueError("ODE simulation does not support root_seed or max_events")
        rtol, atol, max_step, max_nfev = (
            self.rtol,
            self.atol,
            self.max_step,
            self.max_nfev,
        )
        if rtol is None or atol is None or max_step is None or max_nfev is None:
            raise ValueError(
                "ODE simulation requires explicit rtol, atol, max_step and max_nfev"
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
    experiments: Mapping[str, ExperimentDocument | oscillators.Experiment]
    firs: Mapping[str, FIRDocument | oscillators.FIR]
    records: Mapping[str, results.RunRecord | oscillators.RunRecord]

    def __post_init__(self) -> None:
        object.__setattr__(self, "measurements", tuple(self.measurements))
        object.__setattr__(
            self, "experiments", MappingProxyType(dict(self.experiments))
        )
        object.__setattr__(self, "firs", MappingProxyType(dict(self.firs)))
        object.__setattr__(self, "records", MappingProxyType(dict(self.records)))

    def analyze(self, sample_id: str | None = None) -> ExperimentAnalysis:
        """Inspect an Experiment from the published assay snapshot."""
        from ..analysis import ExperimentAnalysis

        if sample_id is None:
            if len(self.records) != 1:
                raise ValueError(
                    "provide a sample ID when the run has multiple records"
                )
            sample_id = next(iter(self.records))
        if sample_id not in self.records:
            raise ValueError(f"unknown sample {sample_id!r}")
        return ExperimentAnalysis.from_record(self.records[sample_id])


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
    samples: Sequence[Sample | OscillatorSample]
    observations: Sequence[Observation]
    simulation: Simulation
    _run_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _last_run: RunResult | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        samples = tuple(self.samples)
        if len(samples) != 1:
            raise ValueError("authoring requires exactly one sample per assay")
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
            experiment: ExperimentDocument | oscillators.Experiment
            if isinstance(sample, OscillatorSample):
                oscillator_design = commit_design(sample)
                stage = "experiment"
                experiment = commit_experiment(
                    sample, design=oscillator_design, observations=self.observations
                )
            else:
                design = commit_design(sample)
                stage = "experiment"
                experiment = commit_experiment(
                    sample, design=design, observations=self.observations
                )
            stage = "execution_settings"
            spec = self.simulation._execution_spec()
            stage = "compilation"
            fir: FIRDocument | oscillators.FIR
            record: results.RunRecord | oscillators.RunRecord
            if isinstance(experiment, oscillators.Experiment):
                fir = oscillators.compile_experiment(experiment)
                stage = "execution"
                record = oscillators.run_experiment(experiment, spec)
            else:
                fir = compile_experiment(experiment)
                fir.model.require_capability(spec.profile)
                stage = "execution"
                record = results.run_experiment(experiment, spec)
            stage = "measurements"
            measurements = _measurements(sample.id, self.observations, record)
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


def _measurements(
    sample_id: str,
    observations: Sequence[Observation],
    record: results.RunRecord | oscillators.RunRecord,
) -> tuple[Measurement, ...]:
    if isinstance(record, oscillators.RunRecord):
        data = record.result.to_dict()
        times = data["times"]
        values = data["observable_values"]
        ids = data["observable_ids"]
        states = data["observable_state_ids"]
        units = data["observable_units"]
        scopes = data["observable_scopes"]
    else:
        result = record.result
        times = result.times
        values = result.observable_values
        ids = result.observable_ids
        states = result.observable_state_ids
        units = result.observable_units
        scopes = ("representative_cell",) * len(ids)

    columns = {observable_id: index for index, observable_id in enumerate(ids)}
    # The native result follows normalized FIR order. Restore assay order.
    ordered = [
        (observation.id, columns[observation.id]) for observation in observations
    ]
    return tuple(
        Measurement(
            sample_id=sample_id,
            replicate=0,
            time_s=time,
            observable_id=observable_id,
            state_id=states[column],
            value=row[column],
            unit=units[column],
            count_basis=scopes[column],
        )
        for time, row in zip(times, values, strict=True)
        for observable_id, column in ordered
    )
