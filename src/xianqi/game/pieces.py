"""Piece identities for XIANQI: CHAOS.

Pure data — no rendering or networking imports, so the rules engine can be
unit-tested headless and run identically on host and client.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum


class Side(IntEnum):
    RED = 0
    BLACK = 1

    @property
    def opponent(self) -> "Side":
        return Side.BLACK if self is Side.RED else Side.RED

    @property
    def forward(self) -> int:
        """Row delta that moves this side toward the enemy baseline."""
        return 1 if self is Side.RED else -1

    @property
    def label(self) -> str:
        return "RED" if self is Side.RED else "BLACK"


class Kind(str, Enum):
    # Values double as FEN letters (uppercase = Red, lowercase = Black).
    GENERAL = "K"
    ADVISOR = "A"
    ELEPHANT = "B"
    HORSE = "N"
    CHARIOT = "R"
    CANNON = "C"
    SOLDIER = "P"
    QUEEN = "Q"  # promoted Soldier (Section 8.1)


GLYPHS: dict[Kind, tuple[str, str]] = {
    # (Red glyph, Black glyph)
    Kind.GENERAL: ("帥", "將"),
    Kind.ADVISOR: ("仕", "士"),
    Kind.ELEPHANT: ("相", "象"),
    Kind.HORSE: ("傌", "馬"),
    Kind.CHARIOT: ("俥", "車"),
    Kind.CANNON: ("炮", "包"),
    Kind.SOLDIER: ("兵", "卒"),
    Kind.QUEEN: ("龍", "龍"),      # the promoted Soldier: Dragon (30), neon glyph on the board
}

NAMES: dict[Kind, str] = {
    Kind.GENERAL: "General",
    Kind.ADVISOR: "Advisor",
    Kind.ELEPHANT: "Elephant",
    Kind.HORSE: "Horse",
    Kind.CHARIOT: "Chariot",
    Kind.CANNON: "Cannon",
    Kind.SOLDIER: "Soldier",
    Kind.QUEEN: "Dragon",          # 龍: the promoted Soldier (30)
}

# Rough material value, used for UI (captured tally) and tie-breaking only.
VALUES: dict[Kind, int] = {
    Kind.GENERAL: 1000,
    Kind.ADVISOR: 2,
    Kind.ELEPHANT: 2,
    Kind.HORSE: 4,
    Kind.CHARIOT: 9,
    Kind.CANNON: 4,
    Kind.SOLDIER: 1,
    Kind.QUEEN: 12,
}


@dataclass(frozen=True, slots=True)
class Piece:
    kind: Kind
    side: Side

    @property
    def glyph(self) -> str:
        return GLYPHS[self.kind][int(self.side)]

    @property
    def name(self) -> str:
        return NAMES[self.kind]

    @property
    def fen(self) -> str:
        return self.kind.value if self.side is Side.RED else self.kind.value.lower()

    @staticmethod
    def from_fen(ch: str) -> "Piece":
        side = Side.RED if ch.isupper() else Side.BLACK
        return Piece(Kind(ch.upper()), side)


ALL_GLYPHS: str = "".join(r + b for r, b in GLYPHS.values())
