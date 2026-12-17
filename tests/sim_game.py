"""Mini-jogo simulado para testar o aprendizado autônomo sem PCSX2.

Lugares A (fazenda), B (celeiro), C (casa). Andar move a câmera (imagem desloca). Portas:
  A --segurar 'lup' (acumulado ≥ door_s)--> B
  B --'ldown' ≥ door_s--> A        B --'lright' ≥ door_s--> C        C --'lleft' ≥ door_s--> B
Transições mostram tela preta por alguns quadros. Em A, apertar ✕ parado na entrada abre um diálogo
(texto branco com contorno, como no AWL), que só fecha com ✕. O agente não recebe nenhuma dessas regras.
"""
from __future__ import annotations

import threading
import time

import cv2
import numpy as np

from conftest import make_scene
from hmai.controller.buttons import Button

DOORS = {("A", "lup"): "B", ("B", "ldown"): "A", ("B", "lright"): "C", ("C", "lleft"): "B"}
MOVES = {"lup", "ldown", "lleft", "lright", "up", "down", "left", "right"}


def outlined_text(img: np.ndarray, lines=("Takakura", "Ah... What nice weather we have today.")) -> np.ndarray:
    out = img.copy()
    h = out.shape[0]
    for i, text in enumerate(lines):
        y = int(h * 0.72) + i * 30
        cv2.putText(out, text, (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5)
        cv2.putText(out, text, (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return out


class SimGame:
    name = "sim"

    def __init__(self, door_s: float = 0.25, black_frames: int = 2):
        self.door_s = door_s
        self.black_frames_n = black_frames
        self.images = {"A": make_scene("farm", 1), "B": make_scene("barn", 1), "C": make_scene("house", 1)}
        self.place = "A"
        self.offset = 0.0
        self.acc: dict[str, float] = {}
        self.black = 0
        self.dialog = False
        self.moved_since_entry = False
        self.held: dict[Button, float] = {}
        self.events: list = []
        self.visits = ["A"]
        self._lock = threading.Lock()

    # ---- InputBackend ----
    def press(self, button: Button) -> None:
        with self._lock:
            self.held[button] = time.monotonic()
            self.events.append(("down", button.value))
            if button == Button.CROSS:
                if self.dialog:
                    self.dialog = False
                elif self.place == "A" and not self.moved_since_entry and not self.black:
                    self.dialog = True

    def release(self, button: Button) -> None:
        with self._lock:
            start = self.held.pop(button, None)
            if start is None:
                return
            dur = time.monotonic() - start
            if button.value in MOVES and not self.dialog and not self.black:
                self.moved_since_entry = True
                self.offset += dur * 300
                self.acc[button.value] = self.acc.get(button.value, 0.0) + dur
                dest = DOORS.get((self.place, button.value))
                if dest and self.acc[button.value] >= self.door_s:
                    self.place, self.offset, self.acc, self.black = dest, 0.0, {}, self.black_frames_n
                    self.moved_since_entry = False
                    self.visits.append(dest)

    def release_all(self) -> None:
        for b in list(self.held):
            self.release(b)

    # ---- FrameSource ----
    def describe(self) -> str:
        return f"sim:{self.place}"

    def grab(self) -> np.ndarray:
        with self._lock:
            if self.black:
                self.black -= 1
                return np.zeros((480, 640, 3), np.uint8)
            img = np.roll(self.images[self.place], int(self.offset) % 640, axis=1)
            return outlined_text(img) if self.dialog else img.copy()
