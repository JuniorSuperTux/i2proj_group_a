"""Startup boot screen (CLAUDE.md 11.5): compiles shaders, bakes textures, builds
meshes and warms up every render pipeline offscreen, with a live progress line."""

from __future__ import annotations

import logging
import math
import time

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.scene import Scene
from ..core.tween import damp
from ..game import Board
from ..ui.widgets import (
    AERO_SHEEN,
    INLAY_BRASS,
    C,
    ellipsize,
    fit_size,
    get_cjk_font,
    glow_line,
    measure,
    text,
    ui_scale,
)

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
        from ..render.menu_board import emblem_material
        from ..ui.skill_showcase import get_showcase_slab
        from ..ui.title import draw_title

        from ..render.environment import Env
        from .backdrop import BackdropScene
        from .main_menu import build_board

        self._render([self.app.menu_world])
        if self.app.env is Env.SKY:
            BackdropScene.palace.load(self.app.assets)
        board = build_board(self.app.env)
        # Bake menu piece emblem textures on FBO 0 before rendering into the offscreen target
        # (emblem_material calls render_to_texture, which must not nest inside begin_texture_mode).
        for p in board.pieces:
            emblem_material(self.app.assets, p.key, p.side, p.accent)
        self._render([board])
        self.app.get_shatter().prepare()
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
                log.debug("boot step %d/%d: %s", self.index + 1, len(self.steps), label)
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
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()

        # Subtle top vignette matching MainMenuScene so title transitions pixel-perfectly
        rl.draw_rectangle_gradient_v(0, 0, int(w), int(h * 0.34), rl.Color(3, 3, 5, 140), rl.Color(3, 3, 5, 0))

        # Exact same Top-Left Title Anchor as MainMenuScene (zero jump on handoff!)
        tx = 42 * sc
        ty = 42 * sc
        title_h = draw_title(self.app.assets, self.app.fonts.title, tx, ty, self.app.time, size=92.0, align="left")
        line_w = min(560 * sc, max(180.0, w - tx * 2))
        glow_line(tx + line_w * 0.5, ty + title_h + 10 * sc, line_w, config.RED_ACCENT, config.CYAN_ACCENT, 0.82)
        text(f, "楚河 · 漢界", tx + 4 * sc, ty + title_h + 22 * sc, 13 * sc, C(INLAY_BRASS, 0.84), spacing=2.0)

        if self.loader_fade > 0.001:
            lf = self.loader_fade
            t = self.app.time
            pulse = 0.80 + 0.20 * math.sin(t * 2.2)

            # Revolving carved wooden Xiangqi piece medallion
            cjk = get_cjk_font() or f
            seal_r = min(84.0 * sc, w * 0.13, h * 0.13)
            sx = w * 0.76 if w >= 920 else w * 0.50
            sy = h * 0.48
            if sy - seal_r > ty + title_h + 44 * sc:
                rot = (t * 28.0) % 360.0
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawCircleV((sx, sy), seal_r * 1.24, (0, 229, 255, int(22 * pulse * lf)))
                _C.DrawCircleV((sx, sy), seal_r * 1.06, (255, 158, 56, int(26 * pulse * lf)))
                _C.EndBlendMode()
                _C.DrawCircleV((sx, sy), seal_r, (18, 15, 17, int(196 * lf)))
                _C.DrawCircleSector((sx, sy - seal_r * 0.14), seal_r * 0.78, 195.0, 345.0, 28,
                                    (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int(40 * lf)))
                _C.DrawRing((sx, sy), seal_r - 2.6 * sc, seal_r, 0.0, 360.0, 56,
                            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(215 * lf)))
                _C.DrawRing((sx, sy), seal_r * 0.74, seal_r * 0.77, rot, rot + 210.0, 40,
                            (255, 170, 72, int(165 * lf)))
                _C.DrawRing((sx, sy), seal_r * 0.62, seal_r * 0.64, -rot * 1.35, -rot * 1.35 + 240.0, 40,
                            (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int(115 * lf)))
                gsz = seal_r * 1.12
                gm = rl.measure_text_ex(cjk, "帥", gsz, 0.0)
                rl.draw_text_ex(cjk, "帥", rl.Vector2(sx - gm.x * 0.5, sy - gm.y * 0.50),
                                gsz, 0.0, C(config.GOLD, 0.94 * lf))

            base_y = h - 92.0 * sc
            hdr = "BOOT ERROR" if self.error else "PRECOMPILING SHADERS"
            text(f, hdr, tx, base_y, 16 * sc,
                 C(config.RED_ACCENT if self.error else config.CYAN_ACCENT, pulse * lf), spacing=3.0)

            lbl_raw = (self.error or self.label).upper()
            max_w = max(120.0, w - tx * 2.0)
            lbl_sz = fit_size(f, lbl_raw, 13 * sc, max_w, 1.5, min_size=9.0)
            if measure(f, lbl_raw, lbl_sz, 1.5).x > max_w:
                lbl_raw = ellipsize(f, lbl_raw, lbl_sz, max_w, 1.5)
            text(f, lbl_raw, tx, base_y + 28 * sc, lbl_sz,
                 C(config.RED_ACCENT if self.error else config.TEXT_DIM, lf), spacing=1.5)
