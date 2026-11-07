"""Board state: a 9x10 grid of intersections, X in [0,8], Y in [0,9].

Red occupies rows 0-4 (Territory A), Black rows 5-9 (Territory B). The river
(楚河 / 漢界) lies between rows 4 and 5.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterator, Optional

from .pieces import Kind, Piece, Side

COLS = 9
ROWS = 10
RIVER_LOW = 4   # last Red row
RIVER_HIGH = 5  # first Black row

Square = tuple[int, int]

START_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR r"


def in_bounds(x: int, y: int) -> bool:
    return 0 <= x < COLS and 0 <= y < ROWS


def own_territory(side: Side, y: int) -> bool:
    return y <= RIVER_LOW if side is Side.RED else y >= RIVER_HIGH


def baseline(side: Side) -> int:
    """The enemy back rank this side's Soldiers promote on."""
    return ROWS - 1 if side is Side.RED else 0


def square_name(x: int, y: int) -> str:
    return f"{'abcdefghi'[x]}{y}"


@dataclass(frozen=True, slots=True)
class Move:
    fx: int
    fy: int
    tx: int
    ty: int

    @property
    def src(self) -> Square:
        return (self.fx, self.fy)

    @property
    def dst(self) -> Square:
        return (self.tx, self.ty)

    def encode(self) -> str:
        return f"{self.fx}{self.fy}{self.tx}{self.ty}"

    @staticmethod
    def decode(s: str) -> "Move":
        if not isinstance(s, str) or len(s) != 4 or not s.isdigit():
            raise ValueError(f"bad move string: {s!r}")
        fx, fy, tx, ty = (int(c) for c in s)
        if not (in_bounds(fx, fy) and in_bounds(tx, ty)):
            raise ValueError(f"move out of bounds: {s!r}")
        return Move(fx, fy, tx, ty)

    def __str__(self) -> str:
        return f"{square_name(self.fx, self.fy)}-{square_name(self.tx, self.ty)}"


class Board:
    __slots__ = ("cells", "turn")

    def __init__(self) -> None:
        self.cells: list[Optional[Piece]] = [None] * (COLS * ROWS)
        self.turn: Side = Side.RED

    # -- access -----------------------------------------------------------
    def get(self, x: int, y: int) -> Optional[Piece]:
        return self.cells[y * COLS + x]

    def set(self, x: int, y: int, piece: Optional[Piece]) -> None:
        self.cells[y * COLS + x] = piece

    def pieces(self) -> Iterator[tuple[int, int, Piece]]:
        for i, p in enumerate(self.cells):
            if p is not None:
                yield i % COLS, i // COLS, p

    def find_general(self, side: Side) -> Optional[Square]:
        target = Piece(Kind.GENERAL, side)
        for i, p in enumerate(self.cells):
            if p == target:
                return i % COLS, i // COLS
        return None

    def copy(self) -> "Board":
        b = Board()
        b.cells = list(self.cells)
        b.turn = self.turn
        return b

    # -- serialisation ------------------------------------------------------
    @staticmethod
    def from_fen(fen: str) -> "Board":
        parts = fen.strip().split()
        rows = parts[0].split("/")
        if len(rows) != ROWS:
            raise ValueError("FEN must have 10 ranks")
        b = Board()
        for i, rank in enumerate(rows):
            y = ROWS - 1 - i  # FEN lists Black's back rank (y=9) first
            x = 0
            for ch in rank:
                if ch.isdigit():
                    x += int(ch)
                else:
                    if x >= COLS:
                        raise ValueError("FEN rank overflow")
                    b.set(x, y, Piece.from_fen(ch))
                    x += 1
            if x != COLS:
                raise ValueError(f"FEN rank {i} has {x} files")
        b.turn = Side.BLACK if len(parts) > 1 and parts[1] in ("b", "B") else Side.RED
        return b

    @staticmethod
    def initial() -> "Board":
        return Board.from_fen(START_FEN)

    def to_fen(self) -> str:
        ranks = []
        for y in range(ROWS - 1, -1, -1):
            run = 0
            out = ""
            for x in range(COLS):
                p = self.get(x, y)
                if p is None:
                    run += 1
                else:
                    if run:
                        out += str(run)
                        run = 0
                    out += p.fen
            if run:
                out += str(run)
            ranks.append(out)
        return "/".join(ranks) + (" r" if self.turn is Side.RED else " b")

    def state_hash(self) -> str:
        return hashlib.sha1(self.to_fen().encode()).hexdigest()[:12]

    def __str__(self) -> str:
        lines = []
        for y in range(ROWS - 1, -1, -1):
            lines.append(f"{y} " + " ".join(p.fen if p else "." for p in self.cells[y * COLS:(y + 1) * COLS]))
            if y == RIVER_HIGH:
                lines.append("  ~~~~~~~~~~~~~~~~~")
        lines.append("  a b c d e f g h i")
        return "\n".join(lines)
