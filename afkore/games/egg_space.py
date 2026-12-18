"""Tira un huevo al espacio (Roblox).

Auto Huevo: THROW visible -> E -> clic en la cima de la barra -> clic en los
"x2 LUCK" del vuelo -> saltar la animación de huevos -> repetir.
Auto Entreno: clic en el círculo morado "x2" mientras entrenas (aunque esté medio tapado).

Medidas tomadas en 1920x1080 y escaladas a otras resoluciones.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from .. import core

REF_W, REF_H = 1920, 1080
BAR_BOX = (1172, 288, 1286, 812)       # borde negro de la barra
THROW_BOX = (852, 804, 1196, 920)      # texto "THROW!" + tecla E
SC_E = 0x12


# ================================================================ visión
def hsv(bgr):
    f = bgr[..., :3].astype(np.float32) * (1.0 / 255.0)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn
    dz = np.where(d == 0, 1.0, d)
    h = np.where(mx == r, ((g - b) / dz) % 6.0,
                 np.where(mx == g, (b - r) / dz + 2.0, (r - g) / dz + 4.0)) * 60.0
    h = np.where(d == 0, 0.0, h)
    s = np.where(mx == 0, 0.0, d / np.where(mx == 0, 1.0, mx))
    return h, s, mx


def blobs(mask, cell=4, frac=0.3, reach=(2, 5)):
    gh, gw = mask.shape[0] // cell, mask.shape[1] // cell
    if not gh or not gw:
        return []
    grid = mask[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).mean(axis=(1, 3)) > frac
    on = np.argwhere(grid)
    if len(on) == 0 or len(on) > 4000:
        return []
    seen = np.zeros_like(grid)
    out = []
    ry, rx = reach
    for cy, cx in on:
        if seen[cy, cx]:
            continue
        stack, n = [(cy, cx)], 0
        seen[cy, cx] = True
        y0 = y1 = cy
        x0 = x1 = cx
        while stack:
            y, x = stack.pop()
            n += 1
            y0, y1, x0, x1 = min(y0, y), max(y1, y), min(x0, x), max(x1, x)
            for ny in range(max(0, y - ry), min(gh, y + ry + 1)):
                for nx in range(max(0, x - rx), min(gw, x + rx + 1)):
                    if grid[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        out.append((y0 * cell, x0 * cell, (y1 + 1) * cell, (x1 + 1) * cell, n))
    return out


DS = 4


def find_luck_popup(f, scale=None):
    """Pop-up "x2 LUCK": regalo (rojo y amarillo) en un disco azul claro, con la
    píldora verde "x2 LUCK" debajo. Se exigen los tres colores del icono encima
    de la píldora, así no confunde la hierba, el "100x LUCK" ni los huevos al
    abrirse, y funciona con cualquier fondo (también el cielo blanco del final).
    -> (x, y) | None"""
    H, W = f.shape[:2]
    sx = sy = scale if scale else min(W / REF_W, H / REF_H)
    DS = max(1, min(4, round(4 * sx)))  # en ventanas pequeñas se mira con más detalle
    small = f[::DS, ::DS]
    h, s, v = hsv(small)
    green = (h > 110) & (h < 140) & (s > 0.45) & (s < 0.8) & (v > 0.6) & (v < 0.93)
    red = ((h < 14) | (h > 348)) & (s > 0.6) & (v > 0.6)
    yel = (h > 36) & (h < 60) & (s > 0.55) & (v > 0.75)
    blu = (h > 180) & (h < 220) & (s > 0.12) & (s < 0.7) & (v > 0.75)
    best = None
    for y0, x0, y1, x1, _ in blobs(green):
        w, hh = x1 - x0, y1 - y0
        if w * DS < 40 * sx or w * DS > 420 * sx or hh * DS < 12 * sy or w / max(hh, 1) < 1.8:
            continue
        ry0 = max(0, y0 - int(1.3 * w))
        rx0 = max(0, x0 - int(0.15 * w))
        rx1 = min(h.shape[1], x1 + int(0.15 * w))
        A = float(w * w)
        rr = red[ry0:y0 + 1, rx0:rx1]
        nr = rr.sum() / A
        ny = yel[ry0:y0 + 1, rx0:rx1].sum() / A
        nb = blu[ry0:y0 + 1, rx0:rx1].sum() / A
        if nr < 0.06 or ny < 0.08 or nb < 0.07:
            continue
        ys, xs = np.nonzero(rr)
        pos = (int((xs.mean() + rx0) * DS), int((ys.mean() + ry0) * DS))
        sc = nr + ny + nb
        if best is None or sc > best[2]:
            best = (*pos, sc)
    return None if best is None else best[:2]


_N_ANG = 32
_ANG = np.linspace(0, 2 * np.pi, _N_ANG, endpoint=False)
_COS, _SIN = np.cos(_ANG), np.sin(_ANG)


def find_train_popup(f, scale=None):
    """Botón "x2" del entreno: disco morado con mano blanca y aro dorado.

    Se reconoce por su forma y no por el sitio: desde cada posible centro se
    lanzan 32 rayos y se mide a qué distancia aparece el aro dorado. Si en la
    mayoría de rayos sale a la misma distancia y por dentro es morado, es el
    botón. Así da igual que salga junto al Shop, encima de pesas moradas o
    medio tapado por textos (los rayos tapados simplemente no cuentan).
    -> (x, y) donde hacer clic | None
    """
    H, W = f.shape[:2]
    DS = max(1, int(round(H / 270)))       # se trabaja a ~270 px de alto
    g = f[::DS, ::DS, :3]
    h, s, v = hsv(g)
    gh, gw = h.shape
    pur = (h > 265) & (h < 310) & (s > 0.4) & (v > 0.6)
    white = (v > 0.8) & (s < 0.2)
    gold = (h > 20) & (h < 65) & (s > 0.4) & (v > 0.45)
    r_lo, r_hi = 0.055 * gh, 0.18 * gh      # radio del aro (en 540 px de alto mide ~60)
    T = int(r_hi) + 2
    # Posibles centros: sitios rodeados de morado o blanco (el disco con la mano).
    a = max(2, int(0.015 * gh))
    ii = np.pad((pur | white).astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    ys, xs = np.mgrid[a:gh - a:2, a:gw - a:2]
    ys, xs = ys.ravel(), xs.ravel()
    dens = (ii[ys + a + 1, xs + a + 1] - ii[ys - a, xs + a + 1]
            - ii[ys + a + 1, xs - a] + ii[ys - a, xs - a]) / float((2 * a + 1) ** 2)
    k = dens > 0.6
    if not k.any():
        return None
    ys, xs = ys[k], xs[k]
    if len(ys) > 2500:
        sel = np.linspace(0, len(ys) - 1, 2500).astype(int)
        ys, xs = ys[sel], xs[sel]
    t = np.arange(1, T)
    py = np.clip(ys[:, None, None] + np.rint(_SIN[None, :, None] * t).astype(int), 0, gh - 1)
    px = np.clip(xs[:, None, None] + np.rint(_COS[None, :, None] * t).astype(int), 0, gw - 1)
    gr = gold[py, px]                                       # (centro, rayo, paso)
    has = gr.any(2)
    d = np.where(has, gr.argmax(2) + 1, 0).astype(np.float32)
    cnt = has.sum(1)
    R = np.zeros(len(ys), np.float32)
    m = cnt > 0
    if m.any():
        dd = np.where(has[m], d[m], np.inf)
        dd.sort(axis=1)
        R[m] = dd[np.arange(int(m.sum())), (cnt[m] - 1) // 2]   # mediana de los rayos con dorado
    ok = has & (np.abs(d - R[:, None]) <= np.maximum(1.5, 0.1 * R[:, None]))
    cons = ok.mean(1)
    # Por dentro del aro, morado (la mano blanca y lo que tape no cuentan en contra del todo).
    inside = (t > 0.2 * R[:, None, None]) & (t < 0.85 * R[:, None, None]) & ok[:, :, None]
    fill = (pur[py, px] & inside).sum((1, 2)) / np.maximum(1, inside.sum((1, 2)))
    good = (R >= r_lo) & (R <= r_hi) & (cons >= 0.52) & (fill >= 0.45)
    if not good.any():
        return None
    score = np.where(good, cons + 0.5 * fill, 0)
    i = int(np.argmax(score))
    cy, cx, r = int(ys[i]), int(xs[i]), float(R[i])
    # Clic en el centro; si algo lo tapa, en la parte del disco que se ve.
    rv = max(2, int(r * 0.7))
    if cy - rv >= 0 and cx - rv >= 0 and cy + rv < gh and cx + rv < gw:
        sub = (pur | white)[cy - rv:cy + rv + 1, cx - rv:cx + rv + 1]
        c = max(1, rv // 5)
        if sub[rv - c:rv + c + 1, rv - c:rv + c + 1].mean() < 0.5:
            yy, xx = np.mgrid[-rv:rv + 1, -rv:rv + 1]
            vis = sub & (yy * yy + xx * xx <= rv * rv)
            if vis.sum() > 4:
                cy, cx = cy + int(yy[vis].mean()), cx + int(xx[vis].mean())
    return int(cx * DS + DS // 2), int(cy * DS + DS // 2)


def flight_line(f):
    """Línea blanca de distancia que cruza la pantalla durante el vuelo."""
    H, W = f.shape[:2]
    y0, y1 = int(H * 0.15), int(H * 0.74)
    x0, x1 = int(W * 0.03), int(W * 0.97)
    mn = f[y0:y1:2, x0:x1:4, :3].min(axis=2)
    w = (mn > 225).mean(axis=1)
    p = (mn >= 250).mean(axis=1)  # blanco puro: en el cielo blanco del final la línea solo se ve así
    for r in range(2, len(w) - 2):
        if w[r] > 0.8 and w[r - 2] < 0.4 and w[r + 2] < 0.4:
            return True
        if p[r] > 0.6 and p[r - 2] < 0.25 and p[r + 2] < 0.25:
            return True
    return False


def refine_bar(img, box):
    """Ajusta el recuadro dibujado a mano al contorno negro real de la barra."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = box
    mx, my = int((x1 - x0) * 0.3) + 4, int((y1 - y0) * 0.08) + 4
    X0, Y0, X1, Y1 = max(0, x0 - mx), max(0, y0 - my), min(W, x1 + mx), min(H, y1 + my)
    dark = img[Y0:Y1, X0:X1, :3].max(axis=2) < 75
    if dark.size == 0:
        return None
    cols = np.nonzero(dark.mean(axis=0) > 0.7)[0]
    if len(cols) < 2 or cols[-1] - cols[0] < 10:
        return None
    L, R = cols[0], cols[-1]
    inner = dark[:, L + (R - L) // 5:R - (R - L) // 5]
    rows = np.nonzero(inner.mean(axis=1) > 0.85)[0]
    if len(rows) < 2 or rows[-1] - rows[0] < (R - L) * 2:
        return None
    T, B = rows[0], rows[-1]
    k = (B - T) / (815 - 286)  # medidas del contorno en la imagen de referencia
    return (int(X0 + L + round(1 * k)), int(Y0 + T + round(2 * k)), int(X0 + R), int(Y0 + B - round(3 * k)))


def find_bar(img):
    """Busca la barra sin zonas: primero donde suele estar y, si no, recorre el ancho."""
    H, W = img.shape[:2]
    k = H / REF_H
    bw, y0, y1 = (BAR_BOX[2] - BAR_BOX[0]) * k, BAR_BOX[1] * k, BAR_BOX[3] * k
    for cx in [0.640 * W] + list(np.arange(bw, W - bw, bw * 0.6)):
        r = refine_bar(img, (int(cx - bw / 2), int(y0), int(cx + bw / 2), int(y1)))
        if r is None:
            continue
        w, h = r[2] - r[0], r[3] - r[1]
        full_h = (BAR_BOX[3] - BAR_BOX[1]) * k
        if abs(h - full_h) < full_h * 0.25 and abs(w - bw) < bw * 0.3 and Bar(W, H, r).present(img):
            return r
    return None


def find_throw(img, tpl):
    """Busca el botón THROW sin zonas. Escala con el alto, pero su posición varía.
    Devuelve (similitud, recuadro) del mejor sitio en la mitad de abajo."""
    from numpy.lib.stride_tricks import sliding_window_view as swv
    from PIL import Image
    H, W = img.shape[:2]
    k = H / REF_H
    y_from = int(H * 0.45)
    best = (0.0, None)
    for f in k * np.array([0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15]):
        tw, th = int(tpl.shape[1] * f), int(tpl.shape[0] * f)
        if tw < 20 or tw >= W or th >= H - y_from:
            continue
        d = max(1, round(tw / 48))
        t = np.asarray(Image.fromarray(np.ascontiguousarray(tpl[..., 2::-1])).resize((tw // d, th // d)))[..., ::-1]
        t = t.astype(np.int16)
        reg = img[y_from::d, ::d, :3].astype(np.int16)
        if reg.shape[0] < t.shape[0] or reg.shape[1] < t.shape[1]:
            continue
        win = swv(reg, t.shape, axis=(0, 1, 2))[:, :, 0]
        sim = (np.abs(win - t).max(axis=-1) < 45).mean(axis=(-1, -2))
        iy, ix = np.unravel_index(int(np.argmax(sim)), sim.shape)
        if sim[iy, ix] > best[0]:
            x, y = int(ix * d), int(y_from + iy * d)
            best = (float(sim[iy, ix]), (x, y, x + tw, y + th))
    return best


class Bar:
    def __init__(self, W, H, box=None):
        if box:
            x0, y0, x1, y1 = box
        else:
            # El juego coloca la barra a 0,64 del ancho y la escala con el alto de la ventana.
            k = H / REF_H
            cx = (BAR_BOX[0] + BAR_BOX[2]) / 2 / REF_W * W
            hw = (BAR_BOX[2] - BAR_BOX[0]) / 2 * k
            x0, y0, x1, y1 = cx - hw, BAR_BOX[1] * k, cx + hw, BAR_BOX[3] * k
        sy = (y1 - y0) / (BAR_BOX[3] - BAR_BOX[1])
        self.scale = sy
        self.box = (x0, y0, x1, y1)
        bw, bh = x1 - x0, y1 - y0
        self.border_l, self.border_r = int(x0 + bw * 0.03), int(x1 - bw * 0.035)
        self.bl_cols = np.arange(int(x0 - 1), int(x0 + max(3, bw * 0.08)))
        self.br_cols = np.arange(int(x1 - max(3, bw * 0.08)), int(x1 + 2))
        self.in_x0, self.in_x1 = int(x0 + bw * 0.12), int(x1 - bw * 0.10)
        self.in_y0, self.in_y1 = int(y0 + bh * 0.017), int(y1 - bh * 0.013)
        self.out_l, self.out_r = int(x0 - bw * 0.07), int(x1 + bw * 0.07)
        self.top = y0 + 0.0057 * bh               # centro del marcador en la cima (y=291 en 1080p)
        self.near_top = self.in_y0 + 0.25 * bh    # a partir de aquí se apunta
        # Columnas justo por fuera de la barra: el marcador sobresale con contorno negro.
        d = max(1, round(2 * sy))
        self.ol_cols = np.array([self.out_l - d, self.out_l, self.out_l + d])
        self.or_cols = np.array([self.out_r - d, self.out_r, self.out_r + d])
        self.gap = (max(4, int(11 * sy)), int(36 * sy) + 2)  # alto del relleno del marcador
        self.track_rows = np.arange(int(y0 - 0.06 * bh), int(y1))
        self.center = (int((x0 + x1) / 2), int(y0 + bh * 0.55))
        self.mid = int((x0 + x1) / 2)
        self.border_rows = np.arange(self.in_y0, self.in_y1, 4)
        self.scan_rows = np.arange(self.in_y0, self.in_y1)
        self.scan_cols = np.linspace(self.in_x0 + 6, self.in_x1 - 6, 8).astype(int)
        self.rb_rows = np.linspace(self.in_y0 + 0.2 * bh, self.in_y1 - 6, 8).astype(int)
        self.rb_cols = np.linspace(self.in_x0, self.in_x1, 12).astype(int)
        self.speed = 640 * sy  # px/s medidos

    def present(self, f):
        # Borde negro: el píxel más oscuro de unas pocas columnas junto a cada lado.
        bl = f[np.ix_(self.border_rows, self.bl_cols)][..., :3].max(axis=2).min(axis=1) < 75
        br = f[np.ix_(self.border_rows, self.br_cols)][..., :3].max(axis=2).min(axis=1) < 75
        if bl.mean() < 0.7 or br.mean() < 0.7:
            return False
        _, s, v = hsv(f[self.border_rows, self.mid])
        return ((s > 0.4) & (v > 0.45)).mean() > 0.6 or self.rainbow(f)

    def marker(self, f):
        inner = f[np.ix_(self.scan_rows, self.scan_cols)][..., :3].min(axis=2) > 225
        side = (f[self.scan_rows, self.out_l, :3].min(axis=1) > 225) | \
               (f[self.scan_rows, self.out_r, :3].min(axis=1) > 225)
        rows = np.nonzero((inner.mean(axis=1) >= 0.8) & side)[0]
        return float(self.scan_rows[rows].mean()) if len(rows) >= 3 else None

    def track(self, f, prev=None):
        """Centro del marcador por su contorno negro (sirve también en arcoíris).

        Busca dos franjas oscuras (contorno de arriba y de abajo) con relleno
        claro entre ellas, a ambos lados de la barra. Si hay una posición
        previa, solo mira cerca de ella para no confundirse con el fondo.
        """
        rows = self.track_rows
        if prev is not None:
            win = 70 * self.scale
            rows = rows[(rows > prev - win) & (rows < prev + win)]
            if len(rows) < 6:
                return None
        L = f[np.ix_(rows, self.ol_cols)][..., :3].max(axis=2)
        R = f[np.ix_(rows, self.or_cols)][..., :3].max(axis=2)
        dark = ((L < 80).sum(axis=1) >= 2) & ((R < 80).sum(axis=1) >= 2)
        lit = (L[:, 1] > 120) & (R[:, 1] > 120)
        idx = np.nonzero(dark)[0]
        if len(idx) < 2:
            return None
        groups = np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)
        best = None
        for a, b in zip(groups, groups[1:]):
            gap = b[0] - a[-1] - 1
            if self.gap[0] <= gap <= self.gap[1] and lit[a[-1] + 2:b[0] - 1].mean() > 0.7:
                y = float(rows[a[-1]] + rows[b[0]]) / 2
                if best is None or (prev is not None and abs(y - prev) < abs(best - prev)):
                    best = y
        return best

    def frame_perfect(self, f):
        """Texto "+20% HEIGHT" bajo la barra (solo sale con FRAME PERFECT)."""
        x0, _, x1, y1 = self.box
        k = self.scale
        reg = f[max(0, int(y1 + 103 * k)):int(y1 + 136 * k), max(0, int(x0 - 62 * k)):int(x1 + 64 * k)]
        if reg.size == 0:
            return False
        h, s, v = hsv(reg)
        return int(((v > 0.82) & (((h > 38) & (h < 70) & (s > 0.25)) | (s < 0.15))).sum()) > 60 * k * k

    def rainbow(self, f):
        h, s, v = hsv(f[np.ix_(self.rb_rows, self.rb_cols)])
        ok = (s > 0.35) & (v > 0.35)
        n = 0
        for i in range(len(self.rb_rows)):
            hv = h[i][ok[i]]
            n += len(hv) >= 6 and len(set((hv // 45).astype(int).tolist())) >= 4
        return n >= len(self.rb_rows) * 0.6


# ============================================================ auto vender
# Medidas tomadas con la ventana de Roblox de afkore (720x540). Si es otra, se escalan.
SELL_REF = (720, 540)
S_PETS = (674, 268)        # botón Pets (derecha)
S_EQUIP = (559, 424)       # "Equip Best" del panel My Pets
S_PANEL_X = (466, 320)     # pestaña ">" que cierra el panel My Pets
S_BAG = (238, 33)          # mochila: abre y cierra el inventario
S_SORT = (520, 133)        # "SORT: ..." (cada clic cambia el orden)
S_TOP = (375, 135)         # SELL / CANCEL
S_LEFT = (102, 430)        # SELECT ALL / CLEAR
S_SELLN = (520, 430)       # "SELL N PETS"
S_PARK = (420, 95)         # sitio sin botones: aquí se deja el ratón para que no salgan fichas de mascotas
R_PANEL = (485, 142, 705, 166)
R_EQUIP = (495, 412, 625, 436)
R_TOP = (330, 125, 425, 146)
R_LEFT = (25, 418, 185, 444)
R_SELLN = (470, 418, 600, 444)
R_SORT = (448, 124, 566, 144)
TILE_X0, TILE_DX, TILE_Y0, TILE_DY, TILE_W, TILE_H = 7, 117.6, 171, 109, 103, 97
SELL_EVERY = (0, 25, 50, 75, 100, 150, 200, 300, 400, 500)
SELL_KEEP_MAX = 50          # se baja con la rueda si no caben en pantalla


class SellAbort(Exception):
    pass


def _box(f, box):
    H, W = f.shape[:2]
    kx, ky = W / SELL_REF[0], H / SELL_REF[1]
    x0, y0, x1, y1 = box
    return f[int(y0 * ky):int(y1 * ky), int(x0 * kx):int(x1 * kx)]


def _colors(reg):
    h, s, v = hsv(reg)
    return {
        "mag": float(((h > 285) & (h < 325) & (s > 0.4) & (v > 0.6)).mean()),
        "red": float((((h < 12) | (h > 345)) & (s > 0.6) & (v > 0.6)).mean()),
        "gray": float(((s < 0.15) & (v > 0.45) & (v < 0.95)).mean()),
        "blue": float(((h > 190) & (h < 220) & (s > 0.5) & (v > 0.6)).mean()),
        "yel": float(((h > 35) & (h < 55) & (s > 0.5) & (v > 0.7)).mean()),
    }


def ui_panel_open(f):
    """Panel "My Pets" abierto (cabecera morada y botón Equip Best)."""
    return _colors(_box(f, R_PANEL))["mag"] > 0.3 and _colors(_box(f, R_EQUIP))["yel"] > 0.4


def ui_inventory(f):
    """Inventario abierto y en modo normal (botón SELL rojo arriba)."""
    return _colors(_box(f, R_TOP))["red"] > 0.45


def ui_sell_mode(f):
    """Modo vender: CANCEL gris arriba y abajo SELECT ALL (azul) o CLEAR (gris)."""
    left = _colors(_box(f, R_LEFT))
    return _colors(_box(f, R_TOP))["gray"] > 0.35 and (left["blue"] > 0.3 or left["gray"] > 0.4)


def ui_sell_ready(f):
    """Hay mascotas marcadas: botón rojo "SELL N PETS" abajo."""
    return _colors(_box(f, R_SELLN))["red"] > 0.4


def ui_all_selected(f):
    """SELECT ALL pulsado: abajo pone CLEAR (gris) y el botón de vender está en rojo."""
    return _colors(_box(f, R_LEFT))["gray"] > 0.4 and ui_sell_ready(f)


def ui_pets_button(f):
    """Botón Pets (círculo turquesa con la huella) a la derecha. -> punto donde pulsar | None"""
    H, W = f.shape[:2]
    kx, ky = W / SELL_REF[0], H / SELL_REF[1]
    x0, y0 = int(620 * kx), int(215 * ky)
    reg = f[y0:int(325 * ky), x0:int(720 * kx)]
    h, s, v = hsv(reg)
    teal = (h > 165) & (h < 195) & (s > 0.35) & (v > 0.45)
    if teal.mean() < 0.15:
        return None
    ys, xs = np.nonzero(teal)
    cx, cy = (xs.mean() + x0) / kx, (ys.mean() + y0) / ky
    if abs(cx - S_PETS[0]) > 15 or abs(cy - S_PETS[1]) > 15:
        return None
    return int(cx), int(cy)


def tile_box(k):
    c, r = k % 6, k // 6
    x0, y0 = TILE_X0 + TILE_DX * c, TILE_Y0 + TILE_DY * r
    return x0, y0, x0 + TILE_W, y0 + TILE_H


def tile_point(k):
    """Dónde pulsar una casilla: arriba a la izquierda (lejos de la "x" y del botón Pets)."""
    x0, y0, _, _ = tile_box(k)
    return x0 + 28, y0 + 34


def tile_selected(f, k):
    """Casilla marcada para vender: borde izquierdo rojo."""
    x0, y0, _, y1 = tile_box(k)
    return _colors(_box(f, (x0, y0 + 18, x0 + 6, y1 - 18)))["red"] > 0.6


SORT_NAMES = ("BEST $/s", "HEAVIEST", "RAREST", "NEWEST", "LOWEST #")  # orden en que van saliendo
_SORTS = None


def ui_sort(f):
    """Qué orden pone el inventario (índice en SORT_NAMES) o None si no se lee bien
    (por ejemplo, porque un anuncio lo tapa)."""
    global _SORTS
    if _SORTS is None:
        _SORTS = np.load(core.ASSETS / "egg_sorts.npy")
    reg = _box(f, R_SORT)[..., :3].min(axis=2) > 200
    t0 = _SORTS[0]
    if reg.shape != t0.shape:
        from PIL import Image
        reg = np.asarray(Image.fromarray(reg.astype(np.uint8) * 255).resize((t0.shape[1], t0.shape[0]))) > 127
    sc = []
    for t in _SORTS:
        best = 0.0
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                m = np.roll(np.roll(reg, dy, 0), dx, 1)
                best = max(best, (t & m).sum() / max(1, (t | m).sum()))
        sc.append(best)
    order = np.argsort(sc)[::-1]
    if sc[order[0]] < 0.6 or sc[order[0]] - sc[order[1]] < 0.15:
        return None
    return int(order[0])


def ui_sort_best(f):
    return ui_sort(f) == 0


def _frac(f, cx, cy, rx, ry, test):
    reg = _box(f, (cx - rx, cy - ry, cx + rx, cy + ry))
    if reg.size == 0:
        return 0.0
    h, s, v = hsv(reg)
    return float(test(h, s, v).mean())


# Colores de cada botón (para comprobar que está de verdad y no tapado por un anuncio).
KIND = {
    "red": lambda h, s, v: ((h < 12) | (h > 345)) & (s > 0.6) & (v > 0.6),
    "gray": lambda h, s, v: (s < 0.15) & (v > 0.45) & (v < 0.95),
    "blue": lambda h, s, v: (h > 190) & (h < 220) & (s > 0.5) & (v > 0.6),
    "yellow": lambda h, s, v: (h > 35) & (h < 55) & (s > 0.5) & (v > 0.7),
    "tab": lambda h, s, v: (h > 285) & (h < 315) & (s > 0.5) & (v > 0.75),
    "bag": lambda h, s, v: (h > 8) & (h < 24) & (s > 0.6) & (v > 0.5),
    "green": lambda h, s, v: (h > 75) & (h < 110) & (s > 0.5) & (v > 0.6),
}
B_YES = (462, 414, 578, 446)   # "Sell N pets for $X?" -> YES (verde). Al lado está NO.


def ui_confirm(f):
    """Pregunta final del juego: "Sell N pets for $X?" con el botón YES verde."""
    return _frac(f, 520, 430, 30, 8, KIND["green"]) > 0.25 and not ui_sell_ready(f)
B_TOP = (326, 123, 430, 147)       # SELL / CANCEL
B_LEFT = (20, 416, 188, 446)       # SELECT ALL / CLEAR
B_SELLN = (456, 416, 640, 446)     # SELL N PETS (a la derecha lo tapan Pets y el copo)
B_EQUIP = (492, 410, 628, 438)
B_TAB = (458, 300, 476, 342)
B_BAG = (222, 14, 256, 52)


def _ad_pixels(h, s, v):
    """Colores de los anuncios que flotan encima ("+1 EQUIP ◎49" rosa y "X2 CASH" verde)."""
    pink = (h > 315) & (h < 336) & (s > 0.55) & (v > 0.8)
    cash = (h > 105) & (h < 132) & (s > 0.45) & (v > 0.5)
    return pink | cash


def button_point(f, box, kind, need=0.7):
    """Sitio del botón donde se ve su color de verdad (sin letras ni anuncios encima).
    -> (x, y) del juego, lo más centrado posible | None si no se ve el botón."""
    H, W = f.shape[:2]
    kx, ky = W / SELL_REF[0], H / SELL_REF[1]
    x0, y0, x1, y1 = box
    reg = f[int(y0 * ky):int(y1 * ky), int(x0 * kx):int(x1 * kx)]
    if reg.size == 0:
        return None
    h, s, v = hsv(reg)
    ok = KIND[kind](h, s, v)
    ad = _ad_pixels(h, s, v)
    rh, rw = ok.shape
    rx, ry = max(2, int(5 * kx)), max(2, int(3 * ky))
    cx, cy = rw / 2, rh / 2
    best = None
    for yy in range(ry, rh - ry, 2):
        for xx in range(rx, rw - rx, 3):
            win = ok[yy - ry:yy + ry + 1, xx - rx:xx + rx + 1]
            if win.mean() < need or ad[max(0, yy - 6):yy + 7, max(0, xx - 8):xx + 9].any():
                continue
            d = (xx - cx) ** 2 + (yy - cy) ** 2
            if best is None or d < best[0]:
                best = (d, xx, yy)
    if best is None:
        return None
    return int(x0 + best[1] / kx), int(y0 + best[2] / ky)


def find_bag(f):
    """Botón del inventario (mochila naranja en un círculo oscuro) arriba a la izquierda.
    Roblox mueve esa barra (con o sin el menú ≡, chat, micro...), así que se busca en
    vez de usar un sitio fijo. -> (x, y) del juego | None"""
    H, W = f.shape[:2]
    kx, ky = W / SELL_REF[0], H / SELL_REF[1]
    x0, y0, x1, y1 = int(90 * kx), int(8 * ky), int(340 * kx), int(60 * ky)
    h, s, v = hsv(f[y0:y1, x0:x1])
    org = ((h > 8) & (h < 26) & (s > 0.55) & (v > 0.45)).astype(np.float32)
    dark = (v < 0.22).astype(np.float32)
    I = np.pad(org.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    D = np.pad(dark.cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def S(A, ya, xa, yb, xb):
        return A[yb, xb] - A[ya, xb] - A[yb, xa] + A[ya, xa]

    r, R = max(4, int(9 * kx)), max(8, int(17 * kx))
    hh, ww = org.shape
    best = None
    for y in range(R, hh - R):
        for x in range(R, ww - R):
            o = S(I, y - r, x - r, y + r, x + r) / (4 * r * r)
            if o < 0.45:
                continue
            ring = (S(D, y - R, x - R, y + R, x + R) - S(D, y - r, x - r, y + r, x + r)) / (4 * R * R - 4 * r * r)
            if ring < 0.35:
                continue
            if best is None or o + ring > best[0]:
                best = (o + ring, x, y)
    if best is None:
        return None
    return int((best[1] + x0) / kx), int((best[2] + y0) / ky)


def tile_heart(f, k):
    """La casilla tiene corazón (arriba a la derecha). Solo vale fuera del modo vender."""
    x0, y0, _, _ = tile_box(k)
    reg = _box(f, (x0 + 76, y0 + 4, x0 + 103, y0 + 30))
    if reg.size == 0:
        return False
    h, s, v = hsv(reg)
    return float((((h > 335) | (h < 8)) & (s > 0.5) & (v > 0.75)).mean()) > 0.15


B_HEART = (426, 71)   # botón corazón de la barra que sale arriba al pulsar una mascota
R_HEART = (410, 58, 442, 86)
R_BARBTN = (470, 58, 600, 86)   # a su derecha: SELL (rojo) o KEPT (gris). NUNCA se pulsa.


def fav_bar(f):
    """Barra de la mascota pulsada: "off" (corazón gris y SELL al lado), "on" (corazón rosa
    y KEPT) o None si no está."""
    h, s, v = hsv(_box(f, R_HEART))
    gray = float(((s < 0.12) & (v > 0.35) & (v < 0.75)).mean())
    pink = float((((h > 320) | (h < 8)) & (s > 0.3) & (v > 0.7)).mean())
    h2, s2, v2 = hsv(_box(f, R_BARBTN))
    red = float((((h2 < 12) | (h2 > 345)) & (s2 > 0.6) & (v2 > 0.6)).mean())
    dark = float(((s2 < 0.15) & (v2 < 0.4)).mean())
    if gray > 0.3 and pink > 0.15 and red > 0.4:
        return "off"
    if gray < 0.1 and pink > 0.12 and dark > 0.5:
        return "on"
    return None


def _sel_red(h, s, v):
    """Rojo puro del borde de una casilla marcada (no el rojo anaranjado del fondo de rareza)."""
    return ((h < 5) | (h > 348)) & (s > 0.6) & (v > 0.85)


GRID_Y = (150, 404)   # parte visible de la cuadrícula en modo vender (abajo tapa la barra CLEAR/SELL)


def selected_tiles(f):
    """Casillas marcadas para vender que se ven, en orden de lectura, aunque la lista esté
    desplazada: se busca el borde izquierdo rojo de cada columna.
    -> [(fila_y, col, (x, y) donde pulsar, (y_a, y_b))]"""
    H, W = f.shape[:2]
    kx, ky = W / SELL_REF[0], H / SELL_REF[1]
    found = []
    for col in range(6):
        x0 = TILE_X0 + col * TILE_DX
        reg = f[int(GRID_Y[0] * ky):int(GRID_Y[1] * ky), int((x0 + 1) * kx):int((x0 + 7) * kx) + 1]
        h, s, v = hsv(reg)
        red = _sel_red(h, s, v).mean(axis=1) > 0.5
        y = 0
        n = len(red)
        runs = []
        while y < n:
            if not red[y]:
                y += 1
                continue
            a = y
            while y < n and red[y]:
                y += 1
            ya, yb = GRID_Y[0] + a / ky, GRID_Y[0] + y / ky
            # Un anuncio encima parte el borde en dos trozos: son la misma casilla.
            if runs and ya - runs[-1][1] < 40 and yb - runs[-1][0] < TILE_H + 15:
                runs[-1][1] = yb
            else:
                runs.append([ya, yb])
        for ya, yb in runs:
            if yb - ya >= 15:
                found.append([ya, col, yb])
    found.sort()
    rows, out = [], []
    for ya, col, yb in found:
        if not rows or ya - rows[-1] > 40:
            rows.append(ya)
        out.append((len(rows) - 1, col, ya, yb))
    out.sort(key=lambda t: (t[0], t[1]))
    res = []
    for r, col, ya, yb in out:
        x0 = TILE_X0 + col * TILE_DX
        pt = None
        for dx, yy in ((30, ya + 22), (30, yb - 22), (55, ya + 22), (80, ya + 22), (30, (ya + yb) / 2)):
            q = (x0 + dx, max(ya + 6, min(yb - 6, yy)))
            if _frac(f, q[0], q[1], 14, 10, _ad_pixels) < 0.02:
                pt = q
                break
        res.append((r, col, pt, (ya, yb)))
    return res


def strip_clear(f, col, ya, yb):
    """El borde izquierdo de esa casilla ya no está rojo (y no lo tapa ningún anuncio)."""
    x0 = TILE_X0 + col * TILE_DX
    reg = _box(f, (x0, ya + 4, x0 + 6, yb - 4))
    if reg.size == 0:
        return False
    h, s, v = hsv(reg)
    red = float(_sel_red(h, s, v).mean())
    ads = float(_ad_pixels(h, s, v).mean())
    return red < 0.2 and ads < 0.02


def grid_sig(f):
    H, W = f.shape[:2]
    reg = f[int(GRID_Y[0] * H / SELL_REF[1]):int(GRID_Y[1] * H / SELL_REF[1]), :int(560 * W / SELL_REF[0]), :3]
    return reg[::6, ::6].astype(np.int16)


def tile_points(k):
    """Sitios posibles para pulsar una casilla, de más a menos seguro."""
    x0, y0, _, _ = tile_box(k)
    return [(x0 + 22, y0 + 26), (x0 + 30, y0 + 40), (x0 + 22, y0 + 72), (x0 + 52, y0 + 52), (x0 + 80, y0 + 74)]


def tile_click_point(f, k):
    """Un sitio de la casilla sin anuncios encima, o None si está todo tapado."""
    for pt in tile_points(k):
        if _frac(f, pt[0], pt[1], 14, 10, _ad_pixels) < 0.02:
            return pt
    return None


# ================================================================= juego
class EggSpace:
    id = "egg_space"
    name = "Throw An Egg Into Space"
    platform = "Roblox"
    window_title = "Roblox"
    logo = "egg_logo.png"
    modes = [
        ("egg", "Auto Huevo", "Lanza, saca PERFECT y pilla los x2"),
        ("train", "Auto Entreno", "Pulsa los x2 morados al entrenar"),
    ]
    defaults = {"mode": "egg", "bar_offset_ms": 0, "click_hold_ms": 10, "throw_threshold": 0.82, "lag_ms": 20.0,
                "zones": None, "sell_every": 0, "sell_keep": 5, "sell_since": 0, "best_pos": 3}

    PHASES = {"button": "Buscando THROW", "wait_bar": "Esperando la barra", "bar": "Apuntando a la cima",
              "flight": "En vuelo", "hatch": "Saltando animación", "train": "Entrenando", "sell": "Vendiendo mascotas"}

    def __init__(self, cfg):
        self.cfg = cfg
        self.tpl = np.load(core.ASSETS / "egg_throw_tpl.npy")
        self.stats = {"throws": 0, "perfect": 0, "frame": 0, "x2": 0}
        self.react = []
        self.events = []
        self.lock = threading.Lock()
        self.phase, self.hint, self.warn = "idle", "Pulsa Iniciar o F6", False
        self.btn_sim = 0.0
        self._geo = None
        self.sell_test = False   # "Probar": hace todo menos el último clic
        self._seller = None
        self._sell_off = False   # se apaga si algo sale raro al vender

    # ------------------------------------------------------------ util
    def toast(self, text):
        with self.lock:
            self.events.append(("toast", text))

    def emit(self, kind, data=None):
        with self.lock:
            self.events.append((kind, data))

    def pop_events(self):
        with self.lock:
            ev, self.events = self.events, []
        return ev

    def reset_run(self):
        mode = self.cfg["mode"]
        self._set("button" if mode == "egg" else "train",
                  "Buscando el botón THROW" if mode == "egg" else "Esperando los x2")
        self._seen = 0
        self._fav_pending = mode == "egg" and int(self.cfg.get("best_pos", 0)) > 0
        self._fav_fails = 0

    def on_stop(self):
        self.phase, self.hint, self.warn = "idle", "En pausa · F6 para seguir", False

    def _set(self, phase, hint, warn=False):
        self.phase, self.hint, self.warn = phase, hint, warn
        self._t = time.perf_counter()

    ZONE_TPL = "zona_throw.npy"

    def _zone(self, key, W, H):
        """Recuadro guardado para esta zona, reescalado al tamaño actual de la ventana."""
        z = (self.cfg.get("zones") or {}).get(key)
        if not isinstance(z, dict):
            return None
        kx, ky = W / z["client"][0], H / z["client"][1]
        r = z["rect"]
        return int(r[0] * kx), int(r[1] * ky), int(r[2] * kx), int(r[3] * ky)

    def _geom(self, f):
        H, W = f.shape[:2]
        if self._geo == (W, H):
            return
        self._geo = (W, H)
        sx, sy = W / REF_W, H / REF_H
        bar = self._zone("bar", W, H)
        self.bar = Bar(W, H, bar) if bar else Bar(W, H)
        tb = self._zone("throw", W, H)
        tpl_file = core.DATA / self.ZONE_TPL
        if tb and tpl_file.exists():
            self.tb, tpl = tb, np.load(tpl_file)
        else:
            x0, y0, x1, y1 = THROW_BOX
            self.tb, tpl = (int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)), self.tpl
        tw, th = self.tb[2] - self.tb[0], self.tb[3] - self.tb[1]
        if tpl.shape[1] != tw or tpl.shape[0] != th:
            from PIL import Image
            tpl = np.asarray(Image.fromarray(np.ascontiguousarray(tpl[..., 2::-1])).resize((tw, th)))[..., ::-1]
        self.tpl_s = tpl[::3, ::3, :3].astype(np.int16)
        self.scale = self.bar.scale
        self.skip_pt = (W // 2, int(H * 0.37))

    # Botón THROW: % de píxeles que coinciden con la plantilla. Visible da 85-100 %
    # (aunque un aviso tape un trozo); oculto o en vuelo, menos del 15 %.
    thr = 0.5

    # Zonas: cada una se configura por separado (botones "THROW" y "Barra").
    zone_steps = {
        "throw": ("Rodea el botón THROW", None),
        "bar": ("Rodea la barra de fuerza", "key_e"),
    }

    def apply_zone(self, key, client, rect, shot):
        """Guarda una zona dibujada (rect en la captura BGR shot). Devuelve un error o None."""
        x0, y0, x1, y1 = rect
        if key == "throw":
            if x1 - x0 < 12 or y1 - y0 < 8:
                return "El recuadro es demasiado pequeño: rodea todo el botón THROW"
            np.save(core.DATA / self.ZONE_TPL, shot[y0:y1, x0:x1].copy())
        else:
            rect = refine_bar(shot, rect) or find_bar(shot)
            if rect is None:
                return "No encontré la barra en el recuadro. Pulsa Barra otra vez con la barra en pantalla"
        zones = self.cfg.get("zones")
        if not isinstance(zones, dict) or "client" in zones:  # formato antiguo
            zones = {}
        zones[key] = {"client": list(client), "rect": [int(v) for v in rect]}
        self.cfg["zones"] = zones
        self._geo = None
        return None

    def not_ready(self, size):
        """Motivo para no empezar todavía, o None. En ventana hacen falta las dos zonas."""
        if self.cfg["mode"] != "egg" or not size:
            return None
        if abs(size[0] - REF_W) <= 40 and abs(size[1] - REF_H) <= 40:
            return None
        return None  # sin zonas, el macro las busca solo

    def throw_on_screen(self, bgr):
        """¿Se ve el botón THROW en esta captura? (para el asistente de zonas)"""
        self._geo = None
        self._geom(bgr)
        ok = self.throw_visible(bgr)
        self._geo = None
        return ok

    def _auto_zone(self, key, f, rect, msg):
        H, W = f.shape[:2]
        if key == "throw":
            x0, y0, x1, y1 = rect
            np.save(core.DATA / self.ZONE_TPL, f[y0:y1, x0:x1, :3].copy())
        zones = self.cfg.get("zones")
        if not isinstance(zones, dict) or "client" in zones:
            zones = {}
        zones[key] = {"client": [W, H], "rect": [int(v) for v in rect], "auto": True}
        self.cfg["zones"] = zones
        self._geo = None
        self._geom(f)
        self.emit("toast", msg)

    def clear_zone(self, key):
        zones = self.cfg.get("zones") or {}
        if isinstance(zones, dict):
            zones.pop(key, None)
        self.cfg["zones"] = zones or None
        self._geo = None

    def has_zone(self, key):
        z = self.cfg.get("zones")
        return isinstance(z, dict) and isinstance(z.get(key), dict)

    def throw_visible(self, f):
        x0, y0, x1, y1 = self.tb
        cur = f[y0:y1:3, x0:x1:3, :3].astype(np.int16)
        h = min(cur.shape[0], self.tpl_s.shape[0])
        w = min(cur.shape[1], self.tpl_s.shape[1])
        d = np.abs(cur[:h, :w] - self.tpl_s[:h, :w]).max(axis=2)
        self.btn_sim = float((d < 45).mean())
        return self.btn_sim >= self.thr

    def _click_at(self, x, y, t_frame):
        core.move_to(x, y)
        core.click(self.cfg["click_hold_ms"])
        self._react(t_frame)

    def _react(self, t_frame):
        self.react = (self.react + [(time.perf_counter() - t_frame) * 1000])[-50:]

    def _popup(self, finder, f, now):
        pos = finder(f, self.scale)
        if pos is None:
            return False
        last = getattr(self, "_last_pop", None)
        near = 0.15 * f.shape[0]
        if last and now - last[2] < 0.45 and abs(pos[0] - last[0]) < near and abs(pos[1] - last[1]) < near:
            return False
        self._click_at(pos[0], pos[1], now)
        self._last_pop = (pos[0], pos[1], time.perf_counter())
        self.stats["x2"] += 1
        self.emit("pulse", "x2")
        return True

    # ------------------------------------------------------------ paso
    def step(self, f, now):
        if self.phase == "idle":  # se acaba de parar: este fotograma ya no cuenta
            return
        self._geom(f)
        if self.cfg["mode"] == "train":
            self._popup(find_train_popup, f, now)
            return
        getattr(self, "_s_" + self.phase)(f, now)

    def _s_button(self, f, now):
        if self.throw_visible(f):
            self._seen += 1
            if self._seen >= 3:
                self._seen = 0
                if self._sell_due(f) or self._fav_due():
                    self._start_sell()
                    return
                core.move_to(*self.bar.center)  # cursor sobre la barra, lejos de CANCEL
                core.tap_key(SC_E)
                self._set("wait_bar", "E pulsada, esperando la barra")
            return
        self._seen = 0
        if self.bar.present(f):  # la barra ya está fuera (p. ej. tras configurar zonas)
            self._set("wait_bar", "Barra en pantalla")
            self._t = now
        elif flight_line(f):  # empezamos en mitad de un vuelo
            self._set("flight", "En vuelo · cazando x2 LUCK")
            self._flying, self._line_t = True, now
        elif now - self._t > 0.5 and self._find_throw(f):
            self._t = time.perf_counter()
            return
        wait = 6 if self.has_zone("throw") or abs(f.shape[1] - REF_W) <= 40 else 12
        if self.phase == "button" and now - self._t > wait and not self.warn:
            self.hint = "No veo el botón THROW: ve a la zona de tirar"
            self.warn = True
            self.emit("alert")

    def _find_throw(self, f):
        """Sin zona THROW y fuera de 1920×1080: buscar el botón (como mucho cada 3 s)."""
        if self.has_zone("throw") or time.perf_counter() - getattr(self, "_find_t", 0) < 3:
            return False
        H, W = f.shape[:2]
        if abs(W - REF_W) <= 40 and abs(H - REF_H) <= 40:  # a 1920×1080 ya sabe dónde está
            return False
        self._find_t = time.perf_counter()
        sim, box = find_throw(f, self.tpl)
        if sim > 0.48:
            self._auto_zone("throw", f, box, "Botón THROW encontrado")
            return True
        return False

    def _s_wait_bar(self, f, now):
        core.hold(0.8)  # Roblox delante hasta lanzar
        if self.bar.present(f):
            self._seen += 1
            if self._seen >= 2:
                self._seen = 0
                self._hist, self._fire = [], None
                self._set("bar", "Apuntando a la cima")
        elif now - self._t > 0.35 and not self.has_zone("bar") and now - getattr(self, "_findb_t", 0) > 0.3:
            self._findb_t = time.perf_counter()
            r = find_bar(f)
            if r:
                self._auto_zone("bar", f, r, "Barra encontrada")
                return
        if self.phase == "wait_bar" and now - self._t > 3:
            self._set("button", "La barra no salió, reintentando", warn=True)

    def _s_bar(self, f, now):
        core.hold(0.8)
        b = self.bar
        last = getattr(self, "_last_now", None)
        if last is not None and 0 < now - last < 0.1:
            self._dt = getattr(self, "_dt", 0.008) * 0.8 + (now - last) * 0.2
        self._last_now = now
        if not b.present(f):
            if now - self._t > 0.4:
                self._set("flight", "Lanzado")
                self._flying, self._line_t = False, now
            return
        prev = self._hist[-1][1] if self._hist and now - self._hist[-1][0] < 0.08 else None
        y = b.track(f, prev)
        if y is None:
            y = b.marker(f)
        if y is not None:
            if prev is not None and abs(y - prev) > 60 * b.scale:
                y = None  # salto imposible: lectura falsa
            else:
                self._hist = (self._hist + [(now, y)])[-16:]
        # Solo muestras en las que el marcador se movió (Roblox no repinta en cada captura).
        h = []
        for p in self._hist:
            if now - p[0] < max(0.06, 5 * getattr(self, "_dt", 0.008)) and (not h or abs(p[1] - h[-1][1]) > 0.6):
                h.append(p)
        if y is not None and len(h) >= 3 and y < b.near_top:
            ts = np.array([p[0] for p in h])
            ys = np.array([p[1] for p in h])
            if ts[-1] - ts[0] >= 0.012:
                v = float(np.polyfit(ts - ts[-1], ys, 1)[0])
                if v < -250 * b.scale:  # subiendo: hora exacta de la cima
                    t_top = ts[-1] + (ys[-1] - b.top) / -v
                    self._dbg_pred = (t_top, v)
                    self._fire = t_top - (self.cfg["lag_ms"] - self.cfg["bar_offset_ms"]) / 1000
                elif v > 250 * b.scale:
                    self._fire = None  # ya bajando: se espera a la siguiente subida
        fire = getattr(self, "_fire", None)
        # Si la cima llega antes de la próxima captura, se espera aquí mismo y se hace clic a su hora
        # (en pantallas de 60 Hz la siguiente imagen tarda 16,7 ms: esperarla haría llegar tarde).
        ahead = max(0.007, 1.3 * getattr(self, "_dt", 0.008))
        if fire is not None and fire <= now + ahead:
            if now - fire > 0.03:  # predicción caducada
                self._fire = None
                return
            core.wait_until(fire)
            core.click(self.cfg["click_hold_ms"])
            self._click_t = fire
            self._post = []
            H, W = f.shape[:2]
            t_top, v = getattr(self, "_dbg_pred", (None, 0))
            self._dbg = {"size": (W, H), "dt": getattr(self, "_dt", 0), "lag": self.cfg["lag_ms"],
                         "off": self.cfg["bar_offset_ms"], "top_y": b.top, "t_top": t_top, "v": v,
                         "late": (time.perf_counter() - fire) * 1000,
                         "samples": [(round((t - fire) * 1000), round(float(y), 1)) for t, y in self._hist[-10:]]}
            self._react(now)
            self._fire = None
            self._set("flight", "Comprobando…")
            self._flying, self._line_t, self._check = False, now, now
            return
        if now - self._t > 15:  # red de seguridad
            core.click(self.cfg["click_hold_ms"])
            self._set("flight", "No encontré la cima, lanzado igualmente", warn=True)
            self._flying, self._line_t, self._check = False, now, None

    # Si salen GREAT seguidos, se prueban adelantos distintos hasta que sale PERFECT
    # y ese valor se queda fijo. Funciona en cualquier PC aunque no se pueda medir el retraso.
    SWEEP = (15, -10, 30, -20, 45, 60, 80, 100, -30)

    def _result(self, perfect):
        if getattr(self, "_dbg", None) is not None:
            self._dbg["result"] = "PERFECT" if perfect else "NO PERFECT (GREAT o peor)"
        c = self.cfg
        if perfect:
            c["miss"] = 0
            if c.get("sweep") is not None:
                c["sweep"], c["lag_locked"] = None, True
            return
        c["miss"] = c.get("miss", 0) + 1
        if c["miss"] < 2:
            return
        if c.get("sweep") is None:
            c["sweep"], c["sweep_base"], c["lag_locked"] = 0, c["lag_ms"], True
        else:
            c["sweep"] += 1
        off = self.SWEEP[c["sweep"] % len(self.SWEEP)]
        c["lag_ms"] = round(max(5.0, min(150.0, c["sweep_base"] + off)), 1)
        self.hint = f"No salió PERFECT: probando otro ajuste ({c['lag_ms']:.0f} ms)"

    def _learn_lag(self):
        """Retraso real clic -> Roblox: cuando el marcador se queda quieto tras el clic."""
        post, tc = getattr(self, "_post", []), getattr(self, "_click_t", None)
        self._post = []
        dbg = getattr(self, "_dbg", None)
        if dbg is not None and tc is not None:
            dbg["post"] = [(round((t - tc) * 1000), round(float(y), 1)) for t, y in post[:14]]
        if tc is None or len(post) < 4:
            return
        for i, (t, y) in enumerate(post):
            nxt = [(tt, yy) for tt, yy in post[i + 1:] if tt - t < 0.08]
            # quieto durante al menos 45 ms (sirve también con pantallas de 60 Hz)
            if len(nxt) >= 2 and nxt[-1][0] - t >= 0.045 and max(abs(yy - y) for _, yy in nxt) <= 1.0:
                lat = (t - tc) * 1000
                if dbg is not None:
                    dbg["lat"], dbg["freeze_y"] = lat, y
                if self.cfg.get("lag_locked"):
                    return
                if 6 <= lat <= 150:
                    n = self.cfg.get("lag_n", 0)
                    w = 0.5 if n < 3 else 0.3  # los primeros lanzamientos aprenden más rápido
                    lag = self.cfg["lag_ms"] * (1 - w) + lat * w
                    self.cfg["lag_ms"] = round(max(10.0, min(120.0, lag)), 1)
                    self.cfg["lag_n"] = n + 1
                return

    def _s_flight(self, f, now):
        if getattr(self, "_post", None) is not None and getattr(self, "_click_t", None) is not None:
            if now - self._click_t < 0.25:
                prev = self._post[-1][1] if self._post else None
                y = self.bar.track(f, prev)
                if y is not None:
                    self._post.append((now, y))
            elif self._post:
                self._learn_lag()
        chk = getattr(self, "_check", None)
        if chk is not None:
            if now - chk > 0.15 and self.bar.rainbow(f):
                fp = self.bar.frame_perfect(f)
                self.stats["perfect"] += 1
                self.emit("pulse", "perfect")
                if fp:
                    self.stats["frame"] += 1
                    self.emit("pulse", "frame")
                self._check = None
                self.hint = ("¡FRAME PERFECT!" if fp else "¡PERFECT!") + " En vuelo · cazando x2 LUCK"
                self._result(True)
            elif now - chk > 0.7:
                self._check = None
                self.hint = "En vuelo · cazando x2 LUCK"
                self._result(False)
        if flight_line(f):
            self._flying, self._line_t = True, now
            self._popup(find_luck_popup, f, now)
        elif (self._flying and now - self._line_t > 0.6) or (not self._flying and now - self._line_t > 10):
            self._set("hatch", "Saltando la animación de huevos")
            self._skip_t = 0.0
            return
        if now - self._t > 1.5 and self.throw_visible(f):
            self._done_throw()

    def _s_hatch(self, f, now):
        if self.throw_visible(f):
            self._seen += 1
            if self._seen >= 2:
                self._done_throw()
            return
        self._seen = 0
        if flight_line(f):  # otro tramo de vuelo
            self._set("flight", "En vuelo · cazando x2 LUCK")
            self._flying, self._line_t = True, now
            return
        if now - self._t > 2 and self._find_throw(f):
            return
        # En algunos fondos (cielo blanco) el vuelo no se distingue: los x2 se buscan igual.
        if self._popup(find_luck_popup, f, now):
            return
        if now - self._skip_t > 0.3:
            core.move_to(*self.skip_pt)
            core.click(self.cfg["click_hold_ms"])
            self._skip_t = time.perf_counter()
        if now - self._t > 45:
            self.hint, self.warn = "La animación no termina: ¿hay algún menú abierto?", True

    def _report(self):
        """Añade este lanzamiento a informe.txt (para ver qué falla en otro PC)."""
        d, self._dbg = getattr(self, "_dbg", None), None
        if not d:
            return
        try:
            from .. import update
            ver = update.local_version()
        except Exception:  # noqa: BLE001
            ver = "?"
        lat, fy = d.get("lat"), d.get("freeze_y")
        where = "no se pudo ver dónde paró el marcador"
        if fy is not None:
            dist = fy - d["top_y"]
            when = ""
            if d["t_top"] is not None and lat is not None:
                reg = (lat - d["lag"] + d["off"])  # ms respecto a la cima prevista
                when = f", Roblox lo registró {abs(reg):.0f} ms {'DESPUÉS' if reg > 0 else 'ANTES'} de la cima prevista"
            where = f"el marcador paró a {dist:.1f} px de la cima{when}"
        lines = [
            f"[{time.strftime('%d/%m %H:%M:%S')}] v{ver} · Roblox {d['size'][0]}x{d['size'][1]} · "
            f"captura cada {d['dt'] * 1000:.1f} ms · adelanto {d['lag']:.0f} ms (ajuste {d['off']:+d}) · "
            f"retraso medido {'%.0f ms' % lat if lat is not None else '?'} · clic {d['late']:.1f} ms tarde",
            f"   -> {d.get('result', 'sin resultado')} · {where}",
            f"   antes del clic (ms, y): {d['samples']}",
            f"   después del clic (ms, y): {d.get('post', [])}",
        ]
        try:
            path = core.DATA / "informe.txt"
            old = path.read_text(encoding="utf-8").splitlines()[-200:] if path.exists() else []
            path.write_text("\n".join(old + lines) + "\n", encoding="utf-8")
        except OSError:
            pass

    def _done_throw(self):
        self._report()
        self._seen = 0
        self.stats["throws"] += 1
        self.cfg["sell_since"] = self.cfg.get("sell_since", 0) + 1
        self.emit("pulse", "throws")
        self._set("button", "Siguiente lanzamiento")


    # ------------------------------------------------------ auto vender
    def _sell_due(self, f):
        if self.sell_test:
            return True
        every = self.cfg.get("sell_every", 0)
        if self.stats["throws"] <= getattr(self, "_sell_wait", -1):
            return False  # falló hace nada: primero otro tiro
        return bool(every) and not self._sell_off and self.cfg.get("sell_since", 0) >= every

    def _fav_due(self):
        if not getattr(self, "_fav_pending", False) or int(self.cfg.get("best_pos", 0)) <= 0:
            return False
        return self.stats["throws"] > getattr(self, "_fav_wait", -1)

    def _start_sell(self):
        sell = self.sell_test or self._sell_due(None)
        self._seller = self._sell_flow(self.sell_test, sell)
        self._set("sell", "Auto vender: empezando" if sell else "Revisando el corazón de tu mejor mascota")
        next(self._seller)

    def _s_sell(self, f, now):
        core.hold(2.0)
        try:
            self._seller.send(f)
        except StopIteration:
            self._seller = None
            self._set("button", self.hint if self.warn else "Siguiente lanzamiento", self.warn)

    def _tap(self, f, x, y):
        """Clic tranquilo en (x, y) del juego. False si Roblox no se pudo poner delante."""
        H, W = f.shape[:2]
        X, Y = int(x * W / SELL_REF[0]), int(y * H / SELL_REF[1])
        core.hold(4.0)
        if not core.acquire():
            return False
        # Roblox solo hace caso si el ratón "entra" en el botón y se queda un momento.
        core.move_to(X - 8, Y + 5)
        time.sleep(0.08)
        core.move_to(X, Y)
        time.sleep(0.25)
        core.click(70)
        time.sleep(0.05)
        return True

    def _steady(self, f, cond, secs, need=0.35):
        """Espera a que 'cond' se cumpla seguido durante 'need' segundos. -> (frame, ok)"""
        end = time.perf_counter() + secs
        since = None
        while True:
            if cond(f):
                if since is None:
                    since = time.perf_counter()
                if time.perf_counter() - since >= need:
                    return f, True
            else:
                since = None
            if time.perf_counter() > end:
                return f, False
            f = yield

    def _do(self, f, where, done, msg, secs=6.0, after=0.3):
        """Pulsa 'where' (función frame -> punto | None) hasta que 'done' se cumpla de forma estable.
        Solo pulsa si el botón se ve de verdad; tras cada clic espera hasta 2 s a que haga efecto."""
        end = time.perf_counter() + secs
        while True:
            if done(f):
                f, ok = yield from self._steady(f, done, 0.8, need=0.3)
                if ok:
                    f = yield from self._pause(after)
                    return f
            if time.perf_counter() > end:
                raise SellAbort(msg)
            # El botón tiene que verse igual un momento (no a medio aparecer ni tapado).
            f, seen = yield from self._steady(f, lambda g: where(g) is not None, 1.0, need=0.15)
            if not seen:
                continue
            pt = where(f)
            if pt is None or not self._tap(f, *pt):
                f = yield
                continue
            self._park(f)
            f, ok = yield from self._steady(f, done, 2.0, need=0.25)
            if ok:
                f = yield from self._pause(after)
                return f

    def _tap_once(self, f, where, msg, secs=6.0):
        """Un solo clic (botones que no se deben pulsar dos veces), cuando el botón se ve bien."""
        end = time.perf_counter() + secs
        while True:
            f, seen = yield from self._steady(f, lambda g: where(g) is not None, 1.0, need=0.2)
            pt = where(f) if seen else None
            if pt is not None and self._tap(f, *pt):
                self._park(f)
                return f
            if time.perf_counter() > end:
                raise SellAbort(msg)
            f = yield

    def _park(self, f):
        """Ratón a un sitio vacío: si se queda encima de una mascota sale su ficha y tapa
        los bordes de las de al lado (y parecerían desmarcadas)."""
        H, W = f.shape[:2]
        core.hold(3.0)
        core.move_to(int(S_PARK[0] * W / SELL_REF[0]), int(S_PARK[1] * H / SELL_REF[1]))

    def _wait(self, cond, secs, msg):
        end = time.perf_counter() + secs
        while True:
            f = yield
            if cond(f):
                return f
            if time.perf_counter() > end:
                raise SellAbort(msg)

    def _pause(self, secs):
        end = time.perf_counter() + secs
        f = yield
        while time.perf_counter() < end:
            f = yield
        return f

    def _scroll(self, f, n):
        H, W = f.shape[:2]
        core.hold(4.0)
        if not core.acquire():
            return False
        core.move_to(int(360 * W / SELL_REF[0]), int(300 * H / SELL_REF[1]))
        time.sleep(0.05)
        core.wheel(n)
        return True

    def _fav_step(self, f):
        """La mascota de la posición elegida (la mejor) tiene que tener corazón para que nunca
        se venda. Si no lo tiene: se pulsa la mascota y, si arriba sale el corazón gris, se
        pulsa ese corazón. El botón SELL de esa barra no se toca nunca."""
        pos = int(self.cfg.get("best_pos", 0))
        k = pos - 1
        self.hint = f"Revisando el corazón de la mascota {pos}"
        self._park(f)
        f, ok = yield from self._steady(f, lambda g: tile_heart(g, k), 0.9, need=0.3)
        if ok:
            return f
        for attempt in range(3):
            pt = tile_click_point(f, k)
            if pt is None:
                f = yield from self._pause(0.6)
                continue
            if not self._tap(f, *pt):
                f = yield
                continue
            self._park(f)
            f, ok = yield from self._steady(f, lambda g: fav_bar(g) == "off", 2.0, need=0.3)
            if not ok:
                if fav_bar(f) == "on" and tile_heart(f, k):
                    return f
                continue
            if not self._tap(f, *B_HEART):
                continue
            self._park(f)
            f, ok = yield from self._steady(f, lambda g: fav_bar(g) == "on", 2.0, need=0.3)
            if ok:
                f, ok = yield from self._steady(f, lambda g: tile_heart(g, k), 2.0, need=0.3)
                if ok:
                    self.emit("toast", f"Corazón puesto a tu mejor mascota (posición {pos})")
                    return f
        raise SellAbort(f"no pude poner el corazón a la mascota {pos}")

    def _sell_flow(self, test, sell=True):
        """(Pets -> Equip Best) -> inventario -> orden BEST $/s -> corazón a la mejor mascota ->
        SELL -> SELECT ALL -> desmarcar las N primeras que se pueden vender -> vender.
        Las de corazón y las de Robux no se marcan con SELECT ALL, así que no cuentan.
        Antes de cada clic comprueba que el botón se ve (sin anuncios encima) y luego espera a
        que haga efecto. Si un paso no va, cancela sin vender y sigue tirando."""
        f = yield
        keep = max(0, min(SELL_KEEP_MAX, int(self.cfg.get("sell_keep", 5))))
        fav = getattr(self, "_fav_pending", False) and int(self.cfg.get("best_pos", 0)) > 0
        H, W = f.shape[:2]
        sold = False
        failed = False
        fav_ok = False
        pets = lambda g: None if ui_panel_open(g) else ui_pets_button(g)
        bag = find_bag
        top_red = lambda g: button_point(g, B_TOP, "red") if ui_inventory(g) else None
        top_gray = lambda g: button_point(g, B_TOP, "gray") if ui_sell_mode(g) else None
        left_blue = lambda g: button_point(g, B_LEFT, "blue") if ui_sell_mode(g) else None
        tab = lambda g: button_point(g, B_TAB, "tab", 0.5) if ui_panel_open(g) else None
        try:
            if abs(W - SELL_REF[0]) > 8 or abs(H - SELL_REF[1]) > 8:
                raise SellAbort("solo funciona con Roblox unido a afkore")
            f = yield from self._pause(0.6)
            # Si algo se quedó abierto de antes, se cierra primero.
            if ui_sell_mode(f):
                f = yield from self._do(f, top_gray, lambda g: not ui_sell_mode(g), "no se pudo cancelar lo de antes")
            if ui_inventory(f):
                f = yield from self._do(f, bag, lambda g: not ui_inventory(g), "no se pudo cerrar el inventario de antes")

            if sell:
                self.hint = "Auto vender: abriendo Pets"
                # Con el panel ya abierto NO se pulsa Pets: ahí cae el botón SELL de una mascota del corral.
                if not ui_panel_open(f):
                    f = yield from self._do(f, pets, ui_panel_open, "no se abrió Pets")
                self.hint = "Auto vender: Equip Best"
                f = yield from self._tap_once(f, lambda g: button_point(g, B_EQUIP, "yellow") if ui_panel_open(g) else None,
                                              "no pude pulsar Equip Best")
                f = yield from self._pause(0.9)
                f = yield from self._do(f, tab, lambda g: not ui_panel_open(g), "no se cerró Pets")
            elif ui_panel_open(f):
                f = yield from self._do(f, tab, lambda g: not ui_panel_open(g), "no se cerró Pets")

            self.hint = "Abriendo el inventario"
            f = yield from self._do(f, bag, ui_inventory, "no se abrió el inventario", after=0.6)

            self.hint = "Ordenando por BEST $/s"
            end = time.perf_counter() + 15
            while True:
                f, ok = yield from self._steady(f, lambda g: ui_sort(g) is not None, 3.0, need=0.4)
                cur = ui_sort(f) if ok else None
                if cur == 0:
                    break
                if time.perf_counter() > end:
                    raise SellAbort("no pude leer o poner el orden BEST $/s (¿algo lo tapa?)")
                if cur is None:
                    continue  # tapado: esperar a que se vea
                if self._tap(f, *S_SORT):
                    self._park(f)
                    f, _ = yield from self._steady(f, lambda g, c=cur: ui_sort(g) not in (None, c), 2.5, need=0.4)
            # Arriba del todo.
            self._scroll(f, -8)
            f = yield from self._pause(0.5)

            if fav:
                f = yield from self._fav_step(f)
                fav_ok = True

            if sell:
                self.hint = "Auto vender: marcando mascotas"
                f = yield from self._do(f, top_red, ui_sell_mode, "no entró en modo vender")
                # Solo se pulsa si pone SELECT ALL (azul): pulsar CLEAR lo desharía.
                f = yield from self._do(f, left_blue, ui_all_selected, "no se marcaron las mascotas", after=0.5)
                # Solo cuentan las marcadas (las que se pueden vender), en orden. Se desmarcan
                # las 'keep' primeras; si no caben en pantalla, se baja con la rueda.
                kept, stuck, scrolls, same = 0, 0, 0, 0
                while kept < keep:
                    self._park(f)
                    f = yield from self._pause(0.35)
                    sel = selected_tiles(f)
                    # Dos lecturas seguidas iguales (que no haya un cartel o un anuncio pasando).
                    f = yield from self._pause(0.25)
                    sel2 = selected_tiles(f)
                    if [(r, c, round(a[0] / 10)) for r, c, _, a in sel] != [(r, c, round(a[0] / 10)) for r, c, _, a in sel2]:
                        stuck += 1
                        if stuck > 8:
                            raise SellAbort("la pantalla no se queda quieta para leer las mascotas")
                        continue
                    sel = sel2
                    if not ui_sell_ready(f):
                        break  # no queda ninguna marcada: hay menos de 'keep' que se puedan vender
                    if not sel:
                        if scrolls >= 30:
                            raise SellAbort("no encuentro más mascotas marcadas bajando la lista")
                        before = grid_sig(f)
                        self._scroll(f, 1)
                        scrolls += 1
                        self._park(f)
                        f = yield from self._pause(0.5)
                        if np.abs(grid_sig(f) - before).mean() < 5.0:
                            same += 1
                            if same >= 2:
                                raise SellAbort("llegué al final de la lista sin ver las mascotas marcadas")
                        else:
                            same = 0
                        continue
                    batch, cols = [], set()
                    for t in sel[:keep - kept]:
                        cell = (t[1], round(t[3][0] / 50))
                        if t[2] is not None and cell not in cols:
                            cols.add(cell)
                            batch.append(t)
                    if not batch:
                        f = yield from self._pause(0.6)  # anuncios encima: esperar
                        stuck += 1
                        if stuck > 6:
                            raise SellAbort("los anuncios tapan las mascotas")
                        continue
                    for _, col, pt, _ in batch:
                        if self._tap(f, *pt):
                            f = yield from self._pause(0.15)
                        else:
                            f = yield
                    # ¿Cuáles de las pulsadas ya no están marcadas? (dos lecturas iguales)
                    for _ in range(6):
                        self._park(f)
                        f = yield from self._pause(0.4)
                        a1 = selected_tiles(f)
                        f = yield from self._pause(0.25)
                        a2 = selected_tiles(f)
                        if [(c, round(a[0] / 10)) for _, c, _, a in a1] == [(c, round(a[0] / 10)) for _, c, _, a in a2]:
                            break
                    else:
                        raise SellAbort("la pantalla no se queda quieta para leer las mascotas")
                    still = [(c, a[0]) for _, c, _, a in a2]
                    gone = sum(1 for _, col, _, (ya, yb) in batch
                               if not any(c == col and abs(y - ya) < 20 for c, y in still))
                    if gone == 0:
                        stuck += 1
                        if stuck > 4:
                            raise SellAbort("no se desmarcan las mascotas que se quedan")
                    else:
                        stuck = 0
                    kept += gone
                self._park(f)
                f = yield from self._pause(0.3)
                if not ui_sell_mode(f):
                    raise SellAbort("se salió del modo vender")
                if not ui_sell_ready(f):
                    self.hint = "Auto vender: no hay nada más que vender"
                elif test:
                    self.hint = f"Prueba bien: se venderían todas menos las {keep} mejores que se pueden vender (no se ha vendido nada)"
                    f = yield from self._pause(2.0)
                else:
                    self.hint = "Auto vender: vendiendo"
                    f = yield from self._tap_once(f, lambda g: button_point(g, B_SELLN, "red") if ui_sell_ready(g) else None,
                                                  "no pude pulsar SELL")
                    # El juego pregunta "Sell N pets for $X?": se pulsa YES (solo si se ve la pregunta).
                    f, ok = yield from self._steady(f, ui_confirm, 3.0, need=0.25)
                    if ok:
                        f = yield from self._tap_once(f, lambda g: button_point(g, B_YES, "green") if ui_confirm(g) else None,
                                                      "no pude pulsar YES")
                    f, ok = yield from self._steady(
                        f, lambda g: ui_inventory(g) or (ui_sell_mode(g) and not ui_sell_ready(g)), 6.0, need=0.5)
                    if not ok:
                        self._sell_off = True  # algo nuevo en pantalla: no volver a probar sin que lo mires
                        raise SellAbort("tras vender salió algo que no conozco")
                    sold = True
                    self.stats["sold"] = self.stats.get("sold", 0) + 1
                    self.emit("toast", f"Mascotas vendidas (se quedan las {keep} mejores)")
        except SellAbort as e:
            failed = True
            self.warn = True
            self.hint = f"{'Auto vender' if sell else 'Corazón'} cancelado: {e}. Sigo tirando"
            self.emit("toast", self.hint)
            self.emit("alert")
        # Dejarlo todo cerrado, pase lo que pase.
        try:
            f = yield from self._pause(0.5)
            if ui_sell_mode(f):
                f = yield from self._do(f, top_gray, lambda g: not ui_sell_mode(g), "no se pudo cancelar")
            if ui_inventory(f):
                f = yield from self._do(f, bag, lambda g: not ui_inventory(g), "no se pudo cerrar el inventario")
            if ui_panel_open(f):
                f = yield from self._do(f, tab, lambda g: not ui_panel_open(g), "no se pudo cerrar Pets")
        except SellAbort as e:
            self.warn = True
            self.hint = f"Cierra el inventario a mano ({e})"
            self.emit("toast", self.hint)
        if fav:
            if fav_ok:
                self._fav_pending = False
            else:
                self._fav_fails = getattr(self, "_fav_fails", 0) + 1
                self._fav_wait = self.stats["throws"]
                if self._fav_fails >= 3:
                    self._fav_pending = False
                    self.emit("toast", "No pude revisar el corazón de tu mejor mascota: pónselo a mano")
        if test:
            self.sell_test = False
            self.emit("stop")
        elif not sell:
            pass
        elif failed:
            # Se vuelve a intentar tras el siguiente tiro; con 3 fallos seguidos se apaga.
            self._sell_fails = getattr(self, "_sell_fails", 0) + 1
            self._sell_wait = self.stats["throws"]
            if self._sell_fails >= 3:
                self._sell_off = True
                self.emit("toast", "Auto vender apagado tras 3 fallos seguidos: pulsa Probar para ver qué pasa")
        else:
            self._sell_fails = 0
            self.cfg["sell_since"] = 0
            if sold:
                self.warn = False
