"""Assinaturas visuais compactas + biblioteca kNN de exemplos rotulados (aprendida por demonstração)."""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

HIST_BINS = (12, 4, 4)
THUMB = (16, 12)
W_HIST, W_THUMB = 0.6, 0.4


def signature(img_bgr: np.ndarray) -> np.ndarray:
    """Vetor unitário: histograma HSV (raiz quadrada → similaridade tipo Bhattacharyya) + miniatura normalizada."""
    small = cv2.resize(img_bgr, (64, 48), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, list(HIST_BINS), [0, 180, 0, 256, 0, 256]).flatten()
    hist = np.sqrt(hist / (hist.sum() + 1e-9))
    gray = cv2.resize(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), THUMB, interpolation=cv2.INTER_AREA).astype(np.float32).flatten()
    std = gray.std()
    gray = (gray - gray.mean()) / (std + 1e-6) if std > 2.0 else np.zeros_like(gray)
    gray /= np.sqrt(len(gray))
    sig = np.concatenate([hist * np.sqrt(W_HIST), gray * np.sqrt(W_THUMB)]).astype(np.float32)
    return sig / (np.linalg.norm(sig) + 1e-9)


_SAFE = re.compile(r"[^a-z0-9_\-]")


def safe_label(label: str) -> str:
    out = _SAFE.sub("_", label.strip().lower())
    if not out:
        raise ValueError("Rótulo vazio")
    return out


class SignatureLibrary:
    """Exemplos em <dir>/<rótulo>/*.png. Classifica pelo vizinho mais próximo por rótulo."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.labels: list[str] = []
        self.matrix = np.zeros((0, 1), dtype=np.float32)
        self.reload()

    def reload(self) -> None:
        sigs, labels = [], []
        if self.directory.exists():
            for sub in sorted(p for p in self.directory.iterdir() if p.is_dir()):
                for f in sorted(sub.glob("*.png")):
                    img = cv2.imread(str(f))
                    if img is None:
                        continue
                    sigs.append(signature(img))
                    labels.append(sub.name)
        self.labels = labels
        self.matrix = np.stack(sigs) if sigs else np.zeros((0, 1), dtype=np.float32)
        log.info("Biblioteca %s: %d exemplos, %d rótulos", self.directory.name, len(labels), len(set(labels)))

    @property
    def empty(self) -> bool:
        return not self.labels

    def label_names(self) -> list[str]:
        return sorted(set(self.labels))

    def add(self, label: str, img_bgr: np.ndarray) -> Path:
        label = safe_label(label)
        folder = self.directory / label
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{int(time.time() * 1000)}.png"
        cv2.imwrite(str(path), img_bgr)
        sig = signature(img_bgr)[None, :]
        self.matrix = sig if self.empty else np.vstack([self.matrix, sig])
        self.labels.append(label)
        return path

    def rank(self, img_bgr: np.ndarray) -> list[tuple[str, float]]:
        """Similaridade máxima por rótulo, em ordem decrescente."""
        if self.empty:
            return []
        sims = self.matrix @ signature(img_bgr)
        best: dict[str, float] = {}
        for label, s in zip(self.labels, sims):
            if s > best.get(label, -1.0):
                best[label] = float(s)
        return sorted(best.items(), key=lambda kv: kv[1], reverse=True)

    def classify(self, img_bgr: np.ndarray, threshold: float, margin: float) -> tuple[str, float, list[tuple[str, float]]]:
        ranked = self.rank(img_bgr)
        if not ranked:
            return "unknown", 0.0, []
        label, sim = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else -1.0
        conf = max(0.0, sim)
        if sim < threshold:
            return "unknown", conf, ranked[:5]
        if sim - second < margin:  # ambíguo entre dois locais: não confiar
            return "unknown", conf * 0.5, ranked[:5]
        return label, conf, ranked[:5]
