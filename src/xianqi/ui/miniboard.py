"""Flat 2D board diagram used by the Rules & Tutorial pages."""

from __future__ import annotations

import pyray as rl

from .. import config
from ..game.pieces import Kind
from ..game import Board, Side
from ..game.arena import Arena, select_arena
from .widgets import C, get_cjk_font

ARENA_TINT = {
    Arena.IMPERIAL_PALACE: (255, 190, 90),
    Arena.RIVERSIDE: (40, 200, 255),
    Arena.BATTLE_SCARRED_LAND: (170, 110, 70),
}


def _pt(rect, x: int, y: int):
    """Red at the bottom, river gap between rows 4 and 5."""
    cell = rect.width / 9.0
    gap = cell * 0.6
    px = rect.x + cell * (x + 0.5)
    yy = 9 - y
    py = rect.y + cell * (yy + 0.5) + (gap if y <= 4 else 0)
    return rl.Vector2(px, py)


def draw_queen_icon(p, r: float, body, rim, alpha: float = 1.0) -> None:
    """2D western-queen silhouette (CLAUDE.md 19.11): base, waist, collar and a
    pointed crown with balls - used wherever the promoted piece is drawn flat."""

    def V(x, y):
        return rl.Vector2(p.x + x * r, p.y + y * r)

    for dx, dy, col, a in ((0.06, 0.08, (0, 0, 0), 0.5), (0.0, 0.0, body, 1.0)):
        c = C(col, a * alpha)
        rl.draw_rectangle_rounded(rl.Rectangle(p.x + (-0.80 + dx) * r, p.y + (0.62 + dy) * r, 1.6 * r, 0.32 * r),
                                  0.5, 6, c)                                       # foot
        rl.draw_triangle(V(-0.50 + dx, 0.66 + dy), V(-0.22 + dx, -0.15 + dy), V(-0.04 + dx, 0.66 + dy), c)
        rl.draw_triangle(V(0.04 + dx, 0.66 + dy), V(0.22 + dx, -0.15 + dy), V(0.50 + dx, 0.66 + dy), c)
        rl.draw_rectangle_rec(rl.Rectangle(p.x + (-0.24 + dx) * r, p.y + (-0.15 + dy) * r, 0.48 * r, 0.82 * r), c)
        rl.draw_rectangle_rounded(rl.Rectangle(p.x + (-0.45 + dx) * r, p.y + (-0.30 + dy) * r, 0.9 * r, 0.2 * r),
                                  0.6, 6, c)                                       # collar
        for k in range(5):                                                         # crown points
            x = -0.62 + 0.31 * k
            rl.draw_triangle(V(x - 0.13 + dx, -0.32 + dy), V(x + dx, -0.82 + dy), V(x + 0.13 + dx, -0.32 + dy), c)
            rl.draw_circle_v(V(x + dx, -0.86 + dy), 0.09 * r, c)
    for k in range(5):
        x = -0.62 + 0.31 * k
        rl.draw_circle_v(V(x, -0.86), 0.06 * r, C(rim, alpha))
    rl.draw_rectangle_rec(rl.Rectangle(p.x - 0.45 * r, p.y - 0.23 * r, 0.9 * r, 0.05 * r), C(rim, 0.9 * alpha))
    rl.draw_rectangle_rec(rl.Rectangle(p.x - 0.80 * r, p.y + 0.62 * r, 1.6 * r, 0.05 * r), C(rim, 0.9 * alpha))


def board_height(width: float) -> float:
    cell = width / 9.0
    return cell * 10 + cell * 0.6


def draw_mini_board(font, rect, board: Board | None = None, moves=(), captures=(), focus=None,
                    arena_map: bool = False, alpha: float = 1.0) -> None:
    cell = rect.width / 9.0
    line = C((200, 160, 90), 0.55 * alpha)
    if arena_map:
        for y in range(10):
            for x in range(9):
                p = _pt(rect, x, y)
                tint = ARENA_TINT[select_arena(x, y)]
                rl.draw_rectangle(int(p.x - cell / 2 + 1), int(p.y - cell / 2 + 1), int(cell - 2), int(cell - 2),
                                  C(tint, 0.22 * alpha))
    for y in range(10):
        rl.draw_line_ex(_pt(rect, 0, y), _pt(rect, 8, y), 1.5, line)
    for x in range(9):
        if x in (0, 8):
            rl.draw_line_ex(_pt(rect, x, 0), _pt(rect, x, 9), 1.5, line)
        else:
            rl.draw_line_ex(_pt(rect, x, 0), _pt(rect, x, 4), 1.5, line)
            rl.draw_line_ex(_pt(rect, x, 5), _pt(rect, x, 9), 1.5, line)
    for y0 in (0, 7):
        rl.draw_line_ex(_pt(rect, 3, y0), _pt(rect, 5, y0 + 2), 1.5, line)
        rl.draw_line_ex(_pt(rect, 5, y0), _pt(rect, 3, y0 + 2), 1.5, line)
    # river
    a, b = _pt(rect, 0, 4), _pt(rect, 0, 5)
    river = rl.Rectangle(rect.x + cell * 0.5, b.y + 2, cell * 8, a.y - b.y - 4)
    rl.draw_rectangle_gradient_v(int(river.x), int(river.y), int(river.width), int(river.height),
                                 C((10, 60, 90), 0.55 * alpha), C((5, 30, 50), 0.55 * alpha))
    cjk = get_cjk_font() or font
    fs = cell * 1.00
    for s, fx in (("楚 河", 0.27), ("漢 界", 0.73)):
        m = rl.measure_text_ex(cjk, s, fs, 2)
        rl.draw_text_ex(cjk, s, rl.Vector2(river.x + river.width * fx - m.x / 2, river.y + river.height / 2 - m.y / 2),
                        fs, 2, C((120, 210, 240), 0.6 * alpha))

    for sq in moves:
        p = _pt(rect, *sq)
        rl.draw_circle_v(p, cell * 0.30, C(config.GOLD, 0.15 * alpha))
        rl.draw_circle_v(p, cell * 0.11, C(config.GOLD, 0.95 * alpha))
    if board is not None:
        for x, y, piece in board.pieces():
            p = _pt(rect, x, y)
            r = cell * 0.42
            red = piece.side is Side.RED
            body = (120, 38, 26) if red else (34, 26, 22)
            rim = (255, 200, 110) if red else (150, 232, 255)
            if focus == (x, y):
                rl.draw_circle_v(p, r * 1.35, C(rim, 0.18 * alpha))
            if piece.kind is Kind.QUEEN:
                draw_queen_icon(p, r * 1.15, body, rim, alpha)
                continue
            rl.draw_circle_v(rl.Vector2(p.x + 2, p.y + 3), r, C((0, 0, 0), 0.5 * alpha))
            rl.draw_circle_v(p, r, C(body, alpha))
            rl.draw_ring(p, r * 0.80, r * 0.88, 0, 360, 48, C(rim, 0.9 * alpha))
            gs = r * 2.00
            m = rl.measure_text_ex(cjk, piece.glyph, gs, 0)
            rl.draw_text_ex(cjk, piece.glyph, rl.Vector2(p.x - m.x / 2, p.y - m.y / 2), gs, 0, C(rim, alpha))
    for sq in captures:
        p = _pt(rect, *sq)
        rl.draw_ring(p, cell * 0.46, cell * 0.52, 0, 360, 48, C(config.RED_ACCENT, alpha))
