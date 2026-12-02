"""Frameless overlay UI kit (CLAUDE.md Section 2.1).

No cards, borders or boxes: text floats directly over the void. Buttons are
minimal text triggers that scale to 1.10x on hover and grow an emissive glow
line underneath (#FF2A4B / #00E5FF).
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
_GLOW_OFFSETS = tuple(
    (math.cos(math.radians(ang)) * r, math.sin(math.radians(ang)) * r, a)
    for r, a in ((3.0, 0.10), (6.0, 0.06), (10.0, 0.035))
    for ang in range(0, 360, 45)
)
_BTN_GLOW_OFFSETS = tuple(
    (math.cos(math.radians(ang)) * r, math.sin(math.radians(ang)) * r, a)
    for r, a in ((4.0, 0.10), (9.0, 0.05))
    for ang in range(0, 360, 60)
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
    return max(0.6, min(rl.get_screen_height() / 900.0, rl.get_screen_width() / 1600.0 * 1.15))


def button_scale() -> float:
    """Scale factor for buttons and button columns.

    In standard landscape / widescreen (aspect >= 1.6), matches ui_scale().
    In tall and thin windows (aspect < 1.6, e.g. portrait or narrow windows),
    scales buttons up based on available height instead of letting narrow width
    clamp them to the minimum size, while ensuring buttons fit within screen width.
    """
    w = float(rl.get_screen_width())
    h = float(rl.get_screen_height())
    base = ui_scale()
    aspect = w / max(1.0, h)
    if aspect < 1.6:
        h_target = max(0.9, min(1.5, h / 900.0))
        w_cap = max(0.75, (w - 60.0) / 480.0)
        target = min(h_target, w_cap)
        t = max(0.0, min(1.0, (1.6 - aspect) / 0.8))
        return max(base, base + (target - base) * t)
    return base


_CJK_FONT = None
_UI_FONT = None          # Press Start 2P: pixel font, drawn on whole pixels with an outline (21.3)
OUTLINE_RGB = (6, 5, 10)

# CJK glyphs in Noto Serif CJK have ~25% internal padding in the em-square.
# Scale them up so they appear slightly larger than the adjacent Latin text.
CJK_SCALE = 2.00


def set_cjk_font(font) -> None:
    global _CJK_FONT
    _CJK_FONT = font
    _LAYOUT_CACHE.clear()


def get_cjk_font():
    return _CJK_FONT


def set_ui_font(font) -> None:
    global _UI_FONT
    _UI_FONT = font
    _LAYOUT_CACHE.clear()


def _is_pixel(font) -> bool:
    return _UI_FONT is not None and font is not None and font.texture.id == _UI_FONT.texture.id


def _px(font, size: float) -> float:
    """Pixel font: whole-pixel sizes, snapped to the 8 px design grid when close, so
    every design pixel covers the same number of screen pixels (no blur)."""
    if not _is_pixel(font):
        return size
    g = round(size / 8.0) * 8.0
    return g if g >= 8 and abs(g - size) <= 1.6 else float(max(6, round(size)))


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
    snap = _UI_FONT is not None and fid != 0 and fid == _UI_FONT.texture.id
    key = (fid, cid, snap, s, size, spacing)
    cached = _LAYOUT_CACHE.get(key)
    if cached is not None:
        return cached

    px_size = _px(font, size)
    cjk = _CJK_FONT
    if cjk is not None and font is not None and fid != cid and any(ord(c) > 127 for c in s):
        raw_runs = _split_runs(s)
        total_w = 0.0
        max_h = 0.0
        rel_x = 0.0
        primary = []
        secondary = []
        for i, (part, is_c) in enumerate(raw_runs):
            f = cjk if is_c else font
            sz = px_size * CJK_SCALE if is_c else px_size
            b = part.encode("utf-8")
            m = _C.MeasureTextEx(f, b, sz, spacing)
            if i > 0:
                rel_x += spacing
                total_w += spacing
            dy = (sz - px_size) * 0.5 if is_c else 0.0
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


def _draw_runs(groups: tuple, snap: bool, x: float, y: float, spacing: float, col: tuple[int, int, int, int]) -> None:
    if not groups:
        return
    if snap:
        x, y = round(x), round(y)
    draw_fn = _DrawTextEx
    for f, runs in groups:
        for b, dx, dy, sz in runs:
            draw_fn(f, b, (x + dx, y + dy), sz, spacing, col)


def measure(font, text: str, size: float, spacing: float = 1.0):
    return _layout_runs(font, text, size, spacing)[0]


def _draw_raw(font, s: str, x: float, y: float, size: float, spacing: float, color) -> None:
    if not s:
        return
    _, snap, _, groups = _layout_runs(font, s, size, spacing)
    if snap:
        x, y = round(x), round(y)
    col = _rgba_tuple(color)
    draw_fn = _DrawTextEx
    for f, runs in groups:
        for b, dx, dy, sz in runs:
            draw_fn(f, b, (x + dx, y + dy), sz, spacing, col)


def _outline_px(font, size: float) -> int:
    return max(1, round(_px(font, size) / 12.0))


def outline(font, s: str, x: float, y: float, size: float, spacing: float = 1.0, alpha: float = 1.0) -> None:
    """Dark border around text (21.3): 8 offset copies under the fill."""
    if not s:
        return
    _, snap, px_size, groups = _layout_runs(font, s, size, spacing)
    if snap:
        x, y = round(x), round(y)
    o = max(1, round(px_size / 12.0))
    col = (*OUTLINE_RGB, int(235 * max(0.0, min(1.0, alpha))))
    draw_fn = _DrawTextEx
    for f, runs in groups:
        for dx, dy in _OUTLINE_DIRS:
            ox, oy = x + dx * o, y + dy * o
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (ox + rx, oy + ry), sz, spacing, col)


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
        o = max(1, round(px_size / 12.0))
        sx, sy = x + o + 1, y + o + 1
        scol = (0, 0, 0, int(col[3] * 0.6))
        for f, runs in groups:
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (sx + rx, sy + ry), sz, spacing, scol)
        o_col = (*OUTLINE_RGB, int(235 * max(0.0, min(1.0, col[3] / 255.0))))
        for f, runs in groups:
            for dx, dy in _OUTLINE_DIRS:
                ox, oy = x + dx * o, y + dy * o
                for b, rx, ry, sz in runs:
                    draw_fn(f, b, (ox + rx, oy + ry), sz, spacing, o_col)
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (x + rx, y + ry), sz, spacing, col)
    return m.x, m.y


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
            ga = max(0, min(255, int(255 * a * strength)))
            gcol = (gr, gg, gb, ga)
            gx, gy = x + ox, y + oy
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (gx + rx, gy + ry), sz, spacing, gcol)
    _C.EndBlendMode()
    sx, sy = x + 2, y + 3
    col_a = max(0.0, min(1.0, col[3] / 255.0))
    scol = (0, 0, 0, int(170 * col_a))
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (sx + rx, sy + ry), sz, spacing, scol)
    o = max(1, round(px_size / 12.0))
    o_col = (*OUTLINE_RGB, int(235 * col_a))
    for f, runs in groups:
        for dx, dy in _OUTLINE_DIRS:
            ox, oy = x + dx * o, y + dy * o
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (ox + rx, oy + ry), sz, spacing, o_col)
    for f, runs in groups:
        for b, rx, ry, sz in runs:
            draw_fn(f, b, (x + rx, y + ry), sz, spacing, col)
    return m.x, m.y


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


class TextButton:
    def __init__(self, label: str, on_click: Callable[[], None], size: float = 38, accent=config.RED_ACCENT,
                 accent2=config.CYAN_ACCENT, enabled: bool = True, hint: str = "",
                 click_sfx: str = "menu_boom") -> None:
        self.label = label
        self.on_click = on_click
        self.size = size
        self.accent = accent
        self.accent2 = accent2
        self.enabled = enabled
        self.hint = hint
        self.click_sfx = click_sfx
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
        btn_font = rl.get_font_default()
        lbl = self._display_label()
        bsc = button_scale()
        s = self.size * bsc
        m = measure(btn_font, lbl, s, 3)
        pad = 14 * bsc
        self.rect = rl.Rectangle(self.cx - m.x / 2 - pad, self.cy - m.y / 2 - pad * 0.5, m.x + pad * 2, m.y + pad)
        was = self.hovered
        self.hovered = self.enabled and rl.check_collision_point_rec(mouse, self.rect)
        if self.hovered and not was:
            _ui_sfx("ui_hover")                       # (31) soft blip when the mouse arrives
        active = self.hovered or (self.focused and self.enabled)
        self.scale = damp(self.scale, 1.10 if active else 1.0, 16.0, dt)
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

    def draw(self, font, draw_hint: bool = True, alpha: float = 1.0) -> None:
        if alpha <= 0.001:
            return
        btn_font = rl.get_font_default()
        lbl = self._display_label()
        bsc = button_scale()
        s = self.size * bsc * self.scale
        m, snap, _, groups = _layout_runs(btn_font, lbl, s, 3)
        x, y = self.cx - m.x / 2, self.cy - m.y / 2
        if snap:
            x, y = round(x), round(y)
        if not self.enabled:
            col = _ctup(config.TEXT_FAINT, alpha)
        else:
            base = config.TEXT
            col = _ctup((base[0] + (255 - base[0]) * self.glow, base[1] + (240 - base[1]) * self.glow * 0.5,
                         base[2] + (230 - base[2]) * self.glow * 0.5), alpha)
        draw_fn = _DrawTextEx
        if self.glow > 0.02:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            ar, ag, ab = int(self.accent[0]), int(self.accent[1]), int(self.accent[2])
            for f, runs in groups:
                for ox, oy, a in _BTN_GLOW_OFFSETS:
                    ga = int(max(0.0, min(1.0, a * self.glow * alpha)) * 255)
                    gcol = (ar, ag, ab, ga)
                    gx, gy = x + ox, y + oy
                    for b, rx, ry, sz in runs:
                        draw_fn(f, b, (gx + rx, gy + ry), sz, 3, gcol)
            _C.EndBlendMode()
        sx, sy = x + 2, y + 3
        scol = (0, 0, 0, int(160 * alpha))
        for f, runs in groups:
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (sx + rx, sy + ry), sz, 3, scol)
        for f, runs in groups:
            for b, rx, ry, sz in runs:
                draw_fn(f, b, (x + rx, y + ry), sz, 3, col)
        glow_line(self.cx, y + m.y + 6 * bsc, (m.x + 30) * (0.25 + 0.75 * self.glow), self.accent, self.accent2,
                  (0.25 + 0.75 * self.glow if self.enabled else 0.0) * alpha)
        if draw_hint and self.hint and self.glow > 0.05:
            hs = 10 * bsc
            text(font, self.hint, self.cx, y + m.y + 12 * bsc, hs, C(config.TEXT_DIM, self.glow * alpha), align="center")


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
                 placeholder: str = "") -> None:
        self.label = label
        self.value = value
        self.max_len = max_len
        self.allowed = allowed
        self.placeholder = placeholder
        self.active = False
        self.rect = rl.Rectangle(0, 0, 0, 0)
        self.blink = 0.0
        self.glow = 0.0
        self.on_submit: Optional[Callable[[str], None]] = None

    def update(self, dt: float, mouse, clicked: bool) -> None:
        self.blink += dt
        if clicked:
            self.active = rl.check_collision_point_rec(mouse, self.rect)
        self.glow = damp(self.glow, 1.0 if self.active else 0.0, 12.0, dt)
        if not self.active:
            return
        ch = rl.get_char_pressed()
        while ch > 0:
            c = chr(ch)
            if len(self.value) < self.max_len and c.isprintable() and (self.allowed is None or c in self.allowed):
                self.value += c
            ch = rl.get_char_pressed()
        if rl.is_key_pressed(rl.KEY_BACKSPACE) or rl.is_key_pressed_repeat(rl.KEY_BACKSPACE):
            self.value = self.value[:-1]
        ctrl = rl.is_key_down(rl.KEY_LEFT_CONTROL) or rl.is_key_down(rl.KEY_RIGHT_CONTROL)
        if ctrl and rl.is_key_pressed(rl.KEY_V):
            clip = rl.get_clipboard_text() or ""
            for c in clip.strip():
                if len(self.value) < self.max_len and c.isprintable() and (self.allowed is None or c in self.allowed):
                    self.value += c
        if rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER):
            self.active = False
            if self.on_submit:
                self.on_submit(self.value)

    def draw(self, font, x: float, y: float, width: float, label_size: Optional[float] = None,
             value_size: Optional[float] = None) -> None:
        sc = ui_scale()
        ls_base = 11 * sc if label_size is None else label_size
        ls = ls_base
        vs = 16 * sc if value_size is None else value_size
        lbl = self.label.upper()
        lbl_sp = 2.0
        if measure(font, lbl, ls, lbl_sp).x > width:
            lbl_sp = 1.0
            ls = fit_size(font, lbl, ls, width, lbl_sp)
            if measure(font, lbl, ls, lbl_sp).x > width:
                lbl = ellipsize(font, lbl, ls, width, lbl_sp)
        text(font, lbl, x, y, ls, C(config.TEXT_DIM), spacing=lbl_sp)
        vy = y + ls_base + 6 * sc
        shown = self.value or self.placeholder
        col = C(config.TEXT) if self.value else C(config.TEXT_FAINT)
        vs = fit_size(font, shown, vs, width, 1.0)
        if measure(font, shown, vs, 1.0).x > width:
            shown = ellipsize(font, shown, vs, width, 1.0, keep_tail=bool(self.value and self.active))
        w, h = text(font, shown, x, vy, vs, col, spacing=1)
        self.rect = rl.Rectangle(x - 6, y - 4, width + 12, ls_base + (16 * sc if value_size is None else value_size) + 18 * sc)
        if self.active and int(self.blink * 2) % 2 == 0:
            cx = min(x + width - 2, x + (w if self.value else 0) + 3)
            rl.draw_rectangle(int(cx), int(vy + 2), max(2, int(2 * sc)), int(vs), C(config.CYAN_ACCENT))
        line_y = vy + (16 * sc if value_size is None else value_size) + 6 * sc
        rl.draw_rectangle(int(x), int(line_y), int(width), 1, C(config.TEXT_FAINT, 0.6))
        glow_line(x + width / 2, line_y, width * (0.3 + 0.7 * self.glow), config.RED_ACCENT, config.CYAN_ACCENT,
                  0.2 + 0.8 * self.glow)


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
# Shared page layout + text helpers (start lobby / join lobby / settings)
# ---------------------------------------------------------------------------

def page_columns(w: float, sc: float) -> tuple[float, float, float, float]:
    """(left_x, right_x, left_w, right_w): the two-column frame shared by the join lobby,
    start lobby and settings pages so every page sits the same distance from the window edge."""
    col_gap = 40 * sc
    lw = 540 * sc
    rw = 440 * sc
    total = lw + rw + col_gap
    avail = max(240.0, w - 32.0)
    if total > avail:
        k = avail / total
        lw *= k
        rw *= k
        col_gap *= k
        left = 16.0
        right = left + lw + col_gap
    elif w < total + 40:
        left = max(16.0, (w - total) / 2)
        right = left + lw + col_gap
    else:
        left = w / 2 - 540 * sc
        right = w / 2 + 80 * sc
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


class Selector:
    """'<  current item  >' option picker in the UI font.

    '<' / '>' step to the previous / next option; clicking the item itself is the same as '>'.
    """

    def __init__(self, on_step: Callable[[int], None], options: list[str]) -> None:
        self.on_step = on_step
        self.options = options
        self.value = options[0] if options else ""
        self.color = config.CYAN_ACCENT
        self.size = 24.0
        self.hover = [0.0, 0.0, 0.0]        # glow per part: prev / value / next
        self.rects = [rl.Rectangle(0, 0, 0, 0) for _ in range(3)]
        self.box = (0.0, 0.0, 0.0, 0.0)
        self.hovered = False
        self.disabled = False               # greyed out: no hover glow, clicks ignored
        self._geom = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def layout(self, font, x: float, y: float, width: float, size: float, align: str = "left") -> None:
        sp = 1.0
        s = size
        while True:
            arrow = measure(font, "<", s, sp).x
            gap = s * 0.9
            val_w = max([measure(font, o, s, sp).x for o in self.options] + [measure(font, self.value, s, sp).x])
            total = 2 * (arrow + gap) + val_w
            if total <= width or s <= 10:
                break
            s -= 1.0
        self.size = s
        bx = x if align == "left" else x + (width - total) / 2
        h = s + 14
        top = y - 7
        self._geom = (bx, y, arrow, gap, val_w, total)
        self.rects[0] = rl.Rectangle(bx - 8, top, arrow + gap + 8, h)
        self.rects[1] = rl.Rectangle(bx + arrow + gap, top, val_w, h)
        self.rects[2] = rl.Rectangle(bx + total - arrow - gap, top, arrow + gap + 8, h)
        self.box = (bx, y, total, s)

    def update(self, dt: float, mouse, clicked: bool) -> None:
        was = self.hovered
        self.hovered = False
        for i in range(3):
            hot = rl.check_collision_point_rec(mouse, self.rects[i])
            self.hovered = self.hovered or hot
            if self.disabled:
                self.hover[i] = damp(self.hover[i], 0.0, 14.0, dt)
                continue
            self.hover[i] = damp(self.hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                _ui_sfx("ui_click")
                self.on_step(-1 if i == 0 else 1)
        if self.hovered and not was and not self.disabled:
            _ui_sfx("ui_hover")

    def draw(self, font) -> None:
        bx, y, arrow, gap, val_w, total = self._geom
        s = self.size
        any_hot = max(self.hover)
        if self.disabled:
            dim = C(config.TEXT_DIM, 0.35)
            for ch, ax in (("<", bx), (">", bx + total - arrow)):
                text(font, ch, ax, y, s, dim, spacing=1)
            text(font, self.value, bx + arrow + gap + val_w / 2, y, s, dim, spacing=1, align="center")
            return
        for i, (ch, ax) in enumerate((("<", bx), (">", bx + total - arrow))):
            g = self.hover[0 if i == 0 else 2]
            col = C(config.TEXT_DIM) if g < 0.02 else C(config.GOLD, 0.55 + 0.45 * g)
            text(font, ch, ax, y, s, col, spacing=1)
        g = self.hover[1]
        base = self.color
        col = C((base[0] + (255 - base[0]) * g * 0.5, base[1] + (240 - base[1]) * g * 0.5,
                 base[2] + (230 - base[2]) * g * 0.5))
        text(font, self.value, bx + arrow + gap + val_w / 2, y, s, col, spacing=1, align="center")
        if any_hot > 0.02:
            glow_line(bx + total / 2, y + s + 9, total * (0.25 + 0.75 * any_hot), self.color, config.TEXT_DIM,
                      0.25 + 0.75 * any_hot)
