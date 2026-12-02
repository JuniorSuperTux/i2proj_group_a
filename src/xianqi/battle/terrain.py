"""Arena obstacles, sculpted terrain heightfields, and slope-aware queries.

Supports:
  - Axis-aligned Box obstacles (walls, pillars, watchtowers, crates, barricades)
    with explicit `base` and `top` elevations so props sit cleanly on slopes.
  - Continuous heightfields (`height_fn`) for mountainous / canyon arenas
    (Riverside Lava and Scarred Land Lava), with analytical surface normals and
    walkable-slope vs steep-cliff classification.
  - Ray-marched `segment_hit` and `blocks` checks across both boxes and terrain
    so projectiles and the camera never clip into mountains or obstacles.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

FIGHTER_RADIUS = 0.32
STEP_UP = 0.60            # small objects & ledges up to this height are directly walked onto
TOWER_HALF = 1.2          # watchtower footprint 2.4 m x 2.4 m
TOWER_TOP = 3.25
MAX_TOWERS = 4
WALK_SLOPE_DEG = 42.0     # slopes <= 42 deg are walkable; steeper slopes require climbing
WALK_SLOPE_COS = math.cos(math.radians(WALK_SLOPE_DEG))

_DECAL_GRID_MIN = -20.0
_DECAL_GRID_MAX = 20.0
_DECAL_GRID_STEP = 0.25
_DECAL_GRID_INV = 4.0
_DECAL_GRID_N = 161
_DECAL_CELL_N = _DECAL_GRID_N - 1
_DECAL_CELL_HI = _DECAL_CELL_N - 1


def _smoothstep(e0: float, e1: float, x: float) -> float:
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def _np_smoothstep(e0: float, e1: float, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# Continuous terrain heightfields (Blender (X, Y) -> Raylib (X, -Z))
# ---------------------------------------------------------------------------
def _riverside_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Riverside Lava canyon mesh at Raylib (rx, rz)."""
    x, y = rx, -rz
    ry = 1.35 * math.sin(x * 0.22)
    dist_river = abs(y - ry)
    n = (
        0.55 * math.sin(x * 0.28 + math.cos(y * 0.24))
        + 0.35 * math.cos(y * 0.35 - math.sin(x * 0.31))
        + 0.20 * math.sin((x + y) * 0.55)
        + 0.12 * math.cos((x - y) * 0.85)
    )
    edge_y = _smoothstep(8.5, 15.8, abs(y))
    edge_x = _smoothstep(11.0, 15.8, abs(x))
    mountain = (edge_y * 2.8 + edge_x * 1.4) * (0.65 + 0.55 * (n * 0.5 + 0.5))
    mid_hills = _smoothstep(3.2, 9.0, dist_river) * (0.45 + 0.55 * n)
    h = mountain + mid_hills
    river_carve = 1.0 - _smoothstep(1.4, 3.4, dist_river)
    h = h * (1.0 - river_carve) + (-0.65) * river_carve
    for bx, bw in ((0.0, 4.0), (-10.0, 1.6), (10.0, 1.6)):
        bx_mask = 1.0 - _smoothstep(bw - 0.8, bw + 0.8, abs(x - bx))
        by_mask = 1.0 - _smoothstep(2.2, 4.2, dist_river)
        bridge_mask = bx_mask * by_mask
        h = h * (1.0 - bridge_mask) + 0.05 * bridge_mask
    for sx in (-2.2, 2.2):
        d_spawn = math.hypot(x - sx, y)
        sp_mask = 1.0 - _smoothstep(1.2, 2.8, d_spawn)
        h = h * (1.0 - sp_mask)
    return h


def riverside_lava_height(rx: float, rz: float) -> float:
    """Walkable floor height for Riverside Lava (clamped at the lava crust -0.22 m)."""
    return max(_riverside_raw_height(rx, rz), -0.22)


def riverside_lava_hazard(rx: float, rz: float) -> float | None:
    """Molten lava surface Y for Riverside Lava river pits, or None on solid rock/bridges."""
    if max(abs(rx), abs(rz)) <= 15.85 and _riverside_raw_height(rx, rz) <= -0.215:
        return -0.22
    return None


# Exact centers of the 4 exposed lava river pits (between the 3 bridges) in Riverside Lava.
LAVA_RIVERSIDE_PITS: tuple[tuple[float, float, float], ...] = (
    (-13.49, -0.22,  0.28),
    ( -6.32, -0.22,  1.31),
    (  6.32, -0.22, -1.31),
    ( 13.51, -0.22, -0.25),
)


def _scarred_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Scarred Land Lava mountain mesh at Raylib (rx, rz)."""
    x, y = rx, -rz
    craters = ((-9.5, 9.0, 3.0), (9.5, -9.0, 3.0))
    n = (
        0.65 * math.sin(x * 0.25 + math.cos(y * 0.28))
        + 0.45 * math.cos(y * 0.32 - math.sin(x * 0.22))
        + 0.25 * math.sin((x - y) * 0.50)
        + 0.15 * math.cos((x + y) * 0.75)
    )
    r_edge = max(abs(x), abs(y))
    mountain = _smoothstep(9.0, 15.8, r_edge) * (2.6 + 1.4 * (n * 0.5 + 0.5))
    r_center = math.hypot(x, y)
    hills = _smoothstep(3.2, 10.5, r_center) * (0.55 + 0.55 * n)
    h = mountain + hills
    for cx, cy, cr in craters:
        d = math.hypot(x - cx, y - cy)
        rim = math.exp(-((d - cr) ** 2) / 1.1) * 0.85
        bowl = 1.0 - _smoothstep(cr * 0.45, cr * 0.95, d)
        h = (h + rim) * (1.0 - bowl) + (-0.45) * bowl
    sp_mask = 1.0 - _smoothstep(2.6, 4.8, r_center)
    return h * (1.0 - sp_mask)


def scarred_land_lava_height(rx: float, rz: float) -> float:
    """Walkable floor height for Scarred Land Lava (clamped at crater lava pools -0.15 m)."""
    return max(_scarred_raw_height(rx, rz), -0.15)


def scarred_land_lava_hazard(rx: float, rz: float) -> float | None:
    """Molten lava surface Y for Scarred Land Lava crater holes, or None on dry rock."""
    if max(abs(rx), abs(rz)) <= 15.85 and _scarred_raw_height(rx, rz) <= -0.145:
        return -0.15
    return None


# Exact centers of the 2 volcanic crater lava holes in Scarred Land Lava.
LAVA_SCARRED_PITS: tuple[tuple[float, float, float], ...] = (
    (-9.50, -0.15, -9.00),
    ( 9.50, -0.15,  9.00),
)


def _riverside_sea_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Riverside Sea sandbar delta mesh at Raylib (rx, rz)."""
    c_main = -2.2 + 2.6 * math.sin(rx * 0.14)
    d_main = abs(rz - c_main)
    trench_main = -0.78 * math.exp(-(d_main / 2.2) ** 2)
    c_fork = 3.2 - 0.38 * rx + 0.9 * math.cos(rx * 0.18)
    fork_mask = _smoothstep(2.0, -5.0, rx)
    d_fork = abs(rz - c_fork)
    trench_fork = -0.68 * fork_mask * math.exp(-(d_fork / 1.85) ** 2)
    r_isle = math.hypot(rx * 0.82, (rz - 0.1) * 1.15)
    crescent = 0.62 * math.exp(-(r_isle / 4.2) ** 2)
    nw_dune = 2.35 * math.exp(-((rx + 11.2) ** 2 + (rz + 10.5) ** 2) / 30.0)
    se_dune = 2.15 * math.exp(-((rx - 11.5) ** 2 + (rz - 10.2) ** 2) / 28.0)
    ripples = 0.06 * math.sin(rx * 0.7) * math.cos(rz * 0.65)
    h = trench_main + trench_fork + crescent + nw_dune + se_dune + ripples
    for sx in (-2.2, 2.2):
        sp = 1.0 - _smoothstep(1.1, 2.4, math.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return h


def riverside_sea_height(rx: float, rz: float) -> float:
    """Walkable floor height for Riverside Sea (clamped at translucent tidal water -0.10 m)."""
    return max(_riverside_sea_raw_height(rx, rz), -0.10)


def riverside_sea_water(rx: float, rz: float) -> float | None:
    """Water surface Y for Riverside Sea, or None on dry sandbars."""
    if max(abs(rx), abs(rz)) > 16.0 or _riverside_sea_raw_height(rx, rz) <= -0.095:
        return -0.10
    return None


def _scarred_sea_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Scarred Land Sea sunken-reef mesh at Raylib (rx, rz)."""
    d_trench = (rx - rz) * 0.7071
    trench = -0.78 * math.exp(-(d_trench / 2.6) ** 2)
    bridge_head = 0.92 * math.exp(-(rx * rx + rz * rz) / 14.0)
    nw_plat = 2.45 * _smoothstep(9.5, 4.5, math.hypot(rx + 10.5, rz + 9.5))
    se_plat = 2.25 * _smoothstep(9.0, 4.2, math.hypot(rx - 10.5, rz - 9.5))
    r_m = math.hypot(rx + 9.5, rz - 6.2)
    maelstrom = -1.25 * math.exp(-(r_m / 2.8) ** 2) + 0.58 * math.exp(-((r_m - 3.9) / 1.15) ** 2)
    cobble_undul = 0.08 * math.sin(rx * 0.55) * math.cos(rz * 0.55)
    h = trench + bridge_head + nw_plat + se_plat + maelstrom + cobble_undul
    for sx in (-2.2, 2.2):
        sp = 1.0 - _smoothstep(1.1, 2.4, math.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return h


def scarred_land_sea_height(rx: float, rz: float) -> float:
    """Walkable floor height for Scarred Land Sea (clamped at abyssal trench water -0.42 m)."""
    return max(_scarred_sea_raw_height(rx, rz), -0.42)


def scarred_land_sea_water(rx: float, rz: float) -> float | None:
    """Water surface Y for Scarred Land Sea, or None on raised reef ground."""
    if max(abs(rx), abs(rz)) > 16.0 or _scarred_sea_raw_height(rx, rz) <= -0.415:
        return -0.42
    return None


def imperial_palace_sea_water(rx: float, rz: float) -> float | None:
    """Water surface Y inside Imperial Palace Sea's four hydro-pools, or None outside."""
    if 6.9 <= abs(rx) <= 10.7 and 1.85 <= abs(rz) <= 4.95:
        return 0.31
    return None


def _riverside_sky_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Riverside Sky glacial-fjord mesh at Raylib (rx, rz)."""
    c_fj = 1.8 * math.cos(rx * 0.18) - 0.15 * rx
    d_fj = abs(rz - c_fj)
    fjord_carve = -0.85 * math.exp(-(d_fj / 2.35) ** 2)
    north_ridge = 2.85 * _smoothstep(-3.0, -14.5, rz)
    south_hills = 1.65 * _smoothstep(4.5, 14.8, rz) * (0.65 + 0.35 * math.sin(rx * 0.28))
    snow_drift = 0.09 * math.sin(rx * 0.45 + math.cos(rz * 0.40))
    bridge_mask = (1.0 - _smoothstep(2.0, 3.4, abs(rx))) * (1.0 - _smoothstep(2.0, 3.6, d_fj))
    h = fjord_carve + north_ridge + south_hills + snow_drift
    h = h * (1.0 - bridge_mask) + 0.22 * bridge_mask
    for sx in (-2.2, 2.2):
        sp = 1.0 - _smoothstep(1.1, 2.3, math.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return h


def riverside_sky_height(rx: float, rz: float) -> float:
    """Walkable floor height for Riverside Sky (clamped at translucent mirror-ice sheet -0.14 m)."""
    return max(_riverside_sky_raw_height(rx, rz), -0.14)


def _scarred_sky_raw_height(rx: float, rz: float) -> float:
    """Exact height of the sculpted Scarred Land Sky shattered-mesa mesh at Raylib (rx, rz)."""
    nw_bluff = 2.75 * _smoothstep(9.2, 4.2, math.hypot(rx + 9.5, rz + 9.0))
    sw_spur = 1.35 * _smoothstep(7.5, 3.2, math.hypot(rx + 10.0, rz - 9.5))
    r_cr = math.hypot(rx - 7.2, rz - 5.8)
    crater_bowl = -1.25 * math.exp(-(r_cr / 2.7) ** 2)
    crater_rim = 0.85 * math.exp(-((r_cr - 4.1) / 1.15) ** 2)
    mesa_wave = 0.28 * math.sin(rx * 0.22 + math.cos(rz * 0.18)) + 0.16 * math.cos(rz * 0.30)
    h = nw_bluff + sw_spur + crater_bowl + crater_rim + mesa_wave
    for sx in (-2.2, 2.2):
        sp = 1.0 - _smoothstep(1.1, 2.5, math.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return h


def scarred_land_sky_height(rx: float, rz: float) -> float:
    """Walkable floor height for Scarred Land Sky (clamped at crater lens base -0.35 m)."""
    return max(_scarred_sky_raw_height(rx, rz), -0.35)


# ---------------------------------------------------------------------------
# Vectorized NumPy decal heightfield lattice builders (cached once per arena)
# ---------------------------------------------------------------------------
_BASE_HEIGHT_LATTICES: dict[object, list[float]] = {}


def _np_lattice_coords():
    xs = (_DECAL_GRID_MIN + np.arange(_DECAL_GRID_N, dtype=np.float64) * _DECAL_GRID_STEP)[:, None]
    zs = (_DECAL_GRID_MIN + np.arange(_DECAL_GRID_N, dtype=np.float64) * _DECAL_GRID_STEP)[None, :]
    return xs, zs


def _np_riverside_lava_lattice():
    rx, rz = _np_lattice_coords()
    x, y = rx, -rz
    ry = 1.35 * np.sin(x * 0.22)
    dist_river = np.abs(y - ry)
    n = (
        0.55 * np.sin(x * 0.28 + np.cos(y * 0.24))
        + 0.35 * np.cos(y * 0.35 - np.sin(x * 0.31))
        + 0.20 * np.sin((x + y) * 0.55)
        + 0.12 * np.cos((x - y) * 0.85)
    )
    edge_y = _np_smoothstep(8.5, 15.8, np.abs(y))
    edge_x = _np_smoothstep(11.0, 15.8, np.abs(x))
    mountain = (edge_y * 2.8 + edge_x * 1.4) * (0.65 + 0.55 * (n * 0.5 + 0.5))
    mid_hills = _np_smoothstep(3.2, 9.0, dist_river) * (0.45 + 0.55 * n)
    h = mountain + mid_hills
    river_carve = 1.0 - _np_smoothstep(1.4, 3.4, dist_river)
    h = h * (1.0 - river_carve) + (-0.65) * river_carve
    for bx, bw in ((0.0, 4.0), (-10.0, 1.6), (10.0, 1.6)):
        bx_mask = 1.0 - _np_smoothstep(bw - 0.8, bw + 0.8, np.abs(x - bx))
        by_mask = 1.0 - _np_smoothstep(2.2, 4.2, dist_river)
        bridge_mask = bx_mask * by_mask
        h = h * (1.0 - bridge_mask) + 0.05 * bridge_mask
    for sx in (-2.2, 2.2):
        d_spawn = np.hypot(x - sx, y)
        sp_mask = 1.0 - _np_smoothstep(1.2, 2.8, d_spawn)
        h = h * (1.0 - sp_mask)
    return np.maximum(h, -0.22)


def _np_scarred_lava_lattice():
    rx, rz = _np_lattice_coords()
    x, y = rx, -rz
    n = (
        0.65 * np.sin(x * 0.25 + np.cos(y * 0.28))
        + 0.45 * np.cos(y * 0.32 - np.sin(x * 0.22))
        + 0.25 * np.sin((x - y) * 0.50)
        + 0.15 * np.cos((x + y) * 0.75)
    )
    r_edge = np.maximum(np.abs(x), np.abs(y))
    mountain = _np_smoothstep(9.0, 15.8, r_edge) * (2.6 + 1.4 * (n * 0.5 + 0.5))
    r_center = np.hypot(x, y)
    hills = _np_smoothstep(3.2, 10.5, r_center) * (0.55 + 0.55 * n)
    h = mountain + hills
    for cx, cy, cr in ((-9.5, 9.0, 3.0), (9.5, -9.0, 3.0)):
        d = np.hypot(x - cx, y - cy)
        rim = np.exp(-((d - cr) ** 2) / 1.1) * 0.85
        bowl = 1.0 - _np_smoothstep(cr * 0.45, cr * 0.95, d)
        h = (h + rim) * (1.0 - bowl) + (-0.45) * bowl
    sp_mask = 1.0 - _np_smoothstep(2.6, 4.8, r_center)
    h = h * (1.0 - sp_mask)
    return np.maximum(h, -0.15)


def _np_riverside_sea_lattice():
    rx, rz = _np_lattice_coords()
    c_main = -2.2 + 2.6 * np.sin(rx * 0.14)
    d_main = np.abs(rz - c_main)
    trench_main = -0.78 * np.exp(-((d_main / 2.2) ** 2))
    c_fork = 3.2 - 0.38 * rx + 0.9 * np.cos(rx * 0.18)
    fork_mask = _np_smoothstep(2.0, -5.0, rx)
    d_fork = np.abs(rz - c_fork)
    trench_fork = -0.68 * fork_mask * np.exp(-((d_fork / 1.85) ** 2))
    r_isle = np.hypot(rx * 0.82, (rz - 0.1) * 1.15)
    crescent = 0.62 * np.exp(-((r_isle / 4.2) ** 2))
    nw_dune = 2.35 * np.exp(-(((rx + 11.2) ** 2 + (rz + 10.5) ** 2) / 30.0))
    se_dune = 2.15 * np.exp(-(((rx - 11.5) ** 2 + (rz - 10.2) ** 2) / 28.0))
    ripples = 0.06 * np.sin(rx * 0.7) * np.cos(rz * 0.65)
    h = trench_main + trench_fork + crescent + nw_dune + se_dune + ripples
    for sx in (-2.2, 2.2):
        sp = 1.0 - _np_smoothstep(1.1, 2.4, np.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return np.maximum(h, -0.10)


def _np_scarred_sea_lattice():
    rx, rz = _np_lattice_coords()
    d_trench = (rx - rz) * 0.7071
    trench = -0.78 * np.exp(-((d_trench / 2.6) ** 2))
    bridge_head = 0.92 * np.exp(-(rx * rx + rz * rz) / 14.0)
    nw_plat = 2.45 * _np_smoothstep(9.5, 4.5, np.hypot(rx + 10.5, rz + 9.5))
    se_plat = 2.25 * _np_smoothstep(9.0, 4.2, np.hypot(rx - 10.5, rz - 9.5))
    r_m = np.hypot(rx + 9.5, rz - 6.2)
    maelstrom = -1.25 * np.exp(-((r_m / 2.8) ** 2)) + 0.58 * np.exp(-(((r_m - 3.9) / 1.15) ** 2))
    cobble_undul = 0.08 * np.sin(rx * 0.55) * np.cos(rz * 0.55)
    h = trench + bridge_head + nw_plat + se_plat + maelstrom + cobble_undul
    for sx in (-2.2, 2.2):
        sp = 1.0 - _np_smoothstep(1.1, 2.4, np.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return np.maximum(h, -0.42)


def _np_riverside_sky_lattice():
    rx, rz = _np_lattice_coords()
    c_fj = 1.8 * np.cos(rx * 0.18) - 0.15 * rx
    d_fj = np.abs(rz - c_fj)
    fjord_carve = -0.85 * np.exp(-((d_fj / 2.35) ** 2))
    north_ridge = 2.85 * _np_smoothstep(-3.0, -14.5, rz)
    south_hills = 1.65 * _np_smoothstep(4.5, 14.8, rz) * (0.65 + 0.35 * np.sin(rx * 0.28))
    snow_drift = 0.09 * np.sin(rx * 0.45 + np.cos(rz * 0.40))
    bridge_mask = (1.0 - _np_smoothstep(2.0, 3.4, np.abs(rx))) * (1.0 - _np_smoothstep(2.0, 3.6, d_fj))
    h = fjord_carve + north_ridge + south_hills + snow_drift
    h = h * (1.0 - bridge_mask) + 0.22 * bridge_mask
    for sx in (-2.2, 2.2):
        sp = 1.0 - _np_smoothstep(1.1, 2.3, np.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return np.maximum(h, -0.14)


def _np_scarred_sky_lattice():
    rx, rz = _np_lattice_coords()
    nw_bluff = 2.75 * _np_smoothstep(9.2, 4.2, np.hypot(rx + 9.5, rz + 9.0))
    sw_spur = 1.35 * _np_smoothstep(7.5, 3.2, np.hypot(rx + 10.0, rz - 9.5))
    r_cr = np.hypot(rx - 7.2, rz - 5.8)
    crater_bowl = -1.25 * np.exp(-((r_cr / 2.7) ** 2))
    crater_rim = 0.85 * np.exp(-(((r_cr - 4.1) / 1.15) ** 2))
    mesa_wave = 0.28 * np.sin(rx * 0.22 + np.cos(rz * 0.18)) + 0.16 * np.cos(rz * 0.30)
    h = nw_bluff + sw_spur + crater_bowl + crater_rim + mesa_wave
    for sx in (-2.2, 2.2):
        sp = 1.0 - _np_smoothstep(1.1, 2.5, np.hypot(rx - sx, rz))
        h = h * (1.0 - sp) + 0.10 * sp
    return np.maximum(h, -0.35)


_NP_HEIGHT_BUILDERS = {
    riverside_lava_height: _np_riverside_lava_lattice,
    scarred_land_lava_height: _np_scarred_lava_lattice,
    riverside_sea_height: _np_riverside_sea_lattice,
    scarred_land_sea_height: _np_scarred_sea_lattice,
    riverside_sky_height: _np_riverside_sky_lattice,
    scarred_land_sky_height: _np_scarred_sky_lattice,
}


def _get_base_height_lattice(height_fn) -> list[float]:
    cached = _BASE_HEIGHT_LATTICES.get(height_fn)
    if cached is None:
        cached = _NP_HEIGHT_BUILDERS[height_fn]().ravel().tolist()
        _BASE_HEIGHT_LATTICES[height_fn] = cached
    return cached


@dataclass
class Box:
    x0: float
    x1: float
    z0: float
    z1: float
    top: float
    kind: str = "wall"      # wall | pillar | tower | cliff
    base: float = 0.0
    shape: str = "box"      # box | cylinder | polygon
    verts: tuple[tuple[float, float], ...] = ()
    ramp_z: tuple[float, float] | None = None
    decal_top: float | None = None
    _cx: float = field(init=False, repr=False, default=0.0)
    _cz: float = field(init=False, repr=False, default=0.0)
    _r: float = field(init=False, repr=False, default=0.0)
    _edges: tuple[tuple[float, float, float, float, float, float, float, float, float], ...] = field(
        init=False, repr=False, default=()
    )
    _min_half: float = field(init=False, repr=False, default=0.0)

    def __post_init__(self) -> None:
        if self.ramp_z is not None:
            self.top = max(self.ramp_z[0], self.ramp_z[1])
        if self.shape == "polygon":
            raw = [(float(vx), float(vz)) for vx, vz in self.verts]
            pts: list[tuple[float, float]] = []
            for p in raw:
                if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-6:
                    pts.append(p)
            if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-6:
                pts.pop()
            if len(pts) < 3:
                raise ValueError("polygon Box requires at least 3 distinct vertices")
            xs = [p[0] for p in pts]
            zs = [p[1] for p in pts]
            self.x0, self.x1 = min(xs), max(xs)
            self.z0, self.z1 = min(zs), max(zs)
            area2 = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                        for i in range(len(pts)))
            if area2 < 0.0:
                pts.reverse()
            self.verts = tuple(pts)
            cx = sum(p[0] for p in pts) / len(pts)
            cz = sum(p[1] for p in pts) / len(pts)
            self._cx, self._cz = cx, cz
            edges = []
            min_h = float("inf")
            for i in range(len(pts)):
                ax, az = pts[i]
                bx, bz = pts[(i + 1) % len(pts)]
                ex, ez = bx - ax, bz - az
                len2 = ex * ex + ez * ez
                L = math.sqrt(len2)
                nx, nz = ez / L, -ex / L
                mx, mz = 0.5 * (ax + bx), 0.5 * (az + bz)
                if (mx - cx) * nx + (mz - cz) * nz < 0.0:
                    nx, nz = -nx, -nz
                edges.append((ax, az, bx, bz, ex, ez, len2, nx, nz))
                min_h = min(min_h, (ax - cx) * nx + (az - cz) * nz)
            self._edges = tuple(edges)
            self._min_half = max(0.0, min_h)
        elif self.shape == "cylinder":
            self._cx = 0.5 * (self.x0 + self.x1)
            self._cz = 0.5 * (self.z0 + self.z1)
            self._r = max(0.0, 0.5 * min(self.x1 - self.x0, self.z1 - self.z0))
            self._min_half = self._r
        else:
            self._cx = 0.5 * (self.x0 + self.x1)
            self._cz = 0.5 * (self.z0 + self.z1)
            self._min_half = max(0.0, 0.5 * min(self.x1 - self.x0, self.z1 - self.z0))

    @property
    def center(self):
        return ((self.x0 + self.x1) * 0.5, (self.z0 + self.z1) * 0.5)

    def top_at(self, x: float, z: float) -> float:
        if self.ramp_z is None:
            return self.top
        dz = self.z1 - self.z0
        if dz <= 1e-9:
            return self.top
        t = max(0.0, min(1.0, (z - self.z0) / dz))
        return self.ramp_z[0] + (self.ramp_z[1] - self.ramp_z[0]) * t

    def min_half_extent(self) -> float:
        return self._min_half

    def closest_xz(self, x: float, z: float) -> tuple[float, float, float, float, float]:
        """Return (cx, cz, nx, nz, sd): closest boundary point, outward normal, signed dist (>0 outside)."""
        if self.shape == "cylinder":
            dx, dz = x - self._cx, z - self._cz
            d = math.hypot(dx, dz)
            if d > 1e-6:
                nx, nz = dx / d, dz / d
            else:
                nx, nz = 1.0, 0.0
            return (self._cx + nx * self._r, self._cz + nz * self._r, nx, nz, d - self._r)

        if self.shape == "polygon":
            max_di = -float("inf")
            best_in = None
            inside = True
            for ax, az, _bx, _bz, _ex, _ez, _len2, nx, nz in self._edges:
                di = (x - ax) * nx + (z - az) * nz
                if di > 0.0:
                    inside = False
                if di > max_di:
                    max_di = di
                    best_in = (nx, nz, di)
            if inside and best_in is not None:
                nx, nz, di = best_in
                return (x - di * nx, z - di * nz, nx, nz, di)
            best_d2 = float("inf")
            best_out = (x, z, 1.0, 0.0)
            for ax, az, _bx, _bz, ex, ez, len2, enx, enz in self._edges:
                t = max(0.0, min(1.0, ((x - ax) * ex + (z - az) * ez) / len2))
                px, pz = ax + t * ex, az + t * ez
                dx, dz = x - px, z - pz
                d2 = dx * dx + dz * dz
                if d2 < best_d2:
                    best_d2 = d2
                    best_out = (px, pz, dx, dz, enx, enz)
            px, pz, dx, dz, enx, enz = best_out
            d = math.sqrt(best_d2)
            if d > 1e-9:
                return (px, pz, dx / d, dz / d, d)
            return (px, pz, enx, enz, 0.0)

        cx = min(max(x, self.x0), self.x1)
        cz = min(max(z, self.z0), self.z1)
        dx, dz = x - cx, z - cz
        d2 = dx * dx + dz * dz
        if d2 > 1e-9:
            d = math.sqrt(d2)
            return (cx, cz, dx / d, dz / d, d)
        pens = (
            (x - self.x0, (-1.0, 0.0), self.x0, z),
            (self.x1 - x, (1.0, 0.0), self.x1, z),
            (z - self.z0, (0.0, -1.0), x, self.z0),
            (self.z1 - z, (0.0, 1.0), x, self.z1),
        )
        pen, (nx, nz), bx, bz = min(pens, key=lambda item: item[0])
        return (bx, bz, nx, nz, -pen)

    def contains_xz(self, x: float, z: float, pad: float = 0.0) -> bool:
        if not (self.x0 - pad <= x <= self.x1 + pad and self.z0 - pad <= z <= self.z1 + pad):
            return False
        if self.shape == "cylinder":
            dx, dz = x - self._cx, z - self._cz
            rp = self._r + pad
            return dx * dx + dz * dz <= rp * rp
        if self.shape == "polygon":
            return self.closest_xz(x, z)[4] <= pad
        return True

    def contains(self, p, pad: float = 0.0) -> bool:
        return self.contains_xz(p[0], p[2], pad) and self.base - 0.01 <= p[1] <= self.top_at(p[0], p[2]) + pad

    def segment_hit(self, a, b, best: float = 1.0, pad: float = 0.0) -> float:
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        t0, t1 = 0.0, best
        # Y-slab clip first
        y_lo, y_hi = self.base - 0.01, self.top + pad
        if abs(d[1]) < 1e-9:
            if not (y_lo <= a[1] <= y_hi):
                return best
        else:
            u0, u1 = (y_lo - a[1]) / d[1], (y_hi - a[1]) / d[1]
            if u0 > u1:
                u0, u1 = u1, u0
            t0, t1 = max(t0, u0), min(t1, u1)
            if t0 > t1:
                return best

        if self.ramp_z is not None and (self.z1 - self.z0) > 1e-6:
            y_z0, y_z1 = self.ramp_z
            slope = (y_z1 - y_z0) / (self.z1 - self.z0)
            val0 = a[1] - (y_z0 + slope * (a[2] - self.z0)) - pad
            dv = d[1] - slope * d[2]
            if abs(dv) < 1e-12:
                if val0 > 0.0:
                    return best
            elif dv > 0.0:
                t1 = min(t1, -val0 / dv)
            else:
                t0 = max(t0, -val0 / dv)
            if t0 > t1:
                return best

        if self.shape == "cylinder":
            rx = self._r + pad
            ox, oz = a[0] - self._cx, a[2] - self._cz
            qa = d[0] * d[0] + d[2] * d[2]
            qb = 2.0 * (ox * d[0] + oz * d[2])
            qc = ox * ox + oz * oz - rx * rx
            if qa < 1e-12:
                return min(best, t0) if qc <= 0.0 else best
            disc = qb * qb - 4.0 * qa * qc
            if disc < 0.0:
                return best
            sq = math.sqrt(disc)
            t0 = max(t0, (-qb - sq) / (2.0 * qa))
            t1 = min(t1, (-qb + sq) / (2.0 * qa))
            return min(best, t0) if t0 <= t1 else best

        if self.shape == "polygon":
            for ax, az, _bx, _bz, _ex, _ez, _len2, nx, nz in self._edges:
                num = (a[0] - ax) * nx + (a[2] - az) * nz - pad
                den = d[0] * nx + d[2] * nz
                if abs(den) < 1e-12:
                    if num > 0.0:
                        return best
                elif den > 0.0:
                    t1 = min(t1, -num / den)
                else:
                    t0 = max(t0, -num / den)
                if t0 > t1:
                    return best
            return min(best, t0)

        for idx, lo, hi in ((0, self.x0 - pad, self.x1 + pad), (2, self.z0 - pad, self.z1 + pad)):
            if abs(d[idx]) < 1e-9:
                if not (lo <= a[idx] <= hi):
                    return best
            else:
                u0, u1 = (lo - a[idx]) / d[idx], (hi - a[idx]) / d[idx]
                if u0 > u1:
                    u0, u1 = u1, u0
                t0, t1 = max(t0, u0), min(t1, u1)
                if t0 > t1:
                    return best
        return min(best, t0)


def _cyl(cx: float, cz: float, r: float, top: float, kind: str = "pillar", base: float = 0.0) -> Box:
    return Box(cx - r, cx + r, cz - r, cz + r, top, kind=kind, base=base, shape="cylinder")


def _reg_poly(
    cx: float,
    cz: float,
    r: float,
    sides: int,
    top: float,
    kind: str = "wall",
    base: float = 0.0,
    rot_deg: float = 0.0,
    decal_top: float | None = None,
) -> Box:
    a0 = math.radians(rot_deg)
    step = 2.0 * math.pi / sides
    verts = tuple((cx + r * math.cos(a0 + i * step), cz + r * math.sin(a0 + i * step)) for i in range(sides))
    return Box(0.0, 0.0, 0.0, 0.0, top, kind=kind, base=base, shape="polygon", verts=verts, decal_top=decal_top)


def _poly(verts: tuple[tuple[float, float], ...], top: float, kind: str = "wall", base: float = 0.0) -> Box:
    return Box(0.0, 0.0, 0.0, 0.0, top, kind=kind, base=base, shape="polygon", verts=verts)


def _ramp_z(
    x0: float,
    x1: float,
    z0: float,
    z1: float,
    y_z0: float,
    y_z1: float,
    kind: str = "wall",
    base: float = 0.0,
) -> Box:
    return Box(x0, x1, z0, z1, max(y_z0, y_z1), kind=kind, base=base, ramp_z=(y_z0, y_z1))


def default_layout() -> list[Box]:
    """Walls and pillars around the duel circle: cover, climbing and high ground."""
    boxes = []
    for sx in (-1, 1):
        for sz in (-1, 1):                                   # four tall pillars
            cx, cz = sx * 8.5, sz * 8.5
            boxes.append(Box(cx - 0.8, cx + 0.8, cz - 0.8, cz + 0.8, 5.0, "pillar"))
    for sz in (-1, 1):                                       # long walls front / back
        boxes.append(Box(-4.0, 4.0, sz * 11.5 - 0.4, sz * 11.5 + 0.4, 3.5, "wall"))
    for sx in (-1, 1):                                       # side walls
        boxes.append(Box(sx * 12.5 - 0.4, sx * 12.5 + 0.4, -3.0, 3.0, 3.0, "wall"))
    return boxes


def lava_riverside_layout() -> list[Box]:
    """Tactical obstacles matching the sculpted 3D Riverside Lava Arena."""
    braziers = (
        (-8.5, 12.0, 1.92),
        (8.5, 12.0, 2.44),
        (-8.5, -12.0, 2.41),
        (8.5, -12.0, 2.01),
    )
    boxes: list[Box] = []
    for cx, cz, y0 in braziers:
        boxes.append(Box(cx - 0.65, cx + 0.65, cz - 0.65, cz + 0.65, y0 + 0.45, "pillar", base=y0 - 0.80))
        boxes.append(Box(cx - 0.40, cx + 0.40, cz - 0.40, cz + 0.40, y0 + 1.45, "pillar", base=y0 + 0.45))
        boxes.append(Box(cx - 0.70, cx + 0.70, cz - 0.70, cz + 0.70, y0 + 2.05, "pillar", base=y0 + 1.45))
    for cx, cz in ((-5.80, 4.00), (5.80, -4.00)):
        boxes.append(Box(cx - 0.55, cx + 0.55, cz - 0.55, cz + 0.55, 0.29, "pillar", base=-0.35))
        boxes.append(Box(cx - 0.38, cx + 0.38, cz - 0.38, cz + 0.38, 2.29, "pillar", base=0.29))
    boxes.extend([
        # Boulder_SW_Cover (2 tiers)
        _poly(((-7.38, 7.39), (-7.00, 6.01), (-5.97, 6.18), (-5.49, 7.45), (-5.46, 8.09), (-6.55, 8.28)),
              0.83, "wall", base=-0.10),
        _poly(((-6.78, 6.39), (-6.31, 6.31), (-5.97, 6.86), (-5.69, 8.27), (-6.27, 8.30), (-7.29, 7.56)),
              1.40, "wall", base=0.83),
        # Boulder_NE_Cover (2 tiers)
        _poly(((5.54, -7.35), (6.51, -8.24), (7.13, -8.41), (7.56, -7.40), (6.48, -6.33), (5.52, -6.60)),
              0.99, "wall", base=0.20),
        _poly(((6.05, -7.64), (7.11, -8.22), (7.52, -7.67), (7.04, -6.63), (6.60, -6.51), (5.79, -6.99)),
              1.40, "wall", base=0.99),
        # Steppable exposed boulder tops (buried crags omitted)
        _poly(((-13.88, -9.35), (-12.46, -9.43), (-12.00, -8.88), (-12.06, -8.12), (-12.35, -7.60), (-13.48, -7.78)),
              1.32, "wall", base=0.70),   # Boulder_NW_Flank
        _poly(((11.95, 8.08), (12.34, 7.55), (13.44, 7.64), (13.84, 9.31), (13.18, 9.53), (12.15, 9.35)),
              1.32, "wall", base=0.60),   # Boulder_SE_Flank
        _poly(((-3.54, -10.78), (-2.77, -11.15), (-1.77, -10.81), (-1.43, -10.24), (-1.95, -9.85), (-2.98, -10.08)),
              0.84, "wall", base=0.10),   # Boulder_N_Mid
    ])
    return boxes


def lava_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the 3D Imperial Palace Lava Arena model."""
    boxes: list[Box] = []
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx * 8.0, sz * 8.0
            boxes.append(Box(cx - 0.90, cx + 0.90, cz - 0.90, cz + 0.90, 0.45, "pillar", base=0.0))
            boxes.append(_cyl(cx, cz, 0.62, 5.20, "pillar", base=0.45))
            boxes.append(Box(cx - 0.95, cx + 0.95, cz - 0.95, cz + 0.95, 5.65, "pillar", base=5.20))
    boxes.extend([
        Box(-15.40, -14.40, -12.00, 12.00, 3.20, "wall"),   # Wall_West
        Box(14.40, 15.40, -12.00, 12.00, 3.20, "wall"),     # Wall_East
        Box(-12.00, 12.00, -15.60, -14.60, 3.60, "wall"),   # Wall_North
        Box(-12.00, -3.50, 14.60, 15.60, 3.20, "wall"),     # Wall_South_W
        Box(3.50, 12.00, 14.60, 15.60, 3.20, "wall"),       # Wall_South_E
        Box(-14.35, -13.65, -10.50, 10.50, 0.08, "wall"),   # Lava_Channel_W
        Box(13.65, 14.35, -10.50, 10.50, 0.08, "wall"),     # Lava_Channel_E
        # Throne (4 stepped tiers)
        Box(-3.20, 3.20, -14.00, -11.00, 0.35, "wall", base=0.0),    # Throne_Dais_1
        Box(-2.40, 2.40, -13.90, -11.60, 0.70, "wall", base=0.35),   # Throne_Dais_2
        Box(-0.90, 0.90, -13.50, -12.20, 1.35, "wall", base=0.70),   # Throne_Seat
        Box(-1.05, 1.05, -13.75, -13.15, 3.15, "wall", base=1.35),   # Throne_Back+Crown
    ])
    for cx in (-4.20, 4.20):
        boxes.append(Box(cx - 0.45, cx + 0.45, -12.25, -11.35, 0.90, "pillar", base=0.0))
        boxes.append(_cyl(cx, -11.80, 0.18, 1.47, "pillar", base=0.90))
    for cx in (-12.20, 12.20):
        for cz in (-12.20, 12.20):
            boxes.append(Box(cx - 0.65, cx + 0.65, cz - 0.65, cz + 0.65, 0.20, "pillar", base=0.0))
            boxes.append(_cyl(cx, cz, 0.50, 1.65, "pillar", base=0.20))
    return boxes


def lava_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the sculpted 3D Scarred Land Lava Arena."""
    boxes: list[Box] = [
        Box(-10.75, -8.25, -5.97, -5.03, 2.22, "wall", base=0.25),   # Barricade_NW
        Box(8.25, 10.75, 5.03, 5.97, 2.97, "wall", base=1.00),       # Barricade_SE
        Box(-6.16, -2.84, 11.03, 11.97, 2.55, "wall", base=0.55),    # Barricade_S
        Box(2.84, 6.16, -11.97, -11.03, 3.25, "wall", base=1.10),    # Barricade_N
        _poly(((-7.48, -5.67), (-7.46, -5.88), (-6.40, -6.33), (-6.24, -6.19), (-6.16, -5.74), (-7.20, -5.30)),
              0.57, "wall", base=0.10),                              # Supply_Crate_NW (steppable)
        _cyl(-3.00, 9.50, 0.48, 1.15, "pillar", base=-0.15),         # Supply_Barrel_S
        _cyl(2.99, -9.50, 0.48, 1.15, "pillar", base=0.15),          # Supply_Barrel_N
    ]
    for cx, cz, y0 in ((-12.8, 12.8, 3.14), (12.8, 12.8, 3.45), (-12.8, -12.8, 3.29), (12.8, -12.8, 3.10)):
        boxes.append(Box(cx - 0.55, cx + 0.55, cz - 0.55, cz + 0.55, y0 + 0.40, "pillar", base=y0 - 0.60))
        boxes.append(_cyl(cx, cz, 0.12, y0 + 4.80, "pillar", base=y0 + 0.40))
    return boxes


def sea_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the Sunken Nautilus Colonnade Imperial Palace Sea Arena."""
    boxes: list[Box] = [
        _reg_poly(0.0, 0.0, 4.60, 8, 0.22, "wall", base=0.0, rot_deg=0.0),  # Sanctuary_Dais_Lower
        Box(-11.20, -6.40, -1.25, 1.25, 0.36, "wall"),       # West Hydro-Pool Footbridge (steppable)
        Box(-11.00, -6.60, -5.20, -1.60, 0.28, "wall"),      # West Hydro-Pool Curb N (steppable)
        Box(-11.00, -6.60, 1.60, 5.20, 0.28, "wall"),        # West Hydro-Pool Curb S (steppable)
        Box(6.40, 11.20, -1.25, 1.25, 0.36, "wall"),         # East Hydro-Pool Footbridge (steppable)
        Box(6.60, 11.00, -5.20, -1.60, 0.28, "wall"),        # East Hydro-Pool Curb N (steppable)
        Box(6.60, 11.00, 1.60, 5.20, 0.28, "wall"),          # East Hydro-Pool Curb S (steppable)
    ]
    nautilus = (
        (10.53, -4.36), (4.36, -10.53), (-4.36, -10.53), (-10.53, -4.36),
        (-10.53, 4.36), (-4.36, 10.53), (4.36, 10.53), (10.53, 4.36),
    )
    for cx, cz in nautilus:
        boxes.append(_reg_poly(cx, cz, 1.05, 8, 0.55, "pillar", base=0.0))
        boxes.append(_cyl(cx, cz, 0.58, 5.75, "pillar", base=0.55))
        boxes.append(_reg_poly(cx, cz, 0.95, 8, 6.20, "pillar", base=5.75))
    boxes.extend([
        Box(-3.80, 3.80, -11.20, -10.20, 0.42, "wall"),              # North Altar Step (steppable)
        Box(-3.40, 3.40, -14.40, -11.20, 0.85, "wall"),              # North Leviathan Altar
        Box(-0.55, 0.45, -13.90, -12.50, 2.50, "pillar", base=0.85),  # Leviathan_Whale_Center stem
        Box(-1.35, 1.35, -14.80, -10.80, 3.94, "pillar", base=2.50),  # Leviathan_Whale_Center body
        Box(-3.20, -1.65, -13.05, -12.00, 2.15, "pillar", base=0.85),  # Leviathan_Ray_L
        Box(1.80, 3.05, -13.25, -12.10, 2.15, "pillar", base=0.85),    # Leviathan_Ray_R
        Box(-4.65, -2.95, 11.80, 13.40, 4.80, "pillar"),             # South Gate Pier W
        Box(2.95, 4.65, 11.80, 13.40, 4.80, "pillar"),               # South Gate Pier E
        Box(-4.80, 4.80, 11.80, 13.40, 5.65, "wall", base=4.80),     # South Gate Lintel
    ])
    for cx in (-4.00, 4.00):
        for cz in (10.80, -10.60):
            boxes.append(Box(cx - 0.23, cx + 0.23, cz - 0.23, cz + 0.23, 0.80, "pillar", base=0.0))
    return boxes


def sea_riverside_layout() -> list[Box]:
    """Tactical obstacles matching the Smuggler's Sandbar Archipelago Riverside Sea Arena."""
    return [
        # Smuggler_Pier_0 (North bridge: gently sloped ramp + flat plank deck)
        _ramp_z(1.44, 2.14, -6.50, -5.70, 0.28, 0.67, "wall", base=-0.36),
        Box(1.44, 2.15, -5.70, -2.10, 0.67, "wall", base=-0.36),
        # Smuggler_Pier_1 (South bridge: gently sloped ramp + flat plank deck)
        _ramp_z(-4.96, -4.25, 1.70, 2.50, 0.22, 0.42, "wall", base=-0.61),
        Box(-4.96, -4.24, 2.50, 6.10, 0.42, "wall", base=-0.61),
        # Headland_Rock_0/1/2 (steppable coastal rock outcrops)
        _poly(((-12.01, -11.15), (-11.48, -11.24), (-9.83, -11.14), (-9.25, -10.24), (-9.92, -9.96), (-12.27, -10.04)),
              2.50, "wall", base=2.00),
        _poly(((10.27, 9.49), (10.77, 9.40), (12.31, 9.50), (12.85, 10.33), (12.22, 10.60), (10.03, 10.52)),
              2.38, "wall", base=1.90),
        _poly(((-7.14, -10.22), (-6.72, -10.29), (-5.45, -10.22), (-5.00, -9.52), (-5.52, -9.31), (-7.34, -9.37)),
              1.18, "wall", base=0.78),
        # Coastal_Tree_0/1 (woody trunk cores only)
        _cyl(-12.30, -11.95, 0.45, 4.20, "pillar", base=1.90),
        _cyl(11.95, 11.70, 0.45, 3.95, "pillar", base=1.80),
        # Smuggler props
        Box(-8.48, -7.92, 7.17, 8.43, 0.10, "wall", base=-0.43),      # Smuggler_Crate_A (steppable)
        _cyl(9.15, -7.65, 0.14, 0.27, "pillar", base=-0.10),          # Smuggler_Barrels_A 1 (steppable)
        _cyl(8.31, -7.65, 0.14, 0.27, "pillar", base=-0.10),          # Smuggler_Barrels_A 2 (steppable)
        Box(-10.05, -8.95, 8.49, 9.11, 0.50, "wall", base=-0.24),     # Smuggler_Treasure_Chest (steppable)
        Box(6.22, 9.38, 4.22, 4.86, 1.12, "wall", base=0.34),         # Lagoon_Driftwood_E
        Box(3.98, 4.42, -4.63, -4.19, 0.80, "pillar", base=-0.05),    # Pier_Lantern_A
        Box(-6.72, -6.28, 4.77, 5.21, 0.26, "pillar", base=-0.57),    # Pier_Lantern_B (steppable)
    ]


def sea_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the Abyssal Reef Ruin Scarred Land Sea Arena."""
    return [
        # NW_Bastion_Cannon (carriage + barrel)
        Box(-11.06, -9.34, -11.40, -9.48, 2.18, "wall", base=1.55),
        Box(-10.44, -9.54, -11.35, -8.20, 2.71, "wall", base=2.08),
        Box(9.67, 10.33, 8.48, 9.93, 2.00, "wall", base=1.35),        # SE_Bastion_Crate (steppable)
        Box(10.82, 11.97, 10.09, 10.71, 2.21, "wall", base=1.40),     # SE_Bastion_Chest
        # Reef_Boulder_0 (2 tiers)
        _poly(((8.78, -9.33), (9.67, -10.63), (10.75, -10.18), (10.84, -8.59), (10.65, -7.86), (9.42, -7.99)),
              0.81, "wall", base=-0.24),
        _poly(((8.79, -9.06), (9.76, -10.15), (10.34, -10.09), (10.52, -9.29), (10.36, -7.73), (9.76, -7.85)),
              1.41, "wall", base=0.81),
        # Reef_Boulder_1 (2 tiers)
        _poly(((-6.67, -11.46), (-5.91, -12.68), (-5.01, -12.27), (-4.93, -10.99), (-5.09, -10.38), (-6.12, -10.50)),
              2.95, "wall", base=2.00),
        _poly(((-6.64, -11.38), (-5.89, -12.24), (-5.37, -12.28), (-5.20, -11.57), (-5.33, -10.27), (-5.84, -10.38)),
              3.44, "wall", base=2.95),
        # Reef_Boulder_2 (2 tiers)
        _poly(((4.61, 11.68), (5.41, 10.55), (6.24, 10.89), (6.40, 12.33), (6.24, 12.96), (5.17, 12.84)),
              2.51, "wall", base=1.55),
        _poly(((4.62, 11.92), (5.47, 10.98), (5.95, 10.99), (6.12, 11.72), (5.99, 13.08), (5.46, 12.97)),
              3.02, "wall", base=2.51),
        # Sunken_Reef_Stump (2 steppable concentric tiers)
        _cyl(-5.20, 10.60, 0.78, 0.25, "pillar", base=-0.20),
        _cyl(-5.28, 10.60, 0.35, 0.49, "pillar", base=0.25),
    ]


def sky_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the Astral Bagua Observatory Imperial Palace Sky Arena."""
    boxes: list[Box] = [
        _reg_poly(0.0, 0.0, 4.70, 8, 0.24, "wall", base=0.0, rot_deg=0.0, decal_top=0.33),  # Bagua_Octagon_Dais
    ]
    obelisks = (
        (11.20, 0.0), (5.60, -9.70), (-5.60, -9.70),
        (-11.20, 0.0), (-5.60, 9.70), (5.60, 9.70),
    )
    for cx, cz in obelisks:
        boxes.append(_reg_poly(cx, cz, 0.95, 6, 0.48, "pillar", base=0.0, rot_deg=30.0))
        boxes.append(_cyl(cx, cz, 0.30, 1.05, "pillar", base=0.44))
        boxes.append(_reg_poly(cx, cz, 0.50, 6, 3.35, "pillar", base=1.05, rot_deg=30.0))
        boxes.append(_reg_poly(cx, cz, 0.32, 6, 5.65, "pillar", base=3.35, rot_deg=30.0))
    boxes.extend([
        Box(-11.10, -6.50, -4.30, -0.10, 0.42, "wall"),      # West Conservatory Terrace (steppable)
        Box(6.50, 11.10, 0.10, 4.30, 0.42, "wall"),          # East Conservatory Terrace (steppable)
        Box(-3.80, 3.80, -11.60, -10.60, 0.36, "wall"),      # North Orrery Step (steppable)
        Box(-3.20, 3.20, -14.30, -11.60, 0.72, "wall"),      # North Orrery Plinth
        _cyl(-2.30, -12.60, 0.42, 2.35, "pillar", base=0.70),  # Observatory_Bust_L
        _cyl(2.30, -12.60, 0.42, 2.35, "pillar", base=0.70),   # Observatory_Bust_R
    ])
    return boxes


def sky_riverside_layout() -> list[Box]:
    """Tactical obstacles matching the Glacial Sky-Fjord Riverside Sky Arena."""
    return [
        # Prismatic_Ice_Spire_0..3 (3 tapered/leaning tiers each)
        _cyl(-10.56, -8.07, 0.82, 2.80, "pillar", base=0.95),
        _cyl(-10.68, -7.80, 0.65, 4.44, "pillar", base=2.80),
        _cyl(-10.76, -7.60, 0.30, 4.95, "pillar", base=4.44),
        _cyl(11.15, -9.05, 0.76, 2.85, "pillar", base=1.10),
        _cyl(11.44, -9.16, 0.60, 4.38, "pillar", base=2.85),
        _cyl(11.67, -9.25, 0.28, 4.85, "pillar", base=4.38),
        _cyl(-11.08, 7.82, 0.78, 1.60, "pillar", base=0.00),
        _cyl(-10.83, 7.85, 0.62, 3.01, "pillar", base=1.60),
        _cyl(-10.64, 7.87, 0.28, 3.45, "pillar", base=3.01),
        _cyl(10.48, 8.38, 0.84, 1.90, "pillar", base=0.00),
        _cyl(10.28, 8.16, 0.66, 3.45, "pillar", base=1.90),
        _cyl(10.10, 7.98, 0.30, 3.95, "pillar", base=3.45),
        # Fjord_Ice_Islet_0/1 (exact octagons)
        _reg_poly(-8.20, 1.20, 2.05, 8, 0.30, "wall", base=-0.15),
        _reg_poly(8.40, -1.50, 2.05, 8, 0.30, "wall", base=-0.15),
        # North_Alpine_Guardian (base mound + torso + head)
        Box(-1.50, 1.50, -13.75, -10.90, 3.05, "wall", base=2.35),
        Box(-0.85, 0.78, -12.20, -10.70, 4.90, "pillar", base=3.05),
        Box(-0.35, 0.65, -11.85, -11.00, 5.95, "pillar", base=4.90),
        # Alpine_Boulder_0 (2 tiers)
        _poly(((-7.67, -10.16), (-6.91, -11.38), (-6.01, -10.97), (-5.93, -9.69), (-6.09, -9.08), (-7.12, -9.20)),
              2.67, "wall", base=1.75),
        _poly(((-7.64, -10.08), (-6.89, -10.94), (-6.37, -10.98), (-6.20, -10.27), (-6.33, -8.97), (-6.84, -9.08)),
              3.15, "wall", base=2.67),
        # Alpine_Boulder_1 (2 tiers)
        _poly(((5.98, 10.39), (6.72, 9.35), (7.56, 9.77), (7.63, 10.99), (7.48, 11.57), (6.50, 11.46)),
              1.69, "wall", base=0.80),
        _poly(((5.99, 10.61), (6.71, 9.79), (7.24, 9.79), (7.37, 10.43), (7.25, 11.68), (6.76, 11.58)),
              2.16, "wall", base=1.69),
        # Alpine_Fir_0..3 (thin trunk cylinders)
        _cyl(-13.19, -11.89, 0.22, 6.20, "pillar", base=2.30),
        _cyl(13.01, -11.28, 0.22, 5.75, "pillar", base=2.05),
        _cyl(-13.49, 11.92, 0.21, 4.65, "pillar", base=1.00),
        _cyl(13.41, 12.12, 0.22, 4.25, "pillar", base=0.45),
        # Bridge_Lantern_W/E
        Box(-3.03, -2.57, -3.44, -2.96, 0.72, "pillar", base=-0.15),
        Box(2.57, 3.03, 2.96, 3.44, 0.70, "pillar", base=-0.15),
    ]


def sky_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the Shattered Mesa Citadel Scarred Land Sky Arena."""
    return [
        # NW_Mesa_Cannon (carriage + barrel)
        Box(-10.46, -8.74, -10.40, -8.48, 2.84, "wall", base=2.20),
        Box(-9.84, -8.94, -10.35, -7.20, 3.37, "wall", base=2.74),
        Box(-11.72, -11.08, -7.90, -6.50, 2.95, "wall", base=2.30),    # NW_Mesa_Ammo_Crate (steppable)
        # Mesa_Rock_0 (3-tier 360-deg climbable boulder, center=(9.99,-9.59), ground=0.09, top=2.80)
        _poly(((8.50, -10.52), (9.94, -10.93), (10.47, -10.65), (11.30, -9.50), (11.31, -8.93), (9.91, -8.19), (8.64, -9.69)),
              1.07, "wall", base=-0.06),
        _poly(((8.66, -9.73), (8.86, -10.31), (10.47, -10.63), (11.28, -9.49), (11.29, -9.13), (10.53, -8.51), (9.78, -8.21)),
              1.99, "wall", base=1.07),
        _poly(((9.17, -9.57), (9.35, -10.21), (10.61, -10.33), (11.27, -9.28), (10.80, -8.74), (10.15, -8.49), (9.71, -8.69)),
              2.80, "wall", base=1.99),
        # Mesa_Rock_1 (3-tier 360-deg climbable boulder, center=(-9.71,9.64), ground=0.99, top=3.51)
        _poly(((-11.06, 9.73), (-10.40, 8.71), (-9.81, 8.32), (-9.22, 8.68), (-8.37, 9.72), (-9.84, 10.96), (-10.74, 10.35)),
              1.89, "wall", base=0.84),
        _poly(((-11.03, 9.74), (-10.36, 8.74), (-9.81, 8.34), (-8.43, 9.49), (-9.47, 10.65), (-10.03, 10.72), (-10.99, 10.04)),
              2.75, "wall", base=1.89),
        _poly(((-11.05, 9.82), (-9.91, 8.37), (-9.22, 8.73), (-8.61, 9.32), (-8.64, 9.82), (-9.44, 10.36), (-10.14, 10.52)),
              3.51, "wall", base=2.75),
        # Mesa_Rock_2 (3-tier 360-deg climbable boulder, center=(-2.27,-11.65), ground=0.21, top=2.56)
        _poly(((-3.70, -11.82), (-2.63, -12.86), (-1.31, -12.50), (-1.20, -11.25), (-1.42, -10.68), (-1.90, -10.57), (-2.95, -10.81)),
              1.05, "wall", base=0.06),
        _poly(((-3.58, -12.01), (-2.32, -12.69), (-1.78, -12.50), (-1.34, -11.18), (-1.55, -10.65), (-2.95, -10.84), (-3.56, -11.50)),
              1.85, "wall", base=1.05),
        _poly(((-3.36, -11.71), (-3.14, -11.94), (-2.05, -12.29), (-1.65, -11.86), (-1.67, -10.82), (-1.82, -10.64), (-2.62, -10.80)),
              2.56, "wall", base=1.85),
        # Mesa_QuiverTree_0..2 (thin trunk cylinders)
        _cyl(-12.99, -12.28, 0.21, 6.00, "pillar", base=2.40),
        _cyl(12.21, -11.48, 0.19, 3.30, "pillar", base=-0.10),
        _cyl(-12.59, 11.53, 0.20, 4.55, "pillar", base=1.05),
        Box(0.92, 3.88, 10.44, 11.16, 0.49, "wall", base=-0.25),      # Crater_Bleached_Trunk (steppable)
    ]


@dataclass
class Terrain:
    boxes: list[Box] = field(default_factory=default_layout)
    version: int = 0                         # bumps when a structure is added (render rebuild)
    height_fn: Callable[[float, float], float] | None = None
    water_fn: Callable[[float, float], float | None] | None = None
    water_above_height: bool = True
    lava_fn: Callable[[float, float], float | None] | None = None
    lava_sites: tuple[tuple[float, float, float], ...] = ()
    _decal_grid: list[float | None] | None = field(default=None, init=False, repr=False)
    _decal_cell_max: list[float] | None = field(default=None, init=False, repr=False)
    _decal_cache_key: tuple[int, int] | None = field(default=None, init=False, repr=False)
    _decal_boxes: tuple | None = field(default=None, init=False, repr=False)

    @classmethod
    def for_arena(cls, arena, env=None) -> "Terrain":
        from ..render.environment import Env
        from ..game.arena import Arena
        e = Env.parse(env) if env is not None else None
        a = Arena(arena) if isinstance(arena, str) else arena
        table = {
            (Env.LAVA, Arena.RIVERSIDE): (lava_riverside_layout, riverside_lava_height, None, riverside_lava_hazard, LAVA_RIVERSIDE_PITS),
            (Env.LAVA, Arena.IMPERIAL_PALACE): (lava_imperial_palace_layout, None, None, None, ()),
            (Env.LAVA, Arena.BATTLE_SCARRED_LAND): (lava_battle_scarred_land_layout, scarred_land_lava_height, None, scarred_land_lava_hazard, LAVA_SCARRED_PITS),
            (Env.SEA, Arena.IMPERIAL_PALACE): (sea_imperial_palace_layout, None, imperial_palace_sea_water, None, ()),
            (Env.SEA, Arena.RIVERSIDE): (sea_riverside_layout, riverside_sea_height, riverside_sea_water, None, ()),
            (Env.SEA, Arena.BATTLE_SCARRED_LAND): (sea_battle_scarred_land_layout, scarred_land_sea_height, scarred_land_sea_water, None, ()),
            (Env.SKY, Arena.IMPERIAL_PALACE): (sky_imperial_palace_layout, None, None, None, ()),
            (Env.SKY, Arena.RIVERSIDE): (sky_riverside_layout, riverside_sky_height, None, None, ()),
            (Env.SKY, Arena.BATTLE_SCARRED_LAND): (sky_battle_scarred_land_layout, scarred_land_sky_height, None, None, ()),
        }
        entry = table.get((e, a))
        if entry is not None:
            layout_fn, hfn, wfn, lfn, lsites = entry
            water_above = (e, a) not in (
                (Env.SEA, Arena.RIVERSIDE),
                (Env.SEA, Arena.BATTLE_SCARRED_LAND),
            )
            t = cls(boxes=layout_fn(), height_fn=hfn, water_fn=wfn, water_above_height=water_above,
                    lava_fn=lfn, lava_sites=lsites)
        else:
            t = cls(boxes=default_layout())
        t._ensure_decal_cache()
        return t

    def towers(self) -> list[Box]:
        return [b for b in self.boxes if b.kind == "tower"]

    def add_tower(self, x: float, z: float) -> Box:
        """Elephant special (19.5): a permanent watchtower; the oldest of more than 4 goes."""
        base = self.surface_y(x, z)
        t = Box(x - TOWER_HALF, x + TOWER_HALF, z - TOWER_HALF, z + TOWER_HALF,
                base + TOWER_TOP, "tower", base=base - 0.2)
        towers = self.towers()
        if len(towers) >= MAX_TOWERS:
            self.boxes.remove(towers[0])
        self.boxes.append(t)
        self.version += 1
        return t

    # -- continuous heightfield & slope queries ------------------------------------
    def surface_y(self, x: float, z: float) -> float:
        """Continuous ground mesh elevation at (x, z)."""
        if self.height_fn is None:
            return 0.0
        return self.height_fn(x, z)

    def water_level(self, x: float, z: float) -> float | None:
        """Water surface Y at (x, z), or None when dry land / non-water arena."""
        if self.water_fn is None:
            return None
        return self.water_fn(x, z)

    def in_water(self, x: float, y: float, z: float, depth_pad: float = 0.18) -> float | None:
        """Return water surface Y if a body/feet at (x, y, z) is touching water (not on a dry pier/tower above it)."""
        wy = self.water_level(x, z)
        if wy is None or y > wy + depth_pad:
            return None
        for b in self.boxes:
            if b.contains_xz(x, z, FIGHTER_RADIUS * 0.5):
                top = b.top_at(x, z)
                if top > wy + 0.05 and y >= top - 0.15:
                    return None
        return wy

    def lava_level(self, x: float, z: float) -> float | None:
        """Molten lava pit surface Y at (x, z), or None on safe rock/bridges."""
        if self.lava_fn is None:
            return None
        return self.lava_fn(x, z)

    def in_lava(self, x: float, y: float, z: float, depth_pad: float = 0.30) -> float | None:
        """Return molten lava surface Y if a fighter at (x, y, z) is touching an exposed lava pit/crater."""
        ly = self.lava_level(x, z)
        if ly is None or y > ly + depth_pad:
            return None
        for b in self.boxes:
            if b.contains_xz(x, z, FIGHTER_RADIUS * 0.5):
                top = b.top_at(x, z)
                if top > ly + 0.05 and y >= top - 0.15:
                    return None
        return ly

    def lava_hazard_sites(self) -> tuple[tuple[float, float, float], ...]:
        """World (x, y, z) centers of exposed molten lava pits/holes for warning markers."""
        return self.lava_sites

    @staticmethod
    def _effective_box_top(b: Box, x: float | None = None, z: float | None = None) -> float:
        if b.decal_top is not None:
            return b.decal_top
        if x is not None and z is not None:
            return b.top_at(x, z)
        return b.top

    def floor_y(
        self,
        x: float,
        z: float,
        *,
        include_water: bool = True,
        pad: float = 0.0,
        max_step: float = STEP_UP,
    ) -> float:
        """Walkable surface or low platform/water elevation at (x, z) for ground VFX, targeting & pickups."""
        g = self.surface_y(x, z)
        if include_water and self.water_above_height and self.water_fn is not None:
            wy = self.water_fn(x, z)
            if wy is not None and wy > g:
                g = wy
        for b in self.boxes:
            if not (b.x0 - pad <= x <= b.x1 + pad and b.z0 - pad <= z <= b.z1 + pad):
                continue
            if b.base > g + max_step:
                continue
            if b.decal_top is not None or b.ramp_z is None:
                top = b.decal_top if b.decal_top is not None else b.top
                if top <= g or top > g + max_step:
                    continue
                if b.contains_xz(x, z, pad):
                    g = top
            elif b.contains_xz(x, z, pad):
                top = b.top_at(x, z)
                if g < top <= g + max_step:
                    g = top
        return g

    def _ensure_decal_cache(self) -> None:
        key = (self.version, len(self.boxes))
        if self._decal_cache_key == key and self._decal_grid is not None:
            return
        self._decal_cache_key = key
        pad = 0.45
        entries = []
        for b in self.boxes:
            static_top = (
                b.decal_top
                if b.decal_top is not None
                else (b.top if b.ramp_z is None else None)
            )
            entries.append((b, b.x0 - pad, b.x1 + pad, b.z0 - pad, b.z1 + pad, b.base, static_top))
        self._decal_boxes = tuple(entries)

        can_prebake = (self.height_fn is None) or (np is not None and self.height_fn in _NP_HEIGHT_BUILDERS)
        if not can_prebake:
            self._decal_grid = [None] * (_DECAL_GRID_N * _DECAL_GRID_N)
            self._decal_cell_max = None
            return

        if self.height_fn is None:
            grid = [0.0] * (_DECAL_GRID_N * _DECAL_GRID_N)
        else:
            grid = _get_base_height_lattice(self.height_fn).copy()

        if self.water_above_height and self.water_fn is not None:
            wfn = self.water_fn
            if wfn is imperial_palace_sea_water:
                for ix in range(_DECAL_GRID_N):
                    px = _DECAL_GRID_MIN + ix * _DECAL_GRID_STEP
                    if 6.9 <= abs(px) <= 10.7:
                        row_off = ix * _DECAL_GRID_N
                        for iz in range(_DECAL_GRID_N):
                            pz = _DECAL_GRID_MIN + iz * _DECAL_GRID_STEP
                            if 1.85 <= abs(pz) <= 4.95 and 0.31 > grid[row_off + iz]:
                                grid[row_off + iz] = 0.31
            else:
                for ix in range(_DECAL_GRID_N):
                    px = _DECAL_GRID_MIN + ix * _DECAL_GRID_STEP
                    row_off = ix * _DECAL_GRID_N
                    for iz in range(_DECAL_GRID_N):
                        pz = _DECAL_GRID_MIN + iz * _DECAL_GRID_STEP
                        wy = wfn(px, pz)
                        if wy is not None and wy > grid[row_off + iz]:
                            grid[row_off + iz] = wy

        max_step = 0.95
        for b, x0p, x1p, z0p, z1p, base, static_top in self._decal_boxes:
            ix0 = max(0, math.floor((x0p - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            ix1 = min(_DECAL_GRID_N - 1, math.ceil((x1p - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            iz0 = max(0, math.floor((z0p - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            iz1 = min(_DECAL_GRID_N - 1, math.ceil((z1p - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            if ix0 > ix1 or iz0 > iz1:
                continue
            for ix in range(ix0, ix1 + 1):
                px = _DECAL_GRID_MIN + ix * _DECAL_GRID_STEP
                if not (x0p <= px <= x1p):
                    continue
                row_off = ix * _DECAL_GRID_N
                for iz in range(iz0, iz1 + 1):
                    pz = _DECAL_GRID_MIN + iz * _DECAL_GRID_STEP
                    if not (z0p <= pz <= z1p):
                        continue
                    idx = row_off + iz
                    g = grid[idx]
                    if base > g + max_step:
                        continue
                    if static_top is not None:
                        if static_top <= g or static_top > g + max_step:
                            continue
                        if b.contains_xz(px, pz, pad):
                            grid[idx] = static_top
                    elif b.contains_xz(px, pz, pad):
                        top = b.top_at(px, pz)
                        if g < top <= g + max_step:
                            grid[idx] = top

        self._decal_grid = grid
        if np is not None:
            arr = np.asarray(grid, dtype=np.float64).reshape((_DECAL_GRID_N, _DECAL_GRID_N))
            cmax = np.maximum(
                np.maximum(arr[:-1, :-1], arr[1:, :-1]),
                np.maximum(arr[:-1, 1:], arr[1:, 1:]),
            )
            self._decal_cell_max = cmax.ravel().tolist()
        else:
            cmax = [0.0] * (_DECAL_CELL_N * _DECAL_CELL_N)
            for ix in range(_DECAL_CELL_N):
                r0 = ix * _DECAL_GRID_N
                r1 = r0 + _DECAL_GRID_N
                co = ix * _DECAL_CELL_N
                for iz in range(_DECAL_CELL_N):
                    a0 = grid[r0 + iz]
                    a1 = grid[r1 + iz]
                    a2 = grid[r0 + iz + 1]
                    a3 = grid[r1 + iz + 1]
                    m = a0 if a0 > a1 else a1
                    if a2 > m:
                        m = a2
                    if a3 > m:
                        m = a3
                    cmax[co + iz] = m
            self._decal_cell_max = cmax

    def _decal_cell(self, ix: int, iz: int) -> float:
        grid = self._decal_grid
        idx = ix * _DECAL_GRID_N + iz
        val = grid[idx]
        if val is not None:
            return val
        px = _DECAL_GRID_MIN + ix * _DECAL_GRID_STEP
        pz = _DECAL_GRID_MIN + iz * _DECAL_GRID_STEP
        g = self.height_fn(px, pz) if self.height_fn is not None else 0.0
        if self.water_above_height and self.water_fn is not None:
            wy = self.water_fn(px, pz)
            if wy is not None and wy > g:
                g = wy
        max_step = 0.95
        for b, x0p, x1p, z0p, z1p, base, static_top in self._decal_boxes:
            if not (x0p <= px <= x1p and z0p <= pz <= z1p):
                continue
            if base > g + max_step:
                continue
            if static_top is not None:
                if static_top <= g or static_top > g + max_step:
                    continue
                if b.contains_xz(px, pz, 0.45):
                    g = static_top
            elif b.contains_xz(px, pz, 0.45):
                top = b.top_at(px, pz)
                if g < top <= g + max_step:
                    g = top
        grid[idx] = g
        return g

    def decal_floor_cell_max(self, x: float, z: float) -> float:
        """Conservative cached floor_y over the 0.25 m lattice cell enclosing (x, z)."""
        if _DECAL_GRID_MIN <= x < _DECAL_GRID_MAX and _DECAL_GRID_MIN <= z < _DECAL_GRID_MAX:
            self._ensure_decal_cache()
            cmax = self._decal_cell_max
            if cmax is not None:
                ix = min(_DECAL_CELL_HI, max(0, int((x - _DECAL_GRID_MIN) * _DECAL_GRID_INV)))
                iz = min(_DECAL_CELL_HI, max(0, int((z - _DECAL_GRID_MIN) * _DECAL_GRID_INV)))
                return cmax[ix * _DECAL_CELL_N + iz]
            ix = min(_DECAL_GRID_N - 2, max(0, int((x - _DECAL_GRID_MIN) * _DECAL_GRID_INV)))
            iz = min(_DECAL_GRID_N - 2, max(0, int((z - _DECAL_GRID_MIN) * _DECAL_GRID_INV)))
            cell = self._decal_cell
            return max(
                cell(ix, iz),
                cell(ix + 1, iz),
                cell(ix, iz + 1),
                cell(ix + 1, iz + 1),
            )
        return self.floor_y(x, z, include_water=True, pad=0.45, max_step=0.95)

    def decal_y_fast(self, x: float, z: float, lift: float = 0.035) -> float:
        """Fast conservative decal elevation from the lazy 0.25 m terrain lattice."""
        return self.decal_floor_cell_max(x, z) + lift

    def decal_y(self, x: float, z: float, sample_r: float = 0.35, lift: float = 0.045) -> float:
        """Conservative elevation over a local footprint so ground decals stay above sloped meshes."""
        if sample_r <= 1e-3:
            return self.floor_y(x, z, include_water=True, pad=0.45, max_step=0.95) + lift
        if (
            _DECAL_GRID_MIN + sample_r <= x <= _DECAL_GRID_MAX - sample_r
            and _DECAL_GRID_MIN + sample_r <= z <= _DECAL_GRID_MAX - sample_r
        ):
            self._ensure_decal_cache()
            ix0 = max(0, math.floor((x - sample_r - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            ix1 = min(_DECAL_GRID_N - 1, math.ceil((x + sample_r - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            iz0 = max(0, math.floor((z - sample_r - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            iz1 = min(_DECAL_GRID_N - 1, math.ceil((z + sample_r - _DECAL_GRID_MIN) * _DECAL_GRID_INV))
            if self._decal_cell_max is not None:
                grid = self._decal_grid
                best = grid[ix0 * _DECAL_GRID_N + iz0]
                for ix in range(ix0, ix1 + 1):
                    row_off = ix * _DECAL_GRID_N
                    for iz in range(iz0, iz1 + 1):
                        v = grid[row_off + iz]
                        if v > best:
                            best = v
                return best + lift
            cell = self._decal_cell
            best = cell(ix0, iz0)
            for ix in range(ix0, ix1 + 1):
                for iz in range(iz0, iz1 + 1):
                    v = cell(ix, iz)
                    if v > best:
                        best = v
            return best + lift
        d = sample_r
        pts = (
            (x, z),
            (x - d, z - d), (x + d, z - d), (x - d, z + d), (x + d, z + d),
            (x - d, z), (x + d, z), (x, z - d), (x, z + d),
        )
        return max(self.floor_y(px, pz, include_water=True, pad=0.45, max_step=0.95) for px, pz in pts) + lift

    def surface_normal(self, x: float, z: float) -> tuple[float, float, float]:
        """Unit surface normal of the ground mesh at (x, z)."""
        if self.height_fn is None:
            return (0.0, 1.0, 0.0)
        eps = 0.20
        dhdx = (self.height_fn(x + eps, z) - self.height_fn(x - eps, z)) / (2.0 * eps)
        dhdz = (self.height_fn(x, z + eps) - self.height_fn(x, z - eps)) / (2.0 * eps)
        inv = 1.0 / math.sqrt(dhdx * dhdx + 1.0 + dhdz * dhdz)
        return (-dhdx * inv, inv, -dhdz * inv)

    def is_walkable_slope(self, x: float, z: float) -> bool:
        """True when the terrain slope at (x, z) is <= WALK_SLOPE_DEG."""
        return self.surface_normal(x, z)[1] >= WALK_SLOPE_COS

    def ground_y(self, x: float, z: float, feet_y: float) -> float:
        """Highest standable surface under (x, z) at or within STEP_UP above the feet."""
        g = self.surface_y(x, z)
        for b in self.boxes:
            # Small objects or tops within STEP_UP of feet can be directly walked onto;
            # higher tops are stood on once you climb or jump onto them.
            if b.contains_xz(x, z, FIGHTER_RADIUS):
                top = b.top_at(x, z)
                if top <= feet_y + STEP_UP and (b.base <= feet_y + 0.25 or b.base <= g + 0.25):
                    g = max(g, top)
        return g

    def resolve(self, x: float, y: float, z: float, r: float = FIGHTER_RADIUS, step_up: float = STEP_UP):
        """Push a fighter (circle of radius r at height y..y+1.8) out of tall obstacle sides
        and steep cliff faces. Small objects (b.top <= y + step_up) and walkable slopes
        (<= WALK_SLOPE_DEG) do not block horizontally so you walk right onto them.
        Returns (x, z, normal) where normal is the wall/cliff face normal touched or None."""
        normal = None
        for b in self.boxes:
            top = b.top_at(x, z)
            if top <= y + step_up:
                continue                                    # small / stepped-onto obstacle: walk right over
            if y >= top - 0.3 or y + 1.7 <= b.base:         # above top or below base: no horizontal block
                continue
            _cx, _cz, nx, nz, sd = b.closest_xz(x, z)
            if sd >= r:
                continue
            push = r - sd
            x += nx * push
            z += nz * push
            normal = (nx, 0.0, nz)

        # Steep terrain cliffs (> WALK_SLOPE_DEG) push back horizontally instead of letting you clip/walk up
        if self.height_fn is not None:
            sy = self.height_fn(x, z)
            nx, ny, nz = self.surface_normal(x, z)
            if ny < WALK_SLOPE_COS and sy > y + step_up * 0.45:
                hlen = math.hypot(nx, nz)
                if hlen > 1e-5:
                    hnx, hnz = nx / hlen, nz / hlen
                    # Push back down-slope until terrain drops within step reach or clear of cliff
                    for _ in range(4):
                        sy_cur = self.height_fn(x, z)
                        if sy_cur <= y + step_up * 0.45:
                            break
                        x += hnx * 0.08
                        z += hnz * 0.08
                    normal = (hnx, 0.0, hnz)
        return x, z, normal

    def wall_ahead(self, x: float, y: float, z: float, dx: float, dz: float, reach: float = 0.55):
        """A climbable vertical box face or steep terrain cliff within `reach` along (dx, dz).
        Returns (box_or_cliff, normal) or None. Small steppable objects (<= STEP_UP) return None."""
        best = None
        probes = (FIGHTER_RADIUS + 0.08, reach) if reach > FIGHTER_RADIUS + 0.08 else (reach,)
        for b in self.boxes:
            hit_pt = None
            for dist in probes:
                px, pz = x + dx * dist, z + dz * dist
                if b.contains_xz(px, pz):
                    hit_pt = (px, pz)
                    break
            if hit_pt is None:
                continue
            top = b.top_at(hit_pt[0], hit_pt[1])
            if top <= y + STEP_UP:
                continue                                    # small object: walk onto it, don't climb
            if y >= top - 0.3 or y + 1.7 <= b.base:
                continue
            _cx, _cz, nx, nz, sd = b.closest_xz(x, z)
            if sd < -0.15:
                continue
            n = (nx, 0.0, nz)
            if best is None or sd < best[2]:
                best = (b, n, sd)
        if best is not None:
            return best[:2]

        # Check for steep/vertical terrain cliff ahead
        px, pz = x + dx * reach, z + dz * reach
        if self.height_fn is not None:
            sy_ahead = self.height_fn(px, pz)
            nx, ny, nz = self.surface_normal(px, pz)
            if ny < WALK_SLOPE_COS and sy_ahead > y + STEP_UP * 0.45:
                hlen = math.hypot(nx, nz)
                if hlen > 1e-5:
                    hn = (nx / hlen, 0.0, nz / hlen)
                    # Virtual cliff descriptor so Fighter._climb knows this is a terrain cliff
                    cliff = Box(px - 0.5, px + 0.5, pz - 0.5, pz + 0.5, sy_ahead + 2.5, kind="cliff", base=y)
                    return (cliff, hn)
        return None

    def segment_hit(self, a, b, pad: float = 0.0) -> float:
        """Fraction 0..1 along a->b where the segment first enters a box or terrain (1.0 = clear)."""
        best = 1.0
        for bx in self.boxes:
            best = bx.segment_hit(a, b, best, pad)

        # Ray-march continuous terrain heightfield so camera & projectiles never clip into hills
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        if self.height_fn is not None and best > 1e-4:
            dist = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
            steps = max(4, min(28, int(math.ceil(dist * best / 0.35))))
            for i in range(1, steps + 1):
                t = best * (i / steps)
                px = a[0] + d[0] * t
                py = a[1] + d[1] * t
                pz = a[2] + d[2] * t
                if py < self.height_fn(px, pz) + pad:
                    best = min(best, best * ((i - 0.5) / steps))
                    break
        return best

    def blocks(self, p) -> bool:
        """Projectile test: is the point inside an obstacle or below the terrain surface?"""
        if self.height_fn is not None and p[1] < self.height_fn(p[0], p[2]):
            return True
        return any(b.contains(p) for b in self.boxes)
