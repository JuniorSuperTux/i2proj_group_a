"""Arena duel round state (CLAUDE.md 13.3, 17.1): fighter HP, round timer, the
time-up rule (attacker wins), ability cooldowns, the ultimate gauge and Jade
Healing Orb spawns.

Numbers only — the 3D fighters (combat/fighter.py) and the combat engine
(combat/engine.py) read and write this state; the HUD only displays it.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from ..game.arena import Arena, select_arena
from ..game.pieces import Kind, Side
from . import data
from .data import FighterStats


class Role(Enum):
    ATTACKER = "ATTACKER"
    DEFENDER = "DEFENDER"


class BattleResult(Enum):
    ONGOING = "ongoing"
    ATTACKER_WINS = "attacker_wins"
    DEFENDER_WINS = "defender_wins"          # defender KO'd the attacker
    ATTACKER_TIMEOUT = "attacker_timeout"    # timer expired: the attacker takes the square (17.1)


@dataclass
class FighterStatus:
    kind: Kind
    side: Side
    role: Role
    hp: float = 0.0

    def __post_init__(self) -> None:
        if self.hp <= 0.0:
            self.hp = float(self.stats.max_hp)

    @property
    def stats(self) -> FighterStats:
        return data.stats(self.kind)

    @property
    def max_hp(self) -> int:
        return self.stats.max_hp

    @property
    def hp_ratio(self) -> float:
        return max(0.0, min(1.0, self.hp / self.max_hp))

    @property
    def alive(self) -> bool:
        return self.hp > 0.0

    @property
    def is_low_hp(self) -> bool:
        return self.alive and self.hp_ratio < data.LOW_HP_VIGNETTE_THRESHOLD

    def apply_damage(self, amount: float) -> None:
        self.hp = max(0.0, self.hp - amount)

    def heal(self, amount: float) -> None:
        if self.alive:
            self.hp = min(float(self.max_hp), self.hp + amount)


@dataclass
class AbilitySlot:
    label: str
    keybind: str
    cooldown: float
    remaining: float = 0.0
    reserved: bool = False     # bound but not implemented yet (RMB block)

    @property
    def ready(self) -> bool:
        return self.remaining <= 0.0

    @property
    def cooldown_fraction(self) -> float:
        return 0.0 if self.cooldown <= 0 else max(0.0, min(1.0, self.remaining / self.cooldown))

    def try_trigger(self) -> bool:
        if not self.ready or self.reserved:
            return False
        self.remaining = self.cooldown
        return True

    def update(self, dt: float) -> None:
        if self.remaining > 0.0:
            self.remaining = max(0.0, self.remaining - dt)


@dataclass
class UltGauge:
    cost: int
    points: float = 0.0
    keybind: str = "Q"
    active: float = 0.0         # seconds of the ult buff still running (HUD only)

    @property
    def full(self) -> bool:
        return self.points >= self.cost

    @property
    def fraction(self) -> float:
        return max(0.0, min(1.0, self.points / self.cost))

    def add(self, pts: float) -> None:
        self.points = min(float(self.cost), self.points + pts)

    def try_fire(self) -> bool:
        if not self.full:
            return False
        self.points = 0.0
        return True


@dataclass
class JadeOrb:
    x: float
    z: float
    spawned_at: float


@dataclass
class Pickup:
    """Arena pickup (19.6): "heal" pill (green, every 20 s) or "boost" soda can (blue, every 15 s)."""
    x: float
    z: float
    kind: str
    spawned_at: float


def default_abilities() -> list[AbilitySlot]:
    """Duel controls (CLAUDE.md 15.5, 17): LMB basic, E special, SHIFT dash,
    Q ultimate (gauge); RMB block is bound and shown but reserved for later."""
    return [
        AbilitySlot("BASIC", "LMB", data.COOLDOWN_BASIC),
        AbilitySlot("SPECIAL", "E", data.COOLDOWN_SPECIAL),
        AbilitySlot("BLOCK", "RMB", 0.0, reserved=True),
        AbilitySlot("DASH", "SHIFT", data.COOLDOWN_DASH),
    ]


@dataclass
class BattleState:
    """Side-indexed so the host can run both fighters; `player` / `enemy` are the
    local machine's point of view (what the HUD shows)."""

    fighters: dict[Side, FighterStatus]
    local_side: Side
    board_xy: tuple[int, int]
    arena_half_extent: float = 16.0
    rng: random.Random = field(default_factory=random.Random)

    time_remaining: float = data.ROUND_DURATION_SEC
    elapsed: float = 0.0
    result: BattleResult = BattleResult.ONGOING
    orbs: list[JadeOrb] = field(default_factory=list)        # legacy (unused since 19.6)
    next_orb_in: float = data.JADE_ORB_SPAWN_INTERVAL_SEC
    pickups: list[Pickup] = field(default_factory=list)
    next_pill_in: float = data.PILL_INTERVAL_SEC
    next_can_in: float = data.CAN_INTERVAL_SEC
    side_abilities: dict[Side, list[AbilitySlot]] = field(default_factory=dict)
    terrain: object = None
    ults: dict[Side, UltGauge] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for side, f in self.fighters.items():
            self.side_abilities.setdefault(side, default_abilities())
            self.ults.setdefault(side, UltGauge(cost=f.stats.ult_cost))

    @classmethod
    def create(cls, attacker_kind: Kind, defender_kind: Kind, *, attacker_side: Side = Side.RED,
               local_side: Side = Side.RED, board_xy: tuple[int, int] = (4, 4),
               seed: int | None = None) -> "BattleState":
        fighters = {attacker_side: FighterStatus(attacker_kind, attacker_side, Role.ATTACKER),
                    attacker_side.opponent: FighterStatus(defender_kind, attacker_side.opponent, Role.DEFENDER)}
        return cls(fighters=fighters, local_side=local_side, board_xy=board_xy, rng=random.Random(seed))

    # -- point of view ----------------------------------------------------------
    @property
    def player(self) -> FighterStatus:
        return self.fighters[self.local_side]

    @property
    def enemy(self) -> FighterStatus:
        return self.fighters[self.local_side.opponent]

    @property
    def abilities(self) -> list[AbilitySlot]:
        return self.side_abilities[self.local_side]

    @property
    def ult(self) -> UltGauge:
        return self.ults[self.local_side]

    @property
    def arena(self) -> Arena:
        return select_arena(*self.board_xy)

    @property
    def attacker(self) -> FighterStatus:
        return self.player if self.player.role is Role.ATTACKER else self.enemy

    @property
    def defender(self) -> FighterStatus:
        return self.player if self.player.role is Role.DEFENDER else self.enemy

    @property
    def finished(self) -> bool:
        return self.result is not BattleResult.ONGOING

    @property
    def winner(self) -> FighterStatus | None:
        if self.result in (BattleResult.ATTACKER_WINS, BattleResult.ATTACKER_TIMEOUT):
            return self.attacker
        if self.result is BattleResult.DEFENDER_WINS:
            return self.defender
        return None

    def update(self, dt: float) -> list[JadeOrb]:
        """Advance timers. Returns orbs spawned this frame."""
        if self.finished:
            return []
        self.elapsed += dt
        self.time_remaining = max(0.0, self.time_remaining - dt)
        for slots in self.side_abilities.values():
            for slot in slots:
                slot.update(dt)
        for side, gauge in self.ults.items():          # passive background recharge (16.4)
            if self.fighters[side].alive:
                gauge.add(data.ULT_PASSIVE_PER_SEC * dt)
        spawned: list[Pickup] = []
        self.next_pill_in -= dt
        self.next_can_in -= dt
        if self.next_pill_in <= 0.0:
            self.next_pill_in += data.PILL_INTERVAL_SEC
            p = self.spawn_pickup("heal")
            if p is not None:
                spawned.append(p)
        if self.next_can_in <= 0.0:
            self.next_can_in += data.CAN_INTERVAL_SEC
            p = self.spawn_pickup("boost")
            if p is not None:
                spawned.append(p)
        self._resolve()
        return spawned

    def spawn_pickup(self, kind: str, terrain=None) -> Pickup | None:
        if sum(1 for p in self.pickups if p.kind == kind) >= data.PICKUP_MAX_EACH:
            return None
        lim = self.arena_half_extent - 3.0
        t = terrain if terrain is not None else self.terrain
        for _ in range(12):
            x, z = self.rng.uniform(-lim, lim), self.rng.uniform(-lim, lim)
            if t is None:
                break
            fy = t.floor_y(x, z)
            if t.is_walkable_slope(x, z) and not t.blocks((x, fy + 0.5, z)):
                break
        p = Pickup(x, z, kind, self.elapsed)
        self.pickups.append(p)
        return p

    def spawn_orb(self) -> Pickup | None:
        """Debug key O: a heal pill right now."""
        return self.spawn_pickup("heal")

    def _legacy_spawn_orb(self) -> JadeOrb | None:
        if len(self.orbs) >= data.JADE_ORB_MAX_ACTIVE:
            return None
        lim = self.arena_half_extent - 3.0
        orb = JadeOrb(self.rng.uniform(-lim, lim), self.rng.uniform(-lim, lim), self.elapsed)
        self.orbs.append(orb)
        return orb

    def collect_orb(self, orb: JadeOrb, fighter: FighterStatus) -> None:
        if orb in self.orbs:
            self.orbs.remove(orb)
            fighter.heal(data.JADE_ORB_HEAL)

    def skip_time(self, seconds: float) -> None:
        self.time_remaining = max(0.0, self.time_remaining - seconds)
        self._resolve()

    def _resolve(self) -> None:
        if self.finished:
            return
        if not self.defender.alive:
            self.result = BattleResult.ATTACKER_WINS
        elif not self.attacker.alive:
            self.result = BattleResult.DEFENDER_WINS
        elif self.time_remaining <= 0.0:
            self.defender.hp = 0.0
            self.result = BattleResult.ATTACKER_TIMEOUT
