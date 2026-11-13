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


@dataclass
class Terrain:
    boxes: list[Box] = field(default_factory=default_layout)
    version: int = 0                         # bumps when a structure is added (render rebuild)
    height_fn: Callable[[float, float], float] | None = None

    @classmethod
    def for_arena(cls, arena, env=None) -> "Terrain":
        from ..render.environment import Env
        from ..game.arena import Arena
        e = Env.parse(env) if env is not None else None
        a = Arena(arena) if isinstance(arena, str) else arena
        if e is Env.LAVA:
            if a is Arena.RIVERSIDE:
                return cls(boxes=lava_riverside_layout(), height_fn=riverside_lava_height)
            if a is Arena.IMPERIAL_PALACE:
                return cls(boxes=lava_imperial_palace_layout())
            if a is Arena.BATTLE_SCARRED_LAND:
                return cls(boxes=lava_battle_scarred_land_layout(), height_fn=scarred_land_lava_height)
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
