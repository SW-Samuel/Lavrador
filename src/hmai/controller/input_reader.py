"""Leitura de entrada humana: hotkeys globais (GetAsyncKeyState) e controle físico (XInput)."""
from __future__ import annotations

import configparser
import ctypes
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from hmai.controller.buttons import Button
from hmai.utils.win32 import IS_WINDOWS, key_is_down, vk_from_name

log = logging.getLogger(__name__)


class HotkeyListener(threading.Thread):
    """Detecta borda de descida de teclas globais por polling (funciona com qualquer janela em foco)."""

    def __init__(self, bindings: dict[str, Callable[[], None]], poll_s: float = 0.03):
        super().__init__(name="hotkeys", daemon=True)
        self.bindings = {vk_from_name(k): cb for k, cb in bindings.items()}
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._prev: dict[int, bool] = {vk: False for vk in self.bindings}

    def run(self) -> None:
        if not IS_WINDOWS:
            log.warning("Hotkeys globais indisponíveis fora do Windows")
            return
        while not self._stop.is_set():
            for vk, cb in self.bindings.items():
                down = key_is_down(vk)
                if down and not self._prev[vk]:
                    try:
                        cb()
                    except Exception:
                        log.exception("Erro no callback de hotkey")
                self._prev[vk] = down
            time.sleep(self.poll_s)

    def stop(self) -> None:
        self._stop.set()


# ---------------- XInput ----------------
XINPUT_MASKS = {
    "DPadUp": 0x0001, "DPadDown": 0x0002, "DPadLeft": 0x0004, "DPadRight": 0x0008,
    "Start": 0x0010, "Back": 0x0020, "LeftStick": 0x0040, "RightStick": 0x0080,
    "LeftShoulder": 0x0100, "RightShoulder": 0x0200,
    "FaceSouth": 0x1000, "FaceEast": 0x2000, "FaceWest": 0x4000, "FaceNorth": 0x8000,
}

# Mapeamento padrão SDL->PS2 caso não exista PCSX2.ini (layout posicional Xbox)
DEFAULT_SDL_BINDINGS = {
    "up": "DPadUp", "down": "DPadDown", "left": "DPadLeft", "right": "DPadRight",
    "cross": "FaceSouth", "circle": "FaceEast", "square": "FaceWest", "triangle": "FaceNorth",
    "select": "Back", "start": "Start", "l1": "LeftShoulder", "r1": "RightShoulder",
    "l2": "+LeftTrigger", "r2": "+RightTrigger", "l3": "LeftStick", "r3": "RightStick",
    "lup": "-LeftY", "ldown": "+LeftY", "lleft": "-LeftX", "lright": "+LeftX",
    "rup": "-RightY", "rdown": "+RightY", "rleft": "-RightX", "rright": "+RightX",
}


def load_pcsx2_pad_bindings(ini_path: Path | None) -> dict[str, str]:
    """Lê [Pad1] do PCSX2.ini e devolve {botão_ps2: nome_sdl} para entradas 'SDL-0/...'."""
    if not ini_path or not ini_path.exists():
        return dict(DEFAULT_SDL_BINDINGS)
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment]
    try:
        parser.read(ini_path, encoding="utf-8")
    except configparser.Error as exc:
        log.warning("Não consegui ler %s: %s", ini_path, exc)
        return dict(DEFAULT_SDL_BINDINGS)
    if "Pad1" not in parser:
        return dict(DEFAULT_SDL_BINDINGS)
    out: dict[str, str] = {}
    for key, value in parser["Pad1"].items():
        btn = key.lower()
        if btn in {b.value for b in Button} and value.startswith("SDL-0/"):
            out[btn] = value.split("/", 1)[1]
    return out or dict(DEFAULT_SDL_BINDINGS)


def find_pcsx2_ini() -> Path | None:
    candidates = [Path.home() / "Documents" / "PCSX2" / "inis" / "PCSX2.ini"]
    return next((c for c in candidates if c.exists()), None)


if IS_WINDOWS:
    from ctypes import wintypes

    class XINPUT_GAMEPAD(ctypes.Structure):
        _fields_ = [("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                    ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                    ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]

    class XINPUT_STATE(ctypes.Structure):
        _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


class XInputReader:
    def __init__(self, bindings: dict[str, str], index: int = 0, stick_threshold: float = 0.5):
        self.bindings = bindings
        self.index = index
        self.threshold = stick_threshold
        self._dll = None
        if IS_WINDOWS:
            for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
                try:
                    self._dll = ctypes.WinDLL(name)
                    break
                except OSError:
                    continue

    @property
    def available(self) -> bool:
        return self._dll is not None

    def _sdl_active(self, sdl: str, gp) -> bool:
        if sdl in XINPUT_MASKS:
            return bool(gp.wButtons & XINPUT_MASKS[sdl])
        if sdl.endswith("Trigger"):
            val = gp.bLeftTrigger if "Left" in sdl else gp.bRightTrigger
            return val / 255.0 > self.threshold
        axis_map = {"LeftX": gp.sThumbLX, "LeftY": -gp.sThumbLY, "RightX": gp.sThumbRX, "RightY": -gp.sThumbRY}
        sign, axis = sdl[0], sdl[1:]
        if axis in axis_map:  # SDL: Y positivo = para baixo; XInput: Y positivo = para cima
            v = axis_map[axis] / 32767.0
            return v > self.threshold if sign == "+" else v < -self.threshold
        return False

    def pressed(self) -> set[Button]:
        if not self._dll:
            return set()
        state = XINPUT_STATE()
        if self._dll.XInputGetState(self.index, ctypes.byref(state)) != 0:
            return set()
        gp = state.Gamepad
        return {Button(b) for b, sdl in self.bindings.items() if self._sdl_active(sdl, gp)}


class HumanInputPoller:
    """Une teclado (keymap do PCSX2) e XInput num conjunto de botões PS2 pressionados."""

    def __init__(self, keymap: dict[str, str], xinput: XInputReader | None = None):
        self.keys = {Button(b): vk_from_name(k) for b, k in keymap.items()}
        self.xinput = xinput

    def pressed(self) -> set[Button]:
        out = {b for b, vk in self.keys.items() if key_is_down(vk)}
        if self.xinput:
            out |= self.xinput.pressed()
        return out
