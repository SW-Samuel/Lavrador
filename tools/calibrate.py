"""Calibra regiões do HUD (relógio, data, dinheiro) e da caixa de diálogo na captura atual.

    python tools/calibrate.py

Para cada região, arraste um retângulo e pressione ENTER (ou C/ESC para pular).
Grava data/calibration.yaml (sobrescreve apenas as chaves calibradas) e testa o OCR nas regiões.
"""
from __future__ import annotations

import sys

import _bootstrap  # noqa: F401
import cv2
import yaml

from _bootstrap import ROOT
from hmai.capture.screen import WindowCapture
from hmai.capture.window import WindowLocator
from hmai.config import deep_merge, load_config
from hmai.perception.detectors import crop_norm
from hmai.perception.ocr import OcrEngine, parse_clock, parse_date, parse_money
from hmai.utils.win32 import set_dpi_aware

REGIONS = [("clock_roi", "Relógio (hora)"), ("date_roi", "Data (estação/dia)"), ("money_roi", "Dinheiro"),
           ("dialog_roi", "Caixa de diálogo (abra um diálogo antes, se possível)")]


def main() -> int:
    set_dpi_aware()
    cfg = load_config()
    loc = WindowLocator(cfg.get("window.title_patterns"), cfg.get("window.exclude_patterns"), cfg.get("window.process_name_contains"))
    frame = WindowCapture(loc, cfg.get("capture.backend"), True).grab()
    if frame is None:
        print("PCSX2 não encontrado. Rode tools/diagnose.py.")
        return 1
    h, w = frame.shape[:2]
    result: dict = {"perception": {"hud": {}, "dialog": {}}}
    ocr = OcrEngine(True, cfg.get("perception.ocr.tesseract_cmd"))
    for key, title in REGIONS:
        x, y, rw, rh = cv2.selectROI(f"HMAI calibrar: {title}", frame, showCrosshair=True)
        cv2.destroyAllWindows()
        if rw == 0 or rh == 0:
            print(f"- {title}: pulado")
            continue
        roi = [round(x / w, 4), round(y / h, 4), round((x + rw) / w, 4), round((y + rh) / h, 4)]
        if key == "dialog_roi":
            result["perception"]["dialog"]["roi"] = roi
        else:
            result["perception"]["hud"][key] = roi
        msg = ""
        if ocr.available and key != "dialog_roi":
            text, conf = ocr.read(crop_norm(frame, roi)[0])
            parsed = {"clock_roi": parse_clock, "money_roi": parse_money, "date_roi": parse_date}[key](text)
            msg = f" OCR='{text}' conf={conf:.2f} → {parsed}"
        print(f"- {title}: {roi}{msg}")
    path = ROOT / "data" / "calibration.yaml"
    old = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(yaml.safe_dump(deep_merge(old or {}, result), allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Salvo em {path}")
    if not ocr.available:
        print(f"OCR indisponível ({ocr.reason}); as regiões serão usadas quando o Tesseract for instalado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
