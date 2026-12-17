"""Captura de quadros: janela do PCSX2 (mss ou Pillow) ou pasta de imagens (testes/offline)."""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from hmai.capture.window import WindowLocator

log = logging.getLogger(__name__)


class FrameSource(Protocol):
    def grab(self) -> np.ndarray | None: ...
    def describe(self) -> str: ...


def _longest_run(flags: np.ndarray) -> tuple[int, int]:
    best, start, cur = (0, 0), None, 0
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            if i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    return best


def crop_black_borders(img: np.ndarray, threshold: int = 40, min_fraction: float = 0.15) -> tuple[int, int, int, int] | None:
    """Área do jogo (x1,y1,x2,y2): remove pillarbox/letterbox pretos e as barras de menu/status do PCSX2.

    Linhas/colunas do jogo têm muitos pixels claros; barras da interface têm só texto esparso.
    Retorna None se o resultado não for plausível (ex.: cena muito escura) — o chamador mantém o recorte anterior.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sat = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 1]
    h, w = gray.shape
    ui_gray = (sat < 25) & (gray < 90)  # barras de menu/status do Qt: cinza neutro escuro
    mask = (gray > threshold) & ~ui_gray
    x1, x2 = _longest_run(mask.mean(axis=0) > min_fraction)
    if x2 - x1 < w * 0.2:
        return None
    y1, y2 = _longest_run(mask[:, x1:x2].mean(axis=1) > min_fraction)
    if y2 - y1 < h * 0.3:
        return None
    aspect = (x2 - x1) / max(1, y2 - y1)
    if not 0.9 <= aspect <= 2.5:
        return None
    return (int(x1), int(y1), int(x2), int(y2))


def grab_window_content(hwnd: int, width: int, height: int) -> np.ndarray | None:
    """Captura o conteúdo da janela mesmo se estiver encoberta (PrintWindow + PW_RENDERFULLCONTENT, Win 8.1+)."""
    import ctypes
    from ctypes import wintypes

    from hmai.utils.win32 import IS_WINDOWS

    if not IS_WINDOWS or width <= 0 or height <= 0:
        return None
    user32 = ctypes.WinDLL("user32")
    gdi32 = ctypes.WinDLL("gdi32")
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, wintypes.UINT]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if not user32.PrintWindow(hwnd, mem, 3):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None
        bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = np.empty((height, width, 4), np.uint8)
        if not gdi32.GetDIBits(mem, bmp, 0, height, buf.ctypes.data, ctypes.byref(bih), 0):
            return None
        return np.ascontiguousarray(buf[:, :, :3])
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)


class WindowCapture:
    """backend: auto (janela direta; se vier preta, região de tela) | window | mss | pil."""

    def __init__(self, locator: WindowLocator, backend: str = "auto", crop_borders: bool = True):
        self.locator = locator
        self.crop_borders = crop_borders
        self.mode = backend
        self._crop: tuple[int, int, int, int] | None = None
        self._crop_size: tuple[int, int] | None = None
        self._crop_checked = 0.0
        self._mss = None
        if backend in ("auto", "mss"):
            try:
                import mss  # type: ignore

                self._mss = mss.mss()
            except Exception as exc:
                if backend == "mss":
                    raise
                log.info("mss indisponível (%s); usando Pillow ImageGrab", exc)
        self.backend = "window" if backend in ("auto", "window") else ("mss" if self._mss else "pil")

    def describe(self) -> str:
        info = self.locator.find()
        return f"janela '{info.title}' {info.width}x{info.height} ({self.backend})" if info else "PCSX2 não encontrado"

    def _grab_any(self, info) -> np.ndarray:
        if self.backend == "window":
            frame = grab_window_content(info.hwnd, info.width, info.height)
            if frame is not None and frame.max() > 0:
                return frame
            if self.mode == "window":
                raise RuntimeError("PrintWindow devolveu imagem vazia")
            log.warning("Captura direta da janela vazia; usando região da tela (a janela precisa estar visível)")
            self.backend = "mss" if self._mss else "pil"
        return self._grab_raw(info.bbox)

    def _grab_raw(self, bbox: tuple[int, int, int, int]) -> np.ndarray:
        if self._mss:
            l, t, r, b = bbox
            shot = self._mss.grab({"left": l, "top": t, "width": r - l, "height": b - t})
            return np.ascontiguousarray(np.array(shot)[:, :, :3])
        from PIL import ImageGrab

        img = ImageGrab.grab(bbox=bbox, all_screens=True)
        return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

    def grab(self) -> np.ndarray | None:
        info = self.locator.find()
        if not info:
            return None
        try:
            frame = self._grab_any(info)
        except Exception as exc:
            log.warning("Falha na captura: %s", exc)
            return None
        if self.crop_borders:
            size = (frame.shape[1], frame.shape[0])
            # Recalcula o recorte se a janela mudou de tamanho ou a cada 10 s (borda pode mudar em telas pretas)
            if self._crop is None or self._crop_size != size or time.monotonic() - self._crop_checked > 10:
                found = crop_black_borders(frame) if frame.mean() > 20 else None
                if found or self._crop_size != size:
                    self._crop = found
                    self._crop_size = size
                    self._crop_checked = time.monotonic()
            if self._crop:
                x1, y1, x2, y2 = self._crop
                frame = frame[y1:y2, x1:x2]
        return frame


class FolderCapture:
    """Reproduz imagens de uma pasta em ordem (para testes offline e depuração)."""

    def __init__(self, folder: str | Path, loop: bool = True):
        self.files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp"})
        self.loop = loop
        self.index = 0

    def describe(self) -> str:
        return f"pasta ({len(self.files)} imagens)"

    def grab(self) -> np.ndarray | None:
        if not self.files:
            return None
        if self.index >= len(self.files):
            if not self.loop:
                return None
            self.index = 0
        img = cv2.imread(str(self.files[self.index]))
        self.index += 1
        return img


class StaticCapture:
    """Fonte que devolve um quadro definido externamente (usada em testes)."""

    def __init__(self, frame: np.ndarray | None = None):
        self.frame = frame

    def describe(self) -> str:
        return "estática"

    def grab(self) -> np.ndarray | None:
        return None if self.frame is None else self.frame.copy()
