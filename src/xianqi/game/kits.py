"""Combat kit data (CLAUDE.md Sections 3.2, 10.1, 10.2).

Pure data consumed by the Rules & Tutorial screens today and by the 3D arena
combat engine later.
"""

from __future__ import annotations

from dataclasses import dataclass

from .pieces import Kind


@dataclass(frozen=True)
class Kit:
    avatar: str
    weapon: str
    weapon_desc: str
    hp: int
    ult_cost: int
    block: str
    hover: float
    launch: str
    ground_attack: str
    air_attack: str
    air_damage: str
    air_effect: str
    hover_ext: float


KITS: dict[Kind, Kit] = {
    Kind.SOLDIER: Kit("Line Foot Infantry", "Dao Sabre & Spear",
                      "Standard steel curved sabre paired with a versatile short spear.",
                      100, 100, "75%", 1.8, "Spear Air Leap: special thrust launches self forward-upward +6 m/s.",
                      "Sabre Slash", "Airborne Flurry", "20x2", "Neutral drift; extends hover window.", 0.4),
    Kind.ADVISOR: Kit("Court Assassin & Tactician", "Twin Jade Daggers & Wrist-Crossbow",
                      "Dual short stilettos for high-speed melee + arm-mounted repeating crossbow.",
                      100, 100, "75%", 2.2, "Feather Float: air crossbow hit suspends self and target for 1.0 s.",
                      "Dagger Slash", "Sky Crossbow Bolt", "22", "Pauses downward gravity for 0.8 s.", 0.8),
    Kind.ELEPHANT: Kit("Armored Behemoth Guardian", "Dual Obsidian Warhammers",
                       "Pair of giant stone/iron blunt hammers capable of shattering ground tiles.",
                       300, 100, "85%", 0.8, "Ground Launcher: stomp slam applies +14 m/s upward launch to enemies.",
                       "Hammer Cleave", "Iron Down-Smash", "35", "Spikes airborne target down.", 0.2),
    Kind.HORSE: Kit("Mobile Cavalry Skirmisher", "Twin Crescent Scimitars & Lance",
                    "Curved dual blades used for air slashes and dash thrusts.",
                    150, 100, "85%", 2.5, "Triple Air Jump: leap 3 times mid-air; air attacks propel forward.",
                    "Twin Scimitar Cut", "Dual Sky Cross", "15x2", "Forward air dash +1.5 units.", 0.5),
    Kind.CHARIOT: Kit("Heavy Siege Vanguard", "Heavy Iron Glaive",
                      "Massive two-handed executioner blade built for high-damage wide cleaves.",
                      200, 100, "90%", 1.2, "Air Spike Slam: mid-air heavy strike slams airborne enemies down.",
                      "Glaive Chop", "Spinning Axe Kick", "40", "Halts horizontal momentum instantly.", 0.3),
    Kind.CANNON: Kit("Bombard Strategist", "Dragon-Mouth Hand Cannon",
                     "Portable siege mortar rifle firing explosive incendiary shells.",
                     150, 100, "80% / 50%", 3.0, "Blast Vault Recoil: cannon blast propels self high (+12 m/s Y).",
                     "Mortar Shell", "Air Mortar Bomb", "35 AoE", "Recoil lifts Cannon upward +1.5 u.", 0.9),
    Kind.GENERAL: Kit("Imperial Warlord / General", "Dragon-Head Guan Dao",
                      "Heavy polearm with a curved steel blade and an emissive dragon-mouth hilt.",
                      300, 100, "95%", 2.0, "Skyward Cleave: overhead slam launches target into an air juggle.",
                      "Guan Dao Slam", "Skyward Cleave", "45", "Pops target +4.0 u higher.", 0.6),
    Kind.QUEEN: Kit("Ignited Valkyrie (Promoted)", "Blazing Sun Swords",
                    "Dual-wielded broadswords permanently engulfed in fire/light VFX.",
                    400, 100, "70%", 2.8, "Flame Vortex Float: air basics create fire arcs that suspend target.",
                    "Flame Blade Slash", "Aerial Ignited Arc", "35 + 10 burn", "Traps target in a floating flame vortex.", 0.7),
}

MOVE_RULES: dict[Kind, str] = {
    Kind.GENERAL: "Moves 1 step orthogonally anywhere on the board - no Nine-Palace limit. "
                  "If the enemy General stands on the same file with nothing between, your General may fly "
                  "straight down the column and capture it: the Flying General duel.",
    Kind.ADVISOR: "Moves 1 step diagonally, anywhere on the board.",
    Kind.ELEPHANT: "Moves exactly 2 steps diagonally. Blocked if the midpoint (the 'eye') is occupied. "
                   "In CHAOS the Elephant may cross the river into enemy territory.",
    Kind.HORSE: "Moves 1 step orthogonally then 1 step diagonally outward (an L). "
                "Blocked if a piece sits on the first orthogonal step (hobbling the leg).",
    Kind.CHARIOT: "Slides any distance orthogonally until blocked. Captures the first enemy in its path.",
    Kind.CANNON: "Moves like the Chariot, but captures only by jumping over exactly one piece (the screen) "
                 "to land on the enemy behind it.",
    Kind.SOLDIER: "Moves 1 step forward. After crossing the river it may also step sideways. "
                  "Never retreats. Reaching the enemy baseline promotes it to the Dragon (龍).",
    Kind.QUEEN: "The promoted Soldier. Slides any distance in all eight directions until blocked.",
}
