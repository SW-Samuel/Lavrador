import threading
import time

from hmai.controller.backends import NullBackend
from hmai.controller.buttons import Button
from hmai.controller.controller import GameController, TimedInput
from hmai.core.state import Observation
from hmai.navigation.recorder import RoutineRecorder
from hmai.navigation.routines import Checkpoint, Routine, RoutineLibrary, RoutineRunner, Segment
from hmai.navigation.topology import Topology


def o(scene, conf=0.9):
    return Observation(time.time(), (640, 480), scene, conf, [], False, 100, False, 0, False, None, [], {}, 0.1)


def controller():
    g = threading.Event()
    g.set()
    be = NullBackend()
    return GameController(be, g, 0.01, 0.0), be, g


def route(name, a, b, cp=None):
    seg = Segment([TimedInput(0.0, Button.LUP, 0.02)], Checkpoint(cp, 0.7, 0.2) if cp else None)
    return Routine(name, "route", a, b, [seg])


def test_roundtrip_yaml(tmp_path):
    r = route("a_to_b", "a", "b", cp="mid")
    r.save(tmp_path)
    lib = RoutineLibrary(tmp_path)
    loaded = lib.get("a_to_b")
    assert loaded.to_dict() == r.to_dict()
    (tmp_path / "bad.yaml").write_text("name: x\nkind: route\nstart_scene: a\nsegments: []\n")
    lib.reload()
    assert "bad.yaml" in lib.errors


def test_documented_example_is_valid():
    import yaml

    from conftest import REPO

    data = yaml.safe_load((REPO / "docs" / "examples" / "house_to_barn.example.yaml").read_text(encoding="utf-8"))
    r = Routine.from_dict(data)
    assert r.kind == "route" and len(r.segments) == 2 and r.segments[1].checkpoint.scene == "barn"


def test_runner_verifies_checkpoints_and_end():
    ctl, be, _ = controller()
    seen = iter([o("mid"), o("b")] + [o("b")] * 10)
    res = RoutineRunner(ctl, lambda: next(seen), poll_s=0.01).run(route("r", "a", "b", cp="mid"))
    assert res.success, res.reason
    assert any(k == "down" for _, k, _ in be.events)


def test_runner_fails_on_wrong_checkpoint():
    ctl, _, _ = controller()
    res = RoutineRunner(ctl, lambda: o("elsewhere"), poll_s=0.01).run(route("r", "a", "b", cp="mid"))
    assert not res.success and res.failed_segment == 0 and "elsewhere" in res.reason


def test_runner_blocks_saving_routines():
    ctl, be, _ = controller()
    r = Routine("save", "task", "house", None, [Segment([TimedInput(0, Button.CROSS, 0.02)])], saves_game=True)
    res = RoutineRunner(ctl, lambda: o("house")).run(r, allow_save=False)
    assert not res.success and "salva" in res.reason and not be.events


def test_runner_interrupted_by_pause():
    ctl, be, gate = controller()
    r = Routine("long", "task", "a", None, [Segment([TimedInput(0, Button.LUP, 3.0)])])
    threading.Timer(0.05, gate.clear).start()
    res = RoutineRunner(ctl, lambda: o("a")).run(r)
    assert not res.success and "interrompida" in res.reason and not be.held


def test_topology_prefers_reliable_routes():
    fast = route("fast", "a", "c")
    slow1, slow2 = route("s1", "a", "b"), route("s2", "b", "c")
    rates = {"fast": 0.05, "s1": 0.95, "s2": 0.95}
    topo = Topology([fast, slow1, slow2], lambda n: rates[n])
    path, _ = topo.path("a", "c")
    assert [r.name for r in path] == ["s1", "s2"]
    assert topo.path("c", "a") is None
    assert topo.path("a", "a") == ([], 0.0)
    blocked = Topology([fast, slow1, slow2], lambda n: rates[n], blocked=lambda n: n == "s2")
    assert [r.name for r in blocked.path("a", "c")[0]] == ["fast"]


def test_recorder_builds_segments():
    pressed: set = set()
    rec = RoutineRecorder(lambda: pressed)
    t0 = rec._seg_start
    pressed.add(Button.LUP)
    rec.poll(t0 + 0.1)
    rec.poll(t0 + 0.5)
    rec.checkpoint("farm", now=t0 + 1.0)  # LUP ainda pressionado: cortado e reaberto
    pressed.clear()
    rec.poll(t0 + 1.4)
    pressed.add(Button.CROSS)
    rec.poll(t0 + 1.6)
    pressed.clear()
    rec.poll(t0 + 1.7)
    r = rec.finish("house_to_farm", "route", "house", "farm", now=t0 + 2.0)
    assert len(r.segments) == 2 and r.segments[0].checkpoint.scene == "farm"
    first = r.segments[0].inputs[0]
    assert first.button == Button.LUP and abs(first.start - 0.1) < 1e-6 and abs(first.duration - 0.9) < 1e-6
    names = [(i.button, round(i.start, 2), round(i.duration, 2)) for i in r.segments[1].inputs]
    assert names == [(Button.LUP, 0.0, 0.4), (Button.CROSS, 0.6, 0.1)]
