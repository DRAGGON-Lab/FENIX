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
    ConstitutiveProduction,
    Decay,
    Function,
    GateParameters,
    GeneticNetwork,
    GeneticNetworkBuilder,
    HillRepressed,
    HillTranscription,
    LinearWithDecay,
    Medium,
    Metabolism,
    MolecularComponent,
    MolecularCount,
    Molecule,
    MoleculeType,
    NoGrowth,
    NotGate,
    Observation,
    OscillatorConditions,
    OscillatorParameter,
    OscillatorSample,
    ParameterValue,
    Params,
    Population,
    PortRef,
    PortSpec,
    Protein,
    SignalLoss,
    SignalSynthesis,
    SignalTransport,
    Simulation,
    Strain,
    Symbol,
    Transcript,
    Translation,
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


def author_component_functions(source, *, inline, typed=False):
    legacy, observations = author(source)
    (strain,) = legacy.strains
    network = strain.genetic_network
    values = {
        row.parameter: (row.value, row.unit) for row in legacy.conditions.parameters
    }
    input_, output, decay = (Symbol(name) for name in ("input", "output", "decay"))
    hill = (
        Symbol("basal")
        + Symbol("induced") / (1 + (input_ / Symbol("threshold")) ** Symbol("hill_n"))
        - decay * output
    )
    linear = Symbol("rate") * input_ - decay * output
    functions = {}
    for gate in legacy.gates:
        p = gate.parameters
        functions[gate.transcript.component_id] = Function(
            gate.id,
            equation=hill if inline else HillRepressed(),
            params=Params(
                input=gate.sensor,
                output=gate.transcript,
                basal=values[p.basal],
                induced=values[p.induced],
                decay=values[p.mrna_decay],
                threshold=values[p.threshold],
                hill_n=values[p.hill_n],
            ),
        )
        functions[gate.protein.component_id] = Function(
            f"translate_{gate.role}",
            equation=linear if inline else LinearWithDecay(),
            params=Params(
                input=gate.transcript,
                output=gate.protein,
                rate=values[p.translation],
                decay=values[p.protein_decay],
            ),
        )
    counts = legacy.conditions.initial_counts
    if typed:
        builder = GeneticNetworkBuilder(network.id)
        for component in network.components:
            cls = Transcript if component.role.startswith("m") else Protein
            registered = builder.add(cls(component.id))
            function = functions[component.id]
            bindings = dict(function.params.bindings)
            bindings.pop("output")
            bindings["input"] = replace(bindings["input"], owner_id=None)
            builder.add_function(
                registered, replace(function, params=Params(**bindings))
            )
        strain = replace(strain, role=None, genetic_network=builder.build())
        counts = [
            replace(count, target=replace(count.target, owner_id=None))
            for count in counts
        ]
        observations = [
            replace(row, target=replace(row.target, owner_id=None))
            for row in observations
        ]
    else:
        components = [
            replace(component, functions=[functions[component.id]])
            for component in network.components
        ]
        strain = replace(
            strain, genetic_network=replace(network, components=components)
        )
    return OscillatorSample.from_strain(
        legacy.id,
        strain,
        initial_counts=counts,
        design_id=legacy.design_id,
        design_revision=legacy.design_revision,
    ), observations


class TestP10Authoring(unittest.TestCase):
    def test_molecule_network_preserves_p10_identity(self):
        source = experiment_for("single-cell")
        sample, observations = author_component_functions(
            source, inline=False, typed=True
        )
        (strain,) = sample.strains
        dna = Molecule(
            "gene", type=MoleculeType.DNA, sbol_uri="https://example.org/gene"
        )
        molecules = [
            dna,
            *(
                Molecule(
                    component.id,
                    type=MoleculeType.RNA
                    if isinstance(component, Transcript)
                    else MoleculeType.PROTEIN,
                    functions=component.functions,
                )
                for component in strain.genetic_network.components
            ),
        ]
        network = GeneticNetwork("network", molecules=molecules)
        molecules.clear()
        self.assertEqual(len(network.molecules), 7)
        self.assertIs(network.molecules[0], dna)
        self.assertEqual(network.molecules[0].sbol_uri, "https://example.org/gene")
        with self.assertRaisesRegex(TypeError, "either molecules or components"):
            GeneticNetwork("network", molecules=[], components=[])

        def candidate(network):
            return replace(sample, strains=[replace(strain, genetic_network=network)])

        authored = candidate(network)
        design = commit_design(authored)
        experiment = commit_experiment(
            authored, design=design, observations=observations
        )
        fir = oscillators.compile_experiment(experiment)
        self.assertEqual(
            design.canonical_content_bytes(), source.design.canonical_content_bytes()
        )
        self.assertEqual(
            experiment.canonical_content_bytes(), source.canonical_content_bytes()
        )
        witness = oscillators.FIR.from_json(
            (FIXTURES / "single-cell" / "fir.json").read_bytes(), experiment=source
        )
        self.assertEqual(fir.identity_bytes(), witness.identity_bytes())

        for extra, message in (
            (Molecule("mrna1", type=MoleculeType.DNA), "duplicate molecule ID"),
            (
                Molecule("ligand", type=MoleculeType.CHEMICAL),
                "does not support chemical",
            ),
            (Molecule("dimer", type=MoleculeType.COMPLEX), "does not support complex"),
            (
                replace(dna, id="active", functions=network.molecules[1].functions),
                "HillRepressed is not supported on DNA",
            ),
            (
                replace(
                    dna, id="active", initial_count=Quantity(value=1, unit="molecule")
                ),
                "cannot have an initial count",
            ),
        ):
            invalid = GeneticNetwork("network", molecules=[extra, *network.molecules])
            with (
                self.subTest(extra=extra.id),
                self.assertRaisesRegex(ValueError, message),
            ):
                commit_design(candidate(invalid))
        with self.assertRaisesRegex(ValueError, "observables"):
            commit_experiment(
                authored,
                design=design,
                observations=[
                    Observation("dna", target=PortRef(None, dna.id, "amount"))
                ],
            )

    def test_dna_transcription_and_rna_translation_project_to_the_same_p10_gates(self):
        source = experiment_for("single-cell")
        sample, observed = author_component_functions(source, inline=False, typed=True)
        (strain,) = sample.strains
        molecules = []
        translations = {}
        for component in strain.genetic_network.components:
            if isinstance(component, Protein):
                (function,) = component.functions
                bindings = dict(function.params.bindings)
                loss = bindings.pop("decay")
                input_ = bindings["input"]
                translations[input_.component_id] = replace(
                    function,
                    equation=Translation(),
                    params=Params(**bindings, output=component.amount),
                )
                molecules.append(
                    Molecule(
                        component.id,
                        type=MoleculeType.PROTEIN,
                        functions=[
                            Function(
                                f"decay_{component.id}",
                                equation=Decay(),
                                params=Params(decay=loss),
                            )
                        ],
                    )
                )

        for component in strain.genetic_network.components:
            if isinstance(component, Transcript):
                (function,) = component.functions
                bindings = dict(function.params.bindings)
                loss = bindings.pop("decay")
                molecules.extend(
                    (
                        Molecule(
                            f"gene_{component.id}",
                            type=MoleculeType.DNA,
                            functions=[
                                replace(
                                    function,
                                    equation=HillTranscription(),
                                    params=Params(**bindings, output=component.amount),
                                )
                            ],
                        ),
                        Molecule(
                            component.id,
                            type=MoleculeType.RNA,
                            functions=[
                                translations[component.id],
                                Function(
                                    f"decay_{component.id}",
                                    equation=Decay(),
                                    params=Params(decay=loss),
                                ),
                            ],
                        ),
                    )
                )
        order = {
            row.id: index for index, row in enumerate(strain.genetic_network.components)
        }
        molecules.sort(key=lambda molecule: order.get(molecule.id, -1))

        def candidate(molecules):
            network = GeneticNetwork("network", molecules=molecules)
            return replace(sample, strains=[replace(strain, genetic_network=network)])

        authored = candidate(molecules)
        design = commit_design(authored)
        experiment = commit_experiment(authored, design=design, observations=observed)
        self.assertEqual(design.reference, source.design.reference)
        self.assertEqual(experiment.reference, source.reference)
        self.assertEqual(
            oscillators.compile_experiment(experiment).identity_bytes(),
            oscillators.compile_experiment(source).identity_bytes(),
        )

        gene, *remainder = molecules
        (function,) = gene.functions
        bindings = dict(function.params.bindings)
        for target, message in (
            (PortRef(None, "protein1", "amount"), "transcription output must be RNA"),
            (PortRef(None, "missing", "amount"), "unresolved.*output"),
            (PortRef("other", "mrna1", "amount"), "owner.*conflicts"),
        ):
            wrong = replace(function, params=Params(**{**bindings, "output": target}))
            with (
                self.subTest(target=target),
                self.assertRaisesRegex(ValueError, message),
            ):
                commit_design(candidate([replace(gene, functions=[wrong]), *remainder]))

    def test_builder_extra_graphs_are_inspectable_and_outside_p10(self):
        toggle = GeneticNetworkBuilder("mutual_repression")
        left = toggle.add(Transcript("left"))
        right = toggle.add(Transcript("right"))
        left_protein = toggle.add(Protein("left_protein"))
        right_protein = toggle.add(Protein("right_protein"))
        for transcript, repressor in ((left, right_protein), (right, left_protein)):
            toggle.add_function(
                transcript,
                Function(
                    f"regulate_{transcript.id}",
                    equation=HillRepressed(),
                    params=Params(
                        input=repressor.density,
                        basal=(0.01, "molecule/s"),
                        induced=(1, "molecule/s"),
                        threshold=(1e17, "molecule/L"),
                        hill_n=(2, "1"),
                        decay=(0.1, "1/s"),
                    ),
                ),
            )
        for protein, transcript in ((left_protein, left), (right_protein, right)):
            toggle.add_function(
                protein,
                Function(
                    f"translate_{protein.id}",
                    equation=LinearWithDecay(),
                    params=Params(
                        input=transcript.amount, rate=(1, "1/s"), decay=(0.1, "1/s")
                    ),
                ),
            )

        fanout = GeneticNetworkBuilder("fanout")
        signal = fanout.add(Transcript("source"))
        x = fanout.add(Protein("x"))
        y = fanout.add(Protein("y"))
        fanout.add_function(
            signal,
            Function("source", model=ConstitutiveProduction(parameter_id="alpha")),
        )
        for target in (x, y):
            fanout.add_function(
                target,
                Function(
                    f"express_{target.id}",
                    equation=LinearWithDecay(),
                    params=Params(
                        input=signal.amount, rate=(1, "1/s"), decay=(0.1, "1/s")
                    ),
                ),
            )

        for builder, expected in [
            (
                toggle,
                {
                    left.id: right_protein.density,
                    right.id: left_protein.density,
                    left_protein.id: left.amount,
                    right_protein.id: right.amount,
                },
            ),
            (fanout, {x.id: signal.amount, y.id: signal.amount}),
        ]:
            with self.subTest(graph=builder.id):
                network = builder.build()
                self.assertEqual(
                    {
                        component.id: function.params.bindings["input"]
                        for component in network.components
                        for function in component.functions
                        if function.params is not None
                    },
                    expected,
                )
                sample = OscillatorSample.from_strain(
                    builder.id,
                    Strain(
                        "cell",
                        genetic_network=network,
                        chassis=Chassis(
                            name="cell",
                            cell_volume=Quantity(value=1e-15, unit="L"),
                            metabolism=Metabolism(growth_law=NoGrowth()),
                        ),
                    ),
                    initial_counts=[],
                    design_id=builder.id,
                    design_revision=1,
                )
                with self.assertRaisesRegex(
                    ValueError, "P10 single-cell.*three transcripts and three proteins"
                ):
                    commit_design(sample)

    def test_component_owned_equations_preserve_native_bytes(self):
        source = experiment_for("single-cell")
        witness = oscillators.FIR.from_json(
            (FIXTURES / "single-cell" / "fir.json").read_bytes(),
            experiment=source,
        )
        authored_bytes = {}
        for typed, inline in (
            (False, False),
            (False, True),
            (True, False),
            (True, True),
        ):
            sample, observations = author_component_functions(
                source, inline=inline, typed=typed
            )
            for method in ("DOP853", "Radau"):
                with self.subTest(typed=typed, inline=inline, method=method):
                    simulation = Simulation(
                        times=(0.0, 5.0, 10.0),
                        backend="scipy",
                        method=method,
                        rtol=1e-8,
                        atol=1e-9,
                        max_step=5.0,
                        max_nfev=10_000,
                    )
                    assay = Assay(
                        "component_owned",
                        samples=[sample],
                        observations=observations,
                        simulation=simulation,
                    )
                    self.assertEqual(len(assay.run()), 9)
                    run = assay.last_run
                    experiment = run.experiments[sample.id]
                    fir = run.firs[sample.id]
                    self.assertEqual(
                        experiment.design.canonical_content_bytes(),
                        source.design.canonical_content_bytes(),
                    )
                    self.assertEqual(
                        experiment.canonical_content_bytes(),
                        source.canonical_content_bytes(),
                    )
                    self.assertEqual(fir.model_bytes(), witness.model_bytes())
                    self.assertEqual(fir.identity_bytes(), witness.identity_bytes())
                    self.assertEqual(
                        fir.to_dict()["provenance"], witness.to_dict()["provenance"]
                    )
                    artifacts = (
                        experiment.design.to_bytes(),
                        experiment.to_bytes(),
                        fir.to_bytes(),
                    )
                    if inline or typed:
                        self.assertEqual(artifacts, authored_bytes[method])
                    else:
                        authored_bytes[method] = artifacts
                    native = oscillators.run_experiment(
                        source, simulation._execution_spec()
                    )
                    self.assertEqual(
                        run.records[sample.id].result_bytes, native.result_bytes
                    )

    def test_inferred_roles_follow_repression_and_rotate_from_requested_transcript(
        self,
    ):
        source = experiment_for("single-cell")
        sample, _ = author_component_functions(source, inline=False, typed=True)
        (strain,) = sample.strains
        original = strain.genetic_network
        renamed = {"mrna1": "a_first", "mrna2": "z_second", "mrna3": "b_third"}
        components = []
        for component in reversed(original.components):
            (function,) = component.functions
            bindings = dict(function.params.bindings)
            ref = bindings["input"]
            bindings["input"] = replace(
                ref, component_id=renamed.get(ref.component_id, ref.component_id)
            )
            components.append(
                replace(
                    component,
                    id=renamed.get(component.id, component.id),
                    functions=[replace(function, params=Params(**bindings))],
                )
            )

        def candidate(components, **kwargs):
            return OscillatorSample.from_strain(
                sample.id,
                replace(
                    strain, genetic_network=replace(original, components=components)
                ),
                initial_counts=[],
                design_id=sample.design_id,
                design_revision=sample.design_revision,
                **kwargs,
            )

        def roles(design):
            return {
                row["id"]: row["role"]
                for row in design.to_dict()["content"]["owners"][0]["species"]
            }

        design = commit_design(candidate(components))
        self.assertEqual(
            roles(design), roles(commit_design(candidate(components[::-1])))
        )
        self.assertEqual(
            roles(design),
            {
                "a_first": "m1",
                "z_second": "m2",
                "b_third": "m3",
                "protein1": "p1",
                "protein2": "p2",
                "protein3": "p3",
            },
        )
        rotated = commit_design(candidate(components, first_transcript="z_second"))
        self.assertEqual(
            roles(rotated),
            {
                "z_second": "m1",
                "b_third": "m2",
                "a_first": "m3",
                "protein2": "p1",
                "protein3": "p2",
                "protein1": "p3",
            },
        )
        with self.assertRaisesRegex(ValueError, "first_transcript.*not a transcript"):
            commit_design(candidate(components, first_transcript="protein1"))

    def test_local_reference_diagnostics_and_explicit_output(self):
        sample, observations = author_component_functions(
            experiment_for("single-cell"), inline=False, typed=True
        )
        (strain,) = sample.strains
        network = strain.genetic_network
        first, *rest = network.components
        (function,) = first.functions
        bindings = dict(function.params.bindings)

        def task(**binding):
            updated = replace(
                first,
                functions=[replace(function, params=Params(**{**bindings, **binding}))],
            )
            return replace(
                sample,
                strains=[
                    replace(
                        strain,
                        genetic_network=replace(network, components=[updated, *rest]),
                    )
                ],
            )

        design = commit_design(sample)
        for output in (first.amount, strain.port(first.id)):
            self.assertEqual(
                design.to_bytes(), commit_design(task(output=output)).to_bytes()
            )
        for binding, message in [
            ({"input": PortRef(None, "absent", "density")}, "unresolved.*input"),
            ({"input": PortRef(None, "protein3", "amount")}, "input.*density_out"),
            (
                {"input": PortRef("elsewhere", "protein3", "density")},
                "owner.*conflicts",
            ),
            ({"output": PortRef("elsewhere", first.id, "amount")}, "owner.*conflicts"),
            (
                {"output": PortRef(None, "protein3", "density")},
                "output.*molecular_count",
            ),
        ]:
            with (
                self.subTest(binding=binding),
                self.assertRaisesRegex(ValueError, message),
            ):
                commit_design(task(**binding))
        with self.assertRaisesRegex(ValueError, "partial role assignments"):
            commit_design(replace(sample, strains=[replace(strain, role="cell")]))

        counts = sample.conditions.initial_counts
        for target, message in [
            (PortRef(None, "missing", "amount"), "initial_counts"),
            (PortRef(None, "protein3", "density"), "initial_counts"),
            (PortRef("elsewhere", first.id, "amount"), "owner.*conflicts"),
        ]:
            conditions = replace(
                sample.conditions,
                initial_counts=[replace(counts[0], target=target), *counts[1:]],
            )
            with (
                self.subTest(target=target),
                self.assertRaisesRegex(ValueError, message),
            ):
                commit_experiment(
                    replace(sample, conditions=conditions),
                    design=design,
                    observations=observations,
                )
        for target, message in [
            (PortRef(None, "missing", "amount"), "observables"),
            (PortRef(None, "protein3", "density"), "observables"),
            (PortRef("elsewhere", first.id, "amount"), "owner.*conflicts"),
        ]:
            with (
                self.subTest(target=target),
                self.assertRaisesRegex(ValueError, message),
            ):
                commit_experiment(
                    sample,
                    design=design,
                    observations=[Observation("bad", target=target)],
                )

    def test_component_owned_projection_diagnostics(self):
        source = experiment_for("single-cell")
        sample, _ = author_component_functions(source, inline=False)
        (strain,) = sample.strains
        network = strain.genetic_network
        first, *rest = network.components
        (function,) = first.functions
        bindings = dict(function.params.bindings)
        with self.assertRaises(TypeError):
            function.params.bindings["decay"] = (1, "1/s")
        cases = (
            (replace(function, equation=Symbol("output")), "HillRepressed"),
            (
                replace(
                    function,
                    params=Params(**{**bindings, "threshold": (1, "molecule")}),
                ),
                "threshold.*molecule/L",
            ),
            (
                replace(
                    function,
                    params=Params(**{**bindings, "input": strain.port("missing")}),
                ),
                "unresolved.*input",
            ),
            (
                replace(
                    function,
                    params=Params(**{**bindings, "input": strain.port("protein3")}),
                ),
                "input.*density_out",
            ),
            (
                replace(
                    function,
                    params=Params(
                        **{**bindings, "input": strain.port("protein2", "density")}
                    ),
                ),
                "input.*p3",
            ),
            (
                replace(
                    function,
                    params=Params(**{**bindings, "output": strain.port("mrna2")}),
                ),
                "output.*m1",
            ),
        )
        for changed, message in cases:
            with self.subTest(message=message):
                components = [replace(first, functions=[changed]), *rest]
                candidate = replace(
                    sample,
                    strains=[
                        replace(
                            strain,
                            genetic_network=replace(network, components=components),
                        )
                    ],
                )
                with self.assertRaisesRegex(ValueError, f"mrna1.*not1.*{message}"):
                    commit_design(candidate)

    def test_component_owned_rejects_duplicate_experiment_assignments(self):
        source = experiment_for("single-cell")
        sample, observations = author_component_functions(source, inline=False)
        design = commit_design(sample)
        assignment = ParameterValue("par_b1", value=0.01, unit="molecule/s")
        conditions = sample.conditions
        for duplicate, diagnostic in (
            (replace(conditions, parameters=[assignment]), "/content/parameters"),
            (
                replace(
                    conditions,
                    initial_counts=[
                        *conditions.initial_counts[:-1],
                        conditions.initial_counts[0],
                    ],
                ),
                "DUPLICATE_ID at /content/initial_counts",
            ),
        ):
            with self.assertRaisesRegex(
                oscillators.OscillatorValidationError, diagnostic
            ):
                commit_experiment(
                    replace(sample, conditions=duplicate),
                    design=design,
                    observations=observations,
                )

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
