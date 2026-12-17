"""Diagnóstico do ambiente. Não envia nada ao jogo, exceto com --test-input.

    python tools/diagnose.py
    python tools/diagnose.py --test-input start   # foca o PCSX2, aperta Start uma vez e mede se a tela mudou

Use --test-input com o jogo num ponto seguro (ex.: andando na fazenda). Start deve abrir/fechar um menu.
"""
from __future__ import annotations

import argparse
import sys
import time

import _bootstrap  # noqa: F401
import cv2

from _bootstrap import ROOT
from hmai.capture.screen import WindowCapture
from hmai.capture.window import WindowLocator, enumerate_windows
from hmai.config import load_config
from hmai.controller.input_reader import XInputReader, find_pcsx2_ini, load_pcsx2_pad_bindings
from hmai.intelligence.ollama_client import OllamaClient
from hmai.navigation.routines import RoutineLibrary
from hmai.perception.detectors import ChangeDetector
from hmai.perception.perceiver import Perceiver
from hmai.utils.win32 import set_dpi_aware


def line(ok: bool | None, text: str) -> None:
    mark = {True: "[OK]  ", False: "[FALHA]", None: "[INFO]"}[ok]
    print(f"{mark} {text}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-input", metavar="BOTAO", help="botão PS2 a testar (ex.: start, cross)")
    args = ap.parse_args()
    set_dpi_aware()
    cfg = load_config()

    locator = WindowLocator(cfg.get("window.title_patterns"), cfg.get("window.exclude_patterns"),
                            cfg.get("window.process_name_contains"))
    info = locator.find()
    if info:
        line(True, f"Janela: '{info.title}' ({info.process}) {info.width}x{info.height} em ({info.left},{info.top})")
    else:
        line(False, "Janela do PCSX2 não encontrada. Janelas visíveis com 'pcsx2'/'harvest' no título:")
        for _, t in enumerate_windows():
            if "pcsx2" in t.lower() or "harvest" in t.lower():
                print("        -", t)

    cap = WindowCapture(locator, cfg.get("capture.backend"), True)
    frame = cap.grab() if info else None
    if frame is not None:
        path = ROOT / "data" / "samples" / f"diagnose_{int(time.time())}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), frame)
        line(True, f"Captura via {cap.backend}: {frame.shape[1]}x{frame.shape[0]}, brilho {frame.mean():.0f} → {path}")
        if frame.mean() < 3:
            line(False, "Captura totalmente preta: tente capture.backend: pil, ou desative o modo exclusivo/tela cheia")
    elif info:
        line(False, "Falha na captura")

    p = Perceiver(cfg)
    line(p.ocr.available or None, f"OCR: {p.ocr.reason}")
    line(None, f"Cenas rotuladas: {p.scenes.label_names() or 'nenhuma'} ({len(p.scenes.labels)} exemplos)")
    line(None, f"Exemplos de diálogo: {p.dialog_lib.label_names() or 'nenhum (heurística, confiança ≤ 0.6)'}")
    if frame is not None and not p.scenes.empty:
        obs = p.perceive(frame)
        line(None, f"Agora: cena={obs.scene} ({obs.scene_confidence:.2f}) diálogo={obs.dialog} ({obs.dialog_confidence:.2f})")

    lib = RoutineLibrary(cfg.path("routines.dir"))
    line(None, f"Rotinas: {sorted(lib.routines) or 'nenhuma'}; erros: {lib.errors or 'nenhum'}")

    ini = find_pcsx2_ini()
    xi = XInputReader(load_pcsx2_pad_bindings(ini))
    line(xi.available or None, f"XInput: {'disponível' if xi.available else 'indisponível'}; PCSX2.ini: {ini or 'não encontrado'}")

    if cfg.get("ollama.enabled"):
        ok, msg = OllamaClient(cfg.get("ollama.url"), cfg.get("ollama.model")).available()
        line(ok, f"Ollama: {msg}")
    else:
        line(None, "Ollama: desativado (opcional)")

    if args.test_input:
        if not info or frame is None:
            line(False, "Teste de entrada exige janela e captura funcionando")
            return 1
        from hmai.controller.backends import create_backend

        backend = create_backend(cfg.get("controller.backend"), cfg.get("controller.keymap"))
        print("Teste em 3 s: não mexa no teclado/controle…")
        time.sleep(3)
        if not locator.focus():
            line(False, "Não consegui focar o PCSX2 (clique na janela do jogo e repita)")
            return 1
        time.sleep(0.3)
        cd = ChangeDetector()
        before_frame = cap.grab()
        before = cd.thumb(before_frame)
        from hmai.controller.buttons import parse_button

        btn = parse_button(args.test_input)
        backend.press(btn)
        time.sleep(0.1)
        backend.release(btn)
        time.sleep(0.8)
        after_frame = cap.grab()
        from hmai.perception.detectors import region_change

        # tela inteira OU região de diálogo (uma frase nova muda <1% da tela inteira)
        diff = max(cd.diff(before, cd.thumb(after_frame)),
                   region_change(before_frame, after_frame, cfg.get("perception.dialog.roi")))
        cv2.imwrite(str(ROOT / "data" / "samples" / f"diagnose_after_{btn.value}.png"), after_frame)
        verdict = diff > 0.03
        line(verdict, f"Diferença na tela após '{btn.value}': {diff:.3f} "
                      f"({'a entrada aparentemente chegou ao jogo' if verdict else 'nenhuma mudança: verifique o perfil de teclado no PCSX2'})")
        if verdict:
            print("        Aperte o mesmo botão no seu controle para desfazer (ex.: fechar o menu).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
