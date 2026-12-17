from helpers import standard_routines
from hmai.core.state import GameState, Reading
from hmai.knowledge.base import KnowledgeBase
from hmai.learning.evaluator import Evaluator, hour_bucket
from hmai.memory.database import Memory
from hmai.navigation.routines import RoutineLibrary
from hmai.planning.planner import Planner


def build(cfg, project):
    standard_routines(project / "data" / "routines")
    mem = Memory(":memory:")
    ev = Evaluator(mem)
    kb = KnowledgeBase(cfg.path("knowledge.dir"))
    lib = RoutineLibrary(cfg.path("routines.dir"))
    return Planner(cfg, kb, lib, ev, mem), mem, ev


def state_at(scene: str, minutes: int | None = 7 * 60) -> GameState:
    s = GameState(scene=scene, scene_confidence=0.9)
    if minutes is not None:
        s.time_minutes = Reading(minutes, 0.9, "ocr")
    s.season, s.day, s.year = Reading("spring", 0.9, "ocr"), Reading(1, 0.9, "ocr"), Reading(1, 0.9, "ocr")
    return s


def by_id(ranking):
    return {c.activity.id: c for c in ranking}


def test_care_cow_reachable_via_route(cfg, project):
    planner, _, _ = build(cfg, project)
    ranking = planner.rank(state_at("house"), cycle=1)
    top = ranking[0]
    assert top.activity.id == "care_cow" and top.executable
    assert [r.name for r in top.path] == ["house_to_barn"]
    c = by_id(ranking)
    assert not c["water_crops"].executable and "plantação" in c["water_crops"].blocked_reason
    assert "não gravada" in c["feed_chickens"].blocked_reason
    assert "autorização" in c["save_game"].blocked_reason
    assert not c["sleep"].executable  # tarefas pendentes e ainda cedo


def test_daily_flag_and_time_window_block(cfg, project):
    planner, _, _ = build(cfg, project)
    s = state_at("barn")
    s.flags_today.add("cow_cared")
    assert by_id(planner.rank(s, 1))["care_cow"].blocked_reason == "já feito hoje"
    late = state_at("barn", minutes=22 * 60)
    c = by_id(planner.rank(late, 1))
    assert "fora do horário" in c["care_cow"].blocked_reason


def test_sleep_when_late_and_chores_done(cfg, project):
    planner, _, _ = build(cfg, project)
    s = state_at("barn", minutes=21 * 60)
    s.flags_today.add("cow_cared")
    c = by_id(planner.rank(s, 1))
    assert c["sleep"].executable and [r.name for r in c["sleep"].path] == ["barn_to_house"]


def test_unknown_scene_blocks_travel(cfg, project):
    planner, _, _ = build(cfg, project)
    c = by_id(planner.rank(state_at("unknown"), 1))
    assert c["care_cow"].blocked_reason == "local atual desconhecido"


def test_inventory_requirements(cfg, project):
    planner, _, _ = build(cfg, project)
    s = state_at("farm")
    c = by_id(planner.rank(s, 1))
    assert "nada para enviar" in c["ship_goods"].blocked_reason
    s.inventory["milk"] = 1
    c = by_id(planner.rank(s, 1))
    assert "não gravada" in c["ship_goods"].blocked_reason  # requisito ok, falta a rotina


def test_learning_changes_utility(cfg, project):
    planner, mem, ev = build(cfg, project)
    base = by_id(planner.rank(state_at("barn"), 1))["care_cow"].utility
    for _ in range(5):
        ev.record(1, "care_cow", "care_cow", True, 10.0, 1.2, 7, "spring")
    better = by_id(planner.rank(state_at("barn"), 2))["care_cow"].utility
    assert better > base


def test_cooldown_after_failures(cfg, project):
    planner, mem, ev = build(cfg, project)
    lessons = []
    for i in range(3):
        lessons += ev.record(i, "care_cow", "care_cow", False, 5.0, 0.0, 7, "spring", {"reason": "x"})
    assert ev.in_cooldown("care_cow", 3)
    assert any("espera" in l for l in lessons)
    assert "espera" in by_id(planner.rank(state_at("barn"), 4))["care_cow"].blocked_reason
    assert not ev.in_cooldown("care_cow", 3 + 25)


def test_routine_marked_for_rerecord(cfg, project):
    planner, mem, ev = build(cfg, project)
    for _ in range(3):
        ev.record_routine("house_to_barn", False, "checkpoint 0")
    assert ev.routine_blocked("house_to_barn")
    c = by_id(planner.rank(state_at("house"), 1))
    assert "sem rota" in c["care_cow"].blocked_reason  # rota bloqueada é removida do grafo


def test_evaluator_reloads_history():
    mem = Memory(":memory:")
    ev = Evaluator(mem)
    for _ in range(4):
        ev.record(1, "fish", "fish", True, 30.0, 1.0, 10, "summer")
    ev2 = Evaluator(mem)
    assert ev2.success_rate("fish") == ev.success_rate("fish") > 0.8
    assert hour_bucket(10) == 3 and hour_bucket(None) is None
