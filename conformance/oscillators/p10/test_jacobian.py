"""Controls for the proposed independent Jacobian comparator."""

import copy
import unittest
from decimal import Decimal

from jacobian import ABSOLUTE, RELATIVE, compare


class JacobianControls(unittest.TestCase):
    ids = ["m1", "p1"]
    reference = [[Decimal(0), Decimal(2)], [Decimal(-1), Decimal(0)]]

    def record(self):
        return {
            "row_state_ids": self.ids.copy(),
            "column_state_ids": self.ids.copy(),
            "matrix": copy.deepcopy(self.reference),
        }

    def test_inclusive_bound_and_perturbations(self):
        for column in (0, 1):
            with self.subTest(column=column):
                expected = self.reference[0][column]
                bound = ABSOLUTE + RELATIVE * abs(expected)
                record = self.record()
                record["matrix"][0][column] += bound
                result = compare(self.ids, self.reference, record)
                self.assertEqual(result["status"], "PASS")
                self.assertEqual(Decimal(result["worst_entry"]["error_to_bound"]), 1)
                record["matrix"][0][column] += Decimal("1e-25")
                result = compare(self.ids, self.reference, record)
                self.assertEqual(result["status"], "FAIL")
                self.assertEqual(result["worst_entry"]["row_state_id"], "m1")
                self.assertEqual(
                    result["worst_entry"]["column_state_id"], self.ids[column]
                )

    def test_axes_are_aligned_by_id(self):
        record = self.record()
        record["row_state_ids"].reverse()
        record["matrix"].reverse()
        record["column_state_ids"].reverse()
        for row in record["matrix"]:
            row.reverse()
        self.assertEqual(compare(self.ids, self.reference, record)["status"], "PASS")
        record["column_state_ids"].reverse()
        self.assertEqual(compare(self.ids, self.reference, record)["status"], "FAIL")
        for axis in ("row", "column"):
            for labels in (["p1", "p1"], ["m1", "x"]):
                with self.subTest(axis=axis, labels=labels):
                    record = self.record()
                    record[f"{axis}_state_ids"] = labels
                    with self.assertRaisesRegex(ValueError, f"{axis} state IDs"):
                        compare(self.ids, self.reference, record)

    def test_invalid_shape_and_nonfinite_entries(self):
        for matrix in (None, [], [1, 2], [[0, 2], [-1]], [[0, 2], [-1, 0], [0, 0]]):
            record = self.record()
            record["matrix"] = matrix
            with self.assertRaisesRegex(ValueError, "shape"):
                compare(self.ids, self.reference, record)
        for invalid in (float("nan"), float("inf"), float("-inf")):
            record = self.record()
            record["matrix"][0][0] = invalid
            with self.assertRaisesRegex(ValueError, "nonfinite"):
                compare(self.ids, self.reference, record)
