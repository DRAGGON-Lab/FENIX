"""Compare illustrative P10 result records to the published P09 RK4 traces."""

import argparse
import csv
import gzip
import hashlib
from pathlib import Path

from review_candidates import HERE, read, require, validate

EXAMPLES = HERE / "examples"
REFERENCES = EXAMPLES / "positive-time"


def check(reference, trace_directory):
    template = reference["template"]
    result = read(REFERENCES / f"{template}.result.json")
    zero_grid = read(EXAMPLES / template / "zero-grid.result.json")
    validate("ode-result", result)
    sample_fields = {"times", "state_values", "observable_values"}
    require(
        {key: value for key, value in result.items() if key not in sample_fields}
        == {key: value for key, value in zero_grid.items() if key not in sample_fields},
        f"{template}: result metadata or FIR identity mismatch",
    )
    require(
        result["times"]
        and result["times"] == sorted(set(result["times"]))
        and result["times"][0] > 0,
        f"{template}: expected a strictly increasing positive time grid",
    )
    profile_names = [
        read(EXAMPLES / template / f"zero-grid.{language}.manifest.json")["backend"][
            "profile"
        ]
        for language in ("python", "julia")
    ]
    require(reference["comparison_profiles"] == profile_names, "profile mismatch")
    mapping = reference["reference_state_by_fir_id"]
    require(set(mapping) == set(result["state_ids"]), "state mapping coverage mismatch")
    require(len(set(mapping.values())) == len(mapping), "duplicate reference state")
    if trace_directory is None:
        state_rows = result["state_values"]
    else:
        trace = trace_directory / reference["trace_file"]
        require(
            hashlib.sha256(trace.read_bytes()).hexdigest() == reference["trace_sha256"],
            f"{template}: published trace fingerprint mismatch",
        )
        with gzip.open(trace, "rt", encoding="utf-8", newline="") as stream:
            rows = csv.DictReader(stream)
            require(
                set(rows.fieldnames or ()) == {"# time_s", *mapping.values()},
                f"{template}: reference column mismatch",
            )
            times = set(result["times"])
            states = {
                float(row["# time_s"]): [
                    float(row[mapping[role]]) for role in result["state_ids"]
                ]
                for row in rows
                if float(row["# time_s"]) in times
            }
        require(set(states) == times, f"{template}: incomplete reference time grid")
        state_rows = [states[time] for time in result["times"]]
    require(
        len(state_rows) == len(result["times"])
        and result["state_values"] == state_rows,
        f"{template}: projected state values mismatch",
    )
    indices = [
        result["state_ids"].index(role) for role in result["observable_state_ids"]
    ]
    require(
        result["observable_values"]
        == [[row[index] for index in indices] for row in state_rows],
        f"{template}: observable copies mismatch",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-directory", type=Path)
    args = parser.parse_args()
    catalog = read(REFERENCES / "catalog.json")
    cases = catalog["cases"]
    require(
        [case["template"] for case in cases] == ["single-cell", "three-strain"],
        "expected both template reference records",
    )
    for reference in cases:
        check(reference, args.trace_directory)
    checked = "published traces" if args.trace_directory else "literal records"
    print(f"PASS: illustrative P10 reference results checked against {checked}")


if __name__ == "__main__":
    main()
