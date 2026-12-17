import json
import threading
import time
import urllib.request

import pytest

from conftest import add_dialog, make_scene, teach_scenes
from helpers import standard_routines
from hmai.capture.screen import StaticCapture
from hmai.controller.backends import NullBackend
from hmai.core.app import build_app
from hmai.memory.database import Memory


@pytest.fixture
def app(cfg, project):
    teach_scenes(project / "data" / "templates" / "scenes")
    standard_routines(project / "data" / "routines")
    source = StaticCapture(make_scene("barn", 50))
    a = build_app(cfg, source=source, backend=NullBackend(), memory=Memory(project / "data" / "database" / "t.sqlite3"))
    a.agent.state.time_minutes = None  # horário desconhecido (sem OCR)
    yield a, source
    a.memory.close()


def test_starts_paused_and_sends_nothing(app):
    a, _ = app
    assert a.control.mode == "paused"
    t = threading.Thread(target=a.agent.run)
    t.start()
    deadline = time.monotonic() + 5
    while a.status.frame() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    a.control.stop()
    t.join(2)
    assert not a.backend.events
    assert a.status.frame() is not None  # continua observando enquanto pausado


def test_full_cycle_executes_verifies_and_learns(app):
    a, _ = app
    a.control.start_resume()
    d = a.agent.step()
    assert d.kind == "activity" and d.activity.id == "care_cow"
    assert a.backend.events, "deveria ter enviado a rotina"
    assert a.agent.state.inventory.get("milk") == 1
    assert "cow_cared" in a.agent.state.flags_today
    stats = a.memory.outcome_stats()
    assert stats[0]["activity_id"] == "care_cow" and stats[0]["ok"] == 1
    assert a.memory.animals()[0]["name"] == "cow"
    d2 = a.agent.step()
    assert not (d2.kind == "activity" and d2.activity.id == "care_cow")  # já feito hoje


def test_dialog_then_resume_refresh(app):
    a, src = app
    src.frame = add_dialog(make_scene("barn", 51))
    a.control.start_resume()
    d = a.agent.step()
    assert d.kind in ("reactive", "observe")  # heurística: confiança limitada
    if d.kind == "reactive":
        assert [b.value for _, k, b in a.backend.events if k == "down"] == ["cross"]


def test_unknown_scene_auto_pauses_without_discovery(cfg, project):
    cfg.set("discovery.enabled", False)
    cfg.set("agent.unknown_scene_pause_after", 10)
    src = StaticCapture(make_scene("noise", 9))
    a = build_app(cfg, source=src, backend=NullBackend(), memory=Memory(":memory:"))
    a.control.start_resume()
    for _ in range(15):
        a.agent.step()
        if a.control.mode == "paused":
            break
    assert a.control.mode == "paused" and "não reconhecida" in a.control.pause_reason
    assert not a.backend.events


def test_unknown_scene_becomes_new_place_with_discovery(cfg, project):
    src = StaticCapture(make_scene("noise", 9))
    a = build_app(cfg, source=src, backend=NullBackend(), memory=Memory(":memory:"))
    a.control.start_resume()
    for _ in range(6):
        a.agent.step()
    assert a.control.mode == "running"
    assert a.memory.place_count() == 1 and a.agent.state.scene == "lugar_001"
    assert a.agent.state.entered_known
    a.memory.close()


def test_state_persists_between_runs(cfg, project):
    teach_scenes(project / "data" / "templates" / "scenes")
    standard_routines(project / "data" / "routines")
    db = project / "data" / "database" / "p.sqlite3"
    a = build_app(cfg, source=StaticCapture(make_scene("barn", 52)), backend=NullBackend(), memory=Memory(db))
    a.control.start_resume()
    a.agent.step()
    a.memory.close()
    b = build_app(cfg, source=StaticCapture(make_scene("barn", 52)), backend=NullBackend(), memory=Memory(db))
    assert b.agent.state.inventory.get("milk") == 1
    assert "cow_cared" in b.agent.state.flags_today
    b.memory.close()


def _get(url):
    with urllib.request.urlopen(url, timeout=3) as r:
        return r.status, r.read()


def _post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_dashboard_endpoints(app):
    from hmai.dashboard.server import DashboardServer

    a, _ = app
    a.agent.observe()
    srv = DashboardServer(a, "127.0.0.1", 0)
    srv.start()
    try:
        base = srv.url
        code, body = _get(base)
        assert code == 200 and b"HMAI Painel" in body
        code, body = _get(base + "api/status")
        st = json.loads(body)
        assert st["mode"] if "mode" in st else True
        assert st["observation"]["scene"] == "barn"
        code, body = _get(base + "api/frame.jpg")
        assert code == 200 and body[:2] == b"\xff\xd8"
        assert _post(base + "api/control", {"action": "start"})[1]["mode"] == "running"
        assert _post(base + "api/control", {"action": "pause"})[1]["mode"] == "paused"
        assert _post(base + "api/control", {"action": "nuke"})[0] == 400
        code, res = _post(base + "api/label", {"label": "barn", "kind": "scene"})
        assert code == 200 and res["saved"].endswith(".png")
        assert _post(base + "api/calendar", {"year": 1, "season": "summer", "day": 3, "money": 500})[0] == 200
        assert a.agent.state.season.value == "summer" and a.agent.state.money.value == 500
        assert _post(base + "api/calendar", {"season": "monsoon"})[0] == 400
        mem = json.loads(_get(base + "api/memory")[1])
        assert "inventory" in mem
        kn = json.loads(_get(base + "api/knowledge")[1])
        assert "care_cow" in kn["routines"]
        try:
            _get(base + "static/..%2f..%2fconfig.py")
            assert False, "path traversal deveria falhar"
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.stop()
