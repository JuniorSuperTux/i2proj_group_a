"""Startup boot screen (CLAUDE.md 11.5): compiles shaders, bakes textures, builds
meshes and warms up every render pipeline offscreen, with a live progress line."""

from __future__ import annotations

import logging
import math
import time

import pyray as rl

from .. import config
from ..core.scene import Scene
from ..core.tween import damp
from ..game import Board
from ..ui.widgets import C, glow_line, text, ui_scale

log = logging.getLogger("xianqi.boot")

FRAME_BUDGET = 0.014   # seconds of build work per frame, keeps the window responsive
MIN_SHOW = 0.25        # keep the screen up long enough to read


class BootScene(Scene):
    def __init__(self, app, next_scene: Scene) -> None:
        super().__init__(app)
        self.next_scene = next_scene
        self.steps = app.assets.steps() + [
            ("Warming up board pipeline (wood, shadows, sea, markers)", self._warm_board),
            ("Warming up splash, droplet & puddle pipeline", self._warm_splash),
            ("Compiling combat & VFX shaders", self._warm_combat_shaders),
            ("Warming up menu backdrop & title shaders", self._warm_menu),
        ]
        self.index = 0
        self.label = self.steps[0][0]
        self.shown = 0.0
        self.progress = 0.0
        self.loader_fade = 1.0
        self.t = 0.0
        self.done = False
        self.error = ""

    # -- offscreen warm-up renders -------------------------------------------------
    def _offscreen(self, draw_fn) -> None:
        rt = rl.load_render_texture(640, 360)
        rl.begin_texture_mode(rt)
        rl.clear_background(rl.Color(*config.VOID_BG))
        draw_fn()
        rl.end_texture_mode()
        rl.unload_render_texture(rt)

    def _board_layer(self):
        from ..render.board_view import BoardView

        view = BoardView()
        view.sync(Board.initial())
        view.markers.selected = (1, 2)
        view.markers.moves = [(1, 3), (1, 4)]
        view.markers.captures = [(1, 9)]
        view.markers.duel_target = (4, 9)
        view.markers.check = (4, 0)
        view.markers.last_move = ((0, 0), (0, 1))
        view.markers.hover = (4, 4)
        return view

    def _render(self, layers) -> None:
        from ..render import layout
        from ..render.world import OrbitCamera, render_world, shadow_pass

        assets = self.app.assets
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        shadow_pass(assets, layers)
        cam = OrbitCamera()
        self._offscreen(lambda: render_world(assets, cam, 0.0, layers))

    def _warm_board(self) -> None:
        from ..render.environment import Env

        for env in Env:                     # compile every battlefield surface (12.1)
            self.app.assets.set_env(env)
            self._render([self._board_layer()])

    def _warm_splash(self) -> None:
        from ..render.splash import Puddle

        from ..render.environment import Env

        for env in Env:                     # every fall animation (12.2)
            self.app.assets.set_env(env)
            view = self._board_layer()
            view.set_env(env)
            sp = view.splash
            sp.impact(-2.0, -5.0)
            sp.puddles.append(Puddle(1.0, -1.0, 0.2, style=2 if env is Env.LAVA else 1))
            sp.update(0.05)
            view.debris.shatter([4.0, 0.0, -2.0], (1.0, 0.0, 0.0), view.visuals[0].piece.side)
            view.debris.update(0.02)
            self._render([view])
            view.debris.unload()
        self.app.assets.set_env(self.app.env)

    def exit(self) -> None:
        if hasattr(self.app, "start_background_preload"):
            self.app.start_background_preload()

    def _warm_combat_shaders(self) -> None:
        ca = self.app.get_combat_assets(preload=False, defer_clips=True)
        ca.get_vfx_resources()
        ca.get_skill_shaders()
        ca.get_vignette_shader()

    def _warm_menu(self) -> None:
        from ..ui.skill_showcase import get_showcase_slab
        from ..ui.title import draw_title

        self._render([self.app.menu_world])
        self._offscreen(lambda: draw_title(self.app.assets, self.app.fonts.title, 320, 180, 0.0, size=40))
        get_showcase_slab(self.app.assets)

    # -- loop -------------------------------------------------------------------------------
    def update(self, dt: float) -> None:
        self.t += dt
        self.shown += dt
        if not self.done:
            start = time.perf_counter()
            while self.index < len(self.steps):
                label, fn = self.steps[self.index]
                self.label = label
                try:
                    fn()
                except Exception as exc:  # pragma: no cover - surfaced on screen
                    log.exception("boot step failed: %s", label)
                    self.error = f"{label} failed: {exc}"
                    self.done = True
                    return
                self.index += 1
                if time.perf_counter() - start > FRAME_BUDGET:
                    break
            if self.index >= len(self.steps):
                self.done = True
                self.label = "Ready"
                log.info("boot complete in %.2fs", self.t)
                if hasattr(self.app, "start_background_preload"):
                    self.app.start_background_preload()
        target = self.index / len(self.steps)
        self.progress = damp(self.progress, target, 28.0 if self.done else 12.0, dt)

        # Once compilation finishes, fade out the loader elements quickly
        if self.done and not self.error and self.shown > MIN_SHOW and self.progress > 0.985:
            self.loader_fade = max(0.0, self.loader_fade - dt / 0.12)
            if self.loader_fade <= 0.0:
                self.app.booted = True
                self.app.go(self.next_scene, instant=True)

    def draw_world(self) -> None:
        w, h = rl.get_screen_width(), rl.get_screen_height()
        assets = self.app.assets
        if getattr(assets, "void", None) is not None and assets.void.valid:
            from ..render.world import draw_void

            draw_void(assets, self.app.time)
        else:
            rl.draw_rectangle_gradient_v(0, 0, w, h, rl.Color(6, 10, 18, 255), rl.Color(3, 3, 5, 255))

    def draw_ui(self) -> None:
        from ..ui.title import draw_title

        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()

        # Vignette gradient behind title matching MainMenuScene
        rl.draw_rectangle_gradient_v(0, 0, w, int(h * 0.42), rl.Color(3, 3, 5, 170), rl.Color(3, 3, 5, 0))

        # Animated shiny title in the exact position as MainMenuScene (stays visible throughout)
        title_h = draw_title(self.app.assets, self.app.fonts.title, w / 2, h * 0.22, self.app.time)
        sub_y = h * 0.22 + title_h * 0.52 + 14 * sc
        text(self.app.font, "楚河 · 漢界   —   A CHINESE CHESS WAR ON THE DARK WATER", w / 2, sub_y,
             12 * sc, C(config.TEXT_DIM), spacing=2, align="center")

        if self.loader_fade > 0.001:
            lf = self.loader_fade
            pulse = 0.8 + 0.2 * math.sin(self.app.time * 2.2)
            text(f, "PRECOMPILING SHADERS", w / 2, h * 0.46, 14 * sc, C(config.CYAN_ACCENT, pulse * lf),
                 spacing=5, align="center")

            bar_w = 520 * sc
            by = h * 0.53
            rl.draw_rectangle(int(w / 2 - bar_w / 2), int(by), int(bar_w), 1, C(config.TEXT_FAINT, 0.5 * lf))
            filled = bar_w * self.progress
            glow_line(w / 2 - bar_w / 2 + filled / 2, by, filled, config.RED_ACCENT, config.CYAN_ACCENT, 1.0 * lf)
            text(f, f"{int(self.progress * 100):3d}%", w / 2, by + 16 * sc, 16 * sc, C(config.TEXT_DIM, lf), spacing=3,
                 align="center")
            label = self.error or self.label
            text(f, label.upper(), w / 2, by + 42 * sc, 13 * sc,
                 C(config.RED_ACCENT if self.error else config.TEXT_FAINT, lf), spacing=2, align="center")
