"""Shattering scene transition: the last frame breaks into wooden shards that fly past the camera
while the next screen is already standing behind them.

`capture()` renders the outgoing scene into a texture; `draw()` then paints the shards over
whatever the new scene draws. Used by App.go(transition="shatter").
"""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as _C

from ..game.pieces import Side
from .debris import _SHARD_SHAPES, _build_shard_mesh
from .gl import MeshData, ShaderProgram
from .world import v3

FOVY = 50.0
CAM_D = 1.0 / math.tan(math.radians(FOVY * 0.5))     # the picture plane exactly fills the view
DURATION = 0.95
THICK = 0.085
SPLINTERS = 46


def voronoi(aspect: float, rng: random.Random) -> list[list[tuple[float, float]]]:
    """Cells of a radial break: small shards round the blow, large ones at the edges."""
    sites = [(rng.uniform(-0.04, 0.04), rng.uniform(-0.04, 0.04))]
    for radius, n in ((0.20, 6), (0.46, 10), (0.80, 13), (1.20, 15), (1.72, 17)):
        off = rng.uniform(0.0, math.tau)
        for i in range(n):
            a = off + (i + rng.uniform(-0.32, 0.32)) * math.tau / n
            r = radius * rng.uniform(0.82, 1.18)
            sites.append((math.cos(a) * r * (1.0 + 0.28 * (aspect - 1.0)), math.sin(a) * r))
    cells = []
    for i, (px, py) in enumerate(sites):
        poly = [(-aspect, -1.0), (aspect, -1.0), (aspect, 1.0), (-aspect, 1.0)]
        for j, (qx, qy) in enumerate(sites):
            if i == j or not poly:
                continue
            nx, ny = qx - px, qy - py
            c = nx * (px + qx) * 0.5 + ny * (py + qy) * 0.5
            out = []
            for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
                da, db = nx * ax + ny * ay - c, nx * bx + ny * by - c
                if da <= 0.0:
                    out.append((ax, ay))
                if (da < 0.0 < db) or (db < 0.0 < da):
                    t = da / (da - db)
                    out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
            poly = out
        if len(poly) >= 3:
            cells.append(poly)
    return cells


class ShatterTransition:
    def __init__(self, assets) -> None:
        self.assets = assets
        self.prog = ShaderProgram("lit.vs", "shatter.fs")
        self.prog.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "texture0")
        self.prog.bind_map(rl.SHADER_LOC_MAP_METALNESS, "u_wood")
        self.mat = rl.load_material_default()
        self.mat.shader = self.prog.shader
        self.chips = [_build_shard_mesh(i) for i in range(len(_SHARD_SHAPES))]
        self.rt = None
        self.aspect = 0.0
        self.cells: list = []
        self.meshes: list = []       # (centre, GpuMesh)
        self.moves: list = []
        self.t = -1.0
        self.cam = rl.Camera3D(v3(0, 0, CAM_D), v3(0, 0, 0), v3(0, 1, 0), FOVY, rl.CAMERA_PERSPECTIVE)

    @property
    def active(self) -> bool:
        return self.t >= 0.0

    def prepare(self) -> None:
        """Cut the shards for the current window shape (cached)."""
        aspect = rl.get_screen_width() / max(1, rl.get_screen_height())
        if abs(aspect - self.aspect) < 0.004:
            return
        self.aspect = aspect
        for _c, m in self.meshes:
            m.unload()
        self.meshes = []
        self.cells = voronoi(aspect, random.Random(11))
        for poly in self.cells:
            cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
            d = MeshData()
            for z, n, base in ((0.0, (0, 0, 1), 0.0), (-THICK, (0, 0, -1), 2.0)):
                ids = [d.vertex((x - cx, y - cy, z), n, (base + (x / aspect * 0.5 + 0.5), y * 0.5 + 0.5)) for x, y in poly]
                for k in range(1, len(ids) - 1):
                    d.tri(ids[0], ids[k], ids[k + 1])
            for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
                ln = math.hypot(bx - ax, by - ay)
                if ln < 1e-5:
                    continue
                n = ((by - ay) / ln, -(bx - ax) / ln, 0.0)
                d.face([(ax - cx, ay - cy, 0.0), (bx - cx, by - cy, 0.0), (bx - cx, by - cy, -THICK), (ax - cx, ay - cy, -THICK)],
                       n, [(2.0, 0.0), (2.0 + ln, 0.0), (2.0 + ln, 0.12), (2.0, 0.12)])
            self.meshes.append(((cx, cy), d.upload()))

    def capture(self, scene, side: Side = Side.RED) -> None:
        self.prepare()
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self.rt is None or (self.rt.texture.width, self.rt.texture.height) != (w, h):
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(w, h)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self.rt.texture, rl.TEXTURE_WRAP_CLAMP)
        rl.begin_texture_mode(self.rt)
        rl.clear_background(rl.BLACK)
        scene.draw_world()
        rl.end_texture_mode()
        self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = self.rt.texture
        self.mat.maps[rl.MATERIAL_MAP_METALNESS].texture = self.assets.wood_tex["rosewood" if side is Side.RED else "ebony"]
        rnd = random.uniform
        self.moves = []
        for (cx, cy), m in self.meshes:
            r = math.hypot(cx, cy)
            a = math.atan2(cy, cx) if r > 0.02 else rnd(0.0, math.tau)
            sp = rnd(0.5, 1.3) * (0.7 + 0.5 * r)
            self.moves.append(dict(mesh=m, bare=0.0, at=(cx, cy, 0.0), size=(1.0, 1.0, 1.0), delay=0.015 + 0.10 * r + rnd(0.0, 0.05),
                                   vel=(math.cos(a) * sp, math.sin(a) * sp + rnd(0.0, 0.5), rnd(1.6, 4.4)),
                                   axis=(-math.sin(a) + rnd(-0.5, 0.5), math.cos(a) + rnd(-0.5, 0.5), rnd(-0.5, 0.5)),
                                   spin=rnd(2.2, 7.0), start=0.0))
        for _ in range(SPLINTERS):
            a, r = rnd(0.0, math.tau), rnd(0.0, 0.9)
            sp = rnd(0.5, 2.4)
            k = rnd(0.7, 1.5)
            self.moves.append(dict(mesh=random.choice(self.chips), bare=1.0, at=(math.cos(a) * r * 1.4, math.sin(a) * r, -0.12),
                                   size=(0.045 * k, 0.028 * k, rnd(0.16, 0.34) * k), delay=0.04 + 0.07 * r,
                                   vel=(math.cos(a) * sp, math.sin(a) * sp + rnd(0.0, 0.8), rnd(2.0, 6.5)),
                                   axis=(rnd(-1, 1), rnd(-1, 1), rnd(-1, 1)), spin=rnd(5.0, 15.0), start=rnd(0.0, 6.0)))
        self.t = 0.0

    def update(self, dt: float) -> None:
        if self.t >= 0.0:
            self.t += min(dt, 1 / 40)
            if self.t > DURATION:
                self.t = -1.0

    def draw_cracks(self, u: float, gone: float = 0.0) -> None:
        """Glowing cracks racing outward from the middle of the screen, along the future breaks.
        `gone`: inside this radius the shards already fly, so their cracks are no longer drawn."""
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        reach = u * 2.3
        k = h * 0.5
        thick = max(1.5, h / 900.0 * 2.6)
        for poly in self.cells:
            for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
                if (ax, ay) > (bx, by) or not gone <= min(math.hypot(ax, ay), math.hypot(bx, by)) <= reach:
                    continue                                  # each shared edge once
                a, b = (w * 0.5 + ax * k, h * 0.5 - ay * k), (w * 0.5 + bx * k, h * 0.5 - by * k)
                _C.DrawLineEx(a, b, thick * 2.6, (255, 176, 84, 70))
                _C.DrawLineEx(a, b, thick, (24, 9, 5, 235))

    def draw(self) -> None:
        if self.t < 0.0 or self.rt is None:
            return
        t = self.t
        w, h = rl.get_screen_width(), rl.get_screen_height()
        veil = max(0.0, 1.0 - t / 0.42)                       # the next screen comes up out of the dark
        if veil > 0.0:
            rl.draw_rectangle(0, 0, w, h, rl.Color(3, 3, 5, int(225 * veil)))
        rl.rl_draw_render_batch_active()
        rl.rl_color_mask(False, False, False, False)          # fresh depth, colours untouched
        rl.rl_clear_screen_buffers()
        rl.rl_color_mask(True, True, True, True)
        rl.begin_mode_3d(self.cam)
        rl.rl_disable_backface_culling()
        for m in self.moves:
            s = max(0.0, t - m["delay"])
            if m["bare"] and s <= 0.0:
                continue
            vx, vy, vz = m["vel"]
            z = m["at"][2] + vz * s + 2.6 * s * s
            if z > CAM_D + 0.2:
                continue
            x, y = m["at"][0] + vx * s, m["at"][1] + vy * s - 1.5 * s * s
            k = 1.0 - 0.85 * min(1.0, max(0.0, z) / CAM_D)         # smaller as it nears: no wall of wood in the face
            xf = rl.matrix_scale(*(v * k for v in m["size"]))
            xf = rl.matrix_multiply(xf, rl.matrix_rotate(rl.Vector3(*m["axis"]), m["start"] + m["spin"] * s))
            xf = rl.matrix_multiply(xf, rl.matrix_translate(x, y, z))
            self.prog.set_float("u_bare", m["bare"])
            m["mesh"].draw(self.mat, xf)
        rl.rl_enable_backface_culling()
        rl.end_mode_3d()
        if t < 0.20:
            self.draw_cracks(1.0, max(0.0, (t - 0.015) / 0.10))

    def unload(self) -> None:
        for _c, m in self.meshes:
            m.unload()
        for m in self.chips:
            m.unload()
        if self.rt is not None:
            rl.unload_render_texture(self.rt)
            self.rt = None
        self.prog.unload()
