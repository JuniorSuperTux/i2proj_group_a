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


# Chessboard boundary (CLAUDE.md 11.2): outer rectangle of both plateaus incl. the river.
BOUNDS = (min(RED_PLATEAU[0], BLACK_PLATEAU[0]), max(RED_PLATEAU[1], BLACK_PLATEAU[1]),
          BLACK_PLATEAU[2], RED_PLATEAU[3])


def in_bounds(wx: float, wz: float) -> bool:
    x0, x1, z0, z1 = BOUNDS
    return x0 <= wx <= x1 and z0 <= wz <= z1


def sea_point(wx: float, wz: float, beyond: float = 0.9) -> tuple[float, float]:
    """A point just past the board edge nearest to (wx, wz) — where a cast piece lands."""
    x0, x1, z0, z1 = BOUNDS
    if not in_bounds(wx, wz):
        return wx, wz
    d = [(wx - x0, (x0 - beyond, wz)), (x1 - wx, (x1 + beyond, wz)),
         (wz - z0, (wx, z0 - beyond)), (z1 - wz, (wx, z1 + beyond))]
    return min(d, key=lambda t: t[0])[1]


SNAP_RADIUS = 0.42  # CLAUDE.md 12.3 (< half a grid step)


def snap_drop(point, targets, origin, radius: float = SNAP_RADIUS):
    """Where a drag-drop at world `point` lands (CLAUDE.md 12.3).

    Candidates are the legal targets *and* the origin square, so dropping back
    home never registers as a move to a neighbouring target. Returns
    (square, is_origin), or (None, False) when nothing is within `radius`.
    """
    if point is None:
        return None, False
    cands = [(t, False) for t in targets] + [(origin, True)]
    sq, is_origin = min(cands, key=lambda c: math.dist(world_xz(*c[0]), point))
    if math.dist(world_xz(*sq), point) > radius:
        return None, False
    return sq, is_origin


# Shared board <-> arena under-piece sky handoff pose.
HANDOFF_DIST = 4.2
HANDOFF_PITCH_UP = 0.62
HANDOFF_FOVY = 50.0
HANDOFF_HALF_SEP = 0.95
HANDOFF_TILT = 0.30


def handoff_frame(center: tuple[float, float, float], yaw: float) -> dict:
    """Return matching camera and left/right disc positions for the sky handoff."""
    cx, cy, cz = center
    fx, fz = -math.sin(yaw), -math.cos(yaw)
    rx, rz = math.cos(yaw), -math.sin(yaw)
    cp, sp = math.cos(HANDOFF_PITCH_UP), math.sin(HANDOFF_PITCH_UP)
    cam_pos = (cx - fx * HANDOFF_DIST * cp, cy - HANDOFF_DIST * sp, cz - fz * HANDOFF_DIST * cp)
    left_pos = (cx - rx * HANDOFF_HALF_SEP, cy, cz - rz * HANDOFF_HALF_SEP)
    right_pos = (cx + rx * HANDOFF_HALF_SEP, cy, cz + rz * HANDOFF_HALF_SEP)
    return {
        "cam_pos": cam_pos,
        "cam_target": (cx, cy, cz),
        "fovy": HANDOFF_FOVY,
        "left_pos": left_pos,
        "right_pos": right_pos,
        "right_xz": (rx, 0.0, rz),
    }
