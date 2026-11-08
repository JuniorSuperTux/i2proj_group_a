"""
Small vector / matrix helpers on top of raylib's raymath (via cffi).

Convention: compose(A, B, C) returns the matrix that applies A first, then B, then C
(raylib's MatrixMultiply(left, right) applies `left` first).
"""

from __future__ import annotations

import math
import random

from raylib import ffi
from raylib import rl as C

Vec3 = tuple  # (x, y, z)


def v3(x: float, y: float, z: float):
    return ffi.new("Vector3 *", (x, y, z))[0]


def tup(v) -> tuple[float, float, float]:
    return (v.x, v.y, v.z)


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, s: float):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a) -> float:
    return math.sqrt(dot(a, a))


def norm(a):
    L = length(a)
    return (0.0, 0.0, 0.0) if L < 1e-9 else (a[0] / L, a[1] / L, a[2] / L)


def lerp3(a, b, t: float):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def rand_unit(rng: random.Random | None = None):
    r = rng or random
    while True:
        p = (r.uniform(-1, 1), r.uniform(-1, 1), r.uniform(-1, 1))
        L = length(p)
        if 0.05 < L <= 1.0:
            return mul(p, 1.0 / L)


# ── Matrices ────────────────────────────────────────────────────────────────
IDENTITY = C.MatrixIdentity()


def compose(*ms):
    out = ms[0]
    for m in ms[1:]:
        out = C.MatrixMultiply(out, m)
    return out


def translate(p):
    return C.MatrixTranslate(p[0], p[1], p[2])


def scale(s):
    return C.MatrixScale(s, s, s) if isinstance(s, (int, float)) else C.MatrixScale(*s)


def rot_y(rad: float):
    return C.MatrixRotateY(rad)


def rot_axis(axis: str, deg: float):
    r = math.radians(deg)
    return {"X": C.MatrixRotateX, "Y": C.MatrixRotateY, "Z": C.MatrixRotateZ}[axis](r)


def transform_to_matrix(t):
    """raylib Transform (translation, quaternion rotation, scale) → Matrix (S, R, T)."""
    return compose(C.MatrixScale(t.scale.x, t.scale.y, t.scale.z),
                   C.QuaternionToMatrix(t.rotation),
                   C.MatrixTranslate(t.translation.x, t.translation.y, t.translation.z))


def invert(m):
    return C.MatrixInvert(m)


def xform_point(m, p):
    r = C.Vector3Transform(v3(*p), m)
    return (r.x, r.y, r.z)


def xform_dir(m, d):
    o = xform_point(m, (0.0, 0.0, 0.0))
    return sub(xform_point(m, d), o)
