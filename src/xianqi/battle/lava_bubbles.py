"""3D swelling & popping lava bubble domes + prominent airborne molten splatters for lava pits/craters."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl

from ..render.combat_vfx import Particle
from ..render.gl import GpuMesh, MeshData, ShaderProgram


def _build_bubble_dome_mesh(slices: int = 16, stacks: int = 8) -> GpuMesh:
    """Build a smooth unit hemisphere dome (radius 1, height 1) with v=0 at base rim -> v=1 at apex."""
    data = MeshData()
    rings: list[list[int]] = []
    for st in range(stacks + 1):
        # Slightly tucked base (-0.08) so domes sit embedded in the undulating lava surface with no gap
        v = st / stacks
        phi = v * (math.pi * 0.5)
        r = math.cos(phi)
        y = math.sin(phi) - 0.08 * (1.0 - v)
        ny = math.sin(phi)
        nr = math.cos(phi)
        row: list[int] = []
        for sl in range(slices + 1):
            u = sl / slices
            ang = u * 2.0 * math.pi
            ca, sa = math.cos(ang), math.sin(ang)
            row.append(data.vertex((r * ca, y, r * sa), (nr * ca, max(0.05, ny), nr * sa), (u, v)))
        rings.append(row)
    for st in range(stacks):
        r0, r1 = rings[st], rings[st + 1]
        for sl in range(slices):
            data.quad(r0[sl], r0[sl + 1], r1[sl + 1], r1[sl])
    return data.upload()


@dataclass
class _LavaBubble:
    site_idx: int
    x: float
    y: float
    z: float
    max_r: float
    max_h: float
    age: float
    life: float
    cooldown: float
    seed: float


class LavaBubbleSystem:
    """Manages real 3D inflating/bursting molten lava bubble domes and airborne lava splatters."""

    def __init__(self, terrain, bubbles_per_site: int = 4, quality_tier: int = 2) -> None:
        self.terrain = terrain
        self.quality_tier = max(0, min(3, int(quality_tier)))
        self.sites = list(terrain.lava_hazard_sites()) if terrain is not None else []
        sl, st = ((10, 5), (12, 6), (16, 8), (16, 8))[self.quality_tier]
        self.mesh = _build_bubble_dome_mesh(slices=sl, stacks=st) if self.sites else None
        self.shader = ShaderProgram("lit.vs", "lava_bubble.fs") if self.sites else None
        self.mat = rl.load_material_default() if self.sites else None
        if self.mat is not None and self.shader is not None and self.shader.valid:
            self.mat.shader = self.shader.shader
        self.bubbles: list[_LavaBubble] = []
        for s_idx in range(len(self.sites)):
            for b_i in range(bubbles_per_site):
                b = self._spawn_bubble(s_idx, initial_stagger=(b_i / max(1, bubbles_per_site)))
                if b is not None:
                    self.bubbles.append(b)

    def _sample_lava_point(self, site_idx: int) -> tuple[float, float, float]:
        px, py, pz = self.sites[site_idx]
        for _ in range(14):
            rx = px + random.uniform(-1.85, 1.85)
            rz = pz + random.uniform(-1.85, 1.85)
            ly = self.terrain.lava_level(rx, rz)
            if ly is not None:
                return rx, ly, rz
        return px, py, pz

    def _spawn_bubble(self, site_idx: int, initial_stagger: float | None = None) -> _LavaBubble:
        x, y, z = self._sample_lava_point(site_idx)
        life = random.uniform(1.05, 1.95)
        max_r = random.uniform(0.24, 0.56)
        max_h = max_r * random.uniform(0.55, 0.78)
        if initial_stagger is not None:
            age = life * initial_stagger * random.uniform(0.65, 1.0)
            cooldown = 0.0
        else:
            age = 0.0
            cooldown = random.uniform(0.24, 0.78)
        return _LavaBubble(
            site_idx=site_idx,
            x=x,
            y=y,
            z=z,
            max_r=max_r,
            max_h=max_h,
            age=age,
            life=life,
            cooldown=cooldown,
            seed=random.uniform(0.0, 100.0),
        )

    @staticmethod
    def _emit_pop_burst(vfx, b: _LavaBubble, quality_tier: int = 2) -> None:
        """Spawn prominent arcing molten splatters, rising buoyant lava sparks, and a hot pop flare."""
        if vfx is None:
            return
        cur_n = len(vfx.particles)
        if cur_n >= 460:
            return
        bx, by, bz = b.x, b.y + 0.06, b.z
        scale = max(0.75, b.max_r / 0.36)
        qs = (0.45, 0.72, 1.00, 1.15)[max(0, min(3, int(quality_tier)))]
        busy = cur_n >= 220

        # 1. Prominent ballistic molten lava splatters arching high into the air and falling back down
        glob_n = max(3, int(round((random.randint(4, 6) if busy else random.randint(8, 11)) * qs)))
        for i in range(glob_n):
            ang = (2.0 * math.pi * i / glob_n) + random.uniform(-0.28, 0.28)
            horiz = random.uniform(0.45, 1.75) * scale
            vy = random.uniform(3.4, 6.2) * (0.82 + 0.25 * scale)
            life = random.uniform(0.55, 1.00)
            col = (255, random.randint(48, 125), random.randint(10, 26)) if (i & 1) else (255, random.randint(135, 205), 32)
            vfx.particles.append(
                Particle(
                    (bx + math.cos(ang) * b.max_r * 0.35, by + b.max_h * 0.55, bz + math.sin(ang) * b.max_r * 0.35),
                    (math.cos(ang) * horiz, vy, math.sin(ang) * horiz),
                    life,
                    life,
                    random.uniform(0.060, 0.115) * (0.85 + 0.2 * scale),
                    col,
                    "ember",
                    grow=-0.038,
                    gravity=9.8,
                )
            )

        # 2. Prominent buoyant molten embers/sparks floating lazily high up into the air above the pit
        float_n = max(2, int(round((random.randint(3, 5) if busy else random.randint(6, 8)) * qs)))
        for _ in range(float_n):
            ang = random.uniform(0.0, 2.0 * math.pi)
            r0 = random.uniform(0.0, b.max_r * 0.8)
            vel = (random.uniform(-0.55, 0.55), random.uniform(1.35, 2.75), random.uniform(-0.55, 0.55))
            life = random.uniform(1.20, 2.05)
            col = (255, random.randint(85, 195), random.randint(18, 42))
            vfx.particles.append(
                Particle(
                    (bx + math.cos(ang) * r0, by + b.max_h * 0.45, bz + math.sin(ang) * r0),
                    vel,
                    life,
                    life,
                    random.uniform(0.042, 0.080),
                    col,
                    "ember",
                    grow=-0.015,
                    gravity=-0.38,
                )
            )

        # 3. Hot crimson-orange pop burst wisp right where the blister ruptures
        for _ in range(2 if busy else 3):
            ang = random.uniform(0.0, 2.0 * math.pi)
            vfx.particles.append(
                Particle(
                    (bx + math.cos(ang) * b.max_r * 0.25, by + 0.08, bz + math.sin(ang) * b.max_r * 0.25),
                    (math.cos(ang) * 0.65, random.uniform(0.65, 1.35), math.sin(ang) * 0.65),
                    0.34,
                    0.34,
                    random.uniform(0.15, 0.25) * scale,
                    (255, random.randint(58, 115), 14),
                    "wisp",
                    grow=0.22,
                    gravity=-0.25,
                )
            )

    def update(self, dt: float, vfx) -> None:
        if dt <= 0.0 or not self.bubbles:
            return
        for idx, b in enumerate(self.bubbles):
            if b.cooldown > 0.0:
                b.cooldown -= dt
                continue
            b.age += dt
            if b.age >= b.life:
                self._emit_pop_burst(vfx, b, self.quality_tier)
                self.bubbles[idx] = self._spawn_bubble(b.site_idx)

    def draw(self, view_pos, t: float, hdr_mode: bool = False, cam_fwd=None) -> None:
        if self.mesh is None or self.shader is None or not self.shader.valid or not self.bubbles:
            return
        sh = self.shader
        sh.set_float("u_time", t)
        sh.set_vec("u_viewPos", view_pos)
        sh.set_int("u_hdrMode", 1 if hdr_mode else 0)
        vx, vy, vz = view_pos
        fx, fy, fz = cam_fwd if cam_fwd is not None else (0.0, 0.0, 0.0)
        cull = cam_fwd is not None
        for b in self.bubbles:
            if b.cooldown > 0.0:
                continue
            if cull:
                # Skip bubbles behind the camera plane
                if (b.x - vx) * fx + (b.y - vy) * fy + (b.z - vz) * fz < -b.max_r - 0.5:
                    continue
            u = max(0.0, min(1.0, b.age / max(b.life, 1e-3)))
            # Smooth elastic inflation with high-pressure tremor right before popping
            swell = math.sin(min(1.0, u / 0.88) * math.pi * 0.5)
            tremor = 1.0 + (0.065 * math.sin(t * 42.0 + b.seed) * max(0.0, (u - 0.62) / 0.38))
            rx = b.max_r * (0.28 + 0.72 * swell) * tremor
            ry = b.max_h * (0.12 + 0.88 * (swell ** 1.15)) * (2.0 - tremor)
            xform = rl.matrix_multiply(
                rl.matrix_scale(rx, ry, rx),
                rl.matrix_translate(b.x, b.y - 0.01, b.z),
            )
            sh.set_float("u_phase", u)
            sh.set_float("u_seed", b.seed)
            self.mesh.draw(self.mat, xform)

    def unload(self) -> None:
        if self.mesh is not None:
            self.mesh.unload()
            self.mesh = None
        if self.shader is not None:
            self.shader.unload()
            self.shader = None
        self.mat = None
        self.bubbles.clear()
