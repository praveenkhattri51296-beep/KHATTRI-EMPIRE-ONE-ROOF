from __future__ import annotations
import json
import secrets
import sqlite3
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .command_gate import CommandRejected, OperatorCommandGate
from .controller import Controller
from .toonbaazi import audit as toonbaazi_audit
from scripts import v1_release_evidence

class Dashboard:
    def __init__(self, root: Path):
        self.root = root
        self.controller = Controller(root)
        self.token = secrets.token_urlsafe(24)
        self._page_session = secrets.token_urlsafe(32)
        self.command_gate = OperatorCommandGate()

    def _status_object(self, relative: str, *, limit: int = 2_000_000) -> dict:
        """Read fixed local status JSON inputs (tight 2MB bound, not the evidence cap)."""
        """Read fixed local status inputs without repairing or trusting claims."""
        try:
            raw, _ = v1_release_evidence._read((self.root / relative).absolute(), limit)
            return v1_release_evidence._object(raw)
        except (OSError, ValueError, RecursionError):
            return {}

    def local_security_status(self) -> dict:
        laptop=self._status_object("state/laptop-installation-status.json")
        incidents=self._status_object("state/cloud-security-incidents.json")
        rows = incidents.get('incidents', [])
        matches = ([row for row in rows if isinstance(row, dict)
                    and row.get('id') == 'drive-bridge-laptop-2026-11-12'] if isinstance(rows, list) else [])
        # Ambiguous incident identities are not containment evidence.
        bridge = matches[0] if len(matches) == 1 else {}
        containment = bridge.get('containment', {})
        if not isinstance(containment, dict):
            containment = {}
        return {
            "laptop": laptop,
            "bridge_containment": {
                "state": containment.get("state"),
                "credential_activation": bridge.get("credential_activation"),
                "permanent_deletion": containment.get("permanent_deletion"),
            },
            "remote_control_available": False,
            "install_authorized": False,
            "truth": "Read-only status only. This dashboard cannot control or install software on the owner's laptop.",
        }

    def security_control_center(self) -> dict:
        center = self._status_object('state/security-control-center.json')
        services = center.get('services', {})
        boundaries = center.get('boundaries', {})
        service_shapes = (isinstance(services, dict) and
                          all(isinstance(value, dict) for value in services.values()))
        if not service_shapes:
            services = {}
        channel_lock = self._status_object('config/toonbaazi-channel-lock.json')
        protected_folder = channel_lock.get('protected_google_drive_folder', {})
        if not isinstance(protected_folder, dict):
            protected_folder = {}
        folder_lock_safe=(
            channel_lock.get("identity_locked") is True
            and channel_lock.get("external_publish_authorized") is False
            and protected_folder.get("id")=="14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy"
            and protected_folder.get("metadata_verified") is True
            and all(protected_folder.get(key) is False for key in ("contents_read","mutation_performed","permissions_changed","sharing_changed"))
        )
        contract_valid=(
            type(center.get("version")) is int and center.get("version")==1
            and service_shapes
            and isinstance(boundaries, dict)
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
            and type(google.get("permanent_duplicate_deletions")) is int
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
            and (type(google.get("active_bridge_laptop_matches")) is int and google.get("active_bridge_laptop_matches")==0)
            and drive_mutation_safe
            and dropbox.get("credential_validation")=="PASS"
            and (
                dropbox.get("toonbaazi_backup_found") is True
                or (
                    (type(dropbox.get("used_bytes")) is int and dropbox.get("used_bytes")==0)
                    and (type(dropbox.get("active_recursive_items")) is int and dropbox.get("active_recursive_items")==0)
                    and dropbox.get("active_inventory_complete") is True
                )
            )
            and (type(dropbox.get("toonbaazi_backup_active_shared_links")) is int and dropbox.get("toonbaazi_backup_active_shared_links")==0)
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
        schedule = self._status_object('config/ch1-youtube-launch-schedule.json')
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
        charter = self._status_object('config/owner-operator-charter.json', limit=128_000)
        review = self._status_object('toonbaazi/production/episodes/tb-s01e01/review-status.json', limit=128_000)
        production = self._status_object('reports/production-gate.json', limit=128_000)
        laptop = self._status_object('state/laptop-installation-status.json', limit=128_000)
        checks=review.get("checks") if isinstance(review.get("checks"), dict) else {}
        boundaries=charter.get("boundaries") if isinstance(charter.get("boundaries"), dict) else {}
        inbox_policy=charter.get("approval_inbox_policy") if isinstance(charter.get("approval_inbox_policy"), dict) else {}
        contract_valid=(
            type(charter.get("version")) is int and charter["version"]==1
            and bool(boundaries)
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
            "delegated_work_continues_without_owner_interrupt":contract_valid and inbox_policy.get("do_not_interrupt_owner_for_delegated_work") is True,
            "money_or_trading_action":False,
            "external_publish_authorized":False,
            "truth":"Only genuine owner-reserved decisions appear here. Waiting items are not approval requests yet.",
        }

    def one_roof_status(self) -> dict:
        """Read-only One Roof 6-pillar & 24/7 worker readiness snapshot."""
        try:
            from deployment.ch1_ch2_worker import worker as readiness_worker
            probe = readiness_worker.probe_one_roof(self.root)
        except Exception:  # noqa: BLE001
            probe = {
                "schema": "KHATTRI_ONE_ROOF_WORKER_PROBE_V1",
                "ok": False,
                "state": "UNAVAILABLE",
                "contracts_valid": False,
                "lanes": {},
                "channel_readiness_pct": {},
                "publish_authorized": False,
                "trading_unlocked": False,
                "external_network_calls": 0,
            }
        worker_script = self.root / "deployment" / "ch1_ch2_worker" / "worker.py"
        dockerfile = self.root / "deployment" / "ch1_ch2_worker" / "Dockerfile"
        railway_ts = self.root / "deployment" / "railway" / "ch1-ch2-worker.ts"
        systemd_unit = self.root / "deployment" / "vps" / "ch1-ch2-worker.service.example"
        try:
            from scripts import empire_24x7_watchdog
            sovereign_hud = empire_24x7_watchdog.evaluate_sovereign_hud_intel(self.root)
        except Exception:  # noqa: BLE001
            sovereign_hud = None
        try:
            from scripts import one_roof_gmail_notifier
            auto_publishers = one_roof_gmail_notifier.publisher_wiring_summary(self.root)
            gmail_notifier = one_roof_gmail_notifier.gmail_credentials_status()
            gmail_notifier["script_wired"] = (self.root / "scripts" / "one_roof_gmail_notifier.py").is_file()
        except Exception:  # noqa: BLE001
            auto_publishers = {}
            gmail_notifier = {"configured": False, "script_wired": False}
        ch2_neural_wired = (self.root / "scripts" / "ch2_neural_animate.py").is_file()
        return {
            **probe,
            "read_only": True,
            "sovereign_hud": sovereign_hud,
            "auto_publishers": auto_publishers,
            "gmail_notifier": gmail_notifier,
            "ch2_neural_animation": {
                "script_wired": ch2_neural_wired,
                "colab_notebook_wired": (self.root / "toonbaazi" / "colab" / "ch2_free_gpu_studio.ipynb").is_file(),
            },
            "runtime_24x7_templates": {
                "worker_script": worker_script.is_file(),
                "dockerfile": dockerfile.is_file(),
                "railway_iac": railway_ts.is_file(),
                "systemd_unit": systemd_unit.is_file(),
            },
        }

    def serve(self, host: str, port: int) -> None:
        app = self
        class Handler(BaseHTTPRequestHandler):
            def send_json(self, obj, status=200, extra_headers=()):
                try:
                    body = json.dumps(obj, ensure_ascii=False, default=str, allow_nan=False).encode()
                except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError):
                    # Serialize before headers; never leak exception/source data or
                    # send a successful partial response for invalid observations.
                    body = b'{"error": "Response data is invalid or unsafe."}'
                    status = 500
                    extra_headers = ()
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
                if path in ("/api/status", "/api/memory", "/api/one-roof") and not self.authenticated():
                    return self.send_json({"error": "forbidden"}, 403)
                if path == "/api/one-roof":
                    return self.send_json(app.one_roof_status())
                if path == "/api/status":
                    try:
                        data = app.controller.memory.snapshot()
                    except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError):
                        return self.send_json({'error': 'Local memory is unavailable.'}, 503)
                    for key, filename in (("latest", "latest.json"), ("quality", "quality.json"),
                                          ("analytics", "analytics-summary.json"), ("plan", "pipeline-plan.json")):
                        data[key] = app._status_object('reports/' + filename) or None
                    data["local_security"] = app.local_security_status()
                    data["security_control_center"] = app.security_control_center()
                    data["owner_approval_inbox"] = app.owner_approval_inbox()
                    data["pillar_snapshot"] = app.pillar_status_snapshot(data.get("run"))
                    data["one_roof"] = app.one_roof_status()
                    data["v1_release_evidence"] = v1_release_evidence.review(app.root)
                    for key, relative in (
                        ('owner_operating_memory', 'config/owner-operating-memory.json'),
                        ('locked_work_ledger', 'config/locked-work-ledger.json'),
                        ('creative_battle', 'toonbaazi/development/tb-s01e01-battle.json'),
                        ('completeness', 'toonbaazi/production/completeness-matrix.json'),
                        ('ep01_review', 'toonbaazi/production/episodes/tb-s01e01/review-status.json'),
                        ('ep01_board', 'toonbaazi/production/episodes/tb-s01e01/active-scene-board.json'),
                        ('ep01_stage_score', 'toonbaazi/production/episodes/tb-s01e01/ep01-exact-page-score.json'),
                    ):
                        data[key] = app._status_object(relative) or None
                    try:
                        data['toonbaazi'] = toonbaazi_audit(app.root)
                    except (OSError, ValueError, KeyError, TypeError, RecursionError):
                        # Source exceptions may contain private paths/content.
                        data['toonbaazi'] = {'ok': False, 'errors': ['local canon audit unavailable']}
                    return self.send_json(data)
                if path == "/api/memory":
                    try:
                        facts = app.controller.memory.facts()
                    except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError):
                        return self.send_json({'error': 'Local memory is unavailable.'}, 503)
                    return self.send_json({"facts": facts})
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
                    try:
                        raw = self.rfile.read(length)
                        if len(raw) != length:
                            raise ValueError("incomplete command")
                        envelope = v1_release_evidence._object(raw)
                    except (UnicodeError, ValueError, RecursionError):
                        return self.send_json({"error": "invalid JSON"}, 400)
                    cycle_invoked = False
                    try:
                        # Reject malformed/ambiguous intent before consulting live
                        # cycle state; validation is pure and does not claim the ID.
                        app.command_gate.validate_envelope(envelope)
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
                    return self.send_json({"command": command, "report": report})
                self.send_error(404)
            def log_message(self, fmt, *args): print("dashboard:", fmt % args)
        server = ThreadingHTTPServer((host, port), Handler)
        print(f"Dashboard: http://{host}:{port}")
        print(f"Control token (this process only): {self.token}")
        server.serve_forever()
