"""Plotting and numerical checks shared by the two circuit notebooks."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib.pyplot as plt
import numpy as np
from fenix.authoring import GateParameters, OscillatorParameter, ParameterValue
from fenix.oscillators import (
    FIR,
    Design,
    Experiment,
    OscillatorValidationError,
    RunRecord,
)
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from scipy.optimize import root

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "spec/oscillators/examples"
COLORS = ("#2166ac", "#b34a16", "#007c70")
INK = "#25334a"


def gate_parameters(index):
    """Parameter IDs for a gate in the accepted P10 examples."""
    return GateParameters(
        basal=f"par_b{index}",
        induced=f"par_h{index}",
        mrna_decay=f"par_gm{index}",
        translation=f"par_beta{index}",
        protein_decay=f"par_gp{index}",
        threshold=f"par_K{index}",
        hill_n=f"par_n{index}",
    )


def reference_parameters(case):
    """Label the P09 reference values with their P10 source units and roles."""
    named_quantities = (
        ("basal", "b", "molecule/s", "per_representative_cell"),
        ("induced", "h", "molecule/s", "per_representative_cell"),
        ("mrna_decay", "gm", "1/s", "first_order"),
        ("translation", "beta", "1/s", "protein_per_transcript"),
        ("protein_decay", "gp", "1/s", "first_order"),
        ("threshold_density", "K", "molecule/L", "density"),
        ("hill_n", "n", "1", "dimensionless"),
    )
    if case["id"] == "three-strain":
        named_quantities += (
            ("signal_synthesis", "sigma", "1/s", "signal_per_synthase"),
            ("intracellular_signal_decay", "ga", "1/s", "first_order"),
            ("medium_signal_decay", "ge", "1/s", "first_order"),
            ("export", "out", "1/s", "first_order"),
            ("import", "in", "1/s", "first_order"),
        )
    rows = []
    for name, prefix, unit, basis in named_quantities:
        for i, values in enumerate(case["parameters"][name], 1):
            if isinstance(values, list):
                rows.extend(
                    (f"{prefix}{i}{j}", value, unit, basis)
                    for j, value in enumerate(values, 1)
                )
            else:
                rows.append((f"{prefix}{i}", values, unit, basis))
    # Match the declaration order of the accepted source witness.
    rows.sort(key=lambda row: row[0])
    return (
        [
            OscillatorParameter(f"par_{role}", role=role, unit=unit, basis=basis)
            for role, _, unit, basis in rows
        ],
        [
            ParameterValue(f"par_{role}", value=value, unit=unit)
            for role, value, unit, _ in rows
        ],
    )


def verified_readback(design, experiment, fir, captured, template):
    """Round-trip the exact transport bytes, using the accepted FIR as a witness."""
    payloads = {
        "design": design.to_bytes(),
        "experiment": experiment.to_bytes(),
        "fir": fir.to_bytes(),
        "result": captured.result_bytes,
        "manifest": captured.manifest_bytes,
    }
    with TemporaryDirectory(prefix="fenix-p10-") as directory:
        for name, payload in payloads.items():
            (Path(directory) / f"{name}.json").write_bytes(payload)
        readback = {
            name: (Path(directory) / f"{name}.json").read_bytes() for name in payloads
        }

    saved_design = Design.from_json(readback["design"], expected_digest=design.digest)
    saved_experiment = Experiment.from_json(
        readback["experiment"], design=saved_design, expected_digest=experiment.digest
    )
    saved_fir = FIR.from_json(readback["fir"], experiment=saved_experiment)
    fixture = FIXTURES / template
    witness_design = Design.from_json((fixture / "design.json").read_bytes())
    witness_experiment = Experiment.from_json(
        (fixture / "experiment.json").read_bytes(), design=witness_design
    )
    witness = FIR.from_json((fixture / "fir.json").read_bytes())
    assert (
        saved_design.canonical_content_bytes()
        == witness_design.canonical_content_bytes()
    )
    assert (
        saved_experiment.canonical_content_bytes()
        == witness_experiment.canonical_content_bytes()
    )
    assert saved_fir.source_verified
    assert (
        saved_fir.identity_bytes() == fir.identity_bytes() == witness.identity_bytes()
    )
    assert saved_fir.digest == fir.digest == witness.digest

    manifest_sha = hashlib.sha256(captured.manifest_bytes).hexdigest()
    verified = RunRecord.from_json(
        readback["result"],
        readback["manifest"],
        experiment=saved_experiment,
        expected_manifest_sha256=manifest_sha,
    )
    assert verified.result_bytes == captured.result_bytes
    assert verified.manifest_bytes == captured.manifest_bytes

    # Whitespace preserves the JSON value but changes the trusted manifest bytes.
    try:
        RunRecord.from_json(
            readback["result"],
            readback["manifest"] + b" ",
            experiment=saved_experiment,
            expected_manifest_sha256=manifest_sha,
        )
    except OscillatorValidationError as error:
        assert error.category == "MANIFEST_CHECKSUM"
    else:
        raise AssertionError("Accepted a manifest with modified transport bytes")

    print(f"PASS · FIR {fir.digest}")
    print("PASS · verified run readback and altered manifest rejection")
    return verified.result.to_dict()


def finite_difference(field, state):
    """Central differences with a coordinate-relative perturbation."""
    state = np.asarray(state, dtype=float)
    steps = 1e-5 * np.maximum(np.abs(state), 1e-3)
    offsets = np.diag(steps)
    return np.column_stack(
        [
            (field(state + offset) - field(state - offset)) / (2 * step)
            for step, offset in zip(steps, offsets, strict=True)
        ]
    )


def p09_equilibrium(rhs, jacobian, guess):
    """Solve and check an equilibrium using the independent P09 field."""
    fixed = root(lambda x: rhs(0, x), guess, jac=lambda x: jacobian(0, x), tol=1e-11)
    assert fixed.success and np.all(fixed.x > 0), fixed.message
    np.testing.assert_allclose(rhs(0, fixed.x), 0, atol=1e-9)
    matrix = jacobian(0, fixed.x)
    np.testing.assert_allclose(
        matrix, finite_difference(lambda x: rhs(0, x), fixed.x), rtol=2e-6, atol=2e-8
    )
    return fixed.x, matrix


def diagram(width, height, *, figsize):
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    ax.set(xlim=(0, width), ylim=(0, height))
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


def boundary(ax, x, y, w, h, label):
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.08",
            linewidth=1,
            edgecolor="#a3b0c2",
            facecolor="#f5f8fb",
            zorder=0,
        )
    )
    ax.text(x + 0.14, y + h - 0.14, label, ha="left", va="top", color=INK, fontsize=10)


def node(ax, position, label, color=INK):
    ax.text(
        *position,
        label,
        ha="center",
        va="center",
        color=color,
        weight="bold",
        bbox={"boxstyle": "round,pad=0.28", "fc": "white", "ec": color, "lw": 1.2},
        zorder=4,
    )


def edge(ax, start, end, kind="activation", *, color=INK, curve=0, shrink=13):
    # The sign is encoded by the head. Dashes and two heads identify exchange.
    heads = {"activation": "-|>", "repression": "-[", "exchange": "<|-|>"}
    ax.add_patch(
        FancyArrowPatch(
            start,
            end,
            arrowstyle=heads[kind],
            connectionstyle=f"arc3,rad={curve}",
            mutation_scale=11,
            shrinkA=shrink,
            shrinkB=shrink,
            color=color,
            linewidth=1.4,
            linestyle="--" if kind == "exchange" else "-",
            zorder=2,
        )
    )
