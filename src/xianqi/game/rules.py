"""Move generation for XIANQI: CHAOS (CLAUDE.md Section 8.1 / 8.2).

Variant rules:
  * General  — 1 orthogonal step anywhere on the board (no palace). Can also
               capture the enemy General straight down an unobstructed column
               (the "Flying General" duel, Section 8.2).
  * Advisor  — 1 diagonal step anywhere on the board (no palace).
  * Elephant — 2 diagonal steps, blocked by a piece on the midpoint ("eye");
               may cross the river.
  * Horse    — standard L move, blocked by a piece on the adjacent leg.
  * Chariot  — standard orthogonal slide.
  * Cannon   — slides to move; captures by jumping exactly one screen.
  * Soldier  — forward 1 before the river; forward or sideways 1 after.
               Promotes to Queen on the enemy baseline.
  * Queen    — slides any distance in all 8 directions.

Facing Generals are legal (the duel is a *hint*, not automatic), so the game
is decided by capturing the enemy General. Moves are therefore pseudo-legal by
default; `strict=True` additionally forbids leaving your own General capturable.
"""

from __future__ import annotations

from typing import Iterator, Optional

from .board import COLS, ROWS, Board, Move, Square, baseline, in_bounds, own_territory
from .pieces import Kind, Piece, Side

ORTHO = ((1, 0), (-1, 0), (0, 1), (0, -1))
DIAG = ((1, 1), (1, -1), (-1, 1), (-1, -1))
HORSE_STEPS = (
    # (leg dx, leg dy, dest dx, dest dy)
    (0, 1, 1, 2), (0, 1, -1, 2),
    (0, -1, 1, -2), (0, -1, -1, -2),
    (1, 0, 2, 1), (1, 0, 2, -1),
    (-1, 0, -2, 1), (-1, 0, -2, -1),
)


def _slide(board: Board, x: int, y: int, side: Side, dirs) -> Iterator[Square]:
    for dx, dy in dirs:
        nx, ny = x + dx, y + dy
        while in_bounds(nx, ny):
            occ = board.get(nx, ny)
            if occ is None:
                yield nx, ny
            else:
                if occ.side is not side:
                    yield nx, ny
                break
            nx += dx
            ny += dy


def _step(board: Board, x: int, y: int, side: Side, deltas) -> Iterator[Square]:
    for dx, dy in deltas:
        nx, ny = x + dx, y + dy
        if in_bounds(nx, ny):
            occ = board.get(nx, ny)
            if occ is None or occ.side is not side:
                yield nx, ny


def in_palace_for_side(side: Side, x: int, y: int) -> bool:
    """Whether (x, y) is inside the 3x3 palace of `side`."""
    if not (3 <= x <= 5):
        return False
    return 0 <= y <= 2 if side is Side.RED else 7 <= y <= 9


def flying_general_target(board: Board, side: Side) -> Optional[Square]:
    """Square of the enemy General if `side`'s General faces it on an open column."""
    g = board.find_general(side)
    e = board.find_general(side.opponent)
    if g is None or e is None or g[0] != e[0]:
        return None
    x = g[0]
    lo, hi = sorted((g[1], e[1]))
    for y in range(lo + 1, hi):
        if board.get(x, y) is not None:
            return None
    return e


def piece_targets(board: Board, x: int, y: int, unrestricted: bool = True) -> list[Square]:
    """Pseudo-legal destination squares for the piece at (x, y)."""
    p = board.get(x, y)
    if p is None:
        return []
    side = p.side
    k = p.kind
    out: list[Square] = []

    if k is Kind.GENERAL:
        if unrestricted:
            out.extend(_step(board, x, y, side, ORTHO))
        else:
            for dx, dy in ORTHO:
                nx, ny = x + dx, y + dy
                if in_palace_for_side(side, nx, ny):
                    occ = board.get(nx, ny)
                    if occ is None or occ.side is not side:
                        out.append((nx, ny))
        fg = flying_general_target(board, side)
        if fg is not None and fg not in out:
            out.append(fg)

    elif k is Kind.ADVISOR:
        if unrestricted:
            out.extend(_step(board, x, y, side, DIAG))
        else:
            for dx, dy in DIAG:
                nx, ny = x + dx, y + dy
                if in_palace_for_side(side, nx, ny):
                    occ = board.get(nx, ny)
                    if occ is None or occ.side is not side:
                        out.append((nx, ny))

    elif k is Kind.ELEPHANT:
        for dx, dy in DIAG:
            ex, ey = x + dx, y + dy
            nx, ny = x + 2 * dx, y + 2 * dy
            valid_dest = in_bounds(nx, ny) if unrestricted else (in_bounds(nx, ny) and own_territory(side, ny))
            if valid_dest and board.get(ex, ey) is None:
                occ = board.get(nx, ny)
                if occ is None or occ.side is not side:
                    out.append((nx, ny))

    elif k is Kind.HORSE:
        for lx, ly, dx, dy in HORSE_STEPS:
            nx, ny = x + dx, y + dy
            if not in_bounds(nx, ny) or board.get(x + lx, y + ly) is not None:
                continue
            occ = board.get(nx, ny)
            if occ is None or occ.side is not side:
                out.append((nx, ny))

    elif k is Kind.CHARIOT:
        out.extend(_slide(board, x, y, side, ORTHO))

    elif k is Kind.QUEEN:
        out.extend(_slide(board, x, y, side, ORTHO + DIAG))

    elif k is Kind.CANNON:
        for dx, dy in ORTHO:
            nx, ny = x + dx, y + dy
            jumped = False
            while in_bounds(nx, ny):
                occ = board.get(nx, ny)
                if not jumped:
                    if occ is None:
                        out.append((nx, ny))
                    else:
                        jumped = True
                elif occ is not None:
                    if occ.side is not side:
                        out.append((nx, ny))
                    break
                nx += dx
                ny += dy

    elif k is Kind.SOLDIER:
        deltas = [(0, side.forward)]
        if not own_territory(side, y):
            deltas += [(1, 0), (-1, 0)]
        out.extend(_step(board, x, y, side, deltas))

    return out


def pseudo_moves(board: Board, side: Side, unrestricted: bool = True) -> Iterator[Move]:
    for x, y, p in list(board.pieces()):
        if p.side is side:
            for tx, ty in piece_targets(board, x, y, unrestricted=unrestricted):
                yield Move(x, y, tx, ty)


def is_attacked(board: Board, square: Square, by: Side, unrestricted: bool = True) -> bool:
    for m in pseudo_moves(board, by, unrestricted=unrestricted):
        if m.dst == square:
            return True
    return False


def in_check(board: Board, side: Side, unrestricted: bool = True) -> bool:
    g = board.find_general(side)
    return g is not None and is_attacked(board, g, side.opponent, unrestricted=unrestricted)


def promotes(piece: Piece, ty: int, unrestricted: bool = True) -> bool:
    return unrestricted and piece.kind is Kind.SOLDIER and ty == baseline(piece.side)


def apply_unchecked(board: Board, move: Move, unrestricted: bool = True) -> tuple[Optional[Piece], bool]:
    """Mutate `board` by `move`. Returns (captured piece, promoted?)."""
    p = board.get(move.fx, move.fy)
    if p is None:
        raise ValueError(f"no piece at {move.src}")
    captured = board.get(move.tx, move.ty)
    promoted = promotes(p, move.ty, unrestricted=unrestricted)
    board.set(move.fx, move.fy, None)
    board.set(move.tx, move.ty, Piece(Kind.QUEEN, p.side) if promoted else p)
    board.turn = board.turn.opponent
    return captured, promoted


def legal_targets(board: Board, x: int, y: int, strict: bool = False, unrestricted: bool = True) -> list[Square]:
    p = board.get(x, y)
    if p is None:
        return []
    targets = piece_targets(board, x, y, unrestricted=unrestricted)
    if not strict:
        return targets
    keep = []
    for tx, ty in targets:
        b = board.copy()
        captured, _ = apply_unchecked(b, Move(x, y, tx, ty), unrestricted=unrestricted)
        if captured is not None and captured.kind is Kind.GENERAL:
            keep.append((tx, ty))  # winning capture is always allowed
        elif not in_check(b, p.side, unrestricted=unrestricted):
            keep.append((tx, ty))
    return keep


def legal_moves(board: Board, side: Side, strict: bool = False, unrestricted: bool = True) -> list[Move]:
    out = []
    for x, y, p in list(board.pieces()):
        if p.side is side:
            out.extend(Move(x, y, tx, ty) for tx, ty in legal_targets(board, x, y, strict, unrestricted=unrestricted))
    return out


def is_legal(board: Board, move: Move, strict: bool = False, unrestricted: bool = True) -> bool:
    p = board.get(move.fx, move.fy)
    if p is None or p.side is not board.turn:
        return False
    return move.dst in legal_targets(board, move.fx, move.fy, strict, unrestricted=unrestricted)


__all__ = [
    "COLS", "ROWS", "in_palace_for_side", "flying_general_target", "piece_targets", "pseudo_moves", "is_attacked",
    "in_check", "apply_unchecked", "legal_targets", "legal_moves", "is_legal", "promotes",
]
