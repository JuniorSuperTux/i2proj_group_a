"""
Board Tile Shatter Debris System.
Simulates 14-22 physical rigid-body debris chunks when a piece is defeated,
calculating explosive impulse vectors and settling onto the board.
Complies with SPECS.md Section 4.3.
"""

import random
import math
from dataclasses import dataclass
from typing import List, Tuple
from src.config import DEBRIS_CHUNKS_MIN, DEBRIS_CHUNKS_MAX, BOARD_TILE_SIZE


@dataclass
class DebrisChunk:
    # 3D position (X, Y, Z) - Y is up
    px: float
    py: float
    pz: float
    # 3D velocity
    vx: float
    vy: float
    vz: float
    # 3D rotation angles & angular velocity
    rot_x: float
    rot_y: float
    rot_z: float
    ang_vx: float
    ang_vy: float
    ang_vz: float
    # Size/Scale
    size: float
    color_rgb: Tuple[float, float, float]
    is_settled: bool = False


class ShatterDebrisSystem:
    """Manages active and settled battle debris remnants across the 3D board."""

    def __init__(self, ground_y: float = 0.0, gravity: float = 9.81, restitution: float = 0.35, friction: float = 0.7):
        self.ground_y = ground_y
        self.gravity = gravity
        self.restitution = restitution
        self.friction = friction
        self.chunks: List[DebrisChunk] = []

    def spawn_shatter_at(
        self,
        grid_x: int,
        grid_y: int,
        impact_force: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        team_color_rgb: Tuple[float, float, float] = (1.0, 0.2, 0.3)
    ) -> None:
        """Generates 14-22 chunks with explosive impulse vectors."""
        count = random.randint(DEBRIS_CHUNKS_MIN, DEBRIS_CHUNKS_MAX)
        origin_x = grid_x * BOARD_TILE_SIZE
        origin_y = self.ground_y + 0.3  # start slightly above board
        origin_z = grid_y * BOARD_TILE_SIZE

        # Surface normal is (0, 1, 0)
        fx, fy, fz = impact_force

        for _ in range(count):
            scale_f = random.uniform(0.8, 1.4)
            surface_boost = random.uniform(2.0, 5.0)

            # Random outward spread
            spread_angle = random.uniform(0.0, math.tau)
            spread_speed = random.uniform(0.8, 2.5)

            vx = fx * scale_f + math.cos(spread_angle) * spread_speed
            vy = fy * scale_f + surface_boost
            vz = fz * scale_f + math.sin(spread_angle) * spread_speed

            chunk = DebrisChunk(
                px=origin_x + random.uniform(-0.1, 0.1),
                py=origin_y,
                pz=origin_z + random.uniform(-0.1, 0.1),
                vx=vx,
                vy=vy,
                vz=vz,
                rot_x=random.uniform(0, 360),
                rot_y=random.uniform(0, 360),
                rot_z=random.uniform(0, 360),
                ang_vx=random.uniform(-180, 180),
                ang_vy=random.uniform(-180, 180),
                ang_vz=random.uniform(-180, 180),
                size=random.uniform(0.08, 0.18),
                color_rgb=team_color_rgb,
                is_settled=False
            )
            self.chunks.append(chunk)

    def update(self, dt: float) -> None:
        """Simulate rigid body motion and ground plane collision."""
        for c in self.chunks:
            if c.is_settled:
                continue

            # Gravity
            c.vy -= self.gravity * dt

            # Position integration
            c.px += c.vx * dt
            c.py += c.vy * dt
            c.pz += c.vz * dt

            # Rotation integration
            c.rot_x += c.ang_vx * dt
            c.rot_y += c.ang_vy * dt
            c.rot_z += c.ang_vz * dt

            # Ground collision test
            if c.py <= self.ground_y + c.size * 0.5:
                c.py = self.ground_y + c.size * 0.5
                c.vy = -c.vy * self.restitution
                c.vx *= self.friction
                c.vz *= self.friction
                c.ang_vx *= self.friction
                c.ang_vy *= self.friction
                c.ang_vz *= self.friction

                # Check if settled
                speed_sq = c.vx * c.vx + c.vy * c.vy + c.vz * c.vz
                if speed_sq < 0.05 and abs(c.vy) < 0.2:
                    c.is_settled = True
                    c.vx = c.vy = c.vz = 0.0
                    c.ang_vx = c.ang_vy = c.ang_vz = 0.0
