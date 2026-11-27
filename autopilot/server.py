from __future__ import annotations
import json
import secrets
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .command_gate import CommandRejected, OperatorCommandGate
from .controller import Controller
from .safety import CycleBlocked, CycleStopped
from .toonbaazi import audit as toonbaazi_audit
from scripts import v1_release_evidence

class Dashboard:
    def __init__(self, root: Path):
        self.root = root
        self.controller = Controller(root)
        self.token = secrets.token_urlsafe(24)
        self._page_session = secrets.token_urlsafe(32)
        self.command_gate = OperatorCommandGate()

    def local_security_status(self) -> dict:
        def read(relative: str) -> dict:
            try: return json.loads((self.root / relative).read_text(encoding="utf-8"))
            except (OSError, ValueError): return {}
        laptop=read("state/laptop-installation-status.json")
        incidents=read("state/cloud-security-incidents.json")
        bridge=next((row for row in incidents.get("incidents",[]) if row.get("id")=="drive-bridge-laptop-2026-11-12"),{})
        return {
            "laptop": laptop,
            "bridge_containment": {
                "state": bridge.get("containment",{}).get("state"),
                "credential_activation": bridge.get("credential_activation"),
                "permanent_deletion": bridge.get("containment",{}).get("permanent_deletion"),
            },
            "remote_control_available": False,
            "install_authorized": False,
            "truth": "Read-only status only. This dashboard cannot control or install software on the owner's laptop.",
        }

    def security_control_center(self) -> dict:
        try:
            center=json.loads((self.root/"state/security-control-center.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            center={}
        services=center.get("services",{})
        boundaries=center.get("boundaries",{})
        try:
            channel_lock=json.loads((self.root/"config/toonbaazi-channel-lock.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            channel_lock={}
        protected_folder=channel_lock.get("protected_google_drive_folder",{})
        folder_lock_safe=(
            channel_lock.get("identity_locked") is True
            and channel_lock.get("external_publish_authorized") is False
            and protected_folder.get("id")=="14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy"
            and protected_folder.get("metadata_verified") is True
            and all(protected_folder.get(key) is False for key in ("contents_read","mutation_performed","permissions_changed","sharing_changed"))
        )
        contract_valid=(
            center.get("version")==1
            and set(services)=={"laptop","google_drive","dropbox"}
            and bool(boundaries)
            and all(value is False for value in boundaries.values())
        )
        google=services.get("google_drive",{})
        dropbox=services.get("dropbox",{})
        authorized_duplicate_purge_safe=(
            google.get("cleanup_mode")=="OWNER_AUTHORIZED_EXACT_DUPLICATE_PURGE_PLUS_RECOVERABLE_TRASH"
            and google.get("permanent_deletion_performed") is True
            and google.get("permanent_deletion_owner_authorized") is True
            and google.get("permanent_deletion_scope")=="VERIFIED_BYTE_IDENTICAL_DUPLICATES_ONLY"
            and google.get("unique_or_ambiguous_items_permanently_deleted") is False
            and isinstance(google.get("permanent_duplicate_deletions"),int)
            and google.get("permanent_duplicate_deletions")>=4
        )
        drive_mutation_safe=(
            google.get("mutation_performed_in_refresh") is False
            or (
                google.get("mutation_performed_in_refresh") is True
                and google.get("sharing_or_permissions_changed") is False
                and google.get("protected_mixed_recovery_hold_found") is True
                and (
                    (google.get("cleanup_mode")=="RECOVERABLE_TRASH_ONLY" and google.get("permanent_deletion_performed") is False)
                    or authorized_duplicate_purge_safe
                )
            )
        )
        cloud_safe=(
            google.get("credential_validation")=="PASS"
            and google.get("active_bridge_laptop_matches")==0
            and drive_mutation_safe
            and dropbox.get("credential_validation")=="PASS"
            and (
                dropbox.get("toonbaazi_backup_found") is True
                or (
                    dropbox.get("used_bytes")==0
                    and dropbox.get("active_recursive_items")==0
                    and dropbox.get("active_inventory_complete") is True
                )
            )
            and dropbox.get("toonbaazi_backup_active_shared_links")==0
            and dropbox.get("mutation_performed_in_refresh") is False
            and folder_lock_safe
        )
        return {
            "status":"ATTENTION" if contract_valid and cloud_safe else "BLOCKED",
            "verified_at":center.get("verified_at"),
            "services":services if contract_valid else {},
            "legacy_agent_material":center.get("legacy_agent_material",{}) if contract_valid else {},
            "contract_valid":contract_valid,
            "cloud_evidence_safe":cloud_safe if contract_valid else False,
            "read_only":True,
            "live_connector_refresh_available_in_dashboard":False,
            "protected_folder_lock": {
                "safe": folder_lock_safe,
                "name": protected_folder.get("name"),
                "metadata_verified": protected_folder.get("metadata_verified") is True,
                "contents_read": protected_folder.get("contents_read"),
                "mutation_performed": protected_folder.get("mutation_performed"),
                "policy": protected_folder.get("policy"),
            },
            "truth":center.get("truth") if contract_valid else "Security control-center evidence is missing or unsafe.",
        }

    def pillar_status_snapshot(self, run: dict | None = None) -> dict:
        """Report local holds without treating config claims as verified authority."""
        try:
            schedule = json.loads((self.root / "config/ch1-youtube-launch-schedule.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            schedule = None
        if not isinstance(schedule, dict):
            schedule = {}
        slots = schedule.get("slots")
        if not isinstance(slots, list) or not slots or any(not isinstance(slot, dict) for slot in slots):
            ch1_state = "HELD_SCHEDULE_UNAVAILABLE"
        elif any(slot.get("publish_authorized") is not False for slot in slots):
            ch1_state = "HELD_UNVERIFIED_PUBLISH_CLAIM"
        else:
            ch1_state = "HELD_NO_AUTHORIZED_SLOT"

        staging = schedule.get("cross_platform_staging")
        platforms = staging.get("platforms") if isinstance(staging, dict) else None
        safety = staging.get("safety") if isinstance(staging, dict) else None
        held_flags = ("publish_authorized", "auto_upload_enabled", "scheduler_active")

        def platform_state(name: str) -> str:
            item = platforms.get(name) if isinstance(platforms, dict) else None
            if not isinstance(item, dict):
                return "NOT_REPORTED"
            slot = item.get("time_slot")
            if (staging.get("staging_is_documentation_only") is not True
                    or not isinstance(safety, dict)
                    or any(safety.get(flag) is not False or item.get(flag) is not False for flag in held_flags)
                    or not isinstance(slot, dict) or slot.get("publish_authorized") is not False
                    or item.get("queue_status") != "PRE_STAGED_NOT_AUTHORIZED"):
                return "HELD_UNVERIFIED_PUBLISH_CLAIM"
            return "PRE_STAGED_NOT_AUTHORIZED"

        security_snapshot = self.security_control_center()
        security_time = security_snapshot.get("verified_at")
        cloud_services = security_snapshot.get("services", {})
        drive = cloud_services.get("google_drive", {}) if isinstance(cloud_services, dict) else {}
        dropbox = cloud_services.get("dropbox", {}) if isinstance(cloud_services, dict) else {}
        core_state = run.get("status") if isinstance(run, dict) else None
        return {
            "source": "local repository configuration and recorded snapshots only",
            "read_only": True,
            "cloud_connectors_refreshed": False,
            "trading_connected": False,
            "publish_authority_verified": False,
            "note": "This view does not verify signed consent or account and host binding. Routine holds are status, not Owner approval requests.",
            "pillars": [
                {"category": "Core", "name": "Control-plane run", "status": core_state or "NO_RUN_REPORTED",
                 "source_time": run.get("created_at") if isinstance(run, dict) else None,
                 "source": "local run history"},
                {"category": "Security", "name": "Security & storage snapshot", "status": security_snapshot.get("status", "NOT_REPORTED"),
                 "source_time": security_time, "source": "stored local snapshot; not a live Drive/Dropbox check"},
                {"category": "Bridges", "name": "Laptop / remote bridge", "status": "UNAVAILABLE_BY_POLICY",
                 "source_time": security_time, "source": "stored local security snapshot"},
                {"category": "YouTube", "name": "CH1 scheduled slots", "status": ch1_state,
                 "authorized_slots": 0, "source_time": None,
                 "source": "repository schedule only; no signed consent checked"},
                {"category": "YouTube", "name": "CH2 Toonbaazi standby", "status": platform_state("CH2"),
                 "source_time": None, "source": "repository staging configuration"},
                {"category": "Standby", "name": "Instagram standby", "status": platform_state("Instagram"),
                 "source_time": None, "source": "repository staging configuration"},
                {"category": "Standby", "name": "Facebook standby", "status": platform_state("Facebook"),
                 "source_time": None, "source": "repository staging configuration"},
                {"category": "Trading", "name": "Trading status", "status": "NOT_CONNECTED_BY_POLICY",
                 "source_time": None, "source": "not queried by this service"},
            ],
            "stored_cloud_snapshot": {
                "verified_at": security_time,
                "google_drive_state": drive.get("credential_validation", "NOT_REPORTED"),
                "dropbox_state": dropbox.get("credential_validation", "NOT_REPORTED"),
                "note": "These are stored snapshot fields, not a live connector refresh or duplicate scan.",
            },
        }

    def owner_approval_inbox(self) -> dict:
        def read(relative: str) -> dict:
            try: return json.loads((self.root / relative).read_text(encoding="utf-8"))
            except (OSError, ValueError): return {}

        charter=read("config/owner-operator-charter.json")
        review=read("toonbaazi/production/episodes/tb-s01e01/review-status.json")
        production=read("reports/production-gate.json")
        laptop=read("state/laptop-installation-status.json")
        checks=review.get("checks",{})
        boundaries=charter.get("boundaries",{})
        inbox_policy=charter.get("approval_inbox_policy",{})
        contract_valid=(
            charter.get("version")==1
            and boundaries
            and all(value is False for value in boundaries.values())
            and inbox_policy.get("show_only_decisions_requiring_owner_authority") is True
            and inbox_policy.get("do_not_interrupt_owner_for_delegated_work") is True
            and inbox_policy.get("blocked_items_are_not_actionable") is True
        )
        production_prerequisites=(
            checks.get("voice_consent_and_table_read")=="pass"
            and checks.get("animatic_retention")=="pass"
            and checks.get("asset_rights")=="pass"
            and checks.get("render_technical_qc")=="pass"
        )
        action_now=[]
        waiting=[]
        if not contract_valid:
            waiting.append({
                "id":"owner_operator_contract",
                "decision":"No owner decision accepted",
                "state":"BLOCKED_INVALID_CONTRACT",
                "reason":"The authority and safety contract is missing or unsafe.",
            })
        if contract_valid and production_prerequisites and checks.get("owner_story_approval")!="approved":
            action_now.append({
                "id":"ep01_final_story_approval",
                "decision":"Approve or reject the exact EP01 final candidate",
                "state":"OWNER_DECISION_REQUIRED",
            })
        elif contract_valid and checks.get("owner_story_approval")!="approved":
            waiting.append({
                "id":"ep01_final_story_approval",
                "decision":"Approve or reject the exact EP01 final candidate",
                "state":"WAITING_PREREQUISITES",
                "reason":"Table read, animatic, rights and render/QC evidence must pass first.",
            })
        if contract_valid and laptop.get("overall")=="BLOCKED_BY_WINDOWS_POLICY":
            waiting.append({
                "id":"ch1_identity_consent",
                "decision":"Select the official account and grant read-only OAuth consent",
                "state":"BLOCKED_BY_WINDOWS_POLICY",
                "reason":"No unchanged-package retry or security bypass is allowed.",
            })
        if contract_valid and production.get("release_ready") is not True:
            waiting.append({
                "id":"external_publish_approval",
                "decision":"Authorize external publishing of the exact release candidate",
                "state":"WAITING_RELEASE_GATE",
                "reason":"Publishing remains off until every production receipt and owner approval passes.",
            })
        return {
            "contract_valid":contract_valid,
            "action_now":action_now,
            "action_now_count":len(action_now),
            "waiting":waiting,
            "delegated_work_continues_without_owner_interrupt":charter.get("approval_inbox_policy",{}).get("do_not_interrupt_owner_for_delegated_work") is True,
            "money_or_trading_action":False,
            "external_publish_authorized":False,
            "truth":"Only genuine owner-reserved decisions appear here. Waiting items are not approval requests yet.",
        }

    def serve(self, host: str, port: int) -> None:
        app = self
        class Handler(BaseHTTPRequestHandler):
            def send_json(self, obj, status=200, extra_headers=()):
                body = json.dumps(obj, ensure_ascii=False, default=str).encode()
                self.send_response(status); self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
                for name, value in extra_headers: self.send_header(name, value)
                self.end_headers(); self.wfile.write(body)
            def authenticated(self):
                supplied = self.headers.get("X-Control-Token")
                return isinstance(supplied, str) and secrets.compare_digest(supplied.encode("utf-8"), app.token.encode("utf-8"))
            def page_authenticated(self):
                if self.authenticated(): return True
                raw = self.headers.get("Cookie", "")
                if not isinstance(raw, str) or len(raw) > 4096: return False
                try:
                    cookies = SimpleCookie(); cookies.load(raw)
                    entry = cookies.get("dashboard_session")
                    return bool(entry and secrets.compare_digest(entry.value.encode("utf-8"), app._page_session.encode("utf-8")))
                except (CookieError, UnicodeError):
                    return False
            def session_cookie(self, clear=False):
                value = "" if clear else app._page_session
                cookie = f"dashboard_session={value}; Path=/; HttpOnly; SameSite=Strict"
                if clear: cookie += "; Max-Age=0"
                # The local server itself is HTTP. A TLS-terminating preview proxy
                # can signal HTTPS; do not claim that plain HTTP is encrypted.
                if self.headers.get("X-Forwarded-Proto", "").lower() == "https": cookie += "; Secure"
                return cookie
            def do_GET(self):
                path = urlparse(self.path).path
                # Status contains owner operating memory and audit results; memory
                # exposes facts directly. Both require the process-local token.
                if path in ("/api/status", "/api/memory") and not self.authenticated():
                    return self.send_json({"error": "forbidden"}, 403)
                if path == "/api/status":
                    data = app.controller.memory.snapshot()
                    for key, filename in (("latest", "latest.json"), ("quality", "quality.json"),
                                          ("analytics", "analytics-summary.json"), ("plan", "pipeline-plan.json")):
                        try: data[key] = json.loads((app.root / "reports" / filename).read_text(encoding="utf-8"))
                        except (OSError, ValueError): data[key] = None
                    data["local_security"] = app.local_security_status()
                    data["security_control_center"] = app.security_control_center()
                    data["owner_approval_inbox"] = app.owner_approval_inbox()
                    data["pillar_snapshot"] = app.pillar_status_snapshot(data.get("run"))
                    data["v1_release_evidence"] = v1_release_evidence.review(app.root)
                    try:
                        data["owner_operating_memory"] = json.loads((app.root / "config/owner-operating-memory.json").read_text(encoding="utf-8"))
                        data["locked_work_ledger"] = json.loads((app.root / "config/locked-work-ledger.json").read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        data["owner_operating_memory"] = None
                        data["locked_work_ledger"] = None
                    try:
                        data["toonbaazi"] = toonbaazi_audit(app.root)
                        data["creative_battle"] = json.loads((app.root / "toonbaazi/development/tb-s01e01-battle.json").read_text(encoding="utf-8"))
                        data["completeness"] = json.loads((app.root / "toonbaazi/production/completeness-matrix.json").read_text(encoding="utf-8"))
                        data["ep01_review"] = json.loads((app.root / "toonbaazi/production/episodes/tb-s01e01/review-status.json").read_text(encoding="utf-8"))
                        data["ep01_board"] = json.loads((app.root / "toonbaazi/production/episodes/tb-s01e01/active-scene-board.json").read_text(encoding="utf-8"))
                        data["ep01_stage_score"] = json.loads((app.root / "toonbaazi/production/episodes/tb-s01e01/ep01-exact-page-score.json").read_text(encoding="utf-8"))
                    except (OSError, ValueError, KeyError) as exc:
                        data["toonbaazi"] = {"ok": False, "errors": [str(exc)[:300]]}
                        data["creative_battle"] = None
                        data["completeness"] = None
                        data["ep01_review"] = None
                        data["ep01_board"] = None
                        data["ep01_stage_score"] = None
                    return self.send_json(data)
                if path == "/api/memory": return self.send_json({"facts": app.controller.memory.facts()})
                if path == "/dashboard-access.js":
                    body = (app.root / "dashboard/access.js").read_bytes()
                    self.send_response(200); self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers(); self.wfile.write(body); return
                # Historical package downloads are held even for a local
                # session: authentication is not authorization to access or
                # distribute protected artifacts. Never read their bytes here.
                if path in ("/downloads/ch1-verifier-v10.zip", "/downloads/owner-safe-archive-v1.zip"):
                    return self.send_json({"error": "package download held"}, 403)
                owner_pages = ("/animatic-review.html", "/animatic-review-v1.html", "/table-read.html", "/retention-review.html",
                               "/ch2-pre-voice.html", "/voice-lab.html", "/team-work.html", "/score-proof.html",
                               "/master-workboard.html", "/ultimate-workboard.html", "/rough-timing-player.html")
                if path in owner_pages or path == "/lock-screen.html":
                    if path in owner_pages and not self.page_authenticated():
                        return self.send_json({"error": "dashboard session required"}, 403)
                    body = (app.root / "dashboard" / path.removeprefix("/")).read_bytes()
                    self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
                    self.end_headers(); self.wfile.write(body); return
                if path in ("/", "/index.html"):
                    body = (app.root / "dashboard/index.html").read_bytes()
                    self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
                    self.end_headers(); self.wfile.write(body); return
                self.send_error(404)
            def do_POST(self):
                path = urlparse(self.path).path
                if path == "/api/session/clear":
                    # This only clears the requesting browser's cookie; it is not
                    # server-side revocation of a copied session token.
                    return self.send_json({"session": "cleared"}, extra_headers=(("Set-Cookie", self.session_cookie(clear=True)),))
                if not self.authenticated():
                    return self.send_json({"error": "forbidden"}, 403)
                if path == "/api/session":
                    return self.send_json({"session": "active"}, extra_headers=(("Set-Cookie", self.session_cookie()),))
                if path == "/api/run":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        return self.send_json({"error": "invalid content length"}, 400)
                    if length <= 0 or length > 8192:
                        return self.send_json({"error": "command envelope required"}, 400)
                    cycle_invoked = False
                    try:
                        envelope = json.loads(self.rfile.read(length).decode("utf-8"))
                        # Reject STOP and runtime state drift before claiming the
                        # envelope; run_once repeats the check before its first action.
                        app.controller.assert_safe_cycle()
                        command = app.command_gate.claim(envelope)
                        cycle_invoked = True
                        report = app.controller.run_once()
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        return self.send_json({"error": "invalid JSON"}, 400)
                    except CommandRejected as exc:
                        status = 409 if "replay" in str(exc) or "ledger full" in str(exc) else 400
                        return self.send_json({"error": str(exc)}, status)
                    except CycleStopped as exc:
                        started = exc.actions_started if cycle_invoked else False
                        return self.send_json({"error": str(exc), "actions_started": started}, 423)
                    except CycleBlocked as exc:
                        started = exc.actions_started if cycle_invoked else False
                        return self.send_json({"error": str(exc), "actions_started": started}, 409)
                    return self.send_json({"command": command, "report": report})
                self.send_error(404)
            def log_message(self, fmt, *args): print("dashboard:", fmt % args)
        server = ThreadingHTTPServer((host, port), Handler)
        print(f"Dashboard: http://{host}:{port}")
        print(f"Control token (this process only): {self.token}")
        server.serve_forever()
