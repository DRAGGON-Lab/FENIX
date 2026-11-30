"""Plotting and numerical checks shared by the two circuit notebooks."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib.pyplot as plt
import numpy as np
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
    witness = FIR.from_json((FIXTURES / template / "fir.json").read_bytes())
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
