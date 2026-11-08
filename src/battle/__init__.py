"""
3D arena battle mode (CLAUDE.md §4, §10, §11).

Current scope: battle HUD + empty test arena + round/timer state.
Player/character logic (movement, attacks, hit detection) is NOT implemented yet;
the HUD is driven by placeholder state that can be poked with debug keys.
"""

from src.battle.combat_data import ArenaKind, PieceType, Team, select_arena_kind
from src.battle.battle_state import BattleResult, BattleState
from src.battle.battle_scene import BattleScene

__all__ = [
    "ArenaKind", "PieceType", "Team", "select_arena_kind",
    "BattleResult", "BattleState", "BattleScene",
]
