"""3D floating suit ring bearing spinning piece glyphs & titles around each fighter."""

from __future__ import annotations

import math

import pyray as rl
from raylib import rl as C

from ..render.characters import TEAM_RGB
from ..render.gl import GpuMesh, MeshData, ShaderProgram
from ..ui.widgets import measure, text

# Sleek thinner ring height around each fighter's torso.
BODY_TO_RING_HEIGHT = 0.26
RING_RADIUS = 0.72
SPIN_REVS_PER_SEC = 0.065
TEX_W = 2048
TEX_H = 192


def _build_band_mesh(segments: int = 72) -> GpuMesh:
    """Open-ended unit cylinder (radius=1, height=1, y in [-0.5, 0.5]) with upright left-to-right UVs."""
    d = MeshData()
    bot = []
    top = []
    for i in range(segments + 1):
        u = i / segments
        th = 2.0 * math.pi * u
        sx, cz = math.sin(th), math.cos(th)
        bot.append(d.vertex((sx, -0.5, cz), (sx, 0.0, cz), (u, 0.0)))
        top.append(d.vertex((sx, 0.5, cz), (sx, 0.0, cz), (u, 1.0)))
    for i in range(segments):
        d.quad(bot[i], bot[i + 1], top[i + 1], top[i])
    return d.upload()


class SuitRingRenderer:
    """Renders the glowing spinning collar ring around each fighter after the Kanji emblem fades."""

    def __init__(self, fonts) -> None:
        self.fonts = fonts
        self.shader = ShaderProgram("lit.vs", "suit_ring.fs")
        self.mesh = _build_band_mesh()
        self.mat = rl.load_material_default()
        self.mat.shader = self.shader.shader
        self._textures: dict[tuple[str, str], object] = {}

    def unload(self) -> None:
        self.mesh.unload()
        self.shader.unload()
        # Material only borrows the shader and RenderTexture albedo; do not unload_material().
        for rt in self._textures.values():
            C.UnloadRenderTexture(rt)
        self._textures.clear()

    def _strip_texture(self, glyph: str, name: str):
        key = (glyph, name)
        rt = self._textures.get(key)
        if rt is not None:
            return rt
        font = self.fonts.ui
        unit = f"{glyph} - {name} -"
        reps = 3
        step_x = TEX_W / reps
        base_sz = 56.0
        spacing = 3.0
        w0, h0 = measure(font, unit, base_sz, spacing)
        sz = base_sz * (step_x * 0.88 / max(w0, 1.0))
        if h0 * (sz / base_sz) > TEX_H * 0.84:
            sz = base_sz * (TEX_H * 0.84 / max(h0, 1.0))
        uw, uh = measure(font, unit, sz, spacing)

        rt = C.LoadRenderTexture(TEX_W, TEX_H)
        C.SetTextureFilter(rt.texture, C.TEXTURE_FILTER_BILINEAR)
        C.BeginTextureMode(rt)
        C.ClearBackground((0, 0, 0, 0))
        y = (TEX_H - uh) * 0.5
        for i in range(reps):
            x = i * step_x + (step_x - uw) * 0.5
            text(font, unit, x, y, sz, (255, 255, 255, 255), spacing=spacing, shadow=False)
        C.EndTextureMode()
        self._textures[key] = rt
        return rt

    @staticmethod
    def _ring_center(fighter) -> tuple[float, float, float]:
        rig = fighter.rig
        if "Hips" in rig.bone_index and "Chest" in rig.bone_index:
            hx, hy, hz = rig.bone_world("Hips")
            cx, cy, cz = rig.bone_world("Chest")
            return (0.5 * (hx + cx), 0.5 * (hy + cy) + 0.04 * rig.scale, 0.5 * (hz + cz))
        vx, vy, vz = fighter.visual_position
        return (vx, vy + 0.96 * rig.scale, vz)

    def draw(self, state, fighters: dict, view_pos, t: float, alpha: float) -> None:
        if alpha <= 0.01:
            return
        sh = self.shader
        sh.set_float("u_time", t)
        sh.set_vec("u_viewPos", view_pos)

        C.rlDisableBackfaceCulling()
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        for side, fighter in fighters.items():
            status = state.fighters[side]
            if not fighter.rig.visible or not status.alive or fighter.rig.shatter > 0.5:
                continue
            fade = alpha * max(0.0, 1.0 - fighter.rig.shatter * 2.0)
            if fade <= 0.01:
                continue
            sc = fighter.rig.scale
            cx, cy, cz = self._ring_center(fighter)
            rt = self._strip_texture(status.stats.glyph(side), status.stats.name)
            self.mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = rt.texture
            sh.set_float("u_scroll", (t * SPIN_REVS_PER_SEC + int(side) * 0.5) % 1.0)
            sh.set_float("u_alpha", fade)
            sh.set_vec("u_teamColor", TEAM_RGB[side])
            xform = rl.matrix_multiply(
                rl.matrix_scale(RING_RADIUS * sc, BODY_TO_RING_HEIGHT * sc, RING_RADIUS * sc),
                rl.matrix_translate(cx, cy, cz),
            )
            self.mesh.draw(self.mat, xform)
        rl.end_blend_mode()
        C.rlEnableBackfaceCulling()
