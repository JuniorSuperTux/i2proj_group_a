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
from ..render.atmosphere import AtmospherePreset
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
                "has_albedo": 1 if "baseColorTexture" in pbr else 0,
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
    return {
        "model": m,
        "mat_props": props,
        "orig_shaders": orig_shaders,
    }


def load_backdrop_bundle(assets, arena: Arena) -> dict | None:
    """Load & cache the colossal outer-world static + rotating GLBs for an arena."""
    slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
    cache = getattr(assets, "_backdrop_bundles", None)
    if cache is None:
        cache = {}
        assets._backdrop_bundles = cache
    if slug in cache:
        return cache[slug]
    sh = getattr(assets, "backdrop_sh", None)
    bdir = os.path.join(config.ASSET_DIR, "models", "backdrops")
    static_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_{slug}.glb"), sh)
    rot_m = _load_single_backdrop(os.path.join(bdir, f"backdrop_{slug}_rot.glb"), sh)
    if static_m is None and rot_m is None:
        return None
    bundle = {"static": static_m, "rot": rot_m}
    cache[slug] = bundle
    return bundle


def draw_cinematic_sky(assets, mood: AtmospherePreset, t: float) -> None:
    """Draw the true 3D view-ray sky dome using `u_invVP` and Poly Haven 360 panorama clouds."""
    sh = getattr(assets, "cinematic_sky", None)
    if sh is None or not sh.valid:
        return
    w, h = rl.get_screen_width(), rl.get_screen_height()
    rw, rh = rl.get_render_width(), rl.get_render_height()
    panos = getattr(assets, "sky_panos", {})
    pano = panos.get(mood.sky_tex_key)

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
    sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
    sh.set_int("u_hasSkyTex", 1 if pano is not None else 0)

    if pano is not None:
        rl.rl_active_texture_slot(SKY_SLOT)
        rl.rl_enable_texture(pano.id)
        rl.rl_active_texture_slot(0)

    rl.rl_disable_depth_mask()
    rl.rl_disable_depth_test()
    rl.begin_shader_mode(sh.shader)
    draw_fullscreen_quad(w, h)
    rl.end_shader_mode()
    rl.rl_enable_depth_test()
    rl.rl_enable_depth_mask()


def draw_colossal_backdrop(assets, bundle: dict | None, mood: AtmospherePreset, view_pos, t: float) -> None:
    """Draw massive outer-world monuments & slowly orbiting celestial rings behind the arena."""
    if bundle is None:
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

    def _draw_part(part: dict | None, xform) -> None:
        if part is None:
            return
        m = part["model"]
        pmap = part["mat_props"]
        for i in range(m.meshCount):
            m_idx = m.meshMaterial[i]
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

    _draw_part(bundle.get("static"), rl.matrix_identity())
    rot_part = bundle.get("rot")
    if rot_part is not None:
        # Serene slow celestial rotation of giant horizon rings & orbiting monoliths
        _draw_part(rot_part, rl.matrix_rotate_y(t * 0.045))


class AmbientMotes:
    """Lightweight 3D drifting atmospheric motes (sunlit dust, misty sparkles, rising lava embers)."""

    def __init__(self, count: int = 85, seed: int = 42) -> None:
        rng = random.Random(seed)
        self.items = []
        for _ in range(count):
            self.items.append([
                rng.uniform(-17.0, 17.0),   # x
                rng.uniform(0.3, 10.5),     # y
                rng.uniform(-17.0, 17.0),   # z
                rng.uniform(0.035, 0.095),  # size
                rng.uniform(0.0, 6.283),    # phase
                rng.uniform(0.6, 1.45),     # speed scale
            ])

    def update(self, dt: float, mood: AtmospherePreset) -> None:
        rise = mood.mote_rise
        for p in self.items:
            p[4] += dt * p[5]
            p[0] += math.sin(p[4] * 0.8) * 0.35 * dt
            p[2] += math.cos(p[4] * 0.65) * 0.35 * dt
            p[1] += (rise + math.sin(p[4] * 1.4) * 0.14) * dt
            if p[1] > 11.5:
                p[1] = 0.25
            elif p[1] < 0.2:
                p[1] = 11.0
            if p[0] > 17.5:
                p[0] = -17.5
            elif p[0] < -17.5:
                p[0] = 17.5
            if p[2] > 17.5:
                p[2] = -17.5
            elif p[2] < -17.5:
                p[2] = 17.5

    def draw(self, cam, puff_tex, mood: AtmospherePreset) -> None:
        r, g, b = mood.mote_color
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        for x, y, z, sz, ph, _sp in self.items:
            tw = 0.45 + 0.55 * math.sin(ph * 2.1)
            alpha = int(max(18, min(215, 165 * tw)))
            rl.draw_billboard(cam, puff_tex, rl.Vector3(x, y, z), sz * (0.85 + 0.35 * tw), rl.Color(r, g, b, alpha))
        rl.end_blend_mode()
