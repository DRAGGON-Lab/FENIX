"""Graphviz SBOL Visual integration with local, embedded assets."""

import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree

from fenix.authoring import GeneticNetwork, GenomicNetwork, Molecule, MoleculeType
from test_genomic import single_cell

SVG = "{http://www.w3.org/2000/svg}"
HREF = "{http://www.w3.org/1999/xlink}href"


@unittest.skipUnless(shutil.which("dot"), "Graphviz dot is unavailable")
class NetworkGlyphTests(unittest.TestCase):
    def test_typed_molecular_glyphs_and_escaped_feature_names(self):
        network = GeneticNetwork(
            "glyphs",
            molecules=(
                Molecule(
                    "<&",
                    type=MoleculeType.DNA,
                    sbol_roles=("https://identifiers.org/SO:0000167",),
                ),
                Molecule("RNA", type=MoleculeType.RNA),
                Molecule("protein", type=MoleculeType.PROTEIN),
                Molecule(
                    "other DNA",
                    type=MoleculeType.DNA,
                    sbol_roles=("https://example.org/unmapped",),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "network.svg"
            rendered = network.draw(glyphs=True, path=output)
            self.assertEqual(output.read_text(), rendered.svg)
        root = ElementTree.fromstring(rendered.svg)
        images = root.findall(f".//{SVG}image")
        self.assertEqual(
            [image.get("data-sbol-glyph") for image in images],
            ["promoter", "ssNA", "protein", "dsNA"],
        )
        self.assertTrue(
            all(
                (image.get(HREF) or image.get("href", "")).startswith(
                    "data:image/svg+xml;base64,"
                )
                for image in images
            )
        )
        self.assertIn("<&", {label.text for label in root.findall(f".//{SVG}text")})
        self.assertNotIn("data-sbol-glyph", network.draw().svg)
        self.assertNotIn("<IMG", network.to_dot())

    def test_declared_dna_has_ordered_glyphs_in_expanded_html_only(self):
        sample = single_cell()
        strain = sample.strains[0]
        first, second, third, *other = strain.genetic_network.molecules
        cds = replace(second, sbol_roles=("http://purl.obolibrary.org/obo/SO_0000316",))
        strain = replace(
            strain,
            genetic_network=replace(
                strain.genetic_network, components=(first, cds, third, *other)
            ),
        )
        view = GenomicNetwork.from_sample(
            replace(sample, strains=(strain,)),
            layouts={strain.id: (third.id, cds.id)},
        )
        expanded = view.draw(show_internal=True, glyphs=True).html
        ordered = expanded.split('<ol class="genomic-layout">', 1)[1].split("</ol>", 1)[
            0
        ]
        self.assertLess(
            ordered.index('data-sbol-glyph="replacement-glyph"'),
            ordered.index('data-sbol-glyph="cds"'),
        )
        self.assertNotIn('<ol class="genomic-layout">', view.draw(glyphs=True).html)
