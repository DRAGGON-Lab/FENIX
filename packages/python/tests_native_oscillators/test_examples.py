"""Exercise the P10 example entry points and verify their exported artifacts."""

from __future__ import annotations

import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fenix.oscillators import FIR, Design, Experiment, RunRecord

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "packages/python/examples/oscillators"
FIXTURES = ROOT / "spec/oscillators/examples"


class ExampleTests(unittest.TestCase):
    def test_exports_and_control_models(self) -> None:
        controls = {
            "single-cell": ("primary", "low-gain"),
            "three-strain": ("primary", "low-gain", "broken-communication"),
        }
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            for template, variants in controls.items():
                baseline = FIR.from_json(
                    (FIXTURES / template / "fir.json").read_bytes()
                ).normalized_model()
                for control in variants:
                    with self.subTest(template=template, control=control):
                        output = work / f"{template}-{control}"
                        subprocess.run(
                            [
                                sys.executable,
                                "-E",
                                "-s",
                                str(SCRIPTS / (template.replace("-", "_") + ".py")),
                                str(output),
                                "--end-seconds",
                                "10",
                                "--control",
                                control,
                            ],
                            cwd=work,
                            capture_output=True,
                            check=True,
                        )
                        design = Design.from_json((output / "design.json").read_bytes())
                        experiment = Experiment.from_json(
                            (output / "experiment.json").read_bytes(), design=design
                        )
                        fir = FIR.from_json(
                            (output / "fir.json").read_bytes(), experiment=experiment
                        )
                        model = fir.normalized_model()
                        expected = FIR.from_json(
                            (FIXTURES / template / "fir.json").read_bytes()
                        ).normalized_model()
                        if control == "low-gain":
                            for parameter in expected["parameters"]:
                                if parameter["id"] in {"n1", "n2", "n3"}:
                                    parameter["value"] = 1
                        if control == "broken-communication":
                            for parameter in expected["parameters"]:
                                if parameter["id"] == "sigma3":
                                    parameter["value"] = 0.0
                            for state in expected["states"]:
                                if state["id"] in {"a13", "a23", "a33", "e3"}:
                                    state["initial"] = 0.0
                        self.assertEqual(model, expected)
                        self.assertEqual(model == baseline, control == "primary")

                        record = RunRecord.from_json(
                            (output / "result.json").read_bytes(),
                            (output / "manifest.json").read_bytes(),
                            experiment=experiment,
                        )
                        result = record.result.to_dict()
                        self.assertEqual(result["fir_digest"], fir.digest)
                        self.assertEqual(result["times"], [0.0, 5.0, 10.0])
                        with (output / "trajectory.csv").open(
                            newline="", encoding="utf-8"
                        ) as stream:
                            rows = csv.reader(stream)
                            self.assertEqual(
                                next(rows), ["time_s", *result["state_ids"]]
                            )
                            self.assertEqual(
                                [tuple(map(float, row)) for row in rows],
                                [
                                    (time, *values)
                                    for time, values in zip(
                                        result["times"],
                                        result["state_values"],
                                        strict=True,
                                    )
                                ],
                            )

    def test_inapplicable_control_does_not_create_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            output = work / "invalid-case"
            result = subprocess.run(
                [
                    sys.executable,
                    "-E",
                    "-s",
                    str(SCRIPTS / "single_cell.py"),
                    str(output),
                    "--control",
                    "broken-communication",
                ],
                cwd=work,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"invalid choice", result.stderr)
            self.assertFalse(output.exists())
