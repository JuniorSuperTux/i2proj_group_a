"""Main-menu backdrop: 16-24 wooden Xianqi discs drifting in zero gravity above
the dark water (CLAUDE.md Section 2.2).

Physics run on a 2D bounding plane (x, z) with elastic disc-disc collisions,
restitution e = 0.95, using the impulse update

    v1' = v1 - (1+e)/2 * 2 m2/(m1+m2) * <v1-v2, x1-x2>/|x1-x2|^2 * (x1-x2)

(the spec's formula is the e = 1 case). Height bobs sinusoidally (anti-gravity
float); the cursor gently repels discs.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl

from .. import config
from ..game.pieces import Kind, Side
from . import layout

RESTITUTION = 0.95
MAX_SPIN = 2.5          # rad/s cap on disc yaw rate
SPIN_RELAX = 0.6        # 1/s: spin relaxes back to the disc's own drift spin


@dataclass
class Disc:
    x: float
    z: float
    vx: float
    vz: float
    r: float
    mass: float
    y0: float
    phase: float
    omega: float
    spin: float
    base_spin: float
    yaw: float
    tilt_axis: tuple
    tilt: float
    kind: Kind
    side: Side
    uv: tuple


class MenuWorld:
    def __init__(self, count: int = 22, seed: int = 2024) -> None:
        rng = random.Random(seed)
        self.cx, self.cz = layout.CENTER_X, layout.CENTER_Z
        self.half_w, self.half_d = 10.5, 6.5
        self.time = 0.0
        self.discs: list[Disc] = []
        kinds = list(Kind)
        count = max(16, min(24, count))
        tries = 0
        while len(self.discs) < count and tries < 2000:
            tries += 1
            scale = rng.uniform(1.0, 1.7)
            r = config.PIECE_RADIUS * scale
            x = self.cx + rng.uniform(-self.half_w + r, self.half_w - r)
            z = self.cz + rng.uniform(-self.half_d + r, self.half_d - r)
            if any(math.hypot(x - d.x, z - d.z) < r + d.r + 0.1 for d in self.discs):
                continue
            a = rng.uniform(0, 2 * math.pi)
            sp = rng.uniform(0.3, 0.9)
            ta = rng.uniform(0, 2 * math.pi)
            self.discs.append(Disc(
                x=x, z=z, vx=math.cos(a) * sp, vz=math.sin(a) * sp, r=r, mass=scale * scale,
                y0=rng.uniform(1.0, 3.2), phase=rng.uniform(0, 6.28), omega=rng.uniform(0.9, 1.6),
                spin=(bs := rng.uniform(-0.5, 0.5)), base_spin=bs, yaw=rng.uniform(0, 6.28),
                tilt_axis=(math.cos(ta), 0.0, math.sin(ta)), tilt=rng.uniform(0.15, 0.6),
                kind=rng.choice(kinds), side=rng.choice((Side.RED, Side.BLACK)), uv=(rng.random(), rng.random()),
            ))
        self.repel: tuple | None = None
        self.birth_scale: float = 1.0
        self.alpha: float = 1.0

    def emerge(self, start: float = 0.18) -> None:
        """Smoothly bloom floating discs out of a shattering board or fade transition."""
        self.birth_scale = max(0.05, min(1.0, start))
        self.alpha = 1.0

    def blast(self, point: tuple[float, float] | None, strength: float = 5.5) -> None:
        """Radial velocity & spin impulse from a clicked UI node's world projection."""
        if point is None:
            return
        px, pz = point
        for d in self.discs:
            dx, dz = d.x - px, d.z - pz
            dist = math.hypot(dx, dz) + 0.6
            imp = strength / (dist * 0.55 + 0.8)
            inv = 1.0 / max(1e-4, math.hypot(dx, dz))
            d.vx += dx * inv * imp
            d.vz += dz * inv * imp
            d.spin = max(-MAX_SPIN, min(MAX_SPIN, d.spin + (1.8 if (dx * dz) >= 0 else -1.8)))

    def update(self, dt: float) -> None:
        dt = min(dt, 1 / 30)
        self.time += dt
        if self.birth_scale < 0.999:
            self.birth_scale += (1.0 - self.birth_scale) * min(1.0, 5.2 * dt)
            if self.birth_scale > 0.998:
                self.birth_scale = 1.0
        discs = self.discs
        for d in discs:
            if self.repel is not None:
                dx, dz = d.x - self.repel[0], d.z - self.repel[1]
                dist2 = dx * dx + dz * dz
                if dist2 < 9.0:
                    f = 2.2 / (dist2 + 0.5)
                    inv = 1.0 / math.sqrt(dist2 + 1e-6)
                    d.vx += dx * inv * f * dt
                    d.vz += dz * inv * f * dt
            # keep the dance alive: gentle speed regulation (energy lost at e < 1)
            sp = math.hypot(d.vx, d.vz)
            target = 0.6
            if sp > 1e-4:
                k = 1.0 + (target - sp) * 0.25 * dt
                d.vx *= k
                d.vz *= k
            d.x += d.vx * dt
            d.z += d.vz * dt
            # Collisions kick the spin; it must relax back and stay bounded, otherwise
            # repeated contacts accumulate it without limit (discs spinning ever faster).
            d.spin += (d.base_spin - d.spin) * min(1.0, SPIN_RELAX * dt)
            d.spin = max(-MAX_SPIN, min(MAX_SPIN, d.spin))
            d.yaw = (d.yaw + d.spin * dt) % math.tau
            # bounding plane walls
            if d.x - d.r < self.cx - self.half_w and d.vx < 0:
                d.vx = -d.vx * RESTITUTION
            if d.x + d.r > self.cx + self.half_w and d.vx > 0:
                d.vx = -d.vx * RESTITUTION
            if d.z - d.r < self.cz - self.half_d and d.vz < 0:
                d.vz = -d.vz * RESTITUTION
            if d.z + d.r > self.cz + self.half_d and d.vz > 0:
                d.vz = -d.vz * RESTITUTION
        n = len(discs)
        for i in range(n):
            a = discs[i]
            for j in range(i + 1, n):
                b = discs[j]
                dx, dz = a.x - b.x, a.z - b.z
                dist2 = dx * dx + dz * dz
                rr = a.r + b.r
                if dist2 >= rr * rr or dist2 < 1e-9:
                    continue
                dvx, dvz = a.vx - b.vx, a.vz - b.vz
                dot = dvx * dx + dvz * dz
                if dot < 0:  # approaching
                    k = (1 + RESTITUTION) / 2.0
                    ja = k * 2 * b.mass / (a.mass + b.mass) * dot / dist2
                    jb = k * 2 * a.mass / (a.mass + b.mass) * dot / dist2
                    a.vx -= ja * dx
                    a.vz -= ja * dz
                    b.vx += jb * dx
                    b.vz += jb * dz
                    # Signed spin kick from the tangential relative velocity at contact.
                    tang = (dvx * -dz + dvz * dx) / math.sqrt(dist2)
                    a.spin += 0.35 * tang * (b.mass / (a.mass + b.mass)) / a.r
                    b.spin -= 0.35 * tang * (a.mass / (a.mass + b.mass)) / b.r
                # positional correction
                dist = math.sqrt(dist2)
                push = (rr - dist) / 2.0 / dist
                a.x += dx * push
                a.z += dz * push
                b.x -= dx * push
                b.z -= dz * push

    def _transform(self, d: Disc):
        # Section 6.3 style anti-gravity float: Y = Y0 + A sin(wt)
        y = d.y0 + 0.15 * math.sin(d.omega * self.time + d.phase) - (1.0 - self.birth_scale) * 1.4
        s = (d.r / config.PIECE_RADIUS) * self.birth_scale
        m = rl.matrix_scale(s, s, s)
        m = rl.matrix_multiply(m, rl.matrix_rotate_y(d.yaw))
        tilt = d.tilt * math.sin(self.time * 0.5 + d.phase)
        m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(*d.tilt_axis), tilt))
        return rl.matrix_multiply(m, rl.matrix_translate(d.x, y, d.z))

    def _visible_discs(self, assets) -> list[Disc]:
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        cap = (12, 16, 20, len(self.discs))[tier]
        return self.discs[:cap]

    def draw_depth(self, assets) -> None:
        if self.alpha < 0.12:
            return
        for d in self._visible_discs(assets):
            assets.mesh_for(d.kind).draw(assets.depth_mat, self._transform(d))

    def draw_opaque(self, assets) -> None:
        if self.alpha <= 0.005:
            assets.set_sdf_scene(discs=[])
            return
        vis = self._visible_discs(assets)
        if getattr(assets, "ray_tracing", False) and self.alpha > 0.25:
            discs = [
                (d.x, d.y0 + 0.15 * math.sin(d.omega * self.time + d.phase), d.z, d.r if d.side is Side.RED else -d.r)
                for d in vis
            ]
        else:
            discs = []
        assets.set_sdf_scene(discs=discs)
        w = assets.wood
        fading = self.alpha < 0.995
        if fading:
            # Depth-only prepass so fading discs composite cleanly over the live sea/sky/lava
            rl.rl_draw_render_batch_active()
            rl.rl_color_mask(False, False, False, False)
            for d in vis:
                assets.mesh_for(d.kind).draw(assets.depth_mat, self._transform(d))
            rl.rl_draw_render_batch_active()
            rl.rl_color_mask(True, True, True, True)
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            w.set_float("u_alpha", self.alpha)
        else:
            w.set_float("u_alpha", 1.0)
        w.set_float("u_overlayEmissive", 0.7)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))
        for d in vis:
            w.set_vec("u_uvOffset", d.uv)
            assets.draw_piece(d.kind, d.side, self._transform(d))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        w.set_float("u_alpha", 1.0)
        if fading:
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()

    def draw_transparent(self, assets) -> None:
        pass
