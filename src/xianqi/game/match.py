"""Match controller: turn order, move history, game-over detection.

`Match` is the single authority both the host and the client run. Every state
change goes through `apply()`, so replaying the same move list on two machines
always yields the same `state_hash()`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from . import rules
from .arena import Arena, select_arena
from .board import START_FEN, Board, Move, in_bounds, square_name
from .pieces import Kind, Piece, Side

# A ply count without any capture after which the game is drawn.
NO_CAPTURE_DRAW_PLIES = 120


class Status(str, Enum):
    ONGOING = "ongoing"
    RED_WIN = "red_win"
    BLACK_WIN = "black_win"
    DRAW = "draw"


def win_for(side: Side) -> Status:
    return Status.RED_WIN if side is Side.RED else Status.BLACK_WIN


@dataclass(frozen=True)
class MoveRecord:
    ply: int
    move: Move
    piece: Piece
    captured: Optional[Piece]
    promoted: bool
    arena: Optional[Arena]       # set when the move was a capture (battle site)
    flying_general: bool         # General captured General down an open column
    gives_check: bool
    drowned: bool = False        # piece was cast into the sea (Section 11.3)
    duel_lost: bool = False      # capture attempt: the attacker lost the arena duel (15.1)

    @property
    def code(self) -> str:
        """Wire/history encoding: 'fxfytxty' for moves, 'fxfytxtyL' for a capture whose
        attacker lost the duel, 'D<x><y>' for sea casts."""
        if self.drowned:
            return f"D{self.move.fx}{self.move.fy}"
        return self.move.encode() + (DUEL_LOST_SUFFIX if self.duel_lost else "")

    @property
    def notation(self) -> str:
        if self.drowned:
            return f"{self.piece.glyph} {square_name(self.move.fx, self.move.fy)}↓off"
        sep = "x" if (self.captured or self.duel_lost) else "-"
        s = f"{self.piece.glyph} {square_name(self.move.fx, self.move.fy)}{sep}{square_name(self.move.tx, self.move.ty)}"
        if self.duel_lost:
            s += " ✗"
        if self.promoted:
            s += "=Q"
        if self.gives_check:
            s += "+"
        return s


class IllegalMove(Exception):
    pass


DUEL_LOST_SUFFIX = "L"


# Combat hook (Section 4): given (attacker, defender, arena) decide whether the
# attacker wins the duel. The default resolves captures instantly, as in
# classical Xiangqi; a 3D arena duel can be plugged in here later.
CombatResolver = Callable[[Piece, Piece, Arena], bool]


def instant_capture(attacker: Piece, defender: Piece, arena: Arena) -> bool:
    return True


def attacker_loses(attacker: Piece, defender: Piece, arena: Arena) -> bool:
    return False


@dataclass
class Match:
    start_fen: str = START_FEN
    strict: bool = False
    unrestricted: bool = True
    board: Board = field(init=False)
    history: list[MoveRecord] = field(default_factory=list, init=False)
    status: Status = field(default=Status.ONGOING, init=False)
    end_reason: str = field(default="", init=False)
    plies_since_capture: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.board = Board.from_fen(self.start_fen)

    # -- queries ----------------------------------------------------------
    @property
    def turn(self) -> Side:
        return self.board.turn

    @property
    def ply(self) -> int:
        return len(self.history)

    @property
    def over(self) -> bool:
        return self.status is not Status.ONGOING

    def winner(self) -> Optional[Side]:
        if self.status is Status.RED_WIN:
            return Side.RED
        if self.status is Status.BLACK_WIN:
            return Side.BLACK
        return None

    def targets(self, x: int, y: int) -> list[tuple[int, int]]:
        p = self.board.get(x, y)
        if self.over or p is None or p.side is not self.turn:
            return []
        return rules.legal_targets(self.board, x, y, self.strict, self.unrestricted)

    def is_legal(self, move: Move) -> bool:
        return not self.over and rules.is_legal(self.board, move, self.strict, self.unrestricted)

    def in_check(self, side: Side) -> bool:
        return rules.in_check(self.board, side, self.unrestricted)

    def duel_target(self, side: Side) -> Optional[tuple[int, int]]:
        """Enemy General square if `side` can launch a Flying General duel."""
        return rules.flying_general_target(self.board, side)

    def state_hash(self) -> str:
        return f"{self.ply}:{self.status.value}:{self.board.state_hash()}"

    def move_strings(self) -> list[str]:
        return [r.code for r in self.history]

    # -- mutation ---------------------------------------------------------
    def apply(self, move: Move, resolver: CombatResolver = instant_capture) -> MoveRecord:
        if self.over:
            raise IllegalMove("game is over")
        if not rules.is_legal(self.board, move, self.strict, self.unrestricted):
            raise IllegalMove(f"illegal move {move}")
        b = self.board
        piece = b.get(move.fx, move.fy)
        assert piece is not None
        target = b.get(move.tx, move.ty)
        flying = (
            piece.kind is Kind.GENERAL
            and target is not None
            and target.kind is Kind.GENERAL
            and abs(move.ty - move.fy) > 1
        )
        arena = select_arena(move.tx, move.ty) if target is not None else None

        duel_lost = False
        if target is not None and not resolver(piece, target, arena):
            # Attacker lost the duel: attacker is removed, defender holds, the turn passes.
            b.set(move.fx, move.fy, None)
            b.turn = b.turn.opponent
            captured, promoted = None, False
            duel_lost = True
        else:
            captured, promoted = rules.apply_unchecked(b, move, unrestricted=self.unrestricted)

        mover = piece.side
        self.plies_since_capture = 0 if (captured or duel_lost) else self.plies_since_capture + 1
        rec = MoveRecord(
            ply=self.ply,
            move=move,
            piece=piece,
            captured=captured,
            promoted=promoted,
            arena=arena,
            flying_general=flying,
            gives_check=rules.in_check(b, mover.opponent, self.unrestricted),
            duel_lost=duel_lost,
        )
        self.history.append(rec)
        self._update_status(mover)
        return rec

    def is_capture(self, move: Move) -> bool:
        """A legal move onto an enemy piece: it triggers an arena duel (CLAUDE.md 15.1)."""
        if not self.is_legal(move):
            return False
        target = self.board.get(move.tx, move.ty)
        return target is not None

    def can_drown(self, x: int, y: int) -> bool:
        if not self.unrestricted:
            return False
        p = self.board.get(x, y) if in_bounds(x, y) else None
        return not self.over and p is not None and p.side is self.turn

    def drown(self, x: int, y: int) -> MoveRecord:
        """Cast the side-to-move's own piece into the sea. Costs the turn."""
        if not self.can_drown(x, y):
            raise IllegalMove(f"cannot cast ({x},{y}) into the sea")
        b = self.board
        piece = b.get(x, y)
        b.set(x, y, None)
        b.turn = b.turn.opponent
        self.plies_since_capture = 0
        rec = MoveRecord(ply=self.ply, move=Move(x, y, x, y), piece=piece, captured=None, promoted=False,
                         arena=None, flying_general=False, gives_check=rules.in_check(b, piece.side.opponent, self.unrestricted),
                         drowned=True)
        self.history.append(rec)
        if piece.kind is Kind.GENERAL:
            self.status = win_for(piece.side.opponent)
            self.end_reason = f"{piece.side.label} General cast off the board"
        else:
            self._update_status(piece.side)
        return rec

    def apply_code(self, code: str) -> MoveRecord:
        """Apply a wire/history action code (move or sea cast)."""
        if isinstance(code, str) and len(code) == 3 and code[0] == "D" and code[1:].isdigit():
            return self.drown(int(code[1]), int(code[2]))
        if isinstance(code, str) and len(code) == 5 and code.endswith(DUEL_LOST_SUFFIX):
            mv = Move.decode(code[:4])
            if self.board.get(mv.tx, mv.ty) is None:
                raise IllegalMove(f"{code}: duel result on a non-capture")
            return self.apply(mv, resolver=attacker_loses)
        return self.apply(Move.decode(code))

    def resign(self, side: Side) -> None:
        if not self.over:
            self.status = win_for(side.opponent)
            self.end_reason = f"{side.label} resigned"

    def forfeit(self, side: Side, reason: str) -> None:
        """`side` loses outright (e.g. dropped the connection mid-duel, CLAUDE.md 15.4)."""
        if not self.over:
            self.status = win_for(side.opponent)
            self.end_reason = reason

    def _update_status(self, mover: Side) -> None:
        b = self.board
        if b.find_general(mover.opponent) is None:
            self.status = win_for(mover)
            self.end_reason = "General captured"
        elif b.find_general(mover) is None:
            self.status = win_for(mover.opponent)
            self.end_reason = "General fell in battle"
        elif not rules.legal_moves(b, b.turn, self.strict, self.unrestricted):
            self.status = win_for(mover)
            self.end_reason = f"{b.turn.label} has no moves"
        elif self.plies_since_capture >= NO_CAPTURE_DRAW_PLIES:
            self.status = Status.DRAW
            self.end_reason = f"{NO_CAPTURE_DRAW_PLIES} plies without capture"

    @staticmethod
    def replay(moves: list[str], start_fen: str = START_FEN, strict: bool = False, unrestricted: bool = True) -> "Match":
        m = Match(start_fen=start_fen, strict=strict, unrestricted=unrestricted)
        for s in moves:
            m.apply_code(s)
        return m
