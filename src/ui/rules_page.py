"""
Rules & Tutorial page for XIANQI: CHAOS.
Four-tab interface covering:
  Tab 0: Board Movement
  Tab 1: Queen Promotion
  Tab 2: Air Hover Mechanics
  Tab 3: Flying General Duel
"""

from typing import Optional
import pyray as pr
from src.ui import ScreenState
from src.ui.draw_utils import (
    draw_glass_panel, draw_neon_button, draw_section_line, is_hovered,
    CRIMSON, CYAN, VIOLET, TEXT_WHITE, TEXT_MUTED, BORDER_BRIGHT, GOLD,
)
from src.ui.font_loader import draw_text_clean, measure_text_dim
from src.ui.void_background import VoidBackground


_TABS = ["Board Movement", "Queen Promotion", "Air Hover", "Flying General"]

_CONTENT = [
    # Tab 0 – Board Movement
    [
        ("帥 / 將  General",    "1 step orthogonal inside Palace. Clear LOS triggers Flying General Duel."),
        ("仕 / 士  Advisor",    "1 step diagonal — unbounded across the full board (custom rule)."),
        ("相 / 象  Elephant",   "2-step diagonal; eye-block still enforced. Crosses River freely."),
        ("俥 / 車  Chariot",    "Unlimited orthogonal steps across grid."),
        ("傌 / 馬  Horse",      "1 orthogonal + 1 diagonal. Adjacent block hobbles the leg (拐馬腳)."),
        ("炮 / 包  Cannon",     "Orthogonal move; needs exactly 1 screen piece to capture."),
        ("兵 / 卒  Soldier",    "1 step forward; gains lateral steps past River. Promotes to Queen at baseline."),
    ],
    # Tab 1 – Queen Promotion
    [
        ("Baseline Transformation", "When a Soldier (兵/卒) reaches the enemy baseline row, it permanently"
                                    " transforms into a Queen (后)."),
        ("Western Queen Moveset",   "The Queen moves unlimited steps in any direction (orthogonal + diagonal),"
                                    " dominating board board control."),
        ("Fighter Archetype",       "In Arena Combat, the Queen becomes the Flame Duelist, wielding"
                                    " Dragon's Breath waves and Infernal Awakening."),
    ],
    # Tab 2 – Air Hover
    [
        ("Gravity Scaling",     "Ground gravity: g = 9.81 m/s²  |  Air-stall gravity: g_air = 1.47 m/s² (15%)."),
        ("Air-Stall Vector",    "v_stall = (0, 0.2, 0) — hitting airborne enemies suspends them in air."),
        ("Hover Window (τ)",    "Each piece has a distinct air hang-time limit (e.g. Cannon: 3.0s, Horse: 2.5s)."),
        ("Hover Extension (Δτ)","Aerial basic and special attacks extend hover time without resetting jumps."),
        ("Defender Win (180s)", "If the defending piece survives 180s (3 minutes), the attacker is shattered!"),
        ("Jade Orbs (+35 HP)",  "Spawns every 45s at arena coordinates. Contact restores +35 HP."),
    ],
    # Tab 3 – Flying General Duel
    [
        ("Line-of-Sight (LOS)", "When Generals share a column with no intervening pieces, Flying Duel is primed."),
        ("Red Holographic Ring","Target enemy General is encircled by a pulsing animated GLSL shader ring."),
        ("Initiating the Duel", "Active player clicks or drags their General across the entire column onto the enemy."),
        ("Execution Stakes",    "Forces an immediate 3D General Arena Duel. Winning captures the enemy General!"),
    ],
]


class RulesPage:

    def __init__(self, sw: int, sh: int, void_bg: VoidBackground,
                 font: Optional[pr.Font] = None):
        self.sw, self.sh = sw, sh
        self.void_bg = void_bg
        self.font = font
        self.time = 0.0
        self.active_tab = 0

    def update(self, dt: float) -> None:
        self.time += dt
        self.void_bg.update(dt)

    def draw(self) -> Optional[ScreenState]:
        sw, sh = self.sw, self.sh
        self.void_bg.draw(self.font)

        panel_w = min(780, sw - 40)
        panel_h = min(560, sh - 40)
        px = (sw - panel_w) // 2
        py = (sh - panel_h) // 2
        draw_glass_panel(px, py, panel_w, panel_h)

        # Title
        lbl = "RULES & TUTORIAL"
        draw_text_clean(self.font, lbl, px + 30, py + 20, 26.0, VIOLET, shadow=True)
        draw_section_line(px + 30, py + 56, panel_w - 60, VIOLET)

        # Tab bar
        tab_y = py + 68
        tab_h = 36
        tab_w = (panel_w - 60) // len(_TABS)
        accents = [CRIMSON, GOLD, CYAN, VIOLET]

        for i, tab_label in enumerate(_TABS):
            tx = px + 30 + i * tab_w
            is_active = (i == self.active_tab)
            accent = accents[i % len(accents)]
            hov = is_hovered(tx, tab_y, tab_w - 6, tab_h)

            if is_active:
                pr.draw_rectangle(tx, tab_y, tab_w - 6, tab_h, pr.Color(accent.r // 4, accent.g // 4, accent.b // 4, 230))
                pr.draw_rectangle_lines_ex(pr.Rectangle(tx, tab_y, tab_w - 6, tab_h), 2, accent)
                draw_text_clean(self.font, tab_label, tx + 14, tab_y + 9, 14.0, accent)
            else:
                draw_neon_button(tx, tab_y, tab_w - 6, tab_h, tab_label, 14, accent, hov, self.font)

            if hov and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
                self.active_tab = i

        # Content area
        content_y = tab_y + tab_h + 14
        content_h = panel_h - (content_y - py) - 64
        pr.draw_rectangle(px + 30, content_y, panel_w - 60, content_h, pr.Color(10, 12, 18, 240))
        pr.draw_rectangle_lines_ex(pr.Rectangle(px + 30, content_y, panel_w - 60, content_h), 1, pr.Color(45, 55, 80, 200))

        rows = _CONTENT[self.active_tab]
        row_h = 46
        accent = accents[self.active_tab % len(accents)]

        for i, (term, desc) in enumerate(rows):
            ry = content_y + 12 + i * row_h
            if ry + row_h > content_y + content_h:
                break

            # Term in accent color with shadow
            draw_text_clean(self.font, term, px + 44, ry, 16.0, accent, shadow=True)
            # Description in clean readable white/muted
            draw_text_clean(self.font, desc, px + 44, ry + 20, 14.0, TEXT_WHITE, shadow=True)

        # Back button
        bx = px + 30
        by = py + panel_h - 52
        bw = panel_w - 60
        bh = 40
        hov_back = is_hovered(bx, by, bw, bh)
        draw_neon_button(bx, by, bw, bh, "← BACK TO MENU", 16, VIOLET, hov_back, self.font)

        if (hov_back and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_ESCAPE):
            return ScreenState.FRONT_PAGE

        return None
