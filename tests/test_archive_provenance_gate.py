import contextlib
import io
import json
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

    def test_cli_omits_private_archive_identifiers_and_never_claims_restore(self):
        result = {'ok': True, 'state': 'HISTORICAL_RECORDED_NOT_LIVE_VERIFIED',
                  'archive': {'drive_file_id': 'synthetic-private-id', 'sha256': '9' * 64},
                  'manifest': {'drive_file_id': 'synthetic-private-manifest'},
                  'limitations': ['untrusted free text']}
        output = io.StringIO()
        with patch.object(gate, 'evaluate', return_value=result), contextlib.redirect_stdout(output):
            self.assertEqual(gate.main(), 0)
        self.assertTrue(json.loads(output.getvalue())['ok'])
        self.assertFalse(json.loads(output.getvalue())['restore_verified'])
        for private in ('synthetic-private-id', 'synthetic-private-manifest', 'drive_file_id', '9' * 64, 'untrusted free text'):
            self.assertNotIn(private, output.getvalue())
        with patch.object(gate, 'evaluate', return_value={'ok': True, 'state': 'FORGED_RESTORED'}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gate.main(), 1)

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
