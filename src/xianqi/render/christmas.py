"""Christmas decorations for the SKY battlefield: fir trees in place of the corner lamps, string
lights, hanging lanterns, candy canes, presents, snowmen and a sleigh.

Everything is original procedural geometry, merged into one static mesh per material, so a whole
arena of decorations costs about a dozen draw calls. The props are scenery only: they stand
outside the fighting barrier (or hang high above it) and never collide with anything.
The on/off switch lives in render/festive.py."""

from __future__ import annotations

import math
import random
from concurrent.futures import Future, ThreadPoolExecutor

import pyray as rl

from ..game.arena import Arena
from . import atmosphere as atmo
from .gl import MeshData

# name: (albedo RGB 0-255, metallic, roughness, emissive RGB)
MATERIALS: dict[str, tuple] = {
    "needle": ((34, 92, 52), 0.0, 0.88, None),
    "needle_dark": ((16, 52, 32), 0.0, 0.92, None),
    "bark": ((82, 54, 36), 0.0, 0.90, None),
    "red": ((186, 18, 28), 0.10, 0.34, None),
    "white": ((236, 240, 246), 0.0, 0.42, None),
    "gold": ((255, 194, 82), 0.85, 0.26, None),
    "silver": ((190, 214, 240), 0.80, 0.24, None),
    "blue": ((34, 78, 176), 0.20, 0.32, None),
    "green": ((24, 128, 62), 0.10, 0.36, None),
    "coal": ((18, 18, 22), 0.0, 0.70, None),
    "carrot": ((240, 116, 30), 0.0, 0.60, None),
    "skin": ((236, 178, 142), 0.0, 0.60, None),
    "fur": ((136, 88, 54), 0.0, 0.85, None),
    "fur_dark": ((74, 46, 30), 0.0, 0.85, None),
    "fur_light": ((222, 202, 176), 0.0, 0.85, None),
    "antler": ((206, 172, 122), 0.0, 0.60, None),
    "wire": ((22, 40, 28), 0.0, 0.70, None),
    "glow_warm": ((255, 214, 150), 0.0, 0.40, (1.30, 0.86, 0.40)),
    "glow_star": ((255, 226, 150), 0.0, 0.40, (1.75, 1.20, 0.48)),
    "bulb_red": ((255, 90, 80), 0.0, 0.40, (1.60, 0.16, 0.14)),
    "bulb_green": ((110, 255, 140), 0.0, 0.40, (0.16, 1.25, 0.30)),
    "bulb_blue": ((120, 180, 255), 0.0, 0.40, (0.20, 0.55, 1.70)),
    "bulb_gold": ((255, 214, 120), 0.0, 0.40, (1.55, 0.98, 0.26)),
}
BULBS = ("bulb_red", "bulb_gold", "bulb_green", "bulb_blue")
_HALO_RGB = {"bulb_red": (255, 74, 60), "bulb_green": (80, 255, 126), "bulb_blue": (96, 160, 255),
             "bulb_gold": (255, 196, 92), "glow_warm": (255, 188, 104), "glow_star": (255, 214, 120)}
_BALLS = ("red", "gold", "silver", "blue")
MAX_VERTS = 60000


# -- small vector helpers -----------------------------------------------------------------
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _unit(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def sag_curve(a, b, sag: float, n: int) -> list[tuple]:
    """Points of a hanging cable from a to b, `sag` metres low in the middle."""
    return [(a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u - sag * 4.0 * u * (1.0 - u),
             a[2] + (b[2] - a[2]) * u) for u in (i / n for i in range(n + 1))]


class Decor:
    """Collects geometry by material on the CPU, then uploads one mesh per material."""

    def __init__(self, seed: int = 25) -> None:
        self.rng = random.Random(seed)
        self.parts: dict[str, list[MeshData]] = {}
        self.halos: list[tuple] = []        # (x, y, z, size, glow material, phase)
        self.meshes: list[tuple] = []       # (material, GpuMesh) once uploaded

    def md(self, mat: str, room: int = 2000) -> MeshData:
        lst = self.parts.setdefault(mat, [MeshData()])
        if lst[-1].count + room > MAX_VERTS:
            lst.append(MeshData())
        return lst[-1]

    def upload(self, assets) -> "Decor":
        for mat, lst in self.parts.items():
            for d in lst:
                if d.idx:
                    self.meshes.append((mat, assets._mesh(d.upload())))
        self.parts.clear()
        return self

    # -- primitives ------------------------------------------------------------------
    def ball(self, mat, c, r, rings: int = 5, segs: int = 8, squash: float = 1.0) -> None:
        d = self.md(mat)
        base = d.count
        for i in range(rings + 1):
            th = math.pi * i / rings
            sy, cy = math.sin(th), math.cos(th)
            for j in range(segs + 1):
                ph = math.tau * j / segs
                n = (sy * math.cos(ph), cy, sy * math.sin(ph))
                d.vertex((c[0] + n[0] * r, c[1] + n[1] * r * squash, c[2] + n[2] * r), n, (j / segs, i / rings))
        w = segs + 1
        for i in range(rings):
            for j in range(segs):
                a = base + i * w + j
                if i > 0:
                    d.tri(a, a + 1, a + w)
                if i < rings - 1:
                    d.tri(a + 1, a + w + 1, a + w)

    def tube(self, mat, pts, r, segs: int = 6, mat2: str | None = None, stripe: int = 2, twist: float = 1.0) -> None:
        """Tube along `pts`; `mat2` paints spiral candy stripes. `r` is a radius or one per point."""
        n = len(pts)
        rad = r if isinstance(r, (list, tuple)) else [r] * n
        frames = []
        up = (0.0, 1.0, 0.0)
        for i, p in enumerate(pts):
            t = _unit(_sub(pts[min(n - 1, i + 1)], pts[max(0, i - 1)]))
            ref = up if abs(t[1]) < 0.96 else (1.0, 0.0, 0.0)
            if frames:                                  # carry the frame along so the tube never twists
                ref = frames[-1][1]
            b = _unit(_cross(t, ref))
            frames.append((p, _unit(_cross(b, t)), b, rad[i]))
        for i in range(n - 1):
            for j in range(segs):
                name = mat
                if mat2 and int((i * twist + j * (2 * stripe) / segs) // stripe) % 2:
                    name = mat2
                d = self.md(name)
                ids = []
                for (p, u, b, rr), jj in ((frames[i], j), (frames[i], j + 1), (frames[i + 1], j + 1), (frames[i + 1], j)):
                    a = math.tau * jj / segs
                    ca, sa = math.cos(a), math.sin(a)
                    nn = (u[0] * ca + b[0] * sa, u[1] * ca + b[1] * sa, u[2] * ca + b[2] * sa)
                    ids.append(d.vertex((p[0] + nn[0] * rr, p[1] + nn[1] * rr, p[2] + nn[2] * rr), nn, (jj / segs, i / n)))
                d.quad(*ids)

    def box(self, mat, c, size, yaw: float = 0.0) -> None:
        d = self.md(mat)
        cy, sy = math.cos(yaw), math.sin(yaw)
        hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2

        def tr(p):
            return (c[0] + p[0] * cy + p[2] * sy, c[1] + p[1], c[2] - p[0] * sy + p[2] * cy)

        def rn(n):
            return (n[0] * cy + n[2] * sy, n[1], -n[0] * sy + n[2] * cy)

        uv = ((0, 0), (1, 0), (1, 1), (0, 1))
        for ax, s in ((0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)):
            n = [0.0, 0.0, 0.0]
            n[ax] = float(s)
            o = [k for k in range(3) if k != ax]
            h = (hx, hy, hz)
            pts = []
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = [0.0, 0.0, 0.0]
                p[ax], p[o[0]], p[o[1]] = s * h[ax], a * h[o[0]], b * h[o[1]]
                pts.append(tr(p))
            d.face(pts, rn(n), uv)

    def cone(self, mat, a, b, r0, r1=0.0, segs: int = 10) -> None:
        self.tube(mat, [a, b], [r0, max(r1, 1e-3)], segs)

    # -- props -----------------------------------------------------------------------
    def bulb(self, c, r, mat: str, halo: float = 0.0) -> None:
        self.ball(mat, c, r, 4, 6)
        if halo > 0.0:
            self.halos.append((*c, halo, mat, self.rng.random()))

    def star(self, c, r, mat: str = "glow_star", halo: float = 0.0, yaw: float = 0.0) -> None:
        d = self.md(mat)
        cy, sy = math.cos(yaw), math.sin(yaw)
        rim = []
        for i in range(10):
            a = math.pi / 2 + math.pi * i / 5
            rr = r if i % 2 == 0 else r * 0.42
            x, y = math.cos(a) * rr, math.sin(a) * rr
            rim.append((c[0] + x * cy, c[1] + y, c[2] - x * sy))
        for s in (1.0, -1.0):
            tip = (c[0] + sy * r * 0.30 * s, c[1], c[2] + cy * r * 0.30 * s)
            for i in range(10):
                p, q = rim[i], rim[(i + 1) % 10]
                n = _unit(_cross(_sub(p, tip), _sub(q, tip)))
                if n[0] * sy * s + n[2] * cy * s < 0:
                    n = (-n[0], -n[1], -n[2])
                d.tri(d.vertex(tip, n, (0.5, 0.5)), d.vertex(p, n, (0, 0)), d.vertex(q, n, (1, 0)))
        if halo > 0.0:
            self.halos.append((*c, halo, mat, 0.0))

    def tree(self, x, y, z, h, r, tiers: int = 8, detail: float = 1.0, halo: float = 0.0) -> None:
        """Layered fir with drooping boughs, baubles, coloured lights and a glowing star on top."""
        rng = self.rng
        self.tube("bark", [(x, y - 0.25 * min(1.0, h * 0.25), z), (x, y + h * 0.30, z)], [r * 0.15, r * 0.10], 8)
        branches = 13
        crown = y + h * 0.955
        foot = y + h * 0.13
        for k in range(tiers):
            f = k / max(1, tiers - 1)
            rad = r * ((1.0 - f) ** 0.86 * 0.93 + 0.10)
            y_tip = foot + (crown - foot) * f * 0.90
            y_top = min(crown, y_tip + (crown - foot) / tiers * 1.95)
            spin = rng.uniform(0.0, math.tau)
            ring_in, ring_mid, ring_out = [], [], []
            for j in range(branches * 2):
                a = spin + math.tau * j / (branches * 2)
                tip = j % 2 == 0
                jit = rng.uniform(0.88, 1.10)
                ro = rad * (jit if tip else 0.70)
                yo = y_tip - (rad * 0.10 * jit if tip else -rad * 0.05)
                ca, sa = math.cos(a), math.sin(a)
                ring_in.append((x + ca * rad * 0.12, y_top, z + sa * rad * 0.12, ca, sa))
                ring_mid.append((x + ca * ro * 0.62, y_tip + (y_top - y_tip) * 0.36, z + sa * ro * 0.62, ca, sa))
                ring_out.append((x + ca * ro, yo, z + sa * ro, ca, sa))
                if tip and k < tiers - 1:
                    pick = (j // 2 + k * 3) % 5
                    c = (x + ca * ro * 0.97, yo - r * 0.035, z + sa * ro * 0.97)
                    if pick == 0:
                        self.ball(_BALLS[rng.randrange(4)], c, r * rng.uniform(0.062, 0.082),
                                  6 if detail >= 1 else 4, 10 if detail >= 1 else 7)
                    elif pick in (2, 4):
                        self.bulb(c, r * 0.036, BULBS[(j // 2 + k) % 4], halo if rng.random() < 0.5 else 0.0)
            slope = _unit((0.62, 0.78, 0.0))
            for mat, side in (("needle", 1.0), ("needle_dark", -1.0)):
                d = self.md(mat)
                rows = []
                for ring, lift in ((ring_in, 1.0), (ring_mid, 1.0), (ring_out, 0.86)):
                    row = []
                    for px, py, pz, ca, sa in ring:
                        n = _unit((ca * slope[0] * side, slope[1] * side * lift, sa * slope[0] * side))
                        row.append(d.vertex((px, py - (0.0 if side > 0 else r * 0.03), pz), n, (0.0, 0.0)))
                    rows.append(row)
                m = len(ring_in)
                for r0, r1 in ((rows[0], rows[1]), (rows[1], rows[2])):
                    for j in range(m):
                        d.quad(r0[j], r0[(j + 1) % m], r1[(j + 1) % m], r1[j])
        self.star((x, y + h * 1.02, z), r * 0.27, halo=halo * 3.2)
        self.star((x, y + h * 1.02, z), r * 0.27, yaw=math.pi / 2)

    def gift(self, x, y, z, s, wrap: str, ribbon: str, yaw: float) -> None:
        w, h, l = s, s * self.rng.uniform(0.62, 0.95), s * self.rng.uniform(0.85, 1.25)
        self.box(wrap, (x, y + h * 0.45, z), (w, h * 0.90, l), yaw)
        self.box(wrap, (x, y + h * 0.92, z), (w * 1.07, h * 0.18, l * 1.07), yaw)
        self.box(ribbon, (x, y + h * 0.51, z), (w * 1.10, h * 1.04, l * 0.17), yaw)
        self.box(ribbon, (x, y + h * 0.51, z), (w * 0.17, h * 1.04, l * 1.10), yaw)
        for sgn in (-1.0, 1.0):
            loop = []
            for i in range(9):
                a = math.tau * i / 8
                u = (0.5 - 0.5 * math.cos(a)) * w * 0.42 * sgn
                loop.append((x + u * math.cos(yaw), y + h * 1.03 + (0.12 + 0.12 * math.sin(a)) * w,
                             z - u * math.sin(yaw)))
            self.tube(ribbon, loop, w * 0.045, 5)

    def gifts(self, x, y_of, z, r0, r1, count, size) -> None:
        combos = (("red", "gold"), ("green", "red"), ("blue", "silver"), ("white", "red"), ("gold", "red"), ("silver", "blue"))
        for i in range(count):
            a = math.tau * (i + self.rng.uniform(-0.25, 0.25)) / count
            rr = self.rng.uniform(r0, r1)
            gx, gz = x + math.cos(a) * rr, z + math.sin(a) * rr
            wrap, rib = combos[self.rng.randrange(len(combos))]
            self.gift(gx, y_of(gx, gz) - 0.03, gz, size * self.rng.uniform(0.7, 1.25), wrap, rib, self.rng.uniform(0, 3))

    def candy_cane(self, x, y, z, h, r, toward) -> tuple:
        """Striped cane hooked toward `toward` (x, z). Returns the tip of the hook."""
        dx, dz = toward[0] - x, toward[1] - z
        L = math.hypot(dx, dz) or 1.0
        dx, dz = dx / L, dz / L
        hook = h * 0.15
        n = max(10, int(h * 5))
        pts = [(x, y + (h - hook) * i / n, z) for i in range(n + 1)]
        for i in range(1, 11):
            a = math.pi * 1.12 * i / 10
            u = hook * (1.0 - math.cos(a))
            pts.append((x + dx * u, y + h - hook + math.sin(a) * hook, z + dz * u))
        self.tube("red", pts, r, 12, mat2="white", stripe=3, twist=1.0)
        self.ball("white", pts[-1], r * 0.98, 5, 10)
        return pts[-1]

    def lantern(self, c, s, mat: str = "glow_warm", halo: float = 0.0) -> None:
        """Hanging lantern: glowing glass between two gold caps, four gold ribs and a ring."""
        x, y, z = c
        self.tube(mat, [(x, y - s * 0.50, z), (x, y - s * 0.15, z), (x, y + s * 0.20, z), (x, y + s * 0.48, z)],
                  [s * 0.24, s * 0.36, s * 0.36, s * 0.24], 12)
        self.cone("gold", (x, y + s * 0.44, z), (x, y + s * 0.86, z), s * 0.42, s * 0.05, 12)
        self.cone("gold", (x, y - s * 0.46, z), (x, y - s * 0.74, z), s * 0.32, s * 0.03, 12)
        for i in range(4):
            a = math.tau * i / 4 + 0.4
            ca, sa = math.cos(a), math.sin(a)
            self.tube("gold", [(x + ca * s * k, y + s * v, z + sa * s * k)
                               for k, v in ((0.28, -0.48), (0.39, -0.15), (0.39, 0.20), (0.28, 0.48))], s * 0.030, 5)
        if halo > 0.0:
            self.halos.append((x, y, z, halo, mat, 0.0))

    def string_lights(self, a, b, sag, step, bulb_r, wire_r, lanterns=(), lantern_s: float = 0.4,
                      halo: float = 0.0) -> None:
        length = math.dist(a, b)
        n = max(4, int(length / step))
        pts = sag_curve(a, b, sag, n)
        self.tube("wire", pts, wire_r, 4)
        skip = {round(u * n) for u in lanterns}
        for i in range(1, n):
            if i in skip:
                p = pts[i]
                drop = lantern_s * 1.45
                self.tube("wire", [p, (p[0], p[1] - drop + lantern_s * 0.8, p[2])], wire_r, 4)
                self.lantern((p[0], p[1] - drop, p[2]), lantern_s, halo=halo * 2.6)
                continue
            p = pts[i]
            self.ball("coal", (p[0], p[1] - bulb_r * 0.5, p[2]), bulb_r * 0.55, 3, 5)
            self.bulb((p[0], p[1] - bulb_r * 1.55, p[2]), bulb_r, BULBS[i % 4], halo if i % 2 == 0 else 0.0)

    def big_star(self, c, r) -> None:
        """Moravian star that hangs over the middle of the arena."""
        g = (1.0 + math.sqrt(5.0)) / 2.0
        dirs = [_unit(v) for s in (-1, 1) for t in (-g, g) for v in ((0, s, t), (s, t, 0), (t, 0, s))]
        dirs += [_unit((sx, sy, sz)) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        self.ball("glow_star", c, r * 0.36, 6, 12)
        for i, v in enumerate(dirs):
            L = r * (1.0 if i < 12 else 0.72)
            self.cone("glow_star" if i < 12 else "gold", tuple(c[k] + v[k] * r * 0.24 for k in range(3)),
                      tuple(c[k] + v[k] * L for k in range(3)), r * 0.17, 0.002, 5)
        self.halos.append((*c, r * 5.2, "glow_star", 0.0))

    def wreath(self, c, r, yaw) -> None:
        """Fir wreath facing `yaw`, with berries, lights and a red bow."""
        ux, uz = math.cos(yaw), -math.sin(yaw)          # the wreath's own horizontal axis
        nx, nz = math.sin(yaw), math.cos(yaw)           # the way it faces
        for i in range(22):
            a = math.tau * i / 22
            h, v = math.cos(a) * r, math.sin(a) * r
            p = (c[0] + ux * h, c[1] + v, c[2] + uz * h)
            for _ in range(3):
                t = a + 1.0 + self.rng.uniform(-0.9, 0.9)
                q = (p[0] + (ux * math.cos(t)) * r * 0.42 + nx * r * self.rng.uniform(0.0, 0.26),
                     p[1] + math.sin(t) * r * 0.42, p[2] + (uz * math.cos(t)) * r * 0.42 + nz * r * self.rng.uniform(0.0, 0.26))
                self.cone("needle" if self.rng.random() < 0.7 else "needle_dark", p, q, r * 0.13, 0.004, 5)
            f = (p[0] + nx * r * 0.20, p[1], p[2] + nz * r * 0.20)
            if i % 4 == 0:
                self.ball("red", f, r * 0.085, 4, 7)
            elif i % 4 == 2:
                self.bulb(f, r * 0.055, BULBS[(i // 4) % 4], r * 0.7)
        b = (c[0] + nx * r * 0.24, c[1] - r * 0.98, c[2] + nz * r * 0.24)
        for s in (-1.0, 1.0):
            loop = [(b[0] + ux * s * r * 0.46 * (0.5 - 0.5 * math.cos(math.tau * i / 8)),
                     b[1] + r * 0.17 * math.sin(math.tau * i / 8),
                     b[2] + uz * s * r * 0.46 * (0.5 - 0.5 * math.cos(math.tau * i / 8))) for i in range(9)]
            self.tube("red", loop, r * 0.065, 6)
            self.tube("red", [b, (b[0] + ux * s * r * 0.22, b[1] - r * 0.50, b[2] + uz * s * r * 0.22)], r * 0.06, 6)
        self.ball("gold", b, r * 0.10, 5, 8)

    def snowman(self, x, y, z, s, yaw) -> None:
        fx, fz = math.sin(yaw), math.cos(yaw)
        rx, rz = math.cos(yaw), -math.sin(yaw)
        self.ball("white", (x, y + s * 0.34, z), s * 0.42, 10, 18, 0.92)
        self.ball("white", (x, y + s * 0.92, z), s * 0.31, 10, 18, 0.94)
        hy = y + s * 1.36
        self.ball("white", (x, hy, z), s * 0.23, 10, 18)

        def on(cy, rad, side, up):
            """Point on the front of a snowball of radius `rad`."""
            k = math.sqrt(max(0.0, 1.0 - side * side - up * up))
            return (x + (fx * k + rx * side) * rad, cy + up * rad, z + (fz * k + rz * side) * rad)

        for side in (-0.36, 0.36):
            self.ball("coal", on(hy, s * 0.225, side, 0.28), s * 0.032, 4, 6)
        for i in range(5):
            u = (i - 2) * 0.20
            self.ball("coal", on(hy, s * 0.225, u, -0.50 + 0.9 * u * u), s * 0.019, 3, 5)
        nose = on(hy, s * 0.21, 0.0, 0.0)
        self.cone("carrot", nose, (nose[0] + fx * s * 0.24, nose[1] - s * 0.02, nose[2] + fz * s * 0.24), s * 0.042, 0.003, 8)
        for i in range(3):
            self.ball("coal", on(y + s * 0.92, s * 0.305, 0.0, 0.52 - i * 0.44), s * 0.028, 4, 6)
        self.cone("coal", (x, hy + s * 0.15, z), (x, hy + s * 0.19, z), s * 0.30, s * 0.30, 16)
        self.cone("coal", (x, hy + s * 0.19, z), (x, hy + s * 0.215, z), s * 0.30, 0.01, 16)
        self.cone("coal", (x, hy + s * 0.18, z), (x, hy + s * 0.50, z), s * 0.18, s * 0.19, 16)
        self.cone("coal", (x, hy + s * 0.50, z), (x, hy + s * 0.51, z), s * 0.19, 0.01, 16)
        self.cone("red", (x, hy + s * 0.20, z), (x, hy + s * 0.27, z), s * 0.188, s * 0.190, 16)
        ny = y + s * 1.155
        self.tube("red", [(x + math.cos(a) * s * 0.215, ny + 0.02 * s * math.sin(2 * a), z + math.sin(a) * s * 0.215)
                          for a in (math.tau * i / 16 for i in range(17))], s * 0.060, 7)
        k0 = (x + fx * s * 0.25 + rx * s * 0.09, ny, z + fz * s * 0.25 + rz * s * 0.09)
        self.tube("red", [k0, (k0[0] + fx * s * 0.07 + rx * s * 0.03, ny - s * 0.17, k0[2] + fz * s * 0.07 + rz * s * 0.03),
                          (k0[0] + fx * s * 0.09 + rx * s * 0.05, ny - s * 0.36, k0[2] + fz * s * 0.09 + rz * s * 0.05)],
                  [s * 0.050, s * 0.056, s * 0.060], 6)
        for sd in (-1.0, 1.0):
            a = (x + rx * sd * s * 0.26, y + s * 1.00, z + rz * sd * s * 0.26)
            b = (a[0] + rx * sd * s * 0.44, a[1] + s * 0.24, a[2] + rz * sd * s * 0.44)
            self.tube("bark", [a, b], [s * 0.026, s * 0.017], 5)
            for u, dy in ((0.10, 0.12), (0.14, -0.01)):
                self.tube("bark", [b, (b[0] + rx * sd * s * u, b[1] + s * dy, b[2] + rz * sd * s * u)], s * 0.013, 4)

    def sleigh(self, x, y, z, s, yaw, rider: bool = False) -> None:
        """Santa's sleigh: red curved body, gold runners, loaded with presents (`rider` leaves the seat free)."""
        cy, sy = math.cos(yaw), math.sin(yaw)

        def tr(p):
            return (x + (p[0] * cy + p[2] * sy) * s, y + p[1] * s, z + (-p[0] * sy + p[2] * cy) * s)

        side = [(-1.10, 0.42), (-1.18, 1.36), (-0.92, 1.40), (-0.62, 0.98), (0.10, 0.88), (0.62, 1.00), (1.02, 1.30),
                (1.22, 1.24), (1.10, 0.74), (0.78, 0.42)]
        cz = [p[0] for p in side]
        ctr = (sum(cz) / len(cz), 0.72)
        d = self.md("red")
        for sgn in (-1.0, 1.0):
            for off, nn in ((0.60, sgn), (0.54, -sgn)):
                n = (nn * cy, 0.0, -nn * sy)
                c = d.vertex(tr((sgn * off, ctr[1], ctr[0])), n, (0.5, 0.5))
                ids = [d.vertex(tr((sgn * off, h, l)), n, (0, 0)) for l, h in side]
                for i in range(len(ids)):
                    d.tri(c, ids[i], ids[(i + 1) % len(ids)])
            self.tube("gold", [tr((sgn * 0.57, h, l)) for l, h in side[1:8]], 0.045 * s, 7)
            run = [(-1.35, 0.10), (-0.6, 0.06), (0.4, 0.06), (1.1, 0.08), (1.5, 0.26), (1.66, 0.58), (1.52, 0.80), (1.36, 0.70)]
            self.tube("gold", [tr((sgn * 0.52, h, l)) for l, h in run], 0.05 * s, 7)
            for l in (-0.75, 0.0, 0.72):
                self.tube("gold", [tr((sgn * 0.52, 0.06, l)), tr((sgn * 0.54, 0.46, l))], 0.032 * s, 6)
        skin = [side[1], side[0], side[9], side[8], side[7]]
        for (l0, h0), (l1, h1) in zip(skin, skin[1:]):
            tx, th = l1 - l0, h1 - h0
            for out in (1.0, -1.0):
                n = _unit((0.0, -tx * out, th * out))
                k = 0.0 if out > 0 else 0.05
                nn = (n[2] * sy, n[1], n[2] * cy)
                pts = [tr((sx, h - n[1] * k * out, l - n[2] * k * out)) for sx, h, l in
                       ((-0.57, h0, l0), (0.57, h0, l0), (0.57, h1, l1), (-0.57, h1, l1))]
                self.md("red").face(pts, nn, ((0, 0), (1, 0), (1, 1), (0, 1)))
        for i, (gx, gl, gs, w, r) in enumerate(((-0.26, -0.62, 0.52, "green", "gold"), (0.24, -0.50, 0.46, "blue", "silver"),
                                                (-0.10, -0.02, 0.50, "white", "red"), (0.22, 0.36, 0.40, "gold", "red"),
                                                (0.02, -0.56, 0.40, "silver", "red"))):
            if rider and i in (2, 3):
                continue
            p = tr((gx, 0.50 if i < 4 else 0.96, gl))
            self.gift(p[0], p[1], p[2], gs * s, w, r, yaw + i * 0.4)

    def santa(self) -> None:
        """Santa on the seat of an unscaled sleigh at the origin, facing +z and holding the reins."""
        self.ball("red", (0.0, 1.02, 0.18), 0.40, 10, 16, 1.10)
        self.tube("coal", [(math.cos(a) * 0.405, 0.94, 0.18 + math.sin(a) * 0.405)
                           for a in (math.tau * i / 16 for i in range(17))], 0.045, 6)
        self.box("gold", (0.0, 0.94, 0.60), (0.16, 0.13, 0.04))
        self.tube("white", [(0.0, 0.82, 0.605), (0.0, 1.10, 0.59), (0.0, 1.36, 0.45)], 0.045, 6)
        for s in (-1.0, 1.0):                                       # thighs, arms and mittens
            self.tube("red", [(s * 0.17, 0.78, 0.30), (s * 0.20, 0.80, 0.66)], [0.17, 0.13], 8)
            self.ball("coal", (s * 0.20, 0.78, 0.74), 0.14, 6, 8)
            self.tube("red", [(s * 0.34, 1.30, 0.16), (s * 0.47, 1.10, 0.40), (s * 0.27, 1.12, 0.76)], [0.15, 0.13, 0.10], 8)
            self.tube("white", [(s * 0.29, 1.12, 0.71), (s * 0.25, 1.12, 0.79)], 0.12, 8)
            self.ball("coal", (s * 0.23, 1.13, 0.85), 0.085, 6, 8)
            self.ball("coal", (s * 0.085, 1.69, 0.415), 0.026, 4, 6)
        self.ball("skin", (0.0, 1.64, 0.20), 0.235, 8, 12)
        self.ball("skin", (0.0, 1.62, 0.45), 0.048, 5, 8)
        self.ball("white", (0.0, 1.47, 0.30), 0.225, 8, 12, 1.05)   # beard
        self.ball("white", (0.0, 1.32, 0.38), 0.140, 6, 10, 1.20)
        self.ball("white", (0.0, 1.565, 0.43), 0.070, 5, 8, 0.65)
        self.tube("white", [(math.cos(a) * 0.225, 1.78, 0.18 + math.sin(a) * 0.225)
                            for a in (math.tau * i / 14 for i in range(15))], 0.062, 7)
        self.tube("red", [(0.0, 1.76, 0.18), (0.0, 1.96, 0.13), (0.0, 2.08, 0.00), (0.0, 2.05, -0.17)],
                  [0.225, 0.155, 0.095, 0.045], 12)
        self.ball("white", (0.0, 2.02, -0.21), 0.085, 6, 8)
        self.ball("fur", (0.0, 1.14, -0.62), 0.42, 8, 12, 1.05)     # the sack
        self.tube("gold", [(0.0, 1.56, -0.62), (0.0, 1.62, -0.62)], 0.10, 8)
        self.cone("fur", (0.0, 1.60, -0.62), (0.0, 1.80, -0.64), 0.09, 0.17, 8)

    def reindeer(self, rudolph: bool = False) -> None:
        """Body, head, antlers and harness of a reindeer at the origin, facing +z (legs are separate)."""
        self.tube("fur", [(0.0, 1.10, -0.74), (0.0, 1.13, -0.68), (0.0, 1.12, -0.42), (0.0, 1.07, 0.0), (0.0, 1.10, 0.36),
                          (0.0, 1.17, 0.58), (0.0, 1.18, 0.66)], [0.01, 0.17, 0.255, 0.245, 0.265, 0.18, 0.01], 12)
        self.tube("fur", [(0.0, 1.16, 0.44), (0.0, 1.42, 0.66), (0.0, 1.68, 0.78)], [0.19, 0.135, 0.11], 10)
        self.ball("fur_light", (0.0, 1.12, 0.52), 0.19, 7, 10, 1.15)
        self.tube("fur", [(0.0, 1.71, 0.66), (0.0, 1.73, 0.76), (0.0, 1.67, 0.94), (0.0, 1.60, 1.12), (0.0, 1.59, 1.19)],
                  [0.02, 0.135, 0.125, 0.085, 0.02], 10)
        self.ball("fur_light", (0.0, 1.16, -0.76), 0.085, 5, 8, 1.3)
        if rudolph:
            self.bulb((0.0, 1.62, 1.21), 0.062, "bulb_red", halo=1.0)
        else:
            self.ball("coal", (0.0, 1.62, 1.19), 0.046, 5, 8)
        for s in (-1.0, 1.0):
            self.ball("coal", (s * 0.108, 1.72, 0.92), 0.024, 4, 6)
            self.cone("fur", (s * 0.10, 1.78, 0.74), (s * 0.27, 1.86, 0.70), 0.05, 0.005, 6)
            main = [(s * 0.06, 1.82, 0.76), (s * 0.20, 2.02, 0.66), (s * 0.34, 2.22, 0.62), (s * 0.34, 2.46, 0.70)]
            self.tube("antler", main, [0.032, 0.028, 0.022, 0.010], 6)
            for i, tip in ((1, (s * 0.20, 2.18, 0.86)), (2, (s * 0.50, 2.36, 0.56)), (2, (s * 0.24, 2.42, 0.50))):
                self.cone("antler", main[i], tip, 0.021, 0.006, 5)
        for z, r in ((0.30, 0.275), (-0.10, 0.262)):                # harness
            self.tube("red", [(math.cos(a) * r, 1.09 + math.sin(a) * r, z)
                              for a in (math.tau * i / 16 for i in range(17))], 0.032, 5)
        for a in (-2.2, -1.57, -0.94):
            self.ball("gold", (math.cos(a) * 0.31, 1.09 + math.sin(a) * 0.31, 0.30), 0.045, 5, 6)

    def reindeer_legs(self, hind: bool) -> None:
        """One pair of legs hanging from the hip at the origin, so it can swing as the deer gallops."""
        k = -1.0 if hind else 1.0
        for s in (-1.0, 1.0):
            dz = s * 0.05
            knee = (s * 0.135, -0.46, 0.10 * k + dz)
            foot = (s * 0.135, -0.90, (0.02 if hind else -0.12) + dz)
            self.tube("fur", [(s * 0.125, 0.06, dz), knee], [0.105, 0.052], 7)
            self.tube("fur_dark", [knee, foot], [0.052, 0.036], 6)
            self.cone("coal", foot, (foot[0], foot[1] - 0.10, foot[2] + 0.02), 0.045, 0.058, 7)


# -- arrangements ---------------------------------------------------------------------------
def build_board() -> dict[str, Decor]:
    """Trees on the 8 lamp corners, lights strung between them, and one end string per board end."""
    out = {"board": Decor(11), "end_red": Decor(12), "end_black": Decor(13)}
    d = out["board"]
    base = -0.05
    tops = {}
    for x, z in atmo.BOARD_CORNERS:
        outer = z > 0.0 or z < -10.0
        h, r = (1.62, 0.50) if outer else (1.12, 0.36)
        tx = x - 0.05 if x < 4.0 else x + 0.05
        d.tree(tx, base, z, h, r, tiers=8 if outer else 6, detail=0.5, halo=0.17)
        tops[(x, z)] = (tx, base + h * 0.96, z)
    for x in (-1.02, 9.02):
        for za, zb in ((0.96, -4.44), (-5.56, -10.96)):
            d.string_lights(tops[(x, za)], tops[(x, zb)], 0.34, 0.30, 0.034, 0.008,
                            lanterns=(0.34, 0.66), lantern_s=0.20, halo=0.20)
    for key, z in (("end_red", 0.96), ("end_black", -10.96)):
        out[key].string_lights(tops[(-1.02, z)], tops[(9.02, z)], 0.42, 0.32, 0.036, 0.008,
                               lanterns=(0.25, 0.5, 0.75), lantern_s=0.24, halo=0.21)
    return out


def build_arena(arena: Arena, height) -> Decor:
    """Decorations of one SKY arena; `height(x, z)` is the ground."""
    d = Decor(100 + list(Arena).index(arena))
    m, top = atmo.XMAS_MAST, atmo.XMAS_MAST_TOP
    tips = []
    for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        g = height(sx * m, sz * m)
        tips.append(d.candy_cane(sx * m, g - 0.5, sz * m, top + 1.1 - g, 0.24, (0.0, 0.0)))
    hub = (0.0, atmo.XMAS_STAR_Y + 1.75, 0.0)
    for i, tip in enumerate(tips):
        d.string_lights(tip, hub, 1.15, 0.85, 0.085, 0.018, lanterns=(0.26, 0.52, 0.78), lantern_s=0.55, halo=0.62)
        d.string_lights(tip, tips[(i + 1) % 4], 1.7, 1.0, 0.095, 0.018, lanterns=(0.2, 0.4, 0.6, 0.8), lantern_s=0.62,
                        halo=0.66)
    d.tube("wire", [hub, (0.0, atmo.XMAS_STAR_Y + 0.8, 0.0)], 0.02, 5)
    d.big_star((0.0, atmo.XMAS_STAR_Y, 0.0), 1.05)

    for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        for x, z in ((sx * 18.4, sz * 7.6), (sx * 7.6, sz * 18.4)):
            h = d.rng.uniform(5.6, 7.4)
            r = h * 0.30
            d.tree(x, height(x, z) - 0.10, z, h, r, tiers=10, halo=0.55)
            d.gifts(x, height, z, r * 0.66, r * 0.88, 7, 0.62)
    # candy canes along the edge, just behind the barrier
    for u in (-12.4, -4.2, 4.2, 12.4):
        for x, z in ((u, -17.0), (u, 17.0), (-17.0, u), (17.0, u)):
            d.candy_cane(x, height(x, z) - 0.2, z, 2.5, 0.11, (0.0, 0.0))
    men = [(0.0, 17.6), (-17.6, 0.0)]
    if arena is Arena.IMPERIAL_PALACE:
        for ox, oz in ((11.2, 0.0), (5.6, -9.7), (-5.6, -9.7), (-11.2, 0.0), (-5.6, 9.7), (5.6, 9.7)):
            L = math.hypot(ox, oz)
            ux, uz = -ox / L, -oz / L
            d.wreath((ox + ux * 0.66, 3.9, oz + uz * 0.66), 0.62, math.atan2(ux, uz))
        men.append((17.6, 0.0))
    elif arena is Arena.RIVERSIDE:
        men += [(1.7, 18.0), (-1.6, 18.2), (17.4, 1.2), (0.0, -17.6)]
    else:
        d.sleigh(0.0, height(0.0, -18.0), -18.0, 1.55, math.pi / 2)
        men.append((17.6, 0.0))
        d.gifts(3.6, height, -17.8, 0.3, 1.0, 5, 0.8)
    for x, z in men:
        s = d.rng.uniform(1.25, 1.7)
        d.snowman(x, height(x, z) - 0.05, z, s, math.atan2(-x, -z))
    return d


# -- runtime --------------------------------------------------------------------------------
def _cache(assets) -> dict:
    c = getattr(assets, "_christmas", None)
    if c is None:
        c = assets._christmas = {}
    return c


def _materials(assets) -> dict:
    c = _cache(assets)
    if "mats" not in c:
        mats = {}
        for name, (rgb, _m, _r, _e) in MATERIALS.items():
            m = assets._material(assets.arena_pbr)
            m.maps[rl.MATERIAL_MAP_ALBEDO].color = rl.Color(*rgb, 255)
            mats[name] = m
        c["mats"] = mats
    return c["mats"]


_pool: ThreadPoolExecutor | None = None
_built: dict[object, Future] = {}       # geometry being built off the main thread: "board", "santa" or an Arena


def _submit(key, build) -> None:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="christmas")
    if key not in _built:
        _built[key] = _pool.submit(build)


def prewarm_santa() -> None:
    from . import santa

    _submit("santa", santa.build)


def built(key) -> bool:
    return key in _built and _built[key].done()


def prewarm() -> None:
    """Build the geometry in the background so neither the board nor a duel stalls on it."""
    from ..battle.terrain import Terrain
    from .environment import Env

    _submit("board", build_board)
    for arena in Arena:
        _submit(arena, lambda a=arena: build_arena(a, Terrain.for_arena(a, Env.SKY).surface_y))


def take(key, build):
    """The prewarmed geometry for `key`, or build it now."""
    fut = _built.pop(key, None)
    return fut.result() if fut is not None else build()


def board_decor(assets) -> dict[str, Decor] | None:
    if getattr(assets, "arena_pbr", None) is None or not assets.arena_pbr.valid:
        return None
    c = _cache(assets)
    if "board" not in c:
        c["board"] = {k: d.upload(assets) for k, d in take("board", build_board).items()}
    return c["board"]


def arena_decor(assets, arena: Arena, height) -> Decor | None:
    if getattr(assets, "arena_pbr", None) is None or not assets.arena_pbr.valid:
        return None
    c = _cache(assets)
    if arena not in c:
        c[arena] = take(arena, lambda: build_arena(arena, height)).upload(assets)
    return c[arena]


def _twinkle(mat: str, t: float) -> float:
    """Each bulb colour breathes on its own beat."""
    if mat not in BULBS:
        return 1.0
    i = BULBS.index(mat)
    return 0.72 + 0.42 * (0.5 + 0.5 * math.sin(t * 2.3 + i * math.pi / 2.0)) ** 1.6


def draw_depth(assets, decor: Decor, y_offset: float = 0.0) -> None:
    xform = rl.matrix_translate(0.0, y_offset, 0.0)
    for mat, mesh in decor.meshes:
        if mat != "wire" and MATERIALS[mat][3] is None:
            mesh.draw(assets.depth_mat, xform)


def draw_opaque(assets, decor: Decor, t: float, y_offset: float = 0.0, glow: float = 1.0,
                snow: float | None = None, snow_after: float = 0.0, xforms=None) -> None:
    """Needs arena_pbr's frame uniforms (lights, fog, camera) to be set already.

    `xforms` draws one copy per matrix, setting each material up only once.

    `snow` thins the shader's snow cover so the firs stay green; `snow_after` puts the scene's value back."""
    sh = assets.arena_pbr
    mats = _materials(assets)
    for name in ("u_hasAlbedoMap", "u_hasMRMap", "u_hasNormalMap", "u_hasEmissiveMap"):
        sh.set_int(name, 0)
    if snow is not None:
        sh.set_float("u_snowStrength", snow)
    if xforms is None:
        xforms = (rl.matrix_translate(0.0, y_offset, 0.0),)
    for mat, mesh in decor.meshes:
        _rgb, metal, rough, em = MATERIALS[mat]
        sh.set_float("u_metallic", metal)
        sh.set_float("u_roughness", rough)
        k = _twinkle(mat, t) * glow
        sh.set_vec("u_emissiveFactor", (em[0] * k, em[1] * k, em[2] * k) if em else (0.0, 0.0, 0.0))
        for m in xforms:
            mesh.draw(mats[mat], m)
    sh.set_vec("u_emissiveFactor", (0.0, 0.0, 0.0))
    if snow is not None:
        sh.set_float("u_snowStrength", snow_after)


def draw_halos(assets, cam, decor: Decor, t: float, fade: float = 1.0, y_offset: float = 0.0) -> None:
    """Soft glow around the lights (additive billboards), thinned out on lower quality."""
    if fade <= 0.02 or not decor.halos or getattr(assets, "puff_tex", None) is None:
        return
    budget = (24, 60, 120, 200)[max(0, min(3, int(getattr(assets, "quality_tier", 2))))]
    halos = decor.halos
    if len(halos) > budget:
        cx, cy, cz = cam.position.x, cam.position.y, cam.position.z
        halos = sorted(halos, key=lambda h: ((h[0] - cx) ** 2 + (h[1] - cy) ** 2 + (h[2] - cz) ** 2) / (h[3] * h[3]))[:budget]
    gain = {m: _twinkle(m, t) for m in _HALO_RGB}
    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    for x, y, z, size, mat, _ph in halos:
        r, g, b = _HALO_RGB[mat]
        rl.draw_billboard(cam, assets.puff_tex, rl.Vector3(x, y + y_offset, z), size,
                          rl.Color(r, g, b, int(max(0.0, min(1.0, 0.44 * gain[mat] * fade)) * 255)))
    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()
    rl.rl_enable_depth_mask()
