"""3D diegetic battlefield chess clocks (SEA / SKY / LAVA).

Each battlefield renders a bespoke 3D clock anchored on the left flank of the
board and oriented cleanly toward the active viewer (`view_side`):

  * SEA  — Refined Wooden Shrine Lantern Sundial (rosewood + ebony wood PBR,
           gold inlay trim, glowing corner shrine lanterns, notched brass
           sundial ring, tilted recessed digital 7-segment displays).
  * SKY  — Celestial Armillary Orrery (three counter-rotating gilded brass
           armillary rings, orbiting sun/moon pearls, translucent celestial
           core, floating twilight-indigo digital tablets).
  * LAVA — Magma-Fissure Runic Dial (surface-embedded volcanic basalt dial
           blending into lava.fs with cooling/molten semi-circular rune arcs,
           forged obsidian anchor monoliths, and heat-branded digital faces).

All custom shaders and visual density respect the Graphics Settings tab
(`u_quality`, `u_rayTracing`, `u_hdrMode`, shadow maps, and `mote_ratio`).
"""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl

from .. import config
from ..core.tween import damp
from ..game.pieces import Side
from . import layout
from .environment import Env
from .gl import GpuMesh, MeshData, lathe

# Clock placement offset from board center along local viewer's left axis.
# Board spans x in [-0.75, 8.75], corner lanterns at x in {-1.02, 9.02}.
CLOCK_SIDE_OFFSET = 7.10       # Red: x = 4.0 - 7.10 = -3.10; Black: x = 4.0 + 7.10 = 11.10
BOARD_SHIFT_WHEN_TIMED = 1.25  # shifts camera target toward clock so board sits slightly right

RED_RGB = (1.00, 0.62, 0.22)   # matches config.RED_ACCENT (#FF9E38)
BLK_RGB = (0.00, 0.90, 1.00)   # matches config.CYAN_ACCENT (#00E5FF)
GOLD_RGB = (0.94, 0.75, 0.36)


def clock_anchor_xz(view_side: Side) -> tuple[float, float]:
    """World (x, z) center of the 3D clock on the viewer's left side of the board."""
    sign = -1.0 if view_side is Side.RED else 1.0
    return (layout.CENTER_X + sign * CLOCK_SIDE_OFFSET, layout.CENTER_Z)


def board_target_x(view_side: Side, clock_enabled: bool) -> float:
    """Camera target X: centered when timer is disabled, nudged toward left clock when enabled."""
    if not clock_enabled:
        return layout.CENTER_X
    sign = -1.0 if view_side is Side.RED else 1.0
    return layout.CENTER_X + sign * BOARD_SHIFT_WHEN_TIMED


def format_clock_digits(secs: float) -> tuple[tuple[float, float, float, float], int]:
    """Convert remaining seconds into (d0, d1, d2, d3) + sepMode for clock_display.fs.

    sepMode: 1 = MM:SS, 2 = _M:S.d (tenths display below 10 seconds).
    """
    s = max(0.0, float(secs))
    if s <= 0.0:
        return ((0.0, 0.0, 0.0, 0.0), 1)
    if s < 10.0:
        tenths_total = min(99, max(0, int(s * 10.0 + 1e-6)))
        s_int, tenths = divmod(tenths_total, 10)
        return ((-1.0, 0.0, float(s_int), float(tenths)), 2)
    total = int(math.ceil(s - 1e-4))
    mins, rem = divmod(total, 60)
    mins = min(99, mins)
    return ((float(mins // 10), float(mins % 10), float(rem // 10), float(rem % 10)), 1)


def clock_urgency(secs: float, active: bool) -> int:
    """Return urgency tier: 0=normal, 1=low(<=30s), 2=critical(<=10s), 3=flagged(0)."""
    if secs <= 0.0:
        return 3
    if active and secs <= 10.0:
        return 2
    if active and secs <= 30.0:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Procedural 3D Clock Mesh Builders (uploaded once per RenderAssets)
# ---------------------------------------------------------------------------
def _build_polygon_prism(sides: int, r_outer: float, y0: float, y1: float, bevel: float = 0.05) -> GpuMesh:
    """Chamfered regular prism with planar top UVs matching wood_pbr.fs."""
    d = MeshData()
    b = min(bevel, (y1 - y0) * 0.35, r_outer * 0.2)
    r_in = max(0.05, r_outer - b)
    yt = y1
    ys = y1 - b
    ang0 = math.pi / sides

    pts_top = []
    pts_mid = []
    pts_bot = []
    for i in range(sides):
        a = ang0 + 2.0 * math.pi * i / sides
        ca, sa = math.cos(a), math.sin(a)
        pts_top.append((r_in * ca, yt, r_in * sa))
        pts_mid.append((r_outer * ca, ys, r_outer * sa))
        pts_bot.append((r_outer * ca, y0, r_outer * sa))

    # Top cap (fan from center)
    c_top = d.vertex((0.0, yt, 0.0), (0.0, 1.0, 0.0), (0.5, 0.5))
    top_ids = [
        d.vertex(p, (0.0, 1.0, 0.0), (0.5 + 0.48 * p[0] / r_outer, 0.5 + 0.48 * p[2] / r_outer))
        for p in pts_top
    ]
    for i in range(sides):
        d.tri(c_top, top_ids[(i + 1) % sides], top_ids[i])

    # Bottom cap
    c_bot = d.vertex((0.0, y0, 0.0), (0.0, -1.0, 0.0), (0.5, 0.5))
    bot_ids = [d.vertex(p, (0.0, -1.0, 0.0), (0.5 + 0.48 * p[0] / r_outer, 0.5 + 0.48 * p[2] / r_outer)) for p in pts_bot]
    for i in range(sides):
        d.tri(c_bot, bot_ids[i], bot_ids[(i + 1) % sides])

    # Chamfers and side walls
    for i in range(sides):
        j = (i + 1) % sides
        a_mid = ang0 + 2.0 * math.pi * (i + 0.5) / sides
        nx, nz = math.cos(a_mid), math.sin(a_mid)
        s = math.sqrt(0.5)
        d.face([pts_top[i], pts_top[j], pts_mid[j], pts_mid[i]], (nx * s, s, nz * s),
               [(0.0, 0.0), (1.0, 0.0), (1.0, 0.12), (0.0, 0.12)])
        d.face([pts_mid[i], pts_mid[j], pts_bot[j], pts_bot[i]], (nx, 0.0, nz),
               [(0.0, 0.0), (1.0, 0.0), (1.0, 0.45), (0.0, 0.45)])
    return d.upload()


def _build_torus_ring(major_r: float, minor_r: float, seg_u: int = 48, seg_v: int = 12,
                      flatten_y: float = 1.0) -> GpuMesh:
    """Smooth sculpted torus band for gilded brass sundial & armillary rings."""
    d = MeshData()
    rows = []
    for i in range(seg_u + 1):
        u = 2.0 * math.pi * i / seg_u
        cu, su = math.cos(u), math.sin(u)
        ring = []
        for j in range(seg_v + 1):
            v = 2.0 * math.pi * j / seg_v
            cv, sv = math.cos(v), math.sin(v)
            rr = major_r + minor_r * cv
            px = rr * cu
            py = minor_r * sv * flatten_y
            pz = rr * su
            nx = cv * cu
            ny = sv / max(flatten_y, 0.2)
            nz = cv * su
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            ring.append(d.vertex((px, py, pz), (nx / nlen, ny / nlen, nz / nlen), (i / seg_u * 4.0, j / seg_v)))
        rows.append(ring)
    for i in range(seg_u):
        for j in range(seg_v):
            d.tri(rows[i][j], rows[i + 1][j], rows[i + 1][j + 1])
            d.tri(rows[i][j], rows[i + 1][j + 1], rows[i][j + 1])
    return d.upload()


def _build_shrine_roof(w: float = 1.08, depth: float = 0.58, height: float = 0.24) -> GpuMesh:
    """Curved miniature wooden shrine eave canopy with upturned corner eaves."""
    d = MeshData()
    hw, hd = w * 0.5, depth * 0.5
    rw, rd = hw * 0.62, hd * 0.22
    eave_lift = 0.055
    # Four eaves corners slightly upturned, central ridge along X
    c0 = (-hw, eave_lift, -hd)
    c1 = (hw, eave_lift, -hd)
    c2 = (hw, eave_lift, hd)
    c3 = (-hw, eave_lift, hd)
    r0 = (-rw, height, -rd)
    r1 = (rw, height, -rd)
    r2 = (rw, height, rd)
    r3 = (-rw, height, rd)
    # Underside flat base
    b0 = (-hw * 0.88, 0.0, -hd * 0.88)
    b1 = (hw * 0.88, 0.0, -hd * 0.88)
    b2 = (hw * 0.88, 0.0, hd * 0.88)
    b3 = (-hw * 0.88, 0.0, hd * 0.88)

    d.face([r0, r1, r2, r3], (0.0, 1.0, 0.0), [(0, 0), (1, 0), (1, 1), (0, 1)])
    d.face([c0, c1, r1, r0], (0.0, 0.6, -0.8), [(0, 0), (1, 0), (0.8, 1), (0.2, 1)])
    d.face([r3, r2, c2, c3], (0.0, 0.6, 0.8), [(0.2, 0), (0.8, 0), (1, 1), (0, 1)])
    d.face([c3, c0, r0, r3], (-0.8, 0.6, 0.0), [(0, 0), (1, 0), (0.8, 1), (0.2, 1)])
    d.face([r2, r1, c1, c2], (0.8, 0.6, 0.0), [(0.2, 0), (0.8, 0), (1, 1), (0, 1)])
    d.face([b0, b3, b2, b1], (0.0, -1.0, 0.0), [(0, 0), (0, 1), (1, 1), (1, 0)])
    # Soffit bevel
    d.face([c0, b0, b1, c1], (0.0, -0.7, -0.7), [(0, 0), (0, 0.2), (1, 0.2), (1, 0)])
    d.face([c2, b2, b3, c3], (0.0, -0.7, 0.7), [(0, 0), (0, 0.2), (1, 0.2), (1, 0)])
    d.face([c3, b3, b0, c0], (-0.7, -0.7, 0.0), [(0, 0), (0, 0.2), (1, 0.2), (1, 0)])
    d.face([c1, b1, b2, c2], (0.7, -0.7, 0.0), [(0, 0), (0, 0.2), (1, 0.2), (1, 0)])
    return d.upload()


def _build_monolith_tooth(r_bot: float = 0.22, r_top: float = 0.10, height: float = 0.44) -> GpuMesh:
    """Jagged 6-sided volcanic basalt anchor stone for the LAVA Magma-Fissure Dial."""
    d = MeshData()
    sides = 6
    bot, top = [], []
    for i in range(sides):
        a = 2.0 * math.pi * i / sides
        jit = 1.0 + 0.14 * math.sin(i * 2.3 + 0.5)
        bot.append((r_bot * jit * math.cos(a), 0.0, r_bot * jit * math.sin(a)))
        top.append((r_top * jit * math.cos(a + 0.18), height * (0.90 + 0.14 * math.cos(i * 1.9)),
                    r_top * jit * math.sin(a + 0.18)))
    ct = d.vertex((0.0, height * 1.06, 0.0), (0.0, 1.0, 0.0), (0.5, 0.5))
    t_ids = [d.vertex(p, (0.0, 1.0, 0.0), (0.5, 0.5)) for p in top]
    for i in range(sides):
        d.tri(ct, t_ids[(i + 1) % sides], t_ids[i])
    for i in range(sides):
        j = (i + 1) % sides
        a = 2.0 * math.pi * (i + 0.5) / sides
        d.face([top[i], top[j], bot[j], bot[i]], (math.cos(a), 0.25, math.sin(a)),
               [(0, 0), (1, 0), (1, 1), (0, 1)])
    return d.upload()


def _build_spire_finial(height: float = 0.55, radius: float = 0.09) -> GpuMesh:
    """Turned gilded celestial finial spire for the SKY Armillary Orrery."""
    pts = [
        (0.0, 0.0, 0.0, -1.0),
        (radius * 1.15, 0.04, 0.9, -0.3),
        (radius * 0.62, 0.14, 1.0, 0.0),
        (radius * 1.0, 0.24, 0.95, 0.25),
        (radius * 0.36, 0.38, 0.96, 0.28),
        (0.0, height, 0.0, 1.0),
    ]
    d = MeshData()
    lathe(d, pts, 18, "wrap", radius)
    return d.upload()


class ClockMeshes:
    """Shared procedural meshes for all three 3D battlefield clocks."""

    def __init__(self) -> None:
        # SEA: wooden octagonal raft base, rosewood upper deck, carved shrine canopy, sundial ring
        self.sea_raft = _build_polygon_prism(8, 1.62, -0.34, 0.02, bevel=0.06)
        self.sea_deck = _build_polygon_prism(8, 1.35, 0.02, 0.15, bevel=0.04)
        self.sea_trim_ring = _build_torus_ring(1.37, 0.038, seg_u=48, seg_v=10, flatten_y=0.75)
        self.sea_sundial_ring = _build_torus_ring(1.16, 0.028, seg_u=48, seg_v=8, flatten_y=0.6)
        self.sea_roof = _build_shrine_roof(w=0.98, depth=0.44, height=0.19)
        # SKY: 3 gilded armillary rings + finial spires
        self.sky_ring_outer = _build_torus_ring(1.58, 0.056, seg_u=56, seg_v=12, flatten_y=0.72)
        self.sky_ring_mid = _build_torus_ring(1.32, 0.046, seg_u=48, seg_v=12, flatten_y=0.75)
        self.sky_ring_inner = _build_torus_ring(1.04, 0.036, seg_u=44, seg_v=10, flatten_y=0.82)
        self.sky_spire = _build_spire_finial(height=0.56, radius=0.09)
        # LAVA: jagged volcanic basalt anchor monoliths
        self.lava_tooth = _build_monolith_tooth(r_bot=0.24, r_top=0.10, height=0.44)
        self._all = (
            self.sea_raft, self.sea_deck, self.sea_trim_ring, self.sea_sundial_ring, self.sea_roof,
            self.sky_ring_outer, self.sky_ring_mid, self.sky_ring_inner, self.sky_spire,
            self.lava_tooth,
        )

    def unload(self) -> None:
        for m in self._all:
            m.unload()


# ---------------------------------------------------------------------------
# Stateful Per-Match 3D Clock View
# ---------------------------------------------------------------------------
class BoardClockView:
    """Updates animation state and renders the active battlefield's 3D chess clock."""

    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.time = 0.0
        self.gear_phase = 0.0
        self.orrery_phase = 0.0
        self.red_active_blend = 1.0
        self.black_active_blend = 0.0
        self.top_secs = 300.0
        self.bot_secs = 300.0
        self.red_secs = 300.0
        self.black_secs = 300.0
        self.total_secs = 300.0
        self.active_side = Side.RED
        self.running = False
        self.view_side = Side.RED
        self.enabled = False
        self.anchor_xz = clock_anchor_xz(Side.RED)

    def update(self, dt: float, *, env: Env, enabled: bool, timer_minutes: int,
               red_secs: float, black_secs: float, active_side: Side,
               running: bool, view_side: Side) -> None:
        self.env = env
        self.enabled = bool(enabled and timer_minutes > 0)
        self.view_side = view_side
        self.anchor_xz = clock_anchor_xz(view_side)
        if not self.enabled:
            return
        self.time += dt
        self.total_secs = max(1.0, float(timer_minutes * 60))
        self.red_secs = max(0.0, float(red_secs))
        self.black_secs = max(0.0, float(black_secs))
        self.active_side = active_side
        self.running = bool(running)

        # Smooth active glow handoff between Red and Black
        r_goal = 1.0 if (active_side is Side.RED and self.red_secs > 0.0) else 0.0
        b_goal = 1.0 if (active_side is Side.BLACK and self.black_secs > 0.0) else 0.0
        self.red_active_blend = damp(self.red_active_blend, r_goal, 9.0, dt)
        self.black_active_blend = damp(self.black_active_blend, b_goal, 9.0, dt)

        # Sundial & armillary orbital motion: ticks smoothly when active, slows gracefully when paused
        act_secs = self.red_secs if active_side is Side.RED else self.black_secs
        urg = clock_urgency(act_secs, self.running)
        if self.running:
            gear_rate = 1.35 if urg >= 2 else (0.72 if urg == 1 else 0.36)
            orrery_rate = 1.15 if urg >= 2 else (0.68 if urg == 1 else 0.38)
            self.gear_phase += dt * gear_rate
            self.orrery_phase += dt * orrery_rate
        else:
            # Subtle ambient drift on SKY so the celestial orrery feels weightless even while paused
            if env is Env.SKY and urg < 3:
                self.orrery_phase += dt * 0.08

    # -- Helper transforms ----------------------------------------------------
    def _base_rot_y(self) -> float:
        return 0.0 if self.view_side is Side.RED else math.pi

    def _side_pair(self) -> list[dict]:
        """Return [top (far/opponent), bottom (near/local)] side descriptors."""
        if self.view_side is Side.RED:
            sides = (Side.BLACK, Side.RED)
        else:
            sides = (Side.RED, Side.BLACK)
        out = []
        for idx, s in enumerate(sides):
            secs = self.red_secs if s is Side.RED else self.black_secs
            act = self.red_active_blend if s is Side.RED else self.black_active_blend
            is_act = (s is self.active_side) and self.running
            out.append({
                "slot": idx,  # 0 = top (far), 1 = bottom (near)
                "side": s,
                "secs": secs,
                "frac": max(0.0, min(1.0, secs / self.total_secs)),
                "active": act,
                "urgency": clock_urgency(secs, is_act or (s is self.active_side and secs <= 0.0)),
                "rgb": RED_RGB if s is Side.RED else BLK_RGB,
                "sign": 1.0 if s is Side.RED else -1.0,
            })
        return out

    def _local_to_world(self, local_m, base_pos: tuple[float, float, float]):
        """Compose local transform -> viewer yaw orientation -> world translation."""
        ry = self._base_rot_y()
        m = local_m
        if abs(ry) > 1e-4:
            m = rl.matrix_multiply(m, rl.matrix_rotate_y(ry))
        return rl.matrix_multiply(m, rl.matrix_translate(*base_pos))

    def _set_metal(self, assets, base_col, emissive=(0.0, 0.0, 0.0), metallic=0.82, roughness=0.28, alpha=1.0) -> None:
        p = assets.clock_metal
        p.set_vec("u_baseColor", base_col)
        p.set_vec("u_emissiveColor", emissive)
        p.set_float("u_metallic", metallic)
        p.set_float("u_roughness", roughness)
        p.set_float("u_alpha", alpha)

    def _draw_display_panel(self, assets, xform, info: dict, style: int, fade: float,
                            rain_str: float = 0.0, lightning: float = 0.0) -> None:
        prog = assets.clock_display
        digs, sep = format_clock_digits(info["secs"])
        prog.set_vec("u_digits", digs)
        prog.set_int("u_sepMode", sep)
        prog.set_float("u_frac", info["frac"])
        prog.set_float("u_active", info["active"])
        prog.set_int("u_urgency", info["urgency"])
        prog.set_int("u_style", style)
        prog.set_vec("u_teamColor", info["rgb"])
        prog.set_float("u_sideSign", info["sign"])
        prog.set_float("u_alpha", fade)
        prog.set_float("u_rainStrength", rain_str)
        prog.set_float("u_lightning", lightning)
        assets.quad.draw(assets.clock_display_mat, xform)

    # -- Uniform setup per frame ----------------------------------------------
    def prepare_shaders(self, assets, view_pos, t: float, q_tier: int, hdr_flag: int,
                        rain_str: float, lightning: float) -> None:
        if not self.enabled or not hasattr(assets, "clock_metal"):
            return
        rt_flag = 1 if getattr(assets, "ray_tracing", True) else 0
        light = assets.light
        for prog in (assets.clock_metal, assets.clock_lava_dial):
            if prog is not None and prog.valid:
                light.apply(prog)
                prog.set_vec("u_viewPos", view_pos)
                prog.set_float("u_time", t)
                prog.set_int("u_quality", q_tier)
                prog.set_int("u_rayTracing", rt_flag)
                prog.set_int("u_hdrMode", hdr_flag)
        if assets.clock_metal.valid:
            assets.clock_metal.set_float("u_rainStrength", rain_str)
            assets.clock_metal.set_float("u_lightning", lightning)
        if assets.clock_display.valid:
            assets.clock_display.set_vec("u_viewPos", view_pos)
            assets.clock_display.set_float("u_time", t)
            assets.clock_display.set_int("u_quality", q_tier)
            assets.clock_display.set_int("u_rayTracing", rt_flag)
            assets.clock_display.set_int("u_hdrMode", hdr_flag)

    # -- Shadow depth pass ----------------------------------------------------
    def draw_depth(self, assets, fade: float = 1.0) -> None:
        if not self.enabled or fade <= 0.02 or not hasattr(assets, "clock_meshes"):
            return
        cm = assets.clock_meshes
        cx, cz = self.anchor_xz
        y_drop = -(1.0 - fade) * 4.5

        if self.env is Env.SEA:
            bob = -0.02 + 0.022 * math.sin(self.time * 1.55) + y_drop
            base = (cx, bob, cz)
            cm.sea_raft.draw(assets.depth_mat, self._local_to_world(rl.matrix_identity(), base))
            cm.sea_deck.draw(assets.depth_mat, self._local_to_world(rl.matrix_identity(), base))
            for z_off in (-1.12, 1.12):
                for x_off in (-0.38, 0.38):
                    pm = rl.matrix_multiply(rl.matrix_scale(0.072, 0.56, 0.072), rl.matrix_translate(x_off, 0.41, z_off))
                    assets.box.draw(assets.depth_mat, self._local_to_world(pm, base))
                rm = rl.matrix_translate(0.0, 0.67, z_off)
                cm.sea_roof.draw(assets.depth_mat, self._local_to_world(rm, base))
            for z_off in (-0.42, 0.42):
                lm = rl.matrix_multiply(rl.matrix_scale(1.56, 0.14, 0.72), rl.matrix_rotate_x(0.46))
                lm = rl.matrix_multiply(lm, rl.matrix_translate(0.0, 0.28, z_off))
                assets.box.draw(assets.depth_mat, self._local_to_world(lm, base))

        elif self.env is Env.SKY:
            hover_y = 0.34 + 0.07 * math.sin(self.time * 1.25) + y_drop
            base = (cx, hover_y, cz)
            m1 = rl.matrix_multiply(rl.matrix_rotate_x(0.24), rl.matrix_rotate_y(self.orrery_phase * 0.55))
            m1 = rl.matrix_multiply(m1, rl.matrix_translate(0.0, -0.18, 0.0))
            cm.sky_ring_outer.draw(assets.depth_mat, self._local_to_world(m1, base))
            m2 = rl.matrix_multiply(rl.matrix_rotate_z(0.28), rl.matrix_rotate_y(-self.orrery_phase * 0.88))
            m2 = rl.matrix_multiply(m2, rl.matrix_translate(0.0, -0.24, 0.0))
            cm.sky_ring_mid.draw(assets.depth_mat, self._local_to_world(m2, base))
            for idx, z_off in enumerate((-0.46, 0.46)):
                tm = rl.matrix_multiply(rl.matrix_scale(1.50, 0.09, 0.68), rl.matrix_rotate_x(0.50))
                tm = rl.matrix_multiply(tm, rl.matrix_translate(0.0, 0.28, z_off))
                assets.box.draw(assets.depth_mat, self._local_to_world(tm, base))

        else:  # LAVA
            base = (cx, -0.34 + y_drop, cz)
            for ax, az in ((-1.26, -1.14), (1.26, -1.14), (-1.26, 1.14), (1.26, 1.14)):
                cm.lava_tooth.draw(assets.depth_mat, self._local_to_world(rl.matrix_translate(ax, -0.02, az), base))
            for z_off in (-0.48, 0.48):
                bm = rl.matrix_multiply(rl.matrix_scale(1.46, 0.11, 0.65), rl.matrix_rotate_x(0.44))
                bm = rl.matrix_multiply(bm, rl.matrix_translate(0.0, 0.22, z_off))
                assets.box.draw(assets.depth_mat, self._local_to_world(bm, base))

    # -- Opaque 3D pass -------------------------------------------------------
    def draw_opaque(self, assets, fade: float = 1.0) -> None:
        if not self.enabled or fade <= 0.02 or not hasattr(assets, "clock_meshes"):
            return
        if self.env is Env.SEA:
            self._draw_sea_opaque(assets, fade)
        elif self.env is Env.SKY:
            self._draw_sky_opaque(assets, fade)
        else:
            self._draw_lava_opaque(assets, fade)

    # -- Transparent / emissive / halo pass (drawn AFTER water/lava surface) --
    def draw_transparent(self, assets, camera, fade: float = 1.0,
                         rain_str: float = 0.0, lightning: float = 0.0,
                         mote_ratio: float = 1.0) -> None:
        if not self.enabled or fade <= 0.02 or not hasattr(assets, "clock_meshes"):
            return
        if self.env is Env.SEA:
            self._draw_sea_transparent(assets, camera, fade, rain_str, lightning, mote_ratio)
        elif self.env is Env.SKY:
            self._draw_sky_transparent(assets, camera, fade, mote_ratio)
        else:
            self._draw_lava_transparent(assets, camera, fade, mote_ratio)

    # =========================================================================
    # 1. SEA — Refined Wooden Shrine Lantern Sundial
    # =========================================================================
    def _draw_sea_opaque(self, assets, fade: float) -> None:
        cm = assets.clock_meshes
        cx, cz = self.anchor_xz
        bob = -0.02 + 0.022 * math.sin(self.time * 1.55) - (1.0 - fade) * 4.5
        base = (cx, bob, cz)
        pair = self._side_pair()

        # Save wood shader tweaks & render wooden raft + rosewood deck + carved shrine frame
        assets.wood.set_float("u_alpha", fade)
        assets.wood.set_vec("u_uvScale", (1.6, 1.6))
        assets.wood.set_vec("u_uvOffset", (0.0, 0.0))
        assets.wood.set_float("u_overlayEmissive", 0.0)
        assets.wood.set_vec("u_emissive", (0.0, 0.0, 0.0))

        # Outer dark ebony floating raft + raised rosewood upper deck (matches board wood PBR!)
        ebony_mat = assets.debris_mat[Side.BLACK]
        rose_mat = assets.debris_mat[Side.RED]

        assets.wood.set_vec("u_tintColor", (0.94, 0.90, 0.88))
        cm.sea_raft.draw(ebony_mat, self._local_to_world(rl.matrix_identity(), base))

        assets.wood.set_vec("u_tintColor", (1.04, 0.94, 0.86))
        cm.sea_deck.draw(rose_mat, self._local_to_world(rl.matrix_identity(), base))

        # Twin carved wooden shrine lantern arches on far (-Z) and near (+Z) ends of the raft
        for idx, info in enumerate(pair):
            z_off = -1.12 if idx == 0 else 1.12
            is_red = info["side"] is Side.RED
            post_mat = rose_mat if is_red else ebony_mat
            assets.wood.set_vec("u_tintColor", (1.02, 0.92, 0.86) if is_red else (0.94, 0.92, 0.96))
            # Two corner wooden posts + crossbeam + sleek curved shrine eave canopy (never occludes displays)
            for x_off in (-0.38, 0.38):
                pm = rl.matrix_multiply(rl.matrix_scale(0.072, 0.56, 0.072), rl.matrix_translate(x_off, 0.41, z_off))
                assets.box.draw(post_mat, self._local_to_world(pm, base))
            beam = rl.matrix_multiply(rl.matrix_scale(0.88, 0.068, 0.088), rl.matrix_translate(0.0, 0.64, z_off))
            assets.box.draw(post_mat, self._local_to_world(beam, base))
            cm.sea_roof.draw(ebony_mat if is_red else rose_mat,
                             self._local_to_world(rl.matrix_translate(0.0, 0.67, z_off), base))

        # Twin angled carved wooden clock lecterns holding the digital displays
        for idx, info in enumerate(pair):
            z_off = -0.42 if idx == 0 else 0.42
            is_red = info["side"] is Side.RED
            lift = 0.038 * info["active"]
            lect_mat = rose_mat if is_red else ebony_mat
            assets.wood.set_vec("u_tintColor", (1.08, 0.94, 0.86) if is_red else (0.98, 0.96, 1.02))
            # Stepped carved wooden base wedge + angled wooden frame
            ped = rl.matrix_multiply(rl.matrix_scale(1.46, 0.12, 0.62), rl.matrix_translate(0.0, 0.19 + lift * 0.5, z_off))
            assets.box.draw(lect_mat, self._local_to_world(ped, base))
            tilt = 0.46
            box_m = rl.matrix_multiply(rl.matrix_scale(1.56, 0.14, 0.72), rl.matrix_rotate_x(tilt))
            box_m = rl.matrix_multiply(box_m, rl.matrix_translate(0.0, 0.29 + lift, z_off))
            assets.box.draw(lect_mat, self._local_to_world(box_m, base))

        assets.wood.set_vec("u_tintColor", (1.0, 1.0, 1.0))
        assets.wood.set_vec("u_uvScale", (1.0, 1.0))
        assets.wood.set_float("u_alpha", 1.0)

        # Gilded brass trim, sundial rotating ring, roof ridge finials & shrine lantern cores
        self._set_metal(assets, (0.86, 0.67, 0.34), emissive=(0.06, 0.04, 0.01), metallic=0.88, roughness=0.26, alpha=fade)
        cm.sea_trim_ring.draw(assets.clock_metal_mat, self._local_to_world(rl.matrix_translate(0.0, 0.15, 0.0), base))

        # Rotating sundial compass ring inlaid on the upper wooden deck
        dial_m = rl.matrix_multiply(rl.matrix_rotate_y(self.gear_phase), rl.matrix_translate(0.0, 0.165, 0.0))
        cm.sea_sundial_ring.draw(assets.clock_metal_mat, self._local_to_world(dial_m, base))

        # Brass sundial ticks & lantern finial caps + warm glowing lantern paper cores
        for idx, info in enumerate(pair):
            z_off = -1.12 if idx == 0 else 1.12
            act = info["active"]
            urg = info["urgency"]
            # Brass roof crest bar
            self._set_metal(assets, (0.88, 0.69, 0.35), emissive=(0.05, 0.035, 0.01), metallic=0.88, roughness=0.24, alpha=fade)
            crest = rl.matrix_multiply(rl.matrix_scale(0.62, 0.042, 0.055), rl.matrix_translate(0.0, 0.87, z_off))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(crest, base))

            # Glowing shrine lantern chamber hanging under the wooden eave
            swing = math.sin(self.time * (12.0 if urg >= 2 else 2.2) + idx * 1.7) * (0.045 if urg >= 2 else 0.012)
            l_col = (1.0, 0.24, 0.22) if urg >= 2 else (1.0, 0.84, 0.44) if info["side"] is Side.RED else (0.36, 0.92, 1.0)
            em_gain = (0.35 + 1.45 * act) * (1.25 if urg >= 2 else 1.0)
            self._set_metal(
                assets,
                (0.98, 0.92, 0.78),
                emissive=(l_col[0] * em_gain, l_col[1] * em_gain, l_col[2] * em_gain),
                metallic=0.05, roughness=0.55, alpha=fade,
            )
            lan = rl.matrix_multiply(rl.matrix_scale(0.17, 0.22, 0.17), rl.matrix_translate(swing, 0.49, z_off))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(lan, base))

            # Thin gold brass bezel frame aligned along the tilted wooden lectern face
            z_lect = -0.42 if idx == 0 else 0.42
            lift = 0.038 * act
            tilt = 0.46
            f_off = 0.072
            self._set_metal(
                assets, (0.90, 0.72, 0.36),
                emissive=(info["rgb"][0] * 0.22 * act, info["rgb"][1] * 0.22 * act, info["rgb"][2] * 0.22 * act),
                metallic=0.90, roughness=0.22, alpha=fade,
            )
            frame_m = rl.matrix_multiply(rl.matrix_scale(1.48, 0.024, 0.65), rl.matrix_rotate_x(tilt))
            frame_m = rl.matrix_multiply(frame_m, rl.matrix_translate(0.0, 0.29 + lift + f_off * math.cos(tilt),
                                                                      z_lect + f_off * math.sin(tilt)))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(frame_m, base))

    def _draw_sea_transparent(self, assets, camera, fade: float,
                              rain_str: float, lightning: float, mote_ratio: float) -> None:
        cx, cz = self.anchor_xz
        bob = -0.02 + 0.022 * math.sin(self.time * 1.55) - (1.0 - fade) * 4.5
        base = (cx, bob, cz)
        pair = self._side_pair()

        # Concentric glowing water ripple rings around the floating wooden shrine raft
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        assets.ripple.set_vec("u_color", (0.58, 0.88, 1.00))
        for i in range(2):
            ph = (self.time * 0.38 + i * 0.5) % 1.0
            rad = 3.45 + ph * 1.40
            assets.ripple.set_float("u_age", ph)
            assets.ripple.set_float("u_alpha", (1.0 - ph) * 0.30 * fade)
            rm = rl.matrix_multiply(rl.matrix_scale(rad, 1.0, rad), rl.matrix_translate(cx, config.WATER_LEVEL + 0.025, cz))
            assets.quad.draw(assets.ripple_mat, rm)

        # Twin recessed digital 7-segment glass displays mounted on the angled wooden lecterns
        for idx, info in enumerate(pair):
            z_lect = -0.42 if idx == 0 else 0.42
            lift = 0.038 * info["active"]
            tilt = 0.46
            n_off = 0.092
            qm = rl.matrix_multiply(rl.matrix_scale(1.40, 1.0, 0.59), rl.matrix_rotate_x(tilt))
            qm = rl.matrix_multiply(qm, rl.matrix_translate(0.0, 0.29 + lift + n_off * math.cos(tilt),
                                                            z_lect + n_off * math.sin(tilt)))
            self._draw_display_panel(assets, self._local_to_world(qm, base), info, style=0, fade=fade,
                                     rain_str=rain_str, lightning=lightning)
        rl.end_blend_mode()

        # Soft additive shrine lantern halos matching the SEA chessboard corner lanterns
        if getattr(assets, "puff_tex", None) is not None and mote_ratio > 0.15:
            rl.rl_draw_render_batch_active()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            ry = self._base_rot_y()
            cos_r, sin_r = math.cos(ry), math.sin(ry)
            for idx, info in enumerate(pair):
                z_local = -1.12 if idx == 0 else 1.12
                wx = cx + z_local * sin_r
                wz = cz + z_local * cos_r
                wy = bob + 0.49
                act = info["active"]
                urg = info["urgency"]
                rgb = (255, 86, 72) if urg >= 2 else (255, 214, 118) if info["side"] is Side.RED else (110, 232, 255)
                halo_a = int(min(210, (55 + 120 * act) * fade * (0.65 + 0.35 * mote_ratio)))
                halo_sz = 0.72 + 0.48 * act
                rl.draw_billboard(camera, assets.puff_tex, rl.Vector3(wx, wy, wz), halo_sz,
                                  rl.Color(rgb[0], rgb[1], rgb[2], halo_a))
            rl.end_blend_mode()

    # =========================================================================
    # 2. SKY — Celestial Armillary Orrery
    # =========================================================================
    def _draw_sky_opaque(self, assets, fade: float) -> None:
        cm = assets.clock_meshes
        cx, cz = self.anchor_xz
        hover_y = 0.34 + 0.07 * math.sin(self.time * 1.25) - (1.0 - fade) * 4.5
        base = (cx, hover_y, cz)
        pair = self._side_pair()
        ph = self.orrery_phase

        # Three counter-rotating gilded celestial brass armillary rings cradling the floating tablets below
        brass = (0.95, 0.80, 0.46)
        brass_em = (0.14, 0.10, 0.04)
        self._set_metal(assets, brass, emissive=brass_em, metallic=0.92, roughness=0.20, alpha=fade)
        m1 = rl.matrix_multiply(rl.matrix_rotate_x(0.22 + 0.06 * math.sin(self.time * 0.7)),
                                rl.matrix_rotate_y(ph * 0.55))
        m1 = rl.matrix_multiply(m1, rl.matrix_translate(0.0, -0.18, 0.0))
        cm.sky_ring_outer.draw(assets.clock_metal_mat, self._local_to_world(m1, base))

        self._set_metal(assets, (0.98, 0.88, 0.68), emissive=(0.18, 0.13, 0.07), metallic=0.88, roughness=0.18, alpha=fade)
        m2 = rl.matrix_multiply(rl.matrix_rotate_z(0.26), rl.matrix_rotate_y(-ph * 0.88 + 0.9))
        m2 = rl.matrix_multiply(m2, rl.matrix_rotate_x(0.16))
        m2 = rl.matrix_multiply(m2, rl.matrix_translate(0.0, -0.26, 0.0))
        cm.sky_ring_mid.draw(assets.clock_metal_mat, self._local_to_world(m2, base))

        self._set_metal(assets, (0.92, 0.76, 0.52), emissive=(0.12, 0.09, 0.05), metallic=0.90, roughness=0.22, alpha=fade)
        m3 = rl.matrix_multiply(rl.matrix_rotate_x(0.32), rl.matrix_rotate_y(ph * 1.25 + 1.8))
        m3 = rl.matrix_multiply(m3, rl.matrix_translate(0.0, -0.34, 0.0))
        cm.sky_ring_inner.draw(assets.clock_metal_mat, self._local_to_world(m3, base))

        # Gilded celestial compass spires pointing radially outward at left/right cardinal poles + nadir spire
        self._set_metal(assets, brass, emissive=(0.16, 0.11, 0.05), metallic=0.94, roughness=0.18, alpha=fade)
        sp_left = rl.matrix_multiply(rl.matrix_rotate_z(math.pi * 0.5), rl.matrix_translate(-1.56, -0.18, 0.0))
        cm.sky_spire.draw(assets.clock_metal_mat, self._local_to_world(sp_left, base))
        sp_right = rl.matrix_multiply(rl.matrix_rotate_z(-math.pi * 0.5), rl.matrix_translate(1.56, -0.18, 0.0))
        cm.sky_spire.draw(assets.clock_metal_mat, self._local_to_world(sp_right, base))
        sp_bot = rl.matrix_multiply(rl.matrix_rotate_x(math.pi), rl.matrix_translate(0.0, -0.58, 0.0))
        cm.sky_spire.draw(assets.clock_metal_mat, self._local_to_world(sp_bot, base))

        # Orbiting Sun (Red) and Moon (Black) celestial pearls along the outer meridian
        for idx, info in enumerate(pair):
            ang = ph * 0.85 + (0.0 if idx == 0 else math.pi)
            ox = math.cos(ang) * 1.58
            oz = math.sin(ang) * 1.58
            oy = -0.18 + math.sin(ang) * 0.34
            act = info["active"]
            r_col = info["rgb"]
            self._set_metal(
                assets,
                (1.0, 0.96, 0.88),
                emissive=(r_col[0] * (0.45 + 1.15 * act), r_col[1] * (0.45 + 1.15 * act), r_col[2] * (0.45 + 1.15 * act)),
                metallic=0.35, roughness=0.14, alpha=fade,
            )
            pm = rl.matrix_multiply(rl.matrix_scale(0.15 + 0.04 * act, 0.15 + 0.04 * act, 0.15 + 0.04 * act),
                                    rl.matrix_translate(ox, oy, oz))
            assets.sphere.draw(assets.clock_metal_mat, self._local_to_world(pm, base))

        # Dual suspended twilight-indigo celestial tablet frames rimmed in gilded brass (unobstructed above rings)
        for idx, info in enumerate(pair):
            z_off = -0.46 if idx == 0 else 0.46
            act = info["active"]
            lift = 0.09 * act + 0.025 * math.sin(self.time * 1.8 + idx * 1.9)
            tilt = 0.50
            # Dark celestial slate backing
            self._set_metal(assets, (0.14, 0.12, 0.24), emissive=(0.04, 0.03, 0.08),
                            metallic=0.42, roughness=0.32, alpha=fade)
            bk = rl.matrix_multiply(rl.matrix_scale(1.50, 0.08, 0.68), rl.matrix_rotate_x(tilt))
            bk = rl.matrix_multiply(bk, rl.matrix_translate(0.0, 0.28 + lift, z_off))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(bk, base))
            # Gilded brass outer bezel trim
            self._set_metal(
                assets, (0.98, 0.85, 0.54),
                emissive=(0.24 * act + 0.06, 0.18 * act + 0.04, 0.09 * act + 0.02),
                metallic=0.94, roughness=0.18, alpha=fade,
            )
            bz = rl.matrix_multiply(rl.matrix_scale(1.56, 0.035, 0.73), rl.matrix_rotate_x(tilt))
            bz = rl.matrix_multiply(bz, rl.matrix_translate(0.0, 0.28 + lift - 0.015, z_off))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(bz, base))

    def _draw_sky_transparent(self, assets, camera, fade: float, mote_ratio: float) -> None:
        cx, cz = self.anchor_xz
        hover_y = 0.34 + 0.07 * math.sin(self.time * 1.25) - (1.0 - fade) * 4.5
        base = (cx, hover_y, cz)
        pair = self._side_pair()

        rl.begin_blend_mode(rl.BLEND_ALPHA)
        # Translucent luminous celestial heart orb nestled inside the armillary rings beneath the tablets
        if getattr(assets, "glow_trans", None) is not None and assets.glow_trans.valid:
            gt = assets.glow_trans
            gt.set_vec("u_viewPos", assets.cam_view_pos)
            gt.set_float("u_time", self.time)
            gt.set_float("u_pulseSpeed", 2.2)
            gt.set_float("u_rimPower", 2.1)
            gt.set_vec("u_emissiveFactor", (1.35, 1.08, 0.72))
            gt.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
            core_m = rl.matrix_multiply(rl.matrix_scale(0.32, 0.32, 0.32), rl.matrix_translate(0.0, -0.26, 0.0))
            assets.sphere.draw(assets.clock_glow_mat, self._local_to_world(core_m, base))

        # Dual floating celestial digital faces
        for idx, info in enumerate(pair):
            z_off = -0.46 if idx == 0 else 0.46
            lift = 0.09 * info["active"] + 0.025 * math.sin(self.time * 1.8 + idx * 1.9)
            tilt = 0.50
            n_off = 0.056
            qm = rl.matrix_multiply(rl.matrix_scale(1.42, 1.0, 0.60), rl.matrix_rotate_x(tilt))
            qm = rl.matrix_multiply(qm, rl.matrix_translate(0.0, 0.28 + lift + n_off * math.cos(tilt),
                                                            z_off + n_off * math.sin(tilt)))
            self._draw_display_panel(assets, self._local_to_world(qm, base), info, style=1, fade=fade)
        rl.end_blend_mode()

        # Soft pastel starlight halos on central celestial heart & orbiting pearls
        if getattr(assets, "puff_tex", None) is not None and mote_ratio > 0.15:
            rl.rl_draw_render_batch_active()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            core_a = int(min(180, 96 * fade * (0.6 + 0.4 * mote_ratio)))
            rl.draw_billboard(camera, assets.puff_tex, rl.Vector3(cx, hover_y - 0.26, cz), 1.32,
                              rl.Color(255, 236, 198, core_a))
            ry = self._base_rot_y()
            cos_r, sin_r = math.cos(ry), math.sin(ry)
            ph = self.orrery_phase
            for idx, info in enumerate(pair):
                ang = ph * 0.85 + (0.0 if idx == 0 else math.pi)
                lx = math.cos(ang) * 1.58
                lz = math.sin(ang) * 1.58
                ly = -0.18 + math.sin(ang) * 0.34
                wx = cx + lx * cos_r + lz * sin_r
                wz = cz - lx * sin_r + lz * cos_r
                act = info["active"]
                rgb = (255, 198, 118) if info["side"] is Side.RED else (142, 232, 255)
                ha = int(min(195, (48 + 115 * act) * fade * (0.6 + 0.4 * mote_ratio)))
                rl.draw_billboard(camera, assets.puff_tex, rl.Vector3(wx, hover_y + ly, wz), 0.58 + 0.42 * act,
                                  rl.Color(rgb[0], rgb[1], rgb[2], ha))
            rl.end_blend_mode()

    # =========================================================================
    # 3. LAVA — Magma-Fissure Runic Dial
    # =========================================================================
    def _draw_lava_opaque(self, assets, fade: float) -> None:
        cm = assets.clock_meshes
        cx, cz = self.anchor_xz
        base_y = -0.34 - (1.0 - fade) * 4.5
        base = (cx, base_y, cz)
        pair = self._side_pair()

        # 4 jagged volcanic basalt anchor monoliths rising around the dial's outer perimeter
        for idx, (ax, az) in enumerate(((-1.26, -1.14), (1.26, -1.14), (-1.26, 1.14), (1.26, 1.14))):
            is_top = az < 0.0
            info = pair[0] if is_top else pair[1]
            act = info["active"]
            self._set_metal(
                assets,
                (0.11, 0.075, 0.07),
                emissive=(0.24 * act + 0.05, 0.06 * act + 0.015, 0.01),
                metallic=0.32, roughness=0.72, alpha=fade,
            )
            rot = rl.matrix_rotate_y(idx * 1.15)
            tm = rl.matrix_multiply(rot, rl.matrix_translate(ax, -0.02, az))
            cm.lava_tooth.draw(assets.clock_metal_mat, self._local_to_world(tm, base))

        # Twin low charred-obsidian display slabs emerging from the upper & lower dial eyes
        for idx, info in enumerate(pair):
            z_off = -0.48 if idx == 0 else 0.48
            act = info["active"]
            urg = info["urgency"]
            tilt = 0.44
            tremor = math.sin(self.time * 24.0 + idx) * 0.012 if urg >= 2 else 0.0
            em = (0.36 * act + 0.05, 0.11 * act + 0.01, 0.015) if urg < 2 else (0.75, 0.14, 0.04)
            self._set_metal(assets, (0.09, 0.055, 0.05), emissive=em, metallic=0.45, roughness=0.62, alpha=fade)
            bm = rl.matrix_multiply(rl.matrix_scale(1.46, 0.11, 0.65), rl.matrix_rotate_x(tilt))
            bm = rl.matrix_multiply(bm, rl.matrix_translate(tremor, 0.22 + 0.025 * act, z_off))
            assets.box.draw(assets.clock_metal_mat, self._local_to_world(bm, base))

    def _draw_lava_transparent(self, assets, camera, fade: float, mote_ratio: float) -> None:
        cx, cz = self.anchor_xz
        base_y = -0.34 - (1.0 - fade) * 4.5
        base = (cx, base_y, cz)
        pair = self._side_pair()
        top_info, bot_info = pair[0], pair[1]

        rl.begin_blend_mode(rl.BLEND_ALPHA)
        # Surface-embedded Magma-Fissure Runic Dial blending directly into lava.fs!
        dial_sh = assets.clock_lava_dial
        dial_sh.set_float("u_topFrac", top_info["frac"])
        dial_sh.set_float("u_botFrac", bot_info["frac"])
        dial_sh.set_float("u_topActive", top_info["active"])
        dial_sh.set_float("u_botActive", bot_info["active"])
        dial_sh.set_int("u_topUrgency", top_info["urgency"])
        dial_sh.set_int("u_botUrgency", bot_info["urgency"])
        dial_sh.set_float("u_running", 1.0 if self.running else 0.0)
        dial_sh.set_float("u_alpha", fade)

        dial_sz = 3.85
        dm = rl.matrix_multiply(rl.matrix_scale(dial_sz, 1.0, dial_sz), rl.matrix_translate(0.0, 0.024, 0.0))
        assets.quad.draw(assets.clock_lava_dial_mat, self._local_to_world(dm, base))

        # Heat-branded molten digital numerals over the obsidian slabs
        for idx, info in enumerate(pair):
            z_off = -0.48 if idx == 0 else 0.48
            act = info["active"]
            urg = info["urgency"]
            tilt = 0.44
            tremor = math.sin(self.time * 24.0 + idx) * 0.012 if urg >= 2 else 0.0
            n_off = 0.068
            qm = rl.matrix_multiply(rl.matrix_scale(1.38, 1.0, 0.58), rl.matrix_rotate_x(tilt))
            qm = rl.matrix_multiply(qm, rl.matrix_translate(tremor, 0.22 + 0.025 * act + n_off * math.cos(tilt),
                                                            z_off + n_off * math.sin(tilt)))
            self._draw_display_panel(assets, self._local_to_world(qm, base), info, style=2, fade=fade)
        rl.end_blend_mode()

        # Subtle rising volcanic ember halos pulsing along the active fissure
        if getattr(assets, "puff_tex", None) is not None and mote_ratio > 0.15:
            rl.rl_draw_render_batch_active()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            ry = self._base_rot_y()
            cos_r, sin_r = math.cos(ry), math.sin(ry)
            for idx, info in enumerate(pair):
                act = info["active"]
                if act < 0.08 and info["urgency"] < 2:
                    continue
                z_local = -1.16 if idx == 0 else 1.16
                wx = cx + z_local * sin_r
                wz = cz + z_local * cos_r
                ha = int(min(185, (65 + 95 * act) * fade * (0.6 + 0.4 * mote_ratio)))
                rgb = (255, 78, 36) if info["urgency"] >= 2 else (255, 134, 48)
                rl.draw_billboard(camera, assets.puff_tex, rl.Vector3(wx, base_y + 0.22, wz), 0.95 + 0.45 * act,
                                  rl.Color(rgb[0], rgb[1], rgb[2], ha))
            rl.end_blend_mode()
