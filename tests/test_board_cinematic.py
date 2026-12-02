"""Unit tests for cinematic board atmosphere presets, morphing, and lighting helpers."""

from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from xianqi.game.arena import Arena
from xianqi.game.pieces import Side
from xianqi.net import protocol as P
from xianqi.render.atmosphere import (
    get_atmosphere,
    get_board_atmosphere,
    get_board_lights,
    lerp_atmosphere,
)
from xianqi.render.debris import DebrisSystem
from xianqi.render.environment import Env


class BoardCinematicTests(unittest.TestCase):
    def test_board_atmosphere_presets_valid(self) -> None:
        for env in (Env.SEA, Env.SKY, Env.LAVA):
            preset = get_board_atmosphere(env)
            sx, sy, sz = preset.sun_dir
            self.assertAlmostEqual(math.sqrt(sx * sx + sy * sy + sz * sz), 1.0, places=4)
            self.assertGreater(sy, 0.2, f"{env} board sun should stay elevated for legible shadows")
            self.assertEqual(preset.sky_tex_key, env.value)
            self.assertGreater(preset.bloom_intensity, 0.0)
            self.assertGreater(preset.exposure, 0.5)

    def test_lerp_atmosphere_endpoints_and_midpoint(self) -> None:
        for env in (Env.SEA, Env.SKY, Env.LAVA):
            a = get_board_atmosphere(env)
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                b = get_atmosphere(env, arena)
                at0 = lerp_atmosphere(a, b, 0.0)
                at1 = lerp_atmosphere(a, b, 1.0)
                mid = lerp_atmosphere(a, b, 0.5)
                self.assertEqual(at0, a)
                self.assertEqual(at1, b)
                sx, sy, sz = mid.sun_dir
                self.assertAlmostEqual(math.sqrt(sx * sx + sy * sy + sz * sz), 1.0, places=4)
                self.assertAlmostEqual(mid.exposure, 0.5 * (a.exposure + b.exposure), places=5)
                self.assertAlmostEqual(mid.bloom_intensity, 0.5 * (a.bloom_intensity + b.bloom_intensity), places=5)
                self.assertEqual(mid.sky_tex_key, env.value)

    def test_board_lights_eight_corner_lanterns(self) -> None:
        for env in (Env.SEA, Env.SKY, Env.LAVA):
            pos, col = get_board_lights(env, t=1.5, scale=1.0)
            self.assertEqual(len(pos), 8)
            self.assertEqual(len(col), 8)
            for (x, y, z, rad), (r, g, b, inten) in zip(pos, col):
                self.assertGreater(rad, 1.0)
                self.assertGreater(inten, 0.0)
                self.assertGreaterEqual(y, 0.0)
            # Zero scale cleanly suppresses corner lights during duel handoff
            p0, c0 = get_board_lights(env, t=1.5, scale=0.0)
            self.assertEqual(p0, [])
            self.assertEqual(c0, [])

    def test_welcome_carries_host_battlefield_env(self) -> None:
        msg = P.welcome(1, "Host", env="lava")
        self.assertEqual(msg["env"], "lava")
        decoded = P.decode(P.encode(msg))
        self.assertEqual(decoded["env"], "lava")
        # Legacy callers omitting env stay backward-compatible
        legacy = P.welcome(1, "Host")
        self.assertNotIn("env", legacy)

    def test_debris_shatter_has_large_and_varied_broken_chunks(self) -> None:
        import random
        debris = DebrisSystem(Env.SEA)
        debris.shatter((4.0, 0.0, -2.0), (1.2, 0.0, -1.0), Side.RED, rng=random.Random(123))
        self.assertGreaterEqual(len(debris.splinters), 16)
        max_w = max(s.size[0] for s in debris.splinters)
        min_w = min(s.size[0] for s in debris.splinters)
        self.assertGreater(max_w, 0.22, "Large broken chess-piece chunks should be present")
        self.assertLess(min_w, 0.12, "Smaller wood splinters should also be present")
        self.assertGreaterEqual(len({s.shape for s in debris.splinters}), 4, "Shards should use varied irregular shapes")


if __name__ == "__main__":
    unittest.main()
