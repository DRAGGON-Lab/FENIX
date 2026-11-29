"""Bind the native conformance and demonstration files to the tested Git tree."""

import argparse
import hashlib
import subprocess
from pathlib import Path

from prepare import ROOT
from strict import write_json

PATHS = (
    ".github/workflows/native-oscillator-integration.yml",
    "packages/python",
    "packages/julia",
    "spec/oscillators",
    "conformance/julia_ode",
    "conformance/oscillators",
    "conformance/native_oscillators",
)


def fingerprint(raw):
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def inventory(output, revision):
    tree = subprocess.check_output(
        ["git", "rev-parse", f"{revision}^{{tree}}"], cwd=ROOT, text=True
    ).strip()
    changes = subprocess.check_output(
        ["git", "status", "--porcelain", "--", *PATHS], cwd=ROOT, text=True
    )
    if changes:
        raise ValueError(f"conformance source differs from tested tree\n{changes}")
    source = (
        subprocess.check_output(
            ["git", "ls-tree", "-r", "-z", "--name-only", revision, "--", *PATHS],
            cwd=ROOT,
        )
        .decode()
        .split("\0")[:-1]
    )
    return {
        "revision": revision,
        "tree": tree,
        "source": {name: fingerprint((ROOT / name).read_bytes()) for name in source},
        "evidence": {
            str(path.relative_to(output)): fingerprint(path.read_bytes())
            for path in sorted(output.rglob("*"))
            if path.is_file()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("revision")
    args = parser.parse_args()
    write_json(args.output / "inventory.json", inventory(args.output, args.revision))
