"""Candidate version isolation and independent canonical-byte comparisons."""

import hashlib
import json
import shutil
import subprocess
import unittest

import review_candidates as review
import rfc8785
from jsonschema import Draft7Validator, ValidationError
from referencing import Registry, Resource

SPEC = review.HERE.parent
EXAMPLES = review.HERE / "examples"

# Each old structural reader gets its own positive control before the exact
# same schema is used to reject both P10 literal template records.
LEGACY_CASES = (
    (
        "design.json",
        "bioir",
        "bioir/proposals/bioir-m0.schema.json",
        "bioir/proposals/examples/design.json",
        "design.json",
    ),
    (
        "experiment.json",
        "bioir",
        "bioir/proposals/bioir-m0.schema.json",
        "bioir/proposals/examples/experiment.json",
        "experiment.json",
    ),
    (
        "fir.json",
        "fir",
        "fir/proposals/fir-m0.schema.json",
        "fir/proposals/examples/production-decay.json",
        "fir.json",
    ),
    (
        "zero-grid.result.json",
        "ode-result",
        "results/proposals/ode-result-m0.schema.json",
        "results/proposals/examples/zero-only.result.json",
        "zero.result.json",
    ),
    (
        "zero-grid.python.manifest.json",
        "run-manifest",
        "results/proposals/run-manifest-m0.schema.json",
        "results/proposals/examples/zero-only.manifest.json",
        "zero.python.manifest.json",
    ),
    (
        "zero-grid.julia.manifest.json",
        "run-manifest",
        "results/proposals/run-manifest-julia-sciml-m0.schema.json",
        "results/proposals/julia-examples/zero-only.manifest.json",
        "zero.julia.manifest.json",
    ),
)


class TestWireDispatch(unittest.TestCase):
    def test_legacy_readers_and_p10_candidates_reject_cross_version_records(self):
        m0_manifest = review.read(
            SPEC / "results/proposals/run-manifest-m0.schema.json"
        )
        registry = Registry().with_resource(
            m0_manifest["$id"], Resource.from_contents(m0_manifest)
        )
        for name, kind, m0_schema, m0_example, m1_example in LEGACY_CASES:
            for schema, example in (
                (m0_schema, m0_example),
                (
                    f"community/{kind}-m1.schema.json",
                    f"community/wire-candidates/threshold-n1/{m1_example}",
                ),
            ):
                with self.subTest(schema=schema, example=example):
                    reader = Draft7Validator(
                        review.read(SPEC / schema), registry=registry
                    )
                    old_document = review.read(SPEC / example)
                    reader.validate(old_document)
                    with self.assertRaises(ValidationError):
                        review.validate(kind, old_document)
                    for folder in ("single-cell", "three-strain"):
                        p10_document = review.read(EXAMPLES / folder / name)
                        review.validate(kind, p10_document)
                        with self.assertRaises(ValidationError):
                            reader.validate(p10_document)

    def test_p10_version_fields_are_checked_individually(self):
        cases = (
            ("bioir", "design.json", ("content", "schema_version")),
            ("bioir", "experiment.json", ("content", "schema_version")),
            ("fir", "fir.json", ("canonicalization_version",)),
            ("fir", "fir.json", ("model", "schema_version")),
            ("ode-result", "zero-grid.result.json", ("schema_version",)),
            ("run-manifest", "zero-grid.python.manifest.json", ("schema_version",)),
            (
                "run-manifest",
                "zero-grid.python.manifest.json",
                ("fir", "canonicalization_version"),
            ),
            (
                "run-manifest",
                "zero-grid.julia.manifest.json",
                ("output", "schema_version"),
            ),
        )
        for folder in ("single-cell", "three-strain"):
            for kind, name, path in cases:
                with self.subTest(folder=folder, name=name, path=path):
                    document = review.read(EXAMPLES / folder / name)
                    field_owner = document
                    for key in path[:-1]:
                        field_owner = field_owner[key]
                    self.assertEqual(field_owner[path[-1]], "0.3.0")
                    field_owner[path[-1]] = "0.2.0"
                    with self.assertRaises(ValidationError):
                        review.validate(kind, document)

    @unittest.skipUnless(
        shutil.which("node"), "the ECMAScript cross-check needs Node.js"
    )
    def test_ecmascript_canonical_bytes_and_sha256(self):
        run = subprocess.run(
            ["node", str(review.HERE / "identity_audit.cjs")],
            check=True,
            capture_output=True,
        )
        reports = json.loads(run.stdout)
        self.assertEqual(set(reports), {"single-cell", "three-strain"})
        for folder, report in reports.items():
            with self.subTest(folder=folder):
                fir = review.read(EXAMPLES / folder / "fir.json")
                # The literal models are already in normalized order, as
                # independently checked by the bounded example audit.
                model_bytes = rfc8785.dumps(fir["model"])
                identity_bytes = rfc8785.dumps(
                    {
                        "domain": "fenix.fir",
                        "canonicalization_version": fir["canonicalization_version"],
                        "model": fir["model"],
                    }
                )
                self.assertEqual(report["modelBytes"].encode(), model_bytes)
                self.assertEqual(report["identityBytes"].encode(), identity_bytes)
                self.assertEqual(
                    report["digest"], hashlib.sha256(identity_bytes).hexdigest()
                )
