"""Rotating holographic warning bands — Style B: Imperial Seal & Talismanic Ward.

Renders calligraphic "DO NOT PASS" and a carved Imperial Seal Stamp ("立入禁止") flanked
by pulsing diamond talisman nodes, framed by procedural Chinese Meander / Fretwork (回紋)
holographic borders rotating continuously around the 32 m combat barrier.
"""

from __future__ import annotations

import math

import pyray as rl
from raylib import rl as C

from ..render.assets import _blend_separate
from ..render.gl import GpuMesh, MeshData, ShaderProgram, render_to_texture

TEX_W = 2048
TEX_H = 200
REPEAT_COUNT = 24          # 6 exact tiles along each of the 4 barrier walls (~5.28 m x 0.50 m each)
SCROLL_SPEED = 0.16        # repeats / sec (~0.84 m/s smooth rotation around encirclement)
BARRIER_INSET = 0.026      # inset slightly inside +-15.85 m barrier pane to prevent Z-fighting

# Strip vertical offsets relative to barrier bottom (y_bot) and top (y_top), leaving > 1.8 m clear center.
# Lower rail sits at y_bot + 0.155..0.245; upper rail sits at y_top - 0.04..+0.04.
# Each band is 0.50 m tall with clean margin above the lower rail and below the upper rail.
BOTTOM_BAND_LO = 0.28
BOTTOM_BAND_HI = 0.78
TOP_BAND_LO_FROM_TOP = 0.60
TOP_BAND_HI_FROM_TOP = 0.10

WARNING_EN = "DO NOT PASS"
WARNING_CJK = "立入禁止"
WARNING_SEP = ">>>>"
DEFAULT_BARRIER_COLOR = (0.18, 0.90, 1.0)

# Intro animation choreography (during COUNTDOWN_SEC = 2.80s):
#   0.00 -> 0.45s : board-to-battle camera descends until arena ground is visible
#   0.45 -> 1.85s : digital square barrier enchantment constructs upward from the ground
#   1.85 -> 2.45s : revolving holographic warning rings fade in after construction completes
BARRIER_BUILD_START = 0.45
BARRIER_BUILD_DUR = 1.40
BARRIER_HOLO_START = 1.85
BARRIER_HOLO_DUR = 0.60


def barrier_intro_state(phase: str | None, phase_t: float, intro_skip: bool = False) -> tuple[float, float]:
    """Return `(build_progress, holo_alpha)` in [0..1] for the arena barrier intro sequence."""
    if intro_skip or phase in (None, "fight", "result", "done"):
        return 1.0, 1.0
    if phase == "connecting":
        return 0.0, 0.0
    b_raw = max(0.0, min(1.0, (phase_t - BARRIER_BUILD_START) / BARRIER_BUILD_DUR))
    build = b_raw * b_raw * (3.0 - 2.0 * b_raw)
    h_raw = max(0.0, min(1.0, (phase_t - BARRIER_HOLO_START) / BARRIER_HOLO_DUR))
    holo = h_raw * h_raw * (3.0 - 2.0 * h_raw)
    return build, holo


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
        """Render one seamlessly repeatable Style B Imperial Seal & Talismanic Ward tile.

        RGBA channel packing (sampled in barrier_holo.fs):
          R: Primary typography ("DO NOT PASS" + calligraphic "立入禁止")
          G: Carved Imperial Seal Stamp frame (1.0 border/notches, ~0.28 inner stamp wash)
          B: Diamond talisman divider nodes & whiskers
          A: Combined coverage mask
        """
        # Prefer Noto Serif CJK Bold for both Imperial serif English & crisp 256px calligraphic CJK.
        en_font = getattr(fonts, "cjk", None) or getattr(fonts, "ui", None) or rl.get_font_default()
        cjk_font = getattr(fonts, "glyph", None) or getattr(fonts, "cjk", None) or en_font

        def _draw_diamond_node(cx: float, cy: float, outer_r: float, inner_r: float) -> None:
            """Draw a hollow outer diamond + solid inner gem + flanking talisman whiskers into Blue."""
            col_b = rl.Color(0, 0, 255, 255)
            col_b_soft = rl.Color(0, 0, 220, 220)
            top = rl.Vector2(cx, cy - outer_r)
            right = rl.Vector2(cx + outer_r, cy)
            bottom = rl.Vector2(cx, cy + outer_r)
            left = rl.Vector2(cx - outer_r, cy)
            # Crisp 6px diamond frame
            thick = 6.0
            rl.draw_line_ex(top, right, thick, col_b)
            rl.draw_line_ex(right, bottom, thick, col_b)
            rl.draw_line_ex(bottom, left, thick, col_b)
            rl.draw_line_ex(left, top, thick, col_b)
            for pt in (top, right, bottom, left):
                rl.draw_circle_v(pt, thick * 0.5, col_b)

            # Solid inner talisman core gem (two triangles)
            itop = rl.Vector2(cx, cy - inner_r)
            iright = rl.Vector2(cx + inner_r, cy)
            ibottom = rl.Vector2(cx, cy + inner_r)
            ileft = rl.Vector2(cx - inner_r, cy)
            rl.draw_triangle(itop, ileft, ibottom, col_b)
            rl.draw_triangle(itop, ibottom, iright, col_b)

            # Flanking horizontal talisman whiskers + micro-dots
            w_gap = 12.0
            w_len = 34.0
            rl.draw_rectangle(int(round(cx - outer_r - w_gap - w_len)), int(round(cy - 2.0)), int(w_len), 4, col_b_soft)
            rl.draw_rectangle(int(round(cx + outer_r + w_gap)), int(round(cy - 2.0)), int(w_len), 4, col_b_soft)
            rl.draw_circle(int(round(cx - outer_r - w_gap - w_len - 10.0)), int(round(cy)), 4.0, col_b)
            rl.draw_circle(int(round(cx + outer_r + w_gap + w_len + 10.0)), int(round(cy)), 4.0, col_b)

        def draw(w: int, h: int) -> None:
            # Additive blending lets R (text), G (seal frame/wash), and B (talisman nodes)
            # occupy completely independent texture channels without overwriting each other.
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)

            # Typography fills the generous center scroll channel (v in [0.18, 0.82]),
            # leaving crisp top/bottom margins for procedural Chinese Meander (回紋) rails.
            en_sz = 94.0
            en_sp = 6.0
            cjk_sz = 102.0
            cjk_sp = 15.0

            en_m = rl.measure_text_ex(en_font, WARNING_EN, en_sz, en_sp)
            cjk_m = rl.measure_text_ex(cjk_font, WARNING_CJK, cjk_sz, cjk_sp)

            seal_pad_x = 36.0
            seal_w = cjk_m.x + 2.0 * seal_pad_x
            seal_h = h * 0.56  # 112 px centered inside 200 px strip (clean breathing room from hairlines)
            node_w = 160.0     # diamond + flanking whiskers span

            # 4 symmetric gaps so the u=1 -> u=0 tile wrap has identical spacing everywhere.
            gap = max(36.0, (w - (en_m.x + seal_w + 2.0 * node_w)) * 0.25)
            x_en = gap * 0.5
            cx_node1 = x_en + en_m.x + gap + node_w * 0.5
            x_seal = cx_node1 + node_w * 0.5 + gap
            cx_node2 = x_seal + seal_w + gap + node_w * 0.5

            cy = h * 0.5
            seal_y = cy - seal_h * 0.5

            # 1. Green channel: Carved Imperial Seal-Stamp Frame (印章) around 立入禁止
            col_seal_wash = rl.Color(0, 82, 0, 82)
            col_seal_frame = rl.Color(0, 255, 0, 255)
            col_seal_inner = rl.Color(0, 180, 0, 180)
            sx, sy, sw, sh = int(round(x_seal)), int(round(seal_y)), int(round(seal_w)), int(round(seal_h))
            rl.draw_rectangle(sx, sy, sw, sh, col_seal_wash)

            # Outer carved border (6px)
            bt = 6
            rl.draw_rectangle(sx, sy, sw, bt, col_seal_frame)
            rl.draw_rectangle(sx, sy + sh - bt, sw, bt, col_seal_frame)
            rl.draw_rectangle(sx, sy + bt, bt, sh - 2 * bt, col_seal_frame)
            rl.draw_rectangle(sx + sw - bt, sy + bt, bt, sh - 2 * bt, col_seal_frame)

            # Fine recessed inner double-frame (2px, inset 10px)
            ins = 10
            rl.draw_rectangle(sx + ins, sy + ins, sw - 2 * ins, 2, col_seal_inner)
            rl.draw_rectangle(sx + ins, sy + sh - ins - 2, sw - 2 * ins, 2, col_seal_inner)
            rl.draw_rectangle(sx + ins, sy + ins + 2, 2, sh - 2 * ins - 4, col_seal_inner)
            rl.draw_rectangle(sx + sw - ins - 2, sy + ins + 2, 2, sh - 2 * ins - 4, col_seal_inner)

            # Ornate raised corner L-brackets flush with outer border corners
            nl = 22
            nt = 5
            for cx0, cy0, dx, dy in (
                (sx - 1, sy - 1, 1, 1),
                (sx + sw + 1, sy - 1, -1, 1),
                (sx - 1, sy + sh + 1, 1, -1),
                (sx + sw + 1, sy + sh + 1, -1, -1),
            ):
                hx = cx0 if dx > 0 else cx0 - nl
                hy = cy0 if dy > 0 else cy0 - nt
                rl.draw_rectangle(hx, hy, nl, nt, col_seal_frame)
                vx = cx0 if dx > 0 else cx0 - nt
                vy = cy0 if dy > 0 else cy0 - nl
                rl.draw_rectangle(vx, vy, nt, nl, col_seal_frame)

            # 2. Blue channel: Twin diamond talisman divider nodes
            _draw_diamond_node(cx_node1, cy, outer_r=28.0, inner_r=12.0)
            _draw_diamond_node(cx_node2, cy, outer_r=28.0, inner_r=12.0)

            # 3. Red channel: Bold calligraphic English & CJK glyphs (slight faux-bold pass keeps
            #    serif hairlines thick and unmistakable from across the 32 m arena)
            col_text = rl.Color(255, 0, 0, 255)
            col_bold = rl.Color(175, 0, 0, 175)
            y_en = round(cy - en_m.y * 0.5 + 1.0)
            x_cjk = x_seal + (seal_w - cjk_m.x) * 0.5
            y_cjk = cy - cjk_m.y * 0.5 - cjk_sz * 0.03
            rl.draw_text_ex(en_font, WARNING_EN, rl.Vector2(x_en - 1.5, y_en), en_sz, en_sp, col_bold)
            rl.draw_text_ex(en_font, WARNING_EN, rl.Vector2(x_en + 1.5, y_en), en_sz, en_sp, col_bold)
            rl.draw_text_ex(en_font, WARNING_EN, rl.Vector2(x_en, y_en), en_sz, en_sp, col_text)
            rl.draw_text_ex(cjk_font, WARNING_CJK, rl.Vector2(x_cjk - 1.2, y_cjk), cjk_sz, cjk_sp, col_bold)
            rl.draw_text_ex(cjk_font, WARNING_CJK, rl.Vector2(x_cjk + 1.2, y_cjk), cjk_sz, cjk_sp, col_bold)
            rl.draw_text_ex(cjk_font, WARNING_CJK, rl.Vector2(x_cjk, y_cjk), cjk_sz, cjk_sp, col_text)
            rl.end_blend_mode()

        tex = render_to_texture(TEX_W, TEX_H, draw, mipmaps=True, flip=True)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_REPEAT)
        return tex

    def draw(self, t: float, hdr_mode: bool = False, quality_tier: int = 2, alpha: float = 1.0) -> None:
        if not self.shader.valid or alpha <= 0.004:
            return
        self.shader.set_float("u_time", t)
        self.shader.set_float("u_scrollSpeed", self.scroll_speed)
        self.shader.set_vec("u_color", self.color)
        self.shader.set_float("u_alpha", float(max(0.0, min(1.0, alpha))))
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
