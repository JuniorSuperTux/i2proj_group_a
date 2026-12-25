"""The main menu's board: the real dual-plateau board floating over the battlefield, with one
oversized Xianqi piece per menu option. Pieces lift and glow on hover and slam down when chosen;
the slam sends a shockwave over the wood that makes the other pieces hop.

Purely presentational: scenes/main_menu.py decides what is hovered and chosen.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp
from ..game.pieces import Side
from . import layout
from .assets import _blend_separate
from .debris import DebrisSystem
from .environment import Env
from .environment import spec as env_spec
from .gl import render_to_texture
from .world import v3

GRAVITY = 26.0
HOVER_LIFT = 0.75
RISE, SLAM = 0.14, 0.26          # s: top of the wind-up, impact


@dataclass
class MenuPiece:
    key: str
    side: Side
    x: float
    z: float
    r: float                     # world radius
    accent: tuple                # 0..1 rgb
    uv: tuple = (0.0, 0.0)
    y: float = 0.0
    vy: float = 0.0
    lift: float = 0.0
    glow: float = 0.0
    tilt: list = field(default_factory=lambda: [0.0, 0.0])
    want: float = 0.0            # hover 0..1
    lean: tuple = (0.0, 0.0)     # where the cursor sits on the piece, -1..1
    wait: float = 0.0            # > 0: still in the air, before dropping in
    broken: bool = False
    slam_t: float = -1.0
    slam_from: float = 0.0

    @property
    def scale(self) -> float:
        return self.r / config.PIECE_RADIUS

    @property
    def height(self) -> float:
        return config.PIECE_HEIGHT * self.scale * 0.82


def draw_emblem(key: str, cx: float, cy: float, r: float, col, alpha: float, spin: float = 0.0) -> None:
    """Crisp geometric martial-arts emblem drawn inside each floating medallion."""
    c = (int(col[0]), int(col[1]), int(col[2]), int(max(0.0, min(1.0, alpha)) * 255))
    c_soft = (int(col[0]), int(col[1]), int(col[2]), int(max(0.0, min(1.0, alpha * 0.45)) * 255))
    th = max(1.8, r * 0.075)
    k = r * 0.46

    if key == "start":
        # Crossed twin blades inside hexagonal seal
        _C.DrawPolyLinesEx((cx, cy), 6, k * 1.12, 30.0 + spin, max(1.2, th * 0.55), c_soft)
        _C.DrawLineEx((cx - k * 0.72, cy + k * 0.72), (cx + k * 0.72, cy - k * 0.72), th, c)
        _C.DrawLineEx((cx - k * 0.72, cy - k * 0.72), (cx + k * 0.72, cy + k * 0.72), th, c)
        _C.DrawPoly((cx, cy), 4, k * 0.30, 0.0, c)
    elif key == "join":
        # Signal beacon core + dual concentric arcs
        _C.DrawCircleV((cx, cy), k * 0.24, c)
        _C.DrawRing((cx, cy), k * 0.52, k * 0.52 + th * 0.85, -52 + spin, 52 + spin, 20, c)
        _C.DrawRing((cx, cy), k * 0.52, k * 0.52 + th * 0.85, 128 + spin, 232 + spin, 20, c)
        _C.DrawRing((cx, cy), k * 0.88, k * 0.88 + th * 0.7, -42 - spin * 0.5, 42 - spin * 0.5, 20, c_soft)
        _C.DrawRing((cx, cy), k * 0.88, k * 0.88 + th * 0.7, 138 - spin * 0.5, 222 - spin * 0.5, 20, c_soft)
    elif key == "fighters":
        # Imperial warlord crest / shield helm
        pts = [
            (cx, cy - k * 0.95),
            (cx + k * 0.68, cy - k * 0.32),
            (cx + k * 0.48, cy + k * 0.58),
            (cx, cy + k * 0.95),
            (cx - k * 0.48, cy + k * 0.58),
            (cx - k * 0.68, cy - k * 0.32),
        ]
        for i in range(len(pts)):
            _C.DrawLineEx(pts[i], pts[(i + 1) % len(pts)], th, c)
        _C.DrawLineEx((cx, cy - k * 0.90), (cx, cy + k * 0.25), th * 0.85, c)
        _C.DrawLineEx((cx - k * 0.52, cy - k * 0.08), (cx, cy + k * 0.20), th * 0.85, c)
        _C.DrawLineEx((cx + k * 0.52, cy - k * 0.08), (cx, cy + k * 0.20), th * 0.85, c)
    elif key == "rules":
        # Xiangqi board scroll with river divider & dual piece pips
        w0, h0 = k * 1.45, k * 1.62
        rx, ry = cx - w0 * 0.5, cy - h0 * 0.5
        _C.DrawRectangleLinesEx((rx, ry, w0, h0), th * 0.85, c)
        _C.DrawLineEx((rx, cy), (rx + w0, cy), th * 0.75, c_soft)
        _C.DrawLineEx((cx - w0 * 0.17, ry), (cx - w0 * 0.17, ry + h0), max(1.0, th * 0.45), c_soft)
        _C.DrawLineEx((cx + w0 * 0.17, ry), (cx + w0 * 0.17, ry + h0), max(1.0, th * 0.45), c_soft)
        _C.DrawCircleV((cx, cy - h0 * 0.24), k * 0.20, c)
        _C.DrawRing((cx, cy + h0 * 0.24), k * 0.14, k * 0.24, 0, 360, 20, c)
    elif key == "settings":
        # Mechanical brass orrery ring
        _C.DrawRing((cx, cy), k * 0.64, k * 0.64 + th * 0.8, 0, 360, 36, c)
        _C.DrawCircleV((cx, cy), k * 0.26, c_soft)
        _C.DrawRing((cx, cy), k * 0.22, k * 0.30, 0, 360, 24, c)
        for j in range(6):
            ang = math.radians(j * 60.0 + spin)
            ca, sa = math.cos(ang), math.sin(ang)
            _C.DrawLineEx((cx + ca * k * 0.68, cy + sa * k * 0.68),
                          (cx + ca * k * 1.02, cy + sa * k * 1.02), th * 0.9, c)
    else:
        # Carved wooden gate / exit arch
        _C.DrawLineEx((cx - k * 0.85, cy - k * 0.55), (cx + k * 0.85, cy - k * 0.55), th * 1.05, c)
        _C.DrawLineEx((cx - k * 0.66, cy - k * 0.24), (cx + k * 0.66, cy - k * 0.24), th * 0.75, c_soft)
        _C.DrawLineEx((cx - k * 0.46, cy - k * 0.55), (cx - k * 0.46, cy + k * 0.72), th, c)
        _C.DrawLineEx((cx + k * 0.46, cy - k * 0.55), (cx + k * 0.46, cy + k * 0.72), th, c)
        _C.DrawLineEx((cx - k * 0.18, cy + k * 0.12), (cx + k * 0.18, cy + k * 0.48), th * 0.75, c_soft)
        _C.DrawLineEx((cx + k * 0.18, cy + k * 0.12), (cx - k * 0.18, cy + k * 0.48), th * 0.75, c_soft)


def emblem_material(assets, key: str, side: Side, accent):
    """Wood disc whose inlay is the option's emblem (baked once per option)."""
    cache = assets.__dict__.setdefault("_menu_emblems", {})
    if key not in cache:
        col = tuple(int(255 * c) for c in accent)

        def draw(w, h):
            _blend_separate()
            c = (w * 0.5, h * 0.5)
            _C.DrawRing(c, w * 0.385, w * 0.405, 0, 360, 128, (*col, 255))
            _C.DrawRing(c, w * 0.345, w * 0.355, 0, 360, 128, (*col, 200))
            for off, tint in ((w * 0.010, (10, 4, 4)), (0.0, col)):            # carved shadow, then inlay
                draw_emblem(key, c[0] + off * 0.8, c[1] + off, w * 0.60, tint, 1.0)
            rl.end_blend_mode()

        big = render_to_texture(2048, 2048, draw, mipmaps=False)

        def shrink(w, h):                      # 2x2 averaging: smooth edges when the camera dives in
            _blend_separate()
            rl.draw_texture_pro(big, rl.Rectangle(0, 0, 2048, 2048), rl.Rectangle(0, 0, w, h), rl.Vector2(0, 0), 0.0, rl.WHITE)
            rl.end_blend_mode()

        tex = assets._keep(render_to_texture(1024, 1024, shrink))
        rl.unload_texture(big)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        wood = "rosewood" if side is Side.RED else "ebony"
        cache[key] = assets._material(assets.wood, assets.wood_tex[wood], tex, assets.wood_nrm[wood])
    return cache[key]


class MenuBoard:
    def __init__(self, pieces: list[MenuPiece], env: Env, drop_in: bool = False) -> None:
        rng = random.Random(7)
        self.pieces = pieces
        self.time = rng.uniform(0.0, 10.0)
        self.rings: list[list] = []      # x, z, y, radius, colour, age, life
        self.puffs: list[list] = []      # pos, vel, size, age, life
        self.hops: list[list] = []       # delay, piece, speed
        self.debris = DebrisSystem(env)
        self.alpha: float = 1.0          # 1 -> 0 for smooth board & piece fade-out (e.g. LICENSES)
        for i, p in enumerate(pieces):
            p.uv = (rng.random(), rng.random())
            if drop_in:
                p.y, p.wait = 8.5, 0.30 + 0.10 * i

    # -- motion --------------------------------------------------------------
    def slam(self, p: MenuPiece) -> None:
        p.slam_t = 0.0
        p.slam_from = p.y + p.lift

    def reform(self, p: MenuPiece) -> None:
        """Sweep the splinters away and drop a fresh piece in."""
        self.debris.clear_residue()
        p.broken, p.slam_t, p.y, p.vy, p.lift, p.wait = False, -1.0, 9.0, 0.0, 0.0, 0.05

    def shatter(self, p: MenuPiece) -> None:
        p.broken = True
        n0 = len(self.debris.splinters)
        for i in range(3):
            a = i * math.tau / 3.0 + 0.4
            self.debris.shatter([p.x + math.cos(a) * p.r * 0.45, 0.05, p.z + math.sin(a) * p.r * 0.45],
                                (math.cos(a) * 1.3, 0.8, math.sin(a) * 1.3), p.side)
        for s in self.debris.splinters[n0:]:
            s.size = tuple(c * 1.55 for c in s.size)

    def shockwave(self, p: MenuPiece, power: float = 1.0) -> None:
        # just above the wave crests, or the sea cuts holes in the part that leaves the board
        self.rings.append([p.x, p.z, 0.17, 7.5 * power, p.accent, 0.0, 0.75])
        self.rings.append([p.x, p.z, 0.18, 4.2 * power, (1.0, 0.86, 0.58), 0.0, 0.50])
        if power >= 1.0:
            self.rings.append([p.x, p.z, None, 14.0, tuple(0.30 * c + 0.16 for c in p.accent), -0.10, 1.5])
            for q in self.pieces:
                if q is not p and not q.broken:
                    d = math.hypot(q.x - p.x, q.z - p.z)
                    self.hops.append([d / 26.0, q, 5.4 / (1.0 + 0.10 * d)])
        for i in range(18 if power >= 1.0 else 0):
            a = random.uniform(0.0, math.tau)
            sp = random.uniform(1.6, 4.2) * power
            self.puffs.append([[p.x + math.cos(a) * p.r, 0.12, p.z + math.sin(a) * p.r],
                               [math.cos(a) * sp, random.uniform(0.3, 1.1), math.sin(a) * sp],
                               random.uniform(0.35, 0.7) * p.r * 0.6, 0.0, random.uniform(0.45, 0.9)])

    def update(self, dt: float) -> bool:
        """Advance; True on the frame a chosen piece hits the board."""
        dt = min(dt, 1 / 30)
        self.time += dt
        hit = False
        for h in self.hops:
            h[0] -= dt
            if h[0] <= 0.0 and h[1].y <= 0.01:
                h[1].vy = h[2]
        self.hops = [h for h in self.hops if h[0] > 0.0]
        for p in self.pieces:
            if p.slam_t >= 0.0:
                was = p.slam_t
                p.slam_t += dt
                top = max(1.55, p.slam_from + 0.5)
                if p.slam_t < RISE:
                    u = p.slam_t / RISE
                    p.lift = p.slam_from + (top - p.slam_from) * (1.0 - (1.0 - u) ** 2)
                else:
                    u = min(1.0, (p.slam_t - RISE) / (SLAM - RISE))
                    p.lift = top * (1.0 - u * u)
                p.y = 0.0
                p.glow = damp(p.glow, 1.0, 20.0, dt) if p.slam_t < SLAM else damp(p.glow, 0.28, 7.0, dt)   # flares as it lands, then settles
                p.tilt = [damp(v, 0.0, 25.0, dt) for v in p.tilt]
                if was < SLAM <= p.slam_t:
                    self.shockwave(p)
                    hit = True
                continue
            if p.wait > 0.0:
                p.wait -= dt
                continue
            if p.y > 0.0 or p.vy > 0.0:
                p.vy -= GRAVITY * dt
                p.y += p.vy * dt
                if p.y <= 0.0:
                    if p.vy < -9.0:
                        self.shockwave(p, 0.45)
                    p.vy = -p.vy * 0.22 if p.vy < -3.0 else 0.0
                    p.y = 0.0
            p.lift = damp(p.lift, HOVER_LIFT * p.want, 13.0, dt)
            p.glow = damp(p.glow, p.want, 13.0, dt)
            p.tilt[0] = damp(p.tilt[0], p.lean[1] * 0.20 * p.want, 10.0, dt)
            p.tilt[1] = damp(p.tilt[1], -p.lean[0] * 0.20 * p.want, 10.0, dt)
        for r in self.rings:
            r[5] += dt
        self.rings = [r for r in self.rings if r[5] < r[6]]
        for q in self.puffs:
            q[3] += dt
            k = math.exp(-3.2 * dt)
            q[1] = [q[1][0] * k, q[1][1] * k, q[1][2] * k]
            q[0] = [a + b * dt for a, b in zip(q[0], q[1])]
        self.puffs = [q for q in self.puffs if q[3] < q[4]]
        self.debris.update(dt)
        return hit

    # -- transforms ------------------------------------------------------------
    def _float(self):
        """The whole board rides the swell."""
        t = self.time
        m = rl.matrix_translate(-layout.CENTER_X, 0.0, -layout.CENTER_Z)
        m = rl.matrix_multiply(m, rl.matrix_rotate_x(0.0075 * math.sin(t * 0.83)))
        m = rl.matrix_multiply(m, rl.matrix_rotate_z(0.0060 * math.sin(t * 0.61 + 1.0)))
        return rl.matrix_multiply(m, rl.matrix_translate(layout.CENTER_X, 0.05 + 0.05 * math.sin(t * 1.05), layout.CENTER_Z))

    def _piece(self, p: MenuPiece, base):
        s = p.scale
        m = rl.matrix_scale(s, s * 0.82, s)
        if p.lift > 0.01 and p.slam_t < 0.0:
            m = rl.matrix_multiply(m, rl.matrix_rotate_x(p.tilt[0] + 0.02 * math.sin(self.time * 2.1)))
            m = rl.matrix_multiply(m, rl.matrix_rotate_z(p.tilt[1] + 0.02 * math.sin(self.time * 1.7)))
        bob = 0.05 * math.sin(self.time * 2.4) * p.want
        m = rl.matrix_multiply(m, rl.matrix_translate(p.x, p.y + p.lift + bob, p.z))
        return rl.matrix_multiply(m, base)

    def _shown(self):
        return [p for p in self.pieces if not p.broken and p.wait <= 0.0]

    # -- layer -------------------------------------------------------------------
    def draw_depth(self, assets) -> None:
        if self.alpha < 0.12:
            return
        base = self._float()
        assets.red_plateau.draw(assets.depth_mat, base)
        assets.black_plateau.draw(assets.depth_mat, base)
        for p in self._shown():
            assets.piece_mesh.draw(assets.depth_mat, self._piece(p, base))
        self.debris.draw_depth(assets)

    def draw_opaque(self, assets) -> None:
        if self.alpha <= 0.005:
            assets.set_sdf_scene(discs=[], emitters=[])
            return
        emitters = []
        if getattr(assets, "ray_tracing", False) and self.alpha > 0.05:
            emitters = [((p.x, 0.10, p.z, p.r), (*p.accent, 1.3 * p.glow * self.alpha)) for p in self._shown() if p.glow > 0.03]
        assets.set_sdf_scene(discs=[], emitters=emitters)
        base = self._float()
        w = assets.wood
        fading = self.alpha < 0.995
        if fading:
            # Depth-only prepass ensures only the closest visible wood surface blends over the
            # live water/sky/lava backdrop (zero internal dark overlap or black void bleed).
            rl.rl_draw_render_batch_active()
            rl.rl_color_mask(False, False, False, False)
            assets.red_plateau.draw(assets.depth_mat, base)
            assets.black_plateau.draw(assets.depth_mat, base)
            for p in self._shown():
                assets.piece_mesh.draw(assets.depth_mat, self._piece(p, base))
            rl.rl_draw_render_batch_active()
            rl.rl_color_mask(True, True, True, True)
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            w.set_float("u_alpha", self.alpha)
        else:
            w.set_float("u_alpha", 1.0)
        w.set_float("u_overlayEmissive", 0.30)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        assets.red_plateau.draw(assets.plateau_mat[Side.RED], base)
        assets.black_plateau.draw(assets.plateau_mat[Side.BLACK], base)
        for p in self._shown():
            g = p.glow * (0.055 + 0.015 * math.sin(self.time * 5.0))
            w.set_float("u_overlayEmissive", 0.58 + 0.40 * p.glow)
            w.set_vec("u_emissive", tuple(c * g for c in p.accent))
            w.set_vec("u_uvOffset", p.uv)
            assets.piece_mesh.draw(emblem_material(assets, p.key, p.side, p.accent), self._piece(p, base))
        w.set_float("u_overlayEmissive", 0.55)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        w.set_float("u_alpha", 1.0)
        if fading:
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()
        self.debris.draw_opaque(assets)

    def draw_transparent(self, assets) -> None:
        if self.alpha <= 0.005:
            return
        base = self._float()
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        assets.decal.set_vec("u_color", (0.95, 0.80, 0.52))
        assets.decal.set_float("u_intensity", 0.85 * self.alpha)
        assets.river_quad.draw(assets.decal_mat, rl.matrix_identity())
        rl.end_blend_mode()

        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        mk = assets.marker
        for p in self._shown():
            if p.glow > 0.02:
                mk.set_int("u_style", 2)
                mk.set_vec("u_color", p.accent)
                mk.set_float("u_intensity", 0.62 * p.glow * self.alpha)
                s = p.r * 3.5
                t = rl.matrix_multiply(rl.matrix_scale(s, 1.0, s), rl.matrix_translate(p.x, 0.014, p.z))
                assets.quad.draw(assets.marker_mat, rl.matrix_multiply(t, base))
        rp = assets.ripple
        rp.set_int("u_style", 0)
        level = env_spec(assets.env).surface_y
        for x, z, y, radius, col, age, life in self.rings:
            if age <= 0.0:
                continue
            u = age / life
            rp.set_float("u_age", 1.0 - (1.0 - u) ** 2)
            rp.set_float("u_seed", 3.0)
            rp.set_vec("u_color", tuple(min(2.0, c * 1.7) for c in col))
            t = rl.matrix_multiply(rl.matrix_scale(radius * 2.0, 1.0, radius * 2.0),
                                   rl.matrix_translate(x, level + 0.12 if y is None else y, z))
            assets.quad.draw(assets.ripple_mat, t if y is None else rl.matrix_multiply(t, base))
        rl.end_blend_mode()

        if self.puffs and assets.camera is not None:
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            for pos, _vel, size, age, life in self.puffs:
                u = age / life
                rl.draw_billboard(assets.camera, assets.puff_tex, rl.Vector3(*pos), size * (0.7 + 1.3 * u),
                                  rl.Color(214, 186, 146, int(105 * (1.0 - u) ** 1.5)))
            rl.end_blend_mode()

    def unload(self) -> None:
        self.debris.unload()


class MenuCamera:
    """Looks down the board from Red's seat; `dive` 0..1 plunges it onto one piece."""

    FOVY = 34.0

    def __init__(self) -> None:
        self.t = 0.0
        self.shake = 0.0
        self.dive = 0.0
        self.goal = (layout.CENTER_X, 0.5, layout.CENTER_Z)      # top centre of the piece dived into
        self.goal_r = 1.0                                        # its radius
        self.pull = 0.0                                          # 1 = submenu camera, 0 = seated
        self.pull_from: tuple | None = None                      # (eye, look, fovy) inherited on BACK
        self.aspect = 1.78
        self.sway = [0.0, 0.0]
        self.cam = rl.Camera3D(v3(4, 12, 10), v3(4, 0, -4), v3(0, 1, 0), self.FOVY, rl.CAMERA_PERSPECTIVE)

    def start_pull_from(self, src_cam) -> None:
        """Start the return pull smoothly from the exact submenu camera pose."""
        self.pull = 1.0
        self.pull_from = (
            (float(src_cam.position.x), float(src_cam.position.y), float(src_cam.position.z)),
            (float(src_cam.target.x), float(src_cam.target.y), float(src_cam.target.z)),
            float(src_cam.fovy),
        )

    @property
    def position(self):
        p = self.cam.position
        return (p.x, p.y, p.z)

    def update(self, dt: float, mx: float = 0.0, my: float = 0.0) -> None:
        dt = min(dt, 0.05)
        self.t += dt
        self.shake = damp(self.shake, 0.0, 18.0, dt)
        self.sway[0] = damp(self.sway[0], mx, 2.6, dt)
        self.sway[1] = damp(self.sway[1], my, 2.6, dt)
        far = max(1.0, 1.50 / max(0.5, self.aspect))
        cx, cz = layout.CENTER_X, layout.CENTER_Z
        look = (cx + 0.12 * self.sway[0], 0.0, cz + 0.35)
        eye = (cx + 0.75 * self.sway[0] + 0.25 * math.sin(self.t * 0.31),
               12.3 * far + 0.35 * self.sway[1], cz + 1.95 + 13.2 * far)
        fovy = self.FOVY
        if self.pull > 0.001:
            # Pure exponential decay (exact 426415d9 buttery pull-back feel, zero whip or stall)
            k = self.pull
            if self.pull_from is not None:
                pe, pl, pf = self.pull_from
                eye = tuple(a + (b - a) * k for a, b in zip(eye, pe))
                look = tuple(a + (b - a) * k for a, b in zip(look, pl))
                fovy = fovy + (pf - fovy) * k
            else:
                eye = tuple(a + (b - a) * k for a, b in zip(eye, (cx, 4.5, cz + 2.5)))
                look = tuple(a + (b - a) * k for a, b in zip(look, (cx, 0.0, cz)))
        if self.dive > 0.0:
            # Unrushed C2 ease-in forward glide (up=(0,1,0) always, zero stutter). Breaks mid-motion
            # at dist ~13.1 with velocity matching OrbitCamera's continued forward glide (~13.1 -> ~9.6).
            d = max(0.0, min(1.0, self.dive))
            s = d * d * (1.5 - 0.5 * d)
            g = self.goal
            off = [a - b for a, b in zip(eye, g)]
            far_d = max(1e-4, math.sqrt(sum(v * v for v in off)))
            near_d = max(9.8, 2.15 * self.goal_r / math.tan(math.radians(self.FOVY * 0.5)))
            dist = far_d ** (1.0 - s) * near_d ** s
            base_pitch = math.asin(max(-0.98, min(0.98, off[1] / far_d)))
            base_yaw = math.atan2(off[0], off[2])
            goal_pitch = 1.08                                # natural steeper angle over the sea
            goal_yaw = base_yaw * 0.74                       # retains natural side angle toward clicked piece
            pitch = base_pitch + (goal_pitch - base_pitch) * s
            yaw = base_yaw + (goal_yaw - base_yaw) * s
            cp = math.cos(pitch)
            eye = (g[0] + dist * cp * math.sin(yaw),
                   g[1] + dist * math.sin(pitch),
                   g[2] + dist * cp * math.cos(yaw))
            cu = min(1.0, d / 0.684)
            c = cu * cu * (3.0 - 2.0 * cu)                   # smoothly centers clicked piece by BREAK_AT
            look = tuple(a + (b - a) * c for a, b in zip(look, g))
            fovy = fovy + 5.0 * s                            # smooth forward FOV opening into submenu
        shake = self.shake * (1.0 - min(1.0, self.dive * 2.5))
        sx = math.sin(self.t * 48.0) * shake
        sy = math.sin(self.t * 62.0 + 1.0) * shake
        self.cam.position = v3(eye[0] + sx, eye[1] + sy, eye[2])
        self.cam.target = v3(look[0] + sx * 0.4, look[1] + sy * 0.4, look[2])
        self.cam.up = v3(0.0, 1.0, 0.0)
        self.cam.fovy = fovy

    def ray_plane(self, mouse, y: float):
        ray = rl.get_screen_to_world_ray(mouse, self.cam)
        if abs(ray.direction.y) < 1e-5:
            return None
        t = (y - ray.position.y) / ray.direction.y
        if t < 0:
            return None
        return ray.position.x + ray.direction.x * t, ray.position.z + ray.direction.z * t
