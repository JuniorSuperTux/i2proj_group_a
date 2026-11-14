"""General test arena (CLAUDE.md 13.5).

A 32 m x 32 m floating wooden plateau, split into a rosewood half and an ebony
half like the board, inlaid with gold markings and floating over the selected
battlefield (sea / sky / lava, Section 12.1). It is lit by the board spotlight,
re-centred and raised over the arena so the fighters cast real shadows.

Implements the `render.world.Layer` protocol (draw_depth / draw_opaque /
draw_transparent). Used for every Arena until the three Section 4 arenas exist.
"""

from __future__ import annotations


import json
import os
import struct

import pyray as rl
from raylib import rl as C

from .. import config
from ..game.arena import Arena
from ..game.pieces import Side
from ..render.assets import INLAY_GOLD, _blend_separate, build_box
from ..render.environment import Env
from ..render.gl import MeshData, render_to_texture
from .state import BattleState

ARENA_SIZE = 32.0
HALF = ARENA_SIZE / 2.0
THICKNESS = 1.2
SPAWN_OFFSET = 2.2          # fighters start at x = -/+ 2.2 m (close-quarters duel)
SPOT_HEIGHT = 22.0          # spotlight raised so its cone covers the arena
WOOD_TILING = 4.0           # wood grain repeats across the 32 m slab
PPU = 64.0                  # inlay texture pixels per metre

TEAM_RING = {Side.RED: (255, 42, 75), Side.BLACK: (0, 229, 255)}
JADE = (32, 220, 130)

WATER_STYLES = {
    "Trans_Hydro_Pool": {"color": (0.06, 0.54, 0.78), "alpha": 0.56, "fade": (90.0, 100.0), "full": False},
    "Trans_Tidal_Delta_Water": {"color": (0.04, 0.48, 0.62), "alpha": 0.62, "fade": (28.0, 44.0), "full": True},
    "Trans_Abyss_Trench_Water": {"color": (0.03, 0.38, 0.40), "alpha": 0.66, "fade": (28.0, 44.0), "full": True},
}


def _partition_arena_meshes(m, model_path: str, aw) -> dict:
    """Separate opaque vs translucent meshes and swap custom water shader."""
    blend_mats: set[int] = set()
    water_mats: dict[int, dict] = {}
    exact_map = False
    try:
        with open(model_path, "rb") as f:
            f.read(12)
            clen, _ = struct.unpack("<II", f.read(8))
            gltf = json.loads(f.read(clen))
        gltf_mats = gltf.get("materials", [])
        exact_map = len(gltf_mats) > 0 and m.materialCount in (len(gltf_mats), len(gltf_mats) + 1)
        mat_offset = (m.materialCount - len(gltf_mats)) if exact_map else 0
        for idx, mat_def in enumerate(gltf_mats):
            rl_idx = idx + mat_offset
            alpha = mat_def.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[3]
            if mat_def.get("alphaMode") == "BLEND" or alpha < 0.99:
                blend_mats.add(rl_idx)
            m_name = mat_def.get("name", "")
            if m_name in WATER_STYLES:
                water_mats[rl_idx] = WATER_STYLES[m_name]
    except Exception:
        pass

    water_style = None
    replaces_outer_water = False
    orig_shaders: list[tuple[int, object]] = []
    water_mat_indices: list[int] = []
    if exact_map and water_mats:
        for idx, style in water_mats.items():
            water_style = style
            if style["full"]:
                replaces_outer_water = True
            water_mat_indices.append(idx)
            if aw is not None and aw.valid:
                orig_shaders.append((idx, m.materials[idx].shader))
                m.materials[idx].shader = aw.shader

    opaque_meshes: list[int] = []
    trans_meshes: list[tuple[int, tuple[float, float, float]]] = []
    for i in range(m.meshCount):
        m_idx = m.meshMaterial[i]
        mat = m.materials[m_idx]
        is_trans = (mat.maps[0].color.a < 255) or (exact_map and m_idx in blend_mats)
        if is_trans:
            bb = C.GetMeshBoundingBox(m.meshes[i])
            cx = (bb.min.x + bb.max.x) * 0.5
            cy = (bb.min.y + bb.max.y) * 0.5
            cz = (bb.min.z + bb.max.z) * 0.5
            trans_meshes.append((i, (cx, cy, cz)))
        else:
            opaque_meshes.append(i)

    return {
        "model": m,
        "opaque": opaque_meshes,
        "trans": trans_meshes,
        "water_style": water_style,
        "replaces_outer_water": replaces_outer_water,
        "water_mat_indices": water_mat_indices,
        "orig_shaders": orig_shaders,
    }


def load_arena_bundle(assets, slug: str, env_val: str) -> dict | None:
    """Load (or return cached) custom 3D arena bundle on RenderAssets._arena_bundles."""
    cache = getattr(assets, "_arena_bundles", None)
    key = (slug, env_val)
    if cache is not None and key in cache:
        bundle = cache[key]
        aw = getattr(assets, "arena_water", None)
        if aw is not None and aw.valid:
            m = bundle["model"]
            for idx in bundle["water_mat_indices"]:
                m.materials[idx].shader = aw.shader
        return bundle
    model_path = os.path.join(config.ASSET_DIR, "models", f"arena_{slug}_{env_val}.glb")
    if not os.path.exists(model_path):
        return None
    m = C.LoadModel(model_path.encode())
    bundle = _partition_arena_meshes(m, model_path, getattr(assets, "arena_water", None))
    if cache is not None:
        cache[key] = bundle
    return bundle


def preload_arena(assets, env: Env | str, arena: Arena | str) -> None:
    """Preload a single arena GLB into RenderAssets._arena_bundles."""
    e = Env.parse(env)
    a = Arena(arena) if isinstance(arena, str) else arena
    slug = "scarred_land" if a is Arena.BATTLE_SCARRED_LAND else a.value
    load_arena_bundle(assets, slug, e.value)


class ArenaView:
    def __init__(self, assets, fonts, title: str, player_side: Side, glyphs: tuple[str, str] = ("", ""),
                 env: Env | str | None = None, arena: Arena | str | None = None) -> None:
        self.assets = assets
        e = Env.parse(env) if env is not None else None
        a = Arena(arena) if isinstance(arena, str) else arena
        self.env = e
        self.arena = a
        self.custom_model = None
        self._owns_custom_model = False
        self._opaque_meshes: list[int] = []
        self._trans_meshes: list[tuple[int, tuple[float, float, float]]] = []
        self._water_style: dict | None = None
        self._swapped_shaders: list[tuple[int, object]] = []
        self.replaces_outer_water: bool = False

        # Check for specialized 3D arena maps across all battlefields (sea, sky, lava)
        if e is not None and a is not None:
            slug = "scarred_land" if a is Arena.BATTLE_SCARRED_LAND else a.value
            had_cache = getattr(assets, "_arena_bundles", None) is not None
            bundle = load_arena_bundle(assets, slug, e.value)
            if bundle is not None:
                self.custom_model = bundle["model"]
                self._opaque_meshes = bundle["opaque"]
                self._trans_meshes = bundle["trans"]
                self._water_style = bundle["water_style"]
                self.replaces_outer_water = bundle["replaces_outer_water"]
                self._owns_custom_model = not had_cache
                if self._owns_custom_model:
                    self._swapped_shaders = list(bundle["orig_shaders"])

        self.meshes = []
        self.walls = []
        self.materials = {}
        self.wall_mat = {}
        self.inlay = None

        if self.custom_model is not None:
            # Custom 3D map loaded: static geometry, PBR materials and river features
            # are embedded directly in the model.
            return

        rect = (-HALF, HALF, -HALF, HALF)
        left_side, right_side = player_side, player_side.opponent
        for (x0, x1), side in (((-HALF, 0.0), left_side), ((0.0, HALF), right_side)):
            d = MeshData()
            build_box(d, x0, x1, -HALF, HALF, -THICKNESS, 0.0, config.PLATEAU_BEVEL, uv_rect=rect)
            self.meshes.append((d.upload(), side))
        self.inlay = self._markings(fonts, title, left_side, glyphs)
        self.walls = []                       # (GpuMesh, side) for terrain walls / pillars (19.2)
        self.materials = {}
        for _mesh, side in self.meshes:
            wood = "plateau_red" if side is Side.RED else "plateau_black"
            m = rl.load_material_default()
            m.shader = assets.wood.shader
            m.maps[rl.MATERIAL_MAP_ALBEDO].texture = assets.wood_tex[wood]
            m.maps[rl.MATERIAL_MAP_METALNESS].texture = self.inlay
            m.maps[rl.MATERIAL_MAP_NORMAL].texture = assets.wood_nrm[wood]
            self.materials[side] = m
        self.wall_mat = {}
        for _mesh, side in self.meshes:          # walls: same wood, without the floor inlay
            wood = "plateau_red" if side is Side.RED else "plateau_black"
            m = rl.load_material_default()
            m.shader = assets.wood.shader
            m.maps[rl.MATERIAL_MAP_ALBEDO].texture = assets.wood_tex[wood]
            m.maps[rl.MATERIAL_MAP_NORMAL].texture = assets.wood_nrm[wood]
            self.wall_mat[side] = m

    def set_terrain(self, terrain) -> None:
        """Walls and pillars as bevelled wooden blocks (towers are drawn as props)."""
        for mesh, _s in self.walls:
            mesh.unload()
        self.walls = []
        if self.custom_model is not None:
            # In custom 3D arena, static terrain obstacles are already part of the model.
            return
        for i, b in enumerate(terrain.boxes):
            if b.kind == "tower":
                continue
            d = MeshData()
            build_box(d, b.x0, b.x1, b.z0, b.z1, 0.0, b.top, config.PLATEAU_BEVEL,
                      uv_rect=(b.x0 * 0.25, b.x1 * 0.25, b.z0 * 0.25, b.z1 * 0.25))
            side = self.meshes[0][1] if (b.x0 + b.x1) < 0 else self.meshes[1][1]
            self.walls.append((d.upload(), side))

    # -- inlay ---------------------------------------------------------------------
    def _markings(self, fonts, title: str, left_side: Side, glyphs: tuple[str, str]):
        size = int(ARENA_SIZE * PPU)
        gold = rl.Color(*INLAY_GOLD, 235)

        def P(x, z):
            return rl.Vector2((x + HALF) * PPU, (z + HALF) * PPU)

        def draw(w, h):
            _blend_separate()
            thin = 0.045 * PPU
            # Double border (as on the board halves).
            for off, th in ((0.9, 0.07), (1.2, 0.03)):
                r = rl.Rectangle(off * PPU, off * PPU, (ARENA_SIZE - 2 * off) * PPU, (ARENA_SIZE - 2 * off) * PPU)
                rl.draw_rectangle_lines_ex(r, th * PPU, gold)
            # Seam between the rosewood and ebony halves.
            rl.draw_line_ex(P(0, -HALF + 1.2), P(0, -4.6), thin, gold)
            rl.draw_line_ex(P(0, 4.6), P(0, HALF - 1.2), thin, gold)
            # Duel circle.
            c = P(0, 0)
            rl.draw_ring(c, 4.0 * PPU, 4.0 * PPU + thin * 1.6, 0, 360, 160, gold)
            rl.draw_ring(c, 4.6 * PPU, 4.6 * PPU + thin * 0.8, 0, 360, 160, gold)
            # Position marks every 4 m (the board's cannon/soldier marks).
            g, L = 0.14, 0.38
            for gx in range(-12, 13, 4):
                for gz in range(-12, 13, 4):
                    if gx * gx + gz * gz < 30:
                        continue
                    for sx in (-1, 1):
                        for sz in (-1, 1):
                            a = P(gx + sx * g, gz + sz * g)
                            rl.draw_line_ex(a, P(gx + sx * (g + L), gz + sz * g), thin * 0.9, gold)
                            rl.draw_line_ex(a, P(gx + sx * g, gz + sz * (g + L)), thin * 0.9, gold)
            # Team spawn rings.
            for x, side in ((-SPAWN_OFFSET, left_side), (SPAWN_OFFSET, left_side.opponent)):
                col = rl.Color(*TEAM_RING[side], 200)
                rl.draw_ring(P(x, 0), 0.95 * PPU, 0.95 * PPU + thin, 0, 360, 96, col)
                rl.draw_ring(P(x, 0), 1.15 * PPU, 1.15 * PPU + thin * 0.6, 0, 360, 96, rl.Color(*TEAM_RING[side], 120))
            # Calligraphy: each fighter's piece glyph inlaid in its own half (the glyph
            # font only carries the piece / river characters), arena name near the edge.
            font = fonts.glyph
            gs = 4.2 * PPU
            for glyph, gx in zip(glyphs, (-5.6, 5.6)):
                if glyph:
                    m = rl.measure_text_ex(font, glyph, gs, 0)
                    p = P(gx, 0)
                    rl.draw_text_ex(font, glyph, rl.Vector2(p.x - m.x / 2, p.y - m.y / 2), gs, 0, rl.Color(*INLAY_GOLD, 110))
            ts = 0.62 * PPU
            m = rl.measure_text_ex(fonts.title, title, ts, ts * 0.35)
            rl.draw_text_ex(fonts.title, title, rl.Vector2(c.x - m.x / 2, (HALF + 13.9) * PPU - m.y / 2), ts, ts * 0.35,
                            rl.Color(*INLAY_GOLD, 200))
            rl.end_blend_mode()

        tex = render_to_texture(size, size, draw)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        return tex

    # -- Layer protocol ------------------------------------------------------------
    def draw_depth(self, assets) -> None:
        if self.custom_model is not None:
            xform = self.custom_model.transform
            for i in self._opaque_meshes:
                C.DrawMesh(self.custom_model.meshes[i], assets.depth_mat, xform)
            return
        for mesh, _side in self.meshes + self.walls:
            mesh.draw(assets.depth_mat, rl.matrix_identity())

    def draw_opaque(self, assets) -> None:
        if self.custom_model is not None:
            xform = self.custom_model.transform
            for i in self._opaque_meshes:
                m_idx = self.custom_model.meshMaterial[i]
                C.DrawMesh(self.custom_model.meshes[i], self.custom_model.materials[m_idx], xform)
            assets.wood.set_vec("u_uvScale", (1.0, 1.0))
            for mesh, side in self.walls:
                mesh.draw(self.wall_mat[side], rl.matrix_identity())
            return
        assets.wood.set_vec("u_uvScale", (WOOD_TILING, WOOD_TILING))
        for mesh, side in self.meshes:
            mesh.draw(self.materials[side], rl.matrix_identity())
        assets.wood.set_vec("u_uvScale", (1.0, 1.0))
        for mesh, side in self.walls:
            mesh.draw(self.wall_mat[side], rl.matrix_identity())

    def draw_transparent(self, assets, state: BattleState | None = None, water=None) -> None:
        """Draw translucent custom arena elements (water, ice/crystal, aurora, mist); pickups are drawn by render/skill_fx.py (19.6)."""
        if self.custom_model is None or not self._trans_meshes:
            return
        aw = getattr(assets, "arena_water", None)
        if self._water_style is not None and aw is not None and aw.valid:
            aw.set_vec("u_waterColor", self._water_style["color"])
            aw.set_float("u_waterAlpha", self._water_style["alpha"])
            aw.set_vec("u_fadeRange", self._water_style["fade"])
            if water is not None:
                wa, wb = water.shader_payload()
                aw.set_float("u_time", water.time)
                aw.set_int("u_waveCount", len(wa))
                if wa:
                    aw.set_vec4_array("u_waveA", wa, 24)
                    aw.set_vec4_array("u_waveB", wb, 24)
            else:
                aw.set_float("u_time", 0.0)
                aw.set_int("u_waveCount", 0)
        cam = getattr(assets, "camera", None)
        if cam is not None:
            px, py, pz = cam.position.x, cam.position.y, cam.position.z
            ordered = sorted(
                self._trans_meshes,
                key=lambda item: (item[1][0] - px) ** 2 + (item[1][1] - py) ** 2 + (item[1][2] - pz) ** 2,
                reverse=True,
            )
        else:
            ordered = self._trans_meshes
        xform = self.custom_model.transform
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        rl.rl_disable_backface_culling()
        for i, _center in ordered:
            m_idx = self.custom_model.meshMaterial[i]
            C.DrawMesh(self.custom_model.meshes[i], self.custom_model.materials[m_idx], xform)
        rl.rl_enable_backface_culling()
        rl.end_blend_mode()

    def unload(self) -> None:
        if self.custom_model is not None:
            if self._owns_custom_model:
                for idx, orig_sh in self._swapped_shaders:
                    self.custom_model.materials[idx].shader = orig_sh
                self._swapped_shaders.clear()
                C.UnloadModel(self.custom_model)
            self.custom_model = None
        self._owns_custom_model = False
        self._opaque_meshes = []
        self._trans_meshes = []
        for mesh, _side in self.meshes + self.walls:
            mesh.unload()
        self.meshes = []
        self.walls = []
        if self.inlay is not None:
            rl.unload_texture(self.inlay)
            self.inlay = None
        # Materials only reference RenderAssets textures, so they are not unloaded here.
