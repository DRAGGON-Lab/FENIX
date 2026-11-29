"""Project pinned P09 cases onto the reviewed P10 source roles."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "spec/oscillators"
sys.path[:0] = [str(SPEC), str(ROOT / "conformance/oscillators/p10")]

from equation_audit import PROBES_SHA256, community, pinned, quantities
from strict import inputs, write_json


def source_contents(case):
    template = "three-strain" if community(case) else "single-cell"
    examples = SPEC / "examples" / template
    design, experiment = (
        json.loads((examples / f"{kind}.json").read_bytes())["content"]
        for kind in ("design", "experiment")
    )
    parameters, volumes, populations, initial = quantities(case)
    owner_roles = {}
    state_roles = {}
    for owner in design["owners"]:
        owner_roles[owner["id"]] = owner["role"]
        owner["volume"]["value"] = volumes[owner["role"]]
        for species in owner["species"]:
            state_roles[owner["id"], species["id"]] = species["role"]
    parameter_roles = {row["id"]: row["role"] for row in design["parameters"]}
    for row in experiment["parameters"]:
        row["value"] = parameters[parameter_roles[row["parameter"]]]
    for row in experiment["populations"]:
        row["value"] = populations[owner_roles[row["owner"]]]
    for row in experiment["initial_counts"]:
        target = row["target"]
        row["value"] = initial[state_roles[target["owner"], target["species"]]]
    return {"design": design, "experiment": experiment, "initial": initial}


def projections(plan):
    probes = pinned(SPEC / "equation-probes.json", PROBES_SHA256)["cases"]
    cases = {row["case"]["id"]: row["case"] for row in plan["runs"]}
    return {
        "runs": {name: source_contents(case) for name, case in cases.items()},
        "probes": {case["id"]: source_contents(case) for case in probes},
    }


def prepare(output):
    output.mkdir(parents=True, exist_ok=False)
    plan = inputs()
    write_json(output / "inputs.json", plan)
    write_json(output / "source-contents.json", projections(plan))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    prepare(parser.parse_args().output)
