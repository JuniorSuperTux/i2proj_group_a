"""Frame pipeline pieces shared by the menu and board scenes:
orbit camera, dark void backdrop, animated water plane and the shadow/opaque/
transparent pass ordering."""

from __future__ import annotations

import math
from typing import Callable, Iterable, Protocol

import pyray as rl

from .. import config
from ..core.tween import damp
from . import layout
from .assets import RenderAssets
from .environment import spec as env_spec
from .gl import draw_fullscreen_quad


def v3(x, y, z):
    return rl.Vector3(x, y, z)


class OrbitCamera:
    def __init__(self, target=(layout.CENTER_X, -1.0, layout.CENTER_Z), yaw=0.0, pitch=1.05, dist=17.5, fovy=42.0) -> None:
        self.target = list(target)
        self.yaw = self.goal_yaw = yaw
        self.pitch = self.goal_pitch = pitch
        self.dist = self.goal_dist = dist
        self.fovy = fovy
        self.shake = 0.0
        self._t = 0.0
        self.cam = rl.Camera3D(v3(0, 10, 10), v3(*target), v3(0, 1, 0), fovy, rl.CAMERA_PERSPECTIVE)
        self.update(0.0)

    def set_goal(self, yaw=None, pitch=None, dist=None) -> None:
        if yaw is not None:
            # Choose the shortest way round.
            d = (yaw - self.yaw + math.pi) % (2 * math.pi) - math.pi
            self.goal_yaw = self.yaw + d
        if pitch is not None:
            self.goal_pitch = min(1.45, max(0.35, pitch))
        if dist is not None:
            self.goal_dist = min(26.0, max(8.0, dist))

    def orbit(self, dyaw: float, dpitch: float) -> None:
        self.goal_yaw += dyaw
        self.goal_pitch = min(1.45, max(0.35, self.goal_pitch + dpitch))

    def zoom(self, amount: float) -> None:
        self.goal_dist = min(26.0, max(8.0, self.goal_dist * (1.0 - amount * 0.08)))

    def add_shake(self, amount: float) -> None:
        self.shake = min(0.35, self.shake + amount)

    def update(self, dt: float) -> None:
        self._t += dt
        self.yaw = damp(self.yaw, self.goal_yaw, 7.0, dt)
        self.pitch = damp(self.pitch, self.goal_pitch, 7.0, dt)
        self.dist = damp(self.dist, self.goal_dist, 6.0, dt)
        self.shake = damp(self.shake, 0.0, 6.0, dt)
        cp = math.cos(self.pitch)
        tx, ty, tz = self.target
        sx = math.sin(self._t * 47.0) * self.shake * 0.25
        sy = math.sin(self._t * 61.0 + 1.0) * self.shake * 0.25
        self.cam.position = v3(tx + self.dist * cp * math.sin(self.yaw) + sx,
                               ty + self.dist * math.sin(self.pitch) + sy,
                               tz + self.dist * cp * math.cos(self.yaw))
        self.cam.target = v3(tx + sx * 0.5, ty + sy * 0.5, tz)
        self.cam.fovy = self.fovy

    @property
    def position(self):
        p = self.cam.position
        return (p.x, p.y, p.z)

    def ray_plane(self, mouse, plane_y: float):
        ray = rl.get_screen_to_world_ray(mouse, self.cam)
        dy = ray.direction.y
        if abs(dy) < 1e-5:
            return None
        t = (plane_y - ray.position.y) / dy
        if t < 0:
            return None
        return (ray.position.x + ray.direction.x * t, ray.position.z + ray.direction.z * t)


class Layer(Protocol):
    def draw_depth(self, assets: RenderAssets) -> None: ...
    def draw_opaque(self, assets: RenderAssets) -> None: ...
    def draw_transparent(self, assets: RenderAssets) -> None: ...


def draw_void(assets: RenderAssets, t: float) -> None:
    """Backdrop: dark void tinted per battlefield, or the bright sky for SKY."""
    w, h = rl.get_screen_width(), rl.get_screen_height()
    prog = assets.sky_bg if env_spec(assets.env).sky_backdrop else assets.void
    prog.set_float("u_time", t)
    prog.set_vec("u_resolution", (float(rl.get_render_width()), float(rl.get_render_height())))
    rl.rl_disable_depth_mask()
    rl.begin_shader_mode(prog.shader)
    draw_fullscreen_quad(w, h)
    rl.end_shader_mode()
    rl.rl_enable_depth_mask()


def draw_water(assets: RenderAssets, t: float, fade_center=(layout.CENTER_X, layout.CENTER_Z), fade=None) -> None:
    """The battlefield surface: sea, cloud deck or lava (CLAUDE.md 12.1)."""
    sp = env_spec(assets.env)
    w = assets.surface_prog[assets.env]
    w.set_float("u_time", t)
    w.set_vec("u_fadeCenter", fade_center)
    w.set_vec("u_fadeRange", fade or sp.fade)
    rl.begin_blend_mode(rl.BLEND_ALPHA)
    assets.water_mesh.draw(assets.surface_mat[assets.env], rl.matrix_translate(0.0, sp.surface_y, 0.0))
    rl.end_blend_mode()


def shadow_pass(assets: RenderAssets, layers: Iterable[Layer]) -> None:
    """Spotlight depth pass. Must run outside any other render target."""
    layers = list(layers)

    def depth():
        for l in layers:
            l.draw_depth(assets)

    assets.light.shadow_pass(depth)


def render_world(assets: RenderAssets, camera: OrbitCamera, t: float, layers: Iterable[Layer],
                 water_fade=None, extra_transparent: Callable[[], None] | None = None) -> None:
    """Void -> opaque -> water -> transparent overlays (call shadow_pass first)."""
    layers = list(layers)
    light = assets.light

    draw_void(assets, t)

    view_pos = camera.position
    assets.camera = camera.cam
    for prog in (assets.wood, assets.water, assets.sky_clouds, assets.lava):
        light.apply(prog)
        prog.set_vec("u_viewPos", view_pos)
    for prog in (assets.marker, assets.ring, assets.decal):
        prog.set_float("u_time", t)
    assets.droplet.set_vec("u_viewPos", view_pos)
    assets.droplet.set_vec("u_spotlightPos", light.pos)

    rl.begin_mode_3d(camera.cam)
    assets.capture_camera(view_pos)
    light.bind()
    for l in layers:
        l.draw_opaque(assets)
    if water_fade is None or water_fade[1] > 0.005:
        draw_water(assets, t, fade=water_fade)
    rl.rl_disable_depth_mask()
    for l in layers:
        l.draw_transparent(assets)
    if extra_transparent:
        extra_transparent()
    rl.rl_enable_depth_mask()
    rl.end_blend_mode()
    rl.end_mode_3d()
