"""Verify reciprocal native receipts and compare verified samples to pinned P09."""

import argparse
import csv
import json
import platform
import subprocess
from collections import Counter
from pathlib import Path

import numpy as np
from catalog import CATALOG, CATALOG_SHA256, digest, routes, rows
from check_reference_results import (
    StateSampleMismatch,
    check,
    compare_archive,
)
from compare import (
    LIMIT,
    compare_run,
    compare_runs,
    jacobians,
    load_references,
    state_ids,
)
from equation_audit import check_projection
from manifest_illustrations import check_record
from prepare import ROOT, SPEC, projections
from strict import inputs, write_json

SAMPLE_CATALOG = SPEC / "examples/positive-time/catalog.json"


def load(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def key(receipt):
    return tuple(receipt[name] for name in ("case", "setting", "method"))


def entries(report):
    indexed = {key(row): row for row in report["runs"]}
    require(len(indexed) == len(report["runs"]) == 42, "expected 42 unique records")
    return indexed


def check_run_settings(manifest, job, method):
    execution = manifest["execution"]
    expected = {
        "rtol": job["rtol"],
        "atol": job["atol"],
        "max_step": job["max_step_s"],
        "max_nfev": job["max_nfev"],
    }
    require(
        all(execution[key] == value for key, value in expected.items()),
        "execution settings differ",
    )
    backend = manifest["backend"]
    solver = backend["solver"]
    require(solver["method"] == method, "execution method differs")
    require(manifest["integration"] == "performed", "positive grid skipped integration")
    if method in ("Tsit5", "Rodas5P"):
        require(
            solver["options"]["maxiters"] == 1_000_000, "SciML iteration cap differs"
        )


def check_receipts(folder, revision, plan):
    contents_hash = digest((folder / "source-contents.json").read_bytes())
    inputs_hash = digest((folder / "inputs.json").read_bytes())
    collected = {}
    for runtime, methods in (
        ("python", {"DOP853", "Radau"}),
        ("julia", {"Tsit5", "Rodas5P"}),
    ):
        peer = "julia" if runtime == "python" else "python"
        expected = {
            (job["case"]["id"], job["setting"], method)
            for job in plan["runs"]
            for method in methods
        }
        produced = load(folder / f"{runtime}-produce.json")
        verified = load(folder / f"{peer}-read.json")
        for report, name, mode in (
            (produced, runtime, "produce"),
            (verified, peer, "read"),
        ):
            require(
                (report["runtime"], report["mode"], report["source_revision"])
                == (name, mode, revision)
                and (report["input_sha256"], report["source_contents_sha256"])
                == (inputs_hash, contents_hash),
                f"{name} {mode}: wrong revision or input fingerprint",
            )
        production, readback = entries(produced), entries(verified)
        require(
            production.keys() == readback.keys() == expected,
            "run matrix receipt coverage differs",
        )
        for run, record in production.items():
            pair = readback[run]
            require(
                record["status"] == pair["status"] == "PASS",
                f"{run}: production or readback failed",
            )
            if runtime == "python":
                require(
                    (record["compiles"], record["solves"]) == (1, 1),
                    f"{run}: capture call counts",
                )
            if peer == "python":
                require(
                    (pair["compiles"], pair["solves"]) == (1, 0),
                    f"{run}: readback call counts",
                )
            directory = folder.joinpath(*run)
            fingerprints = {
                "result_sha256": digest((directory / "result.json").read_bytes()),
                "manifest_sha256": digest((directory / "manifest.json").read_bytes()),
                "fir_digest": digest((directory / "identity.jcs").read_bytes()),
                **{
                    field: digest((directory / filename).read_bytes())
                    for field, filename in (
                        ("design_sha256", "design.json"),
                        ("experiment_sha256", "experiment.json"),
                        ("model_sha256", "model.jcs"),
                    )
                },
            }
            require(
                all(record[k] == pair[k] == value for k, value in fingerprints.items()),
                f"{run}: reciprocal readback fingerprints differ",
            )
            collected[run] = record | {"peer_reader": peer}
    require(
        load(folder / "julia-capture-counts.json") == {"compile": 1, "solve": 1}
        and load(folder / "julia-readback-counts.json") == {"compile": 1, "solve": 0},
        "Julia call counts differ",
    )
    for job in plan["runs"]:
        base = folder / job["case"]["id"] / job["setting"]
        for filename in ("model.jcs", "identity.jcs"):
            require(
                len(
                    {
                        (base / method / filename).read_bytes()
                        for method in ("DOP853", "Radau", "Tsit5", "Rodas5P")
                    }
                )
                == 1,
                f"{base}: native {filename} bytes differ",
            )
    return list(collected.values())


def sample_columns(raw, job):
    result = json.loads(raw)
    ids = result["state_ids"]
    ordered = state_ids(job["case"])
    require(
        len(ids) == len(ordered) and set(ids) == set(ordered), "FIR state IDs differ"
    )
    labels = dict(zip(ordered, job["columns"], strict=True))
    values = np.array(result["state_values"], dtype=float)
    grid = np.array(result["times"], dtype=float)
    require(
        values.shape == (len(grid), len(ids))
        and np.isfinite(values).all()
        and (values >= 0).all(),
        "invalid verified result state samples",
    )
    return grid, {labels[state]: values[:, index] for index, state in enumerate(ids)}


def check_catalog(folder):
    reports = {}
    for runtime in ("python", "julia"):
        receipts = load(folder / f"{runtime}-catalog.json")
        reports[runtime] = {row["id"]: row for row in receipts}
        require(
            len(reports[runtime]) == len(receipts),
            f"duplicate {runtime} catalog receipt",
        )
    study = load(folder / "study-observations.json")
    refs = {row["template"]: row for row in load(SAMPLE_CATALOG)["cases"]}
    result = []
    for entry in rows():
        name = entry["id"]
        expected = entry["expected"]
        stage = expected["stage"]
        if stage == "study":
            if expected["outcome"] == "reject":
                observed = study.pop(name)
                require(
                    observed["condition"] == expected["category"],
                    f"{name}: wrong study condition",
                )
            else:
                # The study runner writes its report only after all five witnesses pass.
                observed = {"outcome": "accept"}
            checks = {"strict_study": observed}
        elif stage == "independent_reference":
            template = next(template for template in refs if name.startswith(template))
            raw = (CATALOG / entry["input"]).read_bytes()
            check_record(
                template, (CATALOG / entry["companions"]["manifest"]).read_bytes(), raw
            )
            observed = ("accept", None, None)
            try:
                check(refs[template], raw)
            except StateSampleMismatch as error:
                (pointer,) = error.pointers
                observed = ("reject", "REFERENCE_SAMPLE", pointer)
            require(
                observed
                == (expected["outcome"], expected["category"], expected["pointer"]),
                f"{name}: independent reference outcome differs",
            )
            checks = {
                "independent_reference": dict(
                    zip(("outcome", "category", "pointer"), observed, strict=True)
                )
            }
        else:
            runtimes = (
                [entry["runtime"].lower()] if stage == "installed_legacy" else reports
            )
            checks = {}
            for runtime in runtimes:
                observed = reports[runtime].pop(name)
                require(
                    all(
                        observed[k] == expected[k]
                        for k in ("outcome", "category", "pointer")
                    ),
                    f"{name}: {runtime} diagnostic differs",
                )
                checks[runtime] = observed
        result.append(
            {
                "id": name,
                "stage": stage,
                "input_sha256": entry["sha256"],
                "checks": checks,
            }
        )
    require(
        not study and all(not report for report in reports.values()),
        "extra catalog receipts",
    )
    return result


def check_supplemental(folder, plan, archive):
    report = load(folder / "supplemental-read.json")
    jobs = {
        job["case"]["id"]: job for job in plan["runs"] if job["setting"] == "baseline"
    }
    expected_budgets = {
        f"budgets/{method}-{budget}": (method, budget)
        for method in ("Tsit5", "Rodas5P")
        for budget in (137, 2**53 + 1)
    }
    expected_examples = {
        f"examples/{language}/{case}": (language, case)
        for language in ("python", "julia")
        for case in jobs
    }
    references = load_references(plan, archive)
    protocol = load(ROOT / "conformance/oscillators/cases.json")["protocol"]

    def verified(entries, expected):
        require(
            len(entries) == len(expected)
            and {x["path"] for x in entries} == expected.keys(),
            "supplemental receipt coverage differs",
        )
        for receipt in entries:
            path = receipt["path"]
            directory = folder / path
            raw = (directory / "result.json").read_bytes()
            manifest_raw = (directory / "manifest.json").read_bytes()
            require(
                (digest(raw), digest(manifest_raw))
                == (receipt["result_sha256"], receipt["manifest_sha256"]),
                f"{path}: supplemental readback fingerprints differ",
            )
            require(
                receipt["source_sha256"]
                == {
                    filename: digest((directory / filename).read_bytes())
                    for filename in ("design.json", "experiment.json", "fir.json")
                },
                f"{path}: supplemental source or FIR fingerprint differs",
            )
            yield receipt, expected[path], raw, json.loads(manifest_raw)

    budgets = []
    identities = set()
    for receipt, (method, budget), raw, manifest in verified(
        report["budgets"], expected_budgets
    ):
        solver = manifest["backend"]["solver"]
        require(
            solver["method"] == method
            and solver["options"]["maxiters"] == budget
            and manifest["execution"]["max_nfev"] == 50_000
            and manifest["integration"] == "performed",
            "configured budget was not captured exactly",
        )
        require(json.loads(raw)["times"] == [0.0, 5.0, 10.0], "budget grid differs")
        identities.add(receipt["fir_digest"])
        budgets.append(
            {k: v for k, v in receipt.items() if k != "model"} | {"maxiters": budget}
        )
    require(
        identities
        == {digest((folder / "single-cell/baseline/Tsit5/identity.jcs").read_bytes())},
        "iteration budget changed FIR identity",
    )

    examples = []
    for receipt, (language, case), raw, manifest in verified(
        report["examples"], expected_examples
    ):
        job = jobs[case]
        method = (
            "DOP853"
            if language == "python"
            else "Tsit5"
            if case.startswith("single-cell")
            else "Rodas5P"
        )
        check_run_settings(manifest, job, method)
        check_projection(receipt["model"], job["case"])
        result = json.loads(raw)
        with (folder / receipt["path"] / "trajectory.csv").open(
            newline="", encoding="utf-8"
        ) as stream:
            reader = csv.reader(stream)
            require(
                next(reader) == ["time_s", *result["state_ids"]], "CSV state IDs differ"
            )
            for actual, (time, row) in zip(
                reader,
                zip(result["times"], result["state_values"], strict=True),
                strict=True,
            ):
                require(
                    list(map(float, actual)) == [time, *row],
                    "CSV values differ from verified samples",
                )
        demo = {k: v for k, v in receipt.items() if k != "model"}
        demo.update(
            case=case,
            language=language,
            setting="baseline",
            method=method,
            status="PASS",
        )

        def read_trace(_receipt, job, raw=raw):
            return sample_columns(raw, job)

        compared = compare_run(job, demo, read_trace, protocol, references)
        require(
            compared["status"] == "PASS",
            f"{case}: {language} demonstration failed comparison",
        )
        examples.append(compared)
    return {"budgets": budgets, "demonstrations": examples}


def report(folder, revision, archive):
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    require(head == revision, "native conformance source revision differs")
    plan = inputs()
    require(load(folder / "inputs.json") == plan, "run plan differs from pinned inputs")
    require(
        load(folder / "source-contents.json") == projections(plan),
        "source projections differ from pinned inputs",
    )
    require(load(folder / "catalog-routes.json") == routes(), "catalog routes differ")
    receipts = check_receipts(folder, revision, plan)
    reference = compare_archive(archive, load(SAMPLE_CATALOG))
    corruption = folder / "corruption-control"
    corrupt_result = (corruption / "result.json").read_bytes()
    corrupt_manifest = (corruption / "manifest.json").read_bytes()
    require(
        load(corruption / "readback.json")
        == {
            "status": "PASS",
            "compiles": 1,
            "solves": 0,
            "result_sha256": digest(corrupt_result),
            "manifest_sha256": digest(corrupt_manifest),
        },
        "corrupted native readback did not preserve the original bytes",
    )

    def read_result(receipt, job):
        directory = folder.joinpath(*key(receipt))
        raw = (directory / "result.json").read_bytes()
        manifest = load(directory / "manifest.json")
        check_projection(load(directory / "model.jcs"), job["case"])
        check_run_settings(manifest, job, receipt["method"])
        require(
            manifest["output"]["sha256"] == digest(raw),
            "native output fingerprint differs",
        )
        return sample_columns(raw, job)

    outcomes = compare_runs(plan, receipts, archive, read_result)
    comparison = jacobians(
        load(folder / "julia-produce.json"), scipy=load(folder / "python-produce.json")
    )

    def read_corruption(receipt, job):
        if key(receipt) == ("single-cell", "baseline", "DOP853"):
            return sample_columns(corrupt_result, job)
        return read_result(receipt, job)

    mutated = compare_runs(plan, receipts, archive, read_corruption)
    (control,) = (
        row
        for row in mutated
        if key(row["run"]) == ("single-cell", "baseline", "DOP853")
    )
    require(
        control["status"] == "FAIL" and control["trajectory_error_to_bound"]["p1"] > 1,
        "native corruption did not fail the independent trajectory check",
    )
    require(
        Counter(row["role"] for row in outcomes)
        == {"primary": 16, "control": 24, "component": 44},
        "unexpected numerical coverage",
    )
    return {
        "source_revision": revision,
        "python": platform.python_version(),
        "catalog_sha256": CATALOG_SHA256,
        "catalog": check_catalog(folder),
        "p09_inputs": reference,
        "trajectory_limit": LIMIT,
        "peer_readbacks": {"python": 42, "julia": 42},
        "jacobians": comparison,
        "runs": outcomes,
        **check_supplemental(folder, plan, archive),
        "rehashed_corruption": {
            "verified_readback": "PASS",
            "reference_comparison": "FAIL",
            "p1_error_to_bound": control["trajectory_error_to_bound"]["p1"],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("revision")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    evidence = report(args.output, args.revision, args.archive)
    write_json(args.output / "native-comparison.json", evidence)
    failed_runs = [row["run"] for row in evidence["runs"] if row["status"] != "PASS"]
    for run in failed_runs:
        print("FAIL", *key(run))
    failed_probes = []
    for probe, row in evidence["jacobians"]["probes"].items():
        for backend, comparison in row["backends"].items():
            worst = comparison["worst_entry"]
            print(
                probe,
                backend,
                comparison["status"],
                worst["row_state_id"],
                worst["column_state_id"],
                "error/bound",
                float(worst["error_to_bound"]),
            )
            if comparison["status"] != "PASS":
                failed_probes.append((probe, backend))
    print(
        f"{84 - len(failed_runs)}/84 runs pass, 84 peer records verified, 81 catalog entries routed"
    )
    if failed_runs or failed_probes:
        raise SystemExit(1)
