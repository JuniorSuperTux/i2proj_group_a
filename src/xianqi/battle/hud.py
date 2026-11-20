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

from raylib import rl as _C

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


def _rgba(c, a: float) -> tuple[int, int, int, int]:
    return (int(c[0]), int(c[1]), int(c[2]), max(0, min(255, int(a))))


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
    def __init__(self, fonts, state: BattleState, combat_assets=None) -> None:
        self.fonts = fonts
        self.toasts = Toasts()
        if combat_assets is not None and hasattr(combat_assets, "get_vignette_shader"):
            self.vignette = combat_assets.get_vignette_shader()
            self._owns_shader = False
        else:
            self.vignette = ShaderProgram(None, "low_hp_vignette.fs")
            self._owns_shader = True
        self.emblem_sh = ShaderProgram(None, "emblem_charm.fs")
        self._glyph_rts: dict[str, object] = {}
        self.reset(state)

    def reset(self, state: BattleState) -> None:
        self._bars = {"player": _BarAnim(state.player.hp_ratio), "enemy": _BarAnim(state.enemy.hp_ratio)}
        self._press: dict[str, float] = {}
        self._deny: dict[str, float] = {}
        self._vig = 0.0
        self.toasts.items.clear()

    def unload(self) -> None:
        if self._owns_shader:
            self.vignette.unload()
            self._owns_shader = False
        if getattr(self, "emblem_sh", None) is not None:
            self.emblem_sh.unload()
            self.emblem_sh = None
        for rt in self._glyph_rts.values():
            _C.UnloadRenderTexture(rt)
        self._glyph_rts.clear()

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
        w, h = _C.GetScreenWidth(), _C.GetScreenHeight()
        sc = ui_scale()
        ov = overlay or {}
        phase = ov.get("phase")
        self._draw_vignette(w, h, t)
        self._draw_overhead_emblems(sc, t, ov.get("emblems"))
        self._draw_top(state, w, sc, t)
        self._draw_bottom(state, w, h, sc, t)
        if phase == "fight" and ov.get("waiting") is None:
            self._reticle(w, h, sc)
            self._kit_overlay(w, h, sc, t, ov)
        self._draw_arena_banner(state, w, h, sc, ov)
        self.toasts.draw(self.fonts.ui, w / 2, h * 0.30)
        if phase == "connecting" and ov.get("phase_t", 0.0) > 0.35:
            self._banner(w, h, sc, t, "PREPARING THE ARENA", "waiting for your opponent", config.CYAN_ACCENT)
        elif phase == "countdown":
            n = ov.get("countdown", 0.0)
            # First ~0.65 s (n > 2.15) stays open so the pieces dropping onto the field are unobstructed.
            if n <= 2.15:
                if n > 1.15:
                    label = "2"
                    frac = n - 1.15
                elif n > 0.20:
                    label = "1"
                    frac = (n - 0.20) / 0.95
                else:
                    label = "START!"
                    frac = 1.0
                k = 1.0 + 0.22 * (1.0 - frac) if label != "START!" else 1.0
                self._draw_3d_countdown(label, w / 2, h * 0.38, 108 * sc * k, sc, alpha=1.0)
                if label != "START!":
                    from .camera import RETICLE_Y
                    rc = (w / 2, h * RETICLE_Y)
                    prog = max(0.0, min(1.0, (2.15 - n) / 1.95))
                    _C.DrawRing(rc, 28 * sc, 31 * sc, 0, 360, 64, _rgba(config.TEXT_FAINT, 70))
                    _C.DrawRing(rc, 28 * sc, 31 * sc, -90, -90 + 360 * prog, 64, _rgba(config.GOLD, 210))
        elif phase == "fight" and ov.get("fight_t", 99.0) < 0.55:
            ft = ov["fight_t"]
            u = ft / 0.55
            a = 1.0 - u * u
            k = 1.0 + 0.18 * u
            self._draw_3d_countdown("START!", w / 2, h * 0.38, 108 * sc * k, sc, alpha=a)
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
            c = (cx, cy)
            full = charge >= 0.999
            col = config.GOLD if full else config.CYAN_ACCENT
            _C.DrawRing(c, 26 * sc, 30 * sc, 0, 360, 64, _rgba(config.TEXT_FAINT, 90))
            _C.DrawRing(c, 26 * sc, 30 * sc, -90, -90 + 360 * charge, 64, _rgba(col, 255))
            if full:
                _C.DrawRing(c, 33 * sc, 35 * sc, 0, 360, 64, _rgba(config.GOLD, 120 + 120 * math.sin(t * 12)))
            text(self.fonts.ui, f"{int(charge * 100)}%", cx, cy + 40 * sc, 13 * sc, C(col), spacing=2, align="center")
        if ov.get("targeting"):
            glow_text(self.fonts.ui, "SELECT THE BLAST ZONE", cx, h * 0.62, 30 * sc, C(config.TEXT),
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

    def _draw_arena_banner(self, state: BattleState, w: int, h: int, sc: float, ov: dict) -> None:
        phase = ov.get("phase")
        if phase in ("connecting", "countdown"):
            pt = ov.get("phase_t", 0.0)
            alpha = 1.0 if phase == "connecting" else min(1.0, max(0.0, pt / 0.35))
        elif phase == "fight":
            ft = ov.get("fight_t", 99.0)
            if ft >= 1.45:
                return
            alpha = 1.0 if ft < 0.80 else max(0.0, 1.0 - (ft - 0.80) / 0.65)
        else:
            return
        if alpha <= 0.01:
            return
        title = state.arena.title
        y = h * 0.11
        _, th = glow_text(self.fonts.ui, title, w / 2, y, 24 * sc, C(config.TEXT, alpha),
                          C(config.GOLD, alpha), spacing=6, align="center", strength=0.75 * alpha)
        glow_line(w / 2, y + th + 8 * sc, 340 * sc * (0.4 + 0.6 * alpha),
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.7 * alpha)

    def _draw_3d_countdown(self, label: str, cx: float, cy: float, size: float, sc: float, alpha: float) -> None:
        if alpha <= 0.01:
            return
        font = self.fonts.ui
        spacing = 8.0
        m = measure(font, label, size, spacing)
        x = cx - m.x * 0.5
        y = cy - m.y * 0.5
        b = label.encode("utf-8")
        # Unified radiant gold-amber 3D palette matching START!
        face = (255, 246, 196)
        rim = (255, 196, 64)
        depth_back = (120, 26, 20)
        depth_front = (240, 128, 28)

        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        for ox, oy, ga in ((-4, 0, 0.20), (4, 0, 0.20), (0, -4, 0.20), (0, 4, 0.20),
                           (-8, -4, 0.11), (8, 4, 0.11)):
            _C.DrawTextEx(font, b, (x + ox * sc, y + oy * sc), size, spacing, _rgba(rim, 255 * ga * alpha))
        _C.EndBlendMode()

        layers = 8
        for step in range(layers, 0, -1):
            u = 1.0 - (step - 1) / layers
            r = int(depth_back[0] + (depth_front[0] - depth_back[0]) * u)
            g = int(depth_back[1] + (depth_front[1] - depth_back[1]) * u)
            bl = int(depth_back[2] + (depth_front[2] - depth_back[2]) * u)
            dx = step * 1.6 * sc
            dy = step * 1.9 * sc
            _C.DrawTextEx(font, b, (x + dx, y + dy), size, spacing, (r, g, bl, int(235 * alpha)))

        _C.DrawTextEx(font, b, (x - 1.2 * sc, y - 1.2 * sc), size, spacing, _rgba((255, 255, 255), 140 * alpha))
        _C.DrawTextEx(font, b, (x, y), size, spacing, _rgba(face, 255 * alpha))

    def _glyph_rt(self, glyph: str):
        rt = self._glyph_rts.get(glyph)
        if rt is not None:
            return rt
        tex_sz = 256
        font = getattr(self.fonts, "glyph", None) or self.fonts.ui
        g_sz = 148.0
        m = measure(font, glyph, g_sz, 0.0)
        rt = _C.LoadRenderTexture(tex_sz, tex_sz)
        _C.SetTextureFilter(rt.texture, _C.TEXTURE_FILTER_BILINEAR)
        _C.BeginTextureMode(rt)
        _C.ClearBackground((0, 0, 0, 0))
        _C.DrawTextEx(font, glyph.encode("utf-8"), ((tex_sz - m.x) * 0.5, (tex_sz - m.y) * 0.5),
                      g_sz, 0.0, (255, 255, 255, 255))
        _C.EndTextureMode()
        self._glyph_rts[glyph] = rt
        return rt

    def _draw_overhead_emblems(self, sc: float, t: float, emblems) -> None:
        if not emblems:
            return
        sh = self.emblem_sh
        sh.set_float("u_time", t)
        for em in emblems:
            a = em["alpha"]
            if a <= 0.01:
                continue
            quad_sz = em.get("size", 320.0 * sc)
            k_sz = quad_sz / 320.0
            rt = self._glyph_rt(em["glyph"])
            seed = float(int(em["side"]) + 1)
            sway_x = math.sin(t * 2.5 + seed * 2.1) * 4.0 * k_sz
            sway_y = math.cos(t * 3.3 + seed * 1.7) * 3.5 * k_sz
            rot = math.sin(t * 2.2 + seed * 1.9) * 3.5
            is_red = em["side"] is Side.RED
            core_col = (1.0, 0.72, 0.78) if is_red else (0.76, 0.98, 1.0)
            glow_col = (1.0, 0.16, 0.29) if is_red else (0.0, 0.90, 1.0)
            accent_col = (1.0, 0.76, 0.26) if is_red else (0.42, 0.58, 1.0)
            sh.set_float("u_seed", seed)
            sh.set_float("u_alpha", a)
            sh.set_float("u_dissolve", float(em.get("dissolve", 0.0)))
            sh.set_vec("u_coreColor", core_col)
            sh.set_vec("u_glowColor", glow_col)
            sh.set_vec("u_accentColor", accent_col)
            tex = rt.texture
            src = (0.0, 0.0, float(tex.width), -float(tex.height))
            dst = (em["x"] + sway_x, em["y"] + sway_y, quad_sz, quad_sz)
            origin = (quad_sz * 0.5, quad_sz * 0.5)
            _C.BeginShaderMode(sh.shader)
            _C.DrawTexturePro(tex, src, dst, origin, rot, (255, 255, 255, 255))
            _C.EndShaderMode()

    def _draw_vignette(self, w: int, h: int, t: float) -> None:
        if self._vig < 0.005:
            return
        p = self.vignette
        p.set_float("u_time", t)
        p.set_float("u_intensity", self._vig)
        p.set_vec("u_resolution", (float(_C.GetRenderWidth()), float(_C.GetRenderHeight())))
        _C.BeginShaderMode(p.shader)
        draw_fullscreen_quad(w, h)
        _C.EndShaderMode()

    # top row ------------------------------------------------------------------------
    def _draw_top(self, state: BattleState, w: int, sc: float, t: float) -> None:
        margin = 32 * sc
        bar_w = min(480 * sc, w * 0.32)
        bar_h = 22 * sc
        y = 24 * sc
        self._fighter_header(state.player, margin, y, bar_w, sc, mirrored=False)
        self._gel_bar((margin, y + 46 * sc, bar_w, bar_h), state.player, self._bars["player"], t, False, sc)
        ex = w - margin - bar_w
        self._fighter_header(state.enemy, ex, y, bar_w, sc, mirrored=True)
        self._gel_bar((ex, y + 46 * sc, bar_w, bar_h), state.enemy, self._bars["enemy"], t, True, sc)
        self._timer(state, w / 2, 14 * sc, sc, t)

    def _fighter_header(self, f: FighterStatus, x: float, y: float, bw: float, sc: float, mirrored: bool) -> None:
        font = self.fonts.ui
        col = side_color(f.side)
        glyph = f.stats.glyph(f.side)
        name = f.stats.name
        gx = x + 16 * sc if not mirrored else x + bw - 16 * sc
        glow_text(font, glyph, gx, y - 6 * sc, 28 * sc, C(col), C(col), align="center", strength=0.8)
        if not mirrored:
            nw, _ = text(font, name, x + 38 * sc, y, 14 * sc, C(config.TEXT), spacing=1)
            text(font, f.role.value, x + 46 * sc + nw, y + 2 * sc, 10 * sc, C(config.TEXT_DIM), spacing=1)
        else:
            nw, _ = text(font, name, x + bw - 38 * sc, y, 14 * sc, C(config.TEXT), spacing=1, align="right")
            text(font, f.role.value, x + bw - 46 * sc - nw, y + 2 * sc, 10 * sc, C(config.TEXT_DIM), spacing=1,
                 align="right")

    def _gel_bar(self, r, f: FighterStatus, anim: _BarAnim, t: float, mirrored: bool, sc: float) -> None:
        deep, base, hi, rim = GEL[f.side]
        pulse = 0.5 + 0.5 * math.sin(t * 8.0) if f.is_low_hp else 0.0
        rnd, seg = 1.0, 8
        rx, ry, rw, rh = r

        def span(frac):
            ww = rw * frac
            return (rx + rw - ww if mirrored else rx, ry, ww, rh)

        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRectangleRounded((rx - 5 * sc, ry - 5 * sc, rw + 10 * sc, rh + 10 * sc),
                                rnd, seg, _rgba(rim, 18 + 40 * pulse + 70 * anim.flash))
        _C.EndBlendMode()
        _C.DrawRectangleRounded(r, rnd, seg, (6, 5, 6, 200))
        if anim.ghost > anim.fill + 0.002:
            _C.DrawRectangleRounded(span(anim.ghost), rnd, seg, (255, 240, 225, 105))
        if anim.fill > 0.002:
            fr = span(anim.fill)
            fx, fy, fw, fh = fr
            _C.DrawRectangleRounded(fr, rnd, seg, _rgba(deep, 255))
            ins = 2 * sc
            core_x = fx + ins
            core_y = fy + ins
            core_w = max(0.0, fw - 2 * ins)
            core_h = max(0.0, fh - 2 * ins)
            mix = 0.25 * pulse
            mix_col = (
                int(base[0] + (hi[0] - base[0]) * mix),
                int(base[1] + (hi[1] - base[1]) * mix),
                int(base[2] + (hi[2] - base[2]) * mix),
                255,
            )
            _C.DrawRectangleRounded((core_x, core_y, core_w, core_h), rnd, seg, mix_col)
            _C.DrawRectangleRounded(
                (core_x + 3 * sc, core_y + 1 * sc, max(0.0, core_w - 6 * sc), core_h * 0.38),
                rnd, seg, _rgba(hi, 95),
            )
            if core_w > 0.0 and core_h > 0.0:
                bubble_col = _rgba(hi, 70)
                c_hi_x = core_x + core_w
                c_hi_y = core_y + core_h
                for i in range(7):
                    rad = (1.5 + i % 3) * sc
                    if rad * 2.0 < core_w and rad * 2.0 < core_h:
                        ph = (t * (0.08 + 0.03 * i) + i * 0.137) % 1.0
                        bx = core_x + core_w * (1.0 - ph if mirrored else ph)
                        by = core_y + core_h * (0.55 + 0.25 * math.sin(t * 1.7 + i * 2.1))
                        if bx < core_x + rad:
                            bx = core_x + rad
                        elif bx > c_hi_x - rad:
                            bx = c_hi_x - rad
                        if by < core_y + rad:
                            by = core_y + rad
                        elif by > c_hi_y - rad:
                            by = c_hi_y - rad
                        _C.DrawCircleV((bx, by), rad, bubble_col)
            mx = fx + 3 * sc if mirrored else fx + fw - 3 * sc
            _C.DrawRectangleRec((mx - sc, fy + 3 * sc, 2 * sc, max(0.0, fh - 6 * sc)), _rgba(hi, 200))
        if anim.flash > 0.0:
            _C.DrawRectangleRounded(r, rnd, seg, (255, 255, 255, int(70 * anim.flash)))
        # Gold inlay rim, as on the board and the pieces.
        _C.DrawRectangleRoundedLinesEx(r, rnd, seg, max(1.0, 1.4 * sc), _rgba(INLAY_GOLD, 200 + 55 * pulse))
        label = f"{int(math.ceil(f.hp))} / {f.max_hp}"
        m = measure(self.fonts.ui, label, rh * 0.65, 1)
        text(self.fonts.ui, label, rx + rw / 2, ry + (rh - m.y) / 2, rh * 0.65, C(config.TEXT),
             spacing=1, align="center")

    def _timer(self, state: BattleState, cx: float, y: float, sc: float, t: float) -> None:
        secs = int(math.ceil(state.time_remaining))
        label = f"{secs // 60:02d}:{secs % 60:02d}"
        glow = config.GOLD
        size = 32 * sc
        if state.time_remaining <= 10.0 and not state.finished:
            p = 0.5 + 0.5 * math.sin(t * 10.0)
            glow = config.RED_ACCENT
            size *= 1.0 + 0.05 * p
        elif state.time_remaining > 30.0:
            glow = config.CYAN_ACCENT
        _, th = glow_text(self.fonts.ui, label, cx, y, size, C(config.TEXT), C(glow), spacing=2, strength=0.7)
        ly = y + th + 4 * sc
        glow_line(cx, ly, 180 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.6)
        text(self.fonts.ui, state.arena.title, cx, ly + 6 * sc, 10 * sc, C(config.TEXT_DIM), spacing=2, align="center")

    # bottom row ---------------------------------------------------------------------
    def _draw_bottom(self, state: BattleState, w: int, h: int, sc: float, t: float) -> None:
        margin = 36 * sc
        accent = side_color(state.player.side)
        ur = 48 * sc
        ucx, ucy = margin + ur, h - margin - ur - 8 * sc
        self._ult(state.ult, ucx, ucy, ur, sc, t, accent)
        tx = ucx + ur + 18 * sc
        text(self.fonts.ui, "ULTIMATE", tx, ucy - 20 * sc, 10 * sc, C(config.TEXT_FAINT), spacing=2)
        pts = f"{int(state.ult.points)} / {state.ult.cost}"
        if state.ult.active > 0.0:                           # buff running (17.4)
            glow_text(self.fonts.ui, f"ACTIVE {state.ult.active:0.1f}", tx, ucy - 4 * sc, 18 * sc, C(config.TEXT),
                      C(config.GOLD), align="left", spacing=1, strength=0.8)
        elif state.ult.full:
            glow_text(self.fonts.ui, pts, tx, ucy - 4 * sc, 18 * sc, C(config.TEXT), C(config.GOLD), align="left",
                      spacing=1, strength=0.6)
        else:
            text(self.fonts.ui, pts, tx, ucy - 4 * sc, 18 * sc, C(config.TEXT_DIM), spacing=1)

        r = 34 * sc
        gap = 26 * sc
        n = len(state.abilities)
        cx0 = w - margin - r - (n - 1) * (2 * r + gap)
        cy = h - margin - r - 8 * sc
        for i, slot in enumerate(state.abilities):
            self._ability(slot, i, cx0 + i * (2 * r + gap), cy, r, sc, t, accent)

    def _rings(self, cx: float, cy: float, r: float, sc: float, alpha: float) -> None:
        c = (cx, cy)
        _C.DrawCircleV(c, r, MEDALLION)
        _C.DrawRing(c, r - 2.2 * sc, r, 0, 360, 72, _rgba(INLAY_GOLD, 235 * alpha))
        _C.DrawRing(c, r - 6.0 * sc, r - 5.0 * sc, 0, 360, 72, _rgba(INLAY_GOLD, 170 * alpha))

    def _ult(self, ult: UltGauge, cx: float, cy: float, r: float, sc: float, t: float, accent) -> None:
        c = (cx, cy)
        pulse = 0.5 + 0.5 * math.sin(t * 4.0)
        if ult.full:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            for k, a in ((14, 0.10), (8, 0.18)):
                _C.DrawCircleV(c, r + k * sc * (0.7 + 0.3 * pulse), _rgba(config.GOLD, 255 * a))
            _C.EndBlendMode()
        self._rings(cx, cy, r, sc, 1.0 if ult.full else 0.7)
        if ult.fraction > 0.0:
            col = config.GOLD if ult.full else accent
            _C.DrawRing(c, r + 3 * sc, r + 7 * sc, -90, -90 + 360 * ult.fraction, 96, _rgba(col, 255))
        # Sun-burst glyph (Blazing / ultimate).
        gcol = _rgba(config.GOLD if ult.full else config.TEXT_FAINT, 255 if ult.full else 160)
        rot = t * (0.8 if ult.full else 0.15)
        r0, r1 = r * 0.36, r * 0.66
        th = 3 * sc
        for k in range(8):
            a = rot + k * math.pi / 4
            ca, sa = math.cos(a), math.sin(a)
            _C.DrawLineEx((cx + ca * r0, cy + sa * r0), (cx + ca * r1, cy + sa * r1), th, gcol)
        if self._press.get("ULT"):
            _C.DrawCircleV(c, r, (255, 255, 255, int(120 * self._press["ULT"])))
        if self._deny.get("ULT"):
            _C.DrawRing(c, r, r + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny["ULT"]))
        self._keybind(ult.keybind, cx, cy, sc, dim=not ult.full)

    def _ability(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float, t: float, accent) -> None:
        if slot.reserved:
            self._reserved(slot, idx, cx, cy, r, sc)
            return
        ready = slot.ready
        text(self.fonts.ui, slot.label, cx, cy - r - 22 * sc, 10 * sc, C(config.TEXT_DIM if ready else config.TEXT_FAINT),
             spacing=1, align="center")
        self._rings(cx, cy, r, sc, 1.0 if ready else 0.55)
        self._icon(idx, cx, cy, r, sc, _rgba(accent, 150 if ready else 60))
        c = (cx, cy)
        if not ready:
            # Radial cooldown sweep, clockwise from 12 o'clock.
            frac = slot.cooldown_fraction
            _C.DrawCircleSector(c, r - 2.5 * sc, -90.0, -90.0 + 360.0 * frac, 64, (0, 0, 0, 165))
            _C.DrawRing(c, r + 3 * sc, r + 5 * sc, -90.0 + 360.0 * frac, 270.0, 64, _rgba(accent, 200))
            label = f"{max(0.1, slot.remaining):.1f}"
            m = measure(self.fonts.ui, label, 18 * sc, 1)
            text(self.fonts.ui, label, cx, cy - m.y / 2, 18 * sc, C(config.TEXT), spacing=1, align="center")
        else:
            glow_line(cx, cy + r + 14 * sc, r * 1.6, accent, config.CYAN_ACCENT if accent != config.CYAN_ACCENT
                      else config.RED_ACCENT, 0.8)
            self._keybind(slot.keybind, cx, cy, sc)
        if self._press.get(slot.label):
            _C.DrawCircleV(c, r, (255, 255, 255, int(110 * self._press[slot.label])))
        if self._deny.get(slot.label):
            _C.DrawRing(c, r, r + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny[slot.label]))

    def _reserved(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float) -> None:
        """Bound but not implemented yet (CLAUDE.md 15.5): dim medallion + keybind."""
        text(self.fonts.ui, slot.label, cx, cy - r - 26 * sc, 13 * sc, C(config.TEXT_FAINT), spacing=3, align="center")
        self._rings(cx, cy, r, sc, 0.35)
        self._icon(idx, cx, cy, r, sc, _rgba(config.TEXT_FAINT, 70))
        self._keybind(slot.keybind, cx, cy, sc, dim=True)
        text(self.fonts.ui, "SOON", cx, cy + r + 8 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=3, align="center")
        if self._deny.get(slot.label):
            _C.DrawRing((cx, cy), r, r + 3 * sc, 0, 360, 64,
                        _rgba(config.TEXT_DIM, 200 * self._deny[slot.label]))

    def _reticle(self, w: int, h: int, sc: float) -> None:
        from .camera import RETICLE_Y
        cx, cy = w / 2, h * RETICLE_Y
        col = _rgba(config.TEXT, 150)
        g, L = 6 * sc, 9 * sc
        th = max(1.0, 1.6 * sc)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            _C.DrawLineEx((cx + dx * g, cy + dy * g), (cx + dx * (g + L), cy + dy * (g + L)), th, col)
        _C.DrawCircleV((cx, cy), 1.6 * sc, _rgba(config.GOLD, 220))

    def _banner(self, w, h, sc, t, title: str, sub: str, glow, dim: bool = False) -> None:
        if dim:
            _C.DrawRectangle(0, 0, w, h, (3, 3, 5, 120))
        a = 0.75 + 0.25 * math.sin(t * 4.0)
        glow_text(self.fonts.ui, title, w / 2, h * 0.36, 44 * sc, C(config.TEXT), C(glow), spacing=6, strength=a)
        text(self.fonts.ui, sub, w / 2, h * 0.36 + 62 * sc, 17 * sc, C(config.TEXT_DIM), spacing=3, align="center")
        glow_line(w / 2, h * 0.36 + 94 * sc, 360 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.5)

    def _icon(self, idx: int, cx: float, cy: float, r: float, sc: float, col) -> None:
        k = r * 0.42
        th = 3.5 * sc
        if idx == 0:      # BASIC: twin slash
            for off in (-0.25, 0.25):
                _C.DrawLineEx((cx - k + off * k, cy + k), (cx + k + off * k, cy - k), th, col)
        elif idx == 1:    # SPECIAL: four-point star
            pts = []
            for j in range(8):
                a = -math.pi / 2 + j * math.pi / 4
                rr = k * (1.1 if j % 2 == 0 else 0.38)
                pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
            for j in range(8):
                _C.DrawLineEx(pts[j], pts[(j + 1) % 8], th * 0.8, col)
        elif idx == 3:    # DASH: double chevron
            for off in (-0.45, 0.25):
                _C.DrawLineEx((cx + (off - 0.3) * k, cy - k * 0.7), (cx + (off + 0.3) * k, cy), th, col)
                _C.DrawLineEx((cx + (off + 0.3) * k, cy), (cx + (off - 0.3) * k, cy + k * 0.7), th, col)
        else:             # BLOCK: shield
            for a, b in (((-0.8, -1), (0.8, -1)), ((-0.8, -1), (-0.8, 0)), ((0.8, -1), (0.8, 0)),
                         ((-0.8, 0), (0, 1)), ((0.8, 0), (0, 1))):
                _C.DrawLineEx((cx + a[0] * k, cy + a[1] * k), (cx + b[0] * k, cy + b[1] * k), th, col)

    def _keybind(self, label: str, cx: float, cy: float, sc: float, dim: bool = False) -> None:
        size = (20 if len(label) <= 3 else 15) * sc
        m = measure(self.fonts.ui, label, size, 2)
        pad_x, pad_y = 8 * sc, 3 * sc
        cap = (cx - m.x / 2 - pad_x, cy - m.y / 2 - pad_y, m.x + 2 * pad_x, m.y + 2 * pad_y)
        _C.DrawRectangleRounded(cap, 0.35, 8, (0, 0, 0, 120 if dim else 160))
        text(self.fonts.ui, label, cx, cy - m.y / 2, size, C(config.TEXT_DIM if dim else config.TEXT), spacing=2,
             align="center", shadow=False)

    # result -------------------------------------------------------------------------
    def _draw_result(self, state: BattleState, w: int, h: int, sc: float, t: float, ov: dict | None = None) -> None:
        ov = ov or {}
        _C.DrawRectangle(0, 0, w, h, (3, 3, 5, 170))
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
