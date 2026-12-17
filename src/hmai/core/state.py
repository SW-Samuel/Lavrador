"""Observação (o que a visão viu agora) e GameState (o que o agente acredita sobre a partida)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")

SEASONS = ["spring", "summer", "autumn", "winter"]
SEASON_PT = {"spring": "Primavera", "summer": "Verão", "autumn": "Outono", "winter": "Inverno"}


@dataclass
class Reading(Generic[T]):
    value: T
    confidence: float
    source: str  # "ocr" | "estimate" | "memory" | "vision"
    timestamp: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {"value": self.value, "confidence": round(self.confidence, 3), "source": self.source,
                "age_s": round(time.time() - self.timestamp, 1)}


@dataclass
class Detection:
    label: str
    confidence: float
    bbox: tuple[int, int, int, int] | None = None  # x1,y1,x2,y2 no quadro de percepção


@dataclass
class Observation:
    timestamp: float
    frame_size: tuple[int, int]
    scene: str
    scene_confidence: float
    scene_candidates: list[tuple[str, float]]
    is_black: bool
    brightness: float
    dialog: bool
    dialog_confidence: float
    has_choice: bool
    dialog_text: str | None
    detections: list[Detection]
    hud: dict[str, Reading]
    change: float  # 0..1 diferença vs. quadro anterior

    @property
    def known(self) -> bool:
        return self.scene != "unknown"


@dataclass
class GameState:
    scene: str = "unknown"
    scene_confidence: float = 0.0
    entered_from: str | None = None   # lugar anterior (porta de entrada), vindo do rastreador de lugares
    entered_known: bool = False       # True quando a entrada foi observada (modo descoberta)
    at_entry: bool = False            # ainda no ponto de chegada (nenhum movimento desde a transição)
    in_dialog: bool = False
    has_choice: bool = False
    dialog_text: str | None = None
    unknown_streak: int = 0
    black_streak: int = 0
    static_streak: int = 0
    dialog_advances: int = 0
    # Calendário: começa como estimativa vinda da memória; OCR substitui quando houver confiança.
    year: Reading[int] | None = None
    season: Reading[str] | None = None
    day: Reading[int] | None = None
    time_minutes: Reading[int] | None = None
    money: Reading[int] | None = None
    flags_today: set[str] = field(default_factory=set)
    inventory: dict[str, int] = field(default_factory=dict)
    last_observation: Observation | None = None
    detections: list[Detection] = field(default_factory=list)

    def update(self, obs: Observation, min_hud_confidence: float = 0.6) -> list[str]:
        """Integra a observação. Retorna lista de mudanças relevantes (para log/memória)."""
        changes: list[str] = []
        self.last_observation = obs
        self.detections = obs.detections
        if obs.is_black:
            self.black_streak += 1
        else:
            self.black_streak = 0
        if obs.scene != self.scene and obs.known:
            changes.append(f"cena: {self.scene} -> {obs.scene}")
        if obs.known:
            self.scene, self.scene_confidence = obs.scene, obs.scene_confidence
            self.unknown_streak = 0
        elif not obs.is_black and not obs.dialog:
            self.unknown_streak += 1
            self.scene_confidence = obs.scene_confidence
        self.static_streak = self.static_streak + 1 if obs.change < 0.01 else 0
        if obs.dialog and not self.in_dialog:
            changes.append("diálogo aberto")
        if not obs.dialog:
            self.dialog_advances = 0
        self.in_dialog, self.has_choice, self.dialog_text = obs.dialog, obs.has_choice, obs.dialog_text
        for key in ("time_minutes", "money", "day", "season", "year"):
            r = obs.hud.get(key)
            if r is not None and r.confidence >= min_hud_confidence:
                old = getattr(self, key)
                if old is None or old.value != r.value:
                    changes.append(f"{key}: {old.value if old else None} -> {r.value}")
                setattr(self, key, r)
        return changes

    def advance_day(self, days_per_season: int) -> None:
        """Chamado quando o agente verificou que dormiu: dia seguinte (estimativa)."""
        self.flags_today.clear()
        day = self.day.value if self.day else 1
        season = self.season.value if self.season else "spring"
        year = self.year.value if self.year else 1
        day += 1
        if day > days_per_season:
            day = 1
            idx = SEASONS.index(season) + 1
            if idx >= len(SEASONS):
                idx, year = 0, year + 1
            season = SEASONS[idx]
        conf = min(self.day.confidence if self.day else 0.5, 0.9)
        self.day = Reading(day, conf, "estimate")
        self.season = Reading(season, conf, "estimate")
        self.year = Reading(year, conf, "estimate")
        self.time_minutes = Reading(6 * 60, 0.4, "estimate")

    @property
    def hour(self) -> int | None:
        return self.time_minutes.value // 60 if self.time_minutes else None

    def summary(self) -> dict[str, Any]:
        def r(x: Reading | None):
            return x.as_dict() if x else None

        return {
            "scene": self.scene, "scene_confidence": round(self.scene_confidence, 3),
            "in_dialog": self.in_dialog, "has_choice": self.has_choice, "dialog_text": self.dialog_text,
            "unknown_streak": self.unknown_streak,
            "year": r(self.year), "season": r(self.season), "day": r(self.day),
            "time_minutes": r(self.time_minutes), "money": r(self.money),
            "flags_today": sorted(self.flags_today), "inventory": dict(self.inventory),
            "detections": [{"label": d.label, "confidence": round(d.confidence, 3)} for d in self.detections],
        }

    def to_prompt_text(self) -> str:
        s = self.summary()

        def v(key):
            return s[key]["value"] if s[key] else "desconhecido"

        hhmm = "desconhecido"
        if self.time_minutes:
            hhmm = f"{self.time_minutes.value // 60:02d}:{self.time_minutes.value % 60:02d}"
        return (f"Local: {self.scene} (conf {self.scene_confidence:.2f}). Ano {v('year')}, estação {v('season')}, "
                f"dia {v('day')}, hora {hhmm}, dinheiro {v('money')}. "
                f"Feito hoje: {', '.join(s['flags_today']) or 'nada'}. Inventário: {s['inventory'] or 'vazio'}.")
