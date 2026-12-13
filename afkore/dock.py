"""Mete la ventana de Roblox dentro de la de afkore: una sola ventana.

No toca el juego: solo cambia dónde vive su ventana (pasa a ser parte de afkore) y,
al cerrar afkore, se la devuelve tal y como estaba.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

u = ctypes.WinDLL("user32", use_last_error=True)

u.FindWindowW.restype = wintypes.HWND
u.GetParent.restype = wintypes.HWND
u.GetParent.argtypes = [wintypes.HWND]
u.SetParent.restype = wintypes.HWND
u.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wintypes.UINT]
u.MonitorFromPoint.restype = wintypes.HANDLE
u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
u.IsWindow.argtypes = [wintypes.HWND]
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsIconic.argtypes = [wintypes.HWND]
u.IsZoomed.argtypes = [wintypes.HWND]
u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP = 0x40000000, 0x80000000
WS_CLIPSIBLINGS, WS_CLIPCHILDREN = 0x04000000, 0x02000000
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU = 0x00C00000, 0x00040000, 0x00080000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000
STRIP = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_POPUP
EX_STRIP = 0x40000 | 0x100 | 0x200 | 0x1 | 0x20000  # APPWINDOW, WINDOWEDGE, CLIENTEDGE, DLGMODALFRAME, STATICEDGE
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
SWP_FRAMECHANGED, SWP_SHOWWINDOW, SWP_NOOWNERZORDER = 0x20, 0x40, 0x200


class RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("mon", RECT), ("work", RECT), ("flags", wintypes.DWORD)]


def window_rect(hwnd):
    rc = RECT()
    u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rc))
    return rc.l, rc.t, rc.r, rc.b


def client_rect(hwnd):
    rc = RECT()
    u.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    u.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
    return pt.x, pt.y, pt.x + rc.r, pt.y + rc.b


def monitor(x, y):
    """(pantalla, zona útil sin la barra de tareas) del monitor en el punto x, y."""
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    u.GetMonitorInfoW(u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2), ctypes.byref(mi))
    m, w = mi.mon, mi.work
    return (m.l, m.t, m.r, m.b), (w.l, w.t, w.r, w.b)


def cursor():
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def clip_children(hwnd):
    """Que afkore no pinte encima de Roblox."""
    s = u.GetWindowLongPtrW(hwnd, GWL_STYLE)
    u.SetWindowLongPtrW(hwnd, GWL_STYLE, s | WS_CLIPCHILDREN)


class Dock:
    def __init__(self, title="Roblox"):
        self.title = title
        self.hwnd = None
        self.host = None
        self.size = None
        self.saved = None    # estilo, estilo extendido y posición originales de Roblox

    def find(self):
        """La ventana de Roblox. Si ya hay una dentro de afkore, se queda esa."""
        if self.hwnd and u.IsWindow(self.hwnd):
            return self.hwnd
        h = u.FindWindowW(None, self.title)
        return h if h and u.IsWindowVisible(h) else None

    def fullscreen(self, h):
        l, t, r, b = window_rect(h)
        mon, _ = monitor((l + r) // 2, (t + b) // 2)
        return (l, t, r, b) == mon and not (u.GetWindowLongPtrW(h, GWL_STYLE) & WS_CAPTION)

    def inside(self):
        return bool(self.hwnd and self.host and u.IsWindow(self.hwnd) and u.GetParent(self.hwnd) == self.host)

    def attach(self, host, w, h):
        """Mete Roblox en la ventana `host` ocupando w×h.
        Devuelve "ok", "none" (no está abierto), "fullscreen", "wait" o "fail"."""
        hw = self.find()
        if not hw:
            self.hwnd = self.saved = None
            return "none"
        if hw != self.hwnd:
            self.saved = None
        self.hwnd, self.host, self.size = hw, host, (w, h)
        if self.inside():
            if not self.ok():
                u.SetWindowPos(hw, None, 0, 0, w, h, SWP_NOZORDER | SWP_NOACTIVATE)
            return "ok" if self.ok() else "wait"
        if u.IsIconic(hw):
            u.ShowWindow(hw, 9)  # SW_RESTORE
            return "wait"
        if self.fullscreen(hw):
            return "fullscreen"
        if u.IsZoomed(hw):
            u.ShowWindow(hw, 9)
        style = u.GetWindowLongPtrW(hw, GWL_STYLE)
        ex = u.GetWindowLongPtrW(hw, GWL_EXSTYLE)
        if self.saved is None:
            self.saved = (style, ex, window_rect(hw))
        u.SetWindowLongPtrW(hw, GWL_STYLE, (style & ~STRIP) | WS_CHILD | WS_CLIPSIBLINGS)
        u.SetWindowLongPtrW(hw, GWL_EXSTYLE, ex & ~EX_STRIP)
        ctypes.set_last_error(0)
        if not u.SetParent(hw, host) and ctypes.get_last_error():
            u.SetWindowLongPtrW(hw, GWL_STYLE, style)
            u.SetWindowLongPtrW(hw, GWL_EXSTYLE, ex)
            return "fail"
        u.SetWindowPos(hw, None, 0, 0, w, h, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
        return "ok" if self.ok() else "wait"

    def ok(self):
        if not self.inside() or not u.IsWindowVisible(self.hwnd):
            return False
        x0, y0, x1, y1 = client_rect(self.hwnd)
        return (x1 - x0, y1 - y0) == self.size

    def detach(self):
        """Saca Roblox de afkore y lo deja como estaba, con su borde y en su sitio."""
        hw, saved, host = self.hwnd, self.saved, self.host
        self.hwnd = self.saved = self.host = None
        if not hw or not u.IsWindow(hw):
            return
        if host and u.GetParent(hw) == host:
            u.SetParent(hw, None)
        if saved:
            style, ex, (l, t, r, b) = saved
            u.SetWindowLongPtrW(hw, GWL_STYLE, style)
            u.SetWindowLongPtrW(hw, GWL_EXSTYLE, ex)
            u.SetWindowPos(hw, None, l, t, r - l, b - t,
                           SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOOWNERZORDER)
