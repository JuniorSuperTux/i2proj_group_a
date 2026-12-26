"""Thin helpers over pyray/rlgl: shader programs, CPU-built meshes, offscreen targets."""

from __future__ import annotations

import logging
import math
import os
from array import array
from typing import Optional, Sequence

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config

log = logging.getLogger("xianqi.render")

_UNI_FLOAT = rl.SHADER_UNIFORM_FLOAT
_UNI_VEC2 = rl.SHADER_UNIFORM_VEC2
_UNI_VEC3 = rl.SHADER_UNIFORM_VEC3
_UNI_VEC4 = rl.SHADER_UNIFORM_VEC4
_UNI_INT = rl.SHADER_UNIFORM_INT


# ---------------------------------------------------------------------------
# Shaders
# ---------------------------------------------------------------------------
class ShaderProgram:
    """Wraps a raylib Shader with cached uniform locations and typed setters."""

    def __init__(self, vs: Optional[str], fs: Optional[str]) -> None:
        vs_path = os.path.join(config.SHADER_DIR, vs) if vs else None
        fs_path = os.path.join(config.SHADER_DIR, fs) if fs else None
        self.name = fs or vs or "default"
        vs_src = ffi.NULL
        fs_src = ffi.NULL
        read_ok = True
        try:
            if vs_path:
                with open(vs_path, "r", encoding="utf-8") as fh:
                    vs_src = fh.read().encode("utf-8")
            if fs_path:
                with open(fs_path, "r", encoding="utf-8") as fh:
                    fs_src = fh.read().encode("utf-8")
        except OSError as exc:
            log.error("shader %s could not be read (%s); falling back to default", self.name, exc)
            read_ok = False
        self.shader = C.LoadShaderFromMemory(vs_src, fs_src) if read_ok else C.LoadShaderFromMemory(ffi.NULL, ffi.NULL)
        self.valid = rl.is_shader_valid(self.shader) and self.shader.id != rl.rl_get_shader_id_default()
        if not self.valid:
            log.error("shader %s failed to compile; falling back to default", self.name)
        self._locs: dict[str, int] = {}
        self._vals: dict[int, object] = {}
        self._buf_f = ffi.new("float[4]")
        self._buf_fv = ffi.new("float[128]")  # up to 32 vec4 elements
        self._buf_i = ffi.new("int[1]")

    @property
    def id(self) -> int:
        return self.shader.id

    def loc(self, name: str) -> int:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            self._locs[name] = l
        return l

    def bind_map(self, shader_loc_index: int, uniform: str) -> None:
        """Point one of raylib's material-map slots at a custom sampler name."""
        self.shader.locs[shader_loc_index] = self.loc(uniform)

    def set_float(self, name: str, v: float) -> None:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            self._locs[name] = l
        if l >= 0:
            v_f = float(v)
            if self._vals.get(l) == v_f:
                return
            self._vals[l] = v_f
            self._buf_f[0] = v_f
            C.SetShaderValue(self.shader, l, self._buf_f, _UNI_FLOAT)

    def set_vec(self, name: str, v: Sequence[float]) -> None:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            self._locs[name] = l
        if l < 0:
            return
        vt = v if type(v) is tuple else tuple(v)
        if self._vals.get(l) == vt:
            return
        self._vals[l] = vt
        n = len(vt)
        buf = self._buf_f
        buf[0] = vt[0]
        buf[1] = vt[1]
        if n == 2:
            C.SetShaderValue(self.shader, l, buf, _UNI_VEC2)
        elif n == 3:
            buf[2] = vt[2]
            C.SetShaderValue(self.shader, l, buf, _UNI_VEC3)
        else:
            buf[2] = vt[2]
            buf[3] = vt[3]
            C.SetShaderValue(self.shader, l, buf, _UNI_VEC4)

    def set_vec4_array(self, name: str, values: Sequence[Sequence[float]], max_count: int = 32) -> None:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            if l < 0:
                l = rl.get_shader_location(self.shader, f"{name}[0]")
            self._locs[name] = l
        if l < 0:
            return
        n = len(values)
        if n > max_count:
            n = max_count
        if n > 32:
            n = 32
        if n <= 0:
            return
        buf = self._buf_fv
        base = 0
        for i in range(n):
            v = values[i]
            buf[base] = v[0]
            buf[base + 1] = v[1]
            buf[base + 2] = v[2]
            buf[base + 3] = v[3]
            base += 4
        C.SetShaderValueV(self.shader, l, buf, _UNI_VEC4, n)

    def set_int(self, name: str, v: int) -> None:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            self._locs[name] = l
        if l >= 0:
            v_i = int(v)
            if self._vals.get(l) == v_i:
                return
            self._vals[l] = v_i
            self._buf_i[0] = v_i
            C.SetShaderValue(self.shader, l, self._buf_i, _UNI_INT)

    def set_mat(self, name: str, m) -> None:
        l = self._locs.get(name)
        if l is None:
            l = rl.get_shader_location(self.shader, name)
            self._locs[name] = l
        if l >= 0:
            C.SetShaderValueMatrix(self.shader, l, m)

    def unload(self) -> None:
        self._vals.clear()
        if self.valid:
            rl.unload_shader(self.shader)
            self.valid = False


def color_f(c, scale: float = 1.0) -> tuple[float, float, float]:
    return (c[0] / 255.0 * scale, c[1] / 255.0 * scale, c[2] / 255.0 * scale)


# ---------------------------------------------------------------------------
# Meshes
# ---------------------------------------------------------------------------
class MeshData:
    """Accumulates triangles on the CPU, then uploads a raylib Mesh."""

    def __init__(self) -> None:
        self.pos: list[float] = []
        self.nrm: list[float] = []
        self.uv: list[float] = []
        self.idx: list[int] = []

    @property
    def count(self) -> int:
        return len(self.pos) // 3

    def vertex(self, p, n, uv) -> int:
        self.pos.extend(p)
        self.nrm.extend(n)
        self.uv.extend(uv)
        return self.count - 1

    def tri(self, a: int, b: int, c: int) -> None:
        """Adds a triangle, flipping winding so the face points along its normals (CCW front)."""
        P, N = self.pos, self.nrm
        ax, ay, az = P[3 * a:3 * a + 3]
        bx, by, bz = P[3 * b:3 * b + 3]
        cx, cy, cz = P[3 * c:3 * c + 3]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        fx, fy, fz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nx = N[3 * a] + N[3 * b] + N[3 * c]
        ny = N[3 * a + 1] + N[3 * b + 1] + N[3 * c + 1]
        nz = N[3 * a + 2] + N[3 * b + 2] + N[3 * c + 2]
        if fx * nx + fy * ny + fz * nz < 0:
            b, c = c, b
        self.idx.extend((a, b, c))

    def quad(self, a: int, b: int, c: int, d: int) -> None:
        self.tri(a, b, c)
        self.tri(a, c, d)

    def face(self, corners, normal, uvs) -> None:
        ids = [self.vertex(p, normal, uv) for p, uv in zip(corners, uvs)]
        self.quad(*ids)

    def upload(self) -> "GpuMesh":
        return GpuMesh(self)


class GpuMesh:
    def __init__(self, data: MeshData) -> None:
        if data.count >= 65535:
            raise ValueError("mesh too large for 16-bit indices")
        self._ptr = ffi.new("Mesh *")
        m = self._ptr
        m.vertexCount = data.count
        m.triangleCount = len(data.idx) // 3
        m.vertices = self._alloc("float", array("f", data.pos))
        m.normals = self._alloc("float", array("f", data.nrm))
        m.texcoords = self._alloc("float", array("f", data.uv))
        m.indices = self._alloc("unsigned short", array("H", data.idx))
        C.UploadMesh(m, False)

    @staticmethod
    def _alloc(ctype: str, arr: array):
        nbytes = arr.itemsize * len(arr)
        ptr = ffi.cast(f"{ctype} *", C.MemAlloc(nbytes))
        ffi.memmove(ptr, arr.tobytes(), nbytes)
        return ptr

    @property
    def mesh(self):
        return self._ptr[0]

    def draw(self, material, transform) -> None:
        C.DrawMesh(self._ptr[0], material, transform)

    def unload(self) -> None:
        if self._ptr is not None:
            rl.unload_mesh(self._ptr[0])
            self._ptr = None


def wrap_mesh(mesh) -> "GpuMesh":
    """Adopt a raylib-generated Mesh (e.g. GenMeshPlane) into a GpuMesh-like holder."""
    g = GpuMesh.__new__(GpuMesh)
    g._ptr = ffi.new("Mesh *", mesh)
    return g


def lathe(data: MeshData, profile, segments: int, uv_mode: str, radius_ref: float, uv_v_scale: float = 1.0) -> None:
    """Revolve a profile [(r, y, nr, ny), ...] around the Y axis.

    uv_mode "disc" maps (x, z) onto a unit disc (used for piece caps so the
    glyph overlay lands on top); "wrap" wraps u around and v along the profile.
    """
    rows = []
    for (r, y, nr, ny) in profile:
        ring = []
        for j in range(segments + 1):
            a = 2.0 * math.pi * j / segments
            ca, sa = math.cos(a), math.sin(a)
            p = (r * ca, y, r * sa)
            n = (nr * ca, ny, nr * sa)
            if uv_mode == "disc":
                uv = (0.5 + 0.5 * r * ca / radius_ref, 0.5 + 0.5 * r * sa / radius_ref)
            else:
                uv = (j / segments * 3.0, y * uv_v_scale)
            ring.append(data.vertex(p, n, uv))
        rows.append(ring)
    for i in range(len(rows) - 1):
        r0, r1 = rows[i], rows[i + 1]
        for j in range(segments):
            data.tri(r0[j], r1[j], r1[j + 1])
            data.tri(r0[j], r1[j + 1], r0[j + 1])


# ---------------------------------------------------------------------------
# Offscreen targets
# ---------------------------------------------------------------------------
def load_depth_target(size: int):
    """Depth-only framebuffer for the spotlight shadow map (no colour attachment)."""
    target = ffi.new("RenderTexture2D *")
    fbo = C.rlLoadFramebuffer()
    target.id = fbo
    target.texture.width = size
    target.texture.height = size
    if fbo > 0:
        C.rlEnableFramebuffer(fbo)
        depth_id = C.rlLoadTextureDepth(size, size, False)
        target.depth.id = depth_id
        target.depth.width = size
        target.depth.height = size
        target.depth.format = 19  # PIXELFORMAT_COMPRESSED_PVRT_RGBA ~ depth placeholder (as raylib example)
        target.depth.mipmaps = 1
        C.rlFramebufferAttach(fbo, depth_id, rl.RL_ATTACHMENT_DEPTH, rl.RL_ATTACHMENT_TEXTURE2D, 0)
        if not C.rlFramebufferComplete(fbo):
            log.error("shadow framebuffer incomplete")
        C.rlDisableFramebuffer()
    return target


def unload_depth_target(target) -> None:
    if target is None:
        return
    if target.id > 0:
        C.rlUnloadFramebuffer(target.id)
        target.id = 0
    if target.depth.id > 0:
        C.rlUnloadTexture(target.depth.id)
        target.depth.id = 0


def load_post_target(w: int, h: int, hdr: bool = False):
    """Colour + sampleable depth texture framebuffer for post-processing & screen-space ray tracing.
    When `hdr=True`, allocates a 16-bit floating-point RGBA target (with automatic 8-bit fallback)."""
    fmt = rl.PIXELFORMAT_UNCOMPRESSED_R16G16B16A16 if hdr else rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
    target = ffi.new("RenderTexture2D *")
    fbo = C.rlLoadFramebuffer()
    target.id = fbo
    target.texture.width = w
    target.texture.height = h
    if fbo > 0:
        C.rlEnableFramebuffer(fbo)
        col_id = C.rlLoadTexture(ffi.NULL, w, h, fmt, 1)
        target.texture.id = col_id
        target.texture.width = w
        target.texture.height = h
        target.texture.format = fmt
        target.texture.mipmaps = 1
        depth_id = C.rlLoadTextureDepth(w, h, False)
        target.depth.id = depth_id
        target.depth.width = w
        target.depth.height = h
        target.depth.format = 19
        target.depth.mipmaps = 1
        C.rlFramebufferAttach(fbo, col_id, rl.RL_ATTACHMENT_COLOR_CHANNEL0, rl.RL_ATTACHMENT_TEXTURE2D, 0)
        C.rlFramebufferAttach(fbo, depth_id, rl.RL_ATTACHMENT_DEPTH, rl.RL_ATTACHMENT_TEXTURE2D, 0)
        if not C.rlFramebufferComplete(fbo):
            C.rlDisableFramebuffer()
            if hdr:
                log.warning("HDR post framebuffer incomplete; falling back to RGBA8")
                unload_post_target(target)
                return load_post_target(w, h, hdr=False)
            log.error("post framebuffer incomplete")
        else:
            C.rlDisableFramebuffer()
        rl.set_texture_filter(target.texture, rl.TEXTURE_FILTER_BILINEAR)
        rl.set_texture_wrap(target.texture, rl.TEXTURE_WRAP_CLAMP)
    return target


def load_hdr_color_target(w: int, h: int, hdr: bool = True):
    """Color-only framebuffer for bloom & composite passes (16-bit float when hdr=True, else RGBA8)."""
    w, h = max(1, int(w)), max(1, int(h))
    target = ffi.new("RenderTexture2D *")
    fbo = C.rlLoadFramebuffer()
    target.id = fbo
    target.texture.width = w
    target.texture.height = h
    if fbo > 0:
        C.rlEnableFramebuffer(fbo)
        fmt = rl.PIXELFORMAT_UNCOMPRESSED_R16G16B16A16 if hdr else rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
        col_id = C.rlLoadTexture(ffi.NULL, w, h, fmt, 1)
        target.texture.id = col_id
        target.texture.width = w
        target.texture.height = h
        target.texture.format = fmt
        target.texture.mipmaps = 1
        C.rlFramebufferAttach(fbo, col_id, rl.RL_ATTACHMENT_COLOR_CHANNEL0, rl.RL_ATTACHMENT_TEXTURE2D, 0)
        if not C.rlFramebufferComplete(fbo) and hdr:
            C.rlUnloadTexture(col_id)
            fmt = rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
            col_id = C.rlLoadTexture(ffi.NULL, w, h, fmt, 1)
            target.texture.id = col_id
            target.texture.format = fmt
            C.rlFramebufferAttach(fbo, col_id, rl.RL_ATTACHMENT_COLOR_CHANNEL0, rl.RL_ATTACHMENT_TEXTURE2D, 0)
        C.rlDisableFramebuffer()
        rl.set_texture_filter(target.texture, rl.TEXTURE_FILTER_BILINEAR)
        rl.set_texture_wrap(target.texture, rl.TEXTURE_WRAP_CLAMP)
    return target


def unload_hdr_color_target(target) -> None:
    if target is None:
        return
    if target.id > 0:
        C.rlUnloadFramebuffer(target.id)
        target.id = 0
    if target.texture.id > 0:
        C.rlUnloadTexture(target.texture.id)
        target.texture.id = 0


def unload_post_target(target) -> None:
    if target is None:
        return
    if target.id > 0:
        C.rlUnloadFramebuffer(target.id)
        target.id = 0
    if target.texture.id > 0:
        C.rlUnloadTexture(target.texture.id)
        target.texture.id = 0
    if target.depth.id > 0:
        C.rlUnloadTexture(target.depth.id)
        target.depth.id = 0


def render_to_texture(width: int, height: int, draw_fn, mipmaps: bool = True, flip: bool = True, clear=(0, 0, 0, 0)):
    """Render with 2D drawing calls into a texture and return it as a regular
    (non-render-target) Texture2D, flipped upright and optionally mipmapped."""
    rt = rl.load_render_texture(width, height)
    rl.begin_texture_mode(rt)
    rl.clear_background(rl.Color(*clear))
    draw_fn(width, height)
    rl.end_texture_mode()
    img = rl.load_image_from_texture(rt.texture)
    if flip:
        rl.image_flip_vertical(img)
    tex = rl.load_texture_from_image(img)
    rl.unload_image(img)
    rl.unload_render_texture(rt)
    if mipmaps:
        rl.gen_texture_mipmaps(tex)
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_TRILINEAR)
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_ANISOTROPIC_16X)
    else:
        rl.set_texture_filter(tex, rl.TEXTURE_FILTER_BILINEAR)
    return tex


_WHITE = None


def white_texture():
    """1x1 white texture — drawing it stretched gives a quad with 0..1 texcoords."""
    global _WHITE
    if _WHITE is None:
        img = rl.gen_image_color(1, 1, rl.WHITE)
        _WHITE = rl.load_texture_from_image(img)
        rl.unload_image(img)
    return _WHITE


def unload_white_texture() -> None:
    global _WHITE
    if _WHITE is not None:
        rl.unload_texture(_WHITE)
        _WHITE = None


def draw_fullscreen_quad(w: float, h: float, color=rl.WHITE) -> None:
    tex = white_texture()
    rl.draw_texture_pro(tex, rl.Rectangle(0, 0, 1, 1), rl.Rectangle(0, 0, w, h), rl.Vector2(0, 0), 0.0, color)
