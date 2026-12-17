"""Executa decisões, verifica resultados, aplica efeitos no estado/memória e alimenta o aprendizado."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from hmai.config import Config
from hmai.controller.controller import ActionInterrupted, GameController
from hmai.core.state import GameState
from hmai.intelligence.reasoner import Decision
from hmai.knowledge.base import Activity, KnowledgeBase
from hmai.learning.evaluator import Evaluator
from hmai.memory.database import Memory
from hmai.navigation.routines import RoutineRunner

log = logging.getLogger(__name__)


def day_key(state: GameState) -> str:
    if not state.day or not state.season:
        return "unknown"
    return f"Y{state.year.value if state.year else 1}-{state.season.value}-{state.day.value}"


@dataclass
class ExecResult:
    success: bool
    reason: str
    duration: float = 0.0
    lessons: list[str] = field(default_factory=list)
    interrupted: bool = False


class Executor:
    def __init__(self, cfg: Config, controller: GameController, runner: RoutineRunner, memory: Memory,
                 evaluator: Evaluator, knowledge: KnowledgeBase):
        self.cfg = cfg
        self.controller = controller
        self.runner = runner
        self.memory = memory
        self.evaluator = evaluator
        self.knowledge = knowledge
        self.buttons = cfg.get("game_buttons")
        self.allow_save = bool(cfg.get("safety.allow_save", False))
        self.motor = None      # MotorLearner (descoberta autônoma), injetado pelo app
        self.explorer = None   # Explorer

    def execute(self, decision: Decision, state: GameState, cycle: int) -> ExecResult:
        try:
            if decision.kind == "reactive":
                return self._reactive(decision, state)
            if decision.kind == "activity" and decision.candidate:
                return self._activity(decision, state, cycle)
        except ActionInterrupted as exc:
            return ExecResult(False, f"interrompido: {exc}", interrupted=True)
        return ExecResult(True, "nada a executar")

    def _reactive(self, decision: Decision, state: GameState) -> ExecResult:
        t0 = time.monotonic()
        if decision.action == "advance_dialog":
            if self.motor:  # botão descoberto por experimento, não presumido
                button, advanced = self.motor.press_in_dialog()
                state.dialog_advances = 0 if advanced else state.dialog_advances + 1
                return ExecResult(True, f"diálogo: {button} ({'avançou' if advanced else 'sem efeito'})", time.monotonic() - t0)
            self.controller.press(self.buttons["advance_dialog"])
            state.dialog_advances += 1
        elif decision.action == "choose":
            for _ in range(decision.choice_index or 0):
                self.controller.press("down")
            confirm = (self.motor.known_dialog_button() if self.motor else None) or self.buttons["confirm"]
            self.controller.press(confirm)
            self.memory.record_decision(0, "choice", None, decision.reason, decision.confidence)
        elif decision.action == "cancel":
            self.controller.press(self.buttons["cancel"])
        else:
            return ExecResult(False, f"ação reativa desconhecida {decision.action}")
        return ExecResult(True, decision.action or "", time.monotonic() - t0)

    def _activity(self, decision: Decision, state: GameState, cycle: int) -> ExecResult:
        cand = decision.candidate
        assert cand is not None
        act = cand.activity
        t0 = time.monotonic()
        if act.kind == "discover":
            return self._discover(act, state, cycle, t0)
        money_before = state.money.value if state.money else None
        task_id = self.memory.add_task(act.id, decision.reason)
        lessons: list[str] = []
        failed_routine, reason = None, "ok"
        for route in cand.path:
            res = self.runner.run(route, self.allow_save)
            lessons += self.evaluator.record_routine(route.name, res.success, res.reason)
            if res.success and route.end_scene:
                self.memory.visit_location(route.end_scene)
            if not res.success:
                failed_routine, reason = route.name, f"rota {route.name}: {res.reason}"
                break
        if failed_routine is None and cand.routine:
            res = self.runner.run(cand.routine, self.allow_save)
            lessons += self.evaluator.record_routine(cand.routine.name, res.success, res.reason)
            if not res.success:
                failed_routine, reason = cand.routine.name, f"rotina {cand.routine.name}: {res.reason}"
        interrupted = "interrompida" in reason
        success = failed_routine is None
        duration = time.monotonic() - t0
        if success:
            reward = self._apply_effects(act, state)
            if act.kind == "explore":
                state.flags_today.add(f"explored_{sum(1 for f in state.flags_today if f.startswith('explored_')) + 1}")
            if state.money and money_before is not None and state.money.value != money_before:
                reward += (state.money.value - money_before) / 1000.0
        else:
            reward = 0.0
        self.memory.finish_task(task_id, "done" if success else ("interrupted" if interrupted else "failed"), reason)
        if not interrupted:  # interrupções do usuário não contam como falha de estratégia
            lessons += self.evaluator.record(cycle, act.id, failed_routine or (cand.routine.name if cand.routine else None),
                                             success, duration, reward, state.hour,
                                             state.season.value if state.season else None, {"reason": reason})
        self.memory.save_flags(day_key(state), state.flags_today)
        return ExecResult(success, reason, duration, lessons, interrupted)

    def _discover(self, act: Activity, state: GameState, cycle: int, t0: float) -> ExecResult:
        if not self.explorer:
            return ExecResult(False, "explorador desativado")
        res = self.explorer.step()
        duration = time.monotonic() - t0
        if res.outcome in ("learning", "waiting", "no_control"):
            return ExecResult(True, res.detail, duration)
        reward = res.novelty + (2.0 if res.new_place else 0.0) + (0.5 if res.outcome == "dialog" else 0.0)
        # Ficar preso é informação útil na exploração (não é falha); a qualidade vai na recompensa.
        lessons = self.evaluator.record(cycle, act.id, None, True, duration, reward, state.hour,
                                        state.season.value if state.season else None,
                                        {"primitive": res.primitive, "outcome": res.outcome})
        return ExecResult(True, f"{res.primitive}: {res.outcome} — {res.detail}", duration, lessons)

    def _apply_effects(self, act: Activity, state: GameState) -> float:
        eff = act.effects
        reward = 1.0
        dk = day_key(state)
        if act.daily_flag:
            state.flags_today.add(act.daily_flag)
        for f in eff.get("flags", []):
            state.flags_today.add(f)
        for item, delta in (eff.get("items") or {}).items():
            state.inventory[item] = self.memory.change_item(item, int(delta))
            reward += 0.2 * max(0, int(delta))
        for item in eff.get("consume_any", []):
            qty = state.inventory.get(item, 0)
            if qty:
                state.inventory[item] = self.memory.change_item(item, -qty)
                reward += 0.3 * qty
        if eff.get("water_crops"):
            self.memory.water_crops(dk)
        if eff.get("add_crop"):
            self.memory.add_crop(str(eff["add_crop"]), "unknown_seed", dk)
        if eff.get("animal_care"):
            name = str(eff["animal_care"])
            self.memory.upsert_animal(name, name, dk)
            self.memory.mark_animal_cared(name, dk)
        if eff.get("talk"):
            self.memory.record_talk(str(eff["talk"]), dk)
        if eff.get("new_day"):
            state.advance_day(self.knowledge.days_per_season())
            self.memory.save_calendar(state.year.value, state.season.value, state.day.value,
                                      state.day.confidence, state.day.source)
        return reward
