"""Une Roblox y afkore en una sola pieza.

Roblox sigue siendo la ventana de verdad (la de la barra de tareas y la que recibe el
teclado, si no no te deja moverte). afkore pasa a ser su marco: va "colgada" de Roblox
(siempre encima, se minimiza con él, sin botón propio en la barra) y tiene un hueco
justo donde está Roblox. No toca el juego: solo su ventana, y al cerrar se la devuelve.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

u = ctypes.WinDLL("user32", use_last_error=True)
gdi = ctypes.windll.gdi32

H = wintypes.HWND
u.FindWindowW.restype = H
u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u.GetWindowLongPtrW.argtypes = [H, ctypes.c_int]
u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
u.SetWindowLongPtrW.argtypes = [H, ctypes.c_int, ctypes.c_ssize_t]
u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u.BeginDeferWindowPos.restype = wintypes.HANDLE
u.DeferWindowPos.restype = wintypes.HANDLE
u.DeferWindowPos.argtypes = [wintypes.HANDLE, H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.UINT]
u.EndDeferWindowPos.argtypes = [wintypes.HANDLE]
u.MonitorFromPoint.restype = wintypes.HANDLE
u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
u.GetForegroundWindow.restype = H
for f in ("IsWindow", "IsWindowVisible", "IsIconic", "IsZoomed"):
    getattr(u, f).argtypes = [H]
u.ShowWindow.argtypes = [H, ctypes.c_int]
u.PostMessageW.argtypes = [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.SetWindowRgn.argtypes = [H, wintypes.HANDLE, wintypes.BOOL]
gdi.CreateRectRgn.restype = wintypes.HANDLE
gdi.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
gdi.DeleteObject.argtypes = [wintypes.HANDLE]

GWL_STYLE, GWL_EXSTYLE, GWLP_HWNDPARENT = -16, -20, -8
WS_CAPTION, WS_THICKFRAME, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00010000
STRIP = WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX
EX_STRIP = 0x100 | 0x200 | 0x1 | 0x20000   # WINDOWEDGE, CLIENTEDGE, DLGMODALFRAME, STATICEDGE
EX_APPWINDOW = 0x40000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
SWP_FRAMECHANGED, SWP_SHOWWINDOW, SWP_NOOWNERZORDER, SWP_NOSENDCHANGING = 0x20, 0x40, 0x200, 0x400


class RECT(ctypes.Structure):
    _fields_ = [("l", wintypes.LONG), ("t", wintypes.LONG), ("r", wintypes.LONG), ("b", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("mon", RECT), ("work", RECT), ("flags", wintypes.DWORD)]


def window_rect(hwnd):
    rc = RECT()
    u.GetWindowRect(H(hwnd), ctypes.byref(rc))
    return rc.l, rc.t, rc.r, rc.b


def client_rect(hwnd):
    rc = RECT()
    u.GetClientRect(H(hwnd), ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    u.ClientToScreen(H(hwnd), ctypes.byref(pt))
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
    """Recorta la ventana de afkore: por el hueco se ve (y se toca) Roblox."""
    if hole is None:
        u.SetWindowRgn(hwnd, None, True)
        return
    full = gdi.CreateRectRgn(0, 0, w, h)
    cut = gdi.CreateRectRgn(*hole)
    gdi.CombineRgn(full, full, cut, 4)  # RGN_DIFF
    gdi.DeleteObject(cut)
    u.SetWindowRgn(hwnd, full, True)  # Windows se queda con la región


def set_shape(hwnd, w, h, hole, button, compact):
    """Forma de afkore con Roblox unido: todo menos el hueco (más el botón de afkore, que va
    encima del juego) o, en modo pequeño, solo ese botón."""
    gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
    bx0, by0, bx1, by1 = button
    btn = gdi.CreateRoundRectRgn(bx0, by0, bx1 + 1, by1 + 1, 12, 12)
    if compact:
        u.SetWindowRgn(hwnd, btn, True)
        return
    full = gdi.CreateRectRgn(0, 0, w, h)
    cut = gdi.CreateRectRgn(*hole)
    gdi.CombineRgn(full, full, cut, 4)  # RGN_DIFF
    gdi.CombineRgn(full, full, btn, 2)  # RGN_OR
    gdi.DeleteObject(cut)
    gdi.DeleteObject(btn)
    u.SetWindowRgn(hwnd, full, True)


def set_taskbar(hwnd, show):
    ex = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, (ex | EX_APPWINDOW) if show else (ex & ~EX_APPWINDOW))


class Dock:
    def __init__(self, title="Roblox"):
        self.title = title
        self.hwnd = None
        self.frame = None    # ventana de afkore colgada de Roblox
        self.size = None
        self.saved = None    # estilo y posición originales de Roblox

    def find(self):
        """La ventana de Roblox. Si ya hay una unida, se queda esa."""
        if self.hwnd and u.IsWindow(self.hwnd):
            return self.hwnd
        h = u.FindWindowW(None, self.title)
        return h if h and u.IsWindowVisible(h) else None

    def fullscreen(self, h):
        l, t, r, b = window_rect(h)
        mon, _ = monitor((l + r) // 2, (t + b) // 2)
        return (l, t, r, b) == mon and not (u.GetWindowLongPtrW(h, GWL_STYLE) & WS_CAPTION)

    def attach(self, frame, x, y, w, h):
        """Coloca Roblox (zona de juego w×h) en x, y y cuelga afkore de él.
        Devuelve "ok", "none" (no está abierto), "fullscreen" o "wait"."""
        hw = self.find()
        if not hw:
            self._lost()
            return "none"
        if hw != self.hwnd:
            self.saved = None
        self.hwnd, self.size = hw, (w, h)
        if u.IsIconic(hw):
            return "wait"           # minimizado: afkore va minimizada con él
        if self.saved is None and self.fullscreen(hw):
            return "fullscreen"
        if u.IsZoomed(hw):
            u.ShowWindow(hw, 9)     # SW_RESTORE
        style = u.GetWindowLongPtrW(hw, GWL_STYLE)
        ex = u.GetWindowLongPtrW(hw, GWL_EXSTYLE)
        if self.saved is None:
            self.saved = (style, ex, window_rect(hw))
        changed = bool(style & STRIP or ex & EX_STRIP)
        if changed:
            u.SetWindowLongPtrW(hw, GWL_STYLE, style & ~STRIP)
            u.SetWindowLongPtrW(hw, GWL_EXSTYLE, ex & ~EX_STRIP)
        self.place(x, y, frame_changed=changed)
        self.hang(frame)
        return "ok" if self.ok(x, y) else "wait"

    def place(self, x, y, frame_changed=False):
        """Roblox con su zona de juego exactamente en x, y (w×h)."""
        hw, (w, h) = self.hwnd, self.size
        if frame_changed:
            u.SetWindowPos(hw, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE |
                           SWP_FRAMECHANGED)
        wl, wt, wr, wb = window_rect(hw)
        cl, ct, cr, cb = client_rect(hw)
        bl, bt = cl - wl, ct - wt                     # borde que pudiera quedar
        bw, bh = (wr - wl) - (cr - cl), (wb - wt) - (cb - ct)
        # NOSENDCHANGING: Roblox pide un tamaño mínimo mayor (816×638); así se respeta el nuestro.
        u.SetWindowPos(hw, None, x - bl, y - bt, w + bw, h + bh,
                       SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOSENDCHANGING)

    def hang(self, frame):
        """afkore colgada de Roblox: siempre encima de él, se minimiza con él, sin botón propio."""
        self.frame = frame
        if u.GetWindowLongPtrW(frame, GWLP_HWNDPARENT) != (self.hwnd or 0):
            set_taskbar(frame, False)
            u.SetWindowLongPtrW(frame, GWLP_HWNDPARENT, self.hwnd)

    def unhang(self):
        f, self.frame = self.frame, None
        if f and u.IsWindow(f):
            u.SetWindowLongPtrW(f, GWLP_HWNDPARENT, 0)
            set_taskbar(f, True)

    def ok(self, x, y):
        hw = self.hwnd
        if not hw or not u.IsWindow(hw) or not u.IsWindowVisible(hw) or u.IsIconic(hw):
            return False
        w, h = self.size
        return client_rect(hw) == (x, y, x + w, y + h)

    def moved(self):
        """Si Roblox se ha movido él solo sin cambiar de tamaño: su nueva esquina."""
        hw = self.hwnd
        if not hw or not u.IsWindow(hw) or u.IsIconic(hw):
            return None
        x0, y0, x1, y1 = client_rect(hw)
        return (x0, y0) if (x1 - x0, y1 - y0) == self.size else None

    def move_both(self, fx, fy, rx, ry):
        """Mueve afkore y Roblox a la vez, en un solo paso: no se separan nunca."""
        hw = self.hwnd
        wl, wt, _, _ = window_rect(hw)
        cl, ct, _, _ = client_rect(hw)
        fl = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
        d = u.BeginDeferWindowPos(2)
        if d:
            d = u.DeferWindowPos(d, self.frame, None, fx, fy, 0, 0, fl)
        if d:
            d = u.DeferWindowPos(d, hw, None, rx - (cl - wl), ry - (ct - wt), 0, 0, fl)
        if d and u.EndDeferWindowPos(d):
            return
        u.SetWindowPos(self.frame, None, fx, fy, 0, 0, fl)
        u.SetWindowPos(hw, None, rx - (cl - wl), ry - (ct - wt), 0, 0, fl)

    def below(self, frame):
        """Roblox justo debajo de afkore (para que por el hueco no se vea otra ventana)."""
        if self.hwnd and u.IsWindow(self.hwnd):
            u.SetWindowPos(self.hwnd, frame, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def minimize(self):
        if self.hwnd and u.IsWindow(self.hwnd):
            u.ShowWindow(self.hwnd, 6)  # SW_MINIMIZE: afkore se va con él

    def close(self):
        if self.hwnd and u.IsWindow(self.hwnd):
            u.PostMessageW(self.hwnd, 0x10, 0, 0)  # WM_CLOSE, como la X de Roblox

    def _lost(self):
        self.unhang()
        self.hwnd = self.saved = None

    def detach(self):
        """Suelta Roblox y lo deja como estaba, con su borde y en su sitio."""
        self.unhang()
        hw, saved = self.hwnd, self.saved
        self.hwnd = self.saved = None
        if not hw or not u.IsWindow(hw) or not saved:
            return
        style, ex, (l, t, r, b) = saved
        u.SetWindowLongPtrW(hw, GWL_STYLE, style)
        u.SetWindowLongPtrW(hw, GWL_EXSTYLE, ex)
        u.SetWindowPos(hw, None, l, t, r - l, b - t, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED |
                       SWP_NOOWNERZORDER)
