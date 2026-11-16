"""Revision 8 (CLAUDE.md 19): skill entities, terrain, pickups and the kit table.
Pure logic: no window or GPU needed."""

import unittest

from xianqi.battle import data
from xianqi.battle.state import BattleState
from xianqi.battle.terrain import TOWER_TOP, Terrain
from xianqi.combat import entities as E
from xianqi.game.pieces import Kind


class TestEntities(unittest.TestCase):
    def test_every_entity_survives_the_network_round_trip(self):
        samples = [E.Zone(0, [1.0, 2.0, 1.2, 10.0, 3.0]), E.Meteor(1, [3.0, -2.0, 1.4]),
                   E.ChariotRun(0, [0.0, 0.0, 0.785, 4]), E.Lasers(1, [0.0, 0.0, 0.0]),
                   E.Bubble(0, [0.0, 0.0, 1.0, 0.0]), E.ForceField(1, [3.5]), E.SpikeWave(0, []),
                   E.Spears(1, [0.3]), E.Bomb(0, [2.0, 2.0]), E.Bolt(1, [0, 1, 0, 1, 0, 0, 20.0, 1]),
                   E.PushField(0, [1.0, 1.0])]
        for ent in samples:
            msg = ent.net()
            back = E.make(msg["k"], msg["o"], msg["a"])
            self.assertIsNotNone(back, msg["k"])
            self.assertEqual(type(back), type(ent))

    def test_unknown_or_malformed_entities_are_ignored(self):
        self.assertIsNone(E.make("nope", 0, []))
        self.assertIsNone(E.make("zone", 0, [1.0]))

    def test_chariot_lane_runs_edge_to_edge_through_the_target(self):
        run = E.ChariotRun(0, [2.0, -3.0, 0.0, 1])
        self.assertAlmostEqual(run.start[0], -E.ARENA, places=3)
        self.assertGreater(run.length, 2 * E.ARENA - 0.1)

    def test_boomerang_spears_go_out_hold_and_come_back(self):
        sp = E.Spears(0, [0.0])
        sp.age = E.SPEAR_OUT
        self.assertAlmostEqual(sp.radius(), E.SPEAR_R)
        sp.age = E.SPEAR_OUT + E.SPEAR_HOLD * 0.5
        self.assertAlmostEqual(sp.radius(), E.SPEAR_R)
        sp.age = sp.total
        self.assertAlmostEqual(sp.radius(), 0.0, places=5)

    def test_meteor_shower_lands_some_near_the_target(self):
        import random
        pts = E.meteor_shower((5.0, 0.0, 5.0), random.Random(1))
        near = [p for p in pts if abs(p[0] - 5.0) < 3 and abs(p[1] - 5.0) < 3]
        self.assertGreaterEqual(len(near), 4)
        self.assertTrue(all(-14.5 <= p[0] <= 14.5 and -14.5 <= p[1] <= 14.5 for p in pts))


class TestTerrain(unittest.TestCase):
    def test_fighters_are_pushed_out_of_walls_and_stand_on_top(self):
        t = Terrain()
        x, z, n = t.resolve(12.4, 0.0, 0.0)              # inside the right side wall
        self.assertFalse(12.1 <= x <= 12.9 and -3.0 <= z <= 3.0)
        self.assertIsNotNone(n)
        self.assertAlmostEqual(t.ground_y(12.5, 0.0, 3.1), 3.0)
        self.assertEqual(t.ground_y(12.5, 0.0, 1.0), 0.0)   # too high to step onto

    def test_walls_are_climbable_from_the_front(self):
        t = Terrain()
        hit = t.wall_ahead(11.6, 0.0, 0.0, 1.0, 0.0)
        self.assertIsNotNone(hit)
        self.assertLess(hit[1][0], -0.9)                      # face normal points back at us

    def test_towers_are_capped(self):
        t = Terrain()
        for i in range(6):
            t.add_tower(i * 1.0, 0.0)
        self.assertEqual(len(t.towers()), 4)
        self.assertAlmostEqual(t.ground_y(5.0, 0.0, 9.0), TOWER_TOP)


class TestPickupsAndKits(unittest.TestCase):
    def test_pills_and_cans_spawn_on_their_own_timers(self):
        st = BattleState.create(Kind.SOLDIER, Kind.ADVISOR, seed=3)
        for _ in range(int(20.5 * 60)):
            st.update(1 / 60)
        kinds = sorted(p.kind for p in st.pickups)
        self.assertEqual(kinds, ["boost", "heal"])

    def test_every_piece_has_a_kit_and_finishers_hit_hardest(self):
        for k in Kind:
            kit = data.kit(k)
            self.assertGreater(kit.damage, 0)
            self.assertEqual(max(kit.combo), kit.combo[-1])
        self.assertGreater(data.kit(Kind.CHARIOT).damage, data.kit(Kind.SOLDIER).damage)


class _DummyAssets:
    def __init__(self):
        self.manifest = {"fps": 30.0}
        self.clips = {"polearm": {"Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                                  "Anim_Combo_1": None, "Anim_Air_Idle": None,
                                  "Anim_Climb": None, "Anim_Climb_Top": None,
                                  "Anim_Climb_Enter": None, "Anim_Climb_Exit": None,
                                  "Anim_Dash": None, "Anim_Jump": None, "Anim_Fall": None},
                      "crossbow": {"Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                                   "Anim_Aim_Hold": None, "Anim_Aim_Walk": None, "Anim_Shoot": None},
                      "cannon": {"Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
                                 "Anim_Cannon_Fire": None, "Anim_Air_Idle": None}}


class _DummyRig:
    def __init__(self, family: str):
        import math
        self.family = family
        self.assets = _DummyAssets()
        self.scale = 1.0
        self.yaw = 0.0
        self.position = (0.0, 0.0, 0.0)
        self.clip = "Anim_Idle"
        self.prev_clip = None
        self.clip_time = 0.0
        self.play_history = []
        self.speed = 1.0
        self.frozen = False
        self.hit_flash = 0.0
        self.weapon_target = 1.0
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
        self.chain_mode = "idle"
        self.weapons = []
        self._math = math

    def bone_world(self, name: str):
        return (self.position[0], self.position[1] + 1.0, self.position[2])

    def flinch(self, strength: float = 1.0) -> None:
        pass

    def play(self, clip: str, restart: bool = True, speed: float = 1.0) -> None:
        if clip == self.clip and not restart:
            return
        self.prev_clip = self.clip
        self.clip = clip
        if restart:
            self.clip_time = 0.0
        self.speed = speed
        self.play_history.append((self.prev_clip, self.clip))

    def blend_loop(self, clip: str) -> None:
        self.play(clip)

    def clip_frame(self) -> float:
        return self.clip_time * 30.0

    def clip_length(self, clip: str | None = None) -> float:
        c = clip or self.clip
        return 24.0 / 60.0 if c in ("Anim_Climb_Enter", "Anim_Climb_Exit") else 1.0

    def clip_done(self) -> bool:
        return self.clip_time >= self.clip_length()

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


class TestFighterFacingAndRayTracing(unittest.TestCase):
    def test_sideways_walk_turns_toward_side_and_attack_snaps_straight(self):
        import math
        from xianqi.combat.fighter import Fighter, Intent, State

        f = Fighter(_DummyRig("polearm"), Kind.GENERAL)
        # Walk sideways (+X) while camera faces straight (+Z, face_yaw = 0.0)
        for _ in range(15):
            f.update(1 / 60, Intent(move=(1.0, 0.0), face_yaw=0.0), None)
        self.assertEqual(f.state, State.RUN)
        self.assertAlmostEqual(f.yaw, math.pi / 2, delta=0.05)

        # Attacking immediately turns back straight toward camera facing (0.0)
        f.update(1 / 60, Intent(move=(1.0, 0.0), light=True, face_yaw=0.0), None)
        self.assertEqual(f.state, State.ATTACK)
        self.assertAlmostEqual(f.yaw, 0.0, places=5)
        self.assertAlmostEqual(f.rig.yaw, 0.0, places=5)

    def test_elephant_bow_aim_turns_back_straight(self):
        import math
        from xianqi.combat.fighter import Fighter, Intent, State

        f = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        for _ in range(15):
            f.update(1 / 60, Intent(move=(-1.0, 0.0), face_yaw=0.0), None)
        self.assertAlmostEqual(f.yaw, -math.pi / 2, delta=0.05)

        # Aiming bow with Elephant snaps back straight
        f.update(1 / 60, Intent(move=(-1.0, 0.0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(f.state, State.AIM)
        self.assertAlmostEqual(f.yaw, 0.0, places=5)
        self.assertAlmostEqual(f.rig.yaw, 0.0, places=5)

    def test_profile_ray_tracing_default(self):
        from xianqi.core.profile import Profile
        p = Profile()
        self.assertTrue(p.ray_tracing)


class TestTerrainLocomotionAndTransitions(unittest.TestCase):
    def test_walk_directly_onto_small_object_without_climbing(self):
        from xianqi.battle.terrain import Box, Terrain
        from xianqi.combat.fighter import Fighter, Intent, State

        t = Terrain(boxes=[Box(1.5, 6.0, -1.0, 1.0, 0.55, "wall")])
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(0.5, 0.0, 0.0), terrain=t)
        for _ in range(45):
            f.update(1 / 60, Intent(move=(1.0, 0.0), face_yaw=0.0), None)
        self.assertNotEqual(f.state, State.CLIMB)
        self.assertGreater(f.position[0], 1.6)
        self.assertAlmostEqual(f.position[1], 0.55, places=2)

    def test_walk_up_and_down_walkable_slope_stays_grounded(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.combat.fighter import Fighter, Intent, State

        # Gentle ~22 degree ramp from x=0 to x=6
        ramp = lambda x, z: max(0.0, min(2.4, x * 0.4))
        t = Terrain(boxes=[], height_fn=ramp)
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(0.0, 0.0, 0.0), terrain=t)
        for _ in range(60):
            f.update(1 / 60, Intent(move=(1.0, 0.0), face_yaw=0.0), None)
        self.assertEqual(f.state, State.RUN)
        self.assertAlmostEqual(f.position[1], ramp(f.position[0], f.position[2]), places=2)
        self.assertGreater(f.position[1], 0.8)

        # Turn around and run downhill: ground-hug keeps fighter planted in RUN (no bounce to AIRBORNE)
        for _ in range(30):
            f.update(1 / 60, Intent(move=(-1.0, 0.0), face_yaw=0.0), None)
        self.assertEqual(f.state, State.RUN)
        self.assertFalse(f.airborne)
        self.assertAlmostEqual(f.position[1], ramp(f.position[0], f.position[2]), places=2)

    def test_steep_cliff_blocks_walking_and_transitions_to_climb_then_vaults(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.combat.fighter import Fighter, Intent, State

        # Steep 63 deg cliff rising at x = 2..4, flattening at x >= 4 at height 4.0m
        def cliff(x, z):
            if x <= 2.0:
                return 0.0
            if x >= 4.0:
                return 4.0
            return (x - 2.0) * 2.0

        t = Terrain(boxes=[], height_fn=cliff)
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.2, 0.0, 0.0), terrain=t)
        climbed = False
        vaulted = False
        for _ in range(260):
            f.update(1 / 60, Intent(move=(1.0, 0.0)), None)
            if f.state == State.CLIMB:
                climbed = True
            elif climbed and f.position[1] >= 3.9:
                vaulted = True
                break
        self.assertTrue(climbed, "Expected fighter to transition to CLIMB on steep cliff")
        self.assertTrue(vaulted, f"Expected fighter to vault ridge crest (pos={f.position}, state={f.state})")
        self.assertGreaterEqual(f.position[1], 3.9)

    def test_high_speed_dash_never_tunnels_through_wall(self):
        from xianqi.battle.terrain import Box, Terrain, FIGHTER_RADIUS
        from xianqi.combat.fighter import Fighter, Intent

        t = Terrain(boxes=[Box(2.0, 2.5, -3.0, 3.0, 3.5, "wall")])
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.2, 0.0, 0.0), terrain=t)
        f.update(1 / 60, Intent(move=(1.0, 0.0), dash=True), None)
        for _ in range(30):
            f.update(1 / 60, Intent(move=(1.0, 0.0)), None)
            self.assertLessEqual(f.position[0], 2.0 - FIGHTER_RADIUS + 0.05)

    def test_coyote_time_allows_jump_right_after_ledge(self):
        from xianqi.battle.terrain import Box, Terrain
        from xianqi.combat.fighter import Fighter, Intent, State

        t = Terrain(boxes=[Box(-2.0, 1.0, -2.0, 2.0, 2.0, "wall")])
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.1, 2.0, 0.0), terrain=t)
        f.ground = 2.0
        # Walk past the edge for 3 frames (~50ms < 120ms coyote time)
        for _ in range(3):
            f.update(1 / 60, Intent(move=(1.0, 0.0)), None)
        # Jump using coyote time: should trigger normal jump (air_jumps == 0), not double jump!
        f.update(1 / 60, Intent(move=(1.0, 0.0), jump=True), None)
        self.assertEqual(f.state, State.AIRBORNE)
        self.assertEqual(f.air_jumps, 0)
        self.assertGreater(f.velocity[1], 8.0)

    def test_climb_enter_and_exit_clips_play_quickly_without_slowing_movement(self):
        import json
        import os
        from xianqi import config
        from xianqi.battle.terrain import Box, Terrain
        from xianqi.combat.fighter import Fighter, Intent, State

        # Every weapon family has valid non-looping Anim_Climb_Enter / Anim_Climb_Exit GLBs
        with open(os.path.join(config.ASSET_DIR, "models", "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        for fam, clips in manifest["clips"].items():
            for cname in ("Anim_Climb_Enter", "Anim_Climb_Exit"):
                self.assertIn(cname, clips, fam)
                meta = clips[cname]
                self.assertFalse(meta["loop"])
                self.assertLessEqual((meta["frames"] - 1) / meta["fps"], 0.40 + 1e-6)
                self.assertTrue(os.path.exists(os.path.join(config.ASSET_DIR, meta["file"])), meta["file"])

        # Runtime state & clip transitions against a climbable wall
        t = Terrain(boxes=[Box(2.0, 6.0, -3.0, 3.0, 3.0, "wall")])
        f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.2, 0.0, 0.0), terrain=t)
        seen_clips = []
        vault_x_start = None
        max_vis_step = 0.0
        prev_vis = f.visual_position
        was_climbing = False
        for _ in range(200):
            f.update(1 / 60, Intent(move=(1.0, 0.0)), None)
            cur_vis = f.visual_position
            step = ((cur_vis[0] - prev_vis[0]) ** 2 + (cur_vis[1] - prev_vis[1]) ** 2 + (cur_vis[2] - prev_vis[2]) ** 2) ** 0.5
            if was_climbing:
                max_vis_step = max(max_vis_step, step)
            was_climbing = f.state == State.CLIMB
            prev_vis = cur_vis
            seen_clips.append((f.state, f.rig.clip))
            if f.rig.clip == "Anim_Climb_Exit" and vault_x_start is None:
                vault_x_start = f.position[0]
            if vault_x_start is not None and f.state == State.RUN and f.rig.clip in ("Anim_Walk", "Anim_Run"):
                break

        clips_only = [c for _, c in seen_clips]
        self.assertIn("Anim_Climb_Enter", clips_only)
        self.assertIn("Anim_Climb", clips_only)
        self.assertIn("Anim_Climb_Exit", clips_only)
        # Anim_Climb_Exit transitions directly from climbing (not through Anim_Idle)
        exit_plays = [p for p in f.rig.play_history if p[1] == "Anim_Climb_Exit"]
        self.assertEqual(len(exit_plays), 1)
        self.assertIn(exit_plays[0][0], ("Anim_Climb", "Anim_Climb_Top"))
        # Anim_Climb_Exit survives IDLE -> RUN transition instead of being cancelled on frame 1
        exit_frames = sum(1 for c in clips_only if c == "Anim_Climb_Exit")
        self.assertGreaterEqual(exit_frames, 20)
        # Camera / visual position never teleports across a climb vault (< 0.25m in one 1/60s step)
        self.assertLess(max_vis_step, 0.25)
        self.assertGreater(f.position[1], 2.9)
        self.assertIn(f.rig.clip, ("Anim_Walk", "Anim_Run"))


class TestCannonUlt(unittest.TestCase):
    def test_cannon_ult_targets_invulnerably_and_drops_fast_burning_bomb(self):
        from xianqi.battle.duel import gate
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import ULT_TARGET_SEC, Fighter, Intent, State
        from xianqi.game.pieces import Side

        self.assertAlmostEqual(ULT_TARGET_SEC, 5.0)

        class _VfxStub:
            def __init__(self):
                self.particles, self.projectiles, self.trails = [], [], {}
                self.nukes, self.burns, self.shockwaves = [], [], []
            def trail(self, *a, **kw): pass
            def flash(self, *a, **kw): pass
            def nuke(self, p, r): self.nukes.append((p, r))
            def explosion(self, *a, **kw): pass

        state = BattleState.create(Kind.CANNON, Kind.SOLDIER, seed=1)
        state.ults[Side.RED].add(100.0)
        cannon = Fighter(_DummyRig("cannon"), Kind.CANNON, position=(-4.0, 0.0, 0.0))
        foe = Fighter(_DummyRig("polearm"), Kind.SOLDIER, position=(3.0, 0.0, 0.0))
        eng = CombatEngine(state, {Side.RED: cannon, Side.BLACK: foe}, _VfxStub(), CameraShake(), authoritative=True)

        # Q enters ULT_TARGET, makes Cannon invulnerable, and freezes movement
        it, acc = gate(state, Side.RED, cannon, Intent(heavy=True, move=(1.0, 0.0)))
        self.assertTrue(acc.get("ULT"))
        cannon.update(1 / 60, it, foe)
        self.assertEqual(cannon.state, State.ULT_TARGET)
        self.assertTrue(cannon.invulnerable)
        self.assertEqual(cannon.rig.clip, "Anim_Idle")
        self.assertEqual(cannon.velocity, (0.0, 0.0, 0.0))

        # Stale buf_light does NOT drop the bomb on its own
        cannon.buf_light = 0.2
        it_no_click, _ = gate(state, Side.RED, cannon, Intent(aim=(3.0, 0.0, 0.0)))
        self.assertFalse(it_no_click.light)

        # LMB drops the bomb at the aimed point without consuming basic cooldown
        it_drop, acc_drop = gate(state, Side.RED, cannon, Intent(light=True, aim=(3.0, 0.0, 0.0)))
        self.assertTrue(it_drop.light)
        self.assertTrue(acc_drop.get("BASIC"))
        cannon.update(1 / 60, it_drop, foe)
        foe.update(1 / 60, Intent(), cannon)
        eng.update(1 / 60)
        self.assertEqual(cannon.state, State.IDLE)
        self.assertFalse(cannon.invulnerable)
        self.assertEqual(cannon.ult_left, 0.0)
        bombs = [e for e in eng.entities if e.kind == "bomb"]
        self.assertEqual(len(bombs), 1)

        # Bomb delay is 1.2s: still falling before 1.2s, detonates at 1.2s with 80 dmg + burn + ground Zone
        self.assertAlmostEqual(E.BOMB_DELAY, 1.2)
        hp_before = state.fighters[Side.BLACK].hp
        for _ in range(70):
            cannon.update(1 / 60, Intent(), foe)
            foe.update(1 / 60, Intent(), cannon)
            eng.update(1 / 60)
        self.assertEqual(state.fighters[Side.BLACK].hp, hp_before)

        for _ in range(4):
            cannon.update(1 / 60, Intent(), foe)
            foe.update(1 / 60, Intent(), cannon)
            eng.update(1 / 60)
        hp_after_blast = state.fighters[Side.BLACK].hp
        self.assertLessEqual(hp_after_blast, hp_before - E.BOMB_DMG)
        self.assertGreater(foe.burn_t, 3.0)
        zones = [e for e in eng.entities if e.kind == "zone"]
        self.assertEqual(len(zones), 1)
        self.assertGreater(zones[0].dps, 0.0)

        # Ground burn + body burn continue ticking damage
        for _ in range(60):
            cannon.update(1 / 60, Intent(), foe)
            foe.update(1 / 60, Intent(), cannon)
            eng.update(1 / 60)
        self.assertLess(state.fighters[Side.BLACK].hp, hp_after_blast)

    def test_cannon_ult_auto_drops_after_5s_timeout(self):
        from xianqi.battle.duel import gate
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.pieces import Side

        class _VfxStub:
            def __init__(self):
                self.particles, self.projectiles, self.trails = [], [], {}
                self.nukes, self.burns, self.shockwaves = [], [], []
            def trail(self, *a, **kw): pass
            def flash(self, *a, **kw): pass
            def nuke(self, p, r): self.nukes.append((p, r))
            def explosion(self, *a, **kw): pass

        state = BattleState.create(Kind.CANNON, Kind.SOLDIER, seed=2)
        state.ults[Side.RED].add(100.0)
        cannon = Fighter(_DummyRig("cannon"), Kind.CANNON, position=(0.0, 0.0, 0.0))
        foe = Fighter(_DummyRig("polearm"), Kind.SOLDIER, position=(5.0, 0.0, 0.0))
        eng = CombatEngine(state, {Side.RED: cannon, Side.BLACK: foe}, _VfxStub(), CameraShake(), authoritative=True)

        it, _ = gate(state, Side.RED, cannon, Intent(heavy=True))
        cannon.update(1 / 60, it, foe)
        self.assertEqual(cannon.state, State.ULT_TARGET)

        # Still targeting before 5.0s
        for _ in range(290):
            cannon.update(1 / 60, Intent(aim=(5.0, 0.0, 0.0)), foe)
            eng.update(1 / 60)
        self.assertEqual(cannon.state, State.ULT_TARGET)
        self.assertEqual([e for e in eng.entities if e.kind == "bomb"], [])

        # Timeout at 5.0s auto-drops the bomb
        for _ in range(15):
            cannon.update(1 / 60, Intent(aim=(5.0, 0.0, 0.0)), foe)
            eng.update(1 / 60)
        self.assertEqual(cannon.state, State.IDLE)
        self.assertEqual(len([e for e in eng.entities if e.kind == "bomb"]), 1)


if __name__ == "__main__":
    unittest.main()
