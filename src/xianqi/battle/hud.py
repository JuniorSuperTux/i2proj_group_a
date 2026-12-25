"""Arena battle HUD (CLAUDE.md 13.1-13.2), in the frameless house style of the
board HUD (Section 2.1): text floats over the scene, the serif title face for
big numbers, spaced capitals for labels, crimson -> cyan glow lines, gold inlay
rings borrowed from the pieces.

    [GLYPH NAME ROLE]              03:00              [ROLE NAME GLYPH]
    [RED GEL HP BAR]          RIVERSIDE ARENA          [BLACK GEL HP BAR]

                               3D ARENA

    (Q) ULTIMATE (100/100)              (LMB BASIC) (E SPECIAL) (SHIFT DASH)

Keybinds sit on top of each ability medallion and are replaced by an "X.X"
countdown while it cools down. No bar backgrounds: empty HUD regions show the
arena.
"""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp, ease_out_cubic
from ..game.pieces import Side
from ..render.assets import INLAY_GOLD
from ..render.gl import ShaderProgram, draw_fullscreen_quad
from ..ui.widgets import (
    get_display_font,
    AERO_SHEEN,
    INLAY_BRASS,
    C,
    Toasts,
    draw_aero_panel,
    draw_piece_icon,
    ellipsize,
    fit_size,
    get_body_font,
    get_heading_font,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
)
from .state import AbilitySlot, BattleResult, BattleState, FighterStatus, UltGauge

# Gel colour sets per side: (deep, base, highlight, rim)
GEL = {
    Side.RED: ((90, 0, 18), (205, 22, 52), (255, 120, 140), config.RED_ACCENT),
    Side.BLACK: ((0, 40, 52), (34, 38, 52), (150, 205, 225), config.CYAN_ACCENT),
}
MEDALLION = (14, 10, 10, 200)


ARENA_EPITHET = {
    "IMPERIAL PALACE": "THE THRONE SANCTUARY",
    "RIVERSIDE": "THE RIVER CROSSING",
    "SCARRED LAND": "THE ASHEN FRONTIER",
    "BATTLE-SCARRED LAND": "THE ASHEN FRONTIER",
}


def draw_boss_arena_banner(title: str, w: float, h: float, sc: float,
                           alpha: float, drift: float = 0.0) -> None:
    """Dramatic boss-battle style arena title card (smoky ink veil + expanding carved letters
    + antique tarnished-gold ceremonial hairline & diamond seal, no neon stripe)."""
    if alpha <= 0.01:
        return
    font = get_display_font()              # the board's dive-in and the duel show the same card
    a = max(0.0, min(1.0, alpha))
    cx = w * 0.5
    cy = h * 0.205
    title_up = title.upper()
    epithet = ARENA_EPITHET.get(title_up, "DUEL ARENA")

    # Atmospheric soft smoky obsidian band fading cleanly to transparent at left/right edges
    band_w = min(w * 0.86, 860.0 * sc)
    band_h = 114.0 * sc
    by = int(cy - 18.0 * sc)
    bh = int(band_h)
    half_bw = int(band_w * 0.5)
    ink = (5, 4, 7, int(152 * a))
    clear = (5, 4, 7, 0)
    _C.DrawRectangleGradientH(int(cx - half_bw), by, half_bw, bh, clear, ink)
    _C.DrawRectangleGradientH(int(cx), by, half_bw, bh, ink, clear)

    # Expanding carved uppercase title (drifts outward softly like a Souls/Sekiro area reveal)
    sp = (6.5 + 3.5 * max(0.0, min(1.0, drift))) * sc
    title_sz = 36.0 * sc
    m_t = measure(font, title_up, title_sz, sp)
    max_tw = w - 64.0
    if m_t.x > max_tw and m_t.x > 0:
        scale_down = max_tw / m_t.x
        title_sz *= scale_down
        sp *= scale_down
        m_t = measure(font, title_up, title_sz, sp)

    # Subtle warm antique-gold back-halo + deep obsidian carved shadow + warm parchment-ivory face
    ty = cy
    glow_text(font, title_up, cx, ty, title_sz,
              C((248, 236, 206), a), C((196, 134, 52), a),
              spacing=sp, align="center", strength=0.58 * a)

    # Ceremonial tarnished-gold hairline extending symmetrically from a center diamond crest (── ◆ ──)
    line_y = ty + m_t.y + 13.0 * sc
    line_half = min(band_w * 0.44, max(160.0 * sc, m_t.x * 0.62)) * (0.45 + 0.55 * a)
    dia_r = 5.5 * sc
    gold_mid = (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(215 * a))
    gold_clear = (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], 0)
    seg_w = max(4, int(line_half - dia_r - 8.0 * sc))
    _C.DrawRectangleGradientH(int(cx - dia_r - 8.0 * sc - seg_w), int(line_y - 1), seg_w, 2, gold_clear, gold_mid)
    _C.DrawRectangleGradientH(int(cx + dia_r + 8.0 * sc), int(line_y - 1), seg_w, 2, gold_mid, gold_clear)
    # Center carved gold diamond ornament
    _C.DrawPoly((cx, line_y), 4, dia_r, 0.0, (244, 212, 132, int(235 * a)))
    _C.DrawPolyLinesEx((cx, line_y), 4, dia_r + 2.5 * sc, 0.0, 1.0, (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(145 * a)))

    # Ceremonial epithet whisper beneath the diamond seal
    ep_sp = (3.2 + 1.4 * max(0.0, min(1.0, drift))) * sc
    text(font, epithet, cx, line_y + 12.0 * sc, 11.5 * sc,
         C(INLAY_BRASS, 0.88 * a), spacing=ep_sp, align="center")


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
        self._music_cover_tex: dict[str, object] = {}
        self._music_placeholder_tex = None
        self.reset(state)

    def reset(self, state: BattleState) -> None:
        self._bars = {"player": _BarAnim(state.player.hp_ratio), "enemy": _BarAnim(state.enemy.hp_ratio)}
        self._intro_hp_full = False
        self._press: dict[str, float] = {}
        self._deny: dict[str, float] = {}
        self._vig = 0.0
        self._dmg_nums: list[dict] = []       # floating 3D-projected damage numbers
        self._hit_arcs: list[dict] = []       # directional off-screen hit-indicator arcs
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
        for tex in self._music_cover_tex.values():
            if tex is not None:
                _C.UnloadTexture(tex)
        self._music_cover_tex.clear()
        if self._music_placeholder_tex is not None:
            _C.UnloadTexture(self._music_placeholder_tex)
            self._music_placeholder_tex = None

    def notify_pressed(self, key: str, accepted: bool) -> None:
        (self._press if accepted else self._deny)[key] = 1.0

    def toast(self, title: str, sub: str = "", color=config.GOLD, life: float = 2.2) -> None:
        self.toasts.push(title, sub, color, life)

    def push_damage_number(self, world_pos, amount: float, *, heavy: bool = False,
                           crit: bool = False, burn: bool = False) -> None:
        """Spawn a sleek glassy floating 3D damage number above the strike point."""
        self._dmg_nums.append({
            "pos": (world_pos[0] + random.uniform(-0.22, 0.22),
                    world_pos[1] + random.uniform(0.18, 0.42),
                    world_pos[2] + random.uniform(-0.22, 0.22)),
            "text": f"{int(round(amount))}{'!' if crit else ''}",
            "sub": "COUNTER" if crit else "",
            "age": 0.0,
            "life": 1.05 if (heavy or crit) else 0.82,
            "vy": 1.35 if (heavy or crit) else 1.05,
            "heavy": heavy,
            "crit": crit,
            "burn": burn,
        })
        if len(self._dmg_nums) > 28:
            self._dmg_nums = self._dmg_nums[-28:]

    def push_hit_arc(self, rel_angle: float, heavy: bool = False) -> None:
        """Add a directional edge-arc pointing toward an incoming strike (`rel_angle` rad, 0=front)."""
        self._hit_arcs.append({
            "ang": float(rel_angle),
            "age": 0.0,
            "life": 0.72 if heavy else 0.52,
            "heavy": bool(heavy),
        })
        if len(self._hit_arcs) > 8:
            self._hit_arcs = self._hit_arcs[-8:]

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
        for item in self._dmg_nums:
            item["age"] += dt
            p = item["pos"]
            item["pos"] = (p[0], p[1] + item["vy"] * dt, p[2])
            item["vy"] *= math.exp(-dt * 2.8)
        self._dmg_nums = [it for it in self._dmg_nums if it["age"] < it["life"]]
        for arc in self._hit_arcs:
            arc["age"] += dt
        self._hit_arcs = [a for a in self._hit_arcs if a["age"] < a["life"]]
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
        q_tier = int(ov.get("quality_tier", 2))
        self._draw_vignette(w, h, t, quality_tier=q_tier)
        self._draw_overhead_emblems(sc, t, ov.get("emblems"), quality_tier=q_tier)
        cam3d = ov.get("camera")
        if cam3d is not None:
            self._draw_damage_numbers(w, h, sc, cam3d)
            if ov.get("lock_pos") is not None and phase == "fight":
                self._draw_lock_reticle(w, h, sc, t, cam3d, ov["lock_pos"])
        piece_style = str(ov.get("piece_style", "text")).lower()
        self._draw_top(state, w, sc, t, alpha=top_alpha, hp_u=hp_u, hp_surge=hp_surge, piece_style=piece_style)
        self._draw_bottom(state, w, h, sc, t, ult_u=ult_u, slot_us=slot_us)
        if phase == "fight" and ov.get("waiting") is None:
            self._reticle(w, h, sc, t, ov)
            self._draw_hit_arcs(w, h, sc)
            self._kit_overlay(w, h, sc, t, ov)
        self._draw_arena_banner(state, w, h, sc, ov)
        self._draw_now_playing(w, h, sc, t, ov)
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
            basic_lbl = ov.get("basic_key", "LMB")
            text(self.fonts.ui, f"{basic_lbl}  DROP THE BOMB   ·   {ov.get('target_left', 0.0):.1f} s   ·   INVINCIBLE",
                 cx, h * 0.62 + 40 * sc, 14 * sc, C(config.TEXT_DIM), spacing=3, align="center")
        badges = [(lbl, col, v) for lbl, col, v in (("STUNNED", config.GOLD, ov.get("stun", 0.0)),
                                                     ("BURNING", (255, 120, 40), ov.get("burn", 0.0)),
                                                     ("BOOST +30%", (80, 195, 255), ov.get("buff", 0.0))) if v > 0.0]
        if badges:
            hf = get_heading_font()
            bx = 28 * sc
            by = 118 * sc
            for lbl, col, v in badges:
                txt = f"{lbl}  {v:.1f}s"
                mw = measure(hf, txt, 12 * sc, 1.0).x
                pw = mw + 22 * sc
                ph = 24 * sc
                draw_aero_panel(rl.Rectangle(bx, by, pw, ph),
                                alpha=0.88, accent=col, tint="aqua", roundness=0.45, glow=0.45)
                text(hf, txt, bx + 11 * sc, by + 5 * sc, 12 * sc, C(col), spacing=1.0, shadow=False)
                bx += pw + 8 * sc

    # Now Playing timing after START! fades out (START! clears at fight_t = 0.55s)
    NOW_PLAYING_START = 0.55
    NOW_PLAYING_IN = 0.45
    NOW_PLAYING_HOLD = 4.20
    NOW_PLAYING_OUT = 0.65

    @classmethod
    def now_playing_progress(cls, phase: str | None, fight_t: float) -> tuple[float, float]:
        """Return (alpha, slide_u) for the post-START! Now Playing indicator."""
        if phase != "fight":
            return 0.0, 0.0
        elapsed = fight_t - cls.NOW_PLAYING_START
        total = cls.NOW_PLAYING_IN + cls.NOW_PLAYING_HOLD + cls.NOW_PLAYING_OUT
        if elapsed <= 0.0 or elapsed >= total:
            return 0.0, 0.0
        if elapsed < cls.NOW_PLAYING_IN:
            u = ease_out_cubic(elapsed / cls.NOW_PLAYING_IN)
            return u, u
        if elapsed < cls.NOW_PLAYING_IN + cls.NOW_PLAYING_HOLD:
            return 1.0, 1.0
        out_u = (elapsed - cls.NOW_PLAYING_IN - cls.NOW_PLAYING_HOLD) / cls.NOW_PLAYING_OUT
        a = max(0.0, 1.0 - out_u * out_u)
        return a, 1.0 - 0.35 * out_u

    def _music_art_tex(self, meta):
        """Return a Raylib texture for embedded song cover art, or a carved Xianqi placeholder."""
        if meta is not None and getattr(meta, "cover_bytes", None):
            k = getattr(meta, "key", "") or "track"
            if k in self._music_cover_tex:
                return self._music_cover_tex[k]
            try:
                import io
                from PIL import Image
                from ..render.assets import _pil_to_texture

                im = Image.open(io.BytesIO(meta.cover_bytes)).convert("RGBA")
                # Center-crop to square and resize cleanly to 160x160
                side = min(im.width, im.height)
                left = (im.width - side) // 2
                top = (im.height - side) // 2
                im = im.crop((left, top, left + side, top + side)).resize((160, 160), Image.Resampling.LANCZOS)
                tex = _pil_to_texture(im, mipmaps=True)
                self._music_cover_tex[k] = tex
                return tex
            except Exception:
                self._music_cover_tex[k] = None
        if self._music_placeholder_tex is None:
            from PIL import Image, ImageDraw
            from ..render.assets import _pil_to_texture

            sz = 256
            img = Image.new("RGBA", (sz, sz), (14, 12, 17, 255))
            d = ImageDraw.Draw(img)
            # Subtle warm-rosewood to obsidian radial gradient feel using concentric rings
            for r in range(sz // 2, 0, -4):
                u = r / (sz * 0.5)
                c = (int(34 - 22 * u), int(24 - 14 * u), int(22 - 8 * u), 255)
                d.ellipse((sz // 2 - r, sz // 2 - r, sz // 2 + r, sz // 2 + r), fill=c)
            # Engraved antique brass double seal circles
            d.ellipse((24, 24, sz - 24, sz - 24), outline=(228, 190, 114, 175), width=5)
            d.ellipse((46, 46, sz - 46, sz - 46), outline=(228, 190, 114, 95), width=2)
            # Crisp beamed musical note silhouette in warm antique gold
            gold = (242, 206, 130, 240)
            d.polygon([(104, 84), (176, 68), (176, 92), (104, 108)], fill=gold)
            d.rectangle((104, 88, 116, 172), fill=gold)
            d.rectangle((164, 72, 176, 156), fill=gold)
            d.ellipse((74, 152, 118, 186), fill=gold)
            d.ellipse((134, 136, 178, 170), fill=gold)
            out = img.resize((128, 128), Image.Resampling.LANCZOS)
            self._music_placeholder_tex = _pil_to_texture(out, mipmaps=True)
        return self._music_placeholder_tex

    def _draw_now_playing(self, w: int, h: int, sc: float, t: float, ov: dict) -> None:
        """Style B: Frameless Ink & Brass Ribbon showing the active battle track after START!"""
        meta = ov.get("now_playing")
        if meta is None:
            return
        alpha, slide_u = self.now_playing_progress(ov.get("phase"), float(ov.get("fight_t", 0.0)))
        if alpha <= 0.008:
            return

        title = meta.display_title.upper()
        artist = meta.display_artist
        has_cover = bool(getattr(meta, "cover_bytes", None))

        ui_f = self.fonts.ui
        body_f = get_body_font()
        art_sz = 54.0 * sc
        pad_y = 10.0 * sc
        pad_r = 18.0 * sc
        eq_w = 24.0 * sc
        ribbon_h = art_sz + pad_y * 2.0

        t_sz = 12.5 * sc
        a_sz = 15.0 * sc
        max_text_w = min(295.0 * sc, w * 0.30)
        t_sz = fit_size(ui_f, title, t_sz, max_text_w, 1.0, min_size=9.0 * sc)
        if measure(ui_f, title, t_sz, 1.0).x > max_text_w:
            title = ellipsize(ui_f, title, t_sz, max_text_w, 1.0)
        if measure(body_f, artist, a_sz, 0.4).x > max_text_w:
            artist = ellipsize(body_f, artist, a_sz, max_text_w, 0.4)

        tw = max(
            measure(ui_f, "NOW PLAYING", 9.0 * sc, 1.4).x,
            measure(ui_f, title, t_sz, 1.0).x,
            measure(body_f, artist, a_sz, 0.4).x,
        )
        content_w = art_sz + 14.0 * sc + tw + 18.0 * sc + eq_w + pad_r
        fade_lead = 44.0 * sc
        ribbon_w = content_w + fade_lead

        slide_px = (1.0 - slide_u) * 38.0 * sc
        rx = w - ribbon_w - 18.0 * sc + slide_px
        ry = 122.0 * sc

        # 1. Frameless smoky obsidian ink gradient veil (fades smoothly from transparent on left to ink on right)
        lead_i = max(4, int(fade_lead))
        body_i = max(4, int(content_w))
        ink = (6, 7, 12, int(206 * alpha))
        ink_mid = (6, 7, 12, int(172 * alpha))
        clear = (6, 7, 12, 0)
        _C.DrawRectangleGradientH(int(rx), int(ry), lead_i, int(ribbon_h), clear, ink_mid)
        _C.DrawRectangleGradientH(int(rx) + lead_i, int(ry), body_i, int(ribbon_h), ink_mid, ink)
        # Subtle right-edge antique gold accent bar
        _C.DrawRectangleRec(
            (rx + ribbon_w - 2.4 * sc, ry + 6.0 * sc, 2.4 * sc, ribbon_h - 12.0 * sc),
            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(215 * alpha)),
        )

        # 2. Framed square cover art (real embedded art or carved Xianqi placeholder + subtle spin arc)
        art_x = rx + fade_lead
        art_y = ry + pad_y
        tex = self._music_art_tex(meta)
        if tex is not None:
            _C.DrawTexturePro(
                tex,
                (0.0, 0.0, float(tex.width), float(tex.height)),
                (art_x, art_y, art_sz, art_sz),
                (0.0, 0.0),
                0.0,
                (255, 255, 255, int(245 * alpha)),
            )
        if not has_cover:
            # Subtle live rotating cyan highlight ring on placeholder vinyl seal
            acx, acy = art_x + art_sz * 0.5, art_y + art_sz * 0.5
            ang0 = (t * 85.0) % 360.0
            _C.DrawRing((acx, acy), art_sz * 0.28, art_sz * 0.32, ang0, ang0 + 130.0, 20,
                        (0, 229, 255, int(165 * alpha)))
        _C.DrawRectangleLinesEx(
            (art_x, art_y, art_sz, art_sz),
            max(1.2, 1.5 * sc),
            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(225 * alpha)),
        )

        # 3. Text stack + ceremonial tarnished-gold hairline
        tx = art_x + art_sz + 14.0 * sc
        text(ui_f, "NOW PLAYING", tx, art_y + 1.0 * sc, 9.0 * sc, C(INLAY_BRASS, 0.92 * alpha), spacing=1.4, shadow=False)
        text(ui_f, title, tx, art_y + 16.0 * sc, t_sz, C(config.TEXT, alpha), spacing=1.0)
        hl_y = art_y + 16.0 * sc + t_sz + 5.0 * sc
        hl_w = max(24, int(tw + 14.0 * sc))
        _C.DrawRectangleGradientH(
            int(tx), int(hl_y), hl_w, max(1, int(1.4 * sc)),
            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(210 * alpha)),
            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], 0),
        )
        text(body_f, artist, tx, hl_y + 4.5 * sc, a_sz, C(config.TEXT_DIM, 0.95 * alpha), spacing=0.4, shadow=False)

        # 4. Minimalist 4-bar live equalizer on far right
        eq_x = rx + ribbon_w - pad_r - eq_w
        eq_bot = art_y + art_sz - 6.0 * sc
        bar_w = max(2.2, 3.0 * sc)
        bar_gap = max(4.2, 5.4 * sc)
        for i in range(4):
            bh = (5.0 + abs(math.sin(t * (5.0 + i * 1.35) + i * 1.4)) * 16.0) * sc
            bcol = config.CYAN_ACCENT if i % 2 == 0 else config.RED_ACCENT
            _C.DrawRectangleRec(
                (eq_x + i * bar_gap, eq_bot - bh, bar_w, bh),
                (int(bcol[0]), int(bcol[1]), int(bcol[2]), int(225 * alpha)),
            )

    def _draw_arena_banner(self, state: BattleState, w: int, h: int, sc: float, ov: dict) -> None:
        phase = ov.get("phase")
        if ov.get("intro_skip"):
            return
        if phase == "connecting":
            alpha = 1.0
            drift = 0.15
        elif phase == "countdown":
            pt = float(ov.get("phase_t", 0.0))
            alpha = min(1.0, max(0.0, pt / 0.25))
            drift = 0.15 + 0.40 * min(1.0, pt / 2.8)
        elif phase == "fight":
            ft = float(ov.get("fight_t", 99.0))
            # Linger briefly (~2.4s) into combat before dissolving softly like ash
            if ft >= 2.40:
                return
            alpha = 1.0 if ft < 1.35 else max(0.0, 1.0 - (ft - 1.35) / 1.05)
            drift = 0.55 + 0.45 * min(1.0, ft / 2.40)
        else:
            return
        draw_boss_arena_banner(state.arena.title, float(w), float(h), sc, alpha, drift=drift)

    def _draw_3d_countdown(self, label: str, cx: float, cy: float, size: float, sc: float, alpha: float) -> None:
        if alpha <= 0.01:
            return
        font = get_display_font()
        spacing = 8.0
        m = measure(font, label, size, spacing)
        x = cx - m.x * 0.5
        y = cy - m.y * 0.5
        b = label.encode("utf-8")
        # Unified radiant gold-amber 3D palette matching START!
        face = (250, 243, 226)
        rim = (232, 204, 146)
        depth_back = (30, 24, 20)
        depth_front = (150, 116, 66)

        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        for ox, oy, ga in ((-4, 0, 0.20), (4, 0, 0.20), (0, -4, 0.20), (0, 4, 0.20),
                           (-8, -4, 0.11), (8, 4, 0.11)):
            _C.DrawTextEx(font, b, (x + ox * sc, y + oy * sc), size, spacing, _rgba(rim, 255 * ga * alpha))
        _C.EndBlendMode()

        layers = 3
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

    def _draw_overhead_emblems(self, sc: float, t: float, emblems, quality_tier: int = 2) -> None:
        if not emblems:
            return
        sh = self.emblem_sh
        sh.set_float("u_time", t)
        sh.set_int("u_quality", int(quality_tier))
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

    def _draw_vignette(self, w: int, h: int, t: float, quality_tier: int = 2) -> None:
        if self._vig < 0.005:
            return
        p = self.vignette
        p.set_float("u_time", t)
        p.set_float("u_intensity", self._vig)
        p.set_int("u_quality", int(quality_tier))
        p.set_vec("u_resolution", (float(_C.GetRenderWidth()), float(_C.GetRenderHeight())))
        _C.BeginShaderMode(p.shader)
        draw_fullscreen_quad(w, h)
        _C.EndShaderMode()

    # top row (Layout A: Imperial Blade with large circular crest + lower-extending gel HP bar) --
    def _draw_top(self, state: BattleState, w: int, sc: float, t: float,
                  alpha: float = 1.0, hp_u: float = 1.0, hp_surge: float = 0.0,
                  piece_style: str = "text") -> None:
        if alpha <= 0.005:
            return
        margin = 26 * sc
        rad = 46 * sc
        y = 14 * sc
        bar_h = 28 * sc
        pcy = y + rad
        bar_y = pcy + rad - bar_h - 4 * sc
        pcx = margin + rad
        ecx = w - margin - rad
        # Leave clean space around the center chronometer crest
        timer_half = 108 * sc
        max_bar = max(120.0, (w * 0.5 - timer_half) - (pcx + rad * 0.66))
        bar_w = min(445 * sc, max_bar)

        p_bar_x = pcx + rad * 0.66
        e_bar_x = ecx - rad * 0.66 - bar_w

        # Draw socket bridges + sculpted gel HP bars FIRST so the big medallions cleanly overlap them
        self._draw_bar_socket(pcx + rad * 0.30, bar_y, (p_bar_x - (pcx + rad * 0.30)) + 16 * sc, bar_h,
                              state.player, self._bars["player"], sc, alpha)
        self._gel_bar((p_bar_x, bar_y, bar_w, bar_h), state.player, self._bars["player"], t, False, sc,
                      alpha=alpha, hp_u=hp_u, hp_surge=hp_surge)

        self._draw_bar_socket(e_bar_x + bar_w - 16 * sc, bar_y, ((ecx - rad * 0.30) - (e_bar_x + bar_w)) + 16 * sc,
                              bar_h, state.enemy, self._bars["enemy"], sc, alpha)
        self._gel_bar((e_bar_x, bar_y, bar_w, bar_h), state.enemy, self._bars["enemy"], t, True, sc,
                      alpha=alpha, hp_u=hp_u, hp_surge=hp_surge)

        # Draw large circular piece crests ON TOP + fighter headers above the bars
        self._fighter_header(state.player, pcx, pcy, rad, p_bar_x, bar_y, bar_w, sc, mirrored=False,
                             alpha=alpha, hp_u=hp_u, piece_style=piece_style)
        self._fighter_header(state.enemy, ecx, pcy, rad, e_bar_x, bar_y, bar_w, sc, mirrored=True,
                             alpha=alpha, hp_u=hp_u, piece_style=piece_style)
        self._timer(state, w / 2, 16 * sc, sc, t, alpha=alpha)

    def _draw_bar_socket(self, x: float, y: float, w: float, h: float, f: FighterStatus,
                         anim: _BarAnim, sc: float, alpha: float) -> None:
        """Carved brass-wood bridge anchoring the HP bar seamlessly into the lower rim of the big circle."""
        if w <= 1.0:
            return
        deep, base, hi, _ = GEL[f.side]
        _C.DrawRectangleRec((x, y, w, h), (12, 13, 18, int(215 * alpha)))
        if anim.fill > 0.002:
            ins = 2 * sc
            _C.DrawRectangleRec((x, y + ins, w, max(1.0, h - 2 * ins)), _rgba(base, 245 * alpha))
            _C.DrawRectangleRec((x, y + ins + 1.5 * sc, w, max(1.5 * sc, (h - 2 * ins) * 0.22)),
                                (238, 252, 255, int(95 * alpha)))
        _C.DrawLineEx((x, y), (x + w, y), max(1.2, 1.6 * sc), _rgba(INLAY_GOLD, 210 * alpha))
        _C.DrawLineEx((x, y + h), (x + w, y + h), max(1.2, 1.6 * sc), _rgba(INLAY_GOLD, 210 * alpha))

    @staticmethod
    def _circle_arc_x(cx: float, cy: float, rad: float, y_top: float, y_bot: float,
                      pad: float, mirrored: bool) -> float:
        """Return the horizontal anchor that hugs the outer circular contour of the medallion
        across vertical band [y_top, y_bot] with clearance `pad`."""
        if y_top <= cy <= y_bot:
            dy = 0.0
        else:
            dy = min(abs(y_top - cy), abs(y_bot - cy))
        chord = math.sqrt(max(0.0, rad * rad - dy * dy))
        return (cx - chord - pad) if mirrored else (cx + chord + pad)

    def _fighter_header(self, f: FighterStatus, cx: float, cy: float, rad: float,
                        bar_x: float, bar_y: float, bw: float, sc: float, mirrored: bool,
                        alpha: float = 1.0, hp_u: float = 1.0, piece_style: str = "text") -> None:
        font = self.fonts.ui
        col = side_color(f.side)
        glyph = f.stats.glyph(f.side)
        name = f.stats.name
        is_icon = piece_style == "icon"

        # Subtle outer glow halo + drop shadow behind the large circular piece crest
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawCircleV((cx, cy), rad + 6.0 * sc, _rgba(col, 34 * alpha))
        _C.EndBlendMode()
        _C.DrawCircleV((cx + 2 * sc, cy + 4 * sc), rad, (2, 3, 6, int(145 * alpha)))

        # Lacquered wood-glass disc + Frutiger Aero glossy dome + carved brass double ring
        _C.DrawCircleV((cx, cy), rad, (16, 15, 20, int(232 * alpha)))
        _C.DrawCircleSector((cx, cy - rad * 0.14), rad * 0.80, 195.0, 345.0, 28,
                            (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int(52 * alpha)))
        _C.DrawRing((cx, cy), rad - 3.2 * sc, rad, 0.0, 360.0, 56, _rgba(col, 238 * alpha))
        _C.DrawRing((cx, cy), rad - 7.0 * sc, rad - 5.4 * sc, 0.0, 360.0, 56, _rgba(INLAY_GOLD, 205 * alpha))

        if is_icon:
            tex = self._ui_icon_tex(f.stats.kind)
            draw_piece_icon(tex, cx, cy, rad * 1.44, col, alpha=alpha, glow=True, flip_y=True)
        else:
            cjk = getattr(self.fonts, "glyph", None) or font
            gsz = rad * 1.18
            gm = measure(cjk, glyph, gsz, 0.0)
            glow_text(cjk, glyph, cx, cy - gm.y * 0.50, gsz, C(col, alpha), C(col, alpha),
                      spacing=0.0, align="center", strength=0.80 * alpha)

        # Name and Role curve cleanly along the outer circular contour of the medallion (zero overlap!)
        shown_hp = int(round(f.hp * hp_u)) if hp_u < 0.999 else int(math.ceil(f.hp))
        hp_txt = f"{shown_hp}/{f.max_hp}"
        name_sz = 17 * sc
        role_sz = 10.5 * sc
        name_y = cy - rad + 5 * sc          # upper curve of circle (tucked closer in)
        role_y = name_y + name_sz + 8 * sc  # middle equator of circle (curves outward smoothly)
        hp_y = bar_y - 23 * sc
        gap = 10 * sc

        tx_name = self._circle_arc_x(cx, cy, rad, name_y, name_y + name_sz, gap, mirrored)
        tx_role = self._circle_arc_x(cx, cy, rad, role_y, role_y + role_sz, gap, mirrored)

        if not mirrored:
            text(font, name, tx_name, name_y, name_sz, C(config.TEXT, alpha), spacing=1.0)
            text(font, f.role.value, tx_role, role_y, role_sz, C(col, 0.94 * alpha), spacing=1.0)
            text(font, hp_txt, bar_x + bw - 2 * sc, hp_y, 15.5 * sc, C(config.TEXT, alpha),
                 spacing=1.0, align="right")
        else:
            text(font, name, tx_name, name_y, name_sz, C(config.TEXT, alpha), spacing=1.0, align="right")
            text(font, f.role.value, tx_role, role_y, role_sz, C(col, 0.94 * alpha),
                 spacing=1.0, align="right")
            text(font, hp_txt, bar_x + 2 * sc, hp_y, 15.5 * sc, C(config.TEXT, alpha), spacing=1.0, align="left")

    def _gel_bar(self, r, f: FighterStatus, anim: _BarAnim, t: float, mirrored: bool, sc: float,
                 alpha: float = 1.0, hp_u: float = 1.0, hp_surge: float = 0.0) -> None:
        deep, base, hi, rim = GEL[f.side]
        pulse = 0.5 + 0.5 * math.sin(t * 8.0) if f.is_low_hp else 0.0
        rnd, seg = 0.35, 8
        rx, ry, rw, rh = r
        fill = anim.fill if hp_u >= 1.0 else min(anim.fill, f.hp_ratio * hp_u)
        ghost = anim.ghost if hp_u >= 1.0 else fill

        def span(frac):
            ww = rw * frac
            return (rx + rw - ww if mirrored else rx, ry, ww, rh)

        # Additive rim bloom on hit / low HP / intro surge
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRectangleRounded((rx - 5 * sc, ry - 5 * sc, rw + 10 * sc, rh + 10 * sc),
                                rnd, seg, _rgba(rim, (18 + 44 * pulse + 75 * anim.flash + 55 * hp_surge) * alpha))
        _C.EndBlendMode()

        # Translucent smoked-wood recessed trough
        _C.DrawRectangleRounded(r, rnd, seg, (12, 13, 18, int(205 * alpha)))
        if ghost > fill + 0.002:
            _C.DrawRectangleRounded(span(ghost), rnd, seg, (255, 242, 224, int(130 * alpha)))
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
                (core_x + 3 * sc, core_y + 1 * sc, max(0.0, core_w - 6 * sc), core_h * 0.44),
                rnd, seg, _rgba(hi, 128 * alpha),
            )
            # Frutiger Aero glossy aqua-white top specular glass sheen
            _C.DrawRectangleRounded(
                (core_x + 5 * sc, core_y + 1.5 * sc, max(0.0, core_w - 10 * sc), max(1.8 * sc, core_h * 0.20)),
                rnd, seg, (238, 252, 255, int(108 * alpha)),
            )
            if core_w > 0.0 and core_h > 0.0:
                bubble_col = _rgba(hi, 72 * alpha)
                c_hi_x = core_x + core_w
                c_hi_y = core_y + core_h
                for i in range(7):
                    rad = (1.5 + i % 3) * sc
                    if rad * 2.0 < core_w and rad * 2.0 < core_h:
                        ph = (t * (0.08 + 0.03 * i) + i * 0.137) % 1.0
                        bx = core_x + core_w * (1.0 - ph if mirrored else ph)
                        by = core_y + core_h * (0.55 + 0.25 * math.sin(t * 1.7 + i * 2.1))
                        bx = max(core_x + rad, min(c_hi_x - rad, bx))
                        by = max(core_y + rad, min(c_hi_y - rad, by))
                        _C.DrawCircleV((bx, by), rad, bubble_col)
            mx = fx + 3 * sc if mirrored else fx + fw - 3 * sc
            _C.DrawRectangleRec((mx - sc, fy + 2.5 * sc, 2.2 * sc, max(0.0, fh - 5 * sc)),
                                _rgba(hi, min(255, (215 + 40 * hp_surge) * alpha)))
            if hp_surge > 0.02:
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawCircleV((mx, ry + rh * 0.5), rh * (0.65 + 0.35 * hp_surge),
                               _rgba(hi, 145 * hp_surge * alpha))
                _C.EndBlendMode()

        # Subtle quarter-HP etched gold tick marks (25% / 50% / 75%)
        for frac in (0.25, 0.50, 0.75):
            tx = rx + rw * frac
            _C.DrawLineEx((tx, ry + 2 * sc), (tx, ry + 6 * sc), 1.0, _rgba(INLAY_BRASS, 110 * alpha))

        if anim.flash > 0.0:
            _C.DrawRectangleRounded(r, rnd, seg, (255, 255, 255, int(75 * anim.flash * alpha)))
        # Carved gold inlay frame + angled blade accent end-cap
        _C.DrawRectangleRoundedLinesEx(r, rnd, seg, max(1.2, 1.6 * sc), _rgba(INLAY_GOLD, (210 + 45 * pulse) * alpha))

    def _timer(self, state: BattleState, cx: float, y: float, sc: float, t: float, alpha: float = 1.0) -> None:
        secs = int(math.ceil(state.time_remaining))
        label = f"{secs // 60:02d}:{secs % 60:02d}"
        glow = config.GOLD
        size = 30 * sc
        if state.time_remaining <= 10.0 and not state.finished:
            p = 0.5 + 0.5 * math.sin(t * 10.0)
            glow = config.RED_ACCENT
            size *= 1.0 + 0.05 * p
        elif state.time_remaining > 30.0:
            glow = config.CYAN_ACCENT

        # Translucent aqua-wood chronometer crest
        box_w = 178 * sc
        box_h = 50 * sc
        draw_aero_panel(rl.Rectangle(cx - box_w * 0.5, y, box_w, box_h),
                        alpha=0.86 * alpha, accent=glow, tint="aqua", roundness=0.26, glow=0.35 * alpha)
        clock_f = get_display_font()
        font = self.fonts.ui
        m = measure(clock_f, label, size, 2.0)
        glow_text(clock_f, label, cx, y + (box_h - m.y) * 0.50, size, C(config.TEXT, alpha), C(glow, alpha),
                  spacing=2.0, strength=0.7 * alpha)
        ly = y + box_h + 6 * sc
        glow_line(cx, ly, 186 * sc * (0.3 + 0.7 * alpha), config.RED_ACCENT, config.CYAN_ACCENT, 0.65 * alpha)
        text(font, state.arena.title, cx, ly + 6 * sc, 11 * sc, C(config.TEXT_DIM, alpha),
             spacing=1.5, align="center")

    # bottom row ---------------------------------------------------------------------
    def _draw_bottom(self, state: BattleState, w: int, h: int, sc: float, t: float,
                     ult_u: float = 1.0, slot_us: list[float] | None = None) -> None:
        margin = 36 * sc
        accent = side_color(state.player.side)
        font = self.fonts.ui
        if ult_u > 0.01:
            ur = 50 * sc
            ucx, ucy = margin + ur, h - margin - ur - 6 * sc
            ue = ease_out_cubic(ult_u)
            self._ult(state.ult, ucx, ucy, ur, sc, t, accent, reveal=ult_u)
            tx = ucx + ur + 18 * sc - (1.0 - ue) * 20.0 * sc
            ty_off = (1.0 - ue) * 32.0 * sc
            pct = int(min(100, round(state.ult.fraction * 100)))
            text(font, "ULTIMATE", tx, ucy + ty_off - 24 * sc, 11 * sc,
                 C(config.TEXT_DIM, ue), spacing=1.5)
            if state.ult.active > 0.0:
                glow_text(font, f"ACTIVE {state.ult.active:0.1f}", tx, ucy + ty_off - 4 * sc, 18 * sc,
                          C(config.TEXT, ue), C(config.GOLD, ue), align="left", spacing=1.0, strength=0.8 * ue)
            elif state.ult.full:
                glow_text(font, "READY", tx, ucy + ty_off - 4 * sc, 18 * sc, C(config.GOLD, ue),
                          C(config.GOLD, ue), align="left", spacing=1.5, strength=0.75 * ue)
            else:
                text(font, f"{pct}%", tx, ucy + ty_off - 4 * sc, 18 * sc, C(config.TEXT, ue), spacing=1.0)
            from ..ui.skill_showcase import SHOWCASE_META
            ult_name = SHOWCASE_META[state.player.stats.kind]["skills"][2]["title"].upper()
            text(font, ult_name, tx, ucy + ty_off + 20 * sc, 9.5 * sc, C(INLAY_BRASS, 0.85 * ue), spacing=1.0)
            if ult_u < 0.999:
                streak_a = math.sin(ult_u * math.pi)
                glow_line(tx + 54 * sc, ucy + ty_off + 20 * sc, 128 * sc * ue, accent, config.GOLD, 0.85 * streak_a)

        r = 34 * sc
        gap = 24 * sc
        n = len(state.abilities)
        cx0 = w - margin - r - (n - 1) * (2 * r + gap)
        cy = h - margin - r - 6 * sc
        for i, slot in enumerate(state.abilities):
            su = slot_us[i] if slot_us is not None else 1.0
            if su > 0.01:
                self._ability(slot, cx0 + i * (2 * r + gap), cy, r, sc, accent, reveal=su)

    def _rings(self, cx: float, cy: float, r: float, sc: float, alpha: float) -> None:
        c = (cx, cy)
        _C.DrawCircleV(c, r, (10, 18, 26, int(175 * alpha)))
        # Subtle Frutiger Aero translucent glass top highlight crescent
        _C.DrawCircleSector((cx, cy - r * 0.14), r * 0.78, 195.0, 345.0, 28, (210, 245, 255, int(44 * alpha)))
        _C.DrawRing(c, r - 2.2 * sc, r, 0, 360, 72, _rgba(INLAY_GOLD, 235 * alpha))
        _C.DrawRing(c, r - 6.0 * sc, r - 5.0 * sc, 0, 360, 72, (168, 238, 255, int(140 * alpha)))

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

    def _ability(self, slot: AbilitySlot, cx: float, cy: float, r: float, sc: float, accent,
                 reveal: float = 1.0) -> None:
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
        self._icon(slot.label, cx, cy_eff, r_eff, sc, _rgba(accent, icon_a * e))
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
        glow_text(get_display_font(), title, w / 2, h * 0.36, 44 * sc, C(config.TEXT), C(glow), spacing=6, strength=a)
        text(self.fonts.ui, sub, w / 2, h * 0.36 + 62 * sc, 17 * sc, C(config.TEXT_DIM), spacing=3, align="center")
        glow_line(w / 2, h * 0.36 + 94 * sc, 360 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.5)

    def _draw_damage_numbers(self, w: int, h: int, sc: float, cam3d) -> None:
        if not self._dmg_nums:
            return
        cp, ct = cam3d.position, cam3d.target
        fx, fy, fz = ct.x - cp.x, ct.y - cp.y, ct.z - cp.z
        for item in self._dmg_nums:
            p = item["pos"]
            if (p[0] - cp.x) * fx + (p[1] - cp.y) * fy + (p[2] - cp.z) * fz <= 0.2:
                continue
            sp = rl.get_world_to_screen(rl.Vector3(p[0], p[1], p[2]), cam3d)
            if not (-60 <= sp.x <= w + 60 and -60 <= sp.y <= h + 60):
                continue
            u = item["age"] / max(1e-3, item["life"])
            # Pop-in spring scale then silky fade out
            pop = 1.0 + 0.42 * math.exp(-u * 11.0) * math.sin(min(1.0, u * 6.5) * math.pi)
            alpha = min(1.0, u / 0.08) * (1.0 - max(0.0, (u - 0.58) / 0.42) ** 1.6)
            if alpha <= 0.01:
                continue
            if item["crit"]:
                base_sz = 30.0 * sc * pop
                col = (255, 252, 224)
                glow = (125, 242, 255)
            elif item["burn"]:
                base_sz = 16.0 * sc * pop
                col = (255, 198, 125)
                glow = (255, 92, 28)
            elif item["heavy"]:
                base_sz = 26.0 * sc * pop
                col = (255, 244, 192)
                glow = config.GOLD
            else:
                base_sz = 19.0 * sc * pop
                col = (242, 249, 255)
                glow = (145, 215, 255)
            glow_text(self.fonts.ui, item["text"], sp.x, sp.y, base_sz, C(col, alpha),
                      C(glow, alpha), spacing=1, align="center",
                      strength=(0.95 if item["crit"] else 0.55) * alpha)
            if item.get("sub"):
                text(self.fonts.ui, item["sub"], sp.x, sp.y + base_sz * 0.92, 10.5 * sc,
                     C((180, 248, 255), alpha * 0.92), spacing=3, align="center")

    def _draw_hit_arcs(self, w: int, h: int, sc: float) -> None:
        if not self._hit_arcs:
            return
        from .camera import RETICLE_Y
        cx, cy = w / 2, h * RETICLE_Y
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        for arc in self._hit_arcs:
            u = arc["age"] / max(1e-3, arc["life"])
            alpha = (1.0 - u) ** 1.45
            if alpha <= 0.01:
                continue
            # rel_angle=0 points straight ahead (top = -90 deg in screen space); +right = clockwise
            deg = -90.0 + math.degrees(arc["ang"])
            span = 26.0 if arc["heavy"] else 20.0
            r_in = (62.0 + 12.0 * u) * sc
            r_out = r_in + (7.5 if arc["heavy"] else 5.0) * sc
            col = (255, 72, 105) if arc["heavy"] else (255, 130, 148)
            _C.DrawRing((cx, cy), r_in, r_out, deg - span, deg + span, 20, _rgba(col, 230 * alpha))
            _C.DrawRing((cx, cy), r_in - 2.0 * sc, r_out + 2.0 * sc, deg - span * 0.65, deg + span * 0.65,
                        16, _rgba((255, 225, 235), 140 * alpha))
        _C.EndBlendMode()

    def _draw_lock_reticle(self, w: int, h: int, sc: float, t: float, cam3d, lock_pos) -> None:
        """Sleek translucent aqua-glass Frutiger Aero target lock-on ring on the locked opponent."""
        cp, ct = cam3d.position, cam3d.target
        if ((lock_pos[0] - cp.x) * (ct.x - cp.x) + (lock_pos[1] - cp.y) * (ct.y - cp.y)
                + (lock_pos[2] - cp.z) * (ct.z - cp.z)) <= 0.3:
            return
        sp = rl.get_world_to_screen(rl.Vector3(lock_pos[0], lock_pos[1], lock_pos[2]), cam3d)
        if not (0 <= sp.x <= w and 0 <= sp.y <= h):
            return
        pulse = 0.5 + 0.5 * math.sin(t * 5.2)
        r = (17.0 + 2.2 * pulse) * sc
        rot = (t * 68.0) % 360.0
        _C.BeginBlendMode(_C.BLEND_ADDITIVE)
        _C.DrawRing((sp.x, sp.y), r - 1.6 * sc, r + 1.0 * sc, rot, rot + 72.0, 20, (125, 242, 255, 210))
        _C.DrawRing((sp.x, sp.y), r - 1.6 * sc, r + 1.0 * sc, rot + 180.0, rot + 252.0, 20, (125, 242, 255, 210))
        _C.DrawRing((sp.x, sp.y), r * 0.52 - 1.0 * sc, r * 0.52 + 0.8 * sc, 0.0, 360.0, 28, (240, 252, 255, 145))
        _C.DrawCircleV((sp.x, sp.y), 2.4 * sc, (255, 248, 210, 235))
        _C.EndBlendMode()

    def _icon(self, label: str, cx: float, cy: float, r: float, sc: float, col) -> None:
        k = r * 0.42
        th = 3.5 * sc
        if label == "BASIC":      # twin slash
            for off in (-0.25, 0.25):
                _C.DrawLineEx((cx - k + off * k, cy + k), (cx + k + off * k, cy - k), th, col)
        elif label == "SPECIAL":  # four-point star
            pts = []
            for j in range(8):
                a = -math.pi / 2 + j * math.pi / 4
                rr = k * (1.1 if j % 2 == 0 else 0.38)
                pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
            for j in range(8):
                _C.DrawLineEx(pts[j], pts[(j + 1) % 8], th * 0.8, col)
        else:                     # DASH: double chevron
            for off in (-0.45, 0.25):
                _C.DrawLineEx((cx + (off - 0.3) * k, cy - k * 0.7), (cx + (off + 0.3) * k, cy), th, col)
                _C.DrawLineEx((cx + (off + 0.3) * k, cy), (cx + (off - 0.3) * k, cy + k * 0.7), th, col)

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
        pt = float(ov.get("phase_t", 9.9)) if ov else 9.9
        # During the first ~0.80 s K.O. slow-mo climax, flash a crisp 3D luminous "K.O." while the camera orbits!
        if ov and pt < 0.80:
            ko_u = pt / 0.80
            ko_a = min(1.0, ko_u / 0.12) * (1.0 - max(0.0, (ko_u - 0.65) / 0.35))
            if ko_a > 0.01:
                sc_pop = 1.0 + 0.22 * math.exp(-ko_u * 6.0)
                self._draw_3d_countdown("K.O.", w / 2, h * 0.36, 114 * sc * sc_pop, sc, alpha=ko_a)
                glow_line(w / 2, h * 0.36 + 74 * sc, 320 * sc * (0.4 + 0.6 * ko_u),
                          (120, 240, 255), config.GOLD, 0.9 * ko_a)
            return
        fade = 1.0 if not ov else min(1.0, max(0.0, (pt - 0.80) / 0.32))
        lb = float(ov.get("letterbox", 0.72)) if ov else 0.72
        bar_px = int(round(0.095 * max(0.0, lb) * h))
        _C.DrawRectangle(0, bar_px, w, max(0, h - 2 * bar_px), (3, 5, 10, int(172 * fade)))
        if bar_px > 0:
            _C.DrawRectangle(0, 0, w, bar_px, (0, 0, 0, int(255 * fade)))
            _C.DrawRectangle(0, h - bar_px, w, bar_px, (0, 0, 0, int(255 * fade)))
            _C.DrawLineEx((0.0, float(bar_px)), (float(w), float(bar_px)), 1.0,
                          _rgba(INLAY_BRASS, 95 * fade))
            _C.DrawLineEx((0.0, float(h - bar_px)), (float(w), float(h - bar_px)), 1.0,
                          _rgba(INLAY_BRASS, 95 * fade))
        verdict = ov.get("verdict")
        if verdict is not None:
            winner = state.attacker if verdict == "attacker" else state.defender
        else:
            winner = state.winner
        player_won = winner is state.player
        title = "VICTORY" if player_won else "DEFEAT"
        col = side_color(winner.side) if winner is not None else config.GOLD
        glow_text(get_display_font(), title, w / 2, h * 0.30, 96 * sc, C(config.TEXT, fade), C(col, fade),
                  spacing=10, strength=1.0 * fade)
        reason = (ov.get("reason") or "").upper() or {
            BattleResult.ATTACKER_WINS: "THE ATTACKER ELIMINATED THE DEFENDER",
            BattleResult.DEFENDER_WINS: "THE DEFENDER ELIMINATED THE ATTACKER",
            BattleResult.ATTACKER_TIMEOUT: "TIME UP   ·   THE ATTACKER TAKES THE SQUARE",
        }.get(state.result, "")
        text(self.fonts.ui, reason, w / 2, h * 0.30 + 120 * sc, 20 * sc, C(config.TEXT_DIM, fade), spacing=4, align="center")
        a = (0.55 + 0.45 * math.sin(t * 3.0)) * fade
        if ov.get("networked"):
            follow = "THE BATTLE IS OVER" if ov.get("forfeited") else "RETURNING TO THE BOARD"
        else:
            follow = "ENTER  REMATCH      ·      ESC  MENU"
        text(self.fonts.ui, follow, w / 2, h * 0.30 + 152 * sc, 15 * sc, C(config.TEXT_FAINT, a), spacing=4,
             align="center")
        glow_line(w / 2, h * 0.52, 420 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.6 * fade)
