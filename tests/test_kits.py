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

    def test_every_piece_has_a_kit(self):
        for k in Kind:
            kit = data.kit(k)
            self.assertGreater(min(kit.hits), 0)
            self.assertGreater(kit.ult, 0)

    def test_soldier_ult_hits_once_and_cannon_special_fires_three_shells(self):
        from types import SimpleNamespace as NS
        from xianqi.combat.engine import CombatEngine
        from xianqi.combat.fighter import Fighter, State
        rig = _DummyRig("sword")
        rig.forward = lambda: (0.0, 0.0, 1.0)
        f = Fighter(rig, Kind.SOLDIER)
        foe = NS(position=(0.0, 0.0, 2.0), state=State.IDLE, velocity=(0.0, 0.0, 0.0))
        hits = []
        eng = CombatEngine.__new__(CombatEngine)
        eng.vfx = NS(slash_residue=lambda *a, **k: None)
        eng.shake = NS(kick=lambda *a: None)
        eng._waves, eng.authoritative, eng.state = [], True, NS(finished=False)
        eng.opponent = lambda _f: foe
        eng.damage = lambda a, b, amount, **k: hits.append(amount) or True
        eng._pawn_slice(f, foe, State.ULT_CAST, 0)
        foe.position = (0.0, 0.0, 6.0)                       # thrown into the path of the wave
        for _ in range(60):
            eng._update_waves(1 / 60)
        self.assertEqual(hits, [data.kit(Kind.SOLDIER).ult])

        can = Fighter(_DummyRig("cannon"), Kind.CANNON)
        can.state = State.SPECIAL
        self.assertEqual(len(can.windows()), 3)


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
        from xianqi.combat.fighter import BOW_HOLD_THRESHOLD, Fighter, Intent, State

        f = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        for _ in range(15):
            f.update(1 / 60, Intent(move=(-1.0, 0.0), face_yaw=0.0), None)
        self.assertAlmostEqual(f.yaw, -math.pi / 2, delta=0.05)

        # Holding aim past BOW_HOLD_THRESHOLD with Elephant snaps back straight into State.AIM
        steps = int(BOW_HOLD_THRESHOLD * 60) + 2
        for i in range(steps):
            f.update(1 / 60, Intent(move=(-1.0, 0.0), light=(i == 0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(f.state, State.AIM)
        self.assertAlmostEqual(f.yaw, 0.0, places=5)
        self.assertAlmostEqual(f.rig.yaw, 0.0, places=5)

    def test_elephant_click_shoots_without_aiming_and_hold_enters_aim(self):
        from xianqi.combat.fighter import BOW_HOLD_THRESHOLD, Fighter, Intent, State

        # Case 1: Quick click (press & release < BOW_HOLD_THRESHOLD) fires directly without entering State.AIM
        f = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        f.update(1 / 60, Intent(light=True, light_held=True, face_yaw=0.0), None)
        self.assertNotEqual(f.state, State.AIM)
        for _ in range(3):
            f.update(1 / 60, Intent(light_held=True, face_yaw=0.0), None)
            self.assertNotEqual(f.state, State.AIM)
        # Release early -> immediate hip-fire State.SHOOT with aimed_shot=False
        f.update(1 / 60, Intent(light_held=False, face_yaw=0.0), None)
        self.assertEqual(f.state, State.SHOOT)
        self.assertFalse(f.aimed_shot)
        self.assertAlmostEqual(f.shot_charge, 0.0, places=5)

        # Case 2: Single-frame tap (light=True, light_held=False) fires immediately
        f2 = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        f2.update(1 / 60, Intent(light=True, light_held=False, face_yaw=0.0), None)
        self.assertEqual(f2.state, State.SHOOT)
        self.assertFalse(f2.aimed_shot)

        # Case 3: Holding >= BOW_HOLD_THRESHOLD enters State.AIM with aimed_shot=True
        f3 = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        steps = int(BOW_HOLD_THRESHOLD * 60) + 2
        for i in range(steps):
            f3.update(1 / 60, Intent(light=(i == 0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(f3.state, State.AIM)
        self.assertTrue(f3.aimed_shot)

    def test_elephant_bow_aim_pitches_torso_and_syncs_charge(self):
        from xianqi.combat.fighter import Fighter, Intent, State

        f = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT)
        # Hold LMB past BOW_HOLD_THRESHOLD aiming upward: bow pitch tilts upward and charge rises
        for i in range(42):
            f.update(1 / 60, Intent(light=(i == 0), light_held=True, face_yaw=0.0, aim=(0.0, 5.0, 6.0)), None)
        self.assertEqual(f.state, State.AIM)
        self.assertTrue(f.rig.bow_drawn)
        self.assertGreater(f.rig.bow_charge, 0.30)
        self.assertGreater(f.rig.pitch_w, 0.8)
        self.assertLess(f.rig.aim_pitch, -0.3)

    def test_elephant_aim_while_moving_plays_transition_without_snapping(self):
        from xianqi.combat.fighter import BOW_HOLD_THRESHOLD, Fighter, Intent, State

        rig = _DummyRig("crossbow")
        rig.assets.clips["crossbow"]["Anim_Aim_Enter"] = None
        rig.clip_length = lambda clip=None: (15.0 / 60.0) if (clip or rig.clip) == "Anim_Aim_Enter" else 1.0
        f = Fighter(rig, Kind.ELEPHANT)
        # Run first while holding movement input
        for _ in range(15):
            f.update(1 / 60, Intent(move=(1.0, 0.0), face_yaw=0.0), None)
        self.assertEqual(f.state, State.RUN)

        # Hold aim past BOW_HOLD_THRESHOLD while STILL moving: must play Anim_Aim_Enter cleanly
        steps = int(BOW_HOLD_THRESHOLD * 60) + 2
        for i in range(steps):
            f.update(1 / 60, Intent(move=(1.0, 0.0), light=(i == 0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(f.state, State.AIM)
        self.assertEqual(rig.clip, "Anim_Aim_Enter")
        for _ in range(5):
            f.update(1 / 60, Intent(move=(1.0, 0.0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(rig.clip, "Anim_Aim_Enter")
        self.assertGreater(rig.leg_w, 0.1)

        # Once Anim_Aim_Enter finishes (~0.25s), smoothly hands off to Anim_Aim_Walk while moving
        for _ in range(15):
            f.update(1 / 60, Intent(move=(1.0, 0.0), light_held=True, face_yaw=0.0), None)
        self.assertEqual(rig.clip, "Anim_Aim_Walk")

    def test_elephant_three_hit_bow_combo_spread_and_faster_charge(self):
        from xianqi.battle.state import BattleState
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import CHARGE_MAX, Fighter, Intent, State
        from xianqi.game.pieces import Side

        self.assertAlmostEqual(CHARGE_MAX, 0.9, places=5)

        rig = _DummyRig("crossbow")
        for c in ("Anim_Bow_Combo_1", "Anim_Bow_Combo_2", "Anim_Bow_Combo_3"):
            rig.assets.clips["crossbow"][c] = None
        rig.clip_length = lambda clip=None: 0.30
        rig.hurt_spheres = lambda: []
        rig.weapon_obbs = lambda s=1.0: []
        foe_rig = _DummyRig("polearm")
        foe_rig.hurt_spheres = lambda: [((0.0, 1.0, 20.0), 0.5)]
        foe_rig.weapon_obbs = lambda s=1.0: []
        f = Fighter(rig, Kind.ELEPHANT)
        foe = Fighter(foe_rig, Kind.CHARIOT, position=(0.0, 0.0, 20.0))
        bs = BattleState.create(Kind.ELEPHANT, Kind.CHARIOT, attacker_side=Side.RED, local_side=Side.RED)

        class _VFX:
            def __init__(self):
                self.bursts = 0
                self.muzzles = 0
                self.burns = []
                self.projectiles = []
                self.particles = []
            def trail(self, *a, **k): pass
            def muzzle(self, *a, **k): self.muzzles += 1
            def bow_burst(self, *a, **k): self.bursts += 1
            def hit_sparks(self, *a, **k): pass
            def spark(self, *a, **k): pass
            def flash(self, *a, **k): pass
            def blood(self, *a, **k): pass
            def shockwave(self, *a, **k): pass
            def clash(self, *a, **k): pass
            def dust(self, *a, **k): pass
            def shatter(self, *a, **k): pass

        vfx = _VFX()
        shake = CameraShake()
        eng = CombatEngine(bs, {Side.RED: f, Side.BLACK: foe}, vfx, shake, None, authoritative=True)

        # Rapid 3-hit continuous click combo -> distinct clips, tight 3-arrow triangle on hit 3, NO shake!
        clips_seen = []
        bolts_per_step = []
        last_bolts = []
        for step in range(3):
            eng.entities.clear()
            f.update(1 / 60, Intent(light=True, light_held=False, face_yaw=0.0, aim=(0.0, 1.2, 20.0)), foe)
            self.assertEqual(f.state, State.SHOOT)
            self.assertFalse(f.aimed_shot)
            self.assertEqual(f.combo_step, step)
            clips_seen.append(rig.clip)
            for _ in range(25):
                f.update(1 / 60, Intent(face_yaw=0.0, aim=(0.0, 1.2, 20.0)), foe)
                eng.update(1 / 60)
                if f.state != State.SHOOT:
                    break
            step_bolts = [e for e in eng.entities if e.kind == "bolt"]
            bolts_per_step.append(len(step_bolts))
            last_bolts = step_bolts

        self.assertEqual(clips_seen, ["Anim_Bow_Combo_1", "Anim_Bow_Combo_2", "Anim_Bow_Combo_3"])
        self.assertEqual(bolts_per_step, [1, 1, 3])
        # Verify tight triangle: top arrow higher than bottom two, bottom two symmetric horizontally
        ys = [b.p[1] for b in last_bolts]
        xs = [b.p[0] for b in last_bolts]
        self.assertGreater(ys[0], ys[1])
        self.assertGreater(ys[0], ys[2])
        self.assertAlmostEqual(ys[1], ys[2], delta=0.02)
        self.assertGreater(abs(xs[1] - xs[2]), 0.05)
        self.assertLess(abs(xs[1] - xs[2]), 0.9)
        # No camera shake on normal 3rd combo attack
        self.assertEqual(shake.amp, 0.0)

    def test_camera_zoom_min_and_elephant_tutorial_meta(self):
        from xianqi.battle.camera import BASE_DIST, ZOOM_MIN
        from xianqi.ui.skill_showcase import SHOWCASE_META

        self.assertLessEqual(ZOOM_MIN, 0.6)
        self.assertLess(ZOOM_MIN, BASE_DIST * 0.4)
        basic_info = SHOWCASE_META[Kind.ELEPHANT]["skills"][0]
        self.assertIn("3-shot", basic_info["desc"].lower())
        self.assertIn("triangle", basic_info["desc"].lower())

    def test_profile_ray_tracing_default(self):
        from xianqi.core.profile import Profile
        p = Profile()
        self.assertTrue(p.ray_tracing)
        self.assertTrue(p.rt_half_res)

    def test_profile_rt_half_res_roundtrip(self):
        import json, os, tempfile
        from xianqi.core.profile import Profile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            p = Profile(name="x", rt_half_res=False, hdr=True)
            p.save(path)
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertFalse(saved["rt_half_res"])
            self.assertTrue(saved["hdr"])
            loaded = Profile.load(path)
            self.assertFalse(loaded.rt_half_res)
            self.assertTrue(loaded.hdr)
            self.assertFalse(Profile().hdr)

    def test_hdr_edid_and_controller_safe_on_sdr(self):
        from xianqi.core.hdr import SystemHDRController, _edid_supports_hdr
        # Empty / SDR EDID returns False
        self.assertFalse(_edid_supports_hdr(b"\x00" * 256))
        # Synthetic CTA-861 EDID with HDR Static Metadata block (extended tag 0x06, PQ bit 0x04)
        base = bytearray(128)
        base[126] = 1
        cta = bytearray(128)
        cta[0] = 0x02  # CTA-861 tag
        cta[2] = 16    # DTD offset
        cta[4] = (7 << 5) | 3  # Extended tag, length 3
        cta[5] = 0x06          # HDR Static Metadata Data Block
        cta[6] = 0x05          # Traditional gamma SDR + SMPTE ST 2084 PQ
        self.assertTrue(_edid_supports_hdr(bytes(base + cta)))

        ctrl = SystemHDRController()
        # On SDR monitors apply/restore must never crash
        ctrl.status.supported = False
        ctrl.status.can_toggle = False
        self.assertFalse(ctrl.apply(True))
        ctrl.restore()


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
        state.fighters[Side.BLACK].hp = 250.0            # tough enough to live through the blast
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

        # Bomb delay is 1.2s: still falling before 1.2s, detonates at 1.2s with the kit's ult dmg + burn + ground Zone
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
        self.assertLessEqual(hp_after_blast, hp_before - data.kit(Kind.CANNON).ult)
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


class TestTerrainConformingEffects(unittest.TestCase):
    def test_floor_y_and_decal_y_across_arenas(self):
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        # Sky Imperial Palace: central Bagua Octagon Dais + 0.33 m astrolabe ring
        t_sky_pal = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SKY)
        self.assertAlmostEqual(t_sky_pal.floor_y(0.0, 0.0), 0.33, places=3)
        self.assertGreaterEqual(t_sky_pal.decal_y(0.0, 0.0), 0.33 + 0.04)

        # Sea Imperial Palace: central Sanctuary Dais (0.22), hydro-pool (0.31), bridge (0.36)
        t_sea_pal = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SEA)
        self.assertAlmostEqual(t_sea_pal.floor_y(0.0, 0.0), 0.22, places=3)
        self.assertAlmostEqual(t_sea_pal.floor_y(-8.8, -3.4), 0.31, places=3)
        self.assertAlmostEqual(t_sea_pal.floor_y(-8.8, 0.0), 0.36, places=3)

        # Sculpted arenas: decal_y stays strictly above both terrain surface and water level
        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                t = Terrain.for_arena(arena, env)
                for px, pz in ((0.0, 0.0), (-9.5, 6.2), (10.5, 9.5), (-12.0, -11.0)):
                    self.assertGreaterEqual(t.decal_y(px, pz), t.floor_y(px, pz) + 0.04,
                                            f"{env.value}/{arena.value} at ({px},{pz})")

    def test_floor_grid_clears_terrain_across_all_nine_arenas(self):
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env
        from xianqi.render.skill_fx import SkillRenderer

        sr = SkillRenderer.__new__(SkillRenderer)
        sr._terrain = None
        sr._quad_cache = {}
        sr.time = 0.0

        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                t = Terrain.for_arena(arena, env)
                for r in (E.BOMB_R * 0.7, E.BOMB_R):
                    for cx, cz in ((0.0, 0.0), (-5.0, 5.0), (8.0, -8.0), (10.5, 9.5)):
                        quads = sr._build_floor_grid(t, cx, cz, r, 0.045)
                        self.assertGreater(len(quads), 1)
                        self.assertIs(sr._build_floor_grid(t, cx, cz, r, 0.045), quads)
                        for p00, _, _, p01, _, _, p11, _, _, p10, _, _ in quads:
                            for px, py, pz in (p00, p01, p11, p10):
                                self.assertGreaterEqual(
                                    py,
                                    t.floor_y(px, pz, pad=0.45, max_step=0.95) + 0.03,
                                    f"corner buried in {env.value}/{arena.value} r={r} ({px:.2f},{pz:.2f})",
                                )
                            mx = 0.25 * (p00[0] + p01[0] + p11[0] + p10[0])
                            my = 0.25 * (p00[1] + p01[1] + p11[1] + p10[1])
                            mz = 0.25 * (p00[2] + p01[2] + p11[2] + p10[2])
                            self.assertGreaterEqual(
                                my,
                                t.floor_y(mx, mz, pad=0.45, max_step=0.95) + 0.03,
                                f"midpoint buried in {env.value}/{arena.value} r={r} ({mx:.2f},{mz:.2f})",
                            )

    def test_pickups_spawn_render_and_collect_on_elevated_terrain(self):
        from types import SimpleNamespace
        from xianqi.battle.duel import DuelSim
        from xianqi.battle.state import Pickup
        from xianqi.game.pieces import Side
        from xianqi.render.skill_fx import SkillRenderer

        elev_t = Terrain(boxes=[], height_fn=lambda x, z: 3.5)
        st = BattleState.create(Kind.SOLDIER, Kind.ADVISOR, seed=7)
        st.terrain = elev_t

        pk = st.spawn_pickup("heal", terrain=elev_t)
        self.assertIsNotNone(pk)
        pk_boost = st.spawn_pickup("boost", terrain=elev_t)
        self.assertIsNotNone(pk_boost)

        # draw_pickups lifts pill/soda above floor_y(pk.x, pk.z)
        sr = SkillRenderer.__new__(SkillRenderer)
        sr._terrain = elev_t
        drawn = []
        sr.prop = lambda name, m, **kw: drawn.append((name, m.m13))
        sr.draw_pickups(st, 0.0, terrain=elev_t)
        self.assertEqual(len(drawn), 2)
        for _name, y_pos in drawn:
            self.assertGreater(y_pos, 4.3)

        # DuelSim._collect_pickups collects at y=3.5, rejects when fighter is far below at y=0.0
        st.pickups = [Pickup(2.0, 2.0, "heal", 0.0)]
        st.fighters[Side.RED].hp = 50.0
        sim = DuelSim.__new__(DuelSim)
        sim.state = st
        sim.terrain = elev_t
        sim.vfx = SimpleNamespace(pickup=lambda *a, **kw: None)
        sim.engine = SimpleNamespace(net_events=[])
        f_red = SimpleNamespace(position=(2.0, 0.0, 2.0), buff_t=0.0)
        f_blk = SimpleNamespace(position=(-8.0, 3.5, -8.0), buff_t=0.0)
        sim.fighters = {Side.RED: f_red, Side.BLACK: f_blk}

        sim._collect_pickups()
        self.assertEqual(len(st.pickups), 1)
        f_red.position = (2.0, 3.5, 2.0)
        sim._collect_pickups()
        self.assertEqual(len(st.pickups), 0)
        self.assertGreater(st.fighters[Side.RED].hp, 50.0)

    def test_bomb_meteor_chain_burn_and_aerial_camera_on_elevated_terrain(self):
        from xianqi.battle.camera import ThirdPersonCamera
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter, Intent
        from xianqi.game.pieces import Side
        from xianqi.render.combat_vfx import VFXSystem

        elev_t = Terrain(boxes=[], height_fn=lambda x, z: 3.2)
        vfx = VFXSystem.__new__(VFXSystem)
        vfx._terrain = elev_t
        vfx.particles, vfx.projectiles, vfx.trails = [], [], {}
        vfx.nukes, vfx.burns, vfx.shockwaves, vfx.flashes = [], [], [], []
        vfx.sparks, vfx.arcs, vfx.slashes, vfx.stabs = [], [], [], []
        vfx.ghosts = []
        vfx.time = 0.0

        state = BattleState.create(Kind.CANNON, Kind.GENERAL, seed=4)
        state.terrain = elev_t
        red = Fighter(_DummyRig("cannon"), Kind.CANNON, position=(-4.0, 3.2, 0.0), terrain=elev_t)
        blk = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(3.0, 3.2, 0.0), terrain=elev_t)
        eng = CombatEngine(state, {Side.RED: red, Side.BLACK: blk}, vfx, CameraShake(),
                           authoritative=True, terrain=elev_t)

        # Bomb detonates at elevated y=3.2 and damages foe at y=3.2
        hp0 = state.fighters[Side.BLACK].hp
        eng.spawn(E.Bomb(int(Side.RED), [3.0, 0.0]))
        for _ in range(int((E.BOMB_DELAY + 0.1) * 60)):
            eng.update(1 / 60)
        self.assertLessEqual(state.fighters[Side.BLACK].hp, hp0 - data.kit(Kind.CANNON).ult)
        self.assertEqual(len(vfx.nukes), 1)
        self.assertAlmostEqual(vfx.nukes[0][0][1], 3.2, places=3)

        # Meteor impacts at elevated y=3.2 and damages foe at y=3.2
        hp1 = state.fighters[Side.RED].hp
        eng.spawn(E.Meteor(int(Side.BLACK), [-4.0, 0.0, 0.0]))
        for _ in range(int((E.METEOR_FALL + 0.1) * 60)):
            eng.update(1 / 60)
        self.assertLessEqual(state.fighters[Side.RED].hp, hp1 - E.METEOR_DMG)

        # VFXSystem.burn records BurnDecal at terrain floor_y + 0.015
        vfx.burn((1.0, 0.0, 1.0), int(Side.RED))
        self.assertEqual(len(vfx.burns), 1)
        self.assertAlmostEqual(vfx.burns[0].pos[1], 3.215, places=3)

        # Aerial camera tracks elevated floor_y
        cam = ThirdPersonCamera(0.0)
        cam.terrain = elev_t
        cam.aerial = (3.0, 0.0)
        cam.update(1 / 60, red.position, 1.0)
        self.assertAlmostEqual(cam.cam.target.y, 3.2, places=3)
        self.assertGreaterEqual(cam.cam.position.y, 11.19)

    def test_decal_y_fast_clears_terrain_and_invalidates_on_version_bump(self):
        from xianqi.battle.terrain import Box
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        coords = (-12.37, -7.13, -2.61, 0.13, 3.71, 8.89, 12.14)
        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                t = Terrain.for_arena(arena, env)
                for px in coords:
                    for pz in coords:
                        self.assertGreaterEqual(
                            t.decal_y_fast(px, pz, 0.035),
                            t.floor_y(px, pz, include_water=True, pad=0.45, max_step=0.95) + 0.015,
                            f"{env.value}/{arena.value} at ({px},{pz})",
                        )

        t_mut = Terrain(boxes=[])
        self.assertAlmostEqual(t_mut.decal_y_fast(0.0, 0.0, 0.035), 0.035, places=4)
        prev_key = t_mut._decal_cache_key
        t_mut.add_tower(5.0, 5.0)
        t_mut.decal_y_fast(0.0, 0.0, 0.035)
        self.assertNotEqual(t_mut._decal_cache_key, prev_key)
        self.assertEqual(t_mut._decal_cache_key, (t_mut.version, len(t_mut.boxes)))
        t_mut.boxes.append(Box(-1.0, 1.0, -1.0, 1.0, 0.4, "wall"))
        t_mut.version += 1
        self.assertAlmostEqual(t_mut.decal_y_fast(0.0, 0.0, 0.035), 0.435, places=4)

    def test_vectorized_height_lattices_match_scalar_and_prebake(self):
        from xianqi.battle import terrain as T
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        for fn, builder in T._NP_HEIGHT_BUILDERS.items():
            lat = T._get_base_height_lattice(fn)
            self.assertEqual(len(lat), T._DECAL_GRID_N * T._DECAL_GRID_N)
            for ix in range(0, T._DECAL_GRID_N, 8):
                px = T._DECAL_GRID_MIN + ix * T._DECAL_GRID_STEP
                for iz in range(0, T._DECAL_GRID_N, 8):
                    pz = T._DECAL_GRID_MIN + iz * T._DECAL_GRID_STEP
                    self.assertAlmostEqual(
                        lat[ix * T._DECAL_GRID_N + iz],
                        fn(px, pz),
                        places=10,
                        msg=f"mismatch for {fn.__name__} at ({px}, {pz})",
                    )

        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                t = Terrain.for_arena(arena, env)
                self.assertIsNotNone(t._decal_cell_max, f"{env.value}/{arena.value} not prebaked")
                self.assertEqual(len(t._decal_cell_max), T._DECAL_CELL_N * T._DECAL_CELL_N)

    def test_lane_quad_caches_vertices_and_invalidates_on_version_bump(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env
        from xianqi.render.skill_fx import SkillRenderer

        t = Terrain.for_arena(Arena.RIVERSIDE, Env.LAVA)
        sr = SkillRenderer.__new__(SkillRenderer)
        sr._terrain = t
        sr.time = 0.0
        sr.ground = SimpleNamespace(
            shader=0,
            set_float=lambda *a: None,
            set_int=lambda *a: None,
            set_vec=lambda *a: None,
        )
        fake_c = SimpleNamespace(
            BeginShaderMode=lambda *a: None,
            rlBegin=lambda *a: None,
            rlColor4ub=lambda *a: None,
            rlTexCoord2f=lambda *a: None,
            rlVertex3f=lambda *a: None,
            rlEnd=lambda *a: None,
            EndShaderMode=lambda *a: None,
        )
        with patch("xianqi.render.skill_fx.C", fake_c):
            with patch.object(t, "decal_y", wraps=t.decal_y) as spy:
                sr._lane_quad((-10.0, 0.0, -5.0), (1.0, 0.0, 0.0), 12.0, 1.2, (1.0, 0.25, 0.15), terrain=t)
                first_calls = spy.call_count
                self.assertGreater(first_calls, 0)
                sr._lane_quad((-10.0, 0.0, -5.0), (1.0, 0.0, 0.0), 12.0, 1.2, (1.0, 0.25, 0.15), terrain=t)
                self.assertEqual(spy.call_count, first_calls)
                t.version += 1
                sr._lane_quad((-10.0, 0.0, -5.0), (1.0, 0.0, 0.0), 12.0, 1.2, (1.0, 0.25, 0.15), terrain=t)
                self.assertGreater(spy.call_count, first_calls)

    def test_mark_cap_and_overlap_dedup_on_host_and_guest(self):
        from types import SimpleNamespace
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter
        from xianqi.game.pieces import Side

        def _make_eng(authoritative: bool):
            vfx = SimpleNamespace(particles=[], projectiles=[], trails={}, nukes=[], burns=[],
                                  shockwaves=[], flashes=[], sparks=[], arcs=[], slashes=[],
                                  stabs=[], cones=[], ghosts=[], gales=[])
            state = BattleState.create(Kind.GENERAL, Kind.GENERAL, seed=9)
            red = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(-2.0, 0.0, 0.0))
            blk = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(2.0, 0.0, 0.0))
            return CombatEngine(state, {Side.RED: red, Side.BLACK: blk}, vfx, CameraShake(),
                                authoritative=authoritative)

        host = _make_eng(True)
        guest = _make_eng(False)

        host.add_mark(1.0, 2.0, 0.91, "scorch", 0)
        host.add_mark(1.15, 2.10, 0.91, "scorch", 0)     # overlaps within 0.45 * r
        self.assertEqual(len(host.marks), 1)
        self.assertEqual(sum(1 for ev in host.net_events if ev.get("e") == "mark"), 1)

        # Different owner or kind at the same spot is kept
        host.add_mark(1.0, 2.0, 0.91, "scorch", 1)
        host.add_mark(1.0, 2.0, 0.91, "stain", 0)
        self.assertEqual(len(host.marks), 3)
        for ev in host.net_events:
            guest.on_net_event(ev)
        self.assertEqual(len(guest.marks), 3)

        host.net_events.clear()
        for i in range(75):
            x = (i % 10) * 2.5 - 11.0
            z = (i // 10) * 2.5 - 10.0
            host.add_mark(x, z, 0.91, "scorch", 0)
        self.assertEqual(len(host.marks), 60)
        for ev in host.net_events:
            guest.on_net_event(ev)
        self.assertEqual(len(guest.marks), 60)

        # Guest receiving > 60 direct mark events stays capped at 60 too
        for i in range(80):
            x = (i % 10) * 2.5 - 11.0
            z = (i // 10) * 2.5 - 10.0
            guest.on_net_event({"e": "mark", "a": [x, z, 0.91, "scorch", 1]})
        self.assertEqual(len(guest.marks), 60)


class TestSoldierUltForceField(unittest.TestCase):
    @staticmethod
    def _sword_rig():
        rig = _DummyRig("sword")
        rig.assets.clips["sword"] = {
            "Anim_Idle": None, "Anim_Walk": None, "Anim_Run": None,
            "Anim_Special_Spiral": None, "Anim_Ult_Cast": None, "Anim_Air_Idle": None,
            "Anim_Dash": None, "Anim_Jump": None, "Anim_Fall": None,
        }
        rig.clip_frame = lambda: rig.clip_time * 60.0
        rig.clip_length = lambda clip=None: (
            (55.0 / 60.0) if (clip or rig.clip) == "Anim_Special_Spiral"
            else (61.0 / 60.0) if (clip or rig.clip) == "Anim_Ult_Cast"
            else 1.0
        )
        return rig

    @staticmethod
    def _make_vfx(terrain):
        from xianqi.render.combat_vfx import VFXSystem
        vfx = VFXSystem.__new__(VFXSystem)
        vfx._terrain = terrain
        vfx.particles, vfx.projectiles, vfx.trails = [], [], {}
        vfx.nukes, vfx.burns, vfx.shockwaves, vfx.flashes = [], [], [], []
        vfx.sparks, vfx.arcs, vfx.slashes, vfx.stabs = [], [], [], []
        vfx.ghosts = []
        vfx.time = 0.0
        return vfx

    def test_soldier_ult_pulls_in_with_original_pull_then_pushes_after_cleave(self):
        import math
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.pieces import Side

        self.assertEqual(E.FIELD_PULL, 16.0)
        t = Terrain(boxes=[])
        vfx = self._make_vfx(t)
        state = BattleState.create(Kind.SOLDIER, Kind.GENERAL, seed=5)
        state.terrain = t
        soldier = Fighter(self._sword_rig(), Kind.SOLDIER, position=(0.0, 0.0, 0.0), yaw=math.pi / 2, terrain=t)
        foe = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(4.0, 0.0, 0.0), yaw=-math.pi / 2, terrain=t)
        eng = CombatEngine(state, {Side.RED: soldier, Side.BLACK: foe}, vfx, CameraShake(),
                           authoritative=True, terrain=t)

        # Trigger Soldier Ultimate
        soldier.update(1 / 60, Intent(heavy=True, face_yaw=math.pi / 2), foe)
        foe.update(1 / 60, Intent(face_yaw=-math.pi / 2), soldier)
        eng.update(1 / 60)

        fields = [e for e in eng.entities if e.kind == "field"]
        self.assertEqual(len(fields), 1)
        field = fields[0]
        self.assertFalse(field.pushed)

        x_start = foe.position[0]
        pushed_at_frame = None
        cleave_seen = False
        for _ in range(90):
            if soldier.state == State.ULT_CAST and soldier.frame >= 22 and not cleave_seen:
                cleave_seen = True
                if soldier.frame < E.FIELD_PUSH_FRAME:
                    self.assertFalse(field.pushed)
            soldier.update(1 / 60, Intent(face_yaw=math.pi / 2), foe)
            foe.update(1 / 60, Intent(face_yaw=-math.pi / 2), soldier)
            eng.update(1 / 60)
            if not field.pushed:
                self.assertLess(foe.position[0], x_start)
            elif pushed_at_frame is None:
                pushed_at_frame = soldier.frame
                break

        self.assertTrue(cleave_seen)
        self.assertTrue(field.pushed)
        self.assertIsNotNone(pushed_at_frame)
        self.assertGreaterEqual(pushed_at_frame, E.FIELD_PUSH_FRAME)
        self.assertGreater(foe.velocity[0], 10.0)
        self.assertGreater(foe.velocity[1], 3.0)

    def test_soldier_special_reverted_to_original_third_hit_knockback_without_field(self):
        import math
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.pieces import Side

        t = Terrain(boxes=[])
        vfx = self._make_vfx(t)
        state = BattleState.create(Kind.SOLDIER, Kind.GENERAL, seed=6)
        state.terrain = t
        soldier = Fighter(self._sword_rig(), Kind.SOLDIER, position=(0.0, 0.0, 0.0), yaw=math.pi / 2, terrain=t)
        foe = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.5, 0.0, 0.0), yaw=-math.pi / 2, terrain=t)
        eng = CombatEngine(state, {Side.RED: soldier, Side.BLACK: foe}, vfx, CameraShake(),
                           authoritative=True, terrain=t)

        soldier.update(1 / 60, Intent(special=True, face_yaw=math.pi / 2), foe)
        foe.update(1 / 60, Intent(face_yaw=-math.pi / 2), soldier)
        eng.update(1 / 60)
        self.assertFalse(any(e.kind == "field" for e in eng.entities))

        knocked_on_hit3 = False
        for _ in range(70):
            soldier.update(1 / 60, Intent(face_yaw=math.pi / 2), foe)
            foe.update(1 / 60, Intent(face_yaw=-math.pi / 2), soldier)
            eng.update(1 / 60)
            if soldier.state == State.SPECIAL and soldier.frame >= 29 and foe.velocity[0] > 4.0:
                knocked_on_hit3 = True
                break
        self.assertTrue(knocked_on_hit3)


class TestArenaColliderShapesAndAccuracy(unittest.TestCase):
    def test_shape_primitives_and_overhead_lintel(self):
        from xianqi.battle.terrain import Box, FIGHTER_RADIUS, Terrain, _cyl, _poly, _ramp_z, _reg_poly
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        # Cylinder: corners of bounding AABB are outside the circle
        cyl = _cyl(0.0, 0.0, 1.0, 4.0, "pillar")
        self.assertTrue(cyl.contains_xz(0.7, 0.7))
        self.assertFalse(cyl.contains_xz(0.9, 0.9))
        self.assertEqual(cyl.segment_hit((0.5, 1.0, 1.1), (1.1, 1.0, 0.5)), 1.0)
        self.assertLess(cyl.segment_hit((-2.0, 1.0, 0.0), (2.0, 1.0, 0.0)), 0.5)
        rx, rz, _ = Terrain(boxes=[cyl]).resolve(1.1, 0.5, 0.0)
        self.assertAlmostEqual(rx, 1.0 + FIGHTER_RADIUS, places=3)
        self.assertAlmostEqual(rz, 0.0, places=3)

        # Octagon: corner outside circumscribed circle chamfer is clear
        oct_box = _reg_poly(0.0, 0.0, 4.6, 8, 2.0, "wall")
        self.assertTrue(oct_box.contains_xz(3.2, 0.0))
        self.assertFalse(oct_box.contains_xz(4.2, 4.2))
        self.assertEqual(oct_box.segment_hit((3.0, 0.5, 4.5), (4.5, 0.5, 3.0)), 1.0)

        # Rotated polygon: edge outside diagonal AABB corner is clear
        diamond = _poly(((0.0, -2.0), (2.0, 0.0), (0.0, 2.0), (-2.0, 0.0)), 2.5, "wall")
        self.assertTrue(diamond.contains_xz(0.5, 0.5))
        self.assertFalse(diamond.contains_xz(1.6, 1.6))
        cx, cz, nx, nz, sd = diamond.closest_xz(1.5, 1.5)
        self.assertGreater(sd, 0.0)
        self.assertGreater(nx, 0.5)
        self.assertGreater(nz, 0.5)

        # Ramp_z: linear elevation interpolation and ray clearance above ramp slope
        ramp = _ramp_z(-1.0, 1.0, 0.0, 4.0, 0.2, 1.0, "wall", base=-0.2)
        self.assertAlmostEqual(ramp.top_at(0.0, 0.0), 0.2, places=3)
        self.assertAlmostEqual(ramp.top_at(0.0, 2.0), 0.6, places=3)
        self.assertAlmostEqual(ramp.top_at(0.0, 4.0), 1.0, places=3)
        self.assertEqual(ramp.segment_hit((0.0, 0.85, -1.0), (0.0, 0.85, 1.0)), 1.0)
        self.assertLess(ramp.segment_hit((0.0, 0.50, -1.0), (0.0, 0.50, 5.0)), 1.0)

        # Overhead lintel (South_Gate_Lintel in Sea Imperial Palace) does not pull grounded/jumping feet up onto roof
        t_sea_pal = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.SEA)
        self.assertAlmostEqual(t_sea_pal.ground_y(0.0, 12.6, 0.0), 0.0, places=3)
        self.assertAlmostEqual(t_sea_pal.ground_y(0.0, 12.6, 1.5), 0.0, places=3)
        self.assertAlmostEqual(t_sea_pal.ground_y(0.0, 12.6, 5.2), 5.65, places=3)

    def test_sea_riverside_bridges_walkable_without_midair_climb(self):
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        t = Terrain.for_arena(Arena.RIVERSIDE, Env.SEA)

        # Pier 0: walk north-to-south up ramp (Z=-6.8 -> -2.4) smoothly onto 0.67m deck
        f0 = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.80, t.surface_y(1.80, -6.8), -6.8), terrain=t)
        for _ in range(90):
            f0.update(1 / 60, Intent(move=(0.0, 1.0)), None)
            self.assertNotEqual(f0.state, State.CLIMB)
            if f0.position[2] >= -2.5:
                break
        self.assertEqual(f0.state, State.RUN)
        self.assertGreaterEqual(f0.position[2], -2.6)
        self.assertAlmostEqual(f0.position[1], 0.67, places=2)

        # Pier 1: walk from ramp and from water onto 0.42m deck without climbing
        f1 = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(-4.60, t.surface_y(-4.60, 1.2), 1.2), terrain=t)
        f1.ground = f1.position[1]
        for _ in range(90):
            f1.update(1 / 60, Intent(move=(0.0, 1.0)), None)
            self.assertNotEqual(f1.state, State.CLIMB)
            if f1.position[2] >= 5.5:
                break
        self.assertEqual(f1.state, State.RUN)
        self.assertGreaterEqual(f1.position[2], 5.4)
        self.assertAlmostEqual(f1.position[1], 0.42, places=2)

        f1_water = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(-4.60, t.surface_y(-4.60, 6.8), 6.8), terrain=t)
        f1_water.ground = f1_water.position[1]
        for _ in range(90):
            f1_water.update(1 / 60, Intent(move=(0.0, -1.0)), None)
            self.assertNotEqual(f1_water.state, State.CLIMB)
            if f1_water.position[2] <= 2.2:
                break
        self.assertAlmostEqual(f1_water.position[1], 0.42, places=2)

        # Beyond broken pier ends over open water/bare pilings: no floating deck
        self.assertAlmostEqual(t.ground_y(1.80, -1.50, 0.0), t.surface_y(1.80, -1.50), places=3)
        self.assertAlmostEqual(t.ground_y(-4.60, 6.60, 0.0), t.surface_y(-4.60, 6.60), places=3)

    def test_cylinder_overhanging_cap_and_multitier_climb_and_throne_steps(self):
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        # Cylindrical pillar shaft + overhanging cap (Lava Imperial Palace Pillar_SW)
        t_lp = Terrain.for_arena(Arena.IMPERIAL_PALACE, Env.LAVA)
        f_pil = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(-9.5, 0.0, 8.0), terrain=t_lp)
        climbed = False
        for _ in range(360):
            f_pil.update(1 / 60, Intent(move=(1.0, 0.0)), None)
            if f_pil.state == State.CLIMB:
                climbed = True
            elif climbed and f_pil.state != State.CLIMB and f_pil.position[1] >= 5.5:
                break
        self.assertTrue(climbed)
        self.assertAlmostEqual(f_pil.position[1], 5.65, places=2)

        # Throne dais steps (0.35m -> 0.70m) are directly walkable without climbing
        f_throne = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(0.0, 0.0, -10.3), terrain=t_lp)
        for _ in range(30):
            f_throne.update(1 / 60, Intent(move=(0.0, -1.0)), None)
            self.assertNotEqual(f_throne.state, State.CLIMB)
        self.assertAlmostEqual(f_throne.position[1], 0.70, places=2)

        # Multi-tier tapered rock transfers climb across tiers and reaches top (Sky Scarred Land Mesa_Rock_0)
        t_ss = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.SKY)
        f_rock = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(9.8, t_ss.surface_y(9.8, -7.8), -7.8), terrain=t_ss)
        f_rock.ground = f_rock.position[1]
        climbed_rock = False
        for _ in range(360):
            f_rock.update(1 / 60, Intent(move=(0.0, -1.0)), None)
            if f_rock.state == State.CLIMB:
                climbed_rock = True
            elif climbed_rock and f_rock.state != State.CLIMB and f_rock.position[1] >= 2.7:
                break
        self.assertTrue(climbed_rock)
        self.assertAlmostEqual(f_rock.position[1], 2.80, places=2)

    def test_no_phantom_boxes_for_buried_lava_props(self):
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        t_lr = Terrain.for_arena(Arena.RIVERSIDE, Env.LAVA)
        for px, pz in ((-13.0, 11.5), (13.0, -11.5), (2.5, 10.5)):
            self.assertAlmostEqual(t_lr.ground_y(px, pz, t_lr.surface_y(px, pz)), t_lr.surface_y(px, pz), places=3)
            self.assertFalse(any(b.contains_xz(px, pz) for b in t_lr.boxes))

        t_ls = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.LAVA)
        for px, pz in ((10.5, -7.5), (-10.5, 7.5), (-13.0, 0.0), (13.0, 0.0), (6.8, 5.8)):
            self.assertAlmostEqual(t_ls.ground_y(px, pz, t_ls.surface_y(px, pz)), t_ls.surface_y(px, pz), places=3)
            self.assertFalse(any(b.contains_xz(px, pz) for b in t_ls.boxes))

    def test_all_nine_arena_boxes_match_visible_glb_meshes(self):
        import json
        import math
        import os
        import struct
        from xianqi import config
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        skip_exact = {
            "Palace_Floor", "Sea_Palace_Terrain", "Sky_Palace_Observatory",
            "Mountain_Canyon_Terrain", "Scarred_Mountain_Terrain",
            "Sea_Riverside_Sandbar", "Sea_Scarred_Reef_Floor",
            "Sky_Glacial_Fjord", "Sky_Scarred_Mesa",
            "Duel_Circle_Gold", "Lava_River_Surface", "Tidal_Delta_Water_Plane",
            "Abyss_Water_Sheet", "Glacial_Ice_River_Sheet", "Spectral_Wave_Crest",
            "Trans_North_WaterGate", "Trans_North_Orrery_Sun", "Orrery_Gimbal_A", "Orrery_Gimbal_B",
        }
        skip_prefix = (
            "Encasement", "Combat_Encasement", "Outer_", "Horizon_", "Volcanic_Planet",
            "Scarred_Planet", "Molten_Moonlet", "Aurora_", "Crater_Lava_Pool", "Crater_Gravity",
            "Crater_Orbit", "Time_Fracture", "Delta_Hydro_Wisp", "Colonnade_Jelly", "Trans_Obelisk_Beam",
            "Diagonal_Trench_Veil", "Maelstrom_", "West_Pool_Water", "East_Pool_Water",
            "West_Coral", "East_Coral", "Sky_Island",
        )

        def xform_pts(pts, nd):
            sx, sy, sz = nd.get("scale", (1.0, 1.0, 1.0))
            tx, ty, tz = nd.get("translation", (0.0, 0.0, 0.0))
            r = nd.get("rotation")
            if r is not None:
                qx, qy, qz, qw = r
                r00, r01, r02 = 1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)
                r10, r11, r12 = 2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)
                r20, r21, r22 = 2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)
                return [
                    (
                        r00 * (px * sx) + r01 * (py * sy) + r02 * (pz * sz) + tx,
                        r10 * (px * sx) + r11 * (py * sy) + r12 * (pz * sz) + ty,
                        r20 * (px * sx) + r21 * (py * sy) + r22 * (pz * sz) + tz,
                    )
                    for px, py, pz in pts
                ]
            return [(px * sx + tx, py * sy + ty, pz * sz + tz) for px, py, pz in pts]

        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
                glb = os.path.join(config.ASSET_DIR, "models", f"arena_{slug}_{env.value}.glb")
                with open(glb, "rb") as fh:
                    hdr = fh.read(20)
                    jlen = struct.unpack_from("<I", hdr, 12)[0]
                    j = json.loads(fh.read(jlen).decode("utf-8"))
                    blen, _ = struct.unpack("<I4s", fh.read(8))
                    bin_data = fh.read(blen)
                bviews, accs, meshes = j["bufferViews"], j["accessors"], j["meshes"]
                objs = []
                for nd in j["nodes"]:
                    if "mesh" not in nd:
                        continue
                    nm = nd.get("name", "")
                    if nm in skip_exact or nm.startswith(skip_prefix) or nm.endswith("_LeavesB"):
                        continue
                    raw = []
                    for prim in meshes[nd["mesh"]]["primitives"]:
                        pi = prim["attributes"].get("POSITION")
                        if pi is None:
                            continue
                        acc = accs[pi]
                        bv = bviews[acc["bufferView"]]
                        off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
                        stride = bv.get("byteStride", 12)
                        raw.extend(struct.unpack_from("<3f", bin_data, off + k * stride) for k in range(acc["count"]))
                    if not raw:
                        continue
                    wpts = xform_pts(raw, nd)
                    xs = [p[0] for p in wpts]
                    ys = [p[1] for p in wpts]
                    zs = [p[2] for p in wpts]
                    mnx, mxx, mny, mxy, mnz, mxz = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
                    if mxx < -15.8 or mnx > 15.8 or mxz < -15.8 or mnz > 15.8:
                        continue
                    objs.append((nm, wpts, (mnx, mxx, mny, mxy, mnz, mxz)))

                t = Terrain.for_arena(arena, env)
                for bi, b in enumerate(t.boxes):
                    max_y = None
                    for _nm, wpts, (mnx, mxx, mny, mxy, mnz, mxz) in objs:
                        if mxx < b.x0 - 0.08 or mnx > b.x1 + 0.08 or mxz < b.z0 - 0.08 or mnz > b.z1 + 0.08:
                            continue
                        if mxy < b.base - 0.08 or mny > b.top + 0.08:
                            continue
                        for px, py, pz in wpts:
                            if b.contains_xz(px, pz, 0.08):
                                if max_y is None or py > max_y:
                                    max_y = py
                    self.assertIsNotNone(max_y, f"{env.value}/{arena.value} Box[{bi}] has no GLB mesh")
                    self.assertLessEqual(
                        b.top,
                        max_y + 0.12,
                        f"{env.value}/{arena.value} Box[{bi}] top {b.top:.2f} > mesh {max_y:.2f}",
                    )
                    cx, cz = b.center
                    self.assertGreater(
                        b.top,
                        t.surface_y(cx, cz) + 0.02,
                        f"{env.value}/{arena.value} Box[{bi}] buried under terrain",
                    )


class TestGraphicsQualityPresets(unittest.TestCase):
    def test_quality_presets_monotonic_and_ultra_uncompromised(self):
        from xianqi.core.quality import PRESETS, QUALITY_ORDER, get_quality_preset, parse_quality

        self.assertEqual(QUALITY_ORDER, ("low", "medium", "high", "ultra"))
        self.assertEqual(parse_quality(None), "high")
        self.assertEqual(parse_quality("invalid"), "high")
        self.assertEqual(parse_quality("ULTRA"), "ultra")

        low, med, high, ultra = [get_quality_preset(k) for k in QUALITY_ORDER]
        self.assertEqual((low.tier, med.tier, high.tier, ultra.tier), (0, 1, 2, 3))
        self.assertLess(low.render_scale, med.render_scale)
        self.assertLess(med.render_scale, high.render_scale)
        self.assertEqual(high.render_scale, 1.0)
        self.assertEqual(ultra.render_scale, 1.0)
        self.assertEqual(ultra.shadow_size, 2048)
        self.assertEqual(ultra.pt_shadow_size, 1024)
        self.assertEqual(ultra.max_arena_lights, 14)
        self.assertEqual(ultra.max_char_lights, 14)
        self.assertEqual(ultra.bloom_divisor, 2)
        self.assertTrue(ultra.bloom_dual_pass)
        self.assertTrue(ultra.default_rt and not ultra.default_rt_half)
        self.assertEqual(len(PRESETS), 4)

    def test_profile_quality_roundtrip_and_fallback(self):
        import os
        import tempfile
        from xianqi.core.profile import Profile

        with tempfile.TemporaryDirectory() as td:
            p_path = os.path.join(td, "prof.json")
            prof = Profile(name="Tester", quality="medium")
            prof.save(p_path)
            loaded = Profile.load(p_path)
            self.assertEqual(loaded.quality, "medium")

            # Invalid value falls back to default "high"
            with open(p_path, "w", encoding="utf-8") as fh:
                fh.write('{"name": "Tester", "quality": "potato"}')
            loaded2 = Profile.load(p_path)
            self.assertEqual(loaded2.quality, "high")


class TestSolidRocksAndVisualOverhauls(unittest.TestCase):
    def test_no_single_sided_paper_thin_rocks_in_any_arena_glb(self):
        import json
        import math
        import os
        import struct
        from xianqi import config
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        for env in (Env.LAVA, Env.SEA, Env.SKY):
            for arena in (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND):
                slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
                glb = os.path.join(config.ASSET_DIR, "models", f"arena_{slug}_{env.value}.glb")
                with open(glb, "rb") as fh:
                    hdr = fh.read(20)
                    jlen = struct.unpack_from("<I", hdr, 12)[0]
                    j = json.loads(fh.read(jlen).decode("utf-8"))
                    fh.read(8)
                    bin_data = fh.read()
                bviews, accs, meshes = j["bufferViews"], j["accessors"], j["meshes"]
                for nd in j["nodes"]:
                    if "mesh" not in nd:
                        continue
                    nm = nd.get("name", "")
                    mname = meshes[nd["mesh"]].get("name", "")
                    lname = (nm + " " + mname).lower()
                    if not any(w in lname for w in ("rock", "cliff", "mountain", "boulder", "peak", "outcrop")):
                        continue
                    if any(s in lname for s in ("terrain", "skirt", "floor", "reef_floor")):
                        continue
                    nx = ny = nz = tot_area = 0.0
                    for prim in meshes[nd["mesh"]]["primitives"]:
                        pi = prim.get("attributes", {}).get("POSITION")
                        ii = prim.get("indices")
                        if pi is None or ii is None:
                            continue
                        pacc = accs[pi]
                        pbv = bviews[pacc["bufferView"]]
                        poff = pbv.get("byteOffset", 0) + pacc.get("byteOffset", 0)
                        pstride = pbv.get("byteStride", 12)
                        pts = [struct.unpack_from("<3f", bin_data, poff + k * pstride) for k in range(pacc["count"])]
                        iacc = accs[ii]
                        ibv = bviews[iacc["bufferView"]]
                        ioff = ibv.get("byteOffset", 0) + iacc.get("byteOffset", 0)
                        fmt = {5121: "B", 5123: "H", 5125: "I"}[iacc["componentType"]]
                        idxs = struct.unpack_from(f"<{iacc['count']}{fmt}", bin_data, ioff)
                        for k in range(0, len(idxs), 3):
                            a, b, c = pts[idxs[k]], pts[idxs[k + 1]], pts[idxs[k + 2]]
                            ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                            ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                            cx = ab[1] * ac[2] - ab[2] * ac[1]
                            cy = ab[2] * ac[0] - ab[0] * ac[2]
                            cz = ab[0] * ac[1] - ab[1] * ac[0]
                            ar = math.sqrt(cx * cx + cy * cy + cz * cz) * 0.5
                            nx += cx * 0.5
                            ny += cy * 0.5
                            nz += cz * 0.5
                            tot_area += ar
                    osv = math.sqrt(nx * nx + ny * ny + nz * nz) / max(tot_area, 1e-6)
                    self.assertLess(osv, 0.12, f"{glb} rock {nm} ({mname}) is single-sided ({osv:.3f})")

    def test_elephant_net_cage_lifecycle_and_cannon_rpg_behavior(self):
        import json
        import math
        import os
        from xianqi import config
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter, Intent
        from xianqi.game.pieces import Side
        from xianqi.render.combat_vfx import VFXSystem

        # Manifest registers rpg_rocket & atomic_bomb props on disk
        with open(os.path.join(config.ASSET_DIR, "models", "manifest.json"), encoding="utf-8") as fh:
            mf = json.load(fh)
        for key in ("rpg_rocket", "atomic_bomb"):
            self.assertIn(key, mf["props"])
            self.assertTrue(os.path.exists(os.path.join(config.ASSET_DIR, mf["props"][key])))

        # Elephant Net launches -> trails -> clamps onto target with catch_age -> breaks with net_break
        vfx = VFXSystem.__new__(VFXSystem)
        vfx._terrain = None
        vfx.particles, vfx.projectiles, vfx.trails = [], [], {}
        vfx.nukes, vfx.fireballs, vfx.burns, vfx.shockwaves, vfx.flashes = [], [], [], [], []
        vfx.sparks, vfx.arcs, vfx.slashes, vfx.stabs = [], [], [], []
        vfx.ghosts, vfx.bow_bursts, vfx.bow_sigils = [], [], []
        vfx.time = 0.0

        state = BattleState.create(Kind.ELEPHANT, Kind.SOLDIER, seed=9)
        ele = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT, position=(-3.0, 0.0, 0.0))
        foe = Fighter(_DummyRig("polearm"), Kind.SOLDIER, position=(1.0, 0.0, 0.0))
        eng = CombatEngine(state, {Side.RED: ele, Side.BLACK: foe}, vfx, CameraShake(), authoritative=True)
        net = E.Net(int(Side.RED), [-2.5, 1.1, 0.0, 1.0, 0.0, 0.0])
        eng.spawn(net)
        for _ in range(40):
            eng.update(1 / 60)
            if net.caught is not None:
                break
        self.assertTrue(net.launched)
        self.assertIs(net.caught, foe)
        self.assertGreater(len(net.trail), 1)
        for _ in range(10):
            eng.update(1 / 60)
        self.assertGreater(net.catch_age, 0.10)
        # Advance past hold duration to trigger net_break shatter
        for _ in range(100):
            eng.update(1 / 60)
        self.assertFalse(net.alive)

        # Cannon RPG shell accelerates smoothly, leaves smoke/ember exhaust, and spawns fireball + scorch crater
        vfx.clear()
        vfx.muzzle((0.0, 1.2, 0.0), (1.0, 0.0, 0.0), backblast=True, scale=1.0)
        self.assertGreater(len(vfx.particles), 35)
        vfx.projectile((0.0, 1.2, 0.0), (1.0, 0.0, 0.0), id(ele), 50.0, "shell",
                       blast=(1.5, 3.5, 50.0, 25.0), self_hit=True, big=1.0, speed=24.0)
        pr = vfx.projectiles[0]
        self.assertTrue(pr.is_rpg)
        v0 = math.hypot(pr.vel[0], pr.vel[1], pr.vel[2])
        for _ in range(12):
            vfx.update(1 / 60)
        v1 = math.hypot(pr.vel[0], pr.vel[1], pr.vel[2])
        self.assertGreater(v1, v0 * 1.25)
        vfx.explosion((4.0, 0.0, 4.0), size=1.4)
        self.assertEqual(len(vfx.fireballs), 1)
        self.assertGreaterEqual(len(vfx.shockwaves), 2)
        # Cannon smoke is now predominantly glowing emissive wisps/embers/sparks, not thick grey smoke balls
        emissive_cnt = sum(1 for p in vfx.particles if p.kind in ("wisp", "ember", "spark", "glitter"))
        smoke_cnt = sum(1 for p in vfx.particles if p.kind == "smoke")
        self.assertGreater(emissive_cnt, smoke_cnt * 4)

        # Cannon normal RPG attack leaves ZERO ground marks; Cannon special RPG still leaves a scorch crater
        st_c = BattleState.create(Kind.CANNON, Kind.GENERAL, seed=17)
        can = Fighter(_DummyRig("cannon"), Kind.CANNON, position=(-3.0, 0.0, 0.0))
        foe_c = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.0, 0.0, 0.0))
        can.rig.hurt_spheres = lambda: [((can.position[0], can.position[1] + 1.0, can.position[2]), 0.55)]
        foe_c.rig.hurt_spheres = lambda: [((foe_c.position[0], foe_c.position[1] + 1.0, foe_c.position[2]), 0.55)]
        eng_c = CombatEngine(st_c, {Side.RED: can, Side.BLACK: foe_c}, vfx, CameraShake(), authoritative=True)
        vfx.clear()
        vfx.projectile((-2.0, 1.0, 0.0), (1.0, 0.0, 0.0), id(can), 50.0, "shell",
                       blast=(1.5, 3.5, 50.0, 25.0), self_hit=True, big=1.0, speed=24.0)
        for _ in range(25):
            vfx.update(1 / 60)
            eng_c.update(1 / 60)
            if not vfx.projectiles:
                break
        self.assertEqual(len(vfx.projectiles), 0)
        # Normal Cannon RPG leaves ZERO ground burn/scorch marks (hit stains remain allowed)
        self.assertEqual([m for m in eng_c.marks if m[3] == "scorch"], [])
        # Special RPG (big=1.6) still leaves its scorch crater on impact
        foe_c.position = (1.0, 0.0, 0.0)
        foe_c.velocity = (0.0, 0.0, 0.0)
        vfx.projectile((-2.0, 1.0, 0.0), (1.0, -0.15, 0.0), id(can), 75.0, "shell",
                       blast=(2.2, 5.2, 75.0, 37.5), self_hit=True, big=1.6, speed=24.0)
        for _ in range(35):
            vfx.update(1 / 60)
            eng_c.update(1 / 60)
            if not vfx.projectiles:
                break
        self.assertEqual(len(vfx.projectiles), 0)
        self.assertTrue(any(m[3] == "scorch" for m in eng_c.marks))

        # Upgraded Cannon dragon-head RPG launcher GLB is high-poly & multi-material
        import struct
        can_glb = os.path.join(config.ASSET_DIR, "models", "weapons", "W_cannon_mortar.glb")
        with open(can_glb, "rb") as fh:
            hdr = fh.read(20)
            jlen = struct.unpack_from("<I", hdr, 12)[0]
            jc = json.loads(fh.read(jlen).decode("utf-8"))
        tot_v = sum(jc["accessors"][p["attributes"]["POSITION"]]["count"] for p in jc["meshes"][0]["primitives"])
        self.assertGreater(tot_v, 2000)
        self.assertGreaterEqual(len(jc["materials"]), 6)

    def test_elephant_normal_no_marks_emissive_vfx_and_sculpted_bow(self):
        import json
        import os
        import struct
        from xianqi import config
        from xianqi.combat.engine import CameraShake, CombatEngine
        from xianqi.combat.fighter import Fighter
        from xianqi.game.pieces import Side
        from xianqi.render.combat_vfx import VFXSystem

        vfx = VFXSystem.__new__(VFXSystem)
        vfx._terrain = None
        vfx.particles, vfx.projectiles, vfx.trails = [], [], {}
        vfx.nukes, vfx.fireballs, vfx.burns, vfx.shockwaves, vfx.flashes = [], [], [], [], []
        vfx.sparks, vfx.arcs, vfx.slashes, vfx.stabs = [], [], [], []
        vfx.ghosts, vfx.bow_bursts, vfx.bow_sigils = [], [], []
        vfx.time = 0.0

        state = BattleState.create(Kind.ELEPHANT, Kind.GENERAL, seed=11)
        ele = Fighter(_DummyRig("crossbow"), Kind.ELEPHANT, position=(-2.0, 0.0, 0.0))
        foe = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(1.2, 0.0, 0.0))
        foe.rig.hurt_spheres = lambda: [((foe.position[0], foe.position[1] + 1.0, foe.position[2]), 0.55)]
        eng = CombatEngine(state, {Side.RED: ele, Side.BLACK: foe}, vfx, CameraShake(), authoritative=True)

        # Normal arrow release emits glowing wisps/sparks and zero opaque smoke balls
        vfx.bow_release((-1.6, 1.3, 0.0), (1.0, 0.0, 0.0), int(Side.RED), ult=False, spread=False)
        self.assertGreater(len(vfx.particles), 10)
        self.assertEqual([p for p in vfx.particles if p.kind == "smoke"], [])
        self.assertTrue(any(p.kind in ("glitter", "ember", "spark") for p in vfx.particles))

        # Normal arrow hit deals damage and leaves ZERO burn/scorch marks (regular hit stains stay enabled)
        bolt = E.Bolt(int(Side.RED), [-1.4, 1.1, 0.0, 1.0, 0.0, 0.0, 22.0, 0.0])
        eng.spawn(bolt)
        for _ in range(30):
            eng.update(1 / 60)
            if not bolt.alive:
                break
        self.assertFalse(bolt.alive)
        self.assertEqual([m for m in eng.marks if m[3] == "scorch"], [])

        # Special snare launch also uses emissive wisps instead of grey smoke balls
        vfx.clear()
        eng.fx_impact((0.0, 1.2, 0.0), 0.7, "net_launch", int(Side.RED))
        self.assertEqual([p for p in vfx.particles if p.kind == "smoke"], [])
        self.assertGreater(len(vfx.particles), 12)

        # Sculpted Imperial Recurve Warbow GLB is high-poly & multi-material
        bow_glb = os.path.join(config.ASSET_DIR, "models", "weapons", "W_elephant_bow.glb")
        with open(bow_glb, "rb") as fh:
            hdr = fh.read(20)
            jlen = struct.unpack_from("<I", hdr, 12)[0]
            j = json.loads(fh.read(jlen).decode("utf-8"))
        tot_verts = sum(j["accessors"][p["attributes"]["POSITION"]]["count"] for p in j["meshes"][0]["primitives"])
        self.assertGreater(tot_verts, 2500)
        self.assertGreaterEqual(len(j["materials"]), 5)

    def test_mesa_rocks_climbable_from_all_four_directions(self):
        from xianqi.battle.terrain import Terrain
        from xianqi.combat.fighter import Fighter, Intent, State
        from xianqi.game.arena import Arena
        from xianqi.render.environment import Env

        t_ss = Terrain.for_arena(Arena.BATTLE_SCARRED_LAND, Env.SKY)
        # Every Mesa_Rock (0, 1, 2) must be smoothly climbable to its summit from N, S, E, and W
        rocks = (
            ("Mesa_Rock_0", (9.99, -9.59), 2.80),
            ("Mesa_Rock_1", (-9.71, 9.64), 3.51),
            ("Mesa_Rock_2", (-2.27, -11.65), 2.56),
        )
        dirs = (
            ("S->N", (0.0, 2.2), (0.0, -1.0)),
            ("N->S", (0.0, -2.2), (0.0, 1.0)),
            ("W->E", (-2.2, 0.0), (1.0, 0.0)),
            ("E->W", (2.2, 0.0), (-1.0, 0.0)),
        )
        for rname, (cx, cz), top_y in rocks:
            for dname, (ox, oz), (mx, mz) in dirs:
                sx, sz = cx + ox, cz + oz
                f = Fighter(_DummyRig("polearm"), Kind.GENERAL, position=(sx, t_ss.surface_y(sx, sz), sz), terrain=t_ss)
                f.ground = f.position[1]
                climbed = False
                reached = False
                for _ in range(420):
                    f.update(1 / 60, Intent(move=(mx, mz)), None)
                    if f.state == State.CLIMB:
                        climbed = True
                    elif climbed and f.state != State.CLIMB and f.position[1] >= top_y - 0.08:
                        reached = True
                        break
                self.assertTrue(climbed, f"{rname} ({dname}) never entered CLIMB (pos={f.position})")
                self.assertTrue(reached, f"{rname} ({dname}) failed to reach summit {top_y} (pos={f.position}, state={f.state})")
                self.assertAlmostEqual(f.position[1], top_y, places=2)

    def test_showcase_intro_and_idle_clips_manifest(self):
        import json
        import os
        from xianqi import config
        from xianqi.battle import data

        with open(os.path.join(config.ASSET_DIR, "models", "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        sc_clips = manifest.get("showcase_clips", {})
        for kind, pkey in data.PIECE_KEY.items():
            self.assertIn(pkey, sc_clips, f"missing showcase_clips entry for {kind}")
            entry = sc_clips[pkey]
            for cname, expect_loop in (("Anim_Intro", False), ("Anim_Idle", True)):
                self.assertIn(cname, entry, f"{pkey} missing {cname}")
                meta = entry[cname]
                self.assertEqual(meta["loop"], expect_loop)
                self.assertGreater(meta["frames"], 60)
                self.assertTrue(os.path.exists(os.path.join(config.ASSET_DIR, meta["file"])), meta["file"])


if __name__ == "__main__":
    unittest.main()
