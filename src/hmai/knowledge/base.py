"""Carrega o conhecimento do jogo (YAML) e expande atividades por morador."""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

VALID_STATUS = {"sourced", "community", "hypothesis"}
CATEGORIES = {"agriculture", "livestock", "economy", "exploration", "relationships", "events", "development", "rest"}


@dataclass
class Activity:
    id: str
    name: str
    category: str
    base_priority: float
    routine: str | None = None
    location: str | None = None
    time_window: tuple[int, int] | None = None
    daily_flag: str | None = None
    requires: dict[str, Any] = field(default_factory=dict)
    effects: dict[str, Any] = field(default_factory=dict)
    saves_game: bool = False
    kind: str = "routine"  # routine | explore
    knowledge: list[str] = field(default_factory=list)
    villager: str | None = None


def _fmt(value: Any, ctx: dict[str, str]) -> Any:
    if isinstance(value, str):
        return value.format(**ctx)
    if isinstance(value, dict):
        return {_fmt(k, ctx): _fmt(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [_fmt(v, ctx) for v in value]
    return value


class KnowledgeBase:
    def __init__(self, directory: Path):
        self.directory = directory
        self.game: dict[str, Any] = self._load("game.yaml")
        self.map: dict[str, Any] = self._load("map.yaml") if (directory / "map.yaml").exists() else {}
        raw = self._load("activities.yaml").get("activities", [])
        self.activities: list[Activity] = self._build_activities(raw)
        self._validate()

    def _load(self, name: str) -> dict[str, Any]:
        path = self.directory / name
        if not path.exists():
            log.warning("Arquivo de conhecimento ausente: %s", path)
            return {}
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def _build_activities(self, raw: list[dict]) -> list[Activity]:
        out: list[Activity] = []
        for entry in raw:
            if entry.get("per_villager"):
                for v in self.villagers():
                    ctx = {"id": v["id"], "name": v["name"]}
                    e = _fmt(copy.deepcopy({k: val for k, val in entry.items() if k != "per_villager"}), ctx)
                    e["id"] = f"{entry['id']}_{v['id']}"
                    e["villager"] = v["id"]
                    out.append(self._activity(e))
            else:
                out.append(self._activity(entry))
        return out

    @staticmethod
    def _activity(e: dict) -> Activity:
        tw = e.get("time_window")
        return Activity(
            id=e["id"], name=e.get("name", e["id"]), category=e.get("category", "exploration"),
            base_priority=float(e.get("base_priority", 0.5)), routine=e.get("routine"), location=e.get("location"),
            time_window=(int(tw[0]), int(tw[1])) if tw else None, daily_flag=e.get("daily_flag"),
            requires=e.get("requires") or {}, effects=e.get("effects") or {}, saves_game=bool(e.get("saves_game", False)),
            kind=e.get("kind", "routine"), knowledge=e.get("knowledge") or [], villager=e.get("villager"),
        )

    def _validate(self) -> None:
        known_ids = {f["id"] for f in self.facts()} | {h["id"] for h in self.hypotheses()}
        for item in self.facts() + self.hypotheses():
            if item.get("status") not in VALID_STATUS:
                raise ValueError(f"Status inválido em {item.get('id')}: {item.get('status')}")
        seen = set()
        for a in self.activities:
            if a.id in seen:
                raise ValueError(f"Atividade duplicada: {a.id}")
            seen.add(a.id)
            if a.category not in CATEGORIES:
                raise ValueError(f"Categoria inválida em {a.id}: {a.category}")
            for ref in a.knowledge:
                if ref not in known_ids:
                    raise ValueError(f"Atividade {a.id} referencia conhecimento inexistente: {ref}")

    # -------- consultas --------
    def facts(self) -> list[dict]:
        return self.game.get("facts", [])

    def hypotheses(self) -> list[dict]:
        return self.game.get("hypotheses", [])

    def map_locations(self) -> list[dict]:
        return self.map.get("locations", [])

    def farm_areas(self) -> list[dict]:
        return self.map.get("farm_areas", [])

    def villagers(self) -> list[dict]:
        return self.game.get("villagers", [])

    def goals(self) -> list[dict]:
        return self.game.get("goals", [])

    def events_on(self, season: str | None, day: int | None) -> list[dict]:
        if not season or not day:
            return []
        return [e for e in self.game.get("events", []) if e.get("season") == season and int(e.get("day", -1)) == day]

    def days_per_season(self) -> int:
        return int(self.game.get("calendar", {}).get("days_per_season", 10))

    def activity(self, activity_id: str) -> Activity | None:
        return next((a for a in self.activities if a.id == activity_id), None)

    def category_weights(self) -> dict[str, float]:
        weights = {c: 1.0 for c in CATEGORIES}
        for g in self.goals():
            for cat, w in (g.get("weights") or {}).items():
                weights[cat] = weights.get(cat, 1.0) * float(w)
        return weights

    def status_counts(self) -> dict[str, int]:
        counts = {s: 0 for s in VALID_STATUS}
        for item in self.facts() + self.hypotheses():
            counts[item["status"]] += 1
        return counts
