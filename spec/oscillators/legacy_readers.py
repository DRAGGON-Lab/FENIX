"""Exercise public M0 and P08 readers from an independently installed wheel."""

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path

import fenix
from fenix import community
from fenix.bioir import BioIRValidationError, DesignDocument, ExperimentDocument
from fenix.fir import FIRDocument, FIRValidationError
from fenix.results import ResultValidationError, RunRecord

HERE = Path(__file__).resolve().parent
SPEC = HERE.parent


def fixtures(profile):
    if profile == "M0":
        sources = SPEC / "bioir/proposals/examples"
        results = SPEC / "results/proposals/examples"
        return (
            sources / "design.json",
            sources / "experiment.json",
            SPEC / "fir/proposals/examples/production-decay.json",
            results / "zero-only.result.json",
            results / "zero-only.manifest.json",
        )
    folder = SPEC / "community/wire-candidates/threshold-n1"
    return tuple(
        folder / name
        for name in (
            "design.json",
            "experiment.json",
            "fir.json",
            "zero.result.json",
            "zero.python.manifest.json",
        )
    )


def exercise(profile):
    design, experiment, fir, result, manifest = [
        path.read_bytes() for path in fixtures(profile)
    ]
    if profile == "M0":
        load_design = DesignDocument.from_json
        source = load_design(design)

        def load_experiment(raw):
            return ExperimentDocument.from_json(raw, designs=(source,))

        scenario = load_experiment(experiment)

        def load_fir(raw):
            return FIRDocument.from_json(raw, design=source, experiment=scenario)

        def load_record(raw_result, raw_manifest):
            return RunRecord.from_json(raw_manifest, raw_result, experiment=scenario)

    else:
        load_design = community.Design.from_json
        source = load_design(design)

        def load_experiment(raw):
            return community.Experiment.from_json(raw, design=source)

        scenario = load_experiment(experiment)

        def load_fir(raw):
            return community.FIR.from_json(raw, experiment=scenario)

        def load_record(raw_result, raw_manifest):
            return community.RunRecord.from_json(
                raw_result, raw_manifest, experiment=scenario
            )

    load_fir(fir)
    load_record(result, manifest)
    for template in ("single-cell", "three-strain"):
        directory = HERE / "examples" / template
        projected = (directory / "zero-grid.result.json").read_bytes()
        companion = json.loads(manifest)
        companion["output"]["sha256"] = hashlib.sha256(projected).hexdigest()
        companion_text = json.dumps(companion)
        for filename, reader, error_type in (
            ("design.json", load_design, BioIRValidationError),
            ("experiment.json", load_experiment, BioIRValidationError),
            ("fir.json", load_fir, FIRValidationError),
            (
                "zero-grid.result.json",
                lambda raw, manifest=companion_text: load_record(raw, manifest),
                ResultValidationError,
            ),
            (
                "zero-grid.python.manifest.json",
                lambda raw: load_record(result, raw),
                ResultValidationError,
            ),
            (
                "zero-grid.julia.manifest.json",
                lambda raw: load_record(result, raw),
                ResultValidationError,
            ),
        ):
            if profile == "P08":
                error_type = community.CommunityValidationError
            try:
                reader((directory / filename).read_bytes())
            except error_type as error:
                yield {
                    "profile": profile,
                    "template": template,
                    "input": filename,
                    "diagnostic": type(error).__name__,
                    "category": error.category,
                    "path": error.path,
                }
            else:
                raise AssertionError(f"{profile} accepted {template}/{filename}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    installed = Path(fenix.__file__).resolve()
    if sys.prefix == sys.base_prefix or not installed.is_relative_to(Path(sys.prefix)):
        raise RuntimeError(
            f"expected a wheel installed in an isolated environment: {installed}"
        )
    rows = [row for profile in ("M0", "P08") for row in exercise(profile)]
    report = {
        "python": platform.python_version(),
        "package": str(installed),
        "rejections": rows,
    }
    raw = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as stream:
            stream.write(raw)
    print(raw, end="")


if __name__ == "__main__":
    main()
