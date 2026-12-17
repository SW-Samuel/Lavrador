"""Ciclo principal: capturar → perceber → atualizar estado → memória → decidir → executar → verificar → aprender."""
from __future__ import annotations

import logging
import threading
import time

import cv2
import numpy as np

from hmai.capture.screen import FrameSource
from hmai.config import Config
from hmai.controller.controller import ActionInterrupted
from hmai.core.control import AgentControl
from hmai.core.executor import Executor, day_key
from hmai.core.state import GameState, Observation, Reading
from hmai.core.status import AgentStatus
from hmai.intelligence.reasoner import Decision, Reasoner
from hmai.knowledge.base import KnowledgeBase
from hmai.memory.database import Memory
from hmai.perception.perceiver import Perceiver

log = logging.getLogger(__name__)


class Agent:
    def __init__(self, cfg: Config, source: FrameSource, perceiver: Perceiver, control: AgentControl, memory: Memory,
                 knowledge: KnowledgeBase, reasoner: Reasoner, executor: Executor, status: AgentStatus):
        self.cfg = cfg
        self.source = source
        self.perceiver = perceiver
        self.control = control
        self.memory = memory
        self.knowledge = knowledge
        self.reasoner = reasoner
        self.executor = executor
        self.status = status
        self.state = GameState()
        self.cycle = 0
        self.consecutive_failures = 0
        self.max_failures = int(cfg.get("agent.max_consecutive_failures_before_pause", 5))
        self.loop_interval = float(cfg.get("agent.loop_interval_s", 0.25))
        self.paused_interval = float(cfg.get("agent.paused_observe_interval_s", 0.5))
        self.reobserve_s = float(cfg.get("agent.unknown_scene_reobserve_s", 0.4))
        self.snapshot_interval = float(cfg.get("agent.progress_snapshot_interval_s", 30.0))
        self._last_snapshot = 0.0
        self._obs_lock = threading.RLock()
        self._new_obs = threading.Condition()
        self._obs_seq = 0
        self._latest_obs: Observation | None = None
        self.last_small: np.ndarray | None = None
        self.last_frame: np.ndarray | None = None   # quadro em resolução cheia (para o LLM de visão ler texto)
        self.screen_agent = None                     # ScreenAgent (LLM de visão local), injetado pelo app
        self._vision_thread: threading.Thread | None = None
        self.vision_fps = float(cfg.get("agent.vision_fps", 20))
        self._last_publish = 0.0
        self._frames = 0
        self.tracker = None  # PlaceTracker (descoberta autônoma), injetado pelo app
        self._moves_at_arrival = -1
        self._restore()

    # -------- memória → estado --------
    def _restore(self) -> None:
        cal = self.memory.load_calendar()
        if cal:
            self.state.year = Reading(cal["year"], cal["confidence"], "memory")
            self.state.season = Reading(cal["season"], cal["confidence"], "memory")
            self.state.day = Reading(cal["day"], cal["confidence"], "memory")
        else:  # suposição explícita e de baixa confiança até OCR/usuário corrigirem
            self.state.year = Reading(1, 0.2, "assumption")
            self.state.season = Reading("spring", 0.2, "assumption")
            self.state.day = Reading(1, 0.2, "assumption")
        money = self.memory.last_money()
        if money is not None:
            self.state.money = Reading(money, 0.3, "memory")
        self.state.inventory = self.memory.inventory()
        self.state.flags_today = self.memory.load_flags(day_key(self.state))
        log.info("Estado restaurado: %s", self.state.to_prompt_text())

    # -------- percepção contínua --------
    def start_vision(self) -> None:
        """Visão em segundo plano: captura e percebe continuamente; decisões leem o último quadro sem esperar."""
        if self._vision_thread and self._vision_thread.is_alive():
            return
        self._vision_thread = threading.Thread(target=self._vision_loop, name="vision", daemon=True)
        self._vision_thread.start()

    def _vision_loop(self) -> None:
        period = 1.0 / max(1.0, self.vision_fps)
        while not self.control.stop_event.is_set():
            t0 = time.monotonic()
            try:
                self._capture_and_process()
            except Exception:
                log.exception("Erro na visão contínua")
                time.sleep(0.5)
            self.control.stop_event.wait(max(0.0, period - (time.monotonic() - t0)))

    def observe(self, wait_new: bool = False, timeout: float = 0.25) -> Observation | None:
        """Último quadro percebido. Com a visão contínua ativa não captura nada; sem ela, captura agora."""
        if self._vision_thread and self._vision_thread.is_alive():
            if wait_new:
                with self._new_obs:
                    seq = self._obs_seq
                    self._new_obs.wait_for(lambda: self._obs_seq != seq, timeout=timeout)
            return self._latest_obs
        return self._capture_and_process()

    def look(self) -> tuple[Observation | None, np.ndarray | None]:
        obs = self.observe(wait_new=True)
        return obs, self.last_small

    def _capture_and_process(self) -> Observation | None:
        frame = self.source.grab()
        if frame is None or frame.size == 0:
            self.status.update(source=self.source.describe())
            return None
        small = self.perceiver.prepare(frame)
        with self._obs_lock:
            obs = self.perceiver.perceive(small)
            if self.tracker:
                arrival = self.tracker.update(obs, small)
                if self.tracker.current:
                    obs.scene = self.tracker.current
                    obs.scene_confidence = max(self.tracker.confidence, 0.6)
                if arrival:
                    self.state.entered_from, self.state.entered_known = arrival.entered_from, True
                    self._moves_at_arrival = self.executor.controller.move_count
                    self.status.message("learn", f"{'Lugar NOVO' if arrival.new else 'Chegou em'} {arrival.place}"
                                                 f" (vindo de {arrival.entered_from or 'início'})")
                self.state.at_entry = self.executor.controller.move_count == self._moves_at_arrival
            day_before = day_key(self.state)
            changes = self.state.update(obs)
            if day_key(self.state) != day_before:  # OCR mudou a data → flags do novo dia
                self.state.flags_today = self.memory.load_flags(day_key(self.state))
            for d in obs.detections:
                self.state.flags_today.add(f"seen:{d.label}")
            for c in changes:
                if c.startswith("cena:") and obs.known:
                    self.memory.visit_location(obs.scene)
                log.debug("Mudança: %s", c)
            self.last_small = small
            self.last_frame = frame
            self._latest_obs = obs
        with self._new_obs:
            self._obs_seq += 1
            self._new_obs.notify_all()
        now = time.monotonic()
        self._frames += 1
        if now - self._last_publish >= 0.2:  # painel a ~5 fps; a visão roda mais rápido
            self._publish_frame(small, obs, self._frames / max(now - self._last_publish, 1e-3))
            self._last_publish, self._frames = now, 0
        if now - self._last_snapshot > self.snapshot_interval:
            self._last_snapshot = now
            s = self.state
            self.memory.record_progress(s.year.value if s.year else None, s.season.value if s.season else None,
                                        s.day.value if s.day else None, s.time_minutes.value if s.time_minutes else None,
                                        s.money.value if s.money else None, s.scene, s.scene_confidence)
        return obs

    def _publish_frame(self, small: np.ndarray, obs: Observation, fps: float) -> None:
        view = small.copy()
        for d in obs.detections:
            if d.bbox:
                x1, y1, x2, y2 = d.bbox
                cv2.rectangle(view, (x1, y1), (x2, y2), (80, 220, 120), 2)
                cv2.putText(view, f"{d.label} {d.confidence:.2f}", (x1, max(12, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (80, 220, 120), 1)
        ok, jpg = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 75])
        self.status.set_frame(jpg.tobytes() if ok else None, small)
        self.status.update(
            source=self.source.describe(), fps=round(fps, 1), state=self.state.summary(),
            observation={"scene": obs.scene, "scene_confidence": round(obs.scene_confidence, 3),
                         "candidates": [(l, round(s, 3)) for l, s in obs.scene_candidates[:4]],
                         "dialog": obs.dialog, "dialog_confidence": round(obs.dialog_confidence, 3),
                         "has_choice": obs.has_choice, "black": obs.is_black, "brightness": round(obs.brightness, 1),
                         "change": round(obs.change, 3)},
        )

    # -------- ciclo --------
    def step(self) -> Decision | None:
        """Um ciclo completo com a IA ativa. Retorna a decisão tomada."""
        if self.control.refresh_needed.is_set():
            self.control.refresh_needed.clear()
            self.state.dialog_advances = 0
            self.status.message("info", "Retomando: reobservando o jogo antes de agir")
        obs = self.observe(wait_new=True)  # sincroniza com o próximo quadro (≤ 1/fps), sem "parar para olhar"
        if obs is None:
            self.status.update(goal=None, current_action="aguardando captura do PCSX2")
            self.control.stop_event.wait(0.2)
            return None
        self.cycle += 1
        if self.screen_agent:
            trigger = self.screen_agent.should_consult(self.state, obs)
            if trigger:
                self.status.update(current_action=f"lendo a tela com o LLM ({trigger})…")
                try:
                    res = self.screen_agent.handle(self.state, trigger)
                except ActionInterrupted:
                    return None
                if res.handled:
                    self.status.message("learn", f"LLM: {res.detail}")
                    self.status.update(current_action=f"LLM: {res.detail}")
                    return Decision("reactive", f"LLM ({trigger}): {res.detail}", 0.7, action="screen_llm")
        decision = self.reasoner.decide(self.state, self.cycle)
        ranking = [c.to_dict() for c in self.reasoner.last_ranking[:12]]
        nxt = next((c for c in ranking[1:] if c["executable"]), None)
        self.status.update(cycle=self.cycle, goal=decision.to_dict(), ranking=ranking,
                           next=nxt["name"] if nxt else None, current_action=decision.reason)
        if decision.kind in ("activity", "pause", "idle") or self.cycle % 20 == 0:
            self.memory.record_decision(self.cycle, decision.kind, decision.activity.id if decision.activity else None,
                                        decision.reason, decision.confidence,
                                        [a["id"] for a in decision.alternatives[:5]], decision.advisor)
            self.status.push_decision(decision.to_dict())
        if decision.kind == "pause":
            self.status.message("warn", decision.reason)
            self.control.pause(decision.reason)
            return decision
        if decision.kind == "observe":
            self.executor.controller.wait(self.reobserve_s)
            return decision
        if decision.kind in ("wait", "idle"):
            self.executor.controller.wait(0.3 if decision.kind == "idle" else 0.05)
            return decision
        result = self.executor.execute(decision, self.state, self.cycle)
        if result.interrupted and "sem foco" in result.reason and self.control.gate.is_set():
            self.control.pause("PCSX2 sem foco e não foi possível focá-lo: clique no jogo e pressione F6")
            return decision
        if decision.kind == "reactive":
            self.status.update(current_action=result.reason)
        if decision.kind == "activity":
            level = "info" if result.success else ("warn" if not result.interrupted else "info")
            if decision.activity.kind == "discover":
                if self.screen_agent:
                    self.screen_agent.note_explore_outcome(result.reason)
                self.status.update(current_action=f"explorando — {result.reason}")
                if any(k in result.reason for k in ("arrived", "dialog", "aprendendo", "sem controle")):
                    self.status.message("learn", result.reason)
            else:
                self.status.message(level, f"{decision.activity.name}: {'OK' if result.success else result.reason} "
                                           f"({result.duration:.1f}s)")
            for lesson in result.lessons:
                self.status.message("learn", lesson)
            if not result.success and not result.interrupted:
                self.consecutive_failures += 1
                self.memory.record_error("execution", result.reason, {"activity": decision.activity.id, "cycle": self.cycle})
                if self.consecutive_failures >= self.max_failures:
                    self.control.pause(f"{self.consecutive_failures} falhas seguidas: verifique rotinas/calibração")
            elif result.success:
                self.consecutive_failures = 0
        return decision

    def run(self) -> None:
        log.info("Agente pronto. Modo: %s. F6 inicia/retoma, F7 pausa, F8 encerra.", self.control.mode)
        self.start_vision()
        while not self.control.stop_event.is_set():
            t0 = time.monotonic()
            try:
                if self.control.gate.is_set():
                    self.step()
                    interval = self.loop_interval
                else:  # pausado/manual: continua observando para manter estado e painel atualizados
                    self.observe()
                    self.status.update(current_action=f"pausado — {self.control.pause_reason}")
                    interval = self.paused_interval
            except ActionInterrupted:
                interval = 0.0  # pausa durante espera: normal, não é erro
            except Exception as exc:
                log.exception("Erro no ciclo")
                self.memory.record_error("cycle", repr(exc), {"cycle": self.cycle})
                self.status.message("error", f"Erro: {exc}")
                self.control.pause(f"erro inesperado: {exc}")
                interval = self.paused_interval
            self.status.update(mode=self.control.mode, manual=self.control.manual, pause_reason=self.control.pause_reason)
            elapsed = time.monotonic() - t0
            self.control.stop_event.wait(max(0.0, interval - elapsed))
        log.info("Agente encerrado")
