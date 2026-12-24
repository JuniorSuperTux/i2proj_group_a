"""Frameless luminous slider coherent with widgets.Selector and the Xianqi inlay UI."""
from __future__ import annotations

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp
from ..render.assets import INLAY_GOLD
from .widgets import C, _ui_sfx, draw_aero_panel, glow_line, measure, text, ui_scale


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class Slider:
    def __init__(self, get, set_, done=None, *, allow_wheel: bool = True) -> None:
        self.get, self.set, self.done = get, set_, done
        self.allow_wheel = bool(allow_wheel)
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
        self.h = 38.0
        self.track = rl.Rectangle(0, 0, 10, 6)
        self.hit = rl.Rectangle(0, 0, 10, 10)

    def layout(self, font, x, y, w, size, align="left") -> None:
        sc = ui_scale()
        self.sc = sc
        self.size = size
        self.x = x
        self.y = y
        self.w = w
        self.h = max(46.0 * sc, size + 22.0 * sc)
        pad_x = 16.0 * sc
        val_reserve = 82.0 * sc
        tw = max(72.0, w - pad_x * 2 - val_reserve)
        th = max(6.0, 7.0 * sc)
        self.track = rl.Rectangle(x + pad_x, y + self.h * 0.5 - th * 0.5, tw, th)
        self.hit = rl.Rectangle(x, y, w, self.h)
        self.val_x = x + w - pad_x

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
        elif over and self.allow_wheel:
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
        outer = rl.Rectangle(self.x, self.y, self.w, self.h)
        vsz = max(14.0, 16.0 * sc)
        vm = measure(font, self.value, vsz, 1.0)
        vy = self.y + (self.h - vm.y) * 0.50

        draw_aero_panel(
            outer,
            alpha=0.45 if self.disabled else 1.0,
            accent=self.color,
            tint="wood",
            roundness=0.20,
            glow=0.0 if self.disabled else g * 0.85,
            border_thick=1.4,
        )

        if self.disabled:
            dim = C(config.TEXT_DIM, 0.35)
            rl.draw_rectangle_rounded(t, 1.0, 6, rl.Color(255, 255, 255, 22))
            text(font, self.value, self.val_x, vy, vsz, dim, spacing=1.0, shadow=False, align="right")
            return

        # Recessed rail + subtle brass rim
        rl.draw_rectangle_rounded(t, 1.0, 6, rl.Color(8, 10, 14, 215))
        rl.draw_rectangle_rounded_lines_ex(
            t, 1.0, 6, max(1.0, 1.0 * sc),
            rl.Color(INLAY_GOLD[0], INLAY_GOLD[1], INLAY_GOLD[2], int(55 + 75 * g)),
        )

        # Quarter-step inlay ticks (25%, 50%, 75%)
        for frac in (0.25, 0.50, 0.75):
            tx = t.x + t.width * frac
            passed = frac <= u + 1e-4
            t_col = (
                int(self.color[0]), int(self.color[1]), int(self.color[2]),
                int((115 if passed else 45) + 45 * g),
            )
            _C.DrawLineEx((tx, cy - 5.0 * sc), (tx, cy + 5.0 * sc), max(1.0, 1.1 * sc), t_col)

        # Luminous fill + Frutiger Aero specular highlight thread
        if u > 0.002:
            fw = max(t.height, t.width * u)
            fill = rl.Rectangle(t.x, t.y, fw, t.height)
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            bloom_r = (t.x - 2 * sc, t.y - 3.0 * sc, fw + 4 * sc, t.height + 6 * sc)
            _C.DrawRectangleRounded(
                bloom_r, 1.0, 6,
                (int(self.color[0]), int(self.color[1]), int(self.color[2]), int(36 + 52 * g)),
            )
            _C.EndBlendMode()
            rl.draw_rectangle_rounded(fill, 1.0, 6, C(self.color, 0.92))
            hi_h = max(1.0, t.height * 0.38)
            rl.draw_rectangle_rounded(
                rl.Rectangle(t.x + 1 * sc, t.y + 0.5 * sc, max(1.0, fw - 2 * sc), hi_h),
                1.0, 4, rl.Color(238, 252, 255, int(125 + 65 * g)),
            )

        # Rotated brass diamond thumb
        r_outer = (8.0 + 2.0 * g + (1.0 if self.dragging else 0.0)) * sc
        center = rl.Vector2(kx, cy)
        if g > 0.02 or self.dragging:
            _C.BeginBlendMode(_C.BLEND_ADDITIVE)
            _C.DrawPoly((kx, cy), 4, r_outer + 4.5 * sc, 0.0,
                        (int(self.color[0]), int(self.color[1]), int(self.color[2]), int(65 + 75 * g)))
            _C.EndBlendMode()
        rl.draw_poly(center, 4, r_outer + 1.6 * sc, 0.0, rl.Color(6, 5, 8, 220))
        rl.draw_poly(center, 4, r_outer, 0.0, C(INLAY_GOLD, 0.96))
        rl.draw_poly(center, 4, max(2.0, r_outer - 2.2 * sc), 0.0, rl.Color(16, 18, 24, 255))
        rl.draw_poly(center, 4, max(1.5, r_outer - 4.0 * sc), 0.0, C(self.color, 0.96))

        base = self.color
        vcol = C((
            base[0] + (255 - base[0]) * g * 0.45,
            base[1] + (245 - base[1]) * g * 0.45,
            base[2] + (235 - base[2]) * g * 0.45,
        ))
        text(font, self.value, self.val_x, vy, vsz, vcol, spacing=1.0, shadow=True, align="right")

        if g > 0.02:
            glow_line(self.x + self.w * 0.5, self.y + self.h - 1.0,
                      self.w * (0.3 + 0.62 * g), self.color, INLAY_GOLD, 0.85 * g)
