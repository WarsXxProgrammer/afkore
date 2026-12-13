"""afkore: lanzador de macros AFK por detección de pantalla.

F6 iniciar/parar · F8 cerrar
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

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("afkore.app")
except Exception:  # noqa: BLE001
    pass

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageGrab, ImageTk

from afkore import core, update
from afkore.games import GAMES

APP = "afkore"
VERSION = update.local_version()
CREATOR = "cyniclar_"

W, H = 800, 520
SIDE = 244
SS = 3

FD, FT, FI = "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe Fluent Icons"
BG_SIDE, BG_MAIN, BG_DEEP = "#16171b", "#1e1f24", "#111215"
CARD, CARD_HI, LINE = "#26272d", "#2d2e35", "#34353d"
TXT, TXT2, TXT3 = "#f2f3f5", "#b4b8c2", "#7d818c"
ACC, ACC_HI, ACC_DIM = "#ff7a3d", "#ff9461", "#4a2c1f"
OK, WARN, BAD = "#3ecf8e", "#f5b544", "#f0545e"

G_SEARCH, G_MIN, G_CLOSE, G_INFO = "", "", "", ""
G_VOL, G_MUTE, G_MINUS, G_PLUS, G_CHECK = "", "", "", "", ""
G_EGG, G_TRAIN, G_ZONE = "\ue709", "\ue945", "\ue7a8"
user32 = ctypes.windll.user32

DEFAULTS = {"window": None, "sound": True, "selected": GAMES[0].id, "games": {}}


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


def avatar_photo(size, ring, dot=OK, ring_w=4):
    """Avatar redondo con anillo del color del fondo y punto de estado."""
    T = (size + ring_w * 2) * SS
    out = Image.new("RGBA", (T, T), (0, 0, 0, 0))
    d = ImageDraw.Draw(out)
    d.ellipse((0, 0, T - 1, T - 1), fill=hexrgb(ring))
    av = Image.open(core.ASSETS / "avatar.png").convert("RGBA").resize((size * SS, size * SS), Image.LANCZOS)
    m = Image.new("L", av.size, 0)
    ImageDraw.Draw(m).ellipse((0, 0, av.width - 1, av.height - 1), fill=255)
    out.paste(av, (ring_w * SS, ring_w * SS), m)
    ds = int(size * 0.32) * SS
    x = y = T - ds - ring_w * SS // 2
    d.ellipse((x - ring_w * SS, y - ring_w * SS, x + ds + ring_w * SS, y + ds + ring_w * SS), fill=hexrgb(ring))
    d.ellipse((x, y, x + ds, y + ds), fill=hexrgb(dot))
    return ImageTk.PhotoImage(out.resize((size + ring_w * 2,) * 2, Image.LANCZOS))


def banner_photo(w, h, r):
    """Banner del perfil a partir de los colores del avatar."""
    av = Image.open(core.ASSETS / "avatar.png").convert("RGB")
    b = av.resize((w, int(w * av.height / av.width)), Image.LANCZOS)
    b = b.crop((0, int(b.height * 0.25), w, int(b.height * 0.25) + h)).filter(ImageFilter.GaussianBlur(14))
    arr = np.asarray(b, np.float32) * 0.75
    im = Image.fromarray(arr.astype(np.uint8)).convert("RGBA").resize((w * SS, h * SS))
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height + r * SS * 2), r * SS, fill=255)
    im.putalpha(m)
    return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))


# ============================================================ overlay
class Overlay:
    """Pastilla pequeña, transparente a los clics, mientras el macro trabaja."""

    def __init__(self, root):
        self.w, self.h = 300, 34
        t = self.top = tk.Toplevel(root)
        t.title(APP + " estado")
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        key = "#010203"
        t.configure(bg=key)
        t.attributes("-transparentcolor", key)
        t.geometry(f"{self.w}x{self.h}+232+12")
        c = self.c = tk.Canvas(t, width=self.w, height=self.h, bg=key, highlightthickness=0)
        c.pack()
        self.bg = c.create_image(0, 0, image=rr(self.w, self.h, 17, BG_DEEP, outline="#2b2c33"), anchor="nw")
        self.dot = c.create_oval(14, 13, 22, 21, fill=OK, outline="")
        self.txt = c.create_text(32, 17, text="", fill=TXT, font=(FT, 9), anchor="w")
        self.key = c.create_text(self.w - 14, 17, text="", fill=TXT3, font=(FT, 8), anchor="e")
        self.f_txt, self.f_key = tkfont.Font(family=FT, size=9), tkfont.Font(family=FT, size=8)
        self.visible = False
        t.withdraw()
        t.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(t.winfo_id())
        ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
        # capas + transparente a clics + sin foco + sin barra de tareas
        ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20 | 0x8000000 | 0x80)

    def show(self):
        if not self.visible:
            self.visible = True
            self.top.deiconify()
            self.top.attributes("-topmost", True)

    def hide(self):
        if self.visible:
            self.visible = False
            self.top.withdraw()

    def update(self, text, color, pulse, key="F6 parar", txt_col=TXT):
        w = min(640, max(240, self.f_txt.measure(text) + self.f_key.measure(key) + 64))
        if w != self.w:
            self.w = w
            self.top.geometry(f"{w}x{self.h}")
            self.c.configure(width=w)
            self.c.itemconfigure(self.bg, image=rr(w, self.h, 17, BG_DEEP, outline="#2b2c33"))
            self.c.coords(self.key, w - 14, 17)
        self.c.itemconfigure(self.txt, text=text, fill=txt_col)
        self.c.itemconfigure(self.key, text=key)
        self.c.itemconfigure(self.dot, fill=mix(color, BG_DEEP, pulse * 0.6))


# ============================================================ zonas
class ZoneWizard:
    """Captura la ventana de Roblox y pide arrastrar un recuadro en cada paso."""

    def __init__(self, app, key):
        self.app, self.g, self.key = app, app.sel, key
        self.text, self.action = self.g.zone_steps[key]
        self.top = None
        self.rect = core.client_rect(self.g.window_title)
        if not self.rect:
            app._toast("Abre Roblox primero y ponte en la zona de tirar", warn=True, secs=5)
            return
        app.wizard_on = True
        app._minimize(7)
        core.focus_window(self.g.window_title)
        app.root.after(450, self._before_capture)

    def _grab(self):
        self.rect = core.client_rect(self.g.window_title) or self.rect
        return ImageGrab.grab(bbox=self.rect, all_screens=True).convert("RGB")

    def _before_capture(self):
        core.focus_window(self.g.window_title)
        self.app.root.after(250, self._maybe_key)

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
        text = self.text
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
        sub = "Arrastra un recuadro · R repetir · Esc cancelar" if self.action else \
            "Arrastra un recuadro · Esc cancelar"
        fb, fs = tkfont.Font(family=FT, size=10, weight="bold"), tkfont.Font(family=FT, size=8)
        bw = min(w - 16, max(fb.measure(text), fs.measure(sub)) + 40)
        c.create_image(w // 2, 10, image=rr(bw, 50, 12, BG_DEEP, outline=ACC), anchor="n")
        c.create_text(w // 2, 25, text=text, fill=TXT, font=fb, width=bw - 20)
        c.create_text(w // 2, 45, text=sub, fill=TXT2, font=fs)
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        t.bind("<Escape>", lambda e: self._end("Configuración cancelada"))
        t.bind("<Button-3>", lambda e: self._end("Configuración cancelada"))
        t.bind("<KeyPress-r>", lambda e: self._retry())
        t.focus_force()

    def _retry(self):
        self.top.destroy()
        self.top = None
        self._before_capture()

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
        self.app._restore()
        self.app._page()
        self.app._toast(err or ok, warn=bool(err), secs=6)


# ================================================================ app
class App:
    def __init__(self):
        self.cfg = core.load_config(DEFAULTS)
        self.games = []
        for G in GAMES:
            gcfg = self.cfg["games"].setdefault(G.id, {})
            for k, v in G.defaults.items():
                gcfg.setdefault(k, v)
            self.games.append(G(gcfg))
        self.sel = next((g for g in self.games if g.id == self.cfg["selected"]), self.games[0])
        self.runner = core.Runner()

        r = self.root = tk.Tk()
        r.tk.call("tk", "scaling", 96 / 72)
        r.title(APP)
        r.configure(bg=BG_MAIN)
        r.overrideredirect(True)
        pos = self.cfg.get("window") or {}
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        x, y = pos.get("x", (sw - W) // 2), pos.get("y", (sh - H) // 2)
        r.geometry(f"{W}x{H}+{x}+{y}")
        r.attributes("-alpha", 0.0)
        self.icon = ImageTk.PhotoImage(Image.open(core.ASSETS / "afkore_mark.png").resize((64, 64)))
        r.iconphoto(True, self.icon)

        c = self.c = tk.Canvas(r, width=W, height=H, bg=BG_MAIN, highlightthickness=0)
        c.pack(fill="both", expand=True)
        self.img = {
            "mark": ImageTk.PhotoImage(Image.open(core.ASSETS / "afkore_mark.png").resize((28, 28), Image.LANCZOS)),
            "avatar": avatar_photo(34, BG_DEEP, ring_w=3),
        }
        for g in self.games:
            self.img["logo_s_" + g.id] = rounded_photo(core.ASSETS / g.logo, 40, 10)
            self.img["logo_l_" + g.id] = rounded_photo(core.ASSETS / g.logo, 76, 18)

        self.overlay = Overlay(r)
        self.flash, self.keys = {}, {}
        self.toast_until, self.fade, self.pulse = 0.0, 0.0, 0.0
        self.modal = False
        self.was_running = False
        self.hover_btn = False
        self.ran = False          # se inició desde que la ventana se ocultó
        self.wizard_on = False
        self.pill_msg = ("", 0.0)
        self.upd_info, self.upd_state = None, ""
        self.restart = False
        self.rb_check, self.rb_size = 0.0, None
        threading.Thread(target=lambda: setattr(self, "upd_info", update.check()), daemon=True).start()
        threading.Thread(target=ensure_shortcuts, args=(self.cfg,), daemon=True).start()

        self._chrome()
        self._sidebar()
        self._page()
        self._win32()
        r.bind("<Escape>", lambda e: self._close_modal())
        self.tick()
        r.mainloop()

    # ------------------------------------------------------- ventana
    def _win32(self):
        self.root.update_idletasks()
        u = ctypes.windll.user32
        self.hwnd = u.GetParent(self.root.winfo_id())
        ex = u.GetWindowLongW(self.hwnd, -20)
        u.SetWindowLongW(self.hwnd, -20, (ex & ~0x80) | 0x40000)
        try:
            v = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(v), 4)
        except Exception:  # noqa: BLE001
            pass
        self.root.withdraw()
        self.root.after(10, self.root.deiconify)

    def _minimize(self, how=6):
        # 6 = minimizar; 7 = minimizar sin quitarle el foco a nadie. Sigue en la barra de tareas.
        user32.ShowWindow(self.hwnd, how)

    def _restore(self):
        user32.ShowWindow(self.hwnd, 9)
        user32.SetForegroundWindow(self.hwnd)

    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _drag_end(self, e):
        self.cfg["window"] = {"x": self.root.winfo_x(), "y": self.root.winfo_y()}
        core.save_config(self.cfg)

    def _hoverable(self, items, on_enter, on_leave, on_click):
        for it in items:
            self.c.tag_bind(it, "<Enter>", lambda e: (on_enter(), self.c.configure(cursor="hand2")))
            self.c.tag_bind(it, "<Leave>", lambda e: (on_leave(), self.c.configure(cursor="")))
            self.c.tag_bind(it, "<Button-1>", lambda e: on_click())

    def _chrome(self):
        c = self.c
        c.create_rectangle(0, 0, SIDE, H, fill=BG_SIDE, outline="")
        c.create_line(SIDE, 0, SIDE, H, fill="#24252b")
        drag = c.create_rectangle(0, 0, W - 90, 34, fill="", outline="")
        c.tag_bind(drag, "<ButtonPress-1>", self._drag_start)
        c.tag_bind(drag, "<B1-Motion>", self._drag_move)
        c.tag_bind(drag, "<ButtonRelease-1>", self._drag_end)
        for i, (glyph, fn, hover) in enumerate([(G_CLOSE, self._quit, BAD), (G_MIN, self._minimize, CARD_HI)]):
            x0 = W - 46 * (i + 1)
            bg = c.create_rectangle(x0, 0, x0 + 46, 32, fill=BG_MAIN, outline="")
            gl = c.create_text(x0 + 23, 16, text=glyph, fill=TXT2, font=(FI, 9))
            self._hoverable((bg, gl),
                            lambda b=bg, g=gl, h=hover: (c.itemconfigure(b, fill=h), c.itemconfigure(g, fill=TXT)),
                            lambda b=bg, g=gl: (c.itemconfigure(b, fill=BG_MAIN), c.itemconfigure(g, fill=TXT2)),
                            fn)

    # ------------------------------------------------------ sidebar
    def _sidebar(self):
        c = self.c
        c.create_image(18, 22, image=self.img["mark"], anchor="nw")
        c.create_text(54, 36, text=APP, fill=TXT, font=(FD, 15, "bold"), anchor="w")
        c.create_text(SIDE - 18, 37, text=f"v{VERSION}", fill=TXT3, font=(FT, 8), anchor="e")

        c.create_image(14, 66, image=rr(SIDE - 28, 34, 8, BG_DEEP, outline="#23242a"), anchor="nw")
        c.create_text(30, 83, text=G_SEARCH, fill=TXT3, font=(FI, 9))
        self.q = tk.StringVar()
        e = self.search = tk.Entry(self.root, textvariable=self.q, bd=0, bg=BG_DEEP, fg=TXT, insertbackground=TXT,
                                   font=(FT, 10), relief="flat", highlightthickness=0)
        self.search_win = c.create_window(44, 83, window=e, anchor="w", width=SIDE - 70, height=22)
        self._ph_on = True
        e.insert(0, "Buscar juego")
        e.configure(fg=TXT3)

        def fin(ev):
            if self._ph_on:
                self._ph_on = False
                e.delete(0, "end")
                e.configure(fg=TXT)

        def fout(ev):
            if not self.q.get():
                self._ph_on = True
                e.insert(0, "Buscar juego")
                e.configure(fg=TXT3)

        e.bind("<FocusIn>", fin)
        e.bind("<FocusOut>", fout)
        e.bind("<Escape>", lambda ev: self.root.focus_set())
        self.q.trace_add("write", lambda *a: self._list())

        c.create_text(20, 124, text="JUEGOS", fill=TXT3, font=(FT, 8, "bold"), anchor="w")
        self._list()

        # Panel del creador (abajo)
        c.create_rectangle(0, H - 62, SIDE, H, fill=BG_DEEP, outline="")
        bg = c.create_rectangle(8, H - 54, SIDE - 8, H - 8, fill=BG_DEEP, outline="")
        av = c.create_image(14, H - 52, image=self.img["avatar"], anchor="nw")
        n1 = c.create_text(60, H - 39, text=CREATOR, fill=TXT, font=(FT, 10, "bold"), anchor="w")
        n2 = c.create_text(60, H - 21, text="Creador · Créditos", fill=TXT3, font=(FT, 8), anchor="w")
        gi = c.create_text(SIDE - 26, H - 31, text=G_INFO, fill=TXT3, font=(FI, 10))
        self._hoverable((bg, av, n1, n2, gi),
                        lambda: (c.itemconfigure(bg, fill="#1b1c21"), c.itemconfigure(gi, fill=TXT)),
                        lambda: (c.itemconfigure(bg, fill=BG_DEEP), c.itemconfigure(gi, fill=TXT3)),
                        self._credits)
        c.tag_raise(av)
        c.tag_raise(n1)
        c.tag_raise(n2)
        c.tag_raise(gi)

    def _list(self):
        c = self.c
        c.delete("list")
        q = "" if getattr(self, "_ph_on", True) else self.q.get().strip().lower()
        y = 136
        shown = [g for g in self.games if q in g.name.lower() or q in g.platform.lower()]
        for g in shown:
            sel = g is self.sel
            bg = c.create_image(10, y, image=rr(SIDE - 20, 58, 10, CARD if sel else BG_SIDE), anchor="nw",
                                tags="list")
            ic = c.create_image(20, y + 9, image=self.img["logo_s_" + g.id], anchor="nw", tags="list")
            name = g.name if len(g.name) <= 21 else g.name[:20] + "…"
            t1 = c.create_text(70, y + 21, text=name, fill=TXT if sel else TXT2, font=(FT, 10, "bold"),
                               anchor="w", tags="list")
            t2 = c.create_text(70, y + 39, text=f"{g.platform} · {len(g.modes)} modos", fill=TXT3, font=(FT, 8),
                               anchor="w", tags="list")
            dot = c.create_oval(52, y + 41, 62, y + 51, fill=OK, outline=CARD if sel else BG_SIDE, width=2,
                                tags=("list", "rundot_" + g.id), state="hidden")
            if not sel:
                self._hoverable((bg, ic, t1, t2),
                                lambda b=bg: c.itemconfigure(b, image=rr(SIDE - 20, 58, 10, "#1c1d22")),
                                lambda b=bg: c.itemconfigure(b, image=rr(SIDE - 20, 58, 10, BG_SIDE)),
                                lambda gg=g: self._select(gg))
            y += 62
            del dot
        if not shown:
            c.create_text(SIDE // 2, y + 24, text="Sin resultados", fill=TXT3, font=(FT, 9), tags="list")
            return
        if not q:
            c.create_image(10, y, image=rr(SIDE - 20, 58, 10, BG_SIDE, outline="#26272d"), anchor="nw", tags="list")
            c.create_text(SIDE // 2, y + 29, text="Más juegos muy pronto", fill=TXT3, font=(FT, 9), tags="list")

    def _select(self, g):
        if self.runner.running:
            return
        self.sel = g
        self.cfg["selected"] = g.id
        core.save_config(self.cfg)
        self._list()
        self._page()

    # --------------------------------------------------------- página
    def _page(self):
        c, g = self.c, self.sel
        c.delete("page")
        X = SIDE + 26
        R = W - 26
        c.create_image(X, 46, image=self.img["logo_l_" + g.id], anchor="nw", tags="page")
        c.create_text(X + 94, 68, text=g.name, fill=TXT, font=(FD, 18, "bold"), anchor="w", tags="page")
        c.create_text(X + 94, 94, text=f"{g.platform} · Solo lee la pantalla, sin inyectar nada", fill=TXT2,
                      font=(FT, 9), anchor="w", tags="page")
        self.chip_bg = c.create_image(X + 94, 112, image=rr(96, 22, 11, CARD), anchor="nw", tags="page")
        self.chip_dot = c.create_oval(X + 104, 119, X + 112, 127, fill=TXT3, outline="", tags="page")
        self.chip_txt = c.create_text(X + 118, 123, text="Listo", fill=TXT2, font=(FT, 8, "bold"), anchor="w",
                                      tags="page")

        c.create_text(X, 150, text="MODO", fill=TXT3, font=(FT, 8, "bold"), anchor="w", tags="page")
        cw = (R - X - 12) // 2
        for i, (mid, title, desc) in enumerate(g.modes):
            x0 = X + i * (cw + 12)
            sel = g.cfg["mode"] == mid
            bg = c.create_image(x0, 162, image=rr(cw, 82, 12, "#2a221f" if sel else CARD,
                                                  outline=ACC if sel else LINE, width=1), anchor="nw", tags="page")
            gl = c.create_text(x0 + 22, 184, text=G_EGG if mid == "egg" else G_TRAIN,
                               fill=ACC if sel else TXT3, font=(FI, 13), tags="page")
            t = c.create_text(x0 + 42, 184, text=title, fill=TXT, font=(FT, 11, "bold"), anchor="w", tags="page")
            d = c.create_text(x0 + 16, 204, text=desc, fill=TXT2, font=(FT, 9), anchor="nw", width=cw - 30,
                              tags="page")
            rad = c.create_oval(x0 + cw - 30, 176, x0 + cw - 14, 192, outline=ACC if sel else "#4a4b53",
                                width=2, fill=ACC if sel else "", tags="page")
            if sel:
                c.create_text(x0 + cw - 22, 184, text=G_CHECK, fill="#1e1f24", font=(FI, 7), tags="page")
            else:
                self._hoverable((bg, gl, t, d, rad),
                                lambda b=bg: c.itemconfigure(b, image=rr(cw, 82, 12, CARD_HI, outline="#44454d")),
                                lambda b=bg: c.itemconfigure(b, image=rr(cw, 82, 12, CARD, outline=LINE)),
                                lambda m=mid: self._mode(m))

        # Botón principal
        y0 = 262
        self.btn = c.create_image(X, y0, image=rr(190, 46, 10, ACC), anchor="nw", tags="page")
        self.btn_t = c.create_text(X + 82, y0 + 23, text="Iniciar", fill="#1a1006", font=(FD, 12, "bold"),
                                   tags="page")
        c.create_image(X + 146, y0 + 12, image=rr(30, 22, 6, "#e0602a"), anchor="nw", tags=("page", "keycap"))
        self.btn_k = c.create_text(X + 161, y0 + 23, text="F6", fill="#1a1006", font=(FT, 8, "bold"), tags="page")
        self._hoverable([self.btn, self.btn_t, self.btn_k] + list(c.find_withtag("keycap")),
                        lambda: self._btn_hover(True), lambda: self._btn_hover(False), self._toggle)

        # Ajuste fino de la barra (solo Auto Huevo)
        ax = X + 214
        if g.cfg["mode"] == "egg":
            c.create_text(ax, y0 + 8, text="AJUSTE DE LA BARRA", fill=TXT3, font=(FT, 7, "bold"), anchor="w",
                          tags="page")
            for j, (glyph, delta) in enumerate([(G_MINUS, -1), (G_PLUS, 1)]):
                bx = ax + j * 92
                b = c.create_image(bx, y0 + 18, image=rr(28, 26, 7, CARD), anchor="nw", tags="page")
                gl = c.create_text(bx + 14, y0 + 31, text=glyph, fill=TXT2, font=(FI, 8), tags="page")
                self._hoverable((b, gl), lambda b=b: c.itemconfigure(b, image=rr(28, 26, 7, CARD_HI)),
                                lambda b=b: c.itemconfigure(b, image=rr(28, 26, 7, CARD)),
                                lambda d=delta: self._offset(d))
            self.off_t = c.create_text(ax + 60, y0 + 31, text="", fill=TXT, font=(FT, 10, "bold"), tags="page")
            self._offset(0)
        else:
            self.off_t = None
        # Zonas (para Roblox en ventana): cada una por separado
        zx = R - 152
        c.create_text(zx, y0 + 8, text="ZONAS", fill=TXT3, font=(FT, 7, "bold"), anchor="w", tags="page")
        for j, (key, label) in enumerate([("throw", "THROW"), ("bar", "Barra")]):
            bx, has = zx + j * 66, g.has_zone(key)
            col = OK if has else LINE
            b = c.create_image(bx, y0 + 18, image=rr(60, 26, 7, CARD, outline=col), anchor="nw", tags="page")
            t = c.create_text(bx + 30, y0 + 31, text=label, fill=TXT if has else TXT2, font=(FT, 8, "bold"),
                              tags="page")
            self._hoverable((b, t),
                            lambda b=b, col=col: c.itemconfigure(b, image=rr(60, 26, 7, CARD_HI, outline=col)),
                            lambda b=b, col=col: c.itemconfigure(b, image=rr(60, 26, 7, CARD, outline=col)),
                            lambda k=key: self._zones(k))
            for it in (b, t):
                c.tag_bind(it, "<Button-3>", lambda e, k=key: self._zones_reset(k))
        vx = R - 6
        self.vol = c.create_text(vx, y0 + 23, text=G_VOL if self.cfg["sound"] else G_MUTE, fill=TXT2,
                                 font=(FI, 12), tags="page")
        self._hoverable((self.vol,), lambda: c.itemconfigure(self.vol, fill=TXT),
                        lambda: c.itemconfigure(self.vol, fill=TXT2), self._sound)

        # Estadísticas
        sy = 326
        c.create_image(X, sy, image=rr(R - X, 70, 12, CARD), anchor="nw", tags="page")
        labels = [("throws", "Lanzamientos"), ("perfect", "Perfect"), ("frame", "Frame perfect"), ("x2", "Clics x2")]
        if g.cfg["mode"] == "train":
            labels = [("x2", "Clics x2"), ("react", "Reacción"), ("fps", "Captura"), ("time", "Tiempo")]
        colw = (R - X) / len(labels)
        self.stat_items = {}
        for i, (k, lab) in enumerate(labels):
            cx = X + colw * i + 18
            if i:
                c.create_line(X + colw * i, sy + 16, X + colw * i, sy + 54, fill=LINE, tags="page")
            self.stat_items[k] = c.create_text(cx, sy + 28, text="0", fill=TXT, font=(FD, 16, "bold"), anchor="w",
                                               tags="page")
            c.create_text(cx, sy + 51, text=lab, fill=TXT3, font=(FT, 8), anchor="w", tags="page")

        # Estado
        ly = 410
        c.create_image(X, ly, image=rr(R - X, 58, 12, BG_DEEP, outline="#24252b"), anchor="nw", tags="page")
        self.st_phase = c.create_text(X + 18, ly + 20, text="", fill=TXT, font=(FT, 10, "bold"), anchor="w",
                                      tags="page")
        self.st_hint = c.create_text(X + 18, ly + 40, text="", fill=TXT2, font=(FT, 9), anchor="w", tags="page",
                                     width=R - X - 150)
        self.st_meta = c.create_text(R - 16, ly + 20, text="", fill=TXT3, font=(FT, 8), anchor="e", tags="page")
        c.create_text(X, H - 24, text="F6 iniciar o parar · F8 cerrar", fill=TXT3, font=(FT, 8), anchor="w",
                      tags="page")
        self.upd_t = c.create_text(R, H - 24, text=f"v{VERSION}", fill=TXT3, font=(FT, 8), anchor="e",
                                   tags="page")
        c.tag_bind(self.upd_t, "<Enter>", lambda e: self.upd_info and c.configure(cursor="hand2"))
        c.tag_bind(self.upd_t, "<Leave>", lambda e: c.configure(cursor=""))
        c.tag_bind(self.upd_t, "<Button-1>", lambda e: self._update())

    def _btn_hover(self, on):
        self.hover_btn = on
        self._paint_btn()

    def _paint_btn(self):
        run = self.runner.running
        col = (BAD if run else ACC)
        if self.hover_btn:
            col = mix(col, "#ffffff", 0.12)
        self.c.itemconfigure(self.btn, image=rr(190, 46, 10, col))
        self.c.itemconfigure(self.btn_t, text="Detener" if run else "Iniciar")
        for it in self.c.find_withtag("keycap"):
            self.c.itemconfigure(it, image=rr(30, 22, 6, mix(col, "#000000", 0.14)))

    def _mode(self, m):
        if self.runner.running:
            return
        self.sel.cfg["mode"] = m
        core.save_config(self.cfg)
        self._page()

    def _offset(self, d):
        g = self.sel
        g.cfg["bar_offset_ms"] = max(-30, min(30, g.cfg["bar_offset_ms"] + d))
        v = g.cfg["bar_offset_ms"]
        if self.off_t:
            self.c.itemconfigure(self.off_t, text=f"{v:+d} ms" if v else "0 ms")
        if d:
            self._toast("Positivo = clic más tarde · negativo = más pronto")
            core.save_config(self.cfg)

    def _sound(self):
        self.cfg["sound"] = not self.cfg["sound"]
        self.c.itemconfigure(self.vol, text=G_VOL if self.cfg["sound"] else G_MUTE)
        core.save_config(self.cfg)

    def _toast(self, text, warn=False, secs=3.0):
        self.toast = (text, warn)
        self.toast_until = time.perf_counter() + secs

    # ------------------------------------------------------- créditos
    def _credits(self):
        if self.modal:
            return
        c = self.c
        self.modal = True
        c.itemconfigure(self.search_win, state="hidden")
        dim = Image.new("RGBA", (W, H), (0, 0, 0, 150))
        self.img["dim"] = ImageTk.PhotoImage(dim)
        bd = c.create_image(0, 0, image=self.img["dim"], anchor="nw", tags="modal")
        c.tag_bind(bd, "<Button-1>", lambda e: self._close_modal())
        cw, ch = 340, 318
        x0, y0 = (W - cw) // 2, (H - ch) // 2
        c.create_image(x0, y0, image=rr(cw, ch, 14, "#18191d", outline="#2a2b31"), anchor="nw", tags="modal")
        self.img["banner"] = banner_photo(cw - 2, 96, 14)
        c.create_image(x0 + 1, y0 + 1, image=self.img["banner"], anchor="nw", tags="modal")
        self.img["avatar_big"] = avatar_photo(80, "#18191d", ring_w=6)
        c.create_image(x0 + 18, y0 + 50, image=self.img["avatar_big"], anchor="nw", tags="modal")
        c.create_text(x0 + 22, y0 + 160, text=CREATOR, fill=TXT, font=(FD, 17, "bold"), anchor="w", tags="modal")
        c.create_text(x0 + 22, y0 + 184, text=f"Creador de {APP}", fill=TXT2, font=(FT, 9), anchor="w",
                      tags="modal")
        c.create_image(x0 + 16, y0 + 204, image=rr(cw - 32, 96, 10, "#1f2025"), anchor="nw", tags="modal")
        c.create_text(x0 + 30, y0 + 222, text=f"SOBRE {APP.upper()}", fill=TXT3, font=(FT, 8, "bold"), anchor="w",
                      tags="modal")
        c.create_text(x0 + 30, y0 + 236, text="Macros AFK para Roblox que solo leen la pantalla y simulan "
                                              "teclado y ratón. Nada de inyección.", fill=TXT2, font=(FT, 9),
                      anchor="nw", width=cw - 60, tags="modal")
        c.create_text(x0 + 30, y0 + 284, text=f"Versión {VERSION}", fill=TXT3, font=(FT, 8), anchor="w",
                      tags="modal")
        x = c.create_text(x0 + cw - 20, y0 + 20, text=G_CLOSE, fill="#e9e9ee", font=(FI, 9), tags="modal")
        self._hoverable((x,), lambda: None, lambda: None, self._close_modal)

    def _close_modal(self):
        if self.modal:
            self.c.delete("modal")
            self.c.itemconfigure(self.search_win, state="normal")
            self.modal = False

    # ------------------------------------------------------- control
    def _toggle(self):
        if self.runner.running:
            self.runner.stop()
            core.save_config(self.cfg)  # guarda también las zonas que el macro encontró solo
        else:
            if self.modal:
                self._close_modal()
            if self.wizard_on:
                return
            r = core.client_rect(self.sel.window_title)
            why = self.sel.not_ready((r[2] - r[0], r[3] - r[1]) if r else None)
            if why:
                self._restore()
                self._toast(why, warn=True, secs=6)
                return
            # La ventana se minimiza (sin robar el foco) y Roblox pasa delante.
            self._minimize(7)
            self.ran = True
            self.overlay.show()
            self.runner.start(self.sel)
            self.t_start = time.perf_counter()
        self._paint_btn()

    def _zones(self, key):
        if self.runner.running or self.wizard_on:
            return
        self._close_modal()
        ZoneWizard(self, key)

    def _zones_reset(self, key):
        if self.sel.has_zone(key):
            self.sel.clear_zone(key)
            core.save_config(self.cfg)
            self._page()
            self._toast("Zona borrada: vuelve a la posición automática de pantalla completa")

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
                self.toast, self.toast_until = (f"No se pudo actualizar: {e}", True), time.perf_counter() + 6

        threading.Thread(target=work, daemon=True).start()

    def _restart(self):
        core.save_config(self.cfg)
        release_instance()
        subprocess.Popen([sys.executable, str(core.BASE / "Afkore.pyw")], cwd=str(core.BASE))
        self._quit(save=False)

    def _quit(self, save=True):
        # Parar el hilo del macro antes de cerrar Tk y salir sin la limpieza final de
        # Python: así no salta el error "alloc: invalid block" al cerrar.
        self.runner.quit = True
        self.runner.running = False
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

    def tick(self):
        if not self._keys():
            return
        now = time.perf_counter()
        c, g, run = self.c, self.sel, self.runner.running
        if self.restart:
            self._restart()
            return
        hidden = bool(user32.IsIconic(self.hwnd))
        if hidden and (run or self.ran):
            # Ventana minimizada: solo la pastilla, a menor ritmo, para no quitarle tiempo al macro.
            # Al parar (F6) no se abre nada encima de Roblox: la pastilla dice "Parado".
            self._tick_hidden(now, run)
            self.was_running = run
            self.root.after(80, self.tick)
            return
        if self.ran:  # el usuario volvió a abrir la ventana
            self.ran = False
            self.overlay.hide()
            self._paint_btn()
        if self.fade < 1:
            self.fade = min(1.0, self.fade + 0.1)
            self.root.attributes("-alpha", self.fade)
        if run != self.was_running:
            self._paint_btn()
        self.was_running = run
        if now - self.rb_check > 1.0:
            self.rb_check = now
            r = core.client_rect(g.window_title)
            self.rb_size = (r[2] - r[0], r[3] - r[1]) if r else None
        if self.upd_state:
            c.itemconfigure(self.upd_t, text=self.upd_state, fill=ACC_HI)
        elif self.upd_info:
            c.itemconfigure(self.upd_t, text=f"Nueva versión {self.upd_info.get('version')} · Actualizar",
                            fill=ACC_HI)

        for kind, data in g.pop_events():
            if kind == "toast":
                self._toast(data, warn=True, secs=5)
            elif kind == "pulse":
                self.flash[data] = now
            elif kind == "alert" and self.cfg["sound"]:
                ctypes.windll.user32.MessageBeep(0x30)

        paused = run and self.runner.paused
        if not run:
            phase = "Listo" if not sum(g.stats.values()) else "En pausa"
            col = TXT3
        elif paused:
            phase, col = "Roblox no está delante", WARN
        else:
            phase = g.PHASES.get(g.phase, "Trabajando")
            col = WARN if g.warn else OK
        self.pulse = (self.pulse + 0.02) % 1.0 if run else 0.0
        p = abs(self.pulse * 2 - 1)

        c.itemconfigure(self.chip_dot, fill=mix(col, CARD, p * 0.5) if run else TXT3)
        c.itemconfigure(self.chip_txt, text="En marcha" if run else ("En pausa" if sum(g.stats.values()) else "Listo"))
        c.itemconfigure(self.st_phase, text=phase, fill=col if run else TXT)
        if now < self.toast_until:
            text, warn = self.toast
            c.itemconfigure(self.st_hint, text=text, fill=WARN if warn else ACC_HI)
        else:
            hint = g.hint if run else ("Pulsa Iniciar o F6 con Roblox abierto" if g.phase == "idle" else g.hint)
            missing = [n for k, n in (("throw", "THROW"), ("bar", "Barra")) if not g.has_zone(k)]
            if not run and g.cfg["mode"] == "egg" and self.rb_size and missing \
                    and (abs(self.rb_size[0] - 1920) > 40 or abs(self.rb_size[1] - 1080) > 40):
                hint = f"Roblox en ventana: configura la zona {' y '.join(missing)} (arriba a la derecha)"
            c.itemconfigure(self.st_hint, text=hint, fill=WARN if (run and g.warn) else TXT2)
        react = core.avg(g.react)
        c.itemconfigure(self.st_meta, text=f"{self.runner.fps:.0f} fps · {react:.0f} ms" if run else "")
        for it in c.find_withtag("rundot_" + g.id):
            c.itemconfigure(it, state="normal" if run else "hidden")

        vals = dict(g.stats)
        vals["react"] = f"{react:.0f} ms" if react else "—"
        vals["fps"] = f"{self.runner.fps:.0f} fps" if run else "—"
        el = (now - self.t_start) if run and hasattr(self, "t_start") else 0
        vals["time"] = f"{int(el // 60)}:{int(el % 60):02d}" if el else "—"
        for k, it in self.stat_items.items():
            v = vals.get(k, 0)
            age = now - self.flash.get(k, -9)
            c.itemconfigure(it, text=f"{v:,}".replace(",", ".") if isinstance(v, int) else v,
                            fill=mix(ACC_HI, TXT, age / 0.7) if age < 0.7 else TXT)

        self.root.after(16, self.tick)

    def _tick_hidden(self, now, run):
        g = self.sel
        for kind, data in g.pop_events():
            if kind == "toast":
                self.pill_msg = (data, now + 6)
                self._toast(data, warn=True, secs=6)
            elif kind == "pulse":
                self.flash[data] = now
            elif kind == "alert" and self.cfg["sound"]:
                user32.MessageBeep(0x30)
        if run and not self.was_running:
            self._paint_btn()
        self.pulse = (self.pulse + 0.1) % 1.0 if run else 0.0
        p = abs(self.pulse * 2 - 1)
        mode = next(t for m, t, _ in g.modes if m == g.cfg["mode"])
        if now < self.pill_msg[1]:
            self.overlay.update(self.pill_msg[0], WARN, p, "F6 parar" if run else "F6 seguir", WARN)
        elif not run:
            self.overlay.update(f"{APP} · Parado", TXT3, 0, "F6 seguir · F8 cerrar", TXT2)
        elif self.runner.paused:
            self.overlay.update(f"{APP} · {self.runner.why or 'En pausa'}", WARN, p)
        else:
            col = WARN if g.warn else OK
            self.overlay.update(f"{APP} · {mode} · {g.PHASES.get(g.phase, 'Trabajando')}", col, p)
        self.overlay.show()


def selftest():
    """afkore.exe --selftest: comprueba captura y recursos (escribe selftest.txt)."""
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
    App()
