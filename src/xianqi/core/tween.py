"""Small easing helpers (framerate-independent)."""

from __future__ import annotations

import math


def damp(current: float, target: float, rate: float, dt: float) -> float:
    """Exponential approach toward `target`; `rate` is 1/seconds."""
    return target + (current - target) * math.exp(-rate * dt)


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)
