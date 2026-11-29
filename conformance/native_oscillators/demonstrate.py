"""Publish diagrams and CSV-backed plots from verified native example exports."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

CASES = {
    "single-cell": "Single-cell example",
    "three-strain": "Three-strain example",
    "single-cell-hill1-control": "Single cell, low-gain control",
    "three-strain-hill1-control": "Three strains, low-gain control",
    "three-strain-absent-signal3-control": "Three strains, broken communication",
}
COLORS = ("#285a8e", "#d56132", "#48816e")


def load(path):
    return json.loads(path.read_bytes())


def write_csv(path, headings, rows):
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(headings)
        writer.writerows(rows)


def save(figure, path):
    figure.savefig(path.with_suffix(".svg"))
    plt.close(figure)


def network(path, community):
    figure, axis = plt.subplots(figsize=(8.2, 5.2), layout="constrained")
    points = [np.array(point) for point in ((0, 1), (-1.3, -0.8), (1.3, -0.8))]
    labels = (
        ("Strain 1", "Strain 2", "Strain 3")
        if community
        else ("Gate 1", "Gate 2", "Gate 3")
    )
    for i, (point, label) in enumerate(zip(points, labels, strict=True)):
        axis.text(
            *point,
            f"{label}\nmRNA {i + 1} → protein {i + 1}",
            ha="center",
            va="center",
            bbox={
                "boxstyle": "round,pad=0.65",
                "facecolor": "#edf2f5",
                "edgecolor": COLORS[i],
            },
            zorder=3,
        )
        following = points[(i + 1) % 3]
        delta = following - point
        start, stop = point + 0.26 * delta, following - 0.26 * delta
        axis.annotate(
            "",
            xy=stop,
            xytext=start,
            arrowprops={"arrowstyle": "-[", "color": COLORS[i], "linewidth": 1.4},
        )
        center = (start + stop) / 2
        offset = np.array([delta[1], -delta[0]]) * 0.11
        axis.text(
            *(center + offset),
            f"Signal {i + 1} repression" if community else f"Protein {i + 1}",
            ha="center",
            va="center",
            color=COLORS[i],
        )
    if community:
        medium = np.array((0, -0.2))
        for point in points:
            delta = point - medium
            axis.annotate(
                "",
                xy=point - 0.28 * delta,
                xytext=medium + 0.27 * delta,
                arrowprops={"arrowstyle": "<->", "color": "#81939e", "linewidth": 1.1},
            )
        axis.text(
            *medium,
            "Shared medium\nSignal exchange",
            ha="center",
            va="center",
            color="#394959",
            bbox={"facecolor": "white", "edgecolor": "none"},
        )
    else:
        axis.text(
            0,
            -0.2,
            "Three repression edges inside one cell",
            ha="center",
            va="center",
            color="#394959",
        )
    axis.set_title("Three-strain oscillator" if community else "Single-cell oscillator")
    axis.set(xlim=(-2, 2), ylim=(-1.45, 1.45), aspect="equal")
    axis.axis("off")
    save(figure, path)


def result_export(folder, receipt):
    directory = folder / receipt["path"]
    raw = (directory / "result.json").read_bytes()
    manifest = (directory / "manifest.json").read_bytes()
    fingerprints = tuple(hashlib.sha256(data).hexdigest() for data in (raw, manifest))
    if fingerprints != (
        receipt["result_sha256"],
        receipt["manifest_sha256"],
    ):
        raise ValueError("example export fingerprint differs from verified receipt")
    return json.loads(raw), json.loads(manifest)


def draw_series(axis, times, values, ids, title, units):
    for index, state in enumerate(ids):
        axis.plot(times, values[state], label=state, color=COLORS[index], linewidth=1.1)
    axis.set_title(title, loc="left")
    axis.set_ylabel(units)
    axis.legend(ncol=len(ids), loc="upper right")
    axis.grid(axis="y", color="#dae0e6", linewidth=0.65)


def plot_example(output, case, times, values, *, zoom=False):
    figure, axes = plt.subplots(
        2, 1, figsize=(10, 6), sharex=True, layout="constrained"
    )
    detail = times >= (times[-1] - 6_000 if zoom else times[0])
    interval = "final 6,000 s" if zoom else "full horizon"
    suffix = "-detail" if zoom else ""
    selected = {key: value[detail] for key, value in values.items()}
    for axis, prefix, title in zip(axes, ("m", "p"), ("mRNA", "Proteins"), strict=True):
        draw_series(
            axis,
            times[detail],
            selected,
            [f"{prefix}{i}" for i in range(1, 4)],
            title,
            "Molecules per cell",
        )
    axes[-1].set_xlabel("Time (s)")
    figure.suptitle(f"{CASES[case]} · {interval}")
    save(figure, output / f"{case}-expression{suffix}")
    if case != "three-strain":
        return

    figure, axes = plt.subplots(
        4, 1, figsize=(10, 9), sharex=True, layout="constrained"
    )
    for strain, axis in enumerate(axes[:3], 1):
        draw_series(
            axis,
            times[detail],
            selected,
            [f"a{strain}{i}" for i in range(1, 4)],
            f"Strain {strain}",
            "Molecules per cell",
        )
    draw_series(
        axes[-1],
        times[detail],
        selected,
        ["e1", "e2", "e3"],
        "Shared medium",
        "Total molecules",
    )
    axes[-1].set_xlabel("Time (s)")
    figure.suptitle(f"Three-strain signal trajectories · {interval}")
    save(figure, output / f"three-strain-signals{suffix}")


def publish(folder, output):
    evidence = load(folder / "native-comparison.json")
    if any(row["status"] != "PASS" for row in evidence["runs"]):
        raise ValueError("verified example export requires passing comparison")
    output.mkdir(parents=True, exist_ok=False)
    (output / "source-revision.txt").write_text(evidence["source_revision"] + "\n")
    network(output / "single-cell-network", False)
    network(output / "three-strain-network", True)
    for language in ("python", "julia"):
        publish_language(folder, output / language, evidence, language)


def publish_language(folder, output, evidence, language):
    output.mkdir()
    examples = {
        row["run"]["case"]: row
        for row in evidence["demonstrations"]
        if row["run"]["language"] == language
    }
    cycle_rows, balance_rows = [], []
    figure, axes = plt.subplots(
        3, 1, figsize=(10, 8), sharex=True, layout="constrained"
    )
    controls = iter(axes)
    for case, title in CASES.items():
        row = examples[case]
        result, manifest = result_export(folder, row["run"])
        times = np.array(result["times"])
        values = dict(
            zip(result["state_ids"], np.array(result["state_values"]).T, strict=True)
        )
        write_csv(
            output / f"{case}.csv",
            ("time_s", *values),
            zip(times, *values.values(), strict=True),
        )
        (output / f"{case}-provenance.json").write_text(
            json.dumps(
                {
                    "source_revision": evidence["source_revision"],
                    "receipt": row["run"],
                    "sources": manifest["sources"],
                    "fir": manifest["fir"],
                    "execution": {
                        name: value
                        for name, value in manifest["execution"].items()
                        if name != "time_grid"
                    },
                    "backend": manifest["backend"],
                    "time_grid_export": f"{case}.csv",
                },
                indent=2,
            )
            + "\n"
        )
        for window, data in enumerate(row["windows"], 1):
            for protein, metrics in data["proteins"].items():
                phases = data["phase_cycles"]
                cycle_rows.append(
                    (
                        case,
                        window,
                        protein,
                        metrics["period_s"],
                        metrics["amplitude"],
                        None if phases is None else phases[protein],
                        row["sustained"],
                    )
                )
        for signal, metrics in row.get("balance", {}).items():
            balance_rows.append(
                (
                    case,
                    signal,
                    metrics["max_reference_quadrature_residual"],
                    metrics["trajectory_endpoint_contribution"],
                    metrics["max_candidate_to_envelope"],
                    metrics["status"],
                )
            )
        if row["role"] == "primary":
            plot_example(output, case, times, values)
            plot_example(output, case, times, values, zoom=True)
        else:
            draw_series(
                next(controls),
                times,
                values,
                ["p1", "p2", "p3"],
                title,
                "Molecules per cell",
            )
    axes[-1].set_xlabel("Time (s)")
    figure.suptitle(f"Native negative controls · {language.title()} baseline")
    save(figure, output / "controls")
    write_csv(
        output / "cycles.csv",
        (
            "case",
            "window",
            "protein",
            "period_s",
            "amplitude_per_cell",
            "phase_cycles",
            "sustained",
        ),
        cycle_rows,
    )
    write_csv(
        output / "weighted-balance.csv",
        (
            "case",
            "signal",
            "max_reference_residual",
            "endpoint_contribution",
            "max_error_to_bound",
            "status",
        ),
        balance_rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    publish(args.folder, args.output)
