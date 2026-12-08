"""The treasury ledger is a hash chain over fixed fields: one edit breaks it."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import sovereign_treasury_ledger as t  # noqa: E402


def entry(seq=1, credit=100, debit=0, note="x", prev="GENESIS"):
    return {"seq": seq, "timestamp_utc": "2026-12-08T00:00:00+00:00",
            "channel": "CH1", "category": "render",
            "debit_paise": debit, "credit_paise": credit, "note": note}


class HashTests(unittest.TestCase):
    def test_hash_is_deterministic(self):
        self.assertEqual(t._entry_hash("GENESIS", entry()), t._entry_hash("GENESIS", entry()))

    def test_a_different_previous_hash_gives_a_different_hash(self):
        self.assertNotEqual(t._entry_hash("GENESIS", entry()),
                            t._entry_hash("OTHER", entry()))

    def test_a_changed_amount_breaks_the_hash(self):
        self.assertNotEqual(t._entry_hash("GENESIS", entry(credit=1)),
                            t._entry_hash("GENESIS", entry(credit=2)))

    def test_a_changed_note_breaks_the_hash(self):
        self.assertNotEqual(t._entry_hash("GENESIS", entry(note="a")),
                            t._entry_hash("GENESIS", entry(note="b")))

    def test_a_missing_field_raises(self):
        with self.assertRaises(KeyError):
            t._entry_hash("GENESIS", {"seq": 1})


class ChainTests(unittest.TestCase):
    def _seal(self, rows):
        prev, sealed = "GENESIS", []
        for row in rows:
            row["prev_hash"] = prev
            prev = t._entry_hash(prev, row)
            row["entry_hash"] = prev
            sealed.append(row)
        return sealed

    def test_an_empty_chain_verifies(self):
        result = t.verify_ledger_chain([])
        self.assertTrue(result["ok"])
        self.assertEqual(result["head_hash"], "GENESIS")

    def test_a_valid_two_entry_chain_verifies_and_totals(self):
        rows = self._seal([entry(seq=1, credit=100), entry(seq=2, credit=50, debit=30)])
        result = t.verify_ledger_chain(rows)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["total_credit_paise"], 150)
        self.assertEqual(result["total_debit_paise"], 30)
        self.assertEqual(result["net_balance_paise"], 120)

    def test_a_tampered_amount_fails(self):
        rows = self._seal([entry(seq=1, credit=100)])
        rows[0]["credit_paise"] = 1_000_000
        result = t.verify_ledger_chain(rows)
        self.assertFalse(result["ok"])
        self.assertIn("tamper", result["reason"])

    def test_a_broken_seq_fails(self):
        rows = self._seal([entry(seq=1), entry(seq=3)])
        self.assertFalse(t.verify_ledger_chain(rows)["ok"])

    def test_a_negative_amount_fails(self):
        rows = [{"seq": 1, "credit_paise": -1, "debit_paise": 0}]
        result = t.verify_ledger_chain(rows)
        self.assertFalse(result["ok"])
        self.assertIn("invalid_integer", result["reason"])

    def test_a_non_integer_amount_fails(self):
        rows = [{"seq": 1, "credit_paise": "100", "debit_paise": 0}]
        self.assertFalse(t.verify_ledger_chain(rows)["ok"])


class VaultTests(unittest.TestCase):
    def test_the_vault_spec_exists(self):
        self.assertTrue(t.VAULT_SPEC_PATH.is_file())

    def test_audit_returns_a_dict(self):
        self.assertIsInstance(t.audit_vault_layers(ROOT), dict)


if __name__ == "__main__":
    unittest.main()
