"""Evaluate the proposed SSA marginal laws independently of any simulator."""

import argparse
import json
from decimal import Decimal, localcontext
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
CUTOFF = 64


def binomial(count, survival):
    return [
        comb(count, alive) * survival**alive * (1 - survival) ** (count - alive)
        if 0 < survival < 1
        else Decimal(alive == count * survival)
        for alive in range(count + 1)
    ]


def poisson(mean):
    terms = [(-mean).exp()]
    for index in range(1, CUTOFF + 1):
        terms.append(terms[-1] * mean / index)
    # The ratio of successive terms beyond p65 is at most mean / 66.
    tail_bound = terms[-1] * mean / 65 / (1 - mean / 66)
    return terms, tail_bound


def convolve(left, right):
    terms = [Decimal(0)] * (len(left) + len(right) - 1)
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            terms[i + j] += a * b
    return terms


def law(case, time):
    initial = case["initial"]["x"]
    channels = case["channels"]
    immigration = sum(
        (Decimal(c["rate"]) for c in channels if c["from"] is None), Decimal(0)
    )
    loss = sum((Decimal(c["rate"]) for c in channels if c["from"] == "x"), Decimal(0))
    survival = (-loss * time).exp()
    cohorts = [(initial, survival)]
    addition = case.get("addition")
    if addition and time >= addition["time"]:
        cohorts.append((addition["count"], (-loss * (time - addition["time"])).exp()))
    arrival_mean = immigration * (1 - survival) / loss if loss else immigration * time
    terms = [Decimal(1)]
    for count, probability in cohorts:
        terms = convolve(terms, binomial(count, probability))
    tail_bound = Decimal(0)
    if arrival_mean:
        arrivals, tail_bound = poisson(arrival_mean)
        terms = convolve(terms, arrivals)
    mean = arrival_mean + sum(n * p for n, p in cohorts)
    variance = arrival_mean + sum(n * p * (1 - p) for n, p in cohorts)
    return terms, mean, variance, tail_bound


def evaluate(cases, precision):
    with localcontext() as context:
        context.prec = precision
        rows = []
        for case in cases:
            for time in case["observation_times"]:
                terms, mean, variance, tail_bound = law(case, Decimal(time))
                if abs(1 - sum(terms) - tail_bound / 2) > tail_bound / 2 + Decimal(
                    "1e-70"
                ):
                    raise ValueError(f"{case['id']} mass outside the tail enclosure")
                if tail_bound >= Decimal("1e-25"):
                    raise ValueError(
                        f"{case['id']} tail exceeds the declared allowance"
                    )
                rows.append(
                    {
                        "case": case["id"],
                        "time": time,
                        "mean": format(mean, ".45f"),
                        "variance": format(variance, ".45f"),
                        "pmf": [format(term, ".45f") for term in terms],
                        "tail_bound": format(tail_bound, ".15e"),
                    }
                )
        return rows


def competition_law(case, time):
    """Factor the joint law into survival and conditional product allocation."""
    n = case["initial"]["x"]
    rate_y, rate_z = (Decimal(channel["rate"]) for channel in case["channels"])
    total_rate = rate_y + rate_z
    survival = (-total_rate * Decimal(time)).exp()
    to_y = rate_y / total_rate
    survivors = binomial(n, survival)
    return [
        (x, y, n - x - y, mass * allocation)
        for x, mass in enumerate(survivors)
        for y, allocation in enumerate(binomial(n - x, to_y))
    ]


def competition_reference(case, precision):
    with localcontext() as context:
        context.prec = precision
        rows = []
        for time in case["observation_times"]:
            law = competition_law(case, time)
            if abs(1 - sum(p for _, _, _, p in law)) > Decimal("1e-70"):
                raise ValueError("competing conversion mass differs from one")
            marginals = []
            for col, state in enumerate(("x", "y", "z")):
                mean = sum(row[col] * row[3] for row in law)
                variance = sum((row[col] - mean) ** 2 * row[3] for row in law)
                marginals.append(
                    {
                        "state": state,
                        "mean": format(mean, ".45f"),
                        "variance": format(variance, ".45f"),
                    }
                )
            rows.append(
                {
                    "time": time,
                    "moments": marginals,
                    "joint": [[x, y, z, format(p, ".45f")] for x, y, z, p in law],
                }
            )
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidate", type=Path, help="write proposed expectations to a new file"
    )
    args = parser.parse_args()
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    low, high = (evaluate(cases, precision) for precision in (80, 160))
    if low != high:
        raise SystemExit("FAIL: Decimal precision refinement changed the expectations")
    if args.candidate:
        with args.candidate.open("x", encoding="utf-8") as output:
            json.dump(high, output, indent=2)
            output.write("\n")
    elif high != json.loads((HERE / "marginals.json").read_text(encoding="utf-8")):
        raise SystemExit("FAIL: pinned expectations differ")
    print(f"PASS: {len(high)} analytic rows at 80 and 160 digits")
    case = json.loads((HERE / "competition.json").read_text(encoding="utf-8"))
    expected = json.loads(
        (HERE / "competition-reference.json").read_text(encoding="utf-8")
    )
    for precision in (80, 160):
        if competition_reference(case, precision) != expected:
            raise SystemExit("FAIL: pinned competing-conversion reference differs")
    print(f"PASS: {len(expected)} competing-conversion grids at 80 and 160 digits")


if __name__ == "__main__":
    main()
