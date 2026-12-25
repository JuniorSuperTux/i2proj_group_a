"""Comprehensive tests for Board-only in-game chat: protocol, ENet loopback,
keybind/input collision isolation, UI non-overlap across resolutions, board-only
lifecycle, and graphics settings compliance.
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyray as rl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from xianqi.core.inputs import BOARD_ACTIONS, InputBindings
from xianqi.core.quality import PRESETS
from xianqi.game import Side
from xianqi.net import ClientLink, ClientSession, HostLink, HostSession
from xianqi.net import protocol as P
from xianqi.net.link import CHAT_RATE_MAX_MSGS, LocalLink
from xianqi.render.environment import Env
from xianqi.ui.board_chat import BoardChat, _env_palette, captured_pieces_layout, compute_chat_layout


def _rects_overlap(a: rl.Rectangle, b: rl.Rectangle) -> bool:
    return not (
        a.x + a.width <= b.x
        or b.x + b.width <= a.x
        or a.y + a.height <= b.y
        or b.y + b.height <= a.y
    )


def _ui_scale_for(w: float, h: float) -> float:
    return max(0.62, min(h / 900.0, w / 1060.0))


def _pump(*endpoints, until=lambda: False, timeout=2.0, sink=None):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        for ep in endpoints:
            evs = ep.poll()
            if sink is not None:
                sink.setdefault(id(ep), []).extend(evs)
        if until():
            return True
        time.sleep(0.002)
    return until()


def _make_dummy_game(env: Env = Env.SEA, inputs: InputBindings | None = None):
    from xianqi.scenes.game import GameScene

    binds = inputs or InputBindings()
    app = SimpleNamespace(
        inputs=binds,
        time=0.0,
        font=None,
        quality="high",
        quality_preset=PRESETS["high"],
        ray_tracing=False,
        hdr=False,
        fxaa=True,
        show_fps=False,
        cinematic_mood=None,
        cinematic_letterbox=0.0,
        scenes=SimpleNamespace(transitioning=False, ui_alpha=1.0),
        assets=SimpleNamespace(
            env=env,
            ready=False,
            piece_style="text",
            set_piece_style=lambda s: None,
            set_calm_rects=lambda r: None,
        ),
    )
    link = LocalLink(env=env.value)
    with patch.object(rl, "get_screen_width", return_value=1280), \
         patch.object(rl, "get_screen_height", return_value=720):
        gs = GameScene(app, link)
    gs._round_intro = None
    return app, gs


class ChatProtocolAndNetTests(unittest.TestCase):
    def test_clean_chat_sanitizes_and_clamps(self) -> None:
        self.assertEqual(P.clean_chat("  hello\tworld\n! \x00"), "hello world !")
        self.assertEqual(P.clean_chat("   \n\t  "), "")
        self.assertEqual(P.clean_chat(12345), "")
        long_msg = "a" * (P.MAX_CHAT_LEN + 50)
        self.assertEqual(len(P.clean_chat(long_msg)), P.MAX_CHAT_LEN)
        msg = P.chat("gg wp")
        self.assertEqual(msg, {"t": P.T.CHAT, "text": "gg wp"})
        self.assertEqual(P.decode(P.encode(msg)), msg)

    def test_local_link_chat_and_rate_limit(self) -> None:
        link = LocalLink(names={Side.RED: "Alice", Side.BLACK: "Bob"})
        self.assertIsNone(link.send_chat("   "))
        for i in range(CHAT_RATE_MAX_MSGS):
            self.assertEqual(link.send_chat(f"msg {i}"), f"msg {i}")
        # Next burst message within window is rate-limited
        self.assertIsNone(link.send_chat("spam"))
        evs = [e for e in link.poll() if e.kind == "chat"]
        self.assertEqual(len(evs), CHAT_RATE_MAX_MSGS)
        self.assertEqual(evs[0].data["sender"], "Alice")
        self.assertEqual(evs[0].data["side"], Side.RED)
        self.assertTrue(evs[0].data["local"])

    def test_enet_loopback_bidirectional_chat(self) -> None:
        host = HostSession("RedHost", port=47920)
        client = ClientSession("BlueGuest", "127.0.0.1", host.port)
        try:
            self.assertTrue(_pump(host, client, until=lambda: client.state == "joined" and host.has_guest))
            names = {Side.RED: "RedHost", Side.BLACK: "BlueGuest"}
            hlink = HostLink(host, None, names, "sea")
            starts = []

            def _got_start():
                for ev in client.poll():
                    if ev.kind == "message" and ev.msg["t"] == P.T.START:
                        starts.append(ev.msg)
                return bool(starts)

            self.assertTrue(_pump(host, until=_got_start))
            clink = ClientLink(client, names, starts[0]["start_fen"], starts[0]["moves"], starts[0]["env"])

            # Host -> Client
            self.assertEqual(hlink.send_chat("Good luck!"), "Good luck!")
            sink = {}
            self.assertTrue(_pump(hlink, clink, sink=sink, until=lambda: any(
                e.kind == "chat" and not e.data["local"] for e in sink.get(id(clink), [])
            )))
            c_recv = [e for e in sink[id(clink)] if e.kind == "chat" and not e.data["local"]]
            self.assertEqual(c_recv[0].data["sender"], "RedHost")
            self.assertEqual(c_recv[0].data["side"], Side.RED)
            self.assertEqual(c_recv[0].data["text"], "Good luck!")

            # Client -> Host
            self.assertEqual(clink.send_chat("You too!"), "You too!")
            self.assertTrue(_pump(hlink, clink, sink=sink, until=lambda: any(
                e.kind == "chat" and not e.data["local"] for e in sink.get(id(hlink), [])
            )))
            h_recv = [e for e in sink[id(hlink)] if e.kind == "chat" and not e.data["local"]]
            self.assertEqual(h_recv[0].data["sender"], "BlueGuest")
            self.assertEqual(h_recv[0].data["side"], Side.BLACK)
            self.assertEqual(h_recv[0].data["text"], "You too!")
        finally:
            client.close()
            host.close()


class ChatKeypressAndMouseIsolationTests(unittest.TestCase):
    def test_board_chat_keybind_in_board_actions_and_conflicts(self) -> None:
        ids = [a.action_id for a in BOARD_ACTIONS]
        self.assertIn("board_chat", ids)
        binds = InputBindings()
        self.assertEqual(binds.get("board_chat"), "KEY_T")
        self.assertEqual(binds.label("board_chat"), "T")
        # Rebinding board_chat to V conflicts with board_flip and unsets board_flip
        conflicts = binds.set_bind("board_chat", "KEY_V")
        self.assertEqual([c.action_id for c in conflicts], ["board_flip"])
        self.assertIsNone(binds.get("board_flip"))

    def test_opening_chat_with_hotkey_does_not_leak_chars_or_trigger_board_keys(self) -> None:
        binds = InputBindings()
        binds.set_bind("board_orbit", "KEY_F")
        _app, gs = _make_dummy_game(inputs=binds)
        yaw_before = gs.camera.goal_yaw
        side_before = gs.view_side
        dist_before = gs.camera.goal_dist

        # Frame 1: user presses T (board_chat) while Raylib also puts 't' into char queue
        char_q = [ord("t"), 0]
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(600.0, 400.0)), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(30.0, 10.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", side_effect=lambda k: k == rl.KEY_T), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "get_char_pressed", side_effect=lambda: char_q.pop(0) if char_q else 0), \
             patch.object(gs.camera, "ray_plane", return_value=None), \
             patch.object(gs.view, "pick", return_value=None), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False), \
             patch("xianqi.ui.board_chat._ui_sfx"):
            gs.update(0.016)

        self.assertTrue(gs.chat.open)
        self.assertTrue(gs.chat.focused)
        self.assertTrue(gs.is_capturing_input())
        self.assertEqual(gs.chat.draft, "")  # 't' did NOT leak into draft!

        # Frame 2: first tick after opening clears _skip_chars_frame
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(600.0, 400.0)), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(0.0, 0.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False):
            gs.update(0.016)

        # Frame 3: typing 'v', 'r', 'f' must insert text AND must NOT flip board, reset cam, or orbit!
        typed = [ord("v"), ord("r"), ord("f"), 0]
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(600.0, 400.0)), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(40.0, -20.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", side_effect=lambda k: k in (rl.KEY_V, rl.KEY_R, rl.KEY_F)), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", side_effect=lambda k: k == rl.KEY_F), \
             patch.object(rl, "get_char_pressed", side_effect=lambda: typed.pop(0) if typed else 0), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False):
            gs.update(0.016)

        self.assertEqual(gs.chat.draft, "vrf")
        self.assertEqual(gs.view_side, side_before)
        self.assertAlmostEqual(gs.camera.goal_yaw, yaw_before, places=5)
        self.assertAlmostEqual(gs.camera.goal_dist, dist_before, places=5)

        # Frame 4: pressing Enter sends message, clears draft, and closes chat
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(600.0, 400.0)), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(0.0, 0.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", side_effect=lambda k: k == rl.KEY_ENTER), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(gs.camera, "ray_plane", return_value=None), \
             patch.object(gs.view, "pick", return_value=None), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False), \
             patch("xianqi.ui.board_chat._ui_sfx"):
            gs.update(0.016)
            # Poll link events on next tick
            gs._on_link_events()

        self.assertFalse(gs.chat.open)
        self.assertFalse(gs.is_capturing_input())
        self.assertEqual(gs.chat.draft, "")
        self.assertEqual(len(gs.chat.messages), 1)
        self.assertEqual(gs.chat.messages[0].text, "vrf")

    def test_escape_closes_chat_first_without_opening_pause_menu(self) -> None:
        _app, gs = _make_dummy_game()
        with patch("xianqi.ui.board_chat._ui_sfx"), \
             patch("xianqi.scenes.game._ui_sfx"), \
             patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720):
            gs.chat.open_chat(focus=True, play_sfx=False)
            self.assertTrue(gs.chat.open)
            self.assertTrue(gs.handle_escape())
            self.assertFalse(gs.chat.open)
            self.assertIsNone(gs.overlay)

            # Second ESC now opens pause menu normally
            self.assertTrue(gs.handle_escape())
            self.assertEqual(gs.overlay, "menu")

    def test_click_outside_closes_chat_without_casting_selected_piece_and_wheel_does_not_zoom(self) -> None:
        _app, gs = _make_dummy_game()
        gs.selected = (0, 3)  # Red soldier selected
        with patch.object(rl, "get_char_pressed", return_value=0):
            gs.chat.open_chat(focus=True, play_sfx=False)
        gs.chat._skip_chars_frame = False
        lay = compute_chat_layout(1280.0, 720.0, _ui_scale_for(1280.0, 720.0))
        dist_before = gs.camera.goal_dist

        # Wheel while hovered over chat panel must NOT zoom 3D board camera
        in_chat = rl.Vector2(lay.panel.x + 40.0, lay.panel.y + 80.0)
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=in_chat), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(0.0, 0.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=2.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False):
            gs.update(0.016)
        self.assertAlmostEqual(gs.camera.goal_dist, dist_before, places=5)

        # Clicking outside chat closes chat WITHOUT casting the selected piece overboard
        cast_called = []
        gs._cast = lambda sq, hit: cast_called.append((sq, hit))
        outside = rl.Vector2(900.0, 400.0)
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=outside), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(0.0, 0.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", side_effect=lambda b: b == rl.MOUSE_BUTTON_LEFT), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "is_key_pressed_repeat", return_value=False), \
             patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(gs.camera, "ray_plane", return_value=(99.0, 99.0)), \
             patch.object(gs.view, "pick", return_value=None), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False):
            gs.update(0.016)

        self.assertFalse(gs.chat.open)
        self.assertEqual(cast_called, [])
        self.assertEqual(gs.selected, (0, 3))


class BoardOnlyAndUINonOverlapTests(unittest.TestCase):
    def test_chat_only_exists_in_board_game_scene_and_closes_on_overlays(self) -> None:
        from xianqi.battle.scene import DuelScene
        from xianqi.scenes.host_lobby import HostLobbyScene
        from xianqi.scenes.join_lobby import JoinLobbyScene
        from xianqi.scenes.main_menu import MainMenuScene
        from xianqi.scenes.settings import SettingsScene

        _app, gs = _make_dummy_game()
        self.assertIsInstance(gs.chat, BoardChat)
        for other_cls in (DuelScene, MainMenuScene, HostLobbyScene, JoinLobbyScene, SettingsScene):
            self.assertFalse(hasattr(other_cls, "chat"))

        with patch.object(rl, "get_char_pressed", return_value=0), \
             patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720):
            # Opening pause menu closes chat
            gs.chat.open_chat(focus=True, play_sfx=False)
            gs.open_menu()
            self.assertFalse(gs.chat.open)
            gs._close_overlay()

            # Opening resign modal closes chat
            gs.chat.open_chat(focus=True, play_sfx=False)
            gs.ask_resign()
            self.assertFalse(gs.chat.open)

    def test_chat_layout_never_overlaps_any_board_hud_across_resolutions(self) -> None:
        resolutions = (
            (1024, 600),
            (1280, 720),
            (1366, 768),
            (1600, 900),
            (1920, 1080),
            (2560, 1440),
            (2560, 1080),
        )
        for w, h in resolutions:
            sc = _ui_scale_for(float(w), float(h))
            lay = compute_chat_layout(float(w), float(h), sc, has_unread=True)

            # Bounding boxes of all other GameScene HUD elements (matching enlarged HUD metrics)
            red_cap_y, black_cap_y, cap_top = captured_pieces_layout(float(h), sc)
            player_names = rl.Rectangle(18 * sc, 12 * sc, 300 * sc, 100 * sc)
            turn_banner = rl.Rectangle(w * 0.5 - 208 * sc, 10 * sc, 416 * sc, 72 * sc)
            battle_log = rl.Rectangle(w - 340 * sc, 18 * sc, 340 * sc, min(float(h) - 112 * sc, 560 * sc))
            captured_pieces = rl.Rectangle(24 * sc, cap_top, 420 * sc, (black_cap_y + 22 * sc) - cap_top)
            fps_counter = rl.Rectangle(10.0, h - 26.0, 240.0, 20.0)
            bottom_notice = rl.Rectangle(w * 0.5 - 180 * sc, h - 72 * sc, 360 * sc, 20 * sc)
            bottom_hints = rl.Rectangle(w * 0.5 - 240 * sc, h - 24 * sc, 480 * sc, 16 * sc)
            resign_btn = rl.Rectangle(w - 292 * sc, h - 71 * sc, 124 * sc, 46 * sc)
            menu_btn = rl.Rectangle(w - 148 * sc, h - 71 * sc, 116 * sc, 46 * sc)
            center_toasts = rl.Rectangle(w * 0.5 - 220 * sc, h * 0.36 - 10 * sc, 440 * sc, 80 * sc)

            # Captured pieces must also stay strictly above the bottom-left FPS counter
            self.assertFalse(
                _rects_overlap(captured_pieces, fps_counter),
                f"{w}x{h}: captured_pieces {captured_pieces} overlaps fps_counter {fps_counter}",
            )

            others = {
                "player_names": player_names,
                "turn_banner": turn_banner,
                "battle_log": battle_log,
                "captured_pieces": captured_pieces,
                "fps_counter": fps_counter,
                "bottom_notice": bottom_notice,
                "bottom_hints": bottom_hints,
                "resign_btn": resign_btn,
                "menu_btn": menu_btn,
                "center_toasts": center_toasts,
            }
            for chat_part_name, chat_rect in (
                ("panel", lay.panel),
                ("pill", lay.pill),
                ("ambient", lay.ambient),
            ):
                # Must stay inside screen bounds
                self.assertGreaterEqual(chat_rect.x, 0.0, f"{w}x{h} {chat_part_name}")
                self.assertGreaterEqual(chat_rect.y, 0.0, f"{w}x{h} {chat_part_name}")
                self.assertLessEqual(chat_rect.x + chat_rect.width, w, f"{w}x{h} {chat_part_name}")
                self.assertLessEqual(chat_rect.y + chat_rect.height, h, f"{w}x{h} {chat_part_name}")

                for other_name, other_rect in others.items():
                    self.assertFalse(
                        _rects_overlap(chat_rect, other_rect),
                        f"{w}x{h}: chat.{chat_part_name} {chat_rect} overlaps {other_name} {other_rect}",
                    )

            # Internal sub-rects must fit cleanly inside panel and never overlap each other
            self.assertFalse(_rects_overlap(lay.header, lay.feed), f"{w}x{h} header/feed")
            self.assertFalse(_rects_overlap(lay.feed, lay.input_box), f"{w}x{h} feed/input")
            self.assertFalse(_rects_overlap(lay.feed, lay.scrollbar), f"{w}x{h} feed/scrollbar")
            self.assertFalse(_rects_overlap(lay.input_box, lay.send_btn), f"{w}x{h} input/send")

    def test_chat_palette_responds_to_graphics_settings_and_env(self) -> None:
        # Low quality uses wood tint cleanly; High+ with GI adapts SEA to aqua glass
        t_low, _ = _env_palette(Env.SEA, ray_tracing=False, quality_tier=0)
        t_gi, _ = _env_palette(Env.SEA, ray_tracing=True, quality_tier=2)
        self.assertEqual(t_low, "wood")
        self.assertEqual(t_gi, "aqua")
        for env in (Env.SEA, Env.SKY, Env.LAVA):
            for tier in (0, 1, 2, 3):
                tint, accent = _env_palette(env, ray_tracing=(tier >= 2), quality_tier=tier)
                self.assertIn(tint, ("wood", "aqua"))
                self.assertEqual(len(accent), 4)

    def test_scrollbar_respects_alpha_and_chat_fade_clears_cleanly(self) -> None:
        from xianqi.ui.widgets import draw_aero_scrollbar

        # Passing alpha=0.0 must draw nothing so closing the chat never leaves a lingering scrollbar
        with patch.object(rl, "draw_rectangle_rounded") as drr:
            draw_aero_scrollbar(rl.Rectangle(0, 0, 8, 120), rl.Rectangle(0, 10, 8, 40), alpha=0.0)
        drr.assert_not_called()

        # Closing chat damps _open_t all the way to exact 0.0 without lingering
        chat = BoardChat(Env.SEA)
        with patch.object(rl, "get_char_pressed", return_value=0), \
             patch("xianqi.ui.board_chat._ui_sfx"):
            chat.open_chat(focus=True, play_sfx=False)
            chat._open_t = 1.0
            chat.close(play_sfx=False)
            for _ in range(30):
                chat.update(
                    1 / 60, 1600.0, 900.0, 1.0, rl.Vector2(800.0, 450.0), False, 0.0,
                    chat_hotkey_pressed=False, on_send=lambda s: s,
                )
        self.assertEqual(chat._open_t, 0.0)


if __name__ == "__main__":
    unittest.main()
