from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from hmai.config import load_config

REPO = Path(__file__).resolve().parents[1]


def make_scene(kind: str, seed: int = 0, size=(640, 480)) -> np.ndarray:
    """Imagens sintéticas distintas por 'local', com ruído e pequeno deslocamento por seed."""
    rng = np.random.default_rng(seed)
    w, h = size
    img = np.zeros((h, w, 3), np.uint8)
    shift = int(rng.integers(-15, 15))
    if kind == "farm":
        img[: h // 3 + shift] = (230, 180, 90)          # céu (BGR)
        img[h // 3 + shift:] = (60, 170, 70)            # grama
        cv2.rectangle(img, (400 + shift, 150), (560 + shift, 300), (40, 60, 150), -1)  # celeiro
    elif kind == "barn":
        img[:] = (40, 70, 110)                           # madeira
        for x in range(0, w, 60):
            cv2.line(img, (x + shift, 0), (x + shift, h), (25, 45, 75), 6)
        cv2.rectangle(img, (200, 300 + shift), (440, 420 + shift), (120, 200, 230), -1)  # feno
    elif kind == "house":
        img[:] = (170, 200, 220)
        cv2.rectangle(img, (60, 60 + shift), (260, 260 + shift), (60, 40, 140), -1)
        cv2.circle(img, (470, 300 + shift), 80, (30, 100, 30), -1)
    else:
        img[:] = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
    noise = rng.normal(0, 6, img.shape)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def add_dialog(img: np.ndarray, text: str = "Good morning! The weather is nice.") -> np.ndarray:
    out = img.copy()
    h, w = out.shape[:2]
    x1, y1, x2, y2 = int(w * 0.06), int(h * 0.68), int(w * 0.94), int(h * 0.95)
    cv2.rectangle(out, (x1, y1), (x2, y2), (40, 30, 20), -1)
    cv2.rectangle(out, (x1, y1), (x2, y2), (240, 240, 240), 3)
    cv2.putText(out, text, (x1 + 15, y1 + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    cv2.putText(out, "Let's work hard today, okay?", (x1 + 15, y1 + 80), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    return out


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    shutil.copytree(REPO / "data" / "knowledge", root / "data" / "knowledge")
    for d in ("routines", "templates/scenes", "templates/objects", "templates/dialog", "database"):
        (root / "data" / d).mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture
def cfg(project: Path):
    c = load_config(path=project / "config.yaml", root=project,
                    overrides={"perception": {"ocr": {"enabled": False}}, "controller": {"backend": "null"},
                               "agent": {"loop_interval_s": 0.01, "unknown_scene_reobserve_s": 0.01},
                               "ollama": {"vision_enabled": False}})  # testes nunca usam o LLM real
    return c


def teach_scenes(scene_dir: Path, kinds=("farm", "barn", "house"), n: int = 4) -> None:
    for kind in kinds:
        d = scene_dir / kind
        d.mkdir(parents=True, exist_ok=True)
        for i in range(n):
            cv2.imwrite(str(d / f"{i}.png"), make_scene(kind, seed=100 + i))
