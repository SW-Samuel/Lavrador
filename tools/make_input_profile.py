"""Gera um perfil de entrada do PCSX2 com teclado (para o agente) + as ligações SDL atuais (para você).

    python tools/make_input_profile.py              # gera data/pcsx2/HMAI-Keyboard.ini (não toca no PCSX2)
    python tools/make_input_profile.py --install    # copia para Documents/PCSX2/inputprofiles (sem sobrescrever)

Depois, no PCSX2: Configurações > Controles > carregar perfil "HMAI-Keyboard"
(ou Propriedades do jogo > Entrada > Perfil de entrada), e confirme os botões na tela de mapeamento.
Observação: múltiplas ligações por botão são gravadas como chaves repetidas; confira no PCSX2 se ambas aparecem.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

from hmai.config import load_config
from hmai.controller.input_reader import find_pcsx2_ini, load_pcsx2_pad_bindings

PCSX2_KEY_NAMES = {"RETURN": "Return", "ENTER": "Return", "BACKSPACE": "Backspace", "UP": "Up", "DOWN": "Down",
                   "LEFT": "Left", "RIGHT": "Right", "SPACE": "Space", "TAB": "Tab", "ESCAPE": "Escape"}
ORDER = ["up", "right", "down", "left", "triangle", "circle", "cross", "square", "select", "start",
         "l1", "l2", "r1", "r2", "l3", "r3", "lup", "lright", "ldown", "lleft", "rup", "rright", "rdown", "rleft"]
INI_KEY = {b: b.capitalize() for b in ORDER}
INI_KEY.update({b: b.upper() for b in ("l1", "l2", "r1", "r2", "l3", "r3")})
INI_KEY.update({"lup": "LUp", "lright": "LRight", "ldown": "LDown", "lleft": "LLeft",
                "rup": "RUp", "rright": "RRight", "rdown": "RDown", "rleft": "RLeft"})


def pcsx2_key(name: str) -> str:
    return PCSX2_KEY_NAMES.get(name.upper(), name.upper())


def build_profile(keymap: dict[str, str], sdl: dict[str, str]) -> str:
    lines = ["[Pad1]", "Type = DualShock2"]
    for btn in ORDER:
        if btn in keymap:
            lines.append(f"{INI_KEY[btn]} = Keyboard/{pcsx2_key(keymap[btn])}")
        if btn in sdl:
            lines.append(f"{INI_KEY[btn]} = SDL-0/{sdl[btn]}")
    lines += ["", "[Pad2]", "Type = None", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--force", action="store_true", help="permite sobrescrever um perfil HMAI existente")
    args = ap.parse_args()
    cfg = load_config()
    ini = find_pcsx2_ini()
    sdl = load_pcsx2_pad_bindings(ini) if ini else {}
    text = build_profile(cfg.get("controller.keymap"), sdl)
    out = cfg.root / "data" / "pcsx2" / "HMAI-Keyboard.ini"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Perfil gerado: {out}  (ligações SDL copiadas de: {ini or 'nenhum PCSX2.ini encontrado'})")
    if args.install:
        dest_dir = Path.home() / "Documents" / "PCSX2" / "inputprofiles"
        dest = dest_dir / "HMAI-Keyboard.ini"
        if dest.exists() and not args.force:
            print(f"Já existe {dest}; use --force para substituir.")
            return 1
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, dest)
        print(f"Instalado em {dest}. Selecione-o no PCSX2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
