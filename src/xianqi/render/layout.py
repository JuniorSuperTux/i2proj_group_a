"""Mapping between board coordinates (X, Y) and 3D world space.

Red's camera sits at +Z looking toward -Z, so file X increases to Red's right
and the Black plateau lies at negative Z. The river is a RIVER_GAP-wide strip
of open water between rows 4 and 5.
"""

from __future__ import annotations

import math

from .. import config

RIVER_EDGE = 0.45  # wood between row 4/5 and the river bank


def row_z(y: int | float) -> float:
    return float(y) if y <= 4 else float(y) + (config.RIVER_GAP - 1.0)


def world_xz(x: float, y: float) -> tuple[float, float]:
    return float(x), -row_z(y)


CENTER_X = 4.0
CENTER_Z = -(row_z(4) + row_z(5)) / 2.0
BOARD_TOP = 0.0
RIVER_Z0 = -(row_z(5) - RIVER_EDGE)   # far bank (Black side)
RIVER_Z1 = -(row_z(4) + RIVER_EDGE)   # near bank (Red side)

M = config.PLATEAU_MARGIN
# (x0, x1, z0, z1) with z0 < z1
RED_PLATEAU = (-M, 8.0 + M, RIVER_Z1, 0.0 + M)
BLACK_PLATEAU = (-M, 8.0 + M, -row_z(9) - M, RIVER_Z0)


def on_plateau(wx: float, wz: float) -> bool:
    for x0, x1, z0, z1 in (RED_PLATEAU, BLACK_PLATEAU):
        if x0 <= wx <= x1 and z0 <= wz <= z1:
            return True
    return False


def nearest_square(wx: float, wz: float, max_dist: float = 0.5):
    best = None
    best_d = max_dist
    gx = round(wx)
    if gx < 0 or gx > 8:
        return None
    for y in range(10):
        d = math.hypot(wx - gx, wz + row_z(y))
        if d < best_d:
            best_d = d
            best = (int(gx), y)
    return best
