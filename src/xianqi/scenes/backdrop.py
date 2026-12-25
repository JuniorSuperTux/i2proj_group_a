"""Shared floating-disc void backdrop for menu, lobby and rules screens."""

from __future__ import annotations

import math

import pyray as rl

from ..core.scene import Scene
from ..render import layout
from ..render.atmosphere import get_board_atmosphere
from ..render.environment import Env
from ..render.rain import draw_sea_board_rain, sea_lightning_state
from ..render.snow import draw_sky_board_snow
from ..render.world import OrbitCamera, render_world, shadow_pass


class BackdropScene(Scene):
    camera: OrbitCamera | None = None  # shared across backdrop scenes for continuity
    shared_dim: float = 0.0            # smoothly transitions dim across scenes

    def __init__(self, app) -> None:
        super().__init__(app)
        if BackdropScene.camera is None:
            BackdropScene.camera = OrbitCamera(target=(layout.CENTER_X, 1.0, layout.CENTER_Z), yaw=0.0, pitch=0.92,
                                               dist=16.0, fovy=46.0)
        self.cam = BackdropScene.camera
        self.dim = 0.0  # extra darkening behind dense UI

    def _update_world(self, dt: float) -> None:
        world = self.app.menu_world
        t = self.app.time
        self.cam.set_goal(yaw=math.sin(t * 0.05) * 0.35, pitch=0.92 + math.sin(t * 0.07) * 0.06, dist=16.0)
        self.cam.update(dt)
        hit = self.cam.ray_plane(rl.get_mouse_position(), 2.0)
        world.repel = hit
        world.update(dt)

    def layers(self) -> list:
        return [self.app.menu_world]

    def calm_rects(self) -> list:
        return []

    def update(self, dt: float) -> None:
        from ..core.tween import damp

        self._update_world(dt)
        target_dim = self.dim
        if self.app.scenes.transitioning and isinstance(self.app.scenes._next, BackdropScene):
            target_dim = self.app.scenes._next.dim
        BackdropScene.shared_dim = damp(BackdropScene.shared_dim, target_dim, 10.0, dt)

    def prepare_world(self) -> None:
        if self.app.assets.env is not self.app.env:
            self.app.assets.set_env(self.app.env)
        self.app.assets.set_calm_rects(self.calm_rects())
        self.app.assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        shadow_pass(self.app.assets, self.layers())

    def draw_world(self) -> None:
        a = self.app.assets
        extra = None
        tier = int(getattr(a, "quality_tier", 2))
        hdr = bool(getattr(a, "hdr_mode", False))
        if self.app.env is Env.SKY:
            a.water.set_float("u_rainStrength", 0.0)
            a.water.set_float("u_lightning", 0.0)
            mood = get_board_atmosphere(Env.SKY)
            extra = lambda: draw_sky_board_snow(
                a, self.cam.cam, mood, self.app.time,
                fade=0.85, quality_tier=tier, hdr_mode=hdr, is_backdrop=True,
            )
        elif self.app.env is Env.SEA:
            flash, _seed, _sid = sea_lightning_state(self.app.time)
            a.water.set_float("u_rainStrength", 0.65)
            a.water.set_float("u_lightning", flash * 0.45)
            mood = get_board_atmosphere(Env.SEA)
            extra = lambda: draw_sea_board_rain(
                a, self.cam.cam, mood, self.app.time,
                fade=0.88, quality_tier=tier, lightning=flash * 0.45, is_backdrop=True,
            )
        else:
            a.water.set_float("u_rainStrength", 0.0)
            a.water.set_float("u_lightning", 0.0)
        render_world(a, self.cam, self.app.time, self.layers(), extra_transparent=extra)
        a.water.set_float("u_rainStrength", 0.0)
        a.water.set_float("u_lightning", 0.0)
        d = max(self.dim, BackdropScene.shared_dim) if getattr(self, "intro", False) else BackdropScene.shared_dim
        if d > 0.005:
            rl.draw_rectangle(0, 0, rl.get_screen_width(), rl.get_screen_height(),
                              rl.Color(3, 3, 5, int(255 * min(1.0, d))))

    def mouse(self):
        if self.app.scenes.transitioning:
            return rl.get_mouse_position(), False
        return rl.get_mouse_position(), rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
