"""Download the accepted P09 reference ZIP and verify it before installing it."""

import argparse
import hashlib
import http.client
import json
import tempfile
from pathlib import Path
from urllib.request import urlopen

RELEASE_ASSET = (
    "https://github.com/DRAGGON-Lab/FENIX/releases/download/"
    "p09-reference-v1/p09-study.zip"
)
CATALOG = (
    Path(__file__).resolve().parents[1]
    / "spec/oscillators/examples/positive-time/catalog.json"
)


def download(destination):
    expected = json.loads(CATALOG.read_text(encoding="utf-8"))["source_artifact_sha256"]
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        archive = Path(directory) / "p09-study.zip"
        with (
            urlopen(RELEASE_ASSET, timeout=60) as response,
            archive.open("wb") as output,
        ):
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != expected:
            raise ValueError(
                f"P09 archive SHA-256 mismatch (expected {expected}, got {actual})"
            )
        archive.replace(destination)
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        digest = download(args.destination)
    except (OSError, ValueError, http.client.HTTPException) as error:
        parser.exit(1, f"P09 archive download failed: {error}\n")
    print(f"Verified P09 archive SHA-256 {digest} at {args.destination}")


if __name__ == "__main__":
    main()
