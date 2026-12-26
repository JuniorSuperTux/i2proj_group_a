"""AAA Sky Battlefield Snowfall System:
- GPU-driven multi-depth 3D sunlit mountain snowfall tracking the full 3D camera (including
  panning straight upward into the golden/azure Sky clouds).
- Organic bounded multi-harmonic wind flutter, tumbling 6-fold hexagonal crystal flakes mixed
  with soft snow tufts, sunlit forward scatter, and local lantern/fire/explosion light response.
- Scales density, point-light count, and crystal shader complexity cleanly with Graphics Quality
  (LOW / MEDIUM / HIGH / ULTRA) and HDR mode.
"""

from __future__ import annotations

import math
import random
from typing import Sequence

import pyray as rl

from . import festive, layout
from .gl import GpuMesh
from .rain import _cam_forward, _draw_mesh_partial, _upload_raw_quad_mesh


def snow_quality_density(tier: int) -> float:
    """Monotonic GPU snowflake batch ratio for LOW / MEDIUM / HIGH / ULTRA quality tiers."""
    return (0.35, 0.62, 0.88, 1.00)[max(0, min(3, int(tier)))]


def _festive_scale() -> tuple[float, float]:
    """(flake size, flake count) multipliers: bigger, denser snowflakes at Christmas."""
    return (1.55, 1.25) if festive.enabled() else (1.0, 1.0)


def build_snow_volume_mesh(count: int, seed: int = 601) -> GpuMesh:
    """Build `count` unit quads with normalized 3D seeds and natural snowflake speed/size/phase."""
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
        # Realistic snowflake distribution: mostly fine crystals, occasional larger fluffy tufts
        u_sz = rng.random()
        size_sc = 0.55 + (u_sz ** 1.45) * 1.05
        # Slightly larger flakes fall gently faster while fine crystals float longer
        speed_sc = rng.uniform(0.72, 1.18) * (0.85 + 0.25 * size_sc)
        phase = rng.random()
        base = i * 4
        for cu, cv in corners:
            pos.extend((sx, sy, sz))
            nrm.extend((speed_sc, size_sc, phase))
            uv.extend((cu, cv))
        idx.extend((base, base + 1, base + 2, base, base + 2, base + 3))
    return _upload_raw_quad_mesh(pos, nrm, uv, idx)


def _upload_snow_lights(
    prog,
    mood,
    lights_pos: Sequence[Sequence[float]],
    lights_col: Sequence[Sequence[float]],
    quality_tier: int = 2,
) -> None:
    if mood is not None:
        prog.set_vec("u_sunDir", mood.sun_dir)
        prog.set_vec("u_sunColor", mood.sun_color)
        prog.set_vec("u_skyAmbient", mood.sky_ambient)
        prog.set_vec("u_rimColor", mood.rim_color)
    else:
        prog.set_vec("u_sunDir", (0.42, 0.78, -0.45))
        prog.set_vec("u_sunColor", (1.05, 0.96, 0.84))
        prog.set_vec("u_skyAmbient", (0.58, 0.72, 0.90))
        prog.set_vec("u_rimColor", (1.0, 0.92, 0.78))
    max_lights = (3, 5, 8, 8)[max(0, min(3, int(quality_tier)))]
    n = min(max_lights, len(lights_pos), len(lights_col))
    prog.set_int("u_lightCount", n)
    if n > 0:
        prog.set_vec4_array("u_lightPos", lights_pos[:n], 8)
        prog.set_vec4_array("u_lightCol", lights_col[:n], 8)


def draw_sky_board_snow(
    assets,
    cam,
    mood,
    t: float,
    lights_pos: Sequence[Sequence[float]] = (),
    lights_col: Sequence[Sequence[float]] = (),
    fade: float = 1.0,
    quality_tier: int = 2,
    hdr_mode: bool = False,
    is_backdrop: bool = False,
    viewport_size: tuple[float, float] | None = None,
) -> None:
    """Render graceful sunlit mountain snowfall across the Sky board or menu/rules Sky backdrop."""
    fade = max(0.0, min(1.0, float(fade)))
    if fade <= 0.01:
        return
    sh = getattr(assets, "snow_flake", None)
    mat = getattr(assets, "snow_flake_mat", None)
    if sh is None or not sh.valid or mat is None:
        return

    tier = max(0, min(3, int(quality_tier)))
    dens = snow_quality_density(tier)
    if viewport_size is not None:
        rw, rh = float(viewport_size[0]), float(viewport_size[1])
    else:
        rw, rh = float(rl.get_render_width()), float(rl.get_render_height())
    tan_half = math.tan(math.radians(max(15.0, float(cam.fovy)) * 0.5))
    cam_pos = (cam.position.x, cam.position.y, cam.position.z)
    fx, fy, fz = _cam_forward(cam)

    up_blend = max(0.0, min(1.0, (fy + 0.25) / 0.65))
    near_cx = layout.CENTER_X * (1.0 - up_blend) + (cam_pos[0] + fx * 7.5) * up_blend
    near_cy = 5.4 * (1.0 - up_blend) + max(5.4, cam_pos[1] + fy * 7.5 + 2.5) * up_blend
    near_cz = layout.CENTER_Z * (1.0 - up_blend) + (cam_pos[2] + fz * 7.5) * up_blend

    mid_cx = layout.CENTER_X * (1.0 - up_blend) + (cam_pos[0] + fx * 15.0) * up_blend
    mid_cy = 8.2 * (1.0 - up_blend) + max(8.2, cam_pos[1] + fy * 14.0 + 4.0) * up_blend
    mid_cz = layout.CENTER_Z * (1.0 - up_blend) + (cam_pos[2] + fz * 15.0) * up_blend

    sh.set_float("u_time", t)
    sh.set_vec("u_camPos", cam_pos)
    sh.set_vec("u_resolution", (rw, rh))
    sh.set_float("u_tanHalfFov", tan_half)
    sh.set_float("u_floorY", -4.4)
    sh.set_int("u_quality", tier)
    sh.set_int("u_hdrMode", 1 if hdr_mode else 0)
    _upload_snow_lights(sh, mood, lights_pos, lights_col, tier)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.rl_disable_backface_culling()
    # Soft alpha-blended sunlit snow remains crisp over BOTH deep azure sky and bright white clouds!
    rl.begin_blend_mode(rl.BLEND_ALPHA)

    # On the active chess board, keep center pieces/lines ultra-legible via gentle boardFade;
    # on floating menu/rules backdrops, let snow drift freely across the whole frame.
    board_fade_mid = (0.0, 0.0, 0.0, 1.0) if is_backdrop else (layout.CENTER_X, layout.CENTER_Z, 6.2, 0.46)
    board_fade_near = (0.0, 0.0, 0.0, 1.0) if is_backdrop else (layout.CENTER_X, layout.CENTER_Z, 5.4, 0.42)

    # 1. Mid-range sweeping mountain snow over the sunlit cloud sea
    mid_mesh = getattr(assets, "snow_mid_mesh", None)
    if mid_mesh is not None:
        sh.set_vec("u_boxCenter", (mid_cx, mid_cy, mid_cz))
        sh.set_vec("u_boxSize", (36.0, 22.0, 36.0))
        sh.set_vec("u_windVel", (1.65, -2.05, 0.78))
        sh.set_float("u_flutterAmp", 0.72)
        sh.set_float("u_baseSize", (0.105 if is_backdrop else 0.092) * _festive_scale()[0])
        sh.set_float("u_opacity", (0.76 if is_backdrop else 0.70) * fade)
        sh.set_vec("u_boardFade", board_fade_mid)
        _draw_mesh_partial(mid_mesh, mat, min(1.0, dens * 0.80 * _festive_scale()[1]))

    # 2. Near-camera delicate tumbling snow crystals catching golden sky & lantern light
    near_mesh = getattr(assets, "snow_near_mesh", None)
    if near_mesh is not None:
        sh.set_vec("u_boxCenter", (near_cx, near_cy, near_cz))
        sh.set_vec("u_boxSize", (20.0, 16.0, 20.0))
        sh.set_vec("u_windVel", (1.42, -1.78, 0.66))
        sh.set_float("u_flutterAmp", 0.56)
        sh.set_float("u_baseSize", (0.072 if is_backdrop else 0.064) * _festive_scale()[0])
        sh.set_float("u_opacity", (0.86 if is_backdrop else 0.78) * fade)
        sh.set_vec("u_boardFade", board_fade_near)
        _draw_mesh_partial(near_mesh, mat, min(1.0, dens * 0.76 * _festive_scale()[1]))

    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()
    rl.rl_enable_backface_culling()
    rl.rl_enable_depth_mask()


def draw_sky_combat_snow(
    assets,
    cam,
    mood,
    t: float,
    lights_pos: Sequence[Sequence[float]] = (),
    lights_col: Sequence[Sequence[float]] = (),
    quality_tier: int = 2,
    hdr_mode: bool = False,
    fade: float = 1.0,
) -> None:
    """Render full 360-deg & overhead volumetric snowfall across 3D Sky combat arenas."""
    fade = max(0.0, min(1.0, float(fade)))
    if fade <= 0.01:
        return
    sh = getattr(assets, "snow_flake", None)
    mat = getattr(assets, "snow_flake_mat", None)
    if sh is None or not sh.valid or mat is None:
        return

    tier = max(0, min(3, int(quality_tier)))
    dens = snow_quality_density(tier)
    rw, rh = float(rl.get_render_width()), float(rl.get_render_height())
    tan_half = math.tan(math.radians(max(15.0, float(cam.fovy)) * 0.5))
    cam_pos = (cam.position.x, cam.position.y, cam.position.z)
    fx, fy, fz = _cam_forward(cam)

    sh.set_float("u_time", t)
    sh.set_vec("u_camPos", cam_pos)
    sh.set_vec("u_resolution", (rw, rh))
    sh.set_float("u_tanHalfFov", tan_half)
    sh.set_float("u_floorY", -0.45)
    sh.set_vec("u_boardFade", (0.0, 0.0, 0.0, 1.0))
    sh.set_int("u_quality", tier)
    sh.set_int("u_hdrMode", 1 if hdr_mode else 0)
    _upload_snow_lights(sh, mood, lights_pos, lights_col, tier)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.rl_disable_backface_culling()
    rl.begin_blend_mode(rl.BLEND_ALPHA)

    # 1. Mid-range sweeping mountain snowfall volume (follows camera forward & overhead pitch!)
    mid_mesh = getattr(assets, "snow_mid_mesh", None)
    if mid_mesh is not None:
        cx = cam_pos[0] + fx * 12.5
        cy = max(7.5, cam_pos[1] + fy * 12.5 + 3.5)
        cz = cam_pos[2] + fz * 12.5
        sh.set_vec("u_boxCenter", (cx, cy, cz))
        sh.set_vec("u_boxSize", (36.0, 26.0, 36.0))
        sh.set_vec("u_windVel", (1.95, -2.35, 0.92))
        sh.set_float("u_flutterAmp", 0.85)
        sh.set_float("u_baseSize", (0.088) * _festive_scale()[0])
        sh.set_float("u_opacity", 0.74 * fade)
        _draw_mesh_partial(mid_mesh, mat, min(1.0, dens * 0.88 * _festive_scale()[1]))

    # 2. Near-camera crisp tumbling snowflakes catching sunlit rim & active firelight
    near_mesh = getattr(assets, "snow_near_mesh", None)
    if near_mesh is not None:
        cx = cam_pos[0] + fx * 5.6
        cy = max(4.2, cam_pos[1] + fy * 6.0 + 2.2)
        cz = cam_pos[2] + fz * 5.6
        sh.set_vec("u_boxCenter", (cx, cy, cz))
        sh.set_vec("u_boxSize", (18.5, 17.0, 18.5))
        sh.set_vec("u_windVel", (1.70, -2.05, 0.80))
        sh.set_float("u_flutterAmp", 0.62)
        sh.set_float("u_baseSize", (0.056) * _festive_scale()[0])
        sh.set_float("u_opacity", 0.84 * fade)
        _draw_mesh_partial(near_mesh, mat, min(1.0, dens * 0.82 * _festive_scale()[1]))

    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()
    rl.rl_enable_backface_culling()
    rl.rl_enable_depth_mask()
