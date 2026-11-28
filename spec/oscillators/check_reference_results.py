"""Verify P10 projections against retained, byte-pinned P09 RK4 sample rows."""

import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path
from zipfile import ZipFile

from review_candidates import (
    HERE,
    audit_observable_copies,
    binary64,
    read,
    require,
    transport_json,
    validate,
)

EXAMPLES = HERE / "examples"
REFERENCES = EXAMPLES / "positive-time"
TIMES = (5, 10, 40_000, 80_000)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def sample_rows(trace):
    """Retain the original header, fields, decimal spellings and line endings."""
    stream = io.BytesIO(gzip.decompress(trace))
    header = stream.readline()
    selected = [line for line in stream if float(line.split(b",", 1)[0]) in TIMES]
    return header + b"".join(selected)


def compare_archive(archive, catalog):
    require(
        sha256(archive.read_bytes()) == catalog["source_artifact_sha256"],
        "published archive fingerprint mismatch",
    )
    with ZipFile(archive) as published:
        for case in catalog["cases"]:
            trace = published.read("independent-rk4/" + case["trace_file"])
            require(
                sha256(trace) == case["trace_sha256"],
                f"{case['template']}: published trace fingerprint mismatch",
            )
            require(
                sample_rows(trace) == (REFERENCES / case["sample_file"]).read_bytes(),
                f"{case['template']}: retained rows differ from the published archive",
            )


def check_result(template, raw):
    """Check the projected record and its observable copies without P09 values."""
    result = transport_json(raw)
    validate("ode-result", result)
    zero_grid = read(EXAMPLES / template / "zero-grid.result.json")
    sample_fields = {"times", "state_values", "observable_values"}
    require(
        {key: value for key, value in result.items() if key not in sample_fields}
        == {key: value for key, value in zero_grid.items() if key not in sample_fields},
        f"{template}: result metadata or FIR identity mismatch",
    )
    require(result["times"] == list(TIMES), f"{template}: unexpected sample grid")
    audit_observable_copies(result)
    return result


def check(reference, result_raw=None):
    template = reference["template"]
    if result_raw is None:
        result_raw = (REFERENCES / f"{template}.result.json").read_bytes()
    result = check_result(template, result_raw)
    profiles = [
        read(EXAMPLES / template / f"zero-grid.{language}.manifest.json")["backend"][
            "profile"
        ]
        for language in ("python", "julia")
    ]
    require(
        reference["comparison_profiles"] == profiles, f"{template}: profile mismatch"
    )
    mapping = reference["reference_state_by_fir_id"]
    require(set(mapping) == set(result["state_ids"]), "state mapping coverage mismatch")
    require(len(set(mapping.values())) == len(mapping), "duplicate reference state")
    samples = (REFERENCES / reference["sample_file"]).read_bytes()
    require(
        sha256(samples) == reference["sample_sha256"], "sample fingerprint mismatch"
    )
    rows = csv.DictReader(io.StringIO(samples.decode("ascii"), newline=""))
    require(
        len(rows.fieldnames or ()) == len(mapping) + 1
        and set(rows.fieldnames or ()) == {"# time_s", *mapping.values()},
        f"{template}: reference column mismatch",
    )
    selected = list(rows)
    require(
        [float(row["# time_s"]) for row in selected] == list(TIMES),
        f"{template}: incomplete or out-of-order reference time grid",
    )
    for time, actual, row in zip(TIMES, result["state_values"], selected, strict=True):
        expected = [float(row[mapping[role]]) for role in result["state_ids"]]
        require(
            binary64(actual) == binary64(expected),
            f"{template}: projected state values mismatch at {time} seconds",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    catalog = read(REFERENCES / "catalog.json")
    cases = catalog["cases"]
    require(
        [case["template"] for case in cases] == ["single-cell", "three-strain"],
        "expected both template reference records",
    )
    for reference in cases:
        check(reference)
    if args.archive:
        compare_archive(args.archive, catalog)
    print("PASS: P10 state projections match byte-pinned P09 sample rows")
    if args.archive:
        print("PASS: retained rows match the pinned full P09 archive")


if __name__ == "__main__":
    main()
