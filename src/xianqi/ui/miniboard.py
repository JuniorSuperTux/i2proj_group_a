"""Flat 2D board diagram used by the Rules & Tutorial pages."""

from __future__ import annotations

import math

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


def board_height(width: float) -> float:
    cell = width / 9.0
    return cell * 10 + cell * 0.6


def pick_square(rect, mouse) -> tuple[int, int] | None:
    """Return board (x, y) under `mouse`, or None if outside `rect`."""
    if not rl.check_collision_point_rec(mouse, rect):
        return None
    cell = rect.width / 9.0
    gap = cell * 0.6
    gx = int((mouse.x - rect.x) / max(1e-4, cell))
    if not (0 <= gx <= 8):
        return None
    rel_y = mouse.y - rect.y
    top_h = cell * 5.0
    if rel_y < top_h:
        yy = int(rel_y / max(1e-4, cell))
        gy = 9 - yy
    elif rel_y >= top_h + gap:
        yy = int((rel_y - gap) / max(1e-4, cell))
        gy = 9 - yy
    else:
        return None
    if 0 <= gy <= 9:
        return (gx, gy)
    return None


def draw_mini_board(font, rect, board: Board | None = None, moves=(), captures=(), focus=None,
                    arena_map: bool = False, alpha: float = 1.0,
                    highlight_arena: Arena | None = None,
                    hover_arena: Arena | None = None) -> None:
    cell = rect.width / 9.0
    line = C((200, 160, 90), 0.55 * alpha)
    if arena_map:
        for y in range(10):
            for x in range(9):
                p = _pt(rect, x, y)
                ar = select_arena(x, y)
                tint = ARENA_TINT[ar]
                if highlight_arena is None:
                    ta = 0.28 * alpha
                elif ar is highlight_arena:
                    ta = (0.64 if ar is hover_arena else 0.54) * alpha
                elif ar is hover_arena:
                    ta = 0.36 * alpha
                else:
                    ta = 0.13 * alpha
                rl.draw_rectangle(int(p.x - cell / 2 + 1), int(p.y - cell / 2 + 1), int(cell - 2), int(cell - 2),
                                  C(tint, ta))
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
    # Crisp interactive perimeter outlines around the active & hovered capture zones
    if arena_map:
        half = cell * 0.5
        for target_ar, is_hover_ring in ((highlight_arena, False), (hover_arena, True)):
            if target_ar is None:
                continue
            if is_hover_ring and target_ar is highlight_arena:
                # Extra bright rim when hovering the already-selected zone
                edge_col = C((255, 255, 255), 0.78 * alpha)
                thick = 2.4
            elif is_hover_ring:
                edge_col = C(ARENA_TINT[target_ar], 0.95 * alpha)
                thick = 2.4
            else:
                edge_col = C(ARENA_TINT[target_ar], 0.90 * alpha)
                thick = 2.2
            for y in range(10):
                for x in range(9):
                    if select_arena(x, y) is not target_ar:
                        continue
                    p = _pt(rect, x, y)
                    x0, x1 = p.x - half, p.x + half
                    y0, y1 = p.y - half, p.y + half
                    if x == 0 or select_arena(x - 1, y) is not target_ar:
                        rl.draw_line_ex(rl.Vector2(x0, y0), rl.Vector2(x0, y1), thick, edge_col)
                    if x == 8 or select_arena(x + 1, y) is not target_ar:
                        rl.draw_line_ex(rl.Vector2(x1, y0), rl.Vector2(x1, y1), thick, edge_col)
                    if y == 9 or y == 4 or select_arena(x, y + 1) is not target_ar:
                        rl.draw_line_ex(rl.Vector2(x0, y0), rl.Vector2(x1, y0), thick, edge_col)
                    if y == 0 or y == 5 or select_arena(x, y - 1) is not target_ar:
                        rl.draw_line_ex(rl.Vector2(x0, y1), rl.Vector2(x1, y1), thick, edge_col)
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
            rl.draw_circle_v(rl.Vector2(p.x + 2, p.y + 3), r, C((0, 0, 0), 0.5 * alpha))
            rl.draw_circle_v(p, r, C(body, alpha))
            rl.draw_ring(p, r * 0.80, r * 0.88, 0, 360, 48, C(rim, 0.9 * alpha))
            gs = r * 2.00
            m = rl.measure_text_ex(cjk, piece.glyph, gs, 0)
            gp = rl.Vector2(p.x - m.x / 2, p.y - m.y / 2)
            if piece.kind is Kind.QUEEN:
                # (30) Dragon: the glyph is a team-coloured neon tube with a soft halo
                neon = (235, 12, 42) if red else (0, 229, 255)
                for k in range(12):
                    t = k * math.pi / 6
                    rl.draw_text_ex(cjk, piece.glyph, rl.Vector2(gp.x + math.cos(t) * r * 0.07, gp.y + math.sin(t) * r * 0.07),
                                    gs, 0, C(neon, 0.16 * alpha))
                rl.draw_text_ex(cjk, piece.glyph, gp, gs, 0, C(neon, alpha))
                continue
            rl.draw_text_ex(cjk, piece.glyph, gp, gs, 0, C(rim, alpha))
    for sq in captures:
        p = _pt(rect, *sq)
        rl.draw_ring(p, cell * 0.46, cell * 0.52, 0, 360, 48, C(config.RED_ACCENT, alpha))
