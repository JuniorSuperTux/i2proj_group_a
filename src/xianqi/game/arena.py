"""Battle arena selection matrix (CLAUDE.md Section 4).

When a capture is attempted, the engagement coordinate decides which of the
three 3D fighting arenas hosts the duel.
"""

from __future__ import annotations

from enum import Enum


class Arena(str, Enum):
    IMPERIAL_PALACE = "imperial_palace"
    RIVERSIDE = "riverside"
    BATTLE_SCARRED_LAND = "battle_scarred_land"

    @property
    def title(self) -> str:
        return {
            Arena.IMPERIAL_PALACE: "IMPERIAL PALACE ARENA",
            Arena.RIVERSIDE: "RIVERSIDE ARENA",
            Arena.BATTLE_SCARRED_LAND: "BATTLE-SCARRED LAND ARENA",
        }[self]


def in_palace(x: int, y: int) -> bool:
    return 3 <= x <= 5 and (0 <= y <= 2 or 7 <= y <= 9)


def select_arena(x: int, y: int) -> Arena:
    if in_palace(x, y):
        return Arena.IMPERIAL_PALACE
    if 3 <= y <= 6:
        return Arena.RIVERSIDE
    return Arena.BATTLE_SCARRED_LAND
