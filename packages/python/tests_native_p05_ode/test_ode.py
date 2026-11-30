"""Native tests for the ratified P05 DOP853 contract."""

from __future__ import annotations

import hashlib
import json
import math
import unittest
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import numpy as np

from fenix import ssa
from fenix.execution import ODEExecutionSpec, solve_ode
from fenix.ssa.ode import (
    P05ODEExecutionError,
    P05ODEExecutionSpec,
    P05ODERunRecord,
    read_p05_ode_execution_spec,
    read_p05_ode_run_record,
    run_p05_ode,
)

ROOT = Path(__file__).resolve().parents[3]
WITNESS = json.loads((ROOT / "conformance/ssa/wire-record.json").read_bytes())


class P05ODETests(unittest.TestCase):
    def setUp(self) -> None:
        self.design = ssa.read_design(json.dumps(WITNESS["design"]))
        self.experiment = ssa.read_experiment(
            json.dumps(WITNESS["experiment"]), self.design
        )
        self.fir = ssa.read_fir(
            json.dumps(WITNESS["fir"]), design=self.design, experiment=self.experiment
        )
        self.spec = P05ODEExecutionSpec(
            observation_times=(-0.0,),
            rtol=1e-10,
            atol=1e-12,
            max_step=1.0,
            max_nfev=100_000,
        )
        self.record = run_p05_ode(self.design, self.experiment, self.fir, self.spec)

    def read(self, manifest: bytes, payload: bytes) -> P05ODERunRecord:
        return read_p05_ode_run_record(
            manifest,
            payload,
            design=self.design,
            experiment=self.experiment,
            fir=self.fir,
            spec=self.spec,
        )

    def read_changed(self, payload: bytes) -> P05ODERunRecord:
        manifest = self.record.manifest | {
            "result_sha256": hashlib.sha256(payload).hexdigest()
        }
        return self.read(json.dumps(manifest).encode(), payload)

    def test_zero_only_and_raw_numeric_transport(self) -> None:
        with patch("fenix.ssa.ode.solve_ivp") as solver:
            run_p05_ode(self.design, self.experiment, self.fir, self.spec)
            solver.assert_not_called()
        self.assertEqual(self.record.manifest["rhs_evaluations"], 0)
        self.assertEqual(
            self.read(self.record.manifest_bytes, self.record.result_bytes), self.record
        )
        payload = self.record.result_bytes.replace(b"-0.0", b"-0")
        checked = self.read_changed(payload)
        self.assertEqual(checked.result_bytes, payload)
        self.assertEqual(
            math.copysign(1.0, checked.result["observation_times"][0]), -1.0
        )
        for token in (
            b"0.0",
            b"1e-999",
            b"1e999",
            b"NaN",
            b"Infinity",
            b"true",
            b'"-0"',
        ):
            with self.subTest(token=token), self.assertRaises(ssa.SSAError):
                self.read_changed(payload.replace(b"[-0]", b"[" + token + b"]"))
        raw_spec = json.dumps(self.spec.to_dict()).encode()
        for token in (b"100000.0", b"1e5", b"-0", b"9007199254740992", b"true"):
            with self.subTest(budget=token), self.assertRaises(ssa.SSAError):
                read_p05_ode_execution_spec(raw_spec.replace(b"100000", token))
        valid = read_p05_ode_execution_spec(raw_spec.replace(b"1e-12", b"5e-324"))
        self.assertEqual(valid.atol, math.ulp(0.0))
        with self.assertRaises(ssa.SSAError):
            read_p05_ode_execution_spec(raw_spec.replace(b"-0.0", b"-0.0,0"))

    def test_record_bindings_integrity_and_backend(self) -> None:
        record = self.record
        for changed in (
            record.manifest | {"rhs_evaluations": 1},
            record.manifest | {"fir": record.manifest["fir"] | {"digest": "0" * 64}},
            record.manifest
            | {"backend": record.manifest["backend"] | {"engine_build": "0.0.0"}},
            record.manifest
            | {"backend": record.manifest["backend"] | {"fenix_version": "wrong"}},
            record.manifest
            | {
                "execution": record.manifest["execution"] | {"observation_times": [0.0]}
            },
        ):
            with self.assertRaises(ssa.SSAError):
                self.read(json.dumps(changed).encode(), record.result_bytes)
        for token in (b"0.0", b"0e0", b"-0"):
            changed_raw = record.manifest_bytes.replace(
                b'"rhs_evaluations":0', b'"rhs_evaluations":' + token
            )
            with self.assertRaises(ssa.SSAError):
                self.read(changed_raw, record.result_bytes)
        with self.assertRaises(ssa.SSAError):
            self.read(record.manifest_bytes, record.result_bytes + b" ")
        with self.assertRaises(ssa.SSAError):
            self.read_changed(
                record.result_bytes.replace(
                    b'"observables":[[2.0]]', b'"observables":[[3.0]]'
                )
            )

    def test_scoped_dispatch_and_source_link(self) -> None:
        design = ssa.Design(
            self.design.content | {"capabilities": {"ssa": True, "ode": False}}
        )
        witnesses = json.loads(
            (ROOT / "conformance/ssa/ssa-only-identities.json").read_bytes()
        )
        for witness in witnesses:
            interventions = witness["identity"]["model"]["interventions"]
            exp = ssa.Experiment(
                self.experiment.content
                | {"design": design.reference, "interventions": interventions},
                design,
            )
            fir = ssa.compile_experiment(design, exp)
            self.assertEqual(fir.digest, witness["sha256"])
            with self.assertRaisesRegex(ssa.SSAError, "dual-capability"):
                run_p05_ode(design, exp, fir, self.spec)
        exp = ssa.Experiment(self.experiment.content | {"revision": 2}, self.design)
        with self.assertRaises(ssa.SSAError) as cause:
            run_p05_ode(self.design, exp, self.fir, self.spec)
        self.assertEqual(cause.exception.category, "source-identity")
        standalone = ssa.read_fir(json.dumps(WITNESS["fir"] | {"provenance": None}))
        with self.assertRaises(ssa.SSAError):
            run_p05_ode(self.design, self.experiment, standalone, self.spec)
        with self.assertRaises(ssa.SSAError) as cause:
            replace(self.spec, profile="ode")
        self.assertEqual(cause.exception.category, "capability")
        with self.assertRaises(TypeError):
            solve_ode(
                self.fir,  # type: ignore[arg-type]
                ODEExecutionSpec(
                    time_grid=(0.0,),
                    method="DOP853",
                    rtol=1e-10,
                    atol=1e-12,
                    max_step=1.0,
                    max_nfev=100,
                ),
            )

    def test_budget_invalid_output_and_negative_internal_stage(self) -> None:
        spec = replace(self.spec, observation_times=(0.0, 1.0))
        with self.assertRaises(P05ODEExecutionError) as cause:
            run_p05_ode(
                self.design, self.experiment, self.fir, replace(spec, max_nfev=1)
            )
        self.assertEqual(
            (cause.exception.category, cause.exception.nfev), ("WORK_LIMIT", 1)
        )

        def fake_solver(rhs: Any, *_: Any, sample: Any, **__: Any) -> SimpleNamespace:
            np.testing.assert_array_equal(rhs(0.5, np.array([-1.0])), [2.0])
            return SimpleNamespace(
                success=True, status=0, t=np.array([0.0, 1.0]), y=sample
            )

        samples = (
            (np.array([[2.0, -math.ulp(0.0)]]), "NEGATIVE_STATE"),
            (np.array([[2.0, np.inf]]), "NONFINITE"),
            (np.array([[2.0]]), "INVALID_OUTPUT"),
        )
        for sample, category in samples:
            with (
                self.subTest(category=category),
                patch(
                    "fenix.ssa.ode.solve_ivp",
                    side_effect=partial(fake_solver, sample=sample),
                ),
                self.assertRaises(P05ODEExecutionError) as cause,
            ):
                run_p05_ode(self.design, self.experiment, self.fir, spec)
            self.assertEqual(cause.exception.category, category)
