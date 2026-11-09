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
ROUND_DURATION_SEC = 180.0          # attacker wins if the round is still open after this (17.1)
LOW_HP_VIGNETTE_THRESHOLD = 0.30    # Section 13.2
JADE_ORB_SPAWN_INTERVAL_SEC = 45.0  # (legacy name) see PICKUPS below
JADE_ORB_HEAL = 35
JADE_ORB_MAX_ACTIVE = 3

# Pickups (19.6): heal pill every 20 s (green), enhancement soda can every 15 s (blue).
PILL_INTERVAL_SEC = 20.0
CAN_INTERVAL_SEC = 15.0
PICKUP_MAX_EACH = 2
PILL_HEAL = 35.0
BOOST_SEC = 7.0
BOOST_DAMAGE = 1.3          # damage dealt x1.3
BOOST_DEFENSE = 0.7         # damage taken x0.7
BOOST_SPEED = 1.1           # a little extra run speed while boosted

# Ability cooldowns (seconds), shared by every kit (CLAUDE.md 17.2).
COOLDOWN_BASIC = 0.35         # reduced (19.1)
COOLDOWN_SPECIAL = 6.0
COOLDOWN_DASH = 1.0          # reduced again (19.1)

# Dash (17.3): a 1.0x dash covers DASH_DISTANCE in DASH_TIME; no invulnerability.
DASH_DISTANCE = 4.0
DASH_TIME = 0.26           # longer, eased burst (20.7)

# Melee reach (17.2): every melee weapon is stretched along its blade.
WEAPON_REACH = 2.2          # blade length / hit box length multiplier
WEAPON_GIRTH = 1.2          # cross-section multiplier so long blades don't look spindly
SPECIAL_HIT_SCALE = 1.5     # sword-kit / General special: bigger slash hit box
SPECIAL_DAMAGE_SCALE = 1.5

# Ultimates (17.4): every Q is a timed buff on a full 100-point gauge.
ULT_SWORD_SEC = 6.0         # sword kit: BASIC and SPECIAL cooldowns halved
ULT_CANNON_SEC = 5.0        # cannon: every shot fires twice
ULT_GENERAL_SEC = 5.0       # general: invulnerable
ULT_QUEEN_SEC = 6.5         # queen: 45-damage slices that leave flames
CANNON_DOUBLE_SHOT_GAP = 0.12

# Cannon shells (17.5): two damage rings around the blast centre.
SHELL_INNER_R, SHELL_OUTER_R = 1.5, 3.5
SHELL_INNER_DMG, SHELL_OUTER_DMG = 50.0, 25.0
SHELL_SPECIAL_RADIUS = 2.0  # special shell: radii x2, damage x1.5

# General special wave (17.6) and Queen flames (17.7).
WAVE_DAMAGE = 30.0
WAVE_SPEED = 20.0
WAVE_RANGE = 20.0
WAVE_RADIUS = 1.8
QUEEN_FLAME_SEC = 2.0
QUEEN_FLAME_DPS = 15.0
QUEEN_ULT_DAMAGE = 45.0

# Ultimate gauge (CLAUDE.md 16.4): passive recharge on top of the per-attack /
# per-hit gains, so a full gauge takes ~40 s without landing anything.
ULT_PASSIVE_PER_SEC = 2.5

# Status effects (19.3).
DASH_DAMAGE_TAKEN = 0.5     # a dashing fighter takes half damage and ignores forced movement
DOUBLE_JUMP_VY = 10.0
STUN_GLITTER_RATE = 40.0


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


# -- Duel kits (CLAUDE.md 17, 19) ---------------------------------------------
@dataclass(frozen=True)
class DuelKit:
    kit: str          # chains | spear | guandao | pawn | crossbow | cannon | kanabo | queen
    move: float       # x RUN_SPEED (ground and air control)
    dash: float       # x DASH_DISTANCE
    damage: float     # base damage per basic hit (tier, 19.4); cannon: inner-ring blast
    ult_time: float   # seconds the ultimate effect lasts (HUD "ACTIVE")

    @property
    def ranged(self) -> bool:
        return self.kit == "cannon"

    @property
    def family(self) -> str:
        return {"chains": "chains", "spear": "polearm", "guandao": "polearm", "crossbow": "crossbow",
                "cannon": "cannon"}.get(self.kit, "blade")

    @property
    def combo(self) -> tuple:
        """Damage multipliers of the basic chain; the last step is the finisher."""
        if self.kit == "chains":
            return COMBO_MULT_3
        if self.kit in ("cannon", "crossbow"):
            return (1.0,)
        return COMBO_MULT_4


# Basic-attack chain (19.4): consecutive presses cycle the steps in order; a pause
# longer than COMBO_RESET_SEC restarts at step 1. The finisher hits hardest.
COMBO_MULT_4 = (1.0, 1.1, 1.25, 2.0)
COMBO_MULT_3 = (1.0, 1.15, 2.0)
COMBO_RESET_SEC = 0.8

# Tier damage (19.4), roughly following xiangqi piece values.
KIT: dict[Kind, DuelKit] = {
    Kind.SOLDIER: DuelKit("pawn", 1.0, 1.0, 12.0, 4.0),
    Kind.ADVISOR: DuelKit("kanabo", 1.0, 1.0, 15.0, 2.4),
    Kind.ELEPHANT: DuelKit("crossbow", 1.0, 0.6, 12.0, 6.0),
    Kind.HORSE: DuelKit("spear", 2.0, 1.5, 18.0, 2.4),
    Kind.CHARIOT: DuelKit("guandao", 1.5, 1.5, 22.0, 3.6),
    Kind.CANNON: DuelKit("cannon", 1.0, 2.0, SHELL_INNER_DMG, 7.0),
    Kind.GENERAL: DuelKit("chains", 1.2, 1.5, 20.0, 5.0),
    Kind.QUEEN: DuelKit("queen", 2.0, 1.75, 20.0, ULT_QUEEN_SEC),
}


def kit(kind: Kind) -> DuelKit:
    return KIT[kind]


# Asset-pipeline piece keys (tools/blender, assets/models/manifest.json).
PIECE_KEY: dict[Kind, str] = {
    Kind.GENERAL: "general", Kind.ADVISOR: "advisor", Kind.ELEPHANT: "elephant", Kind.HORSE: "horse",
    Kind.CHARIOT: "chariot", Kind.CANNON: "cannon", Kind.SOLDIER: "soldier", Kind.QUEEN: "queen",
}
KIND_BY_KEY = {v: k for k, v in PIECE_KEY.items()}
