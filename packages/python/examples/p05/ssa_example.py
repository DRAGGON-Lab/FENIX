"""Author and run one of the registered P05 stochastic examples."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from fenix import ssa

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "conformance/ssa"
PROFILE = "python-direct-ssa/0.1.0"
FAILURE = "execution-failure"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_bytes())


def cases() -> list[dict[str, Any]]:
    return [*load("cases.json")["cases"], load("competition.json")]


def sources(case: dict[str, Any]) -> tuple[ssa.Design, ssa.Experiment]:
    names = list(case["initial"])
    reactions, parameters, assignments = [], [], []
    for i, channel in enumerate(case["channels"]):
        reactant, product = channel["from"], channel["to"]
        rate = f"k{i}"
        parameters.append(
            {"id": rate, "unit": "events/s" if reactant is None else "1/s"}
        )
        assignments.append({"id": rate, "value": channel["rate"]})
        reactions.append(
            {
                "id": f"r{i}",
                "microscopic_rate": rate,
                "reactants": []
                if reactant is None
                else [{"state": reactant, "count": 1}],
                "products": [] if product is None else [{"state": product, "count": 1}],
            }
        )
    addition = case.get("addition")
    schedule = (
        []
        if addition is None
        else [
            {
                "time": addition["time"],
                "additions": [{"state": "x", "count": addition["count"]}],
            }
        ]
    )
    header = {"schema_version": "0.4.0", "revision": 1}
    design = ssa.Design(
        header
        | {
            "id": "model",
            "kind": "Design",
            "compartment": {"volume": 1, "unit": "L"},
            "states": [{"id": name, "unit": "molecule"} for name in names],
            "parameters": parameters,
            "reactions": reactions,
            "capabilities": {"ode": False, "ssa": True},
        }
    )
    experiment = ssa.Experiment(
        header
        | {
            "id": "trial",
            "kind": "Experiment",
            "design": design.reference,
            "parameters": assignments,
            "initial_counts": [
                {"state": name, "count": count}
                for name, count in case["initial"].items()
            ],
            "observables": [{"id": name, "state": name} for name in names],
            "interventions": schedule,
        },
        design,
    )
    return design, experiment


def case_seed(name: str) -> str:
    return hashlib.sha256(
        b"fenix.p05.conformance.seed.v1\0" + name.encode("ascii")
    ).hexdigest()[:32]


def execution(
    case: dict[str, Any], replicates: int, profile: str = PROFILE
) -> ssa.SSAExecutionSpec:
    absorption = case["id"] == "absorption"
    return ssa.SSAExecutionSpec(
        case["observation_times"],
        1 if absorption else replicates,
        0 if absorption else 10_000,
        case_seed(case["id"]),
        profile=profile,
    )


def budget_failure(
    profile: str = PROFILE,
) -> tuple[ssa.Design, ssa.Experiment, ssa.SSAExecutionSpec]:
    birth = next(case for case in cases() if case["id"] == "birth")
    birth["channels"][0]["rate"] = 1
    spec = ssa.SSAExecutionSpec([0, 1], 2, 1, "0" * 30 + "dc", profile=profile)
    return (*sources(birth), spec)


def write_csv(path: Path, result: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("replicate_id", "time_s", "quantity", "id", "molecules"))
        for replicate in result["replicates"]:
            for index, time in enumerate(result["observation_times"]):
                for kind, ids, values in (
                    ("state", result["state_ids"], replicate["counts"][index]),
                    (
                        "observable",
                        result["observable_ids"],
                        replicate["observables"][index],
                    ),
                ):
                    for name, value in zip(ids, values, strict=True):
                        writer.writerow((replicate["id"], time, kind, name, value))


def read_record(folder: Path) -> ssa.SSARunRecord:
    design = ssa.read_design((folder / "design.json").read_bytes())
    experiment = ssa.read_experiment((folder / "experiment.json").read_bytes(), design)
    manifest = (folder / "manifest.json").read_bytes()
    fir = ssa.read_fir(
        (folder / "fir.json").read_bytes(),
        design=design,
        experiment=experiment,
        expected_digest=json.loads(manifest)["fir_digest"],
    )
    assert fir.identity_bytes == (folder / "fir.jcs").read_bytes()
    spec = ssa.read_execution_spec((folder / "execution.json").read_bytes())
    result = folder / "result.json"
    payload = result.read_bytes() if result.exists() else None
    record = ssa.read_run_record(
        manifest, payload, design=design, experiment=experiment, fir=fir, spec=spec
    )
    assert (record.manifest_bytes, record.result_bytes) == (manifest, payload)
    return record


def run(name: str, output: Path, replicates: int) -> None:
    if name == FAILURE:
        design, experiment, spec = budget_failure()
    else:
        case = next(case for case in cases() if case["id"] == name)
        design, experiment = sources(case)
        spec = execution(case, replicates)
    fir = ssa.compile_experiment(design, experiment)
    output.mkdir()
    inputs = {
        "design.json": design.to_json(),
        "experiment.json": experiment.to_json(),
        "fir.json": fir.to_json(),
        "fir.jcs": fir.identity_bytes,
        "execution.json": json.dumps(spec.to_dict()).encode(),
    }
    for file, raw in inputs.items():
        (output / file).write_bytes(raw)
    record = ssa.run_experiment_json(
        inputs["design.json"],
        inputs["experiment.json"],
        inputs["execution.json"],
        fir_raw=inputs["fir.json"],
    )
    (output / "manifest.json").write_bytes(record.manifest_bytes)
    if record.result_bytes is not None:
        (output / "result.json").write_bytes(record.result_bytes)
    verified = read_record(output)
    result = verified.result
    if name == FAILURE:
        assert result is None and verified.manifest["category"] == "resource-exhaustion"
    else:
        assert result is not None
        write_csv(output / "observations.csv", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    execute = subcommands.add_parser("run")
    execute.add_argument(
        "case", choices=[case["id"] for case in cases()] + [FAILURE, "all"]
    )
    execute.add_argument("output", type=Path)
    execute.add_argument("--replicates", type=int, default=32)
    read = subcommands.add_parser("read")
    read.add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        if args.case == "all":
            args.output.mkdir()
            for name in [case["id"] for case in cases()] + [FAILURE]:
                run(name, args.output / name, args.replicates)
        else:
            run(args.case, args.output, args.replicates)
    else:
        folders = (
            [args.folder]
            if (args.folder / "manifest.json").is_file()
            else [
                args.folder / name
                for name in [case["id"] for case in cases()] + [FAILURE]
            ]
        )
        for folder in folders:
            record = read_record(folder)
            print(
                json.dumps(
                    {
                        "case": folder.name,
                        "manifest_sha256": hashlib.sha256(
                            record.manifest_bytes
                        ).hexdigest(),
                        "result_sha256": None
                        if record.result_bytes is None
                        else hashlib.sha256(record.result_bytes).hexdigest(),
                        "status": "PASS",
                    }
                )
            )
