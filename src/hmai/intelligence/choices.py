"""Decisões em perguntas com opções.

Com texto (OCR): regras explícitas + LLM local opcional (que só pode escolher um índice válido).
Sem texto: escolhe a opção padrão e registra que decidiu sem ler. O backup automático dos memory cards
é a rede de segurança para o caso de uma pergunta de salvamento não ser reconhecida.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from hmai.config import Config
from hmai.core.state import GameState

log = logging.getLogger(__name__)

DECLINE_SAVE_INDEX = 1  # HIPÓTESE: perguntas sim/não têm "sim" primeiro
BUY_WORDS = ("buy", "purchase", "comprar", " g?", "gold")


@dataclass
class ChoiceDecision:
    index: int
    reason: str
    confidence: float
    pause: bool = False


class ChoicePolicy:
    def __init__(self, cfg: Config, ollama=None):
        self.allow_save = bool(cfg.get("safety.allow_save", False))
        self.save_keywords = [k.lower() for k in cfg.get("safety.save_keywords", [])]
        self.ollama = ollama

    def decide(self, state: GameState) -> ChoiceDecision:
        text = (state.dialog_text or "").strip()
        if not text:
            return ChoiceDecision(0, "pergunta sem leitura de texto (OCR indisponível): opção padrão", 0.3)
        t = text.lower()
        if any(k in t for k in self.save_keywords):
            if not self.allow_save:
                return ChoiceDecision(DECLINE_SAVE_INDEX, "pergunta de salvamento: recusar (sem autorização)", 0.6)
            return ChoiceDecision(0, "salvamento autorizado", 0.6)
        if any(w in t for w in BUY_WORDS) and (state.money is None or state.money.confidence < 0.5):
            return ChoiceDecision(DECLINE_SAVE_INDEX, "compra com dinheiro desconhecido: recusar", 0.5)
        if self.ollama:
            try:
                data = self.ollama.generate_json(
                    f"Pergunta no jogo Harvest Moon: A Wonderful Life: \"{text}\". Estado: {state.to_prompt_text()} "
                    "Opções em ordem (0 = primeira). Qual índice escolher para progredir bem na fazenda e nas relações? "
                    'Responda JSON {"index": n, "reason": "..."}', "Você decide escolhas de diálogo de forma prudente.")
                idx = int(data.get("index", -1))
                if 0 <= idx <= 3:
                    return ChoiceDecision(idx, f"LLM: {str(data.get('reason', ''))[:120]}", 0.55)
            except Exception as exc:
                log.warning("LLM falhou na escolha: %s", exc)
        return ChoiceDecision(0, f"aceitar (primeira opção) para: {text[:60]}", 0.45)
