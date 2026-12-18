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


_LAST_SEND = [0]


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    _LAST_SEND[0] = ctypes.windll.kernel32.GetTickCount()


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
    if not acquire():
        return
    user32.SetCursorPos(int(x) + ORIGIN[0], int(y) + ORIGIN[1])
    _send(_mouse(0x1, 1, 0), _mouse(0x1, -1, 0))  # para que Roblox registre el "hover"


def click(hold_ms=10):
    if not acquire():
        return
    _send(_mouse(0x2))
    time.sleep(hold_ms / 1000)
    _send(_mouse(0x4))


def wheel(notches):
    """Rueda del ratón: positivo = hacia abajo."""
    if not acquire():
        return
    for _ in range(abs(int(notches))):
        user32.mouse_event(0x0800, 0, 0, -120 if notches > 0 else 120, 0)
        time.sleep(0.04)


def tap_key(scan, hold=0.03):
    if not acquire():
        return
    _send(_key(scan))
    time.sleep(hold)
    _send(_key(scan, up=True))


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# ====================================================== Roblox delante
# afkore puede jugar con Roblox en otra pantalla mientras ves vídeos: antes de pulsar
# algo pone Roblox delante y, cuando deja de necesitarlo, te devuelve tu ventana y el
# ratón a donde estaban. Si estás moviendo el ratón o escribiendo, espera a que pares.
class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


user32.GetForegroundWindow.restype = wintypes.HWND
user32.FindWindowW.restype = wintypes.HWND


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT)]


user32.SetFocus.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]


class _Target:
    hwnd = None       # ventana de Roblox a la que va la entrada
    top = None        # (ya no se usa: Roblox ya no va dentro de afkore)
    frame = None      # ventana de afkore (su botón va encima del juego)
    lease = 0.0       # hasta cuándo seguimos necesitando Roblox delante
    prev = None       # ventana que tenías delante antes de que afkore la cambiara
    cursor = None     # dónde tenías el ratón
    stolen_at = 0     # GetTickCount de cuando la cambiamos


TARGET = _Target()


def _tick():
    return ctypes.windll.kernel32.GetTickCount()


def user_busy(ms=1500):
    """True si has tocado el ratón o el teclado (no afkore) hace menos de `ms`."""
    lii = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return False
    last = lii.dwTime
    mine = (last - _LAST_SEND[0]) & 0xFFFFFFFF < 60  # fue una pulsación de afkore
    return not mine and (_tick() - last) & 0xFFFFFFFF < ms


def force_foreground(hwnd):
    """Pone una ventana delante aunque afkore no sea la ventana activa."""
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    k32 = ctypes.windll.kernel32
    me = k32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(other) and other != me and user32.AttachThreadInput(me, other, True)
    _send(_mouse(0x1, 1, 0), _mouse(0x1, -1, 0))  # entrada propia (un movimiento de verdad): Windows deja cambiar la ventana activa
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if attached:
        user32.AttachThreadInput(me, other, False)
    return user32.GetForegroundWindow() == hwnd


def roblox_focused():
    """True si el teclado y el ratón van ahora mismo a Roblox."""
    h = TARGET.hwnd
    if not h:
        return True
    top = TARGET.top or h
    if user32.GetForegroundWindow() != top:
        return False
    if not TARGET.top:
        return True
    gti = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not user32.GetGUIThreadInfo(user32.GetWindowThreadProcessId(h, None), ctypes.byref(gti)):
        return False
    f = gti.hwndFocus
    return bool(f) and (f == h or bool(user32.IsChild(h, f)))


def focus_roblox():
    """afkore delante y el teclado para Roblox (que va dentro de afkore)."""
    h, top = TARGET.hwnd, TARGET.top
    force_foreground(top or h)
    if top and h:
        k32 = ctypes.windll.kernel32
        me, other = k32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(h, None)
        att = other != me and user32.AttachThreadInput(me, other, True)
        user32.SetFocus(h)
        if att:
            user32.AttachThreadInput(me, other, False)
    return roblox_focused()


def acquire(force=False, hold=1.2):
    """Roblox delante antes de pulsar. False si no se puede (por ejemplo, estás usando el ratón)."""
    h = TARGET.hwnd
    if not h:
        return True
    if not roblox_focused():
        if not force and user_busy():
            return False
        if TARGET.prev is None:
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            fg = user32.GetForegroundWindow()
            # Si estabas en afkore no hay nada que devolver: Roblox va dentro.
            TARGET.prev = None if fg == TARGET.top else fg
            TARGET.cursor = (pt.x, pt.y) if TARGET.prev else None
        focus_roblox()
        time.sleep(0.03)
        if not roblox_focused():
            return False
        TARGET.stolen_at = _tick()
    TARGET.lease = max(TARGET.lease, time.perf_counter() + hold)
    return True


def hold(secs):
    """Seguir con Roblox delante un rato más (por ejemplo, mientras sube la barra)."""
    TARGET.lease = max(TARGET.lease, time.perf_counter() + secs)


def give_back(now=None, force=False):
    """Devuelve tu ventana y el ratón cuando afkore ya no necesita Roblox delante."""
    if TARGET.prev is None:
        return
    if not force and (now or time.perf_counter()) < TARGET.lease:
        return
    prev, cur = TARGET.prev, TARGET.cursor
    TARGET.prev = TARGET.cursor = None
    if not roblox_focused():
        return  # ya cambiaste tú de ventana
    lii = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    user32.GetLastInputInfo(ctypes.byref(lii))
    if (lii.dwTime - _LAST_SEND[0]) & 0xFFFFFFFF >= 60 and \
            (lii.dwTime - TARGET.stolen_at) & 0xFFFFFFFF < 0x80000000:
        return  # has tocado Roblox tú: te lo quedas
    if cur:
        user32.SetCursorPos(*cur)
    if prev and user32.IsWindow(prev):
        force_foreground(prev)


def foreground_title():
    buf = ctypes.create_unicode_buffer(64)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 64)
    return buf.value


class _RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


def client_rect(title):
    """Zona de juego de la ventana (sin bordes ni título) en pantalla, o None.
    Si Roblox está pegado a afkore se usa esa ventana (puede haber más de un Roblox abierto)."""
    hwnd = TARGET.hwnd if TARGET.hwnd and user32.IsWindow(TARGET.hwnd) else user32.FindWindowW(None, title)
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


# ============================================================ captura
ON_ERROR = [lambda where, text: None]   # afkore lo cambia para apuntar los fallos en errores.txt
MASK = []   # zonas del juego (x0, y0, x1, y1) tapadas por afkore: se pintan de negro al capturar

user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]


class _BIH(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", ctypes.c_long), ("h", ctypes.c_long), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("comp", wintypes.DWORD), ("img", wintypes.DWORD),
                ("xp", ctypes.c_long), ("yp", ctypes.c_long), ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]


class Capture:
    """Captura solo la zona de Roblox. Si se ve en pantalla, captura rápida de la pantalla en la
    que esté; si está tapado por otra ventana (o se sale de la pantalla), le pide la imagen a la
    propia ventana de Roblox, que es algo más lenta pero no necesita verlo."""

    def __init__(self):
        self.cams = {}
        self.outs = None
        self.pw = None
        self.hidden = False   # True si la última imagen se sacó con Roblox tapado

    def _outputs(self):
        if self.outs is None:
            import dxcam
            fac = getattr(dxcam, "__factory")
            self.outs = []
            for d, outs in enumerate(fac.outputs):
                for i, o in enumerate(outs):
                    c = o.desc.DesktopCoordinates
                    self.outs.append(((d, i), (c.left, c.top, c.right, c.bottom)))
        return self.outs

    @staticmethod
    def covered(hwnd, rect):
        """¿Hay otra ventana encima de Roblox?"""
        x0, y0, x1, y1 = rect
        for fx in (0.08, 0.5, 0.92):
            for fy in (0.08, 0.5, 0.92):
                px, py = int(x0 + (x1 - x0) * fx), int(y0 + (y1 - y0) * fy)
                if any(m[0] <= px - x0 < m[2] and m[1] <= py - y0 < m[3] for m in MASK):
                    continue
                w = user32.WindowFromPoint(wintypes.POINT(px, py))
                root = user32.GetAncestor(w, 2) if w else None   # GA_ROOT
                if root != hwnd and (not TARGET.frame or root != TARGET.frame):
                    return True
        return False

    def _print(self, hwnd, w, h):
        """Imagen de la ventana de Roblox aunque esté tapada (no si está minimizada)."""
        gdi = ctypes.windll.gdi32
        if self.pw is None or self.pw[0] != (hwnd, w, h):
            if self.pw:
                gdi.DeleteObject(self.pw[3])
                gdi.DeleteDC(self.pw[2])
            hdc = user32.GetDC(hwnd)
            mdc = gdi.CreateCompatibleDC(hdc)
            bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
            user32.ReleaseDC(hwnd, hdc)
            gdi.SelectObject(mdc, bmp)
            self.pw = ((hwnd, w, h), ctypes.create_string_buffer(w * h * 4), mdc, bmp)
        _, buf, mdc, bmp = self.pw
        if not user32.PrintWindow(hwnd, mdc, 3):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None
        bi = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        if not gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0):
            return None
        return np.frombuffer(buf, np.uint8).reshape(h, w, 4).copy()

    def grab(self, rect, hwnd=None):
        """Fotograma BGRA de `rect` (coordenadas de pantalla), None si no hay uno nuevo.
        Lanza ValueError si no se puede ver Roblox."""
        import dxcam
        x0, y0, x1, y1 = rect
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        out = None
        for key, (l, t, r, b) in self._outputs():
            if l <= cx < r and t <= cy < b:
                out = key, (l, t, r, b)
                break
        inside = out and x0 >= out[1][0] and y0 >= out[1][1] and x1 <= out[1][2] and y1 <= out[1][3]
        if hwnd and (not inside or self.covered(hwnd, rect)):
            self.hidden = True
            return self._print(hwnd, x1 - x0, y1 - y0)
        self.hidden = False
        if not out:
            raise ValueError("Roblox no está en ninguna pantalla")
        if not inside:
            raise ValueError("Roblox se sale de la pantalla")
        key, (l, t, r, b) = out
        cam = self.cams.get(key)
        if cam is None:
            cam = self.cams[key] = dxcam.create(device_idx=key[0], output_idx=key[1], output_color="BGRA")
        return cam.grab(region=(x0 - l, y0 - t, x1 - l, y1 - t))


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
        self.gen = getattr(self, "gen", 0) + 1  # cada arranque es una "vuelta" nueva
        game.reset_run()
        self.running = True
        acquire(force=True)

    def stop(self):
        self.running = False
        if self.game:
            self.game.on_stop()
        TARGET.lease = 0.0
        give_back(force=True)

    def _loop(self):
        # Hilo del macro con prioridad alta: los clics salen a su hora aunque Roblox use CPU.
        k32 = ctypes.windll.kernel32
        k32.SetThreadPriority(k32.GetCurrentThread(), 2)  # THREAD_PRIORITY_HIGHEST
        ctypes.windll.winmm.timeBeginPeriod(1)
        cap = Capture()
        frames, t_fps, t_rect = 0, time.perf_counter(), 0.0
        while not self.quit:
            if not self.running:
                time.sleep(0.03)
                continue
            now = time.perf_counter()
            if now - t_rect > 0.15:
                t_rect = now
                self.rect = client_rect(self.game.window_title)
                give_back(now)
            if not self.rect:
                self.paused, self.why = True, "Roblox está cerrado o minimizado"
                time.sleep(0.05)
                continue
            if TARGET.hwnd and not roblox_focused() and user_busy():
                self.paused, self.why = True, "Esperando a que sueltes el ratón"
                time.sleep(0.02)
                continue
            try:
                f = cap.grab(self.rect, TARGET.hwnd)
            except ValueError as e:
                self.paused, self.why = True, str(e)
                time.sleep(0.05)
                continue
            except Exception as e:  # noqa: BLE001
                import traceback
                ON_ERROR[0]("captura", traceback.format_exc())
                self.game.toast(f"No se pudo capturar la pantalla: {e}")
                self.running = False
                continue
            now = time.perf_counter()
            if f is None:
                time.sleep(0.0004)
                continue
            if MASK:
                if not f.flags.writeable:
                    f = f.copy()
                for mx0, my0, mx1, my1 in MASK:
                    f[my0:my1, mx0:mx1] = 0
            self.paused = False
            frames += 1
            if now - t_fps >= 0.5:
                self.fps, frames, t_fps = frames / (now - t_fps), 0, now
            ORIGIN[0], ORIGIN[1] = self.rect[0], self.rect[1]
            gen = getattr(self, "gen", 0)
            if not self.running:  # lo han parado mientras se capturaba
                continue
            try:
                self.game.step(f, now)
            except Exception as e:  # noqa: BLE001
                if not self.running or gen != getattr(self, "gen", 0):
                    continue  # fallo de una vuelta ya parada: no tocar la nueva
                import traceback
                ON_ERROR[0]("macro", traceback.format_exc())
                self.game.toast(f"Error: {e}")
                self.running = False


def avg(xs):
    return sum(xs) / len(xs) if xs else 0.0


__all__ = ["np"]
