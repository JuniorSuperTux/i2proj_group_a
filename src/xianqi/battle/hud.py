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
from ..core.tween import damp, ease_out_cubic
from ..game.pieces import Side
from ..render.assets import INLAY_GOLD
from ..render.gl import ShaderProgram, draw_fullscreen_quad
from ..ui.widgets import C, Toasts, draw_piece_icon, glow_line, glow_text, measure, text, ui_scale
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
        self._icon_texs: dict[object, object] = {}
        self._ui_icon_texs: dict[object, object] = {}
        self._warning_tex_obj = None
        self.reset(state)

    def reset(self, state: BattleState) -> None:
        self._bars = {"player": _BarAnim(state.player.hp_ratio), "enemy": _BarAnim(state.enemy.hp_ratio)}
        self._intro_hp_full = False
        self._press: dict[str, float] = {}
        self._deny: dict[str, float] = {}
        self._vig = 0.0
        self.toasts.items.clear()

    # Intro choreography during countdown (COUNTDOWN_SEC = 2.80 s: "2" at 0.65 s, "1" at 1.65 s, "START!" at 2.60 s).
    TOP_FADE_START = 0.15
    TOP_FADE_DUR = 0.50
    HP_FILL_START = 0.65
    HP_FILL_DUR = 1.00
    ULT_REVEAL_START = 1.35
    ULT_REVEAL_DUR = 0.55
    SKILL_REVEAL_START = 1.55
    SKILL_REVEAL_STEP = 0.10
    SKILL_REVEAL_DUR = 0.45

    @classmethod
    def intro_timings(
        cls, phase: str | None, phase_t: float, intro_skip: bool, slot_count: int
    ) -> tuple[float, float, float, float, list[float]]:
        """Return (top_alpha, hp_fill_frac, hp_surge, ult_reveal, slot_reveals)."""
        if intro_skip or phase in (None, "fight", "result", "done"):
            return 1.0, 1.0, 0.0, 1.0, [1.0] * slot_count
        if phase == "connecting":
            return 0.0, 0.0, 0.0, 0.0, [0.0] * slot_count
        top_alpha = ease_out_cubic((phase_t - cls.TOP_FADE_START) / cls.TOP_FADE_DUR)
        raw_hp = max(0.0, min(1.0, (phase_t - cls.HP_FILL_START) / cls.HP_FILL_DUR))
        if raw_hp >= 0.9999:
            raw_hp = 1.0
        hp_u = ease_out_cubic(raw_hp)
        hp_surge = math.sin(raw_hp * math.pi) if 0.0 < raw_hp < 1.0 else 0.0
        ult_u = max(0.0, min(1.0, (phase_t - cls.ULT_REVEAL_START) / cls.ULT_REVEAL_DUR))
        slot_us = [
            max(0.0, min(1.0, (phase_t - (cls.SKILL_REVEAL_START + i * cls.SKILL_REVEAL_STEP)) / cls.SKILL_REVEAL_DUR))
            for i in range(slot_count)
        ]
        return top_alpha, hp_u, hp_surge, ult_u, slot_us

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
        for tex in self._icon_texs.values():
            _C.UnloadTexture(tex)
        self._icon_texs.clear()
        for tex in self._ui_icon_texs.values():
            _C.UnloadTexture(tex)
        self._ui_icon_texs.clear()
        if self._warning_tex_obj is not None:
            _C.UnloadTexture(self._warning_tex_obj)
            self._warning_tex_obj = None

    def notify_pressed(self, key: str, accepted: bool) -> None:
        (self._press if accepted else self._deny)[key] = 1.0

    def toast(self, title: str, sub: str = "", color=config.GOLD, life: float = 2.2) -> None:
        self.toasts.push(title, sub, color, life)

    # -- update --------------------------------------------------------------------
    def update(self, state: BattleState, dt: float, phase: str | None = None,
               phase_t: float = 0.0, intro_skip: bool = False) -> None:
        _, hp_u, _, _, _ = self.intro_timings(phase, phase_t, intro_skip, 0)
        if phase == "connecting" and not intro_skip:
            for k in ("player", "enemy"):
                self._bars[k].fill = self._bars[k].ghost = 0.0
                self._bars[k].flash = 0.0
        elif phase == "countdown" and not intro_skip:
            if hp_u < 1.0:
                self._bars["player"].fill = self._bars["player"].ghost = state.player.hp_ratio * hp_u
                self._bars["enemy"].fill = self._bars["enemy"].ghost = state.enemy.hp_ratio * hp_u
                for k in ("player", "enemy"):
                    self._bars[k].flash = max(0.0, self._bars[k].flash - dt * 3.0)
            else:
                if not self._intro_hp_full:
                    self._intro_hp_full = True
                    self._bars["player"].fill = self._bars["player"].ghost = state.player.hp_ratio
                    self._bars["enemy"].fill = self._bars["enemy"].ghost = state.enemy.hp_ratio
                    self._bars["player"].flash = 0.9
                    self._bars["enemy"].flash = 0.9
                else:
                    self._bars["player"].update(state.player.hp_ratio, dt)
                    self._bars["enemy"].update(state.enemy.hp_ratio, dt)
        else:
            if not self._intro_hp_full:
                self._intro_hp_full = True
                self._bars["player"].fill = self._bars["player"].ghost = state.player.hp_ratio
                self._bars["enemy"].fill = self._bars["enemy"].ghost = state.enemy.hp_ratio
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
        phase_t = ov.get("phase_t", 0.0)
        intro_skip = bool(ov.get("intro_skip", False))
        top_alpha, hp_u, hp_surge, ult_u, slot_us = self.intro_timings(
            phase, phase_t, intro_skip, len(state.abilities)
        )
        self._draw_vignette(w, h, t)
        self._draw_overhead_emblems(sc, t, ov.get("emblems"))
        piece_style = str(ov.get("piece_style", "text")).lower()
        self._draw_top(state, w, sc, t, alpha=top_alpha, hp_u=hp_u, hp_surge=hp_surge, piece_style=piece_style)
        self._draw_bottom(state, w, h, sc, t, ult_u=ult_u, slot_us=slot_us)
        if phase == "fight" and ov.get("waiting") is None:
            self._reticle(w, h, sc, t, ov)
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
        from .camera import RETICLE_Y
        cx, cy = w / 2, h * RETICLE_Y
        charge = ov.get("charge", 0.0)
        if charge > 0.0:
            full = charge >= 0.999
            on_tgt = bool(ov.get("on_target"))
            col = config.GOLD if full else ((255, 195, 110) if on_tgt else (245, 248, 255))
            # Sleek dark-backed charge percentage pill below the high-contrast crosshair
            # (keeps the center open so the 3D shrinking ring -> shining emblem on the bow takes focus)
            lbl = f"{int(charge * 100)}%"
            fs = 13.0 * sc
            m = measure(self.fonts.ui, lbl, fs, 2)
            py = cy + 28 * sc
            _C.DrawRectangleRounded(
                (cx - m.x * 0.5 - 7 * sc, py - 2.5 * sc, m.x + 14 * sc, m.y + 5 * sc),
                0.45, 6, (4, 6, 10, 175),
            )
            text(self.fonts.ui, lbl, cx, py, fs, C(config.GOLD if full else col), spacing=2, align="center")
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

    def _icon_tex(self, kind):
        tex = self._icon_texs.get(kind)
        if tex is not None:
            return tex
        from PIL import Image
        from ..render.assets import _pil_to_texture
        from ..render.piece_icons import build_overhead_icon_image

        # Flip vertically so drawing with src height = -h matches _glyph_rt's FBO orientation
        # (keeping fragTexCoord.y = 1.0 at the top for upward candlelight flame waver).
        img = build_overhead_icon_image(kind, 256).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        tex = _pil_to_texture(img, mipmaps=False)
        self._icon_texs[kind] = tex
        return tex

    def _ui_icon_tex(self, kind):
        tex = self._ui_icon_texs.get(kind)
        if tex is not None:
            return tex
        from PIL import Image
        from ..render.assets import _pil_to_texture
        from ..render.piece_icons import build_ui_icon_image

        img = build_ui_icon_image(kind, 128).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        tex = _pil_to_texture(img, mipmaps=True)
        self._ui_icon_texs[kind] = tex
        return tex

    def _warning_tex(self):
        if self._warning_tex_obj is not None:
            return self._warning_tex_obj
        from PIL import Image, ImageDraw
        from ..render.assets import _pil_to_texture

        # Supersampled 512->256 crisp glowing hazard warning triangle with bold '!'.
        sz = 512
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        p_top = (sz * 0.50, sz * 0.14)
        p_bl = (sz * 0.14, sz * 0.80)
        p_br = (sz * 0.86, sz * 0.80)
        w_line = 30
        r_corner = w_line * 0.5
        d.line([p_top, p_br, p_bl, p_top], fill=(255, 255, 255, 255), width=w_line, joint="curve")
        for px, py in (p_top, p_bl, p_br):
            d.ellipse((px - r_corner, py - r_corner, px + r_corner, py + r_corner), fill=(255, 255, 255, 255))
        # Bold exclamation stem (slightly tapered) + bottom dot
        cx = sz * 0.50
        d.polygon(
            [(cx - 21, sz * 0.34), (cx + 21, sz * 0.34), (cx + 15, sz * 0.59), (cx - 15, sz * 0.59)],
            fill=(255, 255, 255, 255),
        )
        d.ellipse((cx - 21, sz * 0.34 - 16, cx + 21, sz * 0.34 + 16), fill=(255, 255, 255, 255))
        d.ellipse((cx - 15, sz * 0.59 - 12, cx + 15, sz * 0.59 + 12), fill=(255, 255, 255, 255))
        dot_r = 21
        dot_y = sz * 0.70
        d.ellipse((cx - dot_r, dot_y - dot_r, cx + dot_r, dot_y + dot_r), fill=(255, 255, 255, 255))

        out = img.resize((256, 256), Image.Resampling.LANCZOS).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        self._warning_tex_obj = _pil_to_texture(out, mipmaps=False)
        return self._warning_tex_obj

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
            is_warning = em.get("kind_type") == "lava_warning"
            if is_warning:
                tex = self._warning_tex()
                seed = float(em.get("seed", 10.0))
                wobble = float(em.get("wobble", 0.0))
                core_col = (1.0, 0.94, 0.72)
                glow_col = (1.0, 0.28, 0.04)
                accent_col = (1.0, 0.72, 0.14)
            else:
                if em.get("piece_style") == "icon" and em.get("kind") is not None:
                    tex = self._icon_tex(em["kind"])
                else:
                    tex = self._glyph_rt(em["glyph"]).texture
                seed = float(int(em["side"]) + 1)
                wobble = float(em.get("wobble", 1.0))
                is_red = em["side"] is Side.RED
                core_col = (1.0, 0.88, 0.64) if is_red else (0.76, 0.98, 1.0)       # Red: the pieces' orange
                glow_col = (1.0, 0.50, 0.10) if is_red else (0.0, 0.90, 1.0)
                accent_col = (1.0, 0.76, 0.26) if is_red else (0.42, 0.58, 1.0)
            sway_x = math.sin(t * 2.5 + seed * 2.1) * 4.0 * k_sz * wobble
            sway_y = math.cos(t * 3.3 + seed * 1.7) * 3.5 * k_sz * wobble
            rot = math.sin(t * 2.2 + seed * 1.9) * 3.5 * wobble
            sh.set_float("u_seed", seed)
            sh.set_float("u_alpha", a)
            sh.set_float("u_dissolve", float(em.get("dissolve", 0.0)))
            sh.set_float("u_wobble", wobble)
            sh.set_vec("u_coreColor", core_col)
            sh.set_vec("u_glowColor", glow_col)
            sh.set_vec("u_accentColor", accent_col)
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
    def _draw_top(self, state: BattleState, w: int, sc: float, t: float,
                  alpha: float = 1.0, hp_u: float = 1.0, hp_surge: float = 0.0,
                  piece_style: str = "text") -> None:
        if alpha <= 0.005:
            return
        margin = 32 * sc
        bar_w = min(480 * sc, w * 0.32)
        bar_h = 22 * sc
        y = 24 * sc
        self._fighter_header(state.player, margin, y, bar_w, sc, mirrored=False, alpha=alpha, piece_style=piece_style)
        self._gel_bar((margin, y + 46 * sc, bar_w, bar_h), state.player, self._bars["player"], t, False, sc,
                      alpha=alpha, hp_u=hp_u, hp_surge=hp_surge)
        ex = w - margin - bar_w
        self._fighter_header(state.enemy, ex, y, bar_w, sc, mirrored=True, alpha=alpha, piece_style=piece_style)
        self._gel_bar((ex, y + 46 * sc, bar_w, bar_h), state.enemy, self._bars["enemy"], t, True, sc,
                      alpha=alpha, hp_u=hp_u, hp_surge=hp_surge)
        self._timer(state, w / 2, 14 * sc, sc, t, alpha=alpha)

    def _fighter_header(self, f: FighterStatus, x: float, y: float, bw: float, sc: float, mirrored: bool,
                        alpha: float = 1.0, piece_style: str = "text") -> None:
        font = self.fonts.ui
        col = side_color(f.side)
        glyph = f.stats.glyph(f.side)
        name = f.stats.name
        is_icon = piece_style == "icon"
        if is_icon:
            gx = x + 22 * sc if not mirrored else x + bw - 22 * sc
            tex = self._ui_icon_tex(f.stats.kind)
            draw_piece_icon(tex, gx, y + 10 * sc, 48 * sc, col, alpha=alpha, glow=True, flip_y=True)
            name_pad = 54 * sc
        else:
            gx = x + 16 * sc if not mirrored else x + bw - 16 * sc
            glow_text(font, glyph, gx, y - 6 * sc, 28 * sc, C(col, alpha), C(col, alpha), align="center",
                      strength=0.8 * alpha)
            name_pad = 38 * sc
        if not mirrored:
            nw, _ = text(font, name, x + name_pad, y, 14 * sc, C(config.TEXT, alpha), spacing=1)
            text(font, f.role.value, x + name_pad + 8 * sc + nw, y + 2 * sc, 10 * sc, C(config.TEXT_DIM, alpha), spacing=1)
        else:
            nw, _ = text(font, name, x + bw - name_pad, y, 14 * sc, C(config.TEXT, alpha), spacing=1, align="right")
            text(font, f.role.value, x + bw - name_pad - 8 * sc - nw, y + 2 * sc, 10 * sc, C(config.TEXT_DIM, alpha), spacing=1,
                 align="right")

    def _gel_bar(self, r, f: FighterStatus, anim: _BarAnim, t: float, mirrored: bool, sc: float,
                 alpha: float = 1.0, hp_u: float = 1.0, hp_surge: float = 0.0) -> None:
        deep, base, hi, rim = GEL[f.side]
        pulse = 0.5 + 0.5 * math.sin(t * 8.0) if f.is_low_hp else 0.0
        rnd, seg = 1.0, 8
        rx, ry, rw, rh = r
        fill = anim.fill if hp_u >= 1.0 else min(anim.fill, f.hp_ratio * hp_u)
        ghost = anim.ghost if hp_u >= 1.0 else fill

        def span(frac):
            ww = rw * frac
            return (rx + rw - ww if mirrored else rx, ry, ww, rh)

        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRectangleRounded((rx - 5 * sc, ry - 5 * sc, rw + 10 * sc, rh + 10 * sc),
                                rnd, seg, _rgba(rim, (18 + 40 * pulse + 70 * anim.flash + 55 * hp_surge) * alpha))
        _C.EndBlendMode()
        _C.DrawRectangleRounded(r, rnd, seg, (6, 5, 6, int(200 * alpha)))
        if ghost > fill + 0.002:
            _C.DrawRectangleRounded(span(ghost), rnd, seg, (255, 240, 225, int(105 * alpha)))
        if fill > 0.002:
            fr = span(fill)
            fx, fy, fw, fh = fr
            _C.DrawRectangleRounded(fr, rnd, seg, _rgba(deep, 255 * alpha))
            ins = 2 * sc
            core_x = fx + ins
            core_y = fy + ins
            core_w = max(0.0, fw - 2 * ins)
            core_h = max(0.0, fh - 2 * ins)
            mix = 0.25 * pulse + 0.20 * hp_surge
            mix_col = (
                int(base[0] + (hi[0] - base[0]) * mix),
                int(base[1] + (hi[1] - base[1]) * mix),
                int(base[2] + (hi[2] - base[2]) * mix),
                int(255 * alpha),
            )
            _C.DrawRectangleRounded((core_x, core_y, core_w, core_h), rnd, seg, mix_col)
            _C.DrawRectangleRounded(
                (core_x + 3 * sc, core_y + 1 * sc, max(0.0, core_w - 6 * sc), core_h * 0.38),
                rnd, seg, _rgba(hi, 95 * alpha),
            )
            if core_w > 0.0 and core_h > 0.0:
                bubble_col = _rgba(hi, 70 * alpha)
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
            _C.DrawRectangleRec((mx - sc, fy + 3 * sc, 2 * sc, max(0.0, fh - 6 * sc)),
                                _rgba(hi, min(255, (200 + 55 * hp_surge) * alpha)))
            if hp_surge > 0.02:
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawCircleV((mx, ry + rh * 0.5), rh * (0.65 + 0.35 * hp_surge),
                               _rgba(hi, 145 * hp_surge * alpha))
                _C.EndBlendMode()
        if anim.flash > 0.0:
            _C.DrawRectangleRounded(r, rnd, seg, (255, 255, 255, int(70 * anim.flash * alpha)))
        # Gold inlay rim, as on the board and the pieces.
        _C.DrawRectangleRoundedLinesEx(r, rnd, seg, max(1.0, 1.4 * sc), _rgba(INLAY_GOLD, (200 + 55 * pulse) * alpha))
        shown_hp = int(round(f.hp * hp_u)) if hp_u < 0.999 else int(math.ceil(f.hp))
        label = f"{shown_hp} / {f.max_hp}"
        m = measure(self.fonts.ui, label, rh * 0.65, 1)
        text(self.fonts.ui, label, rx + rw / 2, ry + (rh - m.y) / 2, rh * 0.65, C(config.TEXT, alpha),
             spacing=1, align="center")

    def _timer(self, state: BattleState, cx: float, y: float, sc: float, t: float, alpha: float = 1.0) -> None:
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
        _, th = glow_text(self.fonts.ui, label, cx, y, size, C(config.TEXT, alpha), C(glow, alpha),
                          spacing=2, strength=0.7 * alpha)
        ly = y + th + 4 * sc
        glow_line(cx, ly, 180 * sc * (0.3 + 0.7 * alpha), config.RED_ACCENT, config.CYAN_ACCENT, 0.6 * alpha)
        text(self.fonts.ui, state.arena.title, cx, ly + 6 * sc, 10 * sc, C(config.TEXT_DIM, alpha),
             spacing=2, align="center")

    # bottom row ---------------------------------------------------------------------
    def _draw_bottom(self, state: BattleState, w: int, h: int, sc: float, t: float,
                     ult_u: float = 1.0, slot_us: list[float] | None = None) -> None:
        margin = 36 * sc
        accent = side_color(state.player.side)
        if ult_u > 0.01:
            ur = 48 * sc
            ucx, ucy = margin + ur, h - margin - ur - 8 * sc
            ue = ease_out_cubic(ult_u)
            self._ult(state.ult, ucx, ucy, ur, sc, t, accent, reveal=ult_u)
            tx = ucx + ur + 18 * sc - (1.0 - ue) * 20.0 * sc
            ty_off = (1.0 - ue) * 32.0 * sc
            text(self.fonts.ui, "ULTIMATE", tx, ucy + ty_off - 20 * sc, 10 * sc,
                 C(config.TEXT_FAINT, ue), spacing=2)
            pts = f"{int(state.ult.points)} / {state.ult.cost}"
            if state.ult.active > 0.0:                           # buff running (17.4)
                glow_text(self.fonts.ui, f"ACTIVE {state.ult.active:0.1f}", tx, ucy + ty_off - 4 * sc, 18 * sc,
                          C(config.TEXT, ue), C(config.GOLD, ue), align="left", spacing=1, strength=0.8 * ue)
            elif state.ult.full:
                glow_text(self.fonts.ui, pts, tx, ucy + ty_off - 4 * sc, 18 * sc, C(config.TEXT, ue),
                          C(config.GOLD, ue), align="left", spacing=1, strength=0.6 * ue)
            else:
                text(self.fonts.ui, pts, tx, ucy + ty_off - 4 * sc, 18 * sc, C(config.TEXT_DIM, ue), spacing=1)
            if ult_u < 0.999:
                streak_a = math.sin(ult_u * math.pi)
                glow_line(tx + 54 * sc, ucy + ty_off + 20 * sc, 128 * sc * ue, accent, config.GOLD, 0.85 * streak_a)

        r = 34 * sc
        gap = 26 * sc
        n = len(state.abilities)
        cx0 = w - margin - r - (n - 1) * (2 * r + gap)
        cy = h - margin - r - 8 * sc
        for i, slot in enumerate(state.abilities):
            su = slot_us[i] if slot_us is not None else 1.0
            if su > 0.01:
                self._ability(slot, i, cx0 + i * (2 * r + gap), cy, r, sc, t, accent, reveal=su)

    def _rings(self, cx: float, cy: float, r: float, sc: float, alpha: float) -> None:
        c = (cx, cy)
        _C.DrawCircleV(c, r, MEDALLION)
        _C.DrawRing(c, r - 2.2 * sc, r, 0, 360, 72, _rgba(INLAY_GOLD, 235 * alpha))
        _C.DrawRing(c, r - 6.0 * sc, r - 5.0 * sc, 0, 360, 72, _rgba(INLAY_GOLD, 170 * alpha))

    def _rings_reveal(self, cx: float, cy: float, r: float, sc: float, alpha: float,
                      reveal: float, accent) -> None:
        if reveal >= 0.999:
            self._rings(cx, cy, r, sc, alpha)
            return
        c = (cx, cy)
        e = ease_out_cubic(reveal)
        _C.DrawCircleV(c, r, _rgba(MEDALLION, MEDALLION[3] * e))
        sweep = 360.0 * e
        _C.DrawRing(c, r - 2.2 * sc, r, -90.0, -90.0 + sweep, 72, _rgba(INLAY_GOLD, 235 * alpha * e))
        _C.DrawRing(c, r - 6.0 * sc, r - 5.0 * sc, -90.0, -90.0 - sweep, 72, _rgba(INLAY_GOLD, 170 * alpha * e))
        if reveal < 0.95:
            ang = math.radians(-90.0 + sweep)
            sx = cx + math.cos(ang) * (r - 1.5 * sc)
            sy = cy + math.sin(ang) * (r - 1.5 * sc)
            spark = math.sin(min(1.0, reveal / 0.95) * math.pi)
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            _C.DrawCircleV((sx, sy), 6.5 * sc * spark, _rgba(accent, 190 * spark))
            _C.DrawCircleV((sx, sy), 2.8 * sc * spark, _rgba((255, 250, 220), 230 * spark))
            _C.EndBlendMode()
        ring_u = max(0.0, min(1.0, (reveal - 0.45) / 0.55))
        if ring_u > 0.0:
            wave_a = (1.0 - ring_u) * (1.0 - ring_u)
            wave_r = r * (0.90 + 0.78 * ease_out_cubic(ring_u))
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            _C.DrawRing(c, wave_r - 2.5 * sc, wave_r + 1.0 * sc, 0, 360, 64, _rgba(accent, 210 * wave_a))
            _C.DrawCircleV(c, r * (1.12 - 0.20 * ring_u), _rgba(INLAY_GOLD, 95 * wave_a))
            _C.EndBlendMode()

    def _ult(self, ult: UltGauge, cx: float, cy: float, r: float, sc: float, t: float, accent,
             reveal: float = 1.0) -> None:
        e = ease_out_cubic(reveal)
        dy = (1.0 - e) * 32.0 * sc
        scale_k = 1.0 if reveal >= 0.999 else (0.50 + 0.50 * e + math.sin(reveal * math.pi) * 0.10)
        r_eff = r * scale_k
        cy_eff = cy + dy
        c = (cx, cy_eff)
        pulse = 0.5 + 0.5 * math.sin(t * 4.0)
        if ult.full:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            for k, a in ((14, 0.10), (8, 0.18)):
                _C.DrawCircleV(c, r_eff + k * sc * (0.7 + 0.3 * pulse), _rgba(config.GOLD, 255 * a * e))
            _C.EndBlendMode()
        self._rings_reveal(cx, cy_eff, r_eff, sc, 1.0 if ult.full else 0.7, reveal, config.GOLD)
        if ult.fraction > 0.0:
            col = config.GOLD if ult.full else accent
            _C.DrawRing(c, r_eff + 3 * sc, r_eff + 7 * sc, -90, -90 + 360 * ult.fraction * e, 96,
                        _rgba(col, 255 * e))
        # Sun-burst glyph (Blazing / ultimate).
        flare = 0.0 if reveal >= 0.999 else math.sin(reveal * math.pi)
        base_col = config.GOLD if (ult.full or flare > 0.35) else config.TEXT_FAINT
        base_a = (255 if ult.full else (160 + 95 * flare)) * e
        gcol = _rgba(base_col, base_a)
        spin_burst = 0.0 if reveal >= 0.999 else ((1.0 - e) ** 2) * math.pi * 2.2
        rot = t * (0.8 if ult.full else 0.15) + spin_burst
        r0, r1 = r_eff * 0.36 * e, r_eff * 0.66 * e
        th = 3 * sc
        for k in range(8):
            a = rot + k * math.pi / 4
            ca, sa = math.cos(a), math.sin(a)
            _C.DrawLineEx((cx + ca * r0, cy_eff + sa * r0), (cx + ca * r1, cy_eff + sa * r1), th, gcol)
        if self._press.get("ULT"):
            _C.DrawCircleV(c, r_eff, (255, 255, 255, int(120 * self._press["ULT"])))
        if self._deny.get("ULT"):
            _C.DrawRing(c, r_eff, r_eff + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny["ULT"]))
        kb_a = 1.0 if reveal >= 0.999 else max(0.0, min(1.0, (reveal - 0.30) / 0.55))
        self._keybind(ult.keybind, cx, cy_eff, sc, dim=not ult.full, alpha=kb_a)

    def _ability(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float, t: float, accent,
                 reveal: float = 1.0) -> None:
        if slot.reserved:
            self._reserved(slot, idx, cx, cy, r, sc, reveal=reveal)
            return
        e = ease_out_cubic(reveal)
        dy = (1.0 - e) * 26.0 * sc
        scale_k = 1.0 if reveal >= 0.999 else (0.50 + 0.50 * e + math.sin(reveal * math.pi) * 0.10)
        r_eff = r * scale_k
        cy_eff = cy + dy
        ready = slot.ready
        lbl_y = cy_eff - r_eff - 22 * sc - (1.0 - e) * 6.0 * sc
        text(self.fonts.ui, slot.label, cx, lbl_y, 10 * sc,
             C(config.TEXT_DIM if ready else config.TEXT_FAINT, e), spacing=1, align="center")
        self._rings_reveal(cx, cy_eff, r_eff, sc, 1.0 if ready else 0.55, reveal, accent)
        flare = 0.0 if reveal >= 0.999 else math.sin(reveal * math.pi)
        icon_a = (150 if ready else 60) + 105 * flare
        self._icon(idx, cx, cy_eff, r_eff, sc, _rgba(accent, icon_a * e))
        c = (cx, cy_eff)
        kb_a = 1.0 if reveal >= 0.999 else max(0.0, min(1.0, (reveal - 0.30) / 0.55))
        if not ready:
            # Radial cooldown sweep, clockwise from 12 o'clock.
            frac = slot.cooldown_fraction
            _C.DrawCircleSector(c, r_eff - 2.5 * sc, -90.0, -90.0 + 360.0 * frac, 64, (0, 0, 0, int(165 * e)))
            _C.DrawRing(c, r_eff + 3 * sc, r_eff + 5 * sc, -90.0 + 360.0 * frac, 270.0, 64, _rgba(accent, 200 * e))
            label = f"{max(0.1, slot.remaining):.1f}"
            m = measure(self.fonts.ui, label, 18 * sc, 1)
            text(self.fonts.ui, label, cx, cy_eff - m.y / 2, 18 * sc, C(config.TEXT, e), spacing=1, align="center")
        else:
            glow_line(cx, cy_eff + r_eff + 14 * sc, r_eff * 1.6 * e, accent,
                      config.CYAN_ACCENT if accent != config.CYAN_ACCENT else config.RED_ACCENT,
                      min(1.0, (0.8 + 0.5 * flare)) * e)
            self._keybind(slot.keybind, cx, cy_eff, sc, alpha=kb_a)
        if self._press.get(slot.label):
            _C.DrawCircleV(c, r_eff, (255, 255, 255, int(110 * self._press[slot.label])))
        if self._deny.get(slot.label):
            _C.DrawRing(c, r_eff, r_eff + 3 * sc, 0, 360, 64, _rgba(config.RED_ACCENT, 255 * self._deny[slot.label]))

    def _reserved(self, slot: AbilitySlot, idx: int, cx: float, cy: float, r: float, sc: float,
                  reveal: float = 1.0) -> None:
        """Bound but not implemented yet (CLAUDE.md 15.5): dim medallion + keybind."""
        e = ease_out_cubic(reveal)
        dy = (1.0 - e) * 26.0 * sc
        scale_k = 1.0 if reveal >= 0.999 else (0.50 + 0.50 * e + math.sin(reveal * math.pi) * 0.10)
        r_eff = r * scale_k
        cy_eff = cy + dy
        text(self.fonts.ui, slot.label, cx, cy_eff - r_eff - 26 * sc, 13 * sc,
             C(config.TEXT_FAINT, e), spacing=3, align="center")
        self._rings_reveal(cx, cy_eff, r_eff, sc, 0.35, reveal, config.TEXT_DIM)
        self._icon(idx, cx, cy_eff, r_eff, sc, _rgba(config.TEXT_FAINT, 70 * e))
        kb_a = 1.0 if reveal >= 0.999 else max(0.0, min(1.0, (reveal - 0.30) / 0.55))
        self._keybind(slot.keybind, cx, cy_eff, sc, dim=True, alpha=kb_a)
        text(self.fonts.ui, "SOON", cx, cy_eff + r_eff + 8 * sc, 11 * sc,
             C(config.TEXT_FAINT, e), spacing=3, align="center")
        if self._deny.get(slot.label):
            _C.DrawRing((cx, cy_eff), r_eff, r_eff + 3 * sc, 0, 360, 64,
                        _rgba(config.TEXT_DIM, 200 * self._deny[slot.label]))

    def _reticle(self, w: int, h: int, sc: float, t: float = 0.0, ov: dict | None = None) -> None:
        """High-contrast tactical reticle with obsidian outline, target-lock tint, and bow charge contraction."""
        from .camera import RETICLE_Y
        ov = ov or {}
        cx, cy = w / 2, h * RETICLE_Y
        aiming = bool(ov.get("aiming"))
        on_tgt = bool(ov.get("on_target"))
        charge = max(0.0, min(1.0, float(ov.get("charge", 0.0))))
        full = aiming and charge >= 0.999
        ult_ready = bool(ov.get("ult_ready"))
        ult_t = float(ov.get("ult_ready_t", t))

        # Dynamic spread: tightens cleanly as bow draws, and snaps slightly inward when locked on an enemy
        if aiming:
            g = (12.5 - 6.5 * charge) * sc
            L = (11.5 + 2.0 * charge) * sc
        else:
            g = (5.8 if on_tgt else 7.2) * sc
            L = (11.0 if on_tgt else 10.2) * sc

        # Throbbing expanding cross when Ultimate is charged (lub-DUB dual-beat pulse that expands & fades)
        if ult_ready:
            period = 1.15
            phase = (ult_t % period) / period
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            for offset, dur, amp in ((0.0, 0.76, 1.0), (0.23, 0.60, 0.70)):
                dt_p = (phase - offset) % 1.0
                if dt_p >= dur:
                    continue
                p = dt_p / dur
                ease = 1.0 - (1.0 - p) ** 2.3
                fade_in = min(1.0, p / 0.12)
                alpha = fade_in * ((1.0 - p) ** 1.65) * amp
                if alpha <= 0.01:
                    continue
                r0 = g + (1.5 + 26.0 * ease) * sc
                arm = (10.5 + 16.5 * ease) * sc
                r1 = r0 + arm
                th_halo = max(2.2, (6.2 - 2.4 * ease) * sc)
                th_core = max(1.2, (2.6 - 0.9 * ease) * sc)
                halo_col = _rgba(config.GOLD, 125 * alpha)
                core_col = (255, 246, 195, max(0, min(255, int(235 * alpha))))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    p0 = (cx + dx * r0, cy + dy * r0)
                    p1 = (cx + dx * r1, cy + dy * r1)
                    _C.DrawLineEx(p0, p1, th_halo, halo_col)
                    _C.DrawLineEx(p0, p1, th_core, core_col)
            _C.EndBlendMode()

        outline = (4, 6, 10, 225)
        if on_tgt:
            tick_col = (255, 86, 102, 250)
            dot_col = (255, 226, 120, 255)
        elif full:
            tick_col = _rgba(config.GOLD, 255)
            dot_col = (255, 252, 232, 255)
        else:
            tick_col = (255, 252, 244, 242)
            dot_col = _rgba(config.GOLD, 255)

        th_out = max(3.0, 4.4 * sc)
        th_in = max(1.6, 2.2 * sc)
        pad = 1.0 * sc

        # 4-way crosshair ticks: dark outline pass first, then luminous core
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p0 = (cx + dx * (g - pad), cy + dy * (g - pad))
            p1 = (cx + dx * (g + L + pad), cy + dy * (g + L + pad))
            _C.DrawLineEx(p0, p1, th_out, outline)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p0 = (cx + dx * g, cy + dy * g)
            p1 = (cx + dx * (g + L), cy + dy * (g + L))
            _C.DrawLineEx(p0, p1, th_in, tick_col)

        # Diagonal precision chevrons when locked on target (or during full bow aim)
        if on_tgt or aiming:
            diag_r = (g + 1.5 * sc) if on_tgt else (17.5 * sc)
            diag_len = (4.2 if on_tgt else 3.2) * sc
            d_col = (255, 96, 112, 245) if on_tgt else _rgba(config.GOLD if full else (240, 245, 255), 210)
            inv_s2 = 0.70710678
            for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                dx, dy = sx * inv_s2, sy * inv_s2
                q0 = (cx + dx * diag_r, cy + dy * diag_r)
                q1 = (cx + dx * (diag_r + diag_len), cy + dy * (diag_r + diag_len))
                _C.DrawLineEx(q0, q1, max(2.4, 3.6 * sc), outline)
                _C.DrawLineEx(q0, q1, max(1.2, 1.8 * sc), d_col)

        # Center dot: obsidian halo + crisp glowing pip
        dot_r = (2.6 if (on_tgt or full) else 2.2) * sc
        _C.DrawCircleV((cx, cy), dot_r + 1.6 * sc, outline)
        _C.DrawCircleV((cx, cy), dot_r, dot_col)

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

    def _keybind(self, label: str, cx: float, cy: float, sc: float, dim: bool = False, alpha: float = 1.0) -> None:
        if alpha <= 0.01:
            return
        size = (20 if len(label) <= 3 else 15) * sc
        m = measure(self.fonts.ui, label, size, 2)
        pad_x, pad_y = 8 * sc, 3 * sc
        cap = (cx - m.x / 2 - pad_x, cy - m.y / 2 - pad_y, m.x + 2 * pad_x, m.y + 2 * pad_y)
        _C.DrawRectangleRounded(cap, 0.35, 8, (0, 0, 0, int((120 if dim else 160) * alpha)))
        text(self.fonts.ui, label, cx, cy - m.y / 2, size, C(config.TEXT_DIM if dim else config.TEXT, alpha), spacing=2,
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
