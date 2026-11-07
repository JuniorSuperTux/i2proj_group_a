"""Wooden tile shatter debris (CLAUDE.md Section 8.3, 12.4).

On defeat a piece bursts into 16-24 rigid splinters:
    v_splinter = F_impact * rand(0.7, 1.3) + n_up * rand(2.5, 6.0)

Splinters that come to rest on a plateau become permanent *residue* for the rest
of the round; they are merged into one static batched mesh per wood type so the
lingering debris costs two draw calls, not hundreds. Splinters that leave the
board fall into the battlefield (sea / clouds / lava) and disappear.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl

from .. import config
from ..game.pieces import Side
from . import layout
from .environment import Env
from .environment import spec as env_spec
from .gl import GpuMesh, MeshData

GRAVITY = 9.81
REBUILD_INTERVAL = 0.25
MAX_RESIDUE = 2400   # splinters kept per round (16-bit index budget: 24 verts each per side)

# Unit box faces: (normal, 4 corners) in [-0.5, 0.5]^3, counter-clockwise from outside.
_FACES = [
    ((1, 0, 0), [(0.5, -0.5, -0.5), (0.5, 0.5, -0.5), (0.5, 0.5, 0.5), (0.5, -0.5, 0.5)]),
    ((-1, 0, 0), [(-0.5, -0.5, 0.5), (-0.5, 0.5, 0.5), (-0.5, 0.5, -0.5), (-0.5, -0.5, -0.5)]),
    ((0, 1, 0), [(-0.5, 0.5, -0.5), (-0.5, 0.5, 0.5), (0.5, 0.5, 0.5), (0.5, 0.5, -0.5)]),
    ((0, -1, 0), [(-0.5, -0.5, 0.5), (-0.5, -0.5, -0.5), (0.5, -0.5, -0.5), (0.5, -0.5, 0.5)]),
    ((0, 0, 1), [(0.5, -0.5, 0.5), (0.5, 0.5, 0.5), (-0.5, 0.5, 0.5), (-0.5, -0.5, 0.5)]),
    ((0, 0, -1), [(-0.5, -0.5, -0.5), (-0.5, 0.5, -0.5), (0.5, 0.5, -0.5), (0.5, -0.5, -0.5)]),
]
_UV = [(0, 0), (0, 1), (1, 1), (1, 0)]


@dataclass
class Splinter:
    pos: list
    vel: list
    axis: tuple
    angle: float
    spin: float
    size: tuple
    side: Side
    uv: tuple
    lost: float = -1.0      # >= 0 once it has fallen past the battlefield surface


@dataclass
class Resting:
    pos: tuple
    yaw: float
    size: tuple
    uv: tuple


class DebrisSystem:
    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.splinters: list[Splinter] = []
        self.residue: dict[Side, list[Resting]] = {Side.RED: [], Side.BLACK: []}
        self._batch: dict[Side, GpuMesh | None] = {Side.RED: None, Side.BLACK: None}
        self._dirty: set[Side] = set()
        self._since_rebuild = 0.0

    # -- lifecycle ----------------------------------------------------------------
    def clear_residue(self) -> None:
        """New round: sweep the board clean."""
        self.splinters.clear()
        for side in (Side.RED, Side.BLACK):
            self.residue[side].clear()
            if self._batch[side] is not None:
                self._batch[side].unload()
                self._batch[side] = None
        self._dirty.clear()

    def unload(self) -> None:
        self.clear_residue()

    def shatter(self, pos, impact, side: Side, rng: random.Random | None = None) -> None:
        rng = rng or random
        R, H = config.PIECE_RADIUS, config.PIECE_HEIGHT
        for _ in range(rng.randint(16, 24)):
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
                side=side, uv=(rng.random(), rng.random()),
            ))

    # -- simulation ------------------------------------------------------------------------
    def update(self, dt: float) -> None:
        level = env_spec(self.env).surface_y
        alive = []
        for s in self.splinters:
            if s.lost >= 0:
                s.lost += dt
                if self.env is Env.SKY:
                    s.vel[1] -= GRAVITY * dt
                else:
                    s.vel = [s.vel[0] * 0.9, max(s.vel[1], -0.3), s.vel[2] * 0.9]
                for i in range(3):
                    s.pos[i] += s.vel[i] * dt
                s.angle += s.spin * dt * 0.3
                if s.lost < 1.0:
                    alive.append(s)
                continue
            s.vel[1] -= GRAVITY * dt
            for i in range(3):
                s.pos[i] += s.vel[i] * dt
            s.angle += s.spin * dt
            on_board = layout.on_plateau(s.pos[0], s.pos[2])
            floor = layout.BOARD_TOP + s.size[1] * 0.5
            if on_board and s.pos[1] < floor and s.vel[1] < 0 and s.pos[1] > floor - 0.25:
                s.pos[1] = floor
                s.vel[1] *= -0.32
                s.vel[0] *= 0.6
                s.vel[2] *= 0.6
                s.spin *= 0.5
                if abs(s.vel[1]) < 0.45:
                    self._settle(s)
                    continue
            elif s.pos[1] < level:
                s.lost = 0.0   # fell off the board into the battlefield
            alive.append(s)
        self.splinters = alive

        self._since_rebuild += dt
        if self._dirty and self._since_rebuild >= REBUILD_INTERVAL:
            for side in list(self._dirty):
                self._rebuild(side)
            self._dirty.clear()
            self._since_rebuild = 0.0

    def _settle(self, s: Splinter) -> None:
        """Lay the splinter flat where it landed and merge it into the residue batch."""
        res = self.residue[s.side]
        if len(res) >= MAX_RESIDUE:
            res.pop(0)
        yaw = math.radians(s.angle) + s.axis[0] * 2.0
        res.append(Resting(pos=(s.pos[0], layout.BOARD_TOP + s.size[1] * 0.5, s.pos[2]), yaw=yaw, size=s.size, uv=s.uv))
        self._dirty.add(s.side)

    def _rebuild(self, side: Side) -> None:
        old = self._batch[side]
        res = self.residue[side]
        if not res:
            self._batch[side] = None
        else:
            d = MeshData()
            for r in res[-MAX_RESIDUE:]:
                c, sn = math.cos(r.yaw), math.sin(r.yaw)
                sx, sy, sz = r.size
                for (nx, ny, nz), corners in _FACES:
                    rn = (nx * c + nz * sn, ny, -nx * sn + nz * c)
                    ids = []
                    for (cx, cy, cz), (u, v) in zip(corners, _UV):
                        px, py, pz = cx * sx, cy * sy, cz * sz
                        wp = (px * c + pz * sn + r.pos[0], py + r.pos[1], -px * sn + pz * c + r.pos[2])
                        ids.append(d.vertex(wp, rn, (r.uv[0] + u * 0.15, r.uv[1] + v * 0.15)))
                    d.quad(*ids)
                if d.count > 65000:
                    break
            self._batch[side] = d.upload()
        if old is not None:
            old.unload()

    # -- drawing -------------------------------------------------------------------------------
    def _transform(self, s: Splinter):
        sc = s.size
        if s.lost >= 0:
            f = max(1.0 - s.lost, 0.01)
            sc = (sc[0] * f, sc[1] * f, sc[2] * f)
        m = rl.matrix_scale(*sc)
        m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(*s.axis), math.radians(s.angle)))
        return rl.matrix_multiply(m, rl.matrix_translate(*s.pos))

    def draw_depth(self, assets) -> None:
        ident = rl.matrix_identity()
        for side, batch in self._batch.items():
            if batch is not None:
                batch.draw(assets.depth_mat, ident)
        for s in self.splinters:
            assets.box.draw(assets.depth_mat, self._transform(s))

    def draw_opaque(self, assets) -> None:
        w = assets.wood
        ident = rl.matrix_identity()
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        for side, batch in self._batch.items():
            if batch is not None:
                batch.draw(assets.debris_mat[side], ident)
        for s in self.splinters:
            w.set_vec("u_uvOffset", s.uv)
            w.set_vec("u_uvScale", (0.15, 0.15))
            assets.box.draw(assets.debris_mat[s.side], self._transform(s))
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))

    def draw_transparent(self, assets) -> None:
        pass
