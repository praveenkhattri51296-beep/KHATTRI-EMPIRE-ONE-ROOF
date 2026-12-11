from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.git_persist_state import _merge_json, persist_state


def _git(cmd: list[str], cwd: Path) -> str:
    proc = subprocess.run(["git", *cmd], cwd=str(cwd), capture_output=True, text=True, check=True)
    return proc.stdout.strip()


class GitPersistStateTests(unittest.TestCase):
    def test_voice_heal_log_merge_unions_events_and_keeps_bounded_tail(self) -> None:
        remote = json.dumps({
            "schema": "OWNER_VOICE_THEME_HEAL_LOG_V1",
            "events": [{"at_utc": "2026-12-06T00:00:00Z", "channel": "CH1", "attempt": 1}],
        }).encode()
        local = json.dumps({
            "schema": "OWNER_VOICE_THEME_HEAL_LOG_V1",
            "events": [
                {"at_utc": "2026-12-06T00:00:00Z", "channel": "CH1", "attempt": 1},
                {"at_utc": "2026-12-06T00:00:01Z", "channel": "CH3", "attempt": 1},
            ],
        }).encode()
        merged = json.loads(_merge_json("state/voice-theme-heal-log.json", remote, local))
        self.assertEqual(merged["schema"], "OWNER_VOICE_THEME_HEAL_LOG_V1")
        self.assertEqual(len(merged["events"]), 2)
        self.assertEqual([event["channel"] for event in merged["events"]], ["CH1", "CH3"])

    def test_concurrent_shared_dedup_state_merges_without_losing_either_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            bare.mkdir()
            _git(["init", "--bare", "-b", "main"], bare)

            seed = root / "seed"
            _git(["clone", str(bare), str(seed)], root)
            _git(["config", "user.name", "Test"], seed)
            _git(["config", "user.email", "test@example.com"], seed)
            (seed / "state").mkdir()
            (seed / "state" / "telegram-event-dedup.json").write_text(
                json.dumps({"version": 1, "recent": {"k0": {"ts": 100.0, "lane": "CH1"}}}, indent=2) + "\n",
                encoding="utf-8",
            )
            (seed / "state" / "telegram-render-dedup.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sent_renders": [{"channel": "ch2", "script_id": "s0", "video_sha256": "h0", "recorded_at_utc": "t0"}],
                        "blocked_attempts": [],
                        "rejected_video_sha256s": ["r0"],
                    },
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            (seed / "state" / "ch3-topic-rotation.json").write_text(
                json.dumps({"edition_index": 1, "used_urls": ["https://a.example"], "last_url": "https://a.example"}, indent=2) + "\n",
                encoding="utf-8",
            )
            _git(["add", "."], seed)
            _git(["commit", "-m", "init"], seed)
            _git(["push", "origin", "main"], seed)

            # Two concurrent clones from the same base commit
            c1 = root / "clone1"
            c2 = root / "clone2"
            _git(["clone", str(bare), str(c1)], root)
            _git(["clone", str(bare), str(c2)], root)

            # Clone 1 updates event-dedup + pushes first
            (c1 / "state" / "telegram-event-dedup.json").write_text(
                json.dumps(
                    {"version": 1, "recent": {"k0": {"ts": 100.0}, "k1": {"ts": 200.0, "lane": "AUTO"}}},
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            res1 = persist_state(
                cwd=c1,
                branch="main",
                message="clone1 persist",
                files=["state/telegram-event-dedup.json"],
                sleep_seconds=0.0,
            )
            self.assertTrue(res1["ok"] and res1["committed"], res1)

            # Clone 2 concurrently modifies BOTH shared telegram-event-dedup AND ch3-topic-rotation & render-dedup
            (c2 / "state" / "telegram-event-dedup.json").write_text(
                json.dumps(
                    {"version": 1, "recent": {"k0": {"ts": 100.0}, "k2": {"ts": 250.0, "lane": "CH3"}}},
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            (c2 / "state" / "telegram-render-dedup.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sent_renders": [
                            {"channel": "ch2", "script_id": "s0", "video_sha256": "h0", "recorded_at_utc": "t0"},
                            {"channel": "ch3", "script_id": "s1", "video_sha256": "h1", "recorded_at_utc": "t1"},
                        ],
                        "blocked_attempts": [],
                        "rejected_video_sha256s": ["r0"],
                    },
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            (c2 / "state" / "ch3-topic-rotation.json").write_text(
                json.dumps(
                    {
                        "edition_index": 2,
                        "used_urls": ["https://a.example", "https://b.example"],
                        "last_url": "https://b.example",
                    },
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            res2 = persist_state(
                cwd=c2,
                branch="main",
                message="clone2 persist",
                files=[
                    "state/ch3-topic-rotation.json",
                    "state/telegram-render-dedup.json",
                    "state/telegram-event-dedup.json",
                ],
                sleep_seconds=0.0,
            )
            self.assertTrue(res2["ok"] and res2["committed"], res2)

            # Verify final remote main has BOTH k1 AND k2, PLUS ch3 rotation AND render dedup!
            verify = root / "verify"
            _git(["clone", str(bare), str(verify)], root)
            ev = json.loads((verify / "state" / "telegram-event-dedup.json").read_text(encoding="utf-8"))
            self.assertIn("k1", ev["recent"])
            self.assertIn("k2", ev["recent"])
            rd = json.loads((verify / "state" / "telegram-render-dedup.json").read_text(encoding="utf-8"))
            self.assertEqual(len(rd["sent_renders"]), 2)
            rot = json.loads((verify / "state" / "ch3-topic-rotation.json").read_text(encoding="utf-8"))
            self.assertEqual(rot["edition_index"], 2)
            self.assertEqual(rot["used_urls"], ["https://a.example", "https://b.example"])

    def test_all_persist_workflows_use_conflict_safe_persister(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        workflows = [
            "ch1-daily-produce.yml",
            "ch1-publish-approved.yml",
            "ch2-daily-produce.yml",
            "ch3-daily-produce.yml",
            "instagram-daily-produce.yml",
            "facebook-daily-produce.yml",
            "empire-24x7-watchdog.yml",
            "empire-auto-update.yml",
            "empire-token-lifecycle.yml",
        ]
        for wf in workflows:
            text = (repo_root / ".github" / "workflows" / wf).read_text(encoding="utf-8")
            self.assertIn("scripts/git_persist_state.py", text, f"{wf} missing conflict-safe persister")
            self.assertNotIn("git pull --rebase \"https://", text, f"{wf} still has raw rebase-or-true loop")
        for wf in ("ch1-daily-produce.yml", "ch3-daily-produce.yml"):
            text = (repo_root / ".github" / "workflows" / wf).read_text(encoding="utf-8")
            self.assertIn("state/voice-theme-heal-log.json", text, f"{wf} does not persist the voice heal log on every state path")

    def test_producer_persists_the_approval_requests_it_creates(self) -> None:
        """A producer run must commit state/ch1-publish-approvals.json.

        ch1_daily_autopilot.produce() calls approval_gate.request_approval(),
        which writes a pending record for each produced video's sha256 and
        sends the Telegram buttons. Every run is a throwaway runner, so if that
        file is not committed the record dies with the runner: a later poller
        then sees no record at all for the hash, is_approved() correctly
        refuses an unknown hash, and the Owner's tap matches nothing. The
        publish poller already persists this file; the producer silently did
        not, which meant nothing produced on a schedule could ever publish.
        """
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        self.assertIn(
            "state/ch1-publish-approvals.json", text,
            "ch1-daily-produce.yml no longer persists the approval requests it creates; "
            "every scheduled produce run's Telegram approval request would be lost with the runner",
        )

    def test_produce_failure_is_surfaced_as_a_readable_annotation(self) -> None:
        """A produce failure must emit an ::error:: annotation.

        ch1-daily-produce.yml retries the whole produce step once, and on the
        second failure it writes the output into $GITHUB_STEP_SUMMARY -- which
        cannot be fetched through the API at all, while runner logs frequently
        fail with a blob EOF. Real CH1 produce failures were therefore
        undiagnosable from outside. check-runs/{id}/annotations IS readable, so
        the step must also emit the reason as an ::error:: annotation.
        """
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        self.assertIn("::error title=CH1 produce failed", text,
                      "produce failure reason is no longer surfaced as a readable annotation")
        # The step runs under `set -euo pipefail`. A grep that matches nothing
        # exits 1, which aborts the step before the annotation is printed -- so
        # the pipeline must be made non-fatal or the annotation silently vanishes
        # exactly when the output is empty or fully filtered out.
    def test_producer_receives_the_owner_auto_approve_switch(self) -> None:
        """The auto-approve switch must reach the PRODUCE step, not only publish.

        ch1-publish-approved.yml wired vars.CH1_AUTOPILOT_AUTO_APPROVE, but
        ch1-daily-produce.yml never did. So with the switch ON in the repo
        variables (confirmed live: AUTOAPPROVE=true), auto_approve_enabled() was
        still false inside the producer, which therefore took the Telegram-tap
        path -- and that message is rejected (76-byte callback_data against
        Telegram's 64-byte cap), so no approval record was ever written and
        nothing could publish.
        """
        import yaml
        repo_root = Path(__file__).resolve().parents[1]
        doc = yaml.safe_load(
            (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        )
        steps = doc["jobs"]["produce"]["steps"]
        # Every step that can observe or act on an approval needs the switch:
        # produce() decides the approval path, and BOTH publish steps call
        # publish_approved(), which only records an auto-approval when
        # auto_approve_enabled() is true. Missing it in any of them silently
        # degrades that step back to tap mode.
        required = [
            "Produce today's 1 long",
            "Publish videos approved during THIS run",
            # Renamed by the duplicate-step fix: the second publish step is now
            # a retry that only runs when the first one failed.
            "Retry publishing only if the step above failed",
        ]
        for prefix in required:
            step = next((x for x in steps if (x.get("name") or "").startswith(prefix)), None)
            self.assertIsNotNone(step, f"step not found: {prefix}")
            self.assertIn(
                "CH1_AUTOPILOT_AUTO_APPROVE", (step.get("env") or {}),
                f"'{prefix}' does not receive vars.CH1_AUTOPILOT_AUTO_APPROVE; "
                "auto mode will silently behave as tap mode in that step",
            )

    def test_publish_steps_report_the_reason_under_bash_e(self) -> None:
        """A failing publish must still be able to say WHY it failed.

        GitHub runs `run:` blocks under `bash -e`, so a bare
        `OUT=$(python3 ...)` aborts the step the instant the command exits
        non-zero -- before RC is read, before the step summary, and before the
        error annotation. Live symptom: every failed publish produced only
        "Process completed with exit code 1", with no log, no summary and no
        reason, because the reporting code itself was what died first.

        Executes the real step script with a stub interpreter that fails, and
        asserts the annotation is emitted.
        """
        import os
        import re
        import subprocess
        import tempfile

        import yaml

        repo_root = Path(__file__).resolve().parents[1]
        doc = yaml.safe_load(
            (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        )
        steps = doc["jobs"]["produce"]["steps"]
        payload = '{"ok": false, "failed": [{"reason": "YT_CREDENTIALS not set"}]}'

        for prefix in ("Publish videos approved during THIS run",
                       "Retry publishing only if the step above failed"):
            step = next(x for x in steps if str(x.get("name", "")).startswith(prefix))
            script = re.sub(r"\$\{\{.*?\}\}", "", step["run"])
            bindir = tempfile.mkdtemp()
            stub = Path(bindir) / "python3"
            stub.write_text(
                '#!/bin/bash\nprintf \'%s\\\\n\' "$PAYLOAD"\nexit 1\n', encoding="utf-8"
            )
            stub.chmod(0o755)
            env = dict(os.environ)
            env.pop("GITHUB_STEP_SUMMARY", None)
            env.update(PATH=bindir + os.pathsep + os.environ["PATH"], PAYLOAD=payload,
                       GITHUB_STEP_SUMMARY=os.path.join(bindir, "summary"))
            proc = subprocess.run(["bash", "-e", "-c", script], env=env,
                                  capture_output=True, text=True, timeout=60)
            annotations = [ln for ln in proc.stdout.splitlines() if ln.startswith("::error")]
            self.assertEqual(proc.returncode, 1, f"{prefix}: must still fail on a failed publish")
            self.assertTrue(annotations,
                            f"{prefix}: failed publish emitted no annotation -- under `bash -e` "
                            "the capture killed the step before it could report a reason")
            self.assertIn("YT_CREDENTIALS", annotations[0],
                          f"{prefix}: annotation does not carry the real reason")

    def test_produce_retry_keeps_the_shell_non_fatal_inside_the_loop(self) -> None:
        """`set +e` must sit inside the retry loop, not once before it.

        The old layout did `set +e`, then inside attempt 1 did `set -e` and never
        turned it off again. Attempt 2's `OUT=$(python3 ...)` therefore became a
        fatal error: the shell died there, `RC=$?` never ran, the retry block
        never executed, and no annotation was ever printed. Every real CH1
        produce failure reported only "Process completed with exit code 1".

        Reproduced by extracting this step and running it with a stub python3
        that exits 1: before the fix the loop stopped after attempt 1, after the
        fix it reaches attempt 2 and emits the ::error:: annotation.
        """
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        i_loop = text.index("for attempt in 1 2; do")
        i_setplus = text.index("set +e", i_loop)
        i_out = text.index("OUT=$(python3", i_loop)
        self.assertLess(i_setplus, i_out,
                        "`set +e` must be re-applied inside the loop before OUT=$(...), "
                        "otherwise a failed second attempt aborts the step silently")
        # and the step must turn strict mode back on afterwards
        self.assertIn("set -e\n          # Even a run that exits 0", text,
                      "strict mode is not restored after the retry loop")
        self.assertIn("GITHUB_STEP_SUMMARY", text,
                      "the human-readable step summary should be kept alongside the annotation")

    def test_every_approval_written_state_file_reaches_a_persister(self) -> None:
        """Whatever the gate writes must be committed, or the write is pointless."""
        repo_root = Path(__file__).resolve().parents[1]
        produce = (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        publish = (repo_root / ".github" / "workflows" / "ch1-publish-approved.yml").read_text(encoding="utf-8")
        # The approval ledger is the one file that must survive a producer run:
        # it is the only durable proof that a video was ever offered to the Owner.
        for name, text in (("ch1-daily-produce.yml", produce), ("ch1-publish-approved.yml", publish)):
            self.assertIn("state/ch1-publish-approvals.json", text,
                          f"{name} does not persist the CH1 approval ledger")


if __name__ == "__main__":
    unittest.main()
