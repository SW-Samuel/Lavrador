"""Localização da janela do PCSX2 e controle de foco (Win32 via ctypes)."""
from __future__ import annotations

import ctypes
import logging
import time
from dataclasses import dataclass

from hmai.utils.win32 import IS_WINDOWS, kernel32, user32

log = logging.getLogger(__name__)


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    process: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)


def _process_name(hwnd: int) -> str:
    from ctypes import wintypes

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.split("\\")[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    from ctypes import wintypes

    rect = wintypes.RECT()
    if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + rect.right, pt.y + rect.bottom)


def enumerate_windows() -> list[tuple[int, str]]:
    if not IS_WINDOWS:
        return []
    from ctypes import wintypes

    found: list[tuple[int, str]] = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                found.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(proc_type(_cb), 0)
    return found


class WindowLocator:
    """Encontra a janela de renderização do PCSX2. Prioriza o primeiro padrão de título que casar."""

    def __init__(self, title_patterns: list[str], exclude_patterns: list[str], process_contains: str = "pcsx2"):
        self.title_patterns = [p.lower() for p in title_patterns]
        self.exclude_patterns = [p.lower() for p in exclude_patterns]
        self.process_contains = process_contains.lower()
        self._cached: WindowInfo | None = None
        self._cache_time = 0.0

    def find(self, max_age_s: float = 1.0) -> WindowInfo | None:
        if not IS_WINDOWS:
            return None
        if self._cached and time.monotonic() - self._cache_time < max_age_s and user32.IsWindow(self._cached.hwnd):
            rect = _client_rect(self._cached.hwnd)
            if rect and rect[2] - rect[0] > 0:
                self._cached.left, self._cached.top, self._cached.right, self._cached.bottom = rect
                return self._cached
        best: tuple[int, int, WindowInfo] | None = None
        for hwnd, title in enumerate_windows():
            lt = title.lower()
            if any(ex in lt for ex in self.exclude_patterns):
                continue
            rank = next((i for i, p in enumerate(self.title_patterns) if p in lt), None)
            if rank is None:
                continue
            proc = _process_name(hwnd)
            if self.process_contains and self.process_contains not in proc:
                continue
            rect = _client_rect(hwnd)
            if not rect or rect[2] - rect[0] < 64 or rect[3] - rect[1] < 64:
                continue
            info = WindowInfo(hwnd, title, proc, *rect)
            key = (rank, -(info.width * info.height))
            if best is None or key < best[:2]:
                best = (key[0], key[1], info)
        self._cached = best[2] if best else None
        self._cache_time = time.monotonic()
        return self._cached

    def is_foreground(self) -> bool:
        info = self.find()
        if not info:
            return False
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        # Janela de renderização pode ser filha da principal: compara a raiz (GA_ROOT = 2)
        return int(user32.GetAncestor(fg, 2) or fg) == int(user32.GetAncestor(info.hwnd, 2) or info.hwnd)

    def focus(self) -> bool:
        info = self.find()
        if not info:
            return False
        if self.is_foreground():
            return True
        hwnd = info.hwnd
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Truque do ALT: libera o "foreground lock" do Windows para SetForegroundWindow funcionar.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.05)
        ok = self.is_foreground()
        if not ok:
            log.warning("Não foi possível trazer o PCSX2 para o primeiro plano")
        return ok
