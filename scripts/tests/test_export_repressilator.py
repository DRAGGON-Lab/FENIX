"""FENIX-side export checks, independent of the MicroSimulator installation."""

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fenix.oscillators import Design, Experiment, compile_experiment

from examples.export_repressilator import EXTENSION, export_repressilator

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "spec/oscillators/examples"
SINGLE = FIXTURES / "single-cell"


def read_pair(folder):
    design = Design.from_json((folder / "design.json").read_bytes())
    experiment = Experiment.from_json(
        (folder / "experiment.json").read_bytes(), design=design
    )
    return design, experiment


def changed_experiment(experiment):
    """Produce an asymmetric second committed Experiment for the native check."""
    content = experiment.to_dict()["content"]
    content["revision"] += 1
    for row, value in zip(
        content["initial_counts"], (0, 84, 210, 151, 230, 50), strict=True
    ):
        row["value"] = value
    changes = {
        "par_b1": 0.125,
        "par_h2": 125,
        "par_K3": 2e17,
        "par_n2": 3,
        "par_beta1": 0.075,
        "par_gp2": 0.04,
        "par_gm3": 0.02,
    }
    for row in content["parameters"]:
        row["value"] = changes.get(row["parameter"], row["value"])
    return experiment.replace_content(content)


def export(design, experiment):
    run = export_repressilator(design.to_bytes(), experiment.to_bytes())
    model = run["spec"]["model"]["spec"]
    return run, model["strains"][0], model["extensions"][EXTENSION]


class TestExportRepressilator(unittest.TestCase):
    def test_run_and_provenance(self):
        design, experiment = read_pair(SINGLE)
        run, strain, evidence = export(design, experiment)
        spec = run["spec"]
        self.assertEqual(run["apiVersion"], "microsimulator.org/v1alpha1")
        self.assertEqual(run["kind"], "Run")
        self.assertEqual(spec["backend"]["type"], "CPU")
        self.assertEqual(spec["seed"], "0")
        self.assertEqual(spec["timeStep"], 1 / 64)
        self.assertEqual(spec["stop"], {"steps": 2_560_000})
        self.assertEqual(spec["model"]["spec"]["mechanics"], {"enabled": False})
        (founder,) = strain["founders"]
        self.assertTrue(founder["fixed"])
        self.assertEqual(founder["length"], 4 * strain["radius"])
        volume = (
            math.pi * strain["radius"] ** 2 * (founder["length"] + 2 * strain["radius"])
        )
        self.assertEqual(evidence["conversion_volume_um3"], volume)
        self.assertAlmostEqual(volume, 1, places=6)
        self.assertEqual(evidence["fir_digest"], compile_experiment(experiment).digest)
        self.assertEqual(
            evidence["design"], {"schema_version": "0.3.0", **design.reference}
        )
        self.assertEqual(
            evidence["experiment"], {"schema_version": "0.3.0", **experiment.reference}
        )
        self.assertEqual(evidence["state_to_species"]["m1"], "mrna1")
        self.assertEqual(evidence["observable_to_state"]["observe_p1"], "p1")
        for row in founder["species"]:
            self.assertIn(row["name"], evidence["state_to_species"].values())
        self.assertNotIn("extensionsRequired", spec["model"]["spec"])

    def test_changed_experiment_changes_initial_levels_and_rates(self):
        design, experiment = read_pair(SINGLE)
        changed = changed_experiment(experiment)
        _, original, original_evidence = export(design, experiment)
        _, modified, modified_evidence = export(design, changed)
        self.assertEqual(original_evidence["design"], modified_evidence["design"])
        self.assertNotEqual(
            original_evidence["fir_digest"], modified_evidence["fir_digest"]
        )
        self.assertNotEqual(original["expression"], modified["expression"])
        observed = {
            row["name"]: row["value"] for row in modified["founders"][0]["species"]
        }
        for row in changed.to_dict()["content"]["initial_counts"]:
            name, expected = row["target"]["species"], row["value"]
            self.assertAlmostEqual(
                observed[name] * modified_evidence["conversion_volume_um3"],
                expected,
                delta=abs(expected) * 2**-24,
            )

    def test_rejects_mismatched_and_unsupported_sources(self):
        design, experiment = read_pair(SINGLE)
        new_content = design.to_dict()["content"]
        new_content["revision"] += 1
        new_design = design.replace_content(new_content)
        with self.assertRaisesRegex(ValueError, "DESIGN_LINK"):
            export(new_design, experiment)
        with self.assertRaisesRegex(
            ValueError, "requires the P10 single-cell template"
        ):
            export(*read_pair(FIXTURES / "three-strain"))

    def test_repressor_expression_uses_the_renamed_source_species(self):
        design, experiment = read_pair(SINGLE)
        design_content = design.to_dict()["content"]
        design_content["revision"] += 1
        for species in design_content["owners"][0]["species"]:
            if species["role"] == "p3":
                species["id"] = "repressor_three"
        for gate in design_content["gates"]:
            for endpoint in (gate["protein"], gate["sensor"]):
                if endpoint["species"] == "protein3":
                    endpoint["species"] = "repressor_three"
        new_design = design.replace_content(design_content)
        content = experiment.to_dict()["content"]
        content["design"] = new_design.reference
        for row in content["initial_counts"] + content["observables"]:
            if row["target"]["species"] == "protein3":
                row["target"]["species"] = "repressor_three"
        _, strain, evidence = export(
            new_design, Experiment.from_content(content, design=new_design)
        )
        self.assertEqual(evidence["state_to_species"]["p3"], "repressor_three")
        rates = {rule["name"]: rule["value"] for rule in strain["expression"]}
        self.assertIn("repressor_three", json.dumps(rates["mrna1"]))
        self.assertNotIn("protein3", json.dumps(rates))

    def test_rejects_overflow_and_round_to_zero(self):
        design, experiment = read_pair(SINGLE)
        for key, value in (("par_b1", 1e40), ("par_beta1", 1e-50), ("par_K1", 1e-40)):
            with self.subTest(key=key):
                content = experiment.to_dict()["content"]
                content["revision"] += 1
                for row in content["parameters"]:
                    if row["parameter"] == key:
                        row["value"] = value
                with self.assertRaisesRegex(ValueError, "binary32"):
                    export(design, experiment.replace_content(content))

        for value in (1e-70, 1e30):
            with self.subTest(volume_l=value):
                new_content = design.to_dict()["content"]
                new_content["revision"] += 1
                new_content["owners"][0]["volume"]["value"] = value
                new_design = design.replace_content(new_content)
                content = experiment.to_dict()["content"]
                content["design"] = new_design.reference
                with self.assertRaisesRegex(ValueError, "founder.*binary32"):
                    export(
                        new_design, Experiment.from_content(content, design=new_design)
                    )

    def test_cli_writes_strict_json_and_preserves_existing_output(self):
        command = [
            sys.executable,
            str(ROOT / "examples/export_repressilator.py"),
            str(SINGLE / "design.json"),
            str(SINGLE / "experiment.json"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "repressilator.run.json"
            command += ["--output", str(output)]
            subprocess.run(command, check=True, capture_output=True)
            expected = output.read_bytes()
            self.assertEqual(json.loads(expected)["kind"], "Run")
            failure = subprocess.run(command, check=False, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertEqual(output.read_bytes(), expected)
