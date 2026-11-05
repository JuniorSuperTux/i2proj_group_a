"""
3D Board Renderer and Board-Phase HUD for XIANQI: CHAOS.
Implements SPECS.md §5 (camera, 3-D grid, input raycast, drag-and-drop)
and §8 (turn indicator HUD) with high-contrast CJK piece glyph medallions.
"""

import math
from typing import Optional, Tuple, List
import pyray as pr

from src.config import BOARD_TILE_SIZE, CAMERA_FOV
from src.board.constants import BOARD_WIDTH, BOARD_HEIGHT, Team, PieceType
from src.board.board_state import BoardState
from src.board.piece import Piece
from src.board.debris_system import ShatterDebrisSystem
from src.ui.draw_utils import (
    draw_glass_panel, TEXT_WHITE, TEXT_MUTED, CRIMSON, CYAN, GOLD, NEON_GREEN,
)
from src.ui.font_loader import draw_text_clean, measure_text_dim


# ── Helper colours ────────────────────────────────────────────────────────────

_OBSIDIAN   = pr.Color(5,  5,  8,  255)
_GRID       = pr.Color(65, 80, 115, 200)
_RIVER_FILL = pr.Color(14, 24, 44, 230)
_SEL_RING   = pr.Color(255, 215,  60, 255)
_DEST_FILL  = pr.Color(0,  255, 128, 120)
_DEST_WIRE  = pr.Color(0,  255, 128, 255)
_DUEL_RING  = pr.Color(255,  42,  75, 240)
_SHADOW     = pr.Color(0,   0,   0,  160)

# Team 3D piece cylinder colours
_RED_BODY   = pr.Color(160,  20,  38, 240)
_RED_RIM    = pr.Color(255,  70, 100, 255)
_BLACK_BODY = pr.Color( 15, 110, 175, 240)
_BLACK_RIM  = pr.Color(  0, 229, 255, 255)


def _tile_to_world(gx: int, gy: int) -> Tuple[float, float]:
    """Grid column/row -> world (X, Z) at tile centre."""
    return gx * BOARD_TILE_SIZE, gy * BOARD_TILE_SIZE


def _v3(x: float, y: float, z: float) -> pr.Vector3:
    return pr.Vector3(x, y, z)


class BoardRenderer:
    """Full 3-D board + 2-D HUD renderer for the Board Phase."""

    def __init__(self, board_state: BoardState, debris_system: ShatterDebrisSystem,
                 font: Optional[pr.Font] = None):
        self.board_state   = board_state
        self.debris_system = debris_system
        self.font          = font

        # Camera setup (isometric style)
        cx = (BOARD_WIDTH  - 1) * BOARD_TILE_SIZE * 0.5
        cz = (BOARD_HEIGHT - 1) * BOARD_TILE_SIZE * 0.5

        self.camera = pr.Camera3D(
            _v3(cx, 13.0, cz + 10.5),   # position
            _v3(cx,  0.0, cz),           # target
            _v3(0.0, 1.0, 0.0),          # up
            CAMERA_FOV,
            pr.CAMERA_PERSPECTIVE,
        )

        # Interaction state
        self.selected_piece: Optional[Piece] = None
        self.valid_destinations: List[Tuple[int, int]] = []
        self.hovered_tile: Optional[Tuple[int, int]] = None
        self.is_dragging   = False
        self._drag_world_x = 0.0
        self._drag_world_z = 0.0

    def update_input(self, allowed_team: Optional[Team] = None) -> Optional[Tuple[int, int, int]]:
        """
        Raycast mouse -> board tile.
        allowed_team: If specified (network mode), only allows picking that team's pieces.
                      If None (solo debug mode), allows picking active_turn's pieces!
        Returns (piece_id, target_col, target_row) when a move is committed.
        """
        mouse = pr.get_mouse_position()
        ray   = pr.get_screen_to_world_ray(mouse, self.camera)

        hit_tile: Optional[Tuple[int, int]] = None
        if abs(ray.direction.y) > 1e-5:
            t = -ray.position.y / ray.direction.y
            if t > 0:
                wx = ray.position.x + ray.direction.x * t
                wz = ray.position.z + ray.direction.z * t
                gx = int(round(wx / BOARD_TILE_SIZE))
                gz = int(round(wz / BOARD_TILE_SIZE))
                if 0 <= gx < BOARD_WIDTH and 0 <= gz < BOARD_HEIGHT:
                    hit_tile = (gx, gz)
                    self._drag_world_x = wx
                    self._drag_world_z = wz

        self.hovered_tile = hit_tile
        executed_move: Optional[Tuple[int, int, int]] = None

        current_turn = self.board_state.active_turn
        can_act = (allowed_team is None or allowed_team == current_turn)

        if pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
            if hit_tile:
                gx, gz = hit_tile
                clicked = self.board_state.get_piece_at(gx, gz)
                if self.selected_piece:
                    if (gx, gz) in self.valid_destinations:
                        executed_move = (self.selected_piece.id, gx, gz)
                        self._clear_selection()
                    elif clicked and clicked.team == current_turn and can_act:
                        self._select(clicked)
                    else:
                        self._clear_selection()
                elif clicked and clicked.team == current_turn and can_act:
                    self._select(clicked)
            else:
                self._clear_selection()
            self.is_dragging = bool(self.selected_piece)

        elif pr.is_mouse_button_released(pr.MOUSE_BUTTON_LEFT) and self.is_dragging:
            self.is_dragging = False
            if self.selected_piece and hit_tile:
                gx, gz = hit_tile
                if (gx, gz) in self.valid_destinations:
                    executed_move = (self.selected_piece.id, gx, gz)
                    self._clear_selection()

        return executed_move

    def _select(self, piece: Piece) -> None:
        self.selected_piece    = piece
        self.valid_destinations = self.board_state.get_valid_moves(piece)

    def _clear_selection(self) -> None:
        self.selected_piece    = None
        self.valid_destinations = []
        self.is_dragging       = False

    def render(self, time_sec: float, screen_w: int, screen_h: int, is_solo_debug: bool = True) -> None:
        """Renders 3D board scene followed by high-contrast 2D HUD."""
        self._render_3d(time_sec)
        self._render_hud(screen_w, screen_h, is_solo_debug)

    def _render_3d(self, t: float) -> None:
        pr.begin_mode_3d(self.camera)

        cx = (BOARD_WIDTH  - 1) * BOARD_TILE_SIZE * 0.5
        cz = (BOARD_HEIGHT - 1) * BOARD_TILE_SIZE * 0.5
        bw = BOARD_WIDTH  * BOARD_TILE_SIZE
        bh = BOARD_HEIGHT * BOARD_TILE_SIZE

        # 1. Base Obsidian Stone Slab
        pr.draw_cube(_v3(cx, -0.3, cz), bw + 1.2, 0.6, bh + 1.2, _OBSIDIAN)
        pr.draw_cube_wires(_v3(cx, -0.3, cz), bw + 1.2, 0.6, bh + 1.2, pr.Color(45, 60, 90, 220))

        # 2. Carved Metallic River Lanes (楚河 漢界)
        rz = 4.5 * BOARD_TILE_SIZE
        pr.draw_cube(_v3(cx, 0.01, rz), bw - 0.2, 0.025, BOARD_TILE_SIZE * 0.9, _RIVER_FILL)
        glow_alpha = int(45 + 30 * math.sin(t * 1.5))
        pr.draw_cube(_v3(cx, 0.028, rz), bw - 0.2, 0.01, BOARD_TILE_SIZE * 0.86,
                     pr.Color(0, 110, 230, glow_alpha))

        # 3. Grid Lines
        for row in range(BOARD_HEIGHT):
            z = row * BOARD_TILE_SIZE
            x0, x1 = 0.0, (BOARD_WIDTH - 1) * BOARD_TILE_SIZE
            pr.draw_line_3d(_v3(x0, 0.025, z), _v3(x1, 0.025, z), _GRID)

        river_z0 = 4.0 * BOARD_TILE_SIZE
        river_z1 = 5.0 * BOARD_TILE_SIZE
        for col in range(BOARD_WIDTH):
            x = col * BOARD_TILE_SIZE
            is_border = (col == 0 or col == BOARD_WIDTH - 1)
            pr.draw_line_3d(_v3(x, 0.025, 0.0), _v3(x, 0.025, river_z0), _GRID)
            pr.draw_line_3d(_v3(x, 0.025, river_z1), _v3(x, 0.025, (BOARD_HEIGHT - 1) * BOARD_TILE_SIZE), _GRID)
            if is_border:
                pr.draw_line_3d(_v3(x, 0.025, river_z0), _v3(x, 0.025, river_z1), _GRID)

        # Palace diagonals
        bpx0, bpx1 = 3 * BOARD_TILE_SIZE, 5 * BOARD_TILE_SIZE
        bpz0, bpz1 = 0 * BOARD_TILE_SIZE, 2 * BOARD_TILE_SIZE
        pr.draw_line_3d(_v3(bpx0, 0.025, bpz0), _v3(bpx1, 0.025, bpz1), _GRID)
        pr.draw_line_3d(_v3(bpx1, 0.025, bpz0), _v3(bpx0, 0.025, bpz1), _GRID)

        rpx0, rpx1 = 3 * BOARD_TILE_SIZE, 5 * BOARD_TILE_SIZE
        rpz0, rpz1 = 7 * BOARD_TILE_SIZE, 9 * BOARD_TILE_SIZE
        pr.draw_line_3d(_v3(rpx0, 0.025, rpz0), _v3(rpx1, 0.025, rpz1), _GRID)
        pr.draw_line_3d(_v3(rpx1, 0.025, rpz0), _v3(rpx0, 0.025, rpz1), _GRID)

        # 4. Hovered-tile ring
        if self.hovered_tile:
            hx, hz = _tile_to_world(*self.hovered_tile)
            pr.draw_cylinder_wires(_v3(hx, 0.03, hz), 0.5, 0.5, 0.02, 20, pr.Color(200, 220, 255, 120))

        # 5. Valid-destination indicators (Green glowing cylinders)
        for (dx, dz) in self.valid_destinations:
            wx, wz = _tile_to_world(dx, dz)
            pr.draw_cylinder(_v3(wx, 0.04, wz), 0.35, 0.35, 0.04, 16, _DEST_FILL)
            pr.draw_cylinder_wires(_v3(wx, 0.04, wz), 0.35, 0.35, 0.04, 16, _DEST_WIRE)

        # 6. Flying-General Target Ring
        if self.board_state.flying_duel_active and self.board_state.flying_duel_target_team:
            gen = self.board_state.get_general(self.board_state.flying_duel_target_team)
            if gen and gen.is_alive:
                gx, gz = _tile_to_world(gen.x, gen.y)
                pulse = 0.54 + 0.10 * math.sin(t * 8.0)
                for i in range(3):
                    rr = pulse + i * 0.06
                    aa = max(60, 240 - i * 60)
                    pr.draw_cylinder_wires(_v3(gx, 0.08 + i * 0.03, gz), rr, rr, 0.04, 28, pr.Color(255, 42, 75, aa))

        # 7. 3D Piece Cylinders
        for piece in self.board_state.pieces.values():
            if not piece.is_alive:
                continue
            self._draw_piece_3d(piece, t)

        # 8. Shatter Debris Chunks
        for c in self.debris_system.chunks:
            r = int(c.color_rgb[0] * 255)
            g = int(c.color_rgb[1] * 255)
            b = int(c.color_rgb[2] * 255)
            pr.draw_cube(_v3(c.px, c.py, c.pz), c.size, c.size, c.size, pr.Color(r, g, b, 230))
            pr.draw_cube_wires(_v3(c.px, c.py, c.pz), c.size, c.size, c.size, pr.Color(255, 255, 255, 70))

        pr.end_mode_3d()

    def _draw_piece_3d(self, piece: Piece, t: float) -> None:
        is_selected = (self.selected_piece is not None and self.selected_piece.id == piece.id)
        is_dragged  = (is_selected and self.is_dragging)
        is_red      = (piece.team == Team.RED)

        body_col = _RED_BODY   if is_red else _BLACK_BODY
        rim_col  = _RED_RIM    if is_red else _BLACK_RIM

        if is_dragged:
            px = self._drag_world_x
            py = 0.65
            pz = self._drag_world_z
            pr.draw_cylinder(_v3(px, 0.01, pz), 0.44, 0.44, 0.015, 16, _SHADOW)
        else:
            px, pz = _tile_to_world(piece.x, piece.y)
            py = 0.14

        disc_r = 0.44
        disc_h = 0.22

        pr.draw_cylinder(_v3(px, py, pz), disc_r, disc_r, disc_h, 24, body_col)
        pr.draw_cylinder_wires(_v3(px, py, pz), disc_r, disc_r, disc_h, 24, rim_col)

        # Inner emissive top cap
        pulse_a = int(140 + 60 * math.sin(t * 2.0 + piece.id * 0.7))
        pr.draw_cylinder(_v3(px, py + disc_h * 0.5, pz), disc_r * 0.68, disc_r * 0.68, 0.02, 20,
                         pr.Color(rim_col.r, rim_col.g, rim_col.b, pulse_a))

        if is_selected and not is_dragged:
            pr.draw_cylinder_wires(_v3(px, py + disc_h * 0.5, pz), disc_r + 0.10, disc_r + 0.10, 0.06, 20, _SEL_RING)

    def _render_hud(self, sw: int, sh: int, is_solo_debug: bool = True) -> None:
        """2D High-Contrast HUD: Medallion Piece Glyphs, Turn Indicator, Shortcuts."""

        # ── 1. High-Contrast Medallion Piece Glyphs ───────────────────────────
        for piece in self.board_state.pieces.values():
            if not piece.is_alive:
                continue

            is_dragged = (self.is_dragging and self.selected_piece and self.selected_piece.id == piece.id)
            if is_dragged:
                wx, wy, wz = self._drag_world_x, 0.65 + 0.24, self._drag_world_z
            else:
                wx, wz = _tile_to_world(piece.x, piece.y)
                wy = 0.14 + 0.24

            sp = pr.get_world_to_screen(_v3(wx, wy + 0.10, wz), self.camera)
            sx, sy = int(sp.x), int(sp.y)

            is_red = (piece.team == Team.RED)
            rim_col = CRIMSON if is_red else CYAN
            medallion_r = 16

            # Dark backing medallion circle
            pr.draw_circle(sx, sy, medallion_r, pr.Color(10, 12, 20, 240))
            pr.draw_circle_lines(sx, sy, medallion_r, rim_col)

            # High-legibility Kanji glyph
            glyph = piece.glyph
            glyph_fs = 20.0
            glyph_col = pr.Color(255, 235, 240, 255) if is_red else pr.Color(220, 250, 255, 255)

            gw, gh = measure_text_dim(self.font, glyph, glyph_fs)
            draw_text_clean(self.font, glyph, sx - gw * 0.5, sy - gh * 0.5, glyph_fs, glyph_col, shadow=True)

        # ── 2. Top Banner (Turn Indicator & Mode Badge) ────────────────────────
        active_team = self.board_state.active_turn
        is_red = (active_team == Team.RED)
        team_str = "RED TURN" if is_red else "BLACK TURN"
        mode_prefix = "[SOLO DEBUG] " if is_solo_debug else ""
        turn_label = f"{mode_prefix}{team_str}"
        accent = CRIMSON if is_red else CYAN

        banner_fs = 18.0
        bw, bh = measure_text_dim(self.font, turn_label, banner_fs)
        panel_w = int(bw + 60)
        panel_h = 42
        bx = (sw - panel_w) // 2
        by = 12

        draw_glass_panel(bx, by, panel_w, panel_h)
        pr.draw_rectangle_lines_ex(pr.Rectangle(bx, by, panel_w, panel_h), 1, accent)

        # Glowing turn status dot
        pr.draw_circle(bx + 20, by + panel_h // 2, 6, accent)
        draw_text_clean(self.font, turn_label, bx + 36, by + (panel_h - bh) * 0.5, banner_fs, TEXT_WHITE, shadow=True)

        # ── 3. Flying General Alert Banner ────────────────────────────────────
        if self.board_state.flying_duel_active:
            duel_msg = "⚡ FLYING GENERAL DUEL READY — Click enemy General to initiate 3D duel!"
            df_fs = 15.0
            dw, dh = measure_text_dim(self.font, duel_msg, df_fs)
            duel_panel_w = int(dw + 30)
            duel_bx = (sw - duel_panel_w) // 2
            duel_by = by + panel_h + 8

            pr.draw_rectangle(duel_bx, duel_by, duel_panel_w, 32, pr.Color(160, 20, 40, 230))
            pr.draw_rectangle_lines_ex(pr.Rectangle(duel_bx, duel_by, duel_panel_w, 32), 1, CRIMSON)
            draw_text_clean(self.font, duel_msg, duel_bx + 15, duel_by + (32 - dh) * 0.5, df_fs, TEXT_WHITE, shadow=True)

        # ── 4. Bottom Controls & Shortcuts Hint ────────────────────────────────
        hints = "[R]: Reset Board  •  [ESC]: Return to Menu" if is_solo_debug else "[ESC]: Return to Menu"
        hw, _ = measure_text_dim(self.font, hints, 13.0)
        draw_text_clean(self.font, hints, (sw - hw) * 0.5, sh - 24, 13.0, pr.Color(130, 145, 175, 230), shadow=True)
