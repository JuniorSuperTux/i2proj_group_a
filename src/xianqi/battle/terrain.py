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

FIGHTER_RADIUS = 0.32
STEP_UP = 0.60            # small objects & ledges up to this height are directly walked onto
TOWER_HALF = 1.2          # watchtower footprint 2.4 m x 2.4 m
TOWER_TOP = 3.25
MAX_TOWERS = 4
WALK_SLOPE_DEG = 42.0     # slopes <= 42 deg are walkable; steeper slopes require climbing
WALK_SLOPE_COS = math.cos(math.radians(WALK_SLOPE_DEG))


def _smoothstep(e0: float, e1: float, x: float) -> float:
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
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


@dataclass
class Box:
    x0: float
    x1: float
    z0: float
    z1: float
    top: float
    kind: str = "wall"      # wall | pillar | tower | cliff
    base: float = 0.0

    @property
    def center(self):
        return ((self.x0 + self.x1) * 0.5, (self.z0 + self.z1) * 0.5)

    def contains_xz(self, x: float, z: float, pad: float = 0.0) -> bool:
        return self.x0 - pad <= x <= self.x1 + pad and self.z0 - pad <= z <= self.z1 + pad

    def contains(self, p, pad: float = 0.0) -> bool:
        return self.contains_xz(p[0], p[2], pad) and self.base - 0.01 <= p[1] <= self.top + pad


def _on_slope(x0: float, x1: float, z0: float, z1: float, height: float, kind: str,
              hfn: Callable[[float, float], float], pad: float = 0.0) -> Box:
    cx, cz = (x0 + x1) * 0.5, (z0 + z1) * 0.5
    if pad > 0.0:
        b = max(hfn(cx + dx, cz + dz) for dx in (-pad, 0.0, pad) for dz in (-pad, 0.0, pad))
    else:
        b = hfn(cx, cz)
    # Base extends slightly below the peak footprint so sloped ground never leaves an under-gap
    b_low = min(hfn(cx + dx, cz + dz) for dx in (-0.35, 0.35) for dz in (-0.35, 0.35))
    return Box(x0, x1, z0, z1, top=b + height, kind=kind, base=min(b, b_low) - 0.1)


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
    h = riverside_lava_height
    return [
        _on_slope(-9.20, -7.80, 11.30, 12.70, 2.25, "pillar", h, 0.5),    # Brazier_SW
        _on_slope(7.80, 9.20, 11.30, 12.70, 2.25, "pillar", h, 0.5),      # Brazier_SE
        _on_slope(-9.20, -7.80, -12.70, -11.30, 2.25, "pillar", h, 0.5),  # Brazier_NW
        _on_slope(7.80, 9.20, -12.70, -11.30, 2.25, "pillar", h, 0.5),    # Brazier_NE
        _on_slope(-6.35, -5.25, 3.45, 4.55, 2.30, "pillar", h, 0.5),      # Monolith_SW
        _on_slope(5.25, 6.35, -4.55, -3.45, 2.30, "pillar", h, 0.5),      # Monolith_NE
        _on_slope(-7.73, -5.27, 5.71, 8.69, 1.40, "wall", h),             # Boulder_SW_Cover
        _on_slope(4.94, 8.06, -8.62, -5.78, 1.40, "wall", h),             # Boulder_NE_Cover
        _on_slope(-14.54, -11.06, -10.24, -6.76, 1.32, "wall", h),        # Boulder_NW_Flank
        _on_slope(11.07, 14.53, 6.76, 10.24, 1.32, "wall", h),            # Boulder_SE_Flank
        _on_slope(-14.06, -11.94, 10.12, 12.88, 0.95, "wall", h),         # Boulder_SW_Crag
        _on_slope(11.90, 14.10, -12.89, -10.11, 0.95, "wall", h),         # Boulder_NE_Crag
        _on_slope(1.26, 3.74, 9.46, 11.54, 0.84, "wall", h),              # Boulder_S_Mid
        _on_slope(-3.74, -1.26, -11.50, -9.50, 0.84, "wall", h),          # Boulder_N_Mid
    ]


def lava_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the 3D Imperial Palace Lava Arena model."""
    return [
        Box(-8.95, -7.05, 7.05, 8.95, 5.65, "pillar"),    # Pillar_SW
        Box(7.05, 8.95, 7.05, 8.95, 5.65, "pillar"),      # Pillar_SE
        Box(-8.95, -7.05, -8.95, -7.05, 5.65, "pillar"),  # Pillar_NW
        Box(7.05, 8.95, -8.95, -7.05, 5.65, "pillar"),    # Pillar_NE
        Box(-15.40, -14.40, -12.00, 12.00, 3.20, "wall"),  # Wall_West
        Box(14.40, 15.40, -12.00, 12.00, 3.20, "wall"),   # Wall_East
        Box(-12.00, 12.00, -15.60, -14.60, 3.60, "wall"),  # Wall_North
        Box(-12.00, -3.50, 14.60, 15.60, 3.20, "wall"),   # Wall_South_W
        Box(3.50, 12.00, 14.60, 15.60, 3.20, "wall"),     # Wall_South_E
        Box(-14.35, -13.65, -10.50, 10.50, 0.08, "wall"),  # Lava_Channel_W
        Box(13.65, 14.35, -10.50, 10.50, 0.08, "wall"),   # Lava_Channel_E
        Box(-3.20, 3.20, -14.00, -11.00, 3.15, "wall"),   # Throne_Dais
        Box(-4.65, -3.75, -12.25, -11.35, 2.05, "pillar"),  # Lantern_NW
        Box(3.75, 4.65, -12.25, -11.35, 2.05, "pillar"),  # Lantern_NE
        Box(-12.85, -11.55, 11.55, 12.85, 1.75, "pillar"),  # Brazier_SW
        Box(11.55, 12.85, 11.55, 12.85, 1.75, "pillar"),  # Brazier_SE
        Box(-12.85, -11.55, -12.85, -11.55, 1.75, "pillar"),  # Brazier_NW
        Box(11.55, 12.85, -12.85, -11.55, 1.75, "pillar"),  # Brazier_NE
    ]


def lava_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the sculpted 3D Scarred Land Lava Arena."""
    h = scarred_land_lava_height
    return [
        _on_slope(-11.76, -9.24, 6.09, 8.91, 0.85, "wall", h),            # Siege_Cannon_SW
        _on_slope(9.24, 11.76, -8.91, -6.09, 0.85, "wall", h),            # Siege_Cannon_NE
        _on_slope(-10.75, -8.25, -5.97, -5.03, 1.35, "wall", h, 0.4),     # Barricade_NW
        _on_slope(8.25, 10.75, 5.03, 5.97, 1.35, "wall", h, 0.4),         # Barricade_SE
        _on_slope(-6.16, -2.84, 11.03, 11.97, 1.45, "wall", h, 0.4),      # Barricade_S
        _on_slope(2.84, 6.16, -11.97, -11.03, 1.45, "wall", h, 0.4),      # Barricade_N
        _on_slope(-7.55, -6.05, -6.37, -5.23, 0.57, "wall", h),           # Supply_Crate_NW (small, steppable!)
        _on_slope(6.05, 7.55, 5.18, 6.42, 0.57, "wall", h),               # Supply_Crate_SE (small, steppable!)
        _on_slope(-3.58, -2.42, 8.91, 10.09, 1.15, "pillar", h),          # Supply_Barrel_S
        _on_slope(2.33, 3.67, -10.16, -8.84, 1.15, "pillar", h),          # Supply_Barrel_N
        _on_slope(-13.35, -12.25, 12.25, 13.35, 4.80, "pillar", h, 0.4),  # Banner_SW
        _on_slope(12.25, 13.35, 12.25, 13.35, 4.80, "pillar", h, 0.4),    # Banner_SE
        _on_slope(-13.35, -12.25, -13.35, -12.25, 4.80, "pillar", h, 0.4),  # Banner_NW
        _on_slope(12.25, 13.35, -13.35, -12.25, 4.80, "pillar", h, 0.4),  # Banner_NE
        _on_slope(-14.54, -11.86, -1.63, 1.63, 1.53, "wall", h),          # Boulder_W
        _on_slope(11.49, 14.91, -1.61, 1.61, 1.53, "wall", h),            # Boulder_E
        _on_slope(-1.69, 1.69, 11.70, 14.70, 1.53, "wall", h),            # Boulder_S
        _on_slope(-1.70, 1.70, -14.85, -11.55, 1.53, "wall", h),          # Boulder_N
    ]


def sea_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the Sunken Nautilus Colonnade Imperial Palace Sea Arena."""
    return [
        Box(-4.20, 4.20, -4.20, 4.20, 0.22, "wall"),         # Central Sanctuary Dais (steppable)
        Box(-11.20, -6.40, -1.25, 1.25, 0.36, "wall"),       # West Hydro-Pool Footbridge (steppable)
        Box(-11.00, -6.60, -5.20, -1.60, 0.28, "wall"),      # West Hydro-Pool Curb N (steppable)
        Box(-11.00, -6.60, 1.60, 5.20, 0.28, "wall"),        # West Hydro-Pool Curb S (steppable)
        Box(6.40, 11.20, -1.25, 1.25, 0.36, "wall"),         # East Hydro-Pool Footbridge (steppable)
        Box(6.60, 11.00, -5.20, -1.60, 0.28, "wall"),        # East Hydro-Pool Curb N (steppable)
        Box(6.60, 11.00, 1.60, 5.20, 0.28, "wall"),          # East Hydro-Pool Curb S (steppable)
        Box(9.68, 11.38, -5.21, -3.51, 5.80, "pillar"),      # Nautilus Colonnade 0
        Box(3.51, 5.21, -11.38, -9.68, 5.80, "pillar"),      # Nautilus Colonnade 1
        Box(-5.21, -3.51, -11.38, -9.68, 5.80, "pillar"),    # Nautilus Colonnade 2
        Box(-11.38, -9.68, -5.21, -3.51, 5.80, "pillar"),    # Nautilus Colonnade 3
        Box(-11.38, -9.68, 3.51, 5.21, 5.80, "pillar"),      # Nautilus Colonnade 4
        Box(-5.21, -3.51, 9.68, 11.38, 5.80, "pillar"),      # Nautilus Colonnade 5
        Box(3.51, 5.21, 9.68, 11.38, 5.80, "pillar"),        # Nautilus Colonnade 6
        Box(9.68, 11.38, 3.51, 5.21, 5.80, "pillar"),        # Nautilus Colonnade 7
        Box(-3.40, 3.40, -14.40, -11.20, 0.85, "wall"),      # North Leviathan Altar
        Box(-3.80, 3.80, -11.20, -10.20, 0.42, "wall"),      # North Altar Step (steppable)
        Box(-4.65, -2.95, 11.80, 13.40, 4.80, "pillar"),     # South Gate Pier W
        Box(2.95, 4.65, 11.80, 13.40, 4.80, "pillar"),       # South Gate Pier E
    ]


def sea_riverside_layout() -> list[Box]:
    """Tactical obstacles matching the Smuggler's Sandbar Archipelago Riverside Sea Arena."""
    h = riverside_sea_height
    return [
        _on_slope(1.36, 2.24, -6.50, -1.10, 2.13, "wall", h),      # Smuggler Pier N
        _on_slope(-5.04, -4.16, 1.70, 7.10, 2.13, "wall", h),      # Smuggler Pier S
        _on_slope(-12.35, -9.25, -11.24, -9.96, 0.51, "wall", h),  # Headland Rock NW
        _on_slope(9.95, 12.85, 9.40, 10.60, 0.48, "wall", h),      # Headland Rock SE
        _on_slope(-7.40, -5.00, -10.29, -9.31, 0.39, "wall", h),   # Headland Rock N
        _on_slope(-12.55, -11.45, -12.75, -11.65, 4.75, "pillar", h),  # Coastal Tree NW
        _on_slope(11.65, 12.75, 10.95, 12.05, 4.40, "pillar", h),      # Coastal Tree SE
        _on_slope(-8.51, -7.89, 7.12, 8.47, 0.54, "wall", h),      # Smuggler Crate SW (steppable)
        _on_slope(7.83, 9.38, -7.78, -6.62, 0.33, "pillar", h),    # Smuggler Barrels NE (steppable)
        _on_slope(-10.07, -8.93, 8.49, 9.11, 0.74, "wall", h),     # Smuggler Treasure Chest SW
    ]


def sea_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the Abyssal Reef Ruin Scarred Land Sea Arena."""
    h = scarred_land_sea_height
    return [
        _on_slope(-11.06, -9.34, -11.40, -8.20, 1.08, "wall", h),   # NW Bastion Cannon
        _on_slope(9.67, 10.33, 8.48, 9.93, 0.58, "wall", h),        # SE Bastion Crate (steppable)
        _on_slope(10.82, 11.97, 10.09, 10.71, 0.74, "wall", h),     # SE Bastion Chest
        _on_slope(8.76, 10.84, -10.70, -7.70, 1.65, "wall", h),     # Reef Boulder NE
        _on_slope(-6.67, -4.93, -12.75, -10.25, 1.37, "wall", h),   # Reef Boulder N
        _on_slope(4.60, 6.40, 10.50, 13.10, 1.43, "wall", h),       # Reef Boulder S
        _on_slope(-6.15, -4.25, 9.73, 11.47, 0.65, "pillar", h),    # Sunken Reef Stump
    ]


def sky_imperial_palace_layout() -> list[Box]:
    """Tactical obstacles matching the Astral Bagua Observatory Imperial Palace Sky Arena."""
    return [
        Box(-4.30, 4.30, -4.30, 4.30, 0.24, "wall"),         # Bagua Octagon Dais (steppable)
        Box(10.35, 12.05, -0.85, 0.85, 5.60, "pillar"),      # Celestial Obelisk E
        Box(4.75, 6.45, -10.55, -8.85, 5.60, "pillar"),      # Celestial Obelisk NE
        Box(-6.45, -4.75, -10.55, -8.85, 5.60, "pillar"),    # Celestial Obelisk NW
        Box(-12.05, -10.35, -0.85, 0.85, 5.60, "pillar"),    # Celestial Obelisk W
        Box(-6.45, -4.75, 8.85, 10.55, 5.60, "pillar"),      # Celestial Obelisk SW
        Box(4.75, 6.45, 8.85, 10.55, 5.60, "pillar"),        # Celestial Obelisk SE
        Box(-11.10, -6.50, -4.30, -0.10, 0.42, "wall"),      # West Conservatory Terrace (steppable)
        Box(6.50, 11.10, 0.10, 4.30, 0.42, "wall"),          # East Conservatory Terrace (steppable)
        Box(-3.80, 3.80, -11.60, -10.60, 0.36, "wall"),      # North Orrery Step (steppable)
        Box(-3.20, 3.20, -14.30, -11.60, 0.72, "wall"),      # North Orrery Plinth
    ]


def sky_riverside_layout() -> list[Box]:
    """Tactical obstacles matching the Glacial Sky-Fjord Riverside Sky Arena."""
    h = riverside_sky_height
    return [
        _on_slope(-11.42, -9.58, -9.12, -7.28, 4.25, "pillar", h),  # Prismatic Ice Spire NW
        _on_slope(10.15, 11.85, -9.85, -8.15, 3.95, "pillar", h),   # Prismatic Ice Spire NE
        _on_slope(-12.08, -10.32, 6.92, 8.68, 3.65, "pillar", h),   # Prismatic Ice Spire SW
        _on_slope(9.65, 11.55, 7.55, 9.45, 4.15, "pillar", h),      # Prismatic Ice Spire SE
        Box(-10.10, -6.30, -0.70, 3.10, 0.30, "wall", base=-0.15),  # Fjord Ice Islet W (steppable)
        Box(6.50, 10.30, -3.40, 0.40, 0.30, "wall", base=-0.15),    # Fjord Ice Islet E (steppable)
        _on_slope(-1.53, 1.53, -13.82, -10.58, 3.60, "pillar", h),  # North Alpine Guardian
        _on_slope(-7.67, -5.93, -11.45, -8.95, 1.37, "wall", h),    # Alpine Boulder NW
        _on_slope(5.97, 7.63, 9.30, 11.70, 1.32, "wall", h),        # Alpine Boulder SE
        _on_slope(-13.75, -12.65, -12.35, -11.25, 5.20, "pillar", h),  # Alpine Tree NW
        _on_slope(12.45, 13.55, -11.75, -10.65, 4.90, "pillar", h),    # Alpine Tree NE
        _on_slope(-14.05, -12.95, 11.45, 12.55, 4.80, "pillar", h),    # Alpine Tree SW
        _on_slope(12.85, 13.95, 11.65, 12.75, 5.00, "pillar", h),      # Alpine Tree SE
    ]


def sky_battle_scarred_land_layout() -> list[Box]:
    """Tactical obstacles matching the Shattered Mesa Citadel Scarred Land Sky Arena."""
    h = scarred_land_sky_height
    return [
        _on_slope(-10.46, -8.74, -10.40, -7.20, 1.08, "wall", h),   # NW Mesa Cannon
        _on_slope(-11.72, -11.08, -7.90, -6.50, 0.56, "wall", h),   # NW Ammo Crate (steppable)
        _on_slope(8.20, 11.40, -10.85, -8.35, 2.92, "wall", h),     # Mesa Rock NE
        _on_slope(-11.30, -8.30, 8.42, 10.78, 2.74, "wall", h),     # Mesa Rock SW
        _on_slope(-3.85, -1.15, -12.86, -10.74, 2.47, "wall", h),   # Mesa Rock N
        _on_slope(-13.55, -12.45, -12.75, -11.65, 4.80, "pillar", h),  # Mesa Quiver Tree NW
        _on_slope(11.65, 12.75, -11.95, -10.85, 4.50, "pillar", h),    # Mesa Quiver Tree NE
        _on_slope(-13.15, -12.05, 11.05, 12.15, 4.60, "pillar", h),    # Mesa Quiver Tree SW
        _on_slope(0.90, 3.90, 10.41, 11.19, 0.78, "wall", h),       # Crater Bleached Trunk
    ]


@dataclass
class Terrain:
    boxes: list[Box] = field(default_factory=default_layout)
    version: int = 0                         # bumps when a structure is added (render rebuild)
    height_fn: Callable[[float, float], float] | None = None
    water_fn: Callable[[float, float], float | None] | None = None

    @classmethod
    def for_arena(cls, arena, env=None) -> "Terrain":
        from ..render.environment import Env
        from ..game.arena import Arena
        e = Env.parse(env) if env is not None else None
        a = Arena(arena) if isinstance(arena, str) else arena
        table = {
            (Env.LAVA, Arena.RIVERSIDE): (lava_riverside_layout, riverside_lava_height, None),
            (Env.LAVA, Arena.IMPERIAL_PALACE): (lava_imperial_palace_layout, None, None),
            (Env.LAVA, Arena.BATTLE_SCARRED_LAND): (lava_battle_scarred_land_layout, scarred_land_lava_height, None),
            (Env.SEA, Arena.IMPERIAL_PALACE): (sea_imperial_palace_layout, None, imperial_palace_sea_water),
            (Env.SEA, Arena.RIVERSIDE): (sea_riverside_layout, riverside_sea_height, riverside_sea_water),
            (Env.SEA, Arena.BATTLE_SCARRED_LAND): (sea_battle_scarred_land_layout, scarred_land_sea_height, scarred_land_sea_water),
            (Env.SKY, Arena.IMPERIAL_PALACE): (sky_imperial_palace_layout, None, None),
            (Env.SKY, Arena.RIVERSIDE): (sky_riverside_layout, riverside_sky_height, None),
            (Env.SKY, Arena.BATTLE_SCARRED_LAND): (sky_battle_scarred_land_layout, scarred_land_sky_height, None),
        }
        from .. import config
        if not config.CUSTOM_ARENAS:
            return cls(boxes=default_layout())      # (34) original test arena: flat floor
        entry = table.get((e, a))
        if entry is not None:
            layout_fn, hfn, wfn = entry
            return cls(boxes=layout_fn(), height_fn=hfn, water_fn=wfn)
        return cls(boxes=default_layout())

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
            if b.contains_xz(x, z, FIGHTER_RADIUS * 0.5) and b.top > wy + 0.05 and y >= b.top - 0.15:
                return None
        return wy

    @staticmethod
    def _effective_box_top(b: Box) -> float:
        # Sky Imperial Palace Bagua Octagon Dais carries a 0.33 m astrolabe ring on top.
        return 0.33 if (b.top == 0.24 and b.x0 == -4.30) else b.top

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
        if include_water:
            wy = self.water_level(x, z)
            if wy is not None and wy > g:
                g = wy
        for b in self.boxes:
            if b.top <= g + max_step and b.contains_xz(x, z, pad):
                top = self._effective_box_top(b)
                if top > g:
                    g = top
        return g

    def decal_y(self, x: float, z: float, sample_r: float = 0.35, lift: float = 0.045) -> float:
        """Conservative elevation over a local footprint so ground decals stay above sloped meshes."""
        if sample_r > 1e-3:
            d = sample_r
            pts = (
                (x, z),
                (x - d, z - d), (x + d, z - d), (x - d, z + d), (x + d, z + d),
                (x - d, z), (x + d, z), (x, z - d), (x, z + d),
            )
        else:
            pts = ((x, z),)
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
            if b.contains_xz(x, z, FIGHTER_RADIUS) and b.top <= feet_y + STEP_UP:
                g = max(g, b.top)
        return g

    def resolve(self, x: float, y: float, z: float, r: float = FIGHTER_RADIUS, step_up: float = STEP_UP):
        """Push a fighter (circle of radius r at height y..y+1.8) out of tall obstacle sides
        and steep cliff faces. Small objects (b.top <= y + step_up) and walkable slopes
        (<= WALK_SLOPE_DEG) do not block horizontally so you walk right onto them.
        Returns (x, z, normal) where normal is the wall/cliff face normal touched or None."""
        normal = None
        for b in self.boxes:
            if b.top <= y + step_up:
                continue                                    # small / stepped-onto obstacle: walk right over
            if y >= b.top - 0.3 or y + 1.7 <= b.base:       # above top or below base: no horizontal block
                continue
            cx = min(max(x, b.x0), b.x1)
            cz = min(max(z, b.z0), b.z1)
            dx, dz = x - cx, z - cz
            d2 = dx * dx + dz * dz
            if d2 >= r * r:
                continue
            if d2 > 1e-9:
                d = math.sqrt(d2)
                nx, nz = dx / d, dz / d
                push = r - d
            else:                                            # centre inside: leave by the nearest face
                pens = [(x - b.x0, (-1, 0)), (b.x1 - x, (1, 0)), (z - b.z0, (0, -1)), (b.z1 - z, (0, 1))]
                pen, (nx, nz) = min(pens)
                push = pen + r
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
        px, pz = x + dx * reach, z + dz * reach
        for b in self.boxes:
            if b.top <= y + STEP_UP:
                continue                                    # small object: walk onto it, don't climb
            if y >= b.top - 0.3 or y + 1.7 <= b.base:
                continue
            if not b.contains_xz(px, pz):
                continue
            cx = min(max(x, b.x0), b.x1)
            cz = min(max(z, b.z0), b.z1)
            nx, nz = x - cx, z - cz
            L = math.hypot(nx, nz)
            if L < 1e-6:
                continue
            n = (nx / L, 0.0, nz / L)
            if best is None or L < best[2]:
                best = (b, n, L)
        if best is not None:
            return best[:2]

        # Check for steep/vertical terrain cliff ahead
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
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        for bx in self.boxes:
            lo = (bx.x0 - pad, bx.base - 0.01, bx.z0 - pad)
            hi = (bx.x1 + pad, bx.top + pad, bx.z1 + pad)
            t0, t1 = 0.0, best
            for i in range(3):
                if abs(d[i]) < 1e-9:
                    if not lo[i] <= a[i] <= hi[i]:
                        break
                    continue
                u0, u1 = (lo[i] - a[i]) / d[i], (hi[i] - a[i]) / d[i]
                if u0 > u1:
                    u0, u1 = u1, u0
                t0, t1 = max(t0, u0), min(t1, u1)
                if t0 > t1:
                    break
            else:
                best = min(best, t0)

        # Ray-march continuous terrain heightfield so camera & projectiles never clip into hills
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
