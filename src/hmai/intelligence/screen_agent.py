"""Decisões que exigem LER a tela, tomadas por um modelo de visão LOCAL (Ollama, gratuito, offline).

Usado só nos momentos de decisão, para não travar o jogo:
- pergunta com opções → lê as opções e a destacada, escolhe a melhor, move o cursor e confirma;
- tela de nome (animal, fazenda...) → lê a grade de letras, escolhe um nome e digita em malha fechada
  (relê a tela após cada letra para confirmar o que foi digitado e onde está o cursor);
- outras telas paradas (menus) → o modelo indica um botão de uma lista fechada.

Salvaguardas no código (não dependem do modelo): nunca aceitar salvar sem autorização, botões só de uma
lista fechada, índices validados, limite de tentativas. O que o modelo leu fica registrado na memória.
"""
from __future__ import annotations

import base64
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import cv2
import numpy as np

from hmai.config import Config
from hmai.controller.controller import GameController
from hmai.core.state import GameState, Observation
from hmai.memory.database import Memory

log = logging.getLogger(__name__)

SYSTEM = (
    "You are the eyes and judgement of an agent playing Harvest Moon: A Wonderful Life (PS2). "
    "Read ONLY what is visible on the screenshot; never invent text. Answer with strict JSON."
)

READ_PROMPT = """Classify this game screenshot and read it.
Return JSON with these keys:
"screen": one of "choice" (a question with selectable answers), "name_entry" (a grid of letters to type a name),
          "dialog" (plain text being spoken, no answers), "menu", "gameplay", "other";
"speaker": name shown above the text or "";
"text": the question/dialog text exactly as visible or "";
"options": list of the selectable answers top-to-bottom exactly as visible ([] if none);
"highlighted": 0-based index of the currently highlighted/selected option (-1 if unknown);
"best": 0-based index of the answer that is best for a new farmer: progress the story, accept animals/gifts/
        friendship, be kind, never spend money blindly, NEVER save or overwrite the game (pick "No" for saving);
"reason": short reason for "best" (Portuguese);
"button": for "menu"/"other" screens, which single button advances or closes it: one of
          "confirm","cancel","start","up","down","left","right","none".
{context}"""

NAME_PROMPT = """This is a name entry screen in Harvest Moon: A Wonderful Life. Read it carefully.
Return JSON:
"naming": what is being named (e.g. "dog", "horse", "cow", "farm", "player", "unknown");
"current_name": the characters already typed (exactly; "" if empty);
"rows": the selectable cells of the character grid, row by row, top to bottom, each row a list of strings
        exactly as shown (single characters, or words like "END", "OK", "BACK", "DEL", "SPACE");
"cursor": [row, column] of the highlighted cell within "rows";
"confirm_cell": the text of the cell that finishes/confirms the name (e.g. "END" or "OK"), or "";
"delete_cell": the text of the cell that deletes a character, or "";
"suggested_name": a short friendly name (2 to 6 letters) for what is being named, using only letters present
                  in the grid."""

BUTTONS_ALLOWED = {"confirm", "cancel", "start", "up", "down", "left", "right"}
YES_WORDS = ("yes", "sim", "save", "ok", "sure")
NO_WORDS = ("no", "não", "nao", "don't", "dont", "cancel", "quit")


def encode_frame(frame: np.ndarray, width: int = 896) -> str:
    h, w = frame.shape[:2]
    if w > width:
        frame = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", frame)
    if not ok:
        raise ValueError("falha ao codificar quadro")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def safe_choice(question: str, options: list[str], best: int, allow_save: bool,
                save_keywords: list[str]) -> tuple[int, str | None]:
    """Regra de código acima do modelo: pergunta de salvamento sem autorização → opção 'não'."""
    q = question.lower()
    if not allow_save and any(k in q for k in save_keywords):
        for i, o in enumerate(options):
            ol = o.lower()
            if any(re.search(rf"\b{re.escape(w)}\b", ol) for w in NO_WORDS):
                return i, "salvamento sem autorização: escolhendo a opção de recusa"
        if best >= 0 and any(w in options[best].lower() for w in YES_WORDS) and len(options) > 1:
            return len(options) - 1, "salvamento sem autorização: evitando 'sim' (última opção)"
    if not (0 <= best < len(options)):
        return 0, "índice do modelo inválido: primeira opção"
    return best, None


def find_cell(rows: list[list[str]], target: str) -> tuple[int, int] | None:
    t = target.strip().lower()
    if not t:
        return None
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if str(cell).strip().lower() == t:
                return r, c
    return None


def clean_name(name: str, rows: list[list[str]], max_len: int = 6) -> str:
    """Adapta o nome à grade: usa a caixa da grade e corta na primeira letra que não existe nela."""
    cells = [str(c) for row in rows for c in row if len(str(c)) == 1]
    exact, lower = set(cells), {c.lower(): c for c in cells}
    out = ""
    for ch in str(name).strip():
        if ch in exact:
            out += ch
        elif ch.lower() in lower:
            out += lower[ch.lower()]
        else:
            break
    return out[:max_len]


@dataclass
class ScreenResult:
    handled: bool
    detail: str
    screen: str = ""


class ScreenAgent:
    def __init__(self, cfg: Config, client, controller: GameController, memory: Memory,
                 look: Callable[[], tuple[Observation | None, np.ndarray | None]],
                 frame: Callable[[], np.ndarray | None], confirm_button: Callable[[], str]):
        self.client = client
        self.controller = controller
        self.memory = memory
        self.look = look
        self.frame = frame
        self.confirm_button = confirm_button
        self.buttons = cfg.get("game_buttons")
        self.allow_save = bool(cfg.get("safety.allow_save", False))
        self.save_keywords = [k.lower() for k in cfg.get("safety.save_keywords", [])]
        self.min_interval = float(cfg.get("ollama.screen_min_interval_s", 3.0))
        self.stuck_trigger = int(cfg.get("ollama.stuck_trigger", 4))
        self.dialog_fail_trigger = int(cfg.get("ollama.dialog_fail_trigger", 2))
        self.max_name_steps = int(cfg.get("ollama.max_name_steps", 60))
        self.step_s = float(cfg.get("ollama.cursor_step_s", 0.12))
        self.stuck_streak = 0
        self._last_call = 0.0
        self._last_thumb: np.ndarray | None = None
        self._last_screen = ""
        self.calls = 0

    # -------- gatilhos (baratos, sem LLM) --------
    def note_explore_outcome(self, reason: str) -> None:
        if any(k in reason for k in (": stuck", "no_control", "sem controle")):
            self.stuck_streak += 1
        else:
            self.stuck_streak = 0

    def should_consult(self, state: GameState, obs: Observation) -> str | None:
        if obs.is_black:
            return None
        if time.monotonic() - self._last_call < self.min_interval:
            return None
        if state.has_choice:
            reason = "pergunta com opções"
        elif state.in_dialog and state.dialog_advances >= self.dialog_fail_trigger:
            reason = "diálogo não avança com o botão de confirmar"
        elif self.stuck_streak >= self.stuck_trigger:
            reason = "tela não responde ao movimento (menu/tela de nome?)"
        else:
            return None
        # mesma tela já lida e classificada como não-decisão → não perguntar de novo
        f = self.frame()
        if f is not None:
            thumb = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (64, 48)).astype(np.float32)
            if (self._last_thumb is not None and self._last_screen in ("dialog", "gameplay")
                    and float(np.mean(np.abs(thumb - self._last_thumb))) < 3.0
                    and time.monotonic() - self._last_call < 20):
                return None
        return reason

    # -------- LLM --------
    def _ask(self, prompt: str, frame: np.ndarray) -> dict[str, Any]:
        self._last_call = time.monotonic()
        self.calls += 1
        t0 = time.monotonic()
        data = self.client.generate_json(prompt, SYSTEM, images=[encode_frame(frame)], num_predict=600)
        log.info("Visão LLM (%.1fs): %s", time.monotonic() - t0, str(data)[:300])
        return data if isinstance(data, dict) else {}

    def _current_frame(self) -> np.ndarray | None:
        self.look()  # garante um quadro novo após a última ação
        return self.frame()

    def handle(self, state: GameState, trigger: str) -> ScreenResult:
        frame = self._current_frame()
        if frame is None:
            return ScreenResult(False, "sem quadro")
        ctx = f"Agent state: {state.to_prompt_text()}"
        try:
            data = self._ask(READ_PROMPT.replace("{context}", ctx), frame)
        except Exception as exc:  # noqa: BLE001 — LLM indisponível não pode derrubar o agente
            log.warning("Visão LLM falhou: %s", exc)
            return ScreenResult(False, f"LLM falhou: {exc}")
        screen = _norm(data.get("screen")).lower()
        self._last_screen = screen
        self._last_thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 48)).astype(np.float32)
        text = _norm(data.get("text"))
        if text:
            state.dialog_text = text
            self.memory.record_decision(0, "read", None, f"[{state.scene or '?'}] {_norm(data.get('speaker'))}: "
                                                         f"{text[:300]}", 0.6, advisor=getattr(self.client, "model", None))
        self.stuck_streak = 0
        if screen == "choice":
            return self._choice(data, state)
        if screen == "name_entry":
            return self._name_entry(state)
        if screen == "dialog":
            self.controller.press(self.confirm_button())
            state.dialog_advances = 0
            return ScreenResult(True, f"leu diálogo: “{text[:80]}”", screen)
        if screen in ("menu", "other"):
            btn = _norm(data.get("button")).lower()
            if btn in BUTTONS_ALLOWED:
                self._press(btn)
                return ScreenResult(True, f"{screen}: botão {btn} ({_norm(data.get('reason'))[:80]})", screen)
        return ScreenResult(False, f"tela '{screen or '?'}' sem decisão necessária", screen)

    def _press(self, name: str) -> None:
        if name == "confirm":
            self.controller.press(self.confirm_button())
        elif name == "cancel":
            self.controller.press(self.buttons["cancel"])
        else:
            self.controller.press(name)
        self.controller.wait(self.step_s)

    # -------- perguntas --------
    def _choice(self, data: dict[str, Any], state: GameState) -> ScreenResult:
        options = [_norm(o) for o in (data.get("options") or []) if _norm(o)]
        question = _norm(data.get("text"))
        if not options:
            self.controller.press(self.confirm_button())
            return ScreenResult(True, "pergunta sem opções legíveis: confirmar", "choice")
        try:
            best = int(data.get("best", 0))
        except (TypeError, ValueError):
            best = 0
        best, override = safe_choice(question, options, best, self.allow_save, self.save_keywords)
        try:
            cur = int(data.get("highlighted", 0))
        except (TypeError, ValueError):
            cur = 0
        if not (0 <= cur < len(options)):
            cur = 0  # HIPÓTESE: cursor começa na primeira opção
        delta = best - cur
        for _ in range(abs(delta)):
            self._press("down" if delta > 0 else "up")
        self.controller.press(self.confirm_button())
        reason = override or _norm(data.get("reason"))[:120]
        detail = f"escolheu “{options[best]}” de {options} — {reason}"
        self.memory.record_decision(0, "choice", None, f"{question[:100]} → {options[best]} ({reason})", 0.7)
        state.has_choice = False
        return ScreenResult(True, detail, "choice")

    # -------- tela de nome (malha fechada) --------
    def _name_entry(self, state: GameState) -> ScreenResult:
        target = ""
        naming = "?"
        for _ in range(self.max_name_steps):
            frame = self._current_frame()
            if frame is None:
                break
            try:
                g = self._ask(NAME_PROMPT, frame)
            except Exception as exc:  # noqa: BLE001
                return ScreenResult(False, f"LLM falhou na tela de nome: {exc}", "name_entry")
            rows = [[_norm(c) for c in row] for row in (g.get("rows") or []) if isinstance(row, list)]
            rows = [r for r in rows if r]
            cursor = g.get("cursor") or [0, 0]
            if not rows or not isinstance(cursor, list) or len(cursor) != 2:
                return ScreenResult(False, "grade de letras ilegível", "name_entry")
            try:
                cr, cc = int(cursor[0]), int(cursor[1])
            except (TypeError, ValueError):
                cr, cc = 0, 0
            current = _norm(g.get("current_name"))
            if not target:
                naming = _norm(g.get("naming")) or "?"
                target = clean_name(_norm(g.get("suggested_name")), rows) or clean_name("Max", rows) or "A"
                log.info("Tela de nome (%s): nome escolhido '%s'", naming, target)
            if current.lower() == target.lower():
                confirm = _norm(g.get("confirm_cell"))
                pos = find_cell(rows, confirm) if confirm else None
                if pos is None:
                    self.controller.press(self.buttons.get("start", "start"))  # HIPÓTESE: Start finaliza
                else:
                    self._move_cursor((cr, cc), pos)
                    self.controller.press(self.confirm_button())
                self.memory.record_decision(0, "name", None, f"{naming} → {target}", 0.7)
                self.controller.wait(0.6)
                return ScreenResult(True, f"deu o nome “{target}” ({naming})", "name_entry")
            if not target.lower().startswith(current.lower()):
                delete = _norm(g.get("delete_cell"))
                pos = find_cell(rows, delete) if delete else None
                if pos is None:
                    self.controller.press(self.buttons["cancel"])
                else:
                    self._move_cursor((cr, cc), pos)
                    self.controller.press(self.confirm_button())
                continue
            nxt = target[len(current)]
            pos = find_cell(rows, nxt)
            if pos is None:
                target = current or target[:len(current)]  # letra sumiu da grade: encurta o nome
                continue
            self._move_cursor((cr, cc), pos)
            self.controller.press(self.confirm_button())
        return ScreenResult(False, f"tela de nome: não terminou em {self.max_name_steps} passos", "name_entry")

    def _move_cursor(self, cur: tuple[int, int], dest: tuple[int, int]) -> None:
        dr, dc = dest[0] - cur[0], dest[1] - cur[1]
        for _ in range(abs(dr)):
            self._press("down" if dr > 0 else "up")
        for _ in range(abs(dc)):
            self._press("right" if dc > 0 else "left")
