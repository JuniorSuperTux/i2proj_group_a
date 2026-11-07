"""Wooden tile shatter debris (CLAUDE.md Section 8.3).

On defeat a piece bursts into 16-24 rigid splinters:
    v_splinter = F_impact * rand(0.7, 1.3) + n_up * rand(2.5, 6.0)
Splinters bounce on the plateaus, then drop into the water and sink away.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl

from .. import config
from ..game.pieces import Side
from . import layout

GRAVITY = 9.81


@dataclass
class Splinter:
    pos: list
    vel: list
    axis: tuple
    angle: float
    spin: float
    size: tuple
    side: Side
    life: float
    uv: tuple
    resting: bool = False


class DebrisSystem:
    def __init__(self) -> None:
        self.splinters: list[Splinter] = []

    def shatter(self, pos, impact, side: Side, rng: random.Random | None = None) -> None:
        rng = rng or random
        n = rng.randint(16, 24)
        R, H = config.PIECE_RADIUS, config.PIECE_HEIGHT
        for _ in range(n):
            a = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(0.05, R * 0.9)
            p = [pos[0] + math.cos(a) * r, pos[1] + rng.uniform(0.02, H), pos[2] + math.sin(a) * r]
            k = rng.uniform(0.7, 1.3)
            outward = rng.uniform(0.6, 1.8)
            vel = [impact[0] * k + math.cos(a) * outward,
                   impact[1] * k + rng.uniform(2.5, 6.0),
                   impact[2] * k + math.sin(a) * outward]
            ax = (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))
            L = math.sqrt(sum(c * c for c in ax)) or 1.0
            self.splinters.append(Splinter(
                pos=p, vel=vel, axis=tuple(c / L for c in ax), angle=rng.uniform(0, 360),
                spin=rng.uniform(-720, 720),
                size=(rng.uniform(0.04, 0.09), rng.uniform(0.03, 0.06), rng.uniform(0.14, 0.32)),
                side=side, life=rng.uniform(2.6, 3.6), uv=(rng.random(), rng.random()),
            ))

    def update(self, dt: float) -> None:
        alive = []
        for s in self.splinters:
            s.life -= dt
            if s.life <= 0:
                continue
            if not s.resting:
                s.vel[1] -= GRAVITY * dt
                for i in range(3):
                    s.pos[i] += s.vel[i] * dt
                s.angle += s.spin * dt
                floor = (layout.BOARD_TOP + s.size[1] * 0.5) if layout.on_plateau(s.pos[0], s.pos[2]) else None
                if floor is not None and s.pos[1] < floor and s.vel[1] < 0 and s.pos[1] > floor - 0.25:
                    s.pos[1] = floor
                    s.vel[1] *= -0.32
                    s.vel[0] *= 0.6
                    s.vel[2] *= 0.6
                    s.spin *= 0.5
                    if abs(s.vel[1]) < 0.4:
                        s.vel = [0.0, 0.0, 0.0]
                        s.resting = True
                elif floor is None and s.pos[1] < config.WATER_LEVEL:
                    # In the water: heavy drag, slow sink.
                    s.vel[0] *= 0.9
                    s.vel[2] *= 0.9
                    s.vel[1] = max(s.vel[1], -0.35)
                    s.spin *= 0.95
            alive.append(s)
        self.splinters = alive

    def _transform(self, s: Splinter):
        sc = s.size
        if s.life < 0.6:
            f = max(s.life / 0.6, 0.01)
            sc = (sc[0] * f, sc[1] * f, sc[2] * f)
        m = rl.matrix_scale(*sc)
        m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(*s.axis), math.radians(s.angle)))
        return rl.matrix_multiply(m, rl.matrix_translate(*s.pos))

    def draw_depth(self, assets) -> None:
        for s in self.splinters:
            assets.box.draw(assets.depth_mat, self._transform(s))

    def draw_opaque(self, assets) -> None:
        w = assets.wood
        for s in self.splinters:
            w.set_vec("u_uvOffset", s.uv)
            w.set_vec("u_uvScale", (0.15, 0.15))
            assets.box.draw(assets.debris_mat[s.side], self._transform(s))
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))

    def draw_transparent(self, assets) -> None:
        pass
