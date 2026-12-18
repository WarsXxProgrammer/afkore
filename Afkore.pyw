"""afkore: macros AFK para Roblox por detección de pantalla.

Al elegir un juego, Roblox se pega dentro de la ventana de afkore.
F6 iniciar o parar · F8 cerrar
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from collections import deque

try:
    if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # por monitor v2, como Roblox
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("afkore.app")
except Exception:  # noqa: BLE001
    pass

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageGrab, ImageTk

from afkore import core, dock, update
from afkore.games import GAMES

APP = "afkore"
VERSION = update.local_version()
CREATOR = "cyniclar_"
DISCORD = "https://discord.gg/qpDH8WKeN"
SS = 3

FD, FT, FI, FM = "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe Fluent Icons", "Consolas"
BG, PANEL, CARD, CARD_HI, LINE = "#121317", "#18191e", "#202127", "#292a31", "#2a2b32"
HOLE = "#0c0d10"
TXT, TXT2, TXT3 = "#f2f3f5", "#aeb2bc", "#6f737d"
ACC, ACC_HI = "#ff7a3d", "#ff9461"
OK, WARN, BAD = "#3ecf8e", "#f5b544", "#f0545e"

G_MIN, G_CLOSE, G_MINUS, G_PLUS, G_CHECK = "", "", "", "", ""
G_EGG, G_TRAIN, G_NEXT, G_CHAT = "", "", "", ""
user32 = ctypes.windll.user32

# Medidas (píxeles reales). Roblox siempre con la misma zona de juego: así la detección
# no cambia nunca, y cabe también en una pantalla vertical.
M, HDR = 10, 44
RW, RH = 720, 540
MINI = (12, 64, 46, 98)  # botón de afkore dentro del juego (arriba a la izquierda, bajo el menú de Roblox)
SIDE_W, BOTTOM_H, TALL_PANEL_H = 300, 150, 260
PW = 420

DEFAULTS = {"window": None, "window_small": None, "sound": True, "compact": False, "games": {}}


def layout(kind):
    """Dónde va cada cosa. "wide": panel a la derecha. "tall": panel debajo (pantallas verticales)."""
    hole = (M, HDR, M + RW, HDR + RH)
    if kind == "wide":
        W = M + RW + M + SIDE_W + M
        panel = (M + RW + M, HDR, W - M, HDR + RH)
        bottom = (M, HDR + RH + M, W - M, HDR + RH + M + BOTTOM_H)
    else:
        W = M + RW + M
        panel = (M, HDR + RH + M, W - M, HDR + RH + M + TALL_PANEL_H)
        bottom = (M, panel[3] + M, W - M, panel[3] + M + BOTTOM_H)
    return {"kind": kind, "W": W, "H": bottom[3] + M, "hole": hole, "panel": panel, "bottom": bottom}


def pick_layout(work):
    ww, wh = work[2] - work[0], work[3] - work[1]
    wide, tall = layout("wide"), layout("tall")
    if ww >= wide["W"] and wh >= wide["H"]:
        return "wide"
    if ww >= tall["W"] and wh >= tall["H"]:
        return "tall"
    return "wide"


# ============================================================ imágenes
def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    a, b, t = hexrgb(a), hexrgb(b), max(0.0, min(1.0, t))
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


_cache = {}


def rr(w, h, r, fill, outline=None, width=1):
    """Rectángulo redondeado suavizado (cacheado)."""
    key = (w, h, r, fill, outline, width)
    if key not in _cache:
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if outline:
            d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), r * SS, fill=hexrgb(outline))
            o = width * SS
            d.rounded_rectangle((o, o, w * SS - 1 - o, h * SS - 1 - o), max(1, (r - width) * SS),
                                fill=hexrgb(fill) if fill else (0, 0, 0, 0))
        else:
            d.rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), r * SS, fill=hexrgb(fill))
        _cache[key] = ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))
    return _cache[key]


def rounded_photo(path, size, r):
    im = Image.open(path).convert("RGBA")
    s = min(im.size)
    im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2))
    im = im.resize((size * SS, size * SS), Image.LANCZOS)
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r * SS, fill=255)
    im.putalpha(m)
    return ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))


def round_photo(path, size):
    return rounded_photo(path, size, size // 2)


# ============================================================ zonas
class ZoneWizard:
    """Captura Roblox y pide rodear el botón THROW o la barra (plan B si no los encuentra solo)."""

    def __init__(self, app, key):
        self.app, self.g, self.key = app, app.sel, key
        self.text, self.action = self.g.zone_steps[key]
        self.top = None
        self.rect = core.client_rect(self.g.window_title)
        if not self.rect or not app.docked:
            app.log("Pega Roblox primero y ponte en la zona de tirar", WARN)
            return
        app.wizard_on = True
        core.focus_roblox()
        app.root.after(300, self._maybe_key)

    def _grab(self):
        self.rect = core.client_rect(self.g.window_title) or self.rect
        return ImageGrab.grab(bbox=self.rect, all_screens=True).convert("RGB")

    def _maybe_key(self):
        if self.action == "key_e":
            # Pulsar E solo si se ve el botón THROW: con la barra ya fuera, E la lanzaría.
            press = True
            if self.g.has_zone("throw"):
                try:
                    press = self.g.throw_on_screen(np.asarray(self._grab())[..., ::-1].copy())
                except Exception:  # noqa: BLE001
                    press = True
            if press:
                core.tap_key(0x12)
                self.app.root.after(900, self._capture)
                return
        self.app.root.after(50, self._capture)

    def _capture(self):
        try:
            shot = self._grab()
            x0, y0, x1, y1 = self.rect
        except Exception as e:  # noqa: BLE001
            return self._end(f"No pude capturar la pantalla: {e}")
        self.img = shot
        self.shot = np.asarray(shot)[..., ::-1].copy()  # BGR, como la captura del macro
        w, h = x1 - x0, y1 - y0
        t = self.top = tk.Toplevel(self.app.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.geometry(f"{w}x{h}+{x0}+{y0}")
        c = self.c = tk.Canvas(t, width=w, height=h, highlightthickness=0, bg="#000000", cursor="crosshair")
        c.pack()
        self.dim = ImageTk.PhotoImage(ImageEnhance.Brightness(shot).enhance(0.45))
        c.create_image(0, 0, image=self.dim, anchor="nw")
        self.crop_item = c.create_image(0, 0, anchor="nw")
        self.box = c.create_rectangle(0, 0, 0, 0, outline=ACC, width=2, state="hidden")
        sub = "Arrastra un recuadro · R repetir · Esc cancelar"
        fb, fs = tkfont.Font(family=FT, size=10, weight="bold"), tkfont.Font(family=FT, size=8)
        bw = min(w - 16, max(fb.measure(self.text), fs.measure(sub)) + 40)
        c.create_image(w // 2, 10, image=rr(bw, 50, 12, BG, outline=ACC), anchor="n")
        c.create_text(w // 2, 25, text=self.text, fill=TXT, font=fb, width=bw - 20)
        c.create_text(w // 2, 45, text=sub, fill=TXT2, font=fs)
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        t.bind("<Escape>", lambda e: self._end("Zona cancelada"))
        t.bind("<Button-3>", lambda e: self._end("Zona cancelada"))
        t.bind("<KeyPress-r>", lambda e: self._retry())
        t.focus_force()

    def _retry(self):
        self.top.destroy()
        self.top = None
        core.focus_roblox()
        self.app.root.after(250, self._maybe_key)

    def _press(self, e):
        self.p0 = (e.x, e.y)

    def _drag(self, e):
        x0, y0 = self.p0
        a, b = (min(x0, e.x), min(y0, e.y)), (max(x0, e.x), max(y0, e.y))
        self.c.coords(self.box, *a, *b)
        self.c.itemconfigure(self.box, state="normal")
        if b[0] - a[0] > 1 and b[1] - a[1] > 1:
            self.crop = ImageTk.PhotoImage(self.img.crop((*a, *b)))
            self.c.itemconfigure(self.crop_item, image=self.crop)
            self.c.coords(self.crop_item, *a)

    def _release(self, e):
        x0, y0 = self.p0
        r = (min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y))
        if r[2] - r[0] < 6 or r[3] - r[1] < 6:
            return
        x0, y0, x1, y1 = self.rect
        err = self.g.apply_zone(self.key, (x1 - x0, y1 - y0), r, self.shot)
        core.save_config(self.app.cfg)
        name = "THROW" if self.key == "throw" else "Barra"
        self._end(err, ok=f"Zona {name} guardada" if not err else None)

    def _end(self, err=None, ok=None):
        if self.top:
            self.top.destroy()
        self.app.wizard_on = False
        self.app.build()
        self.app.log(err or ok, WARN if err else OK)


# ================================================================ app
class App:
    def __init__(self):
        self.cfg = core.load_config(DEFAULTS)
        self.games = []
        for G in GAMES:
            gcfg = self.cfg["games"].setdefault(G.id, {})
            for k, v in G.defaults.items():
                gcfg.setdefault(k, v)
            gcfg.setdefault("totals", {})
            self.games.append(G(gcfg))
        self.sel = None
        self.runner = core.Runner()
        self.dock = dock.Dock()

        r = self.root = tk.Tk()
        r.tk.call("tk", "scaling", 96 / 72)
        r.title(APP)
        r.configure(bg=BG)
        r.overrideredirect(True)
        r.geometry(f"{PW}x300+-4000+-4000")
        self.icon = ImageTk.PhotoImage(Image.open(core.ASSETS / "afkore_mark.png").resize((64, 64)))
        r.iconphoto(True, self.icon)
        c = self.c = tk.Canvas(r, bg=BG, highlightthickness=0)
        c.pack(fill="both", expand=True)

        self.img = {
            "mark": ImageTk.PhotoImage(Image.open(core.ASSETS / "afkore_mark.png").resize((22, 22), Image.LANCZOS)),
            "mark_l": ImageTk.PhotoImage(Image.open(core.ASSETS / "afkore_mark.png").resize((26, 26),
                                                                                            Image.LANCZOS)),
            "av_s": round_photo(core.ASSETS / "avatar.png", 22),
        }
        for g in self.games:
            self.img["logo_xs_" + g.id] = rounded_photo(core.ASSETS / g.logo, 20, 5)
            self.img["logo_m_" + g.id] = rounded_photo(core.ASSETS / g.logo, 48, 11)

        self.view = None
        self.kind = None
        self.L = None
        self.keys, self.hover = {}, {}
        self.wizard_on = False
        self.upd_info, self.upd_state, self.restart = None, "", False
        self.logs = deque(maxlen=60)
        self.last_hint, self.last_why, self.was_running = None, None, False
        self.docked, self.dock_state, self.dock_t, self.dock_fail = False, "search", 0.0, 0
        self._drag_pos = None
        self.f11_t = 0.0
        self.t_start, self.run_secs = None, 0.0
        self.stat_seen, self.save_t = {}, 0.0
        self.pulse = 0.0
        threading.Thread(target=lambda: setattr(self, "upd_info", update.check()), daemon=True).start()
        threading.Thread(target=ensure_shortcuts, args=(self.cfg,), daemon=True).start()

        # Recuadro de Roblox: mientras no está, dice qué hacer; luego es un hueco por el que se ve Roblox
        self.host = tk.Frame(r, bg=HOLE, width=RW, height=RH, highlightthickness=0, bd=0)
        self.ph1 = tk.Label(self.host, text="", bg=HOLE, fg=TXT, font=(FD, 14, "bold"))
        self.ph2 = tk.Label(self.host, text="", bg=HOLE, fg=TXT2, font=(FT, 9), wraplength=RW - 120,
                            justify="center")
        for w in (self.ph1, self.ph2):
            w.bind("<Button-1>", lambda e: self._fix_fullscreen(force=True))
        self._win32()
        r.bind("<FocusIn>", lambda e: self._roblox_below())
        self.picker()
        self.tick()
        r.mainloop()

    # ------------------------------------------------------- ventana
    def _win32(self):
        self.root.update_idletasks()
        self.hwnd = user32.GetParent(self.root.winfo_id())
        ex = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, (ex & ~0x80) | 0x40000)  # sale en la barra de tareas
        self.root.withdraw()
        self.root.after(10, self.root.deiconify)

    def _place(self, w, h, x, y):
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.c.configure(width=w, height=h)

    def _minimize(self):
        if self.docked:
            self.dock.minimize()   # afkore se minimiza con Roblox: son una pieza
        else:
            user32.ShowWindow(self.hwnd, 6)

    def _pos(self):
        l, t, _, _ = dock.window_rect(self.hwnd)
        return l, t

    def _move_to(self, x, y):
        """Mueve afkore (y Roblox con ella si está unido) a x, y."""
        if self.view == "main" and self.docked:
            hx, hy = self.L["hole"][:2]
            self.dock.move_both(x, y, x + hx, y + hy)
        else:
            user32.SetWindowPos(self.hwnd, None, x, y, 0, 0, 0x1 | 0x4 | 0x10)

    def _drag_start(self, e):
        x, y = self._pos()
        self._drag = (e.x_root - x, e.y_root - y)
        self._drag_pos = None

    def _drag_move(self, e):
        x, y = e.x_root - self._drag[0], e.y_root - self._drag[1]
        self._drag_pos = (x, y)
        self._move_to(x, y)

    def _small(self):
        return self.view == "main" and self.docked and self.cfg["compact"]

    def _fit(self, x, y, L, small):
        """Posición que cabe en la pantalla. En modo pequeño solo cuenta Roblox (lo que se ve),
        así se puede llevar a cualquier sitio; con la interfaz, que quepa entera."""
        hx0, hy0, hx1, hy1 = L["hole"]
        if small:
            _, work = dock.monitor(x + (hx0 + hx1) // 2, y + (hy0 + hy1) // 2)
            return (max(work[0] - hx0, min(x, work[2] - hx1)),
                    max(work[1] - hy0, min(y, work[3] - hy1)), work)
        _, work = dock.monitor(x + L["W"] // 2, y + 20)
        return max(work[0], min(x, work[2] - L["W"])), max(work[1], min(y, work[3] - L["H"])), work

    def _drag_end(self, e):
        if self.view != "main":
            return
        x, y = self._drag_pos or self._pos()
        self._drag_pos = None
        small = self._small()
        _, _, work = self._fit(x, y, self.L, small)
        kind = pick_layout(work)
        L = layout(kind) if kind != self.kind else self.L
        if kind != self.kind and small:
            # Otra pantalla en modo pequeño: Roblox se queda donde lo sueltas y la interfaz
            # (escondida) se recoloca alrededor según la nueva forma.
            ox, oy = self.L["hole"][0] - L["hole"][0], self.L["hole"][1] - L["hole"][1]
            x, y = x + ox, y + oy
        if kind != self.kind:
            self.kind, self.L = kind, L
        cx, cy, _ = self._fit(x, y, L, small)
        self.cfg["window_small" if small else "window"] = {"x": cx, "y": cy, "kind": kind}
        core.save_config(self.cfg)
        if kind != getattr(self, "_built_kind", None):
            self.build(cx, cy)
        elif (cx, cy) != self._pos():
            self._move_to(cx, cy)

    def _hoverable(self, items, on_enter, on_leave, on_click, right=None):
        for it in items:
            self.c.tag_bind(it, "<Enter>", lambda e: (on_enter(), self.c.configure(cursor="hand2")))
            self.c.tag_bind(it, "<Leave>", lambda e: (on_leave(), self.c.configure(cursor="")))
            self.c.tag_bind(it, "<Button-1>", lambda e: on_click())
            if right:
                self.c.tag_bind(it, "<Button-3>", lambda e: right())

    def _button(self, x, y, w, h, text, fn, fill=CARD, hi=CARD_HI, fg=TXT2, font=(FT, 9), outline=None, right=None,
                r=7):
        c = self.c
        b = c.create_image(x, y, image=rr(w, h, r, fill, outline=outline), anchor="nw")
        t = c.create_text(x + w // 2, y + h // 2, text=text, fill=fg, font=font)
        self._hoverable((b, t), lambda: c.itemconfigure(b, image=rr(w, h, r, hi, outline=outline)),
                        lambda: c.itemconfigure(b, image=rr(w, h, r, fill, outline=outline)), fn, right)
        return b, t

    def _drag_zone(self, x0, y0, x1, y1):
        z = self.c.create_rectangle(x0, y0, x1, y1, fill="", outline="")
        self.c.tag_bind(z, "<ButtonPress-1>", self._drag_start)
        self.c.tag_bind(z, "<B1-Motion>", self._drag_move)
        self.c.tag_bind(z, "<ButtonRelease-1>", self._drag_end)

    def _window_buttons(self, W):
        c = self.c
        for i, (glyph, fn, hover) in enumerate([(G_CLOSE, self._close_all, BAD), (G_MIN, self._minimize, CARD_HI)]):
            x0 = W - 44 * (i + 1)
            bg = c.create_rectangle(x0, 0, x0 + 44, HDR - 4, fill=BG, outline="")
            gl = c.create_text(x0 + 22, (HDR - 4) // 2, text=glyph, fill=TXT2, font=(FI, 9))
            self._hoverable((bg, gl),
                            lambda b=bg, g=gl, h=hover: (c.itemconfigure(b, fill=h), c.itemconfigure(g, fill=TXT)),
                            lambda b=bg, g=gl: (c.itemconfigure(b, fill=BG), c.itemconfigure(g, fill=TXT2)), fn)
        return W - 88

    def _discord(self, x_right, y):
        """Botón de Discord terminado en x_right. Devuelve su borde izquierdo."""
        c = self.c
        w = 86
        x = x_right - w
        b = c.create_image(x, y, image=rr(w, 26, 13, CARD), anchor="nw")
        g = c.create_text(x + 18, y + 13, text=G_CHAT, fill="#8c9eff", font=(FI, 9))
        t = c.create_text(x + 31, y + 13, text="Discord", fill=TXT2, font=(FT, 9, "bold"), anchor="w")
        self._hoverable((b, g, t), lambda: c.itemconfigure(b, image=rr(w, 26, 13, CARD_HI)),
                        lambda: c.itemconfigure(b, image=rr(w, 26, 13, CARD)), lambda: webbrowser.open(DISCORD))
        return x

    def _credit(self, x_right, y):
        c = self.c
        f = tkfont.Font(family=FT, size=9)
        w = f.measure(CREATOR) + 36
        x = x_right - w
        c.create_image(x, y + 2, image=self.img["av_s"], anchor="nw")
        c.create_text(x + 29, y + 13, text=CREATOR, fill=TXT2, font=(FT, 9), anchor="w")
        return x

    # -------------------------------------------------------- elegir
    def picker(self):
        """Ventana pequeña, encima de todo, para elegir el juego."""
        self.view, self.sel = "picker", None
        self._undock()
        c = self.c
        c.delete("all")
        n = len(self.games)
        ph = 132 + n * 76 + 34 + 56
        _, work = dock.monitor(*dock.cursor())
        x = (work[0] + work[2] - PW) // 2
        y = (work[1] + work[3] - ph) // 2
        self._place(PW, ph, x, y)
        self.root.attributes("-topmost", True)
        c.create_rectangle(0, 0, PW - 1, ph - 1, outline=LINE, fill=BG)
        self._drag_zone(0, 0, PW - 44, 48)
        c.create_image(18, 13, image=self.img["mark_l"], anchor="nw")
        c.create_text(52, 26, text=APP, fill=TXT, font=(FD, 13, "bold"), anchor="w")
        c.create_text(52 + tkfont.Font(family=FD, size=13, weight="bold").measure(APP) + 8, 28, text=f"v{VERSION}",
                      fill=TXT3, font=(FT, 8), anchor="w")
        bg = c.create_rectangle(PW - 44, 1, PW - 1, 44, fill=BG, outline="")
        gl = c.create_text(PW - 22, 23, text=G_CLOSE, fill=TXT2, font=(FI, 9))
        self._hoverable((bg, gl), lambda: (c.itemconfigure(bg, fill=BAD), c.itemconfigure(gl, fill=TXT)),
                        lambda: (c.itemconfigure(bg, fill=BG), c.itemconfigure(gl, fill=TXT2)), self._quit)

        c.create_text(22, 78, text="Elige un juego", fill=TXT, font=(FD, 19, "bold"), anchor="w")
        c.create_text(22, 104, text="Roblox se unirá a afkore. Ábrelo antes o después.", fill=TXT2,
                      font=(FT, 9), anchor="w")
        y = 128
        for g in self.games:
            w = PW - 40
            b = c.create_image(20, y, image=rr(w, 68, 12, CARD), anchor="nw")
            lg = c.create_image(30, y + 10, image=self.img["logo_m_" + g.id], anchor="nw")
            t1 = c.create_text(92, y + 25, text=g.name, fill=TXT, font=(FT, 11, "bold"), anchor="w")
            t2 = c.create_text(92, y + 45, text=" · ".join(m[1] for m in g.modes), fill=TXT3, font=(FT, 9),
                               anchor="w")
            ch = c.create_text(20 + w - 22, y + 34, text=G_NEXT, fill=TXT3, font=(FI, 10))
            self._hoverable((b, lg, t1, t2, ch),
                            lambda b=b, ch=ch: (c.itemconfigure(b, image=rr(w, 68, 12, CARD_HI)),
                                                c.itemconfigure(ch, fill=ACC)),
                            lambda b=b, ch=ch: (c.itemconfigure(b, image=rr(w, 68, 12, CARD)),
                                                c.itemconfigure(ch, fill=TXT3)),
                            lambda gg=g: self.open_game(gg))
            y += 76
        c.create_text(PW // 2, y + 10, text="Más juegos muy pronto", fill=TXT3, font=(FT, 9))
        fy = ph - 46
        c.create_line(1, fy - 10, PW - 1, fy - 10, fill=LINE)
        c.create_image(22, fy + 2, image=self.img["av_s"], anchor="nw")
        c.create_text(52, fy + 13, text=f"Hecho por {CREATOR}", fill=TXT2, font=(FT, 9), anchor="w")
        self._discord(PW - 20, fy)

    def open_game(self, g):
        self.sel = g
        self.root.attributes("-topmost", False)
        cx, cy = self.root.winfo_x() + PW // 2, self.root.winfo_y() + 150
        pos = self.cfg.get("window") or {}
        if "x" in pos:
            mon, _ = dock.monitor(pos["x"] + 50, pos["y"] + 20)
            if mon[0] <= pos["x"] + 50 < mon[2] and mon[1] <= pos["y"] + 20 < mon[3]:
                cx, cy = pos["x"] + 50, pos["y"] + 20
        _, work = dock.monitor(cx, cy)
        self.kind = pick_layout(work)
        self.L = L = layout(self.kind)
        if "x" in pos and (cx, cy) == (pos["x"] + 50, pos["y"] + 20):
            x, y = pos["x"], pos["y"]
        else:
            x, y = (work[0] + work[2] - L["W"]) // 2, (work[1] + work[3] - L["H"]) // 2
        x = max(work[0], min(x, work[2] - L["W"]))
        y = max(work[1], min(y, work[3] - L["H"]))
        self.view = "main"
        self.logs.clear()
        self.run_secs, self.stat_seen = 0.0, dict(g.stats)
        self.log(f"{g.name} elegido")
        self.dock_state, self.dock_t, self.dock_fail = "search", 0.0, 0
        self.build(x, y)

    # ---------------------------------------------------- ventana principal
    def build(self, x=None, y=None):
        if self.view != "main":
            return
        L, g, c = self.L, self.sel, self.c
        if x is None:
            x, y = self._pos()
        W, H = L["W"], L["H"]
        ed = getattr(self, "_editing", None)
        if ed is not None:  # un número a medio escribir: se descarta
            self._editing = None
            try:
                ed.destroy()
            except tk.TclError:
                pass
        c.delete("all")
        self.hover = {}
        self._place(W, H, x, y)
        c.create_rectangle(0, 0, W - 1, H - 1, outline=LINE, fill=BG)

        # Cabecera
        right = self._window_buttons(W)
        self._drag_zone(0, 0, right, HDR - 4)
        c.create_image(14, 11, image=self.img["mark"], anchor="nw")
        c.create_text(44, 22, text=APP, fill=TXT, font=(FD, 12, "bold"), anchor="w")
        vx = 44 + tkfont.Font(family=FD, size=12, weight="bold").measure(APP) + 7
        self.upd_t = c.create_text(vx, 23, text=f"v{VERSION}", fill=TXT3, font=(FT, 8), anchor="w")
        c.tag_bind(self.upd_t, "<Enter>", lambda e: self.upd_info and c.configure(cursor="hand2"))
        c.tag_bind(self.upd_t, "<Leave>", lambda e: c.configure(cursor=""))
        c.tag_bind(self.upd_t, "<Button-1>", lambda e: self._update())
        gx = 190
        fw = tkfont.Font(family=FT, size=9).measure(g.name)
        c.create_image(gx, 9, image=rr(fw + 44, 26, 13, CARD), anchor="nw")
        c.create_image(gx + 4, 12, image=self.img["logo_xs_" + g.id], anchor="nw")
        c.create_text(gx + 31, 22, text=g.name, fill=TXT2, font=(FT, 9), anchor="w")
        dx = self._discord(right - 8, 9)
        self._credit(dx - 12, 9)

        # Recuadro de Roblox
        hx0, hy0, hx1, hy1 = L["hole"]
        c.create_rectangle(hx0 - 1, hy0 - 1, hx1, hy1, outline=LINE, fill=HOLE)
        self._built_kind = self.kind
        self._draw_mini()

        self._panel()
        self._bottom()
        self._paint_btn()
        self.root.update_idletasks()
        self.hwnd = user32.GetParent(self.root.winfo_id())
        if self.docked:
            self.dock.place(x + hx0, y + hy0)
        self._ph_key = None
        self._placeholder()
        self.dock_t = 0.0

    def _panel(self):
        c, g, L = self.c, self.sel, self.L
        x0, y0, x1, y1 = L["panel"]
        c.create_image(x0, y0, image=rr(x1 - x0, y1 - y0, 12, PANEL), anchor="nw")
        P = 16
        vertical = L["kind"] == "wide"
        if vertical:
            mx, my, mw = x0 + P, y0 + P, x1 - x0 - 2 * P
            sx, sw, sy1 = mx, mw, y1 - P
        else:
            half = (x1 - x0) // 2
            mx, my, mw = x0 + P, y0 + P, half - P - 8
            sx, sw, sy1 = x0 + half + 8, half - P - 8, y1 - P

        # Modos
        c.create_text(mx, my + 6, text="MODO", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
        y = my + 20
        ch = 58 if vertical else 50
        for mid, title, desc in g.modes:
            sel = g.cfg["mode"] == mid
            fill, out = ("#261d18", ACC) if sel else (CARD, LINE)
            bg = c.create_image(mx, y, image=rr(mw, ch, 10, fill, outline=out), anchor="nw")
            gl = c.create_text(mx + 22, y + ch // 2, text=G_EGG if mid == "egg" else G_TRAIN,
                               fill=ACC if sel else TXT3, font=(FI, 12))
            if vertical:
                t = c.create_text(mx + 44, y + 20, text=title, fill=TXT, font=(FT, 10, "bold"), anchor="w")
                d = c.create_text(mx + 44, y + 39, text=desc, fill=TXT3, font=(FT, 8), anchor="w")
            else:
                t = c.create_text(mx + 44, y + ch // 2, text=title, fill=TXT, font=(FT, 10, "bold"), anchor="w")
                d = t
            rad = c.create_oval(mx + mw - 30, y + ch // 2 - 8, mx + mw - 14, y + ch // 2 + 8,
                                outline=ACC if sel else "#4a4b53", width=2, fill=ACC if sel else "")
            if sel:
                c.create_text(mx + mw - 22, y + ch // 2, text=G_CHECK, fill=PANEL, font=(FI, 7))
            else:
                self._hoverable((bg, gl, t, d, rad),
                                lambda b=bg: c.itemconfigure(b, image=rr(mw, ch, 10, CARD_HI, outline="#44454d")),
                                lambda b=bg: c.itemconfigure(b, image=rr(mw, ch, 10, CARD, outline=LINE)),
                                lambda m=mid: self._mode(m))
            y += ch + 8

        # Opciones del modo (debajo de los modos en vertical; a la derecha en horizontal)
        if vertical:
            oy, ox, ow = y + 14, mx, mw
        else:
            oy, ox, ow = my, sx, sw
        if g.cfg["mode"] == "egg":
            c.create_text(ox, oy + 6, text="AJUSTE DE LA BARRA", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            bx = ox + ow - 110
            self._button(bx, oy - 6, 26, 24, G_MINUS, lambda: self._offset(-1), font=(FI, 8))
            self.off_t = c.create_text(bx + 55, oy + 6, text="", fill=TXT, font=(FT, 9, "bold"))
            self._button(bx + 84, oy - 6, 26, 24, G_PLUS, lambda: self._offset(1), font=(FI, 8))
            self._offset(0)
            zy = oy + 30
            c.create_text(ox, zy + 6, text="ZONAS", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            for j, (key, label) in enumerate([("throw", "THROW"), ("bar", "Barra")]):
                has = g.has_zone(key)
                self._button(ox + ow - 128 + j * 66, zy - 6, 62, 24, label, lambda k=key: self._zones(k),
                             fg=TXT if has else TXT2, font=(FT, 8, "bold"), outline=OK if has else None,
                             right=lambda k=key: self._zones_reset(k))
            # Auto vender
            vy = zy + 30
            c.create_text(ox, vy + 6, text="AUTO VENDER", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            bx = ox + ow - 130
            self._button(bx, vy - 6, 26, 24, G_MINUS, lambda: self._sell_every(-5), font=(FI, 8))
            self.sell_t = self._num_field(bx + 30, vy - 6, 70, lambda: self.sel.cfg.get("sell_every", 0), 0, 500,
                                          self._sell_every_set)
            self._button(bx + 104, vy - 6, 26, 24, G_PLUS, lambda: self._sell_every(5), font=(FI, 8))
            qy = vy + 30
            c.create_text(ox, qy + 6, text="SE QUEDAN", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            self._button(ox + 74, qy - 6, 58, 24, "Probar", self._sell_test, font=(FT, 8, "bold"))
            self._button(bx, qy - 6, 26, 24, G_MINUS, lambda: self._sell_keep(-1), font=(FI, 8))
            self.keep_t = self._num_field(bx + 30, qy - 6, 70, lambda: self.sel.cfg.get("sell_keep", 5), 0, 50,
                                          self._sell_keep_set)
            self._button(bx + 104, qy - 6, 26, 24, G_PLUS, lambda: self._sell_keep(1), font=(FI, 8))
            py = qy + 30
            c.create_text(ox, py + 6, text="MEJOR PET", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            self._button(bx, py - 6, 26, 24, G_MINUS, lambda: self._best_pos(-1), font=(FI, 8))
            self.best_t = self._num_field(bx + 30, py - 6, 70, lambda: self.sel.cfg.get("best_pos", 3), 0, 12,
                                          self._best_pos_set)
            self._button(bx + 104, py - 6, 26, 24, G_PLUS, lambda: self._best_pos(1), font=(FI, 8))
            self._sell_every(0)
            self._sell_keep(0)
            self._best_pos(0)
        else:
            self.off_t = None
            c.create_text(ox, oy, text="Pulsa cada x2 morado en cuanto sale mientras entrenas.", fill=TXT3,
                          font=(FT, 9), anchor="nw", width=ow)

        if vertical:
            ky = oy + (164 if g.cfg["mode"] == "egg" else 50)
            c.create_text(ox, ky + 6, text="ATAJOS", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
            for i, (k, t) in enumerate([("F6", "Iniciar/parar"), ("F8", "Cerrar afkore")]):
                xx, yy = ox + i * (ow // 2), ky + 26
                c.create_image(xx, yy - 11, image=rr(30, 22, 6, CARD, outline=LINE), anchor="nw")
                c.create_text(xx + 15, yy, text=k, fill=TXT2, font=(FT, 8, "bold"))
                c.create_text(xx + 38, yy, text=t, fill=TXT2, font=(FT, 9), anchor="w")

        # Estado y botón
        by = sy1 - 46
        self.btn = c.create_image(sx, by, image=rr(sw, 46, 10, ACC), anchor="nw")
        self.btn_t = c.create_text(sx + sw // 2 - 14, by + 23, text="Iniciar", fill="#1a1006", font=(FD, 12, "bold"))
        self.btn_k_bg = c.create_image(sx + sw // 2 + 26, by + 12, image=rr(30, 22, 6, "#e0602a"), anchor="nw")
        self.btn_k = c.create_text(sx + sw // 2 + 41, by + 23, text="F6", fill="#1a1006", font=(FT, 8, "bold"))
        self._hoverable((self.btn, self.btn_t, self.btn_k_bg, self.btn_k),
                        lambda: self._btn_hover(True), lambda: self._btn_hover(False), self._toggle)
        self.hover_btn = False
        st = by - 70 if vertical else by - 58
        self.st_dot = c.create_oval(sx, st + 4, sx + 8, st + 12, fill=TXT3, outline="")
        self.st_phase = c.create_text(sx + 16, st + 8, text="", fill=TXT, font=(FT, 10, "bold"), anchor="w")
        self.st_meta = c.create_text(sx + sw, st + 8, text="", fill=TXT3, font=(FT, 8), anchor="e")
        self.st_hint = c.create_text(sx, st + 24, text="", fill=TXT2, font=(FT, 9), anchor="nw", width=sw)

    def _bottom(self):
        c, g, L = self.c, self.sel, self.L
        x0, y0, x1, y1 = L["bottom"]
        W = x1 - x0
        c.create_image(x0, y0, image=rr(W, y1 - y0, 12, PANEL), anchor="nw")
        fr = [0.38, 0.22, 0.25, 0.15]
        xs = [x0]
        for f in fr:
            xs.append(xs[-1] + int(W * f))
        xs[-1] = x1
        titles = ["Proceso", "Ajustes", "Estadísticas", "Webhooks"]
        for i, t in enumerate(titles):
            if i:
                c.create_line(xs[i], y0 + 12, xs[i], y1 - 12, fill=LINE)
            c.create_text(xs[i] + 16, y0 + 20, text=t, fill=TXT, font=(FT, 10, "bold"), anchor="w")

        # Proceso: las últimas líneas de lo que va haciendo
        self.log_box = (xs[0] + 16, y0 + 38, xs[1] - 12, y1 - 10)
        self.log_items = []
        n = (y1 - 10 - (y0 + 38)) // 16
        for i in range(n):
            self.log_items.append(c.create_text(xs[0] + 16, y0 + 44 + i * 16, text="", fill=TXT2, font=(FM, 8),
                                                anchor="w"))
        self._paint_log()

        # Ajustes
        bx, bw = xs[1] + 14, xs[2] - xs[1] - 28
        opts = [("Cambiar de juego", self._change_game),
                ("Sonido: " + ("sí" if self.cfg["sound"] else "no"), self._sound),
                ("Abrir carpeta", lambda: os.startfile(str(core.DATA))),
                ("Ver informe", self._open_report)]
        for i, (text, fn) in enumerate(opts):
            self._button(bx, y0 + 36 + i * 27, bw, 23, text, fn, font=(FT, 8))

        # Estadísticas: sesión y total
        sx0, sx1 = xs[2] + 16, xs[3] - 16
        c.create_text(sx1 - 58, y0 + 40, text="Sesión", fill=TXT3, font=(FT, 8), anchor="e")
        c.create_text(sx1, y0 + 40, text="Total", fill=TXT3, font=(FT, 8), anchor="e")
        rows = [("throws", "Huevos"), ("perfect", "PERFECT"), ("x2", "Clics x2")]
        if g.cfg["mode"] == "train":
            rows = [("x2", "Clics x2"), ("time", "Tiempo")]
        self.stat_items = {}
        for i, (k, lab) in enumerate(rows):
            yy = y0 + 62 + i * 22
            c.create_text(sx0, yy, text=lab, fill=TXT2, font=(FT, 9), anchor="w")
            a = c.create_text(sx1 - 58, yy, text="0", fill=TXT, font=(FT, 9, "bold"), anchor="e")
            b = c.create_text(sx1, yy, text="0", fill=TXT2, font=(FT, 9), anchor="e")
            self.stat_items[k] = (a, b)

        # Webhooks (más adelante)
        wx = xs[3] + 16
        c.create_image(wx, y0 + 38, image=rr(16, 16, 4, CARD, outline=LINE), anchor="nw")
        c.create_text(wx + 24, y0 + 46, text="Activar", fill=TXT3, font=(FT, 9), anchor="w")
        c.create_text(wx, y0 + 70, text="Próximamente: avisos en tu Discord.", fill=TXT3, font=(FT, 8),
                      anchor="nw", width=xs[4] - wx - 12)

    # -------------------------------------------------------- acciones
    def log(self, text, col=TXT2):
        if not text or (self.logs and self.logs[-1][1] == text):
            return
        self.logs.append((time.strftime("%H:%M:%S"), text, col))
        if self.view == "main":
            self._paint_log()

    def _paint_log(self):
        items = getattr(self, "log_items", [])
        if not items:
            return
        x0, _, x1, _ = self.log_box
        maxc = max(10, (x1 - x0) // 6 - 10)
        lines = list(self.logs)[-len(items):]
        lines = [None] * (len(items) - len(lines)) + lines
        for it, ln in zip(items, lines):
            if ln is None:
                self.c.itemconfigure(it, text="")
                continue
            t, text, col = ln
            text = text if len(text) <= maxc else text[:maxc - 1] + "…"
            self.c.itemconfigure(it, text=f"{t}  {text}", fill=col)

    def _btn_hover(self, on):
        self.hover_btn = on
        self._paint_btn()

    def _paint_btn(self):
        if self.view != "main":
            return
        run = self.runner.running
        col = BAD if run else (ACC if self.docked else "#3a3b42")
        if self.hover_btn and (run or self.docked):
            col = mix(col, "#ffffff", 0.12)
        sw = (self.L["panel"][2] - self.L["panel"][0]) - 32
        if self.L["kind"] != "wide":
            sw = (self.L["panel"][2] - self.L["panel"][0]) // 2 - 24
        fg = "#1a1006" if (run or self.docked) else TXT3
        self.c.itemconfigure(self.btn, image=rr(sw, 46, 10, col))
        self.c.itemconfigure(self.btn_t, text="Detener" if run else "Iniciar", fill=fg)
        self.c.itemconfigure(self.btn_k_bg, image=rr(30, 22, 6, mix(col, "#000000", 0.14)))
        self.c.itemconfigure(self.btn_k, fill=fg)

    def _mode(self, m):
        if self.runner.running:
            return
        self.sel.cfg["mode"] = m
        core.save_config(self.cfg)
        self.build()

    def _offset(self, d):
        g = self.sel
        g.cfg["bar_offset_ms"] = max(-30, min(30, g.cfg["bar_offset_ms"] + d))
        v = g.cfg["bar_offset_ms"]
        if self.off_t:
            self.c.itemconfigure(self.off_t, text=f"{v:+d} ms" if v else "0 ms")
        if d:
            self.log("Ajuste: positivo = clic más tarde, negativo = antes")
            core.save_config(self.cfg)

    def _num_field(self, x, y, w, get, lo, hi, setter):
        """Número que se puede escribir: clic encima, escribe y Enter."""
        c = self.c
        bg = c.create_image(x, y, image=rr(w, 24, 6, CARD, outline=LINE), anchor="nw")
        t = c.create_text(x + w // 2, y + 12, text="", fill=TXT, font=(FT, 9, "bold"))

        def edit():
            if getattr(self, "_editing", None):
                return
            e = tk.Entry(c, width=5, justify="center", bg=CARD_HI, fg=TXT, insertbackground=TXT, relief="flat",
                         font=(FT, 10, "bold"), highlightthickness=1, highlightcolor=ACC, highlightbackground=ACC)
            e.insert(0, str(get()))
            win = c.create_window(x + w // 2, y + 12, window=e, width=w - 4, height=22)
            self._editing = e
            done = {"v": False}

            def finish(save):
                if done["v"]:
                    return
                done["v"] = True
                try:
                    txt = e.get().strip()
                    c.delete(win)
                    e.destroy()
                except tk.TclError:  # la ventana se rehízo mientras escribías
                    return
                if self._editing is e:
                    self._editing = None
                if save:
                    try:
                        v = int(txt)
                    except ValueError:
                        self.log(f"Escribe un número del {lo} al {hi}", WARN)
                        return
                    setter(max(lo, min(hi, v)), True)

            e.bind("<Return>", lambda ev: finish(True))
            e.bind("<KP_Enter>", lambda ev: finish(True))
            e.bind("<Escape>", lambda ev: finish(False))
            e.bind("<FocusOut>", lambda ev: finish(True))
            e.focus_force()
            e.select_range(0, "end")

        self._hoverable((bg, t), lambda: c.itemconfigure(bg, image=rr(w, 24, 6, CARD_HI, outline=ACC)),
                        lambda: c.itemconfigure(bg, image=rr(w, 24, 6, CARD, outline=LINE)), edit)
        return t

    def _sell_every(self, d):
        self._sell_every_set(max(0, min(500, int(self.sel.cfg.get("sell_every", 0)) + d)), bool(d))

    def _sell_every_set(self, v, changed=True):
        g = self.sel
        g.cfg["sell_every"] = v
        self.c.itemconfigure(self.sell_t, text=f"{v} tiros" if v else "No")
        if changed:
            g._sell_off = False
            self.log(f"Auto vender cada {v} tiros" if v else "Auto vender apagado")
            core.save_config(self.cfg)

    def _sell_keep(self, d):
        self._sell_keep_set(max(0, min(50, int(self.sel.cfg.get("sell_keep", 5)) + d)), bool(d))

    def _sell_keep_set(self, v, changed=True):
        g = self.sel
        g.cfg["sell_keep"] = v
        self.c.itemconfigure(self.keep_t, text=f"{v} mejores" if v else "ninguna")
        if changed:
            self.log(f"Al vender se quedan las {v} mejores que se pueden vender (sin contar las de corazón)")
            core.save_config(self.cfg)

    def _best_pos(self, d):
        self._best_pos_set(max(0, min(12, int(self.sel.cfg.get("best_pos", 3)) + d)), bool(d))

    def _best_pos_set(self, v, changed=True):
        g = self.sel
        g.cfg["best_pos"] = v
        self.c.itemconfigure(self.best_t, text=f"posición {v}" if v else "No")
        if changed:
            self.log(f"Al empezar, la mascota {v} del inventario tendrá corazón" if v else "Sin corazón automático")
            core.save_config(self.cfg)

    def _sell_test(self):
        """Hace toda la venta menos el último clic, y luego se para."""
        g = self.sel
        if g.cfg["mode"] != "egg" or self.wizard_on:
            return
        g.sell_test = True
        self.log("Prueba de auto vender: no se venderá nada", ACC_HI)
        if not self.runner.running:
            self._toggle()

    def _sound(self):
        self.cfg["sound"] = not self.cfg["sound"]
        core.save_config(self.cfg)
        self.build()

    def _open_report(self):
        p = core.DATA / "informe.txt"
        if p.exists():
            os.startfile(str(p))
        else:
            self.log("Aún no hay informe: se crea al lanzar huevos", WARN)

    def _change_game(self):
        if self.runner.running:
            self._toggle()
        self._save_totals()
        self.picker()

    def _zones(self, key):
        if self.runner.running or self.wizard_on:
            return
        ZoneWizard(self, key)

    def _zones_reset(self, key):
        if self.sel.has_zone(key):
            self.sel.clear_zone(key)
            core.save_config(self.cfg)
            self.build()
            self.log("Zona borrada: vuelve a buscarla sola")

    def _toggle(self):
        if self.view != "main":
            return
        g = self.sel
        if self.runner.running:
            self.runner.stop()
            self._end_segment(time.perf_counter())
            self._save_totals()
            self.log("Parado")
        else:
            if self.wizard_on:
                return
            if not self.docked:
                self.log("Primero tiene que estar Roblox unido a afkore", WARN)
                return
            core.TARGET.hwnd, core.TARGET.top = self.dock.hwnd, None
            self.last_hint = self.last_why = None
            self.runner.start(g)
            self.t_start = time.perf_counter()
            mode = next(t for m, t, _ in g.modes if m == g.cfg["mode"])
            self.log(f"Iniciado · {mode}", OK)
        self._paint_btn()

    def _end_segment(self, now):
        if self.t_start is not None:
            seg = now - self.t_start
            self.run_secs += seg
            tot = self.sel.cfg["totals"]
            tot["time"] = tot.get("time", 0) + seg
            self.t_start = None

    def _save_totals(self):
        if self.sel:
            core.save_config(self.cfg)

    def _update(self):
        if not self.upd_info or self.upd_state:
            return
        self.upd_state = "Descargando…"

        def work():
            try:
                update.apply()
                self.restart = True
            except Exception as e:  # noqa: BLE001
                self.upd_state = ""
                self.log(f"No se pudo actualizar: {e}", WARN)

        threading.Thread(target=work, daemon=True).start()

    def _restart(self):
        self._undock()
        core.save_config(self.cfg)
        release_instance()
        subprocess.Popen([sys.executable, str(core.BASE / "Afkore.pyw")], cwd=str(core.BASE))
        self._quit(save=False)

    def _close_all(self):
        """La X: es una sola app, así que se cierran afkore y Roblox juntos."""
        hw = self.dock.hwnd if self.docked else None
        self._undock()
        if hw:
            user32.PostMessageW(ctypes.c_void_p(hw), 0x10, 0, 0)  # WM_CLOSE: igual que darle a la X de Roblox
        self._quit()

    def _quit(self, save=True):
        # Parar el hilo del macro antes de cerrar Tk y salir sin la limpieza final de
        # Python: así no salta el error "alloc: invalid block" al cerrar.
        self.runner.quit = True
        self.runner.running = False
        self._undock()
        if save:
            core.save_config(self.cfg)
        self.runner._t.join(1.0)
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        os._exit(0)

    def _keys(self):
        for vk, fn in ((0x75, self._toggle), (0x77, self._quit)):
            down = core.key_down(vk)
            if down and not self.keys.get(vk):
                fn()
                if vk == 0x77:
                    return False
            self.keys[vk] = down
        return True

    # ------------------------------------------------- botón dentro del juego
    def _mini_box(self):
        hx0, hy0 = self.L["hole"][:2]
        return hx0 + MINI[0], hy0 + MINI[1], hx0 + MINI[2], hy0 + MINI[3]

    def _draw_mini(self):
        """Botón de afkore encima del juego: clic = mostrar u ocultar la interfaz; arrastrar = mover."""
        c = self.c
        x0, y0, x1, y1 = self._mini_box()
        w = x1 - x0
        self.mini_bg = c.create_image(x0, y0, image=self._mini_img(False), anchor="nw", tags="mini")
        c.create_image(x0 + w // 2, y0 + w // 2, image=self.img["mark"], tags="mini")
        self.mini_dot = c.create_oval(x1 - 10, y0 + 3, x1 - 4, y0 + 9, fill=TXT3, outline="", tags="mini")
        c.tag_bind("mini", "<ButtonPress-1>", self._mini_press)
        c.tag_bind("mini", "<B1-Motion>", self._mini_motion)
        c.tag_bind("mini", "<ButtonRelease-1>", self._mini_release)
        c.tag_bind("mini", "<Enter>", lambda e: (c.itemconfigure(self.mini_bg, image=self._mini_img(True)),
                                                 c.configure(cursor="hand2")))
        c.tag_bind("mini", "<Leave>", lambda e: (c.itemconfigure(self.mini_bg, image=self._mini_img(False)),
                                                 c.configure(cursor="")))
        self._paint_mini()

    def _mini_img(self, hover):
        w = MINI[2] - MINI[0]
        ring = ACC if self.runner.running else LINE
        return rr(w, w, 10, CARD_HI if hover else BG, outline=ring, width=2 if self.runner.running else 1)

    def _paint_mini(self):
        if getattr(self, "mini_bg", None) is None or self.view != "main":
            return
        run = self.runner.running
        self.c.itemconfigure(self.mini_dot, fill=(WARN if self.runner.paused else OK) if run else TXT3)
        self.c.itemconfigure(self.mini_bg, image=self._mini_img(False))

    def _mini_press(self, e):
        self._mini_moved = False
        self._mini_at = (e.x_root, e.y_root)
        self._drag_start(e)

    def _mini_motion(self, e):
        if not self._mini_moved and abs(e.x_root - self._mini_at[0]) + abs(e.y_root - self._mini_at[1]) < 5:
            return
        self._mini_moved = True
        self._drag_move(e)

    def _mini_release(self, e):
        if self._mini_moved:
            self._drag_end(e)
        else:
            self._drag_pos = None
            self._compact()

    def _compact(self):
        """Modo pequeño: solo Roblox y este botón. Otro clic lo devuelve todo.
        Cada modo recuerda su sitio: si dejas Roblox en una esquina, abres la interfaz y la
        vuelves a esconder, Roblox vuelve a esa esquina."""
        if not self.docked:
            return
        x, y = self._pos()
        if self.cfg["compact"]:
            self.cfg["window_small"] = {"x": x, "y": y, "kind": self.kind}
            self.cfg["compact"] = False
            _, _, work = self._fit(x, y, self.L, True)
            kind = pick_layout(work)                   # la forma que cabe en esa pantalla
            if kind != self.kind:
                self.kind, self.L = kind, layout(kind)
            cx, cy, _ = self._fit(x, y, self.L, False)  # la interfaz se abre alrededor de Roblox
            self.cfg["window"] = {"x": cx, "y": cy, "kind": self.kind}
            if self.kind != getattr(self, "_built_kind", None):
                core.save_config(self.cfg)
                self.build(cx, cy)
                return
        else:
            self.cfg["window"] = {"x": x, "y": y, "kind": self.kind}
            self.cfg["compact"] = True
            to = self.cfg.get("window_small") or {}
            tx, ty = (to["x"], to["y"]) if "x" in to else (x, y)
            cx, cy, _ = self._fit(tx, ty, self.L, True)
        core.save_config(self.cfg)
        if (cx, cy) != (x, y):
            if self.cfg["compact"]:
                self._placeholder()     # primero se esconde y luego se mueve: no se ve el salto
                self._move_to(cx, cy)
                return
            self._move_to(cx, cy)
        self._placeholder()

    def _restore_small(self):
        """Al unirse Roblox en modo pequeño: a donde lo dejaste la última vez."""
        to = self.cfg.get("window_small") or {}
        if not self.cfg["compact"] or "x" not in to:
            return
        x, y = self._pos()
        cx, cy, work = self._fit(to["x"], to["y"], self.L, True)
        kind = pick_layout(work)
        if kind != self.kind:
            self.kind, self.L = kind, layout(kind)
            self.build(cx, cy)
        elif (cx, cy) != (x, y):
            self._move_to(cx, cy)

    # ---------------------------------------------------------- Roblox
    def _placeholder(self):
        """Recuadro de Roblox: hueco si Roblox está unido; si no, un texto que dice qué hacer."""
        main = self.view == "main"
        if main and self.docked:
            key = ("hole", self.kind, self.cfg["compact"])
        elif not main:
            key = ("none",)
        elif self.dock_state == "fullscreen":
            key = ("txt", "Roblox está en pantalla completa", "Pulsa F11 en Roblox o haz clic aquí y lo hago yo.")
        elif self.dock_state == "wait" and self.dock_fail > 8:
            key = ("txt", "Roblox no se deja colocar", "Ciérralo y vuelve a abrirlo.")
        else:
            key = ("txt", "Abre Roblox", f"Entra en {self.sel.name} y se unirá aquí solo.")
        if key == getattr(self, "_ph_key", None):
            return
        self._ph_key = key
        if key[0] == "hole":
            self.host.place_forget()
            dock.set_shape(self.hwnd, self.L["W"], self.L["H"], self.L["hole"], self._mini_box(),
                           self.cfg["compact"])
            return
        dock.set_hole(self.hwnd, 0, 0, None)
        if key[0] == "none":
            self.host.place_forget()
            return
        hx0, hy0 = self.L["hole"][:2]
        self.host.place(x=hx0, y=hy0, width=RW, height=RH)
        self.host.lift()
        self.ph1.configure(text=key[1])
        self.ph2.configure(text=key[2])
        self.ph1.place(relx=0.5, rely=0.5, y=-14, anchor="center")
        self.ph2.place(relx=0.5, rely=0.5, y=14, anchor="center")

    def _undock(self):
        if self.runner.running:
            self.runner.stop()
        core.TARGET.hwnd = core.TARGET.top = core.TARGET.frame = None
        core.MASK.clear()
        self.dock.detach()
        self.docked = False
        self._ph_key = None
        try:
            dock.set_hole(self.hwnd, 0, 0, None)
        except Exception:  # noqa: BLE001
            pass

    def _roblox_below(self):
        if self.view == "main" and self.docked:
            self.dock.below(self.hwnd)

    def _fix_fullscreen(self, force=False):
        """Roblox en pantalla completa no se puede pegar: F11 lo pasa a ventana."""
        if self.dock_state != "fullscreen" or not self.dock.hwnd:
            return
        if not force and (time.perf_counter() - self.f11_t < 4 or core.user_busy()):
            return
        self.f11_t = time.perf_counter()
        if core.force_foreground(self.dock.hwnd):
            time.sleep(0.05)
            core.tap_key(0x57)  # F11
            self.log("Quitando la pantalla completa de Roblox (F11)")

    def _dock_tick(self, now):
        if self.view != "main" or self.wizard_on or self._drag_pos is not None:
            return
        if self.docked and self.dock.hwnd and user32.IsIconic(self.dock.hwnd):
            return  # Roblox minimizado: afkore va escondida con él
        if user32.IsIconic(self.hwnd):
            return
        hx, hy = self.L["hole"][:2]
        x, y = self._pos()
        if self.docked:
            if self.dock.ok(x + hx, y + hy):
                return
            corner = self.dock.moved()
            if corner:  # Roblox se ha movido él solo (Win+flechas...): afkore va detrás
                self._move_to(corner[0] - hx, corner[1] - hy)
                return
        if now - self.dock_t < 0.5:
            return
        self.dock_t = now
        res = self.dock.attach(self.hwnd, x + hx, y + hy, RW, RH)
        was = self.docked
        if res == "ok":
            self.docked, self.dock_fail = True, 0
            core.TARGET.hwnd, core.TARGET.top, core.TARGET.frame = self.dock.hwnd, None, self.hwnd
            core.MASK[:] = [MINI]   # el botón de afkore tapa esa esquina del juego: que no la lea
            self.dock_state = "docked"
            if not was:
                self._restore_small()
                self._placeholder()
                self._roblox_below()
                self.log("Roblox unido a afkore", OK)
                self._paint_btn()
            return
        if was:
            self.docked = False
            core.TARGET.hwnd = None
            self._paint_btn()
            self._placeholder()
        if res == "none":
            if self.dock_state != "search":
                self.log("Roblox se ha cerrado", WARN)
            self.dock_state = "search"
        elif res == "fullscreen":
            if self.dock_state != "fullscreen":
                self.dock_state = "fullscreen"
                self.log("Roblox está en pantalla completa", WARN)
            self._fix_fullscreen()
        else:
            self.dock_fail += 1
            self.dock_state = "wait"
        self._placeholder()

    # ------------------------------------------------------------ tick
    def tick(self):
        if not self._keys():
            return
        if self.restart:
            self._restart()
            return
        now = time.perf_counter()
        if self.view == "main":
            self._dock_tick(now)
            self._tick_main(now)
        hidden = user32.IsIconic(self.hwnd) or (self.docked and self.dock.hwnd and user32.IsIconic(self.dock.hwnd))
        delay = 33 if self.view == "main" and not hidden else 120
        self.root.after(delay, self.tick)

    def _tick_main(self, now):
        c, g, run = self.c, self.sel, self.runner.running
        if run != self.was_running or (run and self.runner.paused != getattr(self, "_mini_paused", None)):
            self._mini_paused = run and self.runner.paused
            self._paint_mini()
        if run != self.was_running:
            self._paint_btn()
            if not run and self.t_start is not None:  # se paró solo (error)
                self._end_segment(now)
        self.was_running = run

        self._placeholder()

        # Actualización
        if self.upd_state:
            c.itemconfigure(self.upd_t, text=self.upd_state, fill=ACC_HI)
        elif self.upd_info:
            c.itemconfigure(self.upd_t, text="Actualizar", fill=ACC_HI)
            if not getattr(self, "upd_logged", False):
                self.upd_logged = True
                self.log(f"Hay versión nueva ({self.upd_info.get('version')}): pulsa Actualizar arriba", ACC_HI)

        # Avisos del juego
        for kind, data in g.pop_events():
            if kind == "toast":
                self.log(data, WARN)
            elif kind == "alert" and self.cfg["sound"]:
                user32.MessageBeep(0x30)
            elif kind == "stop" and self.runner.running:
                self._toggle()

        # Estado
        paused = run and self.runner.paused
        if not self.docked and not run:
            phase, col, hint = "Esperando a Roblox", TXT3, "Cuando Roblox esté unido, pulsa Iniciar o F6."
        elif not run:
            phase, col, hint = "Listo", TXT2, "Pulsa Iniciar o F6. Puedes seguir usando el PC."
        elif paused:
            phase, col, hint = "En pausa", WARN, self.runner.why
        else:
            phase, col, hint = g.PHASES.get(g.phase, "Trabajando"), (WARN if g.warn else OK), g.hint
        if run and not paused and hint != self.last_hint:
            self.last_hint = hint
            self.log(hint, WARN if g.warn else (OK if "PERFECT" in hint else TXT2))
        why = self.runner.why if paused else None
        if why != self.last_why:
            self.last_why = why
            if why:
                self.log(why, WARN)
        self.pulse = (self.pulse + 0.04) % 1.0 if run else 0.0
        p = abs(self.pulse * 2 - 1)
        c.itemconfigure(self.st_dot, fill=mix(col, PANEL, p * 0.6) if run else col)
        c.itemconfigure(self.st_phase, text=phase, fill=col if run else TXT)
        c.itemconfigure(self.st_hint, text=hint)
        react = core.avg(g.react)
        c.itemconfigure(self.st_meta, text=f"{self.runner.fps:.0f} fps · {react:.0f} ms" if run else "")

        # Estadísticas (el total se guarda en la configuración)
        tot = g.cfg["totals"]
        for k, v in g.stats.items():
            seen = self.stat_seen.get(k, 0)
            if v > seen:
                tot[k] = tot.get(k, 0) + v - seen
            self.stat_seen[k] = v
        seg = (now - self.t_start) if self.t_start else 0
        secs = self.run_secs + seg
        if run and now - self.save_t > 30:
            self.save_t = now
            core.save_config(self.cfg)
        for k, (a, b) in self.stat_items.items():
            if k == "time":
                tsecs = tot.get("time", 0) + seg
                c.itemconfigure(a, text=fmt_time(secs))
                c.itemconfigure(b, text=fmt_time(tsecs))
            else:
                c.itemconfigure(a, text=fmt_n(g.stats.get(k, 0)))
                c.itemconfigure(b, text=fmt_n(tot.get(k, 0)))


def fmt_n(v):
    return f"{v:,}".replace(",", ".")


def fmt_time(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def selftest():
    """--selftest: comprueba captura y recursos (escribe selftest.txt)."""
    lines = []
    try:
        import dxcam
        cam = dxcam.create(output_color="BGRA")
        f = None
        for _ in range(200):
            f = cam.grab()
            if f is not None:
                break
            time.sleep(0.01)
        lines.append(f"captura: {'ok ' + str(f.shape) if f is not None else 'sin fotograma nuevo (pantalla quieta)'}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"captura: ERROR {e!r}")
    for g in GAMES:
        try:
            g(dict(g.defaults))
            lines.append(f"{g.id}: ok")
        except Exception as e:  # noqa: BLE001
            lines.append(f"{g.id}: ERROR {e!r}")
    (core.DATA / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")
    sys.exit(0)


def ensure_shortcuts(cfg):
    """Accesos directos para encontrar afkore al buscarla en Windows (menú Inicio) y en el escritorio.
    Se rehacen si la carpeta de la app cambia de sitio. El del escritorio solo se crea una vez."""
    from pathlib import Path
    exe = Path(sys.executable)
    if exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    script = str(core.BASE / "Afkore.pyw")
    start = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "afkore.lnk"
    desk = not cfg.get("desktop_lnk")
    if start.exists() and cfg.get("lnk_for") == script and not desk:
        return
    env = dict(os.environ, AFK_T=str(exe), AFK_A=f'"{script}"', AFK_W=str(core.BASE),
               AFK_I=str(core.ASSETS / "afkore.ico"), AFK_D="1" if desk else "")
    ps = ("$ws=New-Object -ComObject WScript.Shell;"
          "function mk($p){$s=$ws.CreateShortcut($p);$s.TargetPath=$env:AFK_T;$s.Arguments=$env:AFK_A;"
          "$s.WorkingDirectory=$env:AFK_W;$s.IconLocation=$env:AFK_I;$s.Description='afkore';$s.Save()};"
          "mk ([Environment]::GetFolderPath('Programs')+'\\afkore.lnk');"
          "if($env:AFK_D){mk ([Environment]::GetFolderPath('Desktop')+'\\afkore.lnk')}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                           capture_output=True, timeout=30, creationflags=0x08000000)
        if r.returncode == 0:
            cfg["lnk_for"] = script
            cfg["desktop_lnk"] = True
            core.save_config(cfg)
    except Exception:  # noqa: BLE001
        pass


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_MUTEX = None


# ============================================================ errores
_ERR_FILE = None


def log_error(where, text):
    """Apunta un fallo en errores.txt (en la carpeta de afkore) para poder ver qué pasó."""
    try:
        with open(core.DATA / "errores.txt", "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} · afkore {VERSION} · {where}\n{text.rstrip()}\n")
    except OSError:
        pass


def setup_errors():
    """Que ningún fallo se pierda: ni los de Python ni los que cierran la app de golpe."""
    global _ERR_FILE
    import faulthandler
    import traceback
    try:
        p = core.DATA / "errores.txt"
        if p.exists() and p.stat().st_size > 512_000:
            p.unlink()
        _ERR_FILE = open(p, "a", encoding="utf-8")
        faulthandler.enable(_ERR_FILE)
    except OSError:
        pass
    sys.excepthook = lambda t, v, tb: log_error("error", "".join(traceback.format_exception(t, v, tb)))
    threading.excepthook = lambda a: log_error(f"hilo {a.thread.name if a.thread else ''}", "".join(
        traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    core.ON_ERROR[0] = log_error
    tk.Tk.report_callback_exception = lambda self, t, v, tb: log_error(
        "interfaz", "".join(traceback.format_exception(t, v, tb)))


def single_instance():
    """Solo una afkore abierta: si ya hay otra, se trae al frente y esta se cierra."""
    global _MUTEX
    _MUTEX = _k32.CreateMutexW(None, False, "Local\\afkore_app")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        hwnd = user32.FindWindowW(None, APP)
        if hwnd:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        os._exit(0)


def release_instance():
    if _MUTEX:
        _k32.CloseHandle(_MUTEX)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    single_instance()
    setup_errors()
    App()
