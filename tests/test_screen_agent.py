"""ScreenAgent com um LLM de visão FALSO (os testes nunca chamam o modelo real)."""
import numpy as np

from hmai.controller.backends import NullBackend
from hmai.controller.controller import GameController
from hmai.core.control import AgentControl
from hmai.core.state import GameState
from hmai.intelligence.screen_agent import ScreenAgent, clean_name, find_cell, safe_choice
from hmai.memory.database import Memory


class FakeLLM:
    model = "fake-vision"

    def __init__(self, responder):
        self.responder = responder
        self.prompts = []

    def generate_json(self, prompt, system="", images=None, num_predict=200):
        assert images and isinstance(images[0], str)  # sempre recebe o quadro
        self.prompts.append(prompt)
        return self.responder(prompt)


def make(cfg, responder):
    control = AgentControl()
    control.start_resume()
    backend = NullBackend()
    ctrl = GameController(backend, control.gate, default_press_s=0.0, inter_press_s=0.0)
    frame = np.full((480, 640, 3), 90, np.uint8)
    agent = ScreenAgent(cfg, FakeLLM(responder), ctrl, Memory(":memory:"), lambda: (None, frame),
                        lambda: frame, lambda: "cross")
    agent.step_s = 0.0
    return agent, backend


def presses(backend):
    return [getattr(e[2], "value", e[2]) for e in backend.events if e[1] == "down"]


def test_safe_choice_blocks_saving():
    assert safe_choice("Do you want to save?", ["Yes", "No"], 0, False, ["save"])[0] == 1
    assert safe_choice("Which puppy?", ["This one", "That one"], 1, False, ["save"]) == (1, None)
    assert safe_choice("x", ["a"], 7, False, [])[0] == 0  # índice inválido do modelo


def test_choice_moves_cursor_to_best_option(cfg):
    agent, backend = make(cfg, lambda p: {"screen": "choice", "text": "Which one will you take?",
                                          "options": ["The brown one", "The white one", "Neither"],
                                          "highlighted": 0, "best": 1, "reason": "aceitar o cachorro"})
    st = GameState()
    res = agent.handle(st, "pergunta")
    assert res.handled and "The white one" in res.detail
    assert presses(backend) == ["down", "cross"]


def test_choice_save_question_is_declined_even_if_model_says_yes(cfg):
    agent, backend = make(cfg, lambda p: {"screen": "choice", "text": "Save your progress?",
                                          "options": ["Yes", "No"], "highlighted": 0, "best": 0})
    agent.handle(GameState(), "pergunta")
    assert presses(backend) == ["down", "cross"]


GRID = [["A", "B", "C", "D"], ["E", "F", "G", "H"], ["I", "J", "K", "END"]]


def test_name_entry_types_name_in_closed_loop(cfg):
    """O LLM falso simula a tela: o nome digitado e o cursor mudam conforme os botões enviados."""
    typed = {"name": "", "cur": [0, 0]}
    holder = {}

    def apply():
        be = holder["backend"]
        # aplica os botões enviados desde a última leitura (simulação da tela)
        for btn in presses(be)[holder.get("seen", 0):]:
            r, c = typed["cur"]
            if btn == "down":
                r += 1
            elif btn == "up":
                r -= 1
            elif btn == "right":
                c += 1
            elif btn == "left":
                c -= 1
            elif btn == "cross" and GRID[r][c] != "END":
                typed["name"] += GRID[r][c]
            typed["cur"] = [r, c]
        holder["seen"] = len(presses(be))

    def responder(prompt):
        apply()
        if "name entry" in prompt:
            return {"naming": "dog", "current_name": typed["name"], "rows": GRID, "cursor": typed["cur"],
                    "confirm_cell": "END", "delete_cell": "", "suggested_name": "Bigode"}  # 'o' não existe
        return {"screen": "name_entry"}

    agent, backend = make(cfg, responder)
    holder["backend"] = backend
    res = agent.handle(GameState(), "tela parada")
    assert res.handled, res.detail
    apply()
    assert typed["name"] == "BIG"  # 'Bigode' adaptado à grade (sem 'O'), realmente digitado na "tela"
    assert typed["cur"] == [2, 3]  # terminou confirmando no END
    assert "BIG" in res.detail


def test_clean_name_and_find_cell():
    assert clean_name("Bigode", GRID) == "BIG"  # caixa da grade; corta no 'o' que não existe
    assert clean_name("xyz", GRID) == ""
    assert find_cell(GRID, "end") == (2, 3)


def test_dialog_screen_just_advances(cfg):
    agent, backend = make(cfg, lambda p: {"screen": "dialog", "speaker": "Takakura", "text": "Hello."})
    st = GameState()
    res = agent.handle(st, "diálogo parado")
    assert res.handled and presses(backend) == ["cross"] and st.dialog_text == "Hello."


def test_triggers_are_cheap_and_rate_limited(cfg):
    agent, _ = make(cfg, lambda p: {"screen": "gameplay"})
    st = GameState()

    class O:
        is_black = False
    assert agent.should_consult(st, O()) is None  # nada a decidir
    for _ in range(4):
        agent.note_explore_outcome("lup_0.8: stuck — mudança 0.001")
    assert agent.should_consult(st, O()) is not None
    agent.handle(st, "x")
    assert agent.should_consult(st, O()) is None  # acabou de consultar (intervalo mínimo)
