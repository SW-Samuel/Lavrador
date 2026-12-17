"""Planejador determinístico por utilidade. Produz candidatos ranqueados, cada um com motivo e decomposição."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from hmai.config import Config
from hmai.core.state import GameState
from hmai.knowledge.base import Activity, KnowledgeBase
from hmai.learning.evaluator import Evaluator, hour_bucket
from hmai.memory.database import Memory
from hmai.navigation.routines import Routine, RoutineLibrary
from hmai.navigation.topology import ANY, MOVED, Topology


def entry_key(state: GameState):
    if not state.entered_known:
        return ANY
    return state.entered_from if state.at_entry else MOVED

log = logging.getLogger(__name__)

EXPLORE_PER_DAY = 2


@dataclass
class Candidate:
    activity: Activity
    utility: float
    executable: bool
    blocked_reason: str | None = None
    path: list[Routine] = field(default_factory=list)
    routine: Routine | None = None
    breakdown: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.activity.id, "name": self.activity.name, "category": self.activity.category,
            "utility": round(self.utility, 3), "executable": self.executable, "blocked_reason": self.blocked_reason,
            "path": [r.name for r in self.path], "routine": self.routine.name if self.routine else None,
            "breakdown": {k: round(v, 3) for k, v in self.breakdown.items()},
        }


class Planner:
    def __init__(self, cfg: Config, knowledge: KnowledgeBase, routines: RoutineLibrary, evaluator: Evaluator, memory: Memory):
        self.cfg = cfg
        self.knowledge = knowledge
        self.routines = routines
        self.evaluator = evaluator
        self.memory = memory
        self.allow_save = bool(cfg.get("safety.allow_save", False))
        self.travel_cost = float(cfg.get("planning.travel_cost_per_s", 0.004))
        self.explore_bonus = float(cfg.get("planning.exploration_bonus", 0.15))
        self.min_utility = float(cfg.get("planning.min_utility", 0.05))
        self.discovery_enabled = bool(cfg.get("discovery.enabled", True))

    def topology(self) -> Topology:
        return Topology(self.routines.routes(), self.evaluator.routine_success_rate, self.evaluator.routine_blocked)

    # -------- requisitos --------
    def _requirements(self, a: Activity, state: GameState) -> str | None:
        req = a.requires
        inv = state.inventory
        for item, n in (req.get("items_min") or {}).items():
            if inv.get(item, 0) < int(n):
                return f"requer {item} ≥ {n} (tem {inv.get(item, 0)})"
        for item, n in (req.get("items_max") or {}).items():
            if inv.get(item, 0) > int(n):
                return f"requer {item} ≤ {n}"
        if req.get("any_items") and not any(inv.get(i, 0) > 0 for i in req["any_items"]):
            return f"nada para enviar ({', '.join(req['any_items'])})"
        if req.get("crops_growing") and not self.memory.crops("growing"):
            return "nenhuma plantação registrada na memória"
        if req.get("detection") and f"seen:{req['detection']}" not in state.flags_today:
            return f"não detectou '{req['detection']}' hoje"
        seasons = req.get("seasons")
        if seasons and state.season and state.season.value not in seasons:
            return f"fora da estação ({state.season.value})"
        return None

    def _locate(self, a: Activity, state: GameState, topo: Topology) -> tuple[list[Routine] | None, str | None, float]:
        if not a.location:
            return [], None, 0.0
        if state.scene == a.location:
            return [], None, 0.0
        if state.scene == "unknown":
            return None, "local atual desconhecido", 0.0
        found = topo.path(state.scene, a.location, entry_key(state))
        if found is None:
            return None, f"sem rota gravada de '{state.scene}' até '{a.location}'", 0.0
        path, cost = found
        return path, None, cost

    # -------- ranking --------
    def rank(self, state: GameState, cycle: int) -> list[Candidate]:
        topo = self.topology()
        weights = self.knowledge.category_weights()
        hour = state.hour
        bucket = hour_bucket(hour)
        out: list[Candidate] = []
        sleep_activity: Activity | None = None
        for a in self.knowledge.activities + self._event_activities(state):
            if a.id == "sleep":
                sleep_activity = a
                continue
            out.append(self._evaluate(a, state, cycle, topo, weights, hour, bucket))
        if sleep_activity:
            others = [c for c in out if c.executable and c.activity.category not in ("rest", "exploration")]
            out.append(self._evaluate(sleep_activity, state, cycle, topo, weights, hour, bucket, chores_pending=len(others)))
        out.sort(key=lambda c: (not c.executable, -c.utility))
        return out

    def _event_activities(self, state: GameState) -> list[Activity]:
        season = state.season.value if state.season else None
        day = state.day.value if state.day else None
        acts = []
        for ev in self.knowledge.events_on(season, day):
            acts.append(Activity(id=f"event_{ev['id']}", name=f"Evento: {ev.get('name', ev['id'])}", category="events",
                                 base_priority=1.0, routine=f"attend_{ev['id']}", location=ev.get("location_scene"),
                                 daily_flag=f"event_{ev['id']}"))
        return acts

    def _evaluate(self, a: Activity, state: GameState, cycle: int, topo: Topology, weights: dict[str, float],
                  hour: int | None, bucket: int | None, chores_pending: int = 0) -> Candidate:
        def blocked(reason: str) -> Candidate:
            return Candidate(a, 0.0, False, reason)

        if a.saves_game and not self.allow_save:
            return blocked("salvar exige autorização (safety.allow_save=false)")
        if a.daily_flag and a.daily_flag in state.flags_today:
            return blocked("já feito hoje")
        if self.evaluator.in_cooldown(a.id, cycle):
            return blocked("em espera após falhas seguidas")
        time_factor = 1.0
        if a.time_window:
            if hour is None:
                time_factor = 0.8  # horário desconhecido: penaliza um pouco a incerteza
            else:
                minutes = state.time_minutes.value if state.time_minutes else 0
                if not (a.time_window[0] <= minutes <= a.time_window[1]):
                    return blocked(f"fora do horário {a.time_window[0] // 60:02d}h-{a.time_window[1] // 60:02d}h")
        if a.kind == "explore":
            return self._explore(a, state, topo, weights, time_factor)
        if a.kind == "discover":
            return self._discover(a, state, weights)
        reason = self._requirements(a, state)
        if reason:
            return blocked(reason)
        if a.id == "sleep":
            min_hour = int(a.requires.get("min_hour_or_chores_done", 20))
            if hour is not None and hour < min_hour and chores_pending > 0:
                return blocked(f"ainda cedo ({hour}h) e há {chores_pending} tarefa(s) pendente(s)")
            if hour is None and chores_pending > 0:
                return blocked(f"há {chores_pending} tarefa(s) pendente(s)")
        routine = self.routines.get(a.routine)
        if routine is None:
            return blocked(f"rotina '{a.routine}' não gravada")
        if self.evaluator.routine_blocked(routine.name):
            return blocked(f"rotina '{routine.name}' marcada para regravação")
        path, reason, travel = self._locate(a, state, topo)
        if path is None:
            return blocked(reason or "inalcançável")
        rate = self.evaluator.success_rate(a.id, bucket)
        bd = {
            "base": a.base_priority, "goal_weight": weights.get(a.category, 1.0), "time": time_factor,
            "learned": 0.5 + rate, "travel_penalty": -self.travel_cost * travel,
        }
        utility = a.base_priority * bd["goal_weight"] * time_factor * bd["learned"] + bd["travel_penalty"]
        if a.villager:
            talked = {r["villager"] for r in self.memory.relationships()}
            if a.villager not in talked:
                bd["new_friend"] = 0.1
                utility += 0.1
        if a.id == "ship_goods":
            n = sum(state.inventory.get(i, 0) for i in a.requires.get("any_items", []))
            bd["stock"] = min(0.3, 0.05 * n)
            utility += bd["stock"]
        if a.id == "sleep" and hour is not None:
            bd["late"] = max(0, hour - 18) * 0.25
            utility += bd["late"]
        eff = self.evaluator.efficiency(a.id)
        if eff is not None:
            bd["efficiency"] = min(0.2, eff * 0.05)
            utility += bd["efficiency"]
        if utility < self.min_utility:
            return Candidate(a, utility, False, "utilidade abaixo do mínimo", path, routine, bd)
        return Candidate(a, utility, True, None, path, routine, bd)

    def _discover(self, a: Activity, state: GameState, weights: dict[str, float]) -> Candidate:
        if not self.discovery_enabled:
            return Candidate(a, 0.0, False, "descoberta autônoma desativada")
        if state.scene == "unknown":
            return Candidate(a, 0.0, False, "reconhecendo o lugar atual")
        known = self.memory.place_count()
        target = len(self.knowledge.map_locations()) or 14
        frontier = max(0.0, 1.0 - known / max(target, 1))
        bd = {"base": a.base_priority, "goal_weight": weights.get(a.category, 1.0), "frontier": 0.3 * frontier}
        utility = a.base_priority * bd["goal_weight"] + bd["frontier"]
        return Candidate(a, utility, True, None, [], None, bd)

    def _explore(self, a: Activity, state: GameState, topo: Topology, weights: dict[str, float], time_factor: float) -> Candidate:
        done = sum(1 for f in state.flags_today if f.startswith("explored_"))
        if done >= EXPLORE_PER_DAY:
            return Candidate(a, 0.0, False, "limite diário de exploração")
        if state.scene == "unknown":
            return Candidate(a, 0.0, False, "local atual desconhecido")
        options = topo.routes_from(state.scene, entry_key(state))
        if not options:
            return Candidate(a, 0.0, False, f"nenhuma rota gravada saindo de '{state.scene}'")
        statuses = self.memory.routine_statuses()
        visits = {loc["label"]: loc["visits"] for loc in self.memory.locations()}

        def novelty_key(r: Routine) -> tuple[int, int]:
            st = statuses.get(r.name, {})
            return (visits.get(r.end_scene or "", 0), (st.get("successes") or 0) + (st.get("failures") or 0))

        route = min(options, key=novelty_key)
        novelty = 1.0 / (1 + novelty_key(route)[0])
        bd = {"base": a.base_priority, "goal_weight": weights.get(a.category, 1.0), "time": time_factor,
              "novelty": self.explore_bonus * novelty}
        utility = a.base_priority * bd["goal_weight"] * time_factor + bd["novelty"]
        return Candidate(a, utility, True, None, [route], None, bd)
