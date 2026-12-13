"""Núcleo de Afkore: captura de pantalla, entrada simulada y bucle de juego.

Nada de inyección: solo se lee la pantalla (dxcam / DXGI) y se simulan
teclas y clics con SendInput, igual que haría una persona.
"""
from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

# La interfaz y el macro comparten Python: cambiar de hilo cada 0,2 ms (por defecto 5 ms)
# evita que la interfaz retrase un clic que debe salir en el milisegundo exacto.
sys.setswitchinterval(0.0002)

# Carpeta de la app (funciona también empaquetada como .exe)
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ASSETS = BASE / "assets"
DATA = Path(sys.executable).parent if getattr(sys, "frozen", False) else BASE
CONFIG = DATA / "config.json"


# ================================================================ config
def load_config(defaults):
    cfg = json.loads(json.dumps(defaults))
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))
        for k, v in saved.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ================================================================= input
user32 = ctypes.WinDLL("user32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _mouse(flags, dx=0, dy=0):
    i = INPUT(type=0)
    i.mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
    return i


def _key(scan, up=False):
    i = INPUT(type=1)
    i.ki = KEYBDINPUT(0, scan, 0x8 | (0x2 if up else 0), 0, 0)
    return i


# Esquina superior izquierda (en pantalla) de la zona que ve el juego. Los juegos
# trabajan en coordenadas de la ventana de Roblox; aquí se pasan a pantalla.
ORIGIN = [0, 0]


def move_to(x, y):
    user32.SetCursorPos(int(x) + ORIGIN[0], int(y) + ORIGIN[1])
    _send(_mouse(0x1, 1, 0), _mouse(0x1, -1, 0))  # para que Roblox registre el "hover"


def click(hold_ms=10):
    _send(_mouse(0x2))
    time.sleep(hold_ms / 1000)
    _send(_mouse(0x4))


def tap_key(scan, hold=0.03):
    _send(_key(scan))
    time.sleep(hold)
    _send(_key(scan, up=True))


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def foreground_title():
    buf = ctypes.create_unicode_buffer(64)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 64)
    return buf.value


class _RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


def client_rect(title):
    """Zona de juego de la ventana (sin bordes ni título) en pantalla, o None."""
    hwnd = user32.FindWindowW(None, title)
    if not hwnd or user32.IsIconic(hwnd):
        return None
    rc = _RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if rc.r < 50 or rc.b < 50:
        return None
    return pt.x, pt.y, pt.x + rc.r, pt.y + rc.b


def focus_window(title):
    hwnd = user32.FindWindowW(None, title)
    if hwnd:
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
    return bool(hwnd)


def wait_until(t):
    """Espera precisa: duerme casi todo y apura el último milisegundo."""
    while True:
        left = t - time.perf_counter()
        if left <= 0:
            return
        if left > 0.002:
            time.sleep(left - 0.0015)


# =============================================================== runner
class Runner:
    """Hilo que captura la pantalla y pasa cada fotograma nuevo al juego activo."""

    def __init__(self):
        self.game = None
        self.running = False
        self.quit = False
        self.fps = 0.0
        self.paused = False
        self.rect = None
        self.why = ""
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def start(self, game):
        self.game = game
        game.reset_run()
        self.running = True
        focus_window(game.window_title)

    def stop(self):
        self.running = False
        if self.game:
            self.game.on_stop()

    def _loop(self):
        import dxcam  # import diferido: la ventana abre al instante
        # Hilo del macro con prioridad alta: los clics salen a su hora aunque Roblox use CPU.
        k32 = ctypes.windll.kernel32
        k32.SetThreadPriority(k32.GetCurrentThread(), 2)  # THREAD_PRIORITY_HIGHEST
        ctypes.windll.winmm.timeBeginPeriod(1)
        cam = None
        frames, t_fps = 0, time.perf_counter()
        fg_t, fg_ok = 0.0, False
        while not self.quit:
            if not self.running:
                time.sleep(0.03)
                continue
            if cam is None:
                try:
                    cam = dxcam.create(output_color="BGRA")
                except Exception as e:  # noqa: BLE001
                    self.game.toast(f"No se pudo capturar la pantalla: {e}")
                    self.running = False
                    continue
            f = cam.grab()
            now = time.perf_counter()
            if f is None:
                time.sleep(0.0004)
                continue
            frames += 1
            if now - t_fps >= 0.5:
                self.fps, frames, t_fps = frames / (now - t_fps), 0, now
            if now - fg_t > 0.15:
                fg_ok, fg_t = foreground_title() == self.game.window_title, now
                self.rect = client_rect(self.game.window_title)
            self.paused = not fg_ok or not self.rect
            if self.paused:
                self.why = "Roblox no está delante" if self.rect else "Roblox está cerrado o minimizado"
                continue
            # Solo la ventana de Roblox, esté donde esté (pantalla completa o ventana).
            H, W = f.shape[:2]
            x0, y0, x1, y1 = self.rect
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
            if x1 - x0 < 50 or y1 - y0 < 50:
                self.paused, self.why = True, "Pon Roblox en la pantalla principal"
                continue
            ORIGIN[0], ORIGIN[1] = x0, y0
            try:
                self.game.step(f[y0:y1, x0:x1], now)
            except Exception as e:  # noqa: BLE001
                self.game.toast(f"Error: {e}")
                self.running = False


def avg(xs):
    return sum(xs) / len(xs) if xs else 0.0


__all__ = ["np"]
