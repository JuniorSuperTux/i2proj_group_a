"""Arena duel round state (CLAUDE.md 13.3): fighter HP, round timer, the defender
win rule, ability cooldowns, the ultimate gauge and Jade Healing Orb spawns.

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
    DEFENDER_SURVIVED = "defender_survived"  # timer expired: attacker shattered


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

    @property
    def ready(self) -> bool:
        return self.remaining <= 0.0

    @property
    def cooldown_fraction(self) -> float:
        return 0.0 if self.cooldown <= 0 else max(0.0, min(1.0, self.remaining / self.cooldown))

    def try_trigger(self) -> bool:
        if not self.ready:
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
    keybind: str = "R"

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
class BattleState:
    player: FighterStatus
    enemy: FighterStatus
    board_xy: tuple[int, int]
    arena_half_extent: float = 16.0
    rng: random.Random = field(default_factory=random.Random)

    time_remaining: float = data.ROUND_DURATION_SEC
    elapsed: float = 0.0
    result: BattleResult = BattleResult.ONGOING
    orbs: list[JadeOrb] = field(default_factory=list)
    next_orb_in: float = data.JADE_ORB_SPAWN_INTERVAL_SEC
    abilities: list[AbilitySlot] = field(default_factory=list)
    ult: UltGauge = field(init=False)

    def __post_init__(self) -> None:
        if not self.abilities:
            self.abilities = [
                AbilitySlot("BASIC", "LMB", data.COOLDOWN_BASIC),
                AbilitySlot("SPECIAL", "RMB", data.COOLDOWN_SPECIAL),
                AbilitySlot("BLOCK / DASH", "SHIFT", data.COOLDOWN_BLOCK_DASH),
            ]
        self.ult = UltGauge(cost=self.player.stats.ult_cost)

    @classmethod
    def create(cls, player_kind: Kind, enemy_kind: Kind, *, player_side: Side = Side.RED,
               player_is_attacker: bool = True, board_xy: tuple[int, int] = (4, 4),
               seed: int | None = None) -> "BattleState":
        p_role = Role.ATTACKER if player_is_attacker else Role.DEFENDER
        e_role = Role.DEFENDER if player_is_attacker else Role.ATTACKER
        return cls(player=FighterStatus(player_kind, player_side, p_role),
                   enemy=FighterStatus(enemy_kind, player_side.opponent, e_role),
                   board_xy=board_xy, rng=random.Random(seed))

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
        if self.result is BattleResult.ATTACKER_WINS:
            return self.attacker
        if self.result in (BattleResult.DEFENDER_WINS, BattleResult.DEFENDER_SURVIVED):
            return self.defender
        return None

    def update(self, dt: float) -> list[JadeOrb]:
        """Advance timers. Returns orbs spawned this frame."""
        if self.finished:
            return []
        self.elapsed += dt
        self.time_remaining = max(0.0, self.time_remaining - dt)
        for slot in self.abilities:
            slot.update(dt)
        spawned: list[JadeOrb] = []
        self.next_orb_in -= dt
        if self.next_orb_in <= 0.0:
            self.next_orb_in += data.JADE_ORB_SPAWN_INTERVAL_SEC
            orb = self.spawn_orb()
            if orb is not None:
                spawned.append(orb)
        self._resolve()
        return spawned

    def spawn_orb(self) -> JadeOrb | None:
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
            self.attacker.hp = 0.0
            self.result = BattleResult.DEFENDER_SURVIVED
