"""Exercise verified placement and cleanup when the P09 transfer fails."""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import download_p09_reference as reference


class TestP09Download(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.catalog = self.root / "catalog.json"
        self.destination = self.root / "reference.zip"
        self.payload = b"original archive bytes"
        self.digest = hashlib.sha256(self.payload).hexdigest()
        self.catalog.write_text(
            json.dumps({"source_artifact_sha256": self.digest}), encoding="utf-8"
        )
        catalog = patch.object(reference, "CATALOG", self.catalog)
        catalog.start()
        self.addCleanup(catalog.stop)

    def test_verified_bytes_are_installed(self):
        with patch.object(
            reference, "urlopen", return_value=io.BytesIO(self.payload)
        ) as fetch:
            self.assertEqual(reference.download(self.destination), self.digest)
        fetch.assert_called_once_with(reference.RELEASE_ASSET, timeout=60)
        self.assertEqual(self.destination.read_bytes(), self.payload)
        self.assertCountEqual(self.root.iterdir(), [self.catalog, self.destination])

    def test_altered_bytes_do_not_replace_destination(self):
        self.destination.write_bytes(b"previous download")
        with (
            patch.object(reference, "urlopen", return_value=io.BytesIO(b"altered")),
            self.assertRaisesRegex(ValueError, "SHA-256 mismatch"),
        ):
            reference.download(self.destination)
        self.assertEqual(self.destination.read_bytes(), b"previous download")
        self.assertCountEqual(self.root.iterdir(), [self.catalog, self.destination])

    def test_interrupted_transfer_leaves_no_partial_file(self):
        class InterruptedTransfer(io.BytesIO):
            def read(self, size):
                chunk = super().read(size)
                if not chunk:
                    raise ConnectionResetError("transfer interrupted")
                return chunk

        with (
            patch.object(
                reference, "urlopen", return_value=InterruptedTransfer(self.payload)
            ),
            self.assertRaisesRegex(ConnectionResetError, "transfer interrupted"),
        ):
            reference.download(self.destination)
        self.assertCountEqual(self.root.iterdir(), [self.catalog])

    def test_missing_asset_does_not_create_destination(self):
        missing = HTTPError(reference.RELEASE_ASSET, 404, "Not Found", {}, None)
        with (
            patch.object(reference, "urlopen", side_effect=missing),
            self.assertRaises(HTTPError),
        ):
            reference.download(self.destination)
        self.assertCountEqual(self.root.iterdir(), [self.catalog])


if __name__ == "__main__":
    unittest.main()
