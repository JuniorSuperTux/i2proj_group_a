"""GPU resources shared by every 3D scene: shaders, baked textures, meshes,
materials and the spotlight shadow-mapping rig (CLAUDE.md Sections 1.2, 1.3, 5, 9).

Everything is generated procedurally at start-up (wood grain, normal maps,
glyph inlays, board markings), so the game runs without binary art assets.
"""

from __future__ import annotations

import logging
import math
import os

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config
from ..game.pieces import GLYPHS, Kind, Side
from . import layout
from .environment import Env
from .environment import spec as env_spec
from .gl import (GpuMesh, MeshData, ShaderProgram, color_f, draw_fullscreen_quad, lathe, load_depth_target,
                 render_to_texture, unload_depth_target, unload_white_texture, wrap_mesh)

log = logging.getLogger("xianqi.render")

PT_SHADOW_SLOT = 6  # texture unit for single 2x2 local point-light shadow atlas (3D pass only)
SNOW_SLOT = 7      # texture unit for dynamic Sky board snow accumulation & piece trail map
SKY_SLOT = 9       # texture unit reserved for equirectangular 360 sky panorama
BLOOM_SLOT = 10    # texture unit reserved for HDR isotropic bloom (2D post pass only)
ANAM_SLOT = 11     # texture unit reserved for HDR horizontal anamorphic flare
RT_HALF_SLOT = 12  # texture unit reserved for the half-res ray-tracing buffer
DEPTH_SLOT = 13    # texture unit reserved for the post-process scene depth texture
SHADOW_SLOT = 14   # texture unit reserved for the spotlight depth map

GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_ONE = 1
GL_FUNC_ADD = 0x8006

# Wood palettes: (light, dark, fleck, seed, ring frequency)
WOODS = {
    "rosewood": ((0.66, 0.26, 0.15), (0.30, 0.08, 0.05), (0.98, 0.72, 0.32), 1.3, 16.0),
    "ebony": ((0.24, 0.18, 0.14), (0.05, 0.035, 0.03), (0.42, 0.36, 0.30), 4.1, 22.0),
    "plateau_red": ((0.56, 0.25, 0.15), (0.24, 0.085, 0.055), (0.90, 0.62, 0.30), 2.7, 9.0),
    "plateau_black": ((0.27, 0.20, 0.15), (0.07, 0.05, 0.04), (0.50, 0.40, 0.28), 7.7, 11.0),
}

INLAY_GOLD = (226, 172, 86)
GLYPH_GOLD = (255, 204, 110)
GLYPH_CYAN = (150, 232, 255)
NEON = {0: (235, 12, 42), 1: (0, 229, 255)}      # (30) Dragon glyph neon: crimson / cyan team gel


def _blend_separate():
    """Straight-alpha compositing into transparent render targets."""
    C.rlSetBlendFactorsSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA,
                                GL_FUNC_ADD, GL_FUNC_ADD)
    rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)


def _v3(x, y, z):
    return rl.Vector3(x, y, z)


def _pil_to_texture(pil_img, mipmaps: bool = True):
    """Upload a PIL RGBA image into a clamped, mipmapped Raylib Texture2D."""
    rgba = pil_img.convert("RGBA")
    w, h = rgba.size
    raw = rgba.tobytes()
    buf = ffi.new("unsigned char[]", raw)
    img = rl.Image(ffi.cast("void *", buf), w, h, 1, rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8)
    tex = rl.load_texture_from_image(img)
    if mipmaps:
        rl.gen_texture_mipmaps(tex)
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_TRILINEAR)
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_ANISOTROPIC_16X)
    else:
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_BILINEAR)
    rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
    return tex


# ---------------------------------------------------------------------------
# Spotlight & shadow map (Section 1.2)
# ---------------------------------------------------------------------------
class Spotlight:
    def __init__(self, cx: float, cz: float, map_size: int | None = None) -> None:
        self.map_size = int(map_size or config.SHADOW_MAP_SIZE)
        self.target = load_depth_target(self.map_size)
        self.cos_inner = math.cos(math.radians(config.SPOT_INNER_DEG))
        self.cos_outer = math.cos(math.radians(config.SPOT_OUTER_DEG))
        self.color = color_f(config.SUN_LIGHT)
        self.bounce = color_f(config.AQUA_BOUNCE)
        self.is_directional = False
        self.sun_dir = (0.5, 0.4, -0.7)
        self.sky_ambient = (0.12, 0.16, 0.24)
        self.rim_color = (1.0, 0.85, 0.65)
        self.rim_strength = 0.0
        self.sun_intensity = 1.0
        self.set_center(cx, cz)

    def set_shadow_size(self, size: int) -> None:
        size = max(256, int(size))
        if size == self.map_size and self.target is not None:
            return
        if self.target is not None:
            unload_depth_target(self.target)
        self.map_size = size
        self.target = load_depth_target(size)

    def set_center(self, cx: float, cz: float, height: float = config.SPOT_HEIGHT) -> None:
        self.is_directional = False
        self.color = color_f(config.SUN_LIGHT)
        self.sky_ambient = (0.10, 0.10, 0.14)
        self.rim_strength = 0.0
        self.sun_intensity = 1.0
        self.pos = (cx, height, cz)
        self.dir = (0.0, -1.0, 0.0)
        self.sun_dir = (0.0, 1.0, 0.0)
        self.view = rl.matrix_look_at(_v3(*self.pos), _v3(cx, 0.0, cz), _v3(0.0, 0.0, -1.0))
        fov = math.radians(config.SPOT_OUTER_DEG * 2.0 + 4.0)
        self.proj = rl.matrix_perspective(fov, 1.0, 4.0, height + 16.0)
        self.light_vp = rl.matrix_multiply(self.view, self.proj)

    def set_directional_sun(self, mood, cx: float = 0.0, cz: float = 0.0, ortho_half: float = 28.0) -> None:
        """Configure low-angle directional key sunlight + orthographic shadow frustum for cinematic combat."""
        self.is_directional = True
        sx, sy, sz = mood.sun_dir
        self.sun_dir = (sx, sy, sz)
        self.dir = (-sx, -sy, -sz)
        dist = 52.0
        self.pos = (cx + sx * dist, sy * dist, cz + sz * dist)
        self.color = mood.sun_color
        self.bounce = mood.ground_bounce
        self.sky_ambient = mood.sky_ambient
        self.rim_color = mood.rim_color
        self.rim_strength = mood.rim_strength
        self.sun_intensity = mood.sun_intensity
        up = (0.0, 1.0, 0.0) if abs(sy) < 0.95 else (0.0, 0.0, -1.0)
        self.view = rl.matrix_look_at(_v3(*self.pos), _v3(cx, 1.0, cz), _v3(*up))
        self.proj = rl.matrix_ortho(-ortho_half, ortho_half, -ortho_half, ortho_half, 4.0, 115.0)
        self.light_vp = rl.matrix_multiply(self.view, self.proj)

    def shadow_pass(self, draw_fn) -> None:
        rl.begin_texture_mode(self.target[0])
        rl.clear_background(rl.WHITE)
        rl.rl_set_matrix_projection(self.proj)
        rl.rl_set_matrix_modelview(self.view)
        rl.rl_enable_depth_test()
        rl.rl_set_cull_face(rl.RL_CULL_FACE_FRONT)
        draw_fn()
        rl.rl_draw_render_batch_active()
        rl.rl_set_cull_face(rl.RL_CULL_FACE_BACK)
        rl.end_texture_mode()

    def bind(self) -> None:
        rl.rl_active_texture_slot(SHADOW_SLOT)
        rl.rl_enable_texture(self.target.depth.id)
        rl.rl_active_texture_slot(0)

    def apply(self, prog: ShaderProgram) -> None:
        prog.set_vec("u_spotlightPos", self.pos)
        prog.set_vec("u_spotlightDir", self.dir)
        prog.set_float("u_cosInner", self.cos_inner)
        prog.set_float("u_cosOuter", self.cos_outer)
        prog.set_vec("u_lightColor", self.color)
        prog.set_vec("u_bounceColor", self.bounce)
        prog.set_mat("u_lightVP", self.light_vp)
        prog.set_int("u_isDirectional", 1 if self.is_directional else 0)
        prog.set_vec("u_sunDir", self.sun_dir)
        prog.set_vec("u_skyAmbient", self.sky_ambient)
        prog.set_vec("u_rimColor", self.rim_color)
        prog.set_float("u_rimStrength", self.rim_strength)
        prog.set_float("u_sunIntensity", self.sun_intensity)

    def unload(self) -> None:
        unload_depth_target(self.target)


class PointShadowRig:
    """Single 2x2 depth shadow atlas (1024x1024 = 4x 512x512) for primary arena braziers, cauldrons & sconces.

    Static arena geometry (pillars, barricades, monoliths, terrain ridges) is baked once per arena
    and cached until the arena or obstacle count changes, dropping per-frame point-shadow depth cost
    to 0.0 ms while moving fighters cast 60 FPS real-time analytic capsule shadows across all lights.
    """

    MAX_LIGHTS = 4
    ATLAS_SIZE = 1024

    def __init__(self, atlas_size: int | None = None) -> None:
        self.atlas_size = int(self.ATLAS_SIZE if atlas_size is None else atlas_size)
        self.target = load_depth_target(self.atlas_size) if self.atlas_size > 0 else None
        self.views = [rl.matrix_identity() for _ in range(self.MAX_LIGHTS)]
        self.projs = [rl.matrix_identity() for _ in range(self.MAX_LIGHTS)]
        self.vps = [rl.matrix_identity() for _ in range(self.MAX_LIGHTS)]
        self.count = 0
        self._config_key = None
        self._baked_key = None

    def set_atlas_size(self, size: int) -> None:
        size = max(0, int(size))
        if size == self.atlas_size and (size == 0 or self.target is not None):
            return
        if self.target is not None:
            unload_depth_target(self.target)
            self.target = None
        self.atlas_size = size
        if size > 0:
            self.target = load_depth_target(size)
        self.invalidate()

    def configure(self, light_pos_list) -> None:
        """Orient up to 4 wide-angle downward-inward shadow frustums from the primary arena lights."""
        if self.atlas_size <= 0 or self.target is None:
            self.count = 0
            return
        n = min(self.MAX_LIGHTS, len(light_pos_list))
        self.count = n
        key = (n, self.atlas_size, tuple((round(p[0], 2), round(p[1], 2), round(p[2], 2), round(p[3], 1)) for p in light_pos_list[:n]))
        if key == self._config_key:
            return
        self._config_key = key
        fov = math.radians(130.0)
        for i in range(n):
            x, y, z, rad = light_pos_list[i]
            # Aim downward and inward toward the arena floor & central combat zone
            tx, ty, tz = x * 0.28, max(-1.2, y - 3.6), z * 0.28
            dx, dy, dz = tx - x, ty - y, tz - z
            d = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
            up = (0.0, 1.0, 0.0) if abs(dy / d) < 0.94 else (0.0, 0.0, -1.0)
            v = rl.matrix_look_at(_v3(x, y, z), _v3(tx, ty, tz), _v3(*up))
            p = rl.matrix_perspective(fov, 1.0, 0.85, max(float(rad), 12.0))
            self.views[i] = v
            self.projs[i] = p
            self.vps[i] = rl.matrix_multiply(v, p)

    def invalidate(self) -> None:
        self._baked_key = None

    def needs_bake(self, scene_key) -> bool:
        return self.atlas_size > 0 and self.target is not None and self.count > 0 and (scene_key, self._config_key) != self._baked_key

    def shadow_pass(self, draw_fn, scene_key=None) -> None:
        """Render scene depth into the 2x2 atlas (cached when scene_key + light layout are unchanged)."""
        if self.count <= 0 or self.target is None or self.atlas_size <= 0:
            return
        full_key = (scene_key, self._config_key)
        if scene_key is not None and full_key == self._baked_key:
            return
        half = self.atlas_size // 2
        rl.begin_texture_mode(self.target[0])
        rl.rl_viewport(0, 0, self.atlas_size, self.atlas_size)
        rl.clear_background(rl.WHITE)
        rl.rl_enable_depth_test()
        rl.rl_set_cull_face(rl.RL_CULL_FACE_FRONT)
        for i in range(self.count):
            qx = (i & 1) * half
            qy = (i >> 1) * half
            rl.rl_viewport(qx, qy, half, half)
            rl.rl_set_matrix_projection(self.projs[i])
            rl.rl_set_matrix_modelview(self.views[i])
            draw_fn()
            rl.rl_draw_render_batch_active()
        rl.rl_viewport(0, 0, self.atlas_size, self.atlas_size)
        rl.rl_set_cull_face(rl.RL_CULL_FACE_BACK)
        rl.end_texture_mode()
        self._baked_key = full_key

    def bind(self) -> None:
        if self.count <= 0 or self.target is None:
            return
        rl.rl_active_texture_slot(PT_SHADOW_SLOT)
        rl.rl_enable_texture(self.target.depth.id)
        rl.rl_active_texture_slot(0)

    def apply(self, prog: ShaderProgram) -> None:
        active = self.count if (self.target is not None and self.atlas_size > 0) else 0
        prog.set_int("u_ptShadowCount", active)
        for i in range(active):
            prog.set_mat(f"u_ptShadowVP[{i}]", self.vps[i])

    def unload(self) -> None:
        if self.target is not None:
            unload_depth_target(self.target)
            self.target = None


# ---------------------------------------------------------------------------
# Mesh builders
# ---------------------------------------------------------------------------
def build_piece_mesh() -> GpuMesh:
    """Subdivided radial disc (N >= 64) with rounded bevels R = 0.08 (Section 1.3)."""
    R, H, b, N = config.PIECE_RADIUS, config.PIECE_HEIGHT, config.PIECE_BEVEL, config.PIECE_SEGMENTS
    steps = 8
    body = [(0.0, 0.0, 0.0, -1.0), (R - b, 0.0, 0.0, -1.0)]
    for i in range(1, steps + 1):
        a = -math.pi / 2 + (math.pi / 2) * i / steps
        body.append((R - b + b * math.cos(a), b + b * math.sin(a), math.cos(a), math.sin(a)))
    body.append((R, H - b, 1.0, 0.0))
    cap = []
    for i in range(0, steps + 1):
        a = (math.pi / 2) * i / steps
        cap.append((R - b + b * math.cos(a), H - b + b * math.sin(a), math.cos(a), math.sin(a)))
    for f in (0.75, 0.5, 0.25, 0.0):
        cap.append(((R - b) * f, H, 0.0, 1.0))
    d = MeshData()
    lathe(d, body, N, "wrap", R, uv_v_scale=2.0)
    lathe(d, cap, N, "disc", R)
    return d.upload()


def _profile_normals(pts):
    """Lathe profile with smooth outward normals from (r, y) points."""
    out = []
    n = len(pts)
    for i, (r, y) in enumerate(pts):
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        tr, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tr, ty) or 1.0
        out.append((r, y, ty / L, -tr / L))
    return out


def _sphere(d: MeshData, c, rad: float, seg: int = 12) -> None:
    rows = []
    for i in range(seg // 2 + 1):
        v = math.pi * i / (seg // 2)
        ring = []
        for j in range(seg + 1):
            u = 2 * math.pi * j / seg
            n = (math.sin(v) * math.cos(u), math.cos(v), math.sin(v) * math.sin(u))
            ring.append(d.vertex((c[0] + n[0] * rad, c[1] + n[1] * rad, c[2] + n[2] * rad), n, (j / seg, i / seg)))
        rows.append(ring)
    for i in range(len(rows) - 1):
        for j in range(seg):
            d.tri(rows[i][j], rows[i + 1][j], rows[i + 1][j + 1])
            d.tri(rows[i][j], rows[i + 1][j + 1], rows[i][j + 1])


def build_box(d: MeshData, x0, x1, z0, z1, y0, y1, bevel: float, uv_rect=None) -> None:
    """Box with a chamfered top rim. Top-face UVs map `uv_rect` (x0,x1,z0,z1) to 0..1."""
    ux0, ux1, uz0, uz1 = uv_rect or (x0, x1, z0, z1)

    def tuv(x, z):
        return ((x - ux0) / (ux1 - ux0), (z - uz0) / (uz1 - uz0))

    b = bevel
    yt, ys = y1, y1 - b
    # top
    corners = [(x0 + b, yt, z0 + b), (x1 - b, yt, z0 + b), (x1 - b, yt, z1 - b), (x0 + b, yt, z1 - b)]
    d.face(corners, (0, 1, 0), [tuv(p[0], p[2]) for p in corners])
    s = math.sqrt(0.5)
    # chamfers (+x, -x, +z, -z)
    d.face([(x1 - b, yt, z0 + b), (x1, ys, z0), (x1, ys, z1), (x1 - b, yt, z1 - b)], (s, s, 0),
           [(0, 0), (0, 0.02), (1, 0.02), (1, 0)])
    d.face([(x0 + b, yt, z0 + b), (x0 + b, yt, z1 - b), (x0, ys, z1), (x0, ys, z0)], (-s, s, 0),
           [(0, 0), (1, 0), (1, 0.02), (0, 0.02)])
    d.face([(x0 + b, yt, z1 - b), (x1 - b, yt, z1 - b), (x1, ys, z1), (x0, ys, z1)], (0, s, s),
           [(0, 0), (1, 0), (1, 0.02), (0, 0.02)])
    d.face([(x0 + b, yt, z0 + b), (x0, ys, z0), (x1, ys, z0), (x1 - b, yt, z0 + b)], (0, s, -s),
           [(0, 0), (0, 0.02), (1, 0.02), (1, 0)])
    # sides
    w, dd, hh = (x1 - x0) * 0.25, (z1 - z0) * 0.25, (ys - y0) * 0.5
    d.face([(x1, ys, z0), (x1, y0, z0), (x1, y0, z1), (x1, ys, z1)], (1, 0, 0), [(0, 0), (0, hh), (dd, hh), (dd, 0)])
    d.face([(x0, ys, z0), (x0, ys, z1), (x0, y0, z1), (x0, y0, z0)], (-1, 0, 0), [(0, 0), (dd, 0), (dd, hh), (0, hh)])
    d.face([(x0, ys, z1), (x1, ys, z1), (x1, y0, z1), (x0, y0, z1)], (0, 0, 1), [(0, 0), (w, 0), (w, hh), (0, hh)])
    d.face([(x0, ys, z0), (x0, y0, z0), (x1, y0, z0), (x1, ys, z0)], (0, 0, -1), [(0, 0), (0, hh), (w, hh), (w, 0)])
    # bottom
    d.face([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0, -1, 0), [(0, 0), (1, 0), (1, 1), (0, 1)])


def build_plateau(rect) -> GpuMesh:
    x0, x1, z0, z1 = rect
    d = MeshData()
    build_box(d, x0, x1, z0, z1, -config.PLATEAU_THICKNESS, 0.0, config.PLATEAU_BEVEL)
    return d.upload()


def build_quad(x0=-0.5, x1=0.5, z0=-0.5, z1=0.5, y=0.0) -> GpuMesh:
    d = MeshData()
    d.face([(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], (0, 1, 0), [(0, 0), (1, 0), (1, 1), (0, 1)])
    return d.upload()


def build_unit_box() -> GpuMesh:
    d = MeshData()
    build_box(d, -0.5, 0.5, -0.5, 0.5, -0.5, 0.5, 0.0)
    return d.upload()


def build_sky_beam_mesh(r_bot: float = 0.54, r_top: float = 2.15, height: float = 190.0, segs: int = 24) -> GpuMesh:
    """Open tapered cylinder from y=0 to y=height for volumetric sky-piercing pillar light beams."""
    d = MeshData()
    rings = (0.0, 0.02, 0.12, 0.40, 0.78, 1.0)
    rows = []
    slope = (r_top - r_bot) / max(height, 1e-4)
    ny = -slope / math.hypot(1.0, slope)
    nr = 1.0 / math.hypot(1.0, slope)
    for frac in rings:
        y = frac * height
        r = r_bot + (r_top - r_bot) * frac
        ring = []
        for j in range(segs + 1):
            a = 2.0 * math.pi * j / segs
            ca, sa = math.cos(a), math.sin(a)
            ring.append(d.vertex((r * ca, y, r * sa), (nr * ca, ny, nr * sa), (j / segs, frac)))
        rows.append(ring)
    for i in range(len(rows) - 1):
        r0, r1 = rows[i], rows[i + 1]
        for j in range(segs):
            d.tri(r0[j], r1[j], r1[j + 1])
            d.tri(r0[j], r1[j + 1], r0[j + 1])
    return d.upload()


def build_water_grid(cx: float, cz: float, size: float = 52.0, res: int = 100) -> GpuMesh:
    d = MeshData()
    half = size / 2
    ids = []
    for j in range(res + 1):
        row = []
        for i in range(res + 1):
            x = cx - half + size * i / res
            z = cz - half + size * j / res
            row.append(d.vertex((x, 0.0, z), (0, 1, 0), (x / 36.0, z / 36.0)))
        ids.append(row)
    for j in range(res):
        for i in range(res):
            d.quad(ids[j][i], ids[j][i + 1], ids[j + 1][i + 1], ids[j + 1][i])
    return d.upload()


# ---------------------------------------------------------------------------
# Asset bank
# ---------------------------------------------------------------------------
def _draw_puff(w, h):
    """Soft round cloud/smoke puff sprite."""
    _blend_separate()
    c = rl.Vector2(w / 2, h / 2)
    for i in range(24, 0, -1):
        a = int(255 * (1 - i / 24) ** 1.6 * 0.5)
        rl.draw_circle_v(c, w * 0.5 * i / 24, rl.Color(255, 255, 255, a))
    rl.end_blend_mode()


class RenderAssets:
    """Built incrementally: `steps()` yields (label, fn) pairs that the boot
    screen runs under a per-frame time budget (CLAUDE.md 11.5)."""

    def __init__(self, fonts, deferred: bool = False) -> None:
        self.fonts = fonts
        self._textures = []
        self._meshes: list[GpuMesh] = []
        self._programs: list[ShaderProgram] = []
        self._arena_bundles: dict[tuple[str, str], dict] = {}
        self._arena_textures: dict[str, object] = {}
        self._showcase_slab = None
        self.ready = False
        self.env = Env.SEA
        self.piece_style = "text"
        self.ray_tracing = True
        self.hdr_mode = False
        self.quality_tier = 2
        self.quality_preset = None
        self.camera = None   # the camera of the frame being drawn (for billboards)
        self.cam_vp = rl.matrix_identity()
        self.cam_inv_vp = rl.matrix_identity()
        self.cam_view_pos = (0.0, 5.0, 5.0)
        self.gradient = self._prog(None, "ui_gradient.fs")
        self.void = self._prog(None, "dark_void.fs")
        self.void_nebula = self._prog(None, "dark_void_nebula.fs")
        sp = env_spec(self.env)
        for prog in (self.void, self.void_nebula):
            prog.set_vec("u_glow", sp.void_glow)
            prog.set_vec("u_base", sp.void_base)
        self._void_rt = None
        self._void_rt_size = (0, 0)
        self._void_cache_t = -1e9
        self._void_cache_env = None
        if not deferred:
            for _label, fn in self.steps():
                fn()

    def _prog(self, vs, fs) -> ShaderProgram:
        p = ShaderProgram(vs, fs)
        self._programs.append(p)
        return p

    def steps(self):
        """Ordered build steps; each is small enough to run inside one frame."""
        out = []

        def shaders_wood():
            self.wood = self._prog("lit.vs", "wood_pbr.fs")
            self.wood.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "u_albedoMap")
            self.wood.bind_map(rl.SHADER_LOC_MAP_METALNESS, "u_overlayMap")
            self.wood.bind_map(rl.SHADER_LOC_MAP_NORMAL, "u_normalMap")
            self.wood.set_int("u_shadowMap", SHADOW_SLOT)
            self.wood.set_int("u_snowMap", SNOW_SLOT)
            self.wood.set_vec("u_uvScale", (1.0, 1.0))
            self.wood.set_vec("u_uvOffset", (0.0, 0.0))
            self.wood.set_vec("u_tintColor", (1.0, 1.0, 1.0))
            self.wood.set_float("u_alpha", 1.0)
            self.wood.set_float("u_neon", 0.0)
            self.wood.set_float("u_causticStrength", 0.0)
            self.wood.set_float("u_boardRimStrength", 0.0)
            self.wood.set_float("u_boardFocusStrength", 0.0)
            self.wood.set_int("u_hdrMode", 0)
            self.depth = self._prog("depth.vs", "depth.fs")
            self.depth.set_float("u_shadowAlpha", 1.0)

        def shaders_water():
            self.water = self._prog("water.vs", "river_water.fs")
            self.water.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "u_waterNormal")
            self.water.set_int("u_shadowMap", SHADOW_SLOT)
            self.arena_water = self._prog("lit.vs", "arena_water.fs")
            self.arena_water.set_int("u_shadowMap", SHADOW_SLOT)
            self.arena_water.set_int("u_waveCount", 0)
            self.sky_clouds = self._prog("water.vs", "sky_clouds.fs")
            self.sky_clouds.set_int("u_shadowMap", SHADOW_SLOT)
            self.lava = self._prog("water.vs", "lava.fs")
            self.lava.set_int("u_shadowMap", SHADOW_SLOT)
            self.sky_bg = self._prog(None, "sky_bg.fs")
            self.droplet = self._prog("lit.vs", "droplet.fs")
            self.ripple = self._prog(None, "ripple.fs")

        def shaders_fx():
            self.marker = self._prog(None, "marker.fs")
            self.ring = self._prog(None, "target_ring.fs")
            self.decal = self._prog(None, "decal.fs")
            self.fxaa = self._prog(None, "fxaa.fs")
            self.aero_panel = self._prog(None, "aero_panel.fs")
            from ..ui.widgets import set_aero_panel_shader
            set_aero_panel_shader(self.aero_panel)
            self.raytrace = self._prog(None, "raytrace.fs")
            self.raytrace.set_int("u_rtHalfTex", RT_HALF_SLOT)
            self.raytrace.set_int("u_depthTex", DEPTH_SLOT)
            # Cinematic combat pipeline shaders
            self.arena_pbr = self._prog("lit.vs", "arena_pbr.fs")
            self.arena_pbr.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "texture0")
            self.arena_pbr.bind_map(rl.SHADER_LOC_MAP_METALNESS, "texture1")
            self.arena_pbr.bind_map(rl.SHADER_LOC_MAP_NORMAL, "texture2")
            self.arena_pbr.bind_map(rl.SHADER_LOC_MAP_EMISSION, "u_emissiveMap")
            self.arena_pbr.set_int("u_shadowMap", SHADOW_SLOT)
            self.arena_pbr.set_int("u_ptShadowAtlas", PT_SHADOW_SLOT)
            self.backdrop_sh = self._prog("lit.vs", "backdrop.fs")
            self.backdrop_sh.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "texture0")
            self.flame_sh = self._prog("flame.vs", "flame.fs")
            self.lava_pit = self._prog("lava_pit.vs", "lava_pit.fs")
            self.glow_trans = self._prog("lit.vs", "glow_trans.fs")
            self.barrier_build = self._prog("lit.vs", "barrier_build.fs")
            self.clock_metal = self._prog("lit.vs", "clock_metal.fs")
            self.clock_metal.set_int("u_shadowMap", SHADOW_SLOT)
            self.clock_display = self._prog("lit.vs", "clock_display.fs")
            self.clock_lava_dial = self._prog("lit.vs", "clock_lava_dial.fs")
            self.clock_lava_dial.set_int("u_shadowMap", SHADOW_SLOT)
            self.light_beam = self._prog("lit.vs", "light_beam.fs")
            self.board_ray = self._prog("lit.vs", "board_ray.fs")
            self.rain_streak = self._prog("rain_streak.vs", "rain_streak.fs")
            self.rain_splash = self._prog("rain_splash.vs", "rain_splash.fs")
            self.snow_flake = self._prog("snow_flake.vs", "snow_flake.fs")
            self.mist_transition = self._prog(None, "mist_transition.fs")
            self.burning_wood = self._prog("lit.vs", "burning_wood.fs")
            self.cinematic_sky = self._prog("cinematic_sky.vs", "cinematic_sky.fs")
            self.cinematic_sky.set_int("u_skyTex", SKY_SLOT)
            self.bloom_extract = self._prog(None, "bloom_extract.fs")
            self.bloom_extract.set_int("u_depthTex", DEPTH_SLOT)
            self.bloom_blur = self._prog(None, "bloom_blur.fs")
            self.cinematic_post = self._prog(None, "cinematic_post.fs")
            self.cinematic_post.set_int("u_bloomTex", BLOOM_SLOT)
            self.cinematic_post.set_int("u_anamorphicTex", ANAM_SLOT)
            self.cinematic_post.set_int("u_rtHalfTex", RT_HALF_SLOT)
            self.cinematic_post.set_int("u_depthTex", DEPTH_SLOT)
            self.sky_panos: dict[str, object] = {}
            self._backdrop_bundles: dict[str, dict] = {}

        out += [("Compiling wood PBR + shadow shaders", shaders_wood),
                ("Compiling sea, sky, lava, droplet & ripple shaders", shaders_water),
                ("Compiling markers, void, title & FXAA shaders", shaders_fx)]

        self.wood_tex = {}
        self.wood_nrm = {}
        bake_holder = {}

        def bake_open():
            bake_holder["wood"] = ShaderProgram(None, "bake_wood.fs")

        out.append(("Compiling texture bakers", bake_open))
        for key, (light, dark, fleck, seed, freq) in WOODS.items():
            def bake(key=key, light=light, dark=dark, fleck=fleck, seed=seed, freq=freq):
                b = bake_holder["wood"]
                self.wood_tex[key] = self._bake(b, 1024, light=light, dark=dark, fleck=fleck, seed=seed, freq=freq, mode=0)
                self.wood_nrm[key] = self._bake(b, 1024, light=light, dark=dark, fleck=fleck, seed=seed, freq=freq, mode=1)
            out.append((f"Baking {key.replace('_', ' ')} grain", bake))

        def bake_water():
            bake_holder["wood"].unload()
            wbake = ShaderProgram(None, "bake_water_normal.fs")
            self.water_nrm = self._bake(wbake, 512)
            wbake.unload()

        def glyphs():
            self.blank = self._keep(render_to_texture(4, 4, lambda w, h: None, mipmaps=False))
            self.glyph_tex = {(k, s): self._keep(self._glyph_overlay(k, s)) for k in Kind for s in Side}

        def icons():
            from .piece_icons import build_piece_icon_image, build_ui_icon_image
            self.icon_tex = {
                (k, s): self._keep(_pil_to_texture(build_piece_icon_image(k, s, 512)))
                for k in Kind for s in Side
            }
            self.ui_icon_tex = {
                k: self._keep(_pil_to_texture(build_ui_icon_image(k, 128), mipmaps=True))
                for k in Kind
            }

        def markings():
            self.red_markings = self._keep(self._board_markings(layout.RED_PLATEAU, range(0, 5)))
            self.black_markings = self._keep(self._board_markings(layout.BLACK_PLATEAU, range(5, 10)))
            self.river_text = self._keep(self._river_calligraphy())

        def meshes():
            from .board_clock import ClockMeshes
            from .rain import build_board_splash_mesh, build_rain_volume_mesh
            from .snow import build_snow_volume_mesh

            self.piece_mesh = self._mesh(build_piece_mesh())
            self.red_plateau = self._mesh(build_plateau(layout.RED_PLATEAU))
            self.black_plateau = self._mesh(build_plateau(layout.BLACK_PLATEAU))
            self.quad = self._mesh(build_quad())
            self.box = self._mesh(build_unit_box())
            self.clock_meshes = ClockMeshes()
            self.sky_beam_mesh = self._mesh(build_sky_beam_mesh())
            self.board_ray_mesh = self._mesh(build_sky_beam_mesh(r_bot=0.08, r_top=1.0, height=1.0, segs=24))
            self.rain_near_mesh = self._mesh(build_rain_volume_mesh(2800, seed=101))
            self.rain_mid_mesh = self._mesh(build_rain_volume_mesh(3400, seed=202))
            self.board_splash_mesh = self._mesh(build_board_splash_mesh(340, seed=404))
            self.snow_near_mesh = self._mesh(build_snow_volume_mesh(1800, seed=601))
            self.snow_mid_mesh = self._mesh(build_snow_volume_mesh(2600, seed=702))
            self.sphere = self._mesh(wrap_mesh(rl.gen_mesh_sphere(1.0, 10, 14)))
            self.water_mesh = self._mesh(build_water_grid(layout.CENTER_X, layout.CENTER_Z, size=116.0, res=136))
            self.puff_tex = self._keep(render_to_texture(128, 128, _draw_puff))
            self.river_quad = self._mesh(build_quad(-0.6, 8.6, layout.RIVER_Z0 + 0.05, layout.RIVER_Z1 - 0.05,
                                                    config.WATER_LEVEL + 0.10))

        def materials():
            self.piece_mat_text = {}
            self.piece_mat_icon = {}
            for (k, s), tex in self.glyph_tex.items():
                wood = "rosewood" if s is Side.RED else "ebony"
                self.piece_mat_text[(k, s)] = self._material(self.wood, self.wood_tex[wood], tex, self.wood_nrm[wood])
            for (k, s), tex in self.icon_tex.items():
                wood = "rosewood" if s is Side.RED else "ebony"
                self.piece_mat_icon[(k, s)] = self._material(self.wood, self.wood_tex[wood], tex, self.wood_nrm[wood])
            self.piece_mat = self.piece_mat_icon if self.piece_style == "icon" else self.piece_mat_text
            self.debris_mat = {
                Side.RED: self._material(self.wood, self.wood_tex["rosewood"], self.blank, self.wood_nrm["rosewood"]),
                Side.BLACK: self._material(self.wood, self.wood_tex["ebony"], self.blank, self.wood_nrm["ebony"]),
            }
            self.plateau_mat = {
                Side.RED: self._material(self.wood, self.wood_tex["plateau_red"], self.red_markings, self.wood_nrm["plateau_red"]),
                Side.BLACK: self._material(self.wood, self.wood_tex["plateau_black"], self.black_markings, self.wood_nrm["plateau_black"]),
            }
            self.water_mat = self._material(self.water, self.water_nrm)
            self.surface_mat = {Env.SEA: self.water_mat, Env.SKY: self._material(self.sky_clouds),
                                Env.LAVA: self._material(self.lava)}
            self.surface_prog = {Env.SEA: self.water, Env.SKY: self.sky_clouds, Env.LAVA: self.lava}
            self.marker_mat = self._material(self.marker)
            self.ring_mat = self._material(self.ring)
            self.decal_mat = self._material(self.decal, self.river_text)
            self.depth_mat = self._material(self.depth)
            self.droplet_mat = self._material(self.droplet)
            self.ripple_mat = self._material(self.ripple)
            self.sky_beam_mat = self._material(self.light_beam)
            self.board_ray_mat = self._material(self.board_ray)
            self.rain_streak_mat = self._material(self.rain_streak)
            self.rain_splash_mat = self._material(self.rain_splash)
            self.snow_flake_mat = self._material(self.snow_flake)
            self.clock_metal_mat = self._material(self.clock_metal)
            self.clock_display_mat = self._material(self.clock_display)
            self.clock_lava_dial_mat = self._material(self.clock_lava_dial)
            self.clock_glow_mat = self._material(self.glow_trans)
            self.clock_glow_mat.maps[rl.MATERIAL_MAP_ALBEDO].color = rl.Color(255, 224, 152, 220)
            for prog in (self.wood, self.water, self.arena_water, self.arena_pbr, self.clock_metal, self.clock_display):
                prog.set_float("u_rainStrength", 0.0)
            for prog in (self.arena_pbr, self.wood):
                prog.set_float("u_snowStrength", 0.0)
            # Bind a valid 2D texture to SNOW_SLOT so macOS AppleMetalOpenGLRenderer never sees
            # an unbound sampler on wood_pbr.fs when SKY snow is inactive.
            C.rlActiveTextureSlot(SNOW_SLOT)
            C.rlEnableTexture(self.blank.id)
            C.rlActiveTextureSlot(0)
            for prog in (self.arena_pbr, self.clock_metal, self.clock_display):
                prog.set_float("u_lightning", 0.0)
            qp = getattr(self, "quality_preset", None)
            self.light = Spotlight(layout.CENTER_X, layout.CENTER_Z, map_size=qp.shadow_size if qp else None)
            self.pt_shadows = PointShadowRig(atlas_size=qp.pt_shadow_size if qp else None)
            self.ready = True
            self.set_env(self.env)
            self.set_calm_rects([])
            self.set_sdf_scene()
            self.set_ray_tracing(self.ray_tracing)
            self.set_hdr_mode(self.hdr_mode)
            if qp is not None:
                self.apply_quality_preset(qp)
            else:
                self._sync_quality_uniforms()

        out += [("Baking tileable sea normals", bake_water),
                ("Engraving piece glyphs", glyphs),
                ("Engraving piece icons", icons),
                ("Inlaying board lines & river calligraphy", markings),
                ("Building meshes (64-segment discs, plateaus, sea grid)", meshes),
                ("Linking materials & spotlight shadow map", materials)]
        return out

    @staticmethod
    def prepare_sky_pano_cpu(key: str):
        """Decode a 360 sky panorama image on a CPU worker thread (no GL calls)."""
        sky_dir = os.path.join(config.ASSET_DIR, "textures", "skies")
        for ext in (".jpg", ".png"):
            p = os.path.join(sky_dir, f"sky_{key}{ext}")
            if os.path.exists(p):
                try:
                    with open(p, "rb") as fh:
                        raw = fh.read()
                except OSError:
                    break
                if not raw:
                    break
                buf = ffi.from_buffer("unsigned char[]", raw)
                img = C.LoadImageFromMemory(ext.encode("ascii"), buf, len(raw))
                if img.width > 0 and img.height > 0:
                    return img
                C.UnloadImage(img)
                break
        return None

    def upload_sky_pano(self, key: str, img):
        """Upload a CPU-decoded sky panorama Image to VRAM on the main thread."""
        if key in self.sky_panos:
            if img is not None:
                C.UnloadImage(img)
            return self.sky_panos[key]
        if img is None:
            self.sky_panos[key] = None
            return None
        tex = C.LoadTextureFromImage(img)
        C.UnloadImage(img)
        if tex.id > 0:
            rl.set_texture_filter(tex, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_REPEAT)
            self.sky_panos[key] = self._keep(tex)
            return tex
        self.sky_panos[key] = None
        return None

    def get_sky_pano(self, key: str):
        """Lazily load & cache a 360 sky panorama texture on first combat use."""
        if key in self.sky_panos:
            return self.sky_panos[key]
        preloader = getattr(self, "_preloader", None)
        if preloader is not None and hasattr(preloader, "pop_sky_pano_cpu"):
            found, img = preloader.pop_sky_pano_cpu(key)
            if found:
                return self.upload_sky_pano(key, img)
        img = self.prepare_sky_pano_cpu(key)
        return self.upload_sky_pano(key, img)

    # -- battlefield ------------------------------------------------------------------
    def mesh_for(self, kind: Kind):
        """Board mesh for a piece kind: every piece, the Dragon included, is a disc (30)."""
        return self.piece_mesh

    def set_piece_style(self, style: str) -> None:
        """Switch board & floating pieces between 'text' (Chinese characters) and 'icon' (custom emblems)."""
        self.piece_style = "icon" if str(style).lower() == "icon" else "text"
        if self.ready and hasattr(self, "piece_mat_icon"):
            self.piece_mat = self.piece_mat_icon if self.piece_style == "icon" else self.piece_mat_text

    def draw_piece(self, kind: Kind, side: Side, transform) -> None:
        """Draw a board piece with the wood shader; the Dragon's glyph/icon glows neon (30)."""
        neon = kind is Kind.QUEEN
        if neon:
            self.wood.set_float("u_neon", 0.85 + 0.12 * math.sin(rl.get_time() * 2.6))   # (34) softer glow, still neon
        mats = self.piece_mat_icon if self.piece_style == "icon" else self.piece_mat_text
        self.piece_mesh.draw(mats[(kind, side)], transform)
        if neon:
            self.wood.set_float("u_neon", 0.0)

    def set_env(self, env: Env) -> None:
        """Switch the battlefield the plateaus float over (CLAUDE.md 12.1)."""
        self.env = env
        if not self.ready:
            return
        sp = env_spec(env)
        self.light.bounce = color_f(sp.bounce)
        for e, prog in self.surface_prog.items():
            s2 = env_spec(e)
            prog.set_float("u_waveScale", s2.wave_scale)
            prog.set_float("u_waveSpeed", s2.wave_speed)
        self.void.set_vec("u_glow", sp.void_glow)
        self.void.set_vec("u_base", sp.void_base)
        if getattr(self, "void_nebula", None) is not None:
            self.void_nebula.set_vec("u_glow", sp.void_glow)
            self.void_nebula.set_vec("u_base", sp.void_base)
        self._void_cache_env = None

    def set_calm_rects(self, rects, margin: float = 1.4) -> None:
        """World rects (x0, x1, z0, z1) where the battlefield surface stays flat so
        waves never poke through the wood (CLAUDE.md 15.2). Max 3."""
        rects = list(rects)[:3]
        for prog in self.surface_prog.values():
            for i, r in enumerate(rects):
                prog.set_vec(f"u_calmRect[{i}]", r)
            prog.set_int("u_calmCount", len(rects))
            prog.set_float("u_calmMargin", margin)

    def board_calm_rects(self):
        return [layout.RED_PLATEAU, layout.BLACK_PLATEAU]

    def set_sdf_scene(self, discs=(), boxes=(), spheres=(), flash=None, emitters=(), gels=()) -> None:
        """Upload analytic SDF primitives (pieces, arena boxes, glowing emitters, gel capsules)
        for ray-marched glossy reflections, soft shadows and ambient occlusion."""
        discs = list(discs)[:32]
        boxes = list(boxes)[:12]
        emitters = list(emitters)[:32]
        gels = list(gels)[:2]
        for prog in (self.wood, self.water):
            prog.set_int("u_discCount", len(discs))
            if discs:
                prog.set_vec4_array("u_discs", discs, 32)
        self.wood.set_int("u_boxCount", len(boxes))
        if boxes:
            self.wood.set_vec4_array("u_boxMin", [b[0] for b in boxes], 12)
            self.wood.set_vec4_array("u_boxMax", [b[1] for b in boxes], 12)
        for prog in (self.wood, self.water, self.arena_water):
            prog.set_int("u_emitCount", len(emitters))
            if emitters:
                prog.set_vec4_array("u_emitPos", [e[0] for e in emitters], 32)
                prog.set_vec4_array("u_emitCol", [e[1] for e in emitters], 32)
        arena_progs = [self.wood]
        if getattr(self, "arena_pbr", None) is not None and self.arena_pbr.valid:
            arena_progs.append(self.arena_pbr)
            self.arena_pbr.set_int("u_emitCount", min(len(emitters), 16))
            if emitters:
                self.arena_pbr.set_vec4_array("u_emitPos", [e[0] for e in emitters[:16]], 16)
                self.arena_pbr.set_vec4_array("u_emitCol", [e[1] for e in emitters[:16]], 16)
        for prog in arena_progs:
            prog.set_int("u_gelCount", len(gels))
            for i, (g_base, g_top, g_col) in enumerate(gels):
                prog.set_vec(f"u_gelBase[{i}]", g_base)
                prog.set_vec(f"u_gelTop[{i}]", g_top)
                prog.set_vec(f"u_gelColor[{i}]", g_col)
            if flash is not None:
                prog.set_vec("u_flashPos", flash.pos)
                prog.set_vec("u_flashColor", flash.color)
                prog.set_float("u_flashIntensity", flash.intensity)
            else:
                prog.set_float("u_flashIntensity", 0.0)

    def _sync_quality_uniforms(self) -> None:
        tier = int(getattr(self, "quality_tier", 2))
        for prog in (
            getattr(self, "wood", None),
            getattr(self, "water", None),
            getattr(self, "arena_water", None),
            getattr(self, "sky_clouds", None),
            getattr(self, "lava", None),
            getattr(self, "arena_pbr", None),
            getattr(self, "lava_pit", None),
            getattr(self, "flame_sh", None),
            getattr(self, "burning_wood", None),
            getattr(self, "cinematic_sky", None),
            getattr(self, "bloom_extract", None),
            getattr(self, "cinematic_post", None),
            getattr(self, "raytrace", None),
            getattr(self, "mist_transition", None),
            getattr(self, "void", None),
            getattr(self, "void_nebula", None),
            getattr(self, "clock_metal", None),
            getattr(self, "clock_display", None),
            getattr(self, "clock_lava_dial", None),
            getattr(self, "snow_flake", None),
            getattr(self, "aero_panel", None),
        ):
            if prog is not None and prog.valid:
                prog.set_int("u_quality", tier)

    def apply_quality_preset(self, preset) -> None:
        self.quality_preset = preset
        self.quality_tier = preset.tier
        if not self.ready:
            return
        if hasattr(self, "light") and self.light is not None:
            self.light.set_shadow_size(preset.shadow_size)
        if hasattr(self, "pt_shadows") and self.pt_shadows is not None:
            self.pt_shadows.set_atlas_size(preset.pt_shadow_size)
        self._sync_quality_uniforms()
        self._void_cache_env = None

    def set_hdr_mode(self, enabled: bool) -> None:
        self.hdr_mode = bool(enabled)
        if not self.ready:
            return
        flag = 1 if self.hdr_mode else 0
        for prog in (
            self.wood,
            self.water,
            self.arena_water,
            self.sky_clouds,
            self.lava,
            self.arena_pbr,
            self.backdrop_sh,
            self.flame_sh,
            self.lava_pit,
            self.glow_trans,
            getattr(self, "barrier_build", None),
            self.light_beam,
            self.board_ray,
            self.burning_wood,
            self.cinematic_sky,
            self.bloom_extract,
            self.cinematic_post,
            self.clock_metal,
            self.clock_display,
            self.clock_lava_dial,
            getattr(self, "snow_flake", None),
            getattr(self, "aero_panel", None),
        ):
            if prog is not None and prog.valid:
                prog.set_int("u_hdrMode", flag)

    def set_ray_tracing(self, enabled: bool) -> None:
        self.ray_tracing = bool(enabled)
        if not self.ready:
            return
        flag = 1 if self.ray_tracing else 0
        for prog in (self.wood, self.water, self.arena_water, self.sky_clouds, self.lava,
                     self.clock_metal, self.clock_display, self.clock_lava_dial,
                     getattr(self, "aero_panel", None)):
            if prog is not None and prog.valid:
                prog.set_int("u_rayTracing", flag)
        if getattr(self, "arena_pbr", None) is not None and self.arena_pbr.valid:
            self.arena_pbr.set_int("u_rayTracing", flag)

    def capture_camera(self, view_pos) -> None:
        """Capture the active 3D camera's view-projection and inverse matrices for screen-space ray tracing."""
        view = rl.rl_get_matrix_modelview()
        proj = rl.rl_get_matrix_projection()
        self.cam_vp = rl.matrix_multiply(view, proj)
        self.cam_inv_vp = rl.matrix_invert(self.cam_vp)
        self.cam_view_pos = tuple(view_pos)

    @property
    def surface_y(self) -> float:
        return env_spec(self.env).surface_y

    # -- helpers -----------------------------------------------------------------
    def _keep(self, tex):
        self._textures.append(tex)
        return tex

    def _mesh(self, m: GpuMesh) -> GpuMesh:
        self._meshes.append(m)
        return m

    def _material(self, prog: ShaderProgram, albedo=None, overlay=None, normal=None):
        m = rl.load_material_default()
        m.shader = prog.shader
        if albedo is not None:
            m.maps[rl.MATERIAL_MAP_ALBEDO].texture = albedo
        if overlay is not None:
            m.maps[rl.MATERIAL_MAP_METALNESS].texture = overlay
        if normal is not None:
            m.maps[rl.MATERIAL_MAP_NORMAL].texture = normal
        return m

    def _bake(self, prog: ShaderProgram, size: int, light=(1, 1, 1), dark=(0, 0, 0), fleck=(1, 1, 1), seed=0.0, freq=10.0, mode=0):
        prog.set_vec("u_light", light)
        prog.set_vec("u_dark", dark)
        prog.set_vec("u_fleck", fleck)
        prog.set_float("u_seed", seed)
        prog.set_float("u_ringFreq", freq)
        prog.set_int("u_mode", mode)

        def draw(w, h):
            rl.begin_shader_mode(prog.shader)
            draw_fullscreen_quad(w, h)
            rl.end_shader_mode()

        tex = render_to_texture(size, size, draw, mipmaps=True, flip=False, clear=(0, 0, 0, 255))
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_REPEAT)
        return self._keep(tex)

    def _glyph_overlay(self, kind: Kind, side: Side):
        glyph = GLYPHS[kind][int(side)]
        font = self.fonts.glyph
        col = GLYPH_GOLD if side is Side.RED else GLYPH_CYAN
        shadow = (40, 8, 4) if side is Side.RED else (0, 0, 0)

        def draw(w, h):
            _blend_separate()
            c = rl.Vector2(w / 2, h / 2)
            rl.draw_ring(c, w * 0.385, w * 0.405, 0, 360, 128, rl.Color(*col, 255))
            rl.draw_ring(c, w * 0.345, w * 0.355, 0, 360, 128, rl.Color(*col, 200))
            size = w * 0.74                      # bigger glyph, still inside the inner ring (21.3)
            m = rl.measure_text_ex(font, glyph, size, 0)
            pos = rl.Vector2(c.x - m.x / 2, c.y - m.y / 2 - size * 0.02)
            if kind is Kind.QUEEN:
                # (30, 34) Dragon: a neon tube glyph in the team colour. A thin, faint halo and a
                # dark outline under the strokes keep the dense character readable; the shader
                # lights it (u_neon).
                neon = NEON[int(side)]
                for rad, a in ((w * 0.013, 16), (w * 0.007, 28)):
                    for i in range(12):
                        t = i * math.pi / 6
                        rl.draw_text_ex(font, glyph, rl.Vector2(pos.x + math.cos(t) * rad, pos.y + math.sin(t) * rad),
                                        size, 0, rl.Color(*neon, a))
                dark = tuple(int(v * 0.12) for v in neon)
                for i in range(8):
                    t = i * math.pi / 4
                    rl.draw_text_ex(font, glyph, rl.Vector2(pos.x + math.cos(t) * w * 0.0035, pos.y + math.sin(t) * w * 0.0035),
                                    size, 0, rl.Color(*dark, 210))
                rl.draw_text_ex(font, glyph, pos, size, 0, rl.Color(*neon, 255))
                rl.end_blend_mode()
                return
            rl.draw_text_ex(font, glyph, rl.Vector2(pos.x + w * 0.008, pos.y + w * 0.010), size, 0, rl.Color(*shadow, 230))
            rl.draw_text_ex(font, glyph, pos, size, 0, rl.Color(*col, 255))
            rl.end_blend_mode()

        tex = render_to_texture(512, 512, draw)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        return tex

    def _board_markings(self, rect, rows):
        x0, x1, z0, z1 = rect
        ppu = 128.0
        W, H = int((x1 - x0) * ppu), int((z1 - z0) * ppu)
        rows = list(rows)
        side = Side.RED if rows[0] == 0 else Side.BLACK

        def P(x, y):
            wx, wz = layout.world_xz(x, y)
            return rl.Vector2((wx - x0) * ppu, (wz - z0) * ppu)

        def PW(wx, wz):
            return rl.Vector2((wx - x0) * ppu, (wz - z0) * ppu)

        col = rl.Color(*INLAY_GOLD, 235)
        thin = 0.032 * ppu

        def draw(w, h):
            _blend_separate()
            for y in rows:
                rl.draw_line_ex(P(0, y), P(8, y), thin, col)
            for x in range(9):
                rl.draw_line_ex(P(x, rows[0]), P(x, rows[-1]), thin, col)
            py = (0, 2) if side is Side.RED else (7, 9)
            rl.draw_line_ex(P(3, py[0]), P(5, py[1]), thin, col)
            rl.draw_line_ex(P(5, py[0]), P(3, py[1]), thin, col)
            # position marks for cannons & soldiers
            marks = [(1, 2), (7, 2)] + [(x, 3) for x in (0, 2, 4, 6, 8)] if side is Side.RED else \
                    [(1, 7), (7, 7)] + [(x, 6) for x in (0, 2, 4, 6, 8)]
            g, L = 0.08, 0.20
            for (mx, my) in marks:
                wx, wz = layout.world_xz(mx, my)
                for sx in (-1, 1):
                    if not (0 <= mx + sx * 0.5 <= 8):
                        continue
                    for sz in (-1, 1):
                        a = PW(wx + sx * g, wz + sz * g)
                        rl.draw_line_ex(a, PW(wx + sx * (g + L), wz + sz * g), thin * 0.9, col)
                        rl.draw_line_ex(a, PW(wx + sx * g, wz + sz * (g + L)), thin * 0.9, col)
            # double border around this half
            za, zb = layout.world_xz(0, rows[0])[1], layout.world_xz(0, rows[-1])[1]
            zlo, zhi = min(za, zb), max(za, zb)
            for off, th in ((0.16, 0.05), (0.26, 0.022)):
                r = rl.Rectangle((-off - x0) * ppu, (zlo - off - z0) * ppu, (8 + 2 * off) * ppu, (zhi - zlo + 2 * off) * ppu)
                rl.draw_rectangle_lines_ex(r, th * ppu, col)
            rl.end_blend_mode()

        tex = render_to_texture(W, H, draw)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        return tex

    def _river_calligraphy(self):
        font = self.fonts.glyph
        W, H = 2048, 256

        def draw(w, h):
            _blend_separate()
            size = h * 0.78
            # 楚河 faces Red (0 deg upright); 漢界 faces Black (180 deg rotated around its own center)
            for label, cx, rot in (("楚  河", w * 0.27, 0.0), ("漢  界", w * 0.73, 180.0)):
                m = rl.measure_text_ex(font, label, size, 0)
                rl.draw_text_pro(
                    font, label, rl.Vector2(cx, h / 2), rl.Vector2(m.x / 2, m.y / 2), rot, size, 0, rl.WHITE
                )
            rl.end_blend_mode()

        tex = render_to_texture(W, H, draw)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        return tex

    def unload(self) -> None:
        from ..ui.widgets import set_aero_panel_shader
        set_aero_panel_shader(None)
        if getattr(self, "_lava_transition", None) is not None:
            self._lava_transition.unload()
            self._lava_transition = None
        if getattr(self, "_showcase_slab", None) is not None:
            self._showcase_slab.unload()
            self._showcase_slab = None
        if hasattr(self, "light"):
            self.light.unload()
        if hasattr(self, "pt_shadows"):
            self.pt_shadows.unload()
        for bundle in self._arena_bundles.values():
            m = bundle["model"]
            for idx, orig_sh in bundle.get("orig_shaders", ()):
                m.materials[idx].shader = orig_sh
            for i in range(m.materialCount):
                for mslot in (rl.MATERIAL_MAP_ALBEDO, rl.MATERIAL_MAP_METALNESS, rl.MATERIAL_MAP_NORMAL, rl.MATERIAL_MAP_EMISSION):
                    if m.materials[i].maps[mslot].texture.id > 1:
                        m.materials[i].maps[mslot].texture.id = 0
            C.UnloadModel(m)
        self._arena_bundles.clear()
        for bdl in getattr(self, "_backdrop_bundles", {}).values():
            for key in ("static", "rot"):
                bm = bdl.get(key)
                if bm is not None:
                    for idx, orig_sh in bm.get("orig_shaders", ()):
                        bm["model"].materials[idx].shader = orig_sh
                    C.UnloadModel(bm["model"])
        if hasattr(self, "_backdrop_bundles"):
            self._backdrop_bundles.clear()
        for part in getattr(self, "_arena_light_models", {}).values():
            if part is not None:
                for idx, orig_sh in part.get("orig_shaders", ()):
                    part["model"].materials[idx].shader = orig_sh
                C.UnloadModel(part["model"])
        if hasattr(self, "_arena_light_models"):
            self._arena_light_models.clear()
        for part in getattr(self, "_board_sanctuaries", {}).values():
            if part is not None:
                for idx, orig_sh in part.get("orig_shaders", ()):
                    part["model"].materials[idx].shader = orig_sh
                C.UnloadModel(part["model"])
        if hasattr(self, "_board_sanctuaries"):
            self._board_sanctuaries.clear()
        for tex in self._arena_textures.values():
            C.UnloadTexture(tex)
        self._arena_textures.clear()
        if getattr(self, "_barrier_holo_shared", None) is not None:
            bsh, btex = self._barrier_holo_shared
            bsh.unload()
            if btex is not None:
                rl.unload_texture(btex)
            self._barrier_holo_shared = None
        if getattr(self, "_back_emblem_shaders", None) is not None:
            for sh in self._back_emblem_shaders:
                if sh is not None:
                    sh.unload()
            self._back_emblem_shaders = None
        if getattr(self, "_void_rt", None) is not None:
            rl.unload_render_texture(self._void_rt)
            self._void_rt = None
        if getattr(self, "clock_meshes", None) is not None:
            self.clock_meshes.unload()
            self.clock_meshes = None
        for m in self._meshes:
            m.unload()
        for t in self._textures:
            rl.unload_texture(t)
        for p in self._programs:
            p.unload()
        unload_white_texture()
