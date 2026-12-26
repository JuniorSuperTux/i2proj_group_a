"""
glTF export + runtime manifest (Combat Physics Spec §1.2).

Outputs (all +Y up, character faces +Z in raylib):
    assets/models/characters/character_<piece>.glb   skinned mesh(es) + shared skeleton, no animation
    assets/anims/<family>/Anim_*.glb                 animation-only clips (armature, no mesh/material)
    assets/models/weapons/W_<piece>_<part>.glb       rigid weapon parts, grip at origin
    assets/models/manifest.json                      sockets, chains, OBBs, clip table, piece scales
"""

from __future__ import annotations

import json
import os
import struct

import bpy
from mathutils import Vector

from xq_common import ANIM_DIR, ASSETS, CHAR_DIR, FPS, WEAPON_DIR, b2r, deselect_all
from xq_rig import ARMATURE_NAME, BONE_NAMES
import xq_anims
import xq_body
import xq_props
import xq_weapons

COMMON = dict(export_format="GLB", use_selection=True, use_active_scene=True, export_yup=True, export_apply=False,
              export_skins=True, export_influence_nb=4, export_def_bones=False,
              export_morph=False, export_cameras=False, export_lights=False)

# Character secondary-physics now lives directly on rigged Jig_* mesh bones in each GLB.
CHAR_CHAINS = {}


def _rel(path: str, base: str) -> str:
    return os.path.relpath(path, base).replace("\\", "/")


def _align_skin_joints(glb_path: str, ref_order: list[str], remap_meshes: bool = False) -> None:
    """Keep skins[0].joints and inverseBindMatrices in ref_order (+ any trailing extra bones)."""
    with open(glb_path, "rb") as f:
        f.read(12)
        jlen, _ = struct.unpack("<II", f.read(8))
        g = json.loads(f.read(jlen))
        blen, _ = struct.unpack("<II", f.read(8))
        buf = bytearray(f.read(blen))
    skin = g["skins"][0]
    nodes = g["nodes"]
    cur = [nodes[j]["name"] for j in skin["joints"]]
    extra = [n for n in cur if n not in ref_order]
    target_order = [n for n in ref_order if n in cur] + extra
    if cur == target_order:
        return
    by_name = {name: i for i, name in enumerate(cur)}
    perm = [by_name[name] for name in target_order]
    inv_perm = [0] * len(cur)
    for ni, oi in enumerate(perm):
        inv_perm[oi] = ni
    skin["joints"] = [skin["joints"][i] for i in perm]
    acc = g["accessors"][skin["inverseBindMatrices"]]
    bv = g["bufferViews"][acc["bufferView"]]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    mats = [buf[base + i * 64 : base + (i + 1) * 64] for i in range(len(perm))]
    for ni, oi in enumerate(perm):
        buf[base + ni * 64 : base + (ni + 1) * 64] = mats[oi]
    if remap_meshes:
        seen_accs = set()
        for mesh in g.get("meshes", []):
            for prim in mesh.get("primitives", []):
                j_acc_idx = prim.get("attributes", {}).get("JOINTS_0")
                if j_acc_idx is None or j_acc_idx in seen_accs:
                    continue
                seen_accs.add(j_acc_idx)
                j_acc = g["accessors"][j_acc_idx]
                j_bv = g["bufferViews"][j_acc["bufferView"]]
                j_base = j_bv.get("byteOffset", 0) + j_acc.get("byteOffset", 0)
                ctype = j_acc["componentType"]
                fmt = "B" if ctype == 5121 else "H"
                bpe = 1 if ctype == 5121 else 2
                stride = j_bv.get("byteStride") or (4 * bpe)
                for v in range(j_acc["count"]):
                    off = j_base + v * stride
                    j4 = struct.unpack_from("<4" + fmt, buf, off)
                    struct.pack_into("<4" + fmt, buf, off, *(inv_perm[j] if j < len(inv_perm) else j for j in j4))
    jb = json.dumps(g, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    bb = bytes(buf)
    while len(bb) % 4:
        bb += b"\x00"
    with open(glb_path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bb)))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A))
        f.write(jb)
        f.write(struct.pack("<II", len(bb), 0x004E4942))
        f.write(bb)


def _export(path, objs, **kw):
    deselect_all()
    for o in objs:
        o.hide_viewport = False
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    opts = dict(COMMON)
    opts.update(kw)
    bpy.ops.export_scene.gltf(filepath=path, **opts)


def _show_all_char_collections():
    def _walk(lc):
        lc.hide_viewport = False
        lc.exclude = False
        for c in lc.children:
            _walk(c)
    _walk(bpy.context.view_layer.layer_collection)
    for col in bpy.data.collections:
        col.hide_viewport = False
        col.hide_render = False


def _core_joint_order() -> list[str] | None:
    sample_anim = os.path.join(ANIM_DIR, "polearm", "Anim_Idle.glb")
    if os.path.exists(sample_anim):
        with open(sample_anim, "rb") as f:
            f.read(12)
            jlen, _ = struct.unpack("<II", f.read(8))
            ag = json.loads(f.read(jlen))
        return [ag["nodes"][j]["name"] for j in ag["skins"][0]["joints"]]
    return None


def export_characters(arm):
    _show_all_char_collections()
    arm.data.pose_position = "REST"
    if arm.animation_data:
        arm.animation_data.action = None
    ref_order = _core_joint_order()
    out = {}
    for piece in xq_body.PIECE_MORPHS:
        col = bpy.data.collections[f"XQ_Char_{piece}"]
        meshes = [o for o in col.objects if o.type == "MESH"]
        path = os.path.join(CHAR_DIR, f"character_{piece}.glb")
        _export(path, [arm, *meshes], export_animations=False, export_materials="EXPORT")
        if ref_order:
            _align_skin_joints(path, ref_order, remap_meshes=True)
        out[piece] = _rel(path, ASSETS)
    arm.data.pose_position = "POSE"
    return out


def export_anims(arm):
    arm.data.pose_position = "POSE"
    xq_anims.set_constraints_enabled(arm, False)
    if arm.animation_data is None:
        arm.animation_data_create()
    table = {}
    ref_order = None
    sample_char = os.path.join(CHAR_DIR, "character_general.glb")
    if os.path.exists(sample_char):
        with open(sample_char, "rb") as f:
            f.read(12)
            jlen, _ = struct.unpack("<II", f.read(8))
            cg = json.loads(f.read(jlen))
        ref_order = [cg["nodes"][j]["name"] for j in cg["skins"][0]["joints"]]
    for family in xq_anims.FAMILIES:
        d = os.path.join(ANIM_DIR, family)
        os.makedirs(d, exist_ok=True)
        for clip in xq_anims.FAMILY_CLIPS[family]:
            act = bpy.data.actions[f"{family}|{clip}"]
            arm.animation_data.action = act
            xq_anims._assign_slot(arm)
            path = os.path.join(d, f"{clip}.glb")
            _export(path, [arm], export_animations=True, export_animation_mode="ACTIVE_ACTIONS",
                    export_force_sampling=True, export_frame_step=1, export_frame_range=False,
                    export_anim_slide_to_zero=True, export_optimize_animation_size=False,
                    export_materials="NONE")
            if ref_order is not None:
                _align_skin_joints(path, ref_order)
            table.setdefault(family, {})[clip] = dict(
                file=_rel(path, ASSETS), frames=int(act.frame_end - act.frame_start) + 1,
                fps=FPS, loop=clip in xq_anims.LOOPING)
    arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    return table


def export_weapons(parts):
    col = bpy.data.collections["XQ_Weapons"]
    for meta in parts.values():
        src = bpy.data.objects[meta["object"]]
        tmp = bpy.data.objects.new(src.name + "_export", src.data)   # unparented, identity
        col.objects.link(tmp)
        try:
            _export(os.path.join(WEAPON_DIR, f"{src.name}.glb"), [tmp], export_animations=False,
                    export_materials="EXPORT", export_skins=False)
        finally:
            bpy.data.objects.remove(tmp, do_unlink=True)


def export_props(objs):
    """Arena props (CLAUDE.md 19): rigid GLBs, Y-up, authored at display scale."""
    col = bpy.data.collections["XQ_Props"]
    d = os.path.join(ASSETS, "models", "props")
    os.makedirs(d, exist_ok=True)
    out = {}
    for name, src in objs.items():
        tmp = bpy.data.objects.new(src.name + "_export", src.data)
        col.objects.link(tmp)
        try:
            path = os.path.join(d, f"{name}.glb")
            _export(path, [tmp], export_animations=False, export_materials="EXPORT", export_skins=False)
            out[name] = _rel(path, ASSETS)
        finally:
            bpy.data.objects.remove(tmp, do_unlink=True)
    return out


def build_manifest(arm, char_files, clips, parts, props=None):
    rest = {b.name: dict(head=b2r(b.head_local), tail=b2r(b.tail_local)) for b in arm.data.bones}
    pieces = {}
    for piece, morph in xq_body.PIECE_MORPHS.items():
        chains = []
        for ch in CHAR_CHAINS.get(piece, []):
            a, d = Vector(ch["anchor"]), Vector(ch["dir"]).normalized()
            nodes = [a + d * ch["seg"] * i for i in range(ch["count"] + 1)]
            chains.append(dict(name=ch["name"], parent_bone=ch["parent"], behavior=ch["behavior"],
                               bones=[f"{ch['name']}_{i + 1:02d}" for i in range(ch["count"])],
                               segment=ch["seg"], width=ch["width"], color=ch["color"],
                               nodes=[b2r(n) for n in nodes]))
        pieces[piece] = dict(
            model=char_files[piece], family=xq_weapons.PIECE_FAMILY[piece], model_scale=morph.model_scale,
            weapons=[k for k in parts if parts[k]["piece"] == piece], chains=chains)
    for meta in parts.values():
        meta["file"] = "models/" + meta["file"]
    manifest = dict(
        version=1, up="+Y", forward="+Z", fps=FPS, bones=BONE_NAMES, bone_rest=rest,
        clips=clips, pieces=pieces, props=props or {},
        weapons={k: {kk: vv for kk, vv in v.items() if kk != "object"} for k, v in parts.items()},
        materials={k: dict(color=list(v["color"]), metallic=v.get("metallic", 0.0),
                           roughness=v.get("roughness", 0.5), emissive=v.get("emission_strength", 0.0) > 0)
                   for k, v in xq_weapons.MATS.items()},
    )
    path = os.path.join(ASSETS, "models", "manifest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    print("manifest:", path)


def export_all():
    arm = bpy.data.objects[ARMATURE_NAME]
    parts = xq_weapons.build_all()
    char_files = export_characters(arm)
    clips = export_anims(arm)
    export_weapons(parts)
    props = export_props(xq_props.build_all())
    build_manifest(arm, char_files, clips, parts, props)
