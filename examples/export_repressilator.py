"""Export a committed single-cell P10 Design and Experiment to MicroSimulator."""

import argparse
import json
import math
import struct
from pathlib import Path
from typing import Any

from fenix.oscillators import Design, Experiment, compile_experiment

API_VERSION = "microsimulator.org/v1alpha1"
EXTENSION = "FENIX_p10_export"
TIME_STEP_S = 1 / 64
HORIZON_S = 40_000
MAX_FLOAT32 = float.fromhex("0x1.fffffep127")

type Expression = float | dict[str, Any]


def binary32(value: float, field: str) -> float:
    """Round a real as the engine does, rejecting nonfinite or lost values."""
    if not math.isfinite(value) or abs(value) > MAX_FLOAT32:
        raise ValueError(f"{field} is outside the finite binary32 range")
    rounded = float(struct.unpack(">f", struct.pack(">f", value))[0])
    if value != 0 and rounded == 0:
        raise ValueError(f"{field} rounds a nonzero value to zero in binary32")
    return rounded


def founder_geometry(volume_l: float) -> tuple[float, float, float]:
    radius = binary32(math.cbrt(volume_l * 1e15 / (6 * math.pi)), "founder radius")
    length = binary32(4 * radius, "founder centerline length")
    if radius <= 0 or length <= 0:
        raise ValueError("founder dimensions must be positive")
    # Check the native expression, including its intermediate binary32 products.
    ends = binary32(length + 2 * radius, "founder tip-to-tip length")
    area = binary32(binary32(math.pi, "pi") * radius, "founder volume intermediate")
    area = binary32(area * radius, "founder cross-sectional area")
    binary32(area * ends, "founder bookkeeping volume")
    return radius, length, math.pi * radius**2 * (length + 2 * radius)


def operation(name: str, *args: Expression) -> Expression:
    return {"op": name, "args": list(args)}


def concentration(value: float, volume: float, field: str) -> float:
    scaled = value / volume
    if value != 0 and scaled == 0:
        raise ValueError(f"{field} converts a nonzero value to zero")
    return binary32(scaled, field)


def hill(sensor: Expression, threshold: float, exponent: float) -> Expression:
    # Both Select operands are evaluated by the engine. Use one bounded ratio
    # whose denominator stays positive even when the sensor is zero.
    ratio = operation(
        "Divide",
        operation("Minimum", sensor, threshold),
        operation("Maximum", sensor, threshold),
    )
    power = operation("Power", ratio, exponent)
    numerator = operation(
        "Select", operation("LessEqual", sensor, threshold), 1.0, power
    )
    return operation("Divide", numerator, operation("Add", 1.0, power))


def export_repressilator(design_json: bytes, experiment_json: bytes) -> dict[str, Any]:
    design = Design.from_json(design_json)
    experiment = Experiment.from_json(experiment_json, design=design)
    fir = compile_experiment(experiment)
    data = fir.to_dict()
    model = data["model"]
    if model["template"] != "repressilator.single_cell.v1":
        raise ValueError("MicroSimulator export requires the P10 single-cell template")

    volume_l = float(model["geometry"]["cell"]["value"])
    radius, length, volume = founder_geometry(volume_l)
    provenance = data["provenance"]
    names = {
        item["fir_state"]: item["source_endpoint"]["species"]
        for item in provenance["symbol_map"]["states"]
    }
    parameters = {row["id"]: row for row in model["parameters"]}
    fluxes = {row["id"]: row["flux"] for row in model["reactions"]}

    def translate(node: dict[str, Any]) -> Expression:
        match node["op"]:
            case "state":
                return {"species": names[node["id"]]}
            case "parameter":
                label = node["id"]
                parameter = parameters[label]
                value = float(parameter["value"])
                if parameter["basis"] == "per_representative_cell":
                    return concentration(value, volume, label)
                return binary32(value, label)
            case "hill_repression":
                sensor = translate(node["sensor"]["left"])
                label = node["threshold"]["id"]
                # The threshold is in molecules/L. Form V/B first to avoid
                # overflowing an intermediate count when converting K.
                threshold = binary32(
                    float(parameters[label]["value"]) * (volume_l / volume), label
                )
                if threshold <= 0:
                    raise ValueError(f"{label} must stay positive after conversion")
                exponent = float(parameters[node["exponent"]["id"]]["value"])
                return hill(sensor, threshold, exponent)
            case "flux":
                return translate(fluxes[node["id"]])
            case "add" | "subtract" | "multiply":
                return operation(
                    node["op"].capitalize(),
                    translate(node["left"]),
                    translate(node["right"]),
                )
            case _:
                raise ValueError(f"unsupported P10 FIR operation {node['op']!r}")

    initial = [
        {
            "name": names[state["id"]],
            "value": concentration(float(state["initial"]), volume, state["id"]),
        }
        for state in model["states"]
    ]
    rates = [
        {"name": names[equation["state"]], "value": translate(equation["rhs"])}
        for equation in model["equations"]
    ]
    return {
        "apiVersion": API_VERSION,
        "kind": "Run",
        "metadata": {"name": "fenix-repressilator"},
        "spec": {
            "model": {
                "spec": {
                    "title": design.reference["id"],
                    "units": {"length": "um", "time": "s"},
                    "mechanics": {"enabled": False},
                    "strains": [
                        {
                            "name": provenance["symbol_map"]["owners"][0][
                                "source_owner"
                            ],
                            "radius": radius,
                            "expression": rates,
                            "founders": [
                                {"length": length, "fixed": True, "species": initial}
                            ],
                        }
                    ],
                    "extensions": {
                        EXTENSION: {
                            "version": 1,
                            "design": provenance["design"],
                            "experiment": provenance["experiment"],
                            "fir_digest": fir.digest,
                            "source_volume_l": volume_l,
                            "conversion_volume_um3": volume,
                            "state_to_species": names,
                            "observable_to_state": {
                                row["id"]: row["state"] for row in model["observables"]
                            },
                        }
                    },
                }
            },
            "seed": "0",
            "backend": {"type": "CPU"},
            "timeStep": TIME_STEP_S,
            "stop": {"steps": int(HORIZON_S / TIME_STEP_S)},
            "output": {"path": "repressilator.checkpoint.json"},
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        run = export_repressilator(
            args.design.read_bytes(), args.experiment.read_bytes()
        )
        payload = json.dumps(run, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        with args.output.open("x", encoding="utf-8") as destination:
            destination.write(payload)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Export failed: {error}\n")


if __name__ == "__main__":
    main()
