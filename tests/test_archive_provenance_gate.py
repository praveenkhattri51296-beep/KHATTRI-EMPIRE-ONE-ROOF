import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import archive_provenance_gate as gate


class ArchiveProvenanceTests(unittest.TestCase):
    def test_historical_receipt_is_not_live_authority(self):
        report = gate.evaluate()
        self.assertTrue(report['ok']); self.assertEqual(report['state'], 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED')
        self.assertIn('not live checked', report['limitations']); self.assertEqual(report['source_commit'], gate.SOURCE_COMMIT)

    def test_tampering_symlinks_and_missing_commit_block(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'receipt.json'; path.write_bytes(gate.RECORD.read_bytes() + b' ')
            self.assertFalse(gate.evaluate(path)['ok'])
            path.unlink(); path.symlink_to(gate.RECORD)
            self.assertFalse(gate.evaluate(path)['ok'])
        with patch.object(gate.subprocess, 'run') as run:
            run.return_value.returncode = 1
            self.assertFalse(gate.evaluate()['ok'])


if __name__ == '__main__': unittest.main()
