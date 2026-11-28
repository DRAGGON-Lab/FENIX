"""Compare labelled Jacobians to the proposed P10 entrywise bound."""

from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from itertools import product

ABSOLUTE = Decimal("1e-14")
RELATIVE = Decimal("1e-12")


def exact(value):
    if isinstance(value, float):
        return Decimal.from_float(value)
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return Decimal(value)
    raise ValueError("invalid Jacobian entry")


def compare(state_ids, reference, actual):
    row_ids, column_ids = actual["row_state_ids"], actual["column_state_ids"]
    matrix = actual["matrix"]
    for axis, labels in (("row", row_ids), ("column", column_ids)):
        if (
            not isinstance(labels, (list, tuple))
            or len(labels) != len(state_ids)
            or not all(isinstance(label, str) for label in labels)
            or set(labels) != set(state_ids)
        ):
            raise ValueError(f"Jacobian {axis} state IDs differ")
    if (
        not isinstance(matrix, (list, tuple))
        or len(matrix) != len(row_ids)
        or any(
            not isinstance(row, (list, tuple)) or len(row) != len(column_ids)
            for row in matrix
        )
    ):
        raise ValueError("Jacobian matrix shape differs")
    rows = {label: i for i, label in enumerate(row_ids)}
    columns = {label: i for i, label in enumerate(column_ids)}

    worst = None
    max_error = Decimal(0)
    passed = True
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = 160, ROUND_HALF_EVEN
        for i, j in product(range(len(state_ids)), repeat=2):
            row, column = state_ids[i], state_ids[j]
            native = exact(matrix[rows[row]][columns[column]])
            expected = reference[i][j]
            if not native.is_finite() or not expected.is_finite():
                raise ValueError("nonfinite Jacobian entry")
            error = abs(native - expected)
            bound = ABSOLUTE + RELATIVE * abs(expected)
            ratio = error / bound
            passed &= error <= bound
            max_error = max(max_error, error)
            if worst is None or ratio > worst[0]:
                worst = (
                    ratio,
                    {
                        "row_state_id": row,
                        "column_state_id": column,
                        "observed": str(native),
                        "reference": str(expected),
                        "absolute_error": str(error),
                        "bound": str(bound),
                        "error_to_bound": str(ratio),
                    },
                )
    return {
        "status": "PASS" if passed else "FAIL",
        "worst_entry": worst[1],
        "max_absolute_error": str(max_error),
    }
