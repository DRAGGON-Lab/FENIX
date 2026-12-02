"""Genomic navigation and independently enumerated SBOL topology."""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

from fenix.authoring import (
    Chassis,
    GateParameters,
    GeneticNetwork,
    GenomicNetwork,
    Medium,
    Metabolism,
    MolecularComponent,
    Molecule,
    MoleculeType,
    NoGrowth,
    NotGate,
    OscillatorConditions,
    OscillatorSample,
    PortSpec,
    SignalLoss,
    SignalSynthesis,
    SignalTransport,
    Strain,
)
from fenix.bioir import Quantity
from test_diagram import expression_ring

NAMESPACE = "https://example.org/fenix"
SBO = "https://identifiers.org/SBO:"
SBOL = "http://sbols.org/v3#"


def community():
    amount = PortSpec("amount", kind="molecular_count")
    density = PortSpec("density", kind="density_out")
    inward = PortSpec("in", kind="transport_in")
    outward = PortSpec("out", kind="transport_out")
    chassis = Chassis(
        name="fixed",
        cell_volume=Quantity(value=1e-15, unit="L"),
        metabolism=Metabolism(growth_law=NoGrowth()),
    )
    strains = [
        Strain(
            owner,
            chassis=chassis,
            genetic_network=GeneticNetwork(
                "same_name",
                components=[
                    MolecularComponent(
                        f"{owner}_rna", compartment=owner, ports=(amount,)
                    ),
                    MolecularComponent("protein", compartment=owner, ports=(amount,)),
                    MolecularComponent(
                        "signal",
                        compartment=owner,
                        ports=(amount, density, inward, outward),
                    ),
                ],
            ),
        )
        for owner in ("alpha", "beta", "gamma")
    ]
    medium = Medium(
        "bath",
        volume=Quantity(value=1e-12, unit="L"),
        pools=[
            MolecularComponent(
                "signal", compartment="bath", ports=(amount, inward, outward)
            )
        ],
    )
    rates = GateParameters(
        basal="b",
        induced="h",
        mrna_decay="gm",
        translation="beta",
        protein_decay="gp",
        threshold="K",
        hill_n="n",
    )
    return OscillatorSample(
        id="experiment",
        design_id="culture",
        design_revision=1,
        profile="repressilator.three_strain.v1",
        strains=strains,
        medium=medium,
        conditions=OscillatorConditions(parameters=(), initial_counts=()),
        parameters=(),
        gates=[
            NotGate(
                f"gate_{strain.id}",
                role=strain.id,
                transcript=strain.port(f"{strain.id}_rna"),
                protein=strain.port("protein"),
                sensor=strain.port("signal", "density"),
                parameters=rates,
            )
            for strain in strains
        ],
        synthesis=[
            SignalSynthesis(
                f"synthesis_{strain.id}",
                catalyst=strain.port("protein"),
                target=strain.port("signal"),
                rate="sigma",
            )
            for strain in strains
        ],
        losses=[
            *(
                SignalLoss(f"loss_{strain.id}", target=strain.port("signal"), rate="a")
                for strain in strains
            ),
            SignalLoss("loss_bath", target=medium.port("signal"), rate="e"),
        ],
        transport=[
            transport
            for strain in strains
            for transport in (
                SignalTransport(
                    f"out_{strain.id}",
                    source=strain.port("signal", "out"),
                    target=medium.port("signal", "in"),
                    rate="out",
                ),
                SignalTransport(
                    f"in_{strain.id}",
                    source=medium.port("signal", "out"),
                    target=strain.port("signal", "in"),
                    rate="in",
                ),
            )
        ],
    )


class Panels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = {}
        self.sections = {}
        self.section = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("type") == "radio":
            self.inputs[values["id"]] = values
        if tag == "section":
            self.section = values["aria-label"]
            self.sections[self.section] = {"id": values["id"], "data": [], "labels": []}
        if tag == "label" and self.section is not None:
            self.sections[self.section]["labels"].append(values["for"])

    def handle_endtag(self, tag):
        if tag == "section":
            self.section = None

    def handle_data(self, data):
        if self.section is not None:
            self.sections[self.section]["data"].append(data)


class TestGenomicDiagram(unittest.TestCase):
    @unittest.skipUnless(shutil.which("dot"), "Graphviz dot is unavailable")
    def test_strain_drill_down_from_both_overviews(self):
        network = GenomicNetwork.from_sample(community())
        for expanded in (False, True):
            with (
                self.subTest(expanded=expanded),
                tempfile.TemporaryDirectory() as directory,
            ):
                path = Path(directory) / "overview.html"
                diagram = network.draw(show_internal=expanded, path=path)
                self.assertEqual(
                    diagram._repr_html_(), path.read_text(encoding="utf-8")
                )
                panels = Panels()
                panels.feed(diagram.html)
                overview = panels.sections["Strain overview"]
                for strain, label in zip(
                    ("alpha", "beta", "gamma"), overview["labels"], strict=True
                ):
                    self.assertEqual(panels.inputs[label]["aria-label"], strain)
                    detail = panels.sections[strain]
                    self.assertIn(
                        f"#{label}:checked ~ .genomic-panels > #{detail['id']}",
                        diagram.html,
                    )
                    self.assertIn(f"{strain}_rna", detail["data"])
                    self.assertIn("synthesis", detail["data"])
                    self.assertNotIn("transport", detail["data"])
                    self.assertEqual(
                        set(detail["data"]) & {"alpha_rna", "beta_rna", "gamma_rna"},
                        {f"{strain}_rna"},
                    )
                    (back,) = detail["labels"]
                    self.assertIn("checked", panels.inputs[back])
                self.assertEqual("transport" in overview["data"], expanded)

    def test_layout_is_explicit_and_dna_only(self):
        sample = single_cell()
        with self.assertRaisesRegex(ValueError, "unknown strain"):
            GenomicNetwork.from_sample(sample, layouts={"other": ("gene0",)})
        with self.assertRaisesRegex(ValueError, "unknown DNA"):
            GenomicNetwork.from_sample(sample, layouts={"strain": ("rna0",)})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            GenomicNetwork.from_sample(sample, layouts={"strain": ("gene0", "gene0")})
        with self.assertRaisesRegex(TypeError, "sequence of DNA IDs"):
            GenomicNetwork.from_sample(sample, layouts={"strain": {"gene0", "gene1"}})
        order = ["gene2", "gene0"]
        genomic = GenomicNetwork.from_sample(sample, layouts={"strain": order})
        order.reverse()
        self.assertEqual(genomic.layouts["strain"], ("gene2", "gene0"))
        if shutil.which("dot"):
            expanded = genomic.draw(show_internal=True).html
            self.assertIn("<ol><li>gene2</li><li>gene0</li></ol>", expanded)
            self.assertNotIn("<ol>", genomic.draw().html)


def single_cell():
    strain = Strain(
        "strain",
        genetic_network=expression_ring(3),
        chassis=Chassis(
            name="fixed",
            cell_volume=Quantity(value=1e-15, unit="L"),
            metabolism=Metabolism(growth_law=NoGrowth()),
        ),
    )
    return OscillatorSample.from_strain(
        "experiment",
        strain,
        initial_counts=(),
        design_id="single",
        design_revision=1,
    )


@unittest.skipUnless(
    importlib.util.find_spec("sbol3"), "install the optional SBOL3 extra"
)
class TestSBOLExport(unittest.TestCase):
    def readback(self, network):
        import sbol3

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "network.xml"
            result = network.to_sbol(namespace=NAMESPACE, path=path)
            self.assertFalse(result.validate())
            document = sbol3.Document()
            document.read(str(path), sbol3.RDF_XML)
            self.assertFalse(document.validate())
        return document

    def test_single_cell_components_interactions_roles_and_authored_order(self):
        sample = single_cell()
        standalone = self.readback(sample.strains[0].genetic_network)
        standalone_parent = next(
            row for row in standalone.objects if row.name == "ring"
        )
        self.assertEqual(len(standalone_parent.features), 9)
        self.assertFalse(standalone_parent.constraints)
        genomic = GenomicNetwork.from_sample(
            sample,
            layouts={"strain": ("gene2", "gene0")},
        )
        document = self.readback(genomic)
        components = {row.name: row for row in document.objects}
        self.assertEqual(
            set(components),
            {
                "single",
                "strain",
                "gene0",
                "gene1",
                "gene2",
                "rna0",
                "rna1",
                "rna2",
                "protein0",
                "protein1",
                "protein2",
            },
        )
        self.assertEqual(list(components["gene0"].types), [SBO + "0000251"])
        self.assertEqual(list(components["rna0"].types), [SBO + "0000250"])
        self.assertEqual(list(components["protein0"].types), [SBO + "0000252"])
        strain = components["strain"]
        features = {row.identity: row.name for row in strain.features}
        (constraint,) = strain.constraints
        self.assertEqual(constraint.restriction, SBOL + "precedes")
        self.assertEqual(
            (features[str(constraint.subject)], features[str(constraint.object)]),
            ("gene2", "gene0"),
        )
        observed = set()
        for interaction in strain.interactions:
            (kind,) = interaction.types
            observed.add(
                (
                    kind.removeprefix(SBO),
                    frozenset(
                        (
                            part.roles[0].removeprefix(SBO),
                            features[str(part.participant)],
                        )
                        for part in interaction.participations
                    ),
                )
            )
        expected = set()
        for i in range(3):
            j = (i - 1) % 3
            expected.update(
                {
                    (
                        "0000169",
                        frozenset(
                            {("0000020", f"protein{j}"), ("0000642", f"gene{i}")}
                        ),
                    ),
                    (
                        "0000589",
                        frozenset({("0000645", f"gene{i}"), ("0000011", f"rna{i}")}),
                    ),
                    (
                        "0000589",
                        frozenset({("0000645", f"rna{i}"), ("0000011", f"protein{i}")}),
                    ),
                    ("0000179", frozenset({("0000010", f"rna{i}")})),
                    ("0000179", frozenset({("0000010", f"protein{i}")})),
                }
            )
        self.assertEqual(observed, expected)
        self.assertEqual(len(strain.interactions), len(expected))

    def test_community_full_uris_scope_repeated_species_and_cross_owner_transport(self):
        sample = community()
        document = self.readback(GenomicNetwork.from_sample(sample))
        nodes = {
            row.name: row
            for row in document.objects
            if row.name in ("alpha", "beta", "gamma", "bath", "culture")
        }
        signal_uris = {}
        for owner in ("alpha", "beta", "gamma", "bath"):
            group = nodes[owner]
            self.assertFalse(group.constraints)
            features = {row.identity: row.name for row in group.features}
            (signal,) = (row for row in group.features if row.name == "signal")
            signal_uris[owner] = (signal.identity, str(signal.instance_of))
            self.assertIsNotNone(document.find(signal.instance_of))
            observed = {
                (
                    row.types[0].removeprefix(SBO),
                    frozenset(
                        (
                            part.roles[0].removeprefix(SBO),
                            features[str(part.participant)],
                        )
                        for part in row.participations
                    ),
                )
                for row in group.interactions
            }
            expected = {("0000179", frozenset({("0000010", "signal")}))}
            if owner != "bath":
                rna = f"{owner}_rna"
                expected.update(
                    {
                        (
                            "0000169",
                            frozenset({("0000020", "signal"), ("0000642", rna)}),
                        ),
                        ("0000589", frozenset({("0000011", rna)})),
                        (
                            "0000589",
                            frozenset({("0000645", rna), ("0000011", "protein")}),
                        ),
                        ("0000179", frozenset({("0000010", rna)})),
                        ("0000179", frozenset({("0000010", "protein")})),
                        (
                            "0000176",
                            frozenset({("0000013", "protein"), ("0000011", "signal")}),
                        ),
                    }
                )
            self.assertEqual(observed, expected)
            self.assertEqual(len(group.interactions), len(expected))
        self.assertEqual(len({feature for feature, _ in signal_uris.values()}), 4)
        self.assertEqual(len({component for _, component in signal_uris.values()}), 4)

        root = nodes["culture"]
        placements = {
            row.identity: str(row.instance_of)
            for row in root.features
            if hasattr(row, "instance_of")
        }
        references = {}
        owners = {nodes[owner].identity: owner for owner in signal_uris}
        for feature in root.features:
            if hasattr(feature, "refers_to"):
                owner = owners[placements[str(feature.in_child_of)]]
                self.assertEqual(feature.refers_to, signal_uris[owner][0])
                references[feature.identity] = owner
        links = set()
        for row in root.interactions:
            self.assertEqual(list(row.types), [SBO + "0000185"])
            roles = {
                part.roles[0]: references[str(part.participant)]
                for part in row.participations
            }
            links.add((roles[SBO + "0000010"], roles[SBO + "0000011"]))
        self.assertEqual(
            links,
            {
                link
                for owner in ("alpha", "beta", "gamma")
                for link in ((owner, "bath"), ("bath", owner))
            },
        )
        self.assertEqual(len(root.interactions), len(links))

        reordered = replace(sample, strains=tuple(reversed(sample.strains)))
        again = GenomicNetwork.from_sample(reordered).to_sbol(namespace=NAMESPACE)
        import sbol3

        self.assertEqual(
            document.write_string(sbol3.SORTED_NTRIPLES),
            again.write_string(sbol3.SORTED_NTRIPLES),
        )

    def test_external_reference_is_retained_and_errors_write_no_file(self):
        external = "https://example.invalid/registered/gene"
        molecule = Molecule("gene", type=MoleculeType.DNA, sbol_uri=external)
        network = GeneticNetwork("references", molecules=[molecule])
        document = self.readback(network)
        (parent,) = document.objects
        self.assertEqual(parent.features[0].instance_of, external)
        self.assertIsNone(document.find(external))

        sample = community()
        transport = sample.transport[0]
        broken = replace(
            sample,
            transport=(
                replace(
                    transport,
                    target=replace(transport.target, component_id="missing"),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.xml"
            for invalid, pattern in (
                (GenomicNetwork.from_sample(broken), "unresolved port"),
                (
                    GenomicNetwork.from_sample(
                        replace(
                            sample,
                            transport=(
                                replace(
                                    transport,
                                    target=sample.strains[1].port("signal", "in"),
                                ),
                            ),
                        )
                    ),
                    "requires a strain and the medium",
                ),
                (
                    GeneticNetwork(
                        "missing",
                        molecules=[
                            replace(
                                molecule,
                                sbol_uri=NAMESPACE + "/missing",
                            )
                        ],
                    ),
                    "unresolved local SBOL component reference",
                ),
                (
                    GeneticNetwork(
                        "unsupported",
                        molecules=[
                            MolecularComponent(
                                "unknown",
                                compartment=None,
                                ports=(),
                            )
                        ],
                    ),
                    "no SBOL molecule type",
                ),
            ):
                with (
                    self.subTest(pattern=pattern),
                    self.assertRaisesRegex(ValueError, pattern),
                ):
                    invalid.to_sbol(namespace=NAMESPACE, path=path)
                self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
