"""Descoberta autônoma de lugares.

Ideia: transições (tela preta) separam a experiência em "estadas". Cada estada pertence a um lugar.
Ao chegar, os primeiros quadros são comparados com os lugares conhecidos; se nenhum casar, nasce um lugar novo
(lugar_001, lugar_002…). Durante a estada, quadros variados são adicionados como exemplos, para o
reconhecimento cobrir o lugar todo. Sem nenhum rótulo humano.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import numpy as np

from hmai.core.state import Observation
from hmai.memory.database import Memory
from hmai.perception.signature import SignatureLibrary

log = logging.getLogger(__name__)


@dataclass
class Arrival:
    place: str
    entered_from: str | None
    new: bool
    confidence: float


class PlaceTracker:
    def __init__(self, library: SignatureLibrary, memory: Memory, join_threshold: float = 0.86, settle_frames: int = 3,
                 sample_interval_s: float = 1.5, max_samples: int = 40, enrich_below: float = 0.95,
                 soft_split_frames: int = 12, soft_split_below: float = 0.55, prefix: str = "lugar"):
        self.lib = library
        self.memory = memory
        self.join_threshold = join_threshold
        self.settle_frames = settle_frames
        self.sample_interval_s = sample_interval_s
        self.max_samples = max_samples
        self.enrich_below = enrich_below
        self.soft_split_frames = soft_split_frames
        self.soft_split_below = soft_split_below
        self.prefix = prefix
        self.current: str | None = None
        self.entered_from: str | None = None
        self.previous: str | None = None
        self.confidence = 0.0
        self._pending: list[np.ndarray] = []
        self._last_sample = 0.0
        self._far_streak = 0
        self.transitions = 0
        self.last_arrival: Arrival | None = None

    def _next_label(self) -> str:
        existing = set(self.lib.label_names())
        i = 1
        while f"{self.prefix}_{i:03d}" in existing:
            i += 1
        return f"{self.prefix}_{i:03d}"

    def _samples_of(self, label: str) -> int:
        return sum(1 for l in self.lib.labels if l == label)

    def _sim_to(self, label: str, frame: np.ndarray) -> float:
        return dict(self.lib.rank(frame)).get(label, 0.0)

    def leave(self) -> None:
        if self.current:
            self.previous = self.current
            self.transitions += 1
        self.current = None
        self._pending.clear()
        self._far_streak = 0

    def update(self, obs: Observation, frame: np.ndarray) -> Arrival | None:
        """`frame` já reduzido para a resolução de percepção."""
        if obs.is_black:
            self.leave()
            return None
        if obs.dialog:  # texto sobreposto atrapalha a assinatura do lugar
            return None
        if self.current is None:
            self._pending.append(frame)
            if len(self._pending) < self.settle_frames:
                return None
            return self._settle()
        sim = self._sim_to(self.current, frame)
        self.confidence = sim
        # Mudança de lugar sem tela preta (ex.: áreas externas contínuas): divergência sustentada
        if sim < self.soft_split_below:
            self._far_streak += 1
            if self._far_streak >= self.soft_split_frames:
                log.info("Divergência sustentada em %s: tratando como novo trecho", self.current)
                self.leave()
                self._pending.append(frame)
            return None
        self._far_streak = 0
        now = time.monotonic()
        if (now - self._last_sample > self.sample_interval_s and sim < self.enrich_below
                and self._samples_of(self.current) < self.max_samples):
            self.lib.add(self.current, frame)
            self._last_sample = now
        return None

    def _settle(self) -> Arrival:
        votes: dict[str, list[float]] = {}
        for f in self._pending:
            for label, s in self.lib.rank(f)[:3]:
                votes.setdefault(label, []).append(s)
        best, best_sim = None, 0.0
        for label, sims in votes.items():
            avg = sum(sims) / len(self._pending)  # ausente em algum quadro conta como 0
            if avg > best_sim:
                best, best_sim = label, avg
        new = best is None or best_sim < self.join_threshold
        if new:
            best = self._next_label()
            for f in self._pending:
                self.lib.add(best, f)
            best_sim = 1.0
            self.memory.add_place(best)
            log.info("Lugar novo descoberto: %s", best)
        self.current, self.confidence = best, best_sim
        self.entered_from = self.previous
        self.memory.visit_place(best)
        self._pending.clear()
        self._last_sample = time.monotonic()
        self.last_arrival = Arrival(best, self.entered_from, new, best_sim)
        return self.last_arrival
