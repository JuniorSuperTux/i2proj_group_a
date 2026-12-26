"""Santa's sleigh and nine reindeer, flying a loop through the main-menu scenery at Christmas.

Everything follows from the clock: `path(u)` is a closed curve, each reindeer pair trails the
leader along it and the stardust is sampled from where the sleigh was, so there is no state to
update or reset."""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as C

from . import christmas
from .christmas import Decor

SPEED = 9.0                 # m/s along the path
SCALE = 1.7
PAIR_GAP = 2.45             # m between reindeer rows, before SCALE
LEAD = 3.9                  # m from the sleigh to the last row
ROWS = 5                    # Rudolph alone in front of four pairs
_N = 512


def curve(a: float) -> tuple[float, float, float]:
    """The flight path: a figure of eight whose loops lie in the open sky left and right of the
    menu board and whose crossing passes above it. The palace starts 80 m out, so nothing is in the way."""
    s = math.sin(a)
    return (28.0 * s, 22.5 - 12.0 * s * s + 1.6 * math.sin(a * 3.0), -20.0 + 13.0 * math.sin(a * 2.0))


def _build_table() -> tuple[list[tuple], list[float]]:
    pts = [curve(math.tau * i / _N) for i in range(_N + 1)]
    length = [0.0]
    for p, q in zip(pts, pts[1:]):
        length.append(length[-1] + math.dist(p, q))
    return pts, length


_PTS, _LEN = _build_table()
LENGTH = _LEN[-1]


def path(dist: float) -> tuple[float, float, float]:
    """Point `dist` metres along the loop (constant speed)."""
    d = dist % LENGTH
    lo, hi = 0, _N
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if _LEN[mid] <= d:
            lo = mid
        else:
            hi = mid
    k = (d - _LEN[lo]) / max(1e-6, _LEN[lo + 1] - _LEN[lo])
    a, b = _PTS[lo], _PTS[lo + 1]
    return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k)


def pose(dist: float) -> tuple[tuple, float, float, float]:
    """(position, yaw, pitch, bank) of something flying along the loop."""
    p, a, b = path(dist), path(dist - 1.6), path(dist + 1.6)
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    yaw = math.atan2(dx, dz)
    c = path(dist + 5.0)
    turn = (math.atan2(c[0] - b[0], c[2] - b[2]) - yaw + math.pi) % math.tau - math.pi
    return p, yaw, math.atan2(dy, math.hypot(dx, dz)), max(-0.42, min(0.42, turn * 0.9))


def matrix(p, yaw, pitch, bank, scale: float = SCALE):
    m = C.MatrixScale(scale, scale, scale)
    m = C.MatrixMultiply(m, C.MatrixRotateZ(-bank))
    m = C.MatrixMultiply(m, C.MatrixRotateX(-pitch))
    m = C.MatrixMultiply(m, C.MatrixRotateY(yaw))
    return C.MatrixMultiply(m, C.MatrixTranslate(*p))


def _at(m, x, y, z):
    return C.Vector3Transform((x, y, z), m)


def build() -> dict[str, Decor]:
    """All the geometry, on the CPU."""
    out = {k: Decor(40 + i) for i, k in enumerate(("sleigh", "deer", "rudolph", "front", "hind"))}
    out["sleigh"].sleigh(0.0, 0.0, 0.0, 1.0, 0.0, rider=True)
    out["sleigh"].santa()
    out["deer"].reindeer()
    out["rudolph"].reindeer(rudolph=True)
    out["front"].reindeer_legs(False)
    out["hind"].reindeer_legs(True)
    return out


class SantaRide:
    """Uploads the geometry once and draws the team at a given time."""

    def __init__(self, assets) -> None:
        self.parts = {k: d.upload(assets) for k, d in christmas.take("santa", build).items()}
        rng = random.Random(12)
        self.dust = [(rng.uniform(0.0, 1.0), rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0.6, 1.5), rng.random())
                     for _ in range(130)]
        self.team = None

    def _team(self, t: float):
        """(sleigh matrix, [(side: -1, 0 for Rudolph, 1, matrix, gallop phase)])"""
        d0 = t * SPEED
        p, yaw, pitch, bank = pose(d0)
        sleigh = matrix((p[0], p[1] + 0.12 * math.sin(t * 2.1), p[2]), yaw, pitch, bank)
        deer = []
        for row in range(ROWS):
            q, yw, pt, bk = pose(d0 + (LEAD + row * PAIR_GAP) * SCALE)
            for side in ((0,) if row == ROWS - 1 else (-1, 1)):
                ph = t * 8.6 - row * 0.75 + side * 0.55
                m = matrix((q[0], q[1] + 0.13 * math.sin(ph), q[2]), yw, pt + 0.05 * math.sin(ph + 0.8), bk)
                deer.append((side, C.MatrixMultiply(C.MatrixTranslate(0.62 * side, 0.0, 0.0), m), ph))
        return sleigh, deer

    def light(self, t: float) -> tuple[tuple, tuple]:
        """A warm lantern glow riding with the sleigh: (x, y, z, radius), (r, g, b, intensity)."""
        x, y, z = path(t * SPEED + 2.0)
        return (x, y + 4.5, z, 24.0), (1.0, 0.78, 0.50, 2.6)

    def draw_opaque(self, assets, t: float) -> None:
        """Needs arena_pbr's frame uniforms to be set already."""
        self.team = sleigh, deer = self._team(t)
        christmas.draw_opaque(assets, self.parts["sleigh"], t, snow=0.0, xforms=(sleigh,))
        legs = {"front": [], "hind": []}
        for _side, m, ph in deer:
            for name, z, swing in (("front", 0.36, math.sin(ph)), ("hind", -0.46, -math.sin(ph + 0.5))):
                leg = C.MatrixMultiply(C.MatrixRotateX(-0.72 * swing), C.MatrixTranslate(0.0, 1.02, z))
                legs[name].append(C.MatrixMultiply(leg, m))
        christmas.draw_opaque(assets, self.parts["deer"], t, snow=0.0, xforms=[m for s, m, _ph in deer if s])
        christmas.draw_opaque(assets, self.parts["rudolph"], t, snow=0.0, xforms=[m for s, m, _ph in deer if not s])
        for name, xforms in legs.items():
            christmas.draw_opaque(assets, self.parts[name], t, snow=0.0, xforms=xforms)
        # reins: from Santa's hands along both sides of the team
        gold = (232, 178, 84, 255)
        for s in (-1.0, 1.0):
            prev = _at(sleigh, s * 0.23, 1.13, 0.88)
            for side, m, _ph in deer:
                if side * s >= 0:
                    hit = _at(m, s * 0.27, 1.20, 0.30)
                    C.DrawCylinderEx(prev, hit, 0.028, 0.028, 4, gold)
                    prev = hit

    def draw_glow(self, assets, cam, t: float) -> None:
        """Rudolph's nose and the trail of stardust (additive); after draw_opaque()."""
        sleigh, deer = self.team
        tex = getattr(assets, "puff_tex", None)
        if tex is None:
            return
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        rl.rl_draw_render_batch_active()
        rl.rl_disable_depth_mask()
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        nose = _at(deer[-1][1], 0.0, 1.62, 1.24)
        C.DrawBillboard(cam, tex, nose, 2.3, (255, 60, 44, int(150 + 60 * math.sin(t * 5.0))))
        C.DrawBillboard(cam, tex, _at(sleigh, 0.0, 1.0, 0.1), 7.0, (255, 190, 110, 46))
        life = 3.6
        for i in range((40, 60, 90, len(self.dust))[tier]):
            off, jx, jy, size, tw = self.dust[i]
            age = (t / life + off) % 1.0
            lag = age * life
            x, y, z = path((t - lag) * SPEED - 1.6)
            spread = 0.35 + 1.5 * age
            a = (1.0 - age) ** 1.4 * (0.55 + 0.45 * math.sin(t * 9.0 + tw * 40.0))
            col = (255, 226, 150) if i % 3 else (170, 216, 255)
            C.DrawBillboard(cam, tex, (x + jx * spread, y + 0.7 + jy * spread * 0.7 - 1.5 * age * age, z - jx * jy * spread),
                              0.42 * size, (*col, int(max(0.0, min(1.0, a)) * 255)))
        rl.rl_draw_render_batch_active()
        rl.end_blend_mode()
        rl.rl_enable_depth_mask()

