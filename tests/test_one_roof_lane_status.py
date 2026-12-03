from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import one_roof_lane_status as panel  # noqa: E402


class OneRoofLaneStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.status = panel.build_status()
        self.rows = {row["lane"]: row for row in self.status["lanes"]}

    def test_schema_and_all_six_lanes_present(self) -> None:
        self.assertEqual(self.status["schema"], "ONE_ROOF_LANE_STATUS_V1")
        self.assertEqual(
            set(self.rows), {"ch1", "ch2", "ch3", "facebook", "instagram", "trading"}
        )

    def test_markdown_keeps_facebook_and_instagram_boundaries_visible(self) -> None:
        markdown = panel.to_markdown(self.status)
        self.assertIn("Facebook has its own kit, tools and production team", markdown)
        self.assertIn("only separately released, hash-bound CH2 assets", markdown)
        self.assertIn("Instagram has independent content and production with no cross-pillar reuse", markdown)
        self.assertIn("A CH2 release is input clearance only; it does not grant Facebook publishing authority", markdown)

    def test_no_lane_is_authorized_or_claimed_live(self) -> None:
        self.assertFalse(self.status["summary"]["publish_authorized_any"])
        self.assertFalse(self.status["summary"]["live_claimed_any"])
        for row in self.rows.values():
            self.assertIs(row["publish_authorized"], False, row["lane"])
            self.assertIs(row["live_claimed"], False, row["lane"])

    def test_trading_stays_locked_and_instagram_stays_reserved(self) -> None:
        self.assertEqual(self.rows["trading"]["status"], "LOCKED")
        self.assertIsNone(self.rows["trading"]["gate_ok"])
        self.assertEqual(self.rows["instagram"]["canon_state"], "RESERVED")

    def test_kit_lanes_are_wired_and_honestly_blocked(self) -> None:
        for lane in ("facebook", "ch2", "ch3", "instagram"):
            row = self.rows[lane]
            self.assertNotEqual(row["status"], "NO_GATE_WIRED", lane)
            self.assertIs(row["gate_ok"], False, lane)
            self.assertIs(row["publish_authorized"], False, lane)
            self.assertTrue(row["status"].startswith("BLOCKED_"), lane)

    def test_ch1_is_a_fixed_status_marker_without_running_its_local_gate(self) -> None:
        calls = []
        run_gate = panel._run_gate

        def record_gate(script, args=()):
            calls.append(script)
            return run_gate(script, args)

        with patch.object(panel, "_run_gate", side_effect=record_gate):
            status = panel.build_status()

        ch1 = next(row for row in status["lanes"] if row["lane"] == "ch1")
        self.assertEqual(ch1["status"], "OWNER_PROTECTED_STATUS_ONLY")
        self.assertIsNone(ch1["gate_ok"])
        self.assertIn("no CH1 files", ch1["detail"])
        self.assertNotIn("ch1_control_gate.py", calls)
        self.assertIs(ch1["publish_authorized"], False)
        self.assertEqual(status["summary"]["lanes_total"], 6)
        self.assertEqual(status["summary"]["gates_total"], 4)

    def test_lane_subprocesses_do_not_inherit_tokens_or_channel_credentials(self) -> None:
        completed = panel.subprocess.CompletedProcess([], 0, '{"ok": true}', "")
        with patch.object(panel.subprocess, "run", return_value=completed) as run:
            rc, data, reason = panel._run_gate(panel.KIT_GATE, ("--channel", "CH2"))

        self.assertEqual(rc, 0)
        self.assertEqual(data, {"ok": True})
        self.assertEqual(reason, "")
        self.assertEqual(run.call_args.kwargs["env"], {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PATH": "/usr/bin:/bin",
        })

    def test_gate_passed_requires_exit_zero_and_explicit_signal(self) -> None:
        self.assertFalse(panel._gate_passed({"ok": True}, rc=1))
        self.assertFalse(panel._gate_passed({"overall": "ATTENTION"}, rc=0))
        self.assertFalse(panel._gate_passed({}, rc=0))
        self.assertTrue(panel._gate_passed({"ok": True}, rc=0))
        self.assertTrue(panel._gate_passed({"overall": "READ_ONLY_VERIFIED"}, rc=0))
        self.assertTrue(panel._gate_passed({"readonly_control_ready": True}, rc=0))

    def test_write_option_writes_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "lanes.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(panel.main(["--write", str(target)]), 0)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "ONE_ROOF_LANE_STATUS_V1")

    def test_write_option_refuses_repository_paths_before_running_gates(self) -> None:
        target = ROOT / f".one-roof-output-guard-{uuid.uuid4().hex}.json"
        self.assertFalse(target.exists())
        with patch.object(panel, "build_status") as build_status:
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result:
                    panel.main(["--write", str(target)])
        self.assertEqual(result.exception.code, 2)
        self.assertFalse(target.exists())
        build_status.assert_not_called()

    def test_write_option_rejects_symlink_path_into_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_alias = Path(tmp) / "repo"
            repo_alias.symlink_to(ROOT, target_is_directory=True)
            target = repo_alias / f".one-roof-output-guard-{uuid.uuid4().hex}.json"
            with patch.object(panel, "build_status") as build_status:
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as result:
                        panel.main(["--write", str(target)])
            self.assertEqual(result.exception.code, 2)
            self.assertFalse(target.exists())
            build_status.assert_not_called()


class ChannelKitLaneGateTests(unittest.TestCase):
    def test_every_kit_lane_reports_no_publishing(self) -> None:
        import channel_kit_lane_gate as kit_gate  # noqa: E402

        for channel in ("CH2", "Facebook", "CH3", "Instagram"):
            row = kit_gate.run(channel)
            self.assertIs(row["publishing_performed"], False, channel)
            self.assertIs(row["ok"], False, channel)
            self.assertTrue(row["state"].startswith("BLOCKED_"), channel)

    def test_classify_maps_upstream_source_before_generic_blockers(self) -> None:
        import channel_kit_lane_gate as kit_gate  # noqa: E402

        state, count = kit_gate.classify(
            {"operational_blockers": ["Facebook blocked upstream: CH2 review checks"]}
        )
        self.assertEqual(state, "BLOCKED_UPSTREAM_SOURCE")
        self.assertEqual(count, 1)

    def test_unknown_channel_is_refused_by_cli_choices(self) -> None:
        import channel_kit_lane_gate as kit_gate  # noqa: E402

        with self.assertRaises(SystemExit):
            kit_gate.main(["--channel", "CH1"])


if __name__ == "__main__":
    unittest.main()
