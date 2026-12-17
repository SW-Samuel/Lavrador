import threading
import time

import pytest

from hmai.controller.backends import NullBackend
from hmai.controller.buttons import Button, direction_buttons
from hmai.controller.controller import ActionInterrupted, GameController, TimedInput
from hmai.core.control import AgentControl


def make(gate_set=True, focus=None):
    gate = threading.Event()
    if gate_set:
        gate.set()
    be = NullBackend()
    return GameController(be, gate, 0.02, 0.0, focus_check=focus), be, gate


def test_press_records_down_and_up():
    ctl, be, _ = make()
    ctl.press("cross", 0.03)
    kinds = [(k, b) for _, k, b in be.events]
    assert kinds == [("down", Button.CROSS), ("up", Button.CROSS)]
    assert not be.held


def test_paused_controller_refuses_to_act():
    ctl, be, _ = make(gate_set=False)
    with pytest.raises(ActionInterrupted):
        ctl.press("cross")
    assert not any(k == "down" for _, k, _ in be.events)


def test_pause_interrupts_hold_and_releases_immediately():
    ctl, be, gate = make()
    threading.Timer(0.05, gate.clear).start()
    t0 = time.monotonic()
    with pytest.raises(ActionInterrupted):
        ctl.hold(["lup", "cross"], 5.0)
    assert time.monotonic() - t0 < 0.3
    assert not be.held


def test_walk_uses_stick_buttons():
    assert direction_buttons("up_left") == [Button.LUP, Button.LLEFT]
    assert direction_buttons("down", "dpad") == [Button.DOWN]
    with pytest.raises(ValueError):
        direction_buttons("sideways")


def test_timeline_overlap_order():
    ctl, be, _ = make()
    ctl.run_timeline([TimedInput(0.0, Button.LUP, 0.1), TimedInput(0.03, Button.CROSS, 0.02)])
    seq = [(k, b.value) for _, k, b in be.events]
    assert seq == [("down", "lup"), ("down", "cross"), ("up", "cross"), ("up", "lup")]
    assert not be.held


def test_focus_failure_interrupts():
    ctl, be, _ = make(focus=lambda: False)
    with pytest.raises(ActionInterrupted, match="foco"):
        ctl.press("cross")
    assert not be.held


def test_agent_control_pause_releases_and_starts_paused():
    c = AgentControl(start_paused=True)
    released = []
    c.bind_release(lambda: released.append(1))
    assert c.mode == "paused" and c.manual
    c.start_resume()
    assert c.mode == "running" and c.refresh_needed.is_set()
    c.pause("teste")
    assert c.mode == "paused" and released == [1] and c.pause_reason == "teste"
    c.stop()
    c.start_resume()  # não reativa depois de encerrar
    assert c.mode == "stopping"
