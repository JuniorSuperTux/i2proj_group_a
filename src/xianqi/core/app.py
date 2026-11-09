"""Application shell: window, shared GPU assets, scene loop, post-processing."""

from __future__ import annotations

import logging
import os
from typing import Callable, Optional

import pyray as rl

from .. import config
from ..render.assets import RenderAssets
from ..render.gl import draw_fullscreen_quad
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

        self.profile = Profile.load()
        self.fonts = load_fonts()
        self.assets = RenderAssets(self.fonts, deferred=True)   # built by the boot screen (CLAUDE.md 11.5)
        self.booted = False
        self.menu_world = MenuWorld()
        self.scenes = SceneManager()
        self.time = 0.0
        self.fxaa = self.profile.fxaa
        self.show_fps = False
        self.quit_requested = False
        self._post_rt = None
        self._post_size = (0, 0)
        self.frame_hooks: list[Callable[["App", float], None]] = []
        self.screenshot_request: Optional[str] = None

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

    def go(self, scene: Scene, instant: bool = False) -> None:
        self.scenes.switch(scene, instant)

    def go_menu(self) -> None:
        from ..scenes.main_menu import MainMenuScene

        self.go(MainMenuScene(self))

    # -- loop ---------------------------------------------------------------
    def _post_target(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._post_rt is None or self._post_size != (w, h):
            if self._post_rt is not None:
                rl.unload_render_texture(self._post_rt)
            self._post_rt = rl.load_render_texture(w, h)
            rl.set_texture_filter(self._post_rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            self._post_size = (w, h)
        return self._post_rt

    def frame(self, dt: float) -> None:
        self.time += dt
        if rl.is_key_pressed(rl.KEY_F2):
            self.fxaa = not self.fxaa
            self.profile.fxaa = self.fxaa
            self.profile.save()
        if rl.is_key_pressed(rl.KEY_F3):
            self.show_fps = not self.show_fps
        if rl.is_key_pressed(rl.KEY_F11):
            rl.toggle_borderless_windowed()
        self.scenes.update(dt)
        scene = self.scenes.current

        rl.begin_drawing()
        rl.clear_background(rl.Color(*config.VOID_BG))
        if scene is not None:
            scene.prepare_world()
            if self.fxaa and self.assets.ready:
                rt = self._post_target()
                rl.begin_texture_mode(rt)
                rl.clear_background(rl.Color(*config.VOID_BG))
                scene.draw_world()
                rl.end_texture_mode()
                w, h = rt.texture.width, rt.texture.height
                self.assets.fxaa.set_vec("u_resolution", (float(w), float(h)))
                rl.begin_shader_mode(self.assets.fxaa.shader)
                rl.draw_texture_rec(rt.texture, rl.Rectangle(0, 0, w, -h), rl.Vector2(0, 0), rl.WHITE)
                rl.end_shader_mode()
            else:
                scene.draw_world()
            scene.draw_ui()
        self.scenes.draw_fade()
        if self.show_fps:
            rl.draw_text_ex(self.font, f"{rl.get_fps()} FPS{'  FXAA' if self.fxaa else ''}",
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

            first = MainMenuScene(self)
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
            rl.unload_render_texture(self._post_rt)
        self.assets.unload()
        self.fonts.unload()
        if rl.is_audio_device_ready():
            rl.close_audio_device()           # opened lazily by the first duel
        rl.close_window()


__all__ = ["App", "draw_fullscreen_quad"]
