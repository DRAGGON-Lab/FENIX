"""Illustration schema isolation and source-linked result checks."""

import unittest

import check_reference_results as reference
import manifest_illustrations as illustrations
import review_candidates as review
from jsonschema import ValidationError


class TestManifestIllustrations(unittest.TestCase):
    def test_four_positive_examples_remain_distinct_from_run_records(self):
        records = list(illustrations.records())
        self.assertEqual(len(records), 4)
        for name, expected, raw in records:
            with self.subTest(name=name):
                witness = (reference.REFERENCES / name).read_bytes()
                manifest = illustrations.check_record(name, witness, raw)
                self.assertEqual(manifest, expected)
                with self.assertRaises(ValidationError):
                    review.validate("run-manifest", manifest)
                with self.assertRaises(ValidationError):
                    review.validate(
                        "run-manifest-illustration",
                        {**manifest, "timing": {"elapsed_seconds": 0}},
                    )
                with self.assertRaises(ValidationError):
                    review.validate(
                        "run-manifest-illustration",
                        {**manifest, "runtime_observations": {"nfev": 0}},
                    )
