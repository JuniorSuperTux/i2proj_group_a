"""3D floating circular piece emblem hovering behind each fighter's back."""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as C

from ..combat.mathx import add, compose, cross, length, mul, norm, scale, sub, translate, xform_point
from ..game.pieces import Side
from ..render.assets import _blend_separate
from ..render.combat_vfx import Particle
from ..render.gl import GpuMesh, MeshData, ShaderProgram, render_to_texture

EMBLEM_SIZE = 0.58
BACK_OFFSET = (0.0, 1.37, -0.35)
TEX_SZ = 512

EMBLEM_TRANSITION_START_SEC = 6.50
EMBLEM_TRANSITION_DUR_SEC = 0.65
EMBLEM_TRANSITION_END_SEC = EMBLEM_TRANSITION_START_SEC + EMBLEM_TRANSITION_DUR_SEC


def overhead_emblem_dissolve(fight_t: float) -> float:
    """Dissolve progress [0, 1] for the overhead emblem crumbling into sand."""
    if fight_t <= EMBLEM_TRANSITION_START_SEC:
        return 0.0
    if fight_t >= EMBLEM_TRANSITION_END_SEC:
        return 1.0
    return (fight_t - EMBLEM_TRANSITION_START_SEC) / EMBLEM_TRANSITION_DUR_SEC


def back_emblem_progress(phase: str, fight_t: float, intro_skip: bool) -> float:
    """Formation progress [0, 1] for the back emblem assembling from sand as the overhead emblem dissolves."""
    if phase not in ("fight", "result", "done"):
        return 0.0
    if intro_skip or fight_t >= EMBLEM_TRANSITION_END_SEC:
        return 1.0
    if fight_t <= EMBLEM_TRANSITION_START_SEC:
        return 0.0
    u = (fight_t - EMBLEM_TRANSITION_START_SEC) / EMBLEM_TRANSITION_DUR_SEC
    return u * u * (3.0 - 2.0 * u)


def _build_emblem_quad() -> GpuMesh:
    """Unit quad in XY (normal -Z) mapped upright left-to-right when viewed from behind the back."""
    d = MeshData()
    n = (0.0, 0.0, -1.0)
    bl = d.vertex((0.5, -0.5, 0.0), n, (0.0, 1.0))
    br = d.vertex((-0.5, -0.5, 0.0), n, (1.0, 1.0))
    tr = d.vertex((-0.5, 0.5, 0.0), n, (1.0, 0.0))
    tl = d.vertex((0.5, 0.5, 0.0), n, (0.0, 0.0))
    d.quad(bl, br, tr, tl)
    return d.upload()


def _cubic_bezier(p0, p1, p2, p3, s: float):
    u = 1.0 - s
    u2, s2 = u * u, s * s
    w0, w1, w2, w3 = u2 * u, 3.0 * u2 * s, 3.0 * u * s2, s2 * s
    return (
        p0[0] * w0 + p1[0] * w1 + p2[0] * w2 + p3[0] * w3,
        p0[1] * w0 + p1[1] * w1 + p2[1] * w2 + p3[1] * w3,
        p0[2] * w0 + p1[2] * w1 + p2[2] * w2 + p3[2] * w3,
    )


def _cubic_bezier_tangent(p0, p1, p2, p3, s: float):
    u = 1.0 - s
    a, b, c = 3.0 * u * u, 6.0 * u * s, 3.0 * s * s
    return (
        (p1[0] - p0[0]) * a + (p2[0] - p1[0]) * b + (p3[0] - p2[0]) * c,
        (p1[1] - p0[1]) * a + (p2[1] - p1[1]) * b + (p3[1] - p2[1]) * c,
        (p1[2] - p0[2]) * a + (p2[2] - p1[2]) * b + (p3[2] - p2[2]) * c,
    )


class BackEmblemRenderer:
    """Renders the glowing circular piece emblem floating on each fighter's back."""

    def __init__(self, fonts) -> None:
        self.fonts = fonts
        self.shader = ShaderProgram("lit.vs", "back_emblem.fs")
        self.whoosh_sh = ShaderProgram(None, "weapon_trail.fs")
        self.mesh = _build_emblem_quad()
        self.mat = rl.load_material_default()
        self.mat.shader = self.shader.shader
        self._textures: dict[str, object] = {}
        self._sand_accum: float = 0.0

    def unload(self) -> None:
        self.mesh.unload()
        self.shader.unload()
        self.whoosh_sh.unload()
        # Material only borrows the shader and cached texture albedo; do not unload_material().
        for tex in self._textures.values():
            rl.unload_texture(tex)
        self._textures.clear()

    def _emblem_texture(self, glyph: str):
        tex = self._textures.get(glyph)
        if tex is not None:
            return tex
        font = getattr(self.fonts, "glyph", None) or self.fonts.ui

        def draw(w: int, h: int) -> None:
            _blend_separate()
            c = rl.Vector2(w * 0.5, h * 0.5)
            rl.draw_ring(c, w * 0.382, w * 0.404, 0, 360, 128, rl.WHITE)
            rl.draw_ring(c, w * 0.342, w * 0.354, 0, 360, 128, rl.Color(255, 255, 255, 220))
            size = w * 0.72
            m = rl.measure_text_ex(font, glyph, size, 0)
            pos = rl.Vector2(c.x - m.x * 0.5, c.y - m.y * 0.5 - size * 0.02)
            rl.draw_text_ex(font, glyph, pos, size, 0, rl.WHITE)
            rl.end_blend_mode()

        tex = render_to_texture(TEX_SZ, TEX_SZ, draw, mipmaps=True, flip=True)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        self._textures[glyph] = tex
        return tex

    @staticmethod
    def emblem_center(rig) -> tuple[float, float, float]:
        """World-space center of the floating back emblem behind the fighter's upper back."""
        chest_idx = rig.bone_index.get("Chest")
        if chest_idx is not None:
            return xform_point(compose(rig.bone_delta(chest_idx), rig.world), BACK_OFFSET)
        return xform_point(rig.world, BACK_OFFSET)

    @classmethod
    def _whoosh_points(cls, fighter, sweep_sign: float = 1.0):
        """Sweeping 3D Bezier arc from above the head around the shoulder into the back emblem."""
        rig = fighter.rig
        sc = rig.scale
        if "Head" in rig.bone_index:
            hx, hy, hz = rig.bone_world("Head")
        else:
            vx, vy, vz = fighter.visual_position
            hx, hy, hz = vx, vy + 1.55 * sc, vz
        p0 = (hx, hy + 0.44 * sc, hz)
        p3 = cls.emblem_center(rig)
        fwd = rig.forward()
        side_vec = (-fwd[2] * sweep_sign, 0.0, fwd[0] * sweep_sign)
        p1 = (
            p0[0] + side_vec[0] * 0.68 * sc - fwd[0] * 0.08 * sc,
            p0[1] + 0.14 * sc,
            p0[2] + side_vec[2] * 0.68 * sc - fwd[2] * 0.08 * sc,
        )
        p2 = (
            p3[0] + side_vec[0] * 0.44 * sc - fwd[0] * 0.24 * sc,
            p3[1] - 0.08 * sc,
            p3[2] + side_vec[2] * 0.44 * sc - fwd[2] * 0.24 * sc,
        )
        return p0, p1, p2, p3

    @staticmethod
    def emblem_transform(rig, t: float, seed: float, form: float):
        """World transform anchoring the floating emblem behind the fighter's upper back."""
        whip = max(0.0, 1.0 - form) ** 2.4
        overshoot = 1.0 + 0.14 * math.sin(min(1.0, form) * math.pi) * form
        appear = (0.82 + 0.18 * form) * overshoot
        hx = BACK_OFFSET[0] + 0.014 * math.sin(t * 2.1 + seed * 1.7)
        hy = BACK_OFFSET[1] + 0.024 * math.sin(t * 2.6 + seed * 2.3)
        hz = BACK_OFFSET[2] - 0.018 * math.cos(t * 1.9 + seed * 1.1)
        tilt = 0.045 * math.sin(t * 2.0 + seed * 1.9) + whip * 1.35
        local = compose(
            scale(EMBLEM_SIZE * appear),
            C.MatrixRotateZ(tilt),
            translate((hx, hy, hz)),
        )
        chest_idx = rig.bone_index.get("Chest")
        if chest_idx is not None:
            return compose(local, rig.bone_delta(chest_idx), rig.world)
        return compose(local, rig.world)

    def emit_sand_stream(self, vfx, fighters: dict, progress: float, dt: float) -> None:
        """Emit 3D glowing sand grains surfing a curved wind wave from the head to the back emblem."""
        if progress <= 0.005 or progress >= 0.995 or dt <= 0.0:
            self._sand_accum = 0.0
            return
        envelope = math.sin(progress * math.pi)
        self._sand_accum += dt * 460.0 * max(0.32, envelope)
        count = int(self._sand_accum)
        if count <= 0:
            return
        self._sand_accum -= count

        for side, fighter in fighters.items():
            rig = fighter.rig
            if not rig.visible or rig.shatter > 0.5:
                continue
            sc = rig.scale
            pts_main = self._whoosh_points(fighter, sweep_sign=1.0)
            pts_alt = self._whoosh_points(fighter, sweep_sign=-0.82)
            palette = (
                ((255, 222, 130), (255, 72, 96))
                if side is Side.RED
                else ((205, 252, 255), (30, 228, 255))
            )
            wave_head = min(0.98, progress * 1.18)
            wave_tail = max(0.0, wave_head - 0.34)
            for i in range(count):
                col = palette[i & 1]
                pts = pts_main if (i % 3 != 0) else pts_alt
                s = random.uniform(wave_tail, wave_head)
                pos = _cubic_bezier(*pts, s)
                tang = norm(_cubic_bezier_tangent(*pts, s))
                jitter = (
                    random.uniform(-0.10, 0.10) * sc,
                    random.uniform(-0.10, 0.10) * sc,
                    random.uniform(-0.10, 0.10) * sc,
                )
                pos = add(pos, jitter)
                speed = random.uniform(2.6, 4.6) * sc
                vel = (
                    tang[0] * speed + random.uniform(-0.35, 0.35),
                    tang[1] * speed + random.uniform(-0.25, 0.35),
                    tang[2] * speed + random.uniform(-0.35, 0.35),
                )
                life = random.uniform(0.16, 0.28)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.018, 0.038) * sc,
                             col, "ember", grow=-0.03, gravity=0.25)
                )

    def _draw_whoosh_ribbons(self, fighters: dict, view_pos, form: float) -> None:
        """Draw sleek glowing wind-sand ribbons sweeping around the shoulder during formation."""
        if form <= 0.01 or form >= 0.99:
            return
        head_s = min(1.0, form * 1.24)
        tail_s = max(0.0, form * 1.24 - 0.56)
        if head_s - tail_s <= 0.03:
            return
        sh = self.whoosh_sh
        segs = 20
        envelope = math.sin(form * math.pi)
        C.BeginBlendMode(C.BLEND_ADDITIVE)
        for side, fighter in fighters.items():
            pts_main = self._whoosh_points(fighter, sweep_sign=1.0)
            pts_alt = self._whoosh_points(fighter, sweep_sign=-0.82)
            sc = fighter.rig.scale
            if side is Side.RED:
                lead_col, tail_col = (1.0, 0.84, 0.42), (1.0, 0.18, 0.30)
            else:
                lead_col, tail_col = (0.78, 0.98, 1.0), (0.08, 0.52, 1.0)
            sh.set_vec("u_trailColor", lead_col)
            sh.set_vec("u_tailColor", tail_col)
            sh.set_float("u_intensity", 1.15 * envelope)
            C.BeginShaderMode(sh.shader)
            for pts, half_w in ((pts_main, 0.16 * sc), (pts_alt, 0.10 * sc)):
                C.rlBegin(rl.RL_QUADS)
                for i in range(segs):
                    u0, u1 = i / segs, (i + 1) / segs
                    # x=0 is the hot leading tip, x=1 is the fading tail (weapon_trail.fs).
                    s0 = head_s + (tail_s - head_s) * u0
                    s1 = head_s + (tail_s - head_s) * u1
                    p0, p1 = _cubic_bezier(*pts, s0), _cubic_bezier(*pts, s1)
                    t0 = norm(_cubic_bezier_tangent(*pts, s0))
                    t1 = norm(_cubic_bezier_tangent(*pts, s1))
                    n0 = norm(cross(t0, sub(view_pos, p0)))
                    n1 = norm(cross(t1, sub(view_pos, p1)))
                    if length(n0) < 1e-4:
                        n0 = (0.0, 1.0, 0.0)
                    if length(n1) < 1e-4:
                        n1 = n0
                    w0 = half_w * math.sin(max(0.05, min(0.95, 1.0 - u0)) * math.pi)
                    w1 = half_w * math.sin(max(0.05, min(0.95, 1.0 - u1)) * math.pi)
                    a0 = int(255 * math.sin(u0 * math.pi))
                    a1 = int(255 * math.sin(u1 * math.pi))
                    o0, i0 = add(p0, mul(n0, w0)), sub(p0, mul(n0, w0))
                    o1, i1 = add(p1, mul(n1, w1)), sub(p1, mul(n1, w1))
                    C.rlColor4ub(255, 255, 255, a0)
                    C.rlTexCoord2f(u0, 0.0)
                    C.rlVertex3f(*o0)
                    C.rlColor4ub(255, 255, 255, a1)
                    C.rlTexCoord2f(u1, 0.0)
                    C.rlVertex3f(*o1)
                    C.rlTexCoord2f(u1, 1.0)
                    C.rlVertex3f(*i1)
                    C.rlColor4ub(255, 255, 255, a0)
                    C.rlTexCoord2f(u0, 1.0)
                    C.rlVertex3f(*i0)
                C.rlEnd()
            C.EndShaderMode()
        C.EndBlendMode()

    def draw(self, state, fighters: dict, t: float, form: float, view_pos=None) -> None:
        if form <= 0.005:
            return
        active = {
            side: f for side, f in fighters.items()
            if f.rig.visible and state.fighters[side].alive and f.rig.shatter <= 0.5
        }
        if not active:
            return

        C.rlDisableBackfaceCulling()
        if view_pos is not None:
            self._draw_whoosh_ribbons(active, view_pos, form)

        sh = self.shader
        sh.set_float("u_time", t)
        sh.set_float("u_form", form)
        alpha = min(1.0, form * 2.4)

        rl.begin_blend_mode(rl.BLEND_ALPHA)
        for side, fighter in active.items():
            fade = alpha * max(0.0, 1.0 - fighter.rig.shatter * 2.0)
            if fade <= 0.005:
                continue
            seed = float(int(side) + 1)
            is_red = side is Side.RED
            core_col = (1.0, 0.86, 0.68) if is_red else (0.82, 0.99, 1.0)
            glow_col = (1.0, 0.16, 0.29) if is_red else (0.0, 0.90, 1.0)
            accent_col = (1.0, 0.72, 0.22) if is_red else (0.42, 0.62, 1.0)
            tex = self._emblem_texture(state.fighters[side].stats.glyph(side))
            self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = tex
            sh.set_float("u_seed", seed)
            sh.set_float("u_alpha", fade)
            sh.set_vec("u_coreColor", core_col)
            sh.set_vec("u_glowColor", glow_col)
            sh.set_vec("u_accentColor", accent_col)
            xform = self.emblem_transform(fighter.rig, t, seed, form)
            self.mesh.draw(self.mat, xform)
        rl.end_blend_mode()
        C.rlEnableBackfaceCulling()
