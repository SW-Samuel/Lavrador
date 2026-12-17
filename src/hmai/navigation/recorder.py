"""Gravação de rotinas por demonstração humana (teclado ou controle XInput)."""
from __future__ import annotations

import logging
import time
from typing import Callable

from hmai.controller.buttons import Button
from hmai.controller.controller import TimedInput
from hmai.navigation.routines import Checkpoint, Routine, Segment

log = logging.getLogger(__name__)


class RoutineRecorder:
    """Amostra botões pressionados e converte em eventos (início, duração) por segmento.

    `pressed_fn` devolve o conjunto de botões PS2 pressionados agora (HumanInputPoller.pressed).
    """

    def __init__(self, pressed_fn: Callable[[], set[Button]], min_press_s: float = 0.03):
        self.pressed_fn = pressed_fn
        self.min_press_s = min_press_s
        self.segments: list[Segment] = []
        self._current: list[TimedInput] = []
        self._down: dict[Button, float] = {}
        self._seg_start = time.monotonic()

    def poll(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        pressed = self.pressed_fn()
        for b in pressed - set(self._down):
            self._down[b] = now
        for b in set(self._down) - pressed:
            self._close(b, now)

    def _close(self, b: Button, now: float) -> None:
        start = self._down.pop(b)
        dur = max(now - start, self.min_press_s)
        self._current.append(TimedInput(start - self._seg_start, b, dur))

    def checkpoint(self, scene: str, min_conf: float = 0.75, timeout: float = 4.0, now: float | None = None) -> None:
        """Fecha o segmento atual. Botões ainda pressionados são cortados aqui e reabertos no próximo segmento."""
        now = time.monotonic() if now is None else now
        still = list(self._down)
        for b in still:
            self._close(b, now)
        self._current.sort(key=lambda i: i.start)
        self.segments.append(Segment(self._current, Checkpoint(scene, min_conf, timeout)))
        self._current = []
        self._seg_start = now
        for b in still:
            self._down[b] = now

    def finish(self, name: str, kind: str, start_scene: str, end_scene: str | None, now: float | None = None,
               description: str = "") -> Routine:
        now = time.monotonic() if now is None else now
        for b in list(self._down):
            self._close(b, now)
        if self._current:
            self._current.sort(key=lambda i: i.start)
            self.segments.append(Segment(self._current, None))
        self._current = []
        if kind == "route" and not end_scene:
            raise ValueError("Rotas precisam de end_scene")
        return Routine(name, kind, start_scene, end_scene, self.segments, source="demonstration", description=description,
                       meta={"recorded_at": time.strftime("%Y-%m-%d %H:%M:%S")})
