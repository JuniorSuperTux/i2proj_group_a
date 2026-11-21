"""Arena duel plumbing (CLAUDE.md Section 15): duel move codes, the LAN duel
handshake / verdict over real ENet loopback sessions, resume after a drop,
forfeits, input counters, plus the menu-disc spin regression (15.2)."""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.battle.duel import RemoteInput  # noqa: E402
from xianqi.game import IllegalMove, Match, Move, Side, Status  # noqa: E402
from xianqi.net import protocol as P  # noqa: E402
from xianqi.net.link import PENDING_DUEL, ClientLink, HostLink  # noqa: E402
from xianqi.net.session import ClientSession, HostSession, NetEvent  # noqa: E402

PORT = 47960


def pump(*links, until=lambda: False, timeout=3.0, sink=None):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        for ln in links:
            evs = ln.poll()
            if sink is not None:
                sink.setdefault(id(ln), []).extend(evs)
        if until():
            return True
        time.sleep(0.002)
    return until()


class DuelCodeTests(unittest.TestCase):
    def test_capture_codes_and_replay(self):
        m = Match()
        self.assertTrue(m.is_capture(Move(1, 2, 1, 9)))          # cannon jumps the screen onto the horse
        self.assertFalse(m.is_capture(Move(1, 2, 4, 2)))
        r1 = m.apply_code("1219")                                 # attacker won the duel
        self.assertIsNotNone(r1.captured)
        r2 = m.apply_code("0919L")                                # chariot attacks the cannon and loses
        self.assertTrue(r2.duel_lost)
        self.assertIsNone(r2.captured)
        self.assertEqual(r2.code, "0919L")
        self.assertIsNone(m.board.get(0, 9))                      # the attacker fell
        self.assertEqual(m.board.get(1, 9).side, Side.RED)        # the defender holds
        self.assertIs(m.turn, Side.RED)                           # the turn passes regardless
        self.assertIn("✗", r2.notation)
        again = Match.replay(m.move_strings())
        self.assertEqual(again.state_hash(), m.state_hash())

    def test_duel_suffix_rejected_on_quiet_move(self):
        with self.assertRaises(IllegalMove):
            Match().apply_code("1242L")

    def test_forfeit(self):
        m = Match()
        m.forfeit(Side.BLACK, "BLACK disconnected during a duel")
        self.assertIs(m.status, Status.RED_WIN)
        self.assertIn("disconnected", m.end_reason)


class RemoteInputTests(unittest.TestCase):
    def test_counters_survive_loss_and_reordering(self):
        r = RemoteInput()
        r.feed({"q": 1, "m": [1, 0], "y": 0.5, "c": [0, 0, 0, 0, 0], "b": False})
        self.assertFalse(r.take_intent().light)
        # packets 2 and 3 lost; packet 4 carries two light presses and a special
        r.feed({"q": 4, "m": [0, 1], "y": 0.6, "c": [2, 1, 0, 0, 0], "b": False})
        it = r.take_intent()
        self.assertTrue(it.light and it.special)
        self.assertEqual(it.move, (0.0, 1.0))
        # a late, reordered packet 3 is ignored
        self.assertFalse(r.feed({"q": 3, "m": [1, 1], "y": 9.0, "c": [1, 0, 0, 0, 0], "b": False}))
        self.assertFalse(r.take_intent().light)
        # garbage is clamped, not trusted
        r.feed({"q": 5, "m": [float("nan"), 99], "y": "x", "c": [2, 1, 0, 0, 0], "b": 1})
        self.assertEqual(r.move, (0.0, 1.0))


class LinkDuelTests(unittest.TestCase):
    def setUp(self):
        self.host = HostSession("Hosty", port=PORT, port_tries=5)
        self.client = ClientSession("Clienty", "127.0.0.1", self.host.port)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3 and not (self.client.state == "joined" and self.host.has_guest):
            self.host.poll()
            self.client.poll()
            time.sleep(0.002)
        names = {Side.RED: "Hosty", Side.BLACK: "Clienty"}
        self.hlink = HostLink(self.host, None, names, "sea")
        start = []
        t0 = time.monotonic()
        while not start and time.monotonic() - t0 < 3:
            self.host.poll()
            start += [e.msg for e in self.client.poll() if e.kind == "message" and e.msg["t"] == P.T.START]
            time.sleep(0.002)
        s = start[0]
        self.assertTrue(s["token"])
        self.clink = ClientLink(self.client, names, s["start_fen"], s["moves"], s["env"], token=s["token"])

    def tearDown(self):
        self.clink.close()
        self.hlink.close()

    def test_capture_runs_a_duel_and_commits_the_verdict(self):
        sink = {}
        self.assertIs(self.hlink.submit_move(Move(1, 2, 1, 9)), PENDING_DUEL)
        self.assertEqual(self.hlink.match.ply, 0)                 # not applied before the duel
        self.assertFalse(self.hlink.can_move(Side.RED))
        self.assertTrue(pump(self.hlink, self.clink, sink=sink, until=lambda: self.clink.duel is not None))
        self.assertTrue(any(e.kind == "duel_start" for e in sink[id(self.hlink)]))
        self.assertTrue(any(e.kind == "duel_start" for e in sink[id(self.clink)]))
        self.assertEqual(self.clink.duel.code, "1219")
        self.assertEqual(self.clink.duel.attacker_side, Side.RED)
        # duel traffic is routed into the inbox, not the board event queue
        self.clink.duel_send(P.duel_simple(P.T.DUEL_READY, self.clink.duel.duel_id))
        self.assertTrue(pump(self.hlink, self.clink,
                             until=lambda: any(m["t"] == P.T.DUEL_READY for m in self.hlink.duel_inbox)))
        # verdict: the attacker lost
        self.hlink.take_duel_messages()
        rec = self.hlink.finish_duel(False, "test")
        self.assertEqual(rec.code, "1219L")
        self.assertTrue(pump(self.hlink, self.clink, until=lambda: self.clink.match.ply == 1))
        self.assertTrue(self.clink.match.history[-1].duel_lost)
        self.assertEqual(self.clink.match.state_hash(), self.hlink.match.state_hash())
        self.assertIsNone(self.clink.duel)
        self.assertIs(self.clink.match.turn, Side.BLACK)

    def test_client_capture_is_not_predicted(self):
        self.hlink.submit_move(Move(1, 2, 4, 2))                    # quiet red move
        pump(self.hlink, self.clink, until=lambda: self.clink.match.ply == 1)
        # Black cannon (7,7) -> (7,0) jumps the red cannon on (7,2) onto the red horse.
        self.assertTrue(self.clink.match.is_capture(Move(7, 7, 7, 0)))
        self.assertIs(self.clink.submit_move(Move(7, 7, 7, 0)), PENDING_DUEL)
        self.assertEqual(self.clink.match.ply, 1)                 # nothing predicted
        self.assertTrue(pump(self.hlink, self.clink, until=lambda: self.clink.duel is not None))
        self.assertEqual(self.hlink.duel.attacker_side, Side.BLACK)
        self.hlink.finish_duel(True, "test")
        self.assertTrue(pump(self.hlink, self.clink, until=lambda: self.clink.match.ply == 2))
        self.assertEqual(self.clink.match.state_hash(), self.hlink.match.state_hash())

    def test_mid_duel_drop_and_resume(self):
        self.hlink.submit_move(Move(1, 2, 1, 9))
        pump(self.hlink, self.clink, until=lambda: self.clink.duel is not None)
        # the guest's connection drops mid-duel
        self.clink.session.close()
        self.clink.feed([NetEvent("disconnect", {"reason": "test"})])
        self.assertIsNotNone(self.clink.duel_peer_lost_at)
        self.assertFalse(self.clink.match.over)                   # held, not forfeited
        ok = pump(self.hlink, self.clink, timeout=6.0,
                  until=lambda: self.clink.duel_peer_lost_at is None and self.hlink.duel_peer_lost_at is None
                  and self.clink.session.connected and self.hlink.session.connected)
        self.assertTrue(ok, "guest did not resume with its token")
        self.assertIsNotNone(self.hlink.duel)
        self.assertIsNotNone(self.clink.duel)
        self.hlink.finish_duel(True, "test")
        self.assertTrue(pump(self.hlink, self.clink, until=lambda: self.clink.match.ply == 1))
        self.assertEqual(self.clink.match.state_hash(), self.hlink.match.state_hash())

    def test_forfeit_when_the_board_channel_is_gone(self):
        self.hlink.submit_move(Move(1, 2, 1, 9))
        pump(self.hlink, self.clink, until=lambda: self.clink.duel is not None)
        self.hlink.forfeit_disconnected(Side.BLACK, "BLACK disconnected during a duel")
        self.assertIs(self.hlink.match.status, Status.RED_WIN)
        self.assertIsNone(self.hlink.duel)

    def test_stranger_cannot_hijack_a_dropped_duel(self):
        self.hlink.submit_move(Move(1, 2, 1, 9))
        pump(self.hlink, self.clink, until=lambda: self.clink.duel is not None)
        self.clink.session.close()
        pump(self.hlink, until=lambda: self.hlink.duel_peer_lost_at is not None, timeout=3.0)
        rogue = ClientSession("Rogue", "127.0.0.1", self.host.port, resume="not-the-token")
        try:
            pump(self.hlink, until=lambda: False, timeout=0.6)
            for _ in range(200):
                rogue.poll()
                self.hlink.poll()
                time.sleep(0.003)
            self.assertIsNotNone(self.hlink.duel_peer_lost_at)     # still waiting for the real guest
        finally:
            rogue.close()


class MenuSpinTests(unittest.TestCase):
    def test_disc_spin_stays_bounded(self):
        from xianqi.render.menu_world import MAX_SPIN, MenuWorld
        w = MenuWorld()
        for _ in range(60 * 60 * 10):          # ten simulated minutes
            w.update(1 / 60)
        self.assertLessEqual(max(abs(d.spin) for d in w.discs), MAX_SPIN)


class LavaRiversideArenaTests(unittest.TestCase):
    def test_riverside_arena_selected_on_river_ranks(self):
        from xianqi.game.arena import Arena, select_arena
        # River ranks Y in 3..6 across all columns X in 0..8
        for x in range(9):
            for y in (3, 4, 5, 6):
                self.assertIs(select_arena(x, y), Arena.RIVERSIDE)

    def test_lava_riverside_terrain_layout(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env
        t = Terrain.for_arena(Arena.RIVERSIDE, Env.LAVA)
        # Should have custom obstacles (4 tiered braziers + monoliths + exposed boulders) and sculpted heightfield
        self.assertEqual(len(t.boxes), 23)
        self.assertIsNotNone(t.height_fn)
        brazier_centers = {b.center for b in t.boxes if b.kind == "pillar" and abs(b.center[0]) == 8.5}
        self.assertEqual(len(brazier_centers), 4)

    def test_default_terrain_for_other_arenas(self):
        from xianqi import config
        from xianqi.battle.terrain import Terrain, default_layout
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        # Unspecified environment falls back cleanly to default_layout
        t_fallback = Terrain.for_arena(Arena.RIVERSIDE, None)
        self.assertEqual(len(t_fallback.boxes), len(default_layout()))
        self.assertIsNone(t_fallback.height_fn)

        # All 9 (env, arena) combinations have dedicated 3D GLB maps and layouts
        expected = {
            (Env.LAVA, Arena.IMPERIAL_PALACE): (35, False),
            (Env.LAVA, Arena.RIVERSIDE): (23, True),
            (Env.LAVA, Arena.BATTLE_SCARRED_LAND): (15, True),
            (Env.SEA, Arena.IMPERIAL_PALACE): (44, False),
            (Env.SEA, Arena.RIVERSIDE): (16, True),
            (Env.SEA, Arena.BATTLE_SCARRED_LAND): (12, True),
            (Env.SKY, Arena.IMPERIAL_PALACE): (31, False),
            (Env.SKY, Arena.RIVERSIDE): (27, True),
            (Env.SKY, Arena.BATTLE_SCARRED_LAND): (16, True),
        }
        for (env, arena), (box_count, has_hfn) in expected.items():
            t = Terrain.for_arena(arena, env)
            self.assertEqual(len(t.boxes), box_count, f"{env.value}/{arena.value}")
            if has_hfn:
                self.assertIsNotNone(t.height_fn, f"{env.value}/{arena.value}")
                # Spawn pockets at (+/-2.2, 0) stay flat near ground level
                self.assertAlmostEqual(t.surface_y(-2.2, 0.0), 0.0, delta=0.15)
                self.assertAlmostEqual(t.surface_y(2.2, 0.0), 0.0, delta=0.15)
            else:
                self.assertIsNone(t.height_fn, f"{env.value}/{arena.value}")
            slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
            glb = os.path.join(config.ASSET_DIR, "models", f"arena_{slug}_{env.value}.glb")
            self.assertTrue(os.path.exists(glb), f"Missing 3D arena model: {glb}")


class TransitionHandoffTests(unittest.TestCase):
    def test_countdown_is_two_seconds(self):
        from xianqi.battle.duel import COUNTDOWN_SEC, RESULT_SEC
        self.assertEqual(COUNTDOWN_SEC, 2.8)
        self.assertEqual(RESULT_SEC, 1.8)

    def test_handoff_frame_places_camera_below_pieces(self):
        import math
        from xianqi.render import layout

        red = layout.handoff_frame((0.0, 14.0, 0.0), 0.0)
        self.assertLess(red["cam_pos"][1], red["cam_target"][1])
        self.assertLess(red["left_pos"][0], red["right_pos"][0])
        self.assertAlmostEqual(red["left_pos"][1], 14.0)
        self.assertAlmostEqual(red["right_pos"][1], 14.0)

        black = layout.handoff_frame((0.0, 14.0, 0.0), math.pi)
        self.assertLess(black["cam_pos"][1], black["cam_target"][1])
        self.assertGreater(black["left_pos"][0], black["right_pos"][0])


class BackEmblemTests(unittest.TestCase):
    def test_back_emblem_forms_as_overhead_emblem_dissolves_into_sand(self):
        from xianqi.battle.back_emblem import (
            EMBLEM_TRANSITION_END_SEC,
            EMBLEM_TRANSITION_START_SEC,
            back_emblem_progress,
            overhead_emblem_dissolve,
        )

        self.assertEqual(back_emblem_progress("connecting", 0.0, False), 0.0)
        self.assertEqual(back_emblem_progress("countdown", 2.0, False), 0.0)
        self.assertEqual(back_emblem_progress("fight", 0.0, False), 0.0)
        self.assertEqual(back_emblem_progress("fight", EMBLEM_TRANSITION_START_SEC, False), 0.0)
        self.assertEqual(overhead_emblem_dissolve(EMBLEM_TRANSITION_START_SEC), 0.0)

        mid_t = 0.5 * (EMBLEM_TRANSITION_START_SEC + EMBLEM_TRANSITION_END_SEC)
        mid_form = back_emblem_progress("fight", mid_t, False)
        mid_dissolve = overhead_emblem_dissolve(mid_t)
        self.assertGreater(mid_form, 0.0)
        self.assertLess(mid_form, 1.0)
        self.assertAlmostEqual(mid_dissolve, 0.5)

        self.assertEqual(back_emblem_progress("fight", EMBLEM_TRANSITION_END_SEC, False), 1.0)
        self.assertEqual(overhead_emblem_dissolve(EMBLEM_TRANSITION_END_SEC), 1.0)
        self.assertEqual(back_emblem_progress("fight", 0.0, True), 1.0)

    def test_chest_emblem_engraving_removed_from_gel_shader(self):
        from xianqi import config

        shader_path = os.path.join(config.ASSET_DIR, "shaders", "gel_character.fs")
        with open(shader_path, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("u_emblemTex", src)
        self.assertNotIn("sampleChestEmblem", src)

    def test_emblem_transform_floats_behind_fighters_back(self):
        import math
        from xianqi.battle.back_emblem import BackEmblemRenderer
        from xianqi.combat.mathx import compose, rot_y, scale, translate, xform_point

        class _DummyRig:
            def __init__(self, yaw: float):
                self.scale = 1.0
                self.yaw = yaw
                self.position = (0.0, 0.0, 0.0)
                self.bone_index = {}
                self.world = compose(scale(self.scale), rot_y(self.yaw), translate(self.position))

        # Facing +Z (yaw = 0) -> emblem sits behind back at -Z.
        m0 = BackEmblemRenderer.emblem_transform(_DummyRig(0.0), 0.0, 1.0, 1.0)
        p0 = xform_point(m0, (0.0, 0.0, 0.0))
        self.assertLess(p0[2], -0.25)
        self.assertGreater(p0[1], 1.15)

        # Facing +X (yaw = pi/2) -> emblem sits behind back at -X.
        m1 = BackEmblemRenderer.emblem_transform(_DummyRig(math.pi * 0.5), 0.0, 1.0, 1.0)
        p1 = xform_point(m1, (0.0, 0.0, 0.0))
        self.assertLess(p1[0], -0.25)


if __name__ == "__main__":
    unittest.main()
