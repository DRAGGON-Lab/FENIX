"""Authored ontology roles and safe SBOL serialization."""

import importlib.util
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fenix.authoring import GeneticNetwork, GenomicNetwork, Molecule, MoleculeType
from test_genomic import single_cell

NAMESPACE = "https://example.org/fenix"
PROMOTER = "https://identifiers.org/SO:0000167"


class MoleculeRolesTests(unittest.TestCase):
    def test_roles_are_snapshotted_and_checked(self):
        roles = [PROMOTER]
        molecule = Molecule("promoter", type=MoleculeType.DNA, sbol_roles=roles)
        roles.clear()
        self.assertEqual(molecule.sbol_roles, (PROMOTER,))
        for invalid in ("relative", "https://example.org/bad%xy", "https://"):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "role URI"),
            ):
                replace(molecule, sbol_roles=(invalid,))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            replace(molecule, sbol_roles=(PROMOTER, PROMOTER))


@unittest.skipUnless(
    importlib.util.find_spec("sbol3"), "install the optional SBOL dependency"
)
class SbolMetadataTests(unittest.TestCase):
    def test_roles_and_three_formats_round_trip(self):
        import sbol3

        sample = single_cell()
        strain = sample.strains[0]
        gene, *others = strain.genetic_network.molecules
        molecule = replace(gene, sbol_roles=(PROMOTER,))
        strain = replace(
            strain,
            genetic_network=replace(
                strain.genetic_network, components=(molecule, *others)
            ),
        )
        genomic = GenomicNetwork.from_sample(replace(sample, strains=(strain,)))
        with tempfile.TemporaryDirectory() as directory:
            for file_format, reader in (
                ("rdfxml", sbol3.RDF_XML),
                ("turtle", sbol3.TURTLE),
                ("ntriples", sbol3.NTRIPLES),
            ):
                with self.subTest(file_format=file_format):
                    path = Path(directory) / "network"
                    document = genomic.to_sbol(
                        namespace=NAMESPACE, path=path, file_format=file_format
                    )
                    restored = sbol3.Document()
                    restored.read(str(path), reader)
                    self.assertFalse(restored.validate())
                    self.assertEqual(
                        document.write_string(sbol3.SORTED_NTRIPLES),
                        restored.write_string(sbol3.SORTED_NTRIPLES),
                    )
                    (exported,) = [
                        row for row in restored.objects if row.name == gene.id
                    ]
                    self.assertEqual(list(exported.roles), [PROMOTER])

    def test_invalid_or_failed_export_preserves_existing_destination(self):
        import sbol3

        network = GeneticNetwork(
            "sample", molecules=(Molecule("part", type=MoleculeType.DNA),)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "network"
            path.write_bytes(b"previous")
            with self.assertRaisesRegex(ValueError, "unsupported SBOL3 format"):
                network.to_sbol(namespace=NAMESPACE, path=path, file_format="json")
            with patch.object(
                sbol3.Document,
                "write_string",
                side_effect=OSError("serialization failed"),
            ):
                with self.assertRaisesRegex(OSError, "serialization failed"):
                    network.to_sbol(namespace=NAMESPACE, path=path)
            with patch.object(Path, "replace", side_effect=OSError("rename failed")):
                with self.assertRaisesRegex(OSError, "rename failed"):
                    network.to_sbol(namespace=NAMESPACE, path=path)
            self.assertEqual(path.read_bytes(), b"previous")
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_roles_require_an_authored_definition(self):
        reference = Molecule(
            "registered",
            type=MoleculeType.DNA,
            sbol_uri="https://example.org/registry/part",
            sbol_roles=(PROMOTER,),
        )
        with self.assertRaisesRegex(ValueError, "roles require a local definition"):
            GeneticNetwork("test", molecules=(reference,)).to_sbol(namespace=NAMESPACE)
