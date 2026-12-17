"""Copia os memory cards do PCSX2 para backups/memcards/<data>/ (somente leitura da origem).

    python tools/backup_memcards.py
    python tools/backup_memcards.py --dir "C:/Users/<você>/Documents/PCSX2/memcards"

Recomendação de testes: no PCSX2, use um memory card separado para o agente (ex.: crie 'HMAI-Test.ps2'
em Configurações > Memory Cards e insira-o no slot 1 só durante os testes).
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

import _bootstrap  # noqa: F401

from _bootstrap import ROOT


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path.home() / "Documents" / "PCSX2" / "memcards"))
    args = ap.parse_args()
    src = Path(args.dir)
    cards = sorted(src.glob("*.ps2"))
    if not cards:
        print(f"Nenhum memory card (*.ps2) em {src}")
        return 1
    dest = ROOT / "backups" / "memcards" / time.strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for c in cards:
        shutil.copy2(c, dest / c.name)
        print(f"  {c.name} ({c.stat().st_size // 1024} KB)")
    print(f"Backup concluído em {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
