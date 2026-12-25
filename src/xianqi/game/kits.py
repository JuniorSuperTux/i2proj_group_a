"""Combat kit metadata (HP, ultimate cost, weapon labels)."""

from __future__ import annotations

from dataclasses import dataclass

from .pieces import Kind


@dataclass(frozen=True)
class Kit:
    weapon: str
    hp: int
    ult_cost: int


KITS: dict[Kind, Kit] = {
    Kind.SOLDIER: Kit("Infantry Dao Sabre", 100, 100),
    Kind.ADVISOR: Kit("Imperial Jian & Phantom Blades", 125, 100),
    Kind.ELEPHANT: Kit("Ivory Recurve Bow & Snare Net", 150, 100),
    Kind.HORSE: Kit("Gale Long Spear", 150, 100),
    Kind.CHARIOT: Kit("Dragon-Head Guan Dao", 175, 100),
    Kind.CANNON: Kit("Dragon-Head Siege Launcher", 150, 100),
    Kind.GENERAL: Kit("Dragon War Spear", 250, 100),
    Kind.QUEEN: Kit("Golden Whip-Sword", 250, 100),
}
