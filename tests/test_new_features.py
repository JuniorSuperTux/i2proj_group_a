"""Unit tests for first-boot graphics setup, Join Lobby lock, dynamic keybinds,
Spotify-style music shuffle & metadata parsing, Now Playing HUD, barrier intro choreography,
high-fidelity Sea rain audio, timer warnings, board zoom parity, and combat balance."""

from __future__ import annotations

import base64
import os
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.battle import data
from xianqi.battle.barrier_band import (
    BARRIER_BUILD_DUR,
    BARRIER_BUILD_START,
    BARRIER_HOLO_DUR,
    BARRIER_HOLO_START,
    barrier_intro_state,
)
from xianqi.battle.hud import BattleHUD
from xianqi.battle.state import BattleState
from xianqi.core.inputs import InputBindings
from xianqi.core.profile import Profile
from xianqi.game import Kind, Side
from xianqi.music import (
    DEFAULT_ARTIST_PLACEHOLDER,
    DEFAULT_TITLE_PLACEHOLDER,
    PerceptualShuffler,
    TrackMetadata,
    discover_music_files,
    read_track_metadata,
)
from xianqi.render.rain_audio import RAIN_LOOP_SEC, RAIN_SAMPLE_RATE, _synth_rain_loop
from xianqi.scenes.fighters import format_skill_keybinds, slot_tag_for
from xianqi.scenes.game import BOARD_CAM_DIST, GameScene, check_timer_warnings
from xianqi.scenes.join_lobby import JoinLobbyScene


class FirstBootAndJoinLobbyTests(unittest.TestCase):
    def test_first_boot_highest_graphics_and_hdr_detection(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "profile.json")
            self.assertFalse(Profile.exists(cfg))
            p_sdr = Profile()
            p_sdr.apply_highest_graphics(hdr_supported=False)
            self.assertEqual(p_sdr.quality, "ultra")
            self.assertTrue(p_sdr.ray_tracing)
            self.assertFalse(p_sdr.rt_half_res)
            self.assertTrue(p_sdr.fxaa)
            self.assertFalse(p_sdr.hdr)

            p_hdr = Profile()
            p_hdr.apply_highest_graphics(hdr_supported=True)
            self.assertTrue(p_hdr.hdr)
            p_hdr.save(cfg)
            self.assertTrue(Profile.exists(cfg))

    def test_join_lobby_direct_address_disabled_when_lan_lobby_selected(self):
        scene = JoinLobbyScene.__new__(JoinLobbyScene)
        scene.selected_lobby_id = ""
        scene.session = None
        self.assertFalse(scene._direct_address_disabled())

        scene.selected_lobby_id = "lan-123"
        scene.session = object()
        self.assertTrue(scene._direct_address_disabled())

        scene.selected_lobby_id = ""
        self.assertFalse(scene._direct_address_disabled())


class KeybindDisplayTests(unittest.TestCase):
    def test_fighters_page2_tags_and_descriptions_follow_active_keybinds(self):
        binds = InputBindings()
        binds.set_bind("combat_basic", "KEY_J")
        binds.set_bind("combat_special", "KEY_K")
        binds.set_bind("combat_ultimate", "KEY_L")
        self.assertEqual(slot_tag_for(0, binds), "[J] BASIC")
        self.assertEqual(slot_tag_for(1, binds), "[K] SPECIAL")
        self.assertEqual(slot_tag_for(2, binds), "[L] ULTIMATE")
        self.assertEqual(
            format_skill_keybinds("Click LMB to shoot, or hold LMB to aim.", binds),
            "Click J to shoot, or hold J to aim.",
        )


class MusicInfrastructureTests(unittest.TestCase):
    def test_perceptual_shuffler_full_cycle_anti_repeat_and_artist_spacing(self):
        pool = ["a1", "a2", "a3", "b1", "b2", "b3", "c1", "c2", "c3"]
        groups = {k: k[0] for k in pool}
        sh = PerceptualShuffler(rng=random.Random(12345))

        # 3 full cycles = 27 picks
        picks = [sh.next(pool, groups) for _ in range(27)]
        for cycle in range(3):
            chunk = picks[cycle * 9:(cycle + 1) * 9]
            self.assertEqual(sorted(chunk), sorted(pool), "Each cycle must cover all tracks fairly")
        # Never repeats the exact same track back-to-back (including across cycle boundaries)
        for i in range(1, len(picks)):
            self.assertNotEqual(picks[i], picks[i - 1])
        # Artist clustering should be strongly avoided
        same_artist_adj = sum(1 for i in range(1, len(picks)) if groups[picks[i]] == groups[picks[i - 1]])
        self.assertLessEqual(same_artist_adj, 2)

    def test_discover_per_battlefield_music_structure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "menu_bgm.ogg").write_bytes(b"OggS")
            (root / "combat_bgm.ogg").write_bytes(b"OggS")
            (root / "combat_sea_storm_bgm.ogg").write_bytes(b"OggS")
            (root / "combat" / "sky").mkdir(parents=True)
            (root / "combat" / "sky" / "cloud_duel.ogg").write_bytes(b"OggS")
            (root / "combat" / "lava").mkdir(parents=True)
            (root / "combat" / "lava" / "magma_clash.mp3").write_bytes(b"ID3")

            found = {k: (grp, bf) for k, _p, grp, bf in discover_music_files(root)}
            self.assertEqual(found["menu"], ("menu", None))
            self.assertEqual(found["combat"], ("combat", None))
            self.assertEqual(found["combat_sea_storm"], ("combat", "sea"))
            self.assertEqual(found["combat/sky/cloud_duel"], ("combat", "sky"))
            self.assertEqual(found["combat/lava/magma_clash"], ("combat", "lava"))

    def test_metadata_extraction_ogg_mp3_wav_and_placeholder(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. Synthetic Ogg Vorbis comment packet with TITLE, ARTIST & METADATA_BLOCK_PICTURE
            fake_png = b"\x89PNG\r\n\x1a\nFAKEPNGDATA"
            pic_blk = (
                struct.pack(">II", 3, len(b"image/png")) + b"image/png"
                + struct.pack(">I", 0) + struct.pack(">IIII", 64, 64, 32, 0)
                + struct.pack(">I", len(fake_png)) + fake_png
            )
            b64_pic = base64.b64encode(pic_blk)
            comments = [b"TITLE=Crimson River", b"ARTIST=Jade Ensemble", b"METADATA_BLOCK_PICTURE=" + b64_pic]
            payload = bytearray(b"\x03vorbis")
            payload += struct.pack("<I", 4) + b"test"
            payload += struct.pack("<I", len(comments))
            for c in comments:
                payload += struct.pack("<I", len(c)) + c
            # Wrap in single OggS page
            segs = []
            rem = len(payload)
            while rem >= 255:
                segs.append(255)
                rem -= 255
            segs.append(rem)
            ogg_page = b"OggS" + bytes(22) + bytes([len(segs)]) + bytes(segs) + bytes(payload)
            ogg_p = root / "tagged.ogg"
            ogg_p.write_bytes(ogg_page)
            m_ogg = read_track_metadata(ogg_p, key="combat_test")
            self.assertTrue(m_ogg.has_metadata)
            self.assertEqual(m_ogg.display_title, "Crimson River")
            self.assertEqual(m_ogg.display_artist, "Jade Ensemble")
            self.assertEqual(m_ogg.cover_bytes, fake_png)

            # 2. Synthetic MP3 ID3v2.3 with TIT2, TPE1, APIC
            f_tit = b"TIT2" + struct.pack(">IH", len(b"\x03Sky Citadel"), 0) + b"\x03Sky Citadel"
            f_art = b"TPE1" + struct.pack(">IH", len(b"\x03Cloud Bard"), 0) + b"\x03Cloud Bard"
            apic_body = b"\x00image/png\x00\x03\x00" + fake_png
            f_pic = b"APIC" + struct.pack(">IH", len(apic_body), 0) + apic_body
            body = f_tit + f_art + f_pic
            sz = len(body)
            syncsafe = bytes([(sz >> 21) & 0x7F, (sz >> 14) & 0x7F, (sz >> 7) & 0x7F, sz & 0x7F])
            mp3_p = root / "tagged.mp3"
            mp3_p.write_bytes(b"ID3\x03\x00\x00" + syncsafe + body)
            m_mp3 = read_track_metadata(mp3_p)
            self.assertEqual(m_mp3.display_title, "Sky Citadel")
            self.assertEqual(m_mp3.display_artist, "Cloud Bard")
            self.assertEqual(m_mp3.cover_bytes, fake_png)

            # 3. Missing metadata placeholder fallback
            empty_p = root / "untagged.ogg"
            empty_p.write_bytes(b"OggS" + bytes(64))
            m_empty = read_track_metadata(empty_p)
            self.assertFalse(m_empty.has_metadata)
            self.assertEqual(m_empty.display_title, DEFAULT_TITLE_PLACEHOLDER)
            self.assertEqual(m_empty.display_artist, DEFAULT_ARTIST_PLACEHOLDER)
            self.assertIsNone(m_empty.cover_bytes)

    def test_now_playing_hud_triggers_after_start_and_persists_all_duel(self):
        self.assertEqual(BattleHUD.now_playing_progress("countdown", 2.0), (0.0, 0.0))
        self.assertEqual(BattleHUD.now_playing_progress("fight", 0.20), (0.0, 0.0))
        a_in, s_in = BattleHUD.now_playing_progress("fight", 0.75)
        self.assertGreater(a_in, 0.0)
        self.assertLess(a_in, 1.0)
        self.assertEqual(a_in, s_in)
        self.assertEqual(BattleHUD.now_playing_progress("fight", 2.0), (1.0, 1.0))
        # Stays visible throughout the entire fight without disappearing
        self.assertEqual(BattleHUD.now_playing_progress("fight", 120.0), (1.0, 1.0))
        self.assertEqual(BattleHUD.now_playing_progress("result", 120.0), (0.0, 0.0))

    def test_boss_track_discovery_and_general_exclusive_routing(self):
        from xianqi.battle.duel import DuelSetup
        from xianqi.battle.scene import DuelScene
        from xianqi.game.pieces import Kind, Side
        from xianqi.music import Bgm, TrackMetadata

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "combat" / "lava").mkdir(parents=True)
            (root / "combat" / "lava" / "city_crisis.ogg").write_bytes(b"OggS")
            (root / "combat" / "lava" / "boss_nux_walpurgis.ogg").write_bytes(b"OggS")
            (root / "combat" / "sky").mkdir(parents=True)
            (root / "combat" / "sky" / "to_the_abyss.ogg").write_bytes(b"OggS")
            (root / "combat" / "sky" / "BOSS-BATTLE Credens Justitiam.ogg").write_bytes(b"OggS")
            (root / "combat" / "sea").mkdir(parents=True)
            (root / "combat" / "sea" / "evoking_memories.ogg").write_bytes(b"OggS")

            found = {k: (grp, bf) for k, _p, grp, bf in discover_music_files(root)}
            self.assertEqual(found["combat/lava/city_crisis"], ("combat", "lava"))
            self.assertEqual(found["boss/lava/boss_nux_walpurgis"], ("boss", "lava"))
            self.assertEqual(found["combat/sky/to_the_abyss"], ("combat", "sky"))
            self.assertEqual(found["boss/sky/BOSS-BATTLE Credens Justitiam"], ("boss", "sky"))
            self.assertEqual(found["combat/sea/evoking_memories"], ("combat", "sea"))

        # Verify Bgm routes boss=True exclusively to boss tracks and boss=False never picks them
        b = Bgm()
        b.ready = True
        b.streams = {
            "combat/lava/city_crisis": object(),
            "boss/lava/boss_nux_walpurgis": object(),
            "combat/sky/to_the_abyss": object(),
            "boss/sky/boss_credens_justitiam": object(),
            "combat/sea/evoking_memories": object(),
        }
        b.metadata = {k: TrackMetadata(key=k, path=Path(k)) for k in b.streams}
        b.combat_by_env = {
            "lava": ["combat/lava/city_crisis"],
            "sky": ["combat/sky/to_the_abyss"],
            "sea": ["combat/sea/evoking_memories"],
        }
        b.boss_by_env = {
            "lava": ["boss/lava/boss_nux_walpurgis"],
            "sky": ["boss/sky/boss_credens_justitiam"],
            "sea": [],
        }
        b.track_group = {k: ("boss" if k.startswith("boss/") else "combat") for k in b.streams}

        # Non-General combat on Lava/Sky/Sea MUST NEVER select boss tracks
        for _ in range(6):
            b.play(None)
            b.play("combat", env="lava", boss=False)
            self.assertEqual(b.target, "combat/lava/city_crisis")
            b.play(None)
            b.play("combat", env="sky", boss=False)
            self.assertEqual(b.target, "combat/sky/to_the_abyss")
            b.play(None)
            b.play("combat", env="sea", boss=False)
            self.assertEqual(b.target, "combat/sea/evoking_memories")

        # General combat on Lava/Sky selects that battlefield's boss theme
        b.play(None)
        b.play("combat", env="lava", boss=True)
        self.assertEqual(b.target, "boss/lava/boss_nux_walpurgis")
        b.play(None)
        b.play("combat", env="sky", boss=True)
        self.assertEqual(b.target, "boss/sky/boss_credens_justitiam")

        # General combat on Sea (no Sea-specific boss track) MUST STILL play a boss theme!
        b.play(None)
        b.play("combat", env="sea", boss=True)
        self.assertIn(b.target, ("boss/lava/boss_nux_walpurgis", "boss/sky/boss_credens_justitiam"))

        # Synced track key overrides local shuffle so Host & Guest play the exact same song
        b.play(None)
        b.play("combat", env="sea", boss=False, track="combat/lava/city_crisis")
        self.assertEqual(b.target, "combat/lava/city_crisis")

        # DuelScene.is_boss_battle detects General on either side
        ds_gen_atk = DuelScene.__new__(DuelScene)
        ds_gen_atk.setup = DuelSetup(Kind.GENERAL, Kind.SOLDIER, Side.RED, Side.RED)
        self.assertTrue(ds_gen_atk.is_boss_battle)

        ds_gen_def = DuelScene.__new__(DuelScene)
        ds_gen_def.setup = DuelSetup(Kind.HORSE, Kind.GENERAL, Side.RED, Side.RED)
        self.assertTrue(ds_gen_def.is_boss_battle)

        ds_gen_both = DuelScene.__new__(DuelScene)
        ds_gen_both.setup = DuelSetup(Kind.GENERAL, Kind.GENERAL, Side.RED, Side.RED)
        self.assertTrue(ds_gen_both.is_boss_battle)

        ds_normal = DuelScene.__new__(DuelScene)
        ds_normal.setup = DuelSetup(Kind.CHARIOT, Kind.QUEEN, Side.RED, Side.RED)
        self.assertFalse(ds_normal.is_boss_battle)

    def test_networked_duel_syncs_battle_bgm_across_host_and_guest(self):
        from xianqi.game.board import Board
        from xianqi.game.match import Match
        from xianqi.game.pieces import Kind, Piece, Side
        from xianqi.net import protocol as P
        from xianqi.net.link import ClientLink, HostLink

        # Board where Red General (4,0) can capture Black Soldier (4,1),
        # and Red Chariot (0,0) can capture Black Chariot (0,9)
        b = Board()
        b.set(4, 0, Piece(Kind.GENERAL, Side.RED))
        b.set(4, 1, Piece(Kind.SOLDIER, Side.BLACK))
        b.set(4, 9, Piece(Kind.GENERAL, Side.BLACK))
        b.set(0, 0, Piece(Kind.CHARIOT, Side.RED))
        b.set(0, 9, Piece(Kind.CHARIOT, Side.BLACK))
        fen = b.to_fen()

        sent: list[dict] = []
        fake_sess = SimpleNamespace(
            send=lambda m, reliable=True: sent.append(m),
            flush=lambda: None,
            poll=lambda: [],
            ping_ms=10,
            connected=True,
        )
        names = {Side.RED: "Host", Side.BLACK: "Guest"}
        host = HostLink(fake_sess, None, names, env="sea", host_side=Side.RED)
        host.match = Match(start_fen=fen, unrestricted=True)
        guest = ClientLink(fake_sess, names, fen, [], env="sea", local_side=Side.BLACK)

        # 1. General capture on Sea -> host picks Sea's dedicated boss theme and guest receives the exact same key
        host._begin_duel("4041")
        self.assertIsNotNone(host.duel)
        self.assertEqual(host.duel.bgm_track, "boss/sea/boss_smile_at_my_cursed_dream")
        ds_msg = next(m for m in sent if m.get("t") == P.T.DUEL_START)
        self.assertEqual(ds_msg.get("bgm"), host.duel.bgm_track)
        guest._on_duel_start(ds_msg)
        self.assertIsNotNone(guest.duel)
        self.assertEqual(guest.duel.bgm_track, host.duel.bgm_track)

        # 2. Non-General capture on Sea -> host picks a normal Sea combat track and guest receives the exact same key
        sent.clear()
        host.duel = None
        guest.duel = None
        host._begin_duel("0009")
        self.assertIsNotNone(host.duel)
        self.assertTrue(host.duel.bgm_track.startswith("combat/sea/"), f"Expected Sea combat track, got {host.duel.bgm_track!r}")
        ds_msg2 = next(m for m in sent if m.get("t") == P.T.DUEL_START)
        self.assertEqual(ds_msg2.get("bgm"), host.duel.bgm_track)
        guest._on_duel_start(ds_msg2)
        self.assertIsNotNone(guest.duel)
        self.assertEqual(guest.duel.bgm_track, host.duel.bgm_track)

    def test_main_menu_bgm_indicator_layout_below_licenses(self):
        import pyray as rl
        from xianqi.ui.music_hud import _build_cd_image, main_menu_bgm_rect, marquee_scroll_offset

        lic = rl.Rectangle(1700.0, 34.0, 152.0, 38.0)
        card = main_menu_bgm_rect(1920.0, 1.0, lic)
        # Right-aligned with LICENSES and positioned cleanly below it with no overlap
        self.assertAlmostEqual(card.x + card.width, lic.x + lic.width, places=3)
        self.assertGreater(card.y, lic.y + lic.height)
        # Enlarged card footprint for improved title/artist legibility
        self.assertGreaterEqual(card.width, 250.0)
        self.assertGreaterEqual(card.height, 260.0)
        # Supersampled spinning CD image generates cleanly with hollow spindle center
        cd_img = _build_cd_image()
        self.assertEqual(cd_img.size, (256, 256))
        self.assertEqual(cd_img.getpixel((128, 128))[3], 0)
        self.assertGreater(cd_img.getpixel((128, 30))[3], 200)

        # Ping-pong marquee: no scroll when text fits
        self.assertEqual(marquee_scroll_offset(120.0, 200.0, 5.0), 0.0)
        # Overflow = 100 px, speed = 50 px/s -> travel = 2.0 s, pause = 2.5 s, cycle = 9.0 s
        self.assertEqual(marquee_scroll_offset(300.0, 200.0, 0.0, speed=50.0, pause_sec=2.5), 0.0)
        self.assertEqual(marquee_scroll_offset(300.0, 200.0, 2.4, speed=50.0, pause_sec=2.5), 0.0)
        # Mid forward scroll (left -> right across title)
        self.assertAlmostEqual(marquee_scroll_offset(300.0, 200.0, 3.5, speed=50.0, pause_sec=2.5), 50.0, places=4)
        # Reached right end and holding during pause
        self.assertAlmostEqual(marquee_scroll_offset(300.0, 200.0, 4.5, speed=50.0, pause_sec=2.5), 100.0, places=4)
        self.assertAlmostEqual(marquee_scroll_offset(300.0, 200.0, 6.9, speed=50.0, pause_sec=2.5), 100.0, places=4)
        # Mid return scroll (right -> left back to start)
        self.assertAlmostEqual(marquee_scroll_offset(300.0, 200.0, 8.0, speed=50.0, pause_sec=2.5), 50.0, places=4)
        # Returned cleanly to left edge on cycle wrap
        self.assertAlmostEqual(marquee_scroll_offset(300.0, 200.0, 9.0, speed=50.0, pause_sec=2.5), 0.0, places=4)

    def test_project_music_assets_discovered_tagged_and_calibrated(self):
        from xianqi.music import MUSIC_DIR, TRACK_VOL, collect_metadata_chars

        entries = discover_music_files(MUSIC_DIR)
        self.assertEqual(len(entries), 24)
        by_bucket: dict[tuple[str, str | None], list[str]] = {}
        for key, path, grp, bf in entries:
            by_bucket.setdefault((grp, bf), []).append(key)
            self.assertEqual(path.suffix.lower(), ".ogg")
            self.assertIn(key, TRACK_VOL, f"Missing LUFS calibration for {key}")
            meta = read_track_metadata(path, key=key, battlefield=bf)
            self.assertTrue(meta.has_metadata, f"Missing tags on {path}")
            self.assertIsNotNone(meta.cover_bytes, f"Missing embedded cover on {path}")
        self.assertEqual(len(by_bucket[("menu", None)]), 5)
        self.assertEqual(len(by_bucket[("combat", "sea")]), 6)
        self.assertEqual(by_bucket[("boss", "sea")], ["boss/sea/boss_smile_at_my_cursed_dream"])
        self.assertEqual(len(by_bucket[("combat", "sky")]), 5)
        self.assertEqual(by_bucket[("boss", "sky")], ["boss/sky/boss_credens_justitiam"])
        self.assertEqual(len(by_bucket[("combat", "lava")]), 5)
        self.assertEqual(by_bucket[("boss", "lava")], ["boss/lava/boss_nux_walpurgis"])
        # Non-ASCII composer characters are collected for CJK font preloading
        cjk = collect_metadata_chars(MUSIC_DIR)
        for ch in "梶浦由記横山克":
            self.assertIn(ch, cjk)

    def test_shatter_submenu_ui_materializes_from_transparent_while_zooming_forward(self):
        from xianqi.render.shatter import shatter_ui_materialization

        a0, s0, y0 = shatter_ui_materialization(0.0)
        self.assertEqual(a0, 0.0)
        self.assertLess(s0, 0.90)
        self.assertGreater(y0, 10.0)

        a_mid, s_mid, y_mid = shatter_ui_materialization(0.45)
        self.assertGreater(a_mid, 0.1)
        self.assertLess(a_mid, 0.9)
        self.assertGreater(s_mid, s0)
        self.assertLess(y_mid, y0)

        a1, s1, y1 = shatter_ui_materialization(1.0)
        self.assertEqual(a1, 1.0)
        self.assertEqual(s1, 1.0)
        self.assertEqual(y1, 0.0)


class BarrierAndBoardTests(unittest.TestCase):
    def test_barrier_intro_choreography_build_then_holo_fade(self):
        # Before camera lowers: hidden
        self.assertEqual(barrier_intro_state("connecting", 0.0), (0.0, 0.0))
        self.assertEqual(barrier_intro_state("countdown", 0.20), (0.0, 0.0))
        # Mid-construction: building upward, holo ring STILL invisible
        b_mid, h_mid = barrier_intro_state("countdown", BARRIER_BUILD_START + BARRIER_BUILD_DUR * 0.5)
        self.assertGreater(b_mid, 0.3)
        self.assertLess(b_mid, 0.7)
        self.assertEqual(h_mid, 0.0)
        # After construction completes: holo ring fades in
        b_post, h_post = barrier_intro_state("countdown", BARRIER_HOLO_START + BARRIER_HOLO_DUR * 0.5)
        self.assertEqual(b_post, 1.0)
        self.assertGreater(h_post, 0.3)
        self.assertLess(h_post, 0.7)
        # Fight / intro_skip: steady full barrier + holo
        self.assertEqual(barrier_intro_state("fight", 0.0), (1.0, 1.0))
        self.assertEqual(barrier_intro_state("countdown", 0.1, intro_skip=True), (1.0, 1.0))

    def test_board_camera_dist_matches_with_and_without_timer(self):
        gs = GameScene.__new__(GameScene)
        gs.link = SimpleNamespace(clock_enabled=False)
        d_no_timer = gs._board_cam_dist()
        gs.link = SimpleNamespace(clock_enabled=True)
        d_timer = gs._board_cam_dist()
        self.assertEqual(d_no_timer, BOARD_CAM_DIST)
        self.assertEqual(d_timer, d_no_timer)

    def test_timer_warnings_5min_only_above_5m_and_1min_always(self):
        # 10-minute match: 5m warning fires at <=300s, 1m warning fires at <=60s (each once)
        w10: set[int] = set()
        self.assertIsNone(check_timer_warnings(10, 350.0, w10))
        self.assertEqual(check_timer_warnings(10, 299.5, w10), 5)
        self.assertIsNone(check_timer_warnings(10, 250.0, w10))
        self.assertEqual(check_timer_warnings(10, 59.8, w10), 1)
        self.assertIsNone(check_timer_warnings(10, 30.0, w10))

        # 5-minute match: 5m warning MUST NOT apply; 1m warning DOES apply
        w5: set[int] = set()
        self.assertIsNone(check_timer_warnings(5, 299.0, w5))
        self.assertIsNone(check_timer_warnings(5, 120.0, w5))
        self.assertEqual(check_timer_warnings(5, 59.5, w5), 1)

        # 3-minute match: 5m warning MUST NOT apply; 1m warning DOES apply
        w3: set[int] = set()
        self.assertIsNone(check_timer_warnings(3, 179.0, w3))
        self.assertEqual(check_timer_warnings(3, 60.0, w3), 1)

        # Disabled timer: never warns
        w0: set[int] = set()
        self.assertIsNone(check_timer_warnings(0, 30.0, w0))


class RainAndCombatBalanceTests(unittest.TestCase):
    def test_high_fidelity_sea_rain_loop_sample_rate_and_spectrum(self):
        samples = _synth_rain_loop(seed=404)
        self.assertEqual(RAIN_SAMPLE_RATE, 44100)
        self.assertEqual(len(samples), int(RAIN_SAMPLE_RATE * RAIN_LOOP_SEC))
        peak = max(abs(s) for s in samples)
        self.assertGreater(peak, 0.05)
        # Verify realistic high-frequency rainfall energy via average sample-to-sample diff
        hf = sum(abs(samples[i] - samples[i - 1]) for i in range(1, 20000)) / 19999.0
        self.assertGreater(hf, 0.015)

    def test_horse_special_cooldown_2s_and_soldier_move_speed_1_5x(self):
        self.assertEqual(data.SPECIAL_CD_OVERRIDE[Kind.HORSE], 2.0)
        self.assertAlmostEqual(data.KIT[Kind.SOLDIER].move, 1.5, places=4)
        st = BattleState.create(Kind.HORSE, Kind.SOLDIER)
        horse_special = st.side_abilities[Side.RED][1]
        soldier_special = st.side_abilities[Side.BLACK][1]
        self.assertAlmostEqual(horse_special.cooldown, 2.0, places=4)
        self.assertAlmostEqual(soldier_special.cooldown, data.COOLDOWN_SPECIAL, places=4)

    def test_horse_ultimate_duration_is_3_5_seconds(self):
        from xianqi.combat.fighter import Fighter
        from xianqi.ui.skill_showcase import SHOWCASE_META

        self.assertAlmostEqual(data.KIT[Kind.HORSE].ult_time, 3.5, places=4)
        ult_spec = next(s for s in SHOWCASE_META[Kind.HORSE]["skills"] if s["key"] == "ult")
        self.assertIn("3.5s", ult_spec["metrics"])

        horse = Fighter(rig=None, piece=Kind.HORSE)
        horse.activate_ult()
        self.assertAlmostEqual(horse.ult_left, 3.5, places=4)
        self.assertTrue(horse.horse_buff)

    def test_fighters_vertical_board_rail_sits_beside_board_and_maximizes_height(self):
        import pyray as rl
        from xianqi.scenes.fighters import compute_fighter_board_slot
        from xianqi.ui.miniboard import board_height

        # Typical 1080p right panel (sc=1.2)
        right = rl.Rectangle(1250.0, 19.2, 558.0, 1041.6)
        slot_h = 487.0
        rail, brect = compute_fighter_board_slot(right, 33.6, slot_h, 1.2)
        # Vertical label rail is strictly to the left of the mini-board, never on top of it
        self.assertLess(rail.x + rail.width, brect.x)
        self.assertAlmostEqual(rail.y, brect.y, places=3)
        self.assertAlmostEqual(rail.height, brect.height, places=3)
        # Full slot height goes to the board (no top header stealing vertical space)
        self.assertAlmostEqual(brect.height, slot_h, places=2)
        self.assertAlmostEqual(brect.height, board_height(brect.width), places=2)
        # Both rail and board stay strictly inside the right panel
        self.assertGreaterEqual(rail.x, right.x)
        self.assertLessEqual(brect.x + brect.width, right.x + right.width)

    def test_submenu_rail_widget_coherence_across_licenses_settings_rules_fighters(self):
        from xianqi.ui.widgets import submenu_frame_layout, submenu_sidebar_tab_rects

        for w, h, sc in ((1280.0, 720.0, 0.8), (1920.0, 1080.0, 1.2)):
            side, stage, pad, gap = submenu_frame_layout(w, h, sc, floating=False)
            self.assertAlmostEqual(side.x, pad, places=3)
            self.assertAlmostEqual(side.y, pad, places=3)
            self.assertAlmostEqual(stage.x, side.x + side.width + gap, places=3)
            self.assertAlmostEqual(side.height, stage.height, places=3)

            # Floating mode (Settings & Licenses) is centered and smaller on wide screens,
            # yet keeps the exact same sidebar width and tab geometry as Rules & Fighters.
            f_side, f_stage, _fpad, fgap = submenu_frame_layout(w, h, sc, floating=True)
            self.assertAlmostEqual(f_stage.x, f_side.x + f_side.width + fgap, places=3)
            self.assertAlmostEqual(f_side.height, f_stage.height, places=3)
            f_total_w = (f_stage.x + f_stage.width) - f_side.x
            self.assertAlmostEqual(f_side.x, (w - f_total_w) * 0.5, places=3)
            self.assertAlmostEqual(f_side.y, (h - f_side.height) * 0.5, places=3)
            self.assertAlmostEqual(f_side.width, side.width, places=3)
            if w >= 1920.0:
                self.assertLess(f_total_w, (stage.x + stage.width) - side.x)
                self.assertLess(f_side.height, side.height)

            # 4 (Settings), 5 (Rules), 7 (Licenses), 8 (Fighters, evenly distributed) all share identical tab width & height
            rects_4 = submenu_sidebar_tab_rects(f_side, 4, sc)
            rects_5 = submenu_sidebar_tab_rects(side, 5, sc)
            rects_7 = submenu_sidebar_tab_rects(f_side, 7, sc)
            rects_8 = submenu_sidebar_tab_rects(side, 8, sc, distribute=True)
            for group, parent in ((rects_4, f_side), (rects_5, side), (rects_7, f_side), (rects_8, side)):
                self.assertAlmostEqual(group[0].width, rects_4[0].width, places=3)
                self.assertAlmostEqual(group[0].height, rects_4[0].height, places=3)
                # Last tab stays cleanly above the BACK button region
                self.assertLessEqual(group[-1].y + group[-1].height, parent.y + parent.height - 76.0 * sc + 0.5)
            # Fighters' distributed rail spreads evenly down the full sidebar span
            self.assertGreater(rects_8[1].y - rects_8[0].y, rects_5[1].y - rects_5[0].y)

        # Rules active-keybinds banner must be pure ASCII so CJK_SCALE does not skew vertical centering
        src = (Path(__file__).resolve().parent.parent / "src" / "xianqi" / "scenes" / "rules.py").read_text(encoding="utf-8")
        self.assertIn("SHOWING YOUR ACTIVE KEYBINDS  |  CUSTOMIZE ANY BINDING IN SETTINGS > INPUT", src)


class ConfigPathsAndMigrationTests(unittest.TestCase):
    def test_xdg_linux_paths(self):
        from xianqi import config

        self.assertEqual(
            config.get_config_dir(platform="linux", env={"XDG_CONFIG_HOME": "/custom/xdg"}, home="/home/alice"),
            "/custom/xdg/xianqi_chaos",
        )
        # Unset XDG_CONFIG_HOME falls back to ~/.config/xianqi_chaos
        self.assertEqual(
            config.get_config_dir(platform="linux", env={}, home="/home/alice"),
            "/home/alice/.config/xianqi_chaos",
        )
        # Relative XDG_CONFIG_HOME must be ignored per XDG Base Directory specification
        self.assertEqual(
            config.get_config_dir(platform="linux", env={"XDG_CONFIG_HOME": "relative/dir"}, home="/home/alice"),
            "/home/alice/.config/xianqi_chaos",
        )

    def test_windows_and_macos_paths(self):
        from xianqi import config

        self.assertEqual(
            config.get_config_dir(
                platform="win32",
                env={"APPDATA": r"C:\Users\Alice\AppData\Roaming"},
                home=r"C:\Users\Alice",
            ),
            r"C:\Users\Alice\AppData\Roaming\XianqiChaos",
        )
        self.assertEqual(
            config.get_config_dir(
                platform="win32",
                env={"LOCALAPPDATA": r"C:\Users\Alice\AppData\Local"},
                home=r"C:\Users\Alice",
            ),
            r"C:\Users\Alice\AppData\Local\XianqiChaos",
        )
        self.assertEqual(
            config.get_config_dir(platform="win32", env={}, home=r"C:\Users\Alice"),
            r"C:\Users\Alice\AppData\Roaming\XianqiChaos",
        )
        self.assertEqual(
            config.get_config_dir(platform="darwin", env={}, home="/Users/alice"),
            "/Users/alice/Library/Application Support/XianqiChaos",
        )
        self.assertEqual(
            config.get_config_dir(platform="darwin", env={"XDG_CONFIG_HOME": "/Users/alice/.cfg"}, home="/Users/alice"),
            "/Users/alice/.cfg/xianqi_chaos",
        )

    def test_legacy_profile_and_volume_migration(self):
        from unittest.mock import patch
        from xianqi import config, volume

        with tempfile.TemporaryDirectory() as td:
            legacy_profile = os.path.join(td, ".xianqi_chaos.json")
            target_profile = os.path.join(td, "xdg", "xianqi_chaos", "profile.json")
            with open(legacy_profile, "w", encoding="utf-8") as fh:
                fh.write('{"name": "LegacyHero", "quality": "ultra", "fxaa": false}')

            with patch.object(config, "PROFILE_PATH", target_profile), \
                 patch.object(config, "LEGACY_PROFILE_PATH", legacy_profile):
                self.assertTrue(Profile.exists())
                loaded = Profile.load()
                self.assertEqual(loaded.name, "LegacyHero")
                self.assertEqual(loaded.quality, "ultra")
                self.assertFalse(loaded.fxaa)
                self.assertTrue(os.path.isfile(target_profile))
                self.assertFalse(os.path.exists(legacy_profile))
                self.assertTrue(Profile.exists())

            # Saving into a brand-new nested directory auto-creates parent folders
            fresh_profile = os.path.join(td, "nested", "newdir", "profile.json")
            Profile(name="FreshUser").save(fresh_profile)
            self.assertTrue(os.path.isfile(fresh_profile))

            # Volume legacy migration & nested save
            legacy_audio = os.path.join(td, ".xianqi_audio.json")
            target_audio = os.path.join(td, "xdg", "xianqi_chaos", "audio.json")
            with open(legacy_audio, "w", encoding="utf-8") as fh:
                fh.write('{"master": 0.65, "music": 0.4, "sfx": 0.8}')

            prev = (volume.state.master, volume.state.music, volume.state.sfx)
            try:
                with patch.object(config, "AUDIO_CONFIG_PATH", target_audio), \
                     patch.object(config, "LEGACY_AUDIO_CONFIG_PATH", legacy_audio), \
                     patch.object(volume, "PATH", Path(target_audio)):
                    volume.load()
                    self.assertAlmostEqual(volume.state.master, 0.65, places=3)
                    self.assertAlmostEqual(volume.state.music, 0.4, places=3)
                    self.assertAlmostEqual(volume.state.sfx, 0.8, places=3)
                    self.assertTrue(os.path.isfile(target_audio))
                    self.assertFalse(os.path.exists(legacy_audio))

                    # Verify save auto-creates missing parent directory
                    deep_audio = Path(td) / "fresh_win" / "XianqiChaos" / "audio.json"
                    volume.set_music(0.55)
                    volume.save(deep_audio)
                    self.assertTrue(deep_audio.is_file())
            finally:
                volume.state.master, volume.state.music, volume.state.sfx = prev

    def test_migrate_does_not_overwrite_existing_target(self):
        from xianqi import config

        with tempfile.TemporaryDirectory() as td:
            legacy = os.path.join(td, ".xianqi_chaos.json")
            target = os.path.join(td, "profile.json")
            with open(legacy, "w", encoding="utf-8") as fh:
                fh.write('{"name": "Old"}')
            with open(target, "w", encoding="utf-8") as fh:
                fh.write('{"name": "New"}')
            self.assertFalse(config.migrate_legacy_file(legacy, target))
            with open(target, "r", encoding="utf-8") as fh:
                self.assertIn("New", fh.read())


if __name__ == "__main__":
    unittest.main()
