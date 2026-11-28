"""Check four illustrative positive-time settings and their exact P09 links."""

import argparse
import json
from pathlib import Path

import check_reference_results as reference
from review_candidates import audit_output_link, read, require, transport_json, validate

PROTOCOL = reference.HERE.parents[1] / "conformance/oscillators/cases.json"


def records():
    catalog = read(reference.REFERENCES / "catalog.json")
    protocol = read(PROTOCOL)["protocol"]
    for case in catalog["cases"]:
        template = case["template"]
        raw = (reference.REFERENCES / f"{template}.result.json").read_bytes()
        for language in ("python", "julia"):
            zero = read(
                reference.EXAMPLES / template / f"zero-grid.{language}.manifest.json"
            )
            manifest = {
                field: zero[field] for field in ("schema_version", "sources", "fir")
            }
            manifest.update(
                kind="P10RunManifestIllustration",
                execution={
                    "profile": "ode",
                    "time_grid": list(reference.TIMES),
                    "rtol": protocol["rtol"],
                    "atol": protocol["atol"],
                    "max_step": protocol["max_step_s"],
                    "max_nfev": protocol["max_nfev"],
                },
                output={**zero["output"], "sha256": reference.sha256(raw)},
                backend={key: zero["backend"][key] for key in ("profile", "solver")},
                runtime_observations=None,
                reference={
                    **{
                        key: catalog[key]
                        for key in ("source_revision", "source_artifact_sha256")
                    },
                    **{
                        key: case[key]
                        for key in ("trace_file", "trace_sha256", "sample_sha256")
                    },
                },
            )
            if language == "julia":
                manifest["backend"]["solver"]["options"]["save_start"] = False
            yield f"{template}.{language}.illustration.json", manifest, raw


def check_record(name, manifest_raw, result_raw):
    manifest = transport_json(manifest_raw)
    validate("run-manifest-illustration", manifest)
    template = name.split(".", 1)[0]
    result = reference.check_result(template, result_raw)
    audit_output_link(manifest, result, result_raw)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=False)
    for name, expected, raw in records():
        if args.output_dir:
            (args.output_dir / name).write_text(json.dumps(expected, indent=2) + "\n")
        else:
            actual = check_record(name, (reference.REFERENCES / name).read_bytes(), raw)
            require(
                actual == expected,
                f"{name}: differs from baseline settings or provenance",
            )
    if args.output_dir is None:
        print(
            "PASS: four P10 manifest illustrations match baseline settings and P09 provenance"
        )


if __name__ == "__main__":
    main()
