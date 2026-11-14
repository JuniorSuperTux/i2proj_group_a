"""Application shell: window, shared GPU assets, scene loop, post-processing."""

from __future__ import annotations

import logging
import os
from typing import Callable, Optional

import pyray as rl

from .. import config
from ..render.assets import DEPTH_SLOT, RenderAssets
from ..render.gl import draw_fullscreen_quad, load_post_target, unload_post_target
from ..render.menu_world import MenuWorld
from ..ui.fonts import load_fonts
from .profile import Profile
from .scene import Scene, SceneManager

log = logging.getLogger("xianqi.app")


class App:
    def __init__(self, width: int = config.WINDOW_W, height: int = config.WINDOW_H, hidden: bool = False) -> None:
        flags = rl.FLAG_WINDOW_RESIZABLE                # vsync is decided after the window exists (below)
        if config.MSAA_4X:
            flags |= rl.FLAG_MSAA_4X_HINT
        if hidden:
            flags |= rl.FLAG_WINDOW_HIDDEN
        rl.set_config_flags(flags)
        rl.set_trace_log_level(rl.LOG_WARNING)
        rl.init_window(width, height, config.TITLE)
        rl.set_window_min_size(1024, 600)
        self.target_fps = self._frame_pacing()
        rl.set_exit_key(rl.KEY_NULL)
        from ..combat import audio
        audio.install()                                 # (31) one sound bank for menu, board and duel

        self.profile = Profile.load()
        self.fonts = load_fonts()
        self.assets = RenderAssets(self.fonts, deferred=True)   # built by the boot screen (CLAUDE.md 11.5)
        self.assets.ray_tracing = self.profile.ray_tracing
        self.combat_assets = None
        self.booted = False
        self.menu_world = MenuWorld()
        self.scenes = SceneManager()
        self.time = 0.0
        self.fxaa = self.profile.fxaa
        self.ray_tracing = self.profile.ray_tracing
        self.show_fps = False
        self.quit_requested = False
        self._post_rt = None
        self._post_size = (0, 0)
        self._ui_rt = None
        self._ui_size = (0, 0)
        self.frame_hooks: list[Callable[["App", float], None]] = []
        self.screenshot_request: Optional[str] = None
        self._esc_prev = False

    @staticmethod
    def _frame_pacing() -> int:
        """Frame rate (20.12): up to MAX_FPS (144). A screen at or below that runs vsynced
        at its own refresh rate; a faster one (e.g. 165 Hz) runs unsynced at a steady
        MAX_FPS, since vsync below the refresh rate would judder."""
        if os.environ.get("XQ_NO_VSYNC"):             # benchmarks measure the uncapped frame cost
            rl.set_target_fps(0)
            return 0
        try:
            hz = rl.get_monitor_refresh_rate(rl.get_current_monitor())
        except Exception:
            hz = 0
        if 0 < hz <= config.MAX_FPS:
            rl.set_window_state(rl.FLAG_VSYNC_HINT)
            fps = hz
        else:
            fps = config.MAX_FPS
        rl.set_target_fps(fps)
        log.info("frame pacing: monitor %s Hz -> %s fps (%s)", hz, fps, "vsync" if 0 < hz <= config.MAX_FPS else "capped")
        return fps

    # -- convenience --------------------------------------------------------
    @property
    def font(self):
        return self.fonts.ui

    @property
    def env(self):
        from ..render.environment import Env

        return Env.parse(self.profile.env)

    def set_env(self, env) -> None:
        self.profile.env = env.value
        self.profile.save()

    def default_env_value(self) -> str:
        return self.profile.default_env

    def set_default_env(self, value: str) -> None:
        """'sea' | 'sky' | 'lava' | 'last'. Also retargets the current battlefield/backdrop."""
        self.profile.default_env = value
        self.profile.env = self.profile.last_env if value == "last" else value
        self.profile.save()

    def reset_env_to_default(self) -> None:
        p = self.profile
        env = p.last_env if p.default_env == "last" else p.default_env
        if p.env != env:
            p.env = env
            p.save()

    def note_battle_env(self, env) -> None:
        """Record the battlefield of a match that is starting (for 'follow last battle')."""
        self.profile.last_env = env.value
        if self.profile.default_env == "last":
            self.profile.env = env.value
        self.profile.save()

    def set_fxaa(self, enabled: bool) -> None:
        self.fxaa = bool(enabled)
        self.profile.fxaa = self.fxaa
        self.profile.save()

    def set_ray_tracing(self, enabled: bool) -> None:
        self.ray_tracing = bool(enabled)
        self.profile.ray_tracing = self.ray_tracing
        self.assets.set_ray_tracing(self.ray_tracing)
        self.profile.save()

    @property
    def unrestricted_movement(self) -> bool:
        return self.profile.unrestricted_movement

    def set_unrestricted_movement(self, enabled: bool) -> None:
        self.profile.unrestricted_movement = bool(enabled)
        self.profile.save()

    @property
    def default_side(self):
        from ..game import Side

        return Side.BLACK if self.profile.default_side == "black" else Side.RED

    def set_default_side(self, side) -> None:
        from ..game import Side

        self.profile.default_side = "black" if side is Side.BLACK else "red"
        self.profile.save()

    @property
    def preferred_side(self):
        return self.default_side

    def set_preferred_side(self, side) -> None:
        self.set_default_side(side)

    def get_combat_assets(self, preload: bool = False):
        if self.combat_assets is None:
            from ..render.characters import CombatAssets

            self.combat_assets = CombatAssets(self.assets)
        if preload:
            self.combat_assets.preload_all()
        return self.combat_assets

    def go(self, scene: Scene, instant: Optional[bool] = None) -> None:
        if instant is None:
            from ..scenes.backdrop import BackdropScene

            is_menu_trans = isinstance(self.scenes.current, BackdropScene) and isinstance(scene, BackdropScene)
            if is_menu_trans:
                self.scenes.switch(scene, instant=False, ui_only=True)
                return
            instant = False
        self.scenes.switch(scene, instant)

    def go_menu(self) -> None:
        from ..scenes.main_menu import MainMenuScene

        self.go(MainMenuScene(self))

    # -- loop ---------------------------------------------------------------
    def _ui_target(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._ui_rt is None or self._ui_size != (w, h):
            if self._ui_rt is not None:
                rl.unload_render_texture(self._ui_rt)
            self._ui_rt = rl.load_render_texture(w, h)
            self._ui_size = (w, h)
        return self._ui_rt

    def _post_target(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._post_rt is None or self._post_size != (w, h):
            if self._post_rt is not None:
                unload_post_target(self._post_rt)
            self._post_rt = load_post_target(w, h)
            self._post_size = (w, h)
        return self._post_rt

    def check_escape(self) -> bool:
        """Rising-edge ESC detection combining pressed, queued, and key-down edge."""
        esc_down = rl.is_key_down(rl.KEY_ESCAPE)
        pressed = rl.is_key_pressed(rl.KEY_ESCAPE) or (esc_down and not self._esc_prev)
        if not pressed and not self._esc_prev:
            k = rl.get_key_pressed()
            while k != 0:
                if k == rl.KEY_ESCAPE:
                    pressed = True
                    break
                k = rl.get_key_pressed()
        self._esc_prev = esc_down
        return pressed

    def frame(self, dt: float) -> None:
        self.time += dt
        if rl.is_key_pressed(rl.KEY_F2):
            self.set_fxaa(not self.fxaa)
        if rl.is_key_pressed(rl.KEY_F3):
            self.show_fps = not self.show_fps
        if rl.is_key_pressed(rl.KEY_F4):
            self.set_ray_tracing(not self.ray_tracing)
        if rl.is_key_pressed(rl.KEY_F11):
            rl.toggle_borderless_windowed()
        if self.check_escape():
            scene = self.scenes.current
            if scene is not None:
                scene.handle_escape()
        self.scenes.update(dt)
        scene = self.scenes.current

        rl.begin_drawing()
        rl.clear_background(rl.Color(*config.VOID_BG))
        if scene is not None:
            scene.prepare_world()
            if (self.fxaa or self.ray_tracing) and self.assets.ready:
                rt = self._post_target()
                rl.begin_texture_mode(rt[0])
                rl.clear_background(rl.Color(*config.VOID_BG))
                scene.draw_world()
                rl.end_texture_mode()
                w, h = rt.texture.width, rt.texture.height
                sh = self.assets.raytrace
                sh.set_vec("u_resolution", (float(w), float(h)))
                sh.set_mat("u_vp", self.assets.cam_vp)
                sh.set_mat("u_invVP", self.assets.cam_inv_vp)
                sh.set_vec("u_viewPos", self.assets.cam_view_pos)
                sh.set_vec("u_lightPos", self.assets.light.pos)
                sh.set_int("u_rayTracing", 1 if self.ray_tracing else 0)
                sh.set_int("u_fxaa", 1 if self.fxaa else 0)
                rl.rl_active_texture_slot(DEPTH_SLOT)
                rl.rl_enable_texture(rt.depth.id)
                rl.rl_active_texture_slot(0)
                rl.begin_shader_mode(sh.shader)
                rl.draw_texture_rec(rt.texture, rl.Rectangle(0, 0, w, -h), rl.Vector2(0, 0), rl.WHITE)
                rl.end_shader_mode()
            else:
                scene.draw_world()

            ui_alpha = self.scenes.ui_alpha
            if ui_alpha < 0.999:
                ui_rt = self._ui_target()
                rl.begin_texture_mode(ui_rt)
                rl.clear_background(rl.Color(0, 0, 0, 0))
                scene.draw_ui()
                rl.end_texture_mode()
                w, h = ui_rt.texture.width, ui_rt.texture.height
                rl.draw_texture_rec(ui_rt.texture, rl.Rectangle(0, 0, w, -h), rl.Vector2(0, 0),
                                    rl.Color(255, 255, 255, int(255 * ui_alpha)))
            else:
                scene.draw_ui()
        self.scenes.draw_fade()
        if self.show_fps:
            tags = f"{'  RT' if self.ray_tracing else ''}{'  FXAA' if self.fxaa else ''}"
            rl.draw_text_ex(self.font, f"{rl.get_fps()} FPS{tags}",
                            rl.Vector2(10, rl.get_screen_height() - 26), 18, 1, rl.Color(120, 200, 220, 200))
        if self.screenshot_request:
            rl.rl_draw_render_batch_active()     # flush pending 2D draws, or they miss the capture
            img = rl.load_image_from_screen()
            rl.export_image(img, self.screenshot_request)
            rl.unload_image(img)
            self.screenshot_request = None
        rl.end_drawing()
        for hook in list(self.frame_hooks):
            hook(self, dt)

    def run(self, first: Optional[Scene] = None) -> None:
        from ..scenes.boot import BootScene

        if first is None:
            from ..scenes.main_menu import MainMenuScene

            first = MainMenuScene(self, intro=True)
        self.go(BootScene(self, first), instant=True)
        try:
            while not rl.window_should_close() and not self.quit_requested:
                self.frame(min(rl.get_frame_time(), 0.1))
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        scene = self.scenes.current
        if scene is not None:
            try:
                scene.exit()
            except Exception:  # pragma: no cover
                log.exception("scene exit failed")
        self.profile.save()
        if self._post_rt is not None:
            unload_post_target(self._post_rt)
            self._post_rt = None
        if self._ui_rt is not None:
            rl.unload_render_texture(self._ui_rt)
            self._ui_rt = None
        if self.combat_assets is not None:
            self.combat_assets.unload()
            self.combat_assets = None
        self.assets.unload()
        self.fonts.unload()
        from ..combat import audio
        audio.shutdown()
        if rl.is_audio_device_ready():
            rl.close_audio_device()           # opened once at start (31)
        rl.close_window()


__all__ = ["App", "draw_fullscreen_quad"]
