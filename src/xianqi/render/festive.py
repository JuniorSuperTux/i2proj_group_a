"""Christmas mode switch for the SKY battlefield.

One process-wide flag: menus set it from the player's profile, and a match sets it from
the host's lobby choice so both players see the same world. It only ever changes how
SKY looks (never the rules, damage or collisions)."""

from __future__ import annotations

from .environment import Env

_enabled = False


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)


def enabled() -> bool:
    return _enabled


def active(env) -> bool:
    """True when `env` should be drawn in its Christmas dress (SKY only)."""
    return _enabled and env is Env.SKY
