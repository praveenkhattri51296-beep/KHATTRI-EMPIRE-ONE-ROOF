"""The snapshot may only ADD evidence, never invent a checkpoint."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import one_roof_live_snapshot as s  # noqa: E402

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def state(**over):
    doc = {"schema": s.SCHEMA, "observed_at_utc": "2026-12-08T12:00:00Z",
           "no_laptop_24x7_total": 10, "no_laptop_24x7_passed": 5,
           "no_laptop_24x7_percent": 50.0,
           "missing_checkpoints": ["live_cloud_host_heartbeat_attested", "other"],
           "publish_authorized": False, "uploads_performed": 0}
    doc.update(over)
    return doc


class BuildStateTests(unittest.TestCase):
    def test_it_reduces_a_probe_body(self):
        body = {"live": True, "cycle": 7, "one_roof": {
            "state": "OK", "contracts_valid": True,
            "no_laptop_24x7": {"passed": 8, "total": 10, "percent": 80.0,
                               "checkpoints": {"a": True, "b": False}}}}
        doc = s.build_state(200, body, url="https://x/one-roof")
        self.assertEqual(doc["http_status"], 200)
        self.assertTrue(doc["container_live"])
        self.assertEqual(doc["no_laptop_24x7_percent"], 80.0)
        self.assertEqual(doc["missing_checkpoints"], ["b"])

    def test_it_never_authorizes_publishing(self):
        doc = s.build_state(200, {"live": True, "one_roof": {}}, url="https://x/one-roof")
        self.assertFalse(doc["publish_authorized"])
        self.assertEqual(doc["uploads_performed"], 0)

    def test_the_truth_line_says_it_grants_nothing(self):
        doc = s.build_state(200, {"live": True}, url="https://x/one-roof")
        self.assertIn("does not authorize publishing", doc["truth"])

    def test_unavailable_state_is_explicitly_down(self):
        doc = s.unavailable_state("https://x", "timeout")
        self.assertFalse(doc["container_live"])
        self.assertIsNone(doc["http_status"])
        self.assertEqual(doc["unavailable_reason"], "timeout")
        self.assertFalse(doc["publish_authorized"])


class KeepaliveEvidenceTests(unittest.TestCase):
    def _write(self, root, doc):
        (root / "state").mkdir(parents=True, exist_ok=True)
        (root / "state" / "one-roof-keepalive.json").write_text(json.dumps(doc))

    def test_a_missing_file_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "keepalive_file_missing")

    def test_a_non_200_probe_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(Path(tmp), {"up": True, "answered": {"status": 503}})
            verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "last_probe_not_200")

    def test_an_unreadable_file_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "state").mkdir()
            (Path(tmp) / "state" / "one-roof-keepalive.json").write_text("{broken")
            verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "keepalive_file_unreadable")

    def test_an_unknown_commit_time_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(Path(tmp), {"up": True, "answered": {"status": 200}})
            with mock.patch.object(s, "_git_utc_commit_time", return_value=None):
                verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "commit_time_unknown")

    def test_a_fresh_200_commit_is_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(Path(tmp), {"up": True, "answered": {"status": 200}})
            with mock.patch.object(s, "_git_utc_commit_time",
                                   return_value=NOW - timedelta(hours=1)):
                verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertTrue(verdict["attested"])
        self.assertEqual(verdict["age_hours"], 1.0)

    def test_a_stale_commit_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(Path(tmp), {"up": True, "answered": {"status": 200}})
            with mock.patch.object(s, "_git_utc_commit_time",
                                   return_value=NOW - timedelta(hours=9)):
                verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "keepalive_commit_is_stale")

    def test_a_future_commit_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(Path(tmp), {"up": True, "answered": {"status": 200}})
            with mock.patch.object(s, "_git_utc_commit_time",
                                   return_value=NOW + timedelta(hours=3)):
                verdict = s.keepalive_evidence(Path(tmp), now=NOW)
        self.assertFalse(verdict["attested"])

    def test_the_real_repository_commits_the_keepalive_file(self):
        self.assertTrue((ROOT / "state" / "one-roof-keepalive.json").is_file())


class FoldTests(unittest.TestCase):
    def test_a_proven_checkpoint_is_removed_from_the_missing_list(self):
        doc = state()
        with mock.patch.object(s, "keepalive_evidence",
                               return_value={"checkpoint": "live_cloud_host_heartbeat_attested",
                                             "attested": True, "reason": "ok"}):
            folded = s.fold_local_evidence(doc, root=ROOT, now=NOW)
        self.assertNotIn("live_cloud_host_heartbeat_attested", folded["missing_checkpoints"])
        self.assertIn("other", folded["missing_checkpoints"])

    def test_an_unproven_checkpoint_stays_missing(self):
        doc = state()
        with mock.patch.object(s, "keepalive_evidence",
                               return_value={"checkpoint": "live_cloud_host_heartbeat_attested",
                                             "attested": False, "reason": "stale"}):
            folded = s.fold_local_evidence(doc, root=ROOT, now=NOW)
        self.assertIn("live_cloud_host_heartbeat_attested", folded["missing_checkpoints"])

    def test_the_percentage_is_recomputed_honestly(self):
        doc = state()
        with mock.patch.object(s, "keepalive_evidence",
                               return_value={"checkpoint": "live_cloud_host_heartbeat_attested",
                                             "attested": True, "reason": "ok"}):
            folded = s.fold_local_evidence(doc, root=ROOT, now=NOW)
        self.assertEqual(folded["no_laptop_24x7_passed"], 9)
        self.assertEqual(folded["no_laptop_24x7_percent"], 90.0)

    def test_folding_never_flips_publish_authorization(self):
        doc = state(publish_authorized=False)
        with mock.patch.object(s, "keepalive_evidence",
                               return_value={"checkpoint": "x", "attested": True, "reason": "ok"}):
            folded = s.fold_local_evidence(doc, root=ROOT, now=NOW)
        self.assertFalse(folded["publish_authorized"])
        self.assertEqual(folded["uploads_performed"], 0)


class MarkdownTests(unittest.TestCase):
    def test_it_renders_all_six_lanes(self):
        doc = state(lane_states={k: "X" for k in
                                ("CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING")},
                    container_live=True, one_roof_state="OK")
        text = s.render_markdown(doc)
        for lane in ("CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING"):
            with self.subTest(lane=lane):
                self.assertIn(lane, text)

    def test_a_down_state_renders_downtime_evidence(self):
        text = s.render_markdown(s.unavailable_state("https://x", "timeout"))
        self.assertIn("did not answer", text)

    def test_it_never_claims_a_publish(self):
        doc = state(container_live=True, one_roof_state="OK", lane_states={})
        self.assertIn("always false", s.render_markdown(doc))


if __name__ == "__main__":
    unittest.main()


class SnapshotScheduleTests(unittest.TestCase):
    """A */10 cron that fires twice a day is not 24/7.

    Measured on 2026-12-09: one-roof-live-snapshot declares `*/10 * * * *` but
    actually ran at 04:02 and 18:51 -- two fires in ~15 hours. GitHub drops
    scheduled events, and for high-frequency crons it drops most of them.

    The staleness machinery already reports that honestly
    (keepalive_evidence() -> "keepalive_commit_is_stale", age_hours 10.05), so
    the remaining fix is to give the schedule more chances: a second, offset
    cron. This pins both the extra trigger and the property that makes it safe.
    """

    def _doc(self):
        import yaml
        return yaml.safe_load(
            (ROOT / ".github" / "workflows" / "one-roof-live-snapshot.yml")
            .read_text(encoding="utf-8")
        )

    def test_two_offset_crons_are_declared(self):
        doc = self._doc()
        crons = [row["cron"] for row in doc[True]["schedule"]]
        self.assertGreaterEqual(
            len(crons), 2,
            "only one cron: with GitHub dropping scheduled events a single */10 "
            "collapses to a handful of fires per day and the 24/7 claim is untrue",
        )
        self.assertIn("*/10 * * * *", crons, "the declared primary cron disappeared")
        # the backup must be offset, otherwise it is the same tick twice
        self.assertNotIn(crons[0], crons[1:])
        self.assertIn("5,25,45 * * * *", crons)

    def test_offset_trigger_never_cancels_a_running_probe(self):
        doc = self._doc()
        self.assertEqual(doc["concurrency"]["cancel-in-progress"], False,
                         "an offset trigger must not abort a probe in flight")

    def test_staleness_still_reports_the_truth(self):
        """The snapshot must keep telling the owner when it is itself stale."""
        stale = datetime(2026, 12, 9, 7, 8, 58, tzinfo=timezone.utc)
        now = datetime(2026, 12, 9, 17, 11, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "one-roof-keepalive.json").write_text(json.dumps({
                "schema": "KHATTRI_ONE_ROOF_KEEPALIVE_V1",
                "observed_at_utc": "2026-12-09T07:08:58Z",
                "answered": {"status": 200},
            }), encoding="utf-8")
            with mock.patch.object(s, "_git_utc_commit_time", return_value=stale):
                verdict = s.keepalive_evidence(root, now=now)
        self.assertFalse(verdict["attested"])
        self.assertEqual(verdict["reason"], "keepalive_commit_is_stale")
        self.assertGreater(verdict["age_hours"], s.KEEPALIVE_FRESH.total_seconds() / 3600)
