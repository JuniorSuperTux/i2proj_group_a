"""Arena battle HUD (CLAUDE.md 13.1-13.2), in the frameless house style of the
board HUD (Section 2.1): text floats over the scene, the serif title face for
big numbers, spaced capitals for labels, crimson -> cyan glow lines, gold inlay
rings borrowed from the pieces.

    [GLYPH NAME ROLE]              03:00              [ROLE NAME GLYPH]
    [RED GEL HP BAR]          RIVERSIDE ARENA          [BLACK GEL HP BAR]

                               3D ARENA

    (Q) ULTIMATE (100/100)          (LMB BASIC) (E SPECIAL) (RMB BLOCK) (SHIFT DASH)

Keybinds sit on top of each ability medallion and are replaced by an "X.X"
countdown while it cools down. No bar backgrounds: empty HUD regions show the
arena.
"""

from __future__ import annotations

import math

import pyray as rl

from .. import config
from ..core.tween import damp
from ..game.pieces import Side
from ..render.assets import INLAY_GOLD
from ..render.gl import ShaderProgram, draw_fullscreen_quad
from ..ui.widgets import C, Toasts, glow_line, glow_text, measure, text, ui_scale
from .state import AbilitySlot, BattleResult, BattleState, FighterStatus, UltGauge

# Gel colour sets per side: (deep, base, highlight, rim)
GEL = {
    Side.RED: ((90, 0, 18), (205, 22, 52), (255, 120, 140), config.RED_ACCENT),
    Side.BLACK: ((0, 40, 52), (34, 38, 52), (150, 205, 225), config.CYAN_ACCENT),
}
MEDALLION = (14, 10, 10, 200)


def side_color(side: Side):
    return config.RED_ACCENT if side is Side.RED else config.CYAN_ACCENT


def _rgba(c, a: float):
    return rl.Color(int(c[0]), int(c[1]), int(c[2]), int(max(0.0, min(255.0, a))))


class _BarAnim:
    """Smoothed HP display: fill eases quickly, a white "ghost" trails damage."""

    def __init__(self, ratio: float) -> None:
        self.fill = self.ghost = ratio
        self.hold = 0.0
        self.flash = 0.0

    def update(self, target: float, dt: float) -> None:
        if target < self.fill - 1e-4:
            self.hold, self.flash = 0.45, 1.0
        self.fill = damp(self.fill, target, 14.0, dt)
        if target > self.ghost:
            self.ghost = target
        elif self.hold > 0.0:
            self.hold -= dt
        else:
            self.ghost = max(target, self.ghost - dt * 0.6)
        self.flash = max(0.0, self.flash - dt * 3.0)


class BattleHUD:
    def __init__(self, fonts, state: BattleState) -> None:
        self.fonts = fonts
        self.toasts = Toasts()
        self.vignette = ShaderProgram(None, "low_hp_vignette.fs")
        self.reset(state)

    def reset(self, state: BattleState) -> None:
        self._bars = {"player": _BarAnim(state.player.hp_ratio), "enemy": _BarAnim(state.enemy.hp_ratio)}
        self._press: dict[str, float] = {}
        self._deny: dict[str, float] = {}
        self._vig = 0.0
        self.toasts.items.clear()

    def unload(self) -> None:
        self.vignette.unload()

    def notify_pressed(self, key: str, accepted: bool) -> None:
        (self._press if accepted else self._deny)[key] = 1.0

    def toast(self, title: str, sub: str = "", color=config.GOLD, life: float = 2.2) -> None:
        self.toasts.push(title, sub, color, life)

    # -- update --------------------------------------------------------------------
    def update(self, state: BattleState, dt: float) -> None:
        self._bars["player"].update(state.player.hp_ratio, dt)
        self._bars["enemy"].update(state.enemy.hp_ratio, dt)
        for d in (self._press, self._deny):
            for k in list(d):
                d[k] -= dt * 4.0
                if d[k] <= 0.0:
                    del d[k]
        self.toasts.update(dt)
        # Gradual (19.9): dimming and blood build up continuously as HP drains.
        target = 1.0 if not state.player.alive else (1.0 - state.player.hp_ratio)
        self._vig = damp(self._vig, target, 3.0, dt)

    # -- draw ----------------------------------------------------------------------
    def draw(self, state: BattleState, t: float, overlay: dict | None = None) -> None:
        """`overlay`: {phase, countdown, waiting, waiting_text, verdict, reason, networked, forfeited}."""
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        ov = overlay or {}
        phase = ov.get("phase")
        self._draw_vignette(w, h, t)
        self._draw_top(state, w, sc, t)
        self._draw_bottom(state, w, h, sc, t)
        if phase == "fight" and ov.get("waiting") is None:
            self._reticle(w, h, sc)
            self._kit_overlay(w, h, sc, t, ov)
        self.toasts.draw(self.fonts.ui, w / 2, h * 0.30)
        if phase == "connecting":
            self._banner(w, h, sc, t, "PREPARING THE ARENA", "waiting for your opponent", config.CYAN_ACCENT)
        elif phase == "countdown":
            n = ov.get("countdown", 0.0)
            label = str(int(math.ceil(n))) if n > 0.35 else "FIGHT"
            k = 1.0 + 0.25 * ((math.ceil(n) - n) if n > 0.35 else 0.0)
            glow_text(self.fonts.title, label, w / 2, h * 0.36 - 40 * sc * k, 110 * sc * k, C(config.TEXT),
                      C(config.GOLD if label == "FIGHT" else config.RED_ACCENT), spacing=8)
        if ov.get("waiting") is not None and phase not in ("result", "done"):
            left = max(0.0, 10.0 - ov["waiting"])
            self._banner(w, h, sc, t, ov.get("waiting_text") or "CONNECTION LOST",
                         f"waiting for the connection   ·   {left:.1f} s before forfeit", config.RED_ACCENT,
                         dim=True)
        if phase in ("result", "done") or (state.finished and not ov):
            self._draw_result(state, w, h, sc, t, ov)

    def _kit_overlay(self, w: int, h: int, sc: float, t: float, ov: dict) -> None:
        """Crossbow charge ring, cannon targeting prompt and status badges (19.9)."""
        cx, cy = w / 2, h * 0.46
        charge = ov.get("charge", 0.0)
        if charge > 0.0:
            c = rl.Vector2(cx, cy)
            full = charge >= 0.999
            col = config.GOLD if full else config.CYAN_ACCENT
            rl.draw_ring(c, 26 * sc, 30 * sc, 0, 360, 64, _rgba(config.TEXT_FAINT, 90))
            rl.draw_ring(c, 26 * sc, 30 * sc, -90, -90 + 360 * charge, 64, _rgba(col, 255))
            if full:
                rl.draw_ring(c, 33 * sc, 35 * sc, 0, 360, 64, _rgba(config.GOLD, 120 + 120 * math.sin(t * 12)))
            text(self.fonts.ui, f"{int(charge * 100)}%", cx, cy + 40 * sc, 13 * sc, C(col), spacing=2, align="center")
        if ov.get("targeting"):
            glow_text(self.fonts.title, "SELECT THE BLAST ZONE", cx, h * 0.62, 30 * sc, C(config.TEXT),
                      C(config.GOLD), spacing=4, strength=0.7)
            text(self.fonts.ui, f"LMB  DROP THE BOMB   ·   {ov.get('target_left', 0.0):.1f} s   ·   INVINCIBLE",
                 cx, h * 0.62 + 40 * sc, 14 * sc, C(config.TEXT_DIM), spacing=3, align="center")
        badges = [(lbl, col, v) for lbl, col, v in (("STUNNED", config.GOLD, ov.get("stun", 0.0)),
                                                     ("BURNING", (255, 120, 40), ov.get("burn", 0.0)),
                                                     ("BOOST", (80, 160, 255), ov.get("buff", 0.0))) if v > 0.0]
        y = 104 * sc
        for lbl, col, v in badges:
            text(self.fonts.ui, f"{lbl}  {v:.1f}", 34 * sc, y, 15 * sc, C(col), spacing=3)
            y += 22 * sc

    def _draw_vignette(self, w: int, h: int, t: float) -> None:
        if self._vig < 0.005:
            return
        p = self.vignette
        p.set_float("u_time", t)
        p.set_float("u_intensity", self._vig)
        p.set_vec("u_resolution", (float(rl.get_render_width()), float(rl.get_render_height())))
        rl.begin_shader_mode(p.shader)
        draw_fullscreen_quad(w, h)
        rl.end_shader_mode()

    # top row ------------------------------------------------------------------------
    def _draw_top(self, state: BattleState, w: int, sc: float, t: float) -> None:
        margin = 32 * sc
        bar_w = min(480 * sc, w * 0.32)
        bar_h = 22 * sc
        y = 24 * sc
        self._fighter_header(state.player, margin, y, bar_w, sc, mirrored=False)
        self._gel_bar(rl.Rectangle(margin, y + 46 * sc, bar_w, bar_h), state.player, self._bars["player"], t, False, sc)
        ex = w - margin - bar_w
        self._fighter_header(state.enemy, ex, y, bar_w, sc, mirrored=True)
        self._gel_bar(rl.Rectangle(ex, y + 46 * sc, bar_w, bar_h), state.enemy, self._bars["enemy"], t, True, sc)
        self._timer(state, w / 2, 14 * sc, sc, t)

    def _fighter_header(self, f: FighterStatus, x: float, y: float, bw: float, sc: float, mirrored: bool) -> None:
        font = self.fonts.ui
        col = side_color(f.side)
        glyph = f.stats.glyph(f.side)
        name = f.stats.name
        gx = x + 16 * sc if not mirrored else x + bw - 16 * sc
        glow_text(font, glyph, gx, y - 6 * sc, 34 * sc, C(col), C(col), align="center", strength=0.8)
        if not mirrored:
            nw, _ = text(font, name, x + 42 * sc, y, 22 * sc, C(config.TEXT), spacing=2)
            text(font, f.role.value, x + 52 * sc + nw, y + 6 * sc, 13 * sc, C(config.TEXT_DIM), spacing=3)
        else:
            nw, _ = text(font, name, x + bw - 42 * sc, y, 22 * sc, C(config.TEXT), spacing=2, align="right")
            text(font, f.role.value, x + bw - 52 * sc - nw, y + 6 * sc, 13 * sc, C(config.TEXT_DIM), spacing=3,
                 align="right")

    def _gel_bar(self, r, f: FighterStatus, anim: _BarAnim, t: float, mirrored: bool, sc: float) -> None:
        deep, base, hi, rim = GEL[f.side]
        pulse = 0.5 + 0.5 * math.sin(t * 8.0) if f.is_low_hp else 0.0
        rnd, seg = 1.0, 16

        def span(frac):
            ww = r.width * frac
            return rl.Rectangle(r.x + r.width - ww if mirrored else r.x, r.y, ww, r.height)

        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        rl.draw_rectangle_rounded(rl.Rectangle(r.x - 5 * sc, r.y - 5 * sc, r.width + 10 * sc, r.height + 10 * sc),
                                  rnd, seg, _rgba(rim, 18 + 40 * pulse + 70 * anim.flash))
        rl.end_blend_mode()
        rl.draw_rectangle_rounded(r, rnd, seg, rl.Color(6, 5, 6, 200))
        if anim.ghost > anim.fill + 0.002:
            rl.draw_rectangle_rounded(span(anim.ghost), rnd, seg, rl.Color(255, 240, 225, 105))
        if anim.fill > 0.002:
            fr = span(anim.fill)
            rl.draw_rectangle_rounded(fr, rnd, seg, _rgba(deep, 255))
            ins = 2 * sc
            core = rl.Rectangle(fr.x + ins, fr.y + ins, max(0.0, fr.width - 2 * ins), max(0.0, fr.height - 2 * ins))
            mix = 0.25 * pulse
            rl.draw_rectangle_rounded(core, rnd, seg, _rgba(tuple(base[i] + (hi[i] - base[i]) * mix for i in range(3)), 255))
            gloss = rl.Rectangle(core.x + 3 * sc, core.y + 1 * sc, max(0.0, core.width - 6 * sc), core.height * 0.38)
            rl.draw_rectangle_rounded(gloss, rnd, seg, _rgba(hi, 95))
            rl.begin_scissor_mode(int(core.x), int(core.y), int(core.width) + 1, int(core.height) + 1)
            for i in range(7):
                ph = (t * (0.08 + 0.03 * i) + i * 0.137) % 1.0
                bx = core.x + core.width * (1.0 - ph if mirrored else ph)
                by = core.y + core.height * (0.55 + 0.25 * math.sin(t * 1.7 + i * 2.1))
                rl.draw_circle_v(rl.Vector2(bx, by), (1.5 + i % 3) * sc, _rgba(hi, 70))
            rl.end_scissor_mode()
            mx = fr.x + 3 * sc if mirrored else fr.x + fr.width - 3 * sc
            rl.draw_rectangle_rec(rl.Rectangle(mx - sc, fr.y + 3 * sc, 2 * sc, max(0.0, fr.height - 6 * sc)), _rgba(hi, 200))
        if anim.flash > 0.0:
            rl.draw_rectangle_rounded(r, rnd, seg, rl.Color(255, 255, 255, int(70 * anim.flash)))
        # Gold inlay rim, as on the board and the pieces.
        rl.draw_rectangle_rounded_lines_ex(r, rnd, seg, max(1.0, 1.4 * sc), _rgba(INLAY_GOLD, 200 + 55 * pulse))
        label = f"{int(math.ceil(f.hp))} / {f.max_hp}"
        m = measure(self.fonts.ui, label, r.height * 0.82, 2)
        text(self.fonts.ui, label, r.x + r.width / 2, r.y + (r.height - m.y) / 2, r.height * 0.82, C(config.TEXT),
             spacing=2, align="center")

    def _timer(self, state: BattleState, cx: float, y: float, sc: float, t: float) -> None:
        secs = int(math.ceil(state.time_remaining))
        label = f"{secs // 60:02d}:{secs % 60:02d}"
        glow = config.GOLD
        size = 54 * sc
        if state.time_remaining <= 10.0 and not state.finished:
            p = 0.5 + 0.5 * math.sin(t * 10.0)
            glow = config.RED_ACCENT
            size *= 1.0 + 0.05 * p
        elif state.time_remaining > 30.0:
            glow = config.CYAN_ACCENT
        _, th = glow_text(self.fonts.title, label, cx, y, size, C(config.TEXT), C(glow), spacing=6, strength=0.7)
        ly = y + th + 4 * sc
        glow_line(cx, ly, 220 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.6)
        text(self.fonts.ui, state.arena.title, cx, ly + 8 * sc, 13 * sc, C(config.TEXT_DIM), spacing=4, align="center")

    # bottom row ---------------------------------------------------------------------
    def _draw_bottom(self, state: BattleState, w: int, h: int, sc: float, t: float) -> None:
        margin = 36 * sc
        accent = side_color(state.player.side)
        ur = 48 * sc
        ucx, ucy = margin + ur, h - margin - ur - 8 * sc
        self._ult(state.ult, ucx, ucy, ur, sc, t, accent)
        tx = ucx + ur + 18 * sc
        text(self.fonts.ui, "ULTIMATE", tx, ucy - 24 * sc, 13 * sc, C(config.TEXT_FAINT), spacing=4)
        pts = f"{int(state.ult.points)} / {state.ult.cost}"
        if state.ult.active > 0.0:                           # buff running (17.4)
            glow_text(self.fonts.title, f"ACTIVE {state.ult.active:0.1f}", tx, ucy - 4 * sc, 28 * sc, C(config.TEXT),
                      C(config.GOLD), align="left", spacing=2, strength=0.8)
        elif state.ult.full:
            glow_text(self.fonts.title, pts, tx, ucy - 4 * sc, 28 * sc, C(config.TEXT), C(config.GOLD), align="left",
                      spacing=2, strength=0.6)
        else:
            text(self.fonts.title, pts, tx, ucy - 4 * sc, 28 * sc, C(config.TEXT_DIM), spacing=2)

        r = 34 * sc
        gap = 26 * sc
        n = len(state.abilities)
        cx0 = w - margin - r - (n - 1) * (2 * r + gap)
        cy = h - margin - r - 8 * sc
        for i, slot in enumerate(state.abilities):
            self._ability(slot, i, cx0 + i * (2 * r + gap), cy, r, sc, t, accent)

    def _rings(self, cx: float, cy: float, r: float, sc: float, alpha: float) -> None:
        c = rl.Vector2(cx, cy)
        rl.draw_circle_v(c, r, rl.Color(*MEDALLION))
        rl.draw_ring(c, r - 2.2 * sc, r, 0, 360, 72, _rgba(INLAY_GOLD, 235 * alpha))
        rl.draw_ring(c, r - 6.0 * sc, r - 5.0 * sc, 0, 360, 72, _rgba(INLAY_GOLD, 170 * alpha))

    def _ult(self, ult: UltGauge, cx: float, cy: float, r: float, sc: float, t: float, accent) -> None:
        c = rl.Vector2(cx, cy)
        pulse = 0.5 + 0.5 * math.sin(t * 4.0)
        if ult.full:
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            for k, a in ((14, 0.10), (8, 0.18)):
                rl.draw_circle_v(c, r + k * sc * (0.7 + 0.3 * pulse), _rgba(config.GOLD, 255 * a))
            rl.end_blend_mode()
        self._rings(cx, cy, r, sc, 1.0 if ult.full else 0.7)
        if ult.fraction > 0.0:
            col = config.GOLD if ult.full else accent
            rl.draw_ring(c, r + 3 * sc, r + 7 * sc, -90, -90 + 360 * ult.fraction, 96, _rgba(col, 255))
        # Sun-burst glyph (Blazing / ultimate).
        gcol = _rgba(config.GOLD if ult.full else config.TEXT_FAINT, 255 if ult.full else 160)
        rot = t * (0.8 if ult.full else 0.15)
        for k in range(8):
            a = rot + k * math.pi / 4
            p0 = rl.Vector2(cx + math.cos(a) * r * 0.36, cy + math.sin(a) * r * 0.36)
            p1 = rl.Vector2(cx + math.cos(a) * r * 0.66, cy + math.sin(a) * r * 0.66)
            rl.draw_line_ex(p0, p1, 3 * sc, gcol)
        if self._press.get("ULT"):
            rl.draw_circle_v(c, r, rl.Color(255, 255, 255, int(120 * self._press["ULT"])))
        if self._deny.get("ULT"):
            rl.draw_ring(c, r, r + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny["ULT"]))
        self._keybind(ult.keybind, cx, cy, sc, dim=not ult.full)

    def _ability(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float, t: float, accent) -> None:
        if slot.reserved:
            self._reserved(slot, idx, cx, cy, r, sc)
            return
        ready = slot.ready
        text(self.fonts.ui, slot.label, cx, cy - r - 26 * sc, 13 * sc, C(config.TEXT_DIM if ready else config.TEXT_FAINT),
             spacing=3, align="center")
        self._rings(cx, cy, r, sc, 1.0 if ready else 0.55)
        self._icon(idx, cx, cy, r, sc, _rgba(accent, 150 if ready else 60))
        c = rl.Vector2(cx, cy)
        if not ready:
            # Radial cooldown sweep, clockwise from 12 o'clock.
            frac = slot.cooldown_fraction
            rl.draw_circle_sector(c, r - 2.5 * sc, -90.0, -90.0 + 360.0 * frac, 64, rl.Color(0, 0, 0, 165))
            rl.draw_ring(c, r + 3 * sc, r + 5 * sc, -90.0 + 360.0 * frac, 270.0, 64, _rgba(accent, 200))
            label = f"{max(0.1, slot.remaining):.1f}"
            m = measure(self.fonts.title, label, 26 * sc, 1)
            text(self.fonts.title, label, cx, cy - m.y / 2, 26 * sc, C(config.TEXT), spacing=1, align="center")
        else:
            glow_line(cx, cy + r + 14 * sc, r * 1.6, accent, config.CYAN_ACCENT if accent != config.CYAN_ACCENT
                      else config.RED_ACCENT, 0.8)
            self._keybind(slot.keybind, cx, cy, sc)
        if self._press.get(slot.label):
            rl.draw_circle_v(c, r, rl.Color(255, 255, 255, int(110 * self._press[slot.label])))
        if self._deny.get(slot.label):
            rl.draw_ring(c, r, r + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny[slot.label]))

    def _reserved(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float) -> None:
        """Bound but not implemented yet (CLAUDE.md 15.5): dim medallion + keybind."""
        text(self.fonts.ui, slot.label, cx, cy - r - 26 * sc, 13 * sc, C(config.TEXT_FAINT), spacing=3, align="center")
        self._rings(cx, cy, r, sc, 0.35)
        self._icon(idx, cx, cy, r, sc, _rgba(config.TEXT_FAINT, 70))
        self._keybind(slot.keybind, cx, cy, sc, dim=True)
        text(self.fonts.ui, "SOON", cx, cy + r + 8 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=3, align="center")
        if self._deny.get(slot.label):
            rl.draw_ring(rl.Vector2(cx, cy), r, r + 3 * sc, 0, 360, 64,
                         _rgba(config.TEXT_DIM, 200 * self._deny[slot.label]))

    def _reticle(self, w: int, h: int, sc: float) -> None:
        from .camera import RETICLE_Y
        cx, cy = w / 2, h * RETICLE_Y
        col = _rgba(config.TEXT, 150)
        g, L = 6 * sc, 9 * sc
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rl.draw_line_ex(rl.Vector2(cx + dx * g, cy + dy * g), rl.Vector2(cx + dx * (g + L), cy + dy * (g + L)),
                            max(1.0, 1.6 * sc), col)
        rl.draw_circle_v(rl.Vector2(cx, cy), 1.6 * sc, _rgba(config.GOLD, 220))

    def _banner(self, w, h, sc, t, title: str, sub: str, glow, dim: bool = False) -> None:
        if dim:
            rl.draw_rectangle(0, 0, w, h, rl.Color(3, 3, 5, 120))
        a = 0.75 + 0.25 * math.sin(t * 4.0)
        glow_text(self.fonts.ui, title, w / 2, h * 0.36, 44 * sc, C(config.TEXT), C(glow), spacing=6, strength=a)
        text(self.fonts.ui, sub, w / 2, h * 0.36 + 62 * sc, 17 * sc, C(config.TEXT_DIM), spacing=3, align="center")
        glow_line(w / 2, h * 0.36 + 94 * sc, 360 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.5)

    def _icon(self, idx: int, cx: float, cy: float, r: float, sc: float, col) -> None:
        k = r * 0.42
        th = 3.5 * sc
        V = rl.Vector2
        if idx == 0:      # BASIC: twin slash
            for off in (-0.25, 0.25):
                rl.draw_line_ex(V(cx - k + off * k, cy + k), V(cx + k + off * k, cy - k), th, col)
        elif idx == 1:    # SPECIAL: four-point star
            pts = []
            for j in range(8):
                a = -math.pi / 2 + j * math.pi / 4
                rr = k * (1.1 if j % 2 == 0 else 0.38)
                pts.append(V(cx + math.cos(a) * rr, cy + math.sin(a) * rr))
            for j in range(8):
                rl.draw_line_ex(pts[j], pts[(j + 1) % 8], th * 0.8, col)
        elif idx == 3:    # DASH: double chevron
            for off in (-0.45, 0.25):
                rl.draw_line_ex(V(cx + (off - 0.3) * k, cy - k * 0.7), V(cx + (off + 0.3) * k, cy), th, col)
                rl.draw_line_ex(V(cx + (off + 0.3) * k, cy), V(cx + (off - 0.3) * k, cy + k * 0.7), th, col)
        else:             # BLOCK: shield
            for a, b in (((-0.8, -1), (0.8, -1)), ((-0.8, -1), (-0.8, 0)), ((0.8, -1), (0.8, 0)),
                         ((-0.8, 0), (0, 1)), ((0.8, 0), (0, 1))):
                rl.draw_line_ex(V(cx + a[0] * k, cy + a[1] * k), V(cx + b[0] * k, cy + b[1] * k), th, col)

    def _keybind(self, label: str, cx: float, cy: float, sc: float, dim: bool = False) -> None:
        size = (20 if len(label) <= 3 else 15) * sc
        m = measure(self.fonts.ui, label, size, 2)
        pad_x, pad_y = 8 * sc, 3 * sc
        cap = rl.Rectangle(cx - m.x / 2 - pad_x, cy - m.y / 2 - pad_y, m.x + 2 * pad_x, m.y + 2 * pad_y)
        rl.draw_rectangle_rounded(cap, 0.35, 8, rl.Color(0, 0, 0, 120 if dim else 160))
        text(self.fonts.ui, label, cx, cy - m.y / 2, size, C(config.TEXT_DIM if dim else config.TEXT), spacing=2,
             align="center", shadow=False)

    # result -------------------------------------------------------------------------
    def _draw_result(self, state: BattleState, w: int, h: int, sc: float, t: float, ov: dict | None = None) -> None:
        ov = ov or {}
        rl.draw_rectangle(0, 0, w, h, rl.Color(3, 3, 5, 170))
        verdict = ov.get("verdict")
        if verdict is not None:
            winner = state.attacker if verdict == "attacker" else state.defender
        else:
            winner = state.winner
        player_won = winner is state.player
        title = "VICTORY" if player_won else "DEFEAT"
        col = side_color(winner.side) if winner is not None else config.GOLD
        glow_text(self.fonts.ui, title, w / 2, h * 0.30, 96 * sc, C(config.TEXT), C(col), spacing=10)
        reason = (ov.get("reason") or "").upper() or {
            BattleResult.ATTACKER_WINS: "THE ATTACKER ELIMINATED THE DEFENDER",
            BattleResult.DEFENDER_WINS: "THE DEFENDER ELIMINATED THE ATTACKER",
            BattleResult.ATTACKER_TIMEOUT: "TIME UP   ·   THE ATTACKER TAKES THE SQUARE",
        }.get(state.result, "")
        text(self.fonts.ui, reason, w / 2, h * 0.30 + 120 * sc, 20 * sc, C(config.TEXT_DIM), spacing=4, align="center")
        a = 0.55 + 0.45 * math.sin(t * 3.0)
        if ov.get("networked"):
            follow = "THE BATTLE IS OVER" if ov.get("forfeited") else "RETURNING TO THE BOARD"
        else:
            follow = "ENTER  REMATCH      ·      ESC  MENU"
        text(self.fonts.ui, follow, w / 2, h * 0.30 + 152 * sc, 15 * sc, C(config.TEXT_FAINT, a), spacing=4,
             align="center")
        glow_line(w / 2, h * 0.52, 420 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.6)
