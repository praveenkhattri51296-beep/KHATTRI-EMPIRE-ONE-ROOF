from __future__ import annotations
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .controller import Controller
from .toonbaazi import audit as toonbaazi_audit

class Dashboard:
    def __init__(self, root: Path):
        self.root = root
        self.controller = Controller(root)
        self.token = secrets.token_urlsafe(24)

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

    def serve(self, host: str, port: int) -> None:
        app = self
        class Handler(BaseHTTPRequestHandler):
            def send_json(self, obj, status=200):
                body = json.dumps(obj, ensure_ascii=False, default=str).encode()
                self.send_response(status); self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
                self.end_headers(); self.wfile.write(body)
            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/api/status":
                    data = app.controller.memory.snapshot()
                    for key, filename in (("latest", "latest.json"), ("quality", "quality.json"),
                                          ("analytics", "analytics-summary.json"), ("plan", "pipeline-plan.json")):
                        try: data[key] = json.loads((app.root / "reports" / filename).read_text(encoding="utf-8"))
                        except (OSError, ValueError): data[key] = None
                    data["local_security"] = app.local_security_status()
                    try:
                        data["toonbaazi"] = toonbaazi_audit(app.root)
                        data["creative_battle"] = json.loads((app.root / "toonbaazi/development/tb-s01e01-battle.json").read_text(encoding="utf-8"))
                        data["completeness"] = json.loads((app.root / "toonbaazi/production/completeness-matrix.json").read_text(encoding="utf-8"))
                        data["ep01_review"] = json.loads((app.root / "toonbaazi/production/episodes/tb-s01e01/review-status.json").read_text(encoding="utf-8"))
                        data["ep01_board"] = json.loads((app.root / "toonbaazi/production/episodes/tb-s01e01/scene-board.json").read_text(encoding="utf-8"))
                    except (OSError, ValueError, KeyError) as exc:
                        data["toonbaazi"] = {"ok": False, "errors": [str(exc)[:300]]}
                        data["creative_battle"] = None
                        data["completeness"] = None
                        data["ep01_review"] = None
                        data["ep01_board"] = None
                    return self.send_json(data)
                if path == "/api/memory": return self.send_json({"facts": app.controller.memory.facts()})
                if path in ("/", "/index.html"):
                    body = (app.root / "dashboard/index.html").read_bytes()
                    self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
                    self.end_headers(); self.wfile.write(body); return
                self.send_error(404)
            def do_POST(self):
                if self.headers.get("X-Control-Token") != app.token:
                    return self.send_json({"error": "forbidden"}, 403)
                if urlparse(self.path).path == "/api/run":
                    return self.send_json(app.controller.run_once())
                self.send_error(404)
            def log_message(self, fmt, *args): print("dashboard:", fmt % args)
        server = ThreadingHTTPServer((host, port), Handler)
        print(f"Dashboard: http://{host}:{port}")
        print(f"Control token (this process only): {self.token}")
        server.serve_forever()
