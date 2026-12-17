"""OCR (Tesseract opcional) e parsers do HUD. Sem Tesseract, o OCR fica desativado e o agente usa estimativas."""
from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path

import cv2
import numpy as np

from hmai.core.state import SEASONS

log = logging.getLogger(__name__)

COMMON_TESSERACT_PATHS = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
]


class OcrEngine:
    def __init__(self, enabled: bool = True, tesseract_cmd: str | None = None, lang: str = "eng"):
        self.lang = lang
        self.available = False
        self.reason = "desativado"
        if not enabled:
            return
        try:
            import pytesseract  # type: ignore
        except ImportError:
            self.reason = "pytesseract não instalado"
            return
        cmd = tesseract_cmd or shutil.which("tesseract")
        if not cmd:
            cmd = next((str(p) for p in COMMON_TESSERACT_PATHS if p.exists()), None)
        if not cmd:
            self.reason = "binário tesseract não encontrado"
            return
        pytesseract.pytesseract.tesseract_cmd = cmd
        try:
            pytesseract.get_tesseract_version()
        except Exception as exc:
            self.reason = f"tesseract falhou: {exc}"
            return
        self._pt = pytesseract
        self.available = True
        self.reason = cmd

    @staticmethod
    def preprocess(img: np.ndarray, scale: float = 3.0) -> np.ndarray:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        if bw.mean() < 127:  # texto claro em fundo escuro → inverte
            bw = 255 - bw
        return bw

    def read(self, img: np.ndarray, psm: int = 7, whitelist: str | None = None) -> tuple[str, float]:
        if not self.available:
            return "", 0.0
        cfg = f"--psm {psm}"
        if whitelist:
            cfg += f" -c tessedit_char_whitelist={whitelist}"
        try:
            data = self._pt.image_to_data(self.preprocess(img), lang=self.lang, config=cfg, output_type=self._pt.Output.DICT)
        except Exception as exc:
            log.debug("OCR falhou: %s", exc)
            return "", 0.0
        words, confs = [], []
        for text, conf in zip(data["text"], data["conf"]):
            c = float(conf)
            if text.strip() and c >= 0:
                words.append(text.strip())
                confs.append(c / 100.0)
        return " ".join(words), (float(np.mean(confs)) if confs else 0.0)


_CLOCK = re.compile(r"(\d{1,2})\s*[:.]\s*(\d{2})\s*([AaPp][Mm])?")
_DIGITS = re.compile(r"\d[\d,.]*")


def parse_clock(text: str) -> int | None:
    """'6:30 AM' → 390; '18:05' → 1085. Retorna minutos desde 00:00."""
    m = _CLOCK.search(text or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    ampm = (m.group(3) or "").lower()
    if mi > 59 or h > 23:
        return None
    if ampm:
        if h < 1 or h > 12:
            return None
        h = (0 if h == 12 else h) + (12 if ampm == "pm" else 0)
    return h * 60 + mi


def parse_money(text: str) -> int | None:
    m = _DIGITS.search(text or "")
    if not m:
        return None
    digits = re.sub(r"[^\d]", "", m.group(0))
    return int(digits) if digits else None


_SEASON_WORDS = {
    "spring": "spring", "spr": "spring", "primavera": "spring",
    "summer": "summer", "sum": "summer", "verao": "summer", "verão": "summer",
    "autumn": "autumn", "fall": "autumn", "aut": "autumn", "outono": "autumn",
    "winter": "winter", "win": "winter", "inverno": "winter",
}


def parse_date(text: str) -> tuple[str | None, int | None]:
    t = (text or "").lower()
    season = None
    for word, canon in _SEASON_WORDS.items():
        if re.search(rf"\b{word}\b", t):
            season = canon
            break
    m = re.search(r"\b(\d{1,2})\b", t)
    day = int(m.group(1)) if m else None
    if season not in SEASONS:
        season = None
    return season, day
