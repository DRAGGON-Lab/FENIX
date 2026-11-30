"""Run the prespecified P05 case matrix and compare with the accepted PMFs."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from fenix import ssa

FIXTURES = Path(__file__).resolve().parents[3] / "conformance/ssa"
PROFILE = "python-direct-ssa/0.1.0"
REPLICATES = 32_768


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_bytes())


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


def comparison(samples: list[int], pmf: list[Decimal]) -> dict[str, Any]:
    observed = Counter(samples)
    actual, reference, distance = 0, Decimal(0), Decimal(0)
    with localcontext() as context:
        context.prec = 60
        for point in sorted(set(observed) | set(range(len(pmf)))):
            actual += observed[point]
            if point < len(pmf):
                reference += pmf[point]
            distance = max(distance, abs(Decimal(actual) / REPLICATES - reference))
        epsilon = (Decimal(7600).ln() / (2 * REPLICATES)).sqrt()
        bound = distance + epsilon + Decimal("1e-25")
        mean = sum(i * p for i, p in enumerate(pmf))
        variance = sum((i - mean) ** 2 * p for i, p in enumerate(pmf))
    return {
        "distance": str(distance),
        "bound": str(bound),
        "status": "PASS" if bound <= Decimal(".03") else "FAIL",
        "mean": statistics.mean(samples),
        "variance": statistics.variance(samples),
        "reference_mean": str(mean),
        "reference_variance": str(variance),
    }


def verify(
    case: dict[str, Any], result: dict[str, Any], events: list[int]
) -> list[dict[str, Any]]:
    name, grid = case["id"], case["observation_times"]
    replicas = result["replicates"]
    assert len(replicas) == (1 if name == "absorption" else REPLICATES)
    for row in replicas:
        for t, counts in zip(grid, row["counts"], strict=True):
            x = counts[0]
            assert all(0 <= n < 2**53 for n in counts)
            if name == "birth":
                assert x >= 2
            if name == "death":
                assert x <= 8
            if name == "addition":
                assert x <= (4 if t < 1 else 7)
            if name == "conversion":
                assert x <= 12 and counts[1] >= 3 and sum(counts) == 15
            if name == "competing-conversion":
                assert sum(counts) == 12
    if name == "absorption":
        assert events == [0] and replicas[0]["counts"] == [[0], [0], [0]]
        return []
    comparisons = []
    if name == "competing-conversion":
        for oracle in load("competition-reference.json"):
            t = oracle["time"]
            if t not in case["marginals"]:
                continue
            rows = [tuple(row["counts"][grid.index(t)]) for row in replicas]
            joint = {tuple(entry[:3]): Decimal(entry[3]) for entry in oracle["joint"]}
            rank = {row: i for i, row in enumerate(sorted(joint))}
            for i, projection in enumerate(("x", "y", "z")):
                with localcontext() as ctx:
                    ctx.prec = 60
                    pmf = [
                        sum((p for row, p in joint.items() if row[i] == n), Decimal(0))
                        for n in range(13)
                    ]
                comparisons.append(
                    {"time": t, "projection": projection}
                    | comparison([row[i] for row in rows], pmf)
                )
            comparisons.append(
                {"time": t, "projection": "joint lexicographic rank"}
                | comparison(
                    [rank[row] for row in rows], [joint[row] for row in sorted(joint)]
                )
            )
    else:
        for oracle in load("marginals.json"):
            if oracle["case"] == name and oracle["time"] in case["marginals"]:
                t = oracle["time"]
                samples = [row["counts"][grid.index(t)][0] for row in replicas]
                comparisons.append(
                    {"time": t, "projection": "x"}
                    | comparison(samples, list(map(Decimal, oracle["pmf"])))
                )
    return comparisons


def cases() -> list[dict[str, Any]]:
    competition = load("competition.json")
    return [*load("cases.json")["cases"], competition]


def execution(case: dict[str, Any], profile: str = PROFILE) -> ssa.SSAExecutionSpec:
    seed = hashlib.sha256(
        b"fenix.p05.conformance.seed.v1\0" + case["id"].encode("ascii")
    ).hexdigest()[:32]
    absorption = case["id"] == "absorption"
    return ssa.SSAExecutionSpec(
        case["observation_times"],
        1 if absorption else REPLICATES,
        0 if absorption else 10_000,
        seed,
        profile=profile,
    )


def study(target: Path, revision: str, *, export_inputs: bool = False) -> None:
    target.mkdir()
    report: list[dict[str, Any]] = []
    for case in cases():
        name = case["id"]
        design, experiment = sources(case)
        fir = ssa.compile_experiment(design, experiment)
        spec = execution(case)
        if export_inputs:
            for suffix, raw in (
                ("design.json", design.to_json()),
                ("experiment.json", experiment.to_json()),
                ("execution.json", json.dumps(spec.to_dict()).encode()),
                ("fir.json", fir.to_json()),
                ("fir.jcs", fir.identity_bytes),
            ):
                (target / f"{name}.{suffix}").write_bytes(raw)
        record = ssa.run_experiment(design, experiment, spec)
        (target / f"{name}.manifest.json").write_bytes(record.manifest_bytes)
        payload = record.result_bytes
        if payload is not None:
            (target / f"{name}.result.json").write_bytes(payload)
        outcome = {
            "case": name,
            "manifest_sha256": hashlib.sha256(record.manifest_bytes).hexdigest(),
        }
        try:
            ssa.read_run_record(
                record.manifest_bytes,
                payload,
                design=design,
                experiment=experiment,
                fir=fir,
                spec=spec,
            )
            result = record.result
            assert result is not None
            manifest = record.manifest
            comparisons = verify(case, result, manifest["reaction_counts"])
            outcome |= {
                "status": "PASS"
                if all(row["status"] == "PASS" for row in comparisons)
                else "FAIL",
                "comparisons": comparisons,
                "execution": manifest["execution"],
                "backend": manifest["backend"],
                "fir_digest": fir.digest,
                "result_sha256": manifest["result_sha256"],
            }
        except (AssertionError, ssa.SSAError) as exc:
            outcome |= {"status": "FAIL", "error": repr(exc)}
        report.append(outcome)
        print(name, outcome["status"], flush=True)
    total = sum(len(row.get("comparisons", [])) for row in report)
    (target / "report.json").write_text(
        json.dumps(
            {
                "revision": revision,
                "profile": PROFILE,
                "family_size": 38,
                "comparisons": total,
                "fingerprints": (FIXTURES / "SHA256SUMS").read_text().splitlines(),
                "cases": report,
            },
            indent=2,
        )
        + "\n"
    )
    assert total == 19 and all(row["status"] == "PASS" for row in report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--export-inputs", action="store_true")
    args = parser.parse_args()
    study(args.target, args.revision, export_inputs=args.export_inputs)
