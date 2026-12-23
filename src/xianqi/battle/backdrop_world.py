"""Colossal 3D world backdrops, 3D sky dome & drifting backlit atmospheric motes for combat arenas."""

from __future__ import annotations

import json
import math
import os
import random
import struct

import pyray as rl
from raylib import rl as C

from .. import config
from ..game.arena import Arena
from ..render.assets import SKY_SLOT
from ..render.atmosphere import SKY_PALACE_PILLAR_TOPS, AtmospherePreset
from ..render.gl import draw_fullscreen_quad


def _parse_glb_materials(path: str) -> list[dict]:
    try:
        with open(path, "rb") as f:
            hdr = f.read(20)
            if len(hdr) < 20 or hdr[:4] != b"glTF":
                return []
            jlen = struct.unpack_from("<I", hdr, 12)[0]
            j = json.loads(f.read(jlen).decode("utf-8"))
        out = []
        for mat in j.get("materials", []):
            pbr = mat.get("pbrMetallicRoughness", {})
            em = mat.get("emissiveFactor", [0.0, 0.0, 0.0])
            em_str = float(mat.get("extensions", {}).get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0))
            out.append({
                "name": mat.get("name", ""),
                "has_albedo": 1 if "baseColorTexture" in pbr else 0,
                "has_mr": 1 if "metallicRoughnessTexture" in pbr else 0,
                "has_normal": 1 if "normalTexture" in mat else 0,
                "has_emissive": 1 if "emissiveTexture" in mat else 0,
                "metallic": float(pbr.get("metallicFactor", 0.25)),
                "roughness": float(pbr.get("roughnessFactor", 0.60)),
                "emissive": (float(em[0]) * em_str, float(em[1]) * em_str, float(em[2]) * em_str),
            })
        return out
    except Exception:
        return []


def _load_single_backdrop(path: str, sh) -> dict | None:
    if not os.path.exists(path):
        return None
    m = C.LoadModel(path.encode())
    if m.meshCount <= 0:
        return None
    gltf_mats = _parse_glb_materials(path)
    exact = len(gltf_mats) > 0 and m.materialCount in (len(gltf_mats), len(gltf_mats) + 1)
    offset = (m.materialCount - len(gltf_mats)) if exact else 0
    props: dict[int, dict] = {}
    for idx, pr in enumerate(gltf_mats):
        props[idx + offset] = pr
    orig_shaders = []
    if sh is not None and sh.valid:
        for i in range(m.materialCount):
            orig_shaders.append((i, m.materials[i].shader))
            m.materials[i].shader = sh.shader
    # Enable mipmaps + trilinear + 16x anisotropic filtering on embedded backdrop/light textures
    # so distant architecture and horizon silhouettes never shimmer.
    seen_tex: set[int] = set()
    for mi in range(m.materialCount):
        for slot in (C.MATERIAL_MAP_ALBEDO, C.MATERIAL_MAP_METALNESS, C.MATERIAL_MAP_NORMAL, C.MATERIAL_MAP_EMISSION):
            tex = m.materials[mi].maps[slot].texture
            if tex.id > 1 and tex.id not in seen_tex:
                seen_tex.add(tex.id)
                rl.gen_texture_mipmaps(tex)
                C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
                C.SetTextureFilter(tex, C.TEXTURE_FILTER_TRILINEAR)
                C.SetTextureFilter(tex, C.TEXTURE_FILTER_ANISOTROPIC_16X)
    mesh_order = sorted(range(m.meshCount), key=lambda i: m.meshMaterial[i])
    return {
        "model": m,
        "mat_props": props,
        "orig_shaders": orig_shaders,
        "mesh_order": mesh_order,
    }


def load_backdrop_bundle(assets, arena: Arena, env=None) -> dict | None:
    """Load & cache the colossal outer-world static + rotating GLBs for an arena (with optional per-env override)."""
    slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
    env_val = (env.value if hasattr(env, "value") else str(env).lower()) if env is not None else ""
    cache = getattr(assets, "_backdrop_bundles", None)
    if cache is None:
        cache = {}
        assets._backdrop_bundles = cache
    bdir = os.path.join(config.ASSET_DIR, "models", "backdrops")
    env_static = os.path.join(bdir, f"backdrop_{slug}_{env_val}.glb") if env_val else ""
    env_rot = os.path.join(bdir, f"backdrop_{slug}_{env_val}_rot.glb") if env_val else ""
    use_env = bool(env_val and (os.path.exists(env_static) or os.path.exists(env_rot)))
    cache_key = (slug, env_val) if use_env else slug
    if cache_key in cache:
        return cache[cache_key]
    sh = getattr(assets, "backdrop_sh", None)
    if use_env:
        static_m = _load_single_backdrop(env_static, sh)
        rot_m = _load_single_backdrop(env_rot, sh)
    else:
        static_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_{slug}.glb"), sh)
        rot_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_{slug}_rot.glb"), sh)
    if static_m is None and rot_m is None:
        return None
    bundle = {"static": static_m, "rot": rot_m}
    cache[cache_key] = bundle
    return bundle


def load_board_backdrop_bundle(assets, env) -> dict | None:
    """Load & cache the bespoke colossal outer-world static + rotating GLBs for the chessboard."""
    env_val = env.value if hasattr(env, "value") else str(env).lower()
    cache = getattr(assets, "_backdrop_bundles", None)
    if cache is None:
        cache = {}
        assets._backdrop_bundles = cache
    cache_key = ("board", env_val)
    if cache_key in cache:
        return cache[cache_key]
    bdir = os.path.join(config.ASSET_DIR, "models", "backdrops")
    sh = getattr(assets, "backdrop_sh", None)
    static_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_board_{env_val}.glb"), sh)
    rot_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_board_{env_val}_rot.glb"), sh)
    if static_m is None and rot_m is None:
        return None
    bundle = {"static": static_m, "rot": rot_m}
    cache[cache_key] = bundle
    return bundle


def load_board_sanctuary_model(assets, env) -> dict | None:
    """Load & cache the sculpted floating sanctuary undercarriage & corner lanterns for the board."""
    env_val = env.value if hasattr(env, "value") else str(env).lower()
    cache = getattr(assets, "_board_sanctuaries", None)
    if cache is None:
        cache = {}
        assets._board_sanctuaries = cache
    if env_val in cache:
        return cache[env_val]
    path = os.path.join(config.ASSET_DIR, "models", "board", f"board_sanctuary_{env_val}.glb")
    part = _load_single_backdrop(path, getattr(assets, "arena_pbr", None))
    if part is not None:
        m = part["model"]
        seen_tex: set[int] = set()
        for mi in range(m.materialCount):
            for slot in (C.MATERIAL_MAP_ALBEDO, C.MATERIAL_MAP_METALNESS, C.MATERIAL_MAP_NORMAL, C.MATERIAL_MAP_EMISSION):
                tex = m.materials[mi].maps[slot].texture
                if tex.id > 1 and tex.id not in seen_tex:
                    seen_tex.add(tex.id)
                    rl.gen_texture_mipmaps(tex)
                    C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
                    C.SetTextureFilter(tex, C.TEXTURE_FILTER_TRILINEAR)
                    C.SetTextureFilter(tex, C.TEXTURE_FILTER_ANISOTROPIC_16X)
    cache[env_val] = part
    return part


def draw_board_sanctuary_model(assets, part: dict | None, depth_only: bool = False,
                               y_offset: float = 0.0, emissive_boost: float = 1.0,
                               core_emissive: tuple[float, float, float] | None = None) -> None:
    """Draw the sculpted floating sanctuary pedestal & corner lanterns using arena_pbr."""
    if part is None:
        return
    m = part["model"]
    xform = rl.matrix_translate(0.0, y_offset, 0.0) if abs(y_offset) > 1e-4 else rl.matrix_identity()
    if depth_only:
        for i in range(m.meshCount):
            C.DrawMesh(m.meshes[i], assets.depth_mat, xform)
        return
    sh = getattr(assets, "arena_pbr", None)
    use_pbr = sh is not None and sh.valid
    pmap = part["mat_props"]
    order = part.get("mesh_order", range(m.meshCount))
    last_m = -1
    for i in order:
        m_idx = m.meshMaterial[i]
        if use_pbr and m_idx != last_m:
            last_m = m_idx
            pr = pmap.get(m_idx)
            if pr is not None:
                mat_maps = m.materials[m_idx].maps
                sh.set_int("u_hasAlbedoMap", 1 if (pr["has_albedo"] and mat_maps[C.MATERIAL_MAP_ALBEDO].texture.id > 1) else 0)
                sh.set_int("u_hasMRMap", 1 if (pr.get("has_mr", 0) and mat_maps[C.MATERIAL_MAP_METALNESS].texture.id > 1) else 0)
                sh.set_int("u_hasNormalMap", 1 if (pr.get("has_normal", 0) and mat_maps[C.MATERIAL_MAP_NORMAL].texture.id > 1) else 0)
                sh.set_int("u_hasEmissiveMap", 1 if (pr.get("has_emissive", 0) and mat_maps[C.MATERIAL_MAP_EMISSION].texture.id > 1) else 0)
                sh.set_float("u_metallic", pr["metallic"])
                sh.set_float("u_roughness", pr["roughness"])
                em = pr["emissive"]
                is_core = "core" in pr.get("name", "").lower()
                if core_emissive is not None and is_core:
                    em = core_emissive
                elif emissive_boost != 1.0 and (em[0] > 0.01 or em[1] > 0.01 or em[2] > 0.01):
                    boost = emissive_boost if is_core else (1.0 + (emissive_boost - 1.0) * 0.35)
                    em = (em[0] * boost, em[1] * boost, em[2] * boost)
                sh.set_vec("u_emissiveFactor", em)
        C.DrawMesh(m.meshes[i], m.materials[m_idx], xform)


def load_arena_lights_model(assets, env, arena: Arena) -> dict | None:
    """Load & cache themed 3D arena light fixtures (`assets/models/lights/lights_{slug}_{env}.glb`)."""
    slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
    env_val = env.value if hasattr(env, "value") else str(env).lower()
    key = (slug, env_val)
    cache = getattr(assets, "_arena_light_models", None)
    if cache is None:
        cache = {}
        assets._arena_light_models = cache
    if key in cache:
        return cache[key]
    path = os.path.join(config.ASSET_DIR, "models", "lights", f"lights_{slug}_{env_val}.glb")
    part = _load_single_backdrop(path, getattr(assets, "arena_pbr", None))
    if part is not None:
        flame_sh = getattr(assets, "flame_sh", None)
        flame_mats: set[int] = set()
        if flame_sh is not None and flame_sh.valid:
            m = part["model"]
            for m_idx, pr in part["mat_props"].items():
                if "flame" in pr.get("name", "").lower():
                    m.materials[m_idx].shader = flame_sh.shader
                    flame_mats.add(m_idx)
        part["flame_mats"] = flame_mats
    cache[key] = part
    return part


def draw_arena_lights_model(assets, part: dict | None, depth_only: bool = False, t: float = 0.0) -> None:
    """Draw opaque themed 3D light fixtures using arena_pbr (3D fire tongues render in transparent pass)."""
    if part is None:
        return
    m = part["model"]
    xform = rl.matrix_identity()
    flame_mats = part.get("flame_mats", ())
    if depth_only:
        for i in range(m.meshCount):
            if m.meshMaterial[i] in flame_mats:
                continue  # flames don't cast opaque black shadows
            C.DrawMesh(m.meshes[i], assets.depth_mat, xform)
        return
    sh = getattr(assets, "arena_pbr", None)
    use_pbr = sh is not None and sh.valid
    pmap = part["mat_props"]
    order = part.get("mesh_order", range(m.meshCount))
    last_m = -1
    for i in order:
        m_idx = m.meshMaterial[i]
        if m_idx in flame_mats:
            continue
        if use_pbr and m_idx != last_m:
            last_m = m_idx
            pr = pmap.get(m_idx)
            if pr is not None:
                sh.set_int("u_hasAlbedoMap", pr["has_albedo"])
                sh.set_int("u_hasMRMap", 0)
                sh.set_int("u_hasNormalMap", 0)
                sh.set_int("u_hasEmissiveMap", 0)
                sh.set_float("u_metallic", pr["metallic"])
                sh.set_float("u_roughness", pr["roughness"])
                sh.set_vec("u_emissiveFactor", pr["emissive"])
        C.DrawMesh(m.meshes[i], m.materials[m_idx], xform)


def draw_arena_lights_flames(assets, part: dict | None, view_pos, t: float = 0.0) -> None:
    """Draw volumetric translucent 3D flames for arena braziers, censers & war-pyres in transparent pass."""
    if part is None:
        return
    flame_mats = part.get("flame_mats", ())
    flame_sh = getattr(assets, "flame_sh", None)
    if not flame_mats or flame_sh is None or not flame_sh.valid:
        return
    m = part["model"]
    xform = rl.matrix_identity()
    flame_sh.set_float("u_time", t)
    flame_sh.set_vec("u_viewPos", view_pos)
    flame_sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.rl_disable_backface_culling()
    rl.begin_blend_mode(rl.BLEND_ALPHA)
    for i in part.get("mesh_order", range(m.meshCount)):
        m_idx = m.meshMaterial[i]
        if m_idx in flame_mats:
            C.DrawMesh(m.meshes[i], m.materials[m_idx], xform)
    rl.end_blend_mode()
    rl.rl_enable_backface_culling()


def draw_sky_pillar_beams(assets, t: float = 0.0, fade: float = 1.0) -> None:
    """Draw 6 volumetric additive light beams shooting from the Sky Palace obelisk tops up to the sky dome."""
    fade = max(0.0, min(1.0, float(fade)))
    if fade <= 0.005:
        return
    sh = getattr(assets, "light_beam", None)
    mesh = getattr(assets, "sky_beam_mesh", None)
    mat = getattr(assets, "sky_beam_mat", None)
    if sh is None or not sh.valid or mesh is None or mat is None:
        return
    sh.set_vec("u_viewPos", assets.cam_view_pos)
    sh.set_float("u_time", t)
    sh.set_float("u_yMin", 5.60)
    sh.set_float("u_yMax", 195.60)
    sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    rl.rl_disable_backface_culling()
    # Layer 1: Wide soft cyan-azure celestial light shaft
    sh.set_vec("u_beamColor", (0.24, 0.76, 1.00))
    sh.set_vec("u_coreColor", (0.86, 0.95, 1.00))
    sh.set_float("u_beamIntensity", 0.56 * fade)
    for px, py, pz in SKY_PALACE_PILLAR_TOPS:
        xf = rl.matrix_multiply(rl.matrix_scale(0.92, 1.0, 0.92), rl.matrix_translate(px, py - 0.05, pz))
        mesh.draw(mat, xf)
    # Layer 2: Tight blazing white-gold-cyan inner laser core
    sh.set_vec("u_beamColor", (0.52, 0.90, 1.00))
    sh.set_vec("u_coreColor", (1.00, 0.94, 0.74))
    sh.set_float("u_beamIntensity", 0.92 * fade)
    for px, py, pz in SKY_PALACE_PILLAR_TOPS:
        xf = rl.matrix_multiply(rl.matrix_scale(0.40, 1.0, 0.40), rl.matrix_translate(px, py - 0.05, pz))
        mesh.draw(mat, xf)
    rl.rl_enable_backface_culling()
    rl.end_blend_mode()


def draw_sea_board_light_rays(assets, light_pos, light_col, t: float = 0.0, fade: float = 1.0) -> None:
    """Cast luminous volumetric light rays inward across the Sea chessboard from the 8 corner shrine lanterns."""
    fade = max(0.0, min(1.0, float(fade)))
    if not light_pos or fade <= 0.005:
        return
    sh = getattr(assets, "board_ray", None)
    mesh = getattr(assets, "board_ray_mesh", None)
    mat = getattr(assets, "board_ray_mat", None)
    if sh is None or not sh.valid or mesh is None or mat is None:
        return

    sh.set_vec("u_viewPos", assets.cam_view_pos)
    sh.set_float("u_time", t)
    sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)

    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    rl.rl_disable_backface_culling()
    for idx, ((lx, ly, lz, _rad), (r, g, b, inten)) in enumerate(zip(light_pos, light_col)):
        # Aim each corner lantern's volumetric ray inward across its plateau's squares & pieces
        tgt_x = 4.0
        tgt_z = -1.85 if idx < 4 else -8.15
        tgt_y = 0.04
        dx, dy, dz = tgt_x - lx, tgt_y - ly, tgt_z - lz
        L_dir = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        dx, dy, dz = dx / L_dir, dy / L_dir, dz / L_dir
        # Orient +Y cone axis onto (dx, dy, dz): axis = (0,1,0) x D = (dz, 0, -dx)
        ax_len = math.hypot(dz, dx)
        if ax_len > 1e-5:
            ang = math.acos(max(-1.0, min(1.0, dy)))
            rot_m = rl.matrix_rotate(rl.Vector3(dz / ax_len, 0.0, -dx / ax_len), ang)
        else:
            rot_m = rl.matrix_identity()
        trans_m = rl.matrix_translate(lx, ly, lz)
        rt_m = rl.matrix_multiply(rot_m, trans_m)

        # Warm yellowish lantern rays illuminating the Sea board corners without washing out the board
        core_col = (1.00, 0.93, 0.68)
        strength = fade * min(1.15, 0.42 + 0.38 * inten)
        sh.set_vec("u_rayColor", (r, g, b))
        sh.set_vec("u_coreColor", core_col)
        sh.set_float("u_phase", idx * 1.37)

        # Layer 1: Soft warm-yellowish haze cone skimming across the corner squares
        sh.set_float("u_rayIntensity", 0.095 * strength)
        xf_wide = rl.matrix_multiply(rl.matrix_scale(0.92, 3.65, 0.92), rt_m)
        mesh.draw(mat, xf_wide)

        # Layer 2: Delicate warm inner light shaft beaming from the lantern bulb
        sh.set_float("u_rayIntensity", 0.155 * strength)
        xf_core = rl.matrix_multiply(rl.matrix_scale(0.34, 2.80, 0.34), rt_m)
        mesh.draw(mat, xf_core)

    rl.rl_enable_backface_culling()
    rl.end_blend_mode()


def draw_arena_light_halos(cam, puff_tex, light_pos, light_col, fade: float = 1.0) -> None:
    """Soft additive volumetric halos around active lanterns, braziers, pillar orbs, jellyfish & planets."""
    fade = max(0.0, min(1.0, float(fade)))
    if not light_pos or fade <= 0.005:
        return
    rl.rl_draw_render_batch_active()
    rl.rl_disable_depth_mask()
    rl.begin_blend_mode(rl.BLEND_ADDITIVE)
    for (x, y, z, rad), (r, g, b, intensity) in zip(light_pos, light_col):
        if rad >= 55.0:
            # Giant celestial planet corona (Horizon_Ringed_Planet in Sky Palace)
            glow_sz = 20.5
            alpha = 140
        elif rad >= 32.0:
            # Outer giant bioluminescent jellyfish aura (Sea Palace)
            glow_sz = 8.8
            alpha = 178
        elif rad >= 23.0:
            # North Orrery Sun orb aura (Sky Palace)
            glow_sz = 4.6
            alpha = 148
        elif b >= 0.98 and r <= 0.35:
            # Localized Sea Palace pearl orbs & inner colonnade jellyfish glow halos
            glow_sz = 2.45
            alpha = 165
        else:
            glow_sz = 1.45 + 0.24 * min(intensity, 4.5)
            alpha = 118
        scaled_a = int(alpha * fade)
        if scaled_a <= 0:
            continue
        col = rl.Color(int(min(255, r * 255)), int(min(255, g * 255)), int(min(255, b * 255)), scaled_a)
        rl.draw_billboard(cam, puff_tex, rl.Vector3(x, y, z), glow_sz, col)
    rl.rl_draw_render_batch_active()
    rl.end_blend_mode()


def draw_cinematic_sky(assets, mood: AtmospherePreset, t: float, in_3d: bool = False) -> None:
    """Draw the true 3D view-ray sky dome using `u_invVP` and Poly Haven 360 panorama clouds.

    When `in_3d=True`, renders AFTER opaque geometry at z = 0.999999 with depth test ON so
    Hardware Early-Z skips ~65% of screen pixels already covered by the arena and backdrop.
    """
    sh = getattr(assets, "cinematic_sky", None)
    if sh is None or not sh.valid:
        return
    w, h = rl.get_screen_width(), rl.get_screen_height()
    rw, rh = rl.get_render_width(), rl.get_render_height()
    pano = assets.get_sky_pano(mood.sky_tex_key) if hasattr(assets, "get_sky_pano") else getattr(assets, "sky_panos", {}).get(mood.sky_tex_key)

    sh.set_mat("u_invVP", assets.cam_inv_vp)
    sh.set_vec("u_viewPos", assets.cam_view_pos)
    sh.set_vec("u_resolution", (float(rw), float(rh)))
    sh.set_float("u_time", t)
    sh.set_vec("u_sunDir", mood.sun_dir)
    sh.set_vec("u_sunColor", mood.sun_color)
    sh.set_vec("u_skyZenith", mood.sky_zenith)
    sh.set_vec("u_skyMid", mood.sky_mid)
    sh.set_vec("u_skyHorizon", mood.sky_horizon)
    sh.set_vec("u_cloudLit", mood.sky_cloud_lit)
    sh.set_vec("u_cloudDark", mood.sky_cloud_dark)
    sh.set_float("u_skyExposure", mood.sky_exposure)
    sh.set_float("u_starStrength", mood.sky_star_strength)
    sh.set_float("u_lightningFlash", float(getattr(mood, "lightning_flash", 0.0)))
    sh.set_float("u_lightningSeed", float(getattr(mood, "lightning_seed", 0.25)))
    sh.set_float("u_lightningAz", float(getattr(mood, "lightning_az", -1.5708)))
    sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
    sh.set_int("u_quality", int(getattr(assets, "quality_tier", 2)))
    sh.set_int("u_hasSkyTex", 1 if pano is not None else 0)

    if pano is not None:
        rl.rl_active_texture_slot(SKY_SLOT)
        rl.rl_enable_texture(pano.id)
        rl.rl_active_texture_slot(0)

    rl.rl_disable_depth_mask()
    if in_3d:
        rl.rl_disable_backface_culling()
        rl.begin_shader_mode(sh.shader)
        draw_fullscreen_quad(w, h)
        rl.end_shader_mode()
        rl.rl_enable_backface_culling()
    else:
        rl.rl_disable_depth_test()
        rl.begin_shader_mode(sh.shader)
        draw_fullscreen_quad(w, h)
        rl.end_shader_mode()
        rl.rl_enable_depth_test()
    rl.rl_enable_depth_mask()


def draw_colossal_backdrop(assets, bundle: dict | None, mood: AtmospherePreset, view_pos, t: float,
                           center: tuple[float, float, float] = (0.0, 0.0, 0.0),
                           fade: float = 1.0) -> None:
    """Draw massive outer-world monuments & slowly orbiting celestial rings behind the arena or board."""
    fade = max(0.0, min(1.0, float(fade)))
    if bundle is None or fade <= 0.005:
        return
    sh = getattr(assets, "backdrop_sh", None)
    if sh is None or not sh.valid:
        return

    sh.set_vec("u_viewPos", view_pos)
    sh.set_vec("u_sunDir", mood.sun_dir)
    sh.set_vec("u_lightColor", mood.sun_color)
    sh.set_vec("u_skyAmbient", mood.sky_ambient)
    sh.set_vec("u_bounceColor", mood.ground_bounce)
    sh.set_vec("u_rimColor", mood.rim_color)
    sh.set_float("u_rimStrength", mood.rim_strength)
    sh.set_vec("u_monumentGlow", mood.monument_glow)
    sh.set_vec("u_fogColor", mood.fog_color)
    sh.set_vec("u_fogSunColor", mood.fog_sun_color)
    sh.set_vec("u_fogParams", (mood.fog_density, mood.fog_height_falloff, mood.fog_base_y, mood.fog_max_opacity))
    sh.set_float("u_time", t)
    sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
    sh.set_float("u_fade", fade)

    def _draw_part(part: dict | None, xform) -> None:
        if part is None:
            return
        m = part["model"]
        pmap = part["mat_props"]
        last_m = -1
        for i in part.get("mesh_order", range(m.meshCount)):
            m_idx = m.meshMaterial[i]
            if m_idx != last_m:
                last_m = m_idx
                pr = pmap.get(m_idx)
                if pr is not None:
                    sh.set_int("u_hasAlbedoMap", pr["has_albedo"])
                    sh.set_float("u_metallic", pr["metallic"])
                    sh.set_float("u_roughness", pr["roughness"])
                    sh.set_vec("u_emissiveFactor", pr["emissive"])
                else:
                    sh.set_int("u_hasAlbedoMap", 0)
                    sh.set_float("u_metallic", 0.25)
                    sh.set_float("u_roughness", 0.65)
                    sh.set_vec("u_emissiveFactor", (0.0, 0.0, 0.0))
            C.DrawMesh(m.meshes[i], m.materials[m_idx], xform)

    cx, cy, cz = center
    t_center = rl.matrix_translate(cx, cy, cz) if (cx != 0.0 or cy != 0.0 or cz != 0.0) else rl.matrix_identity()
    _draw_part(bundle.get("static"), t_center)
    rot_part = bundle.get("rot")
    if rot_part is not None:
        # Serene slow celestial rotation of giant horizon rings & orbiting monoliths
        rot_xf = rl.matrix_multiply(rl.matrix_rotate_y(t * 0.045), t_center)
        _draw_part(rot_part, rot_xf)


class AmbientMotes:
    """Lightweight 3D drifting atmospheric motes (sunlit dust, misty sparkles, rising lava embers)."""

    def __init__(self, count: int = 85, seed: int = 42, center: tuple[float, float, float] = (0.0, 0.0, 0.0),
                 span: float = 17.0, y_range: tuple[float, float] = (0.3, 10.5)) -> None:
        self.cx, self.cy, self.cz = center
        self.span = float(span)
        self.y_min, self.y_max = float(y_range[0]), float(y_range[1])
        rng = random.Random(seed)
        self.items = []
        for _ in range(count):
            self.items.append([
                self.cx + rng.uniform(-self.span, self.span),   # x
                self.cy + rng.uniform(self.y_min, self.y_max),  # y
                self.cz + rng.uniform(-self.span, self.span),   # z
                rng.uniform(0.035, 0.095),                      # size
                rng.uniform(0.0, 6.283),                        # phase
                rng.uniform(0.6, 1.45),                         # speed scale
            ])

    def update(self, dt: float, mood: AtmospherePreset) -> None:
        rise = mood.mote_rise
        x_lo, x_hi = self.cx - self.span - 0.5, self.cx + self.span + 0.5
        z_lo, z_hi = self.cz - self.span - 0.5, self.cz + self.span + 0.5
        y_lo, y_hi = self.cy + self.y_min - 0.1, self.cy + self.y_max + 0.6
        for p in self.items:
            p[4] += dt * p[5]
            p[0] += math.sin(p[4] * 0.8) * 0.35 * dt
            p[2] += math.cos(p[4] * 0.65) * 0.35 * dt
            p[1] += (rise + math.sin(p[4] * 1.4) * 0.14) * dt
            if p[1] > y_hi:
                p[1] = self.cy + self.y_min
            elif p[1] < y_lo:
                p[1] = self.cy + self.y_max
            if p[0] > x_hi:
                p[0] = x_lo
            elif p[0] < x_lo:
                p[0] = x_hi
            if p[2] > z_hi:
                p[2] = z_lo
            elif p[2] < z_lo:
                p[2] = z_hi

    def draw(self, cam, puff_tex, mood: AtmospherePreset, ratio: float = 1.0) -> None:
        n = max(0, min(len(self.items), int(round(len(self.items) * ratio))))
        if n <= 0:
            return
        r, g, b = mood.mote_color
        rl.rl_draw_render_batch_active()
        rl.rl_disable_depth_mask()
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        for x, y, z, sz, ph, _sp in self.items[:n]:
            tw = 0.45 + 0.55 * math.sin(ph * 2.1)
            alpha = int(max(18, min(215, 165 * tw)))
            rl.draw_billboard(cam, puff_tex, rl.Vector3(x, y, z), sz * (0.85 + 0.35 * tw), rl.Color(r, g, b, alpha))
        rl.rl_draw_render_batch_active()
        rl.end_blend_mode()
