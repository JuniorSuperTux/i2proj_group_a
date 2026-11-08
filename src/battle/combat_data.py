"""
Static combat data: piece roster stats (CLAUDE.md §10.1), arena selection matrix
(CLAUDE.md §4) and battle-round tuning constants (CLAUDE.md §11).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Team(Enum):
    RED = "red"
    BLACK = "black"


class PieceType(Enum):
    GENERAL = "general"
    ADVISOR = "advisor"
    ELEPHANT = "elephant"
    HORSE = "horse"
    CHARIOT = "chariot"
    CANNON = "cannon"
    SOLDIER = "soldier"
    QUEEN = "queen"


@dataclass(frozen=True)
class PieceStats:
    display_name: str
    glyph_red: str
    glyph_black: str
    weapon: str
    max_hp: int
    ult_cost: int
    block_reduction: float
    hover_time: float

    def glyph(self, team: Team) -> str:
        return self.glyph_red if team is Team.RED else self.glyph_black


# CLAUDE.md §10.1 Master Kit table.
PIECE_STATS: dict[PieceType, PieceStats] = {
    PieceType.SOLDIER:  PieceStats("SOLDIER",  "兵", "卒", "Dao Sabre & Spear",        100, 100, 0.75, 1.8),
    PieceType.ADVISOR:  PieceStats("ADVISOR",  "仕", "士", "Dual Daggers & Crossbow",  140, 100, 0.75, 2.2),
    PieceType.ELEPHANT: PieceStats("ELEPHANT", "相", "象", "Dual Obsidian Hammers",    200, 100, 0.85, 0.8),
    PieceType.HORSE:    PieceStats("HORSE",    "傌", "馬", "Twin Scimitars & Lance",   120, 100, 0.85, 2.5),
    PieceType.CHARIOT:  PieceStats("CHARIOT",  "俥", "車", "Heavy Cleaver Glaive",     180, 100, 0.90, 1.2),
    PieceType.CANNON:   PieceStats("CANNON",   "炮", "包", "Hand Mortar Cannon",       110, 100, 0.80, 3.0),
    PieceType.GENERAL:  PieceStats("GENERAL",  "帥", "將", "Dragon Guan Dao",          220, 100, 0.95, 2.0),
    PieceType.QUEEN:    PieceStats("QUEEN",    "王", "后", "Dual Blazing Broadswords", 150, 100, 0.70, 2.8),
}

ALL_PIECE_GLYPHS: str = "".join(s.glyph_red + s.glyph_black for s in PIECE_STATS.values())


# ── Battle round tuning (CLAUDE.md §11) ──────────────────────────────────────
ROUND_DURATION_SEC = 180.0          # Defender wins if it survives this long
LOW_HP_VIGNETTE_THRESHOLD = 0.30    # Vignette activates below 30% HP
JADE_ORB_SPAWN_INTERVAL_SEC = 45.0
JADE_ORB_HEAL = 35
JADE_ORB_MAX_ACTIVE = 3

# Placeholder ability cooldowns (seconds) until per-piece kits are implemented.
DEFAULT_COOLDOWN_BASIC = 0.6
DEFAULT_COOLDOWN_SPECIAL = 6.0
DEFAULT_COOLDOWN_BLOCK_DASH = 2.0


# ── Arena selection matrix (CLAUDE.md §4) ────────────────────────────────────
class ArenaKind(Enum):
    IMPERIAL_PALACE = "IMPERIAL PALACE"
    RIVERSIDE = "RIVERSIDE"
    BATTLE_SCARRED_LAND = "BATTLE-SCARRED LAND"


def select_arena_kind(x: int, y: int) -> ArenaKind:
    """Map an engagement board coordinate (x in [0,8], y in [0,9]) to its arena."""
    if 3 <= x <= 5 and (0 <= y <= 2 or 7 <= y <= 9):
        return ArenaKind.IMPERIAL_PALACE
    if 3 <= y <= 6:
        return ArenaKind.RIVERSIDE
    return ArenaKind.BATTLE_SCARRED_LAND
