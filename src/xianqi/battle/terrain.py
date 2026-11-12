"""Arena obstacles (CLAUDE.md 19.2): climbable walls, pillars and the Elephant's
watchtowers.

Every obstacle is an axis-aligned box standing on the arena floor. Fighters are
pushed out of the box sides, can stand on the top, and can climb any side face.
The same boxes block projectiles. Pure data + geometry: no rendering here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

FIGHTER_RADIUS = 0.32
STEP_UP = 0.35            # tops this close above the feet are stepped onto
TOWER_HALF = 1.2          # watchtower footprint 2.4 m x 2.4 m
TOWER_TOP = 3.25
MAX_TOWERS = 4


@dataclass
class Box:
    x0: float
    x1: float
    z0: float
    z1: float
    top: float
    kind: str = "wall"      # wall | pillar | tower

    @property
    def center(self):
        return ((self.x0 + self.x1) * 0.5, (self.z0 + self.z1) * 0.5)

    def contains_xz(self, x: float, z: float, pad: float = 0.0) -> bool:
        return self.x0 - pad <= x <= self.x1 + pad and self.z0 - pad <= z <= self.z1 + pad

    def contains(self, p, pad: float = 0.0) -> bool:
        return self.contains_xz(p[0], p[2], pad) and -0.01 <= p[1] <= self.top + pad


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
    """Tactical obstacles matching the 3D Riverside Lava Arena model:
    war braziers, boundary monoliths, basalt columns and rugged cover boulders."""
    boxes = []
    # 4 Corner War Braziers
    for bx, bz in ((-8.5, -12.5), (8.5, -12.5), (-8.5, 12.5), (8.5, 12.5)):
        boxes.append(Box(bx - 0.7, bx + 0.7, bz - 0.7, bz + 0.7, 2.3, "pillar"))

    # Boundary Monoliths (Chu River / Han Border markers)
    boxes.append(Box(-4.7, -3.7, -2.9, -1.9, 2.4, "pillar"))
    boxes.append(Box(-3.3, -2.3, 1.7, 2.7, 2.4, "pillar"))

    # Cover Boulders & Crags (placed from Poly Haven models)
    boulders = [
        (-5.5, -4.8, 1.5, 2.0),     # Cover Boulder South
        (5.8, 5.2, 1.5, 2.0),      # Cover Boulder North
        (-11.5, -11.0, 2.2, 3.2),  # Grand Crag SW Plateau
        (7.5, 3.2, 1.8, 2.2),      # Riverbank Outcrop East
        (4.8, 0.1, 1.5, 1.8),      # Island Center Rock
        (-11.0, 3.8, 1.6, 2.0),    # Flank Rock West
        (3.2, -8.2, 1.5, 1.8),     # Plain Rock South
        (10.5, 8.5, 2.2, 3.5),     # NE Basalt Cliff Cluster 1
        (12.0, 10.0, 2.5, 4.2),    # NE Basalt Cliff Cluster 2
    ]
    for cx, cz, rad, top in boulders:
        boxes.append(Box(cx - rad, cx + rad, cz - rad, cz + rad, top, "wall"))

    return boxes


@dataclass
class Terrain:
    boxes: list[Box] = field(default_factory=default_layout)
    version: int = 0                         # bumps when a structure is added (render rebuild)

    @classmethod
    def for_arena(cls, arena, env=None) -> "Terrain":
        from ..render.environment import Env
        from ..game.arena import Arena
        e = Env.parse(env) if env is not None else None
        a = Arena(arena) if isinstance(arena, str) else arena
        if e is Env.LAVA and a is Arena.RIVERSIDE:
            return cls(boxes=lava_riverside_layout())
        return cls(boxes=default_layout())

    def towers(self) -> list[Box]:
        return [b for b in self.boxes if b.kind == "tower"]

    def add_tower(self, x: float, z: float) -> Box:
        """Elephant special (19.5): a permanent watchtower; the oldest of more than 4 goes."""
        t = Box(x - TOWER_HALF, x + TOWER_HALF, z - TOWER_HALF, z + TOWER_HALF, TOWER_TOP, "tower")
        towers = self.towers()
        if len(towers) >= MAX_TOWERS:
            self.boxes.remove(towers[0])
        self.boxes.append(t)
        self.version += 1
        return t

    # -- queries --------------------------------------------------------------------
    def ground_y(self, x: float, z: float, feet_y: float) -> float:
        """Highest standable surface under (x, z) at or just above the feet."""
        g = 0.0
        for b in self.boxes:
            # Stand while the body circle still overlaps the top (20.6): once you step
            # past that you simply fall, with no sideways push-out pop at the edge.
            if b.contains_xz(x, z, FIGHTER_RADIUS) and b.top <= feet_y + STEP_UP:
                g = max(g, b.top)
        return g

    def resolve(self, x: float, y: float, z: float, r: float = FIGHTER_RADIUS):
        """Push a fighter (circle of radius r at height y..y+1.8) out of box sides.
        Returns (x, z, normal) where normal is the wall face normal touched or None."""
        normal = None
        for b in self.boxes:
            if y >= b.top - 0.3 or y + 1.7 <= 0.0:          # tolerance: falling past the rim never jitters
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
        return x, z, normal

    def wall_ahead(self, x: float, y: float, z: float, dx: float, dz: float, reach: float = 0.55):
        """A climbable face within `reach` along (dx, dz): returns (box, normal) or None."""
        best = None
        for b in self.boxes:
            if y >= b.top - 0.3:
                continue
            px, pz = x + dx * reach, z + dz * reach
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
        return None if best is None else best[:2]

    def segment_hit(self, a, b, pad: float = 0.0) -> float:
        """Fraction 0..1 along a->b where the segment first enters a box (1.0 = clear).
        Slab test against each box (floor to top, grown by `pad`)."""
        best = 1.0
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        for bx in self.boxes:
            lo = (bx.x0 - pad, -0.01, bx.z0 - pad)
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
        return best

    def blocks(self, p) -> bool:
        """Projectile test: is the point inside an obstacle?"""
        return any(b.contains(p) for b in self.boxes)
