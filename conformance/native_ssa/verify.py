"""Recompute the P05 verdict from raw records and pinned analytical references."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import struct
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFERENCES = ROOT / "conformance/ssa"
REFERENCE_DIGEST = "63193a726c4999594a4b0877c6feb3524dda4c02623a6f11ef260718668fbc7a"
PROFILES = {name: f"{name}-direct-ssa/0.1.0" for name in ("python", "julia")}
REPLICATES = 32_768
BUDGET = 10_000
FAMILY = 38
ALPHA = Decimal("0.01")
ETA = Decimal("1e-25")
LIMIT = Decimal("0.03")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def unique_object(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), "duplicate JSON member")
    return value


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def verify_references():
    raw = (REFERENCES / "SHA256SUMS").read_bytes()
    require(sha(raw) == REFERENCE_DIGEST, "pinned SHA256SUMS digest mismatch")
    entries = {}
    for line in raw.decode("ascii").splitlines():
        digest, name = line.split("  ")
        require(name not in entries, f"duplicate reference {name}")
        require(sha((ROOT / name).read_bytes()) == digest, f"reference mismatch {name}")
        entries[name] = digest
    require(len(entries) == 21, "incomplete reference inventory")
    return {"sha256": REFERENCE_DIGEST, "entries": entries}


def registered_cases():
    return [
        *load(REFERENCES / "cases.json")["cases"],
        load(REFERENCES / "competition.json"),
    ]


def grid_bits(values):
    require(all(type(value) in (int, float) for value in values), "invalid grid token")
    return tuple(struct.pack(">d", value) for value in values)


def expected_execution(case, profile):
    name = case["id"]
    return {
        "kind": "SSAExecutionSpec",
        "schema_version": "0.1.0",
        "profile": profile,
        "root_seed": sha(b"fenix.p05.conformance.seed.v1\0" + name.encode("ascii"))[
            :32
        ],
        "observation_times": case["observation_times"],
        "replicate_count": 1 if name == "absorption" else REPLICATES,
        "max_events": 0 if name == "absorption" else BUDGET,
    }


def expected_model(case):
    initial = case["initial"]
    names = sorted(initial)
    parameters, reactions = [], []
    for index, channel in enumerate(case["channels"]):
        src, dst = channel["from"], channel["to"]
        key = f"k{index}"
        parameters.append(
            {
                "id": key,
                "unit": "events/s" if src is None else "1/s",
                "value": channel["rate"],
            }
        )
        changes = {
            state: delta for state, delta in ((src, -1), (dst, 1)) if state is not None
        }
        reactions.append(
            {
                "id": f"r{index}",
                "reactants": [] if src is None else [{"state": src, "count": 1}],
                "products": [] if dst is None else [{"state": dst, "count": 1}],
                "updates": [{"state": s, "delta": changes[s]} for s in sorted(changes)],
                "microscopic_rate": key,
                "deterministic_flux": None,
            }
        )
    schedule = []
    if "addition" in case:
        addition = case["addition"]
        schedule.append(
            {
                "time": addition["time"],
                "additions": [{"state": "x", "count": addition["count"]}],
            }
        )
    return {
        "schema_version": "0.4.0",
        "time_unit": "s",
        "compartment": {"volume": 1, "unit": "L"},
        "states": [
            {"id": s, "unit": "molecule", "initial_count": initial[s]} for s in names
        ],
        "parameters": parameters,
        "reactions": reactions,
        "equations": [],
        "observables": [{"id": s, "state": s} for s in names],
        "interventions": schedule,
        "capabilities": {"ode": False, "ssa": True},
    }


def record_files(folder, case):
    stem = folder / case["id"]
    manifest = load(stem.with_suffix(".manifest.json"))
    require(manifest["status"] == "success", f"configured replicate failed: {manifest}")
    path = stem.with_suffix(".result.json")
    require(
        sha(path.read_bytes()) == manifest["result_sha256"], "result byte hash mismatch"
    )
    return manifest, load(path)


def validate_samples(case, execution, result, counters):
    name = case["id"]
    grid = execution["observation_times"]
    initial = [case["initial"][s] for s in sorted(case["initial"])]
    names = sorted(case["initial"])
    require(result["state_ids"] == result["observable_ids"] == names, "wrong ID order")
    require(
        grid_bits(result["observation_times"]) == grid_bits(grid), "wrong grid bits"
    )
    rows = result["replicates"]
    require(
        len(rows) == len(counters) == execution["replicate_count"], "missing replicates"
    )
    for rid, (row, events) in enumerate(zip(rows, counters, strict=True)):
        require(
            type(row["id"]) is int and row["id"] == rid, f"replicate order at {rid}"
        )
        require(
            type(events) is int and 0 <= events <= execution["max_events"],
            f"budget at {rid}",
        )
        counts, observations = row["counts"], row["observables"]
        require(
            len(counts) == len(observations) == len(grid), f"grid coverage at {rid}"
        )
        require(counts[0] == initial, f"initial counts at {rid}")
        minimum = 0
        previous = initial
        previous_time = grid[0]
        for time, state, observed in zip(grid, counts, observations, strict=True):
            require(
                len(state) == len(observed) == len(names)
                and all(type(n) is int and 0 <= n < 2**53 for n in state + observed)
                and state == observed,
                f"integer support or observable mapping at {rid}, {time}",
            )
            x = state[0]
            change = x - previous[0]
            if name == "birth":
                require(change >= 0, f"birth monotonicity at {rid}, {time}")
            elif name == "addition":
                add = case["addition"]
                increase = add["count"] if previous_time < add["time"] <= time else 0
                change -= increase
                require(change <= 0, f"scheduled death monotonicity at {rid}, {time}")
            elif name != "immigration-death":
                require(change <= 0, f"survivor monotonicity at {rid}, {time}")
                require(
                    sum(state) == sum(initial) if len(names) > 1 else True,
                    f"conservation at {rid}, {time}",
                )
                require(
                    all(n >= p for n, p in zip(state[1:], previous[1:], strict=True)),
                    f"product monotonicity at {rid}, {time}",
                )
            minimum += abs(change)
            previous, previous_time = state, time
        if name == "immigration-death":
            require(
                events >= minimum and (events - minimum) % 2 == 0,
                f"event counter at {rid}",
            )
        else:
            require(events == minimum, f"event counter at {rid}")
    return rows


def cdf(samples, masses, reference_moments=None):
    counts = Counter(samples)
    n = len(samples)
    with localcontext() as ctx:
        ctx.prec = 65
        observed = 0
        retained = distance = Decimal(0)
        for jump in sorted(counts.keys() | masses.keys()):
            observed += counts[jump]
            retained += masses.get(jump, Decimal(0))
            distance = max(distance, abs(Decimal(observed) / n - retained))
        epsilon = ((Decimal(2 * FAMILY) / ALPHA).ln() / (2 * n)).sqrt()
        bound = distance + epsilon + ETA
        if reference_moments is None:
            mean = sum(k * p for k, p in masses.items())
            variance = sum((k - mean) ** 2 * p for k, p in masses.items())
            reference_moments = (str(mean), str(variance))
    return {
        "distance": str(distance),
        "epsilon": str(epsilon),
        "eta": str(ETA),
        "bound": str(bound),
        "status": "PASS" if bound <= LIMIT else "FAIL",
        "mean": statistics.mean(samples),
        "variance": statistics.variance(samples),
        "reference_mean": reference_moments[0],
        "reference_variance": reference_moments[1],
    }


def case_comparisons(case, rows):
    case_id = case["id"]
    grid = case["observation_times"]
    marginal = {
        (row["case"], row["time"]): row for row in load(REFERENCES / "marginals.json")
    }
    joint = {
        row["time"]: row for row in load(REFERENCES / "competition-reference.json")
    }
    for time in case["marginals"]:
        vectors = [tuple(row["counts"][grid.index(time)]) for row in rows]
        if case_id != "competing-conversion":
            row = marginal[case_id, time]
            masses = dict(enumerate(map(Decimal, row["pmf"])))
            yield {"time": time, "projection": "x"} | cdf(
                [v[0] for v in vectors],
                masses,
                (row["mean"], row["variance"]),
            )
            continue
        oracle = joint[time]
        table = {tuple(entry[:3]): Decimal(entry[3]) for entry in oracle["joint"]}
        order = sorted(table, key=lambda triple: triple[:2])
        rank = {vector: i for i, vector in enumerate(order)}
        require(len(rank) == 91, "incomplete competing support")
        for i, (state, moments) in enumerate(
            zip(("x", "y", "z"), oracle["moments"], strict=True)
        ):
            require(moments["state"] == state, "unexpected reference moment order")
            with localcontext() as ctx:
                ctx.prec = 65
                masses = {
                    k: sum(p for triple, p in table.items() if triple[i] == k)
                    for k in range(13)
                }
            yield {"time": time, "projection": state} | cdf(
                [v[i] for v in vectors],
                masses,
                (moments["mean"], moments["variance"]),
            )
        yield {"time": time, "projection": "joint-lexicographic"} | cdf(
            [rank[v] for v in vectors],
            dict(enumerate(table[v] for v in order)),
        )


def primary_case(output, backend, case):
    folder = output / backend
    name = case["id"]
    manifest, result = record_files(folder, case)
    spec = expected_execution(case, PROFILES[backend])
    exported = load(folder / f"{name}.execution.json")
    require(exported == manifest["execution"] == spec, "execution settings mismatch")
    require(
        grid_bits(exported["observation_times"])
        == grid_bits(spec["observation_times"])
        == grid_bits(manifest["execution"]["observation_times"]),
        "execution grid bits",
    )
    expected = expected_model(case)
    identity = (folder / f"{name}.fir.jcs").read_bytes()
    require(
        json.loads(identity)
        == {
            "domain": "fenix.fir",
            "canonicalization_version": "0.4.0",
            "model": expected,
        },
        "incorrect FIR identity projection",
    )
    peer = "julia" if backend == "python" else "python"
    require(
        identity == (output / peer / f"{name}.fir.jcs").read_bytes(),
        "different FIR bytes",
    )
    require(sha(identity) == manifest["fir_digest"], "incorrect FIR digest")
    require(
        load(folder / f"{name}.fir.json")
        == {
            "model": expected,
            "provenance": manifest["sources"],
        },
        "incorrect FIR envelope",
    )
    expected_backend = load(output / f"{backend}-installation.json")["backend"]
    require(manifest["backend"] == expected_backend, "producer provenance mismatch")
    rows = validate_samples(case, spec, result, manifest["reaction_counts"])
    return len(rows), [
        {"backend": backend, "case": name} | row for row in case_comparisons(case, rows)
    ]


def control_case(output, backend, case, originals):
    manifest, mutated = record_files(output / "allocation" / backend, case)
    original_manifest, original = record_files(output / backend, case)
    require(
        manifest == original_manifest | {"result_sha256": manifest["result_sha256"]},
        "allocation control changed manifest provenance, settings or counters",
    )
    rows = validate_samples(
        case, manifest["execution"], mutated, manifest["reaction_counts"]
    )
    for before, after in zip(original["replicates"], rows, strict=True):
        require(
            [r[0] for r in before["counts"]] == [r[0] for r in after["counts"]],
            "allocation control changed X trajectory",
        )
    comparisons = list(case_comparisons(case, rows))
    expected_x = [
        {k: v for k, v in row.items() if k not in ("backend", "case")}
        for row in originals
        if row["projection"] == "x"
    ]
    require(
        [r for r in comparisons if r["projection"] == "x"] == expected_x,
        "allocation changed X statistical comparisons",
    )
    require(len(comparisons) == 8, "incorrect allocation comparison coverage")
    passed = all(
        row["status"] == ("PASS" if row["projection"] == "x" else "FAIL")
        for row in comparisons
    )
    return {
        "backend": backend,
        "status": "PASS" if passed else "FAIL",
        "comparisons": comparisons,
    }


def compare(output):
    comparisons, errors, controls = [], [], []
    counts, maxima = {}, {}
    cases = registered_cases()
    for backend in PROFILES:
        count = 0
        acceptance = []
        for case in cases:
            name = case["id"]
            try:
                replicas, rows = primary_case(output, backend, case)
                if name != "absorption":
                    count += replicas
                acceptance.extend(rows)
            except (OSError, ValueError, KeyError, TypeError) as error:
                errors.append({"backend": backend, "case": name, "error": str(error)})
        counts[backend] = count
        if len(acceptance) != 19 or count != 196_608:
            errors.append(
                {"backend": backend, "error": "incomplete stochastic coverage"}
            )
        if acceptance:
            maxima[backend] = max(acceptance, key=lambda row: Decimal(row["bound"]))
        comparisons.extend(acceptance)
        try:
            controls.append(
                control_case(
                    output,
                    backend,
                    cases[-1],
                    [
                        row
                        for row in acceptance
                        if row["case"] == "competing-conversion"
                    ],
                )
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(
                {
                    "backend": backend,
                    "control": "balanced allocation",
                    "error": str(error),
                }
            )
    passed = (
        not errors
        and len(comparisons) == FAMILY
        and all(row["status"] == "PASS" for row in comparisons + controls)
    )
    write(
        output / "statistics.json",
        {
            "status": "PASS" if passed else "FAIL",
            "family_size": FAMILY,
            "alpha": str(ALPHA),
            "eta": str(ETA),
            "limit": str(LIMIT),
            "stochastic_replicates": counts,
            "stochastic_total": sum(counts.values()),
            "comparisons": comparisons,
            "maxima": maxima,
            "allocation_controls": controls,
            "errors": errors,
        },
    )
    require(passed, "P05 statistical gate failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("references", "compare"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    fingerprints = verify_references()
    if args.mode == "references":
        write(args.output / "reference-fingerprints.json", fingerprints)
    else:
        compare(args.output)
