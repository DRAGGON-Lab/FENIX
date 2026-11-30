"""Evaluate the proposed P05 affine matrix without either native implementation."""

from __future__ import annotations

import argparse
import hashlib
import json
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

PACKET = Path(__file__).resolve().parent
ROOT = PACKET.parents[1]
PLACES = Decimal("1e-45")


def survival_fraction(exponent: Fraction) -> Fraction:
    # Approximate exp(+exponent) by a positive Taylor sum, then invert.
    # With 128 terms and exponent <= 2 the omitted tail is below 1e-178.
    assert 0 <= exponent <= 2
    term = total = Fraction(1)
    for order in range(1, 129):
        term *= exponent / order
        total += term
    return 1 / total


def as_decimal(number: Fraction) -> Decimal:
    return Decimal(number.numerator) / Decimal(number.denominator)


def closed_form(case, time, lift, survival):
    start = {state: lift(Fraction(count)) for state, count in case["initial"].items()}
    rate = {
        name: lift(Fraction(float.fromhex(word)))
        for name, word in case["rates"].items()
    }
    t = lift(Fraction(float.fromhex(time)))
    law = case["law"]
    if law == "birth":
        return {"x": start["x"] + rate["birth"] * t}
    if law == "immigration-death":
        loss = rate["death"]
        if loss == 0:
            return {"x": start["x"] + rate["birth"] * t}
        remaining = survival(loss * t)
        return {"x": start["x"] * remaining + rate["birth"] / loss * (1 - remaining)}
    if law == "conversion":
        x = start["x"] * survival(rate["x_to_y"] * t)
        return {"x": x, "y": start["y"] + start["x"] - x}
    if law == "competing-conversion":
        a, b = rate["x_to_y"], rate["x_to_z"]
        total = a + b
        if total == 0:
            return start
        x = start["x"] * survival(total * t)
        converted = start["x"] - x
        return {
            "x": x,
            "y": start["y"] + converted * a / total,
            "z": start["z"] + converted * b / total,
        }
    raise ValueError(f"unknown case law {law}")


def expected(case, time):
    with localcontext() as ctx:
        ctx.prec = 100
        decimal = closed_form(case, time, as_decimal, lambda z: (-z).exp())
        rational = closed_form(case, time, Fraction, survival_fraction)
        a = {state: str(value.quantize(PLACES)) for state, value in decimal.items()}
        b = {
            state: str(as_decimal(value).quantize(PLACES))
            for state, value in rational.items()
        }
    if a != b:
        raise ValueError(f"reference evaluators disagree for {case['id']} at {time}")
    return a


def verify_witness(matrix):
    witness = matrix["shared_witness"]
    raw = (ROOT / witness["path"]).read_bytes()
    record = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() == witness["sha256"]
    identity = (ROOT / witness["identity_bytes_path"]).read_bytes()
    assert hashlib.sha256(identity).hexdigest() == witness["fir_digest"]
    assert record["manifest"]["fir_digest"] == witness["fir_digest"]
    assert record["design"]["digest"] == witness["design_digest"]
    assert record["experiment"]["digest"] == witness["experiment_digest"]
    assert record["fir"]["model"] == json.loads(identity)["model"]
    assert record["fir"]["provenance"] == record["manifest"]["sources"]
    birth = next(
        c for c in matrix["cases"] if c["id"] == witness["positive_horizon_case"]
    )
    assert birth["law"] == "birth" and float.fromhex(birth["grid"][-1]) > 0
    model = record["fir"]["model"]
    state, parameter = model["states"][0], model["parameters"][0]
    assert birth["initial"] == {state["id"]: state["initial_count"]}
    assert float.fromhex(birth["rates"]["birth"]) == parameter["value"]
    assert birth["observables"] == {o["id"]: o["state"] for o in model["observables"]}
    assert (
        witness["ssa"]["root_seed"]
        == hashlib.sha256(
            b"fenix.p05.conformance.seed.v1\0" + birth["id"].encode("ascii")
        ).hexdigest()[:32]
    )


def evaluate(matrix):
    results = []
    for case in matrix["cases"]:
        state_ids = sorted(case["initial"])
        observable_ids = sorted(case["observables"])
        rows = []
        for time in case["grid"]:
            states = expected(case, time)
            rows.append(
                {
                    "time": time,
                    "counts": [states[s] for s in state_ids],
                    "observables": [
                        states[case["observables"][o]] for o in observable_ids
                    ],
                }
            )
        results.append(
            {
                "id": case["id"],
                "state_ids": state_ids,
                "observable_ids": observable_ids,
                "rows": rows,
            }
        )
    if len(results) != 7 or sum(len(r["rows"]) for r in results) != 17:
        raise ValueError("unexpected affine matrix coverage")
    return {"protocol": matrix["protocol"], "decimal_places": 45, "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-candidate", type=Path, help="create a new candidate file"
    )
    args = parser.parse_args()
    matrix = json.loads((PACKET / "matrix.json").read_bytes())
    verify_witness(matrix)
    encoded = json.dumps(evaluate(matrix), indent=2) + "\n"
    if args.write_candidate:
        with args.write_candidate.open("x", encoding="utf-8") as out:
            out.write(encoded)
    elif encoded.encode("utf-8") != (PACKET / "expected.json").read_bytes():
        raise ValueError(
            "pinned affine expected values differ from the analytical evaluations"
        )
    print(
        "PASS: seven affine cases and 17 time rows checked with Decimal and rational arithmetic"
    )


if __name__ == "__main__":
    main()
