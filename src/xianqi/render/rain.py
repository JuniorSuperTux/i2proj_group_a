"""AAA Sea Rain & Storm Lightning System:
- GPU-driven multi-depth 3D falling rain using pure optical additive refraction (never paints solid
  cutouts over fire, smoke, or explosions; catches moonlight, lightning, lanterns, pearls & firelight).
- Full 3D camera-tracking volume so panning straight upward reveals continuous rain pouring from the sky.
- Surface-accurate impact micro-splash crowns and irregular forked backdrop lightning cadence.
"""

from __future__ import annotations

import math
import random
from array import array
from typing import Sequence

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config
from . import layout
from .gl import GpuMesh


def sea_lightning_state(t: float, period: float = 24.0) -> tuple[float, float, int]:
    """Return `(flash_intensity, strike_seed, strike_id)` for dramatic Sea backdrop forked lightning.

    Spaces strikes naturally (~18-29 s apart with per-cycle organic jitter, with the first strike
    arriving around ~7-10 s into a match/duel) and uses a fresh deterministic `strike_seed` per
    strike so every thunderbolt gets a unique random shape and horizon bearing.
    """
    shifted = float(t) + period * 0.62
    strike_id = int(math.floor(shifted / period))
    jitter = (math.sin(strike_id * 12.9898 + 4.1414) * 43758.5453) % 1.0
    seed = (math.sin(strike_id * 78.233 + 1.6180) * 43758.5453) % 1.0
    # Spread trigger window across ~8.2s within each 24s cycle -> guaranteed 15.8..32.2s intervals
    trigger_at = 3.0 + jitter * (period * 0.34)
    phase = (shifted % period) - trigger_at
    if phase < 0.0 or phase > 0.72:
        return (0.0, seed, strike_id)
    # Realistic 3-pulse lightning flicker: brief leader -> blazing return stroke -> secondary restrike
    f1 = 0.72 * math.exp(-((phase - 0.055) / 0.028) ** 2)
    f2 = 1.00 * math.exp(-((phase - 0.170) / 0.058) ** 2)
    f3 = 0.58 * math.exp(-((phase - 0.340) / 0.092) ** 2)
    return (min(1.0, f1 + f2 + f3), seed, strike_id)


def sea_lightning_flash(t: float, period: float = 24.0) -> float:
    """Convenience scalar flash intensity (0..1) for callers that only need brightness."""
    return sea_lightning_state(t, period=period)[0]


def _upload_raw_quad_mesh(
    pos: list[float],
    nrm: list[float],
    uv: list[float],
    idx: list[int],
) -> GpuMesh:
    """Upload a GPU mesh preserving vertexNormal verbatim as per-instance shader attributes."""
    vcount = len(pos) // 3
    if vcount >= 65535:
        raise ValueError("rain quad mesh exceeds 16-bit index limit")
    g = GpuMesh.__new__(GpuMesh)
    g._ptr = ffi.new("Mesh *")
    m = g._ptr
    m.vertexCount = vcount
    m.triangleCount = len(idx) // 3
    m.vertices = GpuMesh._alloc("float", array("f", pos))
    m.normals = GpuMesh._alloc("float", array("f", nrm))
    m.texcoords = GpuMesh._alloc("float", array("f", uv))
    m.indices = GpuMesh._alloc("unsigned short", array("H", idx))
    C.UploadMesh(m, False)
    return g


def build_rain_volume_mesh(count: int, seed: int = 101) -> GpuMesh:
    """Build `count` unit quads with normalized 3D seed positions and random speed/length/phase."""
    rng = random.Random(seed)
    pos: list[float] = []
    nrm: list[float] = []
    uv: list[float] = []
    idx: list[int] = []
    corners = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    for i in range(count):
        sx = rng.random()
        sy = rng.random()
        sz = rng.random()
        speed_sc = rng.uniform(0.86, 1.22)
        len_sc = rng.uniform(0.74, 1.28)
        phase = rng.random()
        base = i * 4
        for cu, cv in corners:
            pos.extend((sx, sy, sz))
            nrm.extend((speed_sc, len_sc, phase))
            uv.extend((cu, cv))
        idx.extend((base, base + 1, base + 2, base, base + 2, base + 3))
    return _upload_raw_quad_mesh(pos, nrm, uv, idx)


def build_board_splash_mesh(count: int = 340, seed: int = 307) -> GpuMesh:
    """Build GPU-cycled micro-splash crowns anchored across the Sea wooden plateaus and river/ocean."""
    rng = random.Random(seed)
    pos: list[float] = []
    nrm: list[float] = []
    uv: list[float] = []
    idx: list[int] = []
    corners = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))

    red_x0, red_x1, red_z0, red_z1 = layout.RED_PLATEAU
    blk_x0, blk_x1, blk_z0, blk_z1 = layout.BLACK_PLATEAU

    n_board = int(count * 0.56)
    for i in range(count):
        if i < n_board:
            if i % 2 == 0:
                x = rng.uniform(red_x0 + 0.12, red_x1 - 0.12)
                z = rng.uniform(red_z0 + 0.12, red_z1 - 0.12)
            else:
                x = rng.uniform(blk_x0 + 0.12, blk_x1 - 0.12)
                z = rng.uniform(blk_z0 + 0.12, blk_z1 - 0.12)
            y = layout.BOARD_TOP + 0.008
            sz = rng.uniform(0.55, 0.90)
            rate = rng.uniform(0.82, 1.40)
        else:
            if rng.random() < 0.38:
                x = rng.uniform(red_x0 - 0.8, red_x1 + 0.8)
                z = rng.uniform(layout.RIVER_Z0 + 0.08, layout.RIVER_Z1 - 0.08)
            else:
                ang = rng.uniform(0.0, math.tau)
                rad = rng.uniform(6.2, 16.5)
                x = layout.CENTER_X + math.cos(ang) * rad
                z = layout.CENTER_Z + math.sin(ang) * rad
                if layout.on_plateau(x, z):
                    z = layout.RIVER_Z0 + rng.uniform(0.1, layout.RIVER_Z1 - layout.RIVER_Z0 - 0.1)
            y = config.WATER_LEVEL + 0.025
            sz = rng.uniform(0.75, 1.25)
            rate = rng.uniform(0.88, 1.50)

        phase = rng.random()
        base = i * 4
        for cu, cv in corners:
            pos.extend((x, y, z))
            nrm.extend((phase, rate, sz))
            uv.extend((cu, cv))
        idx.extend((base, base + 1, base + 2, base, base + 2, base + 3))
    return _upload_raw_quad_mesh(pos, nrm, uv, idx)


def build_arena_splash_mesh(terrain, count: int = 1200, seed: int = 509) -> GpuMesh:
    """Build GPU-cycled upward raindrop spray splashes anchored on hard arena surfaces (dais, stone,
    bridges, hills & pillar tops), keeping open water pools clean for their expanding surface ripples."""
    rng = random.Random(seed)
    pos: list[float] = []
    nrm: list[float] = []
    uv: list[float] = []
    idx: list[int] = []
    corners = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))

    has_surface = terrain is not None and hasattr(terrain, "surface_y")
    has_water = terrain is not None and hasattr(terrain, "water_level")
    boxes = tuple(getattr(terrain, "boxes", ())) if terrain is not None else ()

    placed = 0
    attempts = 0
    max_attempts = count * 4
    while placed < count and attempts < max_attempts:
        attempts += 1
        u = rng.random()
        rad = 21.0 * (u ** 0.56)
        ang = rng.uniform(0.0, math.tau)
        x = math.cos(ang) * rad
        z = math.sin(ang) * rad
        y = 0.0
        if has_surface:
            try:
                y = float(terrain.surface_y(x, z))
            except Exception:
                y = 0.0
        # Anchor splashes accurately on top of raised marble dais, stairs, wooden piers & pillar caps!
        for b in boxes:
            if b.x0 <= x <= b.x1 and b.z0 <= z <= b.z1:
                try:
                    if b.contains_xz(x, z, 0.0):
                        top = float(b.top_at(x, z))
                        if top > y:
                            y = top
                except Exception:
                    pass
        on_open_water = False
        if has_water:
            try:
                wl = terrain.water_level(x, z)
                if wl is not None and wl > y + 0.02:
                    on_open_water = True
                    y = float(wl)
            except Exception:
                pass
        # Open water pools already display concentric ripples in arena_water.fs; bias 85%+ onto hard floors!
        if on_open_water and rng.random() < 0.82:
            continue

        y += 0.012
        phase = rng.random()
        rate = rng.uniform(1.15, 2.05)
        sz = rng.uniform(0.68, 1.24) if not on_open_water else rng.uniform(0.55, 0.88)
        base = placed * 4
        for cu, cv in corners:
            pos.extend((x, y, z))
            nrm.extend((phase, rate, sz))
            uv.extend((cu, cv))
        idx.extend((base, base + 1, base + 2, base, base + 2, base + 3))
        placed += 1
    return _upload_raw_quad_mesh(pos, nrm, uv, idx)


def _draw_mesh_partial(mesh: GpuMesh, material, ratio: float) -> None:
    """Draw a fraction `ratio` (0..1) of a static quad batch without reallocating VRAM."""
    ratio = max(0.0, min(1.0, float(ratio)))
    if ratio <= 0.005:
        return
    m = mesh._ptr
    orig = m.triangleCount
    quads = max(1, int(round((orig // 2) * ratio)))
    m.triangleCount = min(orig, quads * 2)
    try:
        C.DrawMesh(m[0], material, rl.matrix_identity())
    finally:
        m.triangleCount = orig


def _upload_rain_lights(
    prog,
    mood,
    lights_pos: Sequence[Sequence[float]],
    lights_col: Sequence[Sequence[float]],
    lightning: float,
    quality_tier: int = 2,
) -> None:
    prog.set_vec("u_sunDir", mood.sun_dir)
    prog.set_vec("u_sunColor", mood.sun_color)
    prog.set_vec("u_skyAmbient", mood.sky_ambient)
    prog.set_vec("u_rimColor", mood.rim_color)
    prog.set_float("u_lightning", float(lightning))
    max_lights = (3, 5, 8, 8)[max(0, min(3, int(quality_tier)))]
    n = min(max_lights, len(lights_pos), len(lights_col))
    prog.set_int("u_lightCount", n)
    if n > 0:
        prog.set_vec4_array("u_lightPos", lights_pos[:n], 8)
        prog.set_vec4_array("u_lightCol", lights_col[:n], 8)


def _cam_forward(cam) -> tuple[float, float, float]:
    dx = cam.target.x - cam.position.x
    dy = cam.target.y - cam.position.y
    dz = cam.target.z - cam.position.z
    L = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    return (dx / L, dy / L, dz / L)


def _quality_density(tier: int) -> float:
    return (0.38, 0.65, 0.90, 1.00)[max(0, min(3, int(tier)))]


def draw_sea_board_rain(
    assets,
    cam,
    mood,
    t: float,
    lights_pos: Sequence[Sequence[float]] = (),
    lights_col: Sequence[Sequence[float]] = (),
    fade: float = 1.0,
    quality_tier: int = 2,
    lightning: float = 0.0,
    is_backdrop: bool = False,
    viewport_size: tuple[float, float] | None = None,
) -> None:
    """Render delicate, pure-optical additive falling rain & micro-splashes on the Sea board or backdrop."""
    fade = max(0.0, min(1.0, float(fade)))
    if fade <= 0.01:
        return
    sh = getattr(assets, "rain_streak", None)
    mat = getattr(assets, "rain_streak_mat", None)
    if sh is None or not sh.valid or mat is None:
        return

    dens = _quality_density(quality_tier)
    if viewport_size is not None:
        rw, rh = float(viewport_size[0]), float(viewport_size[1])
    else:
        rw, rh = float(rl.get_render_width()), float(rl.get_render_height())
    tan_half = math.tan(math.radians(max(15.0, float(cam.fovy)) * 0.5))
    cam_pos = (cam.position.x, cam.position.y, cam.position.z)
    fx, fy, fz = _cam_forward(cam)

    # Blend volume smoothly from board center (top-down view) to 3D camera forward when panning up!
    up_blend = max(0.0, min(1.0, (fy + 0.25) / 0.65))
    near_cx = layout.CENTER_X * (1.0 - up_blend) + (cam_pos[0] + fx * 7.0) * up_blend
    near_cy = 6.2 * (1.0 - up_blend) + max(6.2, cam_pos[1] + fy * 7.5 + 3.5) * up_blend
    near_cz = layout.CENTER_Z * (1.0 - up_blend) + (cam_pos[2] + fz * 7.0) * up_blend

    mid_cx = layout.CENTER_X * (1.0 - up_blend) + (cam_pos[0] + fx * 14.0) * up_blend
    mid_cy = 9.5 * (1.0 - up_blend) + max(9.5, cam_pos[1] + fy * 14.0 + 5.0) * up_blend
    mid_cz = layout.CENTER_Z * (1.0 - up_blend) + (cam_pos[2] + fz * 14.0) * up_blend

    sh.set_float("u_time", t)
    sh.set_vec("u_camPos", cam_pos)
    sh.set_vec("u_resolution", (rw, rh))
    sh.set_float("u_tanHalfFov", tan_half)
    sh.set_float("u_floorY", config.WATER_LEVEL)
    _upload_rain_lights(sh, mood, lights_pos, lights_col, lightning, quality_tier)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.rl_disable_backface_culling()
    # Additive optical light-glint blending: raindrops NEVER paint solid dark cutouts over bright VFX or board lines!
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)

    board_fade_mid = (0.0, 0.0, 0.0, 1.0) if is_backdrop else (layout.CENTER_X, layout.CENTER_Z, 6.2, 0.48)
    board_fade_near = (0.0, 0.0, 0.0, 1.0) if is_backdrop else (layout.CENTER_X, layout.CENTER_Z, 5.4, 0.48)
    # Compact horizontal preview strips (e.g., Rules -> Battlefields) have small vertical height,
    # so boost physical streak width & optical presence slightly so falling rain reads unmistakably.
    compact_preview = is_backdrop and rh < 360.0
    w_boost = 1.75 if compact_preview else 1.0
    op_boost = 1.65 if compact_preview else 1.0

    # 1. Mid-range fast fine storm rain over the ocean & sky
    mid_mesh = getattr(assets, "rain_mid_mesh", None)
    if mid_mesh is not None:
        sh.set_vec("u_boxCenter", (mid_cx, mid_cy, mid_cz))
        sh.set_vec("u_boxSize", (34.0, 26.0, 34.0))
        sh.set_vec("u_windVel", (2.4, -22.5, 1.3))
        sh.set_float("u_gustAmp", 0.55)
        sh.set_float("u_baseWidth", 0.0085 * w_boost)
        sh.set_float("u_baseLength", 0.72 if compact_preview else 0.62)
        sh.set_float("u_opacity", (0.38 if is_backdrop else 0.32) * op_boost * fade)
        sh.set_vec("u_boardFade", board_fade_mid)
        _draw_mesh_partial(mid_mesh, mat, min(1.0, dens * (0.95 if compact_preview else 0.72)))

    # 2. Near-board fine rain streaks catching the warm golden corner lanterns & moonlight
    near_mesh = getattr(assets, "rain_near_mesh", None)
    if near_mesh is not None:
        sh.set_vec("u_boxCenter", (near_cx, near_cy, near_cz))
        sh.set_vec("u_boxSize", (19.5, 18.0, 19.5))
        sh.set_vec("u_windVel", (2.2, -20.5, 1.2))
        sh.set_float("u_gustAmp", 0.45)
        sh.set_float("u_baseWidth", 0.0070 * w_boost)
        sh.set_float("u_baseLength", 0.60 if compact_preview else 0.50)
        sh.set_float("u_opacity", (0.46 if is_backdrop else 0.40) * op_boost * fade)
        sh.set_vec("u_boardFade", board_fade_near)
        _draw_mesh_partial(near_mesh, mat, min(1.0, dens * (0.92 if compact_preview else 0.68)))

    # 3. Tiny shallow-puddle & river impact micro-splash crowns (board scene only — no floating board in menu backdrop)
    if not is_backdrop:
        sp_sh = getattr(assets, "rain_splash", None)
        sp_mat = getattr(assets, "rain_splash_mat", None)
        sp_mesh = getattr(assets, "board_splash_mesh", None)
        if sp_sh is not None and sp_sh.valid and sp_mat is not None and sp_mesh is not None:
            sp_sh.set_float("u_time", t)
            sp_sh.set_vec("u_camPos", cam_pos)
            sp_sh.set_float("u_baseSize", 0.14)
            sp_sh.set_float("u_opacity", 0.38 * fade)
            _upload_rain_lights(sp_sh, mood, lights_pos, lights_col, lightning, quality_tier)
            _draw_mesh_partial(sp_mesh, sp_mat, dens)

    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()
    rl.rl_enable_backface_culling()
    rl.rl_enable_depth_mask()


def draw_sea_combat_rain(
    assets,
    cam,
    mood,
    t: float,
    lights_pos: Sequence[Sequence[float]] = (),
    lights_col: Sequence[Sequence[float]] = (),
    arena_splash_mesh: GpuMesh | None = None,
    quality_tier: int = 2,
    lightning: float = 0.0,
    fade: float = 1.0,
) -> None:
    """Render lifelike fast 3D optical storm rain (full 360-deg & overhead sky coverage) in Sea combat.

    Uses pure additive optical refraction so raindrops catch moonlight, cyan pearls, lightning,
    and fire/explosion glow without EVER rendering solid cutouts over smoke or flames!
    """
    fade = max(0.0, min(1.0, float(fade)))
    if fade <= 0.01:
        return
    sh = getattr(assets, "rain_streak", None)
    mat = getattr(assets, "rain_streak_mat", None)
    if sh is None or not sh.valid or mat is None:
        return

    dens = _quality_density(quality_tier)
    rw, rh = float(rl.get_render_width()), float(rl.get_render_height())
    tan_half = math.tan(math.radians(max(15.0, float(cam.fovy)) * 0.5))
    cam_pos = (cam.position.x, cam.position.y, cam.position.z)
    fx, fy, fz = _cam_forward(cam)

    sh.set_float("u_time", t)
    sh.set_vec("u_camPos", cam_pos)
    sh.set_vec("u_resolution", (rw, rh))
    sh.set_float("u_tanHalfFov", tan_half)
    sh.set_float("u_floorY", -0.6)
    sh.set_vec("u_boardFade", (0.0, 0.0, 0.0, 1.0))
    _upload_rain_lights(sh, mood, lights_pos, lights_col, lightning, quality_tier)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.rl_disable_backface_culling()
    # Additive optical light-glint blending plays seamlessly with fire, smoke & glowing combat VFX!
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)

    # 1. Mid-range fast storm volume (follows full 3D camera forward including panning straight up!)
    mid_mesh = getattr(assets, "rain_mid_mesh", None)
    if mid_mesh is not None:
        cx = cam_pos[0] + fx * 12.0
        cy = max(9.5, cam_pos[1] + fy * 13.0 + 4.5)
        cz = cam_pos[2] + fz * 12.0
        sh.set_vec("u_boxCenter", (cx, cy, cz))
        sh.set_vec("u_boxSize", (34.0, 30.0, 34.0))
        sh.set_vec("u_windVel", (2.8, -23.5, 1.55))
        sh.set_float("u_gustAmp", 0.70)
        sh.set_float("u_baseWidth", 0.0092)
        sh.set_float("u_baseLength", 0.74)
        sh.set_float("u_opacity", 0.36 * fade)
        _draw_mesh_partial(mid_mesh, mat, dens * 0.82)

    # 2. Near photographic individual falling raindrops (follows overhead pitch right up into the clouds!)
    near_mesh = getattr(assets, "rain_near_mesh", None)
    if near_mesh is not None:
        cx = cam_pos[0] + fx * 5.4
        cy = max(5.2, cam_pos[1] + fy * 6.5 + 2.8)
        cz = cam_pos[2] + fz * 5.4
        sh.set_vec("u_boxCenter", (cx, cy, cz))
        sh.set_vec("u_boxSize", (17.5, 20.0, 17.5))
        sh.set_vec("u_windVel", (2.6, -21.0, 1.45))
        sh.set_float("u_gustAmp", 0.58)
        sh.set_float("u_baseWidth", 0.0076)
        sh.set_float("u_baseLength", 0.58)
        sh.set_float("u_opacity", 0.48 * fade)
        _draw_mesh_partial(near_mesh, mat, dens * 0.78)

    # 3. Ground impact upward spray splashes across wet cobblestones, palace dais, bridges & rocks
    sp_sh = getattr(assets, "rain_splash", None)
    sp_mat = getattr(assets, "rain_splash_mat", None)
    if sp_sh is not None and sp_sh.valid and sp_mat is not None and arena_splash_mesh is not None:
        sp_sh.set_float("u_time", t)
        sp_sh.set_vec("u_camPos", cam_pos)
        sp_sh.set_float("u_baseSize", 0.25)
        sp_sh.set_float("u_opacity", 0.62 * fade)
        _upload_rain_lights(sp_sh, mood, lights_pos, lights_col, lightning, quality_tier)
        _draw_mesh_partial(arena_splash_mesh, sp_mat, dens)

    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()
    rl.rl_enable_backface_culling()
    rl.rl_enable_depth_mask()
