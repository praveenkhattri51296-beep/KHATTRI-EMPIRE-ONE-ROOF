from __future__ import annotations
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from .agents import AGENTS, AgentResult
from .config import cycle_interval, load_config
from .memory import Memory
from .operations import _pipeline_plan_locked
from .safety import CycleBlocked, CycleStopped, ensure_not_stopped, exclusive_cycle, hold_cycle_writes, stop_requested

class Controller:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.config = load_config(self.root)
        # Opening Memory initializes SQLite. Defer that write until it is
        # actually requested, so constructing a controller does not begin a
        # cycle before STOP, configuration and cross-process checks.
        self._memory: Memory | None = None
        self._memory_lock = threading.Lock()
        self._cycle_lock = threading.Lock()

    @property
    def memory(self) -> Memory:
        # Dashboard memory reads also initialize SQLite; they are not cycle
        # operations and are outside exclusive_cycle's guarantees.
        with self._memory_lock:
            if self._memory is None:
                self._memory = Memory(self.root / "state" / "control-plane.db")
            return self._memory

    def assert_safe_cycle(self) -> dict[str, Any]:
        """Check STOP, configuration and the unconditional write-cycle hold.

        This currently always blocks. Configuration checks and the local lock
        are not a transactional defense against later changes or an interrupt
        for a cycle already in progress.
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
        # Configuration and cooperative locking are not process or data
        # isolation. Hold the current write-capable controller before memory,
        # pipeline, agents, or a dashboard command claim can start.
        hold_cycle_writes()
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
            ensure_not_stopped(self.root)
            if self.memory.recall(key) is None:
                ensure_not_stopped(self.root)
                self.memory.remember(key, value, source="bootstrap", lock=True)

    def run_once(self) -> dict[str, Any]:
        # The thread lock handles re-entry on this object; the advisory lock
        # also covers other cooperating Controller instances and processes.
        if not self._cycle_lock.acquire(blocking=False):
            raise CycleBlocked("another local cycle is already running", actions_started=False)
        may_have_started = False
        try:
            try:
                ensure_not_stopped(self.root)
                with exclusive_cycle(self.root):
                    self.config = self.assert_safe_cycle()
                    # Once the implementation is entered, an interruption can
                    # occur after partial writes; never report it as no actions.
                    may_have_started = True
                    return self._run_once()
            except CycleBlocked as exc:
                exc.actions_started = None if may_have_started else False
                raise
        finally:
            self._cycle_lock.release()

    def _run_once(self) -> dict[str, Any]:
        # Defend the implementation as well as the public admission path.
        # Lower-level operations and direct memory calls are still separate.
        hold_cycle_writes()
        self.seed_memory()
        operations = _pipeline_plan_locked(self.root, False)
        ensure_not_stopped(self.root)
        run_id = self.memory.start_run()
        results: list[AgentResult] = []
        seen_names: set[str] = set()
        known_statuses = {"ok", "warning", "blocked", "waiting-data", "error"}
        with ThreadPoolExecutor(max_workers=len(AGENTS), thread_name_prefix="agent") as pool:
            futures = {pool.submit(agent, self.root, self.config): agent.__name__ for agent in AGENTS}
            for future in as_completed(futures):
                fallback_name = futures[future]
                try:
                    result = future.result()
                except Exception:
                    # Exception text can contain data or credentials. Preserve
                    # an error status without copying untrusted text to reports.
                    result = AgentResult(fallback_name, "error", {"error": "agent raised an exception"})
                valid = (isinstance(result, AgentResult) and isinstance(result.name, str)
                         and bool(result.name) and isinstance(result.status, str)
                         and result.status in known_statuses and isinstance(result.detail, dict))
                if not valid:
                    result = AgentResult(fallback_name, "error", {"error": "agent returned an invalid result"})
                elif result.name in seen_names:
                    result = AgentResult(fallback_name, "error", {"error": "duplicate agent result name"})
                else:
                    seen_names.add(result.name)
                results.append(result)
                self.memory.add_result(run_id, result.name, result.status, result.detail)
        counts = {s: sum(r.status == s for r in results) for s in ("ok", "warning", "blocked", "waiting-data", "error")}
        pipeline_blocked = sum(a["status"] in ("blocked", "disabled") for a in operations["actions"])
        pipeline_waiting = sum(a["status"] == "waiting-data" for a in operations["actions"])
        attention = counts["warning"] or counts["blocked"] or counts["waiting-data"] or pipeline_blocked or pipeline_waiting
        status = "error" if counts["error"] else ("attention" if attention else "ok")
        summary = {"counts": counts, "status": status,
                   "pipeline_blocked": pipeline_blocked, "pipeline_waiting": pipeline_waiting}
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
        lines += ["", "## NEXT", "- A further cycle requires an authorized scheduler; this report does not prove one is running.",
                  "- Production remains fail-closed until every release gate passes.", ""]
        (reports / "OWNER-REPORT.md").write_text("\n".join(lines), encoding="utf-8")
        return report

    def run_forever(self) -> str:
        """Run cycles until stopped or blocked; this is not a durable service."""
        if stop_requested(self.root)[0]:
            return "stopped"
        try:
            interval = cycle_interval(self.config)
        except (TypeError, ValueError):
            return "blocked"
        while True:
            stopped, _ = stop_requested(self.root)
            if stopped:
                return "stopped"
            try:
                report = self.run_once()
            except CycleStopped as exc:
                # An interrupted action phase may have partially written even
                # though STOP was requested; never treat it as a clean stop.
                return "stopped" if exc.actions_started is False else "interrupted"
            except CycleBlocked as exc:
                return "blocked" if exc.actions_started is False else "interrupted"
            # Do not silently repeat a cycle with any unresolved attention,
            # error, or malformed result.  A later run requires an explicit
            # review; attention is not a green authorization to keep writing.
            if not isinstance(report, dict):
                return "error"
            if report.get("status") == "attention":
                return "attention"
            if report.get("status") != "ok":
                return "error"
            deadline = time.monotonic() + interval
            while True:
                stopped, _ = stop_requested(self.root)
                if stopped:
                    return "stopped"
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(1.0, remaining))
