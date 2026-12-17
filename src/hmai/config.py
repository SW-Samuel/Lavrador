"""Configuração: padrões no código, sobrescritos por config.yaml e opcionalmente por data/calibration.yaml."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULTS: dict[str, Any] = {
    "agent": {
        "start_paused": True,
        "vision_fps": 20,                 # visão contínua em segundo plano
        "loop_interval_s": 0.0,           # decisões encadeadas, sem pausas artificiais
        "paused_observe_interval_s": 0.2,
        "unknown_scene_pause_after": 100,  # quadros (~5 s a 20 fps)
        "unknown_scene_reobserve_s": 0.05,
        "max_consecutive_failures_before_pause": 5,
        "progress_snapshot_interval_s": 30.0,
    },
    "window": {
        "title_patterns": ["Harvest Moon", "PCSX2"],
        "exclude_patterns": ["Visual Studio Code", "HMAI Painel"],
        "process_name_contains": "pcsx2",
    },
    "capture": {
        "backend": "auto",  # auto | mss | pil
        "perception_width": 640,
        "crop_black_borders": True,
    },
    "controller": {
        "backend": "keyboard",  # keyboard | vgamepad | null
        "default_press_s": 0.08,
        "inter_press_s": 0.08,
        "focus_window": True,
        "movement": "lstick",  # lstick | dpad
        # Teclas = perfil padrão de teclado do PCSX2 (gerado por tools/make_input_profile.py)
        "keymap": {
            "cross": "K", "circle": "L", "square": "J", "triangle": "I",
            "start": "RETURN", "select": "BACKSPACE",
            "l1": "Q", "r1": "E", "l2": "1", "r2": "3", "l3": "2", "r3": "4",
            "up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT",
            "lup": "W", "ldown": "S", "lleft": "A", "lright": "D",
            "rup": "T", "rdown": "G", "rleft": "F", "rright": "H",
        },
    },
    # Significado dos botões no jogo. HIPÓTESES até validação in-game (ver docs/GAME_KNOWLEDGE.md).
    "game_buttons": {
        "confirm": "cross",
        "cancel": "triangle",
        "menu": "start",
        "advance_dialog": "cross",
    },
    "hotkeys": {"start_resume": "F6", "pause": "F7", "quit": "F8", "checkpoint": "F9", "finish_recording": "F10"},
    "perception": {
        "scene_threshold": 0.80,
        "scene_margin": 0.015,
        "black_threshold": 18.0,
        "templates_dir": "data/templates",
        "dialog": {
            "roi": [0.03, 0.62, 0.97, 0.98],  # x1,y1,x2,y2 normalizados
            "heuristic": True,
            "learned_threshold": 0.85,
        },
        "hud": {
            "interval_s": 2.0,
            "clock_roi": None,
            "date_roi": None,
            "money_roi": None,
        },
        "ocr": {"enabled": True, "tesseract_cmd": None, "lang": "eng"},
    },
    "memory": {"db_path": "data/database/hmai.sqlite3"},
    "knowledge": {"dir": "data/knowledge"},
    "routines": {"dir": "data/routines"},
    "planning": {
        "travel_cost_per_s": 0.004,
        "exploration_bonus": 0.15,
        "min_utility": 0.05,
    },
    "learning": {
        "prior_success": 1.0,
        "prior_failure": 1.0,
        "cooldown_after_failures": 3,
        "cooldown_cycles": 20,
        "rerecord_after_failures": 3,
        "rerecord_window": 5,
    },
    "ollama": {
        "enabled": False,
        "url": "http://127.0.0.1:11434",
        "model": "llama3.2:3b",
        "timeout_s": 20.0,
        "top_k": 4,
        "min_interval_s": 30.0,
        # Modelo de VISÃO local para ler a tela nas decisões (perguntas, nomes, menus).
        # Ligado por padrão; se o Ollama/modelo não estiver instalado, o agente segue sem ele.
        "vision_enabled": True,
        "vision_model": "qwen2.5vl:3b",
        "vision_timeout_s": 90.0,
        "screen_min_interval_s": 3.0,
        "stuck_trigger": 4,
        "dialog_fail_trigger": 2,
        "max_name_steps": 60,
        "cursor_step_s": 0.12,
    },
    "discovery": {
        "enabled": True,                 # aprende lugares, controles e mapa sozinho
        "join_threshold": 0.86,
        "max_depth": 8,
        "backup_memcards_on_start": True,
        "memcards_dir": None,            # padrão: Documentos/PCSX2/memcards
    },
    "safety": {
        "allow_save": False,
        "pause_on_choice_dialog": False,  # o agente decide as perguntas sozinho (ChoicePolicy)
        "save_keywords": ["save", "salvar", "diary", "diário"],
        "max_dialog_advances": 40,
    },
    "dashboard": {"enabled": True, "host": "127.0.0.1", "port": 8765, "open_browser": True},
    "logging": {"level": "INFO", "dir": "logs"},
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    def __init__(self, data: dict[str, Any], root: Path = PROJECT_ROOT):
        self.data = data
        self.root = root

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def section(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    def path(self, dotted: str) -> Path:
        value = self.get(dotted)
        if value is None:
            raise KeyError(dotted)
        p = Path(value)
        return p if p.is_absolute() else self.root / p


def load_config(path: str | Path | None = None, root: Path = PROJECT_ROOT, overrides: dict | None = None) -> Config:
    data = copy.deepcopy(DEFAULTS)
    cfg_path = Path(path) if path else root / "config.yaml"
    if cfg_path.exists():
        with open(cfg_path, encoding="utf-8") as fh:
            data = deep_merge(data, yaml.safe_load(fh) or {})
    calib = root / "data" / "calibration.yaml"
    if calib.exists():
        with open(calib, encoding="utf-8") as fh:
            data = deep_merge(data, yaml.safe_load(fh) or {})
    if overrides:
        data = deep_merge(data, overrides)
    return Config(data, root)
