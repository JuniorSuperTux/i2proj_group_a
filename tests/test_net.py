"""Loopback integration tests for ENet sessions, match links and LAN discovery."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.game import Move, Side, Status  # noqa: E402
from xianqi.net import ClientLink, ClientSession, HostLink, HostSession, LobbyBeacon, LobbyBrowser  # noqa: E402
from xianqi.net import protocol as P  # noqa: E402

PORT = 47900


def pump(*endpoints, until=lambda: False, timeout=2.0, sink=None):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        for ep in endpoints:
            evs = ep.poll()
            if sink is not None:
                sink.setdefault(id(ep), []).extend(evs)
        if until():
            return True
        time.sleep(0.002)
    return until()


class ProtocolTests(unittest.TestCase):
    def test_roundtrip(self):
        msg = P.move("1242", 0, "abc")
        self.assertEqual(P.decode(P.encode(msg)), msg)

    def test_rejects_garbage(self):
        for bad in (b"\xff\xfe", b"[1,2]", b"{}", b'{"t": 5}'):
            with self.assertRaises(P.ProtocolError):
                P.decode(bad)

    def test_square_validation(self):
        self.assertEqual(P.square_or_none([3, 4]), (3, 4))
        for bad in ([9, 0], [0, 10], [True, 1], "ab", None, [1]):
            self.assertIsNone(P.square_or_none(bad))

    def test_start_carries_battlefield(self):
        self.assertEqual(P.start("x", [], "lava")["env"], "lava")
        self.assertEqual(P.start("x", [], "bogus")["env"], "sea")

    def test_start_carries_unrestricted_setting(self):
        self.assertTrue(P.start("x", [], unrestricted=True)["unrestricted"])
        self.assertFalse(P.start("x", [], unrestricted=False)["unrestricted"])

    def test_start_carries_side(self):
        self.assertEqual(P.start("x", [], guest_side=0)["side"], 0)
        self.assertEqual(P.start("x", [], guest_side=1)["side"], 1)

    def test_clean_name(self):
        self.assertEqual(P.clean_name("  Bob\x00 "), "Bob")
        self.assertEqual(P.clean_name(""), "Player")
        self.assertEqual(len(P.clean_name("x" * 99)), P.MAX_NAME_LEN)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.host = HostSession("Hosty", port=PORT)
        self.client = ClientSession("Clienty", "127.0.0.1", self.host.port)

    def tearDown(self):
        self.client.close()
        self.host.close()

    def handshake(self):
        self.assertTrue(pump(self.host, self.client, until=lambda: self.client.state == "joined" and self.host.has_guest))
        self.assertEqual(self.host.guest_name, "Clienty")
        self.assertEqual(self.client.host_name, "Hosty")

    def test_full_match_flow(self):
        self.handshake()
        names = {Side.RED: "Hosty", Side.BLACK: "Clienty"}
        hlink = HostLink(self.host, None, names, "sky")

        # Client lobby waits for START, then builds its link.
        start = []

        def got_start():
            for ev in self.client.poll():
                if ev.kind == "message" and ev.msg["t"] == P.T.START:
                    start.append(ev.msg)
            return bool(start)

        self.assertTrue(pump(self.host, until=got_start))
        clink = ClientLink(self.client, names, start[0]["start_fen"], start[0]["moves"], start[0]["env"])
        self.assertEqual(clink.env.value, "sky")

        # Red (host) moves: cannon to centre.
        self.assertIsNotNone(hlink.submit_move(Move(1, 2, 4, 2)))
        self.assertFalse(hlink.can_move(Side.RED))
        evs = []
        pump(hlink, clink, until=lambda: clink.match.ply == 1)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())

        # Black (client) predicted move: horse.
        self.assertIsNotNone(clink.submit_move(Move(7, 9, 6, 7)))
        self.assertEqual(clink.match.ply, 2)  # applied optimistically
        pump(hlink, clink, until=lambda: hlink.match.ply == 2 and not clink._pending)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())

        # Red casts a soldier into the sea; Black replies by casting one too (predicted).
        self.assertIsNotNone(hlink.submit_drown((0, 3)))
        pump(hlink, clink, until=lambda: clink.match.ply == 3)
        self.assertIsNotNone(clink.submit_drown((0, 6)))
        pump(hlink, clink, until=lambda: hlink.match.ply == 4 and not clink._pending)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())
        self.assertTrue(hlink.match.history[-1].drowned)

        # A rogue out-of-turn request is rejected and the client resyncs.
        self.client.send(P.move_req("2625", 4))
        events = []
        pump(hlink, until=lambda: False, timeout=0.2)
        pump(clink, until=lambda: any(e.kind == "resync" for e in events) or bool(events.extend(clink.poll())), timeout=1.0)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())

        # Hover presence travels on the unreliable channel.
        clink.send_hover((6, 7), (4, 4))
        got = []
        pump(clink, until=lambda: bool(got.extend(e for e in hlink.poll() if e.kind == "hover")) or bool(got), timeout=1.0)
        self.assertEqual(got[0].data["sel"], (6, 7))

        # Client resigns -> host sees Red win.
        clink.resign(Side.BLACK)
        pump(clink, until=lambda: hlink.poll() is not None and hlink.match.over, timeout=1.0)
        self.assertIs(hlink.match.status, Status.RED_WIN)

        # Rematch handshake: client asks, host accepts -> fresh board on both.
        clink.request_rematch()
        pump(clink, until=lambda: hlink.poll() is not None and hlink.rematch_offered_by_peer, timeout=1.0)
        hlink.request_rematch()
        pump(hlink, clink, until=lambda: clink.match.ply == 0 and not clink.match.over, timeout=1.0)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())

    def test_disconnect_detected(self):
        self.handshake()
        hlink = HostLink(self.host, None, {Side.RED: "a", Side.BLACK: "b"})
        self.client.close()
        evs = []
        pump(until=lambda: bool(evs.extend(hlink.poll())) or any(e.kind == "peer_left" for e in evs), timeout=2.0)
        self.assertTrue(any(e.kind == "peer_left" for e in evs))

    def test_host_commands_black_guest_commands_red(self):
        # Configure host to play Black
        self.host.host_side = 1  # Black
        self.handshake()
        self.assertEqual(self.client.side, 0)  # Guest assigned Red

        names = {Side.BLACK: "Hosty", Side.RED: "Clienty"}
        hlink = HostLink(self.host, None, names, "sea", host_side=Side.BLACK)
        self.assertFalse(hlink.can_move(Side.BLACK))  # Red's turn, host is Black

        start = []

        def got_start():
            for ev in self.client.poll():
                if ev.kind == "message" and ev.msg["t"] == P.T.START:
                    start.append(ev.msg)
            return bool(start)

        self.assertTrue(pump(self.host, until=got_start))
        guest_side = Side(int(start[0].get("side", 0)))
        self.assertIs(guest_side, Side.RED)

        clink = ClientLink(self.client, names, start[0]["start_fen"], start[0]["moves"],
                           start[0]["env"], local_side=guest_side)
        self.assertTrue(clink.can_move(Side.RED))  # Red moves first!

        # Guest (Red) plays move (0, 3) to (0, 4)
        rec = clink.submit_move(Move(0, 3, 0, 4))
        self.assertIsNotNone(rec)
        pump(hlink, clink, until=lambda: hlink.match.ply == 1 and not clink._pending)
        self.assertEqual(hlink.match.ply, 1)
        self.assertEqual(clink.match.state_hash(), hlink.match.state_hash())

        # Now host (Black) can move
        self.assertTrue(hlink.can_move(Side.BLACK))

    def test_second_client_rejected(self):
        self.handshake()
        other = ClientSession("Late", "127.0.0.1", self.host.port)
        try:
            pump(self.host, self.client, other, until=lambda: other.state == "failed", timeout=3.0)
            self.assertEqual(other.state, "failed")
            self.assertIn("full", other.error)
        finally:
            other.close()

    def test_resume_replaces_stale_live_peer_while_rejecting_strangers(self):
        self.handshake()
        names = {Side.RED: "Hosty", Side.BLACK: "Clienty"}
        hlink = HostLink(self.host, None, names, "sea")
        start = []

        def got_start():
            for ev in self.client.poll():
                if ev.kind == "message" and ev.msg["t"] == P.T.START:
                    start.append(ev.msg)
            return bool(start)

        self.assertTrue(pump(self.host, until=got_start))
        token = start[0]["token"]
        self.assertTrue(token)
        self.assertEqual(self.host.resume_token, token)

        # Start a duel so HostLink accepts mid-duel resume even while old socket hasn't timed out.
        hlink.submit_move(Move(1, 2, 1, 9))
        self.assertIsNotNone(hlink.duel)

        # Stranger with wrong token is rejected with "lobby full" while original peer is still connected.
        stranger = ClientSession("Stranger", "127.0.0.1", self.host.port, resume="wrong-token")
        try:
            self.assertTrue(pump(hlink, self.client, stranger, until=lambda: stranger.state == "failed", timeout=3.0))
            self.assertIn("full", stranger.error)
            self.assertTrue(self.host.connected)
        finally:
            stranger.close()

        # Legitimate guest re-dials with the resume token BEFORE ENet times out the old peer.
        resumed = ClientSession("Clienty", "127.0.0.1", self.host.port, resume=token)
        try:
            got = []

            def both_ready():
                evs = resumed.poll()
                got.extend(evs)
                hlink.poll()
                return resumed.state == "joined" and hlink.duel_reconnected

            self.assertTrue(pump(until=both_ready, timeout=3.0))
            self.assertTrue(any(e.kind == "connect" and e.msg.get("resumed") for e in got))
            self.assertTrue(any(e.kind == "message" and e.msg.get("t") == P.T.DUEL_START for e in got))
        finally:
            resumed.close()
            hlink.close()


class DiscoveryTests(unittest.TestCase):
    def test_beacon_seen_on_loopback(self):
        port = 47901
        browser = LobbyBrowser(discovery_port=port)
        beacon = LobbyBeacon("Lan Party", game_port=47800, discovery_port=port)
        try:
            self.assertEqual(browser.error, "")
            found = []
            t0 = time.monotonic()
            while time.monotonic() - t0 < 2.0 and not found:
                beacon.update(force=True)
                time.sleep(0.05)
                found = browser.poll()
            self.assertTrue(found)
            self.assertEqual(found[0].name, "Lan Party")
            self.assertEqual(found[0].port, 47800)
            self.assertTrue(found[0].joinable)
            self.assertTrue(found[0].unrestricted)
            beacon.close()
            time.sleep(0.05)
            self.assertEqual(browser.poll(), [])

            # Test standard movement setting broadcast
            beacon_std = LobbyBeacon("Classic Game", game_port=47801, discovery_port=port, unrestricted=False,
                                     host_side=1, piece_style="icon")
            beacon_std.update(force=True)
            time.sleep(0.05)
            found_std = browser.poll()
            self.assertTrue(found_std)
            self.assertFalse(found_std[0].unrestricted)
            self.assertEqual(found_std[0].host_side, 1)
            self.assertEqual(found_std[0].piece_style, "icon")
            beacon_std.close()
        finally:
            browser.close()


class PieceStyleTests(unittest.TestCase):
    def test_protocol_piece_style_clean_and_payloads(self):
        self.assertEqual(P.clean_piece_style("icon"), "icon")
        self.assertEqual(P.clean_piece_style("ICON"), "icon")
        self.assertEqual(P.clean_piece_style("text"), "text")
        self.assertEqual(P.clean_piece_style("bogus"), "text")
        self.assertEqual(P.welcome(1, "Host", piece_style="icon")["piece_style"], "icon")
        self.assertEqual(P.start("x", [], piece_style="icon")["piece_style"], "icon")
        self.assertEqual(P.start("x", [])["piece_style"], "text")

    def test_profile_persists_default_piece_style(self):
        import os
        import tempfile
        from xianqi.core.profile import Profile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "profile.json")
            p = Profile(name="Tester", default_piece_style="icon")
            p.save(path)
            loaded = Profile.load(path)
            self.assertEqual(loaded.default_piece_style, "icon")

    def test_all_piece_icons_render_non_empty_rgba(self):
        from xianqi.game.pieces import Kind, Side
        from xianqi.render.piece_icons import (
            build_back_emblem_icon_image,
            build_overhead_icon_image,
            build_piece_icon_image,
        )

        for kind in Kind:
            for side in Side:
                img = build_piece_icon_image(kind, side, size=128)
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.size, (128, 128))
                alpha_extrema = img.getchannel("A").getextrema()
                self.assertGreater(alpha_extrema[1], 200)
            ov = build_overhead_icon_image(kind, size=128)
            self.assertEqual(ov.mode, "RGBA")
            self.assertEqual(ov.size, (128, 128))
            self.assertGreater(ov.getchannel("A").getextrema()[1], 200)
            bk = build_back_emblem_icon_image(kind, size=128)
            self.assertEqual(bk.mode, "RGBA")
            self.assertEqual(bk.size, (128, 128))
            self.assertGreater(bk.getchannel("A").getextrema()[1], 200)


if __name__ == "__main__":
    unittest.main()
