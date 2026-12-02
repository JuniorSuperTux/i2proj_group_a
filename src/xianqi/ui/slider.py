"""Frameless luminous slider coherent with widgets.Selector and the Xianqi inlay UI."""
from __future__ import annotations

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp
from ..render.assets import INLAY_GOLD
from .widgets import C, _ui_sfx, glow_line, text


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class Slider:
    def __init__(self, get, set_, done=None) -> None:
        self.get, self.set, self.done = get, set_, done
        self.value = ""                       # percentage text, filled in by the settings scene
        self.color = config.CYAN_ACCENT
        self.disabled = False
        self.hovered = False
        self.dragging = False
        self.glow = 0.0
        self.sc = 1.0
        self.size = 22.0
        self.val_x = 0.0
        self.x = 0.0
        self.w = 100.0
        self.y = 0.0
        self.track = rl.Rectangle(0, 0, 10, 6)
        self.hit = rl.Rectangle(0, 0, 10, 10)

    def layout(self, font, x, y, w, size, align="left") -> None:
        self.sc = size / 22.0
        self.size = size
        self.x = x
        self.y = y
        self.w = w
        val_reserve = 114.0 * self.sc
        tw = max(72.0, w - val_reserve)
        th = max(4.0, 5.0 * self.sc)
        self.track = rl.Rectangle(x, y + size * 0.5 - th * 0.5, tw, th)
        self.hit = rl.Rectangle(x - 10 * self.sc, y - 8 * self.sc, tw + 20 * self.sc, size + 16 * self.sc)
        self.val_x = x + w

    def update(self, dt, mouse, clicked) -> None:
        was = self.hovered
        if self.disabled:
            self.hovered = False
            self.dragging = False
            self.glow = damp(self.glow, 0.0, 14.0, dt)
            return
        over = rl.check_collision_point_rec(mouse, self.hit)
        self.hovered = over or self.dragging
        if self.hovered and not was:
            _ui_sfx("ui_hover")
        self.glow = damp(self.glow, 1.0 if self.hovered else 0.0, 14.0, dt)
        if clicked and over:
            self.dragging = True
        if self.dragging:
            if rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
                if mouse.x > -9000:
                    u = _clamp((mouse.x - self.track.x) / max(1.0, self.track.width))
                    self.set(round(u, 2))
            else:
                self.dragging = False
                if self.done:
                    self.done()
        elif over:
            wheel = rl.get_mouse_wheel_move()
            if wheel:
                step = 0.05 if wheel > 0 else -0.05
                nxt = round(_clamp(self.get() + step), 2)
                if nxt != round(self.get(), 2):
                    self.set(nxt)
                    if self.done:
                        self.done()

    def draw(self, font) -> None:
        u = _clamp(self.get())
        t = self.track
        sc = self.sc
        g = self.glow
        cy = t.y + t.height * 0.5
        kx = t.x + t.width * u

        if self.disabled:
            dim = C(config.TEXT_DIM, 0.35)
            rl.draw_rectangle_rounded(t, 1.0, 6, rl.Color(255, 255, 255, 22))
            text(font, self.value, self.val_x, self.y + 1 * sc, self.size * 0.85, dim, spacing=1, align="right")
            return

        # Recessed obsidian rail + subtle gold-tinted rim
        rl.draw_rectangle_rounded(t, 1.0, 6, rl.Color(8, 10, 16, 210))
        rl.draw_rectangle_rounded_lines_ex(
            t, 1.0, 6, max(1.0, 1.1 * sc),
            rl.Color(INLAY_GOLD[0], INLAY_GOLD[1], INLAY_GOLD[2], int(55 + 75 * g)),
        )

        # Subtle quarter-step inlay ticks (25%, 50%, 75%)
        for frac in (0.25, 0.50, 0.75):
            tx = t.x + t.width * frac
            passed = frac <= u + 1e-4
            t_col = (
                int(self.color[0]), int(self.color[1]), int(self.color[2]),
                int((110 if passed else 45) + 45 * g),
            )
            _C.DrawLineEx((tx, cy - 5.5 * sc), (tx, cy + 5.5 * sc), max(1.0, 1.2 * sc), t_col)

        # Luminous accent fill + additive bloom along active span
        if u > 0.002:
            fw = max(t.height, t.width * u)
            fill = rl.Rectangle(t.x, t.y, fw, t.height)
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            bloom_r = (t.x - 2 * sc, t.y - 3.5 * sc, fw + 4 * sc, t.height + 7 * sc)
            _C.DrawRectangleRounded(
                bloom_r, 1.0, 6,
                (int(self.color[0]), int(self.color[1]), int(self.color[2]), int(36 + 52 * g)),
            )
            _C.EndBlendMode()
            rl.draw_rectangle_rounded(fill, 1.0, 6, C(self.color, 0.92))
            # Crisp specular highlight thread down the top half of the filled rail
            hi_h = max(1.0, t.height * 0.36)
            rl.draw_rectangle_rounded(
                rl.Rectangle(t.x + 1 * sc, t.y + 0.5 * sc, max(1.0, fw - 2 * sc), hi_h),
                1.0, 4, rl.Color(255, 250, 240, int(110 + 70 * g)),
            )

        # Rotated diamond inlay thumb (coherent with Xianqi piece inlay & selector accents)
        r_outer = (8.5 + 2.2 * g + (1.0 if self.dragging else 0.0)) * sc
        center = rl.Vector2(kx, cy)
        if g > 0.02 or self.dragging:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            _C.DrawPoly((kx, cy), 4, r_outer + 5.0 * sc, 0.0,
                        (int(self.color[0]), int(self.color[1]), int(self.color[2]), int((65 + 75 * g))))
            _C.EndBlendMode()
        rl.draw_poly(center, 4, r_outer + 1.8 * sc, 0.0, rl.Color(4, 5, 10, 210))
        rl.draw_poly(center, 4, r_outer, 0.0, C(INLAY_GOLD, 0.95))
        rl.draw_poly(center, 4, max(2.0, r_outer - 2.2 * sc), 0.0, rl.Color(16, 18, 28, 255))
        rl.draw_poly(center, 4, max(1.5, r_outer - 4.2 * sc), 0.0, C(self.color, 0.95 + 0.05 * g))

        # Percentage readout (brightens on hover, matching Selector value styling)
        base = self.color
        vcol = C((
            base[0] + (255 - base[0]) * g * 0.45,
            base[1] + (245 - base[1]) * g * 0.45,
            base[2] + (235 - base[2]) * g * 0.45,
        ))
        text(font, self.value, self.val_x, self.y + 1 * sc, self.size * 0.88, vcol, spacing=1, align="right")

        # Coherent Selector-style emissive underline when hovered or dragging
        if g > 0.02:
            glow_line(self.x + self.w * 0.5, self.y + self.size + 9 * sc,
                      self.w * (0.25 + 0.75 * g), self.color, config.TEXT_DIM, 0.25 + 0.75 * g)
