"""Observation views and plots across source-verified ODE profiles."""

import importlib.util
import io
import unittest
from dataclasses import replace
from pathlib import Path

from fenix import community, oscillators
from fenix.analysis import ExperimentAnalysis
from fenix.execution import ODEExecutionSpec
from test_m0 import build_assay

ROOT = Path(__file__).resolve().parents[3]


class ExperimentAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assay = build_assay("DOP853")
        cls.rows = cls.assay.run()
        cls.native_run = cls.assay.last_run
        cls.analysis = cls.native_run.analyze()

    def test_assay_snapshot_keeps_source_identity_and_values(self):
        experiment = next(iter(self.native_run.experiments.values()))
        fir = next(iter(self.native_run.firs.values()))
        self.assertEqual(self.analysis.experiment_id, experiment.content.id)
        self.assertEqual(self.analysis.experiment_digest, experiment.digest)
        self.assertEqual(self.analysis.fir_digest, fir.digest)
        (column,) = self.analysis.series
        self.assertEqual(column.values, tuple(row.value for row in self.rows))
        self.assertEqual(column.count_basis, "representative_cell")
        (stats,) = self.analysis.summarize()
        self.assertEqual(
            (stats.initial, stats.final), (column.values[0], column.values[-1])
        )
        self.assertEqual(
            (stats.minimum, stats.maximum), (min(column.values), max(column.values))
        )
        with self.assertRaisesRegex(ValueError, "unknown sample"):
            self.native_run.analyze("missing")
        with self.assertRaisesRegex(ValueError, "unknown observable"):
            self.analysis.summarize(["missing"])

    def test_windows_keep_recorded_times_and_extrema_ties(self):
        column = replace(self.analysis.series[0], values=(2.0, 2.0, 1.0, 1.0))
        analysis = replace(
            self.analysis, times_s=(0.0, 0.5, 1.5, 2.0), series=(column,)
        )
        (stats,) = analysis.summarize()
        self.assertEqual((stats.minimum_time_s, stats.maximum_time_s), (1.5, 0.0))
        window = analysis.window(start_s=0.4, stop_s=1.5)
        self.assertEqual(window.times_s, (0.5, 1.5))
        self.assertEqual(window.series[0].values, (2.0, 1.0))
        self.assertEqual(window.experiment_digest, analysis.experiment_digest)
        for bounds in (
            dict(start_s=3),
            dict(start_s=2, stop_s=1),
            dict(stop_s=float("nan")),
        ):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                analysis.window(**bounds)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            analysis.summarize([column.observable_id] * 2)

    def test_empty_observables_can_be_summarized(self):
        empty = replace(self.analysis, series=())
        self.assertEqual(empty.summarize(), ())
        with self.assertRaisesRegex(ValueError, "no observations"):
            empty.plot_time_series()


class SpatialCountBasisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {}
        spec = ODEExecutionSpec(
            time_grid=(0.0, 0.1, 0.2),
            method="DOP853",
            rtol=1e-8,
            atol=1e-10,
            max_step=0.1,
            max_nfev=10_000,
        )
        for adapter, directory in (
            (community, "spec/community/examples"),
            (oscillators, "spec/oscillators/examples/three-strain"),
        ):
            source = ROOT / directory
            design = adapter.Design.from_json((source / "design.json").read_bytes())
            experiment = adapter.Experiment.from_json(
                (source / "experiment.json").read_bytes(), design=design
            )
            if adapter is community:
                content = experiment.to_dict()["content"]
                content["observables"].append({"id": "medium", "state": "env.signal"})
                experiment = adapter.Experiment.from_content(content, design=design)
            cls.records[adapter] = adapter.run_experiment(experiment, spec)

    def test_native_community_and_oscillator_counts_keep_both_bases(self):
        for adapter, record in self.records.items():
            with self.subTest(adapter=adapter.__name__):
                analysis = ExperimentAnalysis.from_record(record)
                self.assertEqual(analysis.times_s, (0.0, 0.1, 0.2))
                self.assertEqual(
                    {series.count_basis for series in analysis.series},
                    {"environment_total", "representative_cell"},
                )
                for series in analysis.series:
                    self.assertIsNotNone(series.owner)
                    self.assertEqual(len(series.values), 3)

    @unittest.skipUnless(
        importlib.util.find_spec("matplotlib"),
        "install the optional plotting dependency",
    )
    def test_plots_separate_bases_and_render_without_a_display(self):
        analysis = ExperimentAnalysis.from_record(self.records[oscillators])
        series = analysis.plot_time_series()
        summary = analysis.plot_summary()
        axes_labels = {
            "Molecules per representative cell",
            "Total molecules in environment",
        }
        self.assertEqual({axis.get_ylabel() for axis in series.axes}, axes_labels)
        self.assertEqual({axis.get_xlabel() for axis in summary.axes}, axes_labels)
        self.assertEqual(
            sum(len(axis.lines) for axis in series.axes), len(analysis.series)
        )
        one = analysis.window(stop_s=0).plot_time_series()
        self.assertEqual(one.axes[0].lines[0].get_marker(), "o")
        left, right, *_ = analysis.series
        phase = analysis.plot_phase(left.observable_id, right.observable_id)
        self.assertEqual(tuple(phase.axes[0].lines[0].get_xdata()), left.values)
        self.assertEqual(tuple(phase.axes[0].lines[0].get_ydata()), right.values)
        for figure in (series, summary, phase):
            png = io.BytesIO()
            figure.savefig(png, format="png")
            self.assertTrue(png.getvalue().startswith(b"\x89PNG"))
