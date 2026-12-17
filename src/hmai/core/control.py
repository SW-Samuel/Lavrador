"""Estado de execução controlado por hotkeys e dashboard. Pausa = controle humano."""
from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger(__name__)


class AgentControl:
    def __init__(self, start_paused: bool = True):
        self.gate = threading.Event()  # set = IA pode agir
        self.stop_event = threading.Event()
        self.refresh_needed = threading.Event()
        self.pause_reason = "iniciado pausado (F6 para iniciar)" if start_paused else ""
        self._release: Callable[[], None] = lambda: None
        self._lock = threading.Lock()
        if not start_paused:
            self.gate.set()

    def bind_release(self, fn: Callable[[], None]) -> None:
        self._release = fn

    @property
    def mode(self) -> str:
        if self.stop_event.is_set():
            return "stopping"
        return "running" if self.gate.is_set() else "paused"

    @property
    def manual(self) -> bool:
        return not self.gate.is_set()

    def start_resume(self) -> None:
        with self._lock:
            if self.stop_event.is_set():
                return
            self.pause_reason = ""
            self.refresh_needed.set()  # reobservar o jogo antes de agir
            self.gate.set()
        log.info("IA ativa (controle automático)")

    def pause(self, reason: str = "pausado pelo usuário") -> None:
        with self._lock:
            self.gate.clear()
            self.pause_reason = reason
        self._release()  # solta todas as teclas imediatamente, mesmo no meio de uma ação
        log.info("IA pausada: %s", reason)

    def stop(self) -> None:
        with self._lock:
            self.stop_event.set()
            self.gate.clear()
            self.pause_reason = "encerrando"
        self._release()
        log.info("Encerramento solicitado")

    def set_manual(self, manual: bool) -> None:
        if manual:
            self.pause("controle manual")
        else:
            self.start_resume()
