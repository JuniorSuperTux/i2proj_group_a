"""Unit & integration tests for Host/Join lobby timers, board clock ticking rules,
network clock sync, off-center board framing, and 3D battlefield clock helpers."""

from __future__ import annotations

import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyray as rl

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from xianqi import config
from xianqi.game import Move, Side, Status
from xianqi.net import ClientLink, ClientSession, HostLink, HostSession, LobbyBeacon, LobbyBrowser
from xianqi.net import protocol as P
from xianqi.render import layout
from xianqi.render.board_clock import (
    CLOCK_SIDE_OFFSET,
    BOARD_SHIFT_WHEN_TIMED,
    board_target_x,
    clock_anchor_xz,
    clock_urgency,
    format_clock_digits,
)
from xianqi.render.environment import Env
from xianqi.net.link import LocalLink

PORT = 47940


def _pump(*endpoints, until=lambda: False, timeout=2.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        for ep in endpoints:
            ep.poll()
        if until():
            return True
        time.sleep(0.002)
    return until()


class _DummyApp:
    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.default_side = Side.RED
        self.default_piece_style = "text"
        self.unrestricted_movement = True
        self.time = 0.0
        self.cinematic_mood = None
        self.cinematic_letterbox = 0.0
        self.quality_preset = None
        self.scenes = SimpleNamespace(transitioning=False)
        self.profile = SimpleNamespace(name="Tester", last_address="")
        self.assets = SimpleNamespace(
            ready=False,
            piece_style="text",
            set_piece_style=lambda s: None,
            set_calm_rects=lambda r: None,
            ui_icon_tex={},
        )
        self.font = None

    def reset_env_to_default(self) -> None:
        pass

    def reset_piece_style_to_default(self) -> None:
        pass

    def set_env(self, env: Env) -> None:
        self.env = env


class ClockProtocolAndDiscoveryTests(unittest.TestCase):
    def test_timer_options_validation_and_labels(self) -> None:
        self.assertEqual(P.TIMER_OPTIONS, (0, 3, 5, 10, 15, 20))
        for m in P.TIMER_OPTIONS:
            self.assertEqual(P.clean_timer_minutes(m), m)
            self.assertEqual(P.clean_timer_minutes(str(m)), m)
        for bad in (-5, 1, 2, 7, 30, True, "abc", None):
            self.assertEqual(P.clean_timer_minutes(bad), 0)
        self.assertEqual(P.format_timer_label(0), "DISABLED")
        self.assertEqual(P.format_timer_label(3), "3 MIN")
        self.assertEqual(P.format_timer_label(20), "20 MIN")

    def test_start_and_welcome_carry_timer_minutes(self) -> None:
        st = P.start("x", [], env="sky", timer_minutes=15)
        self.assertEqual(st["timer_minutes"], 15)
        self.assertEqual(P.start("x", [], timer_minutes=99)["timer_minutes"], 0)

        w = P.welcome(1, "Host", env="lava", timer_minutes=10)
        self.assertEqual(w["timer_minutes"], 10)
        w_legacy = P.welcome(1, "Host")
        self.assertNotIn("timer_minutes", w_legacy)

        mv = P.move("1242", 0, "h", clock=(299.456, 300.0))
        self.assertEqual(mv["clock"], [299.46, 300.0])

        to = P.timeout(0, 0.0, 142.3)
        self.assertEqual(P.decode(P.encode(to)), to)

    def test_discovery_beacon_and_browser_carry_timer_minutes(self) -> None:
        beacon = LobbyBeacon("TimedHost", 47800, timer_minutes=10)
        try:
            browser = LobbyBrowser.__new__(LobbyBrowser)
            browser.lobbies = {}
            browser._ingest(beacon.payload(), "192.168.1.9", 10.0)
            info = next(iter(browser.lobbies.values()))
            self.assertEqual(info.timer_minutes, 10)

            # Malformed timer_minutes falls back safely to 0
            bad_payload = (
                f'{{"g":"{P.GAME_ID}","v":{P.PROTOCOL_VERSION},"id":"bad1","name":"Bad",'
                f'"port":47800,"players":1,"state":"open","timer_minutes":"nope"}}'
            ).encode("utf-8")
            browser._ingest(bad_payload, "192.168.1.10", 10.0)
            self.assertEqual(browser.lobbies["bad1"].timer_minutes, 0)
        finally:
            beacon.close()


class ClockNetSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.host = HostSession("HostClock", port=PORT)
        self.host.timer_minutes = 3
        self.client = ClientSession("GuestClock", "127.0.0.1", self.host.port)

    def tearDown(self) -> None:
        self.client.close()
        self.host.close()

    def test_host_client_timer_welcome_sync_and_timeout(self) -> None:
        self.assertTrue(_pump(self.host, self.client,
                              until=lambda: self.client.state == "joined" and self.host.has_guest))
        self.assertEqual(self.client.timer_minutes, 3)

        names = {Side.RED: "HostClock", Side.BLACK: "GuestClock"}
        hlink = HostLink(self.host, None, names, "lava", timer_minutes=3)

        start = []

        def got_start():
            for ev in self.client.poll():
                if ev.kind == "message" and ev.msg["t"] == P.T.START:
                    start.append(ev.msg)
            return bool(start)

        self.assertTrue(_pump(self.host, until=got_start))
        self.assertEqual(start[0]["timer_minutes"], 3)
        clink = ClientLink(self.client, names, start[0]["start_fen"], start[0]["moves"],
                           start[0]["env"], timer_minutes=start[0]["timer_minutes"])
        self.assertTrue(clink.clock_enabled)
        self.assertEqual(clink.clock_remaining[Side.RED], 180.0)
        self.assertEqual(clink.clock_remaining[Side.BLACK], 180.0)

        # Host ticks Red's clock for 5 seconds and makes a move; client gets exact synced time
        hlink.tick_clock(5.0, board_active=True)
        self.assertAlmostEqual(hlink.clock_remaining[Side.RED], 175.0, places=2)
        self.assertAlmostEqual(hlink.clock_remaining[Side.BLACK], 180.0, places=2)
        self.assertIsNotNone(hlink.submit_move(Move(1, 2, 4, 2)))
        self.assertTrue(_pump(hlink, clink, until=lambda: clink.match.ply == 1))
        self.assertAlmostEqual(clink.clock_remaining[Side.RED], 175.0, places=2)
        self.assertAlmostEqual(clink.clock_remaining[Side.BLACK], 180.0, places=2)

        # Host runs Black out of time -> authoritative timeout arrives on client
        hlink.clock_remaining[Side.BLACK] = 0.2
        loser = hlink.tick_clock(0.5, board_active=True)
        self.assertIs(loser, Side.BLACK)
        self.assertIs(hlink.match.status, Status.RED_WIN)
        self.assertTrue(_pump(hlink, clink, until=lambda: clink.match.over))
        self.assertIs(clink.match.status, Status.RED_WIN)
        self.assertEqual(clink.clock_remaining[Side.BLACK], 0.0)
        self.assertIn("time", clink.match.end_reason.lower())

        # Rematch resets clocks cleanly on both machines
        clink.request_rematch()
        _pump(hlink, clink, until=lambda: hlink.rematch_offered_by_peer)
        hlink.request_rematch()
        self.assertTrue(_pump(hlink, clink, until=lambda: not clink.match.over and clink.clock_remaining[Side.BLACK] == 180.0))
        self.assertEqual(hlink.clock_remaining[Side.RED], 180.0)
        self.assertEqual(clink.clock_remaining[Side.RED], 180.0)


class BoardClockRulesAndFramingTests(unittest.TestCase):
    def test_clock_only_ticks_on_active_turn_and_pauses_during_animations(self) -> None:
        from xianqi.scenes.game import GameScene

        app = _DummyApp(Env.SEA)
        link = LocalLink(env=Env.SEA, timer_minutes=5)
        with patch.object(rl, "get_screen_width", return_value=1600), \
             patch.object(rl, "get_screen_height", return_value=900):
            gs = GameScene(app, link)
        gs.view.sync(link.match.board)

        # 1) During round intro animation -> paused
        gs._start_round_intro()
        self.assertFalse(gs._clock_running())
        link.tick_clock(2.0, gs._clock_running())
        self.assertEqual(link.clock_remaining[Side.RED], 300.0)

        # 2) Round intro done, board idle, Red's turn -> Red counts down, Black does NOT
        gs._round_intro = None
        self.assertTrue(gs._clock_running())
        link.tick_clock(2.5, gs._clock_running())
        self.assertAlmostEqual(link.clock_remaining[Side.RED], 297.5, places=3)
        self.assertEqual(link.clock_remaining[Side.BLACK], 300.0)

        # 3) Piece move animation running (`view.busy`) -> paused for BOTH sides
        rec = link.submit_move(Move(0, 3, 0, 4))
        self.assertIsNotNone(rec)
        gs.view.play(rec)
        gs.view.update(0.05)  # kicks off move animation
        self.assertTrue(gs.view.busy)
        self.assertFalse(gs._clock_running())
        link.tick_clock(3.0, gs._clock_running())
        self.assertAlmostEqual(link.clock_remaining[Side.RED], 297.5, places=3)
        self.assertEqual(link.clock_remaining[Side.BLACK], 300.0)

        # 4) Once animation completes -> Black's turn counts down, Red stays frozen
        for _ in range(40):
            gs.view.update(0.05)
        self.assertFalse(gs.view.busy)
        self.assertTrue(gs._clock_running())
        link.tick_clock(4.0, gs._clock_running())
        self.assertAlmostEqual(link.clock_remaining[Side.RED], 297.5, places=3)
        self.assertAlmostEqual(link.clock_remaining[Side.BLACK], 296.0, places=3)

        # 5) During 3D Arena Duel (_suspended or _duel_intro) -> paused
        gs._suspended = True
        self.assertFalse(gs._clock_running())
        gs._suspended = False
        gs._duel_intro = {"t": 0.1}
        self.assertFalse(gs._clock_running())

    def test_off_center_framing_and_left_side_anchor(self) -> None:
        # Disabled timer keeps exact center
        self.assertEqual(board_target_x(Side.RED, False), layout.CENTER_X)
        self.assertEqual(board_target_x(Side.BLACK, False), layout.CENTER_X)

        # Enabled timer nudges camera target left (board moves slightly right) & anchors clock on left flank
        self.assertAlmostEqual(board_target_x(Side.RED, True), layout.CENTER_X - BOARD_SHIFT_WHEN_TIMED)
        self.assertAlmostEqual(board_target_x(Side.BLACK, True), layout.CENTER_X + BOARD_SHIFT_WHEN_TIMED)

        rx, rz = clock_anchor_xz(Side.RED)
        self.assertLess(rx, layout.BOUNDS[0])  # strictly to Red's left of the plateau
        self.assertAlmostEqual(rx, layout.CENTER_X - CLOCK_SIDE_OFFSET)
        self.assertEqual(rz, layout.CENTER_Z)

        bx, bz = clock_anchor_xz(Side.BLACK)
        self.assertGreater(bx, layout.BOUNDS[1])  # strictly to Black's left of the plateau
        self.assertAlmostEqual(bx, layout.CENTER_X + CLOCK_SIDE_OFFSET)
        self.assertEqual(bz, layout.CENTER_Z)

    def test_digital_formatting_and_urgency_tiers(self) -> None:
        self.assertEqual(format_clock_digits(300.0), ((0.0, 5.0, 0.0, 0.0), 1))
        self.assertEqual(format_clock_digits(1200.0), ((2.0, 0.0, 0.0, 0.0), 1))
        self.assertEqual(format_clock_digits(59.4), ((0.0, 1.0, 0.0, 0.0), 1))
        self.assertEqual(format_clock_digits(59.0), ((0.0, 0.0, 5.0, 9.0), 1))
        self.assertEqual(format_clock_digits(8.6), ((-1.0, 0.0, 8.0, 6.0), 2))
        self.assertEqual(format_clock_digits(0.0), ((0.0, 0.0, 0.0, 0.0), 1))

        self.assertEqual(clock_urgency(120.0, True), 0)
        self.assertEqual(clock_urgency(25.0, True), 1)
        self.assertEqual(clock_urgency(25.0, False), 0)
        self.assertEqual(clock_urgency(7.5, True), 2)
        self.assertEqual(clock_urgency(0.0, False), 3)

    def test_host_lobby_cycles_all_timer_options(self) -> None:
        from xianqi.scenes.host_lobby import HostLobbyScene

        app = _DummyApp(Env.SEA)
        hl = HostLobbyScene(app)
        seen = [hl.timer_minutes]
        for _ in range(len(P.TIMER_OPTIONS)):
            hl._cycle_timer(1)
            seen.append(hl.timer_minutes)
        self.assertEqual(tuple(seen[:-1]), P.TIMER_OPTIONS)
        self.assertEqual(seen[-1], 0)


if __name__ == "__main__":
    unittest.main()
