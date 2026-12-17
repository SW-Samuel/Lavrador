from __future__ import annotations

from enum import Enum


class Button(str, Enum):
    CROSS = "cross"
    CIRCLE = "circle"
    SQUARE = "square"
    TRIANGLE = "triangle"
    START = "start"
    SELECT = "select"
    L1 = "l1"
    R1 = "r1"
    L2 = "l2"
    R2 = "r2"
    L3 = "l3"
    R3 = "r3"
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    LUP = "lup"
    LDOWN = "ldown"
    LLEFT = "lleft"
    LRIGHT = "lright"
    RUP = "rup"
    RDOWN = "rdown"
    RLEFT = "rleft"
    RRIGHT = "rright"


def parse_button(name: str | Button) -> Button:
    if isinstance(name, Button):
        return name
    try:
        return Button(str(name).lower())
    except ValueError as exc:
        raise ValueError(f"Botão PS2 desconhecido: {name!r}") from exc


DIRECTIONS = ("up", "down", "left", "right", "up_left", "up_right", "down_left", "down_right")


def direction_buttons(direction: str, movement: str = "lstick") -> list[Button]:
    """Converte uma direção ('up_left'...) nos botões a segurar."""
    if direction not in DIRECTIONS:
        raise ValueError(f"Direção inválida: {direction}")
    prefix = "l" if movement == "lstick" else ""
    return [Button(prefix + part) for part in direction.split("_")]
