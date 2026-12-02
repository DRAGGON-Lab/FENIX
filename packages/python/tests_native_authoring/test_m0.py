"""Bounded M0 authoring regressions against native sources and P04 evidence."""

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fenix import results
from fenix.authoring import (
    AssayRunError,
    GeneticNetworkBuilder,
    Molecule,
    MoleculeType,
    PortRef,
    Protein,
    Transcript,
    commit_design,
    commit_experiment,
)
from fenix.bioir import (
    BioIRValidationError,
    ExperimentDocument,
    InitialCount,
    Metadata,
    Quantity,
)
from fenix.compiler import compile_experiment
from fenix.execution import ODEExecutionError, ODEExecutionSpec

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "examples/m0"), str(ROOT / "conformance/native")]

from authoring import build_assay  # noqa: E402
from ode_common import decode, make_references  # noqa: E402
from production_decay import CASES, build_experiment  # noqa: E402


def change_component(sample, **changes):
    network = sample.strain.genetic_network
    component = replace(network.components[0], **changes)
    return replace(
        sample,
        strain=replace(
            sample.strain, genetic_network=replace(network, components=[component])
        ),
    )


class TestM0Authoring(unittest.TestCase):
    def test_builder_snapshots_and_registration(self):
        builder = GeneticNetworkBuilder("reporter")
        assay = build_assay("DOP853")
        original = assay.samples[0].strain.genetic_network.components[0]
        production, decay = original.functions
        reporter = Protein(
            "GFP", functions=[production], initial_count=original.initial_count
        )
        self.assertIs(builder.add(reporter), reporter)
        before = builder.build()
        with self.assertRaisesRegex(ValueError, "duplicate component ID"):
            builder.add(Transcript("GFP"))
        for unregistered in (Protein("GFP"), Protein("missing")):
            with self.assertRaisesRegex(ValueError, "not registered"):
                builder.add_function(unregistered, decay)
        builder.add_function(reporter, decay)
        transcript = builder.add(Transcript("transcript"))
        after = builder.build()
        self.assertEqual(
            [component.id for component in after.components], ["GFP", "transcript"]
        )
        self.assertEqual(before.components, (reporter,))
        self.assertEqual(after.components[0].functions, (production, decay))
        self.assertEqual(after.components[0].initial_count, original.initial_count)
        self.assertEqual(transcript.amount, PortRef(None, "transcript", "amount"))
        with self.assertRaises(FrozenInstanceError):
            reporter.id = "changed"

    def test_typed_component_bindings_preserve_m0_artifacts(self):
        for method in ("DOP853", "Radau"):
            original = build_assay(method)
            original_rows = original.run()
            sample = original.samples[0]
            component = sample.strain.genetic_network.components[0]
            production, decay = component.functions
            for implicit in (True, False):
                with self.subTest(method=method, implicit=implicit):
                    builder = GeneticNetworkBuilder("reporter")
                    gfp = builder.add(
                        Molecule(
                            component.id,
                            type=MoleculeType.PROTEIN,
                            initial_count=component.initial_count,
                        )
                        if implicit
                        else Protein(
                            component.id, initial_count=component.initial_count
                        )
                    )
                    builder.add_function(
                        gfp,
                        replace(production, outputs=() if implicit else (gfp.amount,)),
                    )
                    builder.add_function(
                        gfp,
                        replace(
                            decay,
                            inputs=() if implicit else (sample.strain.port(gfp.id),),
                        ),
                    )
                    strain = replace(sample.strain, genetic_network=builder.build())
                    authored = replace(
                        original,
                        samples=[replace(sample, strain=strain)],
                        observations=[
                            replace(original.observations[0], target=gfp.amount)
                        ],
                    )
                    self.assertEqual(authored.run(), original_rows)
                    current = authored.last_run.experiments[sample.id]
                    accepted = original.last_run.experiments[sample.id]
                    self.assertEqual(
                        current.source_design.canonical_content_bytes(),
                        accepted.source_design.canonical_content_bytes(),
                    )
                    self.assertEqual(
                        current.canonical_content_bytes(),
                        accepted.canonical_content_bytes(),
                    )
                    self.assertEqual(
                        authored.last_run.firs[sample.id].digest,
                        original.last_run.firs[sample.id].digest,
                    )

    def test_typed_m0_rejects_invalid_function_and_observation_refs(self):
        assay = build_assay("DOP853")
        sample = assay.samples[0]
        production, decay = sample.strain.genetic_network.components[0].functions
        gfp = Protein("GFP")
        network = sample.strain.genetic_network

        def with_functions(*functions):
            return replace(
                sample,
                strain=replace(
                    sample.strain,
                    genetic_network=replace(
                        network, components=[replace(gfp, functions=functions)]
                    ),
                ),
            )

        for invalid, message in (
            (gfp.density, "unresolved M0 amount"),
            (PortRef(None, "missing", "amount"), "must target"),
            (PortRef(None, "GFP", "missing"), "unresolved M0 amount"),
            (PortRef("elsewhere", "GFP", "amount"), "owner.*conflicts"),
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, message):
                    commit_design(
                        with_functions(replace(production, outputs=[invalid]), decay)
                    )
                valid = with_functions(production, decay)
                with self.assertRaisesRegex(ValueError, message):
                    commit_experiment(
                        valid,
                        design=commit_design(valid),
                        observations=[replace(assay.observations[0], target=invalid)],
                    )

    def test_native_sources_fir_and_numerics(self):
        references = {
            case["id"]: case for case in make_references("0" * 40)["scenarios"]
        }
        for case_id, (alpha, beta, initial, times) in CASES.items():
            for method in ("DOP853", "Radau"):
                with self.subTest(case=case_id, method=method):
                    assay = build_assay(method)
                    sample = assay.samples[0]
                    conditions = replace(
                        sample.conditions,
                        parameter_assignments=[
                            replace(
                                assignment,
                                quantity=replace(assignment.quantity, value=value),
                            )
                            for assignment, value in zip(
                                sample.conditions.parameter_assignments,
                                (alpha, beta),
                                strict=True,
                            )
                        ],
                        intracellular=[
                            InitialCount(
                                species="GFP",
                                quantity=Quantity(value=initial, unit="molecule"),
                            )
                        ],
                    )
                    sample = change_component(
                        replace(sample, id="ode_" + case_id, conditions=conditions),
                        initial_count=None,
                    )
                    assay = replace(
                        assay,
                        samples=[sample],
                        simulation=replace(assay.simulation, times=list(times)),
                    )
                    rows = assay.run()
                    run = assay.last_run
                    self.assertIsNotNone(run)
                    experiment = run.experiments[sample.id]
                    fir = run.firs[sample.id]
                    independent = build_experiment(case_id)
                    reference = references[case_id]
                    pairs = {
                        "design": (experiment.source_design, independent.source_design),
                        "experiment": (experiment, independent),
                    }
                    for kind, (actual, expected) in pairs.items():
                        self.assertEqual(
                            actual.canonical_content_bytes(),
                            expected.canonical_content_bytes(),
                        )
                        self.assertEqual(actual.digest, expected.digest)
                        self.assertEqual(
                            actual.digest, reference["artifacts"][kind]["sha256"]
                        )
                    self.assertEqual(
                        fir.model.canonical_model_bytes().hex(),
                        reference["artifacts"]["model"]["hex"],
                    )
                    self.assertEqual(
                        fir.model.identity_bytes().hex(),
                        reference["artifacts"]["identity"]["hex"],
                    )
                    self.assertEqual(
                        fir.digest, reference["artifacts"]["identity"]["sha256"]
                    )

                    self.assertEqual(tuple(row.time_s for row in rows), times)
                    for row, expected in zip(rows, reference["samples"], strict=True):
                        self.assertEqual(row.time_s, decode(expected["time_bits"]))
                        value = float(expected["expected"])
                        self.assertLessEqual(
                            abs(row.value - value), 1e-9 + 1e-8 * abs(value)
                        )
                        self.assertEqual(
                            (
                                row.sample_id,
                                row.replicate,
                                row.observable_id,
                                row.state_id,
                                row.unit,
                                row.count_basis,
                            ),
                            (
                                sample.id,
                                0,
                                "amount",
                                "x",
                                "molecule",
                                "representative_cell",
                            ),
                        )

                    record = run.records[sample.id]
                    restored_experiment = ExperimentDocument.from_json(
                        experiment.to_json(), designs=(experiment.source_design,)
                    )
                    manifest_bytes = record.manifest.to_json().encode()
                    restored = results.RunRecord.from_json(
                        manifest_bytes,
                        record.result_bytes,
                        experiment=restored_experiment,
                    )
                    self.assertEqual(restored.result_bytes, record.result_bytes)
                    self.assertEqual(
                        restored.manifest.to_json().encode(), manifest_bytes
                    )

    def test_exact_design_and_execution_independence(self):
        assay = build_assay()
        sample = assay.samples[0]
        design = commit_design(sample).with_metadata(Metadata(name="GFP"))
        experiment = commit_experiment(
            sample, design=design, observations=assay.observations
        )
        self.assertIs(experiment.source_design, design)
        changed_chassis = replace(
            sample.strain.chassis, cell_volume=Quantity(value=2e-15, unit="L")
        )
        for changed in (
            replace(sample, design_revision=2),
            replace(sample, strain=replace(sample.strain, chassis=changed_chassis)),
        ):
            with self.assertRaises(BioIRValidationError) as raised:
                commit_experiment(
                    changed, design=design, observations=assay.observations
                )
            self.assertEqual(raised.exception.category, "DESIGN_REFERENCE")

        assay.run()
        altered = replace(
            assay,
            simulation=replace(assay.simulation, method="Radau", times=[0.0, 0.25]),
        )
        altered.run()
        expected_fir = compile_experiment(experiment)
        for completed in (assay, altered):
            run = completed.last_run
            self.assertEqual(run.experiments[sample.id].digest, experiment.digest)
            self.assertEqual(
                run.firs[sample.id].model.identity_bytes(),
                expected_fir.model.identity_bytes(),
            )

    def test_snapshots_and_observation_order(self):
        base = build_assay()
        sample = base.samples[0]
        metadata = {"notes": ["original"]}
        strain = replace(sample.strain, genome_metadata=metadata)
        assignments = list(reversed(sample.conditions.parameter_assignments))
        sample = replace(
            sample,
            strain=strain,
            conditions=replace(sample.conditions, parameter_assignments=assignments),
        )
        observation = base.observations[0]
        observations = [replace(observation, id="z"), replace(observation, id="a")]
        times = [0.0, 1.0]
        assay = replace(
            base,
            samples=[sample],
            observations=observations,
            simulation=replace(base.simulation, times=times),
        )
        metadata["notes"].append("edited")
        assignments.clear()
        observations.reverse()
        times.append(2.0)
        self.assertEqual(strain.genome_metadata["notes"], ("original",))
        self.assertEqual(
            [(r.time_s, r.observable_id) for r in assay.run()],
            [(0, "z"), (0, "a"), (1, "z"), (1, "a")],
        )
        run = assay.last_run
        self.assertIs(assay.measurements, run.measurements)
        self.assertEqual(
            tuple(a.parameter for a in run.experiments[sample.id].content.parameters),
            ("beta", "alpha"),
        )
        self.assertEqual(
            tuple(o.id for o in run.experiments[sample.id].content.observables),
            ("z", "a"),
        )
        with self.assertRaises(TypeError):
            run.records[sample.id] = None
        with self.assertRaises(FrozenInstanceError):
            assay.measurements[0].value = 10

    def test_preflight_rejections_do_not_start_native_run(self):
        base = build_assay()
        sample = base.samples[0]
        conditions = sample.conditions
        component = sample.strain.genetic_network.components[0]
        production, decay = component.functions
        observation = base.observations[0]
        initial = InitialCount(
            species="GFP", quantity=Quantity(value=5, unit="molecule")
        )
        alpha, beta = conditions.parameter_assignments
        strain = sample.strain
        chassis = strain.chassis
        design_cases = [
            replace(sample, profile="p08"),
            replace(sample, strain=replace(strain, removal_rate=beta.quantity)),
            replace(sample, strain=replace(strain, permeability=1)),
            replace(
                sample,
                strain=replace(
                    strain, chassis=replace(chassis, mass_per_cell=initial.quantity)
                ),
            ),
            change_component(sample, compartment="medium"),
            change_component(
                sample, ports=[replace(component.ports[0], kind="molecular_density")]
            ),
            change_component(
                sample, functions=[replace(production, model="unsupported"), decay]
            ),
            change_component(
                sample,
                functions=[replace(production, inputs=[observation.target]), decay],
            ),
            change_component(
                sample,
                functions=[
                    production,
                    replace(decay, inputs=[PortRef("cell", "GFP", "missing")]),
                ],
            ),
        ]
        for metabolism in (
            replace(chassis.metabolism, expression_capacity=alpha.quantity),
            replace(chassis.metabolism, growth_law="growth"),
        ):
            design_cases.append(
                replace(
                    sample,
                    strain=replace(
                        strain, chassis=replace(chassis, metabolism=metabolism)
                    ),
                )
            )

        experiment_cases = [
            change_component(sample, initial_count=None),
            change_component(sample, initial_count=Quantity(value=5, unit="L")),
            replace(sample, interventions=["addition"]),
        ]
        for changes in (
            {"parameter_assignments": [alpha]},
            {"parameter_assignments": [alpha, alpha]},
            {"parameter_assignments": [replace(alpha, quantity=beta.quantity), beta]},
            {"intracellular": [initial]},
            {"extracellular": [initial]},
            {"compartment_totals": [initial]},
            {"populations": [1]},
            {"biomass": initial.quantity},
        ):
            experiment_cases.append(
                replace(sample, conditions=replace(conditions, **changes))
            )

        cases = [
            (stage, replace(base, samples=[variant]))
            for stage, variants in (
                ("design", design_cases),
                ("experiment", experiment_cases),
            )
            for variant in variants
        ]
        cases.extend(
            ("experiment", replace(base, observations=observations))
            for observations in (
                [replace(observation, target=PortRef("other", "GFP", "amount"))],
                [observation, observation],
            )
        )
        for changes in (
            {"backend": "sciml"},
            {"method": "LSODA"},
            {"rtol": None},
            {"times": [0.0, 0.0]},
            {"replicates": 2},
            {"root_seed": 0},
            {"max_events": 0},
        ):
            cases.append(
                (
                    "execution_settings",
                    replace(base, simulation=replace(base.simulation, **changes)),
                )
            )

        with patch("fenix.results.run_experiment") as native:
            for stage, invalid in cases:
                with self.subTest(stage=stage, invalid=invalid):
                    with self.assertRaises(AssayRunError) as raised:
                        invalid.run()
                    error = raised.exception
                    self.assertEqual((error.stage, error.sample_id), (stage, sample.id))
                    self.assertIs(error.diagnostic, error.__cause__)
                    self.assertIsNone(invalid.last_run)
                    self.assertEqual(invalid.measurements, ())
            with patch(
                "fenix.authoring._assay.compile_experiment",
                side_effect=ValueError("invalid FIR"),
            ):
                with self.assertRaises(AssayRunError) as raised:
                    base.run()
                self.assertEqual(raised.exception.stage, "compilation")
            native.assert_not_called()

    def test_failed_rerun_preserves_publication(self):
        assay = build_assay()
        rows = assay.run()
        successful = assay.last_run
        native = results.run_experiment

        def exhaust_budget(experiment, spec):
            return native(experiment, replace(spec, max_nfev=1))

        with patch("fenix.results.run_experiment", side_effect=exhaust_budget):
            with self.assertRaises(AssayRunError) as raised:
                assay.run()
        self.assertEqual(raised.exception.stage, "execution")
        self.assertIsInstance(raised.exception.diagnostic, ODEExecutionError)
        self.assertIs(assay.last_run, successful)
        self.assertIs(assay.measurements, rows)

    def test_concurrent_run_rejects_without_publishing(self):
        assay = build_assay()
        entered, proceed = Event(), Event()
        native = results.run_experiment

        def wait_then_run(experiment, spec: ODEExecutionSpec):
            entered.set()
            if not proceed.wait(timeout=10):
                raise RuntimeError("test did not release native run")
            return native(experiment, spec)

        with patch(
            "fenix.results.run_experiment", side_effect=wait_then_run
        ) as execute:
            with ThreadPoolExecutor() as pool:
                first = pool.submit(assay.run)
                try:
                    self.assertTrue(entered.wait(timeout=10))
                    with self.assertRaises(AssayRunError) as raised:
                        assay.run()
                    self.assertEqual(raised.exception.stage, "concurrency")
                    self.assertIsNone(assay.last_run)
                finally:
                    proceed.set()
                self.assertIs(first.result(timeout=10), assay.measurements)
            execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
