"""Montagem de componentes (injeção de dependências simples)."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from hmai.capture.screen import FolderCapture, FrameSource, WindowCapture
from hmai.capture.window import WindowLocator
from hmai.config import Config
from hmai.controller.backends import InputBackend, create_backend
from hmai.controller.controller import GameController
from hmai.core.agent import Agent
from hmai.core.control import AgentControl
from hmai.core.executor import Executor
from hmai.core.status import AgentStatus
from hmai.discovery.explorer import Explorer
from hmai.discovery.motor import MotorLearner
from hmai.discovery.places import PlaceTracker
from hmai.intelligence.ollama_client import OllamaClient
from hmai.intelligence.reasoner import Reasoner
from hmai.intelligence.screen_agent import ScreenAgent
from hmai.knowledge.base import KnowledgeBase
from hmai.learning.evaluator import Evaluator
from hmai.memory.database import Memory
from hmai.navigation.routines import RoutineLibrary, RoutineRunner
from hmai.perception.perceiver import Perceiver
from hmai.planning.planner import Planner

log = logging.getLogger(__name__)


@dataclass
class App:
    cfg: Config
    agent: Agent
    control: AgentControl
    status: AgentStatus
    memory: Memory
    perceiver: Perceiver
    routines: RoutineLibrary
    knowledge: KnowledgeBase
    backend: InputBackend
    locator: WindowLocator | None


def build_app(cfg: Config, source: FrameSource | None = None, backend: InputBackend | None = None,
              memory: Memory | None = None, vision_client=None) -> App:
    status = AgentStatus()
    control = AgentControl(start_paused=bool(cfg.get("agent.start_paused", True)))
    locator: WindowLocator | None = None
    if source is None:
        locator = WindowLocator(cfg.get("window.title_patterns"), cfg.get("window.exclude_patterns"),
                                cfg.get("window.process_name_contains", "pcsx2"))
        source = WindowCapture(locator, cfg.get("capture.backend", "auto"), bool(cfg.get("capture.crop_black_borders", True)))
    if backend is None:
        backend = create_backend(cfg.get("controller.backend", "keyboard"), cfg.get("controller.keymap"))
    focus = locator.focus if (locator and cfg.get("controller.focus_window", True) and backend.name != "null") else None
    controller = GameController(backend, control.gate, float(cfg.get("controller.default_press_s")),
                                float(cfg.get("controller.inter_press_s")), cfg.get("controller.movement", "lstick"), focus)
    control.bind_release(controller.release_all)
    memory = memory or Memory(cfg.path("memory.db_path"))
    knowledge = KnowledgeBase(cfg.path("knowledge.dir"))
    routines = RoutineLibrary(cfg.path("routines.dir"))
    lcfg = cfg.section("learning")
    evaluator = Evaluator(memory, lcfg["prior_success"], lcfg["prior_failure"], lcfg["cooldown_after_failures"],
                          lcfg["cooldown_cycles"], lcfg["rerecord_after_failures"], lcfg["rerecord_window"])
    perceiver = Perceiver(cfg)
    planner = Planner(cfg, knowledge, routines, evaluator, memory)
    ollama = None
    components = {"capture": source.describe(), "input": backend.name,
                  "ocr": perceiver.ocr.reason if perceiver.ocr.available else f"indisponível: {perceiver.ocr.reason}",
                  "scenes": f"{len(perceiver.scenes.labels)} exemplos / {len(perceiver.scenes.label_names())} cenas",
                  "routines": f"{len(routines.routines)} rotinas", "llm": "desativado"}
    if cfg.get("ollama.enabled"):
        ollama = OllamaClient(cfg.get("ollama.url"), cfg.get("ollama.model"), float(cfg.get("ollama.timeout_s")))
        ok, msg = ollama.available()
        components["llm"] = f"ollama:{ollama.model}" if ok else f"indisponível: {msg}"
        if not ok:
            log.warning("Ollama desativado nesta sessão: %s", msg)
            ollama = None
    reasoner = Reasoner(cfg, planner, ollama)
    agent_ref: dict[str, Agent] = {}
    runner = RoutineRunner(controller, lambda: agent_ref["agent"].observe(wait_new=True))
    executor = Executor(cfg, controller, runner, memory, evaluator, knowledge)
    agent = Agent(cfg, source, perceiver, control, memory, knowledge, reasoner, executor, status)
    agent_ref["agent"] = agent
    if cfg.get("discovery.enabled", True):
        dcfg = cfg.section("discovery")
        tracker = PlaceTracker(perceiver.scenes, memory, float(dcfg.get("join_threshold", 0.86)))
        motor = MotorLearner(memory, controller, agent.look, cfg.get("perception.dialog.roi"),
                             cfg.get("game_buttons.advance_dialog", "cross"),
                             settle_s=float(dcfg.get("settle_s", 0.25)), move_hold_s=float(dcfg.get("move_hold_s", 0.5)))
        explorer = Explorer(memory, controller, agent.look, tracker, motor, cfg.path("routines.dir"),
                            int(dcfg.get("max_depth", 8)), durations=tuple(dcfg.get("durations", (0.8, 2.0))))
        agent.tracker, executor.motor, executor.explorer = tracker, motor, explorer
        components["discovery"] = f"ativa ({memory.place_count()} lugares conhecidos)"
    else:
        planner.discovery_enabled = False
    components["visão_llm"] = "desativada"
    if vision_client is None and cfg.get("ollama.vision_enabled", True):
        vc = OllamaClient(cfg.get("ollama.url"), cfg.get("ollama.vision_model"), float(cfg.get("ollama.vision_timeout_s")))
        ok, msg = vc.available()
        if ok:
            vision_client = vc
            threading.Thread(target=vc.warm_up, daemon=True, name="llm-warmup").start()
        else:
            components["visão_llm"] = f"indisponível: {msg}"
            log.warning("Visão LLM indisponível: %s (o agente segue sem ler a tela)", msg)
    if vision_client is not None:
        agent.screen_agent = ScreenAgent(
            cfg, vision_client, controller, memory, agent.look, lambda: agent.last_frame,
            lambda: (executor.motor.known_dialog_button() if executor.motor else None) or cfg.get("game_buttons.confirm"))
        components["visão_llm"] = f"ollama:{getattr(vision_client, 'model', '?')}"
    status.update(components=components, knowledge=knowledge.status_counts())
    return App(cfg, agent, control, status, memory, perceiver, routines, knowledge, backend, locator)


def build_offline_source(folder: str) -> FrameSource:
    return FolderCapture(folder)
