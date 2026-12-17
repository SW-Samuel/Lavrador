"""Dashboard web local (stdlib). Somente 127.0.0.1 por padrão."""
from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmai.core.state import SEASONS, Reading
from hmai.perception.detectors import crop_norm

if TYPE_CHECKING:
    from hmai.core.app import App

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


def _json_default(o: Any):
    if isinstance(o, set):
        return sorted(o)
    return str(o)


class DashboardServer:
    def __init__(self, app: "App", host: str = "127.0.0.1", port: int = 8765):
        self.app = app
        handler = self._make_handler()
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="dashboard", daemon=True)

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/"

    def start(self) -> None:
        self.thread.start()
        log.info("Dashboard em %s", self.url)

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # ---------------- ações ----------------
    def control(self, action: str) -> dict:
        c = self.app.control
        actions = {"start": c.start_resume, "resume": c.start_resume, "pause": lambda: c.pause("pausado pelo painel"),
                   "stop": c.stop, "manual": lambda: c.set_manual(True), "auto": lambda: c.set_manual(False)}
        if action not in actions:
            raise ValueError(f"ação inválida: {action}")
        actions[action]()
        return {"mode": c.mode}

    def label(self, label: str, kind: str) -> dict:
        frame = self.app.status.raw_frame()
        if frame is None:
            raise ValueError("nenhum quadro capturado ainda")
        p = self.app.perceiver
        img = p.prepare(frame)
        if kind == "scene":
            path = p.scenes.add(label, img)
        elif kind in ("dialog", "no_dialog"):
            crop, _ = crop_norm(img, self.app.cfg.get("perception.dialog.roi"))
            path = p.dialog_lib.add(kind, crop)
        else:
            raise ValueError("kind deve ser scene, dialog ou no_dialog")
        self.app.status.message("info", f"Exemplo salvo: {kind}/{label} → {path.name}")
        return {"saved": str(path)}

    def set_calendar(self, body: dict) -> dict:
        season = str(body.get("season", "")).lower()
        if season not in SEASONS:
            raise ValueError("estação inválida")
        year, day = int(body.get("year", 1)), int(body.get("day", 1))
        if not (1 <= day <= 31 and year >= 1):
            raise ValueError("ano/dia inválidos")
        agent = self.app.agent
        with agent._obs_lock:
            st = agent.state
            st.year, st.season, st.day = Reading(year, 1.0, "human"), Reading(season, 1.0, "human"), Reading(day, 1.0, "human")
            if body.get("money") not in (None, ""):
                st.money = Reading(int(body["money"]), 1.0, "human")
            from hmai.core.executor import day_key
            st.flags_today = self.app.memory.load_flags(day_key(st))
        self.app.memory.save_calendar(year, season, day, 1.0, "human")
        return {"ok": True}

    def reload(self) -> dict:
        self.app.routines.reload()
        self.app.perceiver.scenes.reload()
        self.app.perceiver.dialog_lib.reload()
        return {"routines": len(self.app.routines.routines), "scene_samples": len(self.app.perceiver.scenes.labels)}

    def knowledge(self) -> dict:
        kb = self.app.knowledge
        return {"facts": kb.facts(), "hypotheses": kb.hypotheses(), "villagers": kb.villagers(), "goals": kb.goals(),
                "routines": {n: {"kind": r.kind, "start": r.start_scene, "end": r.end_scene, "duration": round(r.duration, 1)}
                             for n, r in self.app.routines.routines.items()},
                "routine_errors": self.app.routines.errors,
                "scenes": self.app.perceiver.scenes.label_names()}

    def world_map(self) -> dict:
        w = self.app.memory.world_summary()
        lib = self.app.perceiver.scenes
        counts = {l: lib.labels.count(l) for l in set(lib.labels)}
        for p in w["places"]:
            p["samples"] = counts.get(p["label"], 0)
        motor = self.app.agent.executor.motor
        tracker = self.app.agent.tracker
        return {**w, "motor": motor.summary() if motor else None,
                "current": tracker.current if tracker else None,
                "entered_from": tracker.entered_from if tracker else None,
                "known_locations": self.app.knowledge.map_locations()}

    def place_image(self, label: str) -> bytes | None:
        from hmai.perception.signature import safe_label

        folder = self.app.perceiver.scenes.directory / safe_label(label)
        files = sorted(folder.glob("*.png")) if folder.exists() else []
        return files[len(files) // 2].read_bytes() if files else None

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                log.debug("http: " + fmt, *args)

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, data: Any, code: int = 200) -> None:
                self._send(code, json.dumps(data, default=_json_default, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")

            def do_GET(self):
                path = self.path.split("?")[0]
                try:
                    if path in ("/", "/index.html"):
                        return self._static("index.html")
                    if path.startswith("/static/"):
                        return self._static(path[len("/static/"):])
                    if path == "/api/status":
                        return self._json(server.app.status.snapshot())
                    if path == "/api/frame.jpg":
                        frame = server.app.status.frame()
                        if frame is None:
                            return self._send(204, b"", "image/jpeg")
                        return self._send(200, frame, "image/jpeg")
                    if path == "/api/memory":
                        return self._json(server.app.memory.summary())
                    if path == "/api/decisions":
                        return self._json(server.app.memory.recent_decisions(100))
                    if path == "/api/knowledge":
                        return self._json(server.knowledge())
                    if path == "/api/map":
                        return self._json(server.world_map())
                    if path.startswith("/api/place/") and path.endswith(".png"):
                        img = server.place_image(path[len("/api/place/"):-4])
                        if img is None:
                            return self._json({"error": "sem imagem"}, 404)
                        return self._send(200, img, "image/png")
                    return self._json({"error": "não encontrado"}, 404)
                except Exception as exc:
                    log.exception("Erro no dashboard")
                    return self._json({"error": str(exc)}, 500)

            def do_POST(self):
                path = self.path.split("?")[0]
                try:
                    length = min(int(self.headers.get("Content-Length", 0)), 65536)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    if path == "/api/control":
                        return self._json(server.control(str(body.get("action"))))
                    if path == "/api/label":
                        return self._json(server.label(str(body.get("label", "")), str(body.get("kind", "scene"))))
                    if path == "/api/calendar":
                        return self._json(server.set_calendar(body))
                    if path == "/api/reload":
                        return self._json(server.reload())
                    return self._json({"error": "não encontrado"}, 404)
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)
                except Exception as exc:
                    log.exception("Erro no dashboard")
                    return self._json({"error": str(exc)}, 500)

            def _static(self, name: str):
                target = (STATIC / name).resolve()
                if STATIC.resolve() not in target.parents or not target.is_file():
                    return self._json({"error": "não encontrado"}, 404)
                self._send(200, target.read_bytes(), CONTENT_TYPES.get(target.suffix, "application/octet-stream"))

        return Handler
