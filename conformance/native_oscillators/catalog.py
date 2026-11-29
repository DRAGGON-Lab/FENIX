"""Resolve the approved catalog into explicit runtime and evidence operations."""

import hashlib
import json
from pathlib import Path

from prepare import SPEC
from strict import write_json

CATALOG = SPEC / "catalog"
CATALOG_SHA256 = "e6ffa823722d4bd0e972d5311175f7e88cbb9ae88ed33c14d401664615142c0a"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def rows():
    raw = (CATALOG / "catalog.json").read_bytes()
    if digest(raw) != CATALOG_SHA256:
        raise ValueError("approved P10 catalog fingerprint differs")
    entries = json.loads(raw)["cases"]
    if len(entries) != 81 or len({entry["id"] for entry in entries}) != 81:
        raise ValueError("P10 catalog coverage differs")
    for entry in entries:
        if digest((CATALOG / entry["input"]).read_bytes()) != entry["sha256"]:
            raise ValueError(f"{entry['id']}: catalog input fingerprint differs")
    return entries


def routes():
    resolved = []
    for entry in rows():
        companions = dict(entry["companions"])
        path = CATALOG / entry["input"]
        stage = entry["expected"]["stage"]
        operation = entry["kind"]
        if stage in ("independent_reference", "study"):
            operation = stage
        elif stage == "installed_legacy":
            operation = "legacy"
        elif operation == "bioir":
            try:
                operation = json.loads(path.read_bytes())["content"]["kind"].lower()
            except (UnicodeDecodeError, ValueError):
                operation = "experiment" if "design" in companions else "design"
        elif operation == "ode-result":
            template = (
                "three-strain"
                if entry["id"] in {"scoped-result", "wrong-result-scope"}
                else path.parent.name
            )
            companions.setdefault("fir", f"../examples/{template}/fir.json")
        elif operation == "run-manifest":
            template = (
                "three-strain" if path.parent.name == "three-strain" else "single-cell"
            )
            for kind in ("design", "experiment", "result"):
                filename = (
                    "zero-grid.result.json" if kind == "result" else f"{kind}.json"
                )
                companions.setdefault(kind, f"../examples/{template}/{filename}")
        resolved.append(entry | {"operation": operation, "companions": companions})
    return resolved


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    write_json(parser.parse_args().output / "catalog-routes.json", routes())
