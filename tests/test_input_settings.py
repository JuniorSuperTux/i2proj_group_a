"""Tests for InputBindings, Profile persistence, Board/Combat rebinding, keyboard orbit, and Settings Input tab."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pyray as rl

from src.xianqi.battle.camera import MOUSE_SENS, ThirdPersonCamera, sample_intent
from src.xianqi.core.inputs import (
    ACTIONS_BY_ID,
    BOARD_ACTIONS,
    COMBAT_ACTIONS,
    MOUSE_SPEED_DEFAULT,
    MOUSE_SPEED_MAX,
    MOUSE_SPEED_MIN,
    SYSTEM_ACTIONS,
    InputBindings,
    display_label,
    mouse_speed_to_scale,
)
from src.xianqi.core.profile import Profile
from src.xianqi.game import Side
from src.xianqi.net.link import LocalLink
from src.xianqi.render.environment import Env


class InputBindingsUnitTests(unittest.TestCase):
    def test_mouse_speed_scale_and_limits(self) -> None:
        self.assertEqual(MOUSE_SPEED_MIN, 1)
        self.assertEqual(MOUSE_SPEED_DEFAULT, 50)
        self.assertEqual(MOUSE_SPEED_MAX, 100)
        self.assertAlmostEqual(mouse_speed_to_scale(50), 1.0, places=6)
        self.assertAlmostEqual(mouse_speed_to_scale(1), 0.10, places=6)
        self.assertAlmostEqual(mouse_speed_to_scale(100), 2.50, places=6)
        # Clamping outside [1, 100]
        self.assertAlmostEqual(mouse_speed_to_scale(-10), mouse_speed_to_scale(1), places=6)
        self.assertAlmostEqual(mouse_speed_to_scale(999), mouse_speed_to_scale(100), places=6)
        # Strictly monotonic across full range
        scales = [mouse_speed_to_scale(v) for v in range(1, 101)]
        self.assertTrue(all(scales[i] < scales[i + 1] for i in range(len(scales) - 1)))

        binds = InputBindings()
        self.assertEqual(binds.mouse_speed, 50)
        binds.set_mouse_speed(82)
        self.assertEqual(binds.mouse_speed, 82)
        binds.reset_mouse_speed()
        self.assertEqual(binds.mouse_speed, 50)

    def test_categories_defaults_and_help_hints(self) -> None:
        self.assertGreaterEqual(len(BOARD_ACTIONS), 4)
        self.assertGreaterEqual(len(COMBAT_ACTIONS), 10)
        self.assertEqual(len(SYSTEM_ACTIONS), 6)
        for cat, group in (("board", BOARD_ACTIONS), ("combat", COMBAT_ACTIONS), ("system", SYSTEM_ACTIONS)):
            defaults = [a.default for a in group]
            # No duplicate defaults within the same category
            self.assertEqual(len(defaults), len(set(defaults)), f"duplicate default in {cat}")
            for a in group:
                self.assertEqual(a.category, cat)
                self.assertTrue(a.label.strip())
                self.assertTrue(a.hint.strip())
        # Function keys must not overlap any Board or Combat defaults
        sys_defaults = {a.default for a in SYSTEM_ACTIONS}
        self.assertTrue(sys_defaults.isdisjoint({a.default for a in BOARD_ACTIONS}))
        self.assertTrue(sys_defaults.isdisjoint({a.default for a in COMBAT_ACTIONS}))

    def test_conflict_unsets_original_only_in_same_category(self) -> None:
        binds = InputBindings()
        # Rebinding combat_special (E) to Q conflicts with combat_ultimate (Q)
        conflicts = binds.set_bind("combat_special", "KEY_Q")
        self.assertEqual([c.action_id for c in conflicts], ["combat_ultimate"])
        self.assertEqual(binds.get("combat_special"), "KEY_Q")
        self.assertIsNone(binds.get("combat_ultimate"))
        self.assertEqual(binds.label("combat_ultimate"), "UNBOUND")

        # Resetting combat_ultimate back to default Q conflicts with combat_special and unsets it
        conflicts2 = binds.reset_bind("combat_ultimate")
        self.assertEqual([c.action_id for c in conflicts2], ["combat_special"])
        self.assertEqual(binds.get("combat_ultimate"), "KEY_Q")
        self.assertIsNone(binds.get("combat_special"))

        # Rebinding board_orbit to KEY_Q must NOT affect combat_ultimate (different category)
        conflicts3 = binds.set_bind("board_orbit", "KEY_Q")
        self.assertEqual(conflicts3, [])
        self.assertEqual(binds.get("board_orbit"), "KEY_Q")
        self.assertEqual(binds.get("combat_ultimate"), "KEY_Q")

        # Function keys are global: binding sys_fps to KEY_Q conflicts with BOTH board_orbit and combat_ultimate
        conflicts4 = binds.set_bind("sys_fps", "KEY_Q")
        self.assertEqual({c.action_id for c in conflicts4}, {"board_orbit", "combat_ultimate"})
        self.assertEqual(binds.get("sys_fps"), "KEY_Q")
        self.assertIsNone(binds.get("board_orbit"))
        self.assertIsNone(binds.get("combat_ultimate"))

        # Binding a combat action onto a function key (F4) unsets sys_ray_tracing
        conflicts5 = binds.set_bind("combat_special", "KEY_F4")
        self.assertEqual([c.action_id for c in conflicts5], ["sys_ray_tracing"])
        self.assertIsNone(binds.get("sys_ray_tracing"))

        # Unsetting works cleanly
        binds.unset_bind("sys_fps")
        self.assertIsNone(binds.get("sys_fps"))
        self.assertEqual(display_label(None), "UNBOUND")

    def test_profile_persists_mouse_speed_and_keybinds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "profile.json")
            p = Profile(name="Tester", mouse_speed=77, keybinds={"board_orbit": "KEY_F", "combat_dash": None})
            p.save(path)

            loaded = Profile.load(path)
            self.assertEqual(loaded.mouse_speed, 77)
            self.assertEqual(loaded.keybinds.get("board_orbit"), "KEY_F")
            self.assertIn("combat_dash", loaded.keybinds)
            self.assertIsNone(loaded.keybinds["combat_dash"])

            binds = InputBindings.from_profile(loaded)
            self.assertEqual(binds.mouse_speed, 77)
            self.assertEqual(binds.get("board_orbit"), "KEY_F")
            self.assertIsNone(binds.get("combat_dash"))
            self.assertEqual(binds.get("combat_jump"), "KEY_SPACE")


class GameplayInputWiringTests(unittest.TestCase):
    def test_combat_camera_and_sample_intent_use_custom_binds_and_mouse_speed(self) -> None:
        binds = InputBindings(mouse_speed=100)  # 2.5x sensitivity
        binds.set_bind("combat_forward", "KEY_I")
        binds.set_bind("combat_jump", "KEY_J")
        binds.set_bind("combat_special", "KEY_K")
        binds.set_bind("combat_dash", "KEY_L")
        binds.set_bind("combat_basic", "MOUSE_RIGHT")

        cam = ThirdPersonCamera(yaw=0.0)
        cam.settle = 0
        start_yaw = cam.yaw

        with patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(10.0, 0.0)), \
             patch.object(rl, "is_window_focused", return_value=True), \
             patch.object(rl, "is_key_down", side_effect=lambda k: k == rl.KEY_I), \
             patch.object(rl, "is_key_pressed", side_effect=lambda k: k in (rl.KEY_J, rl.KEY_K, rl.KEY_L)), \
             patch.object(rl, "is_mouse_button_pressed", side_effect=lambda b: b == rl.MOUSE_BUTTON_RIGHT), \
             patch.object(rl, "is_mouse_button_down", side_effect=lambda b: b == rl.MOUSE_BUTTON_RIGHT):
            it = sample_intent(cam, capture=True, inputs=binds)

        self.assertAlmostEqual(cam.yaw, start_yaw - 10.0 * MOUSE_SENS * 2.5, places=5)
        self.assertTrue(it.jump)
        self.assertTrue(it.special)
        self.assertTrue(it.dash)
        self.assertTrue(it.light)
        self.assertTrue(it.light_held)
        self.assertGreater(abs(it.move[0]) + abs(it.move[1]), 0.5)

    def test_board_keyboard_orbit_key_plus_mouse_delta_orbits_camera(self) -> None:
        from src.xianqi.scenes.game import GameScene

        binds = InputBindings(mouse_speed=100)  # 2.5x sensitivity
        binds.set_bind("board_orbit", "KEY_F")

        app = SimpleNamespace(
            inputs=binds,
            time=0.0,
            font=None,
            quality_preset=None,
            cinematic_mood=None,
            cinematic_letterbox=0.0,
            scenes=SimpleNamespace(transitioning=False, ui_alpha=1.0),
            assets=SimpleNamespace(env=Env.SEA, ready=False, piece_style="text", set_piece_style=lambda s: None),
        )
        link = LocalLink(env=Env.SEA)
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720):
            gs = GameScene(app, link)
        gs._round_intro = None
        yaw_before = gs.camera.goal_yaw
        pitch_before = gs.camera.goal_pitch

        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(400.0, 300.0)), \
             patch.object(rl, "get_mouse_delta", return_value=rl.Vector2(20.0, -10.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch.object(rl, "is_key_pressed", return_value=False), \
             patch.object(rl, "is_key_down", side_effect=lambda k: k == rl.KEY_F), \
             patch.object(gs.camera, "ray_plane", return_value=None), \
             patch.object(gs.view, "pick", return_value=None), \
             patch.object(gs.resign_btn, "update", return_value=False), \
             patch.object(gs.menu_btn, "update", return_value=False):
            gs.update(0.016)

        sens = binds.mouse_sensitivity_scale()
        self.assertAlmostEqual(gs.camera.goal_yaw, yaw_before - 20.0 * 0.006 * sens, places=5)
        self.assertAlmostEqual(gs.camera.goal_pitch, pitch_before - 10.0 * 0.004 * sens, places=5)


class SettingsInputTabTests(unittest.TestCase):
    def _make_app(self):
        inputs = InputBindings()

        class _App:
            def __init__(self):
                self.inputs = inputs
                self.go_menu_calls = 0
                self.ray_tracing = False
                self.rt_half_res = True
                self.hdr = False
                self.fxaa = True
                self.show_fps = False
                self.quality = "high"
                self.unrestricted_movement = True
                self.default_side = Side.RED
                self.default_piece_style = "text"
                self.font = None
                self.scenes = SimpleNamespace(transitioning=False, ui_alpha=1.0, _next=None)
                self.profile = SimpleNamespace(mouse_speed=50, keybinds={}, save=lambda: None)

            def go_menu(self):
                self.go_menu_calls += 1

            def set_mouse_speed(self, v, *, save=True):
                return self.inputs.set_mouse_speed(v)

            def reset_mouse_speed(self):
                return self.inputs.reset_mouse_speed()

            def set_keybind(self, aid, code):
                return self.inputs.set_bind(aid, code)

            def unset_keybind(self, aid):
                self.inputs.unset_bind(aid)

            def reset_keybind(self, aid):
                return self.inputs.reset_bind(aid)

        return _App()

    def test_input_tab_has_tooltips_conflict_modal_and_escape_handling(self) -> None:
        from src.xianqi.scenes.settings import SettingsScene

        app = self._make_app()
        sc = SettingsScene(app)
        self.assertIn("INPUT", sc.TABS)
        self.assertEqual(sc.TABS[sc.INPUT_TAB], "INPUT")

        # Mouse speed & every keybind (Board, Combat, Function Keys) has a (?) tooltip explaining what it does
        self.assertTrue(sc._mouse_help.tip_str().strip())
        self.assertEqual(len(sc.board_key_rows), len(BOARD_ACTIONS))
        self.assertEqual(len(sc.combat_key_rows), len(COMBAT_ACTIONS))
        self.assertEqual(len(sc.system_key_rows), len(SYSTEM_ACTIONS))
        self.assertEqual(
            [sec[0] for sec in sc._keybind_sections()],
            ["BOARD CONTROLS", "COMBAT CONTROLS", "FUNCTION KEYS"],
        )
        for kr in sc._all_key_rows():
            self.assertTrue(kr.help_badge.tip_str().strip())

        # Mouse speed change + reset
        sc._set_mouse_speed_norm(1.0)
        self.assertEqual(app.inputs.mouse_speed, 100)
        with patch("src.xianqi.scenes.settings._ui_sfx"):
            sc._reset_mouse_speed()
        self.assertEqual(app.inputs.mouse_speed, 50)

        # Listening mode cancels cleanly on ESC without leaving Settings
        sc._listening_action = "combat_special"
        self.assertTrue(sc.is_capturing_input())
        with patch("src.xianqi.scenes.settings._ui_sfx"):
            self.assertTrue(sc.handle_escape())
        self.assertIsNone(sc._listening_action)
        self.assertEqual(app.go_menu_calls, 0)

        # Conflicting bind unsets original key and shows warning modal; ESC dismisses modal first
        with patch("src.xianqi.scenes.settings._ui_sfx"):
            conflicts = sc._apply_set_bind("combat_special", "KEY_Q")
        self.assertEqual([c.action_id for c in conflicts], ["combat_ultimate"])
        self.assertIsNone(app.inputs.get("combat_ultimate"))
        self.assertIsNotNone(sc._conflict_modal)
        self.assertEqual(sc._conflict_modal["key_label"], "Q")
        self.assertIn("ULTIMATE SKILL", sc._conflict_modal["old_names"])
        self.assertTrue(sc.is_capturing_input())

        with patch("src.xianqi.scenes.settings._ui_sfx"):
            self.assertTrue(sc.handle_escape())
        self.assertIsNone(sc._conflict_modal)
        self.assertFalse(sc.is_capturing_input())
        self.assertEqual(app.go_menu_calls, 0)

        # Next ESC returns to main menu
        with patch("src.xianqi.scenes.settings._ui_sfx"):
            self.assertTrue(sc.handle_escape())
        self.assertEqual(app.go_menu_calls, 1)

    def test_offscreen_help_badges_never_trigger_tooltips_on_tab_switch_or_scroll(self) -> None:
        from src.xianqi.scenes.settings import SettingsScene
        from src.xianqi.ui.widgets import HelpBadge

        # Regression: HelpBadge initialized at (-9999, -9999) must NEVER match an offscreen mouse
        b = HelpBadge("test tip")
        with patch("src.xianqi.ui.widgets._ui_sfx"):
            self.assertFalse(b.update(0.016, rl.Vector2(-9999, -9999)))
            self.assertFalse(b.update(0.016, None))
        self.assertFalse(b.hovered)
        self.assertEqual(b.hover, 0.0)

        # Switching to INPUT tab while cursor is on the left sidebar (in_view=False) triggers ZERO tooltips
        app = self._make_app()
        sc = SettingsScene(app, embedded=True)
        sc.tab = sc.INPUT_TAB
        with patch.object(rl, "get_screen_width", return_value=1280), \
             patch.object(rl, "get_screen_height", return_value=720), \
             patch.object(rl, "get_mouse_position", return_value=rl.Vector2(80.0, 300.0)), \
             patch.object(rl, "get_mouse_wheel_move", return_value=0.0), \
             patch.object(rl, "is_mouse_button_pressed", return_value=False), \
             patch.object(rl, "is_mouse_button_down", return_value=False), \
             patch("src.xianqi.scenes.settings._ui_sfx"), \
             patch("src.xianqi.ui.widgets._ui_sfx"):
            sc.update(0.016)
            self.assertEqual(sc._mouse_help.hover, 0.0)
            for kr in sc._all_key_rows():
                self.assertFalse(kr.help_badge.hovered, kr.spec.action_id)
                self.assertEqual(kr.help_badge.hover, 0.0, kr.spec.action_id)

            # Scrolling down with cursor in the viewport away from badges also triggers ZERO tooltips
            sc.scroll[sc.INPUT_TAB] = sc.scroll_goal[sc.INPUT_TAB] = 240.0
            with patch.object(rl, "get_mouse_position", return_value=rl.Vector2(950.0, 400.0)):
                sc.update(0.016)
            self.assertEqual(sc._mouse_help.hover, 0.0)
            for kr in sc._all_key_rows():
                self.assertFalse(kr.help_badge.hovered, kr.spec.action_id)
                self.assertEqual(kr.help_badge.hover, 0.0, kr.spec.action_id)


if __name__ == "__main__":
    unittest.main()
