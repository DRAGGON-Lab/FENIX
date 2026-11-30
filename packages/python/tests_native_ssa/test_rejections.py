"""Route every accepted rejection witness through the native P05 API."""

from __future__ import annotations

import copy
import hashlib
import json
import unittest
from collections.abc import Callable
from typing import Any

from study import FIXTURES, load, sources
from witness import rejection_route
from witness import witness as receipt

from fenix import community, oscillators, ssa
from fenix.fir import FIRDocument
from fenix.ssa._execution import _Stream
from fenix.ssa._wire import MAX_COUNT, MAX_U64

ROOT = FIXTURES.parent.parent


class RejectionWitnesses(unittest.TestCase):
    def test_accepted_rejection_catalog(self) -> None:
        wire = load("wire-record.json")
        design = ssa.read_design(json.dumps(wire["design"]))
        experiment = ssa.read_experiment(json.dumps(wire["experiment"]), design)
        fir = ssa.compile_experiment(design, experiment)
        spec = ssa.SSAExecutionSpec([0.0], 2, 0, "0" * 32)

        def initial(token: str) -> None:
            raw = json.dumps(wire["experiment"]).replace(
                '"count": 2', f'"count": {token}'
            )
            ssa.read_experiment(raw, design)

        def execution_failure(
            channels: list[dict[str, Any]],
            initial_counts: dict[str, int],
            *,
            add: bool = False,
        ) -> None:
            case = {"initial": initial_counts, "channels": channels}
            if add:
                case["addition"] = {"time": 1, "count": 1}
            d, e = sources(case)
            ssa.solve_ssa(
                ssa.compile_experiment(d, e),
                ssa.SSAExecutionSpec([1.0], 1, 10, "0" * 32),
            )

        def legacy(profiles: str) -> None:
            legacy_fir: FIRDocument | community.FIR | oscillators.FIR
            if profiles == "p02":
                raw = (
                    ROOT / "conformance/canonicalization/inputs/fir-standalone.input"
                ).read_bytes()
                legacy_fir = FIRDocument.from_json(raw)
            elif profiles == "p08":
                folder = ROOT / "spec/community/examples"
                d = community.Design.from_json((folder / "design.json").read_bytes())
                e = community.Experiment.from_json(
                    (folder / "experiment.json").read_bytes(), design=d
                )
                raw = (folder / "fir.json").read_bytes()
                legacy_fir = community.FIR.from_json(raw, experiment=e)
            else:
                raw = (
                    ROOT / "spec/oscillators/examples/three-strain/fir.json"
                ).read_bytes()
                legacy_fir = oscillators.FIR.from_json(raw)
            with self.assertRaises(ssa.SSAError) as rejected:
                ssa.solve_ssa(legacy_fir, spec)  # type: ignore[arg-type]
            self.assertEqual(rejected.exception.category, "capability")
            ssa.read_fir(raw)

        def reaction(kind: str) -> None:
            if kind == "second-order":
                d, e = sources(
                    {
                        "initial": {"x": 2, "y": 0},
                        "channels": [{"from": "x", "to": "y", "rate": 1}],
                    }
                )
                value = json.loads(ssa.compile_experiment(d, e).to_json())
                value["model"]["reactions"][0]["reactants"][0]["count"] = 2
            else:
                value = json.loads(fir.to_json())
                value["model"]["reactions"][0]["microscopic_rate"] = {"operator": kind}
            ssa.read_fir(json.dumps(value))

        def schedule(rows: list[dict[str, Any]]) -> None:
            d = design.content
            d["capabilities"]["ode"] = False
            revised = ssa.Design(d)
            ssa.Experiment(
                experiment.content
                | {"design": revised.reference, "interventions": rows},
                revised,
            )

        def growth() -> None:
            d = design.content
            d["compartment"]["volume"] = {"operator": "time"}
            ssa.Design(d)

        def stoichiometry() -> None:
            d, e = sources(
                {
                    "initial": {"x": 1, "y": 0},
                    "channels": [{"from": "x", "to": "y", "rate": 1}],
                }
            )
            value = json.loads(ssa.compile_experiment(d, e).to_json())
            value["model"]["reactions"][0]["updates"][0]["delta"] = 1
            ssa.read_fir(json.dumps(value))

        def stale() -> None:
            value = copy.deepcopy(wire["fir"])
            value["provenance"]["experiment"]["digest"] = "0" * 64
            ssa.read_fir(json.dumps(value), design=design, experiment=experiment)

        def truncated() -> None:
            record = ssa.run_experiment(design, experiment, spec)
            result, manifest = record.result, record.manifest
            assert result is not None
            result["replicates"].pop()
            payload = json.dumps(result).encode()
            manifest["result_sha256"] = hashlib.sha256(payload).hexdigest()
            ssa.read_run_record(
                json.dumps(manifest),
                payload,
                design=design,
                experiment=experiment,
                fir=fir,
                spec=spec,
            )

        def wrap() -> None:
            stream = _Stream((0, 0), 0)
            stream.block = MAX_U64
            stream.draw()
            stream.draw()
            stream.draw()

        birth = {"from": None, "to": "x", "rate": 1e100}
        largest = birth | {"rate": float.fromhex("0x1.fffffffffffffp1023")}
        add = {"time": 1, "additions": [{"state": "x", "count": 1}]}
        checks: dict[str, Callable[[], None]] = {
            "negative-initial-count": lambda: initial("-1"),
            "fractional-count-token": lambda: initial("1.0"),
            "exponent-count-token": lambda: initial("1e0"),
            "boolean-count-token": lambda: initial("true"),
            "over-limit-count": lambda: initial("9007199254740992"),
            "birth-at-count-limit": lambda: execution_failure(
                [birth], {"x": MAX_COUNT}
            ),
            "conversion-at-product-limit": lambda: execution_failure(
                [{"from": "x", "to": "y", "rate": 1e100}], {"x": 1, "y": MAX_COUNT}
            ),
            "addition-overflow": lambda: execution_failure(
                [birth | {"rate": 0}], {"x": MAX_COUNT}, add=True
            ),
            "no-propensity-from-ode": lambda: legacy("p02"),
            "p08-ssa-ineligible": lambda: legacy("p08"),
            "p10-ssa-ineligible": lambda: legacy("p10"),
            "hill-hazard": lambda: reaction("hill"),
            "second-order": lambda: reaction("second-order"),
            "explicit-time-dependence": lambda: reaction("time"),
            "growth": growth,
            "unsupported-intervention": lambda: schedule(
                [{"time": 1, "set_counts": [{"state": "x", "count": 1}]}]
            ),
            "duplicate-addition-time": lambda: schedule([add, add]),
            "invalid-update-vector": stoichiometry,
            "stale-experiment": stale,
            "truncated-replicates": truncated,
            "total-overflow": lambda: execution_failure([largest, largest], {"x": 0}),
            "waiting-time-overflow": lambda: execution_failure(
                [birth | {"rate": float.fromhex("0x0.0000000000001p-1022")}], {"x": 0}
            ),
            "rng-wrap": wrap,
        }
        witnesses = load("controls.json")["rejection"]
        self.assertEqual(set(checks), {witness["id"] for witness in witnesses})
        for witness in witnesses:
            with self.subTest(witness=witness["id"]):
                with self.assertRaises(ssa.SSAError) as rejected:
                    checks[witness["id"]]()
                receipt(
                    "rejection",
                    witness["id"],
                    rejection_route(witness["id"]),
                    witness["expected"],
                    rejected.exception.category,
                )
                self.assertEqual(rejected.exception.category, witness["expected"])
        with self.assertRaises(ssa.SSAError) as removal:
            schedule([{"time": 1, "additions": [{"state": "x", "count": -1}]}])
        self.assertEqual(removal.exception.category, "capability")
