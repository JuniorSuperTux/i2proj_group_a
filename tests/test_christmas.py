"""Christmas mode for SKY, the splinter/snow contact, and the ultimate lock."""

import json
import math
import os
import sys
import tempfile
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from xianqi.battle import data
from xianqi.battle.state import BattleState, UltGauge
from xianqi.core.profile import Profile
from xianqi.game import Side
from xianqi.game.arena import Arena
from xianqi.game.kits import KITS
from xianqi.game.pieces import Kind
from xianqi.net import ClientSession, HostLink, HostSession, LobbyBeacon, LobbyBrowser
from xianqi.net import protocol as P
from xianqi.net.link import ClientLink
from xianqi.render import atmosphere, christmas, festive, santa
from xianqi.render.board_snow import BoardSnowField
from xianqi.render.debris import DebrisSystem
from xianqi.render.environment import Env

PORT = 48950


class FestiveCase(unittest.TestCase):
    def tearDown(self) -> None:
        festive.set_enabled(False)


class ChristmasSwitchTests(FestiveCase):
    def test_only_sky_is_dressed_up(self) -> None:
        plain = {e: atmosphere.get_board_atmosphere(e) for e in Env}
        festive.set_enabled(True)
        self.assertEqual([e for e in Env if festive.active(e)], [Env.SKY])
        self.assertEqual(atmosphere.get_board_atmosphere(Env.SEA), plain[Env.SEA])
        self.assertEqual(atmosphere.get_board_atmosphere(Env.LAVA), plain[Env.LAVA])
        self.assertGreater(atmosphere.get_board_atmosphere(Env.SKY).aurora, 0.0)
        self.assertEqual(plain[Env.SKY].aurora, 0.0)

    def test_arena_lights_stay_inside_the_shader_limit(self) -> None:
        festive.set_enabled(True)
        for arena in Arena:
            pos, col = atmosphere.get_arena_lights(Env.SKY, arena, 1.0)
            self.assertEqual(len(pos), len(col))
            self.assertLessEqual(len(pos), 14)
            self.assertIn((0.0, atmosphere.XMAS_STAR_Y, 0.0, 17.0), pos)

    def test_profile_keeps_the_choice(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            p = Profile(name="A", christmas=True)
            p.save(path)
            self.assertTrue(Profile.load(path).christmas)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"christmas": "yes", "default_env": "sky", "defaults_rev": 1}, fh)
            self.assertIs(Profile.load(path).christmas, True)       # not a bool: the default stands

    def test_beacon_and_messages(self) -> None:
        self.assertIs(P.start("x", [], env="sky", christmas=True)["christmas"], True)
        self.assertIs(P.start("x", [])["christmas"], False)
        beacon = LobbyBeacon("Santa", 47800)
        try:
            beacon.christmas = True
            browser = LobbyBrowser.__new__(LobbyBrowser)
            browser.lobbies = {}
            browser._ingest(beacon.payload(), "192.168.1.9", 10.0)
            self.assertIs(next(iter(browser.lobbies.values())).christmas, True)
        finally:
            beacon.close()

    def test_host_choice_reaches_the_guest(self) -> None:
        host = HostSession("Host", port=PORT)
        host.christmas = True
        client = ClientSession("Guest", "127.0.0.1", host.port)
        try:
            end = time.monotonic() + 5.0
            while time.monotonic() < end and not (client.state == "joined" and host.has_guest):
                host.poll(), client.poll()
                time.sleep(0.005)
            self.assertIs(client.christmas, True)
            names = {Side.RED: "Host", Side.BLACK: "Guest"}
            HostLink(host, None, names, "sky", christmas=True)
            start = None
            while time.monotonic() < end and start is None:
                host.poll()
                start = next((e.msg for e in client.poll() if e.kind == "message" and e.msg["t"] == P.T.START), None)
            self.assertIs(start["christmas"], True)
            link = ClientLink(client, names, start["start_fen"], start["moves"], start["env"],
                              christmas=start["christmas"])
            self.assertTrue(link.christmas)
        finally:
            client.close()
            host.close()


class DefaultLookTests(unittest.TestCase):
    def _load(self, saved: dict | None) -> Profile:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            if saved is not None:
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(saved, fh)
            p = Profile.load(path)
            p.save(path)
            again = Profile.load(path)
            self.assertEqual((p.env, p.default_env, p.christmas), (again.env, again.default_env, again.christmas))
            return p

    def test_new_player_starts_in_the_christmas_sky(self) -> None:
        p = self._load(None)
        self.assertEqual((p.env, p.default_env, p.christmas), ("sky", "sky", True))

    def test_old_sea_default_moves_to_sky_once(self) -> None:
        p = self._load({"default_env": "sea", "last_env": "sea", "christmas": False})
        self.assertEqual((p.env, p.christmas), ("sky", True))
        p = self._load({"default_env": "sea", "christmas": False, "defaults_rev": 1})
        self.assertEqual((p.env, p.christmas), ("sea", False))

    def test_a_chosen_battlefield_is_kept(self) -> None:
        self.assertEqual(self._load({"default_env": "lava"}).env, "lava")
        self.assertEqual(self._load({"default_env": "last", "last_env": "sea"}).env, "sea")


class SantaTests(unittest.TestCase):
    def test_flight_is_smooth_and_in_open_sky(self) -> None:
        pts = [santa.path(i * 0.5) for i in range(int(santa.LENGTH * 2) + 4)]
        for p, q in zip(pts, pts[1:]):
            self.assertLess(math.dist(p, q), 0.56)
        self.assertLess(max(math.hypot(p[0], p[2]) for p in pts), 70.0)      # the palace starts 80 m out
        self.assertGreater(min(p[1] for p in pts), 5.0)
        self.assertLess(max(p[2] for p in pts), 0.0)                         # never behind the camera

    def test_geometry(self) -> None:
        for name, d in santa.build().items():
            self.assertTrue(d.parts, name)
            for mat, lst in d.parts.items():
                self.assertIn(mat, christmas.MATERIALS)
                for m in lst:
                    self.assertTrue(np.isfinite(np.array(m.pos + m.nrm)).all())


class DecorationTests(FestiveCase):
    def _bounds(self, decor):
        pts = [np.array(m.pos).reshape(-1, 3) for mat, lst in decor.parts.items() if mat != "wire" for m in lst if m.idx]
        return np.concatenate(pts)

    def test_meshes_fit_16_bit_indices_and_are_finite(self) -> None:
        for d in [*christmas.build_board().values(), *(christmas.build_arena(a, lambda x, z: 0.0) for a in Arena)]:
            for mat, lst in d.parts.items():
                self.assertIn(mat, christmas.MATERIALS)
                for m in lst:
                    self.assertLess(m.count, 65535)
                    self.assertTrue(np.isfinite(np.array(m.pos + m.nrm)).all())

    def test_arena_props_stay_out_of_the_fighting_area(self) -> None:
        """Nothing solid-looking below 3 m inside the barrier, except the wreaths on the obelisks (3 m up)."""
        for arena in Arena:
            p = self._bounds(christmas.build_arena(arena, lambda x, z: 0.0))
            inside = (np.maximum(abs(p[:, 0]), abs(p[:, 2])) < 15.8) & (p[:, 1] < 2.9)
            self.assertEqual(int(inside.sum()), 0, arena)

    def test_board_trees_do_not_cover_the_corner_squares(self) -> None:
        p = self._bounds(christmas.build_board()["board"])
        low = p[p[:, 1] < 0.6]
        self.assertGreater(float(np.min(np.maximum(-low[:, 0], low[:, 0] - 8.0))), 0.42)


class SnowDebrisTests(FestiveCase):
    def test_christmas_snow_is_deeper(self) -> None:
        self.assertGreater(BoardSnowField(deep=True).depth.mean(), 1.5 * BoardSnowField(deep=False).depth.mean())

    def test_splinters_dig_into_the_snow(self) -> None:
        import random
        debris, snow = DebrisSystem(Env.SKY), BoardSnowField(deep=True)
        debris._rebuild = lambda side: None        # no GPU in unit tests
        before = snow.depth.copy()
        debris.shatter((4.0, 0.0, -2.0), (0.0, 0.0, 0.0), Side.RED, rng=random.Random(3))
        hits = 0
        for _ in range(180):
            debris.update(1 / 60)
            hits += len(debris.contacts)
            snow.debris_contacts(debris.contacts)
        self.assertGreater(hits, 8)
        self.assertEqual(debris.contacts, [])
        self.assertGreater(float((before - snow.depth).max()), 0.2)
        self.assertGreater(len(snow.puffs), 0)


class BalanceTests(unittest.TestCase):
    def test_ultimate_costs(self) -> None:
        self.assertEqual(KITS[Kind.ADVISOR].ult_cost, 75)
        self.assertEqual(KITS[Kind.CHARIOT].ult_cost, 75)
        self.assertEqual(KITS[Kind.SOLDIER].ult_cost, 100)

    def test_chariot_special_is_half(self) -> None:
        st = BattleState.create(Kind.CHARIOT, Kind.SOLDIER)
        self.assertAlmostEqual(st.side_abilities[Side.RED][1].cooldown, data.COOLDOWN_SPECIAL / 2)

    def test_full_gauge_is_locked_for_five_seconds(self) -> None:
        self.assertEqual(data.ULT_LOCK_SEC, 5.0)
        g = UltGauge(cost=100)
        g.add(100)
        self.assertTrue(g.ready)
        self.assertTrue(g.try_fire())
        g.add(100)
        self.assertFalse(g.ready)
        self.assertFalse(g.try_fire())
        g.lock = 0.0
        self.assertTrue(g.try_fire())

    def test_lock_counts_down_with_the_round(self) -> None:
        st = BattleState.create(Kind.HORSE, Kind.SOLDIER)
        g = st.ults[Side.RED]
        g.add(1000)
        g.lock = data.ULT_LOCK_SEC
        for _ in range(int(4.8 * 60)):
            st.update(1 / 60)
        self.assertFalse(g.ready)
        for _ in range(int(0.4 * 60)):
            st.update(1 / 60)
        self.assertTrue(g.ready)


if __name__ == "__main__":
    unittest.main()
