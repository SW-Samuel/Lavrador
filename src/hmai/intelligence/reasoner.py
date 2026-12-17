"""Raciocínio híbrido: reflexos de segurança → deliberação por utilidade → (opcional) conselheiro LLM local."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from hmai.config import Config
from hmai.core.state import GameState
from hmai.intelligence.choices import ChoicePolicy
from hmai.intelligence.ollama_client import OllamaClient
from hmai.knowledge.base import Activity
from hmai.planning.planner import Candidate, Planner

log = logging.getLogger(__name__)

ADVISOR_SYSTEM = (
    "Você é o estrategista de um agente que joga Harvest Moon: A Wonderful Life (PS2). "
    "Escolha UMA atividade da lista de candidatas, considerando a rotina de uma fazenda: animais e regas cedo, "
    "vendas, relacionamentos e exploração depois, dormir à noite. Responda apenas JSON: "
    '{"choice": "<id da lista>", "reason": "<frase curta em português>"}'
)


@dataclass
class Decision:
    kind: str  # reactive | activity | observe | wait | pause | idle
    reason: str
    confidence: float
    action: str | None = None  # reativo: advance_dialog | cancel
    candidate: Candidate | None = None
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    advisor: str = "deterministic"
    choice_index: int | None = None

    @property
    def activity(self) -> Activity | None:
        return self.candidate.activity if self.candidate else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "reason": self.reason, "confidence": round(self.confidence, 3), "action": self.action,
            "activity": self.activity.id if self.activity else None,
            "activity_name": self.activity.name if self.activity else None,
            "plan": ([r.name for r in self.candidate.path] + ([self.candidate.routine.name] if self.candidate.routine else []))
            if self.candidate else [],
            "advisor": self.advisor, "alternatives": self.alternatives[:5],
        }


class Reasoner:
    def __init__(self, cfg: Config, planner: Planner, ollama: OllamaClient | None = None):
        self.cfg = cfg
        self.planner = planner
        self.ollama = ollama
        self.pause_after_unknown = int(cfg.get("agent.unknown_scene_pause_after", 12))
        self.max_dialog = int(cfg.get("safety.max_dialog_advances", 40))
        self.pause_on_choice = bool(cfg.get("safety.pause_on_choice_dialog", True))
        self.allow_save = bool(cfg.get("safety.allow_save", False))
        self.save_keywords = [k.lower() for k in cfg.get("safety.save_keywords", [])]
        self.top_k = int(cfg.get("ollama.top_k", 4))
        self.advisor_interval = float(cfg.get("ollama.min_interval_s", 30.0))
        self._last_advice = 0.0
        self.last_ranking: list[Candidate] = []
        self.choices = ChoicePolicy(cfg, ollama)

    def _mentions_save(self, text: str | None) -> bool:
        t = (text or "").lower()
        return any(k in t for k in self.save_keywords)

    def decide(self, state: GameState, cycle: int) -> Decision:
        obs = state.last_observation
        if obs is None:
            return Decision("observe", "sem observação ainda", 0.0)
        # 1) Reflexos
        if state.black_streak > 0:
            if state.black_streak > 60:
                return Decision("pause", "tela preta prolongada: verifique o jogo", 0.9)
            return Decision("wait", "tela preta / transição", 0.9)
        if state.in_dialog:
            autonomous_choice = state.has_choice and not self.pause_on_choice
            if self._mentions_save(state.dialog_text) and not self.allow_save and not autonomous_choice:
                return Decision("pause", "diálogo parece envolver salvamento: decisão humana necessária", 0.9)
            if state.has_choice:
                if self.pause_on_choice:
                    return Decision("pause", "diálogo com escolha: decisão humana necessária (safety.pause_on_choice_dialog)", 0.8)
                c = self.choices.decide(state)
                if c.pause:
                    return Decision("pause", c.reason, c.confidence)
                return Decision("reactive", f"escolha: opção {c.index + 1} — {c.reason}", c.confidence, action="choose",
                                choice_index=c.index)
            if state.dialog_advances >= self.max_dialog:
                return Decision("pause", f"diálogo não terminou após {self.max_dialog} avanços", 0.8)
            if obs.dialog_confidence < 0.45:
                return Decision("observe", f"possível diálogo com baixa confiança ({obs.dialog_confidence:.2f})", obs.dialog_confidence)
            return Decision("reactive", "avançar diálogo", obs.dialog_confidence, action="advance_dialog")
        if state.scene == "unknown" or not obs.known:
            if state.unknown_streak >= self.pause_after_unknown:
                return Decision("pause", f"cena não reconhecida por {state.unknown_streak} observações: rotule a cena no painel", 0.0)
            return Decision("observe", f"cena não reconhecida (melhor: {obs.scene_candidates[:1]}), observando de novo", obs.scene_confidence)
        # 2) Deliberação
        ranking = self.planner.rank(state, cycle)
        self.last_ranking = ranking
        executable = [c for c in ranking if c.executable]
        alts = [c.to_dict() for c in ranking[:8]]
        if not executable:
            blocked = "; ".join(f"{c.activity.id}: {c.blocked_reason}" for c in ranking[:4])
            return Decision("idle", f"nenhuma atividade executável ({blocked})", state.scene_confidence, alternatives=alts)
        choice = executable[0]
        advisor = "deterministic"
        reason = f"maior utilidade ({choice.utility:.2f}) em {choice.activity.category}"
        advice = self._advise(state, executable[: self.top_k])
        if advice:
            choice, reason, advisor = advice
        conf = min(state.scene_confidence, 0.5 + self.planner.evaluator.success_rate(choice.activity.id))
        return Decision("activity", reason, min(conf, 1.0), candidate=choice, alternatives=alts, advisor=advisor)

    def _advise(self, state: GameState, candidates: list[Candidate]) -> tuple[Candidate, str, str] | None:
        if not self.ollama or len(candidates) < 2 or time.monotonic() - self._last_advice < self.advisor_interval:
            return None
        self._last_advice = time.monotonic()
        options = "\n".join(f"- {c.activity.id}: {c.activity.name} (utilidade {c.utility:.2f})" for c in candidates)
        prompt = f"Estado: {state.to_prompt_text()}\nCandidatas:\n{options}\nQual escolher?"
        try:
            data = self.ollama.generate_json(prompt, ADVISOR_SYSTEM)
        except Exception as exc:
            log.warning("Conselheiro Ollama falhou, mantendo decisão determinística: %s", exc)
            return None
        pick = str(data.get("choice", "")).strip()
        match = next((c for c in candidates if c.activity.id == pick), None)
        if match is None:  # validação: o LLM nunca pode inventar ações
            log.info("Ollama sugeriu '%s', fora da lista; ignorado", pick)
            return None
        return match, f"LLM: {str(data.get('reason', ''))[:160]}", f"ollama:{self.ollama.model}"
