"""
Shared base human mesh + piece morphs and accessories (Combat Physics Spec §1.3).

The body is generated with a Skin modifier over a joint graph that matches the
armature, subdivided, decimated to ~8.5k faces, then skinned with automatic
weights (max 4 influences per vertex). Piece variants only change mesh girth and
add rigid accessories; the SKELETON IS IDENTICAL for every piece so the shared
animation clips play on all of them. Height differences (e.g. Elephant 1.35x) are
applied at draw time as a uniform model scale (see manifest `model_scale`).

Each character exports two skinned meshes:
    <Piece>_Body   (material XQ_Gel  -> Gel SSS shader at runtime)
    <Piece>_Armor  (material XQ_Armor -> metallic shader at runtime), optional
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import bmesh
import bpy
from mathutils import Vector

from xq_common import collection, deselect_all, link, material

TARGET_FACES = 8500


@dataclass
class Morph:
    girth: float = 1.0          # all radii
    torso: float = 1.0          # extra multiplier on hips/spine/chest radii
    limbs: float = 1.0          # extra multiplier on arm/leg radii
    model_scale: float = 1.0    # runtime uniform draw scale (height)
    accessories: list = field(default_factory=list)


PIECE_MORPHS: dict[str, Morph] = {
    "soldier":  Morph(accessories=["helmet_cone"]),
    "advisor":  Morph(girth=0.88, limbs=0.92, accessories=["sleeves", "advisor_cap"]),
    "elephant": Morph(girth=1.12, torso=1.06, limbs=1.05, model_scale=1.0,   # same height as everyone (20.9)
                      accessories=["chest_plate", "pauldrons_heavy", "belt_plates"]),
    "horse":    Morph(girth=0.95, limbs=0.95, accessories=["greaves", "bracers"]),
    "chariot":  Morph(girth=1.06, torso=1.05, accessories=["pauldrons", "chest_plate"]),
    "cannon":   Morph(accessories=["bandolier", "helmet_cone"]),
    "general":  Morph(torso=1.15, accessories=["pauldrons_ornate", "general_helm", "chest_plate"]),
    "queen":    Morph(girth=0.95, limbs=0.95, accessories=["dragon_scale_armor"]),   # xq_queen_armor
}

# Joint graph: name -> (position, radius, region). Left side mirrored automatically.
_NODES = {
    "hips_c":   ((0.0, 0.0, 0.96), 0.150, "torso"),
    "spine1":   ((0.0, 0.01, 1.10), 0.135, "torso"),
    "spine2":   ((0.0, 0.01, 1.24), 0.150, "torso"),
    "chest":    ((0.0, 0.0, 1.36), 0.170, "torso"),
    "chest_t":  ((0.0, 0.0, 1.45), 0.140, "torso"),
    "neck":     ((0.0, 0.0, 1.54), 0.055, "neck"),
    "head_b":   ((0.0, -0.01, 1.62), 0.085, "head"),
    "head_m":   ((0.0, -0.01, 1.71), 0.105, "head"),
    "head_t":   ((0.0, 0.0, 1.79), 0.065, "head"),
    "shoulder_L": ((0.19, 0.0, 1.44), 0.065, "limb"),
    "elbow_L":  ((0.44, 0.0, 1.44), 0.045, "limb"),
    "wrist_L":  ((0.68, 0.0, 1.44), 0.034, "limb"),
    "hand_L":   ((0.77, 0.0, 1.435), 0.042, "hand"),
    "finger_L": ((0.85, 0.0, 1.43), 0.028, "hand"),
    "hip_L":    ((0.10, 0.0, 0.93), 0.090, "limb"),
    "knee_L":   ((0.10, 0.0, 0.52), 0.058, "limb"),
    "ankle_L":  ((0.10, 0.02, 0.10), 0.042, "limb"),
    "foot_L":   ((0.10, -0.08, 0.045), 0.045, "foot"),
    "toe_L":    ((0.10, -0.17, 0.035), 0.033, "foot"),
}
_EDGES = [
    ("hips_c", "spine1"), ("spine1", "spine2"), ("spine2", "chest"), ("chest", "chest_t"),
    ("chest_t", "neck"), ("neck", "head_b"), ("head_b", "head_m"), ("head_m", "head_t"),
    ("chest_t", "shoulder_L"), ("shoulder_L", "elbow_L"), ("elbow_L", "wrist_L"),
    ("wrist_L", "hand_L"), ("hand_L", "finger_L"),
    ("hips_c", "hip_L"), ("hip_L", "knee_L"), ("knee_L", "ankle_L"),
    ("ankle_L", "foot_L"), ("foot_L", "toe_L"),
]


def _graph():
    nodes = dict(_NODES)
    edges = list(_EDGES)
    for k, (p, r, reg) in _NODES.items():
        if k.endswith("_L"):
            nodes[k[:-2] + "_R"] = ((-p[0], p[1], p[2]), r, reg)
    for a, b in _EDGES:
        if a.endswith("_L") or b.endswith("_L"):
            edges.append((a.replace("_L", "_R"), b.replace("_L", "_R")))
    return nodes, edges


def build_body(piece: str, armature: bpy.types.Object, col: bpy.types.Collection) -> bpy.types.Object:
    morph = PIECE_MORPHS[piece]
    nodes, edges = _graph()
    names = list(nodes)
    mesh = bpy.data.meshes.new(f"{piece}_body_src")
    mesh.from_pydata([nodes[n][0] for n in names], [(names.index(a), names.index(b)) for a, b in edges], [])
    obj = bpy.data.objects.new(f"{piece.capitalize()}_Body", mesh)
    link(obj, col)

    skin = obj.modifiers.new("Skin", "SKIN")
    skin.use_smooth_shade = True
    skin.branch_smoothing = 0.4
    for i, n in enumerate(names):
        _, r, reg = nodes[n]
        mult = morph.girth
        if reg == "torso":
            mult *= morph.torso
        elif reg in ("limb", "hand", "foot"):
            mult *= morph.limbs
        sv = mesh.skin_vertices[0].data[i]
        # Torso is wider (X) than deep (Y).
        sv.radius = (r * mult * (1.25 if reg == "torso" else 1.0), r * mult * (0.85 if reg == "torso" else 1.0))
    mesh.skin_vertices[0].data[names.index("hips_c")].use_root = True

    sub = obj.modifiers.new("Subsurf", "SUBSURF")
    sub.levels = 2
    sub.render_levels = 2

    deselect_all()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    for m in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)
    for p in obj.data.polygons:
        p.use_smooth = True

    # Bone-heat weighting is robust on the clean quad mesh; refine afterwards so the
    # weights are interpolated onto the denser mesh (heat weights often fail on
    # decimated triangle soup).
    obj.data.materials.append(material("XQ_Gel", (0.9, 0.9, 0.95), roughness=0.25))
    _skin_auto(obj, armature)

    deselect_all()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    arm_mod = obj.modifiers.get("Armature")
    sub = obj.modifiers.new("Refine", "SUBSURF")
    sub.levels = 1
    bpy.ops.object.modifier_move_to_index(modifier=sub.name, index=0)
    bpy.ops.object.modifier_apply(modifier=sub.name)
    faces = len(obj.data.polygons)
    if faces > TARGET_FACES:
        dec = obj.modifiers.new("Decimate", "DECIMATE")
        dec.ratio = TARGET_FACES / faces
        bpy.ops.object.modifier_move_to_index(modifier=dec.name, index=0)
        bpy.ops.object.modifier_apply(modifier=dec.name)
    for p in obj.data.polygons:
        p.use_smooth = True
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    return obj


def _skin_auto(obj: bpy.types.Object, armature: bpy.types.Object) -> None:
    deselect_all()
    obj.select_set(True)
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    if not obj.vertex_groups:
        # Bone heat can fail on chunky self-intersecting skin meshes; fall back to
        # a deterministic distance-to-bone-segment weighting.
        print(f"  bone heat failed for {obj.name}; using proximity weights")
        _proximity_weights(obj, armature)
    bpy.context.view_layer.objects.active = obj
    deselect_all()
    obj.select_set(True)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)


def _proximity_weights(obj: bpy.types.Object, armature: bpy.types.Object, k: int = 4) -> None:
    from mathutils.geometry import intersect_point_line
    segs = []
    for b in armature.data.bones:
        if b.use_deform:
            segs.append((b.name, armature.matrix_world @ b.head_local, armature.matrix_world @ b.tail_local))
    groups = {name: obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name) for name, _, _ in segs}
    mw = obj.matrix_world
    for v in obj.data.vertices:
        p = mw @ v.co
        dists = []
        for name, h, t in segs:
            q, f = intersect_point_line(p, h, t)
            f = min(1.0, max(0.0, f))
            d = (p - (h + (t - h) * f)).length
            dists.append((d, name))
        dists.sort()
        dmin = max(dists[0][0], 1e-4)
        chosen = [(d, n) for d, n in dists[:k] if d < dmin * 1.6 + 0.01]
        ws = [(1.0 / max(d, 1e-4) ** 4, n) for d, n in chosen]
        tot = sum(w for w, _ in ws)
        for w, n in ws:
            groups[n].add([v.index], w / tot, "REPLACE")
    if obj.parent != armature:
        obj.parent = armature
    if not any(m.type == "ARMATURE" for m in obj.modifiers):
        obj.modifiers.new("Armature", "ARMATURE").object = armature


# ── Accessories (rigid: each part 100% weighted to one bone) ─────────────────
def _part(bm_fn, bone: str, loc, scale=(1, 1, 1), rot=(0, 0, 0)):
    return (bm_fn, bone, loc, scale, rot)


def _sphere(bm, **kw):
    bmesh.ops.create_uvsphere(bm, u_segments=kw.get("u", 24), v_segments=kw.get("v", 12), radius=1.0)


def _cube(bm, **kw):
    bmesh.ops.create_cube(bm, size=2.0)


def _cone(bm, **kw):
    bmesh.ops.create_cone(bm, cap_ends=True, segments=kw.get("seg", 24),
                          radius1=kw.get("r1", 1.0), radius2=kw.get("r2", 0.0), depth=2.0)


def _torus(bm, **kw):
    # Simple torus via bmesh: ring of circles.
    R, r, seg, side = kw.get("R", 1.0), kw.get("r", 0.12), 48, 10
    verts = []
    for i in range(seg):
        a = 2 * math.pi * i / seg
        ring = []
        for j in range(side):
            b = 2 * math.pi * j / side
            x = (R + r * math.cos(b)) * math.cos(a)
            y = (R + r * math.cos(b)) * math.sin(a)
            z = r * math.sin(b)
            ring.append(bm.verts.new((x, y, z)))
        verts.append(ring)
    for i in range(seg):
        for j in range(side):
            a, b = verts[i][j], verts[(i + 1) % seg][j]
            c, d = verts[(i + 1) % seg][(j + 1) % side], verts[i][(j + 1) % side]
            bm.faces.new((a, b, c, d))


def _sym(parts):
    """Duplicate _L parts to _R by mirroring X."""
    out = []
    for fn, bone, loc, scale, rot in parts:
        out.append((fn, bone, loc, scale, rot))
        if bone.endswith("_L"):
            out.append((fn, bone[:-2] + "_R", (-loc[0], loc[1], loc[2]), scale, (rot[0], -rot[1], -rot[2])))
    return out


ACCESSORY_PARTS = {
    "helmet_cone":     [(_cone, "Head", (0, -0.01, 1.80), (0.15, 0.15, 0.06), (0, 0, 0))],
    "advisor_cap":     [(_cube, "Head", (0, 0.0, 1.81), (0.07, 0.10, 0.03), (0, 0, 0)),
                        (_cube, "Head", (0, 0.06, 1.82), (0.16, 0.012, 0.012), (0, 0, 0))],
    "general_helm":    [(_sphere, "Head", (0, 0.0, 1.73), (0.12, 0.125, 0.10), (0, 0, 0)),
                        (_cone, "Head", (0, 0.0, 1.86), (0.025, 0.025, 0.06), (0, 0, 0))],
    "sleeves":         _sym([(_cone, "LowerArm_L", (0.62, 0.0, 1.44), (0.09, 0.09, 0.10), (0, math.radians(-90), 0))]),
    "chest_plate":     [(_cube, "Chest", (0, -0.10, 1.36), (0.20, 0.035, 0.13), (math.radians(-6), 0, 0)),
                        (_cube, "Spine_02", (0, -0.09, 1.20), (0.16, 0.03, 0.06), (0, 0, 0))],
    "pauldrons":       _sym([(_sphere, "Clavicle_L", (0.21, 0.0, 1.47), (0.10, 0.10, 0.06), (0, math.radians(18), 0))]),
    "pauldrons_heavy": _sym([(_sphere, "Clavicle_L", (0.22, 0.0, 1.48), (0.14, 0.13, 0.08), (0, math.radians(20), 0)),
                             (_sphere, "UpperArm_L", (0.28, 0.0, 1.44), (0.09, 0.10, 0.08), (0, 0, 0))]),
    "pauldrons_ornate": _sym([(_sphere, "Clavicle_L", (0.22, 0.0, 1.48), (0.12, 0.12, 0.07), (0, math.radians(20), 0)),
                              (_cone, "Clavicle_L", (0.27, 0.0, 1.55), (0.03, 0.03, 0.05), (0, math.radians(30), 0))]),
    "belt_plates":     [(_cube, "Hips", (0, -0.13, 0.90), (0.09, 0.02, 0.09), (math.radians(8), 0, 0)),
                        (_cube, "Hips", (0.13, -0.05, 0.89), (0.02, 0.08, 0.09), (0, 0, 0)),
                        (_cube, "Hips", (-0.13, -0.05, 0.89), (0.02, 0.08, 0.09), (0, 0, 0))],
    "greaves":         _sym([(_cone, "Calf_L", (0.10, 0.0, 0.30), (0.065, 0.065, 0.16), (0, 0, 0))]),
    "bracers":         _sym([(_cone, "LowerArm_L", (0.60, 0.0, 1.44), (0.05, 0.05, 0.07), (0, math.radians(-90), 0))]),
    "bandolier":       [(_cube, "Chest", (0, 0.0, 1.33), (0.205, 0.17, 0.025), (0, math.radians(35), 0)),
                        (_cube, "Spine_02", (0, 0.15, 1.25), (0.11, 0.05, 0.10), (0, 0, 0))],
    "crown_halo":      [(_torus, "Head", (0, 0.06, 1.80), (0.16, 0.16, 0.16), (math.radians(70), 0, 0))],
}


def build_armor(piece: str, armature: bpy.types.Object, col: bpy.types.Collection):
    morph = PIECE_MORPHS[piece]
    if "dragon_scale_armor" in morph.accessories:
        return _build_generated_armor(piece, morph, armature, col)
    parts = [p for acc in morph.accessories for p in ACCESSORY_PARTS[acc]]
    if not parts:
        return None
    bm = bmesh.new()
    groups: list[tuple[str, list[int]]] = []
    for fn, bone, loc, scale, rot in parts:
        tmp = bmesh.new()
        kw = {"R": 1.0, "r": 0.1} if fn is _torus else {}
        if fn is _cone:
            kw = {"r1": 1.0, "r2": 0.55 if scale[2] > 0.09 else 0.0}
        fn(tmp, **kw)
        from mathutils import Euler, Matrix
        g = morph.girth * (morph.torso if bone in ("Chest", "Spine_02", "Hips") else 1.0)
        mat = (Matrix.Translation(Vector(loc) * Vector((g, g if bone in ("Chest", "Spine_02", "Hips") else 1, 1)))
               @ Euler(rot).to_matrix().to_4x4()
               @ Matrix.Diagonal((scale[0] * g, scale[1] * g, scale[2], 1.0)))
        bmesh.ops.transform(tmp, matrix=mat, verts=tmp.verts)
        start = len(bm.verts)
        tmp_mesh = bpy.data.meshes.new("tmp")
        tmp.to_mesh(tmp_mesh)
        tmp.free()
        bm.from_mesh(tmp_mesh)
        bpy.data.meshes.remove(tmp_mesh)
        bm.verts.ensure_lookup_table()
        groups.append((bone, list(range(start, len(bm.verts)))))
    mesh = bpy.data.meshes.new(f"{piece}_armor")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"{piece.capitalize()}_Armor", mesh)
    link(obj, col)
    for p in mesh.polygons:
        p.use_smooth = True
    mesh.materials.append(material("XQ_Armor", (0.55, 0.5, 0.42), metallic=0.9, roughness=0.35))
    for bone, idx in groups:
        vg = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
        vg.add(idx, 1.0, "REPLACE")
    obj.parent = armature
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = armature
    return obj


def _build_generated_armor(piece, morph, armature, col):
    """Many-piece generated armour (Queen dragon scale): gold scales, deep-gold plates, ruby eyes."""
    import importlib
    import xq_queen_armor
    importlib.reload(xq_queen_armor)
    pieces = xq_queen_armor.build(morph)
    bm = bmesh.new()
    groups: dict[str, list[int]] = {}
    mats: list[int] = []
    flats: list[bool] = []
    for entry in pieces:
        bone, mat_index, part = entry[:3]
        flat = len(entry) > 3 and entry[3]
        tmp_mesh = bpy.data.meshes.new("tmp")
        part.to_mesh(tmp_mesh)
        part.free()
        start, fstart = len(bm.verts), len(bm.faces)
        bm.from_mesh(tmp_mesh)
        bpy.data.meshes.remove(tmp_mesh)
        groups.setdefault(bone, []).extend(range(start, len(bm.verts)))
        mats.extend([mat_index] * (len(bm.faces) - fstart))
        flats.extend([flat] * (len(bm.faces) - fstart))
    bm.faces.ensure_lookup_table()
    for f, mi, fl in zip(bm.faces, mats, flats):
        f.material_index = mi
        f.smooth = not fl                     # low-poly helm facets stay flat shaded
    mesh = bpy.data.meshes.new(f"{piece}_armor")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"{piece.capitalize()}_Armor", mesh)
    link(obj, col)
    mesh.materials.append(material("XQ_Armor_Gold", (1.0, 0.68, 0.16), metallic=1.0, roughness=0.12))
    mesh.materials.append(material("XQ_Armor_GoldDeep", (0.80, 0.46, 0.08), metallic=1.0, roughness=0.2))
    mesh.materials.append(material("XQ_Armor_Ruby", (0.85, 0.04, 0.06), metallic=0.6, roughness=0.1))
    mesh.materials.append(material("XQ_Armor_Core", (0.30, 1.0, 0.55), metallic=0.0, roughness=0.3))   # gel core (26)
    for bone, idx in groups.items():
        vg = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
        vg.add(idx, 1.0, "REPLACE")
    obj.parent = armature
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = armature
    print(f"  {piece} armour: {len(pieces)} pieces, {len(mesh.polygons)} faces")
    return obj


def build_character(piece: str, armature: bpy.types.Object):
    col = collection(f"XQ_Char_{piece}", clear=True)
    body = build_body(piece, armature, col)
    armor = build_armor(piece, armature, col)
    return body, armor
