"""Export the plotted data and SVGs from the installed P05 evidence."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from collections import Counter
from decimal import Decimal, localcontext
from importlib.metadata import distributions
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "conformance/ssa"
BACKENDS = ("python", "julia")
COLORS = {
    "python": "#006B68",
    "julia": "#7556A5",
    "reference": "#222939",
    "control": "#B34027",
}
ALLOCATION = "competing-conversion"
TITLES = {
    "birth": "Birth",
    "death": "Death",
    "immigration-death": "Immigration–death",
    "conversion": "Conversion",
    "addition": "Scheduled addition",
    "absorption": "Absorption",
    ALLOCATION: "Competing conversion",
}


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def reference(case, state, time, marginals, joints):
    name = case["id"]
    if name == ALLOCATION:
        catalog = joints[time]
        column = ("x", "y", "z").index(state)
        masses = {i: Decimal(0) for i in range(13)}
        for entry in catalog["joint"]:
            masses[entry[column]] += Decimal(entry[3])
        moments = next(row for row in catalog["moments"] if row["state"] == state)
        return masses, Decimal(moments["mean"]), Decimal(moments["variance"])
    if name == "absorption":
        return {0: Decimal(1)}, Decimal(0), Decimal(0)
    catalog = marginals[name, time]
    masses = dict(enumerate(map(Decimal, catalog["pmf"])))
    mean, variance = Decimal(catalog["mean"]), Decimal(catalog["variance"])
    if name == "conversion" and state == "y":
        total = sum(case["initial"].values())
        masses = {total - n: p for n, p in masses.items()}
        mean = total - mean
    return masses, mean, variance


def empirical_distribution(masses, counts):
    population = sum(counts.values())
    remaining = iter(sorted(counts.items()))
    point, hits = next(remaining, (math.inf, 0))
    accepted, observed = Decimal(0), 0
    for count, mass in sorted(masses.items()):
        while point <= count:
            observed += hits
            point, hits = next(remaining, (math.inf, 0))
        accepted += mass
        yield {
            "support": count,
            "analytical_pmf": mass,
            "empirical_pmf": counts[count] / population,
            "analytical_cdf": accepted,
            "empirical_cdf": observed / population,
        }


def case_data(artifact, case, selected_ids, marginals, joints):
    name, grid = case["id"], case["observation_times"]
    trajectories, moments, distributions_rows = [], [], []
    for backend in BACKENDS:
        full = read(artifact / backend / f"{name}.result.json")
        small = read(
            artifact / "beta/examples" / backend / "original" / name / "result.json"
        )
        assert small["observation_times"] == full["observation_times"] == grid
        records = full["replicates"]
        assert len(records) == (1 if name == "absorption" else 32768)
        for i in selected_ids:
            replicate = small["replicates"][i]
            assert replicate["id"] == i and replicate == records[i]
            for time, counts in zip(grid, replicate["counts"], strict=True):
                for state, value in zip(full["state_ids"], counts, strict=True):
                    trajectories.append(
                        {
                            "backend": backend,
                            "replicate_id": i,
                            "time_s": time,
                            "state": state,
                            "molecules": value,
                        }
                    )
        for index, time in enumerate(grid):
            for column, state in enumerate(full["state_ids"]):
                values = [r["counts"][index][column] for r in records]
                var = statistics.variance(values) if len(values) > 1 else None
                se = math.sqrt(var / len(values)) if var is not None else None
                masses, mean, variance = reference(case, state, time, marginals, joints)
                empirical_mean = statistics.mean(values)
                selection = {"backend": backend, "time_s": time, "state": state}
                moments.append(
                    selection
                    | {
                        "n": len(values),
                        "analytical_mean": mean,
                        "empirical_mean": empirical_mean,
                        "analytical_variance": variance,
                        "empirical_variance": var,
                        "monte_carlo_se": se,
                        "mean_minus_mcse": None if se is None else empirical_mean - se,
                        "mean_plus_mcse": None if se is None else empirical_mean + se,
                    }
                )
                distribution = list(empirical_distribution(masses, Counter(values)))
                distributions_rows.extend(selection | row for row in distribution)
    return trajectories, moments, distributions_rows


def values(rows, key):
    return [float(row[key]) for row in rows]


def network(axis, case):
    axis.set_axis_off()
    states = list(case["initial"])
    positions = {"x": (0.50, 0.50), "y": (0.70, 0.72), "z": (0.70, 0.28)}
    for state in states:
        axis.text(
            *positions[state],
            f"{state.upper()}\n{case['initial'][state]} at t=0",
            transform=axis.transAxes,
            ha="center",
            va="center",
            bbox={"boxstyle": "round,pad=.4", "fc": "#E8F1F1", "ec": "#588585"},
            zorder=3,
        )
    for channel in case["channels"]:
        source = positions[channel["from"]] if channel["from"] else (0.25, 0.66)
        target = positions[channel["to"]] if channel["to"] else (0.75, 0.46)
        unit = "s⁻¹" if channel["from"] else "events s⁻¹"
        axis.add_patch(
            FancyArrowPatch(
                source,
                target,
                transform=axis.transAxes,
                arrowstyle="-|>",
                mutation_scale=15,
                shrinkA=23,
                shrinkB=23,
                color=COLORS["reference"],
            )
        )
        x, y = ((a + b) / 2 for a, b in zip(source, target))
        axis.annotate(
            f"{channel['rate']:g} {unit}",
            (x, y),
            xycoords="axes fraction",
            xytext=(0, 7),
            textcoords="offset points",
            ha="center",
        )
    if case.get("addition"):
        addition = case["addition"]
        axis.text(
            0.5,
            0.06,
            f"+{addition['count']} X at {addition['time']:g} s",
            transform=axis.transAxes,
            ha="center",
            color=COLORS["control"],
        )


def panel_figure(path, case, curves, moments, mass):
    name = case["id"]
    states = sorted(case["initial"])
    figure = plt.figure(figsize=(15, 2.8 + 3.05 * len(states)), layout="constrained")
    grid = figure.add_gridspec(
        1 + len(states), 5, height_ratios=[0.58, *([1] * len(states))]
    )
    network(figure.add_subplot(grid[0, :]), case)
    figure.suptitle(
        f"{TITLES[name]} · P05 installed evidence", fontsize=17, fontweight="bold"
    )
    for i, state in enumerate(states, 1):
        trace, mean, variance, pmf, cdf = (
            figure.add_subplot(grid[i, j]) for j in range(5)
        )
        for backend, color in ((key, COLORS[key]) for key in BACKENDS):
            rows = [
                r for r in curves if r["backend"] == backend and r["state"] == state
            ]
            for j, replicate in enumerate(sorted({r["replicate_id"] for r in rows})):
                selected = [r for r in rows if r["replicate_id"] == replicate]
                trace.plot(
                    values(selected, "time_s"),
                    values(selected, "molecules"),
                    color=color,
                    marker=("o", "s", "^", "D")[j],
                    lw=0.65,
                    alpha=0.78,
                    label=backend.capitalize() if j == 0 else None,
                )
            selected = [
                r for r in moments if r["backend"] == backend and r["state"] == state
            ]
            se = [float(r["monte_carlo_se"] or 0) for r in selected]
            mean.errorbar(
                values(selected, "time_s"),
                values(selected, "empirical_mean"),
                yerr=se if name != "absorption" else None,
                marker="o",
                ms=3.5,
                capsize=3,
                lw=1.3,
                color=color,
                label=backend.capitalize(),
            )
            if name != "absorption":
                variance.plot(
                    values(selected, "time_s"),
                    values(selected, "empirical_variance"),
                    marker="o",
                    ms=3.5,
                    lw=1.3,
                    color=color,
                )
            final = [
                r
                for r in mass
                if r["backend"] == backend
                and r["state"] == state
                and r["time_s"] == case["observation_times"][-1]
            ]
            support = values(final, "support")
            pmf.plot(
                support,
                values(final, "empirical_pmf"),
                marker=".",
                ms=3,
                lw=1.1,
                color=color,
            )
            cdf.step(
                support,
                values(final, "empirical_cdf"),
                where="post",
                color=color,
                lw=1.3,
                marker="." if len(support) == 1 else None,
            )
        style = {"color": COLORS["reference"], "linestyle": "--", "lw": 1.4}
        mean.plot(
            values(selected, "time_s"),
            values(selected, "analytical_mean"),
            label="Analytical",
            **style,
        )
        variance.plot(
            values(selected, "time_s"), values(selected, "analytical_variance"), **style
        )
        pmf.plot(support, values(final, "analytical_pmf"), marker=".", ms=3, **style)
        cdf.step(
            support,
            values(final, "analytical_cdf"),
            where="post",
            marker="o" if len(support) == 1 else None,
            **style,
        )
        if name == "absorption":
            variance.text(
                0.5,
                0.80,
                "Empirical variance and MCSE\nunavailable (n = 1)",
                transform=variance.transAxes,
                ha="center",
                fontsize=9,
            )
        trace.set_title(f"{state.upper()} · grid observations")
        mean.set_title("Mean ± 1 MCSE")
        variance.set_title("Variance")
        pmf.set_title(f"PMF at {case['observation_times'][-1]:g} s")
        cdf.set_title(f"CDF at {case['observation_times'][-1]:g} s")
        for axis, xlabel, ylabel in (
            (trace, "Time (s)", "Molecules"),
            (mean, "Time (s)", "Molecules"),
            (variance, "Time (s)", "Molecules²"),
            (pmf, "Molecules", "Probability"),
            (cdf, "Molecules", "Cumulative probability"),
        ):
            axis.set(xlabel=xlabel, ylabel=ylabel)
        cdf.set_ylim(-0.03, 1.04)
        if i == 1:
            mean.legend(loc="best", fontsize=8)
    figure.savefig(path, metadata={"Date": None})
    plt.close(figure)


def joint_data(artifact, case, joints, statistics_report):
    rows, bounds = [], []
    receipts = {
        reader: read(artifact / f"{reader}-readback.json") for reader in BACKENDS
    }
    for backend in BACKENDS:
        base = read(artifact / backend / f"{ALLOCATION}.result.json")
        control_path = artifact / "allocation" / backend / f"{ALLOCATION}.result.json"
        control = read(control_path)
        control_hash = sha(control_path)
        for reader, outcomes in receipts.items():
            (readback,) = (
                row
                for row in outcomes
                if row["producer"] == backend and row["id"] == "balanced-allocation"
            )
            assert (
                readback["reader"] == reader and readback["route"] == "read_run_record"
            )
            assert (
                readback["status"] == "success"
                and readback["result_sha256"] == control_hash
            )
        for time in case["marginals"]:
            i = base["observation_times"].index(time)
            original = [tuple(r["counts"][i]) for r in base["replicates"]]
            corrupted = [tuple(r["counts"][i]) for r in control["replicates"]]
            assert all(
                a[0] == b[0] and sum(a) == sum(b) == 12
                for a, b in zip(original, corrupted, strict=True)
            )
            points = sorted(
                (tuple(a[:3]), Decimal(a[3])) for a in joints[time]["joint"]
            )
            mass = dict(enumerate(prob for _, prob in points))
            rank = {point: rank for rank, (point, _) in enumerate(points)}
            normal = empirical_distribution(mass, Counter(rank[a] for a in original))
            bad = empirical_distribution(mass, Counter(rank[a] for a in corrupted))
            for (point, _), a, b in zip(points, normal, bad, strict=True):
                rows.append(
                    {
                        "backend": backend,
                        "time_s": time,
                        "x": point[0],
                        "y": point[1],
                        "z": point[2],
                        "lexicographic_rank": a["support"],
                        **{
                            key: a[key]
                            for key in (
                                "analytical_pmf",
                                "empirical_pmf",
                                "analytical_cdf",
                                "empirical_cdf",
                            )
                        },
                        "control_pmf": b["empirical_pmf"],
                        "control_cdf": b["empirical_cdf"],
                    }
                )
        original = [
            r
            for r in statistics_report["comparisons"]
            if r["backend"] == backend and r["case"] == ALLOCATION
        ]
        control = next(
            r
            for r in statistics_report["allocation_controls"]
            if r["backend"] == backend
        )
        assert control["status"] == "PASS"
        for mode, series in (
            ("original", original),
            ("allocation", control["comparisons"]),
        ):
            bounds += [
                {
                    "backend": backend,
                    "series": mode,
                    "time_s": r["time"],
                    "projection": r["projection"],
                    "bound": r["bound"],
                    "limit": statistics_report["limit"],
                    "status": r["status"],
                }
                for r in series
            ]
    return rows, bounds


def joint_figure(path, backend, data, bounds):
    times = sorted({r["time_s"] for r in data})
    figure, axes = plt.subplots(
        len(times), 4, figsize=(13, 3.0 * len(times)), layout="constrained"
    )
    figure.suptitle(
        f"Competing conversion · {backend.capitalize()} allocation control\n"
        "X survival and total counts unchanged · both readers verified transport",
        fontsize=16,
        fontweight="bold",
    )
    for time, (base, mutated, cdf, compare) in zip(times, axes, strict=True):
        rows = [r for r in data if r["time_s"] == time and r["backend"] == backend]
        for axis, key, label in (
            (base, "empirical_pmf", "Original"),
            (mutated, "control_pmf", "Corrupted"),
        ):
            residual = [float(r[key]) - float(r["analytical_pmf"]) for r in rows]
            extent = max(
                abs(float(r["control_pmf"]) - float(r["analytical_pmf"])) for r in rows
            )
            scatter = axis.scatter(
                values(rows, "y"),
                values(rows, "z"),
                c=residual,
                s=47,
                cmap="RdBu_r",
                vmin=-extent,
                vmax=extent,
                marker="s",
            )
            axis.set(
                title=f"{label} at {time:g} s",
                xlabel="Y (molecules)",
                ylabel="Z (molecules)",
                aspect="equal",
            )
        figure.colorbar(
            scatter, ax=[base, mutated], label="PMF − analytical PMF", shrink=0.8
        )
        for key, label, color in (
            ("analytical_cdf", "Analytical", COLORS["reference"]),
            ("empirical_cdf", "Original", COLORS[backend]),
            ("control_cdf", "Corrupted", COLORS["control"]),
        ):
            cdf.step(
                values(rows, "lexicographic_rank"),
                values(rows, key),
                where="post",
                label=label,
                color=color,
            )
        cdf.set(
            title="Joint CDF",
            xlabel="Lexicographic (X, Y, Z) rank",
            ylabel="Cumulative probability",
        )
        projections = ("x", "y", "z", "joint-lexicographic")
        observed = {
            (r["series"], r["projection"]): r
            for r in bounds
            if r["backend"] == backend and r["time_s"] == time
        }
        for mode, offset, color in (
            ("original", -0.18, COLORS[backend]),
            ("allocation", 0.18, COLORS["control"]),
        ):
            compare.bar(
                [i + offset for i in range(4)],
                [float(observed[mode, p]["bound"]) for p in projections],
                width=0.34,
                color=color,
            )
        compare.axhline(
            float(observed["original", "x"]["limit"]),
            color=COLORS["reference"],
            linestyle="--",
        )
        compare.set(
            title="Acceptance bounds",
            ylabel="CDF distance + allowance",
            xticks=range(4),
            xticklabels=("X", "Y", "Z", "Joint"),
        )
        cdf.legend(loc="best", fontsize=8)
    figure.savefig(path, metadata={"Date": None})
    plt.close(figure)


def run(artifact):
    replay = read(artifact / "beta/examples/replay.json")
    assert replay["serial"] == replay["reciprocal_readback"] == "PASS"
    stats = read(artifact / "statistics.json")
    assert stats["status"] == "PASS"
    cases = read(FIXTURES / "cases.json")["cases"] + [
        read(FIXTURES / "competition.json")
    ]
    marginal = {(r["case"], r["time"]): r for r in read(FIXTURES / "marginals.json")}
    joint = {r["time"]: r for r in read(FIXTURES / "competition-reference.json")}
    folder = artifact / "beta/figures"
    folder.mkdir()
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9,
            "svg.hashsalt": "fenix-p05-beta",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.16,
            "axes.labelpad": 4,
        }
    )
    with localcontext() as context:
        context.prec = 62
        for case in cases:
            name = case["id"]
            case_folder = folder / name
            case_folder.mkdir()
            data = case_data(
                artifact,
                case,
                replay["trajectory_replicate_ids"][name],
                marginal,
                joint,
            )
            for filename, rows in zip(
                ("trajectories", "moments", "distributions"), data, strict=True
            ):
                export(case_folder / f"{filename}.csv", rows)
            panel_figure(case_folder / "panels.svg", case, *data)
        rows, bounds = joint_data(artifact, cases[-1], joint, stats)
        allocation = folder / ALLOCATION
        export(allocation / "joint.csv", rows)
        export(allocation / "allocation-bounds.csv", bounds)
        for backend in BACKENDS:
            joint_figure(
                allocation / f"allocation-{backend}.svg", backend, rows, bounds
            )
    fingerprints = {
        d.metadata["Name"]: {
            "version": d.version,
            "record_sha256": hashlib.sha256(
                (d.read_text("RECORD") or "").encode()
            ).hexdigest(),
        }
        for d in distributions()
    }
    (folder / "report.json").write_text(
        json.dumps(
            {
                "status": "PASS",
                "command": sys.argv,
                "python": sys.version,
                "libraries": fingerprints,
                "statistics_sha256": sha(artifact / "statistics.json"),
                "replay_sha256": sha(artifact / "beta/examples/replay.json"),
                "reference_manifest_sha256": sha(FIXTURES / "SHA256SUMS"),
                "figures_and_data": {
                    p.relative_to(folder).as_posix(): sha(p)
                    for p in sorted(folder.rglob("*"))
                    if p.is_file()
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    run(parser.parse_args().artifact)
