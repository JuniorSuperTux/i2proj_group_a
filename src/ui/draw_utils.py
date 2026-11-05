"""
Shared UI drawing helpers for XIANQI: CHAOS.
Provides reusable draw calls for the dark-glass aesthetic: panels, neon buttons,
section headers, and HP bars with high-legibility typography.
"""

import math
from typing import Optional
import pyray as pr
from src.ui.font_loader import draw_text_clean, measure_text_dim


# ─── Colour palette (also referenced from config, duplicated as pr.Color objs) ──

OBSIDIAN        = pr.Color(4,   4,   6,   255)
MIDNIGHT_GLASS  = pr.Color(8,   8,   14,  245)   # High-opacity backing for text readability
BORDER_DIM      = pr.Color(35,  40,  60,  255)
BORDER_BRIGHT   = pr.Color(60,  75,  115, 255)
CRIMSON         = pr.Color(255, 42,  75,  255)
CYAN            = pr.Color(0,   229, 255, 255)
VIOLET          = pr.Color(165, 55,  255, 255)
TEXT_WHITE      = pr.Color(245, 248, 255, 255)   # Crisp readable white
TEXT_MUTED      = pr.Color(140, 155, 180, 255)   # Readable secondary text
NEON_GREEN      = pr.Color(0,   255, 128, 255)
GOLD            = pr.Color(255, 215, 60,  255)
TRANSPARENT     = pr.Color(0,   0,   0,   0)


def draw_glass_panel(x: int, y: int, w: int, h: int, corner_r: int = 6) -> None:
    """Draws a translucent midnight-glass panel with a crisp neon border and solid dark backing."""
    # Undercoat to prevent distracting background particle bleed-through
    pr.draw_rectangle(x, y, w, h, pr.Color(6, 6, 10, 250))
    # Border
    pr.draw_rectangle_lines_ex(pr.Rectangle(x, y, w, h), 1, BORDER_BRIGHT)


def draw_neon_button(
    x: int, y: int, w: int, h: int,
    label: str, font_size: int,
    accent: pr.Color,
    hovered: bool,
    font: Optional[pr.Font] = None,
) -> None:
    """
    Draws a neon-bordered button in the dark-void aesthetic.
    High-contrast typography with crisp drop shadow.
    """
    if hovered:
        fill = pr.Color(min(accent.r // 3, 70), min(accent.g // 3, 70), min(accent.b // 3, 70), 240)
        border = pr.Color(accent.r, accent.g, accent.b, 255)
        text_color = pr.Color(255, 255, 255, 255)
    else:
        fill = pr.Color(accent.r // 8 + 6, accent.g // 8 + 6, accent.b // 8 + 10, 230)
        border = pr.Color(accent.r, accent.g, accent.b, 180)
        text_color = TEXT_WHITE

    pr.draw_rectangle(x, y, w, h, fill)
    pr.draw_rectangle_lines_ex(pr.Rectangle(x, y, w, h), 2 if hovered else 1, border)

    # Hover inner glow
    if hovered:
        pr.draw_rectangle(x + 1, y + 1, w - 2, h - 2,
                          pr.Color(accent.r, accent.g, accent.b, 30))

    # Centered label
    tw, th = measure_text_dim(font, label, float(font_size))
    tx = x + (w - tw) * 0.5
    ty = y + (h - th) * 0.5
    draw_text_clean(font, label, tx, ty, float(font_size), text_color, shadow=True)


def is_hovered(x: int, y: int, w: int, h: int) -> bool:
    mp = pr.get_mouse_position()
    return x <= mp.x < x + w and y <= mp.y < y + h


def draw_section_line(x: int, y: int, w: int, accent: pr.Color) -> None:
    """Horizontal neon rule."""
    pr.draw_rectangle(x, y, w, 1, pr.Color(accent.r, accent.g, accent.b, 60))
    pr.draw_rectangle(x, y, max(40, w // 3), 1, accent)


def draw_hp_bar(
    x: int, y: int, w: int, h: int,
    current_hp: float, max_hp: float,
    accent: pr.Color, label: str = "",
    font_size: int = 16,
    font: Optional[pr.Font] = None,
) -> None:
    """Renders a team HP bar matching the HUD spec in Section 8."""
    ratio = max(0.0, min(1.0, current_hp / max_hp))
    pr.draw_rectangle(x, y, w, h, pr.Color(8, 8, 14, 230))
    # Filled portion
    fill_w = int(w * ratio)
    if fill_w > 0:
        pr.draw_rectangle(x, y, fill_w, h, pr.Color(accent.r, accent.g, accent.b, 200))
    pr.draw_rectangle_lines_ex(pr.Rectangle(x, y, w, h), 1, accent)

    if label:
        txt = f"{label}  {int(current_hp)}/{int(max_hp)}"
        tw, th = measure_text_dim(font, txt, float(font_size))
        tx = x + (w - tw) * 0.5
        ty = y + (h - th) * 0.5
        draw_text_clean(font, txt, tx, ty, float(font_size), TEXT_WHITE, shadow=True)
