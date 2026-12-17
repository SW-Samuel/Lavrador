"""Controlador de alto nível. Toda espera é fatiada e checa o 'gate': ao pausar, solta tudo na hora."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Iterable

from hmai.controller.backends import InputBackend
from hmai.controller.buttons import Button, direction_buttons, parse_button

log = logging.getLogger(__name__)

SLICE_S = 0.01
MOVE_BUTTONS = {"up", "down", "left", "right", "lup", "ldown", "lleft", "lright"}


class ActionInterrupted(Exception):
    """Ação interrompida por pausa/encerramento ou perda de foco."""


@dataclass
class TimedInput:
    """Evento de linha do tempo: segura `button` de `start` até `start + duration` (segundos)."""

    start: float
    button: Button
    duration: float


class GameController:
    def __init__(
        self,
        backend: InputBackend,
        gate: threading.Event,
        default_press_s: float = 0.08,
        inter_press_s: float = 0.08,
        movement: str = "lstick",
        focus_check: Callable[[], bool] | None = None,
    ):
        self.backend = backend
        self.gate = gate
        self.default_press_s = default_press_s
        self.inter_press_s = inter_press_s
        self.movement = movement
        self.focus_check = focus_check
        self.history: deque[tuple[float, str]] = deque(maxlen=200)
        self.move_count = 0  # incrementa a cada comando com direção (o personagem pode ter saído do lugar)
        self._lock = threading.RLock()

    def _count_moves(self, buttons) -> None:
        if any(b.value in MOVE_BUTTONS for b in buttons):
            self.move_count += 1

    # -------- utilidades --------
    def _check(self) -> None:
        if not self.gate.is_set():
            self.release_all()
            raise ActionInterrupted("pausado")

    def wait(self, seconds: float) -> None:
        end = time.monotonic() + max(0.0, seconds)
        while True:
            self._check()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(SLICE_S, remaining))

    def _ensure_focus(self) -> None:
        if self.focus_check and not self.focus_check():
            self.release_all()
            raise ActionInterrupted("PCSX2 sem foco")

    def release_all(self) -> None:
        try:
            self.backend.release_all()
        except Exception as exc:  # nunca deixar uma falha aqui travar a pausa
            log.error("Falha ao soltar teclas: %s", exc)

    # -------- comandos --------
    def press(self, button: Button | str, duration: float | None = None) -> None:
        btn = parse_button(button)
        with self._lock:
            self._check()
            self._ensure_focus()
            self.history.append((time.time(), f"press {btn.value} {duration or self.default_press_s:.2f}s"))
            self._count_moves([btn])
            self.backend.press(btn)
            try:
                self.wait(duration if duration is not None else self.default_press_s)
            finally:
                self.backend.release(btn)
            self.wait(self.inter_press_s)

    def hold(self, buttons: Iterable[Button | str], duration: float) -> None:
        btns = [parse_button(b) for b in buttons]
        with self._lock:
            self._check()
            self._ensure_focus()
            self.history.append((time.time(), f"hold {'+'.join(b.value for b in btns)} {duration:.2f}s"))
            self._count_moves(btns)
            for b in btns:
                self.backend.press(b)
            try:
                self.wait(duration)
            finally:
                for b in btns:
                    self.backend.release(b)

    def walk(self, direction: str, seconds: float) -> None:
        self.hold(direction_buttons(direction, self.movement), seconds)

    def sequence(self, buttons: Iterable[Button | str], duration: float | None = None) -> None:
        for b in buttons:
            self.press(b, duration)

    def run_timeline(self, events: list[TimedInput]) -> None:
        """Reproduz uma linha do tempo com sobreposição de botões (ex.: andar + apertar)."""
        if not events:
            return
        actions: list[tuple[float, int, Button]] = []
        for ev in events:
            actions.append((ev.start, 1, ev.button))
            actions.append((ev.start + max(ev.duration, 0.02), 0, ev.button))
        actions.sort(key=lambda a: (a[0], a[1]))  # releases antes de presses no mesmo instante
        with self._lock:
            self._check()
            self._ensure_focus()
            self.history.append((time.time(), f"timeline {len(events)} eventos {actions[-1][0]:.1f}s"))
            self._count_moves([e.button for e in events])
            t0 = time.monotonic()
            held: set[Button] = set()
            try:
                for at, down, btn in actions:
                    self.wait(at - (time.monotonic() - t0))
                    if down:
                        self.backend.press(btn)
                        held.add(btn)
                    else:
                        self.backend.release(btn)
                        held.discard(btn)
            finally:
                for btn in held:
                    self.backend.release(btn)
