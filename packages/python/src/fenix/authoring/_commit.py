"""Public commit functions for authoring snapshots."""

from collections.abc import Sequence
from typing import overload

from .. import bioir, oscillators
from . import _m0, _oscillator
from ._definitions import Observation, Sample
from ._oscillator import OscillatorSample


@overload
def commit_design(sample: Sample) -> bioir.DesignDocument: ...


@overload
def commit_design(sample: OscillatorSample) -> oscillators.Design: ...


def commit_design(
    sample: Sample | OscillatorSample,
) -> bioir.DesignDocument | oscillators.Design:
    """Project the sample's scientific topology into a native Design."""
    if isinstance(sample, OscillatorSample):
        return _oscillator.commit_design(sample)
    return _m0.commit_design(sample)


@overload
def commit_experiment(
    sample: Sample,
    *,
    design: bioir.DesignDocument,
    observations: Sequence[Observation] = (),
) -> bioir.ExperimentDocument: ...


@overload
def commit_experiment(
    sample: OscillatorSample,
    *,
    design: oscillators.Design,
    observations: Sequence[Observation] = (),
) -> oscillators.Experiment: ...


def commit_experiment(
    sample: Sample | OscillatorSample,
    *,
    design: bioir.DesignDocument | oscillators.Design,
    observations: Sequence[Observation] = (),
) -> bioir.ExperimentDocument | oscillators.Experiment:
    """Commit a native Experiment linked to the matching Design."""
    if isinstance(sample, OscillatorSample):
        if type(design) is not oscillators.Design:
            raise TypeError("expected a verified P10 Design")
        return _oscillator.commit_experiment(
            sample, design=design, observations=observations
        )
    if type(design) is not bioir.DesignDocument:
        raise TypeError("expected a verified M0 Design")
    return _m0.commit_experiment(sample, design=design, observations=observations)
