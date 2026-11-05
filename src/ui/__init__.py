"""
Screen State Machine and UI subsystem for XIANQI: CHAOS.
Implements: FRONT_PAGE → START_LOBBY → BOARD_PHASE
            FRONT_PAGE → JOIN_LOBBY  → BOARD_PHASE
            FRONT_PAGE → RULES
Compliant with SPECS.md Section 2.2.
"""

from enum import Enum, auto


class ScreenState(Enum):
    FRONT_PAGE   = auto()
    START_LOBBY  = auto()
    JOIN_LOBBY   = auto()
    RULES        = auto()
    BOARD_PHASE  = auto()
    COMBAT_ARENA = auto()
