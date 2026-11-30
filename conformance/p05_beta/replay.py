"""Exercise native serial replay and reciprocal readback in fresh processes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import subprocess
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = "examples/p05/ssa_example."
FAILURE = "execution-failure"
BACKENDS = ("python", "julia")


def load(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(
        json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def hashes(path):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(path.iterdir())
        if p.is_file()
    }


def clock_bits(clock):
    return struct.pack(">d", clock).hex()


def expect(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(folder):
    manifest = load(folder / "manifest.json")
    common = {k: manifest[k] for k in ("execution", "sources", "fir_digest", "backend")}
    common["grid_bits"] = [
        clock_bits(t) for t in common["execution"]["observation_times"]
    ]
    if manifest["status"] == "success":
        record = load(folder / "result.json")
        counters = manifest["reaction_counts"]
        with (folder / "observations.csv").open(newline="", encoding="utf-8") as stream:
            csv_rows = list(csv.reader(stream))
        expected = [["replicate_id", "time_s", "quantity", "id", "molecules"]]
        for row in record["replicates"]:
            for index, time in enumerate(record["observation_times"]):
                for quantity, ids, values in (
                    ("state", record["state_ids"], row["counts"][index]),
                    ("observable", record["observable_ids"], row["observables"][index]),
                ):
                    expected.extend(
                        [str(row["id"]), float(time), quantity, name, str(value)]
                        for name, value in zip(ids, values, strict=True)
                    )
        actual = [csv_rows[0]] + [[r[0], float(r[1]), *r[2:]] for r in csv_rows[1:]]
        expect(actual == expected, f"CSV does not describe the raw record at {folder}")
        expect(
            [r["id"] for r in record["replicates"]]
            == list(range(common["execution"]["replicate_count"])),
            f"unexpected replicate IDs at {folder}",
        )
        return common | {"status": "success", "reaction_counts": counters}
    expect(not (folder / "result.json").exists(), f"failure has a result at {folder}")
    progress = {
        k: manifest[k]
        for k in (
            "status",
            "phase",
            "category",
            "completed_replicates",
            "failed_replicate",
            "applied_events",
        )
    }
    return common | progress | {"last_clock_bits": clock_bits(manifest["last_clock"])}


def run(artifact, wheel_python, julia, archive, project):
    refs = run_path(str(ROOT / "conformance/native_ssa/verify.py"))
    refs["verify_references"]()
    cases = {case["id"]: case for case in refs["registered_cases"]()}
    case_ids = [*cases, FAILURE]
    target = artifact / "beta/examples"
    target.mkdir(parents=True)
    examples = {
        "python": [
            wheel_python,
            "-I",
            str(archive / "packages/python" / (EXAMPLES + "py")),
        ],
        "julia": [
            julia,
            "--startup-file=no",
            f"--project={project}",
            str(archive / "packages/julia" / (EXAMPLES + "jl")),
        ],
    }
    report = {
        "serial": "NOT RUN",
        "parallel": "NOT RUN",
        "reciprocal_readback": "NOT RUN",
        "parallel_reason": "The installed profiles expose serial execution.",
        "replicates": {name: 1 if name == "absorption" else 32 for name in cases},
        "trajectory_replicate_ids": {
            name: [0] if name == "absorption" else [0, 1, 2, 3] for name in cases
        },
        "installations": {
            backend: load(artifact / f"{backend}-installation.json")
            for backend in BACKENDS
        },
        "commands": [],
        "cases": [],
        "readback": [],
    }
    path = target / "replay.json"
    write(path, report)

    def execute(arguments, logname):
        report["commands"].append(arguments)
        write(path, report)
        with (target / f"{logname}.log").open("w", encoding="utf-8") as log:
            subprocess.run(arguments, check=True, stdout=log, stderr=subprocess.STDOUT)

    try:
        report["serial"] = "FAIL"
        for backend in BACKENDS:
            producer = target / backend
            producer.mkdir()
            for trial in ("original", "repeat"):
                execute(
                    [*examples[backend], "run", "all", str(producer / trial)],
                    f"{backend}-{trial}",
                )
            for name in case_ids:
                original, repeat = (
                    producer / trial / name for trial in ("original", "repeat")
                )
                before, after = map(fingerprint, (original, repeat))
                before_hashes, after_hashes = map(hashes, (original, repeat))
                fields = sorted(
                    k for k in set(before) | set(after) if before.get(k) != after.get(k)
                )
                files = sorted(
                    k
                    for k in set(before_hashes) | set(after_hashes)
                    if before_hashes.get(k) != after_hashes.get(k)
                )
                previous = (
                    load(artifact / "transport" / backend / f"{FAILURE}.manifest.json")
                    if name == FAILURE
                    else load(artifact / backend / f"{name}.manifest.json")
                )
                expected = previous["execution"].copy()
                if name != FAILURE:
                    expected["replicate_count"] = report["replicates"][name]
                expect(
                    before["execution"] == expected,
                    f"{backend}/{name} settings differ from the registered case",
                )
                expect(
                    all(
                        before[k] == previous[k]
                        for k in ("sources", "fir_digest", "backend")
                    ),
                    f"{backend}/{name} changed source, FIR or RNG binding",
                )
                if name == FAILURE:
                    expect(
                        before["status"] == "failure"
                        and before["last_clock_bits"]
                        == clock_bits(previous["last_clock"]),
                        f"{backend} failure clock differs from the registered control",
                    )
                    expect(
                        all(
                            before[k] == previous[k]
                            for k in (
                                "status",
                                "phase",
                                "category",
                                "completed_replicates",
                                "failed_replicate",
                                "applied_events",
                            )
                        ),
                        f"{backend} failure progress differs from the registered control",
                    )
                passed = not fields and not files
                report["cases"].append(
                    {
                        "case": name,
                        "backend": backend,
                        "status": "PASS" if passed else "FAIL",
                        "original": before,
                        "repeat": after,
                        "different_fields": fields,
                        "different_files": files,
                        "original_hashes": before_hashes,
                        "repeat_hashes": after_hashes,
                    }
                )
                expect(passed, f"{backend}/{name} did not replay")
        report["serial"] = "PASS"
        report["reciprocal_readback"] = "FAIL"
        for reader, producer in (("python", "julia"), ("julia", "python")):
            folder = target / producer / "original"
            logname = f"{reader}-reads-{producer}"
            before = {case: hashes(folder / case) for case in case_ids}
            execute([*examples[reader], "read", str(folder)], logname)
            receipts = [
                json.loads(line)
                for line in (target / f"{logname}.log").read_text().splitlines()
            ]
            expect(
                {v["case"] for v in receipts} == set(case_ids)
                and len(receipts) == len(case_ids),
                f"{reader} reciprocal receipts do not cover all cases",
            )
            for receipt in receipts:
                case = receipt["case"]
                expect(
                    receipt["status"] == "PASS"
                    and receipt["manifest_sha256"] == before[case]["manifest.json"]
                    and receipt["result_sha256"] == before[case].get("result.json"),
                    f"{reader} changed bytes for {producer}/{case}",
                )
                expect(
                    before[case] == hashes(folder / case),
                    f"{reader} changed inputs or outputs",
                )
                report["readback"].append(
                    {"reader": reader, "producer": producer} | receipt
                )
        report["reciprocal_readback"] = "PASS"
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        report["error"] = str(error)
        raise
    finally:
        write(path, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("wheel_python")
    parser.add_argument("julia")
    parser.add_argument("archive", type=Path)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    run(args.artifact, args.wheel_python, args.julia, args.archive, args.project)
