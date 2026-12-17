"""Backup automático dos memory cards do PCSX2 (somente leitura da origem)."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)


def default_memcards_dir() -> Path:
    return Path.home() / "Documents" / "PCSX2" / "memcards"


def backup_memcards(src: Path, dest_root: Path, keep: int = 10) -> Path | None:
    cards = sorted(src.glob("*.ps2")) if src.exists() else []
    if not cards:
        log.info("Nenhum memory card em %s para backup", src)
        return None
    dest = dest_root / time.strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for c in cards:
        shutil.copy2(c, dest / c.name)
    old = sorted(p for p in dest_root.iterdir() if p.is_dir())
    for p in old[:-keep]:
        shutil.rmtree(p, ignore_errors=True)
    log.info("Backup de %d memory card(s) em %s", len(cards), dest)
    return dest
