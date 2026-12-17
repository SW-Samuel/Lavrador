import threading
import time

import numpy as np

from conftest import make_scene
from sim_game import SimGame, outlined_text
from hmai.controller.buttons import Button
from hmai.controller.controller import GameController
from hmai.core.app import build_app
from hmai.core.state import GameState, Observation
from hmai.discovery.motor import MotorLearner
from hmai.discovery.places import PlaceTracker
from hmai.memory.database import Memory
from hmai.navigation.routines import Routine, RoutineLibrary, Segment
from hmai.navigation.topology import ANY, MOVED, Topology
from hmai.perception.detectors import outlined_text_score
from hmai.perception.signature import SignatureLibrary

ROI = [0.03, 0.62, 0.97, 0.98]


def ob(black=False, dialog=False):
    return Observation(time.time(), (640, 480), "unknown", 0.0, [], black, 0 if black else 100, dialog, 0.0, False,
                       None, [], {}, 0.1)


def feed(tracker, kind, n=3, seed=0):
    out = None
    for i in range(n):
        out = tracker.update(ob(), make_scene(kind, seed + i)) or out
    return out


def test_tracker_discovers_places_and_entries(tmp_path):
    mem = Memory(":memory:")
    t = PlaceTracker(SignatureLibrary(tmp_path), mem)
    a = feed(t, "farm")
    assert a.new and a.place == "lugar_001" and a.entered_from is None
    t.update(ob(black=True), np.zeros((480, 640, 3), np.uint8))
    assert t.current is None
    b = feed(t, "barn", seed=10)
    assert b.new and b.place == "lugar_002" and b.entered_from == "lugar_001"
    t.update(ob(black=True), np.zeros((480, 640, 3), np.uint8))
    back = feed(t, "farm", seed=20)
    assert not back.new and back.place == "lugar_001" and back.entered_from == "lugar_002"
    assert mem.place_count() == 2
    assert {p["label"]: p["visits"] for p in mem.places()} == {"lugar_001": 2, "lugar_002": 1}


def test_tracker_ignores_dialog_frames(tmp_path):
    t = PlaceTracker(SignatureLibrary(tmp_path), Memory(":memory:"))
    for i in range(5):
        assert t.update(ob(dialog=True), outlined_text(make_scene("farm", i))) is None
    assert t.current is None


def test_outlined_text_detector():
    present, conf = outlined_text_score(outlined_text(make_scene("barn", 2)), ROI)
    assert present and conf > 0.5
    for kind in ("farm", "barn", "house", "noise"):
        assert not outlined_text_score(make_scene(kind, 3), ROI)[0]
    snow = np.full((480, 640, 3), 240, np.uint8)
    snow[::7] = 40
    assert not outlined_text_score(snow, ROI)[0]


def test_motor_learns_dialog_button_by_experiment():
    sim = SimGame()
    gate = threading.Event()
    gate.set()
    ctl = GameController(sim, gate, 0.02, 0.0)
    mem = Memory(":memory:")

    def look():
        f = sim.grab()
        return ob(dialog=sim.dialog), f

    motor = MotorLearner(mem, ctl, look, ROI, first_guess="circle", settle_s=0.01)
    for _ in range(12):
        sim.dialog = True  # o jogo reabre o diálogo a cada fala
        motor.press_in_dialog()
    assert motor.known_dialog_button() == "cross"  # descobriu, apesar do palpite inicial errado
    eff = mem.button_effects()
    assert eff[("circle", "dialog")]["dialog_advanced"] == 0


def test_topology_entry_rules():
    def route(name, a, b, entry="none"):
        meta = {} if entry == "none" else {"entry_from": entry}
        return Routine(name, "route", a, b, [Segment([], None)], meta=meta)

    manual = route("manual", "A", "B")
    disc = route("disc", "A", "C", entry="B")
    topo = Topology([manual, disc])
    assert [r.name for r in topo.path("A", "C", "B")[0]] == ["disc"]
    assert topo.path("A", "C", "X") is None          # entrou por outra porta: sequência não vale
    assert topo.path("A", "C", MOVED) is None        # já se afastou da entrada
    assert topo.path("A", "C", ANY) is not None       # sem modo descoberta
    assert [r.name for r in topo.path("A", "B", MOVED)[0]] == ["manual"]


def test_autonomous_discovery_end_to_end(cfg, project):
    """Sem rótulos, rotinas ou regras: o agente deve achar lugares, portas e rotas reproduzíveis sozinho."""
    cfg.set("discovery.durations", [0.06, 0.15])
    cfg.set("discovery.move_hold_s", 0.05)
    cfg.set("discovery.settle_s", 0.02)
    sim = SimGame(door_s=0.25)
    mem = Memory(project / "data" / "database" / "d.sqlite3")
    app = build_app(cfg, source=sim, backend=sim, memory=mem)
    app.agent.state.time_minutes = None
    app.control.start_resume()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        app.agent.step()
        edges = [e for e in mem.edges() if e["actions"]]
        if mem.place_count() >= 3 and len(edges) >= 2:
            break
    places = mem.places()
    assert len(places) >= 3, (places, sim.visits)
    replayable = [e for e in mem.edges() if e["actions"]]
    assert len(replayable) >= 2, mem.edges()
    assert app.control.mode == "running"
    # As rotas descobertas viram rotinas carregáveis, com a porta de entrada registrada
    lib = RoutineLibrary(cfg.path("routines.dir"))
    disc = [r for r in lib.routes() if r.source == "discovered"]
    assert disc and all("entry_from" in r.meta for r in disc)
    # Aprendeu que o analógico mexe a tela
    assert app.agent.executor.motor.working_moves()
    mem.close()


def test_real_frames_dialog_advance_detected():
    """Frames reais do PCSX2: X avançou 'What nice weather...' → 'Where are we going?'."""
    from pathlib import Path

    import cv2

    from hmai.perception.detectors import outlined_text_score, region_change

    fx = Path(__file__).parent / "fixtures"
    a, b = cv2.imread(str(fx / "real_dialog_a.png")), cv2.imread(str(fx / "real_dialog_b.png"))
    roi = [0.03, 0.62, 0.97, 0.98]
    small = lambda im: cv2.resize(im, (640, 480), interpolation=cv2.INTER_AREA)  # noqa: E731
    assert region_change(small(a), small(b), roi) > 0.04
    assert region_change(small(a), small(a), roi) < 0.01
    assert outlined_text_score(small(a), roi)[0] and outlined_text_score(small(b), roi)[0]


def test_continuous_play_with_background_vision(cfg, project):
    """Modo real: visão contínua em thread + decisões encadeadas, sem pausas de observação."""
    import json
    import urllib.request

    from hmai.dashboard.server import DashboardServer

    cfg.set("discovery.durations", [0.06, 0.15])
    cfg.set("discovery.move_hold_s", 0.05)
    cfg.set("discovery.settle_s", 0.02)
    cfg.set("agent.vision_fps", 40)
    sim = SimGame(door_s=0.25)
    mem = Memory(":memory:")
    app = build_app(cfg, source=sim, backend=sim, memory=mem)
    app.control.start_resume()
    t = threading.Thread(target=app.agent.run)
    t.start()
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline and mem.place_count() < 3:
        time.sleep(0.2)
    srv = DashboardServer(app, "127.0.0.1", 0)
    srv.start()
    try:
        with urllib.request.urlopen(srv.url + "api/map", timeout=3) as r:
            world = json.loads(r.read())
    finally:
        srv.stop()
        app.control.stop()
        t.join(5)
    assert app.agent._vision_thread is not None
    assert mem.place_count() >= 3, sim.visits
    assert len(world["places"]) >= 3 and world["motor"]["working_moves"]
    # Movimento contínuo: muitos comandos em pouco tempo (não "um passo por observação lenta")
    downs = [e for e in sim.events if e[0] == "down"]
    assert len(downs) > 20


def test_discovered_route_replays_in_sim(cfg, project):
    """Uma rota descoberta, reproduzida a partir da mesma entrada, leva ao mesmo destino."""
    cfg.set("discovery.durations", [0.06, 0.15])
    cfg.set("discovery.move_hold_s", 0.05)
    cfg.set("discovery.settle_s", 0.02)
    sim = SimGame(door_s=0.25)
    mem = Memory(":memory:")
    app = build_app(cfg, source=sim, backend=sim, memory=mem)
    app.control.start_resume()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not [e for e in mem.edges() if e["actions"]]:
        app.agent.step()
    first = next(e for e in mem.edges() if e["actions"])
    route = next(r for r in RoutineLibrary(cfg.path("routines.dir")).routes()
                 if r.meta.get("primitives") == first["actions"] and r.start_scene == first["from_place"])
    # Jogo novo, personagem recém-chegado ao lugar de origem (no simulador toda chegada é no mesmo ponto)
    for letter in "ABC":
        sim2 = SimGame(door_s=0.25)
        sim2.place = letter
        app2 = build_app(cfg, source=sim2, backend=sim2, memory=mem)
        for _ in range(4):
            app2.agent.observe()
        if app2.agent.tracker.current == first["from_place"]:
            break
    app2.control.start_resume()
    res = app2.agent.executor.runner.run(route)
    assert res.success, res.reason
    for _ in range(4):
        app2.agent.observe()
    assert app2.agent.tracker.current == first["to_place"]
    mem.close()
