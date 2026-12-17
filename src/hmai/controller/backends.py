"""Backends de entrada. O PCSX2 lê o teclado da janela focada; SendInput com scancode é aceito pelo Qt."""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from typing import Protocol

from hmai.controller.buttons import Button
from hmai.utils.win32 import EXTENDED_VK, IS_WINDOWS, user32, vk_from_name

log = logging.getLogger(__name__)


class InputBackend(Protocol):
    name: str

    def press(self, button: Button) -> None: ...
    def release(self, button: Button) -> None: ...
    def release_all(self) -> None: ...


class NullBackend:
    """Não envia nada; registra eventos. Usado em --dry-run e testes."""

    name = "null"

    def __init__(self) -> None:
        self.events: list[tuple[float, str, Button]] = []
        self.held: set[Button] = set()
        self._lock = threading.Lock()

    def press(self, button: Button) -> None:
        with self._lock:
            self.held.add(button)
            self.events.append((time.monotonic(), "down", button))

    def release(self, button: Button) -> None:
        with self._lock:
            self.held.discard(button)
            self.events.append((time.monotonic(), "up", button))

    def release_all(self) -> None:
        with self._lock:
            for b in list(self.held):
                self.events.append((time.monotonic(), "up", b))
            self.held.clear()


if IS_WINDOWS:
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008


class KeyboardBackend:
    """Envia teclas via SendInput (scancode). Requer perfil de teclado configurado no PCSX2."""

    name = "keyboard"

    def __init__(self, keymap: dict[str, str]):
        if not IS_WINDOWS:
            raise RuntimeError("KeyboardBackend só funciona no Windows")
        self._keys: dict[Button, tuple[int, int]] = {}
        for btn_name, key_name in keymap.items():
            btn = Button(btn_name)
            vk = vk_from_name(key_name)
            scan = user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
            self._keys[btn] = (vk, scan)
        self.held: set[Button] = set()
        self._lock = threading.Lock()

    def _send(self, button: Button, up: bool) -> None:
        if button not in self._keys:
            raise ValueError(f"Botão {button.value} sem tecla mapeada em controller.keymap")
        vk, scan = self._keys[button]
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
        if vk in EXTENDED_VK:
            flags |= KEYEVENTF_EXTENDEDKEY
        inp = INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(wVk=0, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)))
        sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if sent != 1:
            log.error("SendInput falhou (erro %s) para %s", ctypes.get_last_error(), button.value)

    def press(self, button: Button) -> None:
        with self._lock:
            self._send(button, up=False)
            self.held.add(button)

    def release(self, button: Button) -> None:
        with self._lock:
            self._send(button, up=True)
            self.held.discard(button)

    def release_all(self) -> None:
        with self._lock:
            # Solta também teclas não registradas como pressionadas, por segurança.
            for btn in self._keys:
                try:
                    self._send(btn, up=True)
                except Exception:
                    pass
            self.held.clear()


class VGamepadBackend:
    """Controle Xbox 360 virtual (vgamepad + ViGEmBus). O PCSX2 deve estar mapeado para esse controle."""

    name = "vgamepad"

    def __init__(self) -> None:
        import vgamepad as vg  # type: ignore

        self.vg = vg
        self.pad = vg.VX360Gamepad()
        B = vg.XUSB_BUTTON
        self.buttons = {
            Button.CROSS: B.XUSB_GAMEPAD_A, Button.CIRCLE: B.XUSB_GAMEPAD_B,
            Button.SQUARE: B.XUSB_GAMEPAD_X, Button.TRIANGLE: B.XUSB_GAMEPAD_Y,
            Button.START: B.XUSB_GAMEPAD_START, Button.SELECT: B.XUSB_GAMEPAD_BACK,
            Button.L2: B.XUSB_GAMEPAD_LEFT_SHOULDER, Button.R2: B.XUSB_GAMEPAD_RIGHT_SHOULDER,
            Button.L3: B.XUSB_GAMEPAD_LEFT_THUMB, Button.R3: B.XUSB_GAMEPAD_RIGHT_THUMB,
            Button.UP: B.XUSB_GAMEPAD_DPAD_UP, Button.DOWN: B.XUSB_GAMEPAD_DPAD_DOWN,
            Button.LEFT: B.XUSB_GAMEPAD_DPAD_LEFT, Button.RIGHT: B.XUSB_GAMEPAD_DPAD_RIGHT,
        }
        self.held: set[Button] = set()
        self._lock = threading.Lock()

    def _apply_sticks(self) -> None:
        x = (1.0 if Button.LRIGHT in self.held else 0.0) - (1.0 if Button.LLEFT in self.held else 0.0)
        y = (1.0 if Button.LUP in self.held else 0.0) - (1.0 if Button.LDOWN in self.held else 0.0)
        self.pad.left_joystick_float(x_value_float=x, y_value_float=y)
        rx = (1.0 if Button.RRIGHT in self.held else 0.0) - (1.0 if Button.RLEFT in self.held else 0.0)
        ry = (1.0 if Button.RUP in self.held else 0.0) - (1.0 if Button.RDOWN in self.held else 0.0)
        self.pad.right_joystick_float(x_value_float=rx, y_value_float=ry)
        # No perfil do usuário L1/R1 ficam nos gatilhos (ver PCSX2.ini). Mantemos esse padrão.
        self.pad.left_trigger_float(1.0 if Button.L1 in self.held else 0.0)
        self.pad.right_trigger_float(1.0 if Button.R1 in self.held else 0.0)

    def _update(self, button: Button, down: bool) -> None:
        if down:
            self.held.add(button)
        else:
            self.held.discard(button)
        if button in self.buttons:
            (self.pad.press_button if down else self.pad.release_button)(button=self.buttons[button])
        self._apply_sticks()
        self.pad.update()

    def press(self, button: Button) -> None:
        with self._lock:
            self._update(button, True)

    def release(self, button: Button) -> None:
        with self._lock:
            self._update(button, False)

    def release_all(self) -> None:
        with self._lock:
            self.pad.reset()
            self.held.clear()
            self.pad.update()


def create_backend(kind: str, keymap: dict[str, str]) -> InputBackend:
    if kind == "null":
        return NullBackend()
    if kind == "keyboard":
        return KeyboardBackend(keymap)
    if kind == "vgamepad":
        return VGamepadBackend()
    raise ValueError(f"Backend de controle desconhecido: {kind}")
