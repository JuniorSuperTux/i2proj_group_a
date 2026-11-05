"""
Board constants and Piece type enumerations.
"""

from enum import Enum, auto

BOARD_WIDTH = 9    # X: 0 to 8
BOARD_HEIGHT = 10  # Y: 0 to 9

class Team(Enum):
    RED = "RED"       # Bottom / Host (traditionally moves first or bottom)
    BLACK = "BLACK"   # Top / Client

class PieceType(Enum):
    GENERAL = "GENERAL"   # 帥 (Red) / 將 (Black)
    ADVISOR = "ADVISOR"   # 仕 (Red) / 士 (Black) - Unbounded diagonal
    ELEPHANT = "ELEPHANT" # 相 (Red) / 象 (Black) - Unbounded river crossing
    HORSE = "HORSE"       # 傌 (Red) / 馬 (Black) - 拐馬腳 enforced
    CHARIOT = "CHARIOT"   # 俥 (Red) / 車 (Black)
    CANNON = "CANNON"     # 炮 (Red) / 包 (Black)
    SOLDIER = "SOLDIER"   # 兵 (Red) / 卒 (Black) - Promotes to Queen at baseline
    QUEEN = "QUEEN"       # 后 (Western Chess Queen kit)

# Glyphs for rendering
PIECE_GLYPHS = {
    (Team.RED, PieceType.GENERAL): "帥",
    (Team.RED, PieceType.ADVISOR): "仕",
    (Team.RED, PieceType.ELEPHANT): "相",
    (Team.RED, PieceType.HORSE): "傌",
    (Team.RED, PieceType.CHARIOT): "俥",
    (Team.RED, PieceType.CANNON): "炮",
    (Team.RED, PieceType.SOLDIER): "兵",
    (Team.RED, PieceType.QUEEN): "后",

    (Team.BLACK, PieceType.GENERAL): "將",
    (Team.BLACK, PieceType.ADVISOR): "士",
    (Team.BLACK, PieceType.ELEPHANT): "象",
    (Team.BLACK, PieceType.HORSE): "馬",
    (Team.BLACK, PieceType.CHARIOT): "車",
    (Team.BLACK, PieceType.CANNON): "包",
    (Team.BLACK, PieceType.SOLDIER): "卒",
    (Team.BLACK, PieceType.QUEEN): "后",
}

# Red palace: X in [3, 5], Y in [7, 9] (assuming Red starts at bottom Y 7-9)
# Black palace: X in [3, 5], Y in [0, 2]
RED_PALACE_X = (3, 5)
RED_PALACE_Y = (7, 9)

BLACK_PALACE_X = (3, 5)
BLACK_PALACE_Y = (0, 2)

RIVER_ROW_BLACK_SIDE = 4
RIVER_ROW_RED_SIDE = 5
