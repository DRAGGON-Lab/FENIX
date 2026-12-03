"""Read-only plots and descriptive summaries of source-verified ODE observations."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import isfinite
from typing import TYPE_CHECKING

from . import community, oscillators, results

if TYPE_CHECKING:
    from matplotlib.figure import Figure

__all__ = ["ExperimentAnalysis", "ObservationSeries", "ObservationSummary"]

_Record = results.RunRecord | community.RunRecord | oscillators.RunRecord


@dataclass(frozen=True, slots=True)
class ObservationSeries:
    """An observable column on the analysis's recorded time grid."""

    observable_id: str
    state_id: str
    owner: str | None
    unit: str
    count_basis: str
    values: tuple[float, ...]

    @property
    def axis_label(self) -> str:
        if self.unit == "molecule":
            if self.count_basis == "representative_cell":
                return "Molecules per representative cell"
            if self.count_basis == "environment_total":
                return "Total molecules in environment"
        return f"{self.unit} ({self.count_basis.replace('_', ' ')})"


@dataclass(frozen=True, slots=True)
class ObservationSummary:
    """Values and extrema at recorded samples, with the earliest time for ties."""

    observable_id: str
    unit: str
    count_basis: str
    samples: int
    initial: float
    final: float
    minimum: float
    minimum_time_s: float
    maximum: float
    maximum_time_s: float


@dataclass(frozen=True, slots=True)
class ExperimentAnalysis:
    """A source-linked view of a single verified deterministic ODE record."""

    experiment_id: str
    experiment_revision: int
    experiment_digest: str
    fir_digest: str
    times_s: tuple[float, ...]
    series: tuple[ObservationSeries, ...]

    @classmethod
    def from_record(cls, record: _Record) -> ExperimentAnalysis:
        """Read observations from a native M0, P08 or P10 ODE record."""
        if not isinstance(
            record, (results.RunRecord, community.RunRecord, oscillators.RunRecord)
        ):
            raise TypeError("analysis requires a verified FENIX ODE RunRecord")
        data = record.result.to_dict()
        source = record.manifest.to_dict()["sources"]["experiment"]
        ids = data["observable_ids"]
        owners = data.get("observable_owners", (None,) * len(ids))
        scopes = data.get("observable_scopes", ("representative_cell",) * len(ids))
        rows = data["observable_values"]
        columns = tuple(
            ObservationSeries(
                observable_id,
                state_id,
                owner,
                unit,
                scope,
                tuple(row[index] for row in rows),
            )
            for index, (observable_id, state_id, owner, unit, scope) in enumerate(
                zip(
                    ids,
                    data["observable_state_ids"],
                    owners,
                    data["observable_units"],
                    scopes,
                    strict=True,
                )
            )
        )
        return cls(
            source["id"],
            source["revision"],
            source["digest"],
            data["fir_digest"],
            tuple(data["times"]),
            columns,
        )

    def window(
        self, *, start_s: float | None = None, stop_s: float | None = None
    ) -> ExperimentAnalysis:
        """Select the recorded samples within an inclusive time window."""
        for bound in (start_s, stop_s):
            if bound is not None and not isfinite(bound):
                raise ValueError("time window bounds must be finite")
        first = 0 if start_s is None else bisect_left(self.times_s, start_s)
        last = (
            len(self.times_s) if stop_s is None else bisect_right(self.times_s, stop_s)
        )
        if first >= last:
            raise ValueError("time window contains no recorded samples")
        return replace(
            self,
            times_s=self.times_s[first:last],
            series=tuple(
                replace(column, values=column.values[first:last])
                for column in self.series
            ),
        )

    def _select(
        self, observable_ids: Sequence[str] | None
    ) -> tuple[ObservationSeries, ...]:
        if observable_ids is None:
            return self.series
        if isinstance(observable_ids, str):
            raise TypeError("observable_ids must be a sequence of IDs")
        columns = {column.observable_id: column for column in self.series}
        selected = []
        for id_ in observable_ids:
            if id_ not in columns:
                raise ValueError(f"unknown observable {id_!r}")
            selected.append(columns[id_])
        if len({column.observable_id for column in selected}) != len(selected):
            raise ValueError("observable_ids contains duplicate IDs")
        return tuple(selected)

    def summarize(
        self, observable_ids: Sequence[str] | None = None
    ) -> tuple[ObservationSummary, ...]:
        """Return endpoints and sampled extrema for each selected observable."""
        summaries = []
        for column in self._select(observable_ids):
            values = column.values
            low, high = min(values), max(values)
            summaries.append(
                ObservationSummary(
                    column.observable_id,
                    column.unit,
                    column.count_basis,
                    len(values),
                    values[0],
                    values[-1],
                    low,
                    self.times_s[values.index(low)],
                    high,
                    self.times_s[values.index(high)],
                )
            )
        return tuple(summaries)

    def _groups(
        self, observable_ids: Sequence[str] | None
    ) -> list[list[ObservationSeries]]:
        groups: dict[tuple[str, str], list[ObservationSeries]] = {}
        for column in self._select(observable_ids):
            groups.setdefault((column.unit, column.count_basis), []).append(column)
        if not groups:
            raise ValueError("there are no observations to plot")
        return list(groups.values())

    def plot_time_series(self, observable_ids: Sequence[str] | None = None) -> Figure:
        """Plot recorded observations on a separate axis for each count basis and unit."""
        groups = self._groups(observable_ids)
        figure = _figure((8.0, 2.8 * len(groups)))
        first = None
        for index, group in enumerate(groups, start=1):
            axes = figure.add_subplot(len(groups), 1, index, sharex=first)
            if first is None:
                first = axes
            for column in group:
                axes.plot(
                    self.times_s,
                    column.values,
                    marker="o" if len(self.times_s) == 1 else None,
                    label=column.observable_id,
                )
            axes.set_ylabel(group[0].axis_label)
            axes.legend()
        figure.axes[-1].set_xlabel("Time (s)")
        return figure

    def plot_summary(self, observable_ids: Sequence[str] | None = None) -> Figure:
        """Show observed ranges and initial and final samples by count basis."""
        groups = self._groups(observable_ids)
        figure = _figure(
            (8.0, sum(max(2.2, 1.4 + 0.38 * len(group)) for group in groups))
        )
        for index, group in enumerate(groups, start=1):
            axes = figure.add_subplot(len(groups), 1, index)
            rows = range(len(group))
            summary = self.summarize([column.observable_id for column in group])
            axes.hlines(
                rows,
                [item.minimum for item in summary],
                [item.maximum for item in summary],
                color="0.65",
                label="Sampled range",
            )
            axes.scatter(
                [item.initial for item in summary],
                rows,
                marker="o",
                facecolors="none",
                edgecolors="#2166ac",
                label="Initial sample",
            )
            axes.scatter(
                [item.final for item in summary],
                rows,
                marker="x",
                color="#b34a16",
                label="Final sample",
            )
            axes.set_yticks(rows, [item.observable_id for item in summary])
            axes.invert_yaxis()
            axes.set_xlabel(group[0].axis_label)
            axes.legend()
        return figure

    def plot_phase(self, x: str, y: str) -> Figure:
        """Plot two distinct observables along their shared sampled time grid."""
        horizontal, vertical = self._select((x, y))
        figure = _figure((6.0, 4.6))
        axes = figure.add_subplot()
        axes.plot(
            horizontal.values,
            vertical.values,
            marker="." if len(self.times_s) == 1 else None,
        )
        axes.set_xlabel(f"{x}\n{horizontal.axis_label}")
        axes.set_ylabel(f"{y}\n{vertical.axis_label}")
        return figure


def _figure(size: tuple[float, float]) -> Figure:
    try:
        from matplotlib.figure import Figure
    except ModuleNotFoundError as exc:
        if exc.name == "matplotlib":
            raise RuntimeError(
                "Experiment plotting requires the fenix-bio[plot] extra"
            ) from exc
        raise
    return Figure(figsize=size, layout="constrained")
