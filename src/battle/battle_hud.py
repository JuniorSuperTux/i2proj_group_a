"""
Battle HUD overlay (CLAUDE.md §11.1–11.4).

Layout (no bar backgrounds — everything floats directly over the 3D arena):

    [PLAYER GEL HP BAR]          02:45          [ENEMY GEL HP BAR]

                              3D ARENA

    [ULT] (100/100)                      [BASIC] [SPECIAL] [BLOCK/DASH]

Keybinds are drawn over each ability icon and replaced by a "X.X" cooldown
countdown while the ability is cooling down.
"""

from __future__ import annotations

import math
import os

import pyray as pr
from raylib import ffi

from src.battle.battle_state import AbilitySlot, BattleResult, BattleState, FighterStatus, UltGauge
from src.battle.combat_data import LOW_HP_VIGNETTE_THRESHOLD, Team
from src.ui.text import FontSet, draw_text

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHADER_DIR = os.path.join(_ROOT, "assets", "shaders")

# ── Palette ──────────────────────────────────────────────────────────────────
WHITE = (230, 235, 245, 255)
MUTED = (130, 138, 160, 255)
GOLD = (255, 196, 120, 255)
CRIMSON = (255, 42, 75, 255)
CYAN = (0, 229, 255, 255)
ICON_BG = (12, 12, 20, 190)

# Gel colour sets: (deep, base, highlight, rim)
GEL_RED = ((90, 0, 18), (205, 22, 52), (255, 120, 140), CRIMSON)
GEL_BLACK = ((0, 40, 52), (34, 38, 52), (150, 205, 225), CYAN)

TEAM_ACCENT = {Team.RED: CRIMSON, Team.BLACK: CYAN}
TEAM_GEL = {Team.RED: GEL_RED, Team.BLACK: GEL_BLACK}


def _a(c, alpha: float):
    return (c[0], c[1], c[2], max(0, min(255, int(alpha))))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _rect(x, y, w, h) -> pr.Rectangle:
    return pr.Rectangle(x, y, max(0.0, w), max(0.0, h))


class _BarAnim:
    """Smoothed HP display: fill eases quickly, white 'ghost' trails behind."""

    def __init__(self, ratio: float) -> None:
        self.fill = ratio
        self.ghost = ratio
        self.ghost_hold = 0.0
        self.hit_flash = 0.0

    def update(self, target: float, dt: float) -> None:
        if target < self.fill - 1e-4:
            self.ghost_hold = 0.45
            self.hit_flash = 1.0
        self.fill = _lerp(self.fill, target, min(1.0, dt * 14.0))
        if target > self.ghost:            # heals: ghost snaps up
            self.ghost = target
        elif self.ghost_hold > 0.0:
            self.ghost_hold -= dt
        else:
            self.ghost = max(target, self.ghost - dt * 0.6)
        self.hit_flash = max(0.0, self.hit_flash - dt * 3.0)


class BattleHUD:
    def __init__(self, fonts: FontSet, state: BattleState) -> None:
        self.fonts = fonts
        self._player_bar = _BarAnim(state.player.hp_ratio)
        self._enemy_bar = _BarAnim(state.enemy.hp_ratio)
        self._press_flash: dict[str, float] = {}
        self._deny_flash: dict[str, float] = {}
        self._toast: tuple[str, float] | None = None
        self._vignette_level = 0.0

        self.vignette = pr.load_shader(os.path.join(SHADER_DIR, "base.vs"),
                                       os.path.join(SHADER_DIR, "low_hp_vignette.fs"))
        self._loc_time = pr.get_shader_location(self.vignette, "u_time")
        self._loc_res = pr.get_shader_location(self.vignette, "u_resolution")
        self._loc_int = pr.get_shader_location(self.vignette, "u_intensity")
        self._fbuf = ffi.new("float *", 0.0)
        self._v2buf = ffi.new("float[2]", [1.0, 1.0])

    def unload(self) -> None:
        pr.unload_shader(self.vignette)

    def reset(self, state: BattleState) -> None:
        self._player_bar = _BarAnim(state.player.hp_ratio)
        self._enemy_bar = _BarAnim(state.enemy.hp_ratio)
        self._press_flash.clear()
        self._deny_flash.clear()
        self._toast = None

    # ── Events from the scene ───────────────────────────────────────────────
    def notify_pressed(self, key: str, accepted: bool) -> None:
        (self._press_flash if accepted else self._deny_flash)[key] = 1.0

    def toast(self, text: str, duration: float = 2.5) -> None:
        self._toast = (text, duration)

    # ── Per-frame ───────────────────────────────────────────────────────────
    def update(self, state: BattleState, dt: float) -> None:
        self._player_bar.update(state.player.hp_ratio, dt)
        self._enemy_bar.update(state.enemy.hp_ratio, dt)
        for d in (self._press_flash, self._deny_flash):
            for k in list(d):
                d[k] -= dt * 4.0
                if d[k] <= 0.0:
                    del d[k]
        if self._toast:
            text, remaining = self._toast
            self._toast = (text, remaining - dt) if remaining - dt > 0 else None

        # Vignette eases in/out instead of popping at the 30% threshold.
        target = 0.0
        if state.player.is_low_hp:
            r = state.player.hp_ratio / LOW_HP_VIGNETTE_THRESHOLD   # 1 → 0
            target = 0.45 + 0.55 * (1.0 - r)
        elif not state.player.alive:
            target = 1.0
        self._vignette_level = _lerp(self._vignette_level, target, min(1.0, dt * 4.0))

    def draw(self, state: BattleState, t: float) -> None:
        sw, sh = pr.get_screen_width(), pr.get_screen_height()
        s = min(sw / 1280.0, sh / 720.0)

        self._draw_vignette(t)
        self._draw_top(state, sw, s, t)
        self._draw_bottom(state, sw, sh, s, t)
        if self._toast:
            self._draw_toast(sw, s)
        if state.finished:
            self._draw_result(state, sw, sh, s, t)

    # ── Low-HP vignette ─────────────────────────────────────────────────────
    def _draw_vignette(self, t: float) -> None:
        if self._vignette_level < 0.005:
            return
        self._fbuf[0] = t
        pr.set_shader_value(self.vignette, self._loc_time, self._fbuf,
                            pr.ShaderUniformDataType.SHADER_UNIFORM_FLOAT)
        self._fbuf[0] = self._vignette_level
        pr.set_shader_value(self.vignette, self._loc_int, self._fbuf,
                            pr.ShaderUniformDataType.SHADER_UNIFORM_FLOAT)
        self._v2buf[0] = float(pr.get_render_width())
        self._v2buf[1] = float(pr.get_render_height())
        pr.set_shader_value(self.vignette, self._loc_res, self._v2buf,
                            pr.ShaderUniformDataType.SHADER_UNIFORM_VEC2)
        pr.begin_shader_mode(self.vignette)
        pr.draw_rectangle(0, 0, pr.get_screen_width(), pr.get_screen_height(), pr.WHITE)
        pr.end_shader_mode()

    # ── Top row: HP bars + timer ────────────────────────────────────────────
    def _draw_top(self, state: BattleState, sw: int, s: float, t: float) -> None:
        margin = 32 * s
        bar_w = min(440 * s, sw * 0.34)
        bar_h = 24 * s
        label_h = 30 * s
        y = 22 * s

        self._draw_fighter_header(state.player, margin, y, bar_w, s, mirrored=False)
        self._draw_gel_bar(_rect(margin, y + label_h, bar_w, bar_h), state.player,
                           self._player_bar, t, mirrored=False, s=s)

        ex = sw - margin - bar_w
        self._draw_fighter_header(state.enemy, ex, y, bar_w, s, mirrored=True)
        self._draw_gel_bar(_rect(ex, y + label_h, bar_w, bar_h), state.enemy,
                           self._enemy_bar, t, mirrored=True, s=s)

        self._draw_timer(state, sw / 2, y - 4 * s, s, t)

    def _draw_fighter_header(self, f: FighterStatus, x: float, y: float, w: float,
                             s: float, mirrored: bool) -> None:
        accent = TEAM_ACCENT[f.team]
        glyph = f.stats.glyph(f.team)
        size = 24 * s
        name = f.stats.display_name
        role = f.role.value
        latin = self.fonts.latin
        if not mirrored:
            cx = x
            if self.fonts.has_cjk:
                gw, _ = draw_text(self.fonts.cjk, glyph, cx, y, size, accent, shadow=2)
                cx += gw + 8 * s
            nw, _ = draw_text(latin, name, cx, y + 1 * s, size * 0.92, WHITE, spacing=2 * s, shadow=2)
            draw_text(latin, role, cx + nw + 10 * s, y + 7 * s, size * 0.55, _a(accent, 200), spacing=2 * s)
        else:
            cx = x + w
            if self.fonts.has_cjk:
                gw, _ = draw_text(self.fonts.cjk, glyph, cx, y, size, accent, anchor="tr", shadow=2)
                cx -= gw + 8 * s
            nw, _ = draw_text(latin, name, cx, y + 1 * s, size * 0.92, WHITE, anchor="tr",
                              spacing=2 * s, shadow=2)
            draw_text(latin, role, cx - nw - 10 * s, y + 7 * s, size * 0.55, _a(accent, 200),
                      anchor="tr", spacing=2 * s)

    def _draw_gel_bar(self, r: pr.Rectangle, f: FighterStatus, anim: _BarAnim, t: float,
                      mirrored: bool, s: float) -> None:
        deep, base, hi, rim = TEAM_GEL[f.team]
        low = f.is_low_hp
        pulse = 0.5 + 0.5 * math.sin(t * 8.0) if low else 0.0
        roundness, seg = 1.0, 16

        # Outer emissive glow + translucent trough.
        glow_a = 40 + 60 * pulse + 80 * anim.hit_flash
        pr.draw_rectangle_rounded(_rect(r.x - 4 * s, r.y - 4 * s, r.width + 8 * s, r.height + 8 * s),
                                  roundness, seg, _a(rim, glow_a * 0.5))
        pr.draw_rectangle_rounded(r, roundness, seg, (4, 4, 6, 215))

        def span(frac: float) -> pr.Rectangle:
            w = r.width * frac
            x = r.x + r.width - w if mirrored else r.x
            return _rect(x, r.y, w, r.height)

        # Ghost (recent damage) trail.
        if anim.ghost > anim.fill + 0.002:
            pr.draw_rectangle_rounded(span(anim.ghost), roundness, seg, (255, 240, 230, 105))

        if anim.fill > 0.002:
            fr = span(anim.fill)
            pr.draw_rectangle_rounded(fr, roundness, seg, _a(deep, 255))
            inset = 2 * s
            core = _rect(fr.x + inset, fr.y + inset, fr.width - 2 * inset, fr.height - 2 * inset)
            core_col = tuple(int(_lerp(base[i], hi[i], 0.25 * pulse)) for i in range(3))
            pr.draw_rectangle_rounded(core, roundness, seg, _a(core_col, 255))
            # Glossy gel highlight band along the top.
            gloss = _rect(core.x + 3 * s, core.y + 1 * s, core.width - 6 * s, core.height * 0.38)
            pr.draw_rectangle_rounded(gloss, roundness, seg, _a(hi, 95))
            # Suspended bubbles drifting inside the gel.
            pr.begin_scissor_mode(int(core.x), int(core.y), int(core.width) + 1, int(core.height) + 1)
            for i in range(7):
                phase = (t * (0.08 + 0.03 * i) + i * 0.137) % 1.0
                bx = core.x + core.width * (1.0 - phase if mirrored else phase)
                by = core.y + core.height * (0.55 + 0.25 * math.sin(t * 1.7 + i * 2.1))
                pr.draw_circle_v(pr.Vector2(bx, by), (1.5 + (i % 3)) * s, _a(hi, 70))
            pr.end_scissor_mode()
            # Bright meniscus at the leading edge.
            mx = fr.x if mirrored else fr.x + fr.width
            mx += (3 * s) if mirrored else (-3 * s)
            pr.draw_rectangle_rec(_rect(mx - 1 * s, fr.y + 3 * s, 2 * s, fr.height - 6 * s), _a(hi, 200))

        # Hit flash wash + rim.
        if anim.hit_flash > 0.0:
            pr.draw_rectangle_rounded(r, roundness, seg, (255, 255, 255, int(70 * anim.hit_flash)))
        pr.draw_rectangle_rounded_lines_ex(r, roundness, seg, max(1.0, 1.5 * s),
                                           _a(rim, 150 + 100 * pulse))

        txt = f"{int(math.ceil(f.hp))}/{f.max_hp}"
        draw_text(self.fonts.latin, txt, r.x + r.width / 2, r.y + r.height / 2 + 1 * s,
                  r.height * 0.78, WHITE, anchor="mc", spacing=1.5 * s, shadow=2)

    def _draw_timer(self, state: BattleState, cx: float, y: float, s: float, t: float) -> None:
        remaining = state.time_remaining
        secs = int(math.ceil(remaining))
        text = f"{secs // 60:02d}:{secs % 60:02d}"
        urgent = remaining <= 10.0 and not state.finished
        color = WHITE
        size = 46 * s
        if urgent:
            p = 0.5 + 0.5 * math.sin(t * 10.0)
            color = (255, int(_lerp(230, 60, p)), int(_lerp(235, 80, p)), 255)
            size *= 1.0 + 0.06 * p
        elif remaining <= 30.0:
            color = GOLD
        draw_text(self.fonts.latin, text, cx, y, size, color, anchor="tc", spacing=3 * s, shadow=3)
        # Emissive underline (spec button glow style).
        lw = 70 * s
        ly = y + 52 * s
        pr.draw_rectangle_gradient_h(int(cx - lw), int(ly), int(lw), max(1, int(2 * s)), (255, 42, 75, 0), _a(CRIMSON, 220))
        pr.draw_rectangle_gradient_h(int(cx), int(ly), int(lw), max(1, int(2 * s)), _a(CYAN, 220), (0, 229, 255, 0))
        draw_text(self.fonts.latin, state.arena_kind.value, cx, ly + 8 * s, 12 * s, MUTED,
                  anchor="tc", spacing=3 * s)

    # ── Bottom row: ult + abilities ─────────────────────────────────────────
    def _draw_bottom(self, state: BattleState, sw: int, sh: int, s: float, t: float) -> None:
        margin = 32 * s
        accent = TEAM_ACCENT[state.player.team]

        # Ultimate (bottom-left).
        ur = 46 * s
        ucx, ucy = margin + ur, sh - margin - ur - 4 * s
        self._draw_ult(state.ult, ucx, ucy, ur, s, t, accent)
        tx = ucx + ur + 16 * s
        draw_text(self.fonts.latin, "ULTIMATE", tx, ucy - 20 * s, 13 * s, MUTED, spacing=3 * s)
        pts = f"({int(state.ult.points)}/{state.ult.cost})"
        draw_text(self.fonts.latin, pts, tx, ucy - 2 * s, 22 * s,
                  GOLD if state.ult.full else WHITE, spacing=1.5 * s, shadow=2)

        # Abilities (bottom-right).
        size = 74 * s
        gap = 14 * s
        n = len(state.abilities)
        x0 = sw - margin - n * size - (n - 1) * gap
        y0 = sh - margin - size
        for i, slot in enumerate(state.abilities):
            self._draw_ability(slot, i, x0 + i * (size + gap), y0, size, s, t, accent)

    def _draw_ult(self, ult: UltGauge, cx: float, cy: float, r: float, s: float, t: float, accent) -> None:
        c = pr.Vector2(cx, cy)
        full = ult.full
        pulse = 0.5 + 0.5 * math.sin(t * 4.0)
        flash = self._press_flash.get("ULT", 0.0)
        deny = self._deny_flash.get("ULT", 0.0)

        if full:
            pr.draw_circle_v(c, r + 10 * s * (0.6 + 0.4 * pulse), _a(GOLD, 35 + 35 * pulse))
        pr.draw_circle_v(c, r, ICON_BG)
        # Charge ring.
        ring_in, ring_out = r - 6 * s, r
        pr.draw_ring(c, ring_in, ring_out, 0, 360, 64, (40, 40, 55, 220))
        if ult.fraction > 0.0:
            col = GOLD if full else accent
            pr.draw_ring(c, ring_in, ring_out, -90, -90 + 360 * ult.fraction, 64, _a(col, 255))

        # Sun-burst glyph.
        glyph_col = _a(GOLD if full else MUTED, 255 if full else 110)
        rot = t * (0.8 if full else 0.15)
        for k in range(8):
            ang = rot + k * math.pi / 4
            p0 = pr.Vector2(cx + math.cos(ang) * r * 0.30, cy + math.sin(ang) * r * 0.30)
            p1 = pr.Vector2(cx + math.cos(ang) * r * 0.62, cy + math.sin(ang) * r * 0.62)
            pr.draw_line_ex(p0, p1, 3 * s, glyph_col)
        pr.draw_circle_v(c, r * 0.22, glyph_col)

        if flash > 0:
            pr.draw_circle_v(c, r, (255, 255, 255, int(120 * flash)))
        if deny > 0:
            pr.draw_ring(c, r, r + 3 * s, 0, 360, 64, _a(CRIMSON, 255 * deny))

        # Keybind overlay on top of the icon.
        self._draw_keycap(ult.keybind, cx, cy, s, dim=not full)

    def _draw_ability(self, slot: AbilitySlot, idx: int, x: float, y: float, size: float,
                      s: float, t: float, accent) -> None:
        r = _rect(x, y, size, size)
        ready = slot.ready
        flash = self._press_flash.get(slot.label, 0.0)
        deny = self._deny_flash.get(slot.label, 0.0)
        roundness = 0.22

        draw_text(self.fonts.latin, slot.label, x + size / 2, y - 8 * s, 12 * s,
                  WHITE if ready else MUTED, anchor="bc", spacing=2.5 * s, shadow=1)

        pr.draw_rectangle_rounded(r, roundness, 10, ICON_BG)
        self._draw_ability_glyph(idx, x + size / 2, y + size / 2, size, s, _a(accent, 150 if ready else 60))

        if not ready:
            # Vertical wipe: dark curtain shrinks downward as the cooldown elapses.
            h = size * slot.cooldown_fraction
            pr.begin_scissor_mode(int(x), int(y + size - h), int(size) + 1, int(h) + 1)
            pr.draw_rectangle_rounded(r, roundness, 10, (0, 0, 0, 170))
            pr.end_scissor_mode()
            edge_y = y + size - h
            pr.draw_line_ex(pr.Vector2(x + 4 * s, edge_y), pr.Vector2(x + size - 4 * s, edge_y),
                            max(1.0, 1.5 * s), _a(accent, 200))

        border = _a(accent, 230) if ready else (70, 72, 90, 220)
        pr.draw_rectangle_rounded_lines_ex(r, roundness, 10, max(1.0, 2 * s), border)
        if ready:
            # Emissive glow underline indicator.
            uy = y + size + 6 * s
            pr.draw_rectangle_rounded(_rect(x + size * 0.2, uy, size * 0.6, 3 * s), 1.0, 6, _a(accent, 200))
        if flash > 0:
            pr.draw_rectangle_rounded(r, roundness, 10, (255, 255, 255, int(110 * flash)))
        if deny > 0:
            pr.draw_rectangle_rounded_lines_ex(r, roundness, 10, 3 * s, _a(CRIMSON, 255 * deny))

        cx, cy = x + size / 2, y + size / 2
        if ready:
            self._draw_keycap(slot.keybind, cx, cy, s)
        else:
            draw_text(self.fonts.latin, f"{slot.remaining:.1f}", cx, cy + 1 * s, 26 * s, WHITE,
                      anchor="mc", spacing=1 * s, shadow=2)

    def _draw_ability_glyph(self, idx: int, cx: float, cy: float, size: float, s: float, col) -> None:
        k = size * 0.28
        th = 4 * s
        if idx == 0:      # BASIC: twin slash
            for off in (-0.25, 0.25):
                pr.draw_line_ex(pr.Vector2(cx - k + off * k, cy + k), pr.Vector2(cx + k + off * k, cy - k), th, col)
        elif idx == 1:    # SPECIAL: four-point star
            pts = []
            for j in range(8):
                ang = -math.pi / 2 + j * math.pi / 4
                rr = k * (1.1 if j % 2 == 0 else 0.38)
                pts.append(pr.Vector2(cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
            for j in range(8):
                pr.draw_line_ex(pts[j], pts[(j + 1) % 8], th * 0.8, col)
        else:             # BLOCK/DASH: shield + dash chevron
            top, bot = cy - k, cy + k
            pr.draw_line_ex(pr.Vector2(cx - k * 0.8, top), pr.Vector2(cx + k * 0.8, top), th, col)
            pr.draw_line_ex(pr.Vector2(cx - k * 0.8, top), pr.Vector2(cx - k * 0.8, cy), th, col)
            pr.draw_line_ex(pr.Vector2(cx + k * 0.8, top), pr.Vector2(cx + k * 0.8, cy), th, col)
            pr.draw_line_ex(pr.Vector2(cx - k * 0.8, cy), pr.Vector2(cx, bot), th, col)
            pr.draw_line_ex(pr.Vector2(cx + k * 0.8, cy), pr.Vector2(cx, bot), th, col)

    def _draw_keycap(self, label: str, cx: float, cy: float, s: float, dim: bool = False) -> None:
        size = (20 if len(label) <= 3 else 15) * s
        w, h = pr.measure_text_ex(self.fonts.latin, label, size, 1.5 * s).x, size
        pad_x, pad_y = 8 * s, 4 * s
        cap = _rect(cx - w / 2 - pad_x, cy - h / 2 - pad_y, w + 2 * pad_x, h + 2 * pad_y)
        pr.draw_rectangle_rounded(cap, 0.35, 8, (0, 0, 0, 150 if not dim else 110))
        pr.draw_rectangle_rounded_lines_ex(cap, 0.35, 8, max(1.0, 1 * s), (255, 255, 255, 60 if dim else 110))
        draw_text(self.fonts.latin, label, cx, cy + 1 * s, size, MUTED if dim else WHITE,
                  anchor="mc", spacing=1.5 * s)

    # ── Toast & result ──────────────────────────────────────────────────────
    def _draw_toast(self, sw: int, s: float) -> None:
        text, remaining = self._toast
        alpha = min(1.0, remaining / 0.5) * 255
        draw_text(self.fonts.latin, text, sw / 2, 118 * s, 16 * s, _a((32, 220, 130), alpha),
                  anchor="tc", spacing=4 * s, shadow=2)

    def _draw_result(self, state: BattleState, sw: int, sh: int, s: float, t: float) -> None:
        pr.draw_rectangle(0, 0, sw, sh, (3, 3, 5, 150))
        winner = state.winner
        player_won = winner is state.player
        headline = "VICTORY" if player_won else "DEFEAT"
        color = TEAM_ACCENT[state.player.team] if player_won else (180, 180, 190, 255)
        reason = {
            BattleResult.ATTACKER_WINS: "ATTACKER ELIMINATED THE DEFENDER",
            BattleResult.DEFENDER_WINS: "DEFENDER ELIMINATED THE ATTACKER",
            BattleResult.DEFENDER_SURVIVED: "DEFENDER SURVIVED 3:00  -  ATTACKER SHATTERED",
        }.get(state.result, "")
        cy = sh * 0.42
        draw_text(self.fonts.latin, headline, sw / 2, cy, 84 * s, color, anchor="mc", spacing=10 * s, shadow=4)
        draw_text(self.fonts.latin, reason, sw / 2, cy + 64 * s, 18 * s, WHITE, anchor="mc", spacing=4 * s, shadow=2)
        a = 140 + 100 * math.sin(t * 3.0)
        draw_text(self.fonts.latin, "[ENTER] RESTART      [ESC] EXIT", sw / 2, cy + 110 * s, 14 * s,
                  _a(MUTED, a), anchor="mc", spacing=3 * s)
