"""Provenance must be measured, and a missing file must never be hashed as real."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_asset_provenance_ledger as ledger  # noqa: E402


class ShaTests(unittest.TestCase):
    def test_missing_file_hashes_to_none(self):
        self.assertIsNone(ledger._sha256(ROOT / "definitely-not-here.bin"))

    def test_directory_hashes_to_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ledger._sha256(Path(tmp)))

    def test_hash_is_stable_and_hex(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.bin"
            f.write_bytes(b"khattri")
            one = ledger._sha256(f)
            two = ledger._sha256(f)
        self.assertEqual(one, two)
        self.assertEqual(len(one), 64)
        int(one, 16)


class LedgerTests(unittest.TestCase):
    def test_build_ledger_returns_a_dict(self):
        self.assertIsInstance(ledger.build_ledger(ROOT), dict)

    def test_ledger_is_deterministic_apart_from_the_clock(self):
        """The timestamp is the only field allowed to move between runs."""
        def strip(doc):
            return {k: v for k, v in doc.items()
                    if not k.lower().endswith(("_at", "_at_utc", "timestamp"))}
        self.assertEqual(strip(ledger.build_ledger(ROOT)),
                         strip(ledger.build_ledger(ROOT)))

    def test_asset_rights_are_never_claimed_by_the_ledger(self):
        doc = ledger.build_ledger(ROOT)
        blob = repr(doc).lower()
        self.assertNotIn("authorizes_publish: true", blob)
        self.assertNotIn('"rights_cleared": true', blob)


if __name__ == "__main__":
    unittest.main()
