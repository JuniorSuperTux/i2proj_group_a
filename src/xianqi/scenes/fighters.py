"""FIGHTERS screen (Layout B: Left Vertical 8-Fighter Roster Rail + Hero 3D Stage).

Dedicated fighter browser split out from Rules. Pick any of the 8 pieces in one
click to view its live 3D skill simulation ([LMB] / [E] / [Q]), clean stat bars,
and interactive CHAOS / STANDARD movement diagram.
"""

from __future__ import annotations

from typing import Optional

import pyray as rl

from .. import config
from ..battle import data
from ..combat.fighter import State
from ..core.tween import damp
from ..game import Board, Kind, Piece, rules as game_rules
from ..game.kits import KITS
from ..game.pieces import GLYPHS, NAMES
from ..render.characters import CombatAssets
from ..ui.miniboard import board_height, draw_mini_board
from ..ui.skill_showcase import SHOWCASE_META, WAIT_AFTER_ROUND, ShowcaseManager
from ..ui.widgets import (
    INLAY_BRASS,
    C,
    TextButton,
    _ui_sfx,
    draw_aero_panel,
    draw_piece_disc_badge,
    ellipsize,
    fit_size,
    get_body_font,
    get_cjk_font,
    get_heading_font,
    glow_line,
    glow_text,
    measure,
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
SLOT_TAGS = ("[LMB] BASIC", "[E] SPECIAL", "[Q] ULTIMATE")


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


class FightersScene(BackdropScene):
    def __init__(self, app, initial_idx: int = 0) -> None:
        super().__init__(app)
        self.dim = 0.56
        self.idx = initial_idx % len(ROSTER)
        self.slot = 0  # 0: basic, 1: special, 2: ult
        self.move_chaos = True
        self.roster_hover = [0.0] * len(ROSTER)
        self.roster_hot = [False] * len(ROSTER)
        self.roster_rects = [rl.Rectangle(0, 0, 0, 0) for _ in ROSTER]
        self.slot_rects = [rl.Rectangle(0, 0, 0, 0) for _ in range(3)]
        self.mode_rects: list[tuple[rl.Rectangle, bool]] = []

        self.back_btn = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=165)
        self.combat_assets: Optional[CombatAssets] = None
        self.showcase = ShowcaseManager()

    @property
    def current_kind(self) -> Kind:
        return ROSTER[self.idx]

    def _get_combat_assets(self) -> CombatAssets:
        if self.combat_assets is None:
            if hasattr(self.app, "get_combat_assets"):
                self.combat_assets = self.app.get_combat_assets(preload=False)
            else:
                self.combat_assets = CombatAssets(self.app.assets)
                self.combat_assets.preload_all()
        return self.combat_assets

    def _sync_showcase(self, reset: bool = True) -> None:
        ca = self._get_combat_assets()
        self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
        if reset:
            self.showcase.reset_lane(self.slot)

    def enter(self) -> None:
        super().enter()
        self._sync_showcase(reset=True)

    def exit(self) -> None:
        super().exit()
        self.showcase.unload()
        if self.combat_assets is not None and not hasattr(self.app, "get_combat_assets"):
            self.combat_assets.unload()
        self.combat_assets = None

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        _ui_sfx("menu_boom")
        self.back()
        return True

    def _layout_metrics(self):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        # Expand all the way to the screen edges with clean outer padding
        pad = max(14.0, 18.0 * sc)
        frame_w = max(320.0, w - pad * 2.0)
        frame_h = max(320.0, h - pad * 2.0)
        fx = pad
        fy = pad
        side_w = max(186.0, min(286.0 * sc, frame_w * 0.20))
        side_rect = rl.Rectangle(fx, fy, side_w, frame_h)
        gap = max(12.0, 16.0 * sc)
        stage_x = side_rect.x + side_rect.width + gap
        stage_w = max(200.0, frame_w - side_w - gap)
        right_w = max(210.0, min(465.0 * sc, stage_w * 0.36))
        hero_w = max(160.0, stage_w - right_w - gap)
        hero_rect = rl.Rectangle(stage_x, fy, hero_w, frame_h)
        right_rect = rl.Rectangle(stage_x + hero_w + gap, fy, right_w, frame_h)

        head_h = 68.0 * sc
        foot_h = 184.0 * sc
        vp_rect = rl.Rectangle(hero_rect.x + 12 * sc, hero_rect.y + head_h,
                               max(100.0, hero_rect.width - 24 * sc), max(160.0, hero_rect.height - head_h - foot_h))
        return w, h, sc, side_rect, hero_rect, vp_rect, right_rect

    def prepare_world(self) -> None:
        super().prepare_world()
        _, _, _, _, _, vp, _ = self._layout_metrics()
        ca = self._get_combat_assets()
        self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
        self.showcase.render_lane_3d(self.app.assets, self.app.time, self.slot, int(vp.width), int(vp.height))

    def update(self, dt: float) -> None:
        super().update(dt)
        _, _, sc, side, hero, vp, right = self._layout_metrics()
        self.back_btn.fixed_width = min(165.0, max(100.0, (side.width - 24.0) / max(0.5, sc)))
        self.back_btn.layout(side.x + side.width * 0.5, side.y + side.height - 38 * sc)

        # Compute 8 vertical roster item rects
        list_top = side.y + 84 * sc
        list_bot = side.y + side.height - 76 * sc
        step = (list_bot - list_top) / len(ROSTER)
        rh = min(50.0 * sc, step - 6.0 * sc)
        for i in range(len(ROSTER)):
            self.roster_rects[i] = rl.Rectangle(side.x + 12 * sc, list_top + i * step, side.width - 24 * sc, rh)

        # Compute 3 skill tab rects below viewport
        sw_y = vp.y + vp.height + 12 * sc
        sw_gap = 10 * sc
        sw_w = (vp.width - sw_gap * 2) / 3.0
        for s_i in range(3):
            self.slot_rects[s_i] = rl.Rectangle(vp.x + s_i * (sw_w + sw_gap), sw_y, sw_w, 58 * sc)

        # Tick active showcase lane
        ca = self._get_combat_assets()
        self.showcase.ensure_kind(self.current_kind, self.app.assets, ca)
        self.showcase.update_lane(dt, self.slot)

        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()

        for i, r in enumerate(self.roster_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.roster_hot[i]:
                _ui_sfx("ui_hover")
            self.roster_hot[i] = hot
            self.roster_hover[i] = damp(self.roster_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked and self.idx != i:
                _ui_sfx("menu_boom")
                self.idx = i
                self.slot = 0
                self._sync_showcase(reset=True)

        for s_i, r in enumerate(self.slot_rects):
            if clicked and rl.check_collision_point_rec(mouse, r) and self.slot != s_i:
                _ui_sfx("menu_boom")
                self.slot = s_i
                self._sync_showcase(reset=True)

        for r, is_chaos in self.mode_rects:
            if clicked and rl.check_collision_point_rec(mouse, r) and self.move_chaos != is_chaos:
                _ui_sfx("menu_boom")
                self.move_chaos = is_chaos

        if rl.is_key_pressed(rl.KEY_DOWN):
            _ui_sfx("menu_boom")
            self.idx = (self.idx + 1) % len(ROSTER)
            self.slot = 0
            self._sync_showcase(reset=True)
        elif rl.is_key_pressed(rl.KEY_UP):
            _ui_sfx("menu_boom")
            self.idx = (self.idx - 1) % len(ROSTER)
            self.slot = 0
            self._sync_showcase(reset=True)
        elif rl.is_key_pressed(rl.KEY_RIGHT):
            _ui_sfx("menu_boom")
            self.slot = (self.slot + 1) % 3
            self._sync_showcase(reset=True)
        elif rl.is_key_pressed(rl.KEY_LEFT):
            _ui_sfx("menu_boom")
            self.slot = (self.slot - 1) % 3
            self._sync_showcase(reset=True)

        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        _, _, sc, side, hero, vp, right = self._layout_metrics()
        hf = self.app.font   # PressStart2P for all English UI (no NotoSans outside tooltips)
        bf = self.app.font
        cjk = get_cjk_font() or self.app.font
        kind = self.current_kind
        kit = KITS[kind]
        st = data.stats(kind)
        dkit = data.KIT[kind]
        red_g, black_g = GLYPHS[kind]

        # 1. Left Vertical 8-Fighter Roster Rail
        draw_aero_panel(side, alpha=0.92, accent=INLAY_BRASS, tint="wood", roundness=0.05, corners=True)
        glow_text(hf, "FIGHTERS", side.x + 20 * sc, side.y + 22 * sc, 21 * sc,
                  C(config.TEXT), C(config.GOLD), spacing=1.5, align="left", strength=0.6)
        glow_line(side.x + side.width * 0.5, side.y + 62 * sc, side.width - 34 * sc,
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.7)

        ui_icons = getattr(self.app.assets, "ui_icon_tex", None) or {}

        for i, k in enumerate(ROSTER):
            r = self.roster_rects[i]
            active = i == self.idx
            g = 1.0 if active else self.roster_hover[i]
            if active or g > 0.03:
                draw_aero_panel(
                    r,
                    alpha=0.95 if active else 0.50 * g,
                    accent=config.RED_ACCENT if active else config.GOLD,
                    tint="aqua" if active else "wood",
                    roundness=0.22,
                    glow=0.75 if active else 0.30 * g,
                )
            if active:
                rl.draw_rectangle_rounded(
                    rl.Rectangle(r.x + 3 * sc, r.y + 7 * sc, 3.5 * sc, r.height - 14 * sc),
                    1.0, 3, C(config.GOLD),
                )
            rg, _ = GLYPHS[k]
            ico = ui_icons.get(k)
            dr = min(r.height * 0.38, 17.5 * sc)
            cy_r = r.y + r.height * 0.5
            x_ch = r.x + 12 * sc + dr
            x_ic = x_ch + dr * 2.22
            draw_piece_disc_badge(x_ch, cy_r, dr, True, glyph=rg, alpha=1.0 if active else 0.85, glow=active)
            draw_piece_disc_badge(x_ic, cy_r, dr, False, icon_tex=ico, alpha=1.0 if active else 0.85, glow=active)

            nm = NAMES[k].upper()
            tx_nm = x_ic + dr + 11 * sc
            nm_max = max(44.0, (r.x + r.width - 8 * sc) - tx_nm)
            nsz = fit_size(hf, nm, 14.5 * sc, nm_max, 0.9)
            if measure(hf, nm, nsz, 0.9).x > nm_max:
                nm = ellipsize(hf, nm, nsz, nm_max, 0.9)
            nm_m = measure(hf, nm, nsz, 0.9)
            text(hf, nm, tx_nm, r.y + (r.height - nm_m.y) * 0.5, nsz,
                 C(config.TEXT if active else config.TEXT_DIM), spacing=0.9)

        self.back_btn.draw(self.app.font)

        # 2. Center Hero Stage
        draw_aero_panel(hero, alpha=0.90, accent=INLAY_BRASS, tint="wood", roundness=0.04)

        name_str = NAMES[kind].upper()
        t_sz = fit_size(hf, name_str, 22 * sc, hero.width * 0.36, 1.2)
        nw, nh = glow_text(hf, name_str, hero.x + 18 * sc, hero.y + (68 * sc - t_sz) * 0.5, t_sz,
                           C(config.TEXT), C(config.RED_ACCENT), spacing=1.2, align="left", strength=0.55)
        # Circular piece medallions right beside the fighter title (Chinese Red/Black + Icon Red/Black)
        hd_r = min(17.5 * sc, hero.width * 0.036)
        h_ico = ui_icons.get(kind)
        h_badges = [(True, red_g, None), (False, black_g, None), (True, "", h_ico), (False, "", h_ico)]
        hx0 = hero.x + 18 * sc + nw + 18 * sc + hd_r
        hcy = hero.y + 34 * sc
        w_str = kit.weapon.upper()
        w_max = max(60.0, hero.width * 0.34)
        w_sz = fit_size(hf, w_str, 13 * sc, w_max, 1.0)
        if measure(hf, w_str, w_sz, 1.0).x > w_max:
            w_str = ellipsize(hf, w_str, w_sz, w_max, 1.0)
        w_drawn = measure(hf, w_str, w_sz, 1.0).x
        badge_limit_x = hero.x + hero.width - 26 * sc - w_drawn
        for bi, (is_red, gl, itex) in enumerate(h_badges):
            bx_d = hx0 + bi * (hd_r * 2.25)
            if bx_d + hd_r <= badge_limit_x:
                draw_piece_disc_badge(bx_d, hcy, hd_r, is_red, glyph=gl, icon_tex=itex)
        text(hf, w_str, hero.x + hero.width - 18 * sc, hero.y + (68 * sc - w_sz) * 0.5, w_sz,
             C(config.GOLD), spacing=1.0, align="right")

        # Live 3D Showcase Viewport
        lanes = self.showcase.lanes
        if 0 <= self.slot < len(lanes):
            lane = lanes[self.slot]
            bcol = SLOT_COLORS[self.slot]
            if lane.rt is not None:
                rw, rh = lane.rt_size
                rl.draw_texture_rec(
                    lane.rt.texture,
                    rl.Rectangle(0, 0, float(rw), -float(rh)),
                    rl.Vector2(vp.x, vp.y),
                    rl.WHITE,
                )
                rl.begin_scissor_mode(int(vp.x), int(vp.y), int(vp.width), int(vp.height))

                # Compact dummy HP gauge inside top-right corner
                hud_w = min(220 * sc, vp.width * 0.34)
                hx = vp.x + vp.width - hud_w - 14 * sc
                hy = vp.y + 14 * sc
                hp_val = int(round(lane.state.fighters[lane.dummy.rig.side].hp))
                text(hf, f"DUMMY  {hp_val}/200", hx + hud_w, hy, 12 * sc, C(config.CYAN_ACCENT),
                     spacing=1.0, shadow=False, align="right")
                bar = rl.Rectangle(hx, hy + 18 * sc, hud_w, 7 * sc)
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

                # Status tags if active
                tags = []
                if lane.dummy.state == State.STUN or lane.dummy.stun_t > 0.05:
                    tags.append(("STUNNED", config.GOLD))
                if lane.dummy.burn_t > 0.05:
                    tags.append(("BURNING", config.RED_ACCENT))
                if lane.dummy.airborne:
                    tags.append(("AIRBORNE", config.CYAN_ACCENT))
                for ti, (tl, tc) in enumerate(tags[:2]):
                    text(hf, tl, hx + hud_w, bar.y + 14 * sc + ti * 18 * sc, 11 * sc, C(tc),
                         spacing=1.0, shadow=False, align="right")

                # Floating damage numbers
                for pop in lane.dmg_pops:
                    spos = rl.get_world_to_screen_ex(rl.Vector3(pop[0], pop[1], pop[2]), lane.cam, rw, rh)
                    text(hf, f"-{pop[3]}", vp.x + spos.x, vp.y + spos.y - pop[5] * sc,
                         20 * sc, C(bcol, pop[4]), spacing=1.0, align="center")

                rl.end_scissor_mode()

            rl.draw_rectangle_rounded_lines_ex(vp, 0.03, 6, 1.4, C(bcol, 0.72))

            # Skill switcher tabs ([LMB] / [E] / [Q])
            meta_skills = SHOWCASE_META[kind]["skills"]
            for s_i in range(3):
                sr = self.slot_rects[s_i]
                act = s_i == self.slot
                scol = SLOT_COLORS[s_i]
                draw_aero_panel(sr, alpha=0.95 if act else 0.58, accent=scol,
                                tint="aqua" if act else "wood", roundness=0.20, glow=0.85 if act else 0.0)
                inner_tw = max(40.0, sr.width - 18 * sc)
                tag_str = SLOT_TAGS[s_i]
                tag_sz = fit_size(hf, tag_str, 10 * sc, inner_tw, 0.8)
                if measure(hf, tag_str, tag_sz, 0.8).x > inner_tw:
                    tag_str = ellipsize(hf, tag_str, tag_sz, inner_tw, 0.8)
                text(hf, tag_str, sr.x + 9 * sc, sr.y + 9 * sc, tag_sz,
                     C(scol if act else config.TEXT_DIM), spacing=0.8, shadow=False)
                stitle = meta_skills[s_i]["title"].upper()
                tsz = fit_size(hf, stitle, 11 * sc, inner_tw, 0.8)
                if measure(hf, stitle, tsz, 0.8).x > inner_tw:
                    stitle = ellipsize(hf, stitle, tsz, inner_tw, 0.8)
                text(hf, stitle, sr.x + 9 * sc, sr.y + 29 * sc, tsz,
                     C(config.TEXT if act else config.TEXT_DIM), spacing=0.8)

            # Larger crisp summary + numeric metrics below skill tabs
            cur_sk = meta_skills[self.slot]
            sum_y = self.slot_rects[0].y + self.slot_rects[0].height + 14 * sc
            msz = fit_size(hf, cur_sk["metrics"], 13.5 * sc, vp.width - 8 * sc, 0.9)
            text(hf, cur_sk["metrics"], vp.x + 4 * sc, sum_y, msz, C(SLOT_COLORS[self.slot]), spacing=0.9)
            desc_fs = 14.5 * sc if vp.width >= 480 else 12.0 * sc
            desc_lines = wrap_text(bf, cur_sk["desc"], desc_fs, vp.width - 8 * sc, 0.9)
            if len(desc_lines) > 3:
                desc_fs = max(11.0, desc_fs - 2.0)
                desc_lines = wrap_text(bf, cur_sk["desc"], desc_fs, vp.width - 8 * sc, 0.9)
            for j, ln in enumerate(desc_lines[:3]):
                text(bf, ln, vp.x + 4 * sc, sum_y + 26 * sc + j * desc_fs * 1.52, desc_fs,
                     C(config.TEXT), spacing=0.9)

        # 3. Right Compact 2x2 Stats + Large CHAOS/STANDARD Movement Board
        draw_aero_panel(right, alpha=0.90, accent=INLAY_BRASS, tint="wood", roundness=0.05)
        pad = 16 * sc
        sy = right.y + 18 * sc
        dmg_txt = "12-48" if kind is Kind.ELEPHANT else f"{int(dkit.damage)}"
        dmg_frac = (48.0 if kind is Kind.ELEPHANT else float(dkit.damage)) / 50.0
        bars = [
            ("HEALTH", f"{st.max_hp}", st.max_hp / 400.0, config.RED_ACCENT),
            ("ATTACK", dmg_txt, dmg_frac, config.GOLD),
            ("SPEED", f"{dkit.move:g}x", dkit.move / 2.0, config.CYAN_ACCENT),
            ("DASH", f"{dkit.dash:g}x", dkit.dash / 2.0, (90, 225, 175, 255)),
        ]
        bar_w = right.width - pad * 2
        cell_gap = 14 * sc
        cell_w = (bar_w - cell_gap) * 0.5
        for bi, (lbl, val, frac, col) in enumerate(bars):
            col_i = bi % 2
            row_i = bi // 2
            cx0 = right.x + pad + col_i * (cell_w + cell_gap)
            cy0 = sy + row_i * 42 * sc
            lsz = fit_size(hf, lbl, 10.5 * sc, cell_w * 0.52, 0.8)
            vsz = fit_size(hf, val, 11.5 * sc, cell_w * 0.44, 0.8)
            text(hf, lbl, cx0, cy0, lsz, C(config.TEXT_DIM), spacing=0.8, shadow=False)
            text(hf, val, cx0 + cell_w, cy0, vsz, C(col), spacing=0.8, shadow=False, align="right")
            by = cy0 + 18 * sc
            rl.draw_rectangle_rounded(rl.Rectangle(cx0, by, cell_w, 8 * sc), 1.0, 4, C((12, 16, 22), 0.9))
            rl.draw_rectangle_rounded(
                rl.Rectangle(cx0, by, cell_w * max(0.08, min(1.0, frac)), 8 * sc),
                1.0, 4, C(col, 0.92),
            )
        sy += 86 * sc

        # Divider + Dual Movement Boards (CHAOS + STANDARD simultaneously; Dragon is CHAOS ONLY)
        glow_line(right.x + right.width * 0.5, sy, bar_w, config.RED_ACCENT, config.CYAN_ACCENT, 0.45)
        sy += 12 * sc
        self.mode_rects = []

        legend_h = 30.0 * sc
        avail_total_h = max(140.0, (right.y + right.height - legend_h - 10.0 * sc) - sy)

        def _draw_board_slot(slot_top: float, slot_h: float, label: str, tag: str, col, unrestricted: bool) -> rl.Rectangle:
            hdr_h = 24.0 * sc
            # Crisp colored pill badge for the ruleset title
            pill_fs = max(10.0, 11.5 * sc)
            pm = measure(hf, label, pill_fs, 0.8)
            pw = pm.x + 16.0 * sc
            pr = rl.Rectangle(right.x + pad, slot_top, pw, hdr_h)
            rl.draw_rectangle_rounded(pr, 0.35, 6, C(col, 0.22))
            rl.draw_rectangle_rounded_lines_ex(pr, 0.35, 6, 1.0, C(col, 0.88))
            text(hf, label, pr.x + pr.width * 0.5, pr.y + (pr.height - pm.y) * 0.5,
                 pill_fs, C(col), spacing=0.8, shadow=False, align="center")
            if tag:
                rem_w = max(40.0, bar_w - pw - 10.0 * sc)
                tsz = fit_size(hf, tag, 10.0 * sc, rem_w, 0.8)
                tm = measure(hf, tag, tsz, 0.8)
                text(hf, tag, right.x + right.width - pad, slot_top + (hdr_h - tm.y) * 0.5,
                     tsz, C(config.TEXT_DIM), spacing=0.8, shadow=False, align="right")

            b_avail_h = max(80.0, slot_h - hdr_h - 8.0 * sc)
            bw = min(bar_w, b_avail_h / board_height(1.0))
            bh = board_height(bw)
            by_b = slot_top + hdr_h + 6.0 * sc + max(0.0, (b_avail_h - bh) * 0.45)
            brect = rl.Rectangle(right.x + (right.width - bw) * 0.5, by_b, bw, bh)
            b, focus = _demo_board(kind, unrestricted)
            targets = game_rules.piece_targets(b, *focus, unrestricted=unrestricted)
            moves = [t for t in targets if b.get(*t) is None]
            caps = [t for t in targets if b.get(*t) is not None]
            draw_mini_board(self.app.font, brect, b, moves, caps, focus=focus)
            return brect

        if kind is Kind.QUEEN:
            # Dragon only exists via Soldier promotion in Chaos mode (no Standard Xiangqi board)
            last_rect = _draw_board_slot(sy, avail_total_h, "CHAOS ONLY", "PROMOTION", config.CYAN_ACCENT, True)
        else:
            slot_gap = 12.0 * sc
            slot_h = max(110.0, (avail_total_h - slot_gap) * 0.5)
            chaos_tag = "PROMOTES AT TOP" if kind is Kind.SOLDIER else ""
            _draw_board_slot(sy, slot_h, "CHAOS", chaos_tag, config.CYAN_ACCENT, True)
            last_rect = _draw_board_slot(sy + slot_h + slot_gap, slot_h, "STANDARD", "", config.GOLD, False)

        # Shared minimal legend dots anchored cleanly at the bottom of the panel
        ly = right.y + right.height - 28.0 * sc
        lx0 = right.x + pad + 12.0 * sc
        rl.draw_circle_v(rl.Vector2(lx0, ly + 6 * sc), 4.5 * sc, C(config.GOLD))
        text(bf, "MOVE", lx0 + 12 * sc, ly, 12 * sc, C(config.TEXT_DIM), spacing=1.0, shadow=False)
        lx1 = right.x + right.width * 0.52
        rl.draw_ring(rl.Vector2(lx1, ly + 6 * sc), 3.8 * sc, 5.6 * sc, 0, 360, 20, C(config.RED_ACCENT))
        text(bf, "CAPTURE", lx1 + 12 * sc, ly, 12 * sc, C(config.TEXT_DIM), spacing=1.0, shadow=False)
