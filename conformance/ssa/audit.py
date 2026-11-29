"""Audit P05 arithmetic and protocol fixtures without a trajectory executor."""

import hashlib
import json
import unittest
from decimal import Decimal, localcontext
from fractions import Fraction
from math import exp, log, sqrt

from reference import HERE, law

MASK = (1 << 32) - 1


def philox_vector(counter, key):
    """Small known-answer witness for the published Philox primitive."""
    a, b, c, d = counter
    k0, k1 = key
    for _ in range(10):
        left = 0xD2511F53 * a
        right = 0xCD9E8D57 * c
        a, b, c, d = (
            (right >> 32) ^ b ^ k0,
            right & MASK,
            (left >> 32) ^ d ^ k1,
            left & MASK,
        )
        k0, k1 = (k0 + 0x9E3779B9) & MASK, (k1 + 0xBB67AE85) & MASK
    return [a, b, c, d]


def midpoint(value):
    return ((value >> 12) + 0.5) * 2**-52


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def words(values):
    return [int(word, 16) for word in values]


def decide_boundary(case):
    """Evaluate one scripted boundary without advancing a stochastic clock."""
    now, sample, horizon = (case[name] for name in ("now", "sample", "horizon"))
    candidate = case.get("candidate")
    wait_draws = int(candidate is not None)
    addition = case.get("addition", float("inf"))
    event = candidate if candidate is not None else float("inf")
    if candidate is not None and candidate <= now:
        return "numerical-arithmetic", wait_draws, 0
    suffix = "-stop" if sample == horizon else ""
    if sample < min(event, addition):
        action = (
            "sample-keep"
            if sample < horizon and candidate is not None
            else "sample" + suffix
        )
        return action, wait_draws, 0
    if sample == addition and addition <= event:
        return "add-sample" + suffix, wait_draws, 0
    if sample == event and event < addition:
        if case.get("budget", 1) == 0:
            return "resource-exhaustion", wait_draws, 0
        return "react-sample" + suffix, wait_draws, 1
    raise ValueError("fixture must cover one observation boundary")


def cdf_distance(left, right):
    difference, maximum = Decimal(0), Decimal(0)
    for i in range(max(len(left), len(right))):
        difference += left[i] if i < len(left) else 0
        difference -= right[i] if i < len(right) else 0
        maximum = max(maximum, abs(difference))
    return maximum


class Audit(unittest.TestCase):
    def test_random123_and_domain_streams(self):
        vectors = load("rng-vectors.json")
        for row in vectors["published"] + vectors["streams"]:
            with self.subTest(row=row):
                expected = words(row["words"])
                self.assertEqual(
                    philox_vector(words(row["counter"]), words(row["key"])), expected
                )
                if "seed" not in row:
                    continue
                material = (
                    b"fenix.p05.philox4x32-10.v1\0"
                    + row["backend"].encode("ascii")
                    + b"\0"
                )
                key = hashlib.sha256(material + bytes.fromhex(row["seed"])).digest()
                self.assertEqual(
                    [int.from_bytes(key[n : n + 4], "little") for n in (0, 4)],
                    words(row["key"]),
                )
                self.assertEqual(
                    [
                        half
                        for i in (row["block"], row["replicate"])
                        for half in (i & MASK, i >> 32)
                    ],
                    words(row["counter"]),
                )
                actual = [
                    midpoint((expected[i] << 32) + expected[i + 1]).hex()
                    for i in (0, 2)
                ]
                self.assertEqual(actual, row["uniform"])
        self.assertEqual(midpoint(0), 2**-53)
        self.assertEqual(midpoint(2**64 - 1), 1 - 2**-53)

    def test_exact_selection(self):
        for case in load("controls.json")["selection"]:
            with self.subTest(case=case["id"]):
                terms = [
                    Fraction(float.fromhex(value))
                    if isinstance(value, str)
                    else Fraction(value)
                    for value in case["rates"]
                ]
                threshold = sum(terms) * Fraction(float.fromhex(case["uniform"]))
                cumulative = Fraction()
                for index, term in enumerate(terms):
                    cumulative += term
                    if cumulative > threshold:
                        self.assertEqual(index, case["index"])
                        self.assertGreater(term, 0)
                        break
                else:
                    self.fail("the threshold must select a channel")

    def test_boundary_witnesses(self):
        for case in load("controls.json")["boundary"]:
            with self.subTest(case=case["id"]):
                self.assertEqual(
                    decide_boundary(case),
                    (case["action"], case["wait_draws"], case["select_draws"]),
                )

    def test_prespecified_design_and_wrong_laws(self):
        cases = {row["id"]: row for row in load("cases.json")["cases"]}
        family = 2 * sum(len(case["marginals"]) for case in cases.values())
        self.assertEqual(family, 22)
        n = 32768
        exact_margin = 0.03 - sqrt(log(2 * family / 0.01) / (2 * n))
        margin = exact_margin - 2e-25
        self.assertLess(2 * family * exp(-2 * n * margin**2), 6e-9)
        self.assertLess(2 * family * exp(-2 * n * (margin - 0.005) ** 2), 0.000206)
        self.assertLess(2 * exp(-2 * n * (0.04 - exact_margin) ** 2), 3e-13)
        with localcontext() as context:
            context.prec = 80
            for name, time in (("birth", 2), ("death", 1), ("addition", 1)):
                case = cases[name]
                expected = law(case, Decimal(time))[0]
                if name == "addition":
                    wrong = {
                        key: value for key, value in case.items() if key != "addition"
                    }
                else:
                    (channel,) = case["channels"]
                    wrong = case | {
                        "channels": [
                            channel
                            | {"rate": Decimal(channel["rate"]) * Decimal("1.1")}
                        ]
                    }
                self.assertGreater(
                    cdf_distance(expected, law(wrong, Decimal(time))[0]),
                    Decimal("0.04"),
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
