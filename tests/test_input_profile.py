import sys

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))

from hmai.config import DEFAULTS  # noqa: E402
from hmai.controller.input_reader import DEFAULT_SDL_BINDINGS, load_pcsx2_pad_bindings  # noqa: E402
from make_input_profile import build_profile  # noqa: E402

INI = """[UI]
Theme = dark

[Pad1]
Type = DualShock2
Up = SDL-0/DPadUp
Cross = SDL-0/FaceSouth
L1 = SDL-0/+LeftTrigger
L2 = SDL-0/LeftShoulder
LUp = SDL-0/-LeftY
Deadzone = 0
"""


def test_reads_user_bindings(tmp_path):
    p = tmp_path / "PCSX2.ini"
    p.write_text(INI, encoding="utf-8")
    b = load_pcsx2_pad_bindings(p)
    assert b == {"up": "DPadUp", "cross": "FaceSouth", "l1": "+LeftTrigger", "l2": "LeftShoulder", "lup": "-LeftY"}
    assert load_pcsx2_pad_bindings(tmp_path / "missing.ini") == DEFAULT_SDL_BINDINGS


def test_profile_keeps_gamepad_and_adds_keyboard():
    text = build_profile(DEFAULTS["controller"]["keymap"], {"cross": "FaceSouth", "l1": "+LeftTrigger"})
    lines = text.splitlines()
    assert "Cross = Keyboard/K" in lines and "Cross = SDL-0/FaceSouth" in lines
    assert "L1 = SDL-0/+LeftTrigger" in lines and "Start = Keyboard/Return" in lines
    assert "LUp = Keyboard/W" in lines and "Up = Keyboard/Up" in lines


def test_xinput_axis_mapping():
    from hmai.controller.input_reader import XInputReader

    class GP:
        wButtons = 0x1000  # A
        bLeftTrigger = 255
        bRightTrigger = 0
        sThumbLX = 0
        sThumbLY = 30000  # para cima
        sThumbRX = 0
        sThumbRY = 0

    r = XInputReader({"cross": "FaceSouth", "l1": "+LeftTrigger", "lup": "-LeftY", "ldown": "+LeftY"})
    active = {b for b, s in r.bindings.items() if r._sdl_active(s, GP)}
    assert active == {"cross", "l1", "lup"}
