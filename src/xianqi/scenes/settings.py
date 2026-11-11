"""SETTINGS scene: frameless graphics & environment settings page."""

from __future__ import annotations

import pyray as rl

from .. import config
from ..ui.widgets import ButtonColumn, C, TextButton, glow_text, text, ui_scale
from .backdrop import BackdropScene


class SettingsScene(BackdropScene):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.42
        self.rt_btn = TextButton("", self._toggle_rt, size=30,
                                 hint="3D Screen-Space Ray-Marched Reflections, Contact Shadows, AO & GI (F4)")
        self.fxaa_btn = TextButton("", self._toggle_fxaa, size=30, accent=config.CYAN_ACCENT,
                                   accent2=config.RED_ACCENT, hint="Fast Approximate Anti-Aliasing (F2)")
        self.env_btn = TextButton("", self._cycle_env, size=30, accent=config.CYAN_ACCENT,
                                  accent2=config.RED_ACCENT, hint="Default 3D battlefield & menu backdrop (B)")
        self.movement_btn = TextButton("", self._toggle_movement, size=30, accent=config.CYAN_ACCENT,
                                       accent2=config.RED_ACCENT,
                                       hint="Toggle unrestricted piece movement (General/Advisor/Elephant) vs standard Xiangqi rules (M)")
        self.fps_btn = TextButton("", self._toggle_fps, size=28, hint="Show real-time framerate counter (F3)")
        self.full_btn = TextButton("", self._toggle_full, size=28, hint="Toggle fullscreen / windowed display (F11)")
        self.back_btn = TextButton("BACK", self.back, size=26)
        self.column = ButtonColumn([
            self.rt_btn,
            self.fxaa_btn,
            self.env_btn,
            self.movement_btn,
            self.fps_btn,
            self.full_btn,
            self.back_btn,
        ], spacing=48)
        self._refresh_labels()

    def _refresh_labels(self) -> None:
        rt = "ON" if self.app.ray_tracing else "OFF"
        self.rt_btn.label = f"RAY TRACING:  {rt}"
        self.rt_btn.accent = config.RED_ACCENT if self.app.ray_tracing else config.TEXT_DIM
        fxaa = "ON" if self.app.fxaa else "OFF"
        self.fxaa_btn.label = f"ANTI-ALIASING (FXAA):  {fxaa}"
        self.env_btn.label = f"BATTLEFIELD:  < {self.app.env.title} >"
        mode = "UNRESTRICTED" if self.app.unrestricted_movement else "STANDARD"
        self.movement_btn.label = f"PIECE MOVEMENT:  {mode}"
        self.movement_btn.accent = config.CYAN_ACCENT if self.app.unrestricted_movement else config.GOLD
        fps = "ON" if self.app.show_fps else "OFF"
        self.fps_btn.label = f"FPS COUNTER:  {fps}"
        full = "FULLSCREEN" if rl.is_window_state(rl.FLAG_BORDERLESS_WINDOWED_MODE) else "WINDOWED"
        self.full_btn.label = f"DISPLAY:  {full}"

    def _toggle_rt(self) -> None:
        self.app.set_ray_tracing(not self.app.ray_tracing)
        self._refresh_labels()

    def _toggle_fxaa(self) -> None:
        self.app.set_fxaa(not self.app.fxaa)
        self._refresh_labels()

    def _cycle_env(self) -> None:
        self.app.set_env(self.app.env.next())
        self._refresh_labels()

    def _toggle_movement(self) -> None:
        self.app.set_unrestricted_movement(not self.app.unrestricted_movement)
        self._refresh_labels()

    def _toggle_fps(self) -> None:
        self.app.show_fps = not self.app.show_fps
        self._refresh_labels()

    def _toggle_full(self) -> None:
        rl.toggle_borderless_windowed()
        self._refresh_labels()

    def back(self) -> None:
        self.app.go_menu()

    def update(self, dt: float) -> None:
        super().update(dt)
        self._refresh_labels()
        w, h = rl.get_screen_width(), rl.get_screen_height()
        self.column.layout(w / 2, h * 0.31)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.column.update(self.app.font, dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_ESCAPE):
            self.back()
        elif rl.is_key_pressed(rl.KEY_B):
            self._cycle_env()
        elif rl.is_key_pressed(rl.KEY_M):
            self._toggle_movement()

    def draw_ui(self) -> None:
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        glow_text(self.app.fonts.title, "SETTINGS", w / 2, h * 0.14, 52 * sc,
                  C(config.TEXT), C(config.RED_ACCENT), align="center")
        text(self.app.font, "GRAPHICS  ·  ENVIRONMENT  ·  PIECE MOVEMENT RULES",
             w / 2, h * 0.14 + 54 * sc, 12 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        self.column.layout(w / 2, h * 0.31)
        self.column.draw(self.app.font)
        text(self.app.font, "ESC BACK   ·   F4 RAY TRACING   ·   F2 FXAA   ·   B BATTLEFIELD   ·   M MOVEMENT",
             w / 2, h - 28 * sc, 10 * sc, C(config.TEXT_FAINT), spacing=1, align="center")
