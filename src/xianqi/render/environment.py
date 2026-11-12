"""Battlefield environments the plateaus float over (CLAUDE.md 12.1)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Env(str, Enum):
    SEA = "sea"
    SKY = "sky"
    LAVA = "lava"

    @property
    def title(self) -> str:
        return self.value.upper()

    def next(self, step: int = 1) -> "Env":
        order = list(Env)
        return order[(order.index(self) + step) % len(order)]

    @staticmethod
    def parse(v, default: "Env | None" = None) -> "Env":
        if isinstance(v, Env):
            return v
        try:
            val = v.value if hasattr(v, "value") else str(v).lower()
            return Env(val)
        except ValueError:
            return default or Env.SEA


@dataclass(frozen=True)
class EnvSpec:
    surface_y: float          # height of the water / cloud deck / lava
    wave_scale: float         # Gerstner amplitude multiplier
    wave_speed: float         # Gerstner phase speed multiplier
    bounce: tuple             # ambient bounce light (RGB 0-255)
    void_glow: tuple          # dark_void.fs glow colour (linear 0-1)
    void_base: tuple          # dark_void.fs base colour
    sky_backdrop: bool        # draw the bright sky gradient instead of the void
    fade: tuple               # surface fade-to-backdrop radii (start, end)
    blurb: str


SPECS: dict[Env, EnvSpec] = {
    Env.SEA: EnvSpec(-0.20, 1.0, 1.0, (10, 40, 60), (0.015, 0.04, 0.08), (0.010, 0.010, 0.018), False, (11.0, 24.0),
                     "Dark water - fallen pieces splash and sink"),
    Env.SKY: EnvSpec(-4.5, 1.6, 0.45, (40, 60, 90), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), True, (16.0, 30.0),
                     "Above the clouds - fallen pieces plunge through the cloud sea"),
    Env.LAVA: EnvSpec(-0.35, 0.55, 0.30, (70, 22, 5), (0.09, 0.025, 0.008), (0.020, 0.006, 0.004), False, (11.0, 24.0),
                      "Molten lava - fallen pieces ignite, flare and sink"),
}


def spec(env: Env) -> EnvSpec:
    return SPECS[env]
