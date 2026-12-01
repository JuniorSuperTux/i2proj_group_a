"""Procedural minimalist icon graphics for every Xianqi piece.

Each of the 8 piece kinds is drawn onto a 4x-supersampled canvas (2048x2048 ->
512x512 Lanczos) as a clean, geometric minimalist inlay silhouette, then
composited into the same double-ring wooden disc overlay format used by the
traditional Chinese character glyphs.
"""

from __future__ import annotations

import math
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter

from ..game.pieces import Kind, Side

# Match the inlay palette in assets.py
GLYPH_GOLD = (255, 204, 110)
GLYPH_CYAN = (150, 232, 255)
SHADOW_RED = (40, 8, 4)
SHADOW_BLACK = (0, 0, 0)
NEON = {0: (235, 12, 42), 1: (0, 229, 255)}


# ---------------------------------------------------------------------------
# Normalized geometry helpers (icon space: [-1, 1] x [-1, 1], y down)
# ---------------------------------------------------------------------------
class _Canvas:
    def __init__(self, size: int, scale_radius: float = 0.285) -> None:
        self.size = size
        self.cx = size * 0.5
        self.cy = size * 0.5
        self.r = size * scale_radius
        self.img = Image.new("L", (size, size), 0)
        self.draw = ImageDraw.Draw(self.img)

    def pt(self, x: float, y: float) -> tuple[float, float]:
        return (self.cx + x * self.r, self.cy + y * self.r)

    def pts(self, coords: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
        return [self.pt(x, y) for x, y in coords]

    def poly(self, coords: Iterable[tuple[float, float]], fill: int = 255) -> None:
        self.draw.polygon(self.pts(coords), fill=fill)

    def sym_poly(self, right_half: list[tuple[float, float]], fill: int = 255) -> None:
        """Draw a bilaterally symmetric polygon from its right-side points (top to bottom)."""
        full = list(right_half) + [(-x, y) for x, y in reversed(right_half)]
        self.poly(full, fill=fill)

    def circle(self, x: float, y: float, rad: float, fill: int = 255) -> None:
        px, py = self.pt(x, y)
        pr = rad * self.r
        self.draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=fill)

    def capsule(self, p0: tuple[float, float], p1: tuple[float, float], width: float, fill: int = 255) -> None:
        x0, y0 = self.pt(*p0)
        x1, y1 = self.pt(*p1)
        w = max(1, int(round(width * self.r)))
        self.draw.line((x0, y0, x1, y1), fill=fill, width=w)
        rad = width * 0.5
        self.circle(p0[0], p0[1], rad, fill=fill)
        self.circle(p1[0], p1[1], rad, fill=fill)

    def thick_curve(self, pts: list[tuple[float, float]], widths: list[float] | float, fill: int = 255) -> None:
        n = len(pts)
        if n < 2:
            return
        w_list = [float(widths)] * n if isinstance(widths, (int, float)) else list(widths)
        for i in range(n - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            r0 = w_list[i] * 0.5
            r1 = w_list[i + 1] * 0.5
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if L < 1e-6:
                self.circle(x0, y0, max(r0, r1), fill=fill)
                continue
            nx, ny = -dy / L, dx / L
            self.poly([
                (x0 + nx * r0, y0 + ny * r0),
                (x1 + nx * r1, y1 + ny * r1),
                (x1 - nx * r1, y1 - ny * r1),
                (x0 - nx * r0, y0 - ny * r0),
            ], fill=fill)
            self.circle(x0, y0, r0, fill=fill)
        self.circle(pts[-1][0], pts[-1][1], w_list[-1] * 0.5, fill=fill)


def _bezier(p0, p1, p2, p3, steps: int = 24) -> list[tuple[float, float]]:
    out = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        out.append((x, y))
    return out


def _quad_bezier(p0, p1, p2, steps: int = 20) -> list[tuple[float, float]]:
    out = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**2 * p0[0] + 2 * mt * t * p1[0] + t**2 * p2[0]
        y = mt**2 * p0[1] + 2 * mt * t * p1[1] + t**2 * p2[1]
        out.append((x, y))
    return out


def _rot(x: float, y: float, ang: float) -> tuple[float, float]:
    c, s = math.cos(ang), math.sin(ang)
    return (x * c - y * s, x * s + y * c)


# ---------------------------------------------------------------------------
# Minimalist geometric piece emblem artists
# ---------------------------------------------------------------------------
def _draw_general(c: _Canvas) -> None:
    """Minimalist 3-peak sovereign crown + clean base bar."""
    c.sym_poly([
        (0.00, -0.74),
        (0.24, -0.14),
        (0.76, -0.44),
        (0.62, 0.44),
        (0.00, 0.44),
    ], fill=255)
    # Clean detached base bar
    c.sym_poly([
        (0.00, 0.56),
        (0.64, 0.56),
        (0.64, 0.72),
        (0.00, 0.72),
    ], fill=255)
    # Single clean central diamond cutout
    c.sym_poly([
        (0.00, -0.10),
        (0.14, 0.12),
        (0.00, 0.32),
    ], fill=0)


def _draw_advisor(c: _Canvas) -> None:
    """Minimalist twin crossed blades."""
    def dagger(angle: float, fill: int = 255, grow: float = 0.0) -> None:
        g = grow
        blade = [
            (0.0, -0.86 - g),
            (0.11 + g, -0.52),
            (0.095 + g, 0.28 + g),
            (-0.095 - g, 0.28 + g),
            (-0.11 - g, -0.52),
        ]
        c.poly([_rot(x, y, angle) for x, y in blade], fill=fill)
        guard = [
            (-0.27 - g, 0.24 - g),
            (0.27 + g, 0.24 - g),
            (0.27 + g, 0.36 + g),
            (-0.27 - g, 0.36 + g),
        ]
        c.poly([_rot(x, y, angle) for x, y in guard], fill=fill)
        hilt = [
            (-0.065 - g * 0.6, 0.34),
            (0.065 + g * 0.6, 0.34),
            (0.065 + g * 0.6, 0.76 + g),
            (-0.065 - g * 0.6, 0.76 + g),
        ]
        c.poly([_rot(x, y, angle) for x, y in hilt], fill=fill)

    a1 = math.radians(-42.0)
    a2 = math.radians(42.0)
    dagger(a1, fill=255, grow=0.0)
    dagger(a2, fill=0, grow=0.065)
    dagger(a2, fill=255, grow=0.0)


def _draw_elephant(c: _Canvas) -> None:
    """Minimalist symmetrical elephant head: smooth ears, tusks, curled trunk."""
    # Smooth sweeping ears
    for sx in (-1, 1):
        ear = _bezier((sx * 0.26, -0.58), (sx * 0.92, -0.68), (sx * 0.98, -0.06), (sx * 0.76, 0.24), 24)
        ear += _bezier((sx * 0.76, 0.24), (sx * 0.62, 0.36), (sx * 0.44, 0.30), (sx * 0.36, 0.14), 14)
        ear.append((sx * 0.24, -0.18))
        c.poly(ear, fill=255)

    # Clean domed head
    c.sym_poly([
        (0.00, -0.74),
        (0.26, -0.70),
        (0.42, -0.52),
        (0.46, -0.20),
        (0.42, 0.12),
        (0.26, 0.28),
        (0.00, 0.32),
    ], fill=255)

    # Clean cutout around tusks + smooth ivory tusks
    for sx in (-1, 1):
        tusk = _quad_bezier((sx * 0.24, 0.16), (sx * 0.54, 0.42), (sx * 0.72, 0.12), 20)
        c.thick_curve(tusk, [0.22 * (1.0 - 0.55 * i / 20) for i in range(21)], fill=0)
        c.thick_curve(tusk, [0.135 * (1.0 - 0.72 * i / 20) + 0.025 for i in range(21)], fill=255)

    # Smooth curled trunk
    trunk = _bezier((0.0, 0.04), (0.0, 0.46), (0.02, 0.80), (0.28, 0.78), 22)
    trunk += _quad_bezier((0.28, 0.78), (0.44, 0.74), (0.40, 0.58), 10)
    n_t = len(trunk)
    c.thick_curve(trunk[6:], [0.26] * (n_t - 6), fill=0)
    c.thick_curve(trunk, [0.23 * (1.0 - 0.55 * i / (n_t - 1)) for i in range(n_t)], fill=255)

    # Two simple minimalist eye dots
    for sx in (-1, 1):
        c.circle(sx * 0.22, -0.18, 0.068, fill=0)


def _draw_horse(c: _Canvas) -> None:
    """Minimalist sleek knight / warhorse profile."""
    outline = [(0.44, 0.50)]
    # Smooth chest to throat
    outline += _bezier((0.44, 0.50), (0.46, 0.24), (0.24, 0.18), (0.18, 0.02), 18)
    # Jaw to muzzle
    outline += _bezier((0.18, 0.02), (0.38, 0.04), (0.56, 0.12), (0.68, 0.00), 16)
    # Rounded nose
    outline += _bezier((0.68, 0.00), (0.76, -0.10), (0.68, -0.24), (0.52, -0.34), 14)
    # Nose bridge up to brow
    outline += _bezier((0.52, -0.34), (0.38, -0.46), (0.30, -0.58), (0.20, -0.66), 14)
    # Single clean pointed ear
    outline += [(0.20, -0.66), (0.18, -0.86), (-0.02, -0.68)]
    # Smooth sweeping arched mane down to back base
    outline += _bezier((-0.02, -0.68), (-0.54, -0.54), (-0.64, 0.06), (-0.52, 0.50), 26)
    c.poly(outline, fill=255)

    # Clean detached base bar
    c.sym_poly([
        (0.00, 0.60),
        (0.60, 0.60),
        (0.60, 0.74),
        (0.00, 0.74),
    ], fill=255)

    # Single clean eye cutout
    c.circle(0.28, -0.36, 0.068, fill=0)


def _draw_chariot(c: _Canvas) -> None:
    """Minimalist fortified chariot: clean 3-merlon tower + 4-spoke wheel."""
    # Clean crenellated tower top
    c.sym_poly([
        (0.00, -0.74),
        (0.14, -0.74),
        (0.14, -0.54),
        (0.30, -0.54),
        (0.30, -0.74),
        (0.56, -0.74),
        (0.56, -0.34),
        (0.46, -0.24),
        (0.48, 0.22),
        (0.00, 0.22),
    ], fill=255)

    # Clean 4-spoke war wheel
    wy = 0.40
    c.circle(0.0, wy, 0.44, fill=0)
    c.circle(0.0, wy, 0.38, fill=255)
    c.circle(0.0, wy, 0.24, fill=0)
    for i in range(4):
        ang = i * math.pi / 2.0 + math.pi / 4.0
        c.capsule((0.0, wy), (math.cos(ang) * 0.30, wy + math.sin(ang) * 0.30), 0.075, fill=255)
    c.circle(0.0, wy, 0.10, fill=255)


def _draw_cannon(c: _Canvas) -> None:
    """Minimalist angled cannon barrel + clean ring wheel + single cannonball."""
    ang = math.radians(-32.0)
    ox, oy = -0.10, 0.14

    def bp(x: float, y: float) -> tuple[float, float]:
        rx, ry = _rot(x, y, ang)
        return rx + ox, ry + oy

    # Clean tapered barrel silhouette
    barrel = [
        bp(-0.56, -0.16),
        bp(0.44, -0.13),
        bp(0.54, -0.20),
        bp(0.54, 0.20),
        bp(0.44, 0.13),
        bp(-0.56, 0.16),
    ]
    c.poly(barrel, fill=255)
    # Rounded breech end
    bx, by = bp(-0.56, 0.0)
    c.circle(bx, by, 0.16, fill=255)

    # Simple carriage wheel
    wx, wy = -0.12, 0.40
    c.circle(wx, wy, 0.38, fill=0)
    c.circle(wx, wy, 0.32, fill=255)
    c.circle(wx, wy, 0.17, fill=0)
    c.circle(wx, wy, 0.075, fill=255)

    # Single clean launched cannonball ahead of the muzzle
    fx, fy = bp(0.84, 0.0)
    c.circle(fx, fy, 0.13, fill=255)


def _draw_soldier(c: _Canvas) -> None:
    """Minimalist spearhead rising behind a clean kite shield."""
    # Vertical spear shaft + clean diamond spearhead
    c.sym_poly([
        (0.00, -0.90),
        (0.20, -0.52),
        (0.075, -0.26),
        (0.075, 0.86),
        (0.00, 0.86),
    ], fill=255)

    # Clean kite shield with separation halo
    c.sym_poly([
        (0.00, -0.26),
        (0.62, -0.14),
        (0.56, 0.32),
        (0.00, 0.74),
    ], fill=0)
    c.sym_poly([
        (0.00, -0.18),
        (0.54, -0.08),
        (0.48, 0.28),
        (0.00, 0.66),
    ], fill=255)

    # Single clean carved chevron cutout
    c.sym_poly([
        (0.00, 0.04),
        (0.30, 0.22),
        (0.24, 0.34),
        (0.00, 0.18),
    ], fill=0)


def _draw_queen_dragon(c: _Canvas) -> None:
    """Minimalist coiled celestial dragon encircling a clean pearl."""
    # Smooth C-arc serpentine dragon body tapering cleanly to the tail
    body = _bezier((-0.20, -0.60), (-0.82, -0.44), (-0.86, 0.38), (-0.28, 0.72), 26)
    body += _bezier((-0.28, 0.72), (0.30, 0.94), (0.80, 0.50), (0.68, 0.02), 24)
    n = len(body)
    widths = [0.22 * (1.0 - 0.68 * (i / (n - 1)) ** 1.4) + 0.04 for i in range(n)]
    c.thick_curve(body, widths, fill=255)

    # Clean geometric horned dragon head facing right
    head = [
        (-0.30, -0.68),
        (-0.02, -0.78),
        (0.54, -0.56),
        (0.44, -0.42),
        (0.18, -0.44),
        (0.42, -0.30),
        (0.30, -0.20),
        (-0.24, -0.42),
    ]
    c.poly(head, fill=255)

    # Single sleek swept horn
    horn = _quad_bezier((-0.10, -0.74), (-0.42, -0.94), (-0.64, -0.76), 14)
    c.thick_curve(horn, [0.09 * (1.0 - 0.72 * i / 14) + 0.015 for i in range(15)], fill=255)

    # Clean eye cutout
    c.circle(0.10, -0.58, 0.055, fill=0)

    # Single clean central pearl
    c.circle(0.04, 0.14, 0.17, fill=255)


_ARTISTS = {
    Kind.GENERAL: _draw_general,
    Kind.ADVISOR: _draw_advisor,
    Kind.ELEPHANT: _draw_elephant,
    Kind.HORSE: _draw_horse,
    Kind.CHARIOT: _draw_chariot,
    Kind.CANNON: _draw_cannon,
    Kind.SOLDIER: _draw_soldier,
    Kind.QUEEN: _draw_queen_dragon,
}


def _render_icon_mask(kind: Kind, size: int = 512, ss: int = 4) -> Image.Image:
    """Render a crisp anti-aliased grayscale mask (0..255) for `kind`."""
    hi = size * ss
    c = _Canvas(hi)
    _ARTISTS[kind](c)
    return c.img.resize((size, size), Image.Resampling.LANCZOS)


def _render_rings_mask(size: int = 512, ss: int = 4) -> tuple[Image.Image, Image.Image]:
    """Outer and inner carved border rings matching `_glyph_overlay`."""
    hi = size * ss
    cx = cy = hi * 0.5

    def ring_img(r_in_f: float, r_out_f: float) -> Image.Image:
        img = Image.new("L", (hi, hi), 0)
        d = ImageDraw.Draw(img)
        ro = hi * r_out_f
        ri = hi * r_in_f
        d.ellipse((cx - ro, cy - ro, cx + ro, cy + ro), fill=255)
        d.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=0)
        return img.resize((size, size), Image.Resampling.LANCZOS)

    return ring_img(0.385, 0.405), ring_img(0.345, 0.355)


_RING_CACHE: dict[int, tuple[Image.Image, Image.Image]] = {}
_MASK_CACHE: dict[tuple[Kind, int], Image.Image] = {}


def icon_mask(kind: Kind, size: int = 512) -> Image.Image:
    key = (kind, size)
    if key not in _MASK_CACHE:
        _MASK_CACHE[key] = _render_icon_mask(kind, size)
    return _MASK_CACHE[key]


def build_piece_icon_image(kind: Kind, side: Side, size: int = 512) -> Image.Image:
    """Build the 512x512 RGBA overlay image for a piece disc in icon mode."""
    if size not in _RING_CACHE:
        _RING_CACHE[size] = _render_rings_mask(size)
    outer_ring, inner_ring = _RING_CACHE[size]
    mask = icon_mask(kind, size)

    col = GLYPH_GOLD if side is Side.RED else GLYPH_CYAN
    shadow = SHADOW_RED if side is Side.RED else SHADOW_BLACK

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Double carved border rings (exact match to `_glyph_overlay`)
    outer_layer = Image.new("RGBA", (size, size), (*col, 255))
    outer_layer.putalpha(outer_ring)
    out = Image.alpha_composite(out, outer_layer)

    inner_alpha = inner_ring.point(lambda v: int(v * 200 / 255))
    inner_layer = Image.new("RGBA", (size, size), (*col, 255))
    inner_layer.putalpha(inner_alpha)
    out = Image.alpha_composite(out, inner_layer)

    if kind is Kind.QUEEN:
        # Neon tube Dragon emblem (matches `_glyph_overlay` neon treatment)
        neon = NEON[int(side)]
        dark = tuple(int(v * 0.12) for v in neon)

        halo_wide = mask.filter(ImageFilter.GaussianBlur(radius=size * 0.018))
        halo_wide_a = halo_wide.point(lambda v: min(255, int(v * 0.42)))
        layer_hw = Image.new("RGBA", (size, size), (*neon, 255))
        layer_hw.putalpha(halo_wide_a)
        out = Image.alpha_composite(out, layer_hw)

        outline = mask.filter(ImageFilter.MaxFilter(size=5))
        outline_a = outline.point(lambda v: int(v * 210 / 255))
        layer_dk = Image.new("RGBA", (size, size), (*dark, 255))
        layer_dk.putalpha(outline_a)
        out = Image.alpha_composite(out, layer_dk)

        layer_fg = Image.new("RGBA", (size, size), (*neon, 255))
        layer_fg.putalpha(mask)
        out = Image.alpha_composite(out, layer_fg)
        return out

    # Carved drop shadow
    dx = max(1, int(round(size * 0.008)))
    dy = max(1, int(round(size * 0.010)))
    sh_mask = Image.new("L", (size, size), 0)
    sh_mask.paste(mask, (dx, dy))
    sh_mask = sh_mask.point(lambda v: int(v * 230 / 255))
    layer_sh = Image.new("RGBA", (size, size), (*shadow, 255))
    layer_sh.putalpha(sh_mask)
    out = Image.alpha_composite(out, layer_sh)

    # Main carved gold / cyan inlay emblem
    layer_fg = Image.new("RGBA", (size, size), (*col, 255))
    layer_fg.putalpha(mask)
    out = Image.alpha_composite(out, layer_fg)
    return out


def build_overhead_icon_image(kind: Kind, size: int = 256) -> Image.Image:
    """Pure-white RGBA icon mask with generous aura margin for the battle overhead talisman shader."""
    hi = size * 4
    c = _Canvas(hi, scale_radius=0.28)
    _ARTISTS[kind](c)
    mask = c.img.resize((size, size), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    out.putalpha(mask)
    return out


def build_back_emblem_icon_image(kind: Kind, size: int = 512) -> Image.Image:
    """Pure-white RGBA double-ring + icon mask for the 3D battle back-emblem shader."""
    hi = size * 4
    cx = cy = hi * 0.5

    def ring_img(r_in_f: float, r_out_f: float) -> Image.Image:
        img = Image.new("L", (hi, hi), 0)
        d = ImageDraw.Draw(img)
        ro = hi * r_out_f
        ri = hi * r_in_f
        d.ellipse((cx - ro, cy - ro, cx + ro, cy + ro), fill=255)
        d.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=0)
        return img.resize((size, size), Image.Resampling.LANCZOS)

    outer_ring = ring_img(0.382, 0.404)
    inner_ring = ring_img(0.342, 0.354).point(lambda v: int(v * 220 / 255))
    mask = icon_mask(kind, size)

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for a_mask in (outer_ring, inner_ring, mask):
        layer = Image.new("RGBA", (size, size), (255, 255, 255, 255))
        layer.putalpha(a_mask)
        out = Image.alpha_composite(out, layer)
    return out
