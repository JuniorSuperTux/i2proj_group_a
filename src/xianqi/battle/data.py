"""Arena-duel tuning derived from the shared kit table (CLAUDE.md Sections 10, 13).

`game.kits.KITS` stays the single source of truth for HP / ultimate cost; this
module holds the real-time combat constants and per-piece duel kits.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..game.kits import KITS
from ..game.pieces import GLYPHS, NAMES, Kind, Side

# -- Round rules (CLAUDE.md 13.3) -------------------------------------------
ROUND_DURATION_SEC = 180.0          # attacker wins if the round is still open after this (17.1)
LOW_HP_VIGNETTE_THRESHOLD = 0.30    # Section 13.2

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

# Dragon ultimate duration (seconds).
ULT_QUEEN_SEC = 6.5         # Dragon (23): 6.5 s of flame breath

# Cannon shells (17.5): two damage rings around the blast centre.
SHELL_INNER_R, SHELL_OUTER_R = 1.5, 3.5
SHELL_INNER_DMG, SHELL_OUTER_DMG = 50.0, 25.0
SHELL_SPECIAL_RADIUS = 2.0  # special shell: radii x2, damage x1.5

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

    @property
    def name(self) -> str:
        return NAMES[self.kind].upper()

    def glyph(self, side: Side) -> str:
        return GLYPHS[self.kind][int(side)]


STATS: dict[Kind, FighterStats] = {
    k: FighterStats(k, kit.hp, kit.ult_cost)
    for k, kit in KITS.items()
}


def stats(kind: Kind) -> FighterStats:
    return STATS[kind]


# -- Duel kits (CLAUDE.md 17, 19) ---------------------------------------------
@dataclass(frozen=True)
class DuelKit:
    kit: str          # spear | guandao | pawn | crossbow | cannon | gspear | queen
    move: float       # x RUN_SPEED (ground and air control)
    dash: float       # x DASH_DISTANCE
    damage: float     # base damage per basic hit (tier, 19.4); cannon: inner-ring blast
    ult_time: float   # seconds the ultimate effect lasts (HUD "ACTIVE")

    @property
    def ranged(self) -> bool:
        return self.kit == "cannon"

    @property
    def family(self) -> str:
        return {"spear": "polearm", "guandao": "polearm", "crossbow": "crossbow",
                "cannon": "cannon", "pawn": "sword", "queen": "csword", "gspear": "polearm"}.get(self.kit, "blade")

    @property
    def combo(self) -> tuple:
        """Damage multipliers of the basic chain; the last step is the finisher."""
        if self.kit in ("cannon", "crossbow"):
            return (1.0,)
        return COMBO_MULT_3


# Basic-attack chain (19.4): consecutive presses cycle the steps in order; a pause
# longer than COMBO_RESET_SEC restarts at step 1. The finisher hits hardest.
COMBO_MULT_3 = (1.0, 1.15, 2.0)
COMBO_RESET_SEC = 0.8

# Tier damage (19.4), roughly following xiangqi piece values.
KIT: dict[Kind, DuelKit] = {
    # (26) every piece moves and dashes at 1.25x (Soldier boosted to 1.5x move speed)
    Kind.SOLDIER: DuelKit("pawn", 1.5, 1.25, 12.0, 0.8),
    Kind.ADVISOR: DuelKit("pawn", 1.25, 1.25, 18.0, 12.0),    # Soldier's kit; ult = 6 blades (23)
    Kind.ELEPHANT: DuelKit("crossbow", 1.25, 1.25, 12.0, 6.0),
    Kind.HORSE: DuelKit("spear", 1.25, 1.25, 18.0, 7.5),        # ult: 7.5 s movement buff (24)
    Kind.CHARIOT: DuelKit("guandao", 1.25, 1.25, 22.0, 3.6),
    Kind.CANNON: DuelKit("cannon", 1.25, 1.25, SHELL_INNER_DMG, 7.0),
    Kind.GENERAL: DuelKit("gspear", 1.25, 1.25, 20.0, 5.0),     # spear (23); ult: aimed meteor rain
    Kind.QUEEN: DuelKit("queen", 1.25, 1.25, 20.0, ULT_QUEEN_SEC),
}


def kit(kind: Kind) -> DuelKit:
    return KIT[kind]


# Pawn kit (22): the special's three spiral slashes and the ultimate's huge slice hit
# everyone inside their slice zone; the cuts linger as glowing residue with smoke.
PAWN_SLICE_REACH = 2.5        # m: the basic slash's reach (18.4 measured ~2.2 + body)
PAWN_SLICE_HALF = 80.0        # deg either side of the facing
PAWN_SPECIAL_MULT = 1.5       # x base damage per spiral slash (3 slashes)
PAWN_ULT_REACH = 2.0 * PAWN_SLICE_REACH
PAWN_ULT_HALF = 100.0         # a 200 degree slice
PAWN_ULT_MULT = 3.0
RESIDUE_BASIC, RESIDUE_SPECIAL, RESIDUE_ULT = 0.45, 1.8, 3.6      # s the cut lingers
# Swing playback speed per piece (Advisor: much snappier than the Soldier, 22).
PAWN_SWING_SPEED = {Kind.SOLDIER: 0.75, Kind.ADVISOR: 1.2}
PAWN_SKILL_SPEED = {Kind.SOLDIER: 1.0, Kind.ADVISOR: 1.25}
BASIC_CD_OVERRIDE = {Kind.ADVISOR: 0.24}      # s: the Advisor's quicker swings can chain
SPECIAL_CD_OVERRIDE = {Kind.HORSE: 2.0}       # s: Horse Riptide Corkscrew 2s cooldown
# Dragon / Queen (22): the gold blade extends - basics hit a long zone in front.
DRAGON_REACH = 5.75           # m: basic swing zone (the extended blade, x1.25)
DRAGON_SWINGS = ((-120.0, 105.0, 1.40, 1.25, 80.0), (105.0, -115.0, 0.70, 1.85, 80.0),
                 (0.0, 0.0, 2.30, -0.40, 22.0))     # 3rd: leaping cleave, cut from the air (25)
DRAGON_LEAP_FRAME, DRAGON_LEAP_VY, DRAGON_LEAP_FWD = 5.0, 5.5, 2.5   # combo 3 jump (25)      # (from, to, h0, h1, half-angle) per combo swing
DRAGON_EXTEND = 5.6           # m of extra cable at full extension (shared between the plate gaps)
DRAGON_PLATES, DRAGON_PLATE_LEN = 6, 0.26       # the blade's plates (tools/blender/xq_weapons.py)
DRAGON_SPECIAL_JUMP = 4.5     # m/s: a small hop into the slanted spin (23)
DRAGON_HOLD = 0.45            # s the flown-out blade rests before it reels in (23)
DRAGON_RETRACT = 1.3          # /s reel-in rate (slow, readable)
DRAGON_BREATH_RANGE = 6.5     # m: ult flame breath cone
DRAGON_BREATH_HALF = 22.0     # deg
DRAGON_BREATH_TICK, DRAGON_BREATH_DMG = 0.2, 6.0     # 30 DPS while inside
# Advisor ult (23): six floating blades, LMB throws one at the crosshair.
ADVISOR_BLADES = 6
KUNAI_SPEED, KUNAI_DMG = 24.0, 34.0         # slow enough to see each blade fly (24)
# Spear kits (23): left, right, then a 4-stab Dragon Flurry as the third basic.
SPEAR_KITS = ("gspear", "guandao", "spear")
FLURRY_COMBO_MULT = 0.5       # x base damage per stab in the combo flurry (4 stabs)
GENERAL_SPECIAL_REACH, GENERAL_SPECIAL_HALF, GENERAL_SPECIAL_MULT = 7.0, 100.0, 4.0
MINI_METEOR_EVERY = 0.22      # s between aimed meteors during the General's ult
CHARIOT_LUNGE = 13.0
RIPTIDE_SEC, RIPTIDE_SPEED, RIPTIDE_UP, RIPTIDE_DMG = 0.40, 24.0, 4.5, 32.0   # much faster (24)
HORSE_BUFF_SPEED = 1.35       # Horse ult (24): faster ...
HORSE_BUFF_CD = 0.25          # ... and dash cooldown x0.25
PHANTOM_DASH_REACH = 0.7      # m around the dash path that the vanishing slashes cut (26)
CHARIOT_CHARGE_RATE = 0.6     # Chariot special: clip rate while the mist gathers (quick, 24)
MISSILE_SPEED, MISSILE_TURN, MISSILE_MAX = 31.7, 9.0, 5.0     # Chariot ult: mouse-steered missile (26: +35%, sharp turns)
MISSILE_SCALE = 0.75          # rocket model size (26)
MISSILE_MORPH = 0.5           # s: the Chariot turns into the rocket in team smoke before it flies (25)
MISSILE_ARM = 2.0             # s after the ult before any button detonates it (25)
MISSILE_R, MISSILE_DMG = 4.5, 75.0
NET_SPEED, NET_R, NET_STUN, NET_SLOW = 17.0, 1.4, 1.5, 1.5   # Elephant special (24)
SLOW_FACTOR = 0.45            # movement while slowed
BOW_ULT_CHARGE, BOW_ULT_MULT = 0.3, 2.0      # Elephant ult: full charge in 0.3 s, double damage
DRAGON_SWING_SPEED = 0.75     # basic / air swings play 25% slower
# Spear combo 3rd hit "Dragon Flurry" (22, 24): 4 rapid stabs along animated lines.
FLURRY_REACH = 3.5
# Ult wind charge (22): a smoky crescent of wind leaves the slice's outer edge, keeps the
# slice's arc length (so its angle narrows as it flies out) in a thinner band, flies half
# the slice's length further, and hits each enemy it passes once for half the ult damage.
PAWN_WAVE_SPEED = 12.0        # m/s
PAWN_WAVE_RANGE = 0.5 * PAWN_ULT_REACH
PAWN_WAVE_BAND = 0.8          # m thick
PAWN_WAVE_MULT = PAWN_ULT_MULT * 0.5


# Asset-pipeline piece keys (tools/blender, assets/models/manifest.json).
PIECE_KEY: dict[Kind, str] = {
    Kind.GENERAL: "general", Kind.ADVISOR: "advisor", Kind.ELEPHANT: "elephant", Kind.HORSE: "horse",
    Kind.CHARIOT: "chariot", Kind.CANNON: "cannon", Kind.SOLDIER: "soldier", Kind.QUEEN: "queen",
}
KIND_BY_KEY = {v: k for k, v in PIECE_KEY.items()}
