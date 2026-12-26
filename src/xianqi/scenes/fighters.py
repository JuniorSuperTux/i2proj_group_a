"""FIGHTERS screen — Two-page sliding fighter dossier per piece.

Page 1 (Profile):
  - Left 8-fighter roster rail (Chinese + icon medallions) & BACK button
  - Center open Genshin-style seamless 3D character showcase (overhead lighting,
    transparent shadow-catcher ground, drag-to-orbit, REPLAY fading in only after
    Anim_Intro finishes, RED/BLACK toggle) with 2x2 stats panel neatly below
  - Right full-height panel dedicated entirely to CHAOS / STANDARD movement boards
    (CHAOS ONLY for Dragon)
  - Right-edge animated arrow button (>>) sliding smoothly to Page 2

Page 2 (Combat Skills):
  - Left-edge animated arrow button (<<) sliding smoothly back to Page 1
  - Top fighter banner (name, Chinese + icon medallions, weapon, BACK button)
  - Three simultaneous live 3D attack lanes ([LMB] BASIC | [E] SPECIAL | [Q] ULTIMATE)
    running side-by-side with dummy HP gauges, damage pops, metrics, and descriptions
"""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl

from .. import config
from ..battle import data
from ..combat.fighter import State
from ..core.inputs import DEFAULT_INPUTS
from ..core.tween import damp
from ..game import Board, Kind, Piece, Side, rules as game_rules
from ..game.kits import KITS
from ..game.pieces import GLYPHS, NAMES
from ..render.characters import CombatAssets
from ..ui.miniboard import board_height, draw_mini_board
from ..ui.skill_showcase import SHOWCASE_META, CharacterProfileShowcase, ShowcaseManager
from ..ui.widgets import (
    get_display_font,
    INLAY_BRASS,
    SUBMENU_TAB_FONT_SIZE,
    C,
    TextButton,
    _ui_sfx,
    blit_preview_rt,
    bold_glow_text,
    draw_aero_panel,
    draw_piece_disc_badge,
    draw_submenu_sidebar_frame,
    ellipsize,
    fit_size,
    glow_line,
    glow_text,
    layout_submenu_back_button,
    measure,
    panel_roundness,
    submenu_frame_layout,
    submenu_sidebar_tab_rects,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene

EMPTY = "9/9/9/9/9/9/9/9/9/9 r"

ROSTER: tuple[Kind, ...] = (
    Kind.GENERAL,
    Kind.ADVISOR,
    Kind.ELEPHANT,
    Kind.HORSE,
    Kind.CHARIOT,
    Kind.CANNON,
    Kind.SOLDIER,
    Kind.QUEEN,
)

SLOT_COLORS = (config.CYAN_ACCENT, config.GOLD, config.RED_ACCENT)
SLOT_ACTIONS = (
    ("combat_basic", "BASIC"),
    ("combat_special", "SPECIAL"),
    ("combat_ultimate", "ULTIMATE"),
)
SLIDE_DURATION = 0.40


def format_skill_keybinds(raw: str, binds) -> str:
    """Substitute default LMB / E / Q key mentions inside skill descriptions with active keybinds."""
    import re

    out = re.sub(r"\bLMB\b", binds.label("combat_basic"), raw)
    return out


def slot_tag_for(index: int, binds) -> str:
    aid, role = SLOT_ACTIONS[index]
    return f"[{binds.label(aid)}] {role}"


def _board(*pieces) -> Board:
    b = Board.from_fen(EMPTY)
    for x, y, ch in pieces:
        b.set(x, y, Piece.from_fen(ch))
    return b


def _demo_board(kind: Kind, unrestricted: bool):
    if kind is Kind.GENERAL:
        if unrestricted:
            return _board((4, 4, "K"), (4, 9, "k"), (2, 7, "p")), (4, 4)
        return _board((4, 1, "K"), (4, 9, "k")), (4, 1)
    if kind is Kind.ADVISOR:
        if unrestricted:
            return _board((2, 5, "A"), (3, 6, "p")), (2, 5)
        return _board((4, 1, "A"), (3, 2, "p")), (4, 1)
    if kind is Kind.ELEPHANT:
        if unrestricted:
            return _board((4, 4, "B"), (5, 3, "P"), (2, 6, "n")), (4, 4)
        return _board((2, 0, "B"), (3, 1, "P")), (2, 0)
    if kind is Kind.HORSE:
        return _board((4, 5, "N"), (4, 6, "P"), (2, 6, "c")), (4, 5)
    if kind is Kind.CHARIOT:
        return _board((1, 3, "R"), (1, 7, "n"), (5, 3, "P")), (1, 3)
    if kind is Kind.CANNON:
        return _board((1, 2, "C"), (1, 6, "P"), (1, 9, "r"), (4, 2, "p"), (7, 2, "n")), (1, 2)
    if kind is Kind.SOLDIER:
        return _board((2, 3, "P"), (6, 6, "P"), (7, 6, "p")), (6, 6)
    return _board((4, 5, "Q"), (6, 7, "p"), (4, 8, "P")), (4, 5)


def compute_fighter_board_slot(
    right: rl.Rectangle,
    slot_top: float,
    slot_h: float,
    sc: float,
) -> tuple[rl.Rectangle, rl.Rectangle]:
    """Compute (vertical_label_rail_rect, mini_board_rect) placed side-by-side inside a Fighters board slot."""
    pad = 12.0 * sc
    rail_w = max(28.0, 34.0 * sc)
    rail_gap = max(8.0, 10.0 * sc)
    inner_w = max(80.0, right.width - pad * 2.0)
    max_bw = max(60.0, inner_w - rail_w - rail_gap)
    bw = min(max_bw, max(60.0, slot_h) / board_height(1.0))
    bh = board_height(bw)
    group_w = rail_w + rail_gap + bw
    gx = right.x + (right.width - group_w) * 0.5
    by = slot_top + max(0.0, (slot_h - bh) * 0.5)
    rail_rect = rl.Rectangle(gx, by, rail_w, bh)
    board_rect = rl.Rectangle(gx + rail_w + rail_gap, by, bw, bh)
    return rail_rect, board_rect


def _draw_vertical_board_rail(
    font: rl.Font,
    rail_rect: rl.Rectangle,
    label: str,
    col,
    sc: float,
) -> None:
    """Draw a sleek vertical CHAOS / STANDARD plaque alongside a mini-board."""
    rnd = panel_roundness(rail_rect, 8.0 * sc)
    rl.draw_rectangle_rounded(rail_rect, rnd, 8, C(col, 0.14))
    rl.draw_rectangle_rounded_lines_ex(rail_rect, rnd, 8, 1.3, C(col, 0.85))
    # Subtle glowing accent bar on left edge (matches Rules & Fighters active rail strips)
    bar_w = max(2.5, 3.0 * sc)
    bar_h = min(rail_rect.height - 16.0 * sc, max(24.0, rail_rect.height * 0.52))
    rl.draw_rectangle_rounded(
        rl.Rectangle(rail_rect.x + 2.5 * sc, rail_rect.y + (rail_rect.height - bar_h) * 0.5, bar_w, bar_h),
        1.0, 3, C(col, 0.90),
    )

    chars = list(label)
    if not chars:
        return
    inner_h = max(24.0, rail_rect.height - 20.0 * sc)
    max_step = inner_h / len(chars)
    fs = min(max(11.0, 16.5 * sc), max_step * 0.82, rail_rect.width * 0.62)
    step = min(fs * 1.24, max_step)
    total_h = (len(chars) - 1) * step + fs
    y0 = rail_rect.y + (rail_rect.height - total_h) * 0.5
    cx = rail_rect.x + rail_rect.width * 0.5 + 1.0 * sc
    for idx, ch in enumerate(chars):
        cy = y0 + idx * step
        if ch == " ":
            rl.draw_circle_v(rl.Vector2(cx, cy + fs * 0.5), max(2.0, 2.4 * sc), C(col, 0.78))
        else:
            cm = measure(font, ch, fs, 0.0)
            text(font, ch, cx, cy + (fs - cm.y) * 0.5, fs, C(col), spacing=0.0, shadow=True, align="center")


def _draw_overhead_light_halo(vp: rl.Rectangle, side: Side, t: float) -> None:
    """Soft Genshin-style atmospheric overhead spotlight glow behind the 3D fighter."""
    cx = vp.x + vp.width * 0.50
    top_y = vp.y + vp.height * 0.14
    mid_y = vp.y + vp.height * 0.44
    rad_top = min(vp.width * 0.56, vp.height * 0.50)
    rad_mid = min(vp.width * 0.62, vp.height * 0.56)
    pulse = 0.92 + 0.08 * math.sin(t * 1.4)
    team = config.RED_ACCENT if side is Side.RED else config.CYAN_ACCENT

    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    # Warm overhead key beam pool descending from top-center
    rl.draw_circle_gradient(
        rl.Vector2(cx, top_y), rad_top,
        C((255, 232, 185), 0.13 * pulse),
        C((255, 232, 185), 0.0),
    )
    # Subtle soft team-colored atmospheric aura around torso height
    rl.draw_circle_gradient(
        rl.Vector2(cx, mid_y), rad_mid,
        C(team, 0.095 * pulse),
        C(team, 0.0),
    )
    rl.end_blend_mode()


def _draw_edge_arrow(rect: rl.Rectangle, direction: int, hover: float, sc: float,
                     font: rl.Font, t: float, label: str = "") -> None:
    """Animated wood-glass edge arrow button with rhythmic gliding double-chevron wave."""
    pulse = 0.5 - 0.5 * math.cos(t * 3.8)
    accent = config.CYAN_ACCENT if hover > 0.25 else config.GOLD
    draw_aero_panel(
        rect,
        alpha=0.92,
        accent=accent,
        tint="aqua" if hover > 0.2 else "wood",
        radius_px=12.0 * sc,
        glow=min(1.0, 0.32 + 0.22 * pulse + 0.46 * hover),
    )

    # Subtle animated accent strip along the leading edge of the arrow plate
    strip_w = max(2.5, 3.2 * sc)
    strip_x = (rect.x + rect.width - strip_w - 2.0 * sc) if direction > 0 else (rect.x + 2.0 * sc)
    strip_h = rect.height * (0.42 + 0.14 * pulse + 0.16 * hover)
    strip_y = rect.y + (rect.height - strip_h) * 0.5
    rl.draw_rectangle_rounded(
        rl.Rectangle(strip_x, strip_y, strip_w, strip_h),
        1.0, 4, C(accent, 0.45 + 0.45 * max(pulse, hover)),
    )

    # Rhythmic forward-gliding chevron + cascading trailing wave chevron
    glide = (pulse ** 1.35) * (4.6 * sc) + hover * (3.2 * sc)
    base_cx = rect.x + rect.width * 0.5
    cy = rect.y + rect.height * (0.44 if label else 0.50)
    aw = min(rect.width * 0.27, 12.0 * sc)
    ah = min(rect.height * 0.14, 21.0 * sc)
    thick = max(2.6, 3.6 * sc)

    # 1. Cascading motion-wave chevron sweeping outward in `direction`
    wave_p = (t * 1.20) % 1.0
    wave_a = math.sin(wave_p * math.pi) * (0.58 + 0.32 * hover)
    wave_shift = direction * ((-8.5 + wave_p * 17.5) * sc)
    wcx = base_cx + wave_shift
    w_tip = rl.Vector2(wcx + direction * aw * 0.62, cy)
    w_top = rl.Vector2(wcx - direction * aw * 0.62, cy - ah * 0.88)
    w_bot = rl.Vector2(wcx - direction * aw * 0.62, cy + ah * 0.88)
    rl.draw_line_ex(w_top, w_tip, thick * 0.85, C(config.CYAN_ACCENT, wave_a))
    rl.draw_line_ex(w_bot, w_tip, thick * 0.85, C(config.CYAN_ACCENT, wave_a))

    # 2. Primary gliding chevron with warm/cyan bloom
    cx = base_cx + direction * glide
    tip = rl.Vector2(cx + direction * aw * 0.65, cy)
    top = rl.Vector2(cx - direction * aw * 0.65, cy - ah)
    bot = rl.Vector2(cx - direction * aw * 0.65, cy + ah)
    glow_col = C(config.CYAN_ACCENT if hover > 0.25 else config.GOLD, 0.35 + 0.25 * pulse + 0.30 * hover)
    core_col = C(config.TEXT if hover > 0.20 else config.GOLD, 0.98)
    for w_mul, col in ((2.4, glow_col), (1.0, core_col)):
        rl.draw_line_ex(top, tip, thick * w_mul, col)
        rl.draw_line_ex(bot, tip, thick * w_mul, col)

    if label and rect.width >= 34.0:
        max_lw = max(24.0, rect.width - 8.0 * sc)
        lsz = fit_size(font, label, 9.5 * sc, max_lw, 0.6)
        if measure(font, label, lsz, 0.6).x <= max_lw + 1.0:
            text(font, label, rect.x + rect.width * 0.5, cy + ah + 14.0 * sc, lsz,
                 C(config.TEXT if hover > 0.25 else config.TEXT_DIM),
                 spacing=0.6, shadow=False, align="center")


class FightersScene(BackdropScene):
    def __init__(self, app, initial_idx: int = 0) -> None:
        super().__init__(app)
        self.dim = 0.52
        self.idx = initial_idx % len(ROSTER)
        self.page = 0  # 0: Profile (Genshin Stage + Stats + Boards), 1: 3 Simultaneous Attacks
        self.preview_side: Side = Side.RED

        # Smooth whole-page horizontal slide state (0.0 = Page 1, 1.0 = Page 2)
        self.slide_pos = 0.0
        self.slide_from = 0.0
        self.slide_to = 0.0
        self.slide_elapsed = SLIDE_DURATION

        self.roster_hover = [0.0] * len(ROSTER)
        self.roster_hot = [False] * len(ROSTER)
        self.roster_rects = [rl.Rectangle(0, 0, 0, 0) for _ in ROSTER]

        self.arrow_hover = 0.0
        self.arrow_hot = False
        self.replay_hover = 0.0
        self.replay_hot = False
        self.replay_alpha = 0.0
        self.side_hover = 0.0
        self.side_hot = False
        self._dragging_orbit = False
        self._last_mouse_x = 0.0

        self.back_btn_p1 = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=165)
        self.back_btn_p2 = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=140)
        self.combat_assets: Optional[CombatAssets] = None
        self.profile = CharacterProfileShowcase()
        self.showcase = ShowcaseManager()
        self._warm_cursor = 0

    @property
    def current_kind(self) -> Kind:
        return ROSTER[self.idx]

    @property
    def is_sliding(self) -> bool:
        return 0.001 < self.slide_pos < 0.999

    def _get_combat_assets(self) -> CombatAssets:
        if self.combat_assets is None:
            if hasattr(self.app, "get_combat_assets"):
                self.combat_assets = self.app.get_combat_assets(preload=False)
            else:
                self.combat_assets = CombatAssets(self.app.assets)
                self.combat_assets.preload_all()
        return self.combat_assets

    def _sync_active_page(self, replay_intro: bool = True, reset_lanes: bool = True,
                          both: bool = False) -> None:
        ca = self._get_combat_assets()
        if both or self.page == 0 or self.slide_pos < 0.999:
            self.profile.ensure_kind(self.current_kind, self.app.assets, ca,
                                     side=self.preview_side, replay=replay_intro)
            if replay_intro:
                self.replay_alpha = 0.0
                self.replay_hover = 0.0
                self.replay_hot = False
        if both or self.page == 1 or self.slide_pos > 0.001:
            self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
            if reset_lanes:
                for i in range(len(self.showcase.lanes)):
                    self.showcase.reset_lane(i)

    def _set_page(self, new_page: int, instant: bool = False) -> None:
        if new_page == self.page and not instant:
            return
        self.page = new_page
        self._dragging_orbit = False
        self.arrow_hover = 0.0
        self.arrow_hot = False
        if instant:
            self.slide_pos = float(new_page)
            self.slide_from = self.slide_pos
            self.slide_to = self.slide_pos
            self.slide_elapsed = SLIDE_DURATION
        else:
            self.slide_from = self.slide_pos
            self.slide_to = float(new_page)
            self.slide_elapsed = 0.0
        self._sync_active_page(
            replay_intro=(new_page == 0),
            reset_lanes=(new_page == 1),
            both=not instant,
        )

    def enter(self) -> None:
        super().enter()
        self.page = 0
        self.slide_pos = 0.0
        self.slide_from = 0.0
        self.slide_to = 0.0
        self.slide_elapsed = SLIDE_DURATION
        self.replay_alpha = 0.0
        self._dragging_orbit = False
        self._warm_cursor = 0
        if hasattr(self.app, "start_background_preload") and getattr(self.app, "preloader", None) is None:
            self.app.start_background_preload()
        self._sync_active_page(replay_intro=True, reset_lanes=True)

    def exit(self) -> None:
        super().exit()
        self.profile.unload()
        self.showcase.unload()
        if self.combat_assets is not None and not hasattr(self.app, "get_combat_assets"):
            self.combat_assets.unload()
        self.combat_assets = None

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        if self.page == 1:
            _ui_sfx("ui_click")
            self._set_page(0)
            return True
        _ui_sfx("menu_boom")
        self.back()
        return True

    def _layout_page1(self, ox: float = 0.0):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        side_rect, full_stage, pad, gap = submenu_frame_layout(w, h, sc, ox=ox)
        frame_h = side_rect.height

        # Far-right animated arrow strip -> Page 2
        arrow_w = max(38.0, min(56.0 * sc, w * 0.055))
        arrow_h = min(frame_h * 0.42, max(150.0, 230.0 * sc))
        arrow_rect = rl.Rectangle(w - pad - arrow_w + ox, pad + (frame_h - arrow_h) * 0.5, arrow_w, arrow_h)

        rem_w = max(220.0, full_stage.width - arrow_w - gap)
        # Right column 100% dedicated to Movement Boards
        right_w = max(220.0, min(465.0 * sc, rem_w * 0.41))
        center_w = max(180.0, rem_w - right_w - gap)
        center_x = full_stage.x
        right_rect = rl.Rectangle(center_x + center_w + gap, pad, right_w, frame_h)

        # Center column: floating title header -> open seamless 3D character stage -> bottom stats card
        head_h = max(52.0, 62.0 * sc)
        header_rect = rl.Rectangle(center_x, pad, center_w, head_h)

        stats_h = max(92.0, 108.0 * sc)
        stats_rect = rl.Rectangle(center_x, pad + frame_h - stats_h, center_w, stats_h)

        vp_top = header_rect.y + head_h + 2.0 * sc
        vp_bot = stats_rect.y - 8.0 * sc
        vp_rect = rl.Rectangle(center_x, vp_top, center_w, max(160.0, vp_bot - vp_top))

        # Floating REPLAY (appears after intro) & RED/BLACK pills neatly tucked above stats panel
        pill_h = max(26.0, 32.0 * sc)
        pill_y = vp_rect.y + vp_rect.height - pill_h - 6.0 * sc
        replay_w = min(max(92.0, 118.0 * sc), vp_rect.width * 0.44)
        replay_rect = rl.Rectangle(vp_rect.x + 8.0 * sc, pill_y, replay_w, pill_h)
        side_btn_w = min(max(80.0, 102.0 * sc), vp_rect.width * 0.38)
        side_btn_rect = rl.Rectangle(vp_rect.x + vp_rect.width - side_btn_w - 8.0 * sc, pill_y, side_btn_w, pill_h)

        return (w, h, sc, side_rect, header_rect, vp_rect, stats_rect,
                right_rect, arrow_rect, replay_rect, side_btn_rect)

    def _layout_page2(self, ox: float = 0.0):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        pad = max(12.0, 16.0 * sc)
        gap = max(10.0, 14.0 * sc)
        frame_h = max(320.0, h - pad * 2.0)

        # Far-left animated arrow strip -> Page 1
        arrow_w = max(38.0, min(56.0 * sc, w * 0.055))
        arrow_h = min(frame_h * 0.42, max(150.0, 230.0 * sc))
        arrow_rect = rl.Rectangle(pad + ox, pad + (frame_h - arrow_h) * 0.5, arrow_w, arrow_h)

        content_x = arrow_rect.x + arrow_rect.width + gap
        content_w = max(300.0, (w - pad + ox) - content_x)
        head_h = max(56.0, 68.0 * sc)
        top_rect = rl.Rectangle(content_x, pad, content_w, head_h)

        cols_y = top_rect.y + top_rect.height + gap
        cols_h = max(220.0, pad + frame_h - cols_y)
        col_gap = max(10.0, 14.0 * sc)
        col_w = (content_w - col_gap * 2.0) / 3.0

        col_rects = []
        vp_rects = []
        col_head_h = max(56.0, 68.0 * sc)
        col_foot_h = max(126.0, min(176.0 * sc, cols_h * 0.28))
        for i in range(3):
            cr = rl.Rectangle(content_x + i * (col_w + col_gap), cols_y, col_w, cols_h)
            col_rects.append(cr)
            vp_rects.append(rl.Rectangle(
                cr.x + 10.0 * sc,
                cr.y + col_head_h,
                max(80.0, cr.width - 20.0 * sc),
                max(120.0, cr.height - col_head_h - col_foot_h),
            ))
        return w, h, sc, arrow_rect, top_rect, col_rects, vp_rects

    def prepare_world(self) -> None:
        ca = self._get_combat_assets()
        if self.slide_pos < 0.999:
            _, _, _, _, _, vp, _, _, _, _, _ = self._layout_page1()
            self.profile.ensure_kind(self.current_kind, self.app.assets, ca, side=self.preview_side)
            self.profile.render_3d(self.app.assets, ca, self.app.time, int(vp.width), int(vp.height))
        if self.slide_pos > 0.001:
            _, _, _, _, _, _, vps = self._layout_page2()
            self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
            self.showcase.render_3d(self.app.assets, self.app.time, int(vps[0].width), int(vps[0].height))
        # Render backdrop shadow pass AFTER offscreen character/lane previews so the shared shadow map stays valid
        super().prepare_world()

    def update(self, dt: float) -> None:
        super().update(dt)
        ca = self._get_combat_assets()

        # Advance smooth whole-page horizontal slide animation
        if self.slide_elapsed < SLIDE_DURATION:
            self.slide_elapsed = min(SLIDE_DURATION, self.slide_elapsed + dt)
            raw = self.slide_elapsed / SLIDE_DURATION
            u = 1.0 - (1.0 - raw) ** 3  # snappy cubic ease-out
            self.slide_pos = self.slide_from + (self.slide_to - self.slide_from) * u
            if self.slide_elapsed >= SLIDE_DURATION:
                self.slide_pos = self.slide_to

        w = float(rl.get_screen_width())
        ox1 = -self.slide_pos * w
        ox2 = (1.0 - self.slide_pos) * w

        # Layout & tick Page 1 whenever visible (settled on Page 1 or sliding)
        if self.slide_pos < 0.999:
            _, _, sc1, side, _, vp, _, _, arrow_p1, replay_rect, side_btn_rect = self._layout_page1(ox1)
            layout_submenu_back_button(self.back_btn_p1, side, sc1)
            self.roster_rects = submenu_sidebar_tab_rects(side, len(ROSTER), sc1, distribute=True)

            self.profile.ensure_kind(self.current_kind, self.app.assets, ca, side=self.preview_side)
            self.profile.update(dt)
            want_replay = 1.0 if self.profile.phase == "idle" else 0.0
            self.replay_alpha = damp(self.replay_alpha, want_replay, 9.0, dt)
            # Amortize rig warm-up for already-decoded fighters (<= 1 per idle frame, ~1 ms)
            # so clicking any fighter on the left rail switches instantaneously with zero hitch.
            if not self.is_sliding and not self.app.scenes.transitioning:
                self._warm_next_fighter_rig(ca)
        else:
            arrow_p1 = replay_rect = side_btn_rect = vp = rl.Rectangle(0, 0, 0, 0)

        # Layout & tick Page 2 whenever visible (settled on Page 2 or sliding)
        if self.slide_pos > 0.001:
            _, _, sc2, arrow_p2, top_rect, _, _ = self._layout_page2(ox2)
            bw_unscaled = min(140.0, max(88.0, (top_rect.width * 0.16) / max(0.5, sc2)))
            self.back_btn_p2.fixed_width = bw_unscaled
            self.back_btn_p2.layout(
                top_rect.x + top_rect.width - (bw_unscaled * sc2) * 0.5 - 14.0 * sc2,
                top_rect.y + top_rect.height * 0.5,
            )
            self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
            self.showcase.update(dt)
        else:
            arrow_p2 = rl.Rectangle(0, 0, 0, 0)

        if self.app.scenes.transitioning or self.is_sliding:
            off_mouse = rl.Vector2(-9999.0, -9999.0)
            if self.slide_pos < 0.999:
                self.back_btn_p1.update(self.app.font, dt, off_mouse, False)
            if self.slide_pos > 0.001:
                self.back_btn_p2.update(self.app.font, dt, off_mouse, False)
            return
        mouse, clicked = self.mouse()

        # Edge page-switch arrow interaction
        active_arrow = arrow_p1 if self.page == 0 else arrow_p2
        a_hot = rl.check_collision_point_rec(mouse, active_arrow)
        if a_hot and not self.arrow_hot:
            _ui_sfx("ui_hover")
        self.arrow_hot = a_hot
        self.arrow_hover = damp(self.arrow_hover, 1.0 if a_hot else 0.0, 14.0, dt)
        if a_hot and clicked:
            _ui_sfx("ui_click")
            self._set_page(1 if self.page == 0 else 0)
            return

        if self.page == 0:
            for i, r in enumerate(self.roster_rects):
                hot = rl.check_collision_point_rec(mouse, r)
                if hot and not self.roster_hot[i]:
                    _ui_sfx("ui_hover")
                self.roster_hot[i] = hot
                self.roster_hover[i] = damp(self.roster_hover[i], 1.0 if hot else 0.0, 14.0, dt)
                if hot and clicked and self.idx != i:
                    _ui_sfx("ui_click")
                    self.idx = i
                    self.profile.reset_orbit()
                    self._sync_active_page(replay_intro=True, reset_lanes=True)

            # REPLAY button is only active once the intro animation finishes
            replay_visible = self.profile.phase == "idle" and self.replay_alpha > 0.25
            r_hot = replay_visible and rl.check_collision_point_rec(mouse, replay_rect)
            if r_hot and not self.replay_hot:
                _ui_sfx("ui_hover")
            self.replay_hot = r_hot
            self.replay_hover = damp(self.replay_hover, 1.0 if r_hot else 0.0, 14.0, dt)
            if r_hot and clicked:
                _ui_sfx("ui_click")
                self.profile.reset_orbit()
                self.profile.replay_intro()
                self.replay_alpha = 0.0
                self.replay_hover = 0.0
                self.replay_hot = False

            s_hot = rl.check_collision_point_rec(mouse, side_btn_rect)
            if s_hot and not self.side_hot:
                _ui_sfx("ui_hover")
            self.side_hot = s_hot
            self.side_hover = damp(self.side_hover, 1.0 if s_hot else 0.0, 14.0, dt)
            if s_hot and clicked:
                _ui_sfx("ui_click")
                self.preview_side = Side.BLACK if self.preview_side is Side.RED else Side.RED
                self._sync_active_page(replay_intro=False, reset_lanes=False)

            # Click-and-drag horizontal orbit inside the open character stage
            if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT):
                if rl.check_collision_point_rec(mouse, vp) and not r_hot and not s_hot:
                    self._dragging_orbit = True
                    self._last_mouse_x = mouse.x
            if self._dragging_orbit:
                if rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
                    dx = mouse.x - self._last_mouse_x
                    self._last_mouse_x = mouse.x
                    if abs(dx) > 0.1:
                        self.profile.drag_orbit(dx)
                else:
                    self._dragging_orbit = False

            if replay_visible and rl.is_key_pressed(rl.KEY_R):
                _ui_sfx("ui_click")
                self.profile.reset_orbit()
                self.profile.replay_intro()
                self.replay_alpha = 0.0

            self.back_btn_p1.update(self.app.font, dt, mouse, clicked)
        else:
            self.back_btn_p2.update(self.app.font, dt, mouse, clicked)

        # Keyboard navigation (works smoothly across both pages)
        if rl.is_key_pressed(rl.KEY_DOWN):
            _ui_sfx("ui_click")
            self.idx = (self.idx + 1) % len(ROSTER)
            self.profile.reset_orbit()
            self._sync_active_page(replay_intro=True, reset_lanes=True)
        elif rl.is_key_pressed(rl.KEY_UP):
            _ui_sfx("ui_click")
            self.idx = (self.idx - 1) % len(ROSTER)
            self.profile.reset_orbit()
            self._sync_active_page(replay_intro=True, reset_lanes=True)
        elif rl.is_key_pressed(rl.KEY_RIGHT) and self.page == 0:
            _ui_sfx("ui_click")
            self._set_page(1)
        elif rl.is_key_pressed(rl.KEY_LEFT) and self.page == 1:
            _ui_sfx("ui_click")
            self._set_page(0)

    def _warm_next_fighter_rig(self, ca: CombatAssets) -> None:
        """Pre-instantiate at most one already-preloaded fighter rig per frame for instant switching."""
        n = len(ROSTER)
        for _ in range(n):
            k = ROSTER[self._warm_cursor % n]
            self._warm_cursor = (self._warm_cursor + 1) % n
            key = (k, self.preview_side)
            if key in self.profile._rigs:
                continue
            pk = data.PIECE_KEY[k]
            if pk in ca._char_models and pk in ca._showcase_clips:
                self.profile.warm_kind(k, ca, side=self.preview_side)
                return

    def _draw_fighter_header(self, rect: rl.Rectangle, head_h: float, sc: float,
                             right_reserve: float = 0.0, pad_x: float = 18.0) -> None:
        """Draws fighter title, 4 circular piece medallions (Chinese + icon), and weapon name."""
        hf = self.app.font
        kind = self.current_kind
        kit = KITS[kind]
        red_g, black_g = GLYPHS[kind]
        ui_icons = getattr(self.app.assets, "ui_icon_tex", None) or {}

        df = get_display_font()
        avail_w = max(120.0, rect.width - right_reserve)
        px = pad_x * sc
        name_str = NAMES[kind].upper()
        t_sz = fit_size(df, name_str, 28 * sc, avail_w * 0.38, 1.5)
        nm = measure(df, name_str, t_sz, 1.5)
        nw, _ = bold_glow_text(
            df, name_str, rect.x + px, rect.y + (head_h - nm.y) * 0.5, t_sz,
            C(config.TEXT), C(config.RED_ACCENT), spacing=1.5, align="left", strength=0.58,
        )

        w_str = kit.weapon.upper()
        w_max = max(56.0, avail_w * (0.38 if avail_w < 380.0 else 0.34))
        w_sz = fit_size(hf, w_str, 13 * sc, w_max, 0.9)
        if measure(hf, w_str, w_sz, 0.9).x > w_max:
            w_str = ellipsize(hf, w_str, w_sz, w_max, 0.9)
        w_drawn = measure(hf, w_str, w_sz, 0.9).x
        weapon_right_x = rect.x + avail_w - px

        hd_r = min(17.5 * sc, avail_w * 0.036, head_h * 0.30)
        h_ico = ui_icons.get(kind)
        h_badges = [(True, red_g, None), (False, black_g, None), (True, "", h_ico), (False, "", h_ico)]
        hx0 = rect.x + px + nw + 14 * sc + hd_r
        hcy = rect.y + head_h * 0.5
        badge_limit_x = weapon_right_x - w_drawn - 12 * sc
        for bi, (is_red, gl, itex) in enumerate(h_badges):
            bx_d = hx0 + bi * (hd_r * 2.25)
            if bx_d + hd_r <= badge_limit_x:
                draw_piece_disc_badge(bx_d, hcy, hd_r, is_red, glyph=gl, icon_tex=itex)

        text(hf, w_str, weapon_right_x, rect.y + (head_h - w_sz) * 0.5, w_sz,
             C(config.GOLD), spacing=0.9, align="right")

    def _draw_page1(self, ox: float = 0.0) -> None:
        (_, _, sc, side, header_rect, vp, stats_rect,
         right, arrow_rect, replay_rect, side_btn_rect) = self._layout_page1(ox)
        hf = self.app.font
        bf = self.app.font
        kind = self.current_kind
        st = data.stats(kind)
        dkit = data.KIT[kind]
        ui_icons = getattr(self.app.assets, "ui_icon_tex", None) or {}

        # 1. Left Vertical 8-Fighter Roster Rail (shared widget frame across all 4 submenus)
        draw_submenu_sidebar_frame(side, "FIGHTERS", sc, glow_accent=config.GOLD)

        for i, k in enumerate(ROSTER):
            r = self.roster_rects[i]
            active = i == self.idx
            g = 1.0 if active else self.roster_hover[i]
            if active or g > 0.03:
                draw_aero_panel(
                    r,
                    alpha=0.95 if active else 0.55 * g,
                    accent=config.RED_ACCENT if active else config.GOLD,
                    tint="aqua" if active else "wood",
                    radius_px=8.0 * sc,
                    glow=0.75 if active else 0.35 * g,
                )
            if active:
                rl.draw_rectangle_rounded(
                    rl.Rectangle(r.x + 3 * sc, r.y + 8 * sc, 3.5 * sc, r.height - 16 * sc),
                    1.0, 3, C(config.GOLD),
                )
            rg, _ = GLYPHS[k]
            ico = ui_icons.get(k)
            dr = min(r.height * 0.36, 19.5 * sc)
            cy_r = r.y + r.height * 0.5
            x_ch = r.x + 12 * sc + dr
            x_ic = x_ch + dr * 2.22
            draw_piece_disc_badge(x_ch, cy_r, dr, True, glyph=rg, alpha=1.0 if active else 0.85, glow=active)
            draw_piece_disc_badge(x_ic, cy_r, dr, False, icon_tex=ico, alpha=1.0 if active else 0.85, glow=active)

            nm = NAMES[k].upper()
            tx_nm = x_ic + dr + 11 * sc
            nm_max = max(44.0, (r.x + r.width - 8 * sc) - tx_nm)
            nsz = fit_size(hf, nm, SUBMENU_TAB_FONT_SIZE * sc, nm_max, 0.9)
            if measure(hf, nm, nsz, 0.9).x > nm_max:
                nm = ellipsize(hf, nm, nsz, nm_max, 0.9)
            nm_m = measure(hf, nm, nsz, 0.9)
            text(hf, nm, tx_nm, r.y + (r.height - nm_m.y) * 0.5, nsz,
                 C(config.TEXT if active else config.TEXT_DIM), spacing=0.9)

        self.back_btn_p1.draw(self.app.font)

        # 2. Center Open Genshin-Style Character Stage (no heavy opaque frame behind character!)
        _draw_overhead_light_halo(vp, self.preview_side, self.app.time)

        # Floating fighter title strip at top of open stage
        self._draw_fighter_header(header_rect, header_rect.height, sc, pad_x=8.0)
        glow_line(
            header_rect.x + header_rect.width * 0.5,
            header_rect.y + header_rect.height - 2.0 * sc,
            header_rect.width - 16.0 * sc,
            config.RED_ACCENT, config.CYAN_ACCENT, 0.65,
        )

        # Composite 2x supersampled transparent 3D character + shadow-catcher ground smoothly over backdrop
        if self.profile.rt is not None:
            rw, rh = self.profile.rt_size
            rl.begin_blend_mode(rl.BLEND_ALPHA_PREMULTIPLY)
            rl.draw_texture_pro(
                self.profile.rt.texture,
                rl.Rectangle(0, 0, float(rw), -float(rh)),
                vp,
                rl.Vector2(0, 0),
                0.0,
                rl.WHITE,
            )
            rl.end_blend_mode()

        # Subtle drag hint in top-right of open stage when wide enough
        if vp.width >= 260.0:
            hint = "DRAG TO ROTATE"
            h_fs = fit_size(hf, hint, 9.5 * sc, vp.width * 0.44, 0.8)
            text(hf, hint, vp.x + vp.width - 8 * sc, vp.y + 8 * sc, h_fs,
                 C(config.TEXT_DIM, 0.62), spacing=0.8, shadow=False, align="right")

        # Bottom-left REPLAY button — appears ONLY after intro animation finishes!
        if self.replay_alpha > 0.02:
            ra = self.replay_alpha
            draw_aero_panel(
                replay_rect,
                alpha=0.86 * ra,
                accent=config.GOLD if self.replay_hover > 0.15 else INLAY_BRASS,
                tint="aqua" if self.replay_hover > 0.15 else "wood",
                radius_px=8.0 * sc,
                glow=0.55 * self.replay_hover * ra,
            )
            rep_str = "REPLAY"
            rep_fs = fit_size(hf, rep_str, 11.0 * sc, replay_rect.width - 14 * sc, 0.9)
            rep_m = measure(hf, rep_str, rep_fs, 0.9)
            text(hf, rep_str, replay_rect.x + replay_rect.width * 0.5,
                 replay_rect.y + (replay_rect.height - rep_m.y) * 0.5,
                 rep_fs, C(config.TEXT if self.replay_hover > 0.15 else config.GOLD, ra),
                 spacing=0.9, shadow=False, align="center")

        # Bottom-right RED / BLACK team toggle pill
        side_col = config.RED_ACCENT if self.preview_side is Side.RED else config.CYAN_ACCENT
        side_lbl = "RED" if self.preview_side is Side.RED else "BLACK"
        draw_aero_panel(
            side_btn_rect,
            alpha=0.84,
            accent=side_col,
            tint="aqua" if self.side_hover > 0.15 else "wood",
            radius_px=8.0 * sc,
            glow=0.30 + 0.50 * self.side_hover,
        )
        sb_fs = fit_size(hf, side_lbl, 11.0 * sc, side_btn_rect.width - 14 * sc, 0.9)
        sb_m = measure(hf, side_lbl, sb_fs, 0.9)
        text(hf, side_lbl, side_btn_rect.x + side_btn_rect.width * 0.5,
             side_btn_rect.y + (side_btn_rect.height - sb_m.y) * 0.5,
             sb_fs, C(side_col), spacing=0.9, shadow=False, align="center")

        # 3. Stats Card BELOW Character Animation (clean 2x2 grid)
        draw_aero_panel(stats_rect, alpha=0.88, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
        s_pad = 16.0 * sc
        swings = [*dkit.hits[:2], *(h * (4 if dkit.kit in data.SPEAR_KITS else 1) for h in dkit.hits[2:])]   # 4 stabs
        if kind is Kind.ELEPHANT:
            swings.append(data.BOW_CHARGED_DMG)
        lo, hi = int(min(swings)), int(max(swings))
        dmg_txt, dmg_frac = (f"{lo}" if lo == hi else f"{lo}-{hi}"), hi / data.BOW_CHARGED_DMG
        bars = [
            ("HEALTH", f"{st.max_hp}", st.max_hp / 250.0, config.RED_ACCENT),
            ("ATTACK", dmg_txt, dmg_frac, config.GOLD),
            ("MOVE SPEED", f"{dkit.move:g}x", dkit.move / 2.0, config.CYAN_ACCENT),
            ("ATK SPEED", f"{dkit.atk_speed:g}x", dkit.atk_speed / 2.0, (90, 225, 175, 255)),
        ]
        bar_w = stats_rect.width - s_pad * 2.0
        cell_gap = 20.0 * sc
        cell_w = (bar_w - cell_gap) * 0.5
        row_h = (stats_rect.height - 24.0 * sc) * 0.5
        for bi, (lbl, val, frac, col) in enumerate(bars):
            col_i = bi % 2
            row_i = bi // 2
            cx0 = stats_rect.x + s_pad + col_i * (cell_w + cell_gap)
            cy0 = stats_rect.y + 14.0 * sc + row_i * row_h
            lsz = fit_size(hf, lbl, 13.0 * sc, cell_w * 0.50, 0.8)
            vsz = fit_size(hf, val, 14.0 * sc, cell_w * 0.44, 0.8)
            text(hf, lbl, cx0, cy0, lsz, C(config.TEXT_DIM), spacing=0.8, shadow=False)
            text(hf, val, cx0 + cell_w, cy0, vsz, C(col), spacing=0.8, shadow=False, align="right")
            by = cy0 + 21.0 * sc
            rl.draw_rectangle_rounded(rl.Rectangle(cx0, by, cell_w, 8.5 * sc), 1.0, 4, C((12, 16, 22), 0.9))
            rl.draw_rectangle_rounded(
                rl.Rectangle(cx0, by, cell_w * max(0.08, min(1.0, frac)), 8.5 * sc),
                1.0, 4, C(col, 0.94),
            )

        # 4. Right Full-Height Panel Dedicated 100% to Board Movements (vertical CHAOS / STANDARD side rails)
        draw_aero_panel(right, alpha=0.90, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
        pad = 12.0 * sc
        sy = right.y + 12.0 * sc
        legend_h = 28.0 * sc
        avail_total_h = max(160.0, (right.y + right.height - legend_h - 8.0 * sc) - sy)

        def _draw_board_slot(slot_top: float, slot_h: float, label: str, col, unrestricted: bool) -> None:
            rail_rect, brect = compute_fighter_board_slot(right, slot_top, slot_h, sc)
            _draw_vertical_board_rail(hf, rail_rect, label, col, sc)
            b, focus = _demo_board(kind, unrestricted)
            targets = game_rules.piece_targets(b, *focus, unrestricted=unrestricted)
            moves = [t for t in targets if b.get(*t) is None]
            caps = [t for t in targets if b.get(*t) is not None]
            draw_mini_board(self.app.font, brect, b, moves, caps, focus=focus)

        if kind is Kind.QUEEN:
            _draw_board_slot(sy, avail_total_h, "CHAOS ONLY", config.CYAN_ACCENT, True)
            extra_note = "PROMOTION PIECE"
        else:
            slot_gap = 12.0 * sc
            slot_h = max(120.0, (avail_total_h - slot_gap) * 0.5)
            _draw_board_slot(sy, slot_h, "CHAOS", config.CYAN_ACCENT, True)
            div_y = sy + slot_h + slot_gap * 0.5
            glow_line(right.x + right.width * 0.5, div_y, right.width - pad * 2.0,
                      config.CYAN_ACCENT, config.GOLD, 0.35)
            _draw_board_slot(sy + slot_h + slot_gap, slot_h, "STANDARD", config.GOLD, False)
            extra_note = "CHAOS: PROMOTES AT TOP" if kind is Kind.SOLDIER else ""

        leg_fs = 12.5 * sc
        ly = right.y + right.height - 24.0 * sc
        lx0 = right.x + pad + 10.0 * sc
        rl.draw_circle_v(rl.Vector2(lx0, ly + leg_fs * 0.5), 4.5 * sc, C(config.GOLD))
        text(bf, "MOVE", lx0 + 11 * sc, ly, leg_fs, C(config.TEXT_DIM), spacing=0.9, shadow=False)
        move_w = measure(bf, "MOVE", leg_fs, 0.9).x
        lx1 = lx0 + 11 * sc + move_w + 22 * sc
        rl.draw_ring(rl.Vector2(lx1, ly + leg_fs * 0.5), 3.8 * sc, 5.6 * sc, 0, 360, 20, C(config.RED_ACCENT))
        text(bf, "CAPTURE", lx1 + 11 * sc, ly, leg_fs, C(config.TEXT_DIM), spacing=0.9, shadow=False)
        if extra_note:
            cap_w = measure(bf, "CAPTURE", leg_fs, 0.9).x
            note_max = max(40.0, (right.x + right.width - pad) - (lx1 + 11 * sc + cap_w + 12 * sc))
            if note_max >= 64.0:
                nsz = fit_size(hf, extra_note, 11.0 * sc, note_max, 0.7)
                nm = measure(hf, extra_note, nsz, 0.7)
                text(hf, extra_note, right.x + right.width - pad, ly + (leg_fs - nm.y) * 0.5,
                     nsz, C(config.CYAN_ACCENT, 0.92), spacing=0.7, shadow=False, align="right")

        # 5. Far-Right Animated Edge Arrow -> Page 2 (Combat Skills)
        _draw_edge_arrow(arrow_rect, +1, self.arrow_hover if self.page == 0 else 0.0,
                         sc, hf, self.app.time, label="ATK")

    def _draw_page2(self, ox: float = 0.0) -> None:
        w, _, sc, arrow_rect, top_rect, col_rects, vp_rects = self._layout_page2(ox)
        hf = self.app.font
        bf = self.app.font
        kind = self.current_kind
        meta_skills = SHOWCASE_META[kind]["skills"]

        # 1. Far-Left Animated Edge Arrow -> Page 1 (Character Profile)
        _draw_edge_arrow(arrow_rect, -1, self.arrow_hover if self.page == 1 else 0.0,
                         sc, hf, self.app.time, label="INFO")

        # 2. Top Fighter Header Strip
        draw_aero_panel(top_rect, alpha=0.92, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
        back_reserve = self.back_btn_p2.rect.width + 26.0 * sc
        self._draw_fighter_header(top_rect, top_rect.height, sc, right_reserve=back_reserve)
        self.back_btn_p2.draw(self.app.font)

        # 3. Three Simultaneous Live 3D Attack Columns (reading live active keybinds)
        binds = getattr(self.app, "inputs", DEFAULT_INPUTS)
        lanes = self.showcase.lanes
        scr_w = int(w)
        for i in range(3):
            cr = col_rects[i]
            vp = vp_rects[i]
            bcol = SLOT_COLORS[i]
            sk = meta_skills[i]

            draw_aero_panel(cr, alpha=0.90, accent=bcol, tint="wood", radius_px=12.0 * sc, glow=0.22)

            inner_w = max(60.0, cr.width - 24.0 * sc)
            tag_str = slot_tag_for(i, binds)
            tag_sz = fit_size(hf, tag_str, 11.5 * sc, inner_w, 0.9)
            text(hf, tag_str, cr.x + 12.0 * sc, cr.y + 12.0 * sc, tag_sz, C(bcol), spacing=0.9, shadow=False)

            stitle = sk["title"].upper()
            tsz = fit_size(hf, stitle, 14.0 * sc, inner_w, 0.9)
            if measure(hf, stitle, tsz, 0.9).x > inner_w:
                stitle = ellipsize(hf, stitle, tsz, inner_w, 0.9)
            text(hf, stitle, cr.x + 12.0 * sc, cr.y + 34.0 * sc, tsz, C(config.TEXT), spacing=0.9)

            # Live 3D Showcase Viewport (supersampled + optional FXAA + rounded clip)
            vp_rad = 8.0 * sc
            if i < len(lanes):
                lane = lanes[i]
                if lane.rt is not None:
                    blit_preview_rt(lane.rt, lane.rt_size, vp, self.app, radius_px=vp_rad)
                    sx0 = max(0, int(vp.x))
                    sx1 = min(scr_w, int(vp.x + vp.width))
                    if sx1 > sx0:
                        rl.begin_scissor_mode(sx0, int(vp.y), sx1 - sx0, int(vp.height))

                        hud_w = min(190.0 * sc, vp.width * 0.62)
                        hx = vp.x + vp.width - hud_w - 10.0 * sc
                        hy = vp.y + 10.0 * sc
                        hp_val = int(round(lane.state.fighters[lane.dummy.rig.side].hp))
                        hp_lbl = f"DUMMY {hp_val}/200"
                        hp_fs = fit_size(hf, hp_lbl, 11.0 * sc, hud_w, 0.8)
                        text(hf, hp_lbl, hx + hud_w, hy, hp_fs, C(config.CYAN_ACCENT),
                             spacing=0.8, shadow=False, align="right")
                        bar = rl.Rectangle(hx, hy + hp_fs + 5.0 * sc, hud_w, 6.5 * sc)
                        rl.draw_rectangle_rounded(bar, 1.0, 4, C((12, 16, 24), 0.85))
                        if lane.trail_hp_ratio > lane.dummy_hp_ratio:
                            rl.draw_rectangle_rounded(
                                rl.Rectangle(bar.x, bar.y, bar.width * lane.trail_hp_ratio, bar.height),
                                1.0, 4, C((255, 255, 255), 0.72),
                            )
                        rl.draw_rectangle_rounded(
                            rl.Rectangle(bar.x, bar.y, bar.width * lane.dummy_hp_ratio, bar.height),
                            1.0, 4, C(config.CYAN_ACCENT, 0.95),
                        )

                        tags = []
                        if lane.dummy.state == State.STUN or lane.dummy.stun_t > 0.05:
                            tags.append(("STUNNED", config.GOLD))
                        if lane.dummy.burn_t > 0.05:
                            tags.append(("BURNING", config.RED_ACCENT))
                        if lane.dummy.airborne:
                            tags.append(("AIRBORNE", config.CYAN_ACCENT))
                        for ti, (tl, tc) in enumerate(tags[:2]):
                            text(hf, tl, hx + hud_w, bar.y + 12.0 * sc + ti * 16.0 * sc,
                                 10.0 * sc, C(tc), spacing=0.8, shadow=False, align="right")

                        vpw, vph = max(1, int(vp.width)), max(1, int(vp.height))
                        for pop in lane.dmg_pops:
                            spos = rl.get_world_to_screen_ex(rl.Vector3(pop[0], pop[1], pop[2]), lane.cam, vpw, vph)
                            text(hf, f"-{pop[3]}", vp.x + spos.x, vp.y + spos.y - pop[5] * sc,
                                 18.0 * sc, C(bcol, pop[4]), spacing=1.0, align="center")

                        rl.end_scissor_mode()

            rl.draw_rectangle_rounded_lines_ex(vp, panel_roundness(vp, vp_rad), 12, 1.4, C(bcol, 0.75))

            foot_y = vp.y + vp.height + 10.0 * sc
            foot_bot = cr.y + cr.height - 10.0 * sc
            foot_w = max(60.0, cr.width - 24.0 * sc)
            m_fs = max(9.5, 11.0 * sc) if cr.width >= 340.0 else max(8.5, 9.5 * sc)
            m_lines = wrap_text(hf, sk["metrics"], m_fs, foot_w, 0.8)
            if len(m_lines) > 2:
                m_fs = max(8.0, m_fs - 1.5)
                m_lines = wrap_text(hf, sk["metrics"], m_fs, foot_w, 0.8)
            cur_y = foot_y
            for ml in m_lines[:2]:
                text(hf, ml, cr.x + 12.0 * sc, cur_y, m_fs, C(bcol), spacing=0.8)
                cur_y += m_fs * 1.45

            cur_y += 5.0 * sc
            rem_h = max(24.0, foot_bot - cur_y)
            desc_txt = format_skill_keybinds(sk["desc"], binds)
            d_fs = 12.5 * sc if cr.width >= 380.0 else (10.5 * sc if cr.width >= 270.0 else 9.0 * sc)
            d_lines = wrap_text(bf, desc_txt, d_fs, foot_w, 0.85)
            max_lines = max(2, int(rem_h // (d_fs * 1.42)))
            while len(d_lines) > max_lines and d_fs > 8.0:
                d_fs -= 1.0
                d_lines = wrap_text(bf, desc_txt, d_fs, foot_w, 0.85)
                max_lines = max(2, int(rem_h // (d_fs * 1.42)))
            for j, dl in enumerate(d_lines[:max_lines]):
                text(bf, dl, cr.x + 12.0 * sc, cur_y + j * d_fs * 1.42, d_fs, C(config.TEXT), spacing=0.85)

    def draw_ui(self) -> None:
        w = float(rl.get_screen_width())
        if self.slide_pos < 0.999:
            self._draw_page1(ox=-self.slide_pos * w)
        if self.slide_pos > 0.001:
            self._draw_page2(ox=(1.0 - self.slide_pos) * w)
