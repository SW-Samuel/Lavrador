"""Grava uma rotina por demonstração: você joga, o gravador registra botões e checkpoints visuais.

Exemplo (rota da casa até o estábulo, passando pela fazenda):
    python tools/record_routine.py --name house_to_barn --kind route --start-scene house --checkpoints farm --end-scene barn

Exemplo (tarefa no local):
    python tools/record_routine.py --name care_cow --kind task --start-scene barn

Durante a gravação (teclas globais):
    F6  começar a gravar (posicione o personagem no início antes)
    F9  checkpoint: registra a cena atual (usa o próximo rótulo de --checkpoints e salva a captura como exemplo)
    F10 finalizar e salvar
    F8  cancelar

Funciona com teclado (perfil HMAI no PCSX2) e com controle XInput (lido conforme o seu PCSX2.ini).
Dica: faça checkpoints logo após atravessar portas/transições; é onde a verificação é mais confiável.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

import _bootstrap  # noqa: F401

from hmai.capture.screen import WindowCapture
from hmai.capture.window import WindowLocator
from hmai.config import load_config
from hmai.controller.input_reader import (HotkeyListener, HumanInputPoller, XInputReader, find_pcsx2_ini,
                                          load_pcsx2_pad_bindings)
from hmai.memory.database import Memory
from hmai.navigation.recorder import RoutineRecorder
from hmai.perception.perceiver import Perceiver
from hmai.utils.win32 import set_dpi_aware


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--kind", choices=["route", "task"], required=True)
    ap.add_argument("--start-scene", required=True)
    ap.add_argument("--end-scene")
    ap.add_argument("--checkpoints", default="", help="rótulos dos checkpoints, em ordem, separados por vírgula")
    ap.add_argument("--description", default="")
    ap.add_argument("--hz", type=float, default=60.0)
    args = ap.parse_args()
    if args.kind == "route" and not args.end_scene:
        ap.error("--end-scene é obrigatório para route")
    set_dpi_aware()
    cfg = load_config()
    locator = WindowLocator(cfg.get("window.title_patterns"), cfg.get("window.exclude_patterns"),
                            cfg.get("window.process_name_contains"))
    cap = WindowCapture(locator, cfg.get("capture.backend"), True)
    if cap.grab() is None:
        print("PCSX2 não encontrado/capturável. Rode tools/diagnose.py.")
        return 1
    perceiver = Perceiver(cfg)
    xinput = XInputReader(load_pcsx2_pad_bindings(find_pcsx2_ini()))
    poller = HumanInputPoller(cfg.get("controller.keymap"), xinput if xinput.available else None)
    recorder = RoutineRecorder(poller.pressed)
    planned = [c.strip() for c in args.checkpoints.split(",") if c.strip()]
    events = {"start": threading.Event(), "finish": threading.Event(), "cancel": threading.Event()}
    pending_cp = threading.Event()

    hk = HotkeyListener({"F6": events["start"].set, "F9": pending_cp.set, "F10": events["finish"].set,
                         "F8": events["cancel"].set})
    hk.start()
    print(__doc__.split("Durante a gravação")[1])
    print(f"Pronto. Posicione o personagem em '{args.start_scene}' e pressione F6.")
    while not events["start"].is_set():
        if events["cancel"].is_set():
            print("Cancelado.")
            return 1
        time.sleep(0.05)
    frame = cap.grab()
    perceiver.scenes.add(args.start_scene, perceiver.prepare(frame))
    recorder = RoutineRecorder(poller.pressed)  # zera o relógio no F6
    print("Gravando…")
    period = 1.0 / args.hz
    while True:
        t = time.monotonic()
        recorder.poll(t)
        if pending_cp.is_set():
            pending_cp.clear()
            frame = cap.grab()
            if planned:
                label = planned.pop(0)
                perceiver.scenes.add(label, perceiver.prepare(frame))
            else:
                label, conf, _ = perceiver.classify_scene(frame)
                if label == "unknown":
                    print("  checkpoint ignorado: cena desconhecida e sem rótulo planejado (use --checkpoints)")
                    continue
            recorder.checkpoint(label, now=t)
            print(f"  checkpoint {len(recorder.segments)}: {label}")
        if events["cancel"].is_set():
            print("Cancelado; nada foi salvo.")
            return 1
        if events["finish"].is_set():
            break
        time.sleep(max(0.0, period - (time.monotonic() - t)))
    end_scene = args.end_scene
    frame = cap.grab()
    if end_scene:
        perceiver.scenes.add(end_scene, perceiver.prepare(frame))
    routine = recorder.finish(args.name, args.kind, args.start_scene, end_scene, description=args.description)
    path = routine.save(cfg.path("routines.dir"))
    mem = Memory(cfg.path("memory.db_path"))
    mem.set_routine_status(routine.name, "ok")
    mem.close()
    n = sum(len(s.inputs) for s in routine.segments)
    print(f"Salvo {path} — {len(routine.segments)} segmento(s), {n} entradas, ~{routine.duration:.1f}s")
    if n == 0:
        print("AVISO: nenhuma entrada capturada. O PCSX2 usa teclado HMAI ou controle XInput?")
    hk.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
