"""Rotating holographic warning bands ("DO NOT PASS >>>> 立入禁止 >>>>") on the combat barrier."""

from __future__ import annotations

import math

import pyray as rl
from raylib import rl as C

from ..render.assets import _blend_separate
from ..render.gl import GpuMesh, MeshData, ShaderProgram, render_to_texture

TEX_W = 1792
TEX_H = 160
REPEAT_COUNT = 28          # 7 exact tiles along each of the 4 barrier walls
SCROLL_SPEED = 0.19        # repeats / sec (~0.84 m/s smooth rotation around encirclement)
BARRIER_INSET = 0.026      # inset slightly inside +-15.85 m barrier pane to prevent Z-fighting

# Strip vertical offsets relative to barrier bottom (y_bot) and top (y_top), leaving the middle clear.
# Lower rail sits around y_bot + 0.155..0.245; upper rail sits around y_top - 0.04..+0.04.
BOTTOM_BAND_LO = 0.28
BOTTOM_BAND_HI = 0.70
TOP_BAND_LO_FROM_TOP = 0.50
TOP_BAND_HI_FROM_TOP = 0.08

WARNING_EN = "DO NOT PASS"
WARNING_CJK = "立入禁止"
WARNING_SEP = ">>>>"
DEFAULT_BARRIER_COLOR = (0.18, 0.90, 1.0)


def _sort_perimeter_columns(cols: dict[tuple[float, float], list[float]]) -> list[tuple[float, float, float, float]]:
    """Sort (x, z) barrier columns clockwise from above starting at NW (-X, -Z) so inside-facing text
    reads upright and left-to-right across all four walls."""
    pts: list[tuple[float, float, float, float, float]] = []
    for (rx, rz), ys in cols.items():
        y_bot = min(ys)
        y_top = max(ys)
        if y_top - y_bot < 0.5:
            continue
        # Clockwise angle from NW corner: North (-X->+X), East (-Z->+Z), South (+X->-X), West (+Z->-Z)
        ang = (math.atan2(rz, rx) + 0.75 * math.pi) % (2.0 * math.pi)
        pts.append((ang, rx, y_bot, y_top, rz))
    pts.sort(key=lambda item: item[0])
    return [(x, yb, yt, z) for _ang, x, yb, yt, z in pts]


def extract_barrier_profile(model, mesh_index: int) -> list[tuple[float, float, float, float]]:
    """Extract ordered (x, y_bot, y_top, z) perimeter columns from a loaded GLB Combat_Encasement_Barrier mesh."""
    if model is None or mesh_index < 0 or mesh_index >= model.meshCount:
        return []
    mesh = model.meshes[mesh_index]
    vcount = int(mesh.vertexCount)
    verts = mesh.vertices
    if vcount < 8 or not verts:
        return []
    cols: dict[tuple[float, float], list[float]] = {}
    for i in range(vcount):
        x = float(verts[i * 3])
        y = float(verts[i * 3 + 1])
        z = float(verts[i * 3 + 2])
        key = (round(x, 2), round(z, 2))
        cols.setdefault(key, []).append(y)
    return _sort_perimeter_columns(cols)


def default_barrier_profile(
    half: float = 15.85,
    y_bot: float = -0.12,
    y_top: float = 3.10,
    segs_per_side: int = 48,
) -> list[tuple[float, float, float, float]]:
    """Synthesize a flat square perimeter profile matching the 32 m combat barrier."""
    cols: dict[tuple[float, float], list[float]] = {}
    for i in range(segs_per_side + 1):
        u = -half + (2.0 * half * i / segs_per_side)
        for rx, rz in (
            (round(u, 2), round(-half, 2)),
            (round(half, 2), round(u, 2)),
            (round(-u, 2), round(half, 2)),
            (round(-half, 2), round(-u, 2)),
        ):
            cols[rx, rz] = [y_bot, y_top]
    return _sort_perimeter_columns(cols)


def _perimeter_arc_lengths(profile: list[tuple[float, float, float, float]], inset_scale: float) -> tuple[list[float], float]:
    """Compute cumulative XZ arc lengths along the closed perimeter loop (length = len(profile) + 1)."""
    n = len(profile)
    arc = [0.0]
    total = 0.0
    for i in range(n):
        x0, _yb0, _yt0, z0 = profile[i]
        x1, _yb1, _yt1, z1 = profile[(i + 1) % n]
        seg = math.hypot((x1 - x0) * inset_scale, (z1 - z0) * inset_scale)
        total += seg
        arc.append(total)
    return arc, max(total, 1e-4)


def build_barrier_band_mesh(
    profile: list[tuple[float, float, float, float]],
    inset: float = BARRIER_INSET,
    repeats: int = REPEAT_COUNT,
) -> GpuMesh:
    """Build one GPU mesh containing the top and bottom holographic bands hugging the barrier perimeter."""
    if len(profile) < 4:
        profile = default_barrier_profile()
    max_r = max(max(abs(x), abs(z)) for x, _yb, _yt, z in profile)
    inset_scale = max(0.95, (max_r - inset) / max(max_r, 1e-4))
    arc, total_len = _perimeter_arc_lengths(profile, inset_scale)

    data = MeshData()
    n = len(profile)

    for is_top in (True, False):
        for i in range(n):
            j = (i + 1) % n
            x0, yb0, yt0, z0 = profile[i]
            x1, yb1, yt1, z1 = profile[j]
            ix0, iz0 = x0 * inset_scale, z0 * inset_scale
            ix1, iz1 = x1 * inset_scale, z1 * inset_scale

            # Edge tangent (dx, dz) clockwise -> inward normal pointing into the arena is (-dz, 0, dx)
            dx, dz = ix1 - ix0, iz1 - iz0
            seg_len = math.hypot(dx, dz)
            if seg_len < 1e-5:
                continue
            nx, nz = -dz / seg_len, dx / seg_len
            normal = (nx, 0.0, nz)

            if is_top:
                lo0, hi0 = yt0 - TOP_BAND_LO_FROM_TOP, yt0 - TOP_BAND_HI_FROM_TOP
                lo1, hi1 = yt1 - TOP_BAND_LO_FROM_TOP, yt1 - TOP_BAND_HI_FROM_TOP
            else:
                lo0, hi0 = yb0 + BOTTOM_BAND_LO, yb0 + BOTTOM_BAND_HI
                lo1, hi1 = yb1 + BOTTOM_BAND_LO, yb1 + BOTTOM_BAND_HI

            u0 = (arc[i] / total_len) * float(repeats)
            u1 = (arc[i + 1] / total_len) * float(repeats)

            # v = 0.0 at top edge (hi), v = 1.0 at bottom edge (lo) matching render_to_texture(flip=True).
            v_tl = data.vertex((ix0, hi0, iz0), normal, (u0, 0.0))
            v_tr = data.vertex((ix1, hi1, iz1), normal, (u1, 0.0))
            v_br = data.vertex((ix1, lo1, iz1), normal, (u1, 1.0))
            v_bl = data.vertex((ix0, lo0, iz0), normal, (u0, 1.0))
            data.quad(v_bl, v_br, v_tr, v_tl)

    return data.upload()


class BarrierHoloBand:
    """Renders the scrolling holographic warning bands on the top & bottom of the combat barrier."""

    def __init__(
        self,
        fonts,
        profile: list[tuple[float, float, float, float]] | None = None,
        color: tuple[float, float, float] = DEFAULT_BARRIER_COLOR,
        scroll_speed: float = SCROLL_SPEED,
        assets=None,
    ) -> None:
        self.fonts = fonts
        self.color = color
        self.scroll_speed = scroll_speed
        shared = getattr(assets, "_barrier_holo_shared", None) if assets is not None else None
        if shared is not None:
            self.shader, self.texture = shared
            self._owns_shared = False
        else:
            self.shader = ShaderProgram("lit.vs", "barrier_holo.fs")
            self.texture = self._build_strip_texture(fonts)
            if assets is not None:
                assets._barrier_holo_shared = (self.shader, self.texture)
                self._owns_shared = False
            else:
                self._owns_shared = True
        self.mesh = build_barrier_band_mesh(profile or default_barrier_profile())
        self.mat = rl.load_material_default()
        self.mat.shader = self.shader.shader
        self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = self.texture

    @staticmethod
    def _build_strip_texture(fonts):
        """Render one seamlessly repeatable 'DO NOT PASS >>>> 立入禁止 >>>>' tile in PressStart2P + Google Mono CJK."""
        en_font = getattr(fonts, "ui", None) or rl.get_font_default()
        cjk_font = getattr(fonts, "mono_cjk", None) or getattr(fonts, "cjk", None) or en_font

        def draw(w: int, h: int) -> None:
            _blend_separate()
            # Snap PressStart2P to exact 8px pixel-grid multiple (56px); scale Noto Sans Mono CJK
            # up to match visual cap height (~92px inside the 160px strip).
            en_sz = 56.0
            en_sp = 2.0
            sep_sz = 48.0
            sep_sp = -4.0
            cjk_sz = 92.0
            cjk_sp = 6.0

            en_m = rl.measure_text_ex(en_font, WARNING_EN, en_sz, en_sp)
            sep_m = rl.measure_text_ex(en_font, WARNING_SEP, sep_sz, sep_sp)
            cjk_m = rl.measure_text_ex(cjk_font, WARNING_CJK, cjk_sz, cjk_sp)

            # Distribute 4 symmetric gaps so tile wrap u=1->0 has identical spacing around every token.
            gap = max(32.0, (w - (en_m.x + cjk_m.x + 2.0 * sep_m.x)) * 0.25)
            x_en = gap * 0.5
            x_sep1 = x_en + en_m.x + gap
            x_cjk = x_sep1 + sep_m.x + gap
            x_sep2 = x_cjk + cjk_m.x + gap

            cy = h * 0.5
            y_en = round(cy - en_m.y * 0.5 + 1.0)
            y_sep = round(cy - sep_m.y * 0.5 + 1.0)
            # Noto CJK em-box sits slightly lower than visual center; nudge gently upward to align.
            y_cjk = cy - cjk_m.y * 0.5 - cjk_sz * 0.03

            rl.draw_text_ex(en_font, WARNING_EN, rl.Vector2(x_en, y_en), en_sz, en_sp, rl.WHITE)
            rl.draw_text_ex(en_font, WARNING_SEP, rl.Vector2(x_sep1, y_sep), sep_sz, sep_sp, rl.WHITE)
            rl.draw_text_ex(cjk_font, WARNING_CJK, rl.Vector2(x_cjk, y_cjk), cjk_sz, cjk_sp, rl.WHITE)
            rl.draw_text_ex(en_font, WARNING_SEP, rl.Vector2(x_sep2, y_sep), sep_sz, sep_sp, rl.WHITE)
            rl.end_blend_mode()

        tex = render_to_texture(TEX_W, TEX_H, draw, mipmaps=True, flip=True)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_REPEAT)
        return tex

    def draw(self, t: float, hdr_mode: bool = False, quality_tier: int = 2) -> None:
        if not self.shader.valid:
            return
        self.shader.set_float("u_time", t)
        self.shader.set_float("u_scrollSpeed", self.scroll_speed)
        self.shader.set_vec("u_color", self.color)
        self.shader.set_int("u_hdrMode", 1 if hdr_mode else 0)
        self.shader.set_int("u_quality", int(quality_tier))

        C.rlDrawRenderBatchActive()
        C.rlDisableDepthMask()
        C.rlDisableBackfaceCulling()
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        self.mesh.draw(self.mat, rl.matrix_identity())
        rl.end_blend_mode()
        C.rlEnableBackfaceCulling()
        C.rlEnableDepthMask()

    def unload(self) -> None:
        self.mesh.unload()
        if self._owns_shared:
            self.shader.unload()
            if self.texture is not None:
                rl.unload_texture(self.texture)
        self.texture = None
