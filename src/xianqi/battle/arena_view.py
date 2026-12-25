"""General test arena (CLAUDE.md 13.5).

A 32 m x 32 m floating wooden plateau, split into a rosewood half and an ebony
half like the board, inlaid with gold markings and floating over the selected
battlefield (sea / sky / lava, Section 12.1). It is lit by the board spotlight,
re-centred and raised over the arena so the fighters cast real shadows.

Implements the `render.world.Layer` protocol (draw_depth / draw_opaque /
draw_transparent). Used for every Arena until the three Section 4 arenas exist.
"""

from __future__ import annotations


import copy
import json
import os
import struct
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config
from ..game.arena import Arena
from ..game.pieces import Side
from ..render.assets import INLAY_GOLD, _blend_separate, build_box
from ..render.environment import Env
from ..render.gl import MeshData, render_to_texture
from .barrier_band import BarrierHoloBand, DEFAULT_BARRIER_COLOR, extract_barrier_profile
from .state import BattleState

ARENA_SIZE = 32.0
HALF = ARENA_SIZE / 2.0
THICKNESS = 1.2
SPAWN_OFFSET = 2.2          # fighters start at x = -/+ 2.2 m (close-quarters duel)
SPOT_HEIGHT = 22.0          # spotlight raised so its cone covers the arena
WOOD_TILING = 4.0           # wood grain repeats across the 32 m slab
PPU = 64.0                  # inlay texture pixels per metre

TEAM_RING = {Side.RED: (255, 42, 75), Side.BLACK: (0, 229, 255)}

WATER_STYLES = {
    "Trans_Hydro_Pool": {"color": (0.06, 0.54, 0.78), "alpha": 0.56, "fade": (90.0, 100.0), "full": False},
    "Trans_Tidal_Delta_Water": {"color": (0.04, 0.48, 0.62), "alpha": 0.62, "fade": (28.0, 44.0), "full": True},
    "Trans_Abyss_Trench_Water": {"color": (0.03, 0.38, 0.40), "alpha": 0.66, "fade": (28.0, 44.0), "full": True},
}


# Flat see-through shells that read as blocks of teal glass in Scarred Land's sea arena (the upright
# panels over the diagonal trenches and the dome over the centre pool): the real water shows instead.
HIDDEN_TRANS = {"Trans_Trench_BioVeil", "Trans_Sonar_Dome"}


def _partition_arena_meshes(m, gltf_mats_or_path, aw, pbr_sh=None, mat_props=None, glow_sh=None, lava_sh=None, barrier_sh=None) -> dict:
    """Separate opaque vs translucent meshes, attach Arena PBR / Glow-Trans / Lava-Pit / Barrier shaders, and swap custom water shader."""
    blend_mats: set[int] = set()
    water_mats: dict[int, dict] = {}
    glow_mats: dict[int, dict] = {}
    lava_mats: dict[int, int] = {}
    obelisk_beam_mats: set[int] = set()
    barrier_mats: dict[int, tuple[float, float, float]] = {}
    barrier_frame_mats: set[int] = set()
    hidden_mats: set[int] = set()
    exact_map = False
    try:
        if isinstance(gltf_mats_or_path, str):
            with open(gltf_mats_or_path, "rb") as f:
                f.read(12)
                clen, _ = struct.unpack("<II", f.read(8))
                gltf = json.loads(f.read(clen))
            gltf_mats = gltf.get("materials", [])
        else:
            gltf_mats = gltf_mats_or_path or []
        exact_map = len(gltf_mats) > 0 and m.materialCount in (len(gltf_mats), len(gltf_mats) + 1)
        mat_offset = (m.materialCount - len(gltf_mats)) if exact_map else 0
        for idx, mat_def in enumerate(gltf_mats):
            rl_idx = idx + mat_offset
            alpha = mat_def.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])[3]
            if mat_def.get("alphaMode") == "BLEND" or alpha < 0.99:
                blend_mats.add(rl_idx)
            m_name = mat_def.get("name", "")
            if m_name in HIDDEN_TRANS:
                hidden_mats.add(rl_idx)
            elif m_name in WATER_STYLES:
                water_mats[rl_idx] = WATER_STYLES[m_name]
            elif m_name == "Trans_Sky_Obelisk_Beam":
                obelisk_beam_mats.add(rl_idx)
                # Horizon_Planet_Ring_B shares this material and looks awesome with glow_trans
                glow_mats[rl_idx] = {"emissive": (0.75, 1.55, 2.05), "pulse": 1.6, "rim": 2.0}
            elif m_name == "Trans_Orrery_Sun":
                glow_mats[rl_idx] = {"emissive": (2.25, 1.32, 0.16), "pulse": 2.1, "rim": 1.8}
            elif m_name == "Trans_Astrolabe_Ring":
                glow_mats[rl_idx] = {"emissive": (1.85, 1.45, 0.48), "pulse": 1.4, "rim": 2.0}
            elif m_name == "Trans_Time_Fracture_Shard":
                # Dreamcore opalescent lavender-pearl crystal shards & horizon star halo
                glow_mats[rl_idx] = {"emissive": (0.96, 0.72, 1.38), "pulse": 1.8, "rim": 1.85}
            elif m_name == "Trans_Gravity_Lens_Dome":
                # Soft pearlescent rose-peach crater veil
                glow_mats[rl_idx] = {"emissive": (1.18, 0.84, 0.98), "pulse": 1.4, "rim": 2.1}
            elif m_name == "Trans_Ice_Crystal_Spire":
                # Sparkling opalescent glacial crystal spires in Sky Riverside
                glow_mats[rl_idx] = {"emissive": (0.58, 1.24, 1.52), "pulse": 1.7, "rim": 1.75}
            elif m_name == "Trans_Aurora_GreenCyan":
                # Luminous dreamy mint-cyan aurora ribbon in Sky Riverside
                glow_mats[rl_idx] = {"emissive": (0.34, 1.32, 1.10), "pulse": 1.2, "rim": 1.5}
            elif m_name == "Trans_Aurora_Violet":
                # Luminous dreamy pastel-violet aurora ribbon in Sky Riverside
                glow_mats[rl_idx] = {"emissive": (0.96, 0.58, 1.42), "pulse": 1.35, "rim": 1.5}
            elif m_name == "Trans_Maelstrom_Ring":
                # Soft sonar rings turning over Scarred Land's centre pool
                glow_mats[rl_idx] = {"emissive": (0.20, 0.95, 1.10), "pulse": 1.5, "rim": 1.8}
            elif m_name == "Molten_Lava":
                lava_mats[rl_idx] = 0
            elif m_name == "Magma_Crack":
                lava_mats[rl_idx] = 1
            elif m_name == "Lava_Ember":
                lava_mats[rl_idx] = 2
            elif m_name in ("Brazier_Flame", "brass_diya_lantern_flame"):
                glow_mats[rl_idx] = {"emissive": (2.65, 1.15, 0.18), "pulse": 5.4, "rim": 1.35}
            elif "trans_arena_encasement" in m_name.lower():
                em_fac = mat_def.get("emissiveFactor")
                bc_fac = mat_def.get("pbrMetallicRoughness", {}).get("baseColorFactor", [0.18, 0.90, 1.0, 0.13])
                src_col = em_fac if (em_fac and sum(em_fac) > 0.05) else bc_fac
                barrier_mats[rl_idx] = (float(src_col[0]), float(src_col[1]), float(src_col[2]))
            elif "encasement_rail_glow" in m_name.lower() or "encasement_corner_metal" in m_name.lower():
                barrier_frame_mats.add(rl_idx)
            elif "jelly" in m_name.lower():
                is_tent = "tent" in m_name.lower()
                em_fac = mat_def.get("emissiveFactor", [0.22, 0.88, 1.0])
                gain = 3.25 if is_tent else 4.85
                glow_mats[rl_idx] = {
                    "emissive": (float(em_fac[0]) * gain, float(em_fac[1]) * gain, float(em_fac[2]) * gain),
                    "pulse": 2.6 if not is_tent else 3.2,
                    "rim": 1.35 if not is_tent else 1.75,
                }
    except Exception:
        mat_offset = 0

    water_style = None
    replaces_outer_water = False
    orig_shaders: list[tuple[int, object]] = []
    water_mat_indices: list[int] = []
    pbr_mat_indices: list[int] = []
    glow_mat_indices: list[int] = []
    lava_mat_indices: list[int] = []
    if exact_map and water_mats:
        for idx, style in water_mats.items():
            water_style = style
            if style["full"]:
                replaces_outer_water = True
            water_mat_indices.append(idx)
            if aw is not None and aw.valid:
                orig_shaders.append((idx, m.materials[idx].shader))
                m.materials[idx].shader = aw.shader

    if exact_map and lava_mats and lava_sh is not None and lava_sh.valid:
        for idx in lava_mats:
            if idx in water_mats:
                continue
            orig_shaders.append((idx, m.materials[idx].shader))
            m.materials[idx].shader = lava_sh.shader
            lava_mat_indices.append(idx)

    if exact_map and glow_mats and glow_sh is not None and glow_sh.valid:
        for idx in glow_mats:
            if idx in water_mats or idx in lava_mats:
                continue
            orig_shaders.append((idx, m.materials[idx].shader))
            m.materials[idx].shader = glow_sh.shader
            glow_mat_indices.append(idx)

    barrier_mat_indices: list[int] = []
    if exact_map and barrier_mats and barrier_sh is not None and barrier_sh.valid:
        for idx in barrier_mats:
            if idx in water_mats or idx in lava_mats or idx in glow_mats:
                continue
            orig_shaders.append((idx, m.materials[idx].shader))
            m.materials[idx].shader = barrier_sh.shader
            barrier_mat_indices.append(idx)

    if pbr_sh is not None and pbr_sh.valid:
        for rl_idx in range(m.materialCount):
            if rl_idx in water_mats or rl_idx in blend_mats or rl_idx in lava_mats or rl_idx in glow_mats:
                continue
            orig_shaders.append((rl_idx, m.materials[rl_idx].shader))
            m.materials[rl_idx].shader = pbr_sh.shader
            pbr_mat_indices.append(rl_idx)

    # Store per-material PBR properties keyed by rl_idx so draw_opaque binds exact uniforms
    rl_mat_props: dict[int, dict] = {}
    if mat_props:
        for idx, props in enumerate(mat_props):
            rl_mat_props[idx + mat_offset] = props

    opaque_meshes: list[int] = []
    barrier_opaque_meshes: list[int] = []
    trans_meshes: list[tuple[int, tuple[float, float, float]]] = []
    barrier_mesh_idx = -1
    barrier_color = DEFAULT_BARRIER_COLOR
    barrier_y_min = -0.12
    barrier_y_max = 3.10
    for i in range(m.meshCount):
        m_idx = m.meshMaterial[i]
        if exact_map and m_idx in hidden_mats:
            continue
        mat = m.materials[m_idx]
        if exact_map and m_idx in barrier_mats and barrier_mesh_idx < 0:
            barrier_mesh_idx = i
            barrier_color = barrier_mats[m_idx]
            bb_b = C.GetMeshBoundingBox(m.meshes[i])
            barrier_y_min = float(bb_b.min.y)
            barrier_y_max = float(bb_b.max.y)
        is_trans = (mat.maps[0].color.a < 255) or (exact_map and m_idx in blend_mats)
        if is_trans:
            bb = C.GetMeshBoundingBox(m.meshes[i])
            cx = (bb.min.x + bb.max.x) * 0.5
            cy = (bb.min.y + bb.max.y) * 0.5
            cz = (bb.min.z + bb.max.z) * 0.5
            # Replace the 6 stubby Sky Palace obelisk beam cones (y=5.6..11.1 inside arena) with full
            # sky-piercing volumetric light beams, while keeping Horizon_Planet_Ring_B (z=-34, y=14.5)!
            if exact_map and m_idx in obelisk_beam_mats and cy < 12.0 and abs(cx) < 13.0 and abs(cz) < 12.0:
                continue
            trans_meshes.append((i, (cx, cy, cz)))
        elif exact_map and m_idx in barrier_frame_mats:
            barrier_opaque_meshes.append(i)
        else:
            opaque_meshes.append(i)
    opaque_meshes.sort(key=lambda idx: m.meshMaterial[idx])
    barrier_opaque_meshes.sort(key=lambda idx: m.meshMaterial[idx])

    return {
        "model": m,
        "opaque": opaque_meshes,
        "barrier_opaque": barrier_opaque_meshes,
        "trans": trans_meshes,
        "water_style": water_style,
        "replaces_outer_water": replaces_outer_water,
        "water_mat_indices": water_mat_indices,
        "pbr_mat_indices": pbr_mat_indices,
        "glow_mat_indices": glow_mat_indices,
        "glow_props": glow_mats,
        "lava_mat_indices": lava_mat_indices,
        "lava_modes": lava_mats,
        "mat_props": rl_mat_props,
        "orig_shaders": orig_shaders,
        "barrier_mesh_idx": barrier_mesh_idx,
        "barrier_mat_indices": barrier_mat_indices,
        "barrier_color": barrier_color,
        "barrier_y_range": (barrier_y_min, barrier_y_max),
    }


def _decode_arena_img(item: tuple[str, tuple[bytes, bytes]]):
    tex_key, (ext, data) = item
    buf = ffi.from_buffer("unsigned char[]", data)
    img = C.LoadImageFromMemory(ext, buf, len(data))
    return tex_key, img


def prepare_arena_cpu(slug: str, env_val: str, existing_tex_keys: set[str] | frozenset[str] = frozenset(),
                      parallel_decode: bool = True) -> dict | None:
    """Parse, compact geometry, and CPU-decode baseColor textures for one arena GLB (no GL calls)."""
    model_path = os.path.join(config.ASSET_DIR, "models", f"arena_{slug}_{env_val}.glb")
    if not os.path.exists(model_path):
        return None
    with open(model_path, "rb") as f:
        hdr = f.read(20)
        if len(hdr) < 20 or hdr[:4] != b"glTF":
            raise ValueError(f"Not glTF binary: {model_path}")
        jlen = struct.unpack_from("<I", hdr, 12)[0]
        j = json.loads(f.read(jlen).decode("utf-8"))
        f.read(8)
        bin_start = 28 + jlen
        bviews = j.get("bufferViews", [])
        imgs = j.get("images", [])
        texs = j.get("textures", [])
        mats = j.get("materials", [])
        orig_mats = copy.deepcopy(mats)

        mat_albedo_keys: list[str | None] = []
        mat_tex_slots: list[tuple[str | None, str | None, str | None, str | None]] = []
        mat_props: list[dict] = []
        pending_raw: dict[str, tuple[bytes, bytes]] = {}

        def _extract_tex(tinfo):
            if not tinfo or "index" not in tinfo:
                return None
            src = texs[tinfo["index"]].get("source")
            if src is None:
                return None
            im = imgs[src]
            bvi = im.get("bufferView")
            if bvi is None:
                return None
            bv = bviews[bvi]
            f.seek(bin_start + bv["byteOffset"])
            raw = f.read(bv["byteLength"])
            nm = im.get("name") or f"{slug}_{env_val}_{src}"
            tk = f"{nm}:{len(raw)}:{zlib.crc32(raw):08x}"
            if tk not in existing_tex_keys and tk not in pending_raw:
                ext = b".jpg" if "jpeg" in im.get("mimeType", "") else b".png"
                pending_raw[tk] = (ext, raw)
            return tk

        for mat in mats:
            pbr = mat.get("pbrMetallicRoughness", {})
            alb_k = _extract_tex(pbr.get("baseColorTexture"))
            mr_k = _extract_tex(pbr.get("metallicRoughnessTexture"))
            nrm_k = _extract_tex(mat.get("normalTexture"))
            em_k = _extract_tex(mat.get("emissiveTexture"))
            mat_albedo_keys.append(alb_k)
            mat_tex_slots.append((alb_k, mr_k, nrm_k, em_k))
            em_fac = mat.get("emissiveFactor", [0.0, 0.0, 0.0])
            em_str = float(mat.get("extensions", {}).get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0))
            em_rgb = (float(em_fac[0]) * em_str, float(em_fac[1]) * em_str, float(em_fac[2]) * em_str)
            m_name = mat.get("name", "")
            if m_name == "Sky_Planet_GoldAmber":
                # Rich molten golden-yellow glowing planet in Sky Imperial Palace
                em_rgb = (1.35, 0.78, 0.10)
            elif m_name == "Sea_Biolum_Coral":
                # Vivid self-luminous aqua pillar pearls & coral without flooding the arena floor
                em_rgb = (0.45, 2.85, 2.95)
            elif m_name == "Star_Core_Fracture":
                # Soft luminous dreamcore pearl-peach moon/star sphere on the Sky scarred_land horizon
                em_rgb = (1.14, 0.88, 0.82)
            mat_props.append({
                "name": m_name,
                "has_albedo": 1 if alb_k is not None else 0,
                "has_mr": 1 if mr_k is not None else 0,
                "has_normal": 1 if nrm_k is not None else 0,
                "has_emissive": 1 if em_k is not None else 0,
                "metallic": float(pbr.get("metallicFactor", 0.15)),
                "roughness": float(pbr.get("roughnessFactor", 0.68)),
                "emissive": em_rgb,
            })
            mat.pop("normalTexture", None)
            mat.pop("emissiveTexture", None)
            mat.pop("occlusionTexture", None)
            pbr.pop("baseColorTexture", None)
            pbr.pop("metallicRoughnessTexture", None)

        # Strip extra vertex color sets (COLOR_1, COLOR_2, ...) so Raylib's cgltf loader
        # never emits "WARNING: MODEL: [...] Colors attribute data already loaded".
        for mesh_d in j.get("meshes", []):
            for prim in mesh_d.get("primitives", []):
                attrs = prim.get("attributes")
                if attrs:
                    for extra_c in [k for k in list(attrs.keys()) if k.startswith("COLOR_") and k != "COLOR_0"]:
                        attrs.pop(extra_c, None)

        used_bvs = sorted({acc["bufferView"] for acc in j.get("accessors", []) if "bufferView" in acc})
        used_set = set(used_bvs)
        chunks = []
        offset = 0
        for bv_i in used_bvs:
            bv = bviews[bv_i]
            f.seek(bin_start + bv["byteOffset"])
            length = bv["byteLength"]
            chunks.append(f.read(length))
            bv["byteOffset"] = offset
            pad = (4 - (length % 4)) % 4
            if pad:
                chunks.append(b"\x00" * pad)
            offset += length + pad
        for bv_i, bv in enumerate(bviews):
            if bv_i not in used_set:
                bv["byteOffset"] = 0
                bv["byteLength"] = 0
        j.pop("images", None)
        j.pop("textures", None)
        if j.get("buffers"):
            j["buffers"][0]["byteLength"] = max(4, offset)
        geom_blob = b"".join(chunks) or b"\x00\x00\x00\x00"

    jbytes = json.dumps(j).encode("utf-8")
    if len(jbytes) % 4 != 0:
        jbytes += b" " * (4 - (len(jbytes) % 4))
    total_len = 12 + 8 + len(jbytes) + 8 + len(geom_blob)
    glb_bytes = b"".join((
        struct.pack("<4sII", b"glTF", 2, total_len),
        struct.pack("<I4s", len(jbytes), b"JSON"),
        jbytes,
        struct.pack("<I4s", len(geom_blob), b"BIN\x00"),
        geom_blob,
    ))

    decoded_images: list[tuple[str, object]] = []
    if pending_raw:
        if parallel_decode and len(pending_raw) > 1:
            with ThreadPoolExecutor(max_workers=min(8, len(pending_raw))) as ex:
                decoded_images = list(ex.map(_decode_arena_img, pending_raw.items()))
        else:
            decoded_images = [_decode_arena_img(item) for item in pending_raw.items()]

    return {
        "slug": slug,
        "env_val": env_val,
        "glb_bytes": glb_bytes,
        "orig_mats": orig_mats,
        "mat_albedo_keys": [k for slots in mat_tex_slots for k in slots if k is not None],
        "mat_tex_slots": mat_tex_slots,
        "mat_props": mat_props,
        "decoded_images": decoded_images,
    }


def upload_arena_texture(assets, tex_key: str, img) -> None:
    """Upload one CPU-decoded arena Image to VRAM on RenderAssets._arena_textures."""
    tex_cache = getattr(assets, "_arena_textures", None)
    if tex_cache is None or tex_key in tex_cache:
        C.UnloadImage(img)
        return
    tex = C.LoadTextureFromImage(img)
    rl.gen_texture_mipmaps(tex)
    C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
    # Raylib's TEXTURE_FILTER_ANISOTROPIC_16X only sets GL_TEXTURE_MAX_ANISOTROPY_EXT and leaves
    # MIN/MAG at GL_NEAREST unless TEXTURE_FILTER_TRILINEAR is applied first!
    C.SetTextureFilter(tex, C.TEXTURE_FILTER_TRILINEAR)
    C.SetTextureFilter(tex, C.TEXTURE_FILTER_ANISOTROPIC_16X)
    tex_cache[tex_key] = tex
    C.UnloadImage(img)


def finalize_arena_model(assets, cpu_data: dict) -> dict:
    """Upload remaining textures + compacted geometry GLB to VRAM and cache bundle."""
    bundle_cache = getattr(assets, "_arena_bundles", None)
    key = (cpu_data["slug"], cpu_data["env_val"])
    if bundle_cache is not None and key in bundle_cache:
        for _tk, img in cpu_data["decoded_images"]:
            C.UnloadImage(img)
        cpu_data["decoded_images"].clear()
        return bundle_cache[key]

    tex_cache = getattr(assets, "_arena_textures", None)
    local_textures: dict[str, object] = {}
    for tex_key, img in cpu_data["decoded_images"]:
        if tex_cache is not None:
            upload_arena_texture(assets, tex_key, img)
        else:
            if tex_key not in local_textures:
                tex = C.LoadTextureFromImage(img)
                rl.gen_texture_mipmaps(tex)
                C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
                C.SetTextureFilter(tex, C.TEXTURE_FILTER_TRILINEAR)
                C.SetTextureFilter(tex, C.TEXTURE_FILTER_ANISOTROPIC_16X)
                local_textures[tex_key] = tex
            C.UnloadImage(img)
    cpu_data["decoded_images"].clear()
    tex_map = tex_cache if tex_cache is not None else local_textures

    # Windows can't reopen a NamedTemporaryFile that is still open: close it first and let
    # the context manager delete it afterwards (delete_on_close=False, Python 3.12).
    with tempfile.NamedTemporaryFile(suffix=".glb", delete_on_close=False) as tf:
        tf.write(cpu_data["glb_bytes"])
        tf.close()
        m = C.LoadModel(tf.name.encode())

    orig_mats = cpu_data["orig_mats"]
    offset = (m.materialCount - len(orig_mats)) if orig_mats and m.materialCount in (len(orig_mats), len(orig_mats) + 1) else 0
    for idx, (alb_k, mr_k, nrm_k, em_k) in enumerate(cpu_data.get("mat_tex_slots", ())):
        mat = m.materials[idx + offset]
        if alb_k is not None and alb_k in tex_map:
            mat.maps[rl.MATERIAL_MAP_ALBEDO].texture = tex_map[alb_k]
        if mr_k is not None and mr_k in tex_map:
            mat.maps[rl.MATERIAL_MAP_METALNESS].texture = tex_map[mr_k]
        if nrm_k is not None and nrm_k in tex_map:
            mat.maps[rl.MATERIAL_MAP_NORMAL].texture = tex_map[nrm_k]
        if em_k is not None and em_k in tex_map:
            mat.maps[rl.MATERIAL_MAP_EMISSION].texture = tex_map[em_k]

    bundle = _partition_arena_meshes(
        m, orig_mats, getattr(assets, "arena_water", None),
        pbr_sh=getattr(assets, "arena_pbr", None),
        mat_props=cpu_data.get("mat_props"),
        glow_sh=getattr(assets, "glow_trans", None),
        lava_sh=getattr(assets, "lava_pit", None),
        barrier_sh=getattr(assets, "barrier_build", None),
    )
    bundle["tex_keys"] = frozenset(k for k in cpu_data.get("mat_albedo_keys", ()) if k is not None)
    if bundle_cache is not None:
        bundle_cache[key] = bundle
    return bundle


def unload_env_arena_resources(
    assets,
    env_val: str,
    keep_arena_keys: set[tuple[str, str]] | frozenset[tuple[str, str]] = frozenset(),
    keep_backdrop_keys: set | frozenset = frozenset(),
    keep_light_keys: set[tuple[str, str]] | frozenset[tuple[str, str]] = frozenset(),
) -> None:
    """Release arena models, backdrops, lights, and unreferenced textures for a preview-only environment."""
    bundle_cache = getattr(assets, "_arena_bundles", None)
    if bundle_cache:
        drop_keys = [k for k in list(bundle_cache) if k[1] == env_val and k not in keep_arena_keys]
        for k in drop_keys:
            bundle = bundle_cache.pop(k)
            m = bundle["model"]
            for idx, orig_sh in bundle.get("orig_shaders", ()):
                m.materials[idx].shader = orig_sh
            for i in range(m.materialCount):
                for mslot in (
                    rl.MATERIAL_MAP_ALBEDO,
                    rl.MATERIAL_MAP_METALNESS,
                    rl.MATERIAL_MAP_NORMAL,
                    rl.MATERIAL_MAP_EMISSION,
                ):
                    if m.materials[i].maps[mslot].texture.id > 1:
                        m.materials[i].maps[mslot].texture.id = 0
            C.UnloadModel(m)
        if drop_keys:
            tex_cache = getattr(assets, "_arena_textures", None)
            if tex_cache:
                still_used: set[str] = set()
                for b in bundle_cache.values():
                    still_used.update(b.get("tex_keys", ()))
                # Only drop textures when every remaining bundle tracks its tex_keys cleanly
                if all("tex_keys" in b for b in bundle_cache.values()):
                    for tk in [t for t in list(tex_cache) if t not in still_used]:
                        C.UnloadTexture(tex_cache.pop(tk))

    bd_cache = getattr(assets, "_backdrop_bundles", None)
    if bd_cache:
        for k in [k for k in list(bd_cache) if isinstance(k, tuple) and len(k) == 2 and k[0] != "board" and k[1] == env_val and k not in keep_backdrop_keys]:
            bdl = bd_cache.pop(k)
            for part_key in ("static", "rot"):
                bm = bdl.get(part_key)
                if bm is not None:
                    for idx, orig_sh in bm.get("orig_shaders", ()):
                        bm["model"].materials[idx].shader = orig_sh
                    C.UnloadModel(bm["model"])

    lt_cache = getattr(assets, "_arena_light_models", None)
    if lt_cache:
        for k in [k for k in list(lt_cache) if isinstance(k, tuple) and len(k) == 2 and k[1] == env_val and k not in keep_light_keys]:
            part = lt_cache.pop(k)
            if part is not None:
                for idx, orig_sh in part.get("orig_shaders", ()):
                    part["model"].materials[idx].shader = orig_sh
                C.UnloadModel(part["model"])


def load_arena_bundle(assets, slug: str, env_val: str) -> dict | None:
    """Load (or return cached) custom 3D arena bundle on RenderAssets._arena_bundles."""
    cache = getattr(assets, "_arena_bundles", None)
    key = (slug, env_val)
    if cache is not None and key in cache:
        bundle = cache[key]
        m = bundle["model"]
        aw = getattr(assets, "arena_water", None)
        if aw is not None and aw.valid:
            for idx in bundle["water_mat_indices"]:
                m.materials[idx].shader = aw.shader
        pbr_sh = getattr(assets, "arena_pbr", None)
        if pbr_sh is not None and pbr_sh.valid:
            for idx in bundle.get("pbr_mat_indices", ()):
                m.materials[idx].shader = pbr_sh.shader
        glow_sh = getattr(assets, "glow_trans", None)
        if glow_sh is not None and glow_sh.valid:
            for idx in bundle.get("glow_mat_indices", ()):
                m.materials[idx].shader = glow_sh.shader
        lava_sh = getattr(assets, "lava_pit", None)
        if lava_sh is not None and lava_sh.valid:
            for idx in bundle.get("lava_mat_indices", ()):
                m.materials[idx].shader = lava_sh.shader
        bar_sh = getattr(assets, "barrier_build", None)
        if bar_sh is not None and bar_sh.valid:
            for idx in bundle.get("barrier_mat_indices", ()):
                m.materials[idx].shader = bar_sh.shader
        return bundle

    preloader = getattr(assets, "_preloader", None)
    if preloader is not None:
        cpu_data = preloader.pop_arena_cpu(slug, env_val)
        if cpu_data is not None:
            return finalize_arena_model(assets, cpu_data)

    existing = frozenset(getattr(assets, "_arena_textures", {}).keys())
    cpu_data = prepare_arena_cpu(slug, env_val, existing_tex_keys=existing)
    if cpu_data is None:
        return None
    return finalize_arena_model(assets, cpu_data)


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
        self._barrier_opaque_meshes: list[int] = []
        self._trans_meshes: list[tuple[int, tuple[float, float, float]]] = []
        self._water_style: dict | None = None
        self._swapped_shaders: list[tuple[int, object]] = []
        self.replaces_outer_water: bool = False
        self._barrier_mesh_idx: int = -1
        self._barrier_color: tuple[float, float, float] = DEFAULT_BARRIER_COLOR
        self._barrier_y_range: tuple[float, float] = (-0.12, 3.10)
        self.barrier_build_progress: float = 1.0
        self.barrier_holo_alpha: float = 1.0
        barrier_profile = None
        barrier_color = DEFAULT_BARRIER_COLOR

        # Check for specialized 3D arena maps across all battlefields (sea, sky, lava)
        if e is not None and a is not None:
            slug = "scarred_land" if a is Arena.BATTLE_SCARRED_LAND else a.value
            had_cache = getattr(assets, "_arena_bundles", None) is not None
            bundle = load_arena_bundle(assets, slug, e.value)
            if bundle is not None:
                self.custom_model = bundle["model"]
                self._opaque_meshes = bundle["opaque"]
                self._barrier_opaque_meshes = bundle.get("barrier_opaque", [])
                self._trans_meshes = bundle["trans"]
                self._water_style = bundle["water_style"]
                self._mat_props = bundle.get("mat_props", {})
                self._glow_props = bundle.get("glow_props", {})
                self._lava_modes = bundle.get("lava_modes", {})
                self.replaces_outer_water = bundle["replaces_outer_water"]
                barrier_color = bundle.get("barrier_color", DEFAULT_BARRIER_COLOR)
                self._barrier_color = barrier_color
                self._barrier_y_range = bundle.get("barrier_y_range", (-0.12, 3.10))
                b_idx = bundle.get("barrier_mesh_idx", -1)
                self._barrier_mesh_idx = b_idx
                if b_idx >= 0:
                    barrier_profile = extract_barrier_profile(self.custom_model, b_idx)
                self._owns_custom_model = not had_cache
                if self._owns_custom_model:
                    self._swapped_shaders = list(bundle["orig_shaders"])

        self.barrier_band = BarrierHoloBand(fonts, profile=barrier_profile, color=barrier_color, assets=assets)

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
        for _mesh, side in self.meshes:
            wood = "plateau_red" if side is Side.RED else "plateau_black"
            m = rl.load_material_default()
            m.shader = assets.wood.shader
            m.maps[rl.MATERIAL_MAP_ALBEDO].texture = assets.wood_tex[wood]
            m.maps[rl.MATERIAL_MAP_METALNESS].texture = self.inlay
            m.maps[rl.MATERIAL_MAP_NORMAL].texture = assets.wood_nrm[wood]
            self.materials[side] = m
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

    def _barrier_frame_xform(self):
        """Return model transform for barrier rails/pylons scaled upward from the ground during intro."""
        xform = self.custom_model.transform
        prog = max(0.0, min(1.0, float(self.barrier_build_progress)))
        if prog >= 0.999:
            return xform
        y0 = float(self._barrier_y_range[0])
        sy = max(0.02, prog)
        grow = rl.matrix_multiply(
            rl.matrix_translate(0.0, -y0, 0.0),
            rl.matrix_multiply(rl.matrix_scale(1.0, sy, 1.0), rl.matrix_translate(0.0, y0, 0.0)),
        )
        return rl.matrix_multiply(grow, xform)

    # -- Layer protocol ------------------------------------------------------------
    def draw_depth(self, assets) -> None:
        if self.custom_model is not None:
            xform = self.custom_model.transform
            for i in self._opaque_meshes:
                C.DrawMesh(self.custom_model.meshes[i], assets.depth_mat, xform)
            if self._barrier_opaque_meshes and self.barrier_build_progress > 0.02:
                bxform = self._barrier_frame_xform()
                for i in self._barrier_opaque_meshes:
                    C.DrawMesh(self.custom_model.meshes[i], assets.depth_mat, bxform)
            return
        for mesh, _side in self.meshes + self.walls:
            mesh.draw(assets.depth_mat, rl.matrix_identity())

    def draw_opaque(self, assets, t: float = 0.0) -> None:
        if self.custom_model is not None:
            xform = self.custom_model.transform
            pbr_sh = getattr(assets, "arena_pbr", None)
            use_pbr = pbr_sh is not None and pbr_sh.valid
            lava_sh = getattr(assets, "lava_pit", None)
            lava_modes = getattr(self, "_lava_modes", {})
            use_lava = lava_sh is not None and lava_sh.valid and bool(lava_modes)
            if use_lava:
                lava_sh.set_float("u_time", t)
                lava_sh.set_vec("u_viewPos", assets.cam_view_pos)
                lava_sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
                lava_sh.set_int("u_quality", int(getattr(assets, "quality_tier", 2)))
            glow_sh = getattr(assets, "glow_trans", None)
            glow_props = getattr(self, "_glow_props", {})
            use_glow = glow_sh is not None and glow_sh.valid and bool(glow_props)
            if use_glow:
                glow_sh.set_vec("u_viewPos", assets.cam_view_pos)
                glow_sh.set_float("u_time", t)
                glow_sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
            props_map = getattr(self, "_mat_props", {})
            last_m = -1
            for i in self._opaque_meshes:
                m_idx = self.custom_model.meshMaterial[i]
                if m_idx != last_m:
                    last_m = m_idx
                    if use_lava and m_idx in lava_modes:
                        lava_sh.set_int("u_flowMode", lava_modes[m_idx])
                    elif use_glow and m_idx in glow_props:
                        gp = glow_props[m_idx]
                        glow_sh.set_vec("u_emissiveFactor", gp["emissive"])
                        glow_sh.set_float("u_pulseSpeed", gp["pulse"])
                        glow_sh.set_float("u_rimPower", gp["rim"])
                    elif use_pbr:
                        pr = props_map.get(m_idx)
                        if pr is not None:
                            pbr_sh.set_int("u_hasAlbedoMap", pr["has_albedo"])
                            pbr_sh.set_int("u_hasMRMap", pr["has_mr"])
                            pbr_sh.set_int("u_hasNormalMap", pr["has_normal"])
                            pbr_sh.set_int("u_hasEmissiveMap", pr["has_emissive"])
                            pbr_sh.set_float("u_metallic", pr["metallic"])
                            pbr_sh.set_float("u_roughness", pr["roughness"])
                            pbr_sh.set_vec("u_emissiveFactor", pr["emissive"])
                        else:
                            pbr_sh.set_int("u_hasAlbedoMap", 0)
                            pbr_sh.set_int("u_hasMRMap", 0)
                            pbr_sh.set_int("u_hasNormalMap", 0)
                            pbr_sh.set_int("u_hasEmissiveMap", 0)
                            pbr_sh.set_float("u_metallic", 0.15)
                            pbr_sh.set_float("u_roughness", 0.68)
                            pbr_sh.set_vec("u_emissiveFactor", (0.0, 0.0, 0.0))
                C.DrawMesh(self.custom_model.meshes[i], self.custom_model.materials[m_idx], xform)
            if self._barrier_opaque_meshes and self.barrier_build_progress > 0.005:
                bxform = self._barrier_frame_xform()
                for i in self._barrier_opaque_meshes:
                    m_idx = self.custom_model.meshMaterial[i]
                    if m_idx != last_m:
                        last_m = m_idx
                        if use_pbr:
                            pr = props_map.get(m_idx)
                            if pr is not None:
                                pbr_sh.set_int("u_hasAlbedoMap", pr["has_albedo"])
                                pbr_sh.set_int("u_hasMRMap", pr["has_mr"])
                                pbr_sh.set_int("u_hasNormalMap", pr["has_normal"])
                                pbr_sh.set_int("u_hasEmissiveMap", pr["has_emissive"])
                                pbr_sh.set_float("u_metallic", pr["metallic"])
                                pbr_sh.set_float("u_roughness", pr["roughness"])
                                pbr_sh.set_vec("u_emissiveFactor", pr["emissive"])
                    C.DrawMesh(self.custom_model.meshes[i], self.custom_model.materials[m_idx], bxform)
            return
        assets.wood.set_vec("u_uvScale", (WOOD_TILING, WOOD_TILING))
        for mesh, side in self.meshes:
            mesh.draw(self.materials[side], rl.matrix_identity())
        assets.wood.set_vec("u_uvScale", (1.0, 1.0))
        for mesh, side in self.walls:
            mesh.draw(self.wall_mat[side], rl.matrix_identity())

    def draw_transparent(self, assets, state: BattleState | None = None, water=None, t: float = 0.0) -> None:
        """Draw translucent custom arena elements (water, jellyfish, orrery sun, rings, barrier)."""
        q_tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        if self.custom_model is not None and self._trans_meshes:
            aw = getattr(assets, "arena_water", None)
            if self._water_style is not None and aw is not None and aw.valid:
                aw.set_vec("u_waterColor", self._water_style["color"])
                aw.set_float("u_waterAlpha", self._water_style["alpha"])
                aw.set_vec("u_fadeRange", self._water_style["fade"])
                aw.set_int("u_quality", q_tier)
                aw.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
                if water is not None:
                    max_w = (8, 14, 24, 24)[q_tier]
                    wa, wb = water.shader_payload(max_waves=max_w)
                    aw.set_float("u_time", water.time)
                    aw.set_int("u_waveCount", len(wa))
                    if wa:
                        aw.set_vec4_array("u_waveA", wa, 24)
                        aw.set_vec4_array("u_waveB", wb, 24)
                else:
                    aw.set_float("u_time", 0.0)
                    aw.set_int("u_waveCount", 0)
            glow_sh = getattr(assets, "glow_trans", None)
            glow_props = getattr(self, "_glow_props", {})
            use_glow = glow_sh is not None and glow_sh.valid and bool(glow_props)
            if use_glow:
                glow_sh.set_vec("u_viewPos", assets.cam_view_pos)
                glow_sh.set_float("u_time", t)
                glow_sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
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
            bar_sh = getattr(assets, "barrier_build", None)
            use_bar = bar_sh is not None and bar_sh.valid
            bar_prog = max(0.0, min(1.0, float(self.barrier_build_progress)))
            if use_bar:
                bar_sh.set_vec("u_viewPos", assets.cam_view_pos)
                bar_sh.set_vec("u_color", self._barrier_color)
                bar_sh.set_float("u_time", t)
                bar_sh.set_float("u_buildProgress", bar_prog)
                bar_sh.set_float("u_yMin", float(self._barrier_y_range[0]))
                bar_sh.set_float("u_yMax", float(self._barrier_y_range[1]))
                bar_sh.set_int("u_quality", q_tier)
                bar_sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
            xform = self.custom_model.transform
            rl.rl_draw_render_batch_active()
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            rl.rl_disable_backface_culling()
            for i, _center in ordered:
                if i == self._barrier_mesh_idx and bar_prog <= 0.001:
                    continue
                m_idx = self.custom_model.meshMaterial[i]
                if use_glow and m_idx in glow_props:
                    gp = glow_props[m_idx]
                    glow_sh.set_vec("u_emissiveFactor", gp["emissive"])
                    glow_sh.set_float("u_pulseSpeed", gp["pulse"])
                    glow_sh.set_float("u_rimPower", gp["rim"])
                C.DrawMesh(self.custom_model.meshes[i], self.custom_model.materials[m_idx], xform)
            rl.rl_enable_backface_culling()
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()

        if getattr(self, "barrier_band", None) is not None and self.barrier_holo_alpha > 0.004:
            self.barrier_band.draw(
                t,
                hdr_mode=bool(getattr(assets, "hdr_mode", False)),
                quality_tier=q_tier,
                alpha=self.barrier_holo_alpha,
            )

    def unload(self) -> None:
        if getattr(self, "barrier_band", None) is not None:
            self.barrier_band.unload()
            self.barrier_band = None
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
