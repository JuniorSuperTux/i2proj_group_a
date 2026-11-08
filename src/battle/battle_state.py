"""
Battle round state: fighter HP, round timer, defender-win rule, ability cooldowns,
ultimate gauge and Jade Healing Orb spawns (CLAUDE.md §11).

This module owns *numbers only*. There is no character/player simulation yet —
callers (the test harness) mutate HP and trigger abilities directly.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from src.battle.combat_data import (
    DEFAULT_COOLDOWN_BASIC, DEFAULT_COOLDOWN_BLOCK_DASH, DEFAULT_COOLDOWN_SPECIAL,
    JADE_ORB_HEAL, JADE_ORB_MAX_ACTIVE, JADE_ORB_SPAWN_INTERVAL_SEC,
    LOW_HP_VIGNETTE_THRESHOLD, PIECE_STATS, ROUND_DURATION_SEC,
    ArenaKind, PieceStats, PieceType, Team, select_arena_kind,
)


class Role(Enum):
    ATTACKER = "ATTACKER"
    DEFENDER = "DEFENDER"


class BattleResult(Enum):
    ONGOING = "ongoing"
    ATTACKER_WINS = "attacker_wins"
    DEFENDER_WINS = "defender_wins"       # defender KO'd the attacker
    DEFENDER_SURVIVED = "defender_survived"  # timer expired (§11.3 Defender Win Rule)


@dataclass
class FighterStatus:
    piece: PieceType
    team: Team
    role: Role
    hp: float = 0.0

    def __post_init__(self) -> None:
        if self.hp <= 0.0:
            self.hp = float(self.stats.max_hp)

    @property
    def stats(self) -> PieceStats:
        return PIECE_STATS[self.piece]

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
        return self.alive and self.hp_ratio < LOW_HP_VIGNETTE_THRESHOLD

    def apply_damage(self, amount: float) -> None:
        self.hp = max(0.0, self.hp - amount)

    def heal(self, amount: float) -> None:
        if self.alive:
            self.hp = min(float(self.max_hp), self.hp + amount)


@dataclass
class AbilitySlot:
    label: str          # e.g. "BASIC"
    keybind: str        # e.g. "LMB"
    cooldown: float     # seconds
    remaining: float = 0.0

    @property
    def ready(self) -> bool:
        return self.remaining <= 0.0

    @property
    def cooldown_fraction(self) -> float:
        """1.0 = just used, 0.0 = ready."""
        if self.cooldown <= 0.0:
            return 0.0
        return max(0.0, min(1.0, self.remaining / self.cooldown))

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
    spawned_at: float  # battle elapsed time when spawned


@dataclass
class BattleState:
    """One arena engagement between the local player and the opposing piece."""

    player: FighterStatus
    enemy: FighterStatus
    board_xy: tuple[int, int]
    arena_half_extent: float = 16.0
    rng: random.Random = field(default_factory=random.Random)

    time_remaining: float = ROUND_DURATION_SEC
    elapsed: float = 0.0
    result: BattleResult = BattleResult.ONGOING
    orbs: list[JadeOrb] = field(default_factory=list)
    next_orb_in: float = JADE_ORB_SPAWN_INTERVAL_SEC
    abilities: list[AbilitySlot] = field(default_factory=list)
    ult: UltGauge = field(init=False)

    def __post_init__(self) -> None:
        if not self.abilities:
            self.abilities = [
                AbilitySlot("BASIC", "LMB", DEFAULT_COOLDOWN_BASIC),
                AbilitySlot("SPECIAL", "RMB", DEFAULT_COOLDOWN_SPECIAL),
                AbilitySlot("BLOCK/DASH", "SHIFT", DEFAULT_COOLDOWN_BLOCK_DASH),
            ]
        self.ult = UltGauge(cost=self.player.stats.ult_cost)

    # ── Construction helper ─────────────────────────────────────────────────
    @classmethod
    def create(cls, player_piece: PieceType, enemy_piece: PieceType, *,
               player_team: Team = Team.RED, player_is_attacker: bool = True,
               board_xy: tuple[int, int] = (4, 4), seed: int | None = None) -> "BattleState":
        enemy_team = Team.BLACK if player_team is Team.RED else Team.RED
        p_role = Role.ATTACKER if player_is_attacker else Role.DEFENDER
        e_role = Role.DEFENDER if player_is_attacker else Role.ATTACKER
        return cls(
            player=FighterStatus(player_piece, player_team, p_role),
            enemy=FighterStatus(enemy_piece, enemy_team, e_role),
            board_xy=board_xy,
            rng=random.Random(seed),
        )

    # ── Derived properties ──────────────────────────────────────────────────
    @property
    def arena_kind(self) -> ArenaKind:
        return select_arena_kind(*self.board_xy)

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

    # ── Simulation ──────────────────────────────────────────────────────────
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
            self.next_orb_in += JADE_ORB_SPAWN_INTERVAL_SEC
            orb = self.spawn_orb()
            if orb is not None:
                spawned.append(orb)

        self._resolve()
        return spawned

    def spawn_orb(self) -> JadeOrb | None:
        if len(self.orbs) >= JADE_ORB_MAX_ACTIVE:
            return None
        margin = 3.0
        lim = self.arena_half_extent - margin
        orb = JadeOrb(self.rng.uniform(-lim, lim), self.rng.uniform(-lim, lim), self.elapsed)
        self.orbs.append(orb)
        return orb

    def collect_orb(self, orb: JadeOrb, fighter: FighterStatus) -> None:
        """Hook for future character logic: call on contact."""
        if orb in self.orbs:
            self.orbs.remove(orb)
            fighter.heal(JADE_ORB_HEAL)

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
            # §11.3: defender survived the full round → attacker is shattered.
            self.attacker.hp = 0.0
            self.result = BattleResult.DEFENDER_SURVIVED
