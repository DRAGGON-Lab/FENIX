"""Run one ratified P10 example through the installed Python API."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from fenix.oscillators import (
    Design,
    Experiment,
    ODEExecutionSpec,
    RunRecord,
    run_experiment,
)


def run_example(template: str) -> None:
    root = Path(__file__).resolve().parents[4]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory")
    parser.add_argument(
        "--source-dir", type=Path, default=root / "spec/oscillators/examples" / template
    )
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
    captured = run_experiment(experiment, spec)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "design.json").write_bytes(design.to_bytes())
    (args.output / "experiment.json").write_bytes(experiment.to_bytes())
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
