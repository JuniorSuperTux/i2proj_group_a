import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.game import Arena, Board, Kind, Match, Move, Piece, Side, Status, select_arena  # noqa: E402
from xianqi.game import rules  # noqa: E402
from xianqi.game.match import IllegalMove  # noqa: E402

EMPTY = "9/9/9/9/9/9/9/9/9/9 r"


def board_with(*placements, turn=Side.RED) -> Board:
    b = Board.from_fen(EMPTY)
    for x, y, ch in placements:
        b.set(x, y, Piece.from_fen(ch))
    b.turn = turn
    return b


class FenTests(unittest.TestCase):
    def test_roundtrip_initial(self):
        b = Board.initial()
        self.assertEqual(Board.from_fen(b.to_fen()).to_fen(), b.to_fen())
        self.assertEqual(b.get(4, 0), Piece(Kind.GENERAL, Side.RED))
        self.assertEqual(b.get(4, 9), Piece(Kind.GENERAL, Side.BLACK))
        self.assertEqual(b.get(1, 2), Piece(Kind.CANNON, Side.RED))
        self.assertEqual(b.get(0, 6), Piece(Kind.SOLDIER, Side.BLACK))
        self.assertEqual(len(list(b.pieces())), 32)

    def test_move_codec(self):
        m = Move(1, 2, 1, 9)
        self.assertEqual(Move.decode(m.encode()), m)
        for bad in ("", "123", "12345", "9000", "a1b2", None):
            with self.assertRaises(ValueError):
                Move.decode(bad)


class MovementTests(unittest.TestCase):
    def targets(self, b, x, y):
        return set(rules.piece_targets(b, x, y))

    def test_general_unbounded(self):
        b = board_with((0, 5, "K"), (8, 9, "k"))
        self.assertEqual(self.targets(b, 0, 5), {(1, 5), (0, 4), (0, 6)})

    def test_general_bounded_standard(self):
        b = board_with((0, 5, "K"), (4, 9, "k"))
        # Outside palace: no legal moves when unrestricted=False
        self.assertEqual(rules.piece_targets(b, 0, 5, unrestricted=False), [])

        # In palace: confined to columns 3..5, rows 0..2
        b2 = board_with((4, 1, "K"), (4, 9, "k"))
        # Targets include 4 palace neighbors plus flying general capture at (4, 9)
        self.assertEqual(set(rules.piece_targets(b2, 4, 1, unrestricted=False)),
                         {(3, 1), (5, 1), (4, 0), (4, 2), (4, 9)})

        # At palace corner (3, 0): cannot leave palace to (2, 0) or down
        b3 = board_with((3, 0, "K"), (8, 9, "k"))
        self.assertEqual(set(rules.piece_targets(b3, 3, 0, unrestricted=False)), {(4, 0), (3, 1)})

    def test_flying_general_capture(self):
        b = board_with((4, 0, "K"), (4, 9, "k"))
        self.assertIn((4, 9), self.targets(b, 4, 0))
        self.assertEqual(rules.flying_general_target(b, Side.RED), (4, 9))
        b.set(4, 5, Piece.from_fen("p"))
        self.assertNotIn((4, 9), self.targets(b, 4, 0))
        self.assertIsNone(rules.flying_general_target(b, Side.RED))

    def test_advisor_unbounded_diagonal(self):
        b = board_with((0, 5, "A"))
        self.assertEqual(self.targets(b, 0, 5), {(1, 6), (1, 4)})

    def test_advisor_bounded_standard(self):
        b = board_with((0, 5, "A"))
        # Outside palace: no legal moves
        self.assertEqual(rules.piece_targets(b, 0, 5, unrestricted=False), [])

        # In palace: strictly diagonal within 3..5, 0..2
        b2 = board_with((3, 0, "A"))
        self.assertEqual(set(rules.piece_targets(b2, 3, 0, unrestricted=False)), {(4, 1)})

        b3 = board_with((4, 1, "A"))
        self.assertEqual(set(rules.piece_targets(b3, 4, 1, unrestricted=False)),
                         {(3, 0), (5, 0), (3, 2), (5, 2)})

    def test_elephant_crosses_river_and_eye_block(self):
        b = board_with((2, 4, "B"))
        self.assertEqual(self.targets(b, 2, 4), {(0, 6), (4, 6), (0, 2), (4, 2)})
        b.set(3, 5, Piece.from_fen("p"))
        self.assertNotIn((4, 6), self.targets(b, 2, 4))

    def test_elephant_bounded_standard(self):
        b = board_with((2, 4, "B"))
        # In standard mode, cannot cross river (y=6 is blocked)
        self.assertEqual(set(rules.piece_targets(b, 2, 4, unrestricted=False)), {(0, 2), (4, 2)})

        # Eye block still enforced
        b.set(3, 3, Piece.from_fen("p"))
        self.assertEqual(set(rules.piece_targets(b, 2, 4, unrestricted=False)), {(0, 2)})

    def test_horse_leg_block(self):
        b = board_with((4, 4, "N"))
        self.assertEqual(len(self.targets(b, 4, 4)), 8)
        b.set(4, 5, Piece.from_fen("P"))
        t = self.targets(b, 4, 4)
        self.assertNotIn((3, 6), t)
        self.assertNotIn((5, 6), t)
        self.assertEqual(len(t), 6)

    def test_cannon_screen(self):
        b = board_with((1, 2, "C"), (1, 5, "P"), (1, 8, "n"))
        t = self.targets(b, 1, 2)
        self.assertIn((1, 3), t)
        self.assertIn((1, 4), t)
        self.assertNotIn((1, 5), t)          # cannot capture/land on screen
        self.assertNotIn((1, 6), t)          # cannot move past screen without capture
        self.assertIn((1, 8), t)             # capture over the screen

    def test_chariot_slide(self):
        b = board_with((0, 0, "R"), (0, 3, "p"), (2, 0, "P"))
        self.assertEqual(self.targets(b, 0, 0), {(0, 1), (0, 2), (0, 3), (1, 0)})

    def test_soldier_before_and_after_river(self):
        b = board_with((4, 3, "P"), (4, 6, "p"))
        self.assertEqual(self.targets(b, 4, 3), {(4, 4)})
        b2 = board_with((4, 5, "P"))
        self.assertEqual(self.targets(b2, 4, 5), {(4, 6), (3, 5), (5, 5)})
        b3 = board_with((4, 4, "p"))  # Black crossed into Red territory
        self.assertEqual(self.targets(b3, 4, 4), {(4, 3), (3, 4), (5, 4)})

    def test_queen_slides_eight_ways(self):
        b = board_with((4, 4, "Q"))
        self.assertEqual(len(self.targets(b, 4, 4)), 8 + 9 + 4 + 4 + 4 + 4)

    def test_promotion(self):
        m = Match(start_fen="4k4/2P6/9/9/9/9/9/9/9/4K4 r")
        rec = m.apply(Move(2, 8, 2, 9))
        self.assertTrue(rec.promoted)
        self.assertEqual(m.board.get(2, 9), Piece(Kind.QUEEN, Side.RED))


class MatchTests(unittest.TestCase):
    def test_turn_order_enforced(self):
        m = Match()
        with self.assertRaises(IllegalMove):
            m.apply(Move(0, 6, 0, 5))  # Black soldier on Red's turn
        m.apply(Move(0, 3, 0, 4))
        self.assertIs(m.turn, Side.BLACK)

    def test_general_capture_wins(self):
        m = Match(start_fen="4k4/9/9/9/9/9/9/9/9/4K4 r")
        rec = m.apply(Move(4, 0, 4, 9))
        self.assertTrue(rec.flying_general)
        self.assertIs(rec.arena, Arena.IMPERIAL_PALACE)
        self.assertIs(m.status, Status.RED_WIN)

    def test_replay_hash_deterministic(self):
        moves = ["1242", "7967", "7276", "1927"]
        a = Match.replay(moves)
        b = Match.replay(moves)
        self.assertEqual(a.state_hash(), b.state_hash())
        self.assertEqual(a.move_strings(), moves)

    def test_resign(self):
        m = Match()
        m.resign(Side.BLACK)
        self.assertIs(m.status, Status.RED_WIN)

    def test_strict_mode_filters_self_check(self):
        b = "4k4/9/9/9/9/9/9/9/4r4/3K5 r"
        loose = Match(start_fen=b)
        strict = Match(start_fen=b, strict=True)
        self.assertIn((4, 0), loose.targets(3, 0))
        self.assertNotIn((4, 0), strict.targets(3, 0))

    def test_failed_duel_removes_attacker(self):
        m = Match(start_fen="4k4/9/9/9/9/9/9/9/4p4/4R4 r")
        rec = m.apply(Move(4, 0, 4, 1), resolver=lambda a, d, ar: False)
        self.assertIsNone(rec.captured)
        self.assertIsNone(m.board.get(4, 0))
        self.assertIsNotNone(m.board.get(4, 1))

    def test_match_standard_movement_enforced(self):
        # Red elephant at (2, 4): can cross river in chaos, but illegal in standard
        b = "4k4/9/9/9/9/2B6/9/9/9/4K4 r"
        m_chaos = Match(start_fen=b, unrestricted=True)
        self.assertIn((4, 6), m_chaos.targets(2, 4))
        m_chaos.apply(Move(2, 4, 4, 6))

        m_std = Match(start_fen=b, unrestricted=False)
        self.assertNotIn((4, 6), m_std.targets(2, 4))
        with self.assertRaises(IllegalMove):
            m_std.apply(Move(2, 4, 4, 6))

        # Replay preserves unrestricted=False
        m_replay = Match.replay([], start_fen=b, unrestricted=False)
        self.assertFalse(m_replay.unrestricted)
        self.assertNotIn((4, 6), m_replay.targets(2, 4))


class SeaCastTests(unittest.TestCase):
    def test_drown_costs_turn_and_removes_piece(self):
        m = Match()
        rec = m.drown(1, 2)
        self.assertTrue(rec.drowned)
        self.assertIsNone(m.board.get(1, 2))
        self.assertIs(m.turn, Side.BLACK)
        self.assertEqual(rec.code, "D12")
        self.assertFalse(m.over)

    def test_only_own_piece_on_own_turn(self):
        m = Match()
        with self.assertRaises(IllegalMove):
            m.drown(1, 7)       # Black cannon on Red's turn
        with self.assertRaises(IllegalMove):
            m.drown(4, 4)       # empty square

    def test_drowning_general_loses(self):
        m = Match()
        m.drown(4, 0)
        self.assertIs(m.status, Status.BLACK_WIN)
        self.assertIn("cast off", m.end_reason)

    def test_codes_replay(self):
        codes = ["1242", "D79", "D03"]
        a = Match.replay(codes)
        self.assertEqual(a.move_strings(), codes)
        self.assertEqual(a.state_hash(), Match.replay(a.move_strings()).state_hash())
        for bad in ("D", "D9", "Dxx", "D99"):
            with self.assertRaises((IllegalMove, ValueError)):
                Match().apply_code(bad)


class DropSnapTests(unittest.TestCase):
    """CLAUDE.md 12.3 precise drag & drop."""

    def setUp(self):
        from xianqi.render import layout
        self.layout = layout

    def test_drop_back_on_origin_returns_even_with_adjacent_target(self):
        L = self.layout
        origin, targets = (4, 3), [(4, 4)]
        ox, oz = L.world_xz(*origin)
        self.assertEqual(L.snap_drop((ox + 0.1, oz - 0.1), targets, origin), (origin, True))
        # Slightly toward the target but still closer to home -> still returns.
        self.assertEqual(L.snap_drop((ox, oz - 0.3), targets, origin), (origin, True))

    def test_drop_near_target_moves(self):
        L = self.layout
        tx, tz = L.world_xz(4, 4)
        self.assertEqual(L.snap_drop((tx + 0.2, tz + 0.15), [(4, 4)], (4, 3)), ((4, 4), False))

    def test_drop_between_squares_snaps_nowhere(self):
        L = self.layout
        ax, az = L.world_xz(4, 4)
        self.assertEqual(L.snap_drop((ax + 0.5, az - 0.5), [(4, 4), (5, 5)], (2, 2)), (None, False))
        self.assertEqual(L.snap_drop(None, [(4, 4)], (4, 3)), (None, False))

    def test_board_boundary_includes_river(self):
        L = self.layout
        self.assertTrue(L.in_bounds(4.0, (L.RIVER_Z0 + L.RIVER_Z1) / 2))
        self.assertFalse(L.in_bounds(-2.0, -3.0))


class ArenaTests(unittest.TestCase):
    def test_matrix(self):
        self.assertIs(select_arena(4, 1), Arena.IMPERIAL_PALACE)
        self.assertIs(select_arena(3, 9), Arena.IMPERIAL_PALACE)
        self.assertIs(select_arena(0, 3), Arena.RIVERSIDE)
        self.assertIs(select_arena(4, 6), Arena.RIVERSIDE)
        self.assertIs(select_arena(0, 0), Arena.BATTLE_SCARRED_LAND)
        self.assertIs(select_arena(8, 8), Arena.BATTLE_SCARRED_LAND)


if __name__ == "__main__":
    unittest.main()
