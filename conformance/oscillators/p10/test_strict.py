"""Exercise first-failure capture without modifying the retained P09 cases."""

import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import strict


class StrictControls(unittest.TestCase):
    observations = None

    def test_literal_controls_report_the_first_offending_condition(self):
        catalog = strict.HERE.parents[2] / "spec/oscillators/catalog"
        jobs = strict.inputs()["runs"]
        entries = json.loads((catalog / "catalog.json").read_bytes())["cases"]
        for entry in entries:
            if entry["kind"] != "study-control":
                continue
            request = json.loads((catalog / entry["input"]).read_bytes())
            job = copy.deepcopy(
                next(x for x in jobs if x["case"]["id"] == request["case"])
            )
            job["end_s"] = 10
            control = request["control"]

            def backend(
                rhs,
                interval,
                initial,
                *,
                t_eval,
                control=control,
                expected_method=request["method"],
                **settings,
            ):
                self.assertEqual(settings["method"], expected_method)
                grid = t_eval.copy()
                state = np.asarray(initial).copy()
                if control == "negative_nonlinear_sensor":
                    state[5] = -0.125
                    rhs(0.25, state)
                if control == "incomplete_requested_grid":
                    grid = grid[:-1]
                values = np.tile(state[:, None], (1, len(grid)))
                if control == "negative_returned_count":
                    values[0, 1] = -1
                return SimpleNamespace(
                    success=True, t=grid, y=values, nfev=0, njev=0, nlu=0
                )

            with self.subTest(witness=entry["id"]):
                if control == "exhaust_rhs_budget":
                    job["max_nfev"] = 1
                    observed, trajectory = strict.solve(job, request["method"])
                elif control == "integrate":
                    observed, trajectory = strict.solve(job, request["method"])
                else:
                    with patch.object(strict, "solve_ivp", backend):
                        observed, trajectory = strict.solve(job, request["method"])
                expected = entry["expected"]["category"]
                self.assertEqual(observed.get("condition"), expected)
                self.assertEqual(trajectory is None, expected is not None)
                if expected is not None:
                    self.assertIsNotNone(observed["time_s"])
                    if self.observations is not None:
                        self.observations[entry["id"]] = {
                            "condition": observed["condition"],
                            "time_s": observed["time_s"],
                            "state_id": observed["state_id"],
                            "value": observed["value"],
                        }
                if expected == "NEGATIVE_SENSOR_STAGE":
                    self.assertEqual(
                        (observed["time_s"], observed["state_id"], observed["value"]),
                        (0.25, "protein_3", -0.125),
                    )


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    StrictControls.observations = {}
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StrictControls)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)
    with args.report.open("x") as stream:
        json.dump(StrictControls.observations, stream, indent=2)
        stream.write("\n")
