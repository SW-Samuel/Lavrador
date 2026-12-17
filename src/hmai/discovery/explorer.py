"""Exploração autônoma por curiosidade (não aleatória).

Para cada (lugar, porta de entrada), o agente mantém uma árvore de sequências de ações primitivas a partir
da entrada. A cada passo, escolhe a extensão com maior valor esperado:
    ainda não tentada → prioridade alta (evita desfazer o último movimento)
    já tentada        → novidade média + bônus de transição para lugar pouco visitado
                        + termo de incerteza (UCB) − penalidade por ficar preso
Resultados registrados: movimento, preso, interação (diálogo) e transição para outro lugar.
Uma transição vira ROTA reproduzível (a sequência exata desde a entrada), salva em data/routines/discovered/.
"""
from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from hmai.controller.buttons import Button, direction_buttons
from hmai.controller.controller import GameController, TimedInput
from hmai.discovery.motor import MotorLearner, motion
from hmai.discovery.places import PlaceTracker
from hmai.memory.database import Memory
from hmai.navigation.routines import Routine, Segment

log = logging.getLogger(__name__)

DIRS = ["up", "down", "left", "right", "up_left", "up_right", "down_left", "down_right"]
OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left", "up_left": "down_right",
            "down_right": "up_left", "up_right": "down_left", "down_left": "up_right"}
DURATIONS = (0.8, 2.0)
PRIMITIVES = [f"{d}:{t}" for d in DIRS for t in DURATIONS] + ["interact"]


@dataclass
class ExploreResult:
    primitive: str | None
    outcome: str  # moved | stuck | dialog | transition | learning | waiting | no_control
    novelty: float = 0.0
    new_place: bool = False
    detail: str = ""


def primitive_inputs(primitive: str, movement: str, confirm: str, t0: float = 0.0) -> list[TimedInput]:
    if primitive == "interact":
        return [TimedInput(t0, Button(confirm), 0.08)]
    direction, dur = primitive.split(":")
    return [TimedInput(t0, b, float(dur)) for b in direction_buttons(direction, movement)]


class Explorer:
    def __init__(self, memory: Memory, controller: GameController, look: Callable, tracker: PlaceTracker,
                 motor: MotorLearner, routine_dir: Path, max_depth: int = 8, c_ucb: float = 0.6,
                 stuck_change: float = 0.015, durations: tuple[float, ...] = DURATIONS):
        self.memory = memory
        self.controller = controller
        self.look = look
        self.tracker = tracker
        self.motor = motor
        self.routine_dir = routine_dir / "discovered"
        self.max_depth = max_depth
        self.c = c_ucb
        self.stuck_change = stuck_change
        self.primitives = [f"{d}:{t}" for d in DIRS for t in durations] + ["interact"]
        self.seq: list[str] | None = []  # None = "perdido" (fundo demais para reproduzir)
        self._arrival = None
        self._moves = 0
        self._pending: tuple | None = None  # último passo, para atribuir transições que chegam atrasadas
        self.no_control_streak = 0

    # -------- política --------
    def _score(self, primitive: str, stats: dict | None, total: int, last: str | None) -> float:
        if stats is None:
            prior = 1.0
            if last and primitive != "interact" and last != "interact":
                if primitive.split(":")[0] == OPPOSITE[last.split(":")[0]]:
                    prior = 0.4  # desfazer o último passo raramente revela algo novo
            if primitive == "interact":
                prior = 0.8
            return prior + 0.01 * (len(self.primitives) - self.primitives.index(primitive)) / len(self.primitives)
        tries = max(stats["tries"], 1)
        novelty = stats["novelty_sum"] / tries
        trans = stats["transitions"] / tries
        stuck = stats["stuck"] / tries
        return novelty + 0.5 * trans + self.c * math.sqrt(math.log(total + 1) / tries) - 0.5 * stuck

    def choose(self, place: str, entry: str | None) -> str:
        children = self.memory.explore_children(place, entry)
        base = self.seq or []
        total = sum(c["tries"] for c in children.values())
        last = base[-1] if base else None
        best, best_score = self.primitives[0], -1e9
        for p in self.primitives:
            key = json.dumps(base + [p]) if self.seq is not None else json.dumps(["*", p])
            s = self._score(p, children.get(key), total, last)
            if s > best_score:
                best, best_score = p, s
        return best

    # -------- passo --------
    def _sim_to_place(self, place: str, frame: np.ndarray) -> float:
        return dict(self.tracker.lib.rank(frame)).get(place, 0.0)

    def step(self) -> ExploreResult:
        place, entry = self.tracker.current, self.tracker.entered_from
        if place is None:
            self.controller.wait(0.05)
            return ExploreResult(None, "waiting", detail="reconhecendo o lugar")
        # 1) Registrar a chegada ANTES de qualquer movimento, para a sequência começar exatamente na entrada
        arrival = self.tracker.last_arrival
        transition_result = None
        if arrival is not self._arrival:  # cada chegada recomeça a árvore a partir da porta de entrada
            transition_result = self._attribute_transition(arrival)
            self.seq, self._arrival = [], arrival
            self._moves = self.controller.move_count
        elif self.controller.move_count != self._moves and self.seq is not None:
            self.seq = None  # algo moveu o personagem fora da árvore: sequência não é mais reproduzível
        if transition_result:
            return transition_result
        # 2) Aprendizado motor (seus movimentos invalidam a sequência desta visita, de propósito)
        pending = self.motor.needs_movement_learning()
        if pending:
            dx, dy, ch = self.motor.learn_movement(pending)
            return ExploreResult(None, "learning", detail=f"aprendendo movimento {pending}: mudança {ch:.3f}")
        if not self.motor.working_moves():
            self.no_control_streak += 1
            self.controller.wait(1.0)
            if self.no_control_streak % 10 == 0:  # reavalia: pode ter sido uma cena sem controle
                for b in ("lup", "ldown"):
                    self.motor.learn_movement(b)
            return ExploreResult(None, "no_control", detail="nenhum movimento muda a tela (cena sem controle?)")
        self.no_control_streak = 0
        if self.seq is not None and len(self.seq) >= self.max_depth:
            log.info("Profundidade máxima em %s: seguindo sem sequência reproduzível", place)
            self.seq = None
        primitive = self.choose(place, entry)
        confirm = self.motor.known_dialog_button() or self.motor.dialog_button()
        _, f0 = self.look()
        t0 = time.monotonic()
        seq_key = (self.seq + [primitive]) if self.seq is not None else ["*", primitive]
        # Sem pausa para "olhar": a visão contínua segue rodando durante o movimento.
        self.controller.run_timeline(primitive_inputs(primitive, self.controller.movement, confirm))
        self._moves = self.controller.move_count
        self._pending = (place, entry, seq_key, primitive, t0)
        obs, f1 = self.look()
        if obs is None or obs.is_black or self.tracker.current != place:
            return ExploreResult(primitive, "transition", 0.0, detail="transição em andamento")
        if obs.dialog:
            self.memory.record_explore(place, entry, seq_key, "dialog", 0.5)
            self.memory.record_interaction(place, entry, seq_key, "dialog")
            if self.seq is not None:
                self.seq.append(primitive)
            return ExploreResult(primitive, "dialog", 0.5, detail="ação gerou diálogo (interação descoberta)")
        if f0 is None or f1 is None:
            return ExploreResult(primitive, "waiting")
        _, _, change = motion(f0, f1)
        novelty = float(np.clip(1.0 - self._sim_to_place(place, f1), 0, 1))
        outcome = "stuck" if change < self.stuck_change else "moved"
        self.memory.record_explore(place, entry, seq_key, outcome, novelty if outcome == "moved" else 0.0)
        if self.seq is not None:
            self.seq.append(primitive)
        return ExploreResult(primitive, outcome, novelty, detail=f"mudança {change:.3f}, novidade {novelty:.2f}")

    def _attribute_transition(self, arrival) -> ExploreResult | None:
        """Uma chegada nova é atribuída ao último passo dado (mesmo que a tela preta tenha vindo depois dele)."""
        pending, self._pending = self._pending, None
        if not pending or arrival is None:
            return None
        if self.controller.move_count != self._moves:  # outro componente moveu depois do último passo
            return None
        place, entry, seq_key, primitive, t0 = pending
        dest = arrival.place
        if dest == place and arrival.entered_from == place:
            return None
        self.memory.record_explore(place, entry, seq_key, "transition", 1.0)
        duration = time.monotonic() - t0
        replayable = seq_key[0] != "*"
        actions = seq_key if replayable else []
        new_edge = self.memory.record_edge(place, entry, dest, actions, duration)
        if replayable and new_edge:
            self._save_route(place, entry, dest, seq_key)
        new_place = bool(arrival.new)
        return ExploreResult(primitive, "arrived", 1.0, new_place,
                             detail=f"{place} → {dest}" + (" (rota reproduzível)" if replayable else ""))

    def _save_route(self, place: str, entry: str | None, dest: str, seq: list[str]) -> Path:
        inputs, t = [], 0.0
        for p in seq:
            evs = primitive_inputs(p, self.controller.movement, self.motor.known_dialog_button() or "cross", t)
            inputs += evs
            t += max(e.duration for e in evs) + 0.15
        n = len(list(self.routine_dir.glob(f"disc_{place}_{dest}_*.yaml"))) if self.routine_dir.exists() else 0
        r = Routine(f"disc_{place}_{dest}_{n + 1}", "route", place, dest, [Segment(inputs, None)], source="discovered",
                    description=f"Descoberta explorando (entrada: {entry or 'início'})",
                    meta={"entry_from": entry, "primitives": seq})
        path = r.save(self.routine_dir)
        log.info("Rota descoberta: %s (%d ações)", r.name, len(seq))
        return path
