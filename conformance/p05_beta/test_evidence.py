"""Focused positive and negative tests for the beta evidence tooling."""

import hashlib
import json
import tempfile
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path

from bundle import inventory
from figures import empirical_distribution
from replay import clock_bits


class EvidenceTests(unittest.TestCase):
    def test_pmf_keeps_full_denominator_and_cdf_includes_lower_tail(self):
        rows = list(
            empirical_distribution(
                {1: Decimal("0.7"), 3: Decimal("0.2")},
                Counter({0: 1, 1: 2, 2: 1, 4: 1}),
            )
        )
        self.assertEqual([r["empirical_pmf"] for r in rows], [0.4, 0])
        self.assertEqual([r["empirical_cdf"] for r in rows], [0.6, 0.8])
        self.assertEqual(
            [r["analytical_cdf"] for r in rows], [Decimal("0.7"), Decimal("0.9")]
        )

    def test_inventory_rejects_corruption_missing_and_extra_files(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "stages").mkdir()
            stage = folder / "stages/beta-verify"
            stage.write_text("NOT RUN\n", encoding="utf-8")
            data = folder / "data.csv"
            data.write_bytes(b"x,1\n")
            rows = [
                {
                    "path": path.relative_to(folder).as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
                for path in (stage, data)
            ]
            (folder / "inventory.json").write_text(
                json.dumps({"files": rows}), encoding="utf-8"
            )
            inventory(folder)
            data.write_bytes(b"x,2\n")
            with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                inventory(folder)
            data.unlink()
            with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                inventory(folder)
            data.write_bytes(b"x,1\n")
            (folder / "extra").touch()
            with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                inventory(folder)

    def test_clock_compares_binary64_words(self):
        self.assertEqual(clock_bits(0.0), "0000000000000000")
        self.assertEqual(clock_bits(-0.0), "8000000000000000")
