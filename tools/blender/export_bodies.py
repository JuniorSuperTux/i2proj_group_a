"""Build the new body + armour outfit for each piece and export the character model,
leaving the animation clips, weapons, props and manifest untouched.

    blender -b --factory-startup --python tools/blender/export_bodies.py -- <src_dir> [piece ...]

Every piece except the Dragon gets the silver-plate / black-cloth armour of xq_armor.
The Dragon ("queen") keeps its current outfit and scale armour, taken from
<src_dir>/character_queen.glb (its Poly Haven dagger is only available through the
Blender MCP addon), minus the crown streamers and forearm ribbons, which are the
vertices weighted to the Jig_HatWing_* / Jig_Sleeve_* bones.

Run ONE piece per Blender session: the runtime matches materials by name, and a second
import would rename them (".001").
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bmesh  # noqa: E402
import bpy  # noqa: E402

for _o in list(bpy.data.objects):
    bpy.data.objects.remove(_o, do_unlink=True)

import xq_body  # noqa: E402
import xq_common  # noqa: E402
import xq_export  # noqa: E402
import xq_rig  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src_dir = args[0]
only = args[1:] or list(xq_body.PIECE_MORPHS)

xq_common.ensure_dirs()
xq_common.pipeline_scene()
arm = xq_rig.build_armature()
DRAGON_CAPE = ("Jig_Cape_01", "Jig_Cape_02", "Jig_Cape_03")      # replaced by xq_armor.dragon_cape
DRAGON_STRIP = ("Jig_HatWing_L", "Jig_HatWing_R", "Jig_Sleeve_L", "Jig_Sleeve_R")


def fix_arm_weights(o) -> None:
    """The Dragon's scale armour had a reweight rule (xq_wardrobe.reweight_queen_armor) that
    caught every vertex above shoulder height and away from the body - in the T-pose that is the
    whole arm - and glued it to the collarbone / shoulder spring. Arms down, those scales stayed
    up and stretched into huge triangles between the shoulders and the arms. Arm-region
    vertices get the skinning of the arm underneath instead."""
    import xq_armor
    mw = o.matrix_world
    names = {g.index: g.name for g in o.vertex_groups}
    fixed = 0
    for v in o.data.vertices:
        p = mw @ v.co
        if abs(p.x) < 0.25 or not (1.30 < p.z < 1.62):
            continue
        groups = [names[g.group] for g in v.groups if g.weight > 0.05]
        if not any(n.startswith(("Clavicle_", "Jig_Pauldron_")) for n in groups):
            continue
        w = xq_armor._body_weights(p)
        if not w:
            continue
        for g in list(v.groups):
            o.vertex_groups[g.group].remove([v.index])
        for name, wt in w:
            vg = o.vertex_groups.get(name) or o.vertex_groups.new(name=name)
            vg.add([v.index], wt, "REPLACE")
        fixed += 1
    print(f"  {o.name}: {fixed} arm vertices re-skinned to the arm")


def tidy_dragon(o) -> None:
    """Small loose parts (scales, spikes, rivets) become rigid: every vertex gets the part's own
    average skinning, so none of them stretches into a needle when the arm moves. The gold hip
    panels are drawn in under the cape."""
    names = {g.index: g.name for g in o.vertex_groups}
    me = o.data
    parent, at = list(range(len(me.vertices))), {}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for v in me.vertices:                              # glTF splits vertices at seams: weld by place
        key = tuple(round(c, 5) for c in v.co)
        parent[root(v.index)] = root(at.setdefault(key, v.index))
    for e in me.edges:
        parent[root(e.vertices[0])] = root(e.vertices[1])
    parts = {}
    for v in me.vertices:
        parts.setdefault(root(v.index), []).append(v)
    rigid = 0
    for vs in parts.values():
        size = max(max(v.co[k] for v in vs) - min(v.co[k] for v in vs) for k in range(3))
        if size > 0.16:
            continue
        acc = {}
        for v in vs:
            for g in v.groups:
                acc[g.group] = acc.get(g.group, 0.0) + g.weight
        best = sorted(acc.items(), key=lambda q: -q[1])[:4]
        tot = sum(w for _g, w in best)
        ids = [v.index for v in vs]
        if tot <= 0:
            continue
        for g in acc:
            o.vertex_groups[g].remove(ids)
        for g, w in best:
            o.vertex_groups[g].add(ids, w / tot, "REPLACE")
        rigid += 1
    slots = [m.name if m else "" for m in me.materials]
    if "PH_Cloth_SilkGold" in slots:
        k = slots.index("PH_Cloth_SilkGold")
        for i in {i for p in me.polygons if p.material_index == k for i in p.vertices}:
            v = me.vertices[i]
            if v.co.z < 1.02 and v.co.y > 0.06:
                v.co.y = 0.06 + (v.co.y - 0.06) * 0.50
    print(f"  {o.name}: {rigid} loose parts made rigid ({len(names)} groups)")


def take_outfit(piece: str, col, strip=()) -> list:
    """Import the old GLB and keep every mesh except the body, re-bound to `arm`; drop the
    vertices weighted to any bone in `strip`."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(src_dir, f"character_{piece}.glb"))
    new = [o for o in bpy.data.objects if o not in before]
    kept = []
    for o in new:
        # skip the old body and the importer's bone-display Icosphere
        if (o.type != "MESH" or "body" in o.data.name.lower() or o.data.name.startswith("Icosphere")
                or not o.vertex_groups):
            continue
        mw = o.matrix_world.copy()
        for c in list(o.users_collection):
            c.objects.unlink(o)
        col.objects.link(o)
        o.parent = arm
        o.matrix_world = mw
        for m in list(o.modifiers):
            if m.type == "ARMATURE":
                o.modifiers.remove(m)
        o.modifiers.new("Armature", "ARMATURE").object = arm
        idx = {o.vertex_groups[n].index for n in strip if n in o.vertex_groups}
        if idx:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            dl = bm.verts.layers.deform.active
            gone = [v for v in bm.verts if dl and any(g in idx and w > 0.05 for g, w in v[dl].items())]
            bmesh.ops.delete(bm, geom=gone, context="VERTS")
            bm.to_mesh(o.data)
            bm.free()
            print(f"  {o.name}: removed {len(gone)} vertices on {strip}")
        if piece == "queen":
            fix_arm_weights(o)
            tidy_dragon(o)
        kept.append(o)
    for o in new:
        if o not in kept:
            bpy.data.objects.remove(o, do_unlink=True)
    return kept


for piece in xq_body.PIECE_MORPHS:
    if piece not in only:
        continue
    col = xq_common.collection(f"XQ_Char_{piece}", clear=True)
    body = xq_body.build_body(piece, arm, col)
    import xq_armor
    xq_armor.set_body(body)                    # body-hugging garments copy the body's skinning
    if piece == "queen":
        outfit = take_outfit(piece, col, strip=DRAGON_STRIP + DRAGON_CAPE)
        outfit.append(xq_armor.dragon_cape(arm, col))
    else:
        outfit = [xq_body.build_armor(piece, arm, col)]
    xq_armor.hide_covered_body(body, outfit)   # skin under the clothes can't poke through
    xq_armor.paint_suit(body)                  # the black suit is the body's own surface
    print(piece, "body faces:", len(body.data.polygons),
          "outfit:", [(o.data.name, len(o.data.polygons)) for o in outfit])

xq_body.PIECE_MORPHS = {k: v for k, v in xq_body.PIECE_MORPHS.items() if k in only}
files = xq_export.export_characters(arm)
print("EXPORTED", sorted(files))
