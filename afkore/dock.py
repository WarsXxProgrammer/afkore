"""Pega la ventana de Roblox dentro de la de afkore.

No toca el juego: solo mueve su ventana, le quita el borde mientras está pegada y se
lo devuelve al cerrar afkore.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

u = ctypes.WinDLL("user32", use_last_error=True)
gdi = ctypes.WinDLL("gdi32")

u.FindWindowW.restype = wintypes.HWND
u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wintypes.UINT]
u.MonitorFromPoint.restype = wintypes.HANDLE
u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
u.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
gdi.CreateRectRgn.restype = wintypes.HANDLE
gdi.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
gdi.DeleteObject.argtypes = [wintypes.HANDLE]

GWL_STYLE = -16
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU = 0x00C00000, 0x00040000, 0x00080000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000
STRIP = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
SWP_FRAMECHANGED, SWP_NOOWNERZORDER, SWP_ASYNC = 0x20, 0x200, 0x4000


class RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("mon", RECT), ("work", RECT), ("flags", wintypes.DWORD)]


def window_rect(hwnd):
    rc = RECT()
    u.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.l, rc.t, rc.r, rc.b


def client_rect(hwnd):
    rc = RECT()
    u.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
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


def set_hole(hwnd, w, h, hole=None):
    """Deja un hueco en la ventana de afkore por el que se ve Roblox (o lo quita)."""
    if hole is None:
        u.SetWindowRgn(hwnd, None, True)
        return
    full = gdi.CreateRectRgn(0, 0, w, h)
    cut = gdi.CreateRectRgn(*hole)
    gdi.CombineRgn(full, full, cut, 4)  # RGN_DIFF
    gdi.DeleteObject(cut)
    u.SetWindowRgn(hwnd, full, True)  # Windows se queda la región: no se borra


class Dock:
    def __init__(self, title="Roblox"):
        self.title = title
        self.hwnd = None
        self.saved = None    # estilo y posición originales de Roblox
        self.target = None   # x, y, ancho, alto donde tiene que estar

    def find(self):
        """La ventana de Roblox. Si ya hay una pegada, se queda esa aunque abras otro Roblox."""
        if self.hwnd and u.IsWindow(self.hwnd) and u.IsWindowVisible(self.hwnd):
            return self.hwnd
        h = u.FindWindowW(None, self.title)
        return h if h and u.IsWindowVisible(h) else None

    def fullscreen(self, h):
        l, t, r, b = window_rect(h)
        mon, _ = monitor((l + r) // 2, (t + b) // 2)
        return (l, t, r, b) == mon and not (u.GetWindowLongPtrW(h, GWL_STYLE) & WS_CAPTION)

    def attach(self, x, y, w, h):
        """Pone Roblox en x, y con su zona de juego de w×h.
        Devuelve "ok", "none" (no está abierto), "fullscreen" o "wait" (aún se está colocando)."""
        hw = self.find()
        if not hw:
            self.hwnd = self.saved = None
            return "none"
        if hw != self.hwnd:
            self.saved = None
        self.hwnd, self.target = hw, (x, y, w, h)
        if u.IsIconic(hw):
            u.ShowWindow(hw, 4)  # SW_SHOWNOACTIVATE
            return "wait"
        if self.fullscreen(hw):
            return "fullscreen"
        if u.IsZoomed(hw):
            u.ShowWindow(hw, 4)
        style = u.GetWindowLongPtrW(hw, GWL_STYLE)
        if self.saved is None:
            self.saved = (style, window_rect(hw))
        if style & STRIP:
            u.SetWindowLongPtrW(hw, GWL_STYLE, style & ~STRIP)
        u.SetWindowPos(hw, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_NOOWNERZORDER)
        return "ok" if self.ok() else "wait"

    def ok(self):
        hw = self.hwnd
        if not hw or not self.target or not u.IsWindow(hw) or u.IsIconic(hw) or not u.IsWindowVisible(hw):
            return False
        x, y, w, h = self.target
        return client_rect(hw) == (x, y, x + w, y + h)

    def move(self, x, y):
        if self.hwnd and self.target:
            self.target = (x, y) + self.target[2:]
            u.SetWindowPos(self.hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNC)

    def below(self, top):
        """Roblox justo debajo de afkore, para que se vean juntas."""
        if self.hwnd:
            u.SetWindowPos(self.hwnd, top, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def minimize(self):
        if self.hwnd and u.IsWindow(self.hwnd):
            u.ShowWindow(self.hwnd, 7)  # SW_SHOWMINNOACTIVE

    def detach(self):
        """Devuelve a Roblox su borde y su sitio de antes."""
        hw, saved = self.hwnd, self.saved
        self.hwnd = self.saved = self.target = None
        if not hw or not saved or not u.IsWindow(hw):
            return
        style, (l, t, r, b) = saved
        u.SetWindowLongPtrW(hw, GWL_STYLE, style)
        u.SetWindowPos(hw, None, l, t, r - l, b - t, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
