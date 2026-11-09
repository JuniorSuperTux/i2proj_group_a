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


if __name__ == "__main__":
    unittest.main()
