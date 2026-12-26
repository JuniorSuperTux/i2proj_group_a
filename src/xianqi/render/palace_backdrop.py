"""The SKY menu background: the Imperial Palace scenery (arches, gazebos, planets, sky and clouds)
without the arena itself, with Santa flying past at Christmas.

It is a finished picture from its own camera, rendered in `prepare_world()` and drawn where the
plain sky would go. The board and the floating pieces keep their own, steeper camera, from which
the horizon would never be in view."""

from __future__ import annotations

import math

import pyray as rl

from ..core.tween import damp
from ..game.arena import Arena
from . import christmas, festive
from .atmosphere import get_atmosphere
from .environment import Env
from .santa import SantaRide
from .world import draw_void, draw_water, v3

SLUG = Arena.IMPERIAL_PALACE.value
CLOUD_FADE = (34.0, 58.0)
FADE_IN = 0.6                # s


class PalaceBackdrop:
    def __init__(self) -> None:
        self.rt = None
        self.size = (0, 0)
        self.fade = 0.0              # 0 -> 1 once the models have arrived
        self.zoom = 0.0
        self.bundle = None
        self.santa: SantaRide | None = None
        self.cam = rl.Camera3D(v3(0, 5, 20), v3(0, 9, -20), v3(0, 1, 0), 50.0, rl.CAMERA_PERSPECTIVE)

    @property
    def visible(self) -> bool:
        return self.bundle is not None and self.rt is not None and self.fade > 0.004

    # -- loading -------------------------------------------------------------------------
    def load(self, assets) -> None:
        """Load everything now (boot screen only: it parses files)."""
        from ..battle.backdrop_world import load_backdrop_bundle

        self.bundle = load_backdrop_bundle(assets, Arena.IMPERIAL_PALACE, env=Env.SKY)
        assets.get_sky_pano("sky")
        if festive.active(Env.SKY):
            self.santa = SantaRide(assets)
        self.fade = 1.0
        self.render(assets, 0.0)

    def _poll(self, app) -> None:
        """Pick up what the background preloader has finished; never waits for it."""
        assets = app.assets
        if self.bundle is None and "sky" in assets.sky_panos:
            self.bundle = getattr(assets, "_backdrop_bundles", {}).get((SLUG, "sky"))
        if self.santa is None and festive.active(Env.SKY):
            if christmas.built("santa"):
                self.santa = SantaRide(assets)
            else:
                christmas.prewarm_santa()

    def update(self, app, dt: float, zoom: float) -> None:
        dt = min(dt, 0.05)
        self.zoom = damp(self.zoom, zoom, 2.6, dt)
        if app.env is not Env.SKY or not app.assets.ready:
            return
        self._poll(app)
        if self.bundle is not None:
            self.fade = min(1.0, self.fade + dt / FADE_IN)

    # -- drawing ----------------------------------------------------------------------------
    def _aim(self, t: float) -> None:
        yaw = 0.10 * math.sin(t * 0.045)
        z = self.zoom
        self.cam.position = v3(3.0 * math.sin(t * 0.06), 5.0 + 0.5 * math.sin(t * 0.11), 20.0 - 5.0 * z)
        self.cam.target = v3(self.cam.position.x + 40.0 * math.sin(yaw), self.cam.position.y + 5.0 + math.sin(t * 0.08),
                             self.cam.position.z - 40.0 * math.cos(yaw))
        self.cam.fovy = 50.0 - 4.0 * z

    def _target(self) -> None:
        size = (max(1, rl.get_render_width()), max(1, rl.get_render_height()))
        if self.rt is None or self.size != size:
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(*size)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            self.size = size

    def render(self, assets, t: float) -> None:
        """Offscreen pass; call from prepare_world(), before the board's own light is set up."""
        if self.bundle is None or self.fade <= 0.004:
            return
        from ..battle.backdrop_world import draw_cinematic_sky, draw_colossal_backdrop

        self._target()
        self._aim(t)
        mood = get_atmosphere(Env.SKY, Arena.IMPERIAL_PALACE)
        ride = self.santa if festive.active(Env.SKY) else None
        p = self.cam.position
        view = (p.x, p.y, p.z)
        tier = int(getattr(assets, "quality_tier", 2))
        hdr, assets.hdr_mode = assets.hdr_mode, False      # the menus are composed in display colours
        light = assets.light
        light.set_directional_sun(mood)
        progs = [assets.sky_clouds] + ([assets.arena_pbr] if ride is not None else [])
        for prog in progs:
            light.apply(prog)
            prog.set_vec("u_viewPos", view)
            prog.set_int("u_quality", tier)
            prog.set_int("u_hdrMode", 0)
            prog.set_vec("u_fogColor", mood.fog_color)
            prog.set_vec("u_fogSunColor", mood.fog_sun_color)
        if ride is not None:
            sh = assets.arena_pbr
            sh.set_vec("u_fogParams", (mood.fog_density, mood.fog_height_falloff, mood.fog_base_y, mood.fog_max_opacity))
            sh.set_float("u_time", t)
            for name in ("u_rainStrength", "u_snowStrength", "u_lightning", "u_flashIntensity"):
                sh.set_float(name, 0.0)
            for name in ("u_casterCount", "u_gelCount", "u_emitCount", "u_ptShadowCount"):
                sh.set_int(name, 0)
            # he flies against the moon: lift the shadow side so he reads as red and brown, not as a silhouette
            sh.set_vec("u_skyAmbient", tuple(1.5 * c + 0.30 for c in mood.sky_ambient))
            sh.set_vec("u_bounceColor", tuple(1.3 * c + 0.22 for c in mood.ground_bounce))
            pos, col = ride.light(t)
            sh.set_int("u_arenaLightCount", 1)
            sh.set_vec4_array("u_arenaLightPos", [pos], 14)
            sh.set_vec4_array("u_arenaLightCol", [col], 14)

        rl.begin_texture_mode(self.rt)
        rl.clear_background(rl.BLACK)
        rl.begin_mode_3d(self.cam)
        assets.capture_camera(view)
        light.bind()
        draw_colossal_backdrop(assets, self.bundle, mood, view, t)
        if ride is not None:
            ride.draw_opaque(assets, t)
        draw_cinematic_sky(assets, mood, t, in_3d=True)
        draw_water(assets, t, fade_center=(0.0, 0.0), fade=CLOUD_FADE)
        if ride is not None:
            ride.draw_glow(assets, self.cam, t)
        rl.end_mode_3d()
        rl.end_texture_mode()

        assets.hdr_mode = hdr
        for prog in progs:
            prog.set_int("u_hdrMode", 1 if hdr else 0)

    def draw(self, assets, t: float) -> None:
        """The picture, filling the current target; crossfades from the plain sky when it first arrives."""
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self.fade < 0.999:
            draw_void(assets, t)
        tex = self.rt.texture
        rl.rl_disable_depth_mask()
        rl.draw_texture_pro(tex, rl.Rectangle(0, 0, tex.width, -tex.height), rl.Rectangle(0, 0, w, h),
                            rl.Vector2(0, 0), 0.0, rl.Color(255, 255, 255, int(255 * self.fade)))
        rl.rl_draw_render_batch_active()
        rl.rl_enable_depth_mask()
