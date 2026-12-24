"""Unit tests for Sea rain, backdrop forked lightning, piece_pick audio fix, and all-env ambience."""

from __future__ import annotations

import glob
import math
import os
import struct
import sys
import unittest
import wave

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from xianqi import config
from xianqi.game.arena import Arena
from xianqi.render.atmosphere import apply_lightning_mood, get_atmosphere, get_board_atmosphere, lerp_atmosphere
from xianqi.render.environment import Env
from xianqi.render.rain import _quality_density, sea_lightning_flash, sea_lightning_state
from xianqi.render.rain_audio import (
    EnvAmbience,
    RainAmbience,
    _synth_lava_loop,
    _synth_rain_loop,
    _synth_thunder,
    _synth_wind_loop,
)


class SeaRainTests(unittest.TestCase):
    def test_rain_lens_only_active_in_sea_combat(self) -> None:
        for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
            sea_mood = get_atmosphere(Env.SEA, arena)
            self.assertGreater(sea_mood.rain_lens, 0.2)
            self.assertLessEqual(sea_mood.rain_lens, 1.0)
            self.assertEqual(get_atmosphere(Env.SKY, arena).rain_lens, 0.0)
            self.assertEqual(get_atmosphere(Env.LAVA, arena).rain_lens, 0.0)
        for env in (Env.SEA, Env.SKY, Env.LAVA):
            self.assertEqual(get_board_atmosphere(env).rain_lens, 0.0)

    def test_lerp_atmosphere_interpolates_rain_lens(self) -> None:
        board = get_board_atmosphere(Env.SEA)
        arena = get_atmosphere(Env.SEA, Arena.IMPERIAL_PALACE)
        mid = lerp_atmosphere(board, arena, 0.5)
        self.assertAlmostEqual(mid.rain_lens, 0.5 * arena.rain_lens, places=5)

    def test_sea_lightning_state_bounds_seeds_and_cadence(self) -> None:
        # Sample across 90 seconds (period ~24s) to cover >=3 distinct strikes
        dt = 0.04
        states = [(i * dt, *sea_lightning_state(i * dt)) for i in range(int(90.0 / dt))]
        flashes = [s[1] for s in states]
        seeds = {round(s[2], 4) for s in states}
        self.assertTrue(all(0.0 <= v <= 1.0 for v in flashes))
        self.assertGreater(max(flashes), 0.75, "Backdrop lightning should hit dramatic return-stroke peaks")
        self.assertGreaterEqual(len(seeds), 3, "Each lightning strike should vary bolt azimuth/seed")
        quiet_frac = sum(1 for v in flashes if v < 0.01) / len(flashes)
        self.assertGreater(quiet_frac, 0.90, "Lightning should have long realistic storm intervals")
        self.assertAlmostEqual(sea_lightning_flash(1.23), sea_lightning_state(1.23)[0], places=6)

        # Verify consecutive strikes are separated by at least 14 seconds
        first_peak_time: dict[int, float] = {}
        for t, fl, _seed, sid in states:
            if fl > 0.35 and sid not in first_peak_time:
                first_peak_time[sid] = t
        strike_times = [first_peak_time[k] for k in sorted(first_peak_time)]
        self.assertGreaterEqual(len(strike_times), 3, "Expected at least 3 strikes over 90 seconds")
        for t0, t1 in zip(strike_times, strike_times[1:]):
            self.assertGreaterEqual(t1 - t0, 14.0, f"Thunder interval too short: {t1 - t0:.2f}s")

    def test_apply_lightning_mood_illuminates_world(self) -> None:
        base = get_atmosphere(Env.SEA, Arena.IMPERIAL_PALACE)
        self.assertIs(apply_lightning_mood(base, 0.0, 0.3, 1.0), base)
        lit = apply_lightning_mood(base, 0.95, 0.42, 1.57)
        self.assertGreater(lit.sun_intensity, base.sun_intensity)
        self.assertGreater(lit.sun_color[2], base.sun_color[2])
        self.assertGreater(lit.sky_ambient[2], base.sky_ambient[2])
        self.assertGreater(lit.rim_color[2], base.rim_color[2])
        self.assertAlmostEqual(lit.lightning_flash, 0.95, places=5)
        self.assertAlmostEqual(lit.lightning_seed, 0.42, places=5)
        self.assertAlmostEqual(lit.lightning_az, 1.57, places=5)

    def test_recorded_thunder_assets_present(self) -> None:
        thunders = sorted(glob.glob(os.path.join(config.ASSET_DIR, "sounds", "thunder_*.ogg")))
        self.assertGreaterEqual(len(thunders), 5, "Expected at least 5 recorded thunder OGG variants")
        for path in thunders:
            self.assertGreater(os.path.getsize(path), 20_000, f"{os.path.basename(path)} unexpectedly small")
            with open(path, "rb") as f:
                self.assertEqual(f.read(4), b"OggS", f"{os.path.basename(path)} is not a valid OGG file")

    def test_quality_density_monotonic(self) -> None:
        vals = [_quality_density(t) for t in (0, 1, 2, 3)]
        self.assertEqual(vals, sorted(vals))
        self.assertGreater(vals[0], 0.2)
        self.assertAlmostEqual(vals[-1], 1.0)

    def test_piece_pick_has_no_snare_variant(self) -> None:
        snare_path = os.path.join(config.ASSET_DIR, "sounds", "piece_pick_01.wav")
        self.assertFalse(os.path.exists(snare_path), "Snare-like piece_pick_01.wav must be removed")
        picks = sorted(glob.glob(os.path.join(config.ASSET_DIR, "sounds", "piece_pick_0*.wav")))
        self.assertGreaterEqual(len(picks), 4)
        for p in picks:
            with wave.open(p, "rb") as w:
                sr = w.getframerate()
                n = w.getnframes()
                ch = w.getnchannels()
                samples = struct.unpack(f"<{n * ch}h", w.readframes(n))[::ch]
            cut = min(n - 1, int(sr * 0.03))
            diff_rms = math.sqrt(sum((samples[i] - samples[i - 1]) ** 2 for i in range(cut + 1, n)) / max(n - cut - 1, 1))
            self.assertLess(diff_rms, 120.0, f"{os.path.basename(p)} has snare-like high-frequency tail rattle")

    def test_all_environment_ambience_and_thunder_waveforms(self) -> None:
        for name, fn in (
            ("sea_rain", _synth_rain_loop),
            ("lava_magma", _synth_lava_loop),
            ("sky_wind", _synth_wind_loop),
        ):
            buf = fn()
            self.assertGreater(len(buf), 44100, f"{name} loop too short")
            self.assertTrue(all(math.isfinite(s) for s in buf), f"{name} contains non-finite samples")
            peak = max(abs(s) for s in buf)
            self.assertGreater(peak, 0.05, f"{name} is silent")
            self.assertLess(abs(buf[0] - buf[-1]), peak * 0.45, f"{name} loop seam is discontinuous")

        thunder = _synth_thunder(seed=707)
        self.assertGreater(len(thunder), 22050)
        self.assertTrue(all(math.isfinite(s) for s in thunder))
        self.assertGreater(max(abs(s) for s in thunder), 0.05)

    def test_env_ambience_safe_without_audio_device(self) -> None:
        self.assertIs(RainAmbience, EnvAmbience)
        amb = EnvAmbience()
        for env in (Env.SEA, Env.LAVA, Env.SKY):
            amb.set_env(env, 0.3, lightning=0.9 if env is Env.SEA else 0.0, strike_id=1)
            amb.update(0.05)
        amb.set_env(None, 0.0)
        amb.update(0.05)
        amb.unload()

    def test_sky_snow_quality_density_and_shaders(self) -> None:
        from xianqi import config
        from xianqi.render.snow import snow_quality_density

        vals = [snow_quality_density(tier) for tier in range(4)]
        self.assertEqual(vals, sorted(vals))
        self.assertGreater(vals[0], 0.2)
        self.assertLess(vals[0], vals[3])
        self.assertAlmostEqual(vals[3], 1.0, places=5)

        vs_path = os.path.join(config.SHADER_DIR, "snow_flake.vs")
        fs_path = os.path.join(config.SHADER_DIR, "snow_flake.fs")
        with open(vs_path, encoding="utf-8") as fh:
            vs_src = fh.read()
        with open(fs_path, encoding="utf-8") as fh:
            fs_src = fh.read()
        self.assertIn("uniform int u_quality;", vs_src)
        self.assertIn("uniform int u_quality;", fs_src)
        self.assertIn("uniform int u_hdrMode;", fs_src)
        self.assertIn("u_flutterAmp", vs_src)

    def test_board_snow_accumulation_carving_ridges_and_refill(self) -> None:
        import numpy as np
        from xianqi import config
        from xianqi.render import layout
        from xianqi.render.board_snow import BoardSnowField, SNOW_BOUNDS

        field = BoardSnowField(seed=42)
        wx, wz = layout.world_xz(4, 2)  # center of Red plateau
        ix = int(round((wx - SNOW_BOUNDS[0]) * SNOW_BOUNDS[2] * (field.w - 1)))
        iz = int(round((wz - SNOW_BOUNDS[1]) * SNOW_BOUNDS[3] * (field.h - 1)))

        # Initial board starts with tasteful patchy dusting in center & thicker drifts near outer edges
        d0 = float(field.depth[iz, ix])
        ex, ez = layout.world_xz(0, 0)
        eix = int(round((ex - SNOW_BOUNDS[0]) * SNOW_BOUNDS[2] * (field.w - 1)))
        eiz = int(round((ez - SNOW_BOUNDS[1]) * SNOW_BOUNDS[3] * (field.h - 1)))
        self.assertGreater(d0, 0.05)
        self.assertGreater(float(field.depth[eiz, eix]), d0)
        for _ in range(120):
            field.step(0.1, [], quality_tier=3)
        d_accum = float(field.depth[iz, ix])
        self.assertGreater(d_accum, d0)

        # Piece sliding across snow carves a clear trench AND pushes up side ridges
        sx0, sz0 = layout.world_xz(2, 2)
        sx1, sz1 = layout.world_xz(6, 2)
        disp = field.carve_segment(sx0, sz0, sx1, sz1, radius=0.44, strength=0.95)
        self.assertGreater(disp, 0.05)
        d_carved = float(field.depth[iz, ix])
        self.assertLess(d_carved, d_accum * 0.25)

        # Side ridge (~0.50 m perpendicular to track) rises above neutral 0.5
        iz_rim = int(round(((wz + 0.50) - SNOW_BOUNDS[1]) * SNOW_BOUNDS[3] * (field.h - 1)))
        self.assertGreater(float(field.ridge[iz_rim, ix]), 0.52)

        # Continued snowfall gradually refills the carved track
        for _ in range(200):
            field.step(0.1, [], quality_tier=2)
        self.assertGreater(float(field.depth[iz, ix]), d_carved + 0.02)

        # Shaders expose u_snowStrength and u_snowMap cleanly
        with open(os.path.join(config.SHADER_DIR, "arena_pbr.fs"), encoding="utf-8") as fh:
            arena_src = fh.read()
        with open(os.path.join(config.SHADER_DIR, "wood_pbr.fs"), encoding="utf-8") as fh:
            wood_src = fh.read()
        self.assertIn("uniform float u_snowStrength;", arena_src)
        self.assertIn("uniform sampler2D u_snowMap;", wood_src)
        self.assertIn("uniform float u_snowStrength;", wood_src)


if __name__ == "__main__":
    unittest.main()
