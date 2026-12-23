"""3D floating circular piece emblem hovering behind each fighter's back."""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as C

from ..combat.mathx import add, compose, cross, length, mul, norm, scale, sub, translate, xform_point
from ..game.pieces import Kind, Side
from ..render.assets import _blend_separate, _pil_to_texture
from ..render.combat_vfx import Particle
from ..render.gl import GpuMesh, MeshData, ShaderProgram, render_to_texture
from ..render.piece_icons import build_back_emblem_icon_image

EMBLEM_SIZE = 0.58
BACK_OFFSET = (0.0, 1.37, -0.35)
TEX_SZ = 512

EMBLEM_TRANSITION_START_SEC = 6.50      # s into the fight the overhead icon turns into the back halo
EMBLEM_TRANSITION_DUR_SEC = 0.65
EMBLEM_TRANSITION_END_SEC = EMBLEM_TRANSITION_START_SEC + EMBLEM_TRANSITION_DUR_SEC
EMBLEM_FLASH_RAMP_SEC = 0.08
EMBLEM_FLASH_DUR_SEC = 0.48
ORBIT_SPARK_COUNT = 16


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


def back_emblem_flash(phase: str, fight_t: float, intro_skip: bool) -> float:
    """Lock-in flash intensity [0, 1] peaking right as overhead text finishes transforming into the back emblem."""
    if intro_skip or phase not in ("fight", "result", "done"):
        return 0.0
    dt_end = fight_t - EMBLEM_TRANSITION_END_SEC
    if -EMBLEM_FLASH_RAMP_SEC <= dt_end < 0.0:
        u = (dt_end + EMBLEM_FLASH_RAMP_SEC) / EMBLEM_FLASH_RAMP_SEC
        return u * u
    if 0.0 <= dt_end < EMBLEM_FLASH_DUR_SEC:
        u = dt_end / EMBLEM_FLASH_DUR_SEC
        return (1.0 - u) ** 1.6
    return 0.0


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

    def __init__(self, fonts, assets=None) -> None:
        self.fonts = fonts
        self._assets = assets
        cached = getattr(assets, "_back_emblem_shaders", None) if assets is not None else None
        if cached is not None:
            self.shader, self.whoosh_sh = cached
            self._owns_shaders = False
        else:
            self.shader = ShaderProgram("lit.vs", "back_emblem.fs")
            self.whoosh_sh = ShaderProgram(None, "weapon_trail.fs")
            if assets is not None:
                assets._back_emblem_shaders = (self.shader, self.whoosh_sh)
                self._owns_shaders = False
            else:
                self._owns_shaders = True
        self.mesh = _build_emblem_quad()
        self.mat = rl.load_material_default()
        self.mat.shader = self.shader.shader
        self._textures: dict[object, object] = {}
        self._sand_accum: float = 0.0
        self._orbit_accum: float = 0.0

    def _q_scale(self) -> float:
        assets = getattr(self, "_assets", None)
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2)))) if assets is not None else 2
        return (0.40, 0.70, 1.00, 1.10)[tier]

    def unload(self) -> None:
        self.mesh.unload()
        if self._owns_shaders:
            self.shader.unload()
            self.whoosh_sh.unload()
            self._owns_shaders = False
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

    def _icon_emblem_texture(self, kind: Kind):
        key = ("icon", kind)
        tex = self._textures.get(key)
        if tex is not None:
            return tex
        tex = _pil_to_texture(build_back_emblem_icon_image(kind, TEX_SZ), mipmaps=True)
        self._textures[key] = tex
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
                ((255, 222, 130), (255, 128, 34))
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
                lead_col, tail_col = (1.0, 0.86, 0.46), (1.0, 0.46, 0.08)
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

    def trigger_lock_flash(self, vfx, fighters: dict, sound=None) -> None:
        """Fire a kinetic lock-in flash burst (light, gel body surge, radial sand-sparks) on completion."""
        triggered = False
        for side, fighter in fighters.items():
            rig = fighter.rig
            if not rig.visible or rig.shatter > 0.5:
                continue
            triggered = True
            sc = rig.scale
            center = self.emblem_center(rig)
            fwd = rig.forward()
            right = norm((-fwd[2], 0.0, fwd[0]))
            up = (0.0, 1.0, 0.0)
            is_red = side is Side.RED
            flash_col = (1.0, 0.62, 0.24) if is_red else (0.45, 0.94, 1.0)
            spark_pal = ((255, 232, 165), (255, 136, 40)) if is_red else ((225, 254, 255), (42, 232, 255))

            if hasattr(vfx, "flash"):
                vfx.flash(center, flash_col, 26.0, 0.28)
            if hasattr(fighter, "hit_flash"):
                fighter.hit_flash = max(float(fighter.hit_flash), 0.72)

            # Radial sand-spark burst in the emblem plane (quality-scaled)
            burst_n = max(8, int(round(24 * self._q_scale())))
            for i in range(burst_n):
                ang = (2.0 * math.pi * i / burst_n) + random.uniform(-0.14, 0.14)
                ca, sa = math.cos(ang), math.sin(ang)
                rad_dir = add(mul(right, ca), mul(up, sa))
                r0 = random.uniform(0.10, 0.24) * sc
                pos = add(center, mul(rad_dir, r0))
                spd = random.uniform(1.8, 4.2) * sc
                vel = add(mul(rad_dir, spd), mul(fwd, -random.uniform(0.15, 0.65) * sc))
                life = random.uniform(0.24, 0.44)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.022, 0.044) * sc,
                             spark_pal[i & 1], "ember", grow=-0.035, gravity=0.35)
                )

        if triggered and sound is not None and hasattr(sound, "play"):
            sound.play("clash", 0.34, pitch=1.42)

    def emit_ambient_aura(self, vfx, fighters: dict, form: float, t: float, dt: float) -> None:
        """Emit continuous orbiting sand-spark embers shedding along active back emblems."""
        if form <= 0.25 or dt <= 0.0:
            self._orbit_accum = 0.0
            return
        if len(vfx.particles) >= 880:
            return
        strength = min(1.0, (form - 0.25) / 0.75)
        self._orbit_accum += dt * 20.0 * strength * self._q_scale()
        orbit_n = int(self._orbit_accum)
        self._orbit_accum -= orbit_n
        if orbit_n <= 0:
            return

        for side, fighter in fighters.items():
            rig = fighter.rig
            if not rig.visible or rig.shatter > 0.5:
                continue
            sc = rig.scale
            center = self.emblem_center(rig)
            fwd = rig.forward()
            right = norm((-fwd[2], 0.0, fwd[0]))
            up = (0.0, 1.0, 0.0)
            is_red = side is Side.RED
            spark_pal = ((255, 224, 140), (255, 130, 36)) if is_red else ((212, 252, 255), (36, 228, 255))

            # Tangential orbiting sand-spark embers shedding along the halo
            for i in range(orbit_n):
                ang = (t * 2.4 + random.uniform(0.0, 2.0 * math.pi))
                ca, sa = math.cos(ang), math.sin(ang)
                r = random.uniform(0.22, 0.31) * sc
                rad_dir = add(mul(right, ca), mul(up, sa))
                tang_dir = add(mul(right, -sa), mul(up, ca))
                pos = add(add(center, mul(rad_dir, r)), mul(fwd, random.uniform(-0.05, 0.04) * sc))
                vel = add(
                    add(mul(tang_dir, random.uniform(0.75, 1.45) * sc), mul(rad_dir, random.uniform(-0.10, 0.20) * sc)),
                    (0.0, random.uniform(0.08, 0.30) * sc, 0.0),
                )
                life = random.uniform(0.26, 0.48)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.015, 0.032) * sc,
                             spark_pal[i & 1], "ember", grow=-0.025, gravity=-0.12)
                )

    def _draw_orbiting_sparks(self, entries: list[tuple], view_pos, t: float, form: float, flash: float) -> None:
        """Draw crisp additive sand-spark glints smoothly orbiting around each fighter's back emblem."""
        if view_pos is None or form <= 0.12 or not entries:
            return
        vis = min(1.0, (form - 0.12) / 0.55)
        C.BeginBlendMode(C.BLEND_ADDITIVE)
        C.rlSetTexture(0)
        C.rlBegin(rl.RL_QUADS)
        for side, fighter, xform, _tex, seed, fade, _core, _glow, _accent in entries:
            if fade <= 0.01:
                continue
            sc = fighter.rig.scale
            is_red = side is Side.RED
            pal = ((255, 232, 160), (255, 140, 44)) if is_red else ((220, 254, 255), (40, 232, 255))
            for k in range(ORBIT_SPARK_COUNT):
                fk = float(k)
                dir_sign = 1.0 if (k % 3 != 0) else -0.78
                speed = (1.35 + 0.45 * math.sin(fk * 2.17 + seed)) * dir_sign
                ang = t * speed + fk * (2.0 * math.pi / ORBIT_SPARK_COUNT) + seed * 1.9
                r = 0.44 + 0.075 * math.sin(t * 2.2 + fk * 1.7) + flash * 0.14
                lx = math.cos(ang) * r
                ly = math.sin(ang) * r
                lz = 0.055 * math.sin(t * 3.1 + fk * 2.4)
                pos = xform_point(xform, (lx, ly, lz))
                to_cam = norm(sub(view_pos, pos))
                right = norm(cross((0.0, 1.0, 0.0), to_cam))
                if length(right) < 1e-4:
                    right = (1.0, 0.0, 0.0)
                up = cross(to_cam, right)
                twinkle = 0.48 + 0.52 * max(0.0, math.sin(t * 6.5 + fk * 3.1 + seed))
                sz = (0.015 + 0.014 * twinkle + flash * 0.018) * sc
                alpha = int(min(255.0, 255.0 * fade * vis * (0.45 + 0.55 * twinkle + flash * 0.5)))
                cr, cg, cb = pal[k & 1]
                # Diamond spark glint aligned to camera
                p_top = add(pos, mul(up, sz * 1.35))
                p_bot = sub(pos, mul(up, sz * 1.35))
                p_r = add(pos, mul(right, sz))
                p_l = sub(pos, mul(right, sz))
                C.rlColor4ub(cr, cg, cb, alpha)
                C.rlVertex3f(*p_top)
                C.rlVertex3f(*p_r)
                C.rlVertex3f(*p_bot)
                C.rlVertex3f(*p_l)
        C.rlEnd()
        C.EndBlendMode()

    def draw(self, state, fighters: dict, t: float, form: float, view_pos=None, flash: float = 0.0,
             piece_style: str = "text", quality_tier: int = 2, hdr_mode: bool = False) -> None:
        if form <= 0.005:
            return
        active = {
            side: f for side, f in fighters.items()
            if f.rig.visible and state.fighters[side].alive and f.rig.shatter <= 0.5
        }
        if not active:
            return

        C.rlDisableDepthMask()
        C.rlDisableBackfaceCulling()
        if view_pos is not None:
            self._draw_whoosh_ribbons(active, view_pos, form)

        sh = self.shader
        sh.set_float("u_time", t)
        sh.set_float("u_form", form)
        sh.set_float("u_flash", max(0.0, min(1.0, float(flash))))
        sh.set_int("u_quality", int(quality_tier))
        sh.set_int("u_hdrMode", 1 if hdr_mode else 0)
        alpha = min(1.0, form * 2.4)

        use_icon = str(piece_style).lower() == "icon"
        entries = []
        for side, fighter in active.items():
            fade = alpha * max(0.0, 1.0 - fighter.rig.shatter * 2.0)
            if fade <= 0.005:
                continue
            seed = float(int(side) + 1)
            is_red = side is Side.RED
            core_col = (1.0, 0.86, 0.68) if is_red else (0.82, 0.99, 1.0)
            glow_col = (1.0, 0.50, 0.10) if is_red else (0.0, 0.90, 1.0)       # Red: the pieces' orange
            accent_col = (1.0, 0.72, 0.22) if is_red else (0.42, 0.62, 1.0)
            stats = state.fighters[side].stats
            tex = self._icon_emblem_texture(stats.kind) if use_icon else self._emblem_texture(stats.glyph(side))
            xform = self.emblem_transform(fighter.rig, t, seed, form)
            entries.append((side, fighter, xform, tex, seed, fade, core_col, glow_col, accent_col))

        if not entries:
            C.rlEnableBackfaceCulling()
            C.rlEnableDepthMask()
            return

        def _draw_entries() -> None:
            for _side, _fighter, xform, tex, seed, fade, core_col, glow_col, accent_col in entries:
                self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = tex
                sh.set_float("u_seed", seed)
                sh.set_float("u_alpha", fade)
                sh.set_vec("u_coreColor", core_col)
                sh.set_vec("u_glowColor", glow_col)
                sh.set_vec("u_accentColor", accent_col)
                self.mesh.draw(self.mat, xform)

        # Pass 1: Back-of-fighter view (gl_FrontFacing) with depth test disabled so capes/shields/packs
        # never slice across the emblem.
        C.rlDrawRenderBatchActive()
        C.rlDisableDepthTest()
        try:
            sh.set_float("u_occludedPass", 1.0)
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            _draw_entries()
            rl.end_blend_mode()
        finally:
            C.rlDrawRenderBatchActive()
            C.rlEnableDepthTest()

        # Pass 2: Front-of-fighter view (!gl_FrontFacing) with normal depth testing so the torso occludes it.
        sh.set_float("u_occludedPass", 0.0)
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        _draw_entries()
        rl.end_blend_mode()

        # Additive orbiting sand-spark glints circling the emblem halo.
        self._draw_orbiting_sparks(entries, view_pos, t, form, max(0.0, min(1.0, float(flash))))
        C.rlEnableBackfaceCulling()
        C.rlEnableDepthMask()
