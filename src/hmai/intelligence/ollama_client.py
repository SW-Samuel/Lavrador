"""Cliente mínimo do Ollama (HTTP local, stdlib). Totalmente opcional."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)


class OllamaClient:
    def __init__(self, url: str = "http://127.0.0.1:11434", model: str = "llama3.2:3b", timeout_s: float = 20.0):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout_s

    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict[str, Any]:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"},
                                     method="POST" if data else "GET")
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def available(self) -> tuple[bool, str]:
        try:
            tags = self._request("/api/tags", timeout=2.0)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return False, f"Ollama inacessível: {exc}"
        names = [m.get("name", "") for m in tags.get("models", [])]
        if not any(n == self.model or n.split(":")[0] == self.model.split(":")[0] for n in names):
            return False, f"modelo '{self.model}' não instalado (rode: ollama pull {self.model})"
        return True, "ok"

    def generate_json(self, prompt: str, system: str = "", images: list[str] | None = None,
                      num_predict: int = 200) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model, "prompt": prompt, "system": system, "stream": False, "format": "json",
            "keep_alive": "30m", "options": {"temperature": 0.1, "num_predict": num_predict},
        }
        if images:
            payload["images"] = images  # base64 (modelos de visão: qwen2.5vl, llava, gemma3...)
        resp = self._request("/api/generate", payload)
        return json.loads(resp.get("response", "{}") or "{}")

    def warm_up(self) -> None:
        """Carrega o modelo na GPU antes do primeiro uso (a primeira carga pode levar dezenas de segundos)."""
        try:
            self._request("/api/generate", {"model": self.model, "prompt": "", "keep_alive": "30m"}, timeout=180)
        except Exception as exc:  # noqa: BLE001
            log.warning("Aquecimento do modelo %s falhou: %s", self.model, exc)
