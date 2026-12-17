"""HMAI — agente autônomo para Harvest Moon: A Wonderful Life (PS2) no PCSX2.

Uso:
    python main.py                 # captura o PCSX2, envia teclas, painel em http://127.0.0.1:8765
    python main.py --dry-run       # observa e decide, mas NÃO envia nenhuma tecla
    python main.py --source pasta  # roda sobre imagens salvas (offline), implica --dry-run
"""
from __future__ import annotations

import argparse
import logging
import sys
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from hmai.config import load_config  # noqa: E402
from hmai.controller.backends import NullBackend  # noqa: E402
from hmai.controller.input_reader import HotkeyListener  # noqa: E402
from hmai.core.app import build_app, build_offline_source  # noqa: E402
from hmai.utils.logging_setup import setup_logging  # noqa: E402
from hmai.utils.win32 import set_dpi_aware  # noqa: E402

log = logging.getLogger("hmai")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Agente autônomo HMAI")
    ap.add_argument("--config", help="caminho do config.yaml")
    ap.add_argument("--dry-run", action="store_true", help="não envia entradas ao jogo")
    ap.add_argument("--source", help="pasta de imagens para rodar offline")
    ap.add_argument("--no-dashboard", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--ollama", action="store_true", help="ativa o conselheiro Ollama nesta execução")
    args = ap.parse_args(argv)

    overrides: dict = {}
    if args.ollama:
        overrides["ollama"] = {"enabled": True}
    cfg = load_config(args.config, overrides=overrides)
    setup_logging(cfg.path("logging.dir"), cfg.get("logging.level", "INFO"))
    set_dpi_aware()

    if cfg.get("discovery.backup_memcards_on_start", True) and not args.source:
        from hmai.utils.backup import backup_memcards, default_memcards_dir

        src = Path(cfg.get("discovery.memcards_dir") or default_memcards_dir())
        try:
            backup_memcards(src, cfg.root / "backups" / "memcards")
        except OSError as exc:
            log.warning("Backup dos memory cards falhou: %s", exc)

    source = build_offline_source(args.source) if args.source else None
    backend = NullBackend() if (args.dry_run or args.source) else None
    try:
        app = build_app(cfg, source=source, backend=backend)
    except Exception as exc:
        log.error("Falha ao iniciar: %s", exc)
        return 2
    if backend is not None:
        log.warning("Modo dry-run: nenhuma tecla será enviada ao jogo")

    hk = cfg.section("hotkeys")
    hotkeys = HotkeyListener({hk["start_resume"]: app.control.start_resume,
                              hk["pause"]: lambda: app.control.pause("pausado pelo usuário (F7)"),
                              hk["quit"]: app.control.stop})
    hotkeys.start()

    server = None
    if cfg.get("dashboard.enabled", True) and not args.no_dashboard:
        from hmai.dashboard.server import DashboardServer

        try:
            server = DashboardServer(app, cfg.get("dashboard.host", "127.0.0.1"), int(cfg.get("dashboard.port", 8765)))
            server.start()
            if cfg.get("dashboard.open_browser", True) and not args.no_browser:
                webbrowser.open(server.url)
        except OSError as exc:
            log.error("Dashboard não iniciou (porta ocupada?): %s", exc)

    try:
        app.agent.run()
    except KeyboardInterrupt:
        app.control.stop()
    finally:
        app.control.stop()
        hotkeys.stop()
        if server:
            server.stop()
        app.memory.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
