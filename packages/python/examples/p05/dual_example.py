"""Run the ratified affine ODE profile and descriptive SSA from one P05 FIR."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from pathlib import Path
from runpy import run_path

from fenix import ssa
from fenix.ssa.ode import P05ODEExecutionSpec, read_p05_ode_run_record, run_p05_ode

ROOT = Path(__file__).resolve().parents[4]
PACKET = ROOT / "conformance/p05_python_ode"
CASES = ("birth", "immigration-death", "competing-conversion")


def run(name: str, output: Path) -> None:
    # Reuse the accepted packet's input authoring and analytical comparison.
    packet = run_path(str(PACKET / "installed.py"))
    example = run_path(str(Path(__file__).with_name("ssa_example.py")))
    matrix, references = packet["packet"]()
    case = next(row for row in matrix["cases"] if row["id"] == name)
    reference = next(row for row in references if row["id"] == name)
    witness = matrix["shared_witness"]
    design, experiment, authored = (
        packet["shared"](witness) if name == "birth" else packet["authored"](case)
    )
    envelope = (
        packet["encode"](json.loads((ROOT / witness["path"]).read_bytes())["fir"])
        if name == "birth"
        else authored.to_json()
    )
    fir = ssa.read_fir(
        envelope, design=design, experiment=experiment, expected_digest=authored.digest
    )
    grid = tuple(map(float.fromhex, case["grid"]))
    settings = matrix["settings"]
    ode_spec = P05ODEExecutionSpec(
        observation_times=grid,
        rtol=float.fromhex(settings["rtol"]),
        atol=float.fromhex(settings["atol"]),
        max_step=float.fromhex(settings["max_step"]),
        max_nfev=settings["max_nfev"],
        profile=matrix["profile"],
    )
    ssa_spec = ssa.SSAExecutionSpec(
        grid, 32_768, 10_000, example["case_seed"](name), profile=example["PROFILE"]
    )
    output.mkdir()
    sources = {
        "design.json": design.to_json(),
        "experiment.json": experiment.to_json(),
        "fir.json": envelope,
        "fir.jcs": fir.identity_bytes,
        "ode.execution.json": json.dumps(ode_spec.to_dict()).encode(),
        "ssa.execution.json": json.dumps(ssa_spec.to_dict()).encode(),
    }
    for filename, raw in sources.items():
        (output / filename).write_bytes(raw)
    ode = run_p05_ode(design, experiment, fir, ode_spec)
    stochastic = ssa.run_experiment_json(
        sources["design.json"],
        sources["experiment.json"],
        sources["ssa.execution.json"],
        fir_raw=envelope,
    )
    for name_prefix, record in (("ode", ode), ("ssa", stochastic)):
        (output / f"{name_prefix}.manifest.json").write_bytes(record.manifest_bytes)
        if record.result_bytes is not None:
            (output / f"{name_prefix}.result.json").write_bytes(record.result_bytes)
    assert (
        read_p05_ode_run_record(
            ode.manifest_bytes,
            ode.result_bytes,
            design=design,
            experiment=experiment,
            fir=fir,
            spec=ode_spec,
        )
        == ode
    )
    assert (
        ssa.read_run_record(
            stochastic.manifest_bytes,
            stochastic.result_bytes,
            design=design,
            experiment=experiment,
            fir=fir,
            spec=ssa_spec,
        )
        == stochastic
    )
    assert (
        ode.manifest["fir"]["digest"] == stochastic.manifest["fir_digest"] == fir.digest
    )
    assert ode.manifest["sources"] == stochastic.manifest["sources"] == fir.sources
    result = stochastic.result
    assert result is not None and len(result["replicates"]) == ssa_spec.replicate_count
    observed = ode.result
    numerical = packet["compare"](observed, reference, matrix["error_bound"])
    with (output / "first_moments.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        rows = csv.writer(stream, lineterminator="\n")
        rows.writerow(
            (
                "time_s",
                "state",
                "analytical_mean",
                "ode_count",
                "ssa_mean",
                "ssa_variance",
                "ssa_mean_standard_error",
            )
        )
        for i, time in enumerate(grid):
            for column, state in enumerate(observed["state_ids"]):
                counts = [row["counts"][i][column] for row in result["replicates"]]
                variance = statistics.variance(counts)
                rows.writerow(
                    (
                        time,
                        state,
                        reference["rows"][i]["counts"][column],
                        observed["counts"][i][column],
                        statistics.mean(counts),
                        variance,
                        math.sqrt(variance / len(counts)),
                    )
                )
    (output / "report.json").write_text(
        json.dumps(
            {
                "status": "PASS",
                "case": name,
                "fir_digest": fir.digest,
                "sources": fir.sources,
                "ode_comparisons": numerical,
                "ssa_ensemble": "descriptive",
                "ode_rhs_evaluations": ode.manifest["rhs_evaluations"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.case, args.output)
