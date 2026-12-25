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
    def test_countdown_waits_for_the_fighter_intros(self):
        from xianqi.battle.duel import COUNTDOWN_SEC, INTRO_CLIP_AT, INTRO_HOLD, RESULT_SEC
        self.assertAlmostEqual(COUNTDOWN_SEC, 2.8 + INTRO_HOLD)
        self.assertLess(INTRO_CLIP_AT + 3.0, COUNTDOWN_SEC)      # the 3 s intro clip ends before START
        self.assertEqual(RESULT_SEC, 1.8)

    def test_carried_weapons_stay_out_of_the_floor(self):
        import types

        import pyray as rl

        from xianqi.render.characters import CharacterRig, WeaponPart

        def run(family, clip, pitch_deg, grip_y):
            import math
            rig = types.SimpleNamespace(clip=clip, family=family, piece_key="soldier", position=(0.0, 0.0, 0.0),
                                        floor_terrain=None, _is_combat_clip=CharacterRig._is_combat_clip,
                                        forward=lambda: (0.0, 0.0, 1.0))
            rig._floor_at = lambda p: CharacterRig._floor_at(rig, p)
            meta = {"attach_bone": "WeaponSocket_R", "blade_tip": (0.0, 0.0, 1.8), "blade_base": (0.0, 0.0, 0.1)}
            part = WeaponPart("t", meta, None, None, 0, butt=(0.0, 0.0, -0.3))
            part.matrix = rl.matrix_multiply(rl.matrix_rotate_x(math.radians(pitch_deg)), rl.matrix_translate(0, grip_y, 0))
            tip = lambda: rl.vector3_transform(rl.Vector3(*meta["blade_tip"]), part.matrix)
            before = tip()
            part.tip, part.base = (before.x, before.y, before.z), (0.0, 0.0, 0.0)
            CharacterRig._clear_floor(rig, part, 1 / 60)
            return before.y, tip().y

        for family in ("sword", "polearm"):
            for pitch in (45, 70, 90):
                before, after = run(family, "Anim_Walk", pitch, 0.8)
                self.assertLess(before, 0.0)
                self.assertGreater(after, 0.0, (family, pitch))
        before, after = run("sword", "Anim_Walk", -30, 0.8)        # already clear: untouched
        self.assertAlmostEqual(before, after, places=5)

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
        from xianqi.combat.mathx import compose, rot_y, scale as mat_scale, translate, xform_point

        class _DummyRig:
            def __init__(self, yaw: float):
                self.scale = 1.0
                self.yaw = yaw
                self.position = (0.0, 0.0, 0.0)
                self.bone_index = {}
                self.world = compose(mat_scale(self.scale), rot_y(self.yaw), translate(self.position))

        # Facing +Z (yaw = 0) -> emblem sits behind back at -Z.
        m0 = BackEmblemRenderer.emblem_transform(_DummyRig(0.0), 0.0, 1.0, 1.0)
        p0 = xform_point(m0, (0.0, 0.0, 0.0))
        self.assertLess(p0[2], -0.25)
        self.assertGreater(p0[1], 1.15)

        # Facing +X (yaw = pi/2) -> emblem sits behind back at -X.
        m1 = BackEmblemRenderer.emblem_transform(_DummyRig(math.pi * 0.5), 0.0, 1.0, 1.0)
        p1 = xform_point(m1, (0.0, 0.0, 0.0))
        self.assertLess(p1[0], -0.25)

    def test_back_emblem_flash_and_ambient_aura_particles(self):
        from xianqi import config
        from xianqi.battle.back_emblem import (
            EMBLEM_FLASH_DUR_SEC,
            EMBLEM_TRANSITION_END_SEC,
            BackEmblemRenderer,
            back_emblem_flash,
        )
        from xianqi.combat.mathx import compose, rot_y, scale as mat_scale, translate

        # Flash peaks right at EMBLEM_TRANSITION_END_SEC and decays smoothly to 0.
        self.assertEqual(back_emblem_flash("fight", 0.0, False), 0.0)
        self.assertEqual(back_emblem_flash("fight", EMBLEM_TRANSITION_END_SEC, True), 0.0)
        self.assertAlmostEqual(back_emblem_flash("fight", EMBLEM_TRANSITION_END_SEC, False), 1.0)
        mid_flash = back_emblem_flash("fight", EMBLEM_TRANSITION_END_SEC + EMBLEM_FLASH_DUR_SEC * 0.5, False)
        self.assertGreater(mid_flash, 0.0)
        self.assertLess(mid_flash, 1.0)
        self.assertEqual(back_emblem_flash("fight", EMBLEM_TRANSITION_END_SEC + EMBLEM_FLASH_DUR_SEC + 0.05, False), 0.0)

        # Verify two-pass through-cloth and flash uniforms exist in back_emblem.fs.
        shader_path = os.path.join(config.ASSET_DIR, "shaders", "back_emblem.fs")
        with open(shader_path, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("u_occludedPass", src)
        self.assertIn("u_flash", src)

        # Verify trigger_lock_flash and emit_ambient_aura spawn additive wisps, embers, flash light & hit_flash.
        class _DummyRig:
            scale = 1.0
            visible = True
            shatter = 0.0
            bone_index = {}
            world = compose(mat_scale(1.0), rot_y(0.0), translate((0.0, 0.0, 0.0)))

            @staticmethod
            def forward():
                return (0.0, 0.0, 1.0)

        class _DummyFighter:
            def __init__(self):
                self.rig = _DummyRig()
                self.hit_flash = 0.0

        class _DummyVfx:
            def __init__(self):
                self.particles = []
                self.flashes = []

            def flash(self, pos, color, intensity, duration):
                self.flashes.append((pos, color, intensity, duration))

        renderer = object.__new__(BackEmblemRenderer)
        renderer._sand_accum = 0.0
        renderer._orbit_accum = 0.0

        vfx = _DummyVfx()
        fighters = {Side.RED: _DummyFighter(), Side.BLACK: _DummyFighter()}
        renderer.trigger_lock_flash(vfx, fighters)
        self.assertEqual(len(vfx.flashes), 2)
        self.assertGreater(fighters[Side.RED].hit_flash, 0.5)
        self.assertTrue(any(p.kind == "ember" for p in vfx.particles))
        self.assertFalse(any(p.kind == "wisp" for p in vfx.particles))

        vfx.particles.clear()
        renderer.emit_ambient_aura(vfx, fighters, 1.0, 2.0, 0.25)
        self.assertTrue(any(p.kind == "ember" for p in vfx.particles))
        self.assertFalse(any(p.kind == "wisp" for p in vfx.particles))


class BarrierHoloBandTests(unittest.TestCase):
    def test_perimeter_profile_is_clockwise_and_leaves_middle_blank(self):
        from xianqi import config
        from xianqi.battle.barrier_band import (
            BOTTOM_BAND_HI,
            BOTTOM_BAND_LO,
            TOP_BAND_HI_FROM_TOP,
            TOP_BAND_LO_FROM_TOP,
            WARNING_CJK,
            WARNING_EN,
            WARNING_SEP,
            _perimeter_arc_lengths,
            default_barrier_profile,
        )
        from xianqi.ui.fonts import BARRIER_CJK, CJK_EXTRA

        # Warning glyphs are present in CJK fallback & barrier set.
        self.assertEqual(WARNING_EN, "DO NOT PASS")
        self.assertEqual(WARNING_CJK, "立入禁止")
        self.assertEqual(WARNING_SEP, ">>>>")
        for ch in BARRIER_CJK:
            self.assertIn(ch, CJK_EXTRA)

        # Default perimeter starts at NW (-X, -Z) and advances clockwise (+X on North wall).
        prof = default_barrier_profile(half=15.85, y_bot=-0.12, y_top=3.10, segs_per_side=8)
        self.assertEqual(len(prof), 32)
        self.assertAlmostEqual(prof[0][0], -15.85)
        self.assertAlmostEqual(prof[0][3], -15.85)
        self.assertGreater(prof[1][0], prof[0][0])
        self.assertAlmostEqual(prof[1][3], -15.85)

        # Total arc length matches 4 * 2 * half.
        arc, total = _perimeter_arc_lengths(prof, 1.0)
        self.assertEqual(len(arc), len(prof) + 1)
        self.assertAlmostEqual(total, 4.0 * 2.0 * 15.85, places=1)

        # Top and bottom strips leave a generous clear window across the middle of the 3.22 m barrier.
        bot_hi = -0.12 + BOTTOM_BAND_HI
        top_lo = 3.10 - TOP_BAND_LO_FROM_TOP
        self.assertGreater(BOTTOM_BAND_HI, BOTTOM_BAND_LO)
        self.assertGreater(TOP_BAND_LO_FROM_TOP, TOP_BAND_HI_FROM_TOP)
        self.assertGreater(top_lo - bot_hi, 1.8)

        # Verify barrier_holo.fs contains scrolling and top/bottom border lines.
        shader_path = os.path.join(config.SHADER_DIR, "barrier_holo.fs")
        with open(shader_path, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("u_scrollSpeed", src)
        self.assertIn("dTop", src)
        self.assertIn("dBot", src)


class LavaHazardAndFireTests(unittest.TestCase):
    def test_riverside_and_scarred_lava_hazards_and_warning_sites(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        # Riverside Lava: 4 exposed river pits; bridges and spawns are safe, pit centers are hazardous.
        t_riv = Terrain.for_arena(Arena.RIVERSIDE, Env.LAVA)
        self.assertEqual(len(t_riv.lava_hazard_sites()), 4)
        self.assertIsNone(t_riv.in_lava(0.0, 0.05, 0.0))       # center bridge is safe
        self.assertIsNone(t_riv.in_lava(-2.2, 0.0, 0.0))       # red spawn is safe
        for px, py, pz in t_riv.lava_hazard_sites():
            self.assertAlmostEqual(t_riv.in_lava(px, py, pz), -0.22)
            self.assertIsNone(t_riv.in_lava(px, py + 1.2, pz))  # hovering high above lava is safe

        # Scarred Land Lava: 2 volcanic crater pools at (-9.5, -9) and (9.5, 9).
        t_scar = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.LAVA)
        self.assertEqual(len(t_scar.lava_hazard_sites()), 2)
        self.assertIsNone(t_scar.in_lava(0.0, 0.0, 0.0))
        for px, py, pz in t_scar.lava_hazard_sites():
            self.assertAlmostEqual(t_scar.in_lava(px, py, pz), -0.15)
            self.assertIsNone(t_scar.in_lava(px, py + 1.0, pz))

        # Non-lava arenas have no lava hazards.
        t_sea = Terrain.for_arena(Arena.RIVERSIDE, Env.SEA)
        self.assertEqual(len(t_sea.lava_hazard_sites()), 0)
        self.assertIsNone(t_sea.in_lava(-6.32, -0.22, 1.31))

    def test_standing_in_lava_pit_applies_burn_damage_and_ignites(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.combat.engine import CombatEngine
        from xianqi.combat.fighter import Fighter, State
        from xianqi.game.arena import Arena
        from xianqi.game.pieces import Kind, Side
        from xianqi.render.environment import Env

        class _StubStatus:
            def __init__(self):
                self.dmg = 0.0

            def apply_damage(self, amount: float):
                self.dmg += amount

        class _StubVfx:
            def __init__(self):
                self.burns = []
                self.particles = []

        t_scar = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.LAVA)
        f = object.__new__(Fighter)
        f.piece = Kind.SOLDIER
        f.state = State.IDLE
        f.position = (-9.5, -0.15, -9.0)
        f.ground = -0.15
        f.buff_t = 0.0
        f.burn_t = 0.0
        f.burn_dps = 0.0
        f.burn_owner = 0

        st = _StubStatus()
        eng = object.__new__(CombatEngine)
        eng.fighters = [f]
        eng.side_of = {id(f): Side.RED}
        eng.entities = []
        eng.vfx = _StubVfx()
        eng.terrain = t_scar
        eng.status = {id(f): st}

        eng._floor_damage(0.5)
        self.assertGreater(st.dmg, 5.0)
        self.assertGreater(f.burn_t, 1.0)
        self.assertGreater(f.burn_dps, 0.0)

    def test_burn_body_shader_uniforms_and_bubbling_lava_pit(self):
        from xianqi import config

        for fname in ("gel_character.fs", "cloth_velvet.fs", "metal_aniso.fs"):
            with open(os.path.join(config.SHADER_DIR, fname), encoding="utf-8") as fh:
                self.assertIn("u_burn", fh.read(), f"{fname} missing u_burn uniform")

        with open(os.path.join(config.SHADER_DIR, "lava_pit.fs"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("lavaBubbles", src)
        self.assertIn("cDeepRed", src)

        # Verify 3D LavaBubbleSystem popping emits prominent arcing splatters and floating sparks.
        from xianqi.battle.lava_bubbles import LavaBubbleSystem, _LavaBubble

        class _StubVfx:
            def __init__(self):
                self.particles = []

        vfx = _StubVfx()
        b = _LavaBubble(0, -9.5, -0.15, -9.0, 0.42, 0.28, 1.4, 1.4, 0.0, 1.0)
        LavaBubbleSystem._emit_pop_burst(vfx, b)
        self.assertGreaterEqual(len(vfx.particles), 16)
        self.assertTrue(any(p.kind == "ember" and p.gravity > 5.0 for p in vfx.particles))
        self.assertTrue(any(p.kind == "ember" and p.gravity < 0.0 for p in vfx.particles))
        self.assertTrue(any(p.kind == "wisp" for p in vfx.particles))

    def test_ui_icon_crop_fills_canvas_without_clipping(self):
        from xianqi.game.pieces import Kind
        from xianqi.render.piece_icons import build_ui_icon_image

        for k in Kind:
            im = build_ui_icon_image(k, 128)
            self.assertEqual(im.size, (128, 128))
            bbox = im.getbbox()
            self.assertIsNotNone(bbox)
            bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            # Tight crop fills ~80-90% along the dominant axis without touching texture edges.
            self.assertGreaterEqual(max(bw, bh), 98)
            self.assertGreater(bbox[0], 0)
            self.assertGreater(bbox[1], 0)
            self.assertLess(bbox[2], 128)
            self.assertLess(bbox[3], 128)


class _NetRigStub:
    """Minimal headless CharacterRig stub for end-to-end HostDriver/ClientDriver netcode tests."""

    class _Assets:
        manifest = {"fps": 30.0}
        clips = {
            "sword": {
                "Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                "Anim_Combo_1": None, "Anim_Combo_2": None, "Anim_Combo_3": None,
                "Anim_Air_Swing": None, "Anim_Air_Idle": None, "Anim_Jump": None,
                "Anim_Fall": None, "Anim_Dash": None, "Anim_Special_Spiral": None,
                "Anim_Ult_Cast": None, "Anim_HitStop_Recoil": None, "Anim_Shatter_Death": None,
            },
            "cannon": {
                "Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                "Anim_Cannon_Fire": None, "Anim_Air_Idle": None, "Anim_Jump": None,
                "Anim_Fall": None, "Anim_Dash": None, "Anim_Ult_Cast": None,
                "Anim_HitStop_Recoil": None, "Anim_Shatter_Death": None,
            },
        }

    def __init__(self, family: str, side: Side) -> None:
        import math
        self.family = family
        self.side = side
        self.assets = self._Assets()
        self.scale = 1.0
        self.yaw = 0.0
        self.position = (0.0, 0.0, 0.0)
        self.clip = "Anim_Idle"
        self.clip_time = 0.0
        self.speed = 1.0
        self.frozen = False
        self.hit_flash = 0.0
        self.hp_ratio = 1.0
        self.shatter = 0.0
        self.weapon_alpha = 1.0
        self.weapon_target = 1.0
        self.visible = True
        self.special_pose = False
        self.bow_drawn = False
        self.leg_clip = "Anim_Walk"
        self.leg_time = 0.0
        self.leg_speed = 1.0
        self.leg_w = 0.0
        self.aim_pitch = 0.0
        self.pitch_w = 0.0
        self.roll = 0.0
        self.spin_axis = (0.0, 1.0, 0.0)
        self.extend = 0.0
        self.ext_droop = 0.0
        self.ext_tip = None
        self.chain_mode = "idle"
        self.war_chains = []
        self.weapons = []
        self._math = math

    def bone_world(self, name: str):
        return (self.position[0], self.position[1] + 1.0, self.position[2])

    def hurt_spheres(self):
        return [((self.position[0], self.position[1] + 0.9, self.position[2]), 0.55)]

    def weapon_obbs(self, scale: float = 1.0):
        return []

    def flinch(self, strength: float = 1.0) -> None:
        pass

    def drop_weapons(self) -> None:
        pass

    def play(self, clip: str, restart: bool = True, speed: float = 1.0) -> None:
        if clip == self.clip and not restart:
            return
        self.clip = clip
        if restart:
            self.clip_time = 0.0
        self.speed = speed

    def blend_loop(self, clip: str) -> None:
        self.play(clip)

    def clip_frame(self) -> float:
        return self.clip_time * 30.0

    def clip_length(self, clip=None) -> float:
        return 1.0

    def clip_done(self) -> bool:
        return self.clip_time >= 1.0

    def set_transform(self, pos, yaw: float) -> None:
        self.position = pos
        self.yaw = yaw

    def forward(self):
        return (self._math.sin(self.yaw), 0.0, self._math.cos(self.yaw))

    def update_pose(self, dt: float) -> None:
        if not self.frozen:
            self.clip_time += dt * self.speed

    def update_attachments(self, dt: float) -> None:
        pass

    def unload(self) -> None:
        pass


class _NetVfxStub:
    def __init__(self) -> None:
        self.particles = []
        self.shockwaves = []
        self.projectiles = []
        self.burns = []
        self.ghosts = []
        self.slashes = []
        self.stabs = []
        self.arcs = []
        self.trails = {}
        self.muzzles = []

    def pickup(self, pos, rgb) -> None:
        pass

    def clash(self, pos) -> None:
        pass

    def flash(self, pos, col, intensity, life) -> None:
        pass

    def explosion(self, pos, size=1.0) -> None:
        pass

    def nuke(self, pos, r) -> None:
        pass

    def dragon_arc(self, *args, **kwargs) -> None:
        pass

    def slash_residue(self, *args, **kwargs) -> None:
        pass

    def stab_residue(self, *args, **kwargs) -> None:
        pass

    def trail(self, *args, **kwargs) -> None:
        pass

    def muzzle(self, src, aim) -> None:
        self.muzzles.append((src, aim))

    def ghost(self, *args, **kwargs) -> None:
        pass

    def projectile(self, pos, direction, owner, damage, kind, **kw) -> None:
        self.projectiles.append(dict(pos=pos, direction=direction, owner=owner, damage=damage, kind=kind,
                                     done=False, radius=0.25, **kw))


class _FakeDuelLink:
    """In-memory bidirectional duel transport with configurable latency, jitter, and packet loss."""

    def __init__(self, duel_id: int = 1, one_way: float = 0.0, jitter: float = 0.0, loss: float = 0.0,
                 seed: int = 7) -> None:
        import random
        self.duel = type("D", (), {"duel_id": duel_id})()
        self.peer: "_FakeDuelLink | None" = None
        self.inbox: list[dict] = []
        self._flight: list[tuple[float, dict]] = []
        self.clock = 0.0
        self.one_way = one_way
        self.jitter = jitter
        self.loss = loss
        self._rng = random.Random(seed)
        self.ping_ms = int(one_way * 2000)
        self.duel_peer_lost_at = None
        self.duel_reconnected = False
        self.board_channel_open = True
        self.blocked = False

    def pair(self, other: "_FakeDuelLink") -> None:
        self.peer = other
        other.peer = self

    def advance(self, dt: float) -> None:
        self.clock += dt
        ready = [item for item in self._flight if item[0] <= self.clock]
        self._flight = [item for item in self._flight if item[0] > self.clock]
        for _, msg in ready:
            if not self.blocked:
                self.inbox.append(msg)

    def duel_send(self, msg: dict, reliable: bool = True) -> None:
        if self.peer is None or self.blocked or self.peer.blocked:
            return
        if not reliable and self.loss > 0.0 and self._rng.random() < self.loss:
            return
        delay = self.one_way
        if self.jitter > 0.0:
            delay = max(0.0, delay + self._rng.uniform(-self.jitter, self.jitter))
        # Round-trip through JSON codec to verify wire serialization fidelity.
        wire = P.decode(P.encode(msg))
        self.peer._flight.append((self.peer.clock + delay, wire))

    def pump(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def take_duel_messages(self) -> list[dict]:
        msgs, self.inbox = self.inbox, []
        return msgs

    def finish_duel(self, attacker_won: bool, reason: str) -> None:
        pass

    def forfeit_disconnected(self, side: Side, reason: str) -> None:
        pass


def _make_headless_sim(local_side: Side, authoritative: bool, red_kind=None, black_kind=None, env: str = "sea"):
    from xianqi.battle.duel import SPAWN, DuelSetup, DuelSim
    from xianqi.battle.state import BattleState
    from xianqi.battle.terrain import Terrain
    from xianqi.combat.engine import CameraShake, CombatEngine
    from xianqi.combat.fighter import Fighter, State
    from xianqi.game.pieces import Kind

    rk = red_kind or Kind.SOLDIER
    bk = black_kind or Kind.SOLDIER
    setup = DuelSetup(rk, bk, Side.RED, local_side, (4, 4), seed=1, env=env)
    sim = DuelSim.__new__(DuelSim)
    sim.setup = setup
    sim.state = BattleState.create(rk, bk, attacker_side=Side.RED, local_side=local_side, board_xy=(4, 4), seed=1)
    sim.shake = CameraShake()
    sim.terrain = Terrain.for_arena(sim.state.arena, env)
    sim.state.terrain = sim.terrain
    sim.fighters = {}
    for side, kind in ((Side.RED, rk), (Side.BLACK, bk)):
        fam = "cannon" if kind is Kind.CANNON else "sword"
        rig = _NetRigStub(fam, side)
        pos, yaw = SPAWN[side]
        f = Fighter(rig, kind, position=pos, yaw=yaw)
        f.terrain = sim.terrain
        f.enter(State.IDLE)
        f._sync_rig(0.0)
        sim.fighters[side] = f
    sim.vfx = _NetVfxStub()
    sim.engine = CombatEngine(sim.state, sim.fighters, sim.vfx, sim.shake, None, authoritative=authoritative,
                              terrain=sim.terrain)
    sim.engine.listener = sim.fighters[local_side]
    sim.shoved = False
    sim.shove_impulse = False
    return sim


class DuelNetcodeTests(unittest.TestCase):
    def test_snapshot_buffer_hermite_and_gravity_extrapolation(self):
        import math
        from xianqi.battle.duel import (INTERP_MAX_SEC, INTERP_MIN_SEC, MAX_EXTRAP_SEC, SnapshotBuffer)
        from xianqi.combat.fighter import ARENA_HALF, State

        buf = SnapshotBuffer()
        # Push 10 snapshots of a fighter running in +X with yaw wrapping across +/- pi.
        t_recv = 1.0
        for i in range(10):
            ts = i * (1.0 / 60.0)
            sample = dict(
                pos=(i * 0.1, 0.0, 0.0), vel=(6.0, 0.0, 0.0),
                yaw=math.pi - 0.05 if i < 5 else -math.pi + 0.05,
                state=State.RUN, state_time=ts, clip_time=ts,
                hitstop=0.0, stun=0.0, flash=0.0, aim=None,
                suspend_t=0.0,
            )
            # Inject alternating +/- 6 ms jitter to verify adaptive delay widens cleanly.
            t_recv += (1.0 / 60.0) + (0.006 if i % 2 == 0 else -0.006)
            buf.push(ts, sample, t_recv)

        self.assertGreater(buf.jitter, 0.0)
        self.assertGreaterEqual(buf.delay, INTERP_MIN_SEC)
        self.assertLessEqual(buf.delay, INTERP_MAX_SEC)

        mid = buf.sample(1.0 / 120.0)
        self.assertIsNotNone(mid)
        # Shortest-angle interpolation across +/-pi must stay near +/-pi, never flip to 0.
        self.assertGreater(abs(mid["yaw"]), 2.8)

        # Now test bounded, gravity-aware extrapolation on a jumping fighter.
        buf2 = SnapshotBuffer()
        buf2.push(0.0, dict(pos=(ARENA_HALF - 0.1, 2.0, 0.0), vel=(10.0, 4.0, 0.0), yaw=0.0,
                            state=State.AIRBORNE, state_time=0.1, clip_time=0.1,
                            hitstop=0.0, stun=0.0, flash=0.0, aim=None, suspend_t=0.0), 0.0)
        # Advance far past latest_ts -> capped at MAX_EXTRAP_SEC, clamped inside ARENA_HALF, pulled by gravity.
        out = buf2.sample(0.5)
        self.assertLessEqual(out["pos"][0], ARENA_HALF)
        self.assertLess(out["vel"][1], 4.0)                          # gravity reduced upward velocity
        self.assertLessEqual(out["state_time"], 0.1 + MAX_EXTRAP_SEC + 1e-6)

    def test_guest_owned_movement_under_latency_jitter_and_fps_mismatch(self):
        from xianqi.battle.duel import ClientDriver, HostDriver
        from xianqi.combat.fighter import ARENA_HALF, Intent

        hsim = _make_headless_sim(Side.RED, authoritative=True)
        csim = _make_headless_sim(Side.BLACK, authoritative=False)
        hlink = _FakeDuelLink(one_way=0.040, jitter=0.008, loss=0.05, seed=11)  # 80 ms RTT, jitter, 5% loss
        clink = _FakeDuelLink(one_way=0.040, jitter=0.008, loss=0.05, seed=17)
        hlink.pair(clink)

        host = HostDriver(hsim, hlink)
        client = ClientDriver(csim, clink)
        host.phase = client.phase = "fight"

        # Step Host at 120 Hz and Client at 60 Hz for 2.0 simulated seconds while guest runs & jumps!
        for step in range(120):
            dt_c = 1.0 / 60.0
            it_c = Intent(move=(-1.0, 0.4), jump=(step in (20, 30, 75)), dash=(step == 50), face_yaw=-1.2)
            # Two 120 Hz host frames per 60 Hz client frame.
            for _ in range(2):
                hlink.advance(dt_c * 0.5)
                host.update(dt_c * 0.5, Intent(move=(0.0, 0.0)))
            clink.advance(dt_c)
            client.update(dt_c, it_c)

        # Guest must experience ZERO stutter corrections during free runs, jumps, double-jumps, and dashes!
        self.assertGreater(client.stats["trusted"], 30)
        self.assertEqual(client.stats["corrected"], 0)
        # Host adopted position stays bounded inside arena and matches guest within 1-way travel.
        self.assertLessEqual(abs(hsim.remote.position[0]), ARENA_HALF)
        self.assertLessEqual(abs(hsim.remote.position[2]), ARENA_HALF)
        # Host lag compensation reflects measured RTT + guest interpolation delay.
        self.assertGreater(hsim.engine.lag_comp.get(id(hsim.remote), 0.0), 0.0)

    def test_chained_shoves_always_bump_epoch_and_sync_all_statuses(self):
        from xianqi.battle.duel import ClientDriver, HostDriver
        from xianqi.combat.fighter import Intent, State

        hsim = _make_headless_sim(Side.RED, authoritative=True)
        csim = _make_headless_sim(Side.BLACK, authoritative=False)
        hlink = _FakeDuelLink(one_way=0.0, jitter=0.0, loss=0.0)
        clink = _FakeDuelLink(one_way=0.0, jitter=0.0, loss=0.0)
        hlink.pair(clink)

        host = HostDriver(hsim, hlink)
        client = ClientDriver(csim, clink)
        host.phase = client.phase = "fight"

        # Establish trusted guest movement first.
        for _ in range(10):
            client.update(1 / 60, Intent(move=(-1.0, 0.0)))
            hlink.advance(1 / 60)
            host.update(1 / 60, Intent())
            clink.advance(1 / 60)
        self.assertTrue(host.trusting)
        self.assertEqual(host.epoch, 0)

        # Shove #1: host engine knocks back the guest and applies slow + air suspend.
        def shove_1(_dt):
            hsim.remote.knock((8.0, 10.0, 0.0))
            hsim.remote.slow_t = 2.5
            hsim.remote.suspend_t = 1.5

        orig_update = hsim.engine.update
        hsim.engine.update = shove_1
        host.update(1 / 60, Intent())
        hsim.engine.update = orig_update
        self.assertEqual(host.epoch, 1)
        self.assertFalse(host.trusting)

        # Deliver immediate forced snapshot to client -> client snaps, clears stale _hist, syncs statuses.
        clink.advance(1 / 60)
        client.update(1 / 60, Intent())
        self.assertEqual(client.epoch, 1)
        self.assertEqual(client.stats["syncs"], 1)
        self.assertGreater(csim.local.knock_t, 0.0)
        self.assertAlmostEqual(csim.local.slow_t, 2.5, delta=0.1)
        self.assertAlmostEqual(csim.local.suspend_t, 1.5, delta=0.1)
        self.assertLessEqual(len(client._hist), 1)       # pre-shove history was cleared

        # Shove #2 arrives 1 frame later (well inside AUTH_HOLD = 0.3 s): MUST bump epoch again!
        def shove_2(_dt):
            hsim.remote.knock((-12.0, 6.0, 0.0))

        hsim.engine.update = shove_2
        host.update(1 / 60, Intent())
        hsim.engine.update = orig_update
        self.assertEqual(host.epoch, 2)

        clink.advance(1 / 60)
        client.update(1 / 60, Intent())
        self.assertEqual(client.epoch, 2)
        self.assertEqual(client.stats["syncs"], 2)
        self.assertLess(csim.local.velocity[0], -5.0)    # snapped to shove #2 velocity

    def test_invalid_teleport_rejected_and_bumps_epoch(self):
        from xianqi.battle.duel import ClientDriver, HostDriver
        from xianqi.combat.fighter import Intent

        hsim = _make_headless_sim(Side.RED, authoritative=True)
        csim = _make_headless_sim(Side.BLACK, authoritative=False)
        hlink = _FakeDuelLink()
        clink = _FakeDuelLink()
        hlink.pair(clink)

        host = HostDriver(hsim, hlink)
        client = ClientDriver(csim, clink)
        host.phase = client.phase = "fight"

        # Send a rogue 14 m teleport claim from the guest.
        host.remote_in.feed({
            "q": 10, "m": [0.0, 0.0], "y": 0.0, "c": [0, 0, 0, 0, 0], "b": False,
            "p": [-12.0, 0.0, 12.0], "v": [0.0, 0.0, 0.0], "e": 0,
        })
        before_pos = hsim.remote.position
        host.update(1 / 60, Intent())
        self.assertEqual(host.epoch, 1)                  # forced clean epoch resync
        self.assertFalse(host.trusting)
        self.assertLess(abs(hsim.remote.position[0] - before_pos[0]), 0.5)

    def test_reconnect_after_stale_sec_does_not_deadlock_and_resyncs_entities(self):
        from xianqi.battle.duel import STALE_SEC, ClientDriver, HostDriver
        from xianqi.combat import entities as E
        from xianqi.combat.fighter import Intent

        hsim = _make_headless_sim(Side.RED, authoritative=True)
        csim = _make_headless_sim(Side.BLACK, authoritative=False)
        hlink = _FakeDuelLink()
        clink = _FakeDuelLink()
        hlink.pair(clink)

        host = HostDriver(hsim, hlink)
        client = ClientDriver(csim, clink)
        host.phase = client.phase = "fight"

        # Spawn an active entity and a floor mark on host while disconnected.
        hsim.engine.spawn(E.Zone(0, [2.0, -1.0, 1.5, 12.0, 4.0]))
        hsim.engine.add_mark(2.0, -1.0, 1.2, "scorch", 0)
        hsim.engine.net_events.clear()                   # pretend guest missed them while offline

        # Simulate > STALE_SEC (1.2 s) silence on BOTH sides so both enter _peer_silent()!
        stale_t = time.monotonic() - (STALE_SEC + 0.5)
        host._last_rx = stale_t
        client._last_rx = stale_t
        hlink.blocked = clink.blocked = True
        host.update(1 / 60, Intent())
        client.update(1 / 60, Intent())
        self.assertIsNotNone(host.waiting)
        self.assertIsNotNone(client.waiting)

        # Link restores (as happens after ENet reconnect): neither side should deadlock!
        hlink.blocked = clink.blocked = False
        hlink.duel_reconnected = True
        for _ in range(10):
            host.update(1 / 60, Intent())
            clink.advance(1 / 60)
            client.update(1 / 60, Intent())
            hlink.advance(1 / 60)
        self.assertIsNone(host.waiting)
        self.assertIsNone(client.waiting)
        self.assertEqual(host.epoch, 1)
        self.assertEqual(client.epoch, 1)
        # Reconnected guest recovered the live Zone entity and scorch mark!
        self.assertEqual(len(csim.engine.entities), 1)
        self.assertEqual(csim.engine.entities[0].kind, "zone")
        self.assertEqual(len(csim.engine.marks), 1)

    def test_authoritative_shell_event_and_host_input_holds(self):
        from xianqi.battle.duel import ClientDriver, HostDriver
        from xianqi.combat.fighter import Intent, State
        from xianqi.game.pieces import Kind

        hsim = _make_headless_sim(Side.RED, authoritative=True, red_kind=Kind.CANNON, black_kind=Kind.CANNON)
        csim = _make_headless_sim(Side.BLACK, authoritative=False, red_kind=Kind.CANNON, black_kind=Kind.CANNON)
        hlink = _FakeDuelLink()
        clink = _FakeDuelLink()
        hlink.pair(clink)

        host = HostDriver(hsim, hlink)
        client = ClientDriver(csim, clink)
        host.phase = client.phase = "fight"

        # Authoritative shell event from host spawns remote shell on guest cleanly.
        csim.engine.on_net_event({"e": "shell", "o": 0, "p": [-2.0, 1.2, 0.0], "d": [1.0, 0.0, 0.0],
                                  "sp": False, "c": True})
        self.assertEqual(len(csim.vfx.projectiles), 1)
        # Local predicted shell is NOT duplicated when host's matching shell event arrives.
        csim.engine._predicted_shells = [csim.engine._clock]
        csim.engine.on_net_event({"e": "shell", "o": 1, "p": [2.0, 1.2, 0.0], "d": [-1.0, 0.0, 0.0],
                                  "sp": False, "c": True})
        self.assertEqual(len(csim.vfx.projectiles), 1)

        # Stale held light press must be cleared in ULT_TARGET so Cannon nuke never insta-drops.
        host._hold_light = 0.3
        hsim.remote.enter(State.ULT_TARGET)
        hsim.remote.timer = 4.0
        host.update(1 / 60, Intent())
        self.assertEqual(host._hold_light, 0.0)
        self.assertEqual(hsim.remote.state, State.ULT_TARGET)


class BattleHUDIntroTests(unittest.TestCase):
    def test_intro_timings_sequence(self):
        from xianqi.battle.hud import BattleHUD

        # Connecting: everything hidden, HP empty.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("connecting", 0.5, False, 4)
        self.assertEqual((top, hp, surge, ult), (0.0, 0.0, 0.0, 0.0))
        self.assertEqual(slots, [0.0, 0.0, 0.0, 0.0])

        # Early countdown (0.40s): top HUD fading in while health bar is still empty.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 0.40, False, 4)
        self.assertGreater(top, 0.0)
        self.assertLess(top, 1.0)
        self.assertEqual(hp, 0.0)
        self.assertEqual(ult, 0.0)
        self.assertEqual(slots, [0.0, 0.0, 0.0, 0.0])

        # Countdown "2" start (0.65s): top HUD fully faded in, HP bar still empty.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 0.65, False, 4)
        self.assertAlmostEqual(top, 1.0)
        self.assertEqual(hp, 0.0)

        # Midpoint between 2 -> 1 (1.15s): HP bar animating from 0 -> full with surge glow.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 1.15, False, 4)
        self.assertAlmostEqual(top, 1.0)
        self.assertGreater(hp, 0.0)
        self.assertLess(hp, 1.0)
        self.assertGreater(surge, 0.5)

        # Countdown hits "1" (1.65s): HP reaches full, Ultimate & first skill slot are revealing.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 1.65, False, 4)
        self.assertAlmostEqual(hp, 1.0)
        self.assertEqual(surge, 0.0)
        self.assertGreater(ult, 0.0)
        self.assertLess(ult, 1.0)
        self.assertGreater(slots[0], 0.0)
        self.assertGreater(slots[0], slots[1])
        self.assertEqual(slots[2], 0.0)

        # Before START! (2.35s): all bottom panels have finished revealing.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 2.35, False, 4)
        self.assertEqual((top, hp, surge, ult), (1.0, 1.0, 0.0, 1.0))
        self.assertEqual(slots, [1.0, 1.0, 1.0, 1.0])

        # Fight or intro_skip: immediately full & settled.
        top, hp, surge, ult, slots = BattleHUD.intro_timings("countdown", 0.10, True, 4)
        self.assertEqual((top, hp, surge, ult), (1.0, 1.0, 0.0, 1.0))
        self.assertEqual(slots, [1.0, 1.0, 1.0, 1.0])
        top, hp, surge, ult, slots = BattleHUD.intro_timings("fight", 0.0, False, 4)
        self.assertEqual((top, hp, surge, ult), (1.0, 1.0, 0.0, 1.0))
        self.assertEqual(slots, [1.0, 1.0, 1.0, 1.0])


if __name__ == "__main__":
    unittest.main()


class KitSoundTimingTests(unittest.TestCase):
    """Dragon whip-sword: lash once as the blade starts to shoot out, reel-in once as it
    starts the slow retract (driven by rig.extend, so puppets sound the same)."""

    def test_dragon_lash_then_retract_once_each(self):
        from types import SimpleNamespace

        from xianqi.combat.engine import CombatEngine
        from xianqi.combat.fighter import State

        played = []
        eng = SimpleNamespace(_blade={}, _sfx=lambda name, f, *a, **k: played.append(name))
        rig = SimpleNamespace(extend=0.0)
        f = SimpleNamespace(rig=rig, state=State.ATTACK)
        # shoot out fast over the wind-up, hold, then reel in at 1.3 /s (60 fps)
        ext = [0.0] * 3 + [min(1.0, 0.18 * i) for i in range(1, 8)] + [1.0] * 27
        x = 1.0
        while x > 0.0:
            x = max(0.0, x - 1.3 / 60)
            ext.append(x)
        for e in ext + [0.0] * 5:
            rig.extend = e
            CombatEngine._dragon_audio(eng, f, 1)
        self.assertEqual(played, ["dragon_lash", "dragon_retract"])

    def test_new_swing_dip_is_not_a_retract(self):
        from types import SimpleNamespace

        from xianqi.combat.engine import CombatEngine
        from xianqi.combat.fighter import State

        played = []
        eng = SimpleNamespace(_blade={}, _sfx=lambda name, f, *a, **k: played.append(name))
        rig = SimpleNamespace(extend=1.0)
        f = SimpleNamespace(rig=rig, state=State.ATTACK)
        CombatEngine._dragon_audio(eng, f, 1)
        # a new swing snaps the blade back fast (14 /s), then it shoots out again
        for e in (0.77, 0.54, 0.31, 0.08, 0.0, 0.2, 0.6, 1.0):
            rig.extend = e
            CombatEngine._dragon_audio(eng, f, 1)
        self.assertEqual(played, ["dragon_lash"])


    def test_dragon_breath_ignites_roars_and_dies_once(self):
        from types import SimpleNamespace

        from xianqi.combat.engine import CombatEngine
        from xianqi.combat.fighter import State

        log = []
        sound = SimpleNamespace(hold=lambda n, v, period: log.append("hold"), stop=lambda n: log.append("stop"))
        eng = SimpleNamespace(_breath_at={}, _clock=0.0, sound=sound, listener=None,
                              _sfx=lambda name, f, *a, **k: log.append(name))
        f = SimpleNamespace(ult_left=0.0, state=State.IDLE, position=(0.0, 0.0, 0.0))

        def run(ult, frames, state=State.IDLE):
            f.ult_left, f.state = ult, state
            for _ in range(frames):
                eng._clock += 1 / 60
                CombatEngine._breath_audio(eng, f, 1)

        run(0.0, 10)
        self.assertEqual(log, [])
        run(5.0, 30)
        run(0.0, 4)                                    # a late snapshot: the roar carries on
        run(4.0, 30)
        run(0.0, 30)
        self.assertEqual([x for x in log if x != "hold"], ["breath_start", "stop", "breath_end"])
        log.clear()
        run(3.0, 5)
        run(3.0, 5, State.DEATH)                       # dying cuts it at once
        self.assertEqual([x for x in log if x != "hold"], ["breath_start", "stop", "breath_end"])

    def test_dragon_breath_samples_exist_and_loop_overlaps(self):
        import glob
        import os
        import wave

        from xianqi import config
        from xianqi.combat.audio import DuelSound
        from xianqi.combat.engine import DRAGON_BREATH_LOOP

        for name in ("breath_start", "breath_loop", "breath_end"):
            files = glob.glob(os.path.join(config.ASSET_DIR, "sounds", DuelSound.FILES[name][0]))
            self.assertTrue(files, name)
            if name == "breath_loop":
                for p in files:
                    with wave.open(p, "rb") as w:
                        self.assertGreater(w.getnframes() / w.getframerate(), DRAGON_BREATH_LOOP + 0.2)


class CheckZoomTests(unittest.TestCase):
    def test_check_zooms_to_one_framing_and_never_stacks(self):
        from types import SimpleNamespace

        from xianqi.render.world import OrbitCamera
        from xianqi.scenes.game import BOARD_CAM_DIST, CHECK_CAM_DIST, CHECK_CAM_PITCH, GameScene

        cam = OrbitCamera()
        cam.goal_dist, cam.goal_pitch, cam.shake = BOARD_CAM_DIST, 1.05, 0.0
        scene = SimpleNamespace(camera=cam)
        GameScene._trigger_camera_drama(scene, 0.85)
        self.assertAlmostEqual(cam.goal_dist, CHECK_CAM_DIST)
        self.assertAlmostEqual(cam.goal_pitch, CHECK_CAM_PITCH)
        shake = cam.shake
        self.assertGreater(shake, 0.0)
        GameScene._trigger_camera_drama(scene, 0.95)          # a second check: nothing happens
        self.assertAlmostEqual(cam.goal_dist, CHECK_CAM_DIST)
        self.assertEqual(cam.shake, shake)


class HipPlateLegCollisionTests(unittest.TestCase):
    """Hip / skirt plates treat the wearer's own legs as solid: a plate edge pushed into a leg
    capsule swings about its hinge onto the leg's surface instead of passing through."""

    def test_capsule_push(self):
        from xianqi.render.characters import CharacterRig
        hit = CharacterRig._capsule_push((0.05, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, -1.0, 0.0), 0.1, 0.1)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit[0], 0.05, places=5)
        self.assertAlmostEqual(hit[1][0], 0.1, places=5)
        self.assertIsNone(CharacterRig._capsule_push((0.2, 0.0, 0.0), (0, 1, 0), (0, -1, 0), 0.1, 0.1))

    def test_plate_swings_out_of_the_leg_and_stops(self):
        from types import SimpleNamespace

        from raylib import rl as C

        from xianqi.combat.mathx import xform_point
        from xianqi.render.characters import CharacterRig
        rig = SimpleNamespace(_capsule_push=CharacterRig._capsule_push)
        piv = (0.0, 1.0, 0.25)                           # the plate's hinge, in front of the leg
        probes = [(0.0, 0.5, 0.05)]                      # its lower edge, pushed into the leg
        caps = [((0.0, 1.0, 0.0), (0.0, 0.0, 0.0), 0.10, 0.10)]
        st = [0.0, 3.0, 0.0, 2.0, 0.0, 1.0]
        out = CharacterRig._collide_with_legs(rig, C.MatrixIdentity(), piv, probes, caps, st)
        p = xform_point(out, probes[0])
        self.assertGreaterEqual((p[0] ** 2 + p[2] ** 2) ** 0.5, 0.099)      # on or outside the leg
        self.assertEqual((st[1], st[3], st[5]), (0.0, 0.0, 0.0))            # its spring stopped


class AAACombatOverhaulTests(unittest.TestCase):
    """Tests for blocking removal, simultaneous Perfect Parry / Deflect, camera choreography,
    post-FX height fog + SSAO uniforms, K.O. slow-mo, and new dynamic audio recipes."""

    def test_blocking_removed_from_hud_state_and_fighter(self):
        from xianqi.battle.data import stats
        from xianqi.battle.state import default_abilities
        from xianqi.combat.fighter import Intent, State
        from xianqi.game.pieces import Kind

        slots = default_abilities()
        labels = [s.label for s in slots]
        self.assertEqual(labels, ["BASIC", "SPECIAL", "DASH"])
        self.assertNotIn("BLOCK", labels)
        self.assertFalse(hasattr(State, "BLOCK"))
        self.assertFalse(hasattr(Intent(), "block"))
        self.assertFalse(hasattr(stats(Kind.SOLDIER), "block_reduction"))

    def test_simultaneous_attack_triggers_mutual_perfect_parry(self):
        import math

        from xianqi.combat.fighter import Intent
        from xianqi.game.pieces import Kind, Side

        sim = _make_headless_sim(Side.RED, True, red_kind=Kind.SOLDIER, black_kind=Kind.ADVISOR)
        a, b = sim.fighters[Side.RED], sim.fighters[Side.BLACK]
        a.position, b.position = (-0.75, 0.0, 0.0), (0.75, 0.0, 0.0)
        a.yaw, b.yaw = math.pi / 2, -math.pi / 2
        hp_a0, hp_b0 = sim.state.fighters[Side.RED].hp, sim.state.fighters[Side.BLACK].hp

        # Both start attacking on the exact same tick -> Mutual Perfect Parry!
        sim.step(1 / 60, {Side.RED: Intent(light=True), Side.BLACK: Intent(light=True)})
        for _ in range(30):
            sim.step(1 / 60, {})
            if sim.engine.clash_count > 0:
                break

        self.assertEqual(sim.engine.clash_count, 1)
        self.assertEqual(sim.engine.last_parry_winner, -1)
        self.assertEqual(sim.state.fighters[Side.RED].hp, hp_a0)
        self.assertEqual(sim.state.fighters[Side.BLACK].hp, hp_b0)
        self.assertGreater(a.counter_buff_t, 0.0)
        self.assertGreater(b.counter_buff_t, 0.0)
        self.assertTrue(any(ev.get("kind") == "parry" for ev in sim.engine.combat_events))

    def test_reactive_simultaneous_attack_awards_perfect_deflect_and_counter_bonus(self):
        import math

        from xianqi.combat.engine import PARRY_COUNTER_BONUS
        from xianqi.combat.fighter import Intent, State
        from xianqi.game.pieces import Kind, Side

        sim = _make_headless_sim(Side.RED, True, red_kind=Kind.SOLDIER, black_kind=Kind.SOLDIER)
        a, b = sim.fighters[Side.RED], sim.fighters[Side.BLACK]
        a.position, b.position = (-0.75, 0.0, 0.0), (0.75, 0.0, 0.0)
        a.yaw, b.yaw = math.pi / 2, -math.pi / 2

        # RED attacks first; BLACK reacts 75 ms later (inside 140 ms window, outside 45 ms mutual window)
        sim.step(1 / 60, {Side.RED: Intent(light=True)})
        for _ in range(4):
            sim.step(1 / 60, {})
        sim.step(1 / 60, {Side.BLACK: Intent(light=True)})
        for _ in range(30):
            sim.step(1 / 60, {})
            if sim.engine.clash_count > 0:
                break

        self.assertEqual(sim.engine.clash_count, 1)
        self.assertEqual(sim.engine.last_parry_winner, int(Side.BLACK))
        self.assertGreater(b.counter_buff_t, 0.0)
        self.assertEqual(a.state, State.STUN)

        # BLACK's counter hit consumes counter_buff_t and deals +25% bonus crit damage
        sim.engine.combat_events.clear()
        hp_before = sim.state.fighters[Side.RED].hp
        sim.engine.damage(b, a, 20.0)
        self.assertAlmostEqual(hp_before - sim.state.fighters[Side.RED].hp, 20.0 * PARRY_COUNTER_BONUS, places=3)
        self.assertEqual(b.counter_buff_t, 0.0)
        self.assertTrue(any(ev.get("kind") == "hit" and ev.get("crit") for ev in sim.engine.combat_events))

    def test_camera_fov_punch_soft_lock_and_ko_orbit(self):
        from xianqi.battle.camera import ThirdPersonCamera

        cam = ThirdPersonCamera(yaw=0.0)
        cam.kick_fov(-8.0, boom=-0.30, roll_deg=3.0, hold=0.08)
        self.assertLess(cam.fov_kick, -2.0)
        self.assertLess(cam._boom_kick, 0.0)
        self.assertGreater(cam._roll_rad, 0.0)
        for _ in range(4):
            cam.update(1 / 60, (0.0, 0.0, 0.0), 1.0)
        peak_fov = cam.fov_kick
        self.assertLess(peak_fov, -5.0)
        for _ in range(45):
            cam.update(1 / 60, (0.0, 0.0, 0.0), 1.0)
        self.assertGreater(cam.fov_kick, peak_fov)  # smoothly recovers back toward 0

        cam.locked = True
        cam.apply_soft_lock(0.2, (0.0, 0.0, 0.0), (4.0, 0.0, 0.0))
        self.assertGreater(cam.yaw, 0.2)

        cam.apply_ko_orbit(0.5, (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0))
        self.assertLess(cam.cam.fovy, 58.0)

    def test_ko_slowmo_curve_and_post_shader_uniforms_and_audio_recipes(self):
        import os

        from xianqi import config
        from xianqi.battle.duel import DuelDriver
        from xianqi.combat.audio import DuelSound
        from xianqi.render.atmosphere import get_atmosphere, get_board_atmosphere
        from xianqi.render.environment import Env

        drv = DuelDriver(None)
        drv._set_phase("result")
        drv.phase_t = 0.02
        self.assertAlmostEqual(drv.slow, 0.03)
        drv.phase_t = 0.40
        self.assertAlmostEqual(drv.slow, 0.16)
        drv.phase_t = 2.50
        self.assertAlmostEqual(drv.slow, 0.0)

        with open(os.path.join(config.ASSET_DIR, "shaders", "cinematic_post.fs"), "r", encoding="utf-8") as fh:
            src = fh.read()
        for sym in ("u_invVP", "u_heightFogParams", "u_ssaoStrength", "u_hitPulse", "u_aeroSheen"):
            self.assertIn(sym, src)

        for env in (Env.SEA, Env.SKY, Env.LAVA):
            m = get_atmosphere(env)
            mb = get_board_atmosphere(env)
            self.assertGreater(m.post_fog_max, 0.0)
            self.assertGreater(m.aero_sheen, 0.0)
            self.assertLess(mb.post_fog_max, m.post_fog_max)

        for key in ("parry_chime", "telegraph", "telegraph_ult", "armor_hit",
                    "step_wet", "step_rock", "step_marble", "heartbeat", "ko_boom"):
            self.assertIn(key, DuelSound.RECIPES)

    def test_burning_wood_embers_glb_no_duplicate_color_attr(self):
        import json
        import os
        import struct

        from xianqi import config

        path = os.path.join(config.ASSET_DIR, "models", "vfx", "burning_wood_embers.glb")
        with open(path, "rb") as fh:
            magic, _ver, _length = struct.unpack("<4sII", fh.read(12))
            self.assertEqual(magic, b"glTF")
            jlen, jtype = struct.unpack("<I4s", fh.read(8))
            self.assertEqual(jtype, b"JSON")
            jdata = json.loads(fh.read(jlen).decode("utf-8"))
        self.assertGreaterEqual(len(jdata.get("meshes", [])), 5)
        for m in jdata["meshes"]:
            for pr in m["primitives"]:
                attrs = pr["attributes"]
                self.assertIn("COLOR_0", attrs)
                self.assertNotIn("COLOR_1", attrs)

    def test_perf_optimizations_and_fullscreen_helper(self):
        import os

        from xianqi import config
        from xianqi.core.app import App

        self.assertTrue(callable(getattr(App, "toggle_fullscreen", None)))
        self.assertTrue(callable(getattr(App, "is_fullscreen", None)))

        with open(os.path.join(config.ASSET_DIR, "shaders", "cinematic_post.fs"), "r", encoding="utf-8") as fh:
            post_src = fh.read()
        self.assertIn("linEyeZ(", post_src)
        self.assertIn("SSAO6", post_src)

        with open(os.path.join(config.ASSET_DIR, "shaders", "raymarch_fireball.fs"), "r", encoding="utf-8") as fh:
            fb_src = fh.read()
        self.assertIn("Empty-space skip", fb_src)
        self.assertIn("sphereHalf", fb_src)

