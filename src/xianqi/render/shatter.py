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
DURATION = 0.90                                      # unhurried smooth iris shatter synced to forward glide
THICK = 0.072
SPLINTERS = 38


def shatter_ui_materialization(progress: float) -> tuple[float, float, float]:
    """Return `(alpha, scale, slide_y)` for submenu UI materializing after the board cracks open.

    Starts completely transparent (`alpha = 0.0`) showing the live background behind the opening
    shards, then gradually materializes to full opacity as the submenu grows bigger (`0.84 -> 1.0`)
    and moves forward (`20px -> 0px`) into place.
    """
    p = max(0.0, min(1.0, float(progress)))
    ease = 1.0 - (1.0 - p) ** 3
    a_u = max(0.0, min(1.0, (p - 0.08) / 0.76))
    alpha = a_u * a_u * (3.0 - 2.0 * a_u)
    scale = 0.84 + 0.16 * ease
    slide_y = (1.0 - ease) * 20.0
    return alpha, scale, slide_y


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
        self._crack_rt = None
        self.aspect = 0.0
        self.cells: list = []
        self.meshes: list = []       # (centre, GpuMesh)
        self.moves: list = []
        self.t = -1.0
        self.accent: tuple[int, int, int] = (255, 176, 84)
        self.dim: float = 0.0
        self.cam = rl.Camera3D(v3(0, 0, CAM_D), v3(0, 0, 0), v3(0, 1, 0), FOVY, rl.CAMERA_PERSPECTIVE)

    @property
    def active(self) -> bool:
        return self.t >= 0.0

    @property
    def progress(self) -> float:
        if self.t < 0.0:
            return 0.0
        return max(0.0, min(1.0, self.t / DURATION))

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
                ua, va = 2.0 + (ax / aspect * 0.5 + 0.5), ay * 0.5 + 0.5
                ub, vb = 2.0 + (bx / aspect * 0.5 + 0.5), by * 0.5 + 0.5
                d.face([(ax - cx, ay - cy, 0.0), (bx - cx, by - cy, 0.0), (bx - cx, by - cy, -THICK), (ax - cx, ay - cy, -THICK)],
                       n, [(ua, va), (ub, vb), (ub, vb), (ua, va)])
            self.meshes.append(((cx, cy), d.upload()))

    def _ensure_rts(self) -> tuple[int, int, int, int]:
        sw, sh = rl.get_screen_width(), rl.get_screen_height()
        qp = getattr(self.assets, "quality_preset", None)
        rscale = qp.render_scale if qp is not None else 1.0
        rw = max(320, int(round(sw * rscale)))
        rh = max(180, int(round(sh * rscale)))
        if self.rt is None or (self.rt.texture.width, self.rt.texture.height) != (rw, rh):
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(rw, rh)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self.rt.texture, rl.TEXTURE_WRAP_CLAMP)
        if self._crack_rt is None or (self._crack_rt.texture.width, self._crack_rt.texture.height) != (sw, sh):
            if self._crack_rt is not None:
                rl.unload_render_texture(self._crack_rt)
            self._crack_rt = rl.load_render_texture(sw, sh)
            rl.set_texture_filter(self._crack_rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self._crack_rt.texture, rl.TEXTURE_WRAP_CLAMP)
        return sw, sh, rw, rh

    def capture(self, scene, side: Side = Side.RED, accent: tuple = (255, 176, 84), dim: float = 0.0) -> None:
        self.prepare()
        self.accent = (int(accent[0]), int(accent[1]), int(accent[2]))
        self.dim = max(0.0, min(0.85, float(dim)))
        self._ensure_rts()
        if hasattr(scene, "prepare_world"):
            scene.prepare_world()
        rl.begin_texture_mode(self.rt)
        if hasattr(scene, "draw_board_only"):
            rl.clear_background(rl.Color(0, 0, 0, 0))
            scene.draw_board_only()
        else:
            rl.clear_background(rl.BLACK)
            scene.draw_world()
        rl.end_texture_mode()
        self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = self.rt.texture
        self.mat.maps[rl.MATERIAL_MAP_METALNESS].texture = self.assets.wood_tex["rosewood" if side is Side.RED else "ebony"]
        rnd = random.uniform
        self.moves = []
        # Smooth forward-flying iris burst: shards part outward and glide past the camera as we
        # continue moving forward into the submenu.
        for (cx, cy), m in self.meshes:
            r = math.hypot(cx, cy)
            a = math.atan2(cy, cx) if r > 0.02 else rnd(0.0, math.tau)
            sp = (1.65 + 1.10 * r) * rnd(0.84, 1.20)
            self.moves.append(dict(mesh=m, bare=0.0, at=(cx, cy, 0.0), size=(1.0, 1.0, 1.0),
                                   delay=0.004 + 0.055 * r + rnd(0.0, 0.016),
                                   vel=(math.cos(a) * sp, math.sin(a) * sp + rnd(-0.12, 0.28), rnd(1.8, 3.8)),
                                   axis=(-math.sin(a) + rnd(-0.4, 0.4), math.cos(a) + rnd(-0.4, 0.4), rnd(-0.35, 0.35)),
                                   spin=rnd(2.2, 6.2), start=0.0))
        tier = max(0, min(3, int(getattr(self.assets, "quality_tier", 2))))
        splinter_count = (14, 22, 32, SPLINTERS)[tier]
        for _ in range(splinter_count):
            a, r = rnd(0.0, math.tau), rnd(0.0, 0.85)
            sp = rnd(1.1, 3.1)
            k = rnd(0.65, 1.35)
            self.moves.append(dict(mesh=random.choice(self.chips), bare=1.0, at=(math.cos(a) * r * 1.4, math.sin(a) * r, -0.10),
                                   size=(0.042 * k, 0.026 * k, rnd(0.15, 0.32) * k), delay=0.02 + 0.08 * r,
                                   vel=(math.cos(a) * sp, math.sin(a) * sp + rnd(0.0, 0.55), rnd(2.0, 5.4)),
                                   axis=(rnd(-1, 1), rnd(-1, 1), rnd(-1, 1)), spin=rnd(4.5, 13.5), start=rnd(0.0, 6.0)))
        self.t = 0.0

    def update(self, dt: float) -> None:
        if self.t >= 0.0:
            self.t += min(dt, 1 / 40)
            if self.t > DURATION:
                self.t = -1.0

    def draw_cracks(self, u: float, gone: float = 0.0, origin: tuple[float, float] = (0.0, 0.0),
                    accent: tuple | None = None, alpha: float = 1.0, scale: float = 1.0) -> None:
        """Glowing cracks racing outward from `origin` along the Voronoi break lines."""
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        ox, oy = origin
        reach = u * 2.45
        k = h * 0.5 * scale
        edge_x = self.aspect - 1e-3
        edge_y = 1.0 - 1e-3
        thick = max(1.5, h / 900.0 * 2.5)
        ac = accent if accent is not None else self.accent
        glow_col = (int(ac[0]), int(ac[1]), int(ac[2]), int(115 * alpha))
        core_col = (24, 9, 5, int(235 * alpha))
        for poly in self.cells:
            for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
                if (ax, ay) > (bx, by):
                    continue                                  # each shared edge once
                dmin = min(math.hypot(ax, ay), math.hypot(bx, by))
                if not gone <= dmin <= reach:
                    continue
                if (abs(ax) >= edge_x and abs(bx) >= edge_x) or (abs(ay) >= edge_y and abs(by) >= edge_y):
                    continue
                a = (w * 0.5 + (ax + ox) * k, h * 0.5 - (ay + oy) * k)
                b = (w * 0.5 + (bx + ox) * k, h * 0.5 - (by + oy) * k)
                _C.DrawLineEx(a, b, thick * 2.8, glow_col)
                _C.DrawLineEx(a, b, thick, core_col)

    def draw_cracks_masked(self, scene, u: float, gone: float = 0.0, origin: tuple[float, float] = (0.0, 0.0),
                           accent: tuple | None = None, alpha: float = 1.0, scale: float = 1.0) -> None:
        """Draw Voronoi cracks clipped pixel-perfectly to ONLY the wooden board & pieces
        (zero cracks ever appear on the ocean, sky, lava, or river gap).
        Respects quality render_scale for the 3D board mask while keeping 2D crack lines native."""
        self.prepare()
        sw, sh, rw, rh = self._ensure_rts()
        if scene is not None and hasattr(scene, "draw_board_only"):
            rl.begin_texture_mode(self.rt)
            rl.clear_background(rl.Color(0, 0, 0, 0))
            scene.draw_board_only()
            rl.end_texture_mode()
        rl.begin_texture_mode(self._crack_rt)
        rl.clear_background(rl.Color(0, 0, 0, 0))
        self.draw_cracks(u, gone=gone, origin=origin, accent=accent, alpha=alpha, scale=scale)
        rl.rl_draw_render_batch_active()
        # Multiply crack RGBA by self.rt's alpha (1 on wood board/pieces, 0 on water/river)
        _C.rlSetBlendFactorsSeparate(0, 0x0302, 0, 0x0302, 0x8006, 0x8006)
        rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
        dw, dh = float(sw) * scale, float(sh) * scale
        rl.draw_texture_pro(
            self.rt.texture,
            rl.Rectangle(0, 0, float(rw), -float(rh)),
            rl.Rectangle((float(sw) - dw) * 0.5, (float(sh) - dh) * 0.5, dw, dh),
            rl.Vector2(0, 0),
            0.0,
            rl.WHITE,
        )
        rl.end_blend_mode()
        rl.end_texture_mode()
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        rl.draw_texture_rec(self._crack_rt.texture, rl.Rectangle(0, 0, float(sw), -float(sh)), rl.Vector2(0, 0), rl.WHITE)
        rl.end_blend_mode()

    def draw(self) -> None:
        if self.t < 0.0 or self.rt is None:
            return
        t = self.t
        tier = max(0, min(3, int(getattr(self.assets, "quality_tier", 2))))
        hdr = 1 if getattr(self.assets, "hdr_mode", False) else 0
        self.prog.set_int("u_quality", tier)
        self.prog.set_int("u_hdrMode", hdr)
        rl.rl_draw_render_batch_active()
        rl.rl_color_mask(False, False, False, False)          # fresh depth, colours untouched
        rl.rl_clear_screen_buffers()
        rl.rl_color_mask(True, True, True, True)
        rl.begin_mode_3d(self.cam)
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        rl.rl_disable_backface_culling()
        # Velocity-matched forward board glide from t=0: matches MenuCamera's exact screen-zoom rate
        # at BREAK_AT so the board NEVER pauses or slows down when it shatters into outward shards.
        z_glide = 2.15 * t + 0.55 * t * t
        for m in self.moves:
            s = max(0.0, t - m["delay"])
            if m["bare"] and s <= 0.0:
                continue
            fu = max(0.0, min(1.0, (s - 0.14) / (DURATION - 0.22)))
            fade = 1.0 - fu * fu * (3.0 - 2.0 * fu)
            if fade <= 0.01:
                continue
            vx, vy, vz = m["vel"]
            z = m["at"][2] + (0.0 if m["bare"] else z_glide) + vz * s + 1.85 * s * s
            if z > CAM_D + 0.15:
                continue
            x, y = m["at"][0] + vx * s, m["at"][1] + vy * s - 0.65 * s * s
            # Only taper shard size during post-break flight (s > 0) so intact/outer shards glide
            # forward at 100% perspective zoom with zero velocity cancellation at t=0.
            k = max(0.26, 1.0 - 0.65 * min(1.0, s / 0.55))
            xf = rl.matrix_scale(*(v * k for v in m["size"]))
            xf = rl.matrix_multiply(xf, rl.matrix_rotate(rl.Vector3(*m["axis"]), m["start"] + m["spin"] * s))
            xf = rl.matrix_multiply(xf, rl.matrix_translate(x, y, z))
            self.prog.set_float("u_bare", m["bare"])
            self.prog.set_float("u_alpha", fade)
            self.prog.set_float("u_dim", self.dim)
            m["mesh"].draw(self.mat, xf)
        rl.rl_enable_backface_culling()
        rl.end_blend_mode()
        rl.end_mode_3d()
        if t < 0.16:
            # Scale fading post-break cracks in exact perspective lockstep with z_glide
            persp = CAM_D / max(0.35, CAM_D - z_glide)
            self.draw_cracks_masked(None, 1.0, max(0.0, (t - 0.008) / 0.11), accent=self.accent,
                                    alpha=1.0 - t / 0.16, scale=persp)

    def unload(self) -> None:
        for _c, m in self.meshes:
            m.unload()
        for m in self.chips:
            m.unload()
        if self.rt is not None:
            rl.unload_render_texture(self.rt)
            self.rt = None
        if self._crack_rt is not None:
            rl.unload_render_texture(self._crack_rt)
            self._crack_rt = None
        self.prog.unload()
