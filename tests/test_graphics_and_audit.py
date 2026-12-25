"""Regression tests for graphics quality compliance, shader integrity, and codebase audit fixes."""

from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi import config
from xianqi.battle import data
from xianqi.battle.duel import HostDriver
from xianqi.battle.terrain import Box, Terrain
from xianqi.battle.water import ArenaWater
from xianqi.combat.fighter import Fighter, Intent, State
from xianqi.core.quality import PRESETS
from xianqi.game import Kind, Match, Move, Side
from xianqi.game.match import attacker_loses
from xianqi.net import protocol as P
from xianqi.net.discovery import LobbyBrowser
from xianqi.net.link import HostLink
from xianqi.render.debris import DebrisSystem
from xianqi.render.environment import Env
from xianqi.render.splash import MAX_DROPLETS, MAX_PUFFS, SplashSystem


class _FakeSession:
    def __init__(self):
        self.sent = []
        self.connected = True
        self.ping_ms = 5
        self.resume_token = ""

    def send(self, msg, reliable=True):
        self.sent.append((msg, reliable))
        return True

    def flush(self):
        pass

    def poll(self):
        return []

    def close(self):
        pass


class _DummyRig:
    scale = 1.0
    family = "sword"
    clip = "Anim_Idle"
    clip_time = 0.0
    speed = 1.0
    yaw = 0.0
    position = (0.0, 0.0, 0.0)
    visible = True
    shatter = 0.0
    hit_flash = 0.0
    weapon_alpha = 1.0
    weapon_target = 1.0
    special_pose = False
    frozen = False
    leg_w = 0.0
    pitch_w = 0.0
    aim_pitch = 0.0
    leg_clip = "Anim_Walk"
    leg_time = 0.0
    leg_speed = 1.0
    roll = 0.0
    spin_axis = (0.0, 1.0, 0.0)
    parry_glow = 0.0
    parry_color = (1.0, 1.0, 1.0)
    foot_ik_terrain = None
    weapons = ()

    def __init__(self):
        self.assets = SimpleNamespace(clips={"sword": {"Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                                                       "Anim_Dash": None, "Anim_Combo_1": None, "Anim_Climb": None}})

    def play(self, clip, restart=True, speed=1.0):
        self.clip = clip
        self.speed = speed
        if restart:
            self.clip_time = 0.0

    def blend_loop(self, clip):
        self.clip = clip

    def clip_frame(self):
        return self.clip_time * 30.0

    def clip_length(self, clip):
        return 1.0

    def clip_done(self):
        return False

    def forward(self):
        return (0.0, 0.0, 1.0)

    def set_transform(self, pos, yaw):
        self.position = pos
        self.yaw = yaw

    def update_pose(self, dt):
        self.clip_time += dt * self.speed

    def update_attachments(self, dt):
        pass


class GraphicsComplianceTests(unittest.TestCase):
    def test_fxaa_default_matches_high_preset(self):
        self.assertEqual(config.FXAA_DEFAULT, PRESETS["high"].default_fxaa)

    def test_arena_water_shader_payload_respects_max_waves(self):
        w = ArenaWater()
        for i in range(20):
            w.spawn(float(i) * 0.5, 0.0, amplitude=0.1, duration=5.0)
        wa_low, wb_low = w.shader_payload(max_waves=8)
        wa_full, wb_full = w.shader_payload(max_waves=20)
        self.assertEqual(len(wa_low), 8)
        self.assertEqual(len(wb_low), 8)
        self.assertEqual(len(wa_full), 20)
        self.assertEqual(len(wb_full), 20)

    def test_debris_shatter_scales_with_quality_tier(self):
        counts = []
        for tier in (0, 1, 2, 3):
            ds = DebrisSystem(Env.SEA)
            ds.shatter((0.0, 0.5, 0.0), (1.0, 0.0, 0.0), Side.RED, rng=random.Random(42), quality_tier=tier)
            counts.append(len(ds.splinters))
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])
        self.assertLessEqual(counts[2], counts[3])

    def test_splash_system_caps_particles_and_scales_quality(self):
        s_low = SplashSystem(Env.SEA)
        s_low.quality_tier = 0
        s_hi = SplashSystem(Env.SEA)
        s_hi.quality_tier = 3
        s_low.impact(0.0, 0.0, 1.0)
        s_hi.impact(0.0, 0.0, 1.0)
        self.assertLess(len(s_low.droplets), len(s_hi.droplets))
        for _ in range(40):
            s_hi.impact(0.0, 0.0, 1.0)
        self.assertLessEqual(len(s_hi.droplets), MAX_DROPLETS)
        s_sky = SplashSystem(Env.SKY)
        s_sky.quality_tier = 3
        for _ in range(40):
            s_sky.impact(0.0, 0.0, 1.0)
        self.assertLessEqual(len(s_sky.puffs), MAX_PUFFS)

    def test_all_shaders_exist_and_have_valid_version_and_braces(self):
        shader_dir = os.path.join(config.ASSET_DIR, "shaders")
        self.assertFalse(os.path.exists(os.path.join(shader_dir, "gale_refraction.fs")))
        files = [f for f in os.listdir(shader_dir) if f.endswith((".vs", ".fs"))]
        self.assertGreaterEqual(len(files), 60)
        for name in files:
            with open(os.path.join(shader_dir, name), "r", encoding="utf-8") as fh:
                src = fh.read()
            self.assertIn("#version 330", src, f"{name} missing #version 330")
            self.assertEqual(src.count("{"), src.count("}"), f"{name} unbalanced braces")
            # GLSL 330 reserves noise1/2/3/4 built-ins; redefining them breaks macOS Apple OpenGL 3.3 Core.
            self.assertIsNone(
                re.search(r"\b(?:float|vec2|vec3|vec4)\s+noise[1-4]\s*\(", src),
                f"{name} redefines reserved GLSL built-in noise1..4",
            )

        validator = shutil.which("glslangValidator")
        if validator:
            for name in sorted(files):
                stage = "vert" if name.endswith(".vs") else "frag"
                res = subprocess.run(
                    [validator, "-S", stage, os.path.join(shader_dir, name)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, f"glslangValidator failed on {name}:\n{res.stdout}\n{res.stderr}")

        quality_shaders = (
            "wood_pbr.fs", "lava.fs", "sky_clouds.fs", "river_water.fs", "arena_water.fs",
            "lava_pit.fs", "flame.fs", "burning_wood.fs", "mist_transition.fs",
            "raymarch_fireball.fs", "raymarch_field.fs", "barrier_holo.fs", "barrier_build.fs",
            "back_emblem.fs", "emblem_charm.fs", "low_hp_vignette.fs",
            "showcase_ground.fs", "dark_void.fs", "dark_void_nebula.fs", "cinematic_post.fs",
            "clock_metal.fs", "clock_display.fs", "clock_lava_dial.fs", "snow_flake.fs",
            "aero_panel.fs",
        )
        for name in quality_shaders:
            with open(os.path.join(shader_dir, name), "r", encoding="utf-8") as fh:
                src = fh.read()
            self.assertIn("uniform int u_quality;", src, f"{name} missing u_quality uniform")


class AuditBugFixTests(unittest.TestCase):
    def test_host_link_rejects_forged_duel_lost_suffix_and_unsolicited_rematch_accept(self):
        sess = _FakeSession()
        link = HostLink(sess, None, {Side.RED: "Host", Side.BLACK: "Guest"}, "sea")
        # Advance 1 ply so it's Black's turn
        link.submit_move(Move(0, 3, 0, 4))
        self.assertEqual(link.match.ply, 1)
        # Guest tries to forge a duel-lost code directly via MOVE_REQ
        sess.sent.clear()
        link._handle({"t": P.T.MOVE_REQ, "mv": "1710L", "ply": 1})
        self.assertEqual(link.match.ply, 1)
        self.assertTrue(any(m.get("t") == P.T.MOVE_REJECT for m, _ in sess.sent))
        # Guest sends unsolicited REMATCH_ACCEPT without host requesting rematch
        link._handle({"t": P.T.REMATCH_ACCEPT})
        self.assertEqual(link.match.ply, 1)

    def test_host_driver_missile_speed_budget_covers_missile_speed(self):
        f = SimpleNamespace(state=State.MISSILE)
        self.assertGreater(HostDriver._max_guest_speed(f), data.MISSILE_SPEED)

    def test_lobby_browser_tolerates_malformed_host_side(self):
        browser = LobbyBrowser.__new__(LobbyBrowser)
        browser.lobbies = {}
        payload = (
            f'{{"g":"{P.GAME_ID}","v":{P.PROTOCOL_VERSION},"id":"abc","name":"Test",'
            f'"port":47800,"players":1,"state":"open","host_side":"not_an_int"}}'
        ).encode("utf-8")
        browser._ingest(payload, "192.168.1.5", 10.0)
        self.assertIn("abc", browser.lobbies)
        self.assertEqual(browser.lobbies["abc"].host_side, 0)

    def test_match_duel_lost_resets_no_capture_counter(self):
        m = Match()
        m.apply(Move(0, 3, 0, 4))
        self.assertEqual(m.plies_since_capture, 1)
        # Black cannon captures Red horse at (1, 0)? Use Red cannon capture at (1, 2) -> (1, 9) after Black quiet move
        m.apply(Move(0, 6, 0, 5))
        self.assertEqual(m.plies_since_capture, 2)
        rec = m.apply(Move(1, 2, 1, 9), resolver=attacker_loses)
        self.assertTrue(rec.duel_lost)
        self.assertEqual(m.plies_since_capture, 0)

    def test_dash_cancel_near_wall_is_not_hijacked_by_climb(self):
        wall = Box(-2.0, 2.0, 1.0, 2.0, 4.0, "wall")
        ter = Terrain(boxes=[wall])
        f = Fighter(_DummyRig(), Kind.SOLDIER, position=(0.0, 0.0, 0.5), yaw=0.0, terrain=ter)
        f.start_dash((0.0, 1.0))
        self.assertEqual(f.state, State.DASH)
        # Press attack while holding forward into the wall during a dash -> must dash-cancel into ATTACK, not CLIMB
        f.update(1 / 60, Intent(move=(0.0, 1.0), light=True), None)
        self.assertEqual(f.state, State.ATTACK)


if __name__ == "__main__":
    unittest.main()
