"""
Board Phase screen – wraps BoardState + BoardRenderer + ShatterDebrisSystem
with support for both Solo Debug and Networked 2P matches.
"""

from typing import Optional
import pyray as pr
from src.ui import ScreenState
from src.board.board_state import BoardState
from src.board.debris_system import ShatterDebrisSystem
from src.board.board_renderer import BoardRenderer
from src.board.constants import Team
from src.network.net_manager import NetworkManager
from src.network.protocol import BoardEventPacket, BOARD_EVENT_MOVE


class BoardPhase:
    """
    Owns the full board-phase lifecycle:
      • update(dt) – physics, network sync, input, board logic
      • draw(sw, sh) – delegates to BoardRenderer
    """

    def __init__(self, net_manager: Optional[NetworkManager] = None, font: Optional[pr.Font] = None):
        self.net_manager   = net_manager
        self.is_solo_debug = (net_manager is None)
        self.my_team       = (Team.RED if (net_manager and net_manager.is_host) else (Team.BLACK if net_manager else None))

        self.board_state   = BoardState()
        self.debris_system = ShatterDebrisSystem()
        self.renderer      = BoardRenderer(self.board_state, self.debris_system, font)
        self.time          = 0.0

    def update(self, dt: float) -> Optional[ScreenState]:
        self.time += dt

        # 1. Update debris physics
        self.debris_system.update(dt)

        # 2. Network synchronization if connected
        if self.net_manager:
            self.net_manager.update()
            # Process incoming remote board moves
            while self.net_manager.incoming_board_events:
                evt = self.net_manager.incoming_board_events.pop(0)
                if evt.event_id == BOARD_EVENT_MOVE:
                    fx, fy = evt.from_pos
                    tx, ty = evt.to_pos
                    piece_to_move = self.board_state.get_piece_at(fx, fy)
                    if piece_to_move:
                        success, captured, is_duel = self.board_state.move_piece(piece_to_move.id, tx, ty)
                        if success and captured:
                            team_col = (1.0, 0.16, 0.29) if captured.team == Team.RED else (0.0, 0.9, 1.0)
                            self.debris_system.spawn_shatter_at(tx, ty, (0.0, 0.0, 0.0), team_col)

        # 3. Solo Debug Reset shortcut [R]
        if self.is_solo_debug and pr.is_key_pressed(pr.KEY_R):
            self.board_state.reset_standard_board()
            self.debris_system.chunks.clear()

        # 4. Local mouse input handling
        allowed_team = None if self.is_solo_debug else self.my_team
        move = self.renderer.update_input(allowed_team=allowed_team)

        if move:
            piece_id, tx, ty = move
            piece = self.board_state.pieces.get(piece_id)
            if piece:
                fx, fy = piece.x, piece.y
                success, captured, is_flying_duel = self.board_state.move_piece(piece_id, tx, ty)

                if success:
                    # Send board move packet across network
                    if self.net_manager:
                        pkt = BoardEventPacket(
                            event_id=BOARD_EVENT_MOVE,
                            from_pos=(fx, fy),
                            to_pos=(tx, ty),
                            piece_id=piece_id
                        )
                        self.net_manager.send_board_event(pkt)

                    if captured:
                        dx = tx - fx
                        dy = ty - fy
                        length = max(1, (dx**2 + dy**2) ** 0.5)
                        impact = (dx / length * 3.0, 0.0, dy / length * 3.0)
                        team_col = (1.0, 0.16, 0.29) if captured.team == Team.RED else (0.0, 0.9, 1.0)
                        self.debris_system.spawn_shatter_at(tx, ty, impact, team_col)

                    if is_flying_duel:
                        # Flying Duel triggered! (Will transition to combat arena in Phase 2)
                        pass

        # 5. Return to menu on [ESC]
        if pr.is_key_pressed(pr.KEY_ESCAPE):
            if self.net_manager:
                self.net_manager.close()
                self.net_manager = None
            return ScreenState.FRONT_PAGE

        return None

    def draw(self, sw: int, sh: int) -> None:
        pr.clear_background(pr.Color(4, 4, 6, 255))
        self.renderer.render(self.time, sw, sh, is_solo_debug=self.is_solo_debug)
