"""Native P10 engineering checks against the accepted oscillator packet."""

from __future__ import annotations

import hashlib
import json
import math
import unittest
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import numpy as np

from fenix.oscillators import (
    FIR,
    Design,
    Experiment,
    ODEExecutionError,
    ODEExecutionSpec,
    ODEResult,
    OscillatorValidationError,
    RunManifest,
    RunRecord,
    compile_experiment,
    run_experiment,
    solve_ode,
)
from fenix.oscillators._execution import Kernel
from fenix.oscillators._wire import encode

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "spec/oscillators"
CATALOG = SPEC / "catalog"


def sources(name: str) -> Experiment:
    folder = SPEC / "examples" / name
    design = Design.from_json((folder / "design.json").read_bytes())
    return Experiment.from_json(
        (folder / "experiment.json").read_bytes(), design=design
    )


def settings(
    grid: tuple[float, ...], method: str = "Radau", *, max_nfev: int = 50000
) -> ODEExecutionSpec:
    return ODEExecutionSpec(
        time_grid=grid,
        method=method,
        rtol=1e-8,
        atol=1e-9,
        max_step=5.0,
        max_nfev=max_nfev,
    )


def raw_json(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode()


class OscillatorTests(unittest.TestCase):
    def catalog_read(self, row: dict[str, Any], raw: bytes) -> Any:
        companions = {
            name: (CATALOG / path).read_bytes()
            for name, path in row["companions"].items()
        }
        experiment = None
        if "design" in companions:
            design = Design.from_json(companions["design"])
            if "experiment" in companions:
                experiment = Experiment.from_json(
                    companions["experiment"], design=design
                )
        match row["kind"]:
            case "bioir":
                if b'"Experiment"' in raw:
                    previous_experiment = None
                    if "predecessor" in companions:
                        previous_experiment = sources("single-cell")
                    return Experiment.from_json(
                        raw, design=design, previous=previous_experiment
                    )
                previous_design = (
                    Design.from_json(companions["predecessor"])
                    if "predecessor" in companions
                    else None
                )
                return Design.from_json(raw, previous=previous_design)
            case "fir":
                return FIR.from_json(raw, experiment=experiment)
            case "ode-result":
                fir = (
                    FIR.from_json(companions["fir"], experiment=experiment)
                    if "fir" in companions
                    else compile_experiment(sources("three-strain"))
                )
                return ODEResult.from_json(raw, fir=fir)
            case "run-manifest":
                if experiment is not None and "result" in companions:
                    return RunRecord.from_json(
                        companions["result"], raw, experiment=experiment
                    ).manifest
                return RunManifest.from_json(raw)
            case _:
                raise AssertionError(row["kind"])

    def test_native_catalog(self) -> None:
        catalog = json.loads((CATALOG / "catalog.json").read_bytes())
        non_native = {"installed_legacy", "independent_reference", "study"}
        tested = 0
        for row in catalog["cases"]:
            expected = row["expected"]
            if expected["stage"] in non_native:
                continue
            with self.subTest(case=row["id"]):
                raw = (CATALOG / row["input"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), row["sha256"])
                if expected["outcome"] == "reject":
                    with self.assertRaises(OscillatorValidationError) as raised:
                        self.catalog_read(row, raw)
                    self.assertEqual(
                        (raised.exception.category, raised.exception.path),
                        (expected["category"], expected["pointer"]),
                    )
                else:
                    accepted = self.catalog_read(row, raw)
                    self.assertEqual(accepted.to_bytes(), raw)
                    if "identity" in row:
                        identity = row["identity"]
                        self.assertEqual(
                            accepted.model_bytes(),
                            (CATALOG / identity["model"]).read_bytes(),
                        )
                        self.assertEqual(
                            accepted.identity_bytes(),
                            (CATALOG / identity["identity"]).read_bytes(),
                        )
                        self.assertEqual(accepted.digest, identity["digest"])
                tested += 1
        self.assertEqual(tested, 68)

    def test_packaged_contracts_match_ratification(self) -> None:
        for kind in ("bioir", "fir", "ode-result", "run-manifest"):
            name = f"{kind}-oscillator.schema.json"
            packaged = files("fenix.oscillators").joinpath("schemas", name)
            self.assertEqual(
                packaged.read_bytes(), (SPEC / "schemas" / name).read_bytes()
            )

    def test_compiler_identity_and_provenance(self) -> None:
        for name, shape in (
            ("single-cell", (6, 21, 15)),
            ("three-strain", (18, 54, 48)),
        ):
            with self.subTest(template=name):
                experiment = sources(name)
                verified = compile_experiment(experiment)
                literal = (SPEC / "examples" / name / "fir.json").read_bytes()
                standalone = FIR.from_json(literal)
                self.assertTrue(verified.source_verified)
                self.assertFalse(standalone.source_verified)
                self.assertTrue(
                    FIR.from_json(literal, experiment=experiment).source_verified
                )
                self.assertEqual(verified.model_bytes(), standalone.model_bytes())
                self.assertEqual(verified.identity_bytes(), standalone.identity_bytes())
                data = verified.to_dict()
                self.assertEqual(
                    tuple(
                        len(data["model"][key])
                        for key in ("states", "parameters", "reactions")
                    ),
                    shape,
                )
                data["provenance"]["symbol_map"]["reactions"][0]["source_function"] = (
                    "impostor"
                )
                self.assertEqual(FIR.from_json(raw_json(data)).digest, verified.digest)
                with self.assertRaisesRegex(
                    OscillatorValidationError, "/provenance/symbol_map/reactions"
                ):
                    FIR.from_json(raw_json(data), experiment=experiment)

    def test_source_authoring_identity_and_immutability(self) -> None:
        original = sources("three-strain")
        design_content = original.design.to_dict()["content"]
        design_content["owners"].reverse()
        design_content["revision"] += 1
        design = original.design.replace_content(design_content)
        self.assertNotEqual(design.digest, original.design.digest)
        self.assertEqual(
            design.with_metadata({"description": "β"}).canonical_content_bytes(),
            design.canonical_content_bytes(),
        )
        design_content["owners"].clear()
        self.assertEqual(len(design.to_dict()["content"]["owners"]), 4)
        experiment_content = original.to_dict()["content"]
        experiment_content["revision"] += 1
        experiment_content["design"] = design.reference
        experiment_content["parameters"].reverse()
        experiment = original.replace_content(experiment_content, design=design)
        self.assertEqual(
            compile_experiment(experiment).digest, compile_experiment(original).digest
        )
        experiment_content["populations"][0]["value"] += 1
        updated = original.replace_content(experiment_content, design=design)
        self.assertNotEqual(
            compile_experiment(updated).digest, compile_experiment(original).digest
        )

    def test_bad_loss_target_even_with_valid_rate_and_port(self) -> None:
        original = sources("three-strain")
        content = original.design.to_dict()["content"]
        target = content["gates"][0]["transcript"]
        loss = next(row for row in content["signal_losses"] if row["rate"] == "par_ge1")
        loss["target"] = target
        with self.assertRaisesRegex(
            OscillatorValidationError, "/content/signal_losses"
        ):
            Design.from_content(content)

    def test_zero_grid_and_late_first(self) -> None:
        for template in ("single-cell", "three-strain"):
            experiment = sources(template)
            fir = compile_experiment(experiment)
            for method in ("DOP853", "Radau"):
                with self.subTest(template=template, method=method):
                    with patch("fenix.oscillators._execution.solve_ivp") as backend:
                        skipped = run_experiment(experiment, settings((-0.0,), method))
                    backend.assert_not_called()
                    self.assertEqual(
                        skipped.manifest.to_dict()["evaluations"], {"nfev": 0}
                    )
                    self.assertEqual(
                        math.copysign(1.0, skipped.result.to_dict()["times"][0]), -1.0
                    )
                    zero_and_late = solve_ode(fir, settings((-0.0, 5.0, 10.0), method))
                    late = solve_ode(fir, settings((5.0, 10.0), method))
                    self.assertEqual(late.times, (5.0, 10.0))
                    np.testing.assert_allclose(
                        late.state_values,
                        zero_and_late.state_values[1:],
                        rtol=1e-13,
                        atol=1e-13,
                    )

    def test_capture_and_readback_call_counts(self) -> None:
        experiment = sources("single-cell")
        with (
            patch(
                "fenix.oscillators._results.compile_experiment",
                wraps=compile_experiment,
            ) as compiled,
            patch("fenix.oscillators._results.solve_ode", wraps=solve_ode) as solved,
        ):
            captured = run_experiment(experiment, settings((5.0, 10.0)))
            self.assertEqual((compiled.call_count, solved.call_count), (1, 1))
            loaded = RunRecord.from_json(
                captured.result_bytes,
                captured.manifest_bytes,
                experiment=experiment,
                expected_manifest_sha256=hashlib.sha256(
                    captured.manifest_bytes
                ).hexdigest(),
            )
            self.assertEqual((compiled.call_count, solved.call_count), (2, 1))
        self.assertEqual(loaded.result_bytes, captured.result_bytes)
        self.assertEqual(loaded.manifest_bytes, captured.manifest_bytes)
        loaded.result.to_dict()["state_values"][0][0] = 123
        self.assertNotEqual(loaded.result.to_dict()["state_values"][0][0], 123)

    def test_transport_zero_sign_and_exact_peer_counters(self) -> None:
        experiment = sources("single-cell")
        content = experiment.to_dict()["content"]
        observed = content["observables"][0]["target"]
        initial = next(
            row for row in content["initial_counts"] if row["target"] == observed
        )
        initial["value"] = -0.0
        experiment = Experiment.from_content(content, design=experiment.design)
        zero = run_experiment(experiment, settings((-0.0,)))
        result, manifest = zero.result.to_dict(), zero.manifest.to_dict()
        self.assertEqual(math.copysign(1.0, result["observable_values"][0][0]), -1.0)
        result_raw = raw_json(result).replace(b"-0.0", b"-0")
        manifest["output"]["sha256"] = hashlib.sha256(result_raw).hexdigest()
        manifest_raw = raw_json(manifest)
        self.assertEqual(
            RunRecord.from_json(
                result_raw, manifest_raw, experiment=experiment
            ).result_bytes,
            result_raw,
        )
        result["observable_values"][0][0] = 0.0
        wrong_copy = raw_json(result)
        manifest["output"]["sha256"] = hashlib.sha256(wrong_copy).hexdigest()
        with self.assertRaisesRegex(OscillatorValidationError, "OBSERVABLE_COPY"):
            RunRecord.from_json(wrong_copy, raw_json(manifest), experiment=experiment)
        signed_source = sources("single-cell")
        later = run_experiment(signed_source, settings((5.0, 10.0)))
        peer = json.loads(
            (SPEC / "examples/single-cell/zero-grid.julia.manifest.json").read_bytes()
        )
        peer["backend"]["solver"]["options"].update(
            save_start=False, maxiters=10**4500 + 1
        )
        manifest = later.manifest.to_dict()
        manifest["backend"] = peer["backend"]
        manifest["backend"]["evaluations"]["nw"] = 9007199254740993
        manifest["execution"]["max_nfev"] = 10**4500 + 3
        peer_bytes = encode(manifest).encode()
        reread = RunRecord.from_json(
            later.result_bytes, peer_bytes, experiment=signed_source
        )
        self.assertEqual(reread.manifest_bytes, peer_bytes)
        self.assertEqual(
            reread.manifest.to_dict()["backend"]["evaluations"]["nw"], 9007199254740993
        )
        self.assertEqual(
            reread.manifest.to_dict()["backend"]["solver"]["options"]["maxiters"],
            10**4500 + 1,
        )

    def test_scipy_manifest_relative_tolerance_floor(self) -> None:
        folder = SPEC / "examples/single-cell"
        result_bytes = (folder / "zero-grid.result.json").read_bytes()
        experiment = sources("single-cell")
        floor = 100 * math.ulp(1.0)
        below = math.nextafter(floor, 0.0)
        for profile in ("python", "julia"):
            for rtol in (floor, below):
                with self.subTest(profile=profile, rtol=rtol):
                    data = json.loads(
                        (folder / f"zero-grid.{profile}.manifest.json").read_bytes()
                    )
                    data["execution"]["rtol"] = rtol
                    manifest_bytes = raw_json(data)
                    if profile == "python" and rtol == below:
                        with self.assertRaises(OscillatorValidationError) as rejected:
                            RunRecord.from_json(
                                result_bytes, manifest_bytes, experiment=experiment
                            )
                        error = rejected.exception
                        self.assertEqual(
                            (error.category, error.path), ("SCHEMA", "/execution/rtol")
                        )
                    else:
                        record = RunRecord.from_json(
                            result_bytes, manifest_bytes, experiment=experiment
                        )
                        self.assertEqual(record.manifest_bytes, manifest_bytes)
                        self.assertEqual(
                            record.manifest.to_dict()["execution"]["rtol"], rtol
                        )

    def test_sciml_transport_accepts_exact_nondefault_limits(self) -> None:
        folder = SPEC / "examples/single-cell"
        experiment = sources("single-cell")
        result_bytes = (folder / "zero-grid.result.json").read_bytes()
        data = json.loads((folder / "zero-grid.julia.manifest.json").read_bytes())
        # These transport witnesses establish readback independently of execution.
        for limit in (137, 2**53 + 1, 2**80 + 1):
            with self.subTest(limit=limit):
                data["backend"]["solver"]["options"]["maxiters"] = limit
                manifest_bytes = raw_json(data)
                record = RunRecord.from_json(
                    result_bytes, manifest_bytes, experiment=experiment
                )
                self.assertEqual(record.manifest_bytes, manifest_bytes)
                budget = record.manifest.to_dict()["backend"]["solver"]["options"][
                    "maxiters"
                ]
                self.assertIs(type(budget), int)
                self.assertEqual(budget, limit)

    def test_empty_observables(self) -> None:
        original = sources("three-strain")
        content = original.to_dict()["content"]
        content["observables"] = []
        experiment = Experiment.from_content(content, design=original.design)
        record = run_experiment(experiment, settings((0.0, 5.0)))
        data = record.result.to_dict()
        self.assertEqual(data["observable_values"], [[], []])
        self.assertEqual(data["observable_scopes"], [])

    def test_stable_zero_and_small_sensor_jacobian(self) -> None:
        experiment = sources("single-cell")
        content = experiment.to_dict()["content"]
        next(row for row in content["parameters"] if row["parameter"] == "par_n1")[
            "value"
        ] = 1
        supplied = Experiment.from_content(content, design=experiment.design)
        kernel = Kernel(compile_experiment(supplied), settings((1.0,)))
        for count in (0.0, 1e-20, 1e-8):
            with self.subTest(count=count):
                state = np.zeros(6)
                state[5] = count
                computed = kernel.jacobian(0.0, state)[0, 5]
                expected = -216.0 / 100.0 / (1.0 + count / 100.0) ** 2
                self.assertTrue(math.isclose(computed, expected, rel_tol=1e-15))

    def test_failed_execution_produces_no_record(self) -> None:
        experiment = sources("single-cell")
        with self.assertRaisesRegex(ODEExecutionError, "WORK_LIMIT"):
            run_experiment(experiment, settings((0.0, 10.0), max_nfev=1))

        def failed_rhs(rhs: Any, _: Any, initial: Any, **kwargs: Any) -> None:
            self.assertIn("jac", kwargs)
            stage = np.array(initial)
            stage[5] = -1.0
            rhs(0.0, stage)

        with patch("fenix.oscillators._execution.solve_ivp", side_effect=failed_rhs):
            with self.assertRaisesRegex(ODEExecutionError, "STAGE_DOMAIN"):
                run_experiment(experiment, settings((0.0, 10.0)))

        for bad in ("negative", "incomplete", "nonfinite"):

            def failed_sample(
                rhs: Any, _: Any, initial: Any, *, failure: str = bad, **kwargs: Any
            ) -> Any:
                rhs(0.0, np.array(initial))
                self.assertNotIn("jac", kwargs)
                y = np.array([initial, initial]).T
                if failure == "incomplete":
                    y = y[:, :1]
                elif failure == "negative":
                    y[0, 1] = -1e-20
                else:
                    y[0, 1] = math.inf
                return SimpleNamespace(
                    success=True, status=0, t=(0.0, 10.0), y=y, njev=0, nlu=0
                )

            category = {
                "negative": "NEGATIVE_OUTPUT",
                "incomplete": "INCOMPLETE_OUTPUT",
                "nonfinite": "NONFINITE",
            }[bad]
            with (
                self.subTest(failure=bad),
                patch(
                    "fenix.oscillators._execution.solve_ivp", side_effect=failed_sample
                ),
            ):
                with self.assertRaisesRegex(ODEExecutionError, category):
                    run_experiment(experiment, settings((0.0, 10.0), "DOP853"))


if __name__ == "__main__":
    unittest.main()
