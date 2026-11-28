"""Independent sample and binary64 transport failure controls."""

import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import check_reference_results as reference
import review_candidates as review


class TestReferenceResults(unittest.TestCase):
    def test_published_samples_are_required_offline(self):
        catalog = review.read(reference.REFERENCES / "catalog.json")
        for case in catalog["cases"]:
            with self.subTest(template=case["template"]):
                reference.check(case)
        case = catalog["cases"][0]
        raw = (reference.REFERENCES / f"{case['template']}.result.json").read_bytes()
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(reference, "REFERENCES", Path(folder)),
        ):
            with self.assertRaises(FileNotFoundError):
                reference.check(case, raw)
            (Path(folder) / case["sample_file"]).write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "sample fingerprint"):
                reference.check(case, raw)

    def test_archive_checks_raw_header_and_all_four_rows(self):
        header = b"# time_s,state\r\n"
        rows = [f"{time},1.00\r\n".encode() for time in reference.TIMES]
        trace = gzip.compress(header + b"0,1.00\r\n" + b"".join(rows))
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(reference, "REFERENCES", Path(folder)),
        ):
            archive_path = Path(folder) / "study.zip"
            with ZipFile(archive_path, "w") as archive:
                archive.writestr("independent-rk4/trace.csv.gz", trace)
            sample_path = Path(folder) / "samples.csv"
            sample_path.write_bytes(header + b"".join(rows))
            catalog = {
                "source_artifact_sha256": reference.sha256(archive_path.read_bytes()),
                "cases": [
                    {
                        "template": "control",
                        "trace_file": "trace.csv.gz",
                        "trace_sha256": reference.sha256(trace),
                        "sample_file": sample_path.name,
                    }
                ],
            }
            evidence = reference.compare_archive(archive_path, catalog)
            self.assertEqual(
                evidence["traces"]["control"]["retained_sample"]["sha256"],
                reference.sha256(sample_path.read_bytes()),
            )
            original = [header, *rows]
            for i, line in enumerate(original):
                with self.subTest(line=i):
                    changed = original.copy()
                    changed[i] = line.replace(b"\r\n", b"\n")
                    sample_path.write_bytes(b"".join(changed))
                    with self.assertRaisesRegex(ValueError, "retained rows differ"):
                        reference.compare_archive(archive_path, catalog)

    def test_rehashed_wrong_trajectory_is_consistent_but_fails_reference(self):
        for case in review.read(reference.REFERENCES / "catalog.json")["cases"]:
            template = case["template"]
            with self.subTest(template=template):
                result = review.read(reference.REFERENCES / f"{template}.result.json")
                observed = result["observable_state_ids"][0]
                state = result["state_ids"].index(observed)
                result["state_values"][0][state] += 1.0
                for column, role in enumerate(result["observable_state_ids"]):
                    if role == observed:
                        result["observable_values"][0][column] = result["state_values"][
                            0
                        ][state]
                raw = json.dumps(result).encode()
                for language in ("python", "julia"):
                    manifest = review.read(
                        reference.EXAMPLES
                        / template
                        / f"zero-grid.{language}.manifest.json"
                    )
                    manifest["execution"]["time_grid"] = result["times"]
                    manifest["output"]["sha256"] = reference.sha256(raw)
                    review.validate("run-manifest", manifest)
                    review.audit_output_link(
                        manifest, reference.check_result(template, raw), raw
                    )
                with self.assertRaisesRegex(ValueError, "projected state values"):
                    reference.check(case, raw)


class TestSignedZero(unittest.TestCase):
    def test_observable_copies_compare_binary64(self):
        for state, observable, valid in (
            ("-0", "-0.0", True),
            ("-0.0", "-0", True),
            ("0", "-0", False),
            ("-0", "0", False),
            ("2.0", "2.000000000000001", False),
        ):
            raw = (
                '{"state_ids":["s"],"observable_state_ids":["s"],'
                f'"state_values":[[{state}]],"observable_values":[[{observable}]]}}'
            )
            result = review.transport_json(raw)
            with self.subTest(state=state, observable=observable):
                if valid:
                    review.audit_observable_copies(result)
                else:
                    with self.assertRaisesRegex(ValueError, "direct observable copies"):
                        review.audit_observable_copies(result)

    def test_manifest_result_grids_compare_binary64(self):
        for token, valid in (("-0", True), ("-0.0", True), ("0", False), ("1", False)):
            with self.subTest(token=token), tempfile.TemporaryDirectory() as folder:
                pair = Path(folder) / "pair"
                shutil.copytree(reference.EXAMPLES / "single-cell", pair)
                manifest = pair / "zero-grid.python.manifest.json"
                raw = manifest.read_bytes().replace(b"-0.0", token.encode(), 1)
                manifest.write_bytes(raw)
                if valid:
                    review.audit_pair(pair)
                else:
                    with self.assertRaisesRegex(ValueError, "result checksum/grid"):
                        review.audit_pair(pair)

    def test_transport_integers_and_jcs_zero(self):
        self.assertEqual(review.transport_json("9007199254740993"), 9007199254740993)
        self.assertEqual(review.hashed(review.transport_json("-0")), review.hashed(0))
