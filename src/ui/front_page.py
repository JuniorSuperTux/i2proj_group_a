"""
Front Page (Title Screen) for XIANQI: CHAOS.

Complies with user layout requirements:
  |XIANQI: CHAOS|  <-- Big title with dynamic chromatic void glow
  |CREATE LOBBY|  |JOIN LOBBY|  <-- Big primary buttons
         |Rules & Tutorial|     <-- Centered small button below
  |⚔ SOLO PRACTICE (DEBUG)|     <-- Direct single-player board access for debugging
"""

import math
from typing import Optional, Tuple
import pyray as pr

from src.ui import ScreenState
from src.ui.draw_utils import (
    draw_glass_panel, draw_neon_button, is_hovered, draw_section_line,
    CRIMSON, CYAN, VIOLET, GOLD, NEON_GREEN, TEXT_WHITE, TEXT_MUTED,
)
from src.ui.font_loader import draw_text_clean, measure_text_dim
from src.ui.void_background import VoidBackground


def _title_colour(t: float) -> pr.Color:
    """Crimson → Violet → Cyan cycling chromatic glow for title."""
    phase = (math.sin(t * 0.7) + 1.0) * 0.5
    if phase < 0.5:
        p = phase * 2.0
        return pr.Color(
            int(255 + (165 - 255) * p),
            int(42  + (55  - 42)  * p),
            int(75  + (255 - 75)  * p),
            255
        )
    else:
        p = (phase - 0.5) * 2.0
        return pr.Color(
            int(165 + (0   - 165) * p),
            int(55  + (229 - 55)  * p),
            int(255 + (255 - 255) * p),
            255
        )


class FrontPage:
    """Title and main navigation screen."""

    def __init__(self, screen_w: int, screen_h: int, void_bg: VoidBackground,
                 font: Optional[pr.Font] = None):
        self.sw = screen_w
        self.sh = screen_h
        self.void_bg = void_bg
        self.font = font
        self.time = 0.0

    def update(self, dt: float) -> None:
        self.time += dt
        self.void_bg.update(dt)

    def draw(self) -> Optional[ScreenState]:
        sw, sh, t = self.sw, self.sh, self.time

        # Background void
        self.void_bg.draw(self.font)

        # Main glass container panel
        panel_w = min(620, sw - 40)
        panel_h = 430
        panel_x = (sw - panel_w) // 2
        panel_y = (sh - panel_h) // 2
        draw_glass_panel(panel_x, panel_y, panel_w, panel_h)

        # ── 1. Big Big Title (XIANQI: CHAOS) ──────────────────────────────────
        tc = _title_colour(t)
        big_label = "XIANQI"
        sub_label = "C H A O S"
        big_fs = 54.0
        sub_fs = 20.0

        title_y = panel_y + 26
        big_w, big_h = measure_text_dim(self.font, big_label, big_fs, spacing=2.0)
        title_x = sw * 0.5 - big_w * 0.5

        # Emissive multi-layer glow behind title
        pulse_glow = 0.5 + 0.5 * math.sin(t * 3.0)
        glow_radius = int(4 * pulse_glow)
        for off in range(glow_radius, 0, -1):
            gc = pr.Color(tc.r // 5, tc.g // 5, tc.b // 5, 80 // off)
            draw_text_clean(self.font, big_label, title_x + off, title_y + off, big_fs, gc, shadow=False, spacing=2.0)
            draw_text_clean(self.font, big_label, title_x - off, title_y - off, big_fs, gc, shadow=False, spacing=2.0)

        # Primary title text
        draw_text_clean(self.font, big_label, title_x, title_y, big_fs, tc, shadow=True, spacing=2.0)

        # Neon divider line
        sep_y = title_y + int(big_h) + 6
        draw_section_line(panel_x + 36, sep_y, panel_w - 72, tc)

        # Subtitle "C H A O S"
        sub_w, _ = measure_text_dim(self.font, sub_label, sub_fs, spacing=4.0)
        sub_x = sw * 0.5 - sub_w * 0.5
        draw_text_clean(self.font, sub_label, sub_x, sep_y + 8, sub_fs, pr.Color(tc.r, tc.g, tc.b, 230), shadow=True, spacing=4.0)

        # ── 2. Primary Buttons Row (|CREATE LOBBY|  |JOIN LOBBY|) ─────────────
        btn_y1 = panel_y + 155
        btn_w1 = 235
        btn_h1 = 58
        gap1 = 26

        left_x1 = (sw - (btn_w1 * 2 + gap1)) // 2
        right_x1 = left_x1 + btn_w1 + gap1

        # CREATE LOBBY button
        hov_create = is_hovered(left_x1, btn_y1, btn_w1, btn_h1)
        draw_neon_button(left_x1, btn_y1, btn_w1, btn_h1, "CREATE LOBBY", 20, CRIMSON, hov_create, self.font)

        # JOIN LOBBY button
        hov_join = is_hovered(right_x1, btn_y1, btn_w1, btn_h1)
        draw_neon_button(right_x1, btn_y1, btn_w1, btn_h1, "JOIN LOBBY", 20, CYAN, hov_join, self.font)

        # ── 3. Centered Small Button (|Rules & Tutorial|) ──────────────────────
        btn_y2 = btn_y1 + btn_h1 + 16
        btn_w2 = 220
        btn_h2 = 40
        btn_x2 = (sw - btn_w2) // 2

        hov_rules = is_hovered(btn_x2, btn_y2, btn_w2, btn_h2)
        draw_neon_button(btn_x2, btn_y2, btn_w2, btn_h2, "Rules & Tutorial", 16, VIOLET, hov_rules, self.font)

        # ── 4. Solo / Practice Debug Button ────────────────────────────────────
        btn_y3 = btn_y2 + btn_h2 + 14
        btn_w3 = 260
        btn_h3 = 40
        btn_x3 = (sw - btn_w3) // 2

        hov_solo = is_hovered(btn_x3, btn_y3, btn_w3, btn_h3)
        draw_neon_button(btn_x3, btn_y3, btn_w3, btn_h3, "⚔ SOLO PRACTICE (DEBUG)", 15, GOLD, hov_solo, self.font)

        # Hotkey hint inside panel
        hint_str = "Quick Start: [F1] Solo Debug  •  [1] Host  •  [2] Join"
        hw, _ = measure_text_dim(self.font, hint_str, 13.0)
        draw_text_clean(self.font, hint_str, (sw - hw) * 0.5, panel_y + panel_h - 28, 13.0, TEXT_MUTED, shadow=True)

        # ── 5. Input Handling ──────────────────────────────────────────────────
        if (hov_create and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_ONE):
            return ScreenState.START_LOBBY

        if (hov_join and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_TWO):
            return ScreenState.JOIN_LOBBY

        if hov_rules and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
            return ScreenState.RULES

        if (hov_solo and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_F1) or pr.is_key_pressed(pr.KEY_B):
            return ScreenState.BOARD_PHASE

        # Footer version
        ver = "XIANQI: CHAOS  •  v0.1.0-alpha"
        draw_text_clean(self.font, ver, sw - 230, sh - 22, 12.0, pr.Color(70, 85, 115, 200), shadow=False)

        return None
