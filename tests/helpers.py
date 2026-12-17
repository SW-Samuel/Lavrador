from __future__ import annotations

from pathlib import Path

import yaml


def write_routine(dirpath: Path, name: str, kind: str, start: str, end: str | None = None, checkpoint: str | None = None,
                  saves_game: bool = False, button: str = "cross") -> None:
    seg = {"inputs": [{"t": 0.0, "button": button, "dur": 0.02}]}
    if checkpoint:
        seg["checkpoint"] = {"scene": checkpoint, "min_conf": 0.7, "timeout": 0.3}
    data = {"name": name, "kind": kind, "start_scene": start, "end_scene": end, "saves_game": saves_game,
            "segments": [seg]}
    (dirpath / f"{name}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def standard_routines(dirpath: Path) -> None:
    write_routine(dirpath, "house_to_barn", "route", "house", "barn")
    write_routine(dirpath, "barn_to_house", "route", "barn", "house")
    write_routine(dirpath, "care_cow", "task", "barn")
    write_routine(dirpath, "go_to_bed", "task", "house")
    write_routine(dirpath, "save_diary", "task", "house", saves_game=True)
