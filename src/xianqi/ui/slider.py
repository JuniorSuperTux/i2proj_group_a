"""Draggable slider with the same interface as widgets.Selector (so a settings Row can hold it)."""
from __future__ import annotations

import pyray as rl

from .. import config
from .widgets import C, text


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
        self.sc = 1.0
        self.size = 22.0
        self.val_x = 0.0
        self.track = rl.Rectangle(0, 0, 10, 6)
        self.hit = rl.Rectangle(0, 0, 10, 10)

    def layout(self, font, x, y, w, size, align="left") -> None:
        self.sc = size / 22.0
        self.size = size
        tw = max(60.0, w - 110 * self.sc)
        self.track = rl.Rectangle(x, y + size * 0.5 - 3 * self.sc, tw, 6 * self.sc)
        self.hit = rl.Rectangle(x - 10, y - 6 * self.sc, tw + 20, size + 12 * self.sc)
        self.val_x = x + w

    def update(self, dt, mouse, clicked) -> None:
        over = rl.check_collision_point_rec(mouse, self.hit)
        self.hovered = over or self.dragging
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

    def draw(self, font) -> None:
        u = _clamp(self.get())
        t = self.track
        glow = 1.0 if self.hovered else 0.0
        rl.draw_rectangle_rounded(t, 1.0, 8, rl.Color(255, 255, 255, 38))
        if u > 0.0:
            fill = rl.Rectangle(t.x, t.y, max(t.height, t.width * u), t.height)
            rl.draw_rectangle_rounded(fill, 1.0, 8, C(self.color))
        kx = int(t.x + t.width * u)
        ky = int(t.y + t.height * 0.5)
        r = (8 + 2 * glow) * self.sc
        rl.draw_circle(kx, ky, r + 2 * self.sc, rl.Color(0, 0, 0, 120))
        rl.draw_circle(kx, ky, r, rl.Color(245, 240, 230, 255))
        text(font, self.value, self.val_x, ky - self.size * 0.4, self.size * 0.85, C(self.color),
             spacing=1, align="right")
