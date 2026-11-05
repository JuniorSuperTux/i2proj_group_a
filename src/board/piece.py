"""
Piece representation for XIANQI: CHAOS.
"""

from dataclasses import dataclass
from typing import Tuple
from src.board.constants import Team, PieceType, PIECE_GLYPHS


@dataclass
class Piece:
    id: int
    team: Team
    piece_type: PieceType
    x: int
    y: int
    is_queen: bool = False
    is_alive: bool = True

    @property
    def glyph(self) -> str:
        if self.is_queen:
            return PIECE_GLYPHS[(self.team, PieceType.QUEEN)]
        return PIECE_GLYPHS.get((self.team, self.piece_type), "?")

    @property
    def position(self) -> Tuple[int, int]:
        return (self.x, self.y)

    def promote_to_queen(self):
        self.piece_type = PieceType.QUEEN
        self.is_queen = True
