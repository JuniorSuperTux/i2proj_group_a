"""Frameless overlay UI kit (CLAUDE.md Section 2.1).

No cards, borders or boxes: text floats directly over the void. Buttons are
minimal text triggers that scale to 1.10x on hover and grow an emissive glow
line underneath (#FF9E38 / #00E5FF).
"""

from __future__ import annotations

import math
from typing import Callable, NamedTuple, Optional

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp


class _TextSize(NamedTuple):
    x: float
    y: float


_ZERO_SIZE = _TextSize(0.0, 0.0)
_OUTLINE_DIRS = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1))
_GLOW_OFFSETS = (
    tuple((math.cos(math.radians(ang)) * 3.0, math.sin(math.radians(ang)) * 3.0, 0.17) for ang in range(0, 360, 90))
    + tuple((math.cos(math.radians(ang)) * 7.2, math.sin(math.radians(ang)) * 7.2, 0.09) for ang in range(30, 390, 60))
)
_BTN_GLOW_OFFSETS = (
    tuple((math.cos(math.radians(ang)) * 4.0, math.sin(math.radians(ang)) * 4.0, 0.14) for ang in range(0, 360, 90))
    + tuple((math.cos(math.radians(ang)) * 8.5, math.sin(math.radians(ang)) * 8.5, 0.075) for ang in range(45, 405, 90))
)
_LAYOUT_CACHE: dict[tuple, tuple[_TextSize, bool, float, tuple]] = {}
_LAYOUT_CACHE_MAX = 2048


def _rgba_tuple(col) -> tuple[int, int, int, int]:
    if isinstance(col, tuple):
        return (int(col[0]), int(col[1]), int(col[2]), int(col[3]) if len(col) > 3 else 255)
    return (col.r, col.g, col.b, col.a)


def C(rgba, a: Optional[float] = None):
    r, g, b = rgba[0], rgba[1], rgba[2]
    alpha = rgba[3] if len(rgba) > 3 else 255
    if a is not None:
        alpha = int(max(0.0, min(1.0, a)) * 255)
    return rl.Color(int(r), int(g), int(b), int(alpha))


def ui_scale() -> float:
    return max(0.62, min(rl.get_screen_height() / 900.0, rl.get_screen_width() / 1060.0))


def button_scale() -> float:
    """Scale factor for buttons — stays locked to ui_scale() so buttons and
    surrounding controls always scale harmoniously at any window aspect ratio."""
    return ui_scale()


_CJK_FONT = None
_UI_FONT = None          # Zen Kaku Gothic New: all English UI text, drawn on whole pixels with an outline
_UI_PIXEL = False        # True when the Press Start 2P fallback is in use (sizes snap to its 8 px grid)
_BUTTON_FONT = None      # Zen Kaku Gothic New Bold: big buttons and menu labels
_DISPLAY_FONT = None     # Zen Antique: headings, the round timer, countdown and result banners
_BODY_FONT = None        # Noto Sans Medium: clean readable prose & tooltips
_HEADING_FONT = None     # Noto Serif Bold: carved martial-arts display & buttons
_AERO_PANEL_SHADER = None
OUTLINE_RGB = (6, 5, 10)

# Tactile Wood-Lacquer + Frutiger Aero Translucent Glass palette
INLAY_BRASS = (228, 190, 114)
WOOD_GLASS = (22, 16, 15)
AERO_GLASS = (11, 23, 33)
AERO_SHEEN = (224, 248, 255)

# CJK glyphs in Noto Serif CJK have ~25% internal padding in the em-square.
# Scale them up so they appear slightly larger than the adjacent Latin text.
CJK_SCALE = 2.00


def set_aero_panel_shader(prog) -> None:
    global _AERO_PANEL_SHADER
    _AERO_PANEL_SHADER = prog


def set_cjk_font(font) -> None:
    global _CJK_FONT
    _CJK_FONT = font
    _LAYOUT_CACHE.clear()


def get_cjk_font():
    return _CJK_FONT


def set_ui_font(font, pixel: bool = False) -> None:
    global _UI_FONT, _UI_PIXEL
    _UI_FONT = font
    _UI_PIXEL = pixel
    _LAYOUT_CACHE.clear()


def set_button_font(font) -> None:
    global _BUTTON_FONT
    _BUTTON_FONT = font
    _LAYOUT_CACHE.clear()


def get_button_font():
    return _BUTTON_FONT or rl.get_font_default()


def set_display_font(font) -> None:
    global _DISPLAY_FONT
    _DISPLAY_FONT = font
    _LAYOUT_CACHE.clear()


def get_display_font():
    return _DISPLAY_FONT or _UI_FONT or rl.get_font_default()


def set_body_font(font) -> None:
    global _BODY_FONT
    _BODY_FONT = font
    _LAYOUT_CACHE.clear()


def get_body_font():
    return _BODY_FONT or _UI_FONT or rl.get_font_default()


def set_heading_font(font) -> None:
    global _HEADING_FONT
    _HEADING_FONT = font
    _LAYOUT_CACHE.clear()


def get_heading_font():
    return _HEADING_FONT or _UI_FONT or rl.get_font_default()


def _is_default_bitmap(font) -> bool:
    if font is None or font.texture.id == 0:
        return False
    df = rl.get_font_default()
    return font.texture.id == df.texture.id


def _is_pixel(font) -> bool:
    if font is None or font.texture.id == 0:
        return False
    if _UI_PIXEL and _UI_FONT is not None and font.texture.id == _UI_FONT.texture.id:
        return True
    return _is_default_bitmap(font)


def _soft_shadow(groups, x: float, y: float, px_size: float, spacing: float, alpha: float) -> None:
    """A feathered shade around the letters and a small drop below them: readable over bright skies
    and lava without a hard border. The pixel fallback keeps its crisp outline."""
    draw_fn = _DrawTextEx
    if _UI_PIXEL:
        o = max(1, round(px_size / 12.0))
        col = (*OUTLINE_RGB, int(235 * alpha))
        for dx, dy in _OUTLINE_DIRS:
            ox, oy = x + dx * o, y + dy * o
            for f, runs in groups:
                for b, rx, ry, sz in runs:
                    draw_fn(f, b, (ox + rx, oy + ry), sz, spacing, col)
    else:
        near = max(1.0, px_size / 22.0)
        small = max(0.0, min(1.0, (22.0 - px_size) / 9.0))     # thin small text needs a denser shade
        # 4 diagonal halo taps + 1 bottom drop = 5 draws instead of 9, matching visual contrast
        col_ring = (*OUTLINE_RGB, int((84.0 + 78.0 * small) * alpha))
        for dx, dy in _OUTLINE_DIRS[4:]:
            ox, oy = x + dx * near, y + dy * near
            for f, runs in groups:
                for b, rx, ry, sz in runs:
                    draw_fn(f, b, (ox + rx, oy + ry), sz, spacing, col_ring)
    drop = max(1.0, px_size / 20.0)
    col = (*OUTLINE_RGB, int(160 * alpha))
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (x + rx, y + drop + ry), sz, spacing, col)


def _px(font, size: float) -> float:
    """Pixel font: whole-pixel sizes, snapped to the 8 px design grid when close, so
    every design pixel covers the same number of screen pixels (no blur or shimmer)."""
    if not _is_pixel(font):
        if _UI_FONT is not None and font is not None and font.texture.id == _UI_FONT.texture.id and size < 16.0:
            return size + 0.22 * min(size, 16.0 - size)       # the smallest labels are eased up a touch
        return size
    if _UI_FONT is not None and font.texture.id == _UI_FONT.texture.id:
        g = round(size / 8.0) * 8.0
        return g if g >= 8 and abs(g - size) <= 1.6 else float(max(6, round(size)))
    # Raylib built-in default font (10 px POINT-filtered bitmap): lock to whole pixels
    return float(max(10, round(size)))


def _split_runs(s: str) -> list[tuple[str, bool]]:
    if not s:
        return []
    runs = []
    is_cjk = ord(s[0]) > 127
    curr = [s[0]]
    for ch in s[1:]:
        c = ord(ch) > 127
        if c == is_cjk:
            curr.append(ch)
        else:
            runs.append((''.join(curr), is_cjk))
            is_cjk = c
            curr = [ch]
    runs.append((''.join(curr), is_cjk))
    return runs


_DrawTextEx = _C.DrawTextEx


def _layout_runs(font, s: str, size: float, spacing: float) -> tuple[_TextSize, bool, float, tuple]:
    if not s:
        return _ZERO_SIZE, False, size, ()
    fid = font.texture.id if font is not None else 0
    cid = _CJK_FONT.texture.id if _CJK_FONT is not None else 0
    is_ui_px = _UI_FONT is not None and fid != 0 and fid == _UI_FONT.texture.id
    snap = is_ui_px or _is_default_bitmap(font)
    key = (fid, cid, snap, s, round(size, 2), round(spacing, 2))
    cached = _LAYOUT_CACHE.get(key)
    if cached is not None:
        return cached

    px_size = _px(font, size)
    cjk = _CJK_FONT
    cjk_mul = CJK_SCALE if is_ui_px else 1.16
    if cjk is not None and font is not None and fid != cid and any(ord(c) > 127 for c in s):
        raw_runs = _split_runs(s)
        total_w = 0.0
        max_h = 0.0
        rel_x = 0.0
        primary = []
        secondary = []
        for i, (part, is_c) in enumerate(raw_runs):
            f = cjk if is_c else font
            sz = px_size * cjk_mul if is_c else px_size
            b = part.encode("utf-8")
            m = _C.MeasureTextEx(f, b, sz, spacing)
            if i > 0:
                rel_x += spacing
                total_w += spacing
            dy = (sz - px_size) * 0.45 if is_c else 0.0
            entry = (b, rel_x, -dy, sz)
            if is_c:
                secondary.append(entry)
            else:
                primary.append(entry)
            rel_x += m.x
            total_w += m.x
            if m.y > max_h:
                max_h = m.y
        groups = []
        if primary:
            groups.append((font, tuple(primary)))
        if secondary:
            groups.append((cjk, tuple(secondary)))
        res = (_TextSize(total_w, max_h), snap, px_size, tuple(groups))
    else:
        b = s.encode("utf-8")
        m = _C.MeasureTextEx(font, b, px_size, spacing)
        res = (_TextSize(m.x, m.y), snap, px_size, ((font, ((b, 0.0, 0.0, px_size),)),))

    if len(_LAYOUT_CACHE) >= _LAYOUT_CACHE_MAX:
        _LAYOUT_CACHE.clear()
    _LAYOUT_CACHE[key] = res
    return res


def measure(font, text: str, size: float, spacing: float = 1.0):
    return _layout_runs(font, text, size, spacing)[0]


def blit_preview_rt(rt, rt_size: tuple[int, int], dst: rl.Rectangle, app, radius_px: float = 0.0) -> None:
    """Blit an offscreen 3D preview render texture with optional FXAA and rounded-corner clipping."""
    rw, rh = rt_size
    fxaa_sh = getattr(getattr(app, "assets", None), "fxaa", None)
    use_fxaa = bool(getattr(app, "fxaa", True))
    use_shader = fxaa_sh is not None and fxaa_sh.valid and (use_fxaa or radius_px > 0.0)
    if use_shader:
        fxaa_sh.set_vec("u_resolution", (float(rw), float(rh)))
        fxaa_sh.set_int("u_fxaa", 1 if use_fxaa else 0)
        fxaa_sh.set_vec("u_dstSize", (float(dst.width), float(dst.height)))
        fxaa_sh.set_float("u_cornerRadius", float(max(0.0, radius_px)))
        rl.begin_shader_mode(fxaa_sh.shader)
    rl.draw_texture_pro(
        rt.texture,
        rl.Rectangle(0, 0, float(rw), -float(rh)),
        dst,
        rl.Vector2(0, 0),
        0.0,
        rl.WHITE,
    )
    if use_shader:
        rl.end_shader_mode()


def text(font, s: str, x: float, y: float, size: float, color, spacing: float = 1.0, shadow: bool = True,
         align: str = "left") -> tuple[float, float]:
    if not s:
        return 0.0, 0.0
    m, snap, px_size, groups = _layout_runs(font, s, size, spacing)
    if align == "center":
        x -= m.x * 0.5
    elif align == "right":
        x -= m.x
    if snap:
        x, y = round(x), round(y)
    col = _rgba_tuple(color)
    draw_fn = _DrawTextEx
    if shadow:
        _soft_shadow(groups, x, y, px_size, spacing, max(0.0, min(1.0, col[3] / 255.0)))
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (x + rx, y + ry), sz, spacing, col)
    return m.x, m.y


def bold_glow_text(font, s: str, x: float, y: float, size: float, color, glow, spacing: float = 1.0,
                   align: str = "center", strength: float = 1.0) -> tuple[float, float]:
    """Glowing carved title with crisp sub-pixel bold weight (unified ZenAntique Bold house style)."""
    if not s:
        return 0.0, 0.0
    dx = max(0.75, size * 0.040)
    dy = max(0.30, size * 0.016)
    col = _rgba_tuple(color)
    r, g, b, a = col
    w, h = glow_text(font, s, x, y, size, col, glow, spacing=spacing, align=align, strength=strength)
    text(font, s, x + dx, y, size, (r, g, b, int(a * 0.92)), spacing=spacing, shadow=False, align=align)
    text(font, s, x + dx * 0.5, y + dy, size, (r, g, b, int(a * 0.72)), spacing=spacing, shadow=False, align=align)
    return w + dx, h


def bold_text(font, s: str, x: float, y: float, size: float, color, spacing: float = 1.0, shadow: bool = True,
              align: str = "left") -> tuple[float, float]:
    """Draw `s` with crisp sub-pixel bold weight thickening (for ZenAntique titles & headers)."""
    if not s:
        return 0.0, 0.0
    dx = max(0.75, size * 0.040)
    dy = max(0.30, size * 0.016)
    col = _rgba_tuple(color)
    r, g, b, a = col
    w, h = text(font, s, x, y, size, col, spacing=spacing, shadow=shadow, align=align)
    text(font, s, x + dx, y, size, (r, g, b, int(a * 0.92)), spacing=spacing, shadow=False, align=align)
    text(font, s, x + dx * 0.5, y + dy, size, (r, g, b, int(a * 0.72)), spacing=spacing, shadow=False, align=align)
    return w + dx, h


def glow_text(font, s: str, x: float, y: float, size: float, color, glow, spacing: float = 1.0, align="center",
              strength: float = 1.0) -> tuple[float, float]:
    if not s:
        return 0.0, 0.0
    m, snap, px_size, groups = _layout_runs(font, s, size, spacing)
    if align == "center":
        x -= m.x * 0.5
    elif align == "right":
        x -= m.x
    if snap:
        x, y = round(x), round(y)
    col = _rgba_tuple(color)
    gr, gg, gb, _ = _rgba_tuple(glow)
    draw_fn = _DrawTextEx
    _C.BeginBlendMode(_C.BLEND_ADDITIVE)
    for f, runs in groups:
        for ox, oy, a in _GLOW_OFFSETS:
            ga = max(0, min(255, int(115 * a * strength)))
            gcol = (gr, gg, gb, ga)
            gx, gy = x + ox, y + oy
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (gx + rx, gy + ry), sz, spacing, gcol)
    _C.EndBlendMode()
    _soft_shadow(groups, x, y, px_size, spacing, max(0.0, min(1.0, col[3] / 255.0)))
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (x + rx, y + ry), sz, spacing, col)
    return m.x, m.y


def bold_glow_text(font, s: str, x: float, y: float, size: float, color, glow, spacing: float = 1.0,
                   align: str = "center", strength: float = 1.0) -> tuple[float, float]:
    """Glowing carved title with crisp sub-pixel bold weight (unified ZenAntique Bold house style)."""
    if not s:
        return 0.0, 0.0
    dx = max(0.75, size * 0.040)
    dy = max(0.30, size * 0.016)
    col = _rgba_tuple(color)
    r, g, b, a = col
    w, h = glow_text(font, s, x, y, size, col, glow, spacing=spacing, align=align, strength=strength)
    text(font, s, x + dx, y, size, (r, g, b, int(a * 0.92)), spacing=spacing, shadow=False, align=align)
    text(font, s, x + dx * 0.5, y + dy, size, (r, g, b, int(a * 0.72)), spacing=spacing, shadow=False, align=align)
    return w + dx, h


def _ctup(rgba, a: Optional[float] = None) -> tuple[int, int, int, int]:
    r, g, b = int(rgba[0]), int(rgba[1]), int(rgba[2])
    alpha = int(rgba[3]) if len(rgba) > 3 else 255
    if a is not None:
        alpha = int(max(0.0, min(1.0, a)) * 255)
    return (r, g, b, alpha)


def glow_line(cx: float, y: float, width: float, color_a, color_b, alpha: float) -> None:
    """Emissive underline that fades from the centre outwards, crimson -> cyan."""
    if width < 1 or alpha <= 0.01:
        return
    _C.BeginBlendMode(_C.BLEND_ADDITIVE)
    half = width * 0.5
    lx = int(cx - half)
    rx = int(cx)
    hw = int(half)
    ar, ag, ab = int(color_a[0]), int(color_a[1]), int(color_a[2])
    br, bg, bb = int(color_b[0]), int(color_b[1]), int(color_b[2])
    clear_a = (ar, ag, ab, 0)
    clear_b = (br, bg, bb, 0)
    for thick, a in ((10.0, 0.08), (5.0, 0.18), (2.0, 0.9)):
        ry = int(y - thick * 0.5)
        hh = max(1, int(thick))
        aa = int(max(0.0, min(1.0, alpha * a)) * 255)
        _C.DrawRectangleGradientH(lx, ry, hw, hh, clear_a, (ar, ag, ab, aa))
        _C.DrawRectangleGradientH(rx, ry, hw, hh, (br, bg, bb, aa), clear_b)
    _C.EndBlendMode()


def _ui_sfx(name: str, volume: float = 1.0) -> None:
    from ..combat.audio import sfx
    sfx(name, volume)


def panel_roundness(rect: rl.Rectangle, radius_px: float) -> float:
    """Convert a physical pixel corner radius into Raylib's normalized [0..1] roundness."""
    short = min(rect.width, rect.height)
    if short <= 1.0 or radius_px <= 0.0:
        return 0.0
    return max(0.0, min(1.0, (2.0 * radius_px) / short))


def draw_aero_panel(
    rect: rl.Rectangle,
    *,
    alpha: float = 1.0,
    accent=None,
    tint: str = "wood",
    roundness: float = 0.14,
    radius_px: float | None = None,
    glow: float = 0.0,
    corners: bool = False,
    border_thick: float = 1.3,
) -> None:
    """Translucent lacquered-wood + Frutiger Aero glass plate with carved brass inlay rim."""
    alpha = max(0.0, min(1.0, float(alpha)))
    glow = max(0.0, min(1.0, float(glow)))
    if alpha <= 0.005 or rect.width < 2 or rect.height < 2:
        return
    if radius_px is not None:
        roundness = panel_roundness(rect, radius_px)
    else:
        roundness = max(0.0, min(1.0, float(roundness)))
    rad_px = min(rect.width, rect.height) * 0.5 * roundness
    base = AERO_GLASS if tint == "aqua" else WOOD_GLASS
    base_a = int((168 + 26 * glow) * alpha)
    if glow > 0.02 and accent is not None:
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRectangleRounded(
            (rect.x - 3, rect.y - 3, rect.width + 6, rect.height + 6),
            roundness, 10,
            (int(accent[0]), int(accent[1]), int(accent[2]), int(36 * glow * alpha)),
        )
        _C.EndBlendMode()

    # Carved brass / antique gold inlay outer border color (blends toward accent on hover/active)
    if accent is not None and glow > 0.01:
        r = max(0, min(255, int(INLAY_BRASS[0] * (1.0 - glow) + accent[0] * glow)))
        g = max(0, min(255, int(INLAY_BRASS[1] * (1.0 - glow) + accent[1] * glow)))
        b = max(0, min(255, int(INLAY_BRASS[2] * (1.0 - glow) + accent[2] * glow)))
        ba = max(0, min(255, int((135 + 115 * glow) * alpha)))
    else:
        r, g, b = INLAY_BRASS
        ba = max(0, min(255, int((118 + 80 * glow) * alpha)))

    sh = _AERO_PANEL_SHADER
    if sh is not None and sh.valid:
        from ..render.gl import white_texture

        is_compact = rect.height <= 90.0
        sheen_a = ((26.0 + 20.0 * glow) if is_compact else (34.0 + 18.0 * glow)) * alpha / 255.0
        top_a = (62.0 + 45.0 * glow) * alpha / 255.0
        bot_a = 72.0 * alpha / 255.0
        sh.set_vec("u_size", (float(rect.width), float(rect.height)))
        sh.set_float("u_radius", float(rad_px))
        sh.set_float("u_borderThick", float(max(1.0, border_thick)))
        sh.set_vec("u_baseColor", (base[0] / 255.0, base[1] / 255.0, base[2] / 255.0, base_a / 255.0))
        sh.set_vec("u_sheenColor", (AERO_SHEEN[0] / 255.0, AERO_SHEEN[1] / 255.0, AERO_SHEEN[2] / 255.0, sheen_a))
        sh.set_vec("u_borderColor", (r / 255.0, g / 255.0, b / 255.0, ba / 255.0))
        sh.set_float("u_botAlpha", float(bot_a))
        sh.set_float("u_topLineAlpha", float(top_a))
        sh.set_int("u_compact", 1 if is_compact else 0)
        # Preserve exact straight alpha when drawing into offscreen ui_rt (prevents A^2 dimming)
        _C.rlSetBlendFactorsSeparate(0x0302, 0x0303, 1, 0x0303, 0x8006, 0x8006)
        rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
        rl.begin_shader_mode(sh.shader)
        rl.draw_texture_pro(
            white_texture(),
            rl.Rectangle(0, 0, 1, 1),
            rect,
            rl.Vector2(0, 0),
            0.0,
            rl.WHITE,
        )
        rl.end_shader_mode()
        rl.end_blend_mode()
    else:
        # Fallback when shader is unavailable (e.g., before boot finishes or headless tests)
        rl.draw_rectangle_rounded(rect, roundness, 10, rl.Color(base[0], base[1], base[2], base_a))
        rl.draw_rectangle_rounded_lines_ex(rect, roundness, 10, max(1.0, border_thick), rl.Color(r, g, b, ba))

    if corners and rect.width >= 32 and rect.height >= 32:
        # Concentric curved brass corner brackets inset cleanly inside the rounded border
        # so the bracket curve matches the panel's exact radius and never clips the outer rim.
        inset = max(4.0, border_thick + 3.0)
        ir = max(0.0, rad_px - inset)
        leg = max(4.0, min(10.0, rect.width * 0.09, rect.height * 0.14))
        cc = (r, g, b, int(225 * alpha))
        thick = 1.6
        # Arc centers are concentric with the outer rounded corners (shifted inward by max(rad_px, inset))
        c_off = max(rad_px, inset)
        corners_spec = (
            # (arc_cx, arc_cy, start_deg, end_deg, leg_a_dir, leg_b_dir)
            (rect.x + c_off, rect.y + c_off, 180.0, 270.0, (0.0, 1.0), (1.0, 0.0)),           # Top-Left
            (rect.x + rect.width - c_off, rect.y + c_off, 270.0, 360.0, (-1.0, 0.0), (0.0, 1.0)),  # Top-Right
            (rect.x + rect.width - c_off, rect.y + rect.height - c_off, 0.0, 90.0, (0.0, -1.0), (-1.0, 0.0)),  # Bot-Right
            (rect.x + c_off, rect.y + rect.height - c_off, 90.0, 180.0, (1.0, 0.0), (0.0, -1.0)),  # Bot-Left
        )
        segs = 8
        for acx, acy, a0, a1, d0, d1 in corners_spec:
            pts: list[tuple[float, float]] = []
            if ir > 0.75:
                for si in range(segs + 1):
                    ang = math.radians(a0 + (a1 - a0) * (si / segs))
                    pts.append((acx + math.cos(ang) * ir, acy + math.sin(ang) * ir))
                p_start = pts[0]
                p_end = pts[-1]
                pts.insert(0, (p_start[0] + d0[0] * leg, p_start[1] + d0[1] * leg))
                pts.append((p_end[0] + d1[0] * leg, p_end[1] + d1[1] * leg))
            else:
                pts = [
                    (acx + d0[0] * leg, acy + d0[1] * leg),
                    (acx, acy),
                    (acx + d1[0] * leg, acy + d1[1] * leg),
                ]
            for pi in range(len(pts) - 1):
                _C.DrawLineEx(pts[pi], pts[pi + 1], thick, cc)


def draw_aero_scrollbar(
    track: rl.Rectangle,
    thumb: rl.Rectangle | None,
    hover: float = 0.0,
    sc: float = 1.0,
    accent=None,
    alpha: float = 1.0,
) -> None:
    """Theme-fitting wood-lacquer groove + Frutiger Aero glass thumb with carved brass rim & grip."""
    a = max(0.0, min(1.0, float(alpha)))
    if thumb is None or track.height < 12.0 or a <= 0.005:
        return
    h_mix = max(0.0, min(1.0, float(hover)))
    acc = accent or config.CYAN_ACCENT
    # Recessed dark lacquered-wood groove track with fine brass inlay rim
    rl.draw_rectangle_rounded(track, 1.0, 8, rl.Color(8, 10, 14, int(175 * a)))
    rl.draw_rectangle_rounded_lines_ex(
        track, 1.0, 8, 1.0,
        rl.Color(INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int((85 + 65 * h_mix) * a)),
    )
    # Subtle brass end-cap pips on the groove
    pip_r = max(1.5, track.width * 0.24)
    pip_c = (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int((115 + 60 * h_mix) * a))
    _C.DrawCircleV((track.x + track.width * 0.5, track.y + track.width * 0.5), pip_r, pip_c)
    _C.DrawCircleV((track.x + track.width * 0.5, track.y + track.height - track.width * 0.5), pip_r, pip_c)

    # Outer hover aura on the thumb
    if h_mix > 0.03:
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRectangleRounded(
            (thumb.x - 2.5, thumb.y - 2.0, thumb.width + 5.0, thumb.height + 4.0),
            1.0, 8,
            (int(acc[0]), int(acc[1]), int(acc[2]), int(42 * h_mix * a)),
        )
        _C.EndBlendMode()

    # Glossy translucent aqua-glass thumb body blending toward warm gold/accent on hover/drag
    tr = int((AERO_GLASS[0] * 0.45 + acc[0] * 0.55) * (1.0 - h_mix * 0.35) + config.GOLD[0] * (h_mix * 0.35))
    tg = int((AERO_GLASS[1] * 0.45 + acc[1] * 0.55) * (1.0 - h_mix * 0.35) + config.GOLD[1] * (h_mix * 0.35))
    tb = int((AERO_GLASS[2] * 0.45 + acc[2] * 0.55) * (1.0 - h_mix * 0.35) + config.GOLD[2] * (h_mix * 0.35))
    rl.draw_rectangle_rounded(thumb, 1.0, 8, rl.Color(tr, tg, tb, int((190 + 55 * h_mix) * a)))

    # Vertical Frutiger Aero glass specular highlight strip along left half of thumb
    if thumb.width >= 5.0 and thumb.height >= 14.0:
        sheen = rl.Rectangle(
            thumb.x + 1.5,
            thumb.y + 3.0,
            max(1.5, thumb.width * 0.36),
            max(4.0, thumb.height - 6.0),
        )
        rl.draw_rectangle_rounded(
            sheen, 1.0, 6,
            rl.Color(AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int((85 + 60 * h_mix) * a)),
        )

    # Carved brass / glowing rim
    br = int(INLAY_BRASS[0] * (1.0 - h_mix) + config.GOLD[0] * h_mix)
    bg = int(INLAY_BRASS[1] * (1.0 - h_mix) + config.GOLD[1] * h_mix)
    bb = int(INLAY_BRASS[2] * (1.0 - h_mix) + config.GOLD[2] * h_mix)
    rl.draw_rectangle_rounded_lines_ex(thumb, 1.0, 8, 1.2, rl.Color(br, bg, bb, int((175 + 75 * h_mix) * a)))

    # Three tiny engraved horizontal grip grooves at thumb center
    if thumb.height >= 34.0 * sc:
        gx0 = thumb.x + thumb.width * 0.25
        gx1 = thumb.x + thumb.width * 0.75
        gcy = thumb.y + thumb.height * 0.5
        gstep = max(3.5, 4.2 * sc)
        gcol = (240, 248, 255, int((130 + 70 * h_mix) * a))
        for off in (-gstep, 0.0, gstep):
            _C.DrawLineEx((gx0, gcy + off), (gx1, gcy + off), 1.0, gcol)


def draw_lobby_title_bar(
    rect: rl.Rectangle,
    title: str,
    font,
    accent,
    sc: float,
) -> None:
    """Frutiger Aero translucent aqua-wood encapsulated title bar for Host / Join Lobby."""
    draw_aero_panel(
        rect,
        alpha=0.92,
        accent=accent,
        tint="aqua",
        radius_px=12.0 * sc,
        glow=0.38,
        corners=True,
        border_thick=1.5,
    )
    df = get_display_font()
    max_tw = max(100.0, rect.width - 68.0 * sc)
    tsz = fit_size(df, title, 36.0 * sc, max_tw, 2.8)
    tm = measure(df, title, tsz, 2.8)
    cx = rect.x + rect.width * 0.5
    ty = rect.y + (rect.height - tm.y) * 0.42
    bold_glow_text(df, title, cx, ty, tsz, C(config.TEXT), C(accent), spacing=2.8, align="center", strength=0.72)

    # Flanking carved brass diamond filigree accents when wide enough
    if rect.width >= tm.x + 120.0 * sc:
        d_r = max(3.5, 4.8 * sc)
        d_cy = rect.y + rect.height * 0.46
        d_gap = tm.x * 0.5 + 26.0 * sc
        for side_s in (-1.0, 1.0):
            dx = cx + side_s * d_gap
            _C.DrawPoly((dx, d_cy), 4, d_r, 0.0, (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], 210))
            _C.DrawLineEx(
                (dx + side_s * (d_r + 6.0 * sc), d_cy),
                (dx + side_s * min(54.0 * sc, (rect.width * 0.5 - d_gap - 22.0 * sc)), d_cy),
                1.2,
                (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], 125),
            )

    glow_line(
        cx,
        rect.y + rect.height - 9.0 * sc,
        min(rect.width - 48.0 * sc, max(160.0 * sc, tm.x + 96.0 * sc)),
        config.RED_ACCENT,
        config.CYAN_ACCENT,
        0.78,
    )


def draw_slanted_panel(
    x: float,
    y: float,
    w: float,
    h: float,
    slant_px: float,
    *,
    alpha: float = 1.0,
    accent=config.RED_ACCENT,
) -> None:
    """Angled translucent wood-glass slate for Combat Pause (Layout B)."""
    alpha = max(0.0, min(1.0, float(alpha)))
    if alpha <= 0.005:
        return
    p_tl = rl.Vector2(x, y)
    p_tr = rl.Vector2(x + w, y)
    p_br = rl.Vector2(x + w - slant_px, y + h)
    p_bl = rl.Vector2(x, y + h)
    # Translucent dark wood-aqua glass polygon (CCW for raylib DrawTriangle)
    fill = rl.Color(15, 18, 24, int(206 * alpha))
    rl.draw_triangle(p_tl, p_bl, p_tr, fill)
    rl.draw_triangle(p_tr, p_bl, p_br, fill)
    # Soft vertical Aero sheen fade along the upper third (no hard horizontal cut)
    steps = 12
    band_h = h * 0.30
    for i in range(steps):
        u0, u1 = i / steps, (i + 1) / steps
        y0, y1 = y + band_h * u0, y + band_h * u1
        rx0 = x + w - slant_px * (band_h * u0 / max(1.0, h))
        rx1 = x + w - slant_px * (band_h * u1 / max(1.0, h))
        sa = int(26 * (1.0 - u0) * (1.0 - u0) * alpha)
        if sa <= 0:
            continue
        sh = rl.Color(AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], sa)
        rl.draw_triangle(rl.Vector2(x, y0), rl.Vector2(x, y1), rl.Vector2(rx0, y0), sh)
        rl.draw_triangle(rl.Vector2(rx0, y0), rl.Vector2(x, y1), rl.Vector2(rx1, y1), sh)
    # Carved warm-gold inner trim line + glowing crimson/ember right slant edge
    _C.BeginBlendMode(_C.BLEND_ADDITIVE)
    _C.DrawLineEx((p_tr.x, p_tr.y), (p_br.x, p_br.y), 7.0,
                  (int(accent[0]), int(accent[1]), int(accent[2]), int(65 * alpha)))
    _C.EndBlendMode()
    _C.DrawLineEx((p_tr.x, p_tr.y), (p_br.x, p_br.y), 2.4,
                  (int(accent[0]), int(accent[1]), int(accent[2]), int(235 * alpha)))
    _C.DrawLineEx((p_tr.x - 6.0, p_tr.y), (p_br.x - 6.0, p_br.y), 1.0,
                  (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(120 * alpha)))


class HelpBadge:
    """Compact circular '(?)' icon that reveals a clean floating tooltip on hover."""

    def __init__(self, tip: str | Callable[[], str]) -> None:
        self.tip = tip
        self.cx = -9999.0
        self.cy = -9999.0
        self.r = 9.0
        self.hover = 0.0
        self.hovered = False

    def tip_str(self) -> str:
        return self.tip() if callable(self.tip) else self.tip

    def layout(self, cx: float, cy: float, sc: float) -> None:
        self.cx = cx
        self.cy = cy
        self.r = max(11.0, 12.0 * sc)

    def update(self, dt: float, mouse) -> bool:
        was = self.hovered
        if (mouse is None or self.cx <= -9000.0 or self.cy <= -9000.0
                or mouse.x <= -9000.0 or mouse.y <= -9000.0):
            self.hovered = False
        else:
            dx = mouse.x - self.cx
            dy = mouse.y - self.cy
            hit_r = self.r + 5.0
            self.hovered = (dx * dx + dy * dy) <= hit_r * hit_r
        if self.hovered and not was:
            _ui_sfx("ui_hover")
        self.hover = damp(self.hover, 1.0 if self.hovered else 0.0, 16.0, dt)
        return self.hovered

    def draw(self, alpha: float = 1.0) -> None:
        if alpha <= 0.01:
            return
        g = self.hover
        c = (self.cx, self.cy)
        # Translucent aqua-wood disc with crisp antique brass ring
        bg = (int(28 + 185 * g), int(32 + 145 * g), int(38 + 60 * g), int((195 + 60 * g) * alpha))
        _C.DrawCircleV(c, self.r, bg)
        rim = (
            int(INLAY_BRASS[0] * (1.0 - g) + config.GOLD[0] * g),
            int(INLAY_BRASS[1] * (1.0 - g) + config.GOLD[1] * g),
            int(INLAY_BRASS[2] * (1.0 - g) + config.GOLD[2] * g),
            int((210 + 45 * g) * alpha),
        )
        _C.DrawRing(c, self.r - 1.5, self.r, 0.0, 360.0, 28, rim)
        bf = get_body_font()
        fs = self.r * 1.42
        m = measure(bf, "?", fs, 0.0)
        qcol = (14, 12, 10, int(255 * alpha)) if g > 0.55 else (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(235 * alpha))
        _C.DrawTextEx(bf, b"?", (self.cx - m.x * 0.5, self.cy - m.y * 0.52), fs, 0.0, qcol)


def draw_tooltip_for(badge: HelpBadge, sc: float, max_w: float = 440.0) -> None:
    """Draw a floating Frutiger Aero wood-glass tooltip card anchored to `badge`."""
    if badge.hover <= 0.02:
        return
    tip = badge.tip_str()
    if not tip:
        return
    a = badge.hover
    bf = get_body_font()
    fs = max(17.5, 20.5 * sc)
    pad_x = 18.0 * sc
    pad_y = 14.0 * sc
    box_w = min(max_w * sc, rl.get_screen_width() - 28.0)
    lines = wrap_text(bf, tip, fs, box_w - pad_x * 2, spacing=0.5)
    if not lines:
        return
    # Shrink width to fit short 1-line tooltips cleanly
    max_line_w = max(measure(bf, ln, fs, 0.5).x for ln in lines)
    actual_w = min(box_w, max(150.0 * sc, max_line_w + pad_x * 2 + 6.0))
    lh = fs * 1.40
    actual_h = len(lines) * lh + pad_y * 2 + 6.0 * sc

    sw, sh = float(rl.get_screen_width()), float(rl.get_screen_height())
    tx = badge.cx - actual_w * 0.5
    ty = badge.cy - badge.r - actual_h - 10.0 * sc
    if ty < 14.0:
        ty = badge.cy + badge.r + 10.0 * sc
    tx = max(14.0, min(sw - actual_w - 14.0, tx))
    ty = max(14.0, min(sh - actual_h - 14.0, ty))

    rect = rl.Rectangle(tx, ty, actual_w, actual_h)
    # Deep frosted backing so underlying selector labels never bleed through tooltip prose
    rl.draw_rectangle_rounded(rect, 0.18, 8, rl.Color(8, 14, 22, int(238 * a)))
    draw_aero_panel(rect, alpha=0.98 * a, accent=config.GOLD, tint="aqua", roundness=0.18, glow=0.48 * a)
    # Warm gold accent bar at top-left inside tooltip
    rl.draw_rectangle_rounded(rl.Rectangle(tx + pad_x, ty + pad_y - 3.0 * sc, 34.0 * sc, 2.5 * sc),
                              1.0, 4, C(config.GOLD, 0.92 * a))
    ly = ty + pad_y + 4.0 * sc
    for ln in lines:
        text(bf, ln, tx + pad_x, ly, fs, C(config.TEXT, a), spacing=0.5, shadow=False)
        ly += lh


class TextButton:
    def __init__(self, label: str, on_click: Callable[[], None], size: float = 34, accent=config.RED_ACCENT,
                 accent2=config.CYAN_ACCENT, enabled: bool = True, hint: str = "",
                 click_sfx: str = "menu_boom", plate: bool = True, width: float = 0.0,
                 align: str = "center") -> None:
        self.label = label
        self.on_click = on_click
        self.size = size
        self.accent = accent
        self.accent2 = accent2
        self.enabled = enabled
        self.hint = hint
        self.click_sfx = click_sfx
        self.plate = plate
        self.fixed_width = width
        self.align = align
        self.scale = 1.0
        self.glow = 0.0
        self.focused = False
        self.hovered = False
        self.rect = rl.Rectangle(0, 0, 0, 0)
        self.cx = 0.0
        self.cy = 0.0

    def _display_label(self) -> str:
        return self.label.replace("‹", "<").replace("›", ">").replace("—", "-").replace("–", "-")

    def layout(self, cx: float, cy: float) -> None:
        self.cx, self.cy = cx, cy

    def update(self, font, dt: float, mouse, clicked: bool) -> bool:
        btn_font = get_button_font()
        lbl = self._display_label()
        bsc = button_scale()
        s = self.size * bsc
        m = measure(btn_font, lbl, s, 3.0)
        pad_x = 26 * bsc
        pad_y = 12 * bsc
        rw = max(self.fixed_width * bsc, m.x + pad_x * 2) if self.fixed_width > 0 else (m.x + pad_x * 2)
        rh = max(46 * bsc, m.y + pad_y * 2)
        if self.align == "left":
            self.rect = rl.Rectangle(self.cx, self.cy - rh / 2, rw, rh)
        elif self.align == "right":
            self.rect = rl.Rectangle(self.cx - rw, self.cy - rh / 2, rw, rh)
        else:
            self.rect = rl.Rectangle(self.cx - rw / 2, self.cy - rh / 2, rw, rh)
        was = self.hovered
        self.hovered = self.enabled and rl.check_collision_point_rec(mouse, self.rect)
        if self.hovered and not was:
            _ui_sfx("ui_hover")
        active = self.hovered or (self.focused and self.enabled)
        self.scale = damp(self.scale, 1.06 if active else 1.0, 16.0, dt)
        self.glow = damp(self.glow, 1.0 if active else 0.0, 12.0, dt)
        if self.hovered and clicked:
            if self.click_sfx:
                _ui_sfx(self.click_sfx)
            self.on_click()
            return True
        return False

    def activate(self) -> None:
        if self.enabled:
            if self.click_sfx:
                _ui_sfx(self.click_sfx)
            self.on_click()

    def draw(self, font, draw_hint: bool = False, alpha: float = 1.0) -> None:
        if alpha <= 0.001:
            return
        btn_font = get_button_font()
        lbl = self._display_label()
        bsc = button_scale()
        s = self.size * bsc * self.scale
        m, snap, _, groups = _layout_runs(btn_font, lbl, s, 3.0)

        if self.rect.width <= 1.0:
            pad_x, pad_y = 26 * bsc, 12 * bsc
            rw = max(self.fixed_width * bsc, m.x + pad_x * 2) if self.fixed_width > 0 else (m.x + pad_x * 2)
            rh = max(46 * bsc, m.y + pad_y * 2)
            if self.align == "left":
                rx = self.cx
            elif self.align == "right":
                rx = self.cx - rw
            else:
                rx = self.cx - rw / 2
            r = rl.Rectangle(rx, self.cy - rh / 2, rw, rh)
        else:
            r = self.rect
            if self.scale != 1.0:
                dw = r.width * (self.scale - 1.0)
                dh = r.height * (self.scale - 1.0)
                r = rl.Rectangle(r.x - dw * 0.5, r.y - dh * 0.5, r.width + dw, r.height + dh)

        if self.plate:
            draw_aero_panel(
                r,
                alpha=(alpha if self.enabled else alpha * 0.48),
                accent=self.accent,
                tint="wood",
                roundness=0.22,
                glow=(self.glow if self.enabled else 0.0),
                border_thick=1.5 if self.enabled else 1.0,
            )

        if self.align == "left":
            x = r.x + 22 * bsc
        else:
            x = r.x + (r.width - m.x) * 0.5
        y = r.y + (r.height - m.y) * 0.5
        if snap:
            x, y = round(x), round(y)
        if not self.enabled:
            col = _ctup(config.TEXT_FAINT, alpha * 0.7)
        else:
            base = config.TEXT
            col = _ctup((
                base[0] + (255 - base[0]) * self.glow,
                base[1] + (242 - base[1]) * self.glow * 0.6,
                base[2] + (222 - base[2]) * self.glow * 0.4,
            ), alpha)
        draw_fn = _DrawTextEx
        if self.glow > 0.02 and self.enabled:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            ar, ag, ab = int(self.accent[0]), int(self.accent[1]), int(self.accent[2])
            for f, runs in groups:
                for ox, oy, a in _BTN_GLOW_OFFSETS:
                    ga = int(max(0.0, min(1.0, a * self.glow * alpha)) * 255)
                    gcol = (ar, ag, ab, ga)
                    gx, gy = x + ox, y + oy
                    for b, rx_, ry_, sz in runs:
                        draw_fn(f, b, (gx + rx_, gy + ry_), sz, 3.0, gcol)
            _C.EndBlendMode()
        sx, sy = x + 2.0, y + 2.5
        scol = (0, 0, 0, int(180 * alpha))
        for f, runs in groups:
            for b, rx_, ry_, sz in runs:
                draw_fn(f, b, (sx + rx_, sy + ry_), sz, 3.0, scol)
        for f, runs in groups:
            for b, rx_, ry_, sz in runs:
                draw_fn(f, b, (x + rx_, y + ry_), sz, 3.0, col)

        if self.glow > 0.04 and self.enabled:
            glow_line(r.x + r.width * 0.5, r.y + r.height - 2.0, r.width * (0.35 + 0.55 * self.glow),
                      self.accent, self.accent2, 0.85 * self.glow * alpha)


class ButtonColumn:
    """Vertically stacked buttons with keyboard (up/down/enter) navigation."""

    def __init__(self, buttons: list[TextButton], spacing: float = 74) -> None:
        self.buttons = buttons
        self.spacing = spacing
        self.focus = -1

    def layout(self, cx: float, top: float) -> None:
        sp = self.spacing * button_scale()
        for i, b in enumerate(self.buttons):
            b.layout(cx, top + i * sp)

    def update(self, font, dt: float, mouse, clicked: bool) -> None:
        enabled = [i for i, b in enumerate(self.buttons) if b.enabled]
        if enabled and (rl.is_key_pressed(rl.KEY_DOWN) or rl.is_key_pressed(rl.KEY_UP)):
            step = 1 if rl.is_key_pressed(rl.KEY_DOWN) else -1
            if self.focus not in enabled:
                self.focus = enabled[0] if step > 0 else enabled[-1]
            else:
                self.focus = enabled[(enabled.index(self.focus) + step) % len(enabled)]
        for i, b in enumerate(self.buttons):
            if b.hovered:
                self.focus = i
            b.focused = i == self.focus
        for b in self.buttons:
            if b.update(font, dt, mouse, clicked):
                return
        if self.focus >= 0 and (rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER)):
            self.buttons[self.focus].activate()

    def draw(self, font, alpha: float = 1.0) -> None:
        if alpha <= 0.001:
            return
        active_hint = ""
        active_glow = 0.0
        for b in self.buttons:
            b.draw(font, draw_hint=False, alpha=alpha)
            if b.hint and b.glow > active_glow:
                active_hint = b.hint
                active_glow = b.glow
        if active_hint and active_glow > 0.05:
            last_b = self.buttons[-1]
            bsc = button_scale()
            hy = last_b.cy + 38 * bsc
            hs = 10 * bsc
            text(font, active_hint, last_b.cx, hy, hs, C(config.TEXT_DIM, active_glow * alpha), align="center")


class TextInput:
    def __init__(self, label: str, value: str = "", max_len: int = 20, allowed: Optional[str] = None,
                 placeholder: str = "", help_text: str = "") -> None:
        self.label = label
        self.value = value
        self.max_len = max_len
        self.allowed = allowed
        self.placeholder = placeholder
        self.help_badge = HelpBadge(help_text) if help_text else None
        self.active = False
        self.disabled = False
        self.rect = rl.Rectangle(0, 0, 0, 0)
        self.blink = 0.0
        self.glow = 0.0
        self.cursor = len(value)
        self._scroll_x = 0.0
        self._last_font = None
        self._last_vs = 16.0
        self._text_x = 0.0
        self.on_submit: Optional[Callable[[str], None]] = None

    def _clamp_cursor(self) -> None:
        self.cursor = max(0, min(len(self.value), self.cursor))

    def _cursor_from_x(self, click_x: float) -> int:
        if not self.value:
            return 0
        font = self._last_font
        if font is None:
            return len(self.value)
        rel = click_x - (self._text_x - self._scroll_x)
        if rel <= 0.0:
            return 0
        vs = self._last_vs
        best_i = len(self.value)
        best_d = abs(measure(font, self.value, vs, 1.0).x - rel)
        for i in range(len(self.value)):
            w_i = measure(font, self.value[:i], vs, 1.0).x
            d = abs(w_i - rel)
            if d < best_d:
                best_d = d
                best_i = i
        return best_i

    def insert_text(self, s: str) -> None:
        self._clamp_cursor()
        for c in s:
            if len(self.value) < self.max_len and c.isprintable() and (self.allowed is None or c in self.allowed):
                self.value = self.value[:self.cursor] + c + self.value[self.cursor:]
                self.cursor += 1

    def backspace(self) -> None:
        self._clamp_cursor()
        if self.cursor > 0:
            self.value = self.value[:self.cursor - 1] + self.value[self.cursor:]
            self.cursor -= 1

    def delete_forward(self) -> None:
        self._clamp_cursor()
        if self.cursor < len(self.value):
            self.value = self.value[:self.cursor] + self.value[self.cursor + 1:]

    def move_cursor(self, delta: int) -> None:
        self._clamp_cursor()
        self.cursor = max(0, min(len(self.value), self.cursor + delta))

    def update(self, dt: float, mouse, clicked: bool) -> None:
        self.blink += dt
        self._clamp_cursor()
        if self.help_badge is not None:
            self.help_badge.update(dt, mouse)
        if self.disabled:
            self.active = False
            self.glow = damp(self.glow, 0.0, 12.0, dt)
            return
        if clicked:
            hit = rl.check_collision_point_rec(mouse, self.rect)
            self.active = hit
            if hit:
                self.cursor = self._cursor_from_x(mouse.x)
                self.blink = 0.0
        self.glow = damp(self.glow, 1.0 if self.active else 0.0, 12.0, dt)
        if not self.active:
            return
        moved = False
        if rl.is_key_pressed(rl.KEY_LEFT) or rl.is_key_pressed_repeat(rl.KEY_LEFT):
            self.move_cursor(-1)
            moved = True
        if rl.is_key_pressed(rl.KEY_RIGHT) or rl.is_key_pressed_repeat(rl.KEY_RIGHT):
            self.move_cursor(1)
            moved = True
        if rl.is_key_pressed(rl.KEY_HOME):
            self.cursor = 0
            moved = True
        if rl.is_key_pressed(rl.KEY_END):
            self.cursor = len(self.value)
            moved = True
        ch = rl.get_char_pressed()
        while ch > 0:
            self.insert_text(chr(ch))
            moved = True
            ch = rl.get_char_pressed()
        if rl.is_key_pressed(rl.KEY_BACKSPACE) or rl.is_key_pressed_repeat(rl.KEY_BACKSPACE):
            self.backspace()
            moved = True
        if rl.is_key_pressed(rl.KEY_DELETE) or rl.is_key_pressed_repeat(rl.KEY_DELETE):
            self.delete_forward()
            moved = True
        ctrl = rl.is_key_down(rl.KEY_LEFT_CONTROL) or rl.is_key_down(rl.KEY_RIGHT_CONTROL)
        if ctrl and rl.is_key_pressed(rl.KEY_V):
            clip = rl.get_clipboard_text() or ""
            self.insert_text(clip.strip())
            moved = True
        if moved:
            self.blink = 0.0
        if rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER):
            self.active = False
            if self.on_submit:
                self.on_submit(self.value)

    def draw(self, font, x: float, y: float, width: float, label_size: Optional[float] = None,
             value_size: Optional[float] = None) -> None:
        self._clamp_cursor()
        sc = ui_scale()
        ls_base = 14 * sc if label_size is None else label_size
        ls = ls_base
        vs = 16 * sc if value_size is None else value_size
        lbl = self.label.upper()
        lbl_sp = 1.5
        lbl_max_w = width - (32 * sc if self.help_badge is not None else 0.0)
        if measure(font, lbl, ls, lbl_sp).x > lbl_max_w:
            lbl_sp = 1.0
            ls = fit_size(font, lbl, ls, lbl_max_w, lbl_sp)
        lbl_col = C(config.TEXT_DIM, 0.45) if self.disabled else C(config.TEXT_DIM)
        lw, lh = text(font, lbl, x, y, ls, lbl_col, spacing=lbl_sp)
        if self.help_badge is not None:
            self.help_badge.layout(x + lw + 18 * sc, y + lh * 0.48, sc)
            self.help_badge.draw()

        box_y = y + ls_base + 10 * sc
        box_h = max(46.0 * sc, vs + 22.0 * sc)
        box = rl.Rectangle(x, box_y, width, box_h)
        self.rect = box
        draw_aero_panel(
            box,
            alpha=0.45 if self.disabled else 1.0,
            accent=config.CYAN_ACCENT,
            tint="wood",
            roundness=0.20,
            glow=0.0 if self.disabled else self.glow,
        )

        pad_x = 14.0 * sc
        inner_w = max(40.0, width - pad_x * 2)
        self._last_font = font
        self._text_x = x + pad_x

        if self.value:
            vs_fit = fit_size(font, self.value, vs, inner_w, 1.0, min_size=max(11.0, 12.0 * sc))
            self._last_vs = vs_fit
            total_w = measure(font, self.value, vs_fit, 1.0).x
            caret_rel = measure(font, self.value[:self.cursor], vs_fit, 1.0).x
            if total_w <= inner_w:
                self._scroll_x = 0.0
            else:
                if caret_rel - self._scroll_x > inner_w - 6.0:
                    self._scroll_x = caret_rel - (inner_w - 6.0)
                elif caret_rel - self._scroll_x < 0.0:
                    self._scroll_x = caret_rel
                self._scroll_x = max(0.0, min(total_w - inner_w + 6.0, self._scroll_x))
            m_val = measure(font, self.value, vs_fit, 1.0)
            vy = box_y + (box_h - m_val.y) * 0.5
            rl.begin_scissor_mode(int(x + pad_x - 2), int(box_y + 2), int(inner_w + 6), int(box_h - 4))
            val_col = C(config.TEXT_DIM, 0.42) if self.disabled else C(config.TEXT)
            text(font, self.value, x + pad_x - self._scroll_x, vy, vs_fit, val_col, spacing=1.0, shadow=False)
            if not self.disabled and self.active and int(self.blink * 2) % 2 == 0:
                cx = x + pad_x - self._scroll_x + caret_rel + (1.0 if self.cursor > 0 else 0.0)
                rl.draw_rectangle(int(cx), int(vy - 1), max(2, int(2.5 * sc)), int(max(12.0, m_val.y + 2)),
                                  C(config.CYAN_ACCENT))
            rl.end_scissor_mode()
        else:
            self._scroll_x = 0.0
            shown = self.placeholder
            vs_fit = fit_size(font, shown, vs, inner_w, 1.0)
            self._last_vs = vs_fit
            if measure(font, shown, vs_fit, 1.0).x > inner_w:
                shown = ellipsize(font, shown, vs_fit, inner_w, 1.0)
            m_val = measure(font, shown or "A", vs_fit, 1.0)
            vy = box_y + (box_h - m_val.y) * 0.5
            if shown:
                ph_a = 0.35 if self.disabled else 0.78
                text(font, shown, x + pad_x, vy, vs_fit, C(config.TEXT_FAINT, ph_a), spacing=1.0, shadow=False)
            if not self.disabled and self.active and int(self.blink * 2) % 2 == 0:
                rl.draw_rectangle(int(x + pad_x), int(vy - 1), max(2, int(2.5 * sc)), int(max(12.0, m_val.y + 2)),
                                  C(config.CYAN_ACCENT))

        if not self.disabled and self.glow > 0.04:
            glow_line(x + width * 0.5, box_y + box_h - 1.5, width * (0.35 + 0.6 * self.glow),
                      config.RED_ACCENT, config.CYAN_ACCENT, 0.85 * self.glow)


def draw_piece_icon(
    tex,
    cx: float,
    cy: float,
    size: float,
    rgb,
    *,
    alpha: float = 1.0,
    glow: bool = False,
    outline: bool = True,
    flip_y: bool = False,
) -> None:
    """Draw a white RGBA piece-icon mask tinted to `rgb` centered at `(cx, cy)`."""
    if tex is None or alpha <= 0.004 or size <= 0.5:
        return
    src = rl.Rectangle(0.0, 0.0, float(tex.width), -float(tex.height) if flip_y else float(tex.height))
    origin = rl.Vector2(size * 0.5, size * 0.5)
    if glow:
        g_sz = size * 1.24
        g_orig = rl.Vector2(g_sz * 0.5, g_sz * 0.5)
        for ox, oy in ((-1.5, 0.0), (1.5, 0.0), (0.0, -1.5), (0.0, 1.5)):
            rl.draw_texture_pro(tex, src, rl.Rectangle(cx + ox, cy + oy, g_sz, g_sz), g_orig, 0.0, C(rgb, 0.24 * alpha))
    if outline:
        out_col = C(OUTLINE_RGB, alpha)
        for ox, oy in ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0)):
            rl.draw_texture_pro(tex, src, rl.Rectangle(cx + ox, cy + oy, size, size), origin, 0.0, out_col)
    rl.draw_texture_pro(tex, src, rl.Rectangle(cx, cy, size, size), origin, 0.0, C(rgb, alpha))


def draw_piece_disc_badge(
    cx: float,
    cy: float,
    r: float,
    is_red: bool,
    *,
    glyph: str = "",
    icon_tex=None,
    alpha: float = 1.0,
    glow: bool = False,
) -> None:
    """Draw a miniature carved wooden Xiangqi circular piece disc (Chinese text or Bauhaus icon)."""
    if alpha <= 0.005 or r < 2.0:
        return
    body = (122, 36, 24) if is_red else (30, 26, 28)
    rim = (255, 198, 108) if is_red else (142, 232, 255)
    c = (cx, cy)
    if glow:
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawCircleV(c, r * 1.24, (rim[0], rim[1], rim[2], int(42 * alpha)))
        _C.EndBlendMode()
    _C.DrawCircleV((cx + 1.5, cy + 2.0), r, (0, 0, 0, int(130 * alpha)))
    _C.DrawCircleV(c, r, (body[0], body[1], body[2], int(238 * alpha)))
    _C.DrawCircleSector((cx, cy - r * 0.14), r * 0.78, 195.0, 345.0, 20,
                        (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int(40 * alpha)))
    _C.DrawRing(c, r * 0.84, r, 0.0, 360.0, 32, (rim[0], rim[1], rim[2], int(230 * alpha)))
    if icon_tex is not None:
        draw_piece_icon(icon_tex, cx, cy, r * 1.32, rim, alpha=alpha, glow=False, outline=True, flip_y=False)
    elif glyph:
        cjk = get_cjk_font() or _UI_FONT or rl.get_font_default()
        gs = r * 1.56
        m = rl.measure_text_ex(cjk, glyph, gs, 0.0)
        rl.draw_text_ex(cjk, glyph, rl.Vector2(cx - m.x * 0.5, cy - m.y * 0.52), gs, 0.0, C(rim, alpha))


class Toasts:
    """Centre-screen event banners (CHECK, BATTLE arena, promotions ...)."""

    def __init__(self) -> None:
        self.items: list[list] = []  # [text, sub, color, age, life, icon_tex]

    def push(self, title: str, sub: str = "", color=config.GOLD, life: float = 2.2, icon_tex=None) -> None:
        self.items.append([title, sub, color, 0.0, life, icon_tex])
        self.items = self.items[-3:]

    def update(self, dt: float) -> None:
        for it in self.items:
            it[3] += dt
        self.items = [it for it in self.items if it[3] < it[4]]

    def draw(self, font, cx: float, cy: float, alpha: float = 1.0) -> None:
        if alpha <= 0.001:
            return
        sc = ui_scale()
        for i, item in enumerate(reversed(self.items)):
            title, sub, color, age, life = item[:5]
            icon_tex = item[5] if len(item) > 5 else None
            fade_in = min(1.0, age / 0.18)
            fade_out = min(1.0, (life - age) / 0.5)
            a = max(0.0, min(fade_in, fade_out)) * alpha
            rise = (1.0 - fade_in) * 20 * sc
            y = cy - i * 90 * sc + rise
            size = 52 * sc * (1.0 + 0.15 * (1.0 - fade_in))
            if icon_tex is not None:
                tw = measure(font, title, size, 4).x
                ico_sz = size * 1.15
                gap = 16 * sc
                total_w = ico_sz + gap + tw
                left_x = cx - total_w * 0.5
                draw_piece_icon(icon_tex, left_x + ico_sz * 0.5, y + size * 0.5, ico_sz, color, alpha=a, glow=True)
                glow_text(font, title, left_x + ico_sz + gap, y, size, C(color, a), C(color, a),
                          spacing=4, align="left", strength=a)
            else:
                glow_text(font, title, cx, y, size, C(color, a), C(color, a), spacing=4, strength=a)
            if sub:
                text(font, sub, cx, y + size + 4 * sc, 20 * sc, C(config.TEXT, a), spacing=3, align="center")


# ---------------------------------------------------------------------------
# Shared page layout + text helpers (host lobby / join lobby / settings)
# ---------------------------------------------------------------------------

def page_columns(w: float, sc: float) -> tuple[float, float, float, float]:
    """(left_x, right_x, left_w, right_w): uses full width on narrow/half-screen windows,
    capped cleanly on ultrawide monitors."""
    margin = max(16.0, min(28.0 * sc, w * 0.03))
    avail = max(200.0, w - margin * 2.0)
    col_gap = max(16.0, min(36.0 * sc, avail * 0.045))
    max_total = max(1160.0, 1160.0 * sc)
    total = min(avail, max_total)
    lw = (total - col_gap) * 0.5
    rw = lw
    left = (w - total) * 0.5
    right = left + lw + col_gap
    return left, right, lw, rw


def wrap_text(font, para: str, size: float, width: float, spacing: float = 1.0) -> list[str]:
    """Greedy word wrap by measured width (a single over-long word is kept whole)."""
    out, cur = [], ""
    for word in para.split(" "):
        trial = word if not cur else cur + " " + word
        if cur and measure(font, trial, size, spacing).x > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        out.append(cur)
    return out


def ellipsize(font, s: str, size: float, width: float, spacing: float = 1.0, keep_tail: bool = False) -> str:
    """Trim `s` with an ellipsis so its measured width fits within `width`."""
    if not s or measure(font, s, size, spacing).x <= width:
        return s
    ell = "..."
    if measure(font, ell, size, spacing).x > width:
        return ""
    if keep_tail:
        lo, hi = 0, len(s)
        best = ell
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = ell + s[len(s) - mid:]
            if measure(font, cand, size, spacing).x <= width:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best
    lo, hi = 0, len(s)
    best = ell
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = s[:mid] + ell
        if measure(font, cand, size, spacing).x <= width:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def fit_size(font, strings, size: float, width: float, spacing: float = 1.0, min_size: float = 8.0) -> float:
    """Largest size <= `size` at which the widest of `strings` fits in `width`."""
    if isinstance(strings, str):
        strings = [strings]
    while size > min_size and max(measure(font, s, size, spacing).x for s in strings) > width:
        size -= 1.0
    return size


class TogglePill:
    """Small on/off pill anchored to a right edge (e.g. the SKY battlefield's CHRISTMAS switch)."""

    def __init__(self, label: str, on_toggle: Callable[[], None]) -> None:
        self.label = label
        self.on_toggle = on_toggle
        self.on = False
        self.visible = True
        self.hover = 0.0
        self.rect = rl.Rectangle(0, 0, 0, 0)
        self._sc = 1.0
        self._size = 11.5

    def layout(self, font, right_x: float, y: float, sc: float, size: float = 11.5) -> None:
        self._sc = sc
        self._size = max(10.0, size * sc)
        w = measure(font, f"{self.label}  OFF", self._size, 1.0).x + 40.0 * sc
        self.rect = rl.Rectangle(right_x - w, y, w, max(20.0, 25.0 * sc))

    def update(self, dt: float, mouse, clicked: bool) -> bool:
        hot = self.visible and rl.check_collision_point_rec(mouse, self.rect)
        self.hover = damp(self.hover, 1.0 if hot else 0.0, 14.0, dt)
        if hot and clicked:
            _ui_sfx("ui_click")
            self.on_toggle()
            return True
        return False

    def draw(self, font, alpha: float = 1.0) -> None:
        if not self.visible or alpha <= 0.005 or self.rect.width <= 0.0:
            return
        r, sc = self.rect, self._sc
        red, green = (255, 96, 96, 255), (96, 226, 138, 255)
        draw_aero_panel(r, alpha=alpha * 0.95, accent=red if self.on else config.TEXT_DIM, tint="wood",
                        roundness=0.5, glow=max(self.hover * 0.8, 0.35 if self.on else 0.0))
        cy = r.y + r.height * 0.5
        rl.draw_circle_v(rl.Vector2(r.x + 14.0 * sc, cy), 4.2 * sc, C(green if self.on else config.TEXT_FAINT, alpha))
        txt = f"{self.label}  {'ON' if self.on else 'OFF'}"
        m = measure(font, txt, self._size, 1.0)
        text(font, txt, r.x + 26.0 * sc, cy - m.y * 0.5, self._size,
             C(config.TEXT if (self.on or self.hover > 0.3) else config.TEXT_DIM, alpha), spacing=1.0, shadow=False)


class Selector:
    """Standardized fixed-width '<  option  >' wood-glass picker.

    Always fills the full `width` passed to `layout()`, so every option row across
    Host Lobby, Join Lobby, and Settings aligns to the exact same left and right edges.
    """

    def __init__(self, on_step: Callable[[int], None], options: list[str]) -> None:
        self.on_step = on_step
        self.options = options
        self.value = options[0] if options else ""
        self.color = config.CYAN_ACCENT
        self.size = 20.0
        self.hover = [0.0, 0.0, 0.0]        # glow per part: prev / value / next
        self.rects = [rl.Rectangle(0, 0, 0, 0) for _ in range(3)]
        self.box = (0.0, 0.0, 0.0, 0.0)
        self.hovered = False
        self.disabled = False               # greyed out: no hover glow, clicks ignored
        self._slide = 0.0                   # brief horizontal slide feedback on step
        self._geom = (0.0, 0.0, 0.0, 0.0, 0.0)

    def layout(self, font, x: float, y: float, width: float, size: float, align: str = "left") -> None:
        sc = ui_scale()
        h = max(46.0 * sc, size + 22.0 * sc)
        cap_w = max(40.0 * sc, min(48.0 * sc, width * 0.16))
        val_w = max(60.0, width - cap_w * 2.0)
        self.size = size
        self._geom = (x, y, width, h, cap_w)
        self.rects[0] = rl.Rectangle(x, y, cap_w, h)
        self.rects[1] = rl.Rectangle(x + cap_w, y, val_w, h)
        self.rects[2] = rl.Rectangle(x + width - cap_w, y, cap_w, h)
        self.box = (x, y, width, h)

    def update(self, dt: float, mouse, clicked: bool) -> None:
        was = self.hovered
        self.hovered = False
        self._slide = damp(self._slide, 0.0, 18.0, dt)
        for i in range(3):
            hot = rl.check_collision_point_rec(mouse, self.rects[i])
            self.hovered = self.hovered or hot
            if self.disabled:
                self.hover[i] = damp(self.hover[i], 0.0, 14.0, dt)
                continue
            self.hover[i] = damp(self.hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                _ui_sfx("ui_click")
                step = -1 if i == 0 else 1
                self._slide = float(step) * 14.0
                self.on_step(step)
        if self.hovered and not was and not self.disabled:
            _ui_sfx("ui_hover")

    def draw(self, font, alpha: float = 1.0) -> None:
        x, y, w, h, cap_w = self._geom
        if w <= 1.0 or alpha <= 0.005:
            return
        sc = ui_scale()
        any_hot = 0.0 if self.disabled else max(self.hover)
        outer = rl.Rectangle(x, y, w, h)

        draw_aero_panel(
            outer,
            alpha=(0.45 if self.disabled else 1.0) * alpha,
            accent=self.color,
            tint="wood",
            roundness=0.20,
            glow=any_hot * 0.85,
            border_thick=1.4,
        )

        # Vertical inlaid dividers separating < | value | >
        div_col = C(INLAY_BRASS, (0.24 if self.disabled else (0.36 + 0.32 * any_hot)) * alpha)
        _C.DrawLineEx((x + cap_w, y + 5 * sc), (x + cap_w, y + h - 5 * sc), 1.0, _rgba_tuple(div_col))
        _C.DrawLineEx((x + w - cap_w, y + 5 * sc), (x + w - cap_w, y + h - 5 * sc), 1.0, _rgba_tuple(div_col))

        # Left / right arrow caps 
        for idx, (ch, cx) in enumerate((("<", x + cap_w * 0.5), (">", x + w - cap_w * 0.5))):
            g = 0.0 if self.disabled else self.hover[0 if idx == 0 else 2]
            if g > 0.03:
                cap_r = self.rects[0 if idx == 0 else 2]
                rl.draw_rectangle_rounded(
                    rl.Rectangle(cap_r.x + 2, cap_r.y + 2, cap_r.width - 4, cap_r.height - 4),
                    0.2, 6, C(config.GOLD, 0.18 * g * alpha),
                )
            acol = C(config.TEXT_DIM, 0.35 * alpha) if self.disabled else (
                C(config.GOLD, (0.70 + 0.30 * g) * alpha) if g > 0.02 else C(config.TEXT_DIM, 0.92 * alpha)
            )
            asz = max(14.0, 16.0 * sc)
            am = measure(font, ch, asz, 0.0)
            text(font, ch, cx, y + (h - am.y) * 0.50, asz, acol, spacing=0.0, shadow=False, align="center")

        # Center value (auto-fitted cleanly inside fixed value well)
        val_w = max(30.0, w - cap_w * 2.0 - 16 * sc)
        val_sz = fit_size(font, self.value, max(14.0, 16.0 * sc), val_w, 1.0, min_size=10.0)
        vm = measure(font, self.value, val_sz, 1.0)
        has_pips = len(self.options) > 1 and len(self.options) <= 6
        vy = y + (h - vm.y) * (0.40 if has_pips else 0.50)
        if self.disabled:
            vcol = C(config.TEXT_DIM, 0.42 * alpha)
        else:
            g = self.hover[1]
            base = self.color
            vcol = C((
                base[0] + (255 - base[0]) * g * 0.45,
                base[1] + (245 - base[1]) * g * 0.45,
                base[2] + (235 - base[2]) * g * 0.45,
            ), alpha)
        text(font, self.value, x + w * 0.5 + self._slide, vy, val_sz, vcol, spacing=1.0, shadow=True, align="center")

        if has_pips:
            n = len(self.options)
            active_i = self.options.index(self.value) if self.value in self.options else -1
            pip_w = 12.0 * sc
            pip_gap = 6.0 * sc
            tot_w = n * pip_w + (n - 1) * pip_gap
            px0 = x + (w - tot_w) * 0.5
            py = y + h - 6.5 * sc
            for k in range(n):
                is_act = k == active_i
                pcol = C(config.GOLD if not self.disabled else config.TEXT_DIM, (0.92 if is_act else 0.24) * alpha)
                rl.draw_rectangle_rounded(rl.Rectangle(px0 + k * (pip_w + pip_gap), py, pip_w, 2.8 * sc), 1.0, 3, pcol)

        if any_hot > 0.02:
            glow_line(x + w * 0.5, y + h - 1.0, w * (0.3 + 0.62 * any_hot), self.color, INLAY_BRASS,
                      0.85 * any_hot * alpha)


# ---------------------------------------------------------------------------
# Unified Submenu Widget (shared by LICENSES / SETTINGS / RULES / FIGHTERS)
# ---------------------------------------------------------------------------
SUBMENU_TAB_FONT_SIZE = 17.5
SUBMENU_TAB_HEIGHT = 58.0
SUBMENU_TAB_GAP = 10.0


def submenu_frame_layout(
    w: float,
    h: float,
    sc: float,
    *,
    ox: float = 0.0,
    floating: bool = False,
) -> tuple[rl.Rectangle, rl.Rectangle, float, float]:
    """Return `(side_rect, stage_rect, pad, gap)` shared across all rail submenus.

    `floating=False` (RULES, FIGHTERS) expands to the screen edges;
    `floating=True` (SETTINGS, LICENSES) uses the centered floating window geometry
    while preserving the identical left-sidebar width, header, and tab metrics.
    """
    if floating:
        pad = max(14.0, 20.0 * sc)
        gap = max(12.0, 16.0 * sc)
        frame_w = min(w - pad * 2.0, max(1220.0, 1220.0 * sc))
        frame_h = min(h - pad * 2.0, max(760.0, 760.0 * sc))
        fx = (w - frame_w) * 0.5 + ox
        fy = (h - frame_h) * 0.5
        side_w = max(196.0, min(264.0 * sc, frame_w * 0.25))
    else:
        pad = max(12.0, 16.0 * sc)
        gap = max(10.0, 12.0 * sc)
        frame_w = max(320.0, w - pad * 2.0)
        frame_h = max(320.0, h - pad * 2.0)
        fx = pad + ox
        fy = pad
        side_w = max(196.0, min(264.0 * sc, frame_w * 0.20))
    side_rect = rl.Rectangle(fx, fy, side_w, frame_h)
    stage_x = side_rect.x + side_w + gap
    stage_rect = rl.Rectangle(stage_x, fy, max(160.0, frame_w - side_w - gap), frame_h)
    return side_rect, stage_rect, pad, gap


def submenu_sidebar_tab_rects(
    side: rl.Rectangle,
    count: int,
    sc: float,
    *,
    distribute: bool = False,
) -> list[rl.Rectangle]:
    """Return uniformly sized, vertically aligned left-rail item rects inside `side`.

    When `distribute=True` (used by FIGHTERS), items are evenly spaced across the full
    vertical span between the header divider and the BACK button while preserving the
    exact shared tab width and height.
    """
    if count <= 0:
        return []
    tab_y0 = side.y + 84.0 * sc
    tab_bot = side.y + side.height - 76.0 * sc
    avail_h = max(120.0, tab_bot - tab_y0)
    pad_x = 12.0 * sc
    tab_w = max(60.0, side.width - pad_x * 2.0)
    if distribute:
        step = avail_h / count
        tab_h = min(SUBMENU_TAB_HEIGHT * sc, max(20.0, step - 6.0 * sc))
        return [
            rl.Rectangle(side.x + pad_x, tab_y0 + i * step, tab_w, tab_h)
            for i in range(count)
        ]
    tab_h = SUBMENU_TAB_HEIGHT * sc
    tab_gap = SUBMENU_TAB_GAP * sc
    need_h = count * tab_h + max(0, count - 1) * tab_gap
    if need_h > avail_h and need_h > 1.0:
        shrink = avail_h / need_h
        tab_h *= shrink
        tab_gap *= shrink
    return [
        rl.Rectangle(side.x + pad_x, tab_y0 + i * (tab_h + tab_gap), tab_w, tab_h)
        for i in range(count)
    ]


def layout_submenu_back_button(btn: TextButton, side: rl.Rectangle, sc: float) -> None:
    """Position the sidebar BACK button identically across all rail submenus."""
    btn.fixed_width = min(176.0, max(108.0, (side.width - 24.0) / max(0.5, sc)))
    btn.layout(side.x + side.width * 0.5, side.y + side.height - 38.0 * sc)


def draw_submenu_sidebar_frame(
    side: rl.Rectangle,
    title: str,
    sc: float,
    *,
    glow_accent=config.RED_ACCENT,
) -> None:
    """Render the shared wood-glass left sidebar panel, carved title, and divider."""
    df = get_display_font()
    draw_aero_panel(side, alpha=0.92, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc, corners=True)
    t_sz = fit_size(df, title, 31.0 * sc, side.width - 36.0 * sc, 2.0)
    bold_glow_text(
        df, title, side.x + 18.0 * sc, side.y + 16.0 * sc, t_sz,
        C(config.TEXT), C(glow_accent), spacing=2.0, align="left", strength=0.65,
    )
    glow_line(
        side.x + side.width * 0.5, side.y + 66.0 * sc, side.width - 32.0 * sc,
        config.RED_ACCENT, config.CYAN_ACCENT, 0.72,
    )


def draw_submenu_tab(
    font,
    rect: rl.Rectangle,
    label: str,
    active: bool,
    hover: float,
    sc: float,
    *,
    active_accent=config.GOLD,
    hover_accent=config.CYAN_ACCENT,
) -> None:
    """Render a shared left-rail text tab button with matching scale & active bar."""
    g = 1.0 if active else hover
    if active or g > 0.03:
        draw_aero_panel(
            rect,
            alpha=0.95 if active else 0.55 * g,
            accent=active_accent if active else hover_accent,
            tint="aqua" if active else "wood",
            radius_px=8.0 * sc,
            glow=0.75 if active else 0.35 * g,
        )
    if active:
        rl.draw_rectangle_rounded(
            rl.Rectangle(rect.x + 3.0 * sc, rect.y + 8.0 * sc, 3.5 * sc, rect.height - 16.0 * sc),
            1.0, 3, C(config.GOLD),
        )
    lsz = fit_size(font, label, SUBMENU_TAB_FONT_SIZE * sc, rect.width - 28.0 * sc, 1.0)
    lm = measure(font, label, lsz, 1.0)
    col = C(config.GOLD) if active else C(config.TEXT if g > 0.2 else config.TEXT_DIM)
    text(font, label, rect.x + 15.0 * sc, rect.y + (rect.height - lm.y) * 0.5, lsz, col, spacing=1.0, shadow=True)
