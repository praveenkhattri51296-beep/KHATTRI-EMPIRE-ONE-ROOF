from __future__ import annotations
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from .agents import AGENTS, AgentResult
from .config import load_config
from .memory import Memory
from .operations import pipeline_plan
from .safety import CycleBlocked, ensure_not_stopped, stop_requested

class Controller:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.config = load_config(self.root)
        self.memory = Memory(self.root / "state" / "control-plane.db")
        self._cycle_lock = threading.Lock()

    def assert_safe_cycle(self) -> dict[str, Any]:
        """Check the live STOP signal and both loaded and current on-disk safety state.

        This is a start-of-cycle check, not a transactional lock against changes
        made by another process or an interrupt for a cycle already in progress.
        """
        ensure_not_stopped(self.root)
        try:
            current = load_config(self.root, require_explicit_safety=True)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise CycleBlocked("current control-plane configuration is missing, invalid or unsafe") from exc
        for config in (self.config, current):
            autonomy = config.get("autonomy") if isinstance(config, dict) else None
            if (not isinstance(autonomy, dict)
                    or autonomy.get("safe_actions") is not True
                    or autonomy.get("external_publish") is not False
                    or autonomy.get("destructive_actions") is not False):
                raise CycleBlocked("safe-cycle runtime or current configuration has drifted")
        ensure_not_stopped(self.root)
        return current

    def seed_memory(self) -> None:
        defaults = {
            "owner.language": "Hinglish",
            "owner.reply_style": "short, direct, proof-first",
            "system.goal": "policy-safe sustainable channel growth",
            "system.source_of_truth": "repository + SQLite audit memory",
            "system.rule": "safe internal work is automatic; credentials, publishing and destructive actions stay gated",
            "toonbaazi.north_star": "Original Indian cinematic animated comedy-mystery with 100M-class ambition, never a view guarantee",
            "toonbaazi.khattri": "owner-inspired flagship fiction; protect private facts; consequential but never compulsory winner",
            "toonbaazi.ensemble": "every recurring character needs agency, competence, flaw, comedy engine and arc; never weaken others to flatter Khattri",
            "toonbaazi.originality": "learn abstract craft only; never copy characters, plots, dialogue, jokes, voices, music, branding or signature compositions",
            "toonbaazi.selection": "explore 100-200 possibilities, combine narrowly, red-team, table-read and animatic-test before owner approval",
        }
        for key, value in defaults.items():
            if self.memory.recall(key) is None:
                self.memory.remember(key, value, source="bootstrap", lock=True)

    def run_once(self) -> dict[str, Any]:
        # Serialize cycles for this controller, then check again immediately
        # before any cycle action (including memory seeding or queue repair).
        if not self._cycle_lock.acquire(blocking=False):
            raise CycleBlocked("another local cycle is already running")
        try:
            self.config = self.assert_safe_cycle()
            return self._run_once()
        finally:
            self._cycle_lock.release()

    def _run_once(self) -> dict[str, Any]:
        self.seed_memory()
        operations = pipeline_plan(self.root, False)
        run_id = self.memory.start_run()
        results: list[AgentResult] = []
        with ThreadPoolExecutor(max_workers=len(AGENTS), thread_name_prefix="agent") as pool:
            futures = {pool.submit(agent, self.root, self.config): agent.__name__ for agent in AGENTS}
            for future in as_completed(futures):
                try:
                    result = future.result()
                except Exception as exc:
                    result = AgentResult(futures[future], "error", {"error": str(exc)[:300]})
                results.append(result)
                self.memory.add_result(run_id, result.name, result.status, result.detail)
        counts = {s: sum(r.status == s for r in results) for s in ("ok", "warning", "blocked", "waiting-data", "error")}
        status = "error" if counts["error"] else ("attention" if counts["warning"] or counts["blocked"] or counts["waiting-data"] else "ok")
        summary = {"counts": counts, "status": status,
                   "pipeline_blocked": sum(a["status"] in ("blocked", "disabled") for a in operations["actions"])}
        self.memory.finish_run(run_id, status, summary)
        report = {"run_id": run_id, **summary, "agents": [r.__dict__ for r in sorted(results, key=lambda x: x.name)],
                  "pipeline": operations["actions"]}
        reports = self.root / "reports"
        reports.mkdir(exist_ok=True)
        (reports / "latest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        blocked = [a for a in report["pipeline"] if a["status"] in ("blocked", "disabled", "waiting-data")]
        creative = next((result for result in results if result.name == "creative_room"), None)
        explored = creative.detail.get("explored") if creative and creative.status == "ok" else None
        creative_line = (f"- Creative room reported {explored} structural options in this run; this is not artistic or audience proof."
                         if type(explored) is int and explored >= 0
                         else "- Creative-room option count is unavailable for this run.")
        lines = ["# OWNER REPORT", "", f"Run: {run_id} | Status: {status}", "",
                 "## TESTED", f"- {len(results)} agents completed; audit chain valid: {self.memory.verify_audit()}",
                 "", "## FIXED", "- Overdue queue slots safely moved forward when found.",
                 "- Rights, QC and analytics were checked; the digest manifest is not a backup or restore proof.",
                 "", "## NEW", creative_line,
                 "- Owner vision, Khattri privacy, ensemble balance, originality, voice, visual and backtest rules remain locked in versioned canon.",
                 "", "## BLOCKED"]
        lines += [f"- {x['stage']}: {x['status']}" for x in blocked] or ["- Nothing"]
        lines += ["", "## NEXT", "- System will repeat the safe cycle; production remains fail-closed until every release gate passes.", ""]
        (reports / "OWNER-REPORT.md").write_text("\n".join(lines), encoding="utf-8")
        return report

    def run_forever(self) -> None:
        interval = max(60, int(self.config["autonomy"]["cycle_seconds"]))
        while True:
            stopped,_=stop_requested(self.root)
            if stopped:return
            try:
                self.run_once()
            except CycleBlocked:
                return
            time.sleep(interval)
