"""Skinned 3D combat personifications (CLAUDE.md Section 14).

`CombatAssets` loads the asset-pipeline manifest, the shared animation clips of
both weapon families and the combat shaders once. `CharacterRig` is one fighter:
its skinned glTF model, crossfaded clip playback, rigid weapon parts attached to
socket bones, and the Verlet secondary chains (tassels, capes, sashes...).

Everything renders through the board's lighting rig: the spotlight cone, its
PCF shadow map and the battlefield bounce light (Sections 1.2, 12.1).

Socket maths: D_bone = Bind^-1 * Pose (model space), so a part authored in the
bind frame is placed with  M_part = R(steps) * T(head + offset) * D_bone * M_world.
"""

from __future__ import annotations

import copy
import json
import math
import os
import random
import struct
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config
from ..battle.data import WEAPON_GIRTH, WEAPON_REACH
from ..combat.mathx import (add, compose, cross, dot, invert, length, mul, norm, rot_axis, rot_y, scale, sub,
                            transform_to_matrix, translate, v3, xform_dir, xform_point)
from ..combat.obb import OBB
from ..combat.verlet import VerletChain
from ..game.pieces import Kind, Side
from .assets import PT_SHADOW_SLOT, SHADOW_SLOT
from .gl import ShaderProgram

MANIFEST_PATH = os.path.join(config.ASSET_DIR, "models", "manifest.json")
CROSSFADE_SEC = 0.12
COMBO_CHAIN_FADE = 0.14          # smooth pose-to-pose flow between consecutive attacks
IDLE_RECOVER_FADE = 0.34         # graceful smoothstep ease back to neutral idle after attacks
MOVE_RECOVER_FADE = 0.20         # smooth ease from attack follow-through into walk/run
CLIMB_TRANSITION_CLIPS = {"Anim_Climb_Enter", "Anim_Climb_Exit", "Anim_Aim_Enter"}
CLIMB_TRANSITION_FADE = 0.07
COMBAT_CLIPS_PREFIX = ("Anim_Combo_", "Anim_Bow_", "Anim_Special_", "Anim_Aim_", "Anim_Air_Swing",
                       "Anim_Cannon_Fire", "Anim_Ult_Cast", "Anim_Throw")
FLOOR_GAP = 0.04             # m kept between a resting weapon and the floor
FLOOR_SLIDE = 0.75           # m a pole may slide through the hands before it is tilted instead
GRIP_CLEAR = 0.08            # melee hit boxes start this far past the grip (weapon-local m)
TEAM_RGB = {Side.RED: (1.0, 0.16, 0.29), Side.BLACK: (0.0, 0.9, 1.0)}


def _p(path: str) -> bytes:
    return config.raylib_path(os.path.join(config.ASSET_DIR, path))


def load_clips_cpu(manifest: dict) -> list[tuple[str, str, object, int]]:
    """Load all animation clips in parallel on CPU (no GL calls)."""
    clip_tasks = [
        (family, name, meta["file"])
        for family, table in manifest["clips"].items()
        for name, meta in table.items()
    ]

    def _load_clip(item):
        family, name, file = item
        cnt = ffi.new("int *")
        arr = C.LoadModelAnimations(_p(file), cnt)
        return family, name, arr, cnt[0]

    with ThreadPoolExecutor(max_workers=8) as ex:
        return list(ex.map(_load_clip, clip_tasks))


def load_showcase_clips_piece_cpu(piece_key: str, table: dict) -> tuple[str, list[tuple[str, object, int, dict]]]:
    """Load per-piece cinematic showcase clips (Anim_Intro, Anim_Idle) on CPU (no GL calls)."""
    entries: list[tuple[str, object, int, dict]] = []
    for name, meta in table.items():
        cnt = ffi.new("int *")
        arr = C.LoadModelAnimations(_p(meta["file"]), cnt)
        if cnt[0] > 0:
            entries.append((name, arr, cnt[0], meta))
    return piece_key, entries


def prepare_character_cpu(pk: str, rel_path: str) -> tuple[bytes | None, list[dict], list[tuple], dict[str, bytes]]:
    """Parse character GLB, extract PNG blobs, and compact geometry into a small GLB buffer (no GL calls)."""
    full_path = os.path.join(config.ASSET_DIR, rel_path)
    try:
        with open(full_path, "rb") as f:
            hdr = f.read(20)
            if len(hdr) < 20 or hdr[:4] != b"glTF":
                raise ValueError("not glTF binary")
            jlen = struct.unpack_from("<I", hdr, 12)[0]
            j = json.loads(f.read(jlen).decode("utf-8"))
            f.read(8)
            bin_start = 28 + jlen
            bviews = j.get("bufferViews", [])
            imgs = j.get("images", [])
            texs = j.get("textures", [])
            mats = j.get("materials", [])
            orig_mats = copy.deepcopy(mats)

            def _img_name(tinfo, _texs=texs, _imgs=imgs):
                if not tinfo or "index" not in tinfo:
                    return None
                src = _texs[tinfo["index"]].get("source")
                return _imgs[src].get("name") if src is not None else None

            raw_pngs: dict[str, bytes] = {}
            mat_tex_names: list[tuple[str | None, str | None, str | None]] = []
            for mat in mats:
                pbr = mat.get("pbrMetallicRoughness", {})
                alb = _img_name(pbr.get("baseColorTexture"))
                mr = _img_name(pbr.get("metallicRoughnessTexture"))
                nrm = _img_name(mat.get("normalTexture"))
                mat_tex_names.append((alb, mr, nrm))
                for nm in (alb, mr, nrm):
                    if nm and nm not in raw_pngs:
                        for im in imgs:
                            if im.get("name") == nm and "bufferView" in im:
                                bv = bviews[im["bufferView"]]
                                f.seek(bin_start + bv["byteOffset"])
                                raw_pngs[nm] = f.read(bv["byteLength"])
                                break
                mat.pop("normalTexture", None)
                pbr.pop("baseColorTexture", None)
                pbr.pop("metallicRoughnessTexture", None)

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
        return glb_bytes, orig_mats, mat_tex_names, raw_pngs
    except Exception:
        return None, [], [], {}


def decode_char_png_cpu(name: str, data: bytes) -> tuple[str, object]:
    """Decode an embedded character PNG bytes blob into a CPU Image (no GL calls)."""
    buf = ffi.from_buffer("unsigned char[]", data)
    img = C.LoadImageFromMemory(b".png", buf, len(data))
    if img.format in (
        C.PIXELFORMAT_UNCOMPRESSED_GRAYSCALE,
        C.PIXELFORMAT_UNCOMPRESSED_R16,
        C.PIXELFORMAT_UNCOMPRESSED_R16G16B16,
        C.PIXELFORMAT_UNCOMPRESSED_R16G16B16A16,
    ):
        C.ImageFormat(ffi.addressof(img), C.PIXELFORMAT_UNCOMPRESSED_R8G8B8)
    return name, img


@dataclass
class FlashLight:
    """The single dynamic flash light (clash sparks / muzzle flash, CLAUDE.md 14.7)."""
    pos: tuple = (0.0, 0.0, 0.0)
    color: tuple = (1.0, 0.6, 0.2)
    intensity: float = 0.0


class CombatAssets:
    """Shared, load-once combat resources. Create after the boot screen has run."""

    def __init__(self, assets, defer_clips: bool = False, defer_shaders: bool = False) -> None:
        self.render = assets                 # the board's RenderAssets (spotlight, glyph inlays)
        with open(MANIFEST_PATH, encoding="utf-8") as f:
            self.manifest = json.load(f)
        self._clips: dict[str, dict[str, object]] = {family: {} for family in self.manifest["clips"]}
        self._clip_arrays = []
        self._clips_loaded = False
        self._showcase_clips: dict[str, dict[str, tuple[object, dict]]] = {}
        self._showcase_clip_arrays: list[tuple[object, int]] = []
        if not defer_clips:
            self.ensure_clips()

        self.gel = None
        self.armor = None
        self.cloth = None
        self.glow = None
        self.metal = None
        self.depth_skinned = None
        self._pending_shaders: list[tuple[str, str, str]] = [
            ("gel", "skinned.vs", "gel_character.fs"),
            ("armor", "skinned.vs", "metal_aniso.fs"),
            ("cloth", "skinned.vs", "cloth_velvet.fs"),
            ("glow", "skinned.vs", "rune_glow.fs"),
            ("metal", "lit.vs", "metal_aniso.fs"),
            ("depth_skinned", "skinned_depth.vs", "depth.fs"),
        ]
        self._shaders_ready = False
        if not defer_shaders:
            self.ensure_shaders()
        self._weapon_models: dict[str, object] = {}
        self._props: dict[str, object] = {}
        self._char_textures: dict[str, object] = {}
        self._char_models: dict[str, dict] = {}
        self._vfx_resources: dict | None = None
        self._skill_shaders: tuple | None = None
        self._vignette_shader: ShaderProgram | None = None

    def step_shader_compile(self) -> bool:
        """Compile one deferred combat shader per frame; returns True while more remain."""
        if not self._pending_shaders:
            self._shaders_ready = True
            return False
        attr, vs, fs = self._pending_shaders.pop(0)
        prog = ShaderProgram(vs, fs)
        if attr == "depth_skinned":
            prog.set_float("u_shadowAlpha", 1.0)
        if attr in ("gel", "armor", "cloth", "metal"):
            prog.set_int("u_shadowMap", SHADOW_SLOT)
            prog.set_int("u_ptShadowAtlas", PT_SHADOW_SLOT)
        if attr in ("armor", "cloth", "metal"):
            prog.bind_map(rl.SHADER_LOC_MAP_ALBEDO, "texture0")
            prog.bind_map(rl.SHADER_LOC_MAP_METALNESS, "texture1")
            prog.bind_map(rl.SHADER_LOC_MAP_NORMAL, "texture2")
            prog.bind_map(rl.SHADER_LOC_MAP_ROUGHNESS, "u_roughnessMap")
        setattr(self, attr, prog)
        if not self._pending_shaders:
            self._shaders_ready = True
            return False
        return True

    def ensure_shaders(self) -> None:
        while self._pending_shaders:
            self.step_shader_compile()
        self._shaders_ready = True

    @property
    def lit_programs(self):
        if not self._shaders_ready:
            self.ensure_shaders()
        return (self.gel, self.armor, self.cloth, self.metal)

    def clip_meta(self, family: str, name: str) -> dict:
        return self.manifest["clips"][family][name]

    def install_showcase_clips(self, piece_key: str, entries: list[tuple[str, object, int, dict]]) -> dict[str, tuple[object, dict]]:
        """Register CPU-preloaded showcase clips for a piece (safe against duplicates)."""
        cached = self._showcase_clips.get(piece_key)
        if cached is not None:
            for _name, arr, cnt, _meta in entries:
                if cnt > 0:
                    C.UnloadModelAnimations(arr, cnt)
            return cached
        loaded: dict[str, tuple[object, dict]] = {}
        for name, arr, cnt, meta in entries:
            if cnt > 0:
                self._showcase_clip_arrays.append((arr, cnt))
                loaded[name] = (arr[0], meta)
        self._showcase_clips[piece_key] = loaded
        return loaded

    def showcase_clips(self, piece_key: str) -> dict[str, tuple[object, dict]]:
        """Return per-piece cinematic showcase clips (Anim_Intro, Anim_Idle), using preloaded data if ready."""
        cached = self._showcase_clips.get(piece_key)
        if cached is not None:
            return cached
        preloader = getattr(self.render, "_preloader", None)
        if preloader is not None and hasattr(preloader, "pop_showcase_clips_cpu"):
            entries = preloader.pop_showcase_clips_cpu(piece_key)
            if entries is not None:
                return self.install_showcase_clips(piece_key, entries)
        table = self.manifest.get("showcase_clips", {}).get(piece_key, {})
        _, entries = load_showcase_clips_piece_cpu(piece_key, table)
        return self.install_showcase_clips(piece_key, entries)

    def weapon_model(self, file: str):
        if file not in self._weapon_models:
            self._weapon_models[file] = C.LoadModel(_p(file))
        return self._weapon_models[file]

    def prop(self, name: str):
        """Arena prop GLB (CLAUDE.md 19): pill, soda_can, meteor, atomic_bomb, war_chariot, ..."""
        if name not in self._props:
            f = self.manifest.get("props", {}).get(name)
            self._props[name] = C.LoadModel(_p(f)) if f else None
        return self._props[name]

    def _build_char_entry(self, base_model, glb_mats: list[dict]) -> dict:
        sk = base_model.skeleton
        bone_names = [ffi.string(sk.bones[i].name).decode() for i in range(sk.boneCount)]
        bone_index = {n: i for i, n in enumerate(bone_names)}
        bind_inv = [invert(transform_to_matrix(sk.bindPose[i])) for i in range(sk.boneCount)]
        parents = [sk.bones[i].parent for i in range(sk.boneCount)]
        root = bone_index.get("Spine_02", 0)
        upper = []
        for i in range(sk.boneCount):
            j = i
            while j >= 0 and j != root:
                j = parents[j]
            if j == root:
                upper.append(i)
        hips_bone = bone_index.get("Hips", 0)
        legs = []
        for i in range(sk.boneCount):
            j = i
            while j >= 0 and bone_names[j] not in ("Thigh_L", "Thigh_R"):
                j = parents[j]
            if j >= 0:
                legs.append(i)
        return {
            "base_model": base_model,
            "glb_mats": glb_mats,
            "bone_names": bone_names,
            "bone_index": bone_index,
            "bind_inv": bind_inv,
            "upper": upper,
            "pivot_bone": root,
            "hips_bone": hips_bone,
            "legs": legs,
        }

    @property
    def clips(self) -> dict[str, dict[str, object]]:
        if not self._clips_loaded:
            self.ensure_clips()
        return self._clips

    def ensure_clips(self, preloaded_clips: list | None = None) -> None:
        if self._clips_loaded:
            return
        if preloaded_clips is None:
            preloader = getattr(self.render, "_preloader", None)
            if preloader is not None:
                preloaded_clips = preloader.pop_clips_cpu()
        if preloaded_clips is None:
            preloaded_clips = load_clips_cpu(self.manifest)
        for family, name, arr, count in preloaded_clips:
            if count > 0:
                self._clip_arrays.append((arr, count))
                self._clips[family][name] = arr[0]
        self._clips_loaded = True

    def upload_char_texture(self, name: str, img) -> None:
        if name in self._char_textures:
            C.UnloadImage(img)
            return
        tex = C.LoadTextureFromImage(img)
        rl.gen_texture_mipmaps(tex)
        C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
        tier = max(0, min(3, int(getattr(self.render, "quality_tier", 2))))
        filt = (
            C.TEXTURE_FILTER_TRILINEAR,
            C.TEXTURE_FILTER_ANISOTROPIC_4X,
            C.TEXTURE_FILTER_ANISOTROPIC_8X,
            C.TEXTURE_FILTER_ANISOTROPIC_16X,
        )[tier]
        C.SetTextureFilter(tex, filt)
        self._char_textures[name] = tex
        C.UnloadImage(img)

    def upload_char_model(self, pk: str, glb_bytes: bytes | None, orig_mats: list[dict],
                          mat_tex_names: list[tuple]) -> None:
        if pk in self._char_models:
            return
        if glb_bytes is None:
            rel_path = self.manifest["pieces"][pk]["model"]
            full_path = os.path.join(config.ASSET_DIR, rel_path)
            m = C.LoadModel(_p(rel_path))
            orig_mats = CharacterRig._parse_glb_materials(full_path)
            entry = self._build_char_entry(m, orig_mats)
            entry["shared_tex"] = False
            self._char_models[pk] = entry
            return
        # Windows can't reopen a NamedTemporaryFile that is still open: close it first and let
        # the context manager delete it afterwards (delete_on_close=False, Python 3.12).
        with tempfile.NamedTemporaryFile(suffix=".glb", delete_on_close=False) as tf:
            tf.write(glb_bytes)
            tf.close()
            m = C.LoadModel(config.raylib_path(tf.name))
        offset = 1 if (orig_mats and m.materialCount == len(orig_mats) + 1) else 0
        for idx, (alb, mr, nrm) in enumerate(mat_tex_names):
            mi = idx + offset
            maps = m.materials[mi].maps
            if alb and alb in self._char_textures:
                maps[rl.MATERIAL_MAP_ALBEDO].texture = self._char_textures[alb]
            if mr and mr in self._char_textures:
                maps[rl.MATERIAL_MAP_METALNESS].texture = self._char_textures[mr]
                maps[rl.MATERIAL_MAP_ROUGHNESS].texture = self._char_textures[mr]
            if nrm and nrm in self._char_textures:
                maps[rl.MATERIAL_MAP_NORMAL].texture = self._char_textures[nrm]
        entry = self._build_char_entry(m, orig_mats)
        entry["shared_tex"] = True
        self._char_models[pk] = entry

    def _load_characters(self, piece_keys: list[str]) -> None:
        missing = [pk for pk in piece_keys if pk not in self._char_models]
        if not missing:
            return
        preloader = getattr(self.render, "_preloader", None)
        pending_pngs: dict[str, bytes] = {}
        char_data: list[tuple[str, bytes | None, list[dict], list[tuple]]] = []

        for pk in missing:
            prep = preloader.pop_char_cpu(pk, self) if preloader is not None else None
            if prep is None:
                glb_bytes, orig_mats, mat_tex_names, raw_pngs = prepare_character_cpu(
                    pk, self.manifest["pieces"][pk]["model"]
                )
            else:
                glb_bytes, orig_mats, mat_tex_names, raw_pngs = prep
            for nm, data in raw_pngs.items():
                if nm not in self._char_textures and nm not in pending_pngs:
                    pending_pngs[nm] = data
            char_data.append((pk, glb_bytes, orig_mats, mat_tex_names))

        if pending_pngs:
            with ThreadPoolExecutor(max_workers=8) as ex:
                decoded = list(ex.map(lambda it: decode_char_png_cpu(it[0], it[1]), pending_pngs.items()))
            for name, img in decoded:
                self.upload_char_texture(name, img)

        for pk, glb_bytes, orig_mats, mat_tex_names in char_data:
            self.upload_char_model(pk, glb_bytes, orig_mats, mat_tex_names)

    def character_model(self, piece_key: str) -> dict:
        if piece_key not in self._char_models:
            self._load_characters([piece_key])
        return self._char_models[piece_key]

    def get_vfx_resources(self) -> dict:
        if self._vfx_resources is None:
            from .combat_vfx import create_vfx_gpu_resources
            self._vfx_resources = create_vfx_gpu_resources()
        return self._vfx_resources

    def get_skill_shaders(self) -> tuple:
        if self._skill_shaders is None:
            self._skill_shaders = (
                ShaderProgram(None, "ground_fx.fs"),
                ShaderProgram(None, "raymarch_field.fs"),
            )
        return self._skill_shaders

    def get_vignette_shader(self) -> ShaderProgram:
        if self._vignette_shader is None:
            self._vignette_shader = ShaderProgram(None, "low_hp_vignette.fs")
        return self._vignette_shader

    def ensure_duel_ready(self, kinds=()) -> None:
        """Ensure clips, requested fighters' models/weapons, props, and shared FX are ready."""
        from ..battle import data
        self.ensure_clips()
        piece_keys = [data.PIECE_KEY[k] for k in dict.fromkeys(kinds)]
        if piece_keys:
            self._load_characters(piece_keys)
            for pk in piece_keys:
                self.showcase_clips(pk)               # intro + signature idle
            weapons = self.manifest.get("weapons", {})
            for pk in piece_keys:
                for wkey in self.manifest["pieces"][pk].get("weapons", ()):
                    wmeta = weapons.get(wkey)
                    if wmeta and "file" in wmeta:
                        self.weapon_model(wmeta["file"])
        for pname in self.manifest.get("props", {}):
            self.prop(pname)
        self.get_vfx_resources()
        self.get_skill_shaders()
        self.get_vignette_shader()

    def preload_all(self) -> None:
        """Preload all 8 character models, shared PBR textures, weapons, arena props, and shared FX."""
        self.ensure_clips()
        self._load_characters(list(self.manifest["pieces"].keys()))
        for wmeta in self.manifest.get("weapons", {}).values():
            if "file" in wmeta:
                self.weapon_model(wmeta["file"])
        for pname in self.manifest.get("props", {}):
            self.prop(pname)
        self.get_vfx_resources()
        self.get_skill_shaders()
        self.get_vignette_shader()

    def apply_frame(self, view_pos, t: float, flash: FlashLight, gels=(), emitters=()) -> None:
        """Per-frame uniforms: spotlight + bounce, view, flash light, gel capsules, quality & HDR."""
        light = self.render.light
        rt_flag = 1 if getattr(self.render, "ray_tracing", True) else 0
        q_tier = int(getattr(self.render, "quality_tier", 2))
        hdr_flag = 1 if getattr(self.render, "hdr_mode", False) else 0
        gels = list(gels)[:2]
        emits = list(emitters)[:16]
        for prog in self.lit_programs:
            light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
            prog.set_float("u_time", t)
            prog.set_vec("u_flashPos", flash.pos)
            prog.set_vec("u_flashColor", flash.color)
            prog.set_float("u_flashIntensity", flash.intensity)
            prog.set_int("u_rayTracing", rt_flag)
            prog.set_int("u_quality", q_tier)
            prog.set_int("u_hdrMode", hdr_flag)
            prog.set_int("u_arenaLightCount", 0)
            prog.set_int("u_ptShadowCount", 0)
        self.glow.set_vec("u_viewPos", view_pos)
        self.glow.set_float("u_time", t)
        self.glow.set_int("u_hdrMode", hdr_flag)
        self.armor.set_float("u_roughness", 0.48)
        self.armor.set_int("u_isWeapon", 0)
        self.metal.set_float("u_roughness", 0.12)
        self.metal.set_int("u_isWeapon", 1)
        for prog in (self.armor, self.cloth, self.metal):
            prog.set_int("u_gelCount", len(gels))
            for i, (g_base, g_top, g_col) in enumerate(gels):
                prog.set_vec(f"u_gelBase[{i}]", g_base)
                prog.set_vec(f"u_gelTop[{i}]", g_top)
                prog.set_vec(f"u_gelColor[{i}]", g_col)
            prog.set_int("u_emitCount", len(emits))
            if emits:
                prog.set_vec4_array("u_emitPos", [ep for ep, _ in emits], 16)
                prog.set_vec4_array("u_emitCol", [ec for _, ec in emits], 16)

    def unload(self) -> None:
        for arr, n in self._clip_arrays:
            C.UnloadModelAnimations(arr, n)
        for arr, n in self._showcase_clip_arrays:
            C.UnloadModelAnimations(arr, n)
        self._showcase_clip_arrays.clear()
        self._showcase_clips.clear()
        for entry in self._char_models.values():
            m = entry["base_model"]
            if entry.get("shared_tex", True):
                for i in range(m.materialCount):
                    for k in (
                        rl.MATERIAL_MAP_ALBEDO,
                        rl.MATERIAL_MAP_METALNESS,
                        rl.MATERIAL_MAP_ROUGHNESS,
                        rl.MATERIAL_MAP_NORMAL,
                    ):
                        if m.materials[i].maps[k].texture.id > 1:
                            m.materials[i].maps[k].texture.id = 0
            C.UnloadModel(m)
        self._char_models.clear()
        for tex in self._char_textures.values():
            C.UnloadTexture(tex)
        self._char_textures.clear()
        for m in self._weapon_models.values():
            C.UnloadModel(m)
        self._weapon_models.clear()
        for m in self._props.values():
            if m is not None:
                C.UnloadModel(m)
        self._props.clear()
        if self._vfx_resources is not None:
            from .combat_vfx import unload_vfx_gpu_resources
            unload_vfx_gpu_resources(self._vfx_resources)
            self._vfx_resources = None
        if self._skill_shaders is not None:
            for p in self._skill_shaders:
                p.unload()
            self._skill_shaders = None
        if self._vignette_shader is not None:
            self._vignette_shader.unload()
            self._vignette_shader = None
        for p in (self.gel, self.armor, self.cloth, self.glow, self.metal, self.depth_skinned):
            if p is not None:
                p.unload()


# ---------------------------------------------------------------------------
# Weapon parts & chains
# ---------------------------------------------------------------------------
@dataclass
class WeaponPart:
    key: str
    meta: dict
    model: object
    local: object                 # R(steps) * T(head + offset), bind frame
    bone_index: int
    matrix: object = None
    tip: tuple = (0.0, 0.0, 0.0)
    base: tuple = (0.0, 0.0, 0.0)
    chains: list = field(default_factory=list)    # [(meta, VerletChain)]
    emissive: list = field(default_factory=list)  # per material index
    dropped: list | None = None                   # rigid tumble state after death
    reach: tuple = (1.0, 1.0, 1.0)                # local (x, y, z) stretch of the blade
    butt: tuple = (0.0, 0.0, 0.0)                 # far end behind the grip (weapon-local)
    clear_w: float = 1.0                          # how much the floor clearance applies (0 while attacking)

    @property
    def on_socket(self) -> bool:
        return self.meta["attach_bone"].startswith("WeaponSocket")


@dataclass
class BodyChain:
    meta: dict
    bone_index: int
    sim: VerletChain


class CharacterRig:
    def __init__(self, assets: CombatAssets, kind: Kind, side: Side, piece_key: str,
                 stretch_weapons: bool = True) -> None:
        self.assets = assets
        self.kind = kind
        self.side = side
        info = assets.manifest["pieces"][piece_key]
        self.piece_key = piece_key
        self.family = info["family"]
        self.scale = float(info["model_scale"])
        entry = assets.character_model(piece_key)
        base_model = entry["base_model"]
        mc = base_model.materialCount
        bc = base_model.skeleton.boneCount
        self._model_buf = ffi.new("Model *")
        self._model_buf[0] = base_model
        self._materials_buf = ffi.new("Material[]", mc)
        self._maps_buf = ffi.new("MaterialMap[]", mc * 12)
        for i in range(mc):
            self._materials_buf[i] = base_model.materials[i]
            base_off = i * 12
            for k in range(12):
                self._maps_buf[base_off + k] = base_model.materials[i].maps[k]
            self._materials_buf[i].maps = ffi.addressof(self._maps_buf, base_off)
        self._model_buf[0].materials = self._materials_buf
        self._pose_buf = ffi.new("Transform[]", bc)
        self._bone_mats_buf = ffi.new("Matrix[]", bc)
        for i in range(bc):
            self._pose_buf[i] = base_model.currentPose[i]
            self._bone_mats_buf[i] = base_model.boneMatrices[i]
        self._model_buf[0].currentPose = self._pose_buf
        self._model_buf[0].boneMatrices = self._bone_mats_buf
        # Last cross-faded pose, readable as a one-pose animation (see play()).
        self._mix_buf = ffi.new("Transform[]", bc)
        self._snap_buf = ffi.new("Transform[]", bc)
        self._snap_frames = ffi.new("Transform *[2]", [self._snap_buf, self._snap_buf])
        self._snap_anim = ffi.new("ModelAnimation *")
        self._snap_anim.boneCount = bc
        self._snap_anim.keyframeCount = 2
        self._snap_anim.keyframePoses = self._snap_frames
        self._snap_ready = self._from_snap = False
        self.model = self._model_buf[0]
        self.bone_names = entry["bone_names"]
        self.bone_index = entry["bone_index"]
        self.bind_inv = entry["bind_inv"]
        self._upper = entry["upper"]
        self._pivot_bone = entry["pivot_bone"]
        self.aim_pitch = 0.0          # rad, + = looking down
        self.pitch_w = 0.0            # 0..1 blend of the tilt
        self.flinch_t = -1.0          # (30) time since the last hit landed on this body (-1: none)
        self.flinch_k = 1.0
        # Leg layer (22): while attacking on the move, the legs play the walk / run cycle
        # re-attached to the attacking pelvis, so the fighter steps instead of sliding.
        self._hips_bone = entry["hips_bone"]
        self._legs = entry["legs"]
        self._glb_mats = entry["glb_mats"]
        self.extend = 0.0             # Dragon: 0 = sword, 1 = blade flown out (22)
        self.roll = 0.0               # rad: whole-body rotation about spin_axis (model space)
        self.spin_axis = (0.0, 0.0, 1.0)
        self.ext_droop = 0.0          # Dragon: extended plates sag onto the floor while resting
        self.ext_tip = None
        self._ext_lag = None
        self._ext_mats: list = []
        self.leg_w = 0.0
        self.leg_clip = "Anim_Walk"
        self.leg_time = 0.0
        self.leg_speed = 1.0
        self.rest = assets.manifest["bone_rest"]
        self._assign_materials()
        self._sub_model = ffi.new("Model *")
        self._sub_model[0] = self.model
        self._sub_model[0].meshCount = 1
        self._sub_mat = ffi.new("int[1]")
        self._sub_model[0].meshMaterial = self._sub_mat
        self._init_secondary_bones()

        self.position = (0.0, 0.0, 0.0)
        self.yaw = 0.0
        self.world = compose(scale(self.scale), rot_y(0.0), translate(self.position))
        self._deltas: dict[int, object] = {}

        self.clip = "Anim_Idle"
        self.clip_time = 0.0
        self.prev_clip: str | None = None
        self.prev_time = 0.0
        self.prev_speed = 1.0
        self.fade = 1.0
        self.fade_sec = CROSSFADE_SEC
        self.pose_hold_t = 0.0       # brief combat follow-through linger before easing back to Idle
        self.speed = 1.0
        self.frozen = False
        self._custom_clips: dict[str, tuple[object, dict]] = {}

        self.hp_ratio = 1.0
        self.hit_flash = 0.0
        self.burn_fx = 0.0
        self.parry_glow = 0.0
        self.parry_color = (1.0, 0.90, 0.58)
        self.shatter = 0.0
        self.visible = True

        self.weapons: list[WeaponPart] = []
        for key in info["weapons"]:
            meta = assets.manifest["weapons"][key]
            model = assets.weapon_model(meta["file"])
            head = self.rest[meta["attach_bone"]]["head"]
            steps = [rot_axis(ax, deg) for ax, deg in meta["rot_steps"]] or [rl.matrix_identity()]
            # Melee reach x2.2 (CLAUDE.md 17.2): stretch socket blades along their
            # length (weapon-local +Z, grip at the origin) and thicken them a little.
            # (the Dragon's blade is plates on a cable drawn at real size - never stretched)
            melee = (stretch_weapons and meta["attach_bone"].startswith("WeaponSocket")
                     and not meta.get("muzzle") and piece_key != "queen")
            reach = (WEAPON_GIRTH, WEAPON_GIRTH, WEAPON_REACH) if melee else (1.0, 1.0, 1.0)
            if melee:
                steps = [scale(reach)] + steps
            local = compose(*steps, translate(add(tuple(head), tuple(meta["offset"]))))
            part = WeaponPart(key, meta, model, local, self.bone_index[meta["attach_bone"]], reach=reach)
            w_glb = os.path.join(config.ASSET_DIR, meta["file"])
            glb_mats = self._parse_glb_materials(w_glb) if os.path.exists(w_glb) else []
            for i in range(model.materialCount):
                if i < len(glb_mats) and "emissive" in glb_mats[i]:
                    ef = glb_mats[i]["emissive"]
                    part.emissive.append(max(ef) > 0.05)
                else:
                    c = model.materials[i].maps[rl.MATERIAL_MAP_ALBEDO].color
                    part.emissive.append(c.r > 240 and 60 < c.g < 120 and c.b < 40)
            if part.on_socket and meta.get("show", "always") != "never":
                part.butt = self._butt_end(model, meta)
            self.weapons.append(part)
        self.body_chains: list[BodyChain] = []
        self._chains_ready = False
        # Revision 8 (19.2): weapon dissolve + parts shown only in / outside the special.
        self.weapon_target = 1.0
        self.weapon_alpha = 1.0
        self.special_pose = False
        self.bow_drawn = False
        self.bow_draw_t = 0.0
        self.bow_charge = 0.0
        self.bow_full_t = 0.0
        self.bow_ult = False
        self.bow_aim_target = None
        self.bow_tip_world = None
        self.bow_combo_step = -1
        self.bow_combo_nocked = False
        self.update_pose(0.0)

    # -- setup -------------------------------------------------------------------
    @staticmethod
    def _parse_glb_materials(path: str) -> list[dict]:
        try:
            with open(path, "rb") as f:
                hdr = f.read(20)
                if len(hdr) < 20 or hdr[:4] != b"glTF":
                    return []
                jlen = struct.unpack_from("<I", hdr, 12)[0]
                return json.loads(f.read(jlen).decode("utf-8")).get("materials", [])
        except OSError:
            return []

    def _assign_materials(self) -> None:
        glb_mats = self._glb_mats
        offset = 1 if (glb_mats and self.model.materialCount == len(glb_mats) + 1) else 0
        dragon = self.kind == Kind.QUEEN
        # ShaderPrograms + per-material PBR/cloth/glow params (never rely solely on RGBA).
        self._mat_progs = []
        self._mat_params = []
        for i in range(self.model.materialCount):
            mat = self.model.materials[i]
            gidx = i - offset
            gmeta = glb_mats[gidx] if 0 <= gidx < len(glb_mats) else {}
            name = gmeta.get("name", "")
            pbr = gmeta.get("pbrMetallicRoughness", {})
            c = mat.maps[rl.MATERIAL_MAP_ALBEDO].color
            is_gel_col = c.r > 200 and c.g > 200 and c.b > 200

            has_alb = 1 if mat.maps[rl.MATERIAL_MAP_ALBEDO].texture.id > 1 else 0
            has_nrm = 1 if mat.maps[rl.MATERIAL_MAP_NORMAL].texture.id > 0 else 0
            has_mr = 1 if (
                mat.maps[rl.MATERIAL_MAP_METALNESS].texture.id > 0
                and mat.maps[rl.MATERIAL_MAP_ROUGHNESS].texture.id > 0
            ) else 0

            params = {
                "kind": "armor",
                "has_alb": has_alb,
                "has_nrm": has_nrm,
                "has_mr": has_mr,
                "metallic": 0.78,
                "roughness": 0.44,
                "sheen": 0.45,
                "sheen_col": (0.9, 0.85, 0.85),
                "subsurface": 0.2,
                "glow_col": (1.0, 0.55, 0.15),
                "glow_int": 2.5,
                "glow_mode": 0,
            }

            if name == "XQ_Armor_Core" or (dragon and c.g > 240 and c.r < 120 and c.b < 200):
                # Dragon: glowing gel core inside the helm seen through hollow eyes
                prog = self.assets.gel
                mat.maps[rl.MATERIAL_MAP_ALBEDO].color = rl.WHITE
                params["kind"] = "gel"
            elif dragon and (name == "XQ_Gel" or is_gel_col):
                # Dragon body stays polished gold armor plate (hollow-eyed gold silhouette)
                prog = self.assets.armor
                mat.maps[rl.MATERIAL_MAP_ALBEDO].color = (255, 172, 44, 255)
                mat.maps[rl.MATERIAL_MAP_METALNESS].value = 1.0
                params.update(metallic=0.95, roughness=0.18)
            elif name == "XQ_Gel" or (not glb_mats and is_gel_col):
                prog = self.assets.gel
                mat.maps[rl.MATERIAL_MAP_ALBEDO].color = rl.WHITE
                params["kind"] = "gel"
            elif dragon and (name == "XQ_Armor_Ruby" or (c.r > 150 and c.g < 40 and c.b < 40)):
                prog = self.assets.armor
                mat.maps[rl.MATERIAL_MAP_ALBEDO].color = (c.r, c.g, c.b, 8)
                params.update(metallic=0.55, roughness=0.14)
            elif name.startswith("XQ_Glow_"):
                prog = self.assets.glow
                params["kind"] = "glow"
                if "Lantern" in name:
                    params.update(glow_col=(1.0, 0.56, 0.14), glow_int=1.45, glow_mode=0)
                elif "Arcane" in name:
                    params.update(glow_col=(0.15, 0.88, 1.0), glow_int=1.40, glow_mode=1)
                elif "Ember" in name:
                    params.update(glow_col=(1.0, 0.30, 0.08), glow_int=1.45, glow_mode=1)
                else:
                    params.update(glow_col=(1.0, 0.42, 0.14), glow_int=1.35, glow_mode=2)
            elif (name.startswith("PH_Cloth_") or name.startswith("PH_Leather_")
                  or name in ("rubber_boots", "fishermans_hat", "old_gas_mask", "stick_grenade")):
                prog = self.assets.cloth
                params["kind"] = "cloth"
                if "VelvetBlack" in name:          # the Advisor's black cape: a cool, neutral sheen
                    params.update(roughness=0.74, sheen=0.70, sheen_col=(0.62, 0.66, 0.78), subsurface=0.10)
                elif "Velvet" in name:
                    params.update(roughness=0.72, sheen=0.88, sheen_col=(1.0, 0.36, 0.44), subsurface=0.40)
                elif "Silk" in name:
                    params.update(roughness=0.34, sheen=0.82, sheen_col=(1.0, 0.86, 0.50), subsurface=0.35)
                elif "Jacquard" in name or "Floral" in name:
                    params.update(roughness=0.46, sheen=0.68, sheen_col=(0.95, 0.82, 0.62), subsurface=0.22)
                elif "Denim" in name or "Linen" in name or "fishermans_hat" in name:
                    params.update(roughness=0.78, sheen=0.42, sheen_col=(0.84, 0.88, 0.94), subsurface=0.18)
                elif "boots" in name:
                    params.update(roughness=0.36, sheen=0.14, sheen_col=(0.75, 0.78, 0.82), subsurface=0.02)
                else:
                    params.update(roughness=0.52, sheen=0.18, sheen_col=(0.92, 0.80, 0.70), subsurface=0.05)
            else:
                prog = self.assets.armor
                met_f = pbr.get("metallicFactor")
                rgh_f = pbr.get("roughnessFactor")
                if name == "kite_shield_body":
                    met, rgh = 0.06, 0.60
                elif name == "pocket_watch_glass":
                    met, rgh = 0.14, 0.12
                elif name == "PH_Metal_Worn":
                    met, rgh = 0.72, 0.42
                else:
                    met = float(met_f) if met_f is not None else 0.86
                    rgh = float(rgh_f) if rgh_f is not None else (0.28 if has_mr else 0.44)
                params.update(metallic=met, roughness=rgh)

            mat.shader = prog.shader
            self._mat_progs.append(prog)
            self._mat_params.append(params)

    _JIG_SPECS = {
        "Jig_Cape_01":    (4.2, 0.52, (-0.03, 0.24), (-0.22, 0.22), (-0.30, 0.30)),
        "Jig_Cape_02":    (3.4, 0.44, (-0.08, 0.30), (-0.26, 0.26), (-0.34, 0.34)),
        "Jig_Cape_03":    (2.8, 0.38, (-0.12, 0.34), (-0.30, 0.30), (-0.38, 0.38)),
        "Jig_Plume_01":   (5.8, 0.32, (-0.50, 0.55), (-0.55, 0.55), (-0.35, 0.35)),
        "Jig_Plume_02":   (4.8, 0.28, (-0.55, 0.65), (-0.65, 0.65), (-0.40, 0.40)),
        "Jig_HatWing_L":  (6.4, 0.28, (-0.20, 0.20), (-0.45, 0.45), (-0.32, 0.52)),
        "Jig_HatWing_R":  (6.4, 0.28, (-0.20, 0.20), (-0.45, 0.45), (-0.52, 0.32)),
        "Jig_Pauldron_L": (7.6, 0.52, (-0.18, 0.18), (-0.14, 0.14), (-0.14, 0.28)),
        "Jig_Pauldron_R": (7.6, 0.52, (-0.18, 0.18), (-0.14, 0.14), (-0.28, 0.14)),
        "Jig_Sleeve_L":   (4.6, 0.38, (-0.50, 0.50), (-0.28, 0.28), (-0.42, 0.42)),
        "Jig_Sleeve_R":   (4.6, 0.38, (-0.50, 0.50), (-0.28, 0.28), (-0.42, 0.42)),
        "Jig_Skirt_F_01": (5.0, 0.46, (-0.55, 0.05), (-0.25, 0.25), (-0.32, 0.32)),
        "Jig_Skirt_F_02": (4.0, 0.38, (-0.62, 0.12), (-0.30, 0.30), (-0.36, 0.36)),
        "Jig_Skirt_B_01": (4.8, 0.45, (-0.04, 0.60), (-0.25, 0.25), (-0.34, 0.34)),
        "Jig_Skirt_B_02": (3.9, 0.37, (-0.10, 0.68), (-0.30, 0.30), (-0.38, 0.38)),
        "Jig_Hip_L":      (4.4, 0.35, (-0.45, 0.52), (-0.30, 0.30), (-0.04, 0.55)),
        "Jig_Hip_R":      (4.4, 0.35, (-0.45, 0.52), (-0.30, 0.30), (-0.55, 0.04)),
        "Jig_Pack":       (7.2, 0.48, (-0.04, 0.22), (-0.14, 0.14), (-0.18, 0.18)),
        "Jig_Pendant":    (5.6, 0.34, (-0.48, 0.04), (-0.35, 0.35), (-0.45, 0.45)),
    }

    # Plates hanging from the hips ride on these jiggle bones. Each gets probe points along its
    # plate's lower edge (bind-pose model space, raylib axes: x = left, y = up, z = forward),
    # from xq_rig.JIG_BONES: Blender (x, y, z) -> raylib (x, z, -y).
    _LEG_PROBES = {
        "Jig_Skirt_F_01": [(-0.08, 0.80, 0.15), (0.0, 0.80, 0.15), (0.08, 0.80, 0.15),
                           (-0.08, 0.68, 0.17), (0.0, 0.68, 0.17), (0.08, 0.68, 0.17)],
        "Jig_Skirt_F_02": [(-0.08, 0.55, 0.18), (0.0, 0.55, 0.18), (0.08, 0.55, 0.18),
                           (-0.08, 0.42, 0.19), (0.0, 0.42, 0.19), (0.08, 0.42, 0.19)],
        "Jig_Skirt_B_01": [(-0.08, 0.80, -0.16), (0.0, 0.80, -0.16), (0.08, 0.80, -0.16),
                           (-0.08, 0.68, -0.19), (0.0, 0.68, -0.19), (0.08, 0.68, -0.19)],
        "Jig_Skirt_B_02": [(-0.08, 0.55, -0.21), (0.0, 0.55, -0.21), (0.08, 0.55, -0.21),
                           (-0.08, 0.42, -0.23), (0.0, 0.42, -0.23), (0.08, 0.42, -0.23)],
        "Jig_Hip_L": [(0.18, 0.80, 0.05), (0.18, 0.80, -0.05), (0.20, 0.68, 0.05), (0.20, 0.68, -0.05)],
        "Jig_Hip_R": [(-0.18, 0.80, 0.05), (-0.18, 0.80, -0.05), (-0.20, 0.68, 0.05), (-0.20, 0.68, -0.05)],
    }
    # Leg collision volumes around the wearer's own legs: (top bone, bottom bone, r_top, r_bottom).
    # Radii include the fitted armour on the leg, so a hip plate meets the greave, not the skin.
    _LEG_CAPSULES = (("Thigh_L", "Calf_L", 0.100, 0.072), ("Calf_L", "Foot_L", 0.068, 0.054),
                     ("Thigh_R", "Calf_R", 0.100, 0.072), ("Calf_R", "Foot_R", 0.068, 0.054))

    def _init_secondary_bones(self) -> None:
        sk = self.model.skeleton
        self._jigs = []
        for idx, name in enumerate(self.bone_names):
            spec = self._JIG_SPECS.get(name)
            if spec is None:
                continue
            if name.startswith("Jig_Cape_"):
                kind_code, param = 0, (int(name[-1]) - 1) * 0.85
            elif name.startswith("Jig_Plume_"):
                kind_code, param = 1, (int(name[-1]) - 1) * 0.7
            elif name.startswith("Jig_HatWing_"):
                kind_code, param = 2, 1.0 if name.endswith("_L") else -1.0
            elif name.startswith("Jig_Pauldron_"):
                kind_code, param = 3, 1.0 if name.endswith("_L") else -1.0
            elif name.startswith("Jig_Sleeve_"):
                kind_code, param = 4, 1.0 if name.endswith("_L") else -1.0
            elif name.startswith("Jig_Skirt_F_"):
                kind_code, param = 5, (int(name[-1]) - 1) * 0.75
            elif name.startswith("Jig_Skirt_B_"):
                kind_code, param = 6, (int(name[-1]) - 1) * 0.75
            elif name.startswith("Jig_Hip_"):
                kind_code, param = 7, 1.0 if name.endswith("_L") else -1.0
            elif name == "Jig_Pack":
                kind_code, param = 8, 0.0
            else:  # Jig_Pendant
                kind_code, param = 9, 0.0
            parent = int(sk.bones[idx].parent)
            tr = sk.bindPose[idx].translation
            piv = (float(tr.x), float(tr.y), float(tr.z))
            w = 2.0 * math.pi * spec[0]
            self._jigs.append([
                idx, parent, kind_code, param, w,
                translate((-piv[0], -piv[1], -piv[2])),
                translate(piv),
                spec,
                [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],  # [rx, vx, ry, vy, rz, vz]
                piv,
                self._LEG_PROBES.get(name),      # plates that must not pass through the legs
            ])
        self._sec_init = False
        self._sec_time = 0.0
        self._sec_prev_pos = (0.0, 0.0, 0.0)
        self._sec_prev_yaw = 0.0
        self._sec_prev_vy = 0.0
        self._sec_hands = {"Hand_L": (0.0, 0.0, 0.0), "Hand_R": (0.0, 0.0, 0.0), "Chest": (0.0, 0.0, 0.0)}
        self._idx_chest = self.bone_index.get("Chest", -1)
        self._idx_hand_l = self.bone_index.get("Hand_L", -1)
        self._idx_hand_r = self.bone_index.get("Hand_R", -1)
        # the knee is the head of the Calf bone (there is no Knee bone in the 54-bone rig)
        self._idx_knee_l = self.bone_index.get("Calf_L", -1)
        self._idx_knee_r = self.bone_index.get("Calf_R", -1)
        self._leg_caps = [(self.bone_index.get(a, -1), self.bone_index.get(b, -1), ra, rb)
                          for a, b, ra, rb in self._LEG_CAPSULES]
        # Contact tolerance per probe (a hair, so plates resting on a leg don't jitter); any real
        # overlap - in the default pose too - is pushed out.
        bind_caps = []
        for ia, ib, ra, rb in self._leg_caps:
            if ia >= 0 and ib >= 0:
                ta, tb = sk.bindPose[ia].translation, sk.bindPose[ib].translation
                bind_caps.append(((float(ta.x), float(ta.y), float(ta.z)), (float(tb.x), float(tb.y), float(tb.z)), ra, rb))
        for item in self._jigs:
            probes = item[10]
            if not probes:
                item.append(None)
                continue
            allow = []
            for pt in probes:
                pen = 0.0
                for a, b, ra, rb in bind_caps:
                    h = self._capsule_push(pt, a, b, ra, rb)
                    if h:
                        pen = max(pen, h[0])
                allow.append(0.003)                # tiny contact tolerance only (no rest overlap kept)
            item.append(allow)
        self._idx_thigh_l = self.bone_index.get("Thigh_L", -1)
        self._idx_thigh_r = self.bone_index.get("Thigh_R", -1)
        self._idx_foot_l = self.bone_index.get("Foot_L", -1)
        self._idx_foot_r = self.bone_index.get("Foot_R", -1)
        self.foot_ik_terrain = None
        self.floor_terrain = None          # ground under resting weapons (_clear_floor)
        self._ik_pelvis_y = 0.0
        self._ik_foot_dy = [0.0, 0.0]
        self._ik_chains = []
        for sfx, th, ca, ft in (
            ("L", self._idx_thigh_l, self._idx_knee_l, self._idx_foot_l),
            ("R", self._idx_thigh_r, self._idx_knee_r, self._idx_foot_r),
        ):
            if th >= 0 and ca >= 0 and ft >= 0:
                sk_ik = self.model.skeleton
                desc = []
                for bi in range(sk_ik.boneCount):
                    j = int(sk_ik.bones[bi].parent)
                    while j >= 0:
                        if j == ft:
                            desc.append(bi)
                            break
                        j = int(sk_ik.bones[j].parent)
                self._ik_chains.append((th, ca, ft, tuple(desc)))

    @staticmethod
    def _spring_axis(x: float, v: float, target: float, w: float, zeta: float,
                     lo: float, hi: float, h: float) -> tuple[float, float]:
        acc = (w * w) * (target - x) - (2.0 * zeta * w) * v
        v += acc * h
        x += v * h
        if x < lo:
            x, v = lo, max(0.0, -0.25 * v)
        elif x > hi:
            x, v = hi, min(0.0, -0.25 * v)
        return x, v

    def _step_secondary_bones(self, dt: float) -> None:
        if not self._jigs:
            return
        pose = self.model.currentPose

        def _ppos(idx: int) -> tuple[float, float, float]:
            if idx < 0:
                return (0.0, 0.0, 0.0)
            tr = pose[idx].translation
            return (float(tr.x), float(tr.y), float(tr.z))

        if not self._sec_init:
            self._sec_prev_pos = self.position
            self._sec_prev_yaw = self.yaw
            self._sec_prev_vy = 0.0
            self._sec_hands["Hand_L"] = _ppos(self._idx_hand_l)
            self._sec_hands["Hand_R"] = _ppos(self._idx_hand_r)
            self._sec_hands["Chest"] = _ppos(self._idx_chest)
            self._sec_init = True

        if dt > 1e-4 and not self.frozen:
            clamped_dt = min(dt, 0.05)
            inv_dt = 1.0 / max(clamped_dt, 1e-4)
            dx = self.position[0] - self._sec_prev_pos[0]
            dy = self.position[1] - self._sec_prev_pos[1]
            dz = self.position[2] - self._sec_prev_pos[2]
            vx, vy, vz = dx * inv_dt, dy * inv_dt, dz * inv_dt
            ay = max(-30.0, min(30.0, (vy - self._sec_prev_vy) * inv_dt))
            self._sec_prev_pos = self.position
            self._sec_prev_vy = vy

            dyaw = (self.yaw - self._sec_prev_yaw + math.pi) % (2.0 * math.pi) - math.pi
            w_yaw = max(-14.0, min(14.0, dyaw * inv_dt))
            self._sec_prev_yaw = self.yaw

            sy, cy = math.sin(self.yaw), math.cos(self.yaw)
            v_fwd = max(-14.0, min(14.0, vx * sy + vz * cy))
            v_lat = max(-14.0, min(14.0, vx * cy - vz * sy))
            speed = math.hypot(v_fwd, v_lat)

            cur_hl, cur_hr, cur_ch = _ppos(self._idx_hand_l), _ppos(self._idx_hand_r), _ppos(self._idx_chest)
            vhl = mul(sub(cur_hl, self._sec_hands["Hand_L"]), inv_dt)
            vhr = mul(sub(cur_hr, self._sec_hands["Hand_R"]), inv_dt)
            vch = mul(sub(cur_ch, self._sec_hands["Chest"]), inv_dt)
            self._sec_hands["Hand_L"] = cur_hl
            self._sec_hands["Hand_R"] = cur_hr
            self._sec_hands["Chest"] = cur_ch

            kl, kr = _ppos(self._idx_knee_l), _ppos(self._idx_knee_r)
            tl, tr_ = _ppos(self._idx_thigh_l), _ppos(self._idx_thigh_r)
            leg_fwd = max(0.0, kl[2] - tl[2] - 0.04, kr[2] - tr_[2] - 0.04)
            leg_back = max(0.0, tl[2] - kl[2] - 0.06, tr_[2] - kr[2] - 0.06)
            leg_flare = min(0.28, max(abs(kl[0] - tl[0]), abs(kr[0] - tr_[0])) * 0.65)

            self._sec_time += clamped_dt
            t = self._sec_time
            n_sub = max(1, min(4, int(math.ceil(clamped_dt / 0.016))))
            h = clamped_dt / n_sub
            imp_kick = 0.018 * ay - 0.08 * vch[1]

            for item in self._jigs:
                _, _, kind_code, param, w, _, _, (_, zeta, rxl, ryl, rzl), st = item[:9]
                wave_a = 0.045 + 0.028 * min(speed, 7.0)

                if kind_code == 0:
                    tx = (0.05 + 0.075 * max(v_fwd, 0.0) + 0.03 * max(-v_fwd, 0.0)
                          + 0.055 * max(-vy, 0.0) + 0.35 * leg_back
                          + wave_a * math.sin(t * 4.2 - param))
                    ty = -0.045 * w_yaw + 0.45 * wave_a * math.cos(t * 3.1 - param)
                    tz = -0.055 * v_lat + 0.04 * w_yaw + 0.5 * wave_a * math.sin(t * 3.7 - param)
                elif kind_code == 1:
                    tx = (0.06 - 0.055 * max(-6.0, min(6.0, vy)) + 0.035 * abs(v_fwd)
                          - 0.025 * ay + 0.06 * math.sin(t * 5.8 - param))
                    ty = -0.075 * v_lat + 0.085 * w_yaw + 0.05 * math.cos(t * 4.9 - param)
                    tz = 0.035 * v_lat + 0.03 * math.sin(t * 4.3 - param)
                elif kind_code == 2:
                    tx = -0.012 * ay + 0.03 * math.sin(t * 5.0)
                    ty = param * (0.04 + 0.048 * max(v_fwd, 0.0)) + 0.04 * w_yaw
                    tz = param * (0.035 - 0.035 * max(-6.0, min(6.0, vy))
                                  + 0.022 * ay + 0.055 * math.sin(t * 6.4)) - 0.025 * v_lat
                elif kind_code == 3:
                    hv = vhl if param > 0 else vhr
                    tx = -0.04 * max(-4.0, min(4.0, hv[2]))
                    ty = 0.02 * w_yaw
                    tz = param * (0.03 + 0.04 * max(0.0, hv[1]) + 0.012 * abs(ay))
                elif kind_code == 4:
                    hv = vhl if param > 0 else vhr
                    tx = (0.06 * max(-6.0, min(6.0, -hv[2] + v_fwd))
                          + 0.045 * math.sin(t * 5.0 + param))
                    ty = 0.035 * w_yaw
                    tz = (param * (0.04 + 0.045 * max(-6.0, min(6.0, -hv[1] - vy)))
                          - 0.045 * v_lat + 0.03 * math.cos(t * 4.4))
                elif kind_code == 5:
                    tx = -(0.04 + 1.05 * leg_fwd + 0.04 * max(-v_fwd, 0.0)
                           + 0.035 * max(-vy, 0.0) + 0.03 * math.sin(t * 4.6 - param))
                    ty = -0.03 * w_yaw
                    tz = -0.04 * v_lat + 0.03 * math.sin(t * 3.8 - param)
                elif kind_code == 6:
                    tx = (0.05 + 1.05 * leg_back + 0.065 * max(v_fwd, 0.0)
                          + 0.04 * max(-vy, 0.0) + 0.035 * math.sin(t * 4.4 - param))
                    ty = -0.035 * w_yaw
                    tz = -0.045 * v_lat + 0.03 * math.sin(t * 3.6 - param)
                elif kind_code == 7:
                    tx = 0.065 * max(-5.0, min(6.0, v_fwd)) + 0.04 * math.sin(t * 4.2 + param)
                    ty = -0.045 * w_yaw + 0.035 * math.cos(t * 3.5 + param)
                    tz = (param * (0.05 + leg_flare + 0.045 * abs(w_yaw) + 0.035 * max(-vy, 0.0))
                          - 0.05 * v_lat + 0.03 * math.sin(t * 4.8))
                elif kind_code == 8:
                    tx = 0.02 + 0.018 * max(v_fwd, 0.0) + 0.010 * max(-8.0, min(8.0, abs(ay)))
                    ty = -0.015 * w_yaw
                    tz = -0.018 * v_lat + 0.015 * imp_kick
                else:  # Jig_Pendant
                    tx = -(0.04 + 0.05 * max(-v_fwd, 0.0) + 0.04 * max(-vy, 0.0)
                           + abs(0.05 * math.sin(t * 4.0)) + max(0.0, -imp_kick))
                    ty = -0.04 * w_yaw
                    tz = -0.055 * v_lat + 0.04 * w_yaw + 0.035 * math.sin(t * 3.9)

                for _ in range(n_sub):
                    st[0], st[1] = self._spring_axis(st[0], st[1], tx, w, zeta, rxl[0], rxl[1], h)
                    st[2], st[3] = self._spring_axis(st[2], st[3], ty, w, zeta, ryl[0], ryl[1], h)
                    st[4], st[5] = self._spring_axis(st[4], st[5], tz, w, zeta, rzl[0], rzl[1], h)

        mats = self.model.boneMatrices
        caps = self._leg_capsules_now(pose)
        for idx, parent, _, _, _, p_inv, p_fwd, _, st, piv, probes, allow in self._jigs:
            r_spring = compose(C.MatrixRotateZ(st[4]), C.MatrixRotateY(st[2]), C.MatrixRotateX(st[0]))
            d_b = compose(p_inv, r_spring, p_fwd, self.bone_delta(parent))
            if probes and caps:
                d_b = self._collide_with_legs(d_b, piv, probes, caps, st, allow)
            self._deltas[idx] = d_b
            mats[idx] = d_b

    def _leg_capsules_now(self, pose) -> list:
        """The wearer's leg capsules in current model space: [(a, b, r_a, r_b)]."""
        out = []
        for ia, ib, ra, rb in getattr(self, "_leg_caps", ()):
            if ia < 0 or ib < 0:
                continue
            ta, tb = pose[ia].translation, pose[ib].translation
            out.append(((float(ta.x), float(ta.y), float(ta.z)), (float(tb.x), float(tb.y), float(tb.z)), ra, rb))
        return out

    @staticmethod
    def _capsule_push(p, a, b, ra, rb):
        """(penetration depth, point on the capsule surface to move p to) or None (inlined scalar fast-path)."""
        ax, ay, az = a
        abx = b[0] - ax
        aby = b[1] - ay
        abz = b[2] - az
        L2 = abx * abx + aby * aby + abz * abz
        if L2 < 1e-8:
            L2 = 1e-8
        px, py, pz = p
        t = ((px - ax) * abx + (py - ay) * aby + (pz - az) * abz) / L2
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
        qx = ax + abx * t
        qy = ay + aby * t
        qz = az + abz * t
        r = ra + (rb - ra) * t
        if r <= 0.0:
            return None
        dx = px - qx
        dy = py - qy
        dz = pz - qz
        d2 = dx * dx + dy * dy + dz * dz
        if d2 >= r * r or d2 < 1e-12:
            return None
        dist = math.sqrt(d2)
        s = r / dist
        return r - dist, (qx + dx * s, qy + dy * s, qz + dz * s)

    def _collide_with_legs(self, d_b, piv, probes, caps, st, allow=None):
        """Self-collision for a hip plate: if any probe on the plate's edge is inside the wearer's
        leg capsules, swing the plate about its hinge (the jiggle bone's pivot) just far enough to
        rest on the leg, and stop its spring there - so a lifted knee pushes the plate up instead
        of passing through it. Two passes settle plates touching two capsules."""
        # Pre-compute segment vectors once per call for fast squared-distance rejection
        cap_data = []
        for a, b, ra, rb in caps:
            ax, ay, az = a
            abx, aby, abz = b[0] - ax, b[1] - ay, b[2] - az
            L2 = abx * abx + aby * aby + abz * abz
            cap_data.append((ax, ay, az, abx, aby, abz, 1.0 / (L2 if L2 > 1e-8 else 1e-8), ra, rb - ra))

        sqrt = math.sqrt
        for _ in range(2):
            m0, m1, m2 = d_b.m0, d_b.m1, d_b.m2
            m4, m5, m6 = d_b.m4, d_b.m5, d_b.m6
            m8, m9, m10 = d_b.m8, d_b.m9, d_b.m10
            m12, m13, m14 = d_b.m12, d_b.m13, d_b.m14
            worst_pen = 0.0
            worst_cur = None
            worst_tgt = None
            for k, pt in enumerate(probes):
                tx, ty, tz = pt
                px = m0 * tx + m4 * ty + m8 * tz + m12
                py = m1 * tx + m5 * ty + m9 * tz + m13
                pz = m2 * tx + m6 * ty + m10 * tz + m14
                slack = allow[k] if allow else 0.0
                for ax, ay, az, abx, aby, abz, inv_L2, ra, dr in cap_data:
                    t = ((px - ax) * abx + (py - ay) * aby + (pz - az) * abz) * inv_L2
                    if t < 0.0:
                        t = 0.0
                    elif t > 1.0:
                        t = 1.0
                    r = ra + dr * t - slack
                    if r <= 0.0:
                        continue
                    qx = ax + abx * t
                    qy = ay + aby * t
                    qz = az + abz * t
                    dx = px - qx
                    dy = py - qy
                    dz = pz - qz
                    d2 = dx * dx + dy * dy + dz * dz
                    if d2 < r * r and d2 > 1e-12:
                        dist = sqrt(d2)
                        pen = r - dist
                        if pen > worst_pen:
                            s = r / dist
                            worst_pen = pen
                            worst_cur = (px, py, pz)
                            worst_tgt = (qx + dx * s, qy + dy * s, qz + dz * s)
            if worst_cur is None:
                return d_b
            pvx, pvy, pvz = piv
            pc = (
                m0 * pvx + m4 * pvy + m8 * pvz + m12,
                m1 * pvx + m5 * pvy + m9 * pvz + m13,
                m2 * pvx + m6 * pvy + m10 * pvz + m14,
            )
            va = (worst_cur[0] - pc[0], worst_cur[1] - pc[1], worst_cur[2] - pc[2])
            vb = (worst_tgt[0] - pc[0], worst_tgt[1] - pc[1], worst_tgt[2] - pc[2])
            na = sqrt(va[0] * va[0] + va[1] * va[1] + va[2] * va[2])
            nb = sqrt(vb[0] * vb[0] + vb[1] * vb[1] + vb[2] * vb[2])
            if na < 1e-5 or nb < 1e-5:
                return d_b
            cx = va[1] * vb[2] - va[2] * vb[1]
            cy = va[2] * vb[0] - va[0] * vb[2]
            cz = va[0] * vb[1] - va[1] * vb[0]
            cl = sqrt(cx * cx + cy * cy + cz * cz)
            if cl < 1e-7:
                return d_b
            ang = math.acos(max(-1.0, min(1.0, (va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2]) / (na * nb))))
            axis = (cx / cl, cy / cl, cz / cl)
            best = None
            for sgn in (1.0, -1.0):                    # pick the rotation sense that reaches the surface
                rot = compose(translate((-pc[0], -pc[1], -pc[2])),
                              C.MatrixRotate(v3(*axis), sgn * ang * 1.05), translate(pc))
                rp = xform_point(rot, worst_cur)
                ex, ey, ez = rp[0] - worst_tgt[0], rp[1] - worst_tgt[1], rp[2] - worst_tgt[2]
                err = ex * ex + ey * ey + ez * ez
                if best is None or err < best[0]:
                    best = (err, rot)
            d_b = compose(d_b, best[1])
            st[1] = st[3] = st[5] = 0.0                # the plate rests on the leg: no bounce back through
        return d_b

    # -- animation -----------------------------------------------------------------
    @staticmethod
    def _is_combat_clip(clip: str | None) -> bool:
        return bool(clip) and clip.startswith(COMBAT_CLIPS_PREFIX)

    def play(self, clip: str, restart: bool = True, speed: float = 1.0) -> None:
        if clip == self.clip and not restart:
            return
        from_combat = self._is_combat_clip(self.clip)
        to_combat = self._is_combat_clip(clip)
        if clip in CLIMB_TRANSITION_CLIPS or self.clip in CLIMB_TRANSITION_CLIPS:
            self.fade_sec = CLIMB_TRANSITION_FADE
            self.pose_hold_t = 0.0
        elif from_combat and clip == "Anim_Idle":
            # Hold combat follow-through stance briefly (so next combo click never drops to idle!),
            # then gracefully smoothstep back to neutral idle over IDLE_RECOVER_FADE.
            self.fade_sec = IDLE_RECOVER_FADE
            self.pose_hold_t = 0.42 if self.family == "bow" else 0.18
        elif from_combat and clip in ("Anim_Walk", "Anim_Run"):
            self.fade_sec = MOVE_RECOVER_FADE
            self.pose_hold_t = 0.0
        elif from_combat and to_combat:
            self.fade_sec = COMBO_CHAIN_FADE
            self.pose_hold_t = 0.0
        else:
            self.fade_sec = CROSSFADE_SEC
            self.pose_hold_t = 0.0
        # Preserve the held combat pose if interrupted mid-hold before the blend back to Idle started
        if self.pose_hold_t <= 0.0 and self.prev_clip and self.fade < 0.05 and self._is_combat_clip(self.prev_clip):
            pass  # keep prev_clip / prev_time as the true source pose!
        else:
            # Interrupted while still blending: fade on from the mixed pose on screen. Fading from
            # the newer clip alone would drop the older one and snap the body to another pose.
            self._from_snap = bool(self.prev_clip) and self.fade < 1.0 and self._snap_ready
            if self._from_snap:
                ffi.memmove(self._snap_buf, self._mix_buf, ffi.sizeof(self._snap_buf))
            self.prev_clip, self.prev_time, self.prev_speed = self.clip, self.clip_time, self.speed
        self.clip = clip
        self.clip_time = 0.0
        self.speed = speed
        self.fade = 0.0

    def blend_loop(self, clip: str) -> None:
        """Cross-fade to another loop at the same phase (walk <-> run keeps the step)."""
        if clip == self.clip:
            return
        length = self.clip_length()
        phase = (self.clip_time / length) % 1.0 if length > 0 else 0.0
        speed = self.speed
        self.play(clip)
        self.clip_time = phase * self.clip_length()
        self.speed = speed

    def use_showcase_clips(self) -> bool:
        """Bind per-piece cinematic Anim_Intro and Anim_Idle clips to this rig."""
        clips = self.assets.showcase_clips(self.piece_key)
        for name, (anim, meta) in clips.items():
            self._custom_clips[name] = (anim, meta)
        return bool(clips)

    def _clip_entry(self, clip: str) -> tuple[object, dict]:
        custom = self._custom_clips.get(clip)
        if custom is not None:
            return custom
        return self.assets.clips[self.family][clip], self.assets.clip_meta(self.family, clip)

    def _clip_meta(self, clip: str) -> dict:
        custom = self._custom_clips.get(clip)
        if custom is not None:
            return custom[1]
        return self.assets.clip_meta(self.family, clip)

    def clip_length(self, clip: str | None = None) -> float:
        meta = self._clip_meta(clip or self.clip)
        return (meta["frames"] - 1) / meta["fps"]

    def clip_frame(self) -> float:
        return self.clip_time * self.assets.manifest["fps"]

    def clip_done(self) -> bool:
        meta = self._clip_meta(self.clip)
        return not meta["loop"] and self.clip_time >= self.clip_length()

    def _frame_of(self, clip: str, t: float) -> float:
        meta = self._clip_meta(clip)
        n = meta["frames"] - 1
        f = t * meta["fps"]
        return (f % n) if meta["loop"] else min(f, float(n))

    def update_pose(self, dt: float) -> None:
        if not self.frozen:
            self.clip_time += dt * self.speed
            if self.prev_clip:
                self.prev_time += dt * self.prev_speed
            if self.pose_hold_t > 0.0:
                self.pose_hold_t = max(0.0, self.pose_hold_t - dt)
            else:
                self.fade = min(1.0, self.fade + dt / max(1e-3, self.fade_sec))
        clips = self.assets.clips[self.family]
        cur, _ = self._clip_entry(self.clip)
        legs_local = None
        if self.leg_w > 1e-3 and self.leg_clip in clips:
            if not self.frozen:
                self.leg_time += dt * self.leg_speed
            C.UpdateModelAnimation(self.model, clips[self.leg_clip], self._frame_of(self.leg_clip, self.leg_time))
            pose = self.model.currentPose
            hip_inv = invert(transform_to_matrix(pose[self._hips_bone]))
            legs_local = [(b, compose(transform_to_matrix(pose[b]), hip_inv)) for b in self._legs]
        if self.prev_clip and self.fade < 1.0:
            prev, _ = self._clip_entry(self.prev_clip)
            # Cubic smoothstep blend feels much more natural & less robotic than raw linear fade
            f_blend = self.fade * self.fade * (3.0 - 2.0 * self.fade)
            if self._from_snap:
                C.UpdateModelAnimationEx(self.model, self._snap_anim[0], 0.0,
                                         cur, self._frame_of(self.clip, self.clip_time), f_blend)
            else:
                C.UpdateModelAnimationEx(self.model, prev, self._frame_of(self.prev_clip, self.prev_time),
                                         cur, self._frame_of(self.clip, self.clip_time), f_blend)
            # Remember the mixed pose (before aim tilt / foot IK) in case this fade is interrupted.
            ffi.memmove(self._mix_buf, self.model.currentPose, ffi.sizeof(self._mix_buf))
            self._snap_ready = True
        else:
            self._from_snap = self._snap_ready = False
            C.UpdateModelAnimation(self.model, cur, self._frame_of(self.clip, self.clip_time))
        if legs_local is not None:
            self._apply_legs(legs_local)
        a = self.aim_pitch * self.pitch_w
        if self.flinch_t >= 0.0:
            # (30) hit reaction: the upper body snaps back ~16 deg in 50 ms, then eases forward
            self.flinch_t += dt
            t = self.flinch_t
            w = t / 0.05 if t < 0.05 else math.exp(-(t - 0.05) * 9.0)
            a -= 0.28 * self.flinch_k * w
            if t > 0.6:
                self.flinch_t = -1.0
        if abs(a) > 1e-3:
            self._tilt_upper(a)
        self._apply_foot_ik(dt)
        self._deltas.clear()
        self._step_secondary_bones(dt)

    def flinch(self, strength: float = 1.0) -> None:
        self.flinch_t, self.flinch_k = 0.0, strength

    def _apply_legs(self, legs_local) -> None:
        """Hang the walk-cycle legs (pelvis-relative) from the attack's pelvis, blended by leg_w."""
        pose = self.model.currentPose
        hips = transform_to_matrix(pose[self._hips_bone])
        mats = self.model.boneMatrices
        w = self.leg_w
        for b, local in legs_local:
            m = compose(local, hips)
            t = pose[b]
            p = xform_point(m, (0.0, 0.0, 0.0))
            q = C.QuaternionFromMatrix(m)
            if w < 0.999:
                q = C.QuaternionSlerp(t.rotation, q, w)
                p = (t.translation.x + (p[0] - t.translation.x) * w, t.translation.y + (p[1] - t.translation.y) * w,
                     t.translation.z + (p[2] - t.translation.z) * w)
            t.translation.x, t.translation.y, t.translation.z = p
            t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w = q.x, q.y, q.z, q.w
            mats[b] = compose(self.bind_inv[b], transform_to_matrix(t))

    def _apply_foot_ik(self, dt: float) -> None:
        """2-Bone analytical Foot IK & pelvis slope grounding on hills and stairs."""
        chains = getattr(self, "_ik_chains", None)
        if not chains or len(chains) != 2:
            return
        terrain = getattr(self, "foot_ik_terrain", None)
        flat_arena = terrain is None or (terrain.height_fn is None and not terrain.boxes)
        if flat_arena and abs(self._ik_pelvis_y) < 1e-4 and abs(self._ik_foot_dy[0]) < 1e-4 and abs(self._ik_foot_dy[1]) < 1e-4:
            return
        pose = self.model.currentPose
        mats = self.model.boneMatrices
        inv_s = 1.0 / max(self.scale, 1e-3)
        k_smooth = min(1.0, max(0.0, dt) * 16.0) if dt > 0.0 else 1.0

        want_pelvis = 0.0
        want_dy = [0.0, 0.0]
        if not flat_arena and abs(self.roll) < 1e-3 and self.shatter < 0.25:
            root_y = self.position[1]
            for idx, (_th, _ca, ft, _desc) in enumerate(chains):
                ft_t = pose[ft].translation
                wp = xform_point(self.world, (ft_t.x, ft_t.y, ft_t.z))
                gy = terrain.surface_y(wp[0], wp[2])
                delta_w = max(-0.34, min(0.34, gy - root_y))
                want_dy[idx] = delta_w * inv_s
            want_pelvis = min(0.0, want_dy[0], want_dy[1])

        self._ik_pelvis_y += (want_pelvis - self._ik_pelvis_y) * k_smooth
        for idx in (0, 1):
            self._ik_foot_dy[idx] += (want_dy[idx] - self._ik_foot_dy[idx]) * k_smooth

        pelvis_dy = self._ik_pelvis_y
        max_leg = max(abs(self._ik_foot_dy[0] - pelvis_dy), abs(self._ik_foot_dy[1] - pelvis_dy))
        if abs(pelvis_dy) < 0.004 and max_leg < 0.005:
            return

        # Drop pelvis (and full rig) so the downhill foot always stays planted on slopes
        if abs(pelvis_dy) >= 0.004:
            bc_ik = self.model.skeleton.boneCount
            for b in range(bc_ik):
                t = pose[b]
                t.translation.y += pelvis_dy
                mats[b] = compose(self.bind_inv[b], transform_to_matrix(t))

        # Analytical 2-bone IK per leg for any foot raised onto an uphill slope or step
        for idx, (th, ca, ft, foot_desc) in enumerate(chains):
            lift = self._ik_foot_dy[idx] - pelvis_dy
            if abs(lift) < 0.006:
                continue
            p_th = (pose[th].translation.x, pose[th].translation.y, pose[th].translation.z)
            p_ca = (pose[ca].translation.x, pose[ca].translation.y, pose[ca].translation.z)
            p_ft = (pose[ft].translation.x, pose[ft].translation.y, pose[ft].translation.z)
            u_vec = sub(p_ca, p_th)
            l_vec = sub(p_ft, p_ca)
            L1 = length(u_vec)
            L2 = length(l_vec)
            if L1 < 1e-4 or L2 < 1e-4:
                continue
            tgt = (p_ft[0], p_ft[1] + lift, p_ft[2])
            to_t = sub(tgt, p_th)
            dist = length(to_t)
            min_d = abs(L1 - L2) + 0.04
            max_d = (L1 + L2) - 0.015
            if dist < 1e-4:
                continue
            d_clamped = max(min_d, min(max_d, dist))
            dir_t = mul(to_t, 1.0 / dist)
            tgt_clamped = add(p_th, mul(dir_t, d_clamped))

            # Pole vector: keep the knee bending naturally in its existing forward plane (+Z in model space)
            pole = (p_ca[0] - p_th[0], p_ca[1] - p_th[1], (p_ca[2] - p_th[2]) + 0.18)
            proj = pole[0] * dir_t[0] + pole[1] * dir_t[1] + pole[2] * dir_t[2]
            bend_dir = sub(pole, mul(dir_t, proj))
            b_len = length(bend_dir)
            if b_len < 1e-4:
                bend_dir = (0.0, 0.0, 1.0)
            else:
                bend_dir = mul(bend_dir, 1.0 / b_len)

            cos_a = max(-1.0, min(1.0, (L1 * L1 + d_clamped * d_clamped - L2 * L2) / (2.0 * L1 * d_clamped)))
            sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
            new_ca = add(p_th, add(mul(dir_t, L1 * cos_a), mul(bend_dir, L1 * sin_a)))
            new_u = sub(new_ca, p_th)
            new_l = sub(tgt_clamped, new_ca)

            q_th = self._quat_between(u_vec, new_u)
            q_ca = self._quat_between(l_vec, new_l)

            r_th = C.QuaternionMultiply(q_th, pose[th].rotation)
            pose[th].rotation.x, pose[th].rotation.y, pose[th].rotation.z, pose[th].rotation.w = r_th.x, r_th.y, r_th.z, r_th.w
            mats[th] = compose(self.bind_inv[th], transform_to_matrix(pose[th]))

            pose[ca].translation.x, pose[ca].translation.y, pose[ca].translation.z = new_ca
            r_ca = C.QuaternionMultiply(q_ca, pose[ca].rotation)
            pose[ca].rotation.x, pose[ca].rotation.y, pose[ca].rotation.z, pose[ca].rotation.w = r_ca.x, r_ca.y, r_ca.z, r_ca.w
            mats[ca] = compose(self.bind_inv[ca], transform_to_matrix(pose[ca]))

            d_ft = sub(tgt_clamped, p_ft)
            pose[ft].translation.x, pose[ft].translation.y, pose[ft].translation.z = tgt_clamped
            mats[ft] = compose(self.bind_inv[ft], transform_to_matrix(pose[ft]))
            for bi in foot_desc:
                tb = pose[bi]
                tb.translation.x += d_ft[0]
                tb.translation.y += d_ft[1]
                tb.translation.z += d_ft[2]
                mats[bi] = compose(self.bind_inv[bi], transform_to_matrix(tb))

    @staticmethod
    def _quat_between(a, b):
        """Shortest-arc quaternion rotating direction `a` onto direction `b`."""
        na, nb = norm(a), norm(b)
        dot = max(-1.0, min(1.0, na[0] * nb[0] + na[1] * nb[1] + na[2] * nb[2]))
        if dot > 0.9999:
            return C.QuaternionIdentity()
        cx = na[1] * nb[2] - na[2] * nb[1]
        cy = na[2] * nb[0] - na[0] * nb[2]
        cz = na[0] * nb[1] - na[1] * nb[0]
        c_len = math.sqrt(cx * cx + cy * cy + cz * cz)
        if c_len < 1e-5:
            return C.QuaternionFromAxisAngle((1.0, 0.0, 0.0), math.pi)
        ang = math.acos(dot)
        return C.QuaternionFromAxisAngle((cx / c_len, cy / c_len, cz / c_len), ang)

    def _tilt_upper(self, a: float) -> None:
        """Rotate the upper body about the Spine_02 joint around the model's lateral
        axis (+X; + = forward/down), then rebuild those bones' skinning matrices."""
        pose = self.model.currentPose
        pv = pose[self._pivot_bone].translation
        piv = (pv.x, pv.y, pv.z)
        q = C.QuaternionFromAxisAngle((1.0, 0.0, 0.0), a)
        ca, sa = math.cos(a), math.sin(a)
        mats = self.model.boneMatrices
        for b in self._upper:
            t = pose[b]
            y, z = t.translation.y - piv[1], t.translation.z - piv[2]
            t.translation.y = piv[1] + y * ca - z * sa
            t.translation.z = piv[2] + y * sa + z * ca
            r = C.QuaternionMultiply(q, t.rotation)
            t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w = r.x, r.y, r.z, r.w
            m = compose(self.bind_inv[b], transform_to_matrix(t))
            mats[b] = m

    # -- transforms ----------------------------------------------------------------
    def set_transform(self, position, yaw: float) -> None:
        self.position = tuple(position)
        self.yaw = yaw
        if abs(self.roll) > 1e-4:     # cartwheel: roll about the chest, along the facing axis
            pv = 1.0 * self.scale
            self.world = compose(scale(self.scale), translate((0.0, -pv, 0.0)), C.MatrixRotate(self.spin_axis, self.roll),
                                 translate((0.0, pv, 0.0)), rot_y(yaw), translate(self.position))
        else:
            self.world = compose(scale(self.scale), rot_y(yaw), translate(self.position))

    def bone_delta(self, idx: int):
        d = self._deltas.get(idx)
        if d is None:
            d = compose(self.bind_inv[idx], transform_to_matrix(self.model.currentPose[idx]))
            self._deltas[idx] = d
        return d

    def point_on_bone(self, name: str, p):
        """A bind-pose model-space point carried by a bone, in world space."""
        return xform_point(compose(self.bone_delta(self.bone_index[name]), self.world), p)

    def bone_world(self, name: str):
        t = self.model.currentPose[self.bone_index[name]].translation
        return xform_point(self.world, (t.x, t.y, t.z))

    def forward(self):
        return (math.sin(self.yaw), 0.0, math.cos(self.yaw))

    def drop_weapons(self) -> None:
        """Death: weapons detach and clatter onto the arena floor."""
        for part in self.weapons:
            if part.dropped is not None or part.matrix is None:
                continue
            pos = xform_point(part.matrix, (0.0, 0.0, 0.0))
            rot_only = compose(part.matrix, translate(mul(pos, -1.0)))
            vel = (random.uniform(-1.5, 1.5), random.uniform(1.0, 2.5), random.uniform(-1.5, 1.5))
            axis = (random.uniform(-1, 1), random.uniform(-0.2, 0.2), random.uniform(-1, 1))
            part.dropped = [pos, vel, axis, 0.0, random.uniform(6, 12), rot_only]

    def _update_dropped(self, part: WeaponPart, dt: float) -> None:
        pos, vel, axis, ang, spin, base = part.dropped
        vel = (vel[0] * (1 - dt), vel[1] - 9.81 * dt, vel[2] * (1 - dt))
        pos = add(pos, mul(vel, dt))
        if pos[1] < 0.05:
            pos = (pos[0], 0.05, pos[2])
            vel = (vel[0] * 0.4, abs(vel[1]) * 0.25 if abs(vel[1]) > 0.8 else 0.0, vel[2] * 0.4)
            spin *= 0.5
        ang += spin * dt
        part.dropped = [pos, vel, axis, ang, spin, base]
        part.matrix = compose(base, C.MatrixRotate(norm(axis), ang), translate(pos))

    def part_visible(self, part) -> bool:
        show = part.meta.get("show", "always")
        if show == "never":                           # drawn by code only (Dragon blade segments)
            return False
        if show == "special" and not self.special_pose:
            return False
        if show == "not_special" and self.special_pose:
            return False
        return part.dropped is not None or self.weapon_alpha > 0.02

    def update_attachments(self, dt: float) -> None:
        a = self.weapon_alpha
        self.weapon_alpha = min(1.0, a + dt * 4.0) if self.weapon_target > a else max(0.0, a - dt * 3.5)
        for part in self.weapons:
            if part.dropped is not None:
                self._update_dropped(part, dt)
                continue
            part.matrix = compose(part.local, self.bone_delta(part.bone_index), self.world)
            part.tip = xform_point(part.matrix, part.meta["blade_tip"])
            part.base = xform_point(part.matrix, part.meta["blade_base"])
            self._clear_floor(part, dt)
        self._update_extension(dt)
        if not self._chains_ready:
            self._init_chains()
        for part in self.weapons:
            for meta, sim in part.chains:
                rest = [xform_point(part.matrix, n) for n in meta["nodes"]]
                vel = sub(rest[0], sim.pos[0])
                sim.step(dt, rest, mul(vel, 1.0 / max(dt, 1e-4)))
        for ch in self.body_chains:
            m = compose(self.bone_delta(ch.bone_index), self.world)
            rest = [xform_point(m, n) for n in ch.meta["nodes"]]
            vel = sub(rest[0], ch.sim.pos[0])
            ch.sim.step(dt, rest, mul(vel, 1.0 / max(dt, 1e-4)))

    @staticmethod
    def _butt_end(model, meta: dict) -> tuple:
        """The weapon's far end behind the grip: its bounds projected on the blade axis."""
        bb = C.GetModelBoundingBox(model)
        ax = norm(sub(tuple(meta["blade_tip"]), tuple(meta["blade_base"])))
        low = min(x * ax[0] + y * ax[1] + z * ax[2]
                  for x in (bb.min.x, bb.max.x) for y in (bb.min.y, bb.max.y) for z in (bb.min.z, bb.max.z))
        return mul(ax, min(0.0, low))

    def _floor_at(self, p) -> float:
        root = self.position[1]
        if self.floor_terrain is None:
            return min(root, 0.0)
        y = self.floor_terrain.surface_y(p[0], p[2])
        return y if y <= root + 0.5 else root

    def _clear_floor(self, part: WeaponPart, dt: float) -> None:
        """Keep a carried weapon out of the floor (duel blades are longer than the clips were
        posed for): poles slide through the hands, anything left over tilts about the grip.
        Attacks are left alone, so hit boxes never change."""
        if not part.on_socket or part.meta.get("show", "always") == "never":
            return
        carried = not self._is_combat_clip(self.clip) and not self.clip.startswith("Anim_Climb")
        part.clear_w += ((1.0 if carried else 0.0) - part.clear_w) * min(1.0, dt * 14.0)
        if part.clear_w < 0.02:
            return
        hand = xform_point(part.matrix, (0.0, 0.0, 0.0))
        tip, butt = part.tip, xform_point(part.matrix, part.butt)
        if self.piece_key == "queen":                 # the visible blade is the row of plates
            from ..battle.data import DRAGON_PLATE_LEN, DRAGON_PLATES
            tip = add(part.base, mul(norm(sub(part.tip, part.base)), DRAGON_PLATES * (DRAGON_PLATE_LEN + 0.01)))
        lows = [(self._floor_at(p) + FLOOR_GAP - p[1], p) for p in (tip, butt)]
        need, end = max(lows, key=lambda e: e[0])
        if need <= 0.0:
            return
        need *= part.clear_w
        m = part.matrix
        if self.family == "polearm":
            v = sub(hand, end)
            u = norm(v)
            if u[1] > 0.05:
                s = min(FLOOR_SLIDE, need / u[1])
                m = compose(m, translate(mul(u, s)))
                end = add(end, mul(u, s))
                need -= s * u[1]
        if need > 1e-3:
            v = sub(end, hand)
            ln = length(v)
            axis = (-v[2], 0.0, v[0])                  # v x up
            if math.hypot(v[0], v[2]) < 0.05 * ln:
                f = self.forward()
                axis = (-f[2], 0.0, f[0])
            if ln > 0.05:
                a0 = math.asin(max(-1.0, min(1.0, v[1] / ln)))
                a1 = math.asin(max(-1.0, min(1.0, (v[1] + need) / ln)))
                m = compose(m, translate(mul(hand, -1.0)), C.MatrixRotate(norm(axis), a1 - a0), translate(hand))
        part.matrix = m
        part.tip = xform_point(m, part.meta["blade_tip"])
        part.base = xform_point(m, part.meta["blade_base"])

    def _update_extension(self, dt: float) -> None:
        """Dragon's gold blade (22): its plates fly out along a whip curve that trails the
        swing (a lagged blade direction), strung on a glowing cable."""
        self._ext_mats = []
        self.ext_tip = None
        sword = next((p for p in self.weapons if p.key.endswith("/sword")), None)
        seg = next((p for p in self.weapons if p.key.endswith("/segment")), None)
        if sword is None or seg is None or sword.matrix is None or sword.dropped is not None:
            return
        d = norm(sub(sword.tip, sword.base))
        if self._ext_lag is None:
            self._ext_lag = d
        k = min(1.0, dt * 4.5)                     # slow lag: the chain trails the swing in a big arc
        self._ext_lag = norm(add(mul(self._ext_lag, 1.0 - k), mul(d, k)))
        from ..battle.data import DRAGON_EXTEND, DRAGON_PLATE_LEN, DRAGON_PLATES
        # The blade IS the plates: at rest they touch; extending only lengthens the cable
        # between them (each gap grows), the plates keep their size.
        gap = 0.01 + self.extend * DRAGON_EXTEND / DRAGON_PLATES
        rot = compose(sword.matrix, translate(mul(xform_point(sword.matrix, (0.0, 0.0, 0.0)), -1.0)))
        p = sword.base
        for i in range(DRAGON_PLATES):
            w = min(1.0, 1.1 * (i + 1) / DRAGON_PLATES) ** 1.3 * min(1.0, self.extend * 1.5)
            di = norm(add(mul(d, 1.0 - w), mul(self._ext_lag, w)))
            if i > 0:
                p = add(p, mul(di, gap))           # cable
            axis = (d[1] * di[2] - d[2] * di[1], d[2] * di[0] - d[0] * di[2], d[0] * di[1] - d[1] * di[0])
            s = math.sqrt(axis[0] ** 2 + axis[1] ** 2 + axis[2] ** 2)
            ang = math.atan2(s, d[0] * di[0] + d[1] * di[1] + d[2] * di[2])
            m = rot if s < 1e-5 else compose(rot, C.MatrixRotate((axis[0] / s, axis[1] / s, axis[2] / s), ang))
            root = p
            p = add(p, mul(di, DRAGON_PLATE_LEN))  # plate
            if self.ext_droop > 0.01 and i > 0:     # resting: the far plates lie on the floor
                k = self.ext_droop * min(1.0, i / 2.5)
                floor = self.position[1] + 0.05
                root = (root[0], root[1] + (floor - root[1]) * k, root[2])
                p = (p[0], p[1] + (floor + 0.02 - p[1]) * k, p[2])
            self._ext_mats.append((compose(m, translate(root)), root, p))
        self.ext_tip = p

    def _draw_extension(self) -> None:
        seg = next((p for p in self.weapons if p.key.endswith("/segment")), None)
        if seg is None or not self._ext_mats or self.weapon_alpha < 0.5:
            return
        prog = self.assets.metal
        prog.set_int("u_hasAlbedoMap", 0)
        prog.set_int("u_hasNormalMap", 0)
        prog.set_int("u_hasMRMap", 0)
        prev = None
        for m, root, tip in self._ext_mats:
            for i in range(seg.model.meshCount):
                mat = seg.model.materials[seg.model.meshMaterial[i]]
                mat.shader = prog.shader
                prog.set_float("u_metallic", float(mat.maps[rl.MATERIAL_MAP_METALNESS].value))
                prog.set_float("u_emissive", 0.0)
                C.DrawMesh(seg.model.meshes[i], mat, m)
            if prev is not None and math.dist(prev, root) > 0.03:     # glowing cable between plates
                C.DrawCylinderEx(prev, root, 0.016, 0.016, 6, (255, 215, 110, 255))
                C.rlDisableDepthMask()
                C.DrawCylinderEx(prev, root, 0.04, 0.04, 6, (255, 150, 40, 60))
                C.rlEnableDepthMask()
            prev = tip

    def _init_chains(self) -> None:
        for part in self.weapons:
            for meta in part.meta["chains"]:
                rest = [xform_point(part.matrix, n) for n in meta["nodes"]]
                part.chains.append((meta, VerletChain(rest, meta["behavior"])))
        for meta in self.assets.manifest["pieces"][self.piece_key]["chains"]:
            idx = self.bone_index[meta["parent_bone"]]
            m = compose(self.bone_delta(idx), self.world)
            rest = [xform_point(m, n) for n in meta["nodes"]]
            self.body_chains.append(BodyChain(meta, idx, VerletChain(rest, meta["behavior"])))
        self._chains_ready = True

    def weapon_obbs(self, hit_scale: float = 1.0) -> list[tuple[WeaponPart, OBB]]:
        """Weapon hit boxes. The part matrix already carries the blade stretch, so
        the box centre follows it; the extents are stretched to match. `hit_scale`
        grows the box outward for big special slashes.

        Melee boxes run from just past the grip to the tip: with 2.2x blades the
        authored blade-only box would sail over an opponent standing close."""
        out = []
        for part in self.weapons:
            if part.on_socket and part.dropped is None and self.part_visible(part):
                o = part.meta["obb"]
                axis, c = tuple(o["axis"]), tuple(o["center"])
                e0, e1, e2 = o["half_extents"]
                gx, _gy, gz = part.reach
                if gz != 1.0:
                    t = sum(c[i] * axis[i] for i in range(3))          # box centre along the blade
                    lo, hi = min(t - e0, GRIP_CLEAR), (t + e0) * hit_scale
                    c = add(c, mul(axis, (lo + hi) * 0.5 - t))
                    e0 = (hi - lo) * 0.5
                    ext = (e0 * gz, e1 * gx * hit_scale, e2 * gx * hit_scale)
                else:
                    c = tuple(v * hit_scale for v in c)
                    ext = (e0 * hit_scale, e1 * hit_scale, e2 * hit_scale)
                out.append((part, OBB.from_local(part.matrix, c, axis, ext, self.scale)))
        return out

    def hurt_spheres(self):
        """Body hurt volume: spheres along hips -> chest -> head."""
        r = 0.24 * self.scale
        hips, chest, head = self.bone_world("Hips"), self.bone_world("Chest"), self.bone_world("Head")
        mid = mul(add(hips, chest), 0.5)
        # Legs too (knees + shins): low slashes and ground slams must connect (17.2).
        legs = []
        for side in ("L", "R"):
            knee, foot = self.bone_world("Calf_" + side), self.bone_world("Foot_" + side)
            legs += [(knee, r * 0.7), (mul(add(knee, foot), 0.5), r * 0.6)]
        return [(hips, r * 1.1), (mid, r * 1.1), (chest, r * 1.15), (add(head, (0, 0.08 * self.scale, 0)), r * 0.7)] + legs

    # -- drawing -------------------------------------------------------------------
    def draw_depth(self) -> None:
        """Spotlight shadow pass: characters and weapons smoothly expand & fade in from their feet."""
        form = max(0.0, min(1.0, 1.0 - self.shatter))
        if not self.visible or form <= 0.01:
            return
        sh_prog = self.assets.depth_skinned
        sh_alpha = 1.0 if form >= 0.995 else min(1.0, form * 1.25)
        sh_prog.set_float("u_shadowAlpha", sh_alpha)
        for i in range(self.model.materialCount):
            self.model.materials[i].shader = sh_prog.shader
        if form < 0.995:
            # Expand organically outward & upward from the fighter's boots at local (0, 0, 0)
            e_xz = 0.16 + 0.84 * (form ** 0.72)
            e_y = 0.04 + 0.96 * (form ** 1.35)
            self.model.transform = rl.matrix_multiply(rl.matrix_scale(e_xz, e_y, e_xz), self.world)
        else:
            self.model.transform = self.world
        C.DrawModel(self.model, (0.0, 0.0, 0.0), 1.0, (255, 255, 255, 255))
        self.model.transform = rl.matrix_identity()
        sh_prog.set_float("u_shadowAlpha", 1.0)
        for i, prog in enumerate(self._mat_progs):
            self.model.materials[i].shader = prog.shader
        depth_mat = self.assets.render.depth_mat
        depth_prog = self.assets.render.depth
        for part in self.weapons:
            if not self.part_visible(part):
                continue
            w_form = 1.0 if part.dropped is not None else max(0.0, min(1.0, self.weapon_alpha * form))
            if w_form <= 0.01:
                continue
            w_alpha = 1.0 if w_form >= 0.995 else min(1.0, w_form * 1.25)
            depth_prog.set_float("u_shadowAlpha", w_alpha)
            mat_xf = part.matrix
            if w_form < 0.995:
                ws = 0.15 + 0.85 * (w_form ** 0.85)
                mat_xf = rl.matrix_multiply(rl.matrix_scale(ws, ws, ws), part.matrix)
            m = part.model
            for i in range(m.meshCount):
                C.DrawMesh(m.meshes[i], depth_mat, mat_xf)
        depth_prog.set_float("u_shadowAlpha", 1.0)

    def draw(self, opp_gel=None) -> None:
        if not self.visible:
            return
        a = self.assets
        team_col = TEAM_RGB[self.side]
        for prog in (a.gel, a.armor, a.glow):
            prog.set_vec("u_teamColor", team_col)
        for prog in (a.gel, a.armor, a.cloth, a.glow):
            prog.set_float("u_hitFlash", self.hit_flash)
        for prog in (a.gel, a.armor, a.cloth):
            prog.set_float("u_burn", self.burn_fx)
        a.gel.set_float("u_hpRatio", self.hp_ratio)
        a.gel.set_float("u_shatter", self.shatter)
        for prog in (a.armor, a.cloth, a.glow):
            prog.set_float("u_dissolve", self.shatter)
            prog.set_vec("u_dissolveColor", team_col)
        a.armor.set_int("u_isWeapon", 0)
        a.armor.set_float("u_parryGlow", 0.0)
        a.armor.set_float("u_emissive", 0.0)
        if opp_gel is not None:
            a.gel.set_vec("u_oppGelBase", opp_gel[0])
            a.gel.set_vec("u_oppGelTop", opp_gel[1])
            a.gel.set_vec("u_oppGelColor", opp_gel[2])
        else:
            a.gel.set_vec("u_oppGelColor", (0.0, 0.0, 0.0))

        m = self.model
        sub = self._sub_model
        sub_mat = self._sub_mat
        sub[0].transform = self.world
        for mesh_i in range(m.meshCount):
            mi = m.meshMaterial[mesh_i]
            mp = self._mat_params[mi]
            kind = mp["kind"]
            if kind == "armor":
                p = a.armor
                p.set_int("u_hasAlbedoMap", mp["has_alb"])
                p.set_int("u_hasNormalMap", mp["has_nrm"])
                p.set_int("u_hasMRMap", mp["has_mr"])
                p.set_float("u_metallic", mp["metallic"])
                p.set_float("u_roughness", mp["roughness"])
            elif kind == "cloth":
                p = a.cloth
                p.set_int("u_hasAlbedoMap", mp["has_alb"])
                p.set_int("u_hasNormalMap", mp["has_nrm"])
                p.set_int("u_hasMRMap", mp["has_mr"])
                p.set_float("u_roughness", mp["roughness"])
                p.set_float("u_sheenStrength", mp["sheen"])
                p.set_vec("u_sheenColor", mp["sheen_col"])
                p.set_float("u_subsurface", mp["subsurface"])
            elif kind == "glow":
                p = a.glow
                p.set_vec("u_glowColor", mp["glow_col"])
                p.set_float("u_glowIntensity", mp["glow_int"])
                p.set_int("u_glowMode", mp["glow_mode"])
            sub[0].meshes = m.meshes + mesh_i
            sub_mat[0] = mi
            if kind == "cloth":
                C.rlDisableBackfaceCulling()
            C.DrawModel(sub[0], (0.0, 0.0, 0.0), 1.0, (255, 255, 255, 255))
            if kind == "cloth":
                C.rlEnableBackfaceCulling()
        self.draw_weapons()
        self._draw_extension()
        self.draw_chains()
        self._draw_bow_string()

    def _draw_bow_string(self) -> None:
        """3D bowstring + nocked arrow(s). Charge ring/emblem sigil is rendered by VFXSystem."""
        self.bow_tip_world = None
        for part in self.weapons:
            tips = part.meta.get("bow_tips")
            if not tips or part.matrix is None or not self.part_visible(part):
                continue
            a, b = (xform_point(part.matrix, t) for t in tips)
            string_col = (246, 234, 198, 255)
            fletch_col = (255, 58, 86, 255) if self.side is Side.RED else (35, 225, 255, 255)

            def _draw_arrow_mesh(p_nock, d_vec, p_rest, ult_on: bool, full_on: bool) -> tuple:
                p_head = add(p_rest, mul(d_vec, 0.32))
                p_tip = add(p_head, mul(d_vec, 0.14))
                shaft_c = (245, 250, 255, 255) if (ult_on or full_on) else (238, 208, 146, 255)
                head_c = (255, 248, 224, 255) if (full_on or ult_on) else (235, 240, 248, 255)
                C.DrawCylinderEx(p_nock, p_head, 0.0115, 0.0115, 6, shaft_c)
                C.DrawCylinderEx(p_head, p_tip, 0.032, 0.0, 6, head_c)
                C.DrawCylinderEx(sub(p_head, mul(d_vec, 0.038)), p_head, 0.016, 0.016, 6, (255, 208, 96, 255))
                ref = (0.0, 1.0, 0.0) if abs(d_vec[1]) < 0.9 else (1.0, 0.0, 0.0)
                u_v = norm((d_vec[1] * ref[2] - d_vec[2] * ref[1],
                            d_vec[2] * ref[0] - d_vec[0] * ref[2],
                            d_vec[0] * ref[1] - d_vec[1] * ref[0]))
                v_v = norm((d_vec[1] * u_v[2] - d_vec[2] * u_v[1],
                            d_vec[2] * u_v[0] - d_vec[0] * u_v[2],
                            d_vec[0] * u_v[1] - d_vec[1] * u_v[0]))
                f0 = add(p_nock, mul(d_vec, 0.03))
                f1 = add(p_nock, mul(d_vec, 0.16))
                for vane_i in range(3):
                    ang = vane_i * (2.0 * math.pi / 3.0) + 0.4
                    rad = add(mul(u_v, math.cos(ang)), mul(v_v, math.sin(ang)))
                    p_out = add(add(p_nock, mul(d_vec, 0.06)), mul(rad, 0.038))
                    C.DrawCylinderEx(f0, p_out, 0.004, 0.0085, 4, fletch_col)
                    C.DrawCylinderEx(p_out, f1, 0.0085, 0.003, 4, fletch_col)
                return p_head, p_tip

            if self.bow_drawn and part.dropped is None:
                draw_u = max(0.0, min(1.0, getattr(self, "bow_draw_t", 1.0)))
                rest = xform_point(part.matrix, (-0.035, -0.02, 0.055))
                if draw_u < 0.30:
                    C.DrawCylinderEx(a, b, 0.0045, 0.0045, 5, string_col)
                    # Anchor sigil smoothly at the bow rest even during the early lift-in
                    self.bow_tip_world = add(rest, mul(self.forward(), 0.22))
                    continue
                nock_raw = self.bone_world("Hand_R")
                mid_str = mul(add(a, b), 0.5)
                pull_k = min(1.0, (draw_u - 0.30) / 0.28)
                nock = add(mul(mid_str, 1.0 - pull_k), mul(nock_raw, pull_k))
                C.DrawCylinderEx(a, nock, 0.0048, 0.0048, 5, string_col)
                C.DrawCylinderEx(nock, b, 0.0048, 0.0048, 5, string_col)

                raw_vec = sub(rest, nock)
                raw_len = math.sqrt(raw_vec[0] ** 2 + raw_vec[1] ** 2 + raw_vec[2] ** 2)
                d_pose = norm(raw_vec) if raw_len > 0.08 else self.forward()
                d = d_pose
                if self.bow_aim_target is not None:
                    to_tgt = sub(self.bow_aim_target, rest)
                    if math.sqrt(to_tgt[0] ** 2 + to_tgt[1] ** 2 + to_tgt[2] ** 2) > 0.8:
                        d_tgt = norm(to_tgt)
                        if d_tgt[0] * d_pose[0] + d_tgt[1] * d_pose[1] + d_tgt[2] * d_pose[2] > 0.65:
                            d = d_tgt
                draw_len = max(0.32, raw_len)
                nock_arrow = sub(rest, mul(d, draw_len))

                chg = max(0.0, min(1.0, self.bow_charge))
                ult = bool(self.bow_ult)
                head, tip = _draw_arrow_mesh(nock_arrow, d, rest, ult, chg >= 0.96)
                # Center the shader-driven shrinking ring -> shining emblem right on the arrowhead!
                self.bow_tip_world = add(head, mul(d, 0.07))

                # Sleek luminous sheen along the taut bowstring and arrow shaft
                if ult:
                    glow = (255, 95, 65) if self.side is Side.RED else (55, 235, 255)
                else:
                    glow = (255, 222, 60) if self.side is Side.RED else (140, 255, 92)
                C.rlDisableDepthMask()
                C.BeginBlendMode(C.BLEND_ADDITIVE)
                str_a = int(35 + 110 * chg)
                C.DrawCylinderEx(a, nock, 0.008, 0.008, 5, (*glow, str_a))
                C.DrawCylinderEx(nock, b, 0.008, 0.008, 5, (*glow, str_a))
                C.DrawCylinderEx(nock_arrow, tip, 0.015 + 0.008 * chg, 0.020 + 0.012 * chg, 6, (*glow, int(45 + 95 * chg)))
                C.EndBlendMode()
                C.rlEnableDepthMask()
            elif self.bow_combo_nocked and part.dropped is None:
                # Hip-fire combo draw frames: show taut string + nocked arrow (tight small triangle on Combo 3!)
                nock = self.bone_world("Hand_R")
                rest = xform_point(part.matrix, (-0.035, -0.02, 0.055))
                C.DrawCylinderEx(a, nock, 0.0048, 0.0048, 5, string_col)
                C.DrawCylinderEx(nock, b, 0.0048, 0.0048, 5, string_col)
                raw_vec = sub(rest, nock)
                raw_len = math.sqrt(raw_vec[0] ** 2 + raw_vec[1] ** 2 + raw_vec[2] ** 2)
                d_base = norm(raw_vec) if raw_len > 0.08 else self.forward()
                if self.bow_combo_step == 2:
                    ref = (0.0, 1.0, 0.0) if abs(d_base[1]) < 0.92 else (1.0, 0.0, 0.0)
                    r_b = norm((d_base[1] * ref[2] - d_base[2] * ref[1],
                                d_base[2] * ref[0] - d_base[0] * ref[2],
                                d_base[0] * ref[1] - d_base[1] * ref[0]))
                    u_b = norm((r_b[1] * d_base[2] - r_b[2] * d_base[1],
                                r_b[2] * d_base[0] - r_b[0] * d_base[2],
                                r_b[0] * d_base[1] - r_b[1] * d_base[0]))
                    tri = ((0.0, 0.024, 0.0, 0.055), (-0.022, -0.014, -0.048, -0.032), (0.022, -0.014, 0.048, -0.032))
                    for dx_a, dy_a, ox, oy in tri:
                        off = add(mul(r_b, ox), mul(u_b, oy))
                        d_i = norm(add(d_base, add(mul(r_b, dx_a), mul(u_b, dy_a))))
                        p_n = add(nock, mul(off, 0.5))
                        p_r = add(add(nock, mul(d_i, max(0.36, raw_len))), off)
                        _draw_arrow_mesh(p_n, d_i, p_r, bool(self.bow_ult), False)
                else:
                    _draw_arrow_mesh(nock, d_base, add(nock, mul(d_base, max(0.36, raw_len))), bool(self.bow_ult), False)
            else:
                C.DrawCylinderEx(a, b, 0.0042, 0.0042, 5, string_col)

    def draw_weapons(self) -> None:
        prog = self.assets.metal
        prog.set_int("u_hasAlbedoMap", 0)
        prog.set_int("u_hasNormalMap", 0)
        prog.set_int("u_hasMRMap", 0)
        prog.set_vec("u_teamColor", TEAM_RGB[self.side])
        prog.set_float("u_hitFlash", self.hit_flash)
        prog.set_vec("u_emissiveColor", (1.0, 0.45, 0.08))
        prog.set_vec("u_dissolveColor", TEAM_RGB[self.side])
        prog.set_float("u_roughness", 0.12)
        prog.set_int("u_isWeapon", 1)
        prog.set_float("u_parryGlow", float(getattr(self, "parry_glow", 0.0)))
        prog.set_vec("u_parryColor", getattr(self, "parry_color", (1.0, 0.90, 0.58)))
        for part in self.weapons:
            if not self.part_visible(part):
                continue
            prog.set_float("u_dissolve", 0.0 if part.dropped is not None else 1.0 - self.weapon_alpha)
            is_bow = part.meta.get("bow_tips") is not None
            is_cannon = part.meta.get("piece") == "cannon"
            prog.set_vec("u_emissiveColor", (1.0, 0.84, 0.28) if is_bow else (1.0, 0.42, 0.08))
            m = part.model
            for i in range(m.meshCount):
                mi = m.meshMaterial[i]
                mat = m.materials[mi]
                mat.shader = prog.shader
                raw_met = float(mat.maps[rl.MATERIAL_MAP_METALNESS].value)
                raw_rgh = float(mat.maps[rl.MATERIAL_MAP_ROUGHNESS].value)
                if (is_bow or is_cannon) and raw_met < 0.35:
                    prog.set_float("u_metallic", raw_met)
                    prog.set_float("u_roughness", max(0.32, raw_rgh))
                elif is_cannon:
                    prog.set_float("u_metallic", max(0.70, raw_met))
                    prog.set_float("u_roughness", max(0.26, raw_rgh * 0.72))
                else:
                    prog.set_float("u_metallic", max(0.75, raw_met))
                    prog.set_float("u_roughness", 0.12)
                emissive = mi < len(part.emissive) and part.emissive[mi]
                prog.set_float("u_emissive", (1.8 if (is_bow or is_cannon) else 2.5) if emissive else 0.0)
                C.DrawMesh(m.meshes[i], mat, part.matrix)
        prog.set_float("u_roughness", 0.12)
        prog.set_float("u_dissolve", 0.0)
        prog.set_float("u_parryGlow", 0.0)

    def draw_chains(self) -> None:
        mats = self.assets.manifest["materials"]

        def col(name, a=255):
            c = mats.get(name, {"color": [0.8, 0.1, 0.1]})["color"]
            return (int(c[0] * 255), int(c[1] * 255), int(c[2] * 255), a)

        for part in self.weapons:
            if not self.part_visible(part) or self.weapon_alpha < 0.5:
                continue
            for meta, sim in part.chains:
                _draw_chain(sim, meta, col(meta["color"]), part)
        for ch in self.body_chains:
            _draw_ribbon(ch.sim.pos, ch.meta["width"] * self.scale, col(ch.meta["color"]), self.forward())

    def unload(self) -> None:
        # Shared GPU meshes/textures are owned by CombatAssets; per-instance CFFI buffers
        # (materials, maps, currentPose, boneMatrices) are garbage-collected automatically.
        pass


# ---------------------------------------------------------------------------
# Chain rendering
# ---------------------------------------------------------------------------
def _draw_ribbon(nodes, width: float, color, facing) -> None:
    """Two-sided ribbon strip (capes, sashes, banners, sleeves)."""
    side = (facing[2], 0.0, -facing[0])
    half = mul(side, width * 0.5)
    rl.rl_disable_backface_culling()
    for i in range(len(nodes) - 1):
        a, b = nodes[i], nodes[i + 1]
        t0, t1 = 1.0 - 0.15 * i, 1.0 - 0.15 * (i + 1)
        a0, a1 = sub(a, mul(half, t0)), add(a, mul(half, t0))
        b0, b1 = sub(b, mul(half, t1)), add(b, mul(half, t1))
        C.DrawTriangle3D(a0, b0, b1, color)
        C.DrawTriangle3D(a0, b1, a1, color)
    rl.rl_enable_backface_culling()


def _draw_chain(sim: VerletChain, meta: dict, color, part: WeaponPart) -> None:
    b = meta["behavior"]
    pts = sim.pos
    if b in ("cloth_trail", "wind_sway"):
        _draw_ribbon(pts, 0.07 if b == "cloth_trail" else 0.16, color, xform_dir(part.matrix, (0.0, 0.0, 1.0)))
        return
    if b == "flame":
        t = sim.time
        C.rlDisableDepthMask()
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        for i, p in enumerate(pts[1:], start=1):
            flick = 0.6 + 0.4 * math.sin(t * 23.0 + i * 1.7)
            C.DrawSphere(p, 0.045 * flick, (255, 120, 20, 140))
            C.DrawSphere(add(p, (0, 0.04, 0)), 0.028 * flick, (255, 220, 120, 160))
        rl.end_blend_mode()
        C.rlEnableDepthMask()
        return
    for i in range(len(pts) - 1):
        if b == "ring_clatter":
            C.DrawCircle3D(pts[i + 1], 0.028, (0.0, 1.0, 0.0), 90.0, color)
            C.DrawSphere(pts[i + 1], 0.012, color)
        elif b == "hinge_chain":
            C.DrawSphere(pts[i + 1], 0.012, color)
            C.DrawLine3D(pts[i], pts[i + 1], color)
        else:
            C.DrawCylinderEx(pts[i], pts[i + 1], 0.010, 0.008, 6, color)
    tip = pts[-1]
    if b in ("spring_damper", "pendulum"):
        C.DrawSphere(tip, 0.035 if b == "spring_damper" else 0.028, color)
    elif b == "fuse_wiggle":
        C.rlDisableDepthMask()
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        flick = 0.5 + 0.5 * math.sin(sim.time * 40.0)
        C.DrawSphere(tip, 0.02 + 0.015 * flick, (255, 200, 80, 255))
        C.DrawSphere(tip, 0.05, (255, 120, 20, 60))
        rl.end_blend_mode()
        C.rlEnableDepthMask()
