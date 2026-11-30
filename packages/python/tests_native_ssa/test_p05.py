"""Exercise the accepted P05 witnesses through the native package."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import unittest
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

from study import FIXTURES, load, sources
from witness import witness

from fenix import ssa
from fenix.execution import ODEExecutionSpec, solve_ode
from fenix.ssa._execution import (
    _apply,
    _kernel,
    _key,
    _philox,
    _replicate,
    _select,
    _Stream,
    _units,
)
from fenix.ssa._wire import MAX_COUNT, MAX_U64


class P05Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.example = load("wire-record.json")
        self.design = ssa.read_design(json.dumps(self.example["design"]))
        self.experiment = ssa.read_experiment(
            json.dumps(self.example["experiment"]), self.design
        )
        self.fir = ssa.compile_experiment(self.design, self.experiment)
        self.spec = ssa.read_execution_spec(json.dumps(self.example["execution"]))

    def test_identities_and_wire_records(self) -> None:
        self.assertEqual(
            self.fir.identity_bytes, (FIXTURES / "wire-example.jcs").read_bytes()
        )
        self.assertEqual(self.fir.digest, self.example["manifest"]["fir_digest"])
        self.assertEqual(
            ssa.read_fir(
                json.dumps(self.example["fir"]),
                design=self.design,
                experiment=self.experiment,
            ),
            self.fir,
        )
        self.assertEqual(
            ssa.read_run_record(
                json.dumps(self.example["manifest"]),
                (FIXTURES / "wire-result.json").read_bytes(),
                design=self.design,
                experiment=self.experiment,
                fir=self.fir,
                spec=self.spec,
            ).manifest,
            self.example["manifest"],
        )
        for expected in load("ssa-only-identities.json"):
            model = expected["identity"]["model"]
            fir = ssa.read_fir(json.dumps({"model": model, "provenance": None}))
            self.assertEqual(fir.digest, expected["sha256"])
            self.assertEqual(
                fir.identity_bytes, (FIXTURES / (expected["id"] + ".jcs")).read_bytes()
            )
            design_content = self.design.content
            design_content["capabilities"]["ode"] = False
            design = ssa.Design(design_content)
            experiment_content = self.experiment.content
            experiment_content.update(
                design=design.reference, interventions=model["interventions"]
            )
            experiment = ssa.Experiment(experiment_content, design)
            self.assertEqual(
                ssa.compile_experiment(design, experiment).identity_bytes,
                fir.identity_bytes,
            )
        stale = copy.deepcopy(self.example["fir"])
        stale["provenance"]["experiment"]["digest"] = "0" * 64
        with self.assertRaisesRegex(ssa.SSAError, "expected"):
            ssa.read_fir(
                json.dumps(stale), design=self.design, experiment=self.experiment
            )
        wrong = copy.deepcopy(self.example["fir"])
        wrong["model"]["reactions"][0]["updates"][0]["delta"] = -1
        with self.assertRaisesRegex(ssa.SSAError, "stoichiometric"):
            ssa.read_fir(
                json.dumps(wrong), design=self.design, experiment=self.experiment
            )
        for key, invalid in (
            ("deterministic_flux", None),
            ("deterministic_flux", {"parameter": "beta"}),
        ):
            wrong = copy.deepcopy(self.example["fir"])
            wrong["model"]["reactions"][0][key] = invalid
            with self.assertRaises(ssa.SSAError):
                ssa.read_fir(
                    json.dumps(wrong), design=self.design, experiment=self.experiment
                )

    def test_standalone_linked_fir(self) -> None:
        raw = self.fir.to_json()
        options: tuple[dict[str, Any], ...] = (
            {},
            {"expected_digest": self.fir.digest},
            {"design": self.design, "experiment": self.experiment},
        )
        for kwargs in options:
            checked = ssa.read_fir(raw, **kwargs)
            self.assertEqual(checked.sources, self.fir.sources)
            self.assertEqual(checked.identity_bytes, self.fir.identity_bytes)
            self.assertEqual(
                checked.identity_bytes, (FIXTURES / "wire-example.jcs").read_bytes()
            )

        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(raw, expected_digest="0" * 64)
        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(raw, design=self.design)
        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(raw, experiment=self.experiment)

        value = json.loads(raw)
        value["provenance"]["experiment"]["digest"] = "invalid"
        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(json.dumps(value))

        value["provenance"]["experiment"]["digest"] = "0" * 64
        stale = json.dumps(value)
        standalone = ssa.read_fir(stale, expected_digest=self.fir.digest)
        self.assertEqual(standalone.identity_bytes, self.fir.identity_bytes)
        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(stale, design=self.design, experiment=self.experiment)
        revised = ssa.Experiment(self.experiment.content | {"revision": 2}, self.design)
        with self.assertRaises(ssa.SSAError):
            ssa.read_fir(raw, design=self.design, experiment=revised)
        captured = ssa.run_experiment_json(
            self.design.to_json(),
            self.experiment.to_json(),
            json.dumps(self.spec.to_dict()),
            fir_raw=stale,
        )
        self.assertEqual(captured.manifest["category"], "source-identity")
        record = ssa.run_experiment(self.design, self.experiment, self.spec)
        with self.assertRaises(ssa.SSAError):
            ssa.read_run_record(
                record.manifest_bytes,
                record.result_bytes,
                design=self.design,
                experiment=self.experiment,
                fir=standalone,
                spec=self.spec,
            )

    def test_integer_tokens_and_records(self) -> None:
        exp = json.dumps(self.example["experiment"])
        for token in ("1.0", "1e0", "true", "-0", "-1", "9007199254740992"):
            with self.subTest(token=token), self.assertRaises(ssa.SSAError):
                ssa.read_experiment(
                    exp.replace('"count": 2', '"count": ' + token), self.design
                )
        spec = ssa.SSAExecutionSpec([-0.0], 1, MAX_U64, "0" * 32)
        record = ssa.run_experiment(self.design, self.experiment, spec)
        checked = ssa.read_run_record(
            record.manifest_bytes,
            record.result_bytes,
            design=self.design,
            experiment=self.experiment,
            fir=self.fir,
            spec=spec,
        )
        self.assertEqual(checked, record)
        self.assertIn(b"18446744073709551615", checked.manifest_bytes)
        assert checked.result_bytes is not None
        self.assertIn(b"-0.0", checked.result_bytes)
        mutant = checked.result
        assert mutant is not None
        manifest = checked.manifest
        for field in ("counts", "observables"):
            mutant["replicates"][0][field] = [[3]]
        payload = json.dumps(mutant).encode()
        manifest["result_sha256"] = hashlib.sha256(payload).hexdigest()
        with self.assertRaises(ssa.SSAError):
            ssa.read_run_record(
                json.dumps(manifest),
                payload,
                design=self.design,
                experiment=self.experiment,
                fir=self.fir,
                spec=spec,
            )
        design_raw = self.design.to_json()
        failed = ssa.run_experiment_json(design_raw, exp, "!")
        self.assertEqual(failed.manifest["phase"], "preflight")
        self.assertEqual(failed.manifest["fir_digest"], self.fir.digest)
        self.assertEqual(
            ssa.read_preflight_record(
                failed.manifest_bytes,
                design_raw=design_raw,
                experiment_raw=exp,
                execution_raw="!",
            ),
            failed,
        )

    def test_preflight_environment_replay_is_producer_scoped(self) -> None:
        inputs = {
            "design_raw": self.design.to_json(),
            "experiment_raw": self.experiment.to_json(),
            "execution_raw": json.dumps(self.spec.to_dict()).encode(),
        }
        with patch(
            "fenix.ssa._records._binary64_environment",
            side_effect=ssa.SSAError("capability", "test binary64 failure"),
        ) as environment:
            record = ssa.run_experiment_json(**inputs)
            self.assertEqual(record.manifest["category"], "capability")
            self.assertEqual(
                ssa.read_preflight_record(record.manifest_bytes, **inputs), record
            )
            self.assertEqual(environment.call_count, 2)

            foreign = record.manifest
            profile = "julia-direct-ssa/0.1.0"
            foreign["backend"]["profile"] = foreign["execution"]["profile"] = profile
            foreign_inputs = inputs | {
                "execution_raw": json.dumps(foreign["execution"]).encode()
            }
            with self.assertRaises(ssa.SSAError):
                ssa.read_preflight_record(json.dumps(foreign), **foreign_inputs)
            self.assertEqual(environment.call_count, 2)

            malformed = inputs | {"design_raw": b"!"}
            failure = ssa.run_experiment_json(**malformed)
            self.assertEqual(
                ssa.read_preflight_record(failure.manifest_bytes, **malformed), failure
            )
            self.assertEqual(environment.call_count, 2)

    def test_rng_and_exact_selection(self) -> None:
        vectors = load("rng-vectors.json")
        for i, row in enumerate(vectors["published"]):
            a, b, c, d = (int(x, 16) for x in row["counter"])
            k0, k1 = (int(x, 16) for x in row["key"])
            observed = [f"{n:08x}" for n in _philox((a, b, c, d), (k0, k1))]
            witness("philox", f"published-{i}", "Philox block", row["words"], observed)
            self.assertEqual(observed, row["words"])
        for i, row in enumerate(vectors["streams"]):
            if row["backend"] != self.spec.profile:
                continue
            key = _key(row["seed"], row["backend"])
            a, b, c, d = (int(x, 16) for x in row["counter"])
            stream = _Stream(key, row["replicate"])
            stream.block = row["block"]
            expected = {
                "key": row["key"],
                "words": row["words"],
                "uniform": list(map(float.fromhex, row["uniform"])),
            }
            observed_stream = {
                "key": [f"{n:08x}" for n in key],
                "words": [f"{n:08x}" for n in _philox((a, b, c, d), key)],
                "uniform": [stream.draw(), stream.draw()],
            }
            witness("philox", f"stream-{i}", "Philox stream", expected, observed_stream)
            self.assertEqual(expected, observed_stream)
        stream = _Stream((0, 0), 0)
        stream.block = MAX_U64
        self.assertTrue(0 < stream.draw() < 1 and 0 < stream.draw() < 1)
        with self.assertRaisesRegex(ssa.SSAError, "counter exhausted"):
            stream.draw()
        for row in load("controls.json")["selection"]:
            hazards = [
                _units(float.fromhex(value) if isinstance(value, str) else float(value))
                for value in row["rates"]
            ]
            observed_index = _select(
                hazards, sum(hazards), float.fromhex(row["uniform"])
            )
            witness(
                "selection", row["id"], "exact selector", row["index"], observed_index
            )
            self.assertEqual(observed_index, row["index"])

    def test_boundary_witnesses(self) -> None:
        for row in load("controls.json")["boundary"]:
            name = row["id"]
            with self.subTest(name=name):
                # Script the waits through the real loop. A sink after the
                # first event absorbs, which makes the consumed pairs inspectable.
                addition, candidate = row.get("addition"), row.get("candidate")
                now = row["now"]
                rate = (
                    math.log(2) if not now else float.fromhex("0x1.fffffffffffffp+1023")
                )
                initial = 0 if name in ("absorption", "reactivation") else 1
                case: dict[str, Any] = {
                    "initial": {"x": initial},
                    "channels": [{"from": "x", "to": None, "rate": rate}],
                }
                if addition is not None:
                    case["addition"] = {"time": addition, "count": 2}
                elif now:
                    case["initial"]["x"] = 0
                    case["addition"] = {"time": now, "count": 1}
                design, experiment = sources(case)
                grid = sorted({row["sample"], row["horizon"]})
                spec = ssa.SSAExecutionSpec(grid, 1, row.get("budget", 10), "0" * 32)
                wait = 0.5 if not candidate or now else math.exp(-rate * candidate)
                pairs = iter((wait, 0.5 if addition is None else 2**-53, 2**-53))
                if name == "reactivation":
                    pairs = iter((2**-53,))
                drawn: list[float] = []

                def draw(
                    pairs: Iterator[float] = pairs, drawn: list[float] = drawn
                ) -> float:
                    value = next(pairs)
                    drawn.append(value)
                    return value

                kernel = _kernel(ssa.compile_experiment(design, experiment))
                if row["action"] in ("resource-exhaustion", "numerical-arithmetic"):
                    with self.assertRaises(ssa.SSAExecutionError) as error:
                        _replicate(kernel, spec, 0, draw)
                    expected_failure = {
                        "category": row["action"],
                        "draws": 1,
                        "clock": now,
                    }
                    observed_failure = {
                        "category": error.exception.category,
                        "draws": len(drawn),
                        "clock": error.exception.last_clock,
                    }
                    witness(
                        "boundary",
                        name,
                        "scripted replicate",
                        expected_failure,
                        observed_failure,
                    )
                    self.assertEqual(expected_failure, observed_failure)
                    continue
                counts, events = _replicate(kernel, spec, 0, draw)
                action = row["action"]
                expected = 0 if action.startswith("react") or initial == 0 else initial
                if action.startswith("add"):
                    expected += 2
                expected_boundary = {
                    "first_count": expected,
                    "draws": row["wait_draws"]
                    + row["select_draws"]
                    + int(addition is not None and addition < row["horizon"])
                    + int(name == "observation-retains-clock"),
                    "events": row["select_draws"]
                    + int(name == "observation-retains-clock"),
                }
                observed_boundary = {
                    "first_count": counts[0][0],
                    "draws": len(drawn),
                    "events": events,
                }
                witness(
                    "boundary",
                    name,
                    "scripted replicate",
                    expected_boundary,
                    observed_boundary,
                )
                self.assertEqual(expected_boundary, observed_boundary)

    def test_overflow_and_ineligible_fir(self) -> None:
        counts = [1, MAX_COUNT]
        with self.assertRaises(ssa.SSAError) as error:
            _apply(counts, ((0, -1), (1, 1)))
        self.assertEqual(error.exception.category, "count-range")
        self.assertEqual(counts, [1, MAX_COUNT])
        for rate, initial, channels, category in (
            (float.fromhex("0x0.0000000000001p-1022"), 1, 1, "numerical-arithmetic"),
            (float.fromhex("0x1.fffffffffffffp+1023"), 1, 2, "numerical-arithmetic"),
            (1e100, MAX_COUNT, 1, "count-range"),
            (1e100, 1, 1, "resource-exhaustion"),
        ):
            design, exp = sources(
                {
                    "initial": {"x": initial},
                    "channels": [{"from": None, "to": "x", "rate": rate}] * channels,
                }
            )
            spec = ssa.SSAExecutionSpec(
                [1], 1, 0 if category == "resource-exhaustion" else 3, "0" * 32
            )
            record = ssa.run_experiment(design, exp, spec)
            self.assertEqual(record.manifest["category"], category)
            self.assertIsNone(record.result_bytes)
            ssa.read_run_record(
                record.manifest_bytes,
                None,
                design=design,
                experiment=exp,
                fir=ssa.compile_experiment(design, exp),
                spec=spec,
            )
        for channel, category in (
            ({"from": "x", "to": "y", "rate": 1e100}, "count-range"),
            ({"from": "y", "to": None, "rate": 0.0}, "count-range"),
        ):
            case: dict[str, Any] = {
                "initial": {"x": 1, "y": MAX_COUNT},
                "channels": [channel],
            }
            if channel["rate"] == 0:
                case = {
                    "initial": {"x": MAX_COUNT, "y": MAX_COUNT},
                    "channels": [channel],
                    "addition": {"time": 1, "count": 1},
                }
            d, e = sources(case)
            record = ssa.run_experiment(
                d, e, ssa.SSAExecutionSpec([1.0], 1, 1, "0" * 32)
            )
            self.assertEqual(record.manifest["category"], category)
            self.assertEqual(record.manifest["last_clock"], 0.0)
            self.assertEqual(record.manifest["applied_events"], 0)
        ode = ODEExecutionSpec(
            time_grid=(0.0,),
            method="DOP853",
            rtol=1e-8,
            atol=1e-10,
            max_step=1.0,
            max_nfev=100,
        )
        with self.assertRaises(TypeError):
            solve_ode(self.fir, ode)  # type: ignore[arg-type]
        with self.assertRaises(ssa.SSAError) as error:
            ssa.solve_ssa(None, self.spec)  # type: ignore[arg-type]
        self.assertEqual(error.exception.category, "capability")
