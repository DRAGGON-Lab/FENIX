"""Graph extraction and optional Graphviz SVG rendering."""

import re
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from fenix.authoring import (
    ConstitutiveProduction,
    Decay,
    FirstOrderDecay,
    Function,
    GeneticNetwork,
    HillRepressed,
    HillTranscription,
    LinearWithDecay,
    MolecularComponent,
    Molecule,
    MoleculeType,
    Params,
    PortRef,
    PortSpec,
    Protein,
    Symbol,
    Transcript,
    Translation,
)


def expression_ring(size, *, inline=False):
    proteins = [
        Molecule(
            f"protein{i}",
            type=MoleculeType.PROTEIN,
            functions=[
                Function("decay", equation=Decay(), params=Params(decay=(1, "1/s")))
            ],
        )
        for i in range(size)
    ]
    genes = []
    transcripts = []
    for i, protein in enumerate(proteins):
        rna = PortRef(None, f"rna{i}", "amount")
        genes.append(
            Molecule(
                f"gene{i}",
                type=MoleculeType.DNA,
                functions=[
                    Function(
                        "transcribe",
                        equation=HillTranscription(),
                        params=Params(
                            input=proteins[i - 1].density,
                            output=rna,
                            basal=(1, "molecule/s"),
                            induced=(1, "molecule/s"),
                            threshold=(1, "molecule/L"),
                            hill_n=(2, "1"),
                        ),
                    )
                ],
            )
        )
        transcripts.append(
            Molecule(
                rna.component_id,
                type=MoleculeType.RNA,
                functions=[
                    Function(
                        "translate",
                        equation=Symbol("rate") * Symbol("input")
                        if inline
                        else Translation(),
                        params=Params(
                            input=rna, output=protein.amount, rate=(1, "1/s")
                        ),
                    ),
                    Function(
                        "decay", equation=Decay(), params=Params(decay=(1, "1/s"))
                    ),
                ],
            )
        )
    return GeneticNetwork("ring", molecules=[*genes, *transcripts, *proteins])


class TestNetworkDiagram(unittest.TestCase):
    def test_ring_to_dot_without_graphviz(self):
        with patch.dict("os.environ", {"PATH": ""}):
            network = expression_ring(3)
            dot = network.to_dot()
            self.assertEqual(dot, expression_ring(3, inline=True).to_dot())
            self.assertEqual(
                network.to_dot(show_decay=True),
                expression_ring(3, inline=True).to_dot(show_decay=True),
            )
        self.assertEqual(len(re.findall(r"^  m\d+ \[", dot, re.MULTILINE)), 9)
        self.assertIn("rankdir=LR", dot)
        self.assertEqual(dot.count('label="transcription"'), 3)
        self.assertEqual(dot.count('label="translation"'), 3)
        self.assertEqual(
            dot.count('label="repression", arrowhead=tee, constraint=false'), 3
        )
        for i in range(3):
            self.assertIn(f"m{i} -> m{i + 3}", dot)
            self.assertIn(f"m{i + 3} -> m{i + 6}", dot)
            self.assertIn(f"m{i + 6} -> m{(i + 1) % 3}", dot)
        self.assertNotIn("decay", dot)
        with_decay = network.to_dot(show_decay=True)
        self.assertEqual(with_decay.count('label="decay", constraint=false'), 6)
        self.assertEqual(with_decay.count('label="∅"'), 1)

    def test_mutual_repression_and_fan_out_with_parallel_edges(self):
        network = expression_ring(2)
        gene1, gene2, rna1, rna2, p1, p2 = network.molecules
        parallel = replace(rna1.functions[0], id="alternate")
        fan_out = replace(
            parallel,
            id="fan_out",
            params=Params(
                input=PortRef(None, rna1.id, "amount"),
                output=PortRef(None, p2.id, "amount"),
                rate=(1, "1/s"),
            ),
        )
        rna1 = replace(rna1, functions=[*rna1.functions, parallel, fan_out])
        dot = replace(network, components=[gene1, gene2, rna1, rna2, p1, p2]).to_dot()
        self.assertIn('m4 -> m1 [label="repression"', dot)
        self.assertIn('m5 -> m0 [label="repression"', dot)
        self.assertEqual(dot.count('m2 -> m4 [label="translation"'), 2)
        self.assertIn('m2 -> m5 [label="translation"', dot)

    def test_combined_named_and_inline_equations(self):
        def network(inline):
            amount = PortRef(None, "transcript", "amount")
            signal = PortRef("cell", "protein", "density")
            input_, output, decay = (
                Symbol(name) for name in ("input", "output", "decay")
            )
            hill = (
                Symbol("basal")
                + Symbol("induced")
                / (1 + (input_ / Symbol("threshold")) ** Symbol("hill_n"))
                - decay * output
            )
            return GeneticNetwork(
                "legacy",
                components=[
                    Transcript(
                        "transcript",
                        functions=[
                            Function(
                                "express",
                                equation=hill if inline else HillRepressed(),
                                params=Params(input=signal, output=amount),
                            )
                        ],
                    ),
                    Protein(
                        "protein",
                        functions=[
                            Function(
                                "translate",
                                equation=Symbol("rate") * input_ - decay * output
                                if inline
                                else LinearWithDecay(),
                                params=Params(input=amount),
                            )
                        ],
                    ),
                ],
            )

        options = {"owner_id": "cell", "show_decay": True}
        dot = network(False).to_dot(**options)
        self.assertEqual(dot, network(True).to_dot(**options))
        self.assertIn('m1 -> m0 [label="repression"', dot)
        self.assertIn('m0 -> m1 [label="translation"', dot)
        self.assertEqual(dot.count('label="decay"'), 2)
        with self.assertRaisesRegex(ValueError, "transcript.*express.*pass owner_id"):
            network(False).to_dot()
        with self.assertRaisesRegex(
            ValueError, "transcript.*express.*owner.*conflicts"
        ):
            network(False).to_dot(owner_id="wrong")

    def test_m0_bindings_and_compartment_inference(self):
        component = MolecularComponent(
            "reporter",
            compartment="cell",
            ports=[PortSpec("copies", kind="molecular_count")],
            functions=[
                Function("make", model=ConstitutiveProduction(parameter_id="rate")),
                Function(
                    "lose",
                    model=FirstOrderDecay(parameter_id="decay"),
                    inputs=[PortRef("cell", "reporter", "copies")],
                ),
            ],
        )
        network = GeneticNetwork("m0", components=[component])
        dot = network.to_dot(show_decay=True)
        self.assertEqual(dot, network.to_dot(show_decay=True, owner_id="cell"))
        self.assertIn('source -> m0 [label="production"', dot)
        self.assertIn('m0 -> sink [label="decay"', dot)
        with self.assertRaisesRegex(ValueError, "reporter.*compartment.*conflicts"):
            network.to_dot(owner_id="different")
        mixed = replace(
            network,
            components=[component, replace(component, id="other", compartment="other")],
        )
        with self.assertRaisesRegex(ValueError, "other.*compartment.*conflicts"):
            mixed.to_dot()

    def test_isolated_molecules_and_escaped_labels(self):
        label = 'a"\\N<&>\nβ'
        network = GeneticNetwork(
            "isolated",
            molecules=[
                Molecule(label if i == 0 else kind, type=kind)
                for i, kind in enumerate(MoleculeType)
            ],
        )
        dot = network.to_dot()
        self.assertNotIn(" -> ", dot)
        self.assertIn(r'label="a\"\\N<&>\nβ\nDNA"', dot)
        self.assertEqual(len(set(re.findall(r"shape=(\w+)", dot))), 5)

    def test_missing_ports_and_unsupported_functions(self):
        network = expression_ring(2)
        gene, *others = network.molecules
        function = gene.functions[0]
        for bad, message in (
            (replace(function, params=Params()), "'input' requires a PortRef"),
            (
                replace(
                    function, params=Params(input=PortRef(None, "protein1", "absent"))
                ),
                "unresolved 'input' port",
            ),
            (
                replace(
                    function, params=Params(input=PortRef(None, "absent", "density"))
                ),
                "unresolved 'input' port",
            ),
            (replace(function, equation=Symbol("custom")), "unsupported function law"),
        ):
            with self.subTest(message=message):
                invalid = replace(
                    network, components=[replace(gene, functions=[bad]), *others]
                )
                with self.assertRaisesRegex(
                    ValueError, f"gene0.*transcribe.*{message}"
                ):
                    invalid.to_dot()

    def test_missing_graphviz_error(self):
        with (
            patch.dict("os.environ", {"PATH": ""}),
            self.assertRaisesRegex(RuntimeError, r"Install Graphviz.*PATH.*to_dot"),
        ):
            expression_ring(3).draw()

    @unittest.skipUnless(shutil.which("dot"), "Graphviz dot is unavailable")
    def test_draw_writes_inline_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "network.svg"
            diagram = expression_ring(3).draw(path=path, show_decay=True)
            self.assertEqual(path.read_text(encoding="utf-8"), diagram.svg)
        self.assertEqual(diagram._repr_svg_(), diagram.svg)
        ns = {"svg": "http://www.w3.org/2000/svg"}
        svg = ElementTree.fromstring(diagram.svg)
        labels = [text.text for text in svg.findall(".//svg:text", ns)]
        self.assertEqual(labels.count("repression"), 3)
        self.assertEqual(labels.count("decay"), 6)
        self.assertIn("∅", labels)
        self.assertIn("gene0", labels)
        escaped = GeneticNetwork(
            "escaped", molecules=[Molecule('a"\\N<&>\nβ', type=MoleculeType.DNA)]
        ).draw()
        texts = ElementTree.fromstring(escaped.svg).findall(".//svg:text", ns)
        self.assertEqual([text.text for text in texts], ['a"\\N<&>', "β", "DNA"])
