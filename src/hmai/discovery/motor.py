"""Aprendizado motor autônomo: descobre o efeito dos botões por experimentos controlados e medidos.

- Em diálogo: qual botão faz o texto avançar (mede a mudança na região do texto).
- Andando: quais direções do analógico mexem a cena (e quanto), via correlação de fase.
- Nada é presumido: o padrão de config (✕ avança) é só a primeira hipótese testada.
"""
from __future__ import annotations

import logging
from typing import Callable

import cv2
import numpy as np

from hmai.controller.controller import GameController
from hmai.core.state import Observation
from hmai.memory.database import Memory
from hmai.perception.detectors import ChangeDetector, crop_norm, region_change

log = logging.getLogger(__name__)

FACE = ["cross", "circle", "square", "triangle"]
MOVES = ["lup", "ldown", "lleft", "lright"]
LookFn = Callable[[], tuple[Observation | None, np.ndarray | None]]


def motion(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """(dx, dy, mudança) entre dois quadros: deslocamento global por correlação de fase."""
    ga = cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
    gb = cv2.resize(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), (160, 120)).astype(np.float32)
    (dx, dy), _ = cv2.phaseCorrelate(ga, gb)
    return float(dx), float(dy), ChangeDetector.diff(ga, gb)


class MotorLearner:
    def __init__(self, memory: Memory, controller: GameController, look: LookFn, dialog_roi: list[float],
                 first_guess: str = "cross", min_trials: int = 2, settle_s: float = 0.25, move_hold_s: float = 0.5):
        self.memory = memory
        self.controller = controller
        self.look = look
        self.dialog_roi = dialog_roi
        self.order = [first_guess] + [b for b in FACE if b != first_guess]
        self.min_trials = min_trials
        self.settle_s = settle_s
        self.move_hold_s = move_hold_s

    # -------- conhecimento aprendido --------
    def _rate(self, button: str, context: str, field: str) -> tuple[int, float]:
        e = self.memory.button_effects().get((button, context))
        if not e or not e["n"]:
            return 0, 0.0
        return e["n"], e[field] / e["n"]

    def dialog_button(self) -> str:
        """Melhor botão conhecido para avançar diálogo; enquanto houver dúvida, o próximo a testar."""
        best, best_rate = None, -1.0
        for b in self.order:
            n, rate = self._rate(b, "dialog", "dialog_advanced")
            if n >= self.min_trials and rate >= 0.5 and rate > best_rate:
                best, best_rate = b, rate
        if best:
            return best
        for b in self.order:
            if self._rate(b, "dialog", "dialog_advanced")[0] < self.min_trials:
                return b
        return max(self.order, key=lambda b: self._rate(b, "dialog", "dialog_advanced")[1])

    def known_dialog_button(self) -> str | None:
        b = self.dialog_button()
        n, rate = self._rate(b, "dialog", "dialog_advanced")
        return b if n >= self.min_trials and rate >= 0.5 else None

    def needs_movement_learning(self) -> str | None:
        eff = self.memory.movement_effects()
        return next((b for b in MOVES if eff.get(b, {}).get("n", 0) < self.min_trials), None)

    def working_moves(self, min_change: float = 0.02) -> list[str]:
        eff = self.memory.movement_effects()
        return [b for b in MOVES if eff.get(b) and eff[b]["n"] and eff[b]["change_sum"] / eff[b]["n"] >= min_change]

    # -------- experimentos --------
    def _roi_change(self, a: np.ndarray, b: np.ndarray) -> float:
        return region_change(a, b, self.dialog_roi)

    def press_in_dialog(self) -> tuple[str, bool]:
        """Aperta o botão candidato num diálogo e mede se o texto avançou. Retorna (botão, avançou)."""
        button = self.dialog_button()
        obs0, f0 = self.look()
        if obs0 is None or f0 is None:
            return button, False
        self.controller.press(button)
        self.controller.wait(self.settle_s)
        obs1, f1 = self.look()
        if obs1 is None or f1 is None:
            return button, False
        change = self._roi_change(f0, f1)
        advanced = (not obs1.dialog) or obs1.is_black or change > 0.04
        self.memory.record_button_effect(button, "dialog", change > 0.02, change, advanced)
        log.debug("Diálogo: %s → mudança %.3f avançou=%s", button, change, advanced)
        return button, advanced

    def learn_movement(self, button: str, hold_s: float | None = None) -> tuple[float, float, float]:
        obs0, f0 = self.look()
        if f0 is None:
            return 0.0, 0.0, 0.0
        self.controller.hold([button], hold_s or self.move_hold_s)
        _, f1 = self.look()
        if f1 is None:
            return 0.0, 0.0, 0.0
        dx, dy, change = motion(f0, f1)
        self.memory.record_movement(button, dx, dy, change)
        log.info("Movimento %s: dx=%.1f dy=%.1f mudança=%.3f", button, dx, dy, change)
        return dx, dy, change

    def summary(self) -> dict:
        return {"dialog_button": self.known_dialog_button(), "testing_dialog_button": self.dialog_button(),
                "working_moves": self.working_moves(), "pending_move_test": self.needs_movement_learning()}
