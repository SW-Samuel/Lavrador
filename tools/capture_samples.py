"""Salva capturas periódicas do PCSX2 em data/samples/<pasta> (para testes offline com main.py --source).

    python tools/capture_samples.py --count 100 --interval 1.0 --out sessao1
"""
from __future__ import annotations

import argparse
import sys
import time

import _bootstrap  # noqa: F401
import cv2

from _bootstrap import ROOT
from hmai.capture.screen import WindowCapture
from hmai.capture.window import WindowLocator
from hmai.config import load_config
from hmai.utils.win32 import set_dpi_aware


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=60)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--out", default=time.strftime("%Y%m%d-%H%M%S"))
    args = ap.parse_args()
    set_dpi_aware()
    cfg = load_config()
    cap = WindowCapture(WindowLocator(cfg.get("window.title_patterns"), cfg.get("window.exclude_patterns"),
                                      cfg.get("window.process_name_contains")), cfg.get("capture.backend"), True)
    out = ROOT / "data" / "samples" / args.out
    out.mkdir(parents=True, exist_ok=True)
    saved = 0
    for i in range(args.count):
        frame = cap.grab()
        if frame is not None:
            cv2.imwrite(str(out / f"{i:05d}.png"), frame)
            saved += 1
        time.sleep(args.interval)
    print(f"{saved} capturas em {out}")
    return 0 if saved else 1


if __name__ == "__main__":
    sys.exit(main())
