"""Verify the proposed literal catalog and execute its available witness stages."""

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import check_reference_results as reference
import manifest_illustrations as illustrations
import review_candidates as review
import rfc8785
from jsonschema import Draft7Validator, ValidationError
from rejection_evidence import observation

CATALOG = review.HERE / "catalog"
ROOT = review.HERE.parents[1]
sys.path.insert(0, str(ROOT / "conformance/python"))

from p01 import Rejection, strict_parse


def read(name):
    return (CATALOG / name).read_bytes()


def normalize(model):
    ordering = {
        "equations": "state",
        "states": "id",
        "parameters": "id",
        "reactions": "id",
        "observables": "id",
    }
    normalized = copy.deepcopy(model)
    for field, key in ordering.items():
        normalized[field].sort(key=lambda row: row[key].encode("utf-16-be"))
    normalized["assumptions"].sort(key=lambda name: name.encode("utf-16-be"))
    return normalized


def pointer(path):
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in path
    )


def branch_errors(kind, value):
    schema = review.read(review.HERE / "schemas" / f"{kind}-oscillator.schema.json")
    prefix = ()
    if kind == "bioir":
        prefix = ("content",)
        value = value["content"]
        branches = schema["properties"]["content"]["oneOf"]
        branch = next(
            candidate
            for candidate in branches
            if candidate["properties"]["kind"]["const"] == value["kind"]
            and candidate["properties"].get("template", {}).get("const")
            == value.get("template")
        )
    elif kind == "fir":
        branch = next(
            candidate
            for candidate in schema["oneOf"]
            if candidate["properties"]["model"]["properties"]["template"]["const"]
            == value["model"]["template"]
        )
    elif kind == "run-manifest":
        prefix = ("backend",)
        value = value["backend"]
        branch = next(
            candidate
            for candidate in schema["definitions"].values()
            if candidate["properties"].get("profile", {}).get("const")
            == value["profile"]
        )
    else:
        branch = next(
            candidate["then"]
            for candidate in schema["allOf"]
            if Draft7Validator(candidate["if"]).is_valid(value)
        )
    return sorted(
        (error.validator, pointer((*prefix, *error.absolute_path)))
        for error in Draft7Validator(branch).iter_errors(value)
    )


class TestLiteralCatalog(unittest.TestCase):
    observations = None

    def record(self, row, checker, outcome, **fields):
        if self.observations is None:
            return
        self.observations.setdefault(row["id"], []).append(
            observation(checker, outcome, **fields)
        )

    def test_every_matrix_area_indexed_with_literal_witnesses(self):
        rows = json.loads(read("catalog.json"))["cases"]
        plan = (review.HERE / "wire-review-plan.md").read_text()
        matrix = plan.split("| Area |", 1)[-1].split("## How completion", 1)[0]
        areas = {
            line.split("|")[1].strip().casefold()
            for line in matrix.splitlines()
            if line.startswith("| ") and not line.startswith("|---")
        }
        self.assertEqual(areas, {row["area"].casefold() for row in rows})
        self.assertEqual(len(rows), len({row["id"] for row in rows}))
        for row in rows:
            with self.subTest(witness=row["id"]):
                self.assertEqual(
                    hashlib.sha256(read(row["input"])).hexdigest(), row["sha256"]
                )
                for path in row["companions"].values():
                    self.assertTrue((CATALOG / path).is_file())
                if row["expected"]["outcome"] == "reject":
                    self.assertIsInstance(row["expected"]["category"], str)
                    pointer = row["expected"]["pointer"]
                    self.assertTrue(pointer == "" or pointer.startswith("/"))

    def test_literal_raw_tokens_against_independent_p01_reference(self):
        rows = json.loads(read("catalog.json"))["cases"]
        for row in rows:
            outcome = row["expected"]
            if outcome["stage"] != "raw_input":
                continue
            with self.subTest(witness=row["id"]):
                if outcome["outcome"] == "accept":
                    document = strict_parse(read(row["input"]), detailed=True)
                    self.assertEqual(
                        review.hashed(document["content"]), document["digest"]
                    )
                else:
                    with self.assertRaises(Rejection) as failure:
                        strict_parse(read(row["input"]), detailed=True)
                    self.assertEqual(
                        (failure.exception.category, failure.exception.path),
                        (outcome["category"], outcome["pointer"]),
                    )
                    self.record(
                        row,
                        "independent P01 strict_parse",
                        "rejected",
                        category=failure.exception.category,
                        instance=failure.exception.path,
                    )

    def test_exact_population_tokens_and_range(self):
        class Number(str):
            pass

        rows = json.loads(read("catalog.json"))["cases"]
        for row in rows:
            if row["expected"]["stage"] != "population":
                continue
            with self.subTest(witness=row["id"]):
                parsed = json.loads(
                    read(row["input"]), parse_int=Number, parse_float=Number
                )
                token = parsed["content"]["populations"][0]["value"]
                if not isinstance(token, Number) or not token.lstrip("-").isdigit():
                    category = "INTEGER_TOKEN"
                elif int(token) > 9007199254740991:
                    category = "INTEGER_RANGE"
                elif int(token) < 1:
                    category = "SCHEMA"
                else:
                    category = None
                self.assertEqual(category, row["expected"]["category"])
                if category is not None:
                    self.record(
                        row,
                        "bounded population token/range check",
                        "condition_verified",
                        instance="/content/populations/0/value",
                        condition={
                            "INTEGER_TOKEN": "invalid integer token",
                            "INTEGER_RANGE": "above safe range",
                            "SCHEMA": "below minimum",
                        }[category],
                    )
                else:
                    document = strict_parse(read(row["input"]), detailed=True)
                    review.validate("bioir", document)
                    self.assertEqual(
                        review.hashed(document["content"]), document["digest"]
                    )

    def test_binding_and_source_identity_witnesses(self):
        rows = json.loads(read("catalog.json"))["cases"]
        bindings = {
            "duplicate-local-port": "duplicate id",
            "wrong-gate-sensor": "wrong sensor binding",
            "wrong-parameter-role": "wrong parameter role",
            "wrong-signal-target": "wrong transport signal/owner",
        }
        for row in rows:
            if row["expected"]["stage"] not in {
                "binding",
                "source_identity",
                "predecessor",
            }:
                continue
            with self.subTest(witness=row["id"]):
                document = strict_parse(read(row["input"]), detailed=True)
                review.validate("bioir", document)
                content = document["content"]
                if row["id"] == "stale-digest":
                    self.assertNotEqual(review.hashed(content), document["digest"])
                    self.record(
                        row,
                        "bounded source digest check",
                        "condition_verified",
                        instance="/digest",
                        condition="digest mismatch",
                    )
                    continue
                self.assertEqual(review.hashed(content), document["digest"])
                if row["expected"]["stage"] == "binding":
                    with self.assertRaisesRegex(ValueError, bindings[row["id"]]):
                        review.source_bindings(content)
                    self.record(
                        row,
                        "bounded source bindings check",
                        "rejected",
                        condition=bindings[row["id"]],
                    )
                if "predecessor" in row["companions"]:
                    predecessor = json.loads(read(row["companions"]["predecessor"]))
                    self.assertEqual(content["id"], predecessor["content"]["id"])
                    self.assertNotEqual(document["digest"], predecessor["digest"])
                    if row["expected"]["outcome"] == "accept":
                        self.assertGreater(
                            content["revision"], predecessor["content"]["revision"]
                        )
                    else:
                        self.assertEqual(
                            content["revision"], predecessor["content"]["revision"]
                        )
                        self.record(
                            row,
                            "bounded predecessor comparison",
                            "condition_verified",
                            instance="/content/revision",
                            condition="same revision with changed content",
                        )
                if "design" in row["companions"]:
                    design = json.loads(read(row["companions"]["design"]))
                    exact = {
                        "id": design["content"]["id"],
                        "revision": design["content"]["revision"],
                        "digest": design["digest"],
                    }
                    if row["expected"]["outcome"] == "accept":
                        self.assertEqual(content["design"], exact)
                    else:
                        self.assertNotEqual(content["design"], exact)
                        self.record(
                            row,
                            "bounded design link comparison",
                            "condition_verified",
                            instance="/content/design",
                            condition="reference differs from supplied design",
                        )

    def test_same_fir_does_not_rebind_existing_run_to_renamed_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / "pair"
            shutil.copytree(reference.EXAMPLES / "single-cell", directory)
            for kind in ("design", "experiment", "fir"):
                (directory / f"{kind}.json").write_bytes(
                    read(f"inputs/source-rename-{kind}.input")
                )
            with self.assertRaisesRegex(ValueError, "manifest source/FIR mismatch"):
                review.audit_pair(directory)
            producer = review.read(directory / "fir.json")["provenance"]
            for path in directory.glob("*.manifest.json"):
                manifest = review.read(path)
                manifest["sources"] = {
                    kind: producer[kind] for kind in ("design", "experiment")
                }
                path.write_text(json.dumps(manifest))
            review.audit_pair(directory)

    def test_structure_and_transport_witnesses(self):
        rows = json.loads(read("catalog.json"))["cases"]
        for row in rows:
            outcome = row["expected"]
            stage = outcome["stage"]
            if stage not in {
                "structure",
                "transport",
                "dispatch",
                "producer_correspondence",
            }:
                continue
            with self.subTest(witness=row["id"]):
                raw = read(row["input"])
                value = review.transport_json(raw)
                if stage == "producer_correspondence":
                    review.validate("fir", value)
                    with tempfile.TemporaryDirectory() as folder:
                        directory = Path(folder) / "pair"
                        shutil.copytree(reference.EXAMPLES / "three-strain", directory)
                        (directory / "fir.json").write_bytes(raw)
                        if outcome["outcome"] == "reject":
                            with self.assertRaisesRegex(
                                ValueError, "source parameter value"
                            ):
                                review.audit_pair(directory)
                            self.record(
                                row,
                                "bounded source correspondence audit",
                                "rejected",
                                condition="source parameter value mismatch",
                            )
                        else:
                            review.audit_pair(directory)
                elif stage == "transport":
                    review.validate(row["kind"], value)
                    companion = read(row["companions"]["result"])
                    result = review.transport_json(companion)
                    if outcome["outcome"] == "reject":
                        failures = review.output_link_failures(value, result, companion)
                        expected_condition = {
                            "grid-zero-sign": "grid mismatch",
                            "wrong-result-checksum": "checksum mismatch",
                        }[row["id"]]
                        self.assertEqual(
                            failures, [(expected_condition, outcome["pointer"])]
                        )
                        condition, instance = failures[0]
                        self.record(
                            row,
                            "bounded result link check",
                            "rejected",
                            condition=condition,
                            instance=instance,
                        )
                    else:
                        review.audit_output_link(value, result, companion)
                elif outcome["outcome"] == "reject":
                    with self.assertRaises(ValidationError):
                        review.validate(row["kind"], value)
                    errors = branch_errors(row["kind"], value)
                    expected = {
                        "single-cell-wrong-version": [
                            ("const", "/content/schema_version")
                        ],
                        "three-strain-wrong-version": [
                            ("const", "/content/schema_version")
                        ],
                        "bool-number": [("oneOf", "/content/parameters")],
                        "omitted-reaction": [("minItems", "/model/reactions")],
                        "transcript-consumption": [("enum", "/model/reactions/45")],
                        "wrong-result-scope": [("const", "/state_scopes")],
                        "radau-wrong-jacobian": [
                            ("const", "/backend/solver/options/jacobian"),
                            ("enum", "/backend/solver/options/jacobian"),
                        ],
                        "rodas5p-wrong-jacobian": [
                            ("const", "/backend/solver/options/jacobian")
                        ],
                    }[row["id"]]
                    self.assertEqual(errors, expected)
                    for keyword, instance in errors:
                        self.record(
                            row,
                            "Draft7Validator applicable branch",
                            "rejected",
                            keyword=keyword,
                            instance=instance,
                        )
                else:
                    review.validate(row["kind"], value)

    def test_literal_rehashed_results_pass_transport_and_fail_reference(self):
        rows = json.loads(read("catalog.json"))["cases"]
        cases = {
            row["template"]: row
            for row in review.read(reference.REFERENCES / "catalog.json")["cases"]
        }
        for row in rows:
            if row["expected"]["stage"] != "independent_reference":
                continue
            name = next(
                template for template in cases if row["id"].startswith(template)
            )
            with self.subTest(witness=row["id"]):
                raw = read(row["input"])
                illustrations.check_record(
                    name, read(row["companions"]["manifest"]), raw
                )
                if row["expected"]["outcome"] == "reject":
                    with self.assertRaises(reference.StateSampleMismatch) as failure:
                        reference.check(cases[name], raw)
                    self.assertEqual(
                        failure.exception.pointers, [row["expected"]["pointer"]]
                    )
                    self.record(
                        row,
                        "independent retained P09 reference",
                        "rejected",
                        instance=failure.exception.pointers[0],
                        condition="projected state sample mismatch",
                    )
                else:
                    reference.check(cases[name], raw)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_frozen_model_identity_bytes_in_python_and_ecmascript(self):
        report = subprocess.check_output(
            ["node", str(review.HERE / "identity_audit.cjs"), "--catalog"]
        )
        observed = json.loads(report)
        rows = [
            row
            for row in json.loads(read("catalog.json"))["cases"]
            if "identity" in row
        ]
        self.assertEqual(set(observed), {row["id"] for row in rows})
        for row in rows:
            expected = row["identity"]
            fir = json.loads(read(row["input"]))
            with self.subTest(witness=row["id"]):
                original = copy.deepcopy(fir["model"])
                normalized = normalize(fir["model"])
                self.assertEqual(original, fir["model"])
                self.assertEqual(normalize(normalized), normalized)
                model = rfc8785.dumps(normalized)
                wrapper = rfc8785.dumps(
                    {
                        "domain": "fenix.fir",
                        "canonicalization_version": fir["canonicalization_version"],
                        "model": normalized,
                    }
                )
                self.assertEqual(model, read(expected["model"]))
                self.assertEqual(wrapper, read(expected["identity"]))
                self.assertEqual(
                    hashlib.sha256(wrapper).hexdigest(), expected["digest"]
                )
                self.assertEqual(observed[row["id"]], expected["digest"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    TestLiteralCatalog.observations = {}
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestLiteralCatalog)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)
    with args.report.open("x") as stream:
        json.dump(TestLiteralCatalog.observations, stream, indent=2)
        stream.write("\n")
