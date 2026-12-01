"""Exercise typed P10 projection against accepted native witnesses."""

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fenix import oscillators
from fenix.authoring import (
    Assay,
    AssayRunError,
    Chassis,
    GateParameters,
    GeneticNetwork,
    Medium,
    Metabolism,
    MolecularComponent,
    MolecularCount,
    NoGrowth,
    NotGate,
    Observation,
    OscillatorConditions,
    OscillatorParameter,
    OscillatorSample,
    ParameterValue,
    Population,
    PortRef,
    PortSpec,
    SignalLoss,
    SignalSynthesis,
    SignalTransport,
    Simulation,
    Strain,
    commit_design,
    commit_experiment,
)
from fenix.bioir import Quantity

FIXTURES = Path(__file__).resolve().parents[3] / "spec/oscillators/examples"


def address(row):
    return PortRef(row["owner"], row["species"], row["port"])


def experiment_for(template):
    fixture = FIXTURES / template
    design = oscillators.Design.from_json((fixture / "design.json").read_bytes())
    return oscillators.Experiment.from_json(
        (fixture / "experiment.json").read_bytes(), design=design
    )


def author(experiment):
    design = experiment.design.to_dict()["content"]
    scenario = experiment.to_dict()["content"]
    strains = []
    medium = None
    for owner in design["owners"]:
        components = [
            MolecularComponent(
                row["id"],
                compartment=owner["id"],
                role=row["role"],
                ports=[PortSpec(**port) for port in row["ports"]],
            )
            for row in owner["species"]
        ]
        volume = Quantity(**owner["volume"])
        if owner["role"] == "medium":
            medium = Medium(owner["id"], volume=volume, pools=components)
        else:
            strains.append(
                Strain(
                    owner["id"],
                    role=owner["role"],
                    chassis=Chassis(
                        name=owner["id"],
                        cell_volume=volume,
                        metabolism=Metabolism(growth_law=NoGrowth()),
                    ),
                    genetic_network=GeneticNetwork("network", components=components),
                )
            )
    sample = OscillatorSample(
        id=scenario["id"],
        profile=design["template"],
        design_id=design["id"],
        design_revision=design["revision"],
        strains=strains,
        medium=medium,
        parameters=[OscillatorParameter(**row) for row in design["parameters"]],
        gates=[
            NotGate(
                row["id"],
                role=row["role"],
                transcript=address(row["transcript"]),
                protein=address(row["protein"]),
                sensor=address(row["sensor"]),
                parameters=GateParameters(**row["parameters"]),
            )
            for row in design["gates"]
        ],
        synthesis=[
            SignalSynthesis(
                row["id"],
                catalyst=address(row["catalyst"]),
                target=address(row["target"]),
                rate=row["rate"],
            )
            for row in design["signal_synthesis"]
        ],
        losses=[
            SignalLoss(row["id"], target=address(row["target"]), rate=row["rate"])
            for row in design["signal_losses"]
        ],
        transport=[
            SignalTransport(
                row["id"],
                source=address(row["source"]),
                target=address(row["target"]),
                rate=row["rate"],
            )
            for row in design["transport"]
        ],
        conditions=OscillatorConditions(
            initial_counts=[
                MolecularCount(
                    address(row["target"]),
                    quantity=Quantity(value=row["value"], unit=row["unit"]),
                )
                for row in scenario["initial_counts"]
            ],
            parameters=[ParameterValue(**row) for row in scenario["parameters"]],
            populations=[
                Population(row["owner"], count=row["value"])
                for row in scenario["populations"]
            ],
        ),
    )
    return sample, [
        Observation(row["id"], target=address(row["target"]))
        for row in scenario["observables"]
    ]


class TestP10Authoring(unittest.TestCase):
    def test_component_initial_count_preserves_source(self):
        source = experiment_for("single-cell")
        sample, observations = author(source)
        strain = sample.strains[0]
        network = strain.genetic_network
        *remaining, last = network.components
        *counts, last_count = sample.conditions.initial_counts
        components = [*remaining, replace(last, initial_count=last_count.quantity)]
        modified = replace(
            sample,
            strains=[
                replace(strain, genetic_network=replace(network, components=components))
            ],
            conditions=replace(sample.conditions, initial_counts=counts),
        )
        experiment = commit_experiment(
            modified, design=source.design, observations=observations
        )
        self.assertEqual(
            experiment.canonical_content_bytes(), source.canonical_content_bytes()
        )

    def test_sources_fir_results_and_scopes(self):
        for template in ("single-cell", "three-strain"):
            source = experiment_for(template)
            sample, observations = author(source)
            design = commit_design(sample)
            experiment = commit_experiment(
                sample, design=design, observations=observations
            )
            self.assertEqual(
                design.canonical_content_bytes(),
                source.design.canonical_content_bytes(),
            )
            self.assertEqual(
                experiment.canonical_content_bytes(), source.canonical_content_bytes()
            )
            witness = oscillators.FIR.from_json(
                (FIXTURES / template / "fir.json").read_bytes()
            )
            for method in ("DOP853", "Radau"):
                with self.subTest(template=template, method=method):
                    spec = oscillators.ODEExecutionSpec(
                        time_grid=(0.0, 5.0, 10.0),
                        method=method,
                        rtol=1e-8,
                        atol=1e-9,
                        max_step=5.0,
                        max_nfev=10_000,
                    )
                    native = oscillators.run_experiment(source, spec)
                    assay = Assay(
                        template,
                        samples=[sample],
                        observations=observations,
                        simulation=Simulation(
                            times=spec.time_grid,
                            backend="scipy",
                            method=spec.method,
                            rtol=spec.rtol,
                            atol=spec.atol,
                            max_step=spec.max_step,
                            max_nfev=spec.max_nfev,
                        ),
                    )
                    rows = assay.run()
                    run = assay.last_run
                    self.assertEqual(
                        run.firs[sample.id].model_bytes(), witness.model_bytes()
                    )
                    self.assertEqual(
                        run.firs[sample.id].identity_bytes(), witness.identity_bytes()
                    )
                    captured = run.records[sample.id]
                    restored = oscillators.RunRecord.from_json(
                        captured.result_bytes,
                        captured.manifest_bytes,
                        experiment=experiment,
                    )
                    self.assertEqual(restored.result_bytes, native.result_bytes)
                    self.assertEqual(restored.manifest_bytes, captured.manifest_bytes)
                    output = native.result.to_dict()
                    self.assertEqual(len(rows), 3 * len(observations))
                    for index, row in enumerate(rows):
                        time, observation = divmod(index, len(observations))
                        self.assertEqual(
                            row.observable_id, observations[observation].id
                        )
                        column = output["observable_ids"].index(row.observable_id)
                        self.assertEqual(
                            row.value, output["observable_values"][time][column]
                        )
                        self.assertEqual(
                            row.count_basis, output["observable_scopes"][column]
                        )

    def test_rejections_do_not_execute(self):
        source = experiment_for("three-strain")
        sample, observations = author(source)
        simulation = Simulation(
            times=[0.0],
            backend="scipy",
            method="DOP853",
            rtol=1e-8,
            atol=1e-9,
            max_step=5.0,
            max_nfev=100,
        )
        gate = sample.gates[0]
        initial = sample.conditions.initial_counts
        parameters = sample.conditions.parameters
        cases = (
            ("design", replace(sample, transport=sample.transport[1:]), observations),
            (
                "design",
                replace(
                    sample,
                    gates=[
                        replace(gate, sensor=PortRef("strainB", "signal3", "density")),
                        *sample.gates[1:],
                    ],
                ),
                observations,
            ),
            (
                "experiment",
                replace(
                    sample,
                    conditions=replace(
                        sample.conditions, initial_counts=[*initial, initial[0]]
                    ),
                ),
                observations,
            ),
            (
                "experiment",
                replace(
                    sample,
                    conditions=replace(
                        sample.conditions,
                        parameters=[
                            replace(parameters[0], unit="1/s"),
                            *parameters[1:],
                        ],
                    ),
                ),
                observations,
            ),
            ("experiment", sample, [Observation("wrong_kind", target=gate.sensor)]),
        )
        with patch("fenix.oscillators.run_experiment") as execute:
            for stage, candidate, observed in cases:
                with self.subTest(stage=stage):
                    assay = Assay(
                        "invalid",
                        samples=[candidate],
                        observations=observed,
                        simulation=simulation,
                    )
                    with self.assertRaises(AssayRunError) as error:
                        assay.run()
                    self.assertEqual(error.exception.stage, stage)
                    self.assertIsNone(assay.last_run)
            execute.assert_not_called()

        with self.assertRaisesRegex(
            oscillators.OscillatorValidationError, "DESIGN_REFERENCE"
        ):
            commit_experiment(replace(sample, design_revision=2), design=source.design)
