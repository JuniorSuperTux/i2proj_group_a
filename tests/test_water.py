"""Interactive Sea arena water detection and event-driven wave impulse tests."""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.battle.terrain import Terrain  # noqa: E402
from xianqi.battle.water import MAX_WAVES, ArenaWater  # noqa: E402
from xianqi.game.arena import Arena  # noqa: E402
from xianqi.render.environment import Env  # noqa: E402


def _dummy_fighter(x: float, y: float, z: float, *, vx: float = 0.0, vy: float = 0.0,
                   vz: float = 0.0, airborne: bool = False, state_name: str = "IDLE",
                   clip: str = "Anim_Idle"):
    return SimpleNamespace(
        position=(x, y, z),
        velocity=(vx, vy, vz),
        airborne=airborne,
        knock_t=0.0,
        state=SimpleNamespace(name=state_name),
        rig=SimpleNamespace(clip=clip),
    )


def _dummy_engine():
    return SimpleNamespace(water_steps=[], water_impacts=[], entities=[])


def _dummy_vfx():
    return SimpleNamespace(projectiles=[], arcs=[], shockwaves=[])


class TerrainWaterTests(unittest.TestCase):
    def test_sea_arenas_have_water_zones_and_non_sea_do_not(self):
        t_riv = Terrain.for_arena(Arena.RIVERSIDE, Env.SEA)
        self.assertEqual(t_riv.water_level(0.0, -2.2), -0.10)   # main river trench
        self.assertIsNone(t_riv.water_level(0.0, 0.0))          # central sandbar island
        # Pier top sits well above -0.10 m water
        self.assertIsNone(t_riv.in_water(1.8, 2.0, -2.2))

        t_scar = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.SEA)
        self.assertEqual(t_scar.water_level(-9.5, 6.2), -0.42)  # maelstrom pool
        self.assertIsNone(t_scar.water_level(-10.5, -9.5))      # raised NW plateau

        t_pal = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SEA)
        self.assertEqual(t_pal.water_level(-8.8, -3.4), 0.31)   # West North hydro-pool
        self.assertIsNone(t_pal.water_level(-8.8, 0.0))         # West footbridge
        self.assertIsNone(t_pal.water_level(0.0, 0.0))          # Center sanctuary dais

        # Standing on an Elephant watchtower built in water is dry
        t_pal.add_tower(-8.8, -3.4)
        self.assertIsNone(t_pal.in_water(-8.8, 3.25, -3.4))

        # Non-sea environments have no water
        self.assertIsNone(Terrain.for_arena(Arena.RIVERSIDE, Env.LAVA).water_level(0.0, -2.2))
        self.assertIsNone(Terrain.for_arena(Arena.RIVERSIDE, Env.SKY).water_level(0.0, -2.2))


class ArenaWaterTests(unittest.TestCase):
    def test_standing_still_in_water_produces_no_new_waves(self):
        terrain = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SEA)
        water = ArenaWater()
        f = _dummy_fighter(-8.8, 0.0, -3.4)  # standing motionless inside West-N pool
        eng, vfx = _dummy_engine(), _dummy_vfx()

        for _ in range(180):
            water.update(1.0 / 60.0, terrain, [f], eng, vfx)

        self.assertEqual(len(water.waves), 0)
        self.assertEqual(len(water.pending_splashes), 0)

    def test_stepping_into_water_and_stopping_decays_to_calm(self):
        terrain = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SEA)
        water = ArenaWater()
        eng, vfx = _dummy_engine(), _dummy_vfx()
        # Start on dry floor outside pool, then step into pool
        f = _dummy_fighter(-5.5, 0.0, -3.4, vx=-3.0, state_name="WALK", clip="Anim_Walk")
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertEqual(len(water.waves), 0)

        f.position = (-7.5, 0.0, -3.4)
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertEqual(len(water.waves), 1)

        # Now stand completely still inside the pool for 4 seconds: no new waves, initial decays out
        f.velocity = (0.0, 0.0, 0.0)
        f.state = SimpleNamespace(name="IDLE")
        f.rig = SimpleNamespace(clip="Anim_Idle")
        for _ in range(240):
            water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertEqual(len(water.waves), 0)

    def test_footsteps_and_dash_wake_only_in_water(self):
        terrain = Terrain.for_arena(Arena.RIVERSIDE, Env.SEA)
        water = ArenaWater()
        eng, vfx = _dummy_engine(), _dummy_vfx()
        f = _dummy_fighter(0.0, 0.0, 0.0)
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)

        # Dry land footstep ignored
        eng.water_steps.append((0.0, 0.0, 0.0, 0.8))
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertEqual(len(water.waves), 0)

        # Footstep inside the river trench spawns a wave
        eng.water_steps.append((0.0, -0.10, -2.2, 0.8))
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertEqual(len(water.waves), 1)

        # Dashing across water emits wakes by distance; stopping halts wakes
        f.position = (0.0, -0.10, -2.2)
        f.velocity = (8.0, 0.0, 0.0)
        f.state = SimpleNamespace(name="DASH")
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        before = len(water.waves)
        f.position = (1.0, -0.10, -2.2)
        water.update(1.0 / 60.0, terrain, [f], eng, vfx)
        self.assertGreater(len(water.waves), before)

    def test_trajectory_crossing_water_surface_spawns_wave(self):
        terrain = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.SEA)
        water = ArenaWater()
        eng, vfx = _dummy_engine(), _dummy_vfx()

        proj = SimpleNamespace(pos=(-9.5, 0.8, 6.2), kind="shell", big=1.0, done=False)
        vfx.projectiles.append(proj)
        water.update(1.0 / 60.0, terrain, [], eng, vfx)
        self.assertEqual(len(water.waves), 0)

        # Shell plunges through -0.42 m water surface in the maelstrom pool
        proj.pos = (-9.5, -0.45, 6.2)
        water.update(1.0 / 60.0, terrain, [], eng, vfx)
        self.assertEqual(len(water.waves), 1)

        wa, wb = water.shader_payload()
        self.assertEqual(len(wa), 1)
        self.assertEqual(len(wb), 1)
        self.assertEqual(len(wa[0]), 4)
        self.assertEqual(len(wb[0]), 4)

    def test_wave_ring_buffer_caps_at_max_waves(self):
        water = ArenaWater()
        for i in range(MAX_WAVES + 10):
            water.spawn(float(i) * 0.2, 0.0)
        self.assertEqual(len(water.waves), MAX_WAVES)

    def test_same_frame_water_impact_deduplicates_colocated_shockwaves(self):
        terrain = Terrain.for_arena(Arena.RIVERSIDE, Env.SEA)
        water = ArenaWater()
        eng, vfx = _dummy_engine(), _dummy_vfx()

        # MiniMeteor-style impact: explicit water_impact + 2 shockwaves at the same spot
        eng.water_impacts.append((0.0, -0.10, -2.2, 1.3, 1.1))
        vfx.shockwaves.append([(0.0, -0.08, -2.2), 0.0, 0.6, (255, 150, 60)])
        vfx.shockwaves.append([(0.0, -0.08, -2.2), 0.0, 0.35, (255, 140, 40)])
        water.update(1.0 / 60.0, terrain, [], eng, vfx)
        self.assertEqual(len(water.waves), 1)
        self.assertEqual(len(water.pending_splashes), 1)

        # Standalone shockwave (without explicit water_impact) still splashes normally
        water.waves.clear()
        water.pending_splashes.clear()
        vfx.shockwaves.append([(0.5, -0.08, -2.2), 0.0, 0.6, (255, 150, 60)])
        water.update(1.0 / 60.0, terrain, [], eng, vfx)
        self.assertEqual(len(water.waves), 1)
        self.assertEqual(len(water.pending_splashes), 1)
