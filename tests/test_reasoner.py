import time

from helpers import standard_routines
from hmai.core.state import GameState, Observation, Reading
from hmai.intelligence.reasoner import Reasoner
from hmai.knowledge.base import KnowledgeBase
from hmai.learning.evaluator import Evaluator
from hmai.memory.database import Memory
from hmai.navigation.routines import RoutineLibrary
from hmai.planning.planner import Planner


def obs(scene="barn", conf=0.9, dialog=False, dconf=0.0, choice=False, black=False, text=None):
    return Observation(time.time(), (640, 480), scene, conf, [(scene, conf)], black, 100.0, dialog, dconf, choice, text,
                       [], {}, 0.2)


def setup(cfg, project, ollama=None):
    standard_routines(project / "data" / "routines")
    mem = Memory(":memory:")
    planner = Planner(cfg, KnowledgeBase(cfg.path("knowledge.dir")), RoutineLibrary(cfg.path("routines.dir")), Evaluator(mem), mem)
    cfg.set("ollama.min_interval_s", 0)
    return Reasoner(cfg, planner, ollama)


def st(o):
    s = GameState()
    s.time_minutes = Reading(420, 0.9, "ocr")
    s.update(o)
    return s


def test_dialog_is_advanced(cfg, project):
    r = setup(cfg, project)
    d = r.decide(st(obs(dialog=True, dconf=0.9)), 1)
    assert d.kind == "reactive" and d.action == "advance_dialog"


def test_agent_decides_choices_itself(cfg, project):
    r = setup(cfg, project)
    d = r.decide(st(obs(dialog=True, dconf=0.9, choice=True)), 1)
    assert d.kind == "reactive" and d.action == "choose" and d.choice_index == 0
    d = r.decide(st(obs(dialog=True, dconf=0.9, choice=True, text="Do you want to save your game?")), 1)
    assert d.action == "choose" and d.choice_index == 1 and "salvamento" in d.reason
    d = r.decide(st(obs(dialog=True, dconf=0.9, choice=True, text="Will you buy this for 500 G?")), 1)
    assert d.choice_index == 1  # dinheiro desconhecido: recusa compra


def test_save_dialog_still_pauses_when_configured(cfg, project):
    cfg.set("safety.pause_on_choice_dialog", True)
    r = setup(cfg, project)
    assert r.decide(st(obs(dialog=True, dconf=0.9, choice=True)), 1).kind == "pause"
    assert r.decide(st(obs(dialog=True, dconf=0.9, text="Do you want to save?")), 1).kind == "pause"


def test_low_confidence_dialog_reobserves(cfg, project):
    r = setup(cfg, project)
    assert r.decide(st(obs(dialog=True, dconf=0.3)), 1).kind == "observe"


def test_black_screen_waits(cfg, project):
    r = setup(cfg, project)
    assert r.decide(st(obs(scene="unknown", black=True)), 1).kind == "wait"


def test_unknown_scene_reobserves_then_pauses(cfg, project):
    cfg.set("agent.unknown_scene_pause_after", 12)
    r = setup(cfg, project)
    s = GameState()
    for _ in range(3):
        s.update(obs(scene="unknown", conf=0.4))
    assert r.decide(s, 1).kind == "observe"
    for _ in range(20):
        s.update(obs(scene="unknown", conf=0.4))
    d = r.decide(s, 2)
    assert d.kind == "pause" and "não reconhecida" in d.reason


def test_deliberation_picks_activity(cfg, project):
    r = setup(cfg, project)
    d = r.decide(st(obs("barn")), 1)
    assert d.kind == "activity" and d.activity.id == "care_cow" and d.advisor == "deterministic"


class FakeOllama:
    model = "fake"

    def __init__(self, choice):
        self.choice = choice

    def generate_json(self, prompt, system=""):
        return {"choice": self.choice, "reason": "teste"}


def _two_options_state():
    s = st(obs("barn"))
    s.inventory["milk"] = 1
    return s


def test_llm_cannot_invent_actions(cfg, project):
    from helpers import write_routine

    write_routine(project / "data" / "routines", "ship_goods", "task", "barn")
    # ship_goods começa em 'farm' no catálogo; damos rota barn->farm
    write_routine(project / "data" / "routines", "barn_to_farm", "route", "barn", "farm")
    r = setup(cfg, project, FakeOllama("launch_rocket"))
    d = r.decide(_two_options_state(), 1)
    assert d.advisor == "deterministic"


def test_llm_valid_choice_is_used(cfg, project):
    from helpers import write_routine

    write_routine(project / "data" / "routines", "ship_goods", "task", "farm")
    write_routine(project / "data" / "routines", "barn_to_farm", "route", "barn", "farm")
    r = setup(cfg, project, FakeOllama("ship_goods"))
    d = r.decide(_two_options_state(), 1)
    assert d.activity.id == "ship_goods" and d.advisor == "ollama:fake"
