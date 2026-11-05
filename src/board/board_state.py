"""
Xiangqi Game Board Logic with Custom Rule Adjustments.
Implements the mechanics described in SPECS.md Section 4.1 & 4.2.
"""

from typing import Dict, List, Optional, Tuple, Set
from src.board.constants import (
    BOARD_WIDTH, BOARD_HEIGHT, Team, PieceType,
    RED_PALACE_X, RED_PALACE_Y, BLACK_PALACE_X, BLACK_PALACE_Y,
    RIVER_ROW_BLACK_SIDE, RIVER_ROW_RED_SIDE
)
from src.board.piece import Piece


class BoardState:
    """Manages 9x10 Xiangqi board, piece occupancy, valid moves, and special duel rules."""

    def __init__(self):
        self.pieces: Dict[int, Piece] = {}
        self.grid: Dict[Tuple[int, int], Piece] = {}
        self.active_turn: Team = Team.RED
        self.next_piece_id: int = 1
        self.flying_duel_active: bool = False
        self.flying_duel_target_team: Optional[Team] = None
        self.reset_standard_board()

    def reset_standard_board(self):
        """Initializes standard Xiangqi piece layout."""
        self.pieces.clear()
        self.grid.clear()
        self.next_piece_id = 1
        self.active_turn = Team.RED

        # Helper to place pieces
        def add(team: Team, ptype: PieceType, x: int, y: int):
            pid = self.next_piece_id
            self.next_piece_id += 1
            piece = Piece(id=pid, team=team, piece_type=ptype, x=x, y=y)
            self.pieces[pid] = piece
            self.grid[(x, y)] = piece

        # Black pieces (Top: Y=0 to 3)
        add(Team.BLACK, PieceType.CHARIOT, 0, 0)
        add(Team.BLACK, PieceType.HORSE,   1, 0)
        add(Team.BLACK, PieceType.ELEPHANT,2, 0)
        add(Team.BLACK, PieceType.ADVISOR, 3, 0)
        add(Team.BLACK, PieceType.GENERAL, 4, 0)
        add(Team.BLACK, PieceType.ADVISOR, 5, 0)
        add(Team.BLACK, PieceType.ELEPHANT,6, 0)
        add(Team.BLACK, PieceType.HORSE,   7, 0)
        add(Team.BLACK, PieceType.CHARIOT, 8, 0)
        add(Team.BLACK, PieceType.CANNON,  1, 2)
        add(Team.BLACK, PieceType.CANNON,  7, 2)
        for x in (0, 2, 4, 6, 8):
            add(Team.BLACK, PieceType.SOLDIER, x, 3)

        # Red pieces (Bottom: Y=6 to 9)
        add(Team.RED, PieceType.CHARIOT, 0, 9)
        add(Team.RED, PieceType.HORSE,   1, 9)
        add(Team.RED, PieceType.ELEPHANT,2, 9)
        add(Team.RED, PieceType.ADVISOR, 3, 9)
        add(Team.RED, PieceType.GENERAL, 4, 9)
        add(Team.RED, PieceType.ADVISOR, 5, 9)
        add(Team.RED, PieceType.ELEPHANT,6, 9)
        add(Team.RED, PieceType.HORSE,   7, 9)
        add(Team.RED, PieceType.CHARIOT, 8, 9)
        add(Team.RED, PieceType.CANNON,  1, 7)
        add(Team.RED, PieceType.CANNON,  7, 7)
        for x in (0, 2, 4, 6, 8):
            add(Team.RED, PieceType.SOLDIER, x, 6)

        self.update_flying_general_status()

    def get_piece_at(self, x: int, y: int) -> Optional[Piece]:
        return self.grid.get((x, y))

    def get_general(self, team: Team) -> Optional[Piece]:
        for p in self.pieces.values():
            if p.is_alive and p.team == team and p.piece_type == PieceType.GENERAL:
                return p
        return None

    def update_flying_general_status(self) -> bool:
        """
        SPECS.md 4.2: Direct Line-of-Sight (LOS) Detection.
        Casts a ray along grid columns between Generals. If no intervening pieces exist,
        flying duel is active.
        """
        red_gen = self.get_general(Team.RED)
        black_gen = self.get_general(Team.BLACK)

        self.flying_duel_active = False
        self.flying_duel_target_team = None

        if not red_gen or not black_gen:
            return False

        if red_gen.x == black_gen.x:
            col = red_gen.x
            min_y = min(red_gen.y, black_gen.y)
            max_y = max(red_gen.y, black_gen.y)
            has_obstacle = False
            for y in range(min_y + 1, max_y):
                if (col, y) in self.grid:
                    has_obstacle = True
                    break
            if not has_obstacle:
                self.flying_duel_active = True
                # Target is the enemy of the current active turn
                self.flying_duel_target_team = Team.BLACK if self.active_turn == Team.RED else Team.RED
                return True

        return False

    def get_valid_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        """Computes valid moves for piece including custom modifications."""
        if not piece.is_alive:
            return []

        moves: List[Tuple[int, int]] = []
        px, py = piece.x, piece.y

        if piece.is_queen:
            moves = self._get_queen_moves(px, py, piece.team)
        elif piece.piece_type == PieceType.GENERAL:
            moves = self._get_general_moves(piece)
        elif piece.piece_type == PieceType.ADVISOR:
            moves = self._get_advisor_moves(piece)
        elif piece.piece_type == PieceType.ELEPHANT:
            moves = self._get_elephant_moves(piece)
        elif piece.piece_type == PieceType.HORSE:
            moves = self._get_horse_moves(piece)
        elif piece.piece_type == PieceType.CHARIOT:
            moves = self._get_chariot_moves(px, py, piece.team)
        elif piece.piece_type == PieceType.CANNON:
            moves = self._get_cannon_moves(px, py, piece.team)
        elif piece.piece_type == PieceType.SOLDIER:
            moves = self._get_soldier_moves(piece)

        return moves

    def _in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < BOARD_WIDTH and 0 <= y < BOARD_HEIGHT

    def _can_occupy(self, x: int, y: int, team: Team) -> bool:
        if not self._in_bounds(x, y):
            return False
        occ = self.grid.get((x, y))
        return occ is None or occ.team != team

    # 1. GENERAL (帥 / 將)
    def _get_general_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        moves = []
        px, py = piece.x, piece.y
        palace_x = RED_PALACE_X if piece.team == Team.RED else BLACK_PALACE_X
        palace_y = RED_PALACE_Y if piece.team == Team.RED else BLACK_PALACE_Y

        # Standard orthogonal 1 step within Palace
        for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            nx, ny = px + dx, py + dy
            if palace_x[0] <= nx <= palace_x[1] and palace_y[0] <= ny <= palace_y[1]:
                if self._can_occupy(nx, ny, piece.team):
                    moves.append((nx, ny))

        # Special: Flying General Duel Capture (Section 4.2)
        if self.flying_duel_active and piece.team == self.active_turn:
            enemy_team = Team.BLACK if piece.team == Team.RED else Team.RED
            enemy_gen = self.get_general(enemy_team)
            if enemy_gen and enemy_gen.x == px:
                moves.append((enemy_gen.x, enemy_gen.y))

        return moves

    # 2. ADVISOR (仕 / 士) - Unbounded Movement across entire board
    def _get_advisor_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        moves = []
        px, py = piece.x, piece.y
        # 1 step diagonally, ignoring Palace boundaries
        for dx, dy in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
            nx, ny = px + dx, py + dy
            if self._can_occupy(nx, ny, piece.team):
                moves.append((nx, ny))
        return moves

    # 3. ELEPHANT (相 / 象) - Unbounded River Crossing, Eye Blocking enforced
    def _get_elephant_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        moves = []
        px, py = piece.x, piece.y
        # 2 steps diagonally, crosses river freely
        for dx, dy in [(-2, -2), (2, -2), (-2, 2), (2, 2)]:
            nx, ny = px + dx, py + dy
            eye_x, eye_y = px + dx // 2, py + dy // 2
            # Check eye blocking (塞象眼)
            if (eye_x, eye_y) not in self.grid:
                if self._can_occupy(nx, ny, piece.team):
                    moves.append((nx, ny))
        return moves

    # 4. HORSE (傌 / 馬) - Leg Hobbling (拐馬腳)
    def _get_horse_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        moves = []
        px, py = piece.x, piece.y
        # 4 orthogonal leg directions with 2 diagonal branches each
        # Targets are RELATIVE to piece position, not absolute.
        jumps = [
            ((0, -1), [(-1, -2), (1, -2)]),  # Up leg
            ((0, 1),  [(-1, 2),  (1, 2)]),   # Down leg
            ((-1, 0), [(-2, -1), (-2, 1)]),  # Left leg
            ((1, 0),  [(2, -1),  (2, 1)]),   # Right leg
        ]
        for (leg_dx, leg_dy), rel_targets in jumps:
            leg_x, leg_y = px + leg_dx, py + leg_dy
            if (leg_x, leg_y) not in self.grid:  # Leg is not hobbled
                for dtx, dty in rel_targets:
                    tx, ty = px + dtx, py + dty
                    if self._can_occupy(tx, ty, piece.team):
                        moves.append((tx, ty))
        return moves

    # 5. CHARIOT (俥 / 車) - Orthogonal ray
    def _get_chariot_moves(self, px: int, py: int, team: Team) -> List[Tuple[int, int]]:
        moves = []
        for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            cx, cy = px + dx, py + dy
            while self._in_bounds(cx, cy):
                occ = self.grid.get((cx, cy))
                if occ is None:
                    moves.append((cx, cy))
                else:
                    if occ.team != team:
                        moves.append((cx, cy))
                    break
                cx += dx
                cy += dy
        return moves

    # 6. CANNON (炮 / 包) - Move orthogonal, capture requires exactly 1 screen
    def _get_cannon_moves(self, px: int, py: int, team: Team) -> List[Tuple[int, int]]:
        moves = []
        for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            cx, cy = px + dx, py + dy
            screen_found = False
            while self._in_bounds(cx, cy):
                occ = self.grid.get((cx, cy))
                if not screen_found:
                    if occ is None:
                        moves.append((cx, cy))
                    else:
                        screen_found = True
                else:
                    if occ is not None:
                        if occ.team != team:
                            moves.append((cx, cy))
                        break
                cx += dx
                cy += dy
        return moves

    # 7. SOLDIER (兵 / 卒) - Queen Promotion at baseline
    def _get_soldier_moves(self, piece: Piece) -> List[Tuple[int, int]]:
        moves = []
        px, py = piece.x, piece.y

        if piece.team == Team.RED:
            # Moves up (Y decreases)
            forward = (px, py - 1)
            if self._can_occupy(forward[0], forward[1], piece.team):
                moves.append(forward)
            # Past river (Y <= 4), gains horizontal steps
            if py <= RIVER_ROW_BLACK_SIDE:
                for side in [(px - 1, py), (px + 1, py)]:
                    if self._can_occupy(side[0], side[1], piece.team):
                        moves.append(side)
        else:
            # Black moves down (Y increases)
            forward = (px, py + 1)
            if self._can_occupy(forward[0], forward[1], piece.team):
                moves.append(forward)
            # Past river (Y >= 5), gains horizontal steps
            if py >= RIVER_ROW_RED_SIDE:
                for side in [(px - 1, py), (px + 1, py)]:
                    if self._can_occupy(side[0], side[1], piece.team):
                        moves.append(side)

        return moves

    # 8. QUEEN (后) - Full Western Chess Queen
    def _get_queen_moves(self, px: int, py: int, team: Team) -> List[Tuple[int, int]]:
        moves = []
        directions = [
            (-1, 0), (1, 0), (0, -1), (0, 1),      # Orthogonal
            (-1, -1), (1, -1), (-1, 1), (1, 1)     # Diagonal
        ]
        for dx, dy in directions:
            cx, cy = px + dx, py + dy
            while self._in_bounds(cx, cy):
                occ = self.grid.get((cx, cy))
                if occ is None:
                    moves.append((cx, cy))
                else:
                    if occ.team != team:
                        moves.append((cx, cy))
                    break
                cx += dx
                cy += dy
        return moves

    def move_piece(self, piece_id: int, target_x: int, target_y: int) -> Tuple[bool, Optional[Piece], bool]:
        """
        Executes a move.
        Returns: (success: bool, captured_piece: Optional[Piece], is_flying_duel: bool)
        """
        piece = self.pieces.get(piece_id)
        if not piece or not piece.is_alive or piece.team != self.active_turn:
            return False, None, False

        valid_moves = self.get_valid_moves(piece)
        if (target_x, target_y) not in valid_moves:
            return False, None, False

        # Check if flying duel move
        is_flying_duel = False
        captured = self.grid.get((target_x, target_y))
        if piece.piece_type == PieceType.GENERAL and captured and captured.piece_type == PieceType.GENERAL:
            is_flying_duel = True

        # Perform move on grid
        del self.grid[(piece.x, piece.y)]
        piece.x = target_x
        piece.y = target_y

        if captured:
            captured.is_alive = False

        self.grid[(target_x, target_y)] = piece

        # Check Pawn / Soldier baseline Queen promotion (Section 4.1)
        if piece.piece_type == PieceType.SOLDIER:
            if (piece.team == Team.RED and piece.y == 0) or (piece.team == Team.BLACK and piece.y == BOARD_HEIGHT - 1):
                piece.promote_to_queen()

        # Switch turn
        self.active_turn = Team.BLACK if self.active_turn == Team.RED else Team.RED
        self.update_flying_general_status()

        return True, captured, is_flying_duel
