"""Shared floating-disc void backdrop for menu, lobby and rules screens."""

from __future__ import annotations

import math

import pyray as rl

from ..core.scene import Scene
from ..render import layout
from ..render.atmosphere import get_board_atmosphere
from ..render.environment import Env
from ..render.palace_backdrop import PalaceBackdrop
from ..render.rain import draw_sea_board_rain, sea_lightning_state
from ..render.snow import draw_sky_board_snow
from ..render.world import OrbitCamera, render_world, shadow_pass


class BackdropScene(Scene):
    camera: OrbitCamera | None = None  # shared across backdrop scenes for continuity
    shared_dim: float = 0.0            # smoothly transitions dim across scenes
    palace = PalaceBackdrop()          # SKY: the Imperial Palace scenery behind every menu page
    retained_pose: tuple | None = None # (yaw, pitch, dist, target, fovy) inherited from MainMenu dive

    @classmethod
    def inherit_camera(cls, src_cam, zoom_forward: bool = True) -> None:
        """Inherit the exact sea camera pose from MainMenuScene. When `zoom_forward` is True
        (board shatter dive), continue gliding smoothly forward along the same trajectory;
        when False (e.g. LICENSES fade), hold the exact seated sea pose steadily."""
        if cls.camera is None:
            cls.camera = OrbitCamera(target=(layout.CENTER_X, 1.0, layout.CENTER_Z), yaw=0.0, pitch=0.92,
                                     dist=16.0, fovy=46.0)
        cls.camera.inherit_from(src_cam)
        if zoom_forward:
            keep_dist = max(8.8, cls.camera.dist - 3.5)
            keep_pitch = min(1.20, cls.camera.pitch + 0.06)
            keep_fovy = min(43.5, max(cls.camera.fovy + 3.0, 40.0))
        else:
            keep_dist = cls.camera.dist
            keep_pitch = cls.camera.pitch
            keep_fovy = cls.camera.fovy
        keep_target = (cls.camera.target[0], max(0.35, cls.camera.target[1]), cls.camera.target[2])
        cls.retained_pose = (cls.camera.yaw, keep_pitch, keep_dist, keep_target, keep_fovy)
        cls.camera.set_goal(yaw=cls.camera.yaw, pitch=keep_pitch,
                            dist=keep_dist, target=keep_target, fovy=keep_fovy)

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
        pose = BackdropScene.retained_pose
        if pose is not None:
            byaw, bpitch, bdist, btgt, bfovy = pose
            self.cam.set_goal(
                yaw=byaw + math.sin(t * 0.05) * 0.10,
                pitch=bpitch + math.sin(t * 0.07) * 0.025,
                dist=bdist,
                target=btgt,
                fovy=bfovy,
            )
        else:
            self.cam.set_goal(yaw=math.sin(t * 0.05) * 0.35, pitch=0.92 + math.sin(t * 0.07) * 0.06, dist=16.0)
        self.cam.update(dt)
        hit = self.cam.ray_plane(rl.get_mouse_position(), 2.0)
        world.repel = hit
        # Smoothly fade floating backdrop discs: materialize during shatter entry, fade out returning to MainMenu
        sm = self.app.scenes
        nxt = getattr(sm, "_next", None)
        shatter = getattr(self.app, "shatter", None)
        if shatter is not None and shatter.active:
            from ..render.shatter import shatter_ui_materialization

            world.alpha, _, _ = shatter_ui_materialization(shatter.progress)
        elif sm.transitioning and sm._dir > 0 and nxt is not None and type(nxt).__name__ == "MainMenuScene":
            u = max(0.0, min(1.0, 1.0 - sm._fade))
            world.alpha = u * u * (3.0 - 2.0 * u)
        elif world.alpha < 0.999:
            world.alpha = min(1.0, world.alpha + dt * 5.0)
        world.update(dt)

    def layers(self) -> list:
        return [self.app.menu_world]

    def calm_rects(self) -> list:
        return []

    def bg_only_dim(self) -> bool:
        """When True, dim only the void/water backdrop and keep foreground board & pieces bright."""
        return False

    def backdrop_zoom(self) -> float:
        """How far the scenery camera leans in: 0 on the main menu, 1 on its pages."""
        return 1.0

    def update(self, dt: float) -> None:
        from ..core.tween import damp

        self._update_world(dt)
        BackdropScene.palace.update(self.app, dt, self.backdrop_zoom())
        target_dim = self.dim
        if self.app.scenes.transitioning and isinstance(self.app.scenes._next, BackdropScene):
            target_dim = self.app.scenes._next.dim
        # Gentle undim cadence matching the smooth return camera pull-back
        rate = 4.6 if target_dim < BackdropScene.shared_dim else 8.5
        BackdropScene.shared_dim = damp(BackdropScene.shared_dim, target_dim, rate, dt)

    def prepare_world(self) -> None:
        if self.app.assets.env is not self.app.env:
            self.app.assets.set_env(self.app.env)
        if self.app.env is Env.SKY:
            BackdropScene.palace.render(self.app.assets, self.app.time)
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
        d = max(self.dim, BackdropScene.shared_dim) if getattr(self, "intro", False) else BackdropScene.shared_dim
        bg_only = self.bg_only_dim()
        palace = BackdropScene.palace if self.app.env is Env.SKY and BackdropScene.palace.visible else None
        render_world(a, self.cam, self.app.time, self.layers(), extra_transparent=extra,
                     bg_dim=d if bg_only else 0.0,
                     # the palace picture has its own clouds, seen from its own camera
                     water_fade=(0.0, 0.0) if palace is not None else None,
                     backdrop=(lambda: palace.draw(a, self.app.time)) if palace is not None else None)
        a.water.set_float("u_rainStrength", 0.0)
        a.water.set_float("u_lightning", 0.0)
        if not bg_only and d > 0.005:
            rl.draw_rectangle(0, 0, rl.get_screen_width(), rl.get_screen_height(),
                              rl.Color(3, 3, 5, int(255 * min(1.0, d))))

    def mouse(self):
        if self.app.scenes.transitioning:
            return rl.get_mouse_position(), False
        return rl.get_mouse_position(), rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
