"""Detectores: diálogo, templates de objetos, mudança entre quadros."""
from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

from hmai.core.state import Detection
from hmai.perception.signature import SignatureLibrary

log = logging.getLogger(__name__)


def crop_norm(img: np.ndarray, roi: list[float] | tuple[float, ...]) -> tuple[np.ndarray, tuple[int, int]]:
    h, w = img.shape[:2]
    x1, y1, x2, y2 = roi
    px1, py1 = int(x1 * w), int(y1 * h)
    px2, py2 = max(px1 + 1, int(x2 * w)), max(py1 + 1, int(y2 * h))
    return img[py1:py2, px1:px2], (px1, py1)


class DialogDetector:
    """Duas estratégias:
    1. Aprendida: exemplos de <templates>/dialog/{dialog,no_dialog}/ (recortes da ROI) → confiança alta.
    2. Heurística genérica (sem exemplos): borda horizontal longa + componentes tipo texto. Confiança máx 0.6.
    """

    HEURISTIC_MAX_CONF = 0.6

    def __init__(self, roi: list[float], library: SignatureLibrary | None, use_heuristic: bool = True,
                 learned_threshold: float = 0.85):
        self.roi = roi
        self.library = library
        self.use_heuristic = use_heuristic
        self.learned_threshold = learned_threshold

    def _learned(self, crop: np.ndarray) -> tuple[bool, float] | None:
        if not self.library or self.library.empty:
            return None
        names = set(self.library.label_names())
        if not {"dialog", "no_dialog"} <= names:
            return None
        ranked = dict(self.library.rank(crop))
        d, n = ranked.get("dialog", 0.0), ranked.get("no_dialog", 0.0)
        if max(d, n) < self.learned_threshold:
            return None
        present = d > n
        conf = min(1.0, max(d, n)) * min(1.0, 0.5 + abs(d - n) * 10)
        return present, conf

    @staticmethod
    def heuristic_score(crop: np.ndarray) -> float:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        if h < 10 or w < 30:
            return 0.0
        edges = cv2.Canny(gray, 60, 160)
        # Borda horizontal longa (moldura da caixa de texto)
        rows = edges.sum(axis=1) / 255.0 / w
        border = float(np.clip(rows.max() / 0.6, 0, 1))
        # Componentes pequenos e numerosos = caracteres
        _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        n, _, stats, _ = cv2.connectedComponentsWithStats(bw)
        small = sum(1 for i in range(1, n) if 2 <= stats[i, cv2.CC_STAT_HEIGHT] <= h * 0.25
                    and stats[i, cv2.CC_STAT_WIDTH] <= w * 0.08 and stats[i, cv2.CC_STAT_AREA] >= 4)
        text = float(np.clip(small / 25.0, 0, 1))
        # Painel: a maior parte da caixa tem cor próxima da mediana (fundo uniforme); texturas do cenário não.
        med = np.median(crop.reshape(-1, 3), axis=0)
        uniform = float((np.abs(crop.astype(np.int16) - med).max(axis=2) < 30).mean())
        edge_density = float(edges.mean() / 255.0)
        if border > 0.4 and text > 0.3 and uniform > 0.5 and edge_density < 0.2:
            return 0.4 * border + 0.3 * text + 0.3 * uniform
        return 0.3 * min(border, text, uniform)

    def detect(self, frame: np.ndarray) -> tuple[bool, float]:
        crop, _ = crop_norm(frame, self.roi)
        learned = self._learned(crop)
        if learned is not None:
            return learned
        if not self.use_heuristic:
            return False, 0.0
        score = self.heuristic_score(crop)
        present = score >= 0.5
        conf = (score if present else 1 - score) * self.HEURISTIC_MAX_CONF
        return present, conf


def outlined_text_score(frame: np.ndarray, roi: list[float]) -> tuple[bool, float]:
    """Texto do AWL: branco com contorno escuro, sem caixa. Calibrado numa captura real do jogo
    (≈0,015 de pixels brancos contornados com ~96% contornados; cenários sintéticos ≈0; neve ≈0,57)."""
    crop, _ = crop_norm(frame, roi)
    white = np.all(crop > 220, axis=2).astype(np.uint8)
    wfrac = float(white.mean())
    if wfrac == 0:
        return False, 0.0
    dark = (cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) < 70).astype(np.uint8)
    outlined = white & cv2.dilate(dark, np.ones((5, 5), np.uint8))
    ofrac = float(outlined.mean())
    ratio = ofrac / wfrac
    present = 0.004 <= ofrac <= 0.08 and wfrac < 0.12 and ratio > 0.8
    conf = 0.7 * min(1.0, ratio) if present else 0.0
    return present, conf


def region_change(a: np.ndarray, b: np.ndarray, roi: list[float]) -> float:
    """Quanto a região mudou: máximo entre a diferença de miniatura e a troca da máscara de texto
    branco (XOR/união). Uma frase nova numa linha só muda <4% da miniatura (medido no jogo real:
    0,036), mas troca ~todos os pixels de texto."""
    ca, cb = crop_norm(a, roi)[0], crop_norm(b, roi)[0]
    cd = ChangeDetector()
    thumb = ChangeDetector.diff(cd.thumb(ca), cd.thumb(cb))
    if ca.shape != cb.shape:
        return thumb
    wa, wb = np.all(ca > 220, axis=2), np.all(cb > 220, axis=2)
    union = int((wa | wb).sum())
    if union < 0.002 * wa.size:
        return thumb
    return max(thumb, float((wa ^ wb).sum()) / union)


class TemplateMatcher:
    """Busca templates PNG de <templates>/objects/<rótulo>[__qualquer].png em múltiplas escalas."""

    def __init__(self, directory: Path, threshold: float = 0.8, scales: tuple[float, ...] = (0.85, 1.0, 1.15)):
        self.threshold = threshold
        self.scales = scales
        self.templates: list[tuple[str, np.ndarray]] = []
        if directory.exists():
            for f in sorted(directory.glob("*.png")):
                img = cv2.imread(str(f))
                if img is not None:
                    self.templates.append((f.stem.split("__")[0], img))
        log.info("Templates de objetos: %d", len(self.templates))

    def match(self, frame: np.ndarray, labels: set[str] | None = None, region: tuple[int, int, int, int] | None = None) -> list[Detection]:
        out: list[Detection] = []
        ox, oy = 0, 0
        search = frame
        if region:
            x1, y1, x2, y2 = region
            search, ox, oy = frame[y1:y2, x1:x2], x1, y1
        for label, tpl in self.templates:
            if labels and label not in labels:
                continue
            best = (0.0, None)
            for s in self.scales:
                t = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s != 1.0 else tpl
                if t.shape[0] > search.shape[0] or t.shape[1] > search.shape[1]:
                    continue
                res = cv2.matchTemplate(search, t, cv2.TM_CCOEFF_NORMED)
                _, mx, _, loc = cv2.minMaxLoc(res)
                if mx > best[0]:
                    best = (mx, (loc[0] + ox, loc[1] + oy, loc[0] + ox + t.shape[1], loc[1] + oy + t.shape[0]))
            if best[0] >= self.threshold:
                out.append(Detection(label, float(best[0]), best[1]))
        return out


class ChangeDetector:
    def __init__(self, size: tuple[int, int] = (80, 60)):
        self.size = size
        self.prev: np.ndarray | None = None

    def thumb(self, frame: np.ndarray) -> np.ndarray:
        return cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), self.size, interpolation=cv2.INTER_AREA).astype(np.float32)

    @staticmethod
    def diff(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.clip(np.abs(a - b).mean() / 64.0, 0.0, 1.0))

    def update(self, frame: np.ndarray) -> float:
        t = self.thumb(frame)
        d = 1.0 if self.prev is None else self.diff(self.prev, t)
        self.prev = t
        return d
