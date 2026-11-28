"""Combine independent witness checks and installed reader receipts for P10 review."""

import argparse
import hashlib
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parent / "catalog/catalog.json"


def observation(
    checker, outcome, *, category=None, keyword=None, instance=None, condition=None
):
    return {
        "checker": checker,
        "outcome": outcome,
        "category": category,
        "schema_keyword": keyword,
        "instance_pointer": instance,
        "condition": condition,
    }


def legacy_observation(row, receipt):
    path = (CATALOG.parent / row["input"]).resolve()
    (observed,) = [
        entry
        for entry in receipt["rejections"]
        if (entry["profile"], entry["template"], entry["input"])
        == (row["profile"], path.parent.name, path.name)
    ]
    return observation(
        f"installed {row['runtime']} {row['profile']} reader",
        "rejected",
        category=observed["category"],
        instance=observed["path"],
        condition=observed["diagnostic"],
    )


def report(wire, study, legacy):
    raw = CATALOG.read_bytes()
    rows = []
    for row in json.loads(raw)["cases"]:
        expected = row["expected"]
        if expected["outcome"] != "reject":
            continue
        stage = expected["stage"]
        proposed = None
        if stage == "installed_legacy":
            observed = [legacy_observation(row, legacy[row["runtime"]])]
        elif stage == "study":
            condition = study.pop(row["id"])
            observed = [
                observation(
                    "SciPy strict-study control",
                    "condition_verified",
                    condition=condition["condition"],
                )
                | {"study_coordinates": condition}
            ]
        else:
            observed = wire.pop(row["id"])
        if stage != "installed_legacy":
            proposed = {
                "category": expected["category"],
                "instance_pointer": expected["pointer"],
                "native_status": "pending",
            }
        rows.append(
            {
                "id": row["id"],
                "input_sha256": row["sha256"],
                "stage": stage,
                "proposed_native_p10": proposed,
                "observed": observed,
            }
        )
    if wire or study or len(rows) != 39:
        raise ValueError("incorrect rejection witness coverage")
    return {
        "catalog_sha256": hashlib.sha256(raw).hexdigest(),
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wire", "study", "python", "julia", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    wire, study, python, julia = [
        json.loads(path.read_bytes())
        for path in (args.wire, args.study, args.python, args.julia)
    ]
    with args.output.open("x") as stream:
        json.dump(
            report(wire, study, {"Python": python, "Julia": julia}), stream, indent=2
        )
        stream.write("\n")


if __name__ == "__main__":
    main()
