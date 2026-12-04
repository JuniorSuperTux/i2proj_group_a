"""
Shared base human mesh + piece morphs and accessories (Combat Physics Spec §1.3).

The body is sculpted from overlapping anatomical volumes (an artist's-mannequin
build: skull and jaw, ribcage, pecs, abs, glutes, deltoids, muscle-profiled limbs,
hands with fingers, feet), fused by a voxel remesh, relaxed, decimated to ~16k faces,
then skinned with automatic weights (max 4 influences per vertex). Piece variants only change mesh girth and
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

TARGET_FACES = 16000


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

# ── Sculpted humanoid body ────────────────────────────────────────────────────
# The body is kit-bashed from overlapping anatomical volumes (skull, jaw, ribcage,
# pecs, abs, pelvis, glutes, deltoids, muscle-profiled limb lofts, hands with fingers,
# feet), fused into ONE watertight surface by a voxel remesh, relaxed, decimated and
# skinned to the shared armature. Shapes follow an artist's mannequin; the seams
# between the volumes melt away in the remesh, so no segment outlines are left.
#
# Coordinates: Blender, metres, character faces -Y, LEFT = +X, T-pose (arms along X,
# palms down). Joints match xq_rig: shoulder 0.17, elbow 0.44, wrist 0.69 (z 1.44),
# hip 0.10 x / 0.95 z, knee 0.52, ankle 0.09, toes y -0.18.
VOXEL = 0.0042          # remesh resolution (m): fine enough to keep the fingers apart
SMOOTH_ITER = 40
WEIGHT_FACES = 40000    # triangles bone-heat weighting runs on (before the final decimate)


def _ellipsoid(bm, c, r, rot=(0.0, 0.0, 0.0), seg=28):
    from mathutils import Euler, Matrix
    ret = bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=max(10, seg // 2 + 2), radius=1.0)
    m = (Matrix.Translation(Vector(c)) @ Euler(rot, "XYZ").to_matrix().to_4x4()
         @ Matrix.Diagonal((r[0], r[1], r[2], 1.0)))
    for v in ret["verts"]:
        v.co = m @ v.co


def _smooth3(x):
    return x * x * (3.0 - 2.0 * x)


def _loft(bm, p0, p1, profile, front=(0.0, -1.0, 0.0), seg=28, rings=24):
    """A limb segment from p0 to p1. profile: [(t, r_side, r_front, off_front, off_side)]
    sampled with smooth interpolation; r_front is the radius toward `front`, off_* push
    the ring centre (muscle bellies sit off-axis). Ends are capped with domes."""
    p0, p1 = Vector(p0), Vector(p1)
    ax = (p1 - p0)
    length = ax.length
    ax.normalize()
    fv = Vector(front)
    fv = (fv - ax * fv.dot(ax)).normalized()
    sv = ax.cross(fv).normalized()

    def sample(t):
        for (ta, *a), (tb, *b) in zip(profile, profile[1:]):
            if ta <= t <= tb:
                u = _smooth3((t - ta) / max(tb - ta, 1e-6))
                return [x + (y - x) * u for x, y in zip(a, b)]
        return list(profile[0][1:] if t < profile[0][0] else profile[-1][1:])

    rings_v = []
    for i in range(rings + 1):
        t = i / rings
        rs, rf, of, os_ = sample(t)
        centre = p0 + ax * (length * t) + fv * of + sv * os_
        ring = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            ring.append(bm.verts.new(centre + sv * (math.cos(a) * rs) + fv * (math.sin(a) * rf)))
        rings_v.append(ring)
    for i in range(rings):
        A, B = rings_v[i], rings_v[i + 1]
        for j in range(seg):
            bm.faces.new((A[j], A[(j + 1) % seg], B[(j + 1) % seg], B[j]))
    bm.faces.new(list(reversed(rings_v[0])))
    bm.faces.new(rings_v[-1])
    # domes over both ends so the joints read round after the remesh
    for t, endp in ((0.0, p0), (1.0, p1)):
        rs, rf, of, os_ = sample(t)
        r = min(rs, rf)
        _ellipsoid(bm, endp + fv * of + sv * os_, (r, r, r), seg=20)


def _anatomy(morph: Morph):
    """All volumes of one body, left side mirrored. Returns callables(bm) and a scale fn."""
    G = morph.girth
    T = G * morph.torso
    L = G * morph.limbs
    parts = []

    def E(c, r, k, rot=(0, 0, 0), mirror=False):
        parts.append(("e", c, tuple(x * k for x in r), rot))
        if mirror:
            parts.append(("e", (-c[0], c[1], c[2]), tuple(x * k for x in r), (rot[0], -rot[1], -rot[2])))

    def Lf(p0, p1, prof, k, front=(0, -1, 0), mirror=True):
        prof_k = [(t, rs * k, rf * k, of * k, os_ * k) for t, rs, rf, of, os_ in prof]
        parts.append(("l", p0, p1, prof_k, front))
        if mirror:
            mp = [(t, rs, rf, of, -os_) for t, rs, rf, of, os_ in prof_k]
            parts.append(("l", (-p0[0], p0[1], p0[2]), (-p1[0], p1[1], p1[2]), mp, front))

    # head: cranium, face / jaw, chin, cheekbones, brow, ears
    E((0.0, 0.006, 1.712), (0.079, 0.094, 0.100), 1.0)
    E((0.0, -0.030, 1.655), (0.062, 0.066, 0.072), 1.0)
    E((0.0, -0.068, 1.606), (0.030, 0.028, 0.026), 1.0)
    E((0.045, -0.050, 1.680), (0.026, 0.022, 0.020), 1.0, mirror=True)
    E((0.0, -0.060, 1.724), (0.060, 0.022, 0.018), 1.0)                    # soft brow
    E((0.076, 0.004, 1.688), (0.007, 0.014, 0.021), 1.0, mirror=True)
    # neck + trapezius slope + collarbones
    Lf((0, 0.006, 1.47), (0, -0.002, 1.62), [(0, 0.052, 0.050, 0.0, 0.0), (1, 0.047, 0.046, 0.0, 0.0)], T, mirror=False)
    E((0.085, 0.028, 1.505), (0.090, 0.050, 0.038), T, rot=(0, 0.30, 0), mirror=True)
    E((0.085, -0.040, 1.468), (0.085, 0.020, 0.018), T, rot=(0, 0.12, 0), mirror=True)
    # ribcage, pecs, lats, serratus, abs, obliques
    E((0.0, 0.006, 1.355), (0.162, 0.104, 0.162), T)
    E((0.0, -0.058, 1.398), (0.150, 0.034, 0.060), T)
    E((0.066, -0.070, 1.402), (0.074, 0.026, 0.048), T, rot=(0, 0.22, 0), mirror=True)
    E((0.105, 0.035, 1.300), (0.060, 0.060, 0.135), T, rot=(0, 0.12, 0), mirror=True)
    E((0.0, 0.065, 1.340), (0.105, 0.045, 0.140), T)                       # upper back
    E((0.0, -0.010, 1.190), (0.106, 0.074, 0.120), T)                      # abdomen
    E((0.0, -0.054, 1.205), (0.058, 0.016, 0.092), T)                      # six-pack plate
    E((0.078, -0.008, 1.128), (0.040, 0.056, 0.076), T, rot=(0, -0.15, 0), mirror=True)  # obliques
    E((0.0, 0.0, 1.090), (0.114, 0.088, 0.090), T)                         # waist
    # pelvis, glutes, groin
    E((0.0, 0.006, 0.978), (0.146, 0.100, 0.098), T)
    E((0.072, 0.062, 0.935), (0.080, 0.065, 0.088), T, mirror=True)
    E((0.0, -0.022, 0.925), (0.046, 0.036, 0.046), T)
    # shoulders: deltoid caps
    E((0.200, 0.002, 1.450), (0.092, 0.062, 0.064), L, rot=(0, 0.16, 0), mirror=True)
    # upper arm: biceps toward the front (-Y), triceps behind
    Lf((0.19, 0.0, 1.44), (0.44, 0.0, 1.44),
       [(0.0, 0.050, 0.052, 0.000, 0.0), (0.40, 0.046, 0.056, -0.006, 0.0), (0.75, 0.040, 0.046, -0.004, 0.0),
        (1.0, 0.035, 0.037, 0.0, 0.0)], L, front=(0, -1, 0))
    E((0.300, 0.030, 1.444), (0.085, 0.030, 0.034), L, mirror=True)        # triceps
    # elbow, forearm (flattens toward the wrist), wrist
    E((0.440, 0.006, 1.440), (0.031, 0.033, 0.031), L, mirror=True)
    Lf((0.44, 0.0, 1.44), (0.69, 0.0, 1.44),
       [(0.0, 0.040, 0.038, 0.0, 0.0), (0.25, 0.046, 0.040, 0.0, 0.002), (0.65, 0.036, 0.031, 0.0, 0.0),
        (1.0, 0.032, 0.020, 0.0, 0.0)], L, front=(0, 0, 1))
    # hand: palm, knuckles, four fingers fanning a little, thumb
    E((0.733, 0.000, 1.437), (0.050, 0.043, 0.0165), L, mirror=True)
    E((0.775, 0.000, 1.441), (0.012, 0.040, 0.014), L, mirror=True)
    fingers = (("index", -0.0305, 0.072, 0.0084), ("middle", -0.0095, 0.080, 0.0086),
               ("ring", 0.0115, 0.074, 0.0082), ("pinky", 0.0315, 0.060, 0.0074))
    for _, y, ln, r in fingers:
        spread = y * 0.35
        Lf((0.775, y, 1.441), (0.775 + ln, y + spread, 1.441 - ln * 0.08),
           [(0.0, r, r * 0.92, 0, 0), (0.6, r * 0.92, r * 0.85, 0, 0), (1.0, r * 0.78, r * 0.72, 0, 0)], L, front=(0, 0, 1))
    tdir = Vector((0.45, -0.85, -0.25)).normalized()
    t0 = Vector((0.705, -0.030, 1.432))
    Lf(tuple(t0), tuple(t0 + tdir * 0.085),
       [(0.0, 0.0145, 0.0125, 0, 0), (0.5, 0.0115, 0.0105, 0, 0), (1.0, 0.0090, 0.0085, 0, 0)], L, front=(0, 0, 1))
    # legs: thigh (quads front, hamstrings behind, tapering into the knee)
    Lf((0.098, 0.0, 0.95), (0.100, -0.004, 0.52),
       [(0.0, 0.090, 0.090, 0.000, 0.000), (0.30, 0.082, 0.086, -0.010, 0.004), (0.70, 0.066, 0.068, -0.008, 0.002),
        (1.0, 0.052, 0.054, -0.004, 0.0)], L, front=(0, -1, 0))
    E((0.128, -0.010, 0.84), (0.040, 0.055, 0.090), L, mirror=True)         # outer quad sweep
    E((0.100, -0.004, 0.520), (0.046, 0.046, 0.052), L, mirror=True)        # knee
    E((0.100, -0.040, 0.528), (0.024, 0.016, 0.026), L, mirror=True)        # kneecap
    # shin + calf (gastrocnemius behind, high), ankle
    Lf((0.100, 0.0, 0.52), (0.100, 0.018, 0.10),
       [(0.0, 0.050, 0.050, 0.0, 0.0), (0.28, 0.054, 0.062, 0.014, 0.0), (0.62, 0.042, 0.044, 0.006, 0.0),
        (1.0, 0.031, 0.031, 0.0, 0.0)], L, front=(0, 1, 0))
    E((0.100, 0.016, 0.095), (0.033, 0.036, 0.034), L, mirror=True)
    E((0.122, 0.012, 0.090), (0.012, 0.016, 0.016), L, mirror=True)         # outer ankle bone
    E((0.078, 0.012, 0.094), (0.012, 0.016, 0.016), L, mirror=True)         # inner ankle bone
    # foot: heel, arch, ball, toes
    E((0.100, 0.034, 0.042), (0.034, 0.042, 0.040), L, mirror=True)
    Lf((0.100, 0.020, 0.050), (0.104, -0.150, 0.030),
       [(0.0, 0.034, 0.034, 0.0, 0.0), (0.6, 0.044, 0.026, 0.0, 0.0), (1.0, 0.045, 0.020, 0.0, 0.0)], L, front=(0, 0, 1))
    E((0.105, -0.172, 0.024), (0.044, 0.034, 0.020), L, mirror=True)
    return parts


def build_body(piece: str, armature: bpy.types.Object, col: bpy.types.Collection) -> bpy.types.Object:
    morph = PIECE_MORPHS[piece]
    bm = bmesh.new()
    for p in _anatomy(morph):
        if p[0] == "e":
            _ellipsoid(bm, p[1], p[2], p[3])
        else:
            _loft(bm, p[1], p[2], p[3], front=p[4])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(f"{piece}_body_src")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"{piece.capitalize()}_Body", mesh)
    link(obj, col)

    deselect_all()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    # fuse every volume into one surface
    mesh.remesh_voxel_size = VOXEL
    mesh.remesh_voxel_adaptivity = 0.0
    bpy.ops.object.voxel_remesh()
    # relax the voxel steps without shrinking the form
    vg = obj.vertex_groups.new(name="XQ_Relax")
    for v in obj.data.vertices:
        ax = abs(v.co.x)
        w = 1.0 if ax < 0.66 else max(0.12, 1.0 - (ax - 0.66) / 0.06 * 0.88)
        vg.add([v.index], w, "REPLACE")
    sm = obj.modifiers.new("Relax", "SMOOTH")
    sm.iterations = SMOOTH_ITER
    sm.factor = 0.9
    sm.vertex_group = vg.name
    bpy.ops.object.modifier_apply(modifier=sm.name)
    if obj.vertex_groups.get("XQ_Relax") is not None:
        obj.vertex_groups.remove(obj.vertex_groups["XQ_Relax"])
    # a flat sole so the feet stand on the floor
    for v in obj.data.vertices:
        if v.co.z < 0.006:
            v.co.z = 0.006 - (0.006 - v.co.z) * 0.15
    for p in obj.data.polygons:
        p.use_smooth = True
    obj.data.materials.append(material("XQ_Gel", (0.9, 0.9, 0.95), roughness=0.25))
    # thin the dense voxel surface to a size bone heat can solve, weight it, then decimate
    # to the final budget (the collapse interpolates the vertex weights)
    tris = sum(len(p.vertices) - 2 for p in obj.data.polygons)
    pre = obj.modifiers.new("PreDecimate", "DECIMATE")
    pre.ratio = min(1.0, WEIGHT_FACES / max(1, tris))
    bpy.ops.object.modifier_apply(modifier=pre.name)
    _skin_auto(obj, armature)
    deselect_all()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    tris = sum(len(p.vertices) - 2 for p in obj.data.polygons)
    dec = obj.modifiers.new("Decimate", "DECIMATE")
    dec.ratio = min(1.0, TARGET_FACES / max(1, tris))
    bpy.ops.object.modifier_move_to_index(modifier=dec.name, index=0)
    bpy.ops.object.modifier_apply(modifier=dec.name)
    for p in obj.data.polygons:
        p.use_smooth = True
    # the body never follows the cloth / jiggle chains (capes, skirts, pendants): those
    # bones belong to the garments
    deselect_all()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    for name in [g.name for g in obj.vertex_groups if g.name.startswith("Jig_")]:
        obj.vertex_groups.remove(obj.vertex_groups[name])
    _fill_unweighted(obj, armature)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    return obj


def _skin_auto(obj: bpy.types.Object, armature: bpy.types.Object) -> None:
    deselect_all()
    obj.select_set(True)
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    if not any(g.weight > 1e-4 for v in obj.data.vertices[:2000] for g in v.groups):
        _heat_weights_scaled(obj, armature)
    weighted = sum(1 for v in obj.data.vertices if any(g.weight > 1e-4 for g in v.groups))
    print(f"  {obj.name}: bone heat weighted {weighted}/{len(obj.data.vertices)} vertices")
    if weighted < 0.9 * len(obj.data.vertices):
        # Bone heat can fail on chunky self-intersecting skin meshes; fall back to
        # a deterministic distance-to-bone-segment weighting.
        print(f"  bone heat failed for {obj.name}; using proximity weights")
        _proximity_weights(obj, armature)
    bpy.context.view_layer.objects.active = obj
    deselect_all()
    obj.select_set(True)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)


def _heat_weights_scaled(obj: bpy.types.Object, armature: bpy.types.Object, k: float = 10.0) -> None:
    """Bone heat often fails on small, dense meshes. Solve it on copies scaled k times
    (same topology), then copy the weights back by vertex index."""
    tmp_mesh = obj.data.copy()
    tmp = bpy.data.objects.new("XQ_HeatTmp", tmp_mesh)
    tmp_arm = bpy.data.objects.new("XQ_HeatArm", armature.data.copy())
    for o in (tmp, tmp_arm):
        bpy.context.scene.collection.objects.link(o)
        o.matrix_world = armature.matrix_world.copy() if o is tmp_arm else obj.matrix_world.copy()
        o.scale = tuple(s * k for s in o.scale)
    bpy.context.view_layer.update()
    deselect_all()
    for o in (tmp, tmp_arm):
        o.select_set(True)
    bpy.context.view_layer.objects.active = tmp
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    tmp.vertex_groups.clear()
    deselect_all()
    tmp.select_set(True)
    tmp_arm.select_set(True)
    bpy.context.view_layer.objects.active = tmp_arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    names = {g.index: g.name for g in tmp.vertex_groups}
    for g in list(obj.vertex_groups):
        obj.vertex_groups.remove(g)
    groups = {}
    for v in tmp.data.vertices:
        for g in v.groups:
            if g.weight <= 1e-4:
                continue
            n = names[g.group]
            vg = groups.get(n) or obj.vertex_groups.get(n) or obj.vertex_groups.new(name=n)
            groups[n] = vg
            vg.add([v.index], g.weight, "REPLACE")
    arm_data = tmp_arm.data
    bpy.data.objects.remove(tmp, do_unlink=True)
    bpy.data.objects.remove(tmp_arm, do_unlink=True)
    bpy.data.meshes.remove(tmp_mesh)
    bpy.data.armatures.remove(arm_data)
    print(f"  {obj.name}: bone heat solved on a {k:g}x copy")


def _fill_unweighted(obj: bpy.types.Object, armature: bpy.types.Object) -> None:
    """Give every vertex without a weight (e.g. one that only followed a stripped Jig bone)
    to the nearest deforming core bone."""
    from mathutils.geometry import intersect_point_line
    empty = [v for v in obj.data.vertices if not any(g.weight > 1e-4 for g in v.groups)]
    if not empty:
        return
    segs = [(b.name, armature.matrix_world @ b.head_local, armature.matrix_world @ b.tail_local)
            for b in armature.data.bones if b.use_deform and not b.name.startswith("Jig_")]
    mw = obj.matrix_world
    for v in empty:
        p = mw @ v.co
        best = None
        for name, h, t in segs:
            q, f = intersect_point_line(p, h, t)
            q = h + (t - h) * min(1.0, max(0.0, f))
            d = (p - q).length
            if best is None or d < best[0]:
                best = (d, name)
        vg = obj.vertex_groups.get(best[1]) or obj.vertex_groups.new(name=best[1])
        vg.add([v.index], 1.0, "REPLACE")
    print(f"  {obj.name}: {len(empty)} unweighted vertices given to the nearest bone")


def _proximity_weights(obj: bpy.types.Object, armature: bpy.types.Object, k: int = 4) -> None:
    from mathutils.geometry import intersect_point_line
    segs = []
    for b in armature.data.bones:
        if b.use_deform and not b.name.startswith("Jig_"):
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
    import importlib
    import xq_wardrobe
    importlib.reload(xq_wardrobe)
    morph = PIECE_MORPHS[piece]
    if "dragon_scale_armor" in morph.accessories:
        armor = _build_generated_armor(piece, morph, armature, col)
        xq_wardrobe.reweight_queen_armor(armor)
        xq_wardrobe.build_outfit(piece, morph, armature, col)
        return armor
    import xq_armor                        # (reloaded by build_character, which set the body)
    return xq_armor.build_armor_outfit(piece, morph, armature, col)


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
    import importlib
    import xq_armor
    importlib.reload(xq_armor)
    xq_armor.set_body(body)                    # body-hugging garments copy the body's skinning
    armor = build_armor(piece, armature, col)
    outfits = [o for o in col.objects if o.type == "MESH" and o is not body]
    xq_armor.hide_covered_body(body, outfits)  # skin under the clothes can't poke through
    return body, armor
