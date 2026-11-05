"""
Cosmic void background: animated floating gel discs + dark void shader layer.

The 16-24 floating Xianqi discs are simulated with the elastic collision
physics described in SPECS.md §2.1:

    v1' = v1 − (2m2 / (m1+m2)) * (<v1−v2, x1−x2> / |x1−x2|²) * (x1−x2)

Rendered purely with pyray 2-D calls so we have zero OpenGL state conflicts
while the main render happens in 3-D mode separately.
"""

import math
import random
from dataclasses import dataclass, field
from typing import List
import pyray as pr

RESTITUTION = 0.95       # elastic collision coefficient


@dataclass
class GelDisc:
    x:   float
    y:   float
    vx:  float
    vy:  float
    r:   float           # radius in pixels
    mass: float          # proportional to r²
    # visual
    team_red: bool       # True → crimson palette, False → cyan palette
    glyph:    str        # e.g. "帥", "包", "傌" …
    alpha:    int        # overall disc alpha (0-255)
    phase:    float      # individual time phase for pulsing


# All Xianqi glyphs that may appear on background discs
_DISC_GLYPHS = ["帥", "將", "俥", "車", "傌", "馬", "相", "象",
                "炮", "包", "仕", "士", "兵", "卒", "后"]


def _make_discs(count: int, sw: int, sh: int) -> List[GelDisc]:
    discs: List[GelDisc] = []
    for i in range(count):
        r     = random.uniform(28, 55)
        speed = random.uniform(18, 55)
        angle = random.uniform(0, math.tau)
        discs.append(GelDisc(
            x     = random.uniform(r, sw - r),
            y     = random.uniform(r, sh - r),
            vx    = math.cos(angle) * speed,
            vy    = math.sin(angle) * speed,
            r     = r,
            mass  = r * r,
            team_red = (i % 2 == 0),
            glyph    = _DISC_GLYPHS[i % len(_DISC_GLYPHS)],
            alpha    = random.randint(55, 120),
            phase    = random.uniform(0, math.tau),
        ))
    return discs


class VoidBackground:
    """
    Maintains and renders the animated dark-void background with floating
    Xianqi gel discs.  Call update() each frame, then draw() inside a
    BeginDrawing / EndDrawing block (but *outside* BeginMode3D).
    """

    DISC_COUNT = 20   # spec: 16-24

    def __init__(self, screen_w: int, screen_h: int):
        self.sw = screen_w
        self.sh = screen_h
        self.discs = _make_discs(self.DISC_COUNT, screen_w, screen_h)
        self.time  = 0.0

    def resize(self, sw: int, sh: int) -> None:
        self.sw = sw
        self.sh = sh

    # ── physics ──────────────────────────────────────────────────────────────

    def update(self, dt: float) -> None:
        self.time += dt
        discs = self.discs
        n     = len(discs)

        # Integrate positions
        for d in discs:
            d.x += d.vx * dt
            d.y += d.vy * dt

        # Boundary reflection
        for d in discs:
            if d.x - d.r < 0:
                d.x  = d.r
                d.vx = abs(d.vx)
            elif d.x + d.r > self.sw:
                d.x  = self.sw - d.r
                d.vx = -abs(d.vx)
            if d.y - d.r < 0:
                d.y  = d.r
                d.vy = abs(d.vy)
            elif d.y + d.r > self.sh:
                d.y  = self.sh - d.r
                d.vy = -abs(d.vy)

        # Elastic pair collisions  (spec §2.1 impulse equation)
        for i in range(n):
            for j in range(i + 1, n):
                a = discs[i]
                b = discs[j]
                dx = a.x - b.x
                dy = a.y - b.y
                dist_sq = dx * dx + dy * dy
                min_dist = a.r + b.r
                if dist_sq >= min_dist * min_dist or dist_sq < 1e-9:
                    continue

                dist = math.sqrt(dist_sq)
                # Relative velocity
                rvx = a.vx - b.vx
                rvy = a.vy - b.vy
                dot = rvx * dx + rvy * dy

                # Only resolve if approaching
                if dot >= 0:
                    continue

                # Impulse scalar (elastic, RESTITUTION applied)
                impulse = RESTITUTION * 2.0 * dot / ((a.mass + b.mass) * dist_sq)

                a.vx -= impulse * b.mass * dx
                a.vy -= impulse * b.mass * dy
                b.vx += impulse * a.mass * dx
                b.vy += impulse * a.mass * dy

                # Positional correction – push apart so they don't overlap
                overlap  = (min_dist - dist) * 0.5
                nx, ny   = dx / dist, dy / dist
                a.x += nx * overlap
                a.y += ny * overlap
                b.x -= nx * overlap
                b.y -= ny * overlap

    # ── rendering ────────────────────────────────────────────────────────────

    def draw(self, font: pr.Font | None = None) -> None:
        sw, sh, t = self.sw, self.sh, self.time

        # 1. Obsidian clear (already called via ClearBackground in main loop, but
        #    we also draw a full-screen rect for the subtle radial glow below)
        pr.draw_rectangle(0, 0, sw, sh, pr.Color(4, 4, 6, 255))

        # 2. Subtle central radial ambient glow
        for i in range(6, 0, -1):
            radius = int(sh * 0.18 * i)
            alpha  = int(12 / i)
            pr.draw_circle(sw // 2, sh // 2, radius,
                           pr.Color(10, 25, 55, alpha))

        # 3. Animated floating particles (tiny bright dots)
        random.seed(42)   # deterministic twinkle positions
        for _ in range(60):
            px = random.randint(0, sw)
            py = random.randint(0, sh)
            # each dot twinkles at its own rate
            twinkle = 0.5 + 0.5 * math.sin(t * random.uniform(0.6, 2.2) + random.uniform(0, math.tau))
            a = int(twinkle * 90)
            pr.draw_circle(px, py, 1, pr.Color(80, 160, 255, a))
        random.seed()     # restore randomness

        # 4. Floating gel discs
        for d in self.discs:
            pulse = 0.75 + 0.25 * math.sin(t * 1.4 + d.phase)
            alpha = int(d.alpha * pulse)

            if d.team_red:
                core = pr.Color(255, 42, 75,  alpha)
                rim  = pr.Color(255, 90, 120, min(alpha + 40, 255))
                txt_col = pr.Color(255, 150, 170, min(alpha + 80, 255))
            else:
                core = pr.Color(0, 180, 255, alpha)
                rim  = pr.Color(0, 229, 255, min(alpha + 40, 255))
                txt_col = pr.Color(120, 240, 255, min(alpha + 80, 255))

            cx, cy, r = int(d.x), int(d.y), int(d.r)

            # Outer rim ring
            pr.draw_circle(cx, cy, r + 2, pr.Color(rim.r, rim.g, rim.b, alpha // 3))
            # Inner translucent gel body
            pr.draw_circle(cx, cy, r,       pr.Color(core.r // 4, core.g // 4, core.b // 4, alpha))
            # Bright rim ring (line)
            pr.draw_circle_lines(cx, cy, r, pr.Color(rim.r, rim.g, rim.b, min(alpha * 2, 255)))
            # Specular highlight
            pr.draw_circle(cx - r // 4, cy - r // 4, max(2, r // 5),
                           pr.Color(255, 255, 255, alpha // 3))

            # Glyph label
            font_size = max(10, int(r * 0.65))
            if font:
                txt_v = pr.measure_text_ex(font, d.glyph, float(font_size), 1.0)
                tx = cx - int(txt_v.x) // 2
                ty = cy - int(txt_v.y) // 2
                pr.draw_text_ex(font, d.glyph, pr.Vector2(tx, ty), float(font_size), 1.0, txt_col)
            else:
                tw = pr.measure_text(d.glyph, font_size)
                pr.draw_text(d.glyph, cx - tw // 2, cy - font_size // 2, font_size, txt_col)

        # 5. Very dark vignette (darkens corners)
        for i in range(4, 0, -1):
            thickness = sh // (3 * i)
            alpha = int(160 / i)
            pr.draw_rectangle(0,         0,            thickness, sh,  pr.Color(0, 0, 0, alpha))
            pr.draw_rectangle(sw - thickness, 0,       thickness, sh,  pr.Color(0, 0, 0, alpha))
            pr.draw_rectangle(0,         0,            sw, thickness,   pr.Color(0, 0, 0, alpha))
            pr.draw_rectangle(0,         sh - thickness, sw, thickness, pr.Color(0, 0, 0, alpha))
