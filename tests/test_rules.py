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
        # Chaos (unrestricted=True): Soldier promotes to Queen (Dragon) on enemy baseline
        m = Match(start_fen="4k4/2P6/9/9/9/9/9/9/9/4K4 r")
        rec = m.apply(Move(2, 8, 2, 9))
        self.assertTrue(rec.promoted)
        self.assertEqual(m.board.get(2, 9), Piece(Kind.QUEEN, Side.RED))

    def test_no_promotion_in_standard_xiangqi(self):
        # Standard Xiangqi (unrestricted=False): Soldiers do not promote on enemy baseline
        red_fen = "4k4/2P6/9/9/9/9/9/9/9/4K4 r"
        m_std = Match(start_fen=red_fen, unrestricted=False)
        rec = m_std.apply(Move(2, 8, 2, 9))
        self.assertFalse(rec.promoted)
        self.assertEqual(m_std.board.get(2, 9), Piece(Kind.SOLDIER, Side.RED))
        self.assertFalse(rules.promotes(Piece(Kind.SOLDIER, Side.RED), 9, unrestricted=False))
        # Soldier on enemy baseline can still move sideways along the baseline, not off-board
        self.assertEqual(set(rules.piece_targets(m_std.board, 2, 9, unrestricted=False)), {(1, 9), (3, 9)})

        # Black soldier reaching rank 0 also stays a Soldier in standard mode
        black_fen = "4k4/9/9/9/9/9/9/9/2p6/4K4 b"
        m_blk = Match(start_fen=black_fen, unrestricted=False)
        rec_b = m_blk.apply(Move(2, 1, 2, 0))
        self.assertFalse(rec_b.promoted)
        self.assertEqual(m_blk.board.get(2, 0), Piece(Kind.SOLDIER, Side.BLACK))

        # Replay preserves non-promotion in standard mode
        m_rep = Match.replay(["2829"], start_fen=red_fen, unrestricted=False)
        self.assertEqual(m_rep.board.get(2, 9), Piece(Kind.SOLDIER, Side.RED))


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

    def test_drown_disabled_in_standard_xiangqi(self):
        m = Match(unrestricted=False)
        self.assertFalse(m.can_drown(1, 2))
        self.assertFalse(m.can_drown(4, 0))
        with self.assertRaises(IllegalMove):
            m.drown(1, 2)
        with self.assertRaises(IllegalMove):
            m.apply_code("D12")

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


class LobbyLayoutTests(unittest.TestCase):
    def test_page_columns_stay_within_narrow_windows(self):
        from xianqi.ui.widgets import page_columns
        for w, sc in ((1600, 1.0), (900, 0.65), (640, 0.6), (500, 0.6), (400, 0.6)):
            left, right, lw, rw = page_columns(w, sc)
            self.assertGreaterEqual(left, 16.0 - 1e-6)
            self.assertLessEqual(left + lw, right)
            self.assertLessEqual(right + rw, w - 16.0 + 1e-6)

    def test_join_lobby_meta_wraps_without_overflow(self):
        from unittest import mock
        from xianqi.scenes import join_lobby
        from xianqi.ui import widgets

        # Emulate PressStart2P snapping sizes in [6.4, 9.6] to 8 px (~9 px/char at spacing=1)
        def fake_measure(font, text, size, spacing=1.0):
            px = 8.0 if 6.4 <= size <= 9.6 else max(6.0, round(size))
            return widgets._TextSize(len(text) * (px + spacing), px)

        segs = ["192.168.100.123:47800", "LAVA", "STANDARD", "YOU PLAY: BLACK"]
        with mock.patch.object(widgets, "measure", side_effect=fake_measure), \
             mock.patch.object(join_lobby, "measure", side_effect=fake_measure):
            for lw in (540.0, 432.0, 349.0, 324.0, 240.0):
                lines, sz = join_lobby._pack_meta(None, segs, 9.0, lw)
                self.assertGreaterEqual(len(lines), 1)
                for ln in lines:
                    self.assertLessEqual(fake_measure(None, ln, sz, 1.0).x, lw)

    def test_text_input_mid_text_cursor_editing(self):
        from xianqi.ui.widgets import TextInput

        ti = TextInput("Address", "192.168.1.20", max_len=24)
        self.assertEqual(ti.cursor, len("192.168.1.20"))
        ti.move_cursor(-3)  # before ".20" -> index 9
        self.assertEqual(ti.cursor, 9)
        ti.backspace()      # deletes "1" -> "192.168..20"
        self.assertEqual(ti.value, "192.168..20")
        self.assertEqual(ti.cursor, 8)
        ti.insert_text("50")
        self.assertEqual(ti.value, "192.168.50.20")
        self.assertEqual(ti.cursor, 10)
        ti.delete_forward()  # deletes "."
        self.assertEqual(ti.value, "192.168.5020")
        ti.insert_text(".")
        self.assertEqual(ti.value, "192.168.50.20")
        ti.move_cursor(-100)
        self.assertEqual(ti.cursor, 0)
        ti.backspace()
        self.assertEqual(ti.value, "192.168.50.20")

    def test_menu_bgm_advances_to_different_track_on_finish(self):
        from unittest import mock
        from xianqi import music as M

        b = M.Bgm()
        b.ready = True
        fake_streams = {"menu": object(), "menu2": object(), "menu3": object()}
        b.streams = dict(fake_streams)
        b.groups = {"menu": ["menu", "menu2", "menu3"], "combat": []}
        b.level = {k: 0.0 for k in fake_streams}
        b.playing = {k: False for k in fake_streams}

        with mock.patch.object(M.pr, "play_music_stream"), \
             mock.patch.object(M.pr, "stop_music_stream"), \
             mock.patch.object(M.pr, "set_music_volume"), \
             mock.patch.object(M.pr, "update_music_stream"), \
             mock.patch.object(M.pr, "seek_music_stream"), \
             mock.patch.object(M.pr, "get_music_time_length", return_value=120.0), \
             mock.patch.object(M.pr, "get_music_time_played", return_value=10.0), \
             mock.patch.object(M.pr, "is_music_stream_playing", return_value=True):
            b.play("menu")
            first = b.target
            self.assertIn(first, ("menu", "menu2", "menu3"))
            b.update(0.05)
            self.assertEqual(b.target, first)

        # Simulate current menu track reaching the end -> must switch to a DIFFERENT menu track
        with mock.patch.object(M.pr, "play_music_stream"), \
             mock.patch.object(M.pr, "stop_music_stream"), \
             mock.patch.object(M.pr, "set_music_volume"), \
             mock.patch.object(M.pr, "update_music_stream"), \
             mock.patch.object(M.pr, "seek_music_stream"), \
             mock.patch.object(M.pr, "get_music_time_length", return_value=120.0), \
             mock.patch.object(M.pr, "get_music_time_played", return_value=119.95), \
             mock.patch.object(M.pr, "is_music_stream_playing", return_value=False):
            b.update(0.05)
            self.assertIn(b.target, ("menu", "menu2", "menu3"))
            self.assertNotEqual(b.target, first)


if __name__ == "__main__":
    unittest.main()
