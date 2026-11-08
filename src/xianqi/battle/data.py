"""Arena-duel tuning derived from the shared kit table (CLAUDE.md Sections 10, 13).

`game.kits.KITS` stays the single source of truth for HP / hover / block; this
module only parses it into numbers the real-time combat code needs and holds the
round constants of Section 13.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..game.kits import KITS
from ..game.pieces import GLYPHS, NAMES, Kind, Side

# -- Round rules (CLAUDE.md 13.3) -------------------------------------------
ROUND_DURATION_SEC = 180.0          # defender wins if it survives this long
LOW_HP_VIGNETTE_THRESHOLD = 0.30    # Section 13.2
JADE_ORB_SPAWN_INTERVAL_SEC = 45.0
JADE_ORB_HEAL = 35
JADE_ORB_MAX_ACTIVE = 3

# Placeholder ability cooldowns (seconds) until per-piece kits get their own.
COOLDOWN_BASIC = 0.6
COOLDOWN_SPECIAL = 6.0
COOLDOWN_BLOCK_DASH = 2.0

# Ultimate gauge (CLAUDE.md 16.4): passive recharge on top of the per-attack /
# per-hit gains, so a full gauge takes ~40 s without landing anything.
ULT_PASSIVE_PER_SEC = 2.5


@dataclass(frozen=True)
class FighterStats:
    kind: Kind
    max_hp: int
    ult_cost: int
    block_reduction: float     # 0..1 (first figure of the kit's "Block Red.")
    hover_time: float          # tau_hover (s)
    hover_ext: float           # delta tau per air attack (s)

    @property
    def name(self) -> str:
        return NAMES[self.kind].upper()

    def glyph(self, side: Side) -> str:
        return GLYPHS[self.kind][int(side)]


def _block(text: str) -> float:
    m = re.search(r"(\d+)\s*%", text)
    return int(m.group(1)) / 100.0 if m else 0.75


STATS: dict[Kind, FighterStats] = {
    k: FighterStats(k, kit.hp, kit.ult_cost, _block(kit.block), kit.hover, kit.hover_ext)
    for k, kit in KITS.items()
}


def stats(kind: Kind) -> FighterStats:
    return STATS[kind]


# Asset-pipeline piece keys (tools/blender, assets/models/manifest.json).
PIECE_KEY: dict[Kind, str] = {
    Kind.GENERAL: "general", Kind.ADVISOR: "advisor", Kind.ELEPHANT: "elephant", Kind.HORSE: "horse",
    Kind.CHARIOT: "chariot", Kind.CANNON: "cannon", Kind.SOLDIER: "soldier", Kind.QUEEN: "queen",
}
KIND_BY_KEY = {v: k for k, v in PIECE_KEY.items()}
