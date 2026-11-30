"""Audit illustrative P05 wire structures and pinned digests."""

import hashlib
import json
import unittest
from copy import deepcopy

import rfc8785
from jsonschema import Draft202012Validator
from reference import HERE


def read(name):
    return (HERE / name).read_bytes()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class WireExamples(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(read("wire.schema.json"))
        self.record = json.loads(read("wire-record.json"))
        self.result_raw = read("wire-result.json")
        self.result = json.loads(self.result_raw)
        self.example = json.loads(read("wire-example.json"))

    def test_closed_records(self):
        Draft202012Validator.check_schema(self.schema)
        check = Draft202012Validator(self.schema)
        for label, instance in (
            self.record | {"result": self.result, "identity": self.example}
        ).items():
            with self.subTest(record=label):
                check.validate(instance)

    def test_identity_and_byte_links(self):
        manifest = self.record["manifest"]
        fir = self.record["fir"]
        for kind in ("design", "experiment"):
            document = self.record[kind]
            content = document["content"]
            self.assertEqual(document["digest"], digest(rfc8785.dumps(content)))
            reference = {
                key: content[key] for key in ("schema_version", "id", "revision")
            }
            reference["digest"] = document["digest"]
            self.assertEqual(fir["provenance"][kind], reference)
            self.assertEqual(manifest["sources"][kind], reference)
        self.assertEqual(
            self.record["experiment"]["content"]["design"], fir["provenance"]["design"]
        )
        self.assertEqual(fir["model"], self.example["model"])
        identity = read("wire-example.jcs")
        self.assertEqual(rfc8785.dumps(self.example), identity)
        self.assertEqual(digest(identity), manifest["fir_digest"])
        self.assertEqual(digest(self.result_raw), manifest["result_sha256"])
        self.assertEqual(manifest["execution"], self.record["execution"])
        changed = deepcopy(self.example)
        changed["model"]["parameters"][0]["value"] = 3
        self.assertNotEqual(digest(rfc8785.dumps(changed)), manifest["fir_digest"])

    def test_ssa_only_identities_and_rejections(self):
        check = Draft202012Validator(self.schema)
        hashes = {digest(read("wire-example.jcs"))}
        entries = json.loads(read("ssa-only-identities.json"))
        self.assertEqual(len(entries), 2)
        for entry in entries:
            with self.subTest(witness=entry["id"]):
                identity = entry["identity"]
                check.validate(identity)
                raw = read(entry["id"] + ".jcs")
                self.assertEqual(rfc8785.dumps(identity), raw)
                self.assertEqual(
                    (len(raw), digest(raw)), (entry["bytes"], entry["sha256"])
                )
                self.assertNotIn(entry["sha256"], hashes)
                hashes.add(entry["sha256"])
                mutations = []
                for name in ("deterministic_flux", "equations", "ode"):
                    changed = deepcopy(identity)
                    model = changed["model"]
                    if name == "deterministic_flux":
                        model["reactions"][0][name] = {"parameter": "alpha"}
                    elif name == "equations":
                        model[name] = deepcopy(self.example["model"][name])
                    else:
                        model["capabilities"][name] = True
                    mutations.append(changed)
                missing_flux = deepcopy(identity)
                del missing_flux["model"]["reactions"][0]["deterministic_flux"]
                mutations.append(missing_flux)
                missing_equations = deepcopy(identity)
                del missing_equations["model"]["equations"]
                mutations.append(missing_equations)
                for changed in mutations:
                    self.assertFalse(check.is_valid(changed))
        for field in ("interventions", "reactions", "equations"):
            with self.subTest(dual_mutation=field):
                changed = deepcopy(self.example)
                model = changed["model"]
                if field == "interventions":
                    model[field] = [
                        {"time": 1, "additions": [{"state": "x", "count": 3}]}
                    ]
                elif field == "reactions":
                    model[field][0]["deterministic_flux"] = None
                else:
                    model[field] = []
                self.assertFalse(check.is_valid(changed))

    def test_structural_mutations(self):
        check = Draft202012Validator(self.schema)
        for label, root, path, value in (
            ("fractional count", self.result, ("replicates", 0, "counts"), [[2.5]]),
            ("boolean count", self.result, ("replicates", 0, "counts"), [[True]]),
            ("oversized count", self.result, ("replicates", 0, "counts"), [[2**53]]),
            ("zero replicates", self.record["execution"], ("replicate_count",), 0),
            (
                "unknown profile",
                self.record["execution"],
                ("profile",),
                "forward-euler",
            ),
            (
                "legacy version",
                self.record["fir"],
                ("model", "schema_version"),
                "0.3.0",
            ),
            (
                "failure includes result",
                self.record["preflight_failure"],
                ("result_sha256",),
                "0" * 64,
            ),
        ):
            with self.subTest(label=label):
                instance = deepcopy(root)
                parent = instance
                for field in path[:-1]:
                    parent = parent[field]
                parent[path[-1]] = value
                self.assertFalse(check.is_valid(instance))


if __name__ == "__main__":
    unittest.main(verbosity=2)
