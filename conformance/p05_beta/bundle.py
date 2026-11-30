"""Check pinned beta inputs and verify the completeness of the beta bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from runpy import run_path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
ODE_PACKET = "conformance/p05_python_ode"
SSA_PACKET = "conformance/ssa"
ODE_SHA = "938795f8bd312eee468f95c7f0eec0820d323695048bac5f427f790e8df01c58"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def references(output):
    ssa = run_path(str(ROOT / "conformance/native_ssa/verify.py"))
    ssa["verify_references"]()
    checksums = ROOT / ODE_PACKET / "SHA256SUMS"
    require(digest(checksums) == ODE_SHA, "ratified ODE checksum manifest")
    files = {f"{ODE_PACKET}/SHA256SUMS", f"{SSA_PACKET}/SHA256SUMS"}
    for manifest in (checksums, ROOT / SSA_PACKET / "SHA256SUMS"):
        for entry in manifest.read_text(encoding="ascii").splitlines():
            sha, path = entry.split("  ")
            require(digest(ROOT / path) == sha, f"pinned reference changed: {path}")
            files.add(path)
    subprocess.run(
        [sys.executable, str(ROOT / ODE_PACKET / "reference.py")], check=True
    )
    folder = output / "beta/references"
    folder.mkdir(parents=True)
    for path in sorted(files):
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target)


def verify(output):
    beta = output / "beta"
    replay = read(beta / "examples/replay.json")
    require(
        replay["serial"] == replay["reciprocal_readback"] == "PASS"
        and replay["parallel"] == "NOT RUN",
        "unexpected replay decisions",
    )
    require(
        len(replay["cases"]) == 16
        and all(row["status"] == "PASS" for row in replay["cases"]),
        "native replay coverage",
    )
    require(
        len(replay["readback"]) == 16
        and all(row["status"] == "PASS" for row in replay["readback"]),
        "reciprocal readback coverage",
    )
    ode = read(beta / "ode-packet/report.json")
    require(
        ode["status"] == "PASS"
        and len(ode["cases"]) == 7
        and sum(row["samples"] for row in ode["cases"]) == 60,
        "ODE packet coverage",
    )
    for case in ("birth", "immigration-death", "competing-conversion"):
        folder = beta / "dual" / case
        report = read(folder / "report.json")
        det = read(folder / "ode.manifest.json")
        sto = read(folder / "ssa.manifest.json")
        require(
            report["status"] == "PASS"
            and report["fir_digest"]
            == det["fir"]["digest"]
            == sto["fir_digest"]
            == digest(folder / "fir.jcs"),
            f"{case} shared FIR",
        )
        require(
            report["sources"] == det["sources"] == sto["sources"],
            f"{case} source binding",
        )
        require(
            sto["execution"]["replicate_count"] == 32768
            and sto["execution"]["max_events"] == 10000,
            f"{case} SSA settings",
        )
    report = read(beta / "figures/report.json")
    require(report["status"] == "PASS", "figures report failed")
    require(
        report["statistics_sha256"] == digest(output / "statistics.json")
        and report["replay_sha256"] == digest(beta / "examples/replay.json"),
        "figure data binding",
    )
    files = report["figures_and_data"]
    require(
        sum(name.endswith(".svg") for name in files) == 9
        and sum(name.endswith(".csv") for name in files) == 23,
        "incomplete figure set",
    )
    for name, sha in files.items():
        path = beta / "figures" / name
        require(digest(path) == sha, f"figure/data checksum {name}")
        if name.endswith(".svg"):
            require(
                ElementTree.parse(path).getroot().tag
                == "{http://www.w3.org/2000/svg}svg",
                f"invalid SVG format {name}",
            )
    fingerprint(output)


def fingerprint(output):
    entries = (
        *sorted((output / "install").glob("*")),
        output / "python-installation.json",
        output / "julia-installation.json",
        output / "beta/ode-packet/installation.json",
        output / "beta/figures/report.json",
        output / "reference-fingerprints.json",
        output / "beta/references" / ODE_PACKET / "SHA256SUMS",
    )
    require(len(list((output / "install").glob("*.whl"))) == 1, "missing runtime wheel")
    (output / "beta/fingerprints.json").write_text(
        json.dumps(
            {path.relative_to(output).as_posix(): digest(path) for path in entries},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def inventory(output):
    path = output / "inventory.json"
    recorded = read(path)
    entries = {
        entry["path"]: (entry["bytes"], entry["sha256"]) for entry in recorded["files"]
    }
    actual = {
        p.relative_to(output).as_posix(): (p.stat().st_size, digest(p))
        for p in output.rglob("*")
        if p.is_file() and p != path
    }
    require(
        len(entries) == len(recorded["files"]) and entries == actual,
        "bundle inventory mismatch",
    )
    if (output / "stages/beta-verify").read_text().strip() == "PASS":
        ode = read(output / "beta/ode-packet/report.json")
        require(
            all(ode[k] == recorded[k] for k in ("revision", "tree")),
            "ODE packet revision/tree binding",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("references", "verify", "inventory"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    task = {"references": references, "verify": verify, "inventory": inventory}[
        args.mode
    ]
    task(args.output)
