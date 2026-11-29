"""Run one ratified P10 example through the installed Python API."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from fenix.oscillators import (
    Design,
    Experiment,
    ODEExecutionSpec,
    RunRecord,
    compile_experiment,
    run_experiment,
)


def apply_control(
    design_content: dict[str, Any], experiment_content: dict[str, Any], control: str
) -> None:
    if control == "primary":
        return

    roles = {row["id"]: row["role"] for row in design_content["parameters"]}
    if control == "low-gain":
        for assignment in experiment_content["parameters"]:
            if roles[assignment["parameter"]] in {"n1", "n2", "n3"}:
                assignment["value"] = 1
        return

    for assignment in experiment_content["parameters"]:
        if roles[assignment["parameter"]] == "sigma3":
            assignment["value"] = 0.0

    signal_roles = {"a13", "a23", "a33", "e3"}
    signal_endpoints = {
        (owner["id"], species["id"], port["id"])
        for owner in design_content["owners"]
        for species in owner["species"]
        if species["role"] in signal_roles
        for port in species["ports"]
        if port["kind"] == "molecular_count"
    }
    for assignment in experiment_content["initial_counts"]:
        target = assignment["target"]
        if (target["owner"], target["species"], target["port"]) in signal_endpoints:
            assignment["value"] = 0.0


def run_example(template: str) -> None:
    root = Path(__file__).resolve().parents[4]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory")
    parser.add_argument(
        "--source-dir", type=Path, default=root / "spec/oscillators/examples" / template
    )
    controls = ("primary", "low-gain")
    if template == "three-strain":
        controls += ("broken-communication",)
    parser.add_argument("--control", choices=controls, default="primary")
    parser.add_argument("--method", choices=("DOP853", "Radau"), default="DOP853")
    parser.add_argument(
        "--end-seconds",
        type=int,
        default=80000,
        metavar="SECONDS",
        help="positive multiple of 5 through 80000",
    )
    args = parser.parse_args()
    if args.end_seconds not in range(5, 80001, 5):
        parser.error("--end-seconds must be a positive multiple of 5 through 80000")

    # Use the accepted authoring declarations and commit independent snapshots.
    design_content = json.loads((args.source_dir / "design.json").read_bytes())[
        "content"
    ]
    design = Design.from_content(design_content, metadata={"name": template})
    experiment_content = json.loads((args.source_dir / "experiment.json").read_bytes())[
        "content"
    ]
    apply_control(design_content, experiment_content, args.control)
    experiment_content["design"] = design.reference
    experiment = Experiment.from_content(experiment_content, design=design)
    spec = ODEExecutionSpec(
        time_grid=tuple(float(t) for t in range(0, args.end_seconds + 1, 5)),
        method=args.method,
        rtol=1e-8,
        atol=1e-9,
        max_step=5.0,
        max_nfev=2_000_000,
    )
    fir = compile_experiment(experiment)
    captured = run_experiment(experiment, spec)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "design.json").write_bytes(design.to_bytes())
    (args.output / "experiment.json").write_bytes(experiment.to_bytes())
    (args.output / "fir.json").write_bytes(fir.to_bytes())
    (args.output / "result.json").write_bytes(captured.result_bytes)
    (args.output / "manifest.json").write_bytes(captured.manifest_bytes)

    design = Design.from_json((args.output / "design.json").read_bytes())
    experiment = Experiment.from_json(
        (args.output / "experiment.json").read_bytes(), design=design
    )
    verified = RunRecord.from_json(
        (args.output / "result.json").read_bytes(),
        (args.output / "manifest.json").read_bytes(),
        experiment=experiment,
        expected_manifest_sha256=hashlib.sha256(captured.manifest_bytes).hexdigest(),
    )
    result = verified.result.to_dict()
    with (args.output / "trajectory.csv").open(
        "x", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_s", *result["state_ids"]])
        writer.writerows(
            (time, *values)
            for time, values in zip(
                result["times"], result["state_values"], strict=True
            )
        )
