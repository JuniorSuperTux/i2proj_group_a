"""XIANQI: CHAOS title: massive bold serif, emissive golden-red gradient fill
with multi-drop shadows and a slow shimmer sweep (CLAUDE.md Section 2.1)."""

from __future__ import annotations

import math

import pyray as rl

from .widgets import measure, ui_scale

TITLE = "XIANQI: CHAOS"
GOLD_TOP = (1.0, 0.86, 0.45)
RED_BOTTOM = (1.0, 0.46, 0.10)        # orange, like the Red pieces


def draw_title(assets, font=None, cx: float = 0.0, cy: float = 0.0, t: float = 0.0, size: float = 96.0,
               text: str = TITLE, align: str = "center") -> float:
    font = font or rl.get_font_default()
    w = float(rl.get_screen_width())
    h = float(rl.get_screen_height())
    base_s = size * ui_scale() * 1.25  # restore chunky retro scale
    aspect = w / max(1.0, h)

    if aspect < 1.6 and size >= 80.0 and align == "center":
        m_test = measure(font, text, 100.0, 100.0 * 0.06)
        ratio = (m_test.x / 100.0) if m_test.x > 0 else 7.12
        target_w = w * 0.85 * (size / 96.0)
        w_driven_s = target_w / ratio
        h_cap = h * 0.18 * 1.25 * (size / 96.0)
        target_s = min(w_driven_s, h_cap)
        t_blend = max(0.0, min(1.0, (1.6 - aspect) / 0.8))
        s = max(base_s, base_s + (target_s - base_s) * t_blend)
    else:
        s = base_s

    spacing = s * 0.06
    m = measure(font, text, s, spacing)
    if align == "left":
        max_w = max(120.0, w - cx - 24.0)
        if m.x > max_w and m.x > 0:
            s *= max_w / m.x
            spacing = s * 0.06
            m = measure(font, text, s, spacing)
        x, y = cx, cy
    elif align == "right":
        max_w = max(120.0, cx - 24.0)
        if m.x > max_w and m.x > 0:
            s *= max_w / m.x
            spacing = s * 0.06
            m = measure(font, text, s, spacing)
        x, y = cx - m.x, cy
    else:
        max_w = max(120.0, w - 32.0)
        if m.x > max_w and m.x > 0:
            s *= max_w / m.x
            spacing = s * 0.06
            m = measure(font, text, s, spacing)
        x, y = cx - m.x / 2, cy - m.y / 2

    # Multi-drop shadows (carved lacquer bronze -> obsidian), offset down-right.
    for off, col in ((8, (0, 0, 0, 165)), (5, (64, 24, 6, 200)), (2, (138, 62, 16, 215))):
        rl.draw_text_ex(font, text, rl.Vector2(x + off * 0.6, y + off), s, spacing, rl.Color(*col))

    # Emissive bloom halo.
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    pulse = 0.85 + 0.15 * math.sin(t * 1.3)
    for r, a in ((5, 0.065), (12, 0.04), (22, 0.02)):
        for ang in range(0, 360, 30):
            ox, oy = math.cos(math.radians(ang)) * r, math.sin(math.radians(ang)) * r
            rl.draw_text_ex(font, text, rl.Vector2(x + ox, y + oy), s, spacing,
                            rl.Color(255, 130 + int(50 * (ang % 90) / 90), 48, int(255 * a * pulse)))
    rl.end_blend_mode()

    # Gradient fill via shader (framebuffer-space rect so it works on HiDPI).
    sx = rl.get_render_width() / max(1, rl.get_screen_width())
    sy = rl.get_render_height() / max(1, rl.get_screen_height())
    g = getattr(assets, "gradient", None)
    if g is not None and getattr(g, "valid", False):
        g.set_vec("u_colTop", GOLD_TOP)
        g.set_vec("u_colBottom", RED_BOTTOM)
        g.set_vec("u_rect", (x * sx, (y + m.y * 0.12) * sy, (x + m.x) * sx, (y + m.y * 0.9) * sy))
        g.set_float("u_screenH", float(rl.get_render_height()))
        g.set_float("u_time", t)
        rl.begin_shader_mode(g.shader)
        rl.draw_text_ex(font, text, rl.Vector2(x, y), s, spacing, rl.WHITE)
        rl.end_shader_mode()
    else:
        rl.draw_text_ex(font, text, rl.Vector2(x, y), s, spacing, rl.Color(255, 200, 100, 255))
    return m.y
