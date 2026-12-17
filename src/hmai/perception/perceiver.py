"""Agrega todos os detectores em uma Observation com confianças."""
from __future__ import annotations

import logging
import time

import cv2
import numpy as np

from hmai.config import Config
from hmai.core.state import Detection, Observation, Reading
from hmai.perception.detectors import ChangeDetector, DialogDetector, TemplateMatcher, crop_norm, outlined_text_score
from hmai.perception.ocr import OcrEngine, parse_clock, parse_date, parse_money
from hmai.perception.signature import SignatureLibrary

log = logging.getLogger(__name__)


def resize_to_width(img: np.ndarray, width: int) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= width:
        return img
    return cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)


class Perceiver:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        tdir = cfg.path("perception.templates_dir")
        self.scenes = SignatureLibrary(tdir / "scenes")
        self.dialog_lib = SignatureLibrary(tdir / "dialog")
        dcfg = cfg.get("perception.dialog")
        self.dialog = DialogDetector(dcfg["roi"], self.dialog_lib, dcfg.get("heuristic", True), dcfg.get("learned_threshold", 0.85))
        self.templates = TemplateMatcher(tdir / "objects", threshold=0.7)
        ocfg = cfg.get("perception.ocr")
        self.ocr = OcrEngine(ocfg.get("enabled", True), ocfg.get("tesseract_cmd"), ocfg.get("lang", "eng"))
        self.change = ChangeDetector()
        self.width = int(cfg.get("capture.perception_width", 640))
        self.scene_threshold = float(cfg.get("perception.scene_threshold"))
        self.scene_margin = float(cfg.get("perception.scene_margin"))
        self.black_threshold = float(cfg.get("perception.black_threshold"))
        self.hud_cfg = cfg.get("perception.hud")
        self._last_hud = 0.0
        self._hud_cache: dict[str, Reading] = {}
        self._last_roi: np.ndarray | None = None
        self._text_wait = 0
        self.save_keywords = [k.lower() for k in cfg.get("safety.save_keywords", [])]
        log.info("OCR: %s", self.ocr.reason if self.ocr.available else f"indisponível ({self.ocr.reason})")

    def prepare(self, frame: np.ndarray) -> np.ndarray:
        return resize_to_width(frame, self.width)

    def classify_scene(self, frame: np.ndarray) -> tuple[str, float, list[tuple[str, float]]]:
        return self.scenes.classify(self.prepare(frame), self.scene_threshold, self.scene_margin)

    def _read_hud(self, frame: np.ndarray) -> dict[str, Reading]:
        if not self.ocr.available:
            return {}
        now = time.monotonic()
        if now - self._last_hud < float(self.hud_cfg.get("interval_s", 2.0)):
            return self._hud_cache
        self._last_hud = now
        out: dict[str, Reading] = {}
        if self.hud_cfg.get("clock_roi"):
            text, conf = self.ocr.read(crop_norm(frame, self.hud_cfg["clock_roi"])[0], whitelist="0123456789:APMapm ")
            minutes = parse_clock(text)
            if minutes is not None:
                out["time_minutes"] = Reading(minutes, conf, "ocr")
        if self.hud_cfg.get("money_roi"):
            text, conf = self.ocr.read(crop_norm(frame, self.hud_cfg["money_roi"])[0], whitelist="0123456789,G ")
            money = parse_money(text)
            if money is not None:
                out["money"] = Reading(money, conf, "ocr")
        if self.hud_cfg.get("date_roi"):
            text, conf = self.ocr.read(crop_norm(frame, self.hud_cfg["date_roi"])[0])
            season, day = parse_date(text)
            if season:
                out["season"] = Reading(season, conf, "ocr")
            if day:
                out["day"] = Reading(day, conf * 0.9, "ocr")
        self._hud_cache = out
        return out

    def perceive(self, raw: np.ndarray) -> Observation:
        frame = self.prepare(raw)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = float(gray.mean())
        is_black = brightness < self.black_threshold
        change = self.change.update(frame)
        if is_black:
            return Observation(time.time(), (frame.shape[1], frame.shape[0]), "unknown", 1.0, [], True, brightness,
                               False, 0.0, False, None, [], {}, change)
        scene, sconf, cands = self.scenes.classify(frame, self.scene_threshold, self.scene_margin)
        dialog, dconf = self.dialog.detect(frame)
        detections: list[Detection] = self.templates.match(frame)
        has_choice = any(d.label == "choice_cursor" for d in detections)
        # No AWL o diálogo não tem caixa; a seta verde de "continuar" é o sinal mais confiável (template real).
        arrow = max((d.confidence for d in detections if d.label == "dialog_next"), default=0.0)
        if arrow > 0:
            dialog, dconf = True, max(dconf if dialog else 0.0, arrow)
        text, tconf_v = outlined_text_score(frame, self.cfg.get("perception.dialog.roi"))
        if text and not dialog:
            dialog, dconf = True, tconf_v
        # Texto parado na tela sem a seta de "continuar" → provável pergunta aguardando escolha
        roi_thumb = self.change.thumb(crop_norm(frame, self.cfg.get("perception.dialog.roi"))[0])
        static = self._last_roi is not None and ChangeDetector.diff(self._last_roi, roi_thumb) < 0.01
        self._last_roi = roi_thumb
        self._text_wait = self._text_wait + 1 if (text and arrow == 0 and static) else 0
        if self._text_wait >= 4:
            has_choice = True
        dialog_text = None
        if dialog and self.ocr.available:
            text, tconf = self.ocr.read(crop_norm(frame, self.cfg.get("perception.dialog.roi"))[0], psm=6)
            if tconf > 0.4:
                dialog_text = text
        return Observation(
            timestamp=time.time(), frame_size=(frame.shape[1], frame.shape[0]), scene=scene, scene_confidence=sconf,
            scene_candidates=cands, is_black=False, brightness=brightness, dialog=dialog, dialog_confidence=dconf,
            has_choice=has_choice, dialog_text=dialog_text, detections=detections,
            hud=self._read_hud(frame), change=change,
        )

    def mentions_save(self, text: str | None) -> bool:
        t = (text or "").lower()
        return any(k in t for k in self.save_keywords)
