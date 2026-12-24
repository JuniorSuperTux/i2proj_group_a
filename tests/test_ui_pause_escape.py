"""Tests for ESC handling across scenes, Board pause/2D-flat camera/embedded Settings, and rounded preview blits."""

from __future__ import annotations

import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyray as rl

from src.xianqi.core.app import App
from src.xianqi.game import Side
from src.xianqi.net.link import LocalLink
from src.xianqi.render import layout
from src.xianqi.render.environment import Env


class _DummyApp:
    def __init__(self) -> None:
        self.go_menu_calls = 0
        self.quit_requested = False
        self.env = Env.SEA
        self.default_piece_style = "text"
        self.default_side = Side.RED
        self.unrestricted_movement = True
        self.ray_tracing = False
        self.rt_half_res = True
        self.hdr = False
        self.fxaa = True
        self.show_fps = False
        self.quality = "high"
        self.time = 0.0
        self.font = None
        self.profile = SimpleNamespace(
            name="Tester",
            last_address="",
            default_env="sea",
            env="sea",
            last_env="sea",
            default_side="red",
            default_piece_style="text",
            unrestricted_movement=True,
        )
        self.scenes = SimpleNamespace(transitioning=False, ui_alpha=1.0, current=None, _next=None)
        self.assets = SimpleNamespace(
            env=Env.SEA,
            ready=False,
            fxaa=None,
            piece_style="text",
            set_piece_style=lambda s: None,
            set_calm_rects=lambda r: None,
        )

    def go_menu(self) -> None:
        self.go_menu_calls += 1

    def reset_env_to_default(self) -> None:
        pass

    def reset_piece_style_to_default(self) -> None:
        pass

    def default_env_value(self) -> str:
        return "sea"

    def is_fullscreen(self) -> bool:
        return False


class EscapeKeyDetectionTests(unittest.TestCase):
    def test_check_escape_drains_queue_without_double_firing_on_release(self) -> None:
        app = App.__new__(App)
        app._esc_prev = False

        # Frame 1: user presses ESC (both IsKeyPressed/IsKeyDown and keyPressedQueue see it)
        queue = [rl.KEY_ESCAPE, 0]
        with patch.object(rl, "is_key_down", return_value=True), \
             patch.object(rl, "is_key_pressed", return_value=True), \
             patch.object(rl, "get_key_pressed", side_effect=lambda: queue.pop(0) if queue else 0):
            self.assertTrue(app.check_escape())
        self.assertEqual(queue, [])

        # Frame 2: key still held + OS key-repeat pushes KEY_ESCAPE into queue -> must NOT fire again
        queue = [rl.KEY_ESCAPE, 0]
        with patch.object(rl, "is_key_down", return_value=True), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "get_key_pressed", side_effect=lambda: queue.pop(0) if queue else 0):
            self.assertFalse(app.check_escape())

        # Frame 3: key released -> must NOT fire
        with patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "get_key_pressed", return_value=0):
            self.assertFalse(app.check_escape())

        # Frame 4: idle -> queue already drained, must NOT phantom double-fire
        with patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "get_key_pressed", return_value=0):
            self.assertFalse(app.check_escape())

    def test_check_escape_catches_single_frame_fast_tap_in_queue(self) -> None:
        app = App.__new__(App)
        app._esc_prev = False
        queue = [rl.KEY_ESCAPE, 0]
        with patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "get_key_pressed", side_effect=lambda: queue.pop(0) if queue else 0):
            self.assertTrue(app.check_escape())
        with patch.object(rl, "is_key_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "get_key_pressed", return_value=0):
            self.assertFalse(app.check_escape())


class SceneEscapeNavigationTests(unittest.TestCase):
    def test_main_menu_escape_opens_quit_then_returns_to_main_instead_of_quitting(self) -> None:
        from src.xianqi.scenes.main_menu import MainMenuScene

        app = _DummyApp()
        scene = MainMenuScene(app, intro=False)
        self.assertFalse(scene.confirm_quit)
        with patch("src.xianqi.scenes.main_menu._ui_sfx"):
            self.assertTrue(scene.handle_escape())
            self.assertTrue(scene.confirm_quit)
            self.assertFalse(app.quit_requested)

            # Pressing ESC while already in Quit UI returns to Main UI instead of quitting
            self.assertTrue(scene.handle_escape())
            self.assertFalse(scene.confirm_quit)
            self.assertFalse(app.quit_requested)

    def test_fighters_escape_page2_returns_to_page1_then_main_menu(self) -> None:
        from src.xianqi.scenes.fighters import FightersScene

        app = _DummyApp()
        scene = FightersScene.__new__(FightersScene)
        scene.app = app
        scene.page = 1
        set_pages: list[int] = []
        scene._set_page = lambda p: (set_pages.append(p), setattr(scene, "page", p))

        with patch("src.xianqi.scenes.fighters._ui_sfx"):
            self.assertTrue(scene.handle_escape())
            self.assertEqual(set_pages, [0])
            self.assertEqual(scene.page, 0)
            self.assertEqual(app.go_menu_calls, 0)

            self.assertTrue(scene.handle_escape())
            self.assertEqual(app.go_menu_calls, 1)

    def test_submenus_escape_return_to_main_menu(self) -> None:
        from src.xianqi.scenes.host_lobby import HostLobbyScene
        from src.xianqi.scenes.join_lobby import JoinLobbyScene
        from src.xianqi.scenes.licenses import LicensesScene
        from src.xianqi.scenes.rules import RulesScene
        from src.xianqi.scenes.settings import SettingsScene

        for cls in (SettingsScene, LicensesScene):
            app = _DummyApp()
            sc = cls(app)
            with patch("src.xianqi.ui.widgets._ui_sfx"), \
                 patch("src.xianqi.scenes.settings._ui_sfx"), \
                 patch("src.xianqi.scenes.licenses._ui_sfx"):
                self.assertTrue(sc.handle_escape())
            self.assertEqual(app.go_menu_calls, 1, cls.__name__)

        app = _DummyApp()
        rs = RulesScene.__new__(RulesScene)
        rs.app = app
        with patch("src.xianqi.scenes.rules._ui_sfx"):
            self.assertTrue(rs.handle_escape())
        self.assertEqual(app.go_menu_calls, 1)

        # HostLobby / JoinLobby: unfocus text input first if typing, otherwise go_menu
        app = _DummyApp()
        hl = HostLobbyScene(app)
        hl.name_input.active = True
        with patch("src.xianqi.scenes.host_lobby._ui_sfx"):
            self.assertTrue(hl.handle_escape())
            self.assertFalse(hl.name_input.active)
            self.assertEqual(app.go_menu_calls, 0)
            self.assertTrue(hl.handle_escape())
            self.assertEqual(app.go_menu_calls, 1)

        app = _DummyApp()
        jl = JoinLobbyScene(app)
        jl.addr_input.active = True
        with patch("src.xianqi.scenes.join_lobby._ui_sfx"):
            self.assertTrue(jl.handle_escape())
            self.assertFalse(jl.addr_input.active)
            self.assertEqual(app.go_menu_calls, 0)
            self.assertTrue(jl.handle_escape())
            self.assertEqual(app.go_menu_calls, 1)

    def test_duel_scene_escape_toggles_pause(self) -> None:
        from src.xianqi.battle.scene import DuelScene

        ds = DuelScene.__new__(DuelScene)
        ds.overlay = None
        opened = []
        closed = []
        ds.open_menu = lambda: (opened.append(True), setattr(ds, "overlay", "menu"))
        ds._close_overlay = lambda: (closed.append(True), setattr(ds, "overlay", None))
        with patch("src.xianqi.ui.widgets._ui_sfx"):
            self.assertTrue(ds.handle_escape())
            self.assertEqual(ds.overlay, "menu")
            self.assertTrue(ds.handle_escape())
            self.assertIsNone(ds.overlay)
        self.assertEqual(len(opened), 1)
        self.assertEqual(len(closed), 1)


class BoardPauseAndSettingsTests(unittest.TestCase):
    def _make_game(self, view_side: Side = Side.RED):
        from src.xianqi.scenes.game import GameScene

        app = _DummyApp()
        link = LocalLink(env=Env.SEA)
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720):
            gs = GameScene(app, link)
        gs.view_side = view_side
        return gs

    def test_board_pause_flow_settings_and_escape(self) -> None:
        gs = self._make_game(Side.RED)
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch("src.xianqi.scenes.game._ui_sfx"):
            # ESC on board opens pause menu with RESUME + SETTINGS + RESIGN + LEAVE MATCH
            self.assertTrue(gs.handle_escape())
            self.assertEqual(gs.overlay, "menu")
            labels = [b.label for b in gs.overlay_btns]
            self.assertIn("RESUME", labels)
            self.assertIn("SETTINGS", labels)

            # Pressing SETTINGS opens embedded Settings and hides left pause slate once transitioned
            gs._open_pause_settings()
            self.assertTrue(gs._pause_settings_open)
            self.assertIsNotNone(gs._settings_view)
            gs._pause_t = 1.0
            gs._settings_t = 1.0
            self.assertAlmostEqual(gs._pause_slate_u(), 0.0, places=5)

            # Clicking BACK inside embedded Settings returns to Board Pause UI
            gs._settings_view.back()
            self.assertFalse(gs._pause_settings_open)
            self.assertEqual(gs.overlay, "menu")

            # Pressing ESC inside embedded Settings also returns to Board Pause UI
            gs._open_pause_settings()
            self.assertTrue(gs._pause_settings_open)
            self.assertTrue(gs.handle_escape())
            self.assertFalse(gs._pause_settings_open)
            self.assertEqual(gs.overlay, "menu")

            # Pressing ESC in Board Pause UI resumes the board
            self.assertTrue(gs.handle_escape())
            self.assertIsNone(gs.overlay)

    def test_board_pause_camera_flattens_parallel_2d_and_centers_in_settings(self) -> None:
        for side, expected_up_z in ((Side.RED, -1.0), (Side.BLACK, 1.0)):
            gs = self._make_game(side)
            gs._pause_t = 1.0
            gs._settings_t = 0.0
            gs._apply_pause_camera(1280.0, 720.0)

            cam = gs.camera.cam
            # Straight overhead: position X/Z matches target X/Z, looking straight down along -Y
            self.assertAlmostEqual(cam.position.x, cam.target.x, places=4)
            self.assertAlmostEqual(cam.position.z, cam.target.z, places=4)
            self.assertGreater(cam.position.y, 15.0)
            self.assertAlmostEqual(cam.target.y, 0.0, places=4)
            # Up vector lies flat in XZ plane matching player side (parallel to screen like 2D)
            self.assertAlmostEqual(cam.up.y, 0.0, places=4)
            self.assertAlmostEqual(cam.up.z, expected_up_z, places=4)
            # In pause slate mode, target is shifted away from CENTER_X so board sits beside left menu
            self.assertGreater(abs(cam.target.x - layout.CENTER_X), 1.0)

            # When Settings opens (_settings_t == 1.0), the flat 2D board centers on screen
            gs._settings_t = 1.0
            gs._apply_pause_camera(1280.0, 720.0)
            self.assertAlmostEqual(cam.target.x, layout.CENTER_X, places=4)
            self.assertAlmostEqual(cam.target.z, layout.CENTER_Z, places=4)
            self.assertAlmostEqual(cam.position.x, layout.CENTER_X, places=4)
            self.assertAlmostEqual(cam.position.z, layout.CENTER_Z, places=4)
            self.assertAlmostEqual(cam.up.y, 0.0, places=4)
            self.assertAlmostEqual(cam.up.z, expected_up_z, places=4)


class RoundedPreviewAndPanelTests(unittest.TestCase):
    def test_blit_preview_rt_passes_corner_radius_even_when_fxaa_off(self) -> None:
        from src.xianqi.ui.widgets import blit_preview_rt

        calls = {}

        class _FakeShader:
            valid = True
            shader = object()

            def set_vec(self, name, v):
                calls[name] = v

            def set_int(self, name, v):
                calls[name] = v

            def set_float(self, name, v):
                calls[name] = v

        sh = _FakeShader()
        app = SimpleNamespace(fxaa=False, assets=SimpleNamespace(fxaa=sh))
        rt = SimpleNamespace(texture=object())
        dst = rl.Rectangle(10, 20, 400, 300)

        with patch.object(rl, "begin_shader_mode") as bsm, \
             patch.object(rl, "draw_texture_pro") as dtp, \
             patch.object(rl, "end_shader_mode") as esm:
            blit_preview_rt(rt, (800, 600), dst, app, radius_px=12.0)

        bsm.assert_called_once_with(sh.shader)
        dtp.assert_called_once()
        esm.assert_called_once()
        self.assertEqual(calls["u_fxaa"], 0)
        self.assertEqual(calls["u_dstSize"], (400.0, 300.0))
        self.assertEqual(calls["u_cornerRadius"], 12.0)


if __name__ == "__main__":
    unittest.main()
