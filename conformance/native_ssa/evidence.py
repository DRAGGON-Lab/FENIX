"""Prepare transport controls and check coverage of the installed SSA evidence."""

import argparse
import hashlib
import json
from pathlib import Path

from verify import (
    PROFILES,
    REFERENCES,
    grid_bits,
    load,
    registered_cases,
    require,
    sha,
    write,
)


def allocation(output, backend):
    folder = output / "allocation" / backend
    folder.mkdir(parents=True)
    case = "competing-conversion"
    original = output / backend
    manifest = load(original / f"{case}.manifest.json")
    result = load(original / f"{case}.result.json")
    # Rotate the fixed six-of-twelve mask by replicate ID. Each successive
    # conversion consumes its next bit, preserving both product monotonicities.
    mask = 0x03F
    for row in result["replicates"]:
        offset = row["id"] % 12
        for index, (x, _, _) in enumerate(row["counts"]):
            converted = 12 - x
            y = sum((mask >> ((offset + bit) % 12)) & 1 for bit in range(converted))
            updated = [x, y, converted - y]
            row["counts"][index] = updated
            row["observables"][index] = updated.copy()
    path = folder / f"{case}.result.json"
    raw = (json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n").encode()
    path.write_bytes(raw)
    manifest["result_sha256"] = sha(raw)
    write(folder / f"{case}.manifest.json", manifest)


def mutations(output, producer, index):
    original = output / "transport" / producer

    def add(
        name,
        base="transport",
        *,
        layer,
        expected="input",
        manifest=None,
        result=None,
        rehash=True,
    ):
        folder = output / "mutations" / producer / name
        folder.mkdir(parents=True)
        value = load(original / f"{base}.manifest.json")
        if manifest:
            manifest(value)
        payload = original / f"{base}.result.json"
        if payload.exists():
            raw = payload.read_bytes()
            if result:
                changed = json.loads(raw)
                result(changed)
                raw = (json.dumps(changed, allow_nan=False) + "\n").encode()
                if rehash:
                    value["result_sha256"] = sha(raw)
            (folder / "result.json").write_bytes(raw)
        write(folder / "manifest.json", value)
        index.append(
            {
                "id": name,
                "producer": producer,
                "base": base,
                "layer": layer,
                "expected": expected,
            }
        )

    add(
        "missing-replicate",
        layer="result coverage",
        result=lambda r: r["replicates"].pop(),
    )
    add(
        "duplicate-replicate",
        layer="replicate order",
        result=lambda r: r["replicates"].__setitem__(1, r["replicates"][0]),
    )
    add(
        "reordered-replicates",
        layer="replicate order",
        result=lambda r: r["replicates"].reverse(),
    )
    add(
        "reordered-states",
        "multi-state",
        layer="state ordering",
        result=lambda r: r["state_ids"].reverse(),
    )
    add(
        "stale-binding",
        layer="source binding",
        expected="source-identity",
        manifest=lambda m: m["sources"]["experiment"].update(revision=99),
    )
    add(
        "wrong-seed",
        layer="execution binding",
        expected="source-identity",
        manifest=lambda m: m["execution"].update(root_seed="f" * 32),
    )
    add(
        "wrong-budget",
        layer="execution binding",
        expected="source-identity",
        manifest=lambda m: m["execution"].update(max_events=1),
    )
    add(
        "wrong-stream-policy",
        layer="manifest RNG policy",
        manifest=lambda m: m["backend"].update(stream_policy="other"),
    )
    add(
        "wrong-rng-version",
        layer="installation provenance",
        expected="provenance",
        manifest=lambda m: m["backend"].update(rng_version="other"),
    )
    add(
        "wrong-counter",
        layer="reaction budget",
        manifest=lambda m: m["reaction_counts"].__setitem__(0, 1),
    )
    add(
        "missing-counter",
        layer="result coverage",
        manifest=lambda m: m["reaction_counts"].pop(),
    )
    add(
        "invalid-count",
        layer="result count/observable validation",
        result=lambda r: r["replicates"][0]["counts"][1].__setitem__(0, -1),
    )

    def corrupted(result):
        result["replicates"][0]["observables"][1][0] = 1

    add(
        "corruption",
        layer="result hash",
        expected="source-identity",
        result=corrupted,
        rehash=False,
    )
    add("rehashed-corruption", layer="observable correspondence", result=corrupted)
    add(
        "signed-grid-result",
        "signed-grid",
        layer="result grid bits",
        expected="source-identity",
        result=lambda r: r.update(observation_times=[0.0]),
    )
    add(
        "signed-grid-manifest",
        "signed-grid",
        layer="execution grid bits",
        expected="source-identity",
        manifest=lambda m: m["execution"].update(observation_times=[0.0]),
    )
    add(
        "failure-replicate-progress",
        "execution-failure",
        layer="failure progress",
        manifest=lambda m: m.update(failed_replicate=0),
    )
    add(
        "failure-budget-progress",
        "execution-failure",
        layer="failure progress",
        manifest=lambda m: m.update(applied_events=0),
    )
    add(
        "failure-clock-progress",
        "execution-failure",
        layer="failure progress",
        manifest=lambda m: m.update(last_clock=0),
    )


def prepare(output):
    index = []
    for producer in PROFILES:
        allocation(output, producer)
        mutations(output, producer, index)
    write(output / "mutations" / "index.json", index)


def witness_coverage(output, backend):
    catalog = load(REFERENCES / "controls.json")
    require(
        [len(catalog[key]) for key in ("rejection", "selection", "boundary")]
        == [23, 4, 11],
        "incorrect pinned witness counts",
    )
    expected = {(kind, row["id"]) for kind, rows in catalog.items() for row in rows}
    vectors = load(REFERENCES / "rng-vectors.json")
    expected |= {
        ("philox", f"published-{i}") for i, _ in enumerate(vectors["published"])
    }
    expected |= {
        ("philox", f"stream-{i}")
        for i, row in enumerate(vectors["streams"])
        if row["backend"] == PROFILES[backend]
    }
    rows = [
        json.loads(line)
        for line in (output / f"{backend}-witnesses.jsonl").read_text().splitlines()
    ]
    keys = {(row["kind"], row["id"]) for row in rows}
    require(
        len(rows) == len(keys) and keys == expected,
        f"{backend} duplicate or missing witnesses",
    )
    require(
        all(row["expected"] == row["observed"] and row["route"] for row in rows),
        f"{backend} witness disagreement",
    )
    return dict(
        sorted(
            (kind, sum(key[0] == kind for key in keys))
            for kind in ("rejection", "selection", "boundary", "philox")
        )
    )


def expected_receipts(output):
    receipts = {}
    for producer in PROFILES:
        folders = [
            (
                output / producer,
                [(case["id"], case["id"]) for case in registered_cases()],
            ),
            (
                output / "allocation" / producer,
                [("competing-conversion", "balanced-allocation")],
            ),
            (
                output / "transport" / producer,
                [
                    (name, name)
                    for name in (
                        "transport",
                        "multi-state",
                        "signed-grid",
                        "execution-failure",
                        "malformed",
                        "stale-source",
                    )
                ],
            ),
        ]
        for folder, pairs in folders:
            for file_id, label in pairs:
                manifest = (folder / f"{file_id}.manifest.json").read_bytes()
                result = folder / f"{file_id}.result.json"
                record = json.loads(manifest)
                receipts[producer, label] = {
                    "manifest_sha256": sha(manifest),
                    "result_sha256": sha(result.read_bytes())
                    if result.exists()
                    else None,
                    "status": record["status"],
                    "grid_bits": [
                        bits.hex()
                        for bits in grid_bits(record["execution"]["observation_times"])
                    ],
                    "route": (
                        "read_preflight_record"
                        if file_id in ("malformed", "stale-source")
                        else "read_run_record"
                    ),
                }
    return receipts


def coverage(output):
    expected = expected_receipts(output)
    mutations = load(output / "mutations/index.json")
    expected_mutations = {(r["producer"], r["id"]): r for r in mutations}
    require(
        len(mutations) == len(expected_mutations) == 38,
        "incomplete reciprocal mutation inventory",
    )
    require(
        load(output / "python-identity.json") == load(output / "julia-identity.json"),
        "identity control receipts differ",
    )
    report = {}
    for backend in PROFILES:
        rows = load(output / f"{backend}-readback.json")
        keys = {(row["producer"], row["id"]) for row in rows}
        require(
            len(rows) == len(keys)
            and keys == expected.keys() | expected_mutations.keys(),
            f"{backend}: duplicate or missing reciprocal receipts",
        )
        for row in rows:
            key = row["producer"], row["id"]
            require(row["reader"] == backend, "wrong reader in receipt")
            if key in expected:
                require(
                    all(row[field] == value for field, value in expected[key].items()),
                    f"readback receipt mismatch: {key}",
                )
            else:
                mutation = expected_mutations[key]
                require(
                    all(row[field] == value for field, value in mutation.items())
                    and row["observed"] == mutation["expected"],
                    f"mutation mismatch: {key}",
                )
        report[backend] = {
            "records": len(expected),
            "mutations": len(expected_mutations),
            "witnesses": witness_coverage(output, backend),
        }
    write(output / "coverage.json", report)


def inventory(output, revision, tree):
    files = []
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path == output / "inventory.json":
            continue
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append(
            {
                "path": path.relative_to(output).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": digest,
            }
        )
    write(
        output / "inventory.json", {"revision": revision, "tree": tree, "files": files}
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "coverage", "inventory"))
    parser.add_argument("output", type=Path)
    parser.add_argument("revision", nargs="?")
    parser.add_argument("tree", nargs="?")
    args = parser.parse_args()
    if args.mode == "inventory":
        inventory(args.output, args.revision, args.tree)
    else:
        {"prepare": prepare, "coverage": coverage}[args.mode](args.output)
