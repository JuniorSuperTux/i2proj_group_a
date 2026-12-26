"""Frame pipeline pieces shared by the menu and board scenes:
orbit camera, dark void backdrop, animated water plane and the shadow/opaque/
transparent pass ordering."""

from __future__ import annotations

import math
from typing import Callable, Iterable, Protocol

import pyray as rl
from raylib import rl as C

from ..core.tween import damp
from . import festive, layout
from .assets import GL_FUNC_ADD, GL_ONE, RenderAssets
from .environment import spec as env_spec
from .gl import draw_fullscreen_quad


def v3(x, y, z):
    return rl.Vector3(x, y, z)


class OrbitCamera:
    def __init__(self, target=(layout.CENTER_X, -1.0, layout.CENTER_Z), yaw=0.0, pitch=1.05, dist=17.5, fovy=42.0) -> None:
        self.target = list(target)
        self.goal_target = list(target)
        self.yaw = self.goal_yaw = yaw
        self.pitch = self.goal_pitch = pitch
        self.dist = self.goal_dist = dist
        self.fovy = self.goal_fovy = float(fovy)
        self.shake = 0.0
        self._t = 0.0
        self.cam = rl.Camera3D(v3(0, 10, 10), v3(*target), v3(0, 1, 0), fovy, rl.CAMERA_PERSPECTIVE)
        self.update(0.0)

    def set_goal(self, yaw=None, pitch=None, dist=None, target=None, fovy=None) -> None:
        if yaw is not None:
            # Choose the shortest way round.
            d = (yaw - self.yaw + math.pi) % (2 * math.pi) - math.pi
            self.goal_yaw = self.yaw + d
        if pitch is not None:
            self.goal_pitch = min(1.45, max(0.35, pitch))
        if dist is not None:
            self.goal_dist = min(26.0, max(6.0, dist))
        if target is not None:
            self.goal_target = [float(target[0]), float(target[1]), float(target[2])]
        if fovy is not None:
            self.goal_fovy = float(fovy)

    def inherit_from(self, src_cam) -> None:
        """Snap smoothly to an exact Camera3D pose so scene handoffs have zero camera jump."""
        tx, ty, tz = float(src_cam.target.x), float(src_cam.target.y), float(src_cam.target.z)
        dx = float(src_cam.position.x) - tx
        dy = float(src_cam.position.y) - ty
        dz = float(src_cam.position.z) - tz
        dist = max(1.0, math.sqrt(dx * dx + dy * dy + dz * dz))
        pitch = math.asin(max(-0.985, min(0.985, dy / dist)))
        yaw = math.atan2(dx, dz)
        self.target = [tx, ty, tz]
        self.goal_target = [tx, ty, tz]
        self.yaw = self.goal_yaw = yaw
        self.pitch = self.goal_pitch = pitch
        self.dist = self.goal_dist = dist
        self.fovy = self.goal_fovy = float(src_cam.fovy)
        self.shake = 0.0
        self.update(0.0)

    def orbit(self, dyaw: float, dpitch: float) -> None:
        self.goal_yaw += dyaw
        self.goal_pitch = min(1.45, max(0.35, self.goal_pitch + dpitch))

    def zoom(self, amount: float) -> None:
        self.goal_dist = min(26.0, max(8.0, self.goal_dist * (1.0 - amount * 0.08)))

    def add_shake(self, amount: float) -> None:
        self.shake = min(0.35, self.shake + amount)

    def update(self, dt: float) -> None:
        self._t += dt
        self.yaw = damp(self.yaw, self.goal_yaw, 4.2, dt)
        self.pitch = damp(self.pitch, self.goal_pitch, 4.2, dt)
        self.dist = damp(self.dist, self.goal_dist, 3.6, dt)
        self.fovy = damp(self.fovy, self.goal_fovy, 3.6, dt)
        for i in range(3):
            self.target[i] = damp(self.target[i], self.goal_target[i], 3.6, dt)
        self.shake = damp(self.shake, 0.0, 6.0, dt)
        cp = math.cos(self.pitch)
        tx, ty, tz = self.target
        sx = math.sin(self._t * 47.0) * self.shake * 0.25
        sy = math.sin(self._t * 61.0 + 1.0) * self.shake * 0.25
        self.cam.position = v3(tx + self.dist * cp * math.sin(self.yaw) + sx,
                               ty + self.dist * math.sin(self.pitch) + sy,
                               tz + self.dist * cp * math.cos(self.yaw))
        self.cam.target = v3(tx + sx * 0.5, ty + sy * 0.5, tz)
        self.cam.up = v3(0, 1, 0)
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


def update_void_cache(assets: RenderAssets, t: float) -> None:
    """Render the slowly drifting nebula at quality-scaled resolution & cadence (must run on FBO 0)."""
    if env_spec(assets.env).sky_backdrop:
        return
    neb_prog = getattr(assets, "void_nebula", None)
    if neb_prog is None or not neb_prog.valid:
        return
    tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
    div = (5, 4, 3, 3)[tier]
    interval = (1.0 / 12.0, 1.0 / 18.0, 1.0 / 24.0, 1.0 / 24.0)[tier]
    rw = max(240, rl.get_screen_width() // div)
    rh = max(135, rl.get_screen_height() // div)
    rt = getattr(assets, "_void_rt", None)
    if rt is None or getattr(assets, "_void_rt_size", (0, 0)) != (rw, rh):
        if rt is not None:
            rl.unload_render_texture(rt)
        rt = rl.load_render_texture(rw, rh)
        rl.set_texture_filter(rt.texture, rl.TEXTURE_FILTER_BILINEAR)
        rl.set_texture_wrap(rt.texture, rl.TEXTURE_WRAP_CLAMP)
        assets._void_rt = rt
        assets._void_rt_size = (rw, rh)
        assets._void_cache_env = None
    if getattr(assets, "_void_cache_env", None) == assets.env and abs(t - getattr(assets, "_void_cache_t", -1e9)) < interval:
        return
    assets._void_cache_env = assets.env
    assets._void_cache_t = t
    neb_prog.set_float("u_time", t)
    neb_prog.set_vec("u_resolution", (float(rw), float(rh)))
    neb_prog.set_int("u_quality", tier)
    rl.begin_texture_mode(rt)
    rl.clear_background(rl.Color(0, 0, 0, 0))
    C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
    rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
    rl.begin_shader_mode(neb_prog.shader)
    draw_fullscreen_quad(rw, rh)
    rl.end_shader_mode()
    rl.end_blend_mode()
    rl.end_texture_mode()


def draw_void(assets: RenderAssets, t: float, size: tuple[int, int] | None = None) -> None:
    """Backdrop: dark void tinted per battlefield, or the bright sky for SKY."""
    if size is not None:
        w, h = int(size[0]), int(size[1])
        res_w, res_h = float(w), float(h)
    else:
        w, h = rl.get_screen_width(), rl.get_screen_height()
        res_w, res_h = float(rl.get_render_width()), float(rl.get_render_height())
    if env_spec(assets.env).sky_backdrop:
        prog = assets.sky_bg
        prog.set_float("u_christmas", 1.0 if festive.active(assets.env) else 0.0)
        prog.set_float("u_time", t)
        prog.set_vec("u_resolution", (res_w, res_h))
        rl.rl_disable_depth_mask()
        rl.begin_shader_mode(prog.shader)
        draw_fullscreen_quad(w, h)
        rl.end_shader_mode()
        rl.rl_enable_depth_mask()
        return

    prog = assets.void
    prog.set_float("u_time", t)
    prog.set_vec("u_resolution", (res_w, res_h))
    prog.set_int("u_quality", int(getattr(assets, "quality_tier", 2)))
    rt = getattr(assets, "_void_rt", None)
    rl.rl_disable_depth_mask()
    if rt is not None:
        prog.set_int("u_useNebulaTex", 1)
        rl.begin_shader_mode(prog.shader)
        rl.draw_texture_pro(
            rt.texture,
            rl.Rectangle(0, 0, float(rt.texture.width), -float(rt.texture.height)),
            rl.Rectangle(0, 0, float(w), float(h)),
            rl.Vector2(0, 0),
            0.0,
            rl.WHITE,
        )
        rl.end_shader_mode()
    else:
        prog.set_int("u_useNebulaTex", 0)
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
                 water_fade=None, extra_transparent: Callable[[], None] | None = None,
                 bg_dim: float = 0.0, backdrop: Callable[[], None] | None = None) -> None:
    """Void -> opaque -> water -> transparent overlays (call shadow_pass first).
    When `bg_dim > 0`, dims only the void/water background before drawing `layers` so
    foreground board & pieces remain crisp and bright.
    `backdrop` draws a finished 2D picture in place of the void."""
    layers = list(layers)
    light = assets.light

    if backdrop is not None:
        backdrop()
    else:
        draw_void(assets, t)

    view_pos = camera.position
    assets.camera = camera.cam
    tier = int(getattr(assets, "quality_tier", 2))
    surf_prog = assets.surface_prog[assets.env]
    for prog in (assets.wood, surf_prog):
        light.apply(prog)
        prog.set_vec("u_viewPos", view_pos)
        prog.set_int("u_quality", tier)
    for prog in (assets.marker, assets.ring, assets.decal):
        prog.set_float("u_time", t)
    assets.droplet.set_vec("u_viewPos", view_pos)
    assets.droplet.set_vec("u_spotlightPos", light.pos)

    any_fading = any(getattr(l, "alpha", 1.0) < 0.995 for l in layers)
    if bg_dim > 0.005 or any_fading:
        if water_fade is None or water_fade[1] > 0.005:
            rl.begin_mode_3d(camera.cam)
            light.bind()
            # Keep depth writes ON for water so submerged undersides of floating plateaus stay
            # properly occluded beneath the waves while above-water wood draws cleanly on top.
            draw_water(assets, t, fade=water_fade)
            rl.end_mode_3d()
        if bg_dim > 0.005:
            rl.draw_rectangle(0, 0, rl.get_screen_width(), rl.get_screen_height(),
                              rl.Color(3, 3, 5, int(255 * min(1.0, bg_dim))))
        rl.begin_mode_3d(camera.cam)
        assets.capture_camera(view_pos)
        light.bind()
        for l in layers:
            l.draw_opaque(assets)
        rl.rl_disable_depth_mask()
        for l in layers:
            l.draw_transparent(assets)
        if extra_transparent:
            extra_transparent()
        rl.rl_enable_depth_mask()
        rl.end_mode_3d()
        return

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
    rl.end_mode_3d()
