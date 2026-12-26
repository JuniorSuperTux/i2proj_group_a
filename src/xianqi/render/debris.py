"""Wooden tile shatter debris (CLAUDE.md Section 8.3, 12.4).

On defeat a piece bursts into 16-24 irregular broken wooden chunks & splinters:
    v_splinter = F_impact * rand(0.7, 1.3) + n_up * rand(2.5, 6.0)

Chunks range from large curved/wedge broken sections of the chess disc to jagged
medium fracture blocks and fine wooden splinters. Shards that come to rest on a
plateau become permanent *residue* for the rest of the round, merged into one
static batched mesh per wood type so lingering debris costs two draw calls.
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
MAX_RESIDUE = 1000   # shards kept per round (fits cleanly inside 65,535 16-bit vertex budget)


def _norm3(x: float, y: float, z: float) -> tuple[float, float, float]:
    L = math.sqrt(x * x + y * y + z * z) or 1.0
    return (x / L, y / L, z / L)


def _build_prism_faces(poly_xz: list[tuple[float, float]], y_bot: float = -0.5, y_top: float = 0.5,
                       top_scale: float = 0.92, top_shift: tuple[float, float] = (0.0, 0.0),
                       top_tilt: tuple[float, float] = (0.0, 0.0)) -> list[tuple[tuple[float, float, float], list[tuple[float, float, float]]]]:
    """Build flat-shaded faces (top, bottom, jagged fractured sides) for an irregular broken-wood prism."""
    n = len(poly_xz)
    bot = [(x, y_bot, z) for x, z in poly_xz]
    top = [
        (x * top_scale + top_shift[0], y_top + x * top_tilt[0] + z * top_tilt[1], z * top_scale + top_shift[1])
        for x, z in poly_xz
    ]
    faces: list[tuple[tuple[float, float, float], list[tuple[float, float, float]]]] = []

    def _tri_normal(a, b, c):
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        return _norm3(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)

    # Side fracture walls (CCW from outside, assuming poly_xz is CCW in XZ when viewed from +Y -> actually
    # standard trig (cos, sin) in (x, z) runs clockwise from +Y, so reverse order for outward normals)
    for i in range(n):
        j = (i + 1) % n
        quad = [bot[i], top[i], top[j], bot[j]]
        fn = _tri_normal(quad[0], quad[1], quad[2])
        faces.append((fn, quad))

    # Top & bottom caps decomposed into quads/triangles around centroid
    cx = sum(p[0] for p in top) / n
    cy_t = sum(p[1] for p in top) / n
    cz = sum(p[2] for p in top) / n
    top_c = (cx, cy_t, cz)
    bot_c = (sum(p[0] for p in bot) / n, y_bot, sum(p[2] for p in bot) / n)
    ntop = _norm3(-top_tilt[0], 1.0, -top_tilt[1])
    for i in range(n):
        j = (i + 1) % n
        # Top cap (+Y normal)
        faces.append((ntop, [top_c, top[j], top[i]]))
        # Bottom cap (-Y normal)
        faces.append(((0.0, -1.0, 0.0), [bot_c, bot[i], bot[j]]))
    return faces


# 5 distinct broken wooden chess-piece shard geometries (normalized to ~[-0.5, 0.5]^3):
#   0: Curved pie-wedge chunk (looks like a snapped 1/3 arc of a round chess piece!)
#   1: Broad crescent rim shard (broken outer rim & bevel of a chess disc)
#   2: Thick jagged fractured wood block (irregular 5-sided snapped core chunk)
#   3: Slanted diagonal wood wedge (cracked triangular timber shard)
#   4: Tapered jagged wooden splinter (sharp broken wood sliver)
_SHARD_SHAPES: tuple[list[tuple[tuple[float, float, float], list[tuple[float, float, float]]]], ...] = (
    # 0: Broken pie-wedge chunk with rounded outer rim
    _build_prism_faces(
        [(-0.18, -0.34), (0.38, -0.44), (0.50, -0.10), (0.44, 0.28), (0.14, 0.48), (-0.34, 0.26)],
        top_scale=0.90, top_shift=(-0.03, 0.02), top_tilt=(0.14, -0.08),
    ),
    # 1: Curved outer-rim arc chunk of a shattered chess disc
    _build_prism_faces(
        [(-0.48, -0.18), (-0.16, -0.34), (0.24, -0.32), (0.50, -0.08), (0.36, 0.24), (0.04, 0.14), (-0.32, 0.26)],
        top_scale=0.88, top_shift=(0.0, -0.03), top_tilt=(-0.10, 0.16),
    ),
    # 2: Irregular chunky 5-sided broken wood block
    _build_prism_faces(
        [(-0.42, -0.36), (0.34, -0.46), (0.48, 0.08), (0.18, 0.46), (-0.38, 0.32)],
        top_scale=0.84, top_shift=(0.04, -0.02), top_tilt=(0.20, 0.12),
    ),
    # 3: Sharp fractured triangular wedge
    _build_prism_faces(
        [(-0.46, -0.38), (0.48, -0.22), (0.12, 0.48), (-0.36, 0.20)],
        top_scale=0.76, top_shift=(0.05, 0.04), top_tilt=(-0.22, -0.14),
    ),
    # 4: Elongated jagged splinter shard
    _build_prism_faces(
        [(-0.26, -0.50), (0.28, -0.42), (0.36, 0.12), (0.06, 0.52), (-0.30, 0.24)],
        top_scale=0.72, top_shift=(-0.02, 0.05), top_tilt=(0.16, -0.22),
    ),
)

_UV4 = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)]
_UV3 = [(0.5, 0.5), (1.0, 0.2), (0.1, 0.9)]


def _build_shard_mesh(shape_idx: int) -> GpuMesh:
    d = MeshData()
    for nrm, pts in _SHARD_SHAPES[shape_idx]:
        if len(pts) == 4:
            ids = [d.vertex(p, nrm, uv) for p, uv in zip(pts, _UV4)]
            d.quad(*ids)
        else:
            ids = [d.vertex(p, nrm, uv) for p, uv in zip(pts, _UV3)]
            d.tri(*ids)
    return d.upload()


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
    shape: int = 0
    lost: float = -1.0      # >= 0 once it has fallen past the battlefield surface


@dataclass
class Resting:
    pos: tuple
    yaw: float
    pitch: float
    size: tuple
    uv: tuple
    shape: int = 0


class DebrisSystem:
    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.splinters: list[Splinter] = []
        self.residue: dict[Side, list[Resting]] = {Side.RED: [], Side.BLACK: []}
        self._batch: dict[Side, GpuMesh | None] = {Side.RED: None, Side.BLACK: None}
        self._shard_meshes: list[GpuMesh] | None = None
        self._dirty: set[Side] = set()
        self._since_rebuild = 0.0
        self.contacts: list[tuple] = []     # this frame's board hits: (x, z, size, speed, vx, vz)

    def _ensure_shard_meshes(self) -> list[GpuMesh]:
        if self._shard_meshes is None:
            self._shard_meshes = [_build_shard_mesh(i) for i in range(len(_SHARD_SHAPES))]
        return self._shard_meshes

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
        if self._shard_meshes is not None:
            for m in self._shard_meshes:
                m.unload()
            self._shard_meshes = None

    def shatter(self, pos, impact, side: Side, rng: random.Random | None = None, quality_tier: int = 2) -> None:
        rng = rng or random
        R, H = config.PIECE_RADIUS, config.PIECE_HEIGHT
        qs = (0.50, 0.75, 1.00, 1.15)[max(0, min(3, int(quality_tier)))]
        total = max(8, int(round(rng.randint(16, 24) * qs)))
        # Mix of large broken chess-disc halves/quarters, medium jagged wood chunks, and small splinters
        n_large = max(2, int(round(rng.randint(4, 6) * qs)))
        n_med = max(3, int(round(rng.randint(6, 9) * qs)))
        for idx in range(total):
            a = rng.uniform(0, 2 * math.pi)
            if idx < n_large:
                # Big chunky broken piece sections (1/4 to 1/3 of the wooden disc!)
                shape = rng.choice((0, 1, 2))
                r = rng.uniform(0.04, R * 0.65)
                sx = rng.uniform(0.22, 0.38)
                sy = rng.uniform(0.11, 0.21)
                sz = rng.uniform(0.24, 0.44)
                speed_k = rng.uniform(0.65, 1.05)
                outward = rng.uniform(0.45, 1.35)
                up_v = rng.uniform(2.5, 4.4)
                spin_range = 420.0
            elif idx < n_large + n_med:
                # Medium arbitrary fractured blocks & curved rim pieces
                shape = rng.choice((0, 1, 2, 3))
                r = rng.uniform(0.06, R * 0.88)
                sx = rng.uniform(0.11, 0.25)
                sy = rng.uniform(0.06, 0.14)
                sz = rng.uniform(0.16, 0.38)
                speed_k = rng.uniform(0.75, 1.22)
                outward = rng.uniform(0.65, 1.75)
                up_v = rng.uniform(3.0, 5.4)
                spin_range = 620.0
            else:
                # Smaller sharp wooden splinters & chipped slivers flying wider
                shape = rng.choice((3, 4))
                r = rng.uniform(0.08, R * 0.96)
                sx = rng.uniform(0.05, 0.12)
                sy = rng.uniform(0.035, 0.075)
                sz = rng.uniform(0.14, 0.34)
                speed_k = rng.uniform(0.85, 1.30)
                outward = rng.uniform(0.95, 2.25)
                up_v = rng.uniform(3.4, 6.0)
                spin_range = 780.0

            p = [pos[0] + math.cos(a) * r, pos[1] + rng.uniform(0.03, H), pos[2] + math.sin(a) * r]
            vel = [impact[0] * speed_k + math.cos(a) * outward,
                   impact[1] * speed_k + up_v,
                   impact[2] * speed_k + math.sin(a) * outward]
            ax = (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))
            L = math.sqrt(sum(c * c for c in ax)) or 1.0
            self.splinters.append(Splinter(
                pos=p, vel=vel, axis=tuple(c / L for c in ax), angle=rng.uniform(0, 360),
                spin=rng.uniform(-spin_range, spin_range),
                size=(sx, sy, sz), side=side, uv=(rng.random(), rng.random()), shape=shape,
            ))

    # -- simulation ------------------------------------------------------------------------
    def update(self, dt: float) -> None:
        level = env_spec(self.env).surface_y
        alive = []
        self.contacts = []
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
            floor = layout.BOARD_TOP + s.size[1] * 0.45
            if on_board and s.pos[1] < floor and s.vel[1] < 0 and s.pos[1] > floor - 0.32:
                s.pos[1] = floor
                self.contacts.append((s.pos[0], s.pos[2], max(s.size[0], s.size[2]),
                                      math.hypot(s.vel[0], s.vel[1], s.vel[2]), s.vel[0], s.vel[2]))
                s.vel[1] *= -0.28
                s.vel[0] *= 0.58
                s.vel[2] *= 0.58
                s.spin *= 0.48
                if abs(s.vel[1]) < 0.48:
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
        """Settle the broken wood chunk where it landed and merge it into the residue batch."""
        res = self.residue[s.side]
        if len(res) >= MAX_RESIDUE:
            res.pop(0)
        yaw = math.radians(s.angle) + s.axis[0] * 2.0
        # Slight organic resting tilt (or flipped upside-down!) so broken pieces look genuinely scattered
        flip = math.pi if (s.axis[1] < -0.15) else 0.0
        pitch = flip + s.axis[2] * 0.16
        res.append(Resting(
            pos=(s.pos[0], layout.BOARD_TOP + s.size[1] * 0.42, s.pos[2]),
            yaw=yaw, pitch=pitch, size=s.size, uv=s.uv, shape=s.shape,
        ))
        self._dirty.add(s.side)

    def _rebuild(self, side: Side) -> None:
        old = self._batch[side]
        res = self.residue[side]
        if not res:
            self._batch[side] = None
        else:
            d = MeshData()
            for r in res[-MAX_RESIDUE:]:
                cy, sy_r = math.cos(r.yaw), math.sin(r.yaw)
                cp, sp_r = math.cos(r.pitch), math.sin(r.pitch)
                sx, sy, sz = r.size
                faces = _SHARD_SHAPES[r.shape % len(_SHARD_SHAPES)]
                for (nx, ny, nz), corners in faces:
                    # Rotate normal by pitch (around X) then yaw (around Y)
                    ny1 = ny * cp - nz * sp_r
                    nz1 = ny * sp_r + nz * cp
                    rn = (nx * cy + nz1 * sy_r, ny1, -nx * sy_r + nz1 * cy)
                    uvs = _UV4 if len(corners) == 4 else _UV3
                    ids = []
                    for (cx, cy_c, cz), (u, v) in zip(corners, uvs):
                        px, py, pz = cx * sx, cy_c * sy, cz * sz
                        py1 = py * cp - pz * sp_r
                        pz1 = py * sp_r + pz * cp
                        wp = (
                            px * cy + pz1 * sy_r + r.pos[0],
                            max(layout.BOARD_TOP + 0.002, py1 + r.pos[1]),
                            -px * sy_r + pz1 * cy + r.pos[2],
                        )
                        ids.append(d.vertex(wp, rn, (r.uv[0] + u * 0.32, r.uv[1] + v * 0.32)))
                    if len(ids) == 4:
                        d.quad(*ids)
                    else:
                        d.tri(*ids)
                if d.count > 62000:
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
        if self.splinters:
            meshes = self._ensure_shard_meshes()
            for s in self.splinters:
                meshes[s.shape % len(meshes)].draw(assets.depth_mat, self._transform(s))

    def draw_opaque(self, assets) -> None:
        w = assets.wood
        ident = rl.matrix_identity()
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        for side, batch in self._batch.items():
            if batch is not None:
                batch.draw(assets.debris_mat[side], ident)
        if self.splinters:
            meshes = self._ensure_shard_meshes()
            for s in self.splinters:
                w.set_vec("u_uvOffset", s.uv)
                w.set_vec("u_uvScale", (0.32, 0.32))
                meshes[s.shape % len(meshes)].draw(assets.debris_mat[s.side], self._transform(s))
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))

    def draw_transparent(self, assets) -> None:
        pass
