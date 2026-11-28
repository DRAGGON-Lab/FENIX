"""Fingerprint the reviewed source inputs and strict feasibility artifacts."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def fingerprint(path):
    raw = path.read_bytes()
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def main(folder):
    paths = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            "spec/oscillators",
            "conformance/oscillators",
            "conformance/julia_ode/Manifest.toml",
            "packages/python/uv.lock",
            ".github/workflows/repressilator-candidate.yml",
        ],
        cwd=ROOT,
    )
    items = [name.decode() for name in paths.split(b"\0") if name]
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    inventory = {
        "revision": revision,
        "working_tree_matches_revision": all(
            subprocess.run(
                ["git", "diff", "--quiet", "HEAD", "--", name], cwd=ROOT, check=False
            ).returncode
            == 0
            for name in items
        ),
        "source": {name: fingerprint(ROOT / name) for name in items},
        "study": {
            path.name: fingerprint(path)
            for path in sorted(folder.iterdir())
            if path.is_file() and path.name != "inventory.json"
        },
    }
    archive_receipt = folder / "p09-archive.json"
    inventory["verified_p09_archive"] = (
        json.loads(archive_receipt.read_bytes()) if archive_receipt.is_file() else None
    )
    with (folder / "inventory.json").open("x") as output:
        json.dump(inventory, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
