"""Rotinas físicas: segmentos de entradas temporizadas separados por checkpoints visuais.

Formato YAML:
    name: barn_to_farm
    kind: route            # route (muda de local) | task (tarefa no local)
    start_scene: barn
    end_scene: farm        # obrigatório para route
    saves_game: false
    source: demonstration  # demonstration | authored
    segments:
      - inputs: [{t: 0.0, button: lup, dur: 1.2}, {t: 1.3, button: cross, dur: 0.08}]
        checkpoint: {scene: farm, min_conf: 0.75, timeout: 4.0}   # opcional
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from hmai.controller.buttons import parse_button
from hmai.controller.controller import ActionInterrupted, GameController, TimedInput
from hmai.core.state import Observation

log = logging.getLogger(__name__)


@dataclass
class Checkpoint:
    scene: str
    min_conf: float = 0.75
    timeout: float = 4.0


@dataclass
class Segment:
    inputs: list[TimedInput]
    checkpoint: Checkpoint | None = None

    @property
    def duration(self) -> float:
        return max((i.start + i.duration for i in self.inputs), default=0.0)


@dataclass
class Routine:
    name: str
    kind: str
    start_scene: str
    end_scene: str | None
    segments: list[Segment]
    saves_game: bool = False
    source: str = "authored"
    description: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return sum(s.duration + (s.checkpoint.timeout * 0.25 if s.checkpoint else 0) for s in self.segments)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "kind": self.kind, "start_scene": self.start_scene, "end_scene": self.end_scene,
            "saves_game": self.saves_game, "source": self.source, "description": self.description, **self.meta,
            "segments": [
                {
                    "inputs": [{"t": round(i.start, 3), "button": i.button.value, "dur": round(i.duration, 3)} for i in s.inputs],
                    **({"checkpoint": {"scene": s.checkpoint.scene, "min_conf": s.checkpoint.min_conf, "timeout": s.checkpoint.timeout}}
                       if s.checkpoint else {}),
                }
                for s in self.segments
            ],
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Routine":
        segs = []
        for s in d.get("segments", []):
            inputs = [TimedInput(float(i["t"]), parse_button(i["button"]), float(i.get("dur", 0.08))) for i in s.get("inputs", [])]
            cp = s.get("checkpoint")
            segs.append(Segment(inputs, Checkpoint(cp["scene"], float(cp.get("min_conf", 0.75)), float(cp.get("timeout", 4.0))) if cp else None))
        kind = d.get("kind", "task")
        if kind not in ("route", "task"):
            raise ValueError(f"Rotina {d.get('name')}: kind inválido {kind}")
        if kind == "route" and not d.get("end_scene"):
            raise ValueError(f"Rotina {d.get('name')}: route exige end_scene")
        known = {"name", "kind", "start_scene", "end_scene", "segments", "saves_game", "source", "description"}
        return Routine(d["name"], kind, d["start_scene"], d.get("end_scene"), segs, bool(d.get("saves_game", False)),
                       d.get("source", "authored"), d.get("description", ""), {k: v for k, v in d.items() if k not in known})

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.name}.yaml"
        with open(path, "w", encoding="utf-8") as fh:
            yaml.safe_dump(self.to_dict(), fh, allow_unicode=True, sort_keys=False)
        return path


class RoutineLibrary:
    def __init__(self, directory: Path):
        self.directory = directory
        self.routines: dict[str, Routine] = {}
        self.errors: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self.routines.clear()
        self.errors.clear()
        if not self.directory.exists():
            return
        for f in sorted(self.directory.rglob("*.yaml")):  # inclui discovered/ (rotas aprendidas sozinho)
            try:
                with open(f, encoding="utf-8") as fh:
                    r = Routine.from_dict(yaml.safe_load(fh) or {})
                self.routines[r.name] = r
            except Exception as exc:
                self.errors[f.name] = str(exc)
                log.error("Rotina inválida %s: %s", f.name, exc)
        log.info("Rotinas carregadas: %d (%d com erro)", len(self.routines), len(self.errors))

    def get(self, name: str | None) -> Routine | None:
        return self.routines.get(name) if name else None

    def routes(self) -> list[Routine]:
        return [r for r in self.routines.values() if r.kind == "route"]


@dataclass
class RoutineResult:
    routine: str
    success: bool
    duration: float
    reason: str = ""
    failed_segment: int | None = None
    final_scene: str | None = None


ObserveFn = Callable[[], Observation | None]


class RoutineRunner:
    """Executa rotinas verificando cada checkpoint e, para rotas, a cena final."""

    def __init__(self, controller: GameController, observe: ObserveFn, poll_s: float = 0.15):
        self.controller = controller
        self.observe = observe
        self.poll_s = poll_s

    def wait_for_scene(self, scene: str, min_conf: float, timeout: float) -> tuple[bool, str | None]:
        end = time.monotonic() + timeout
        last = None
        while True:
            obs = self.observe()
            if obs is not None:
                last = obs.scene
                if obs.scene == scene and obs.scene_confidence >= min_conf:
                    return True, last
            if time.monotonic() >= end:
                return False, last
            self.controller.wait(self.poll_s)

    def run(self, routine: Routine, allow_save: bool = False) -> RoutineResult:
        t0 = time.monotonic()
        if routine.saves_game and not allow_save:
            return RoutineResult(routine.name, False, 0.0, "bloqueada: rotina salva o jogo e safety.allow_save=false")
        try:
            for idx, seg in enumerate(routine.segments):
                self.controller.run_timeline(seg.inputs)
                if seg.checkpoint:
                    ok, seen = self.wait_for_scene(seg.checkpoint.scene, seg.checkpoint.min_conf, seg.checkpoint.timeout)
                    if not ok:
                        return RoutineResult(routine.name, False, time.monotonic() - t0,
                                             f"checkpoint {idx} esperava '{seg.checkpoint.scene}', viu '{seen}'", idx, seen)
            if routine.end_scene:
                ok, seen = self.wait_for_scene(routine.end_scene, 0.7, 5.0)
                if not ok:
                    return RoutineResult(routine.name, False, time.monotonic() - t0,
                                         f"cena final esperada '{routine.end_scene}', viu '{seen}'", len(routine.segments), seen)
                return RoutineResult(routine.name, True, time.monotonic() - t0, "ok", None, seen)
            return RoutineResult(routine.name, True, time.monotonic() - t0, "ok")
        except ActionInterrupted as exc:
            return RoutineResult(routine.name, False, time.monotonic() - t0, f"interrompida: {exc}")
