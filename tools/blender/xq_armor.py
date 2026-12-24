"""Armour revamp: silver plate + black cloth outfits for every piece except the Dragon.

House style: silver plates (XQ_Armor_Silver, shaded like the Dragon's gold) with darker
steel edges, rivets and lames, over a black body suit fitted on the SAME layer as the plates
(plates rise flush out of it), black leather straps / belts / boots - no cloaks or capes. Only the General
carries gold. Armour FITS the body: lean, thin plates close to the skin; a "heavily
armoured" piece simply has more of its body covered, never bulkier plates.

    soldier   medium coverage: fitted cuirass with faulds, gorget, pauldrons, greaves,
              a helmet covering all but the face
    advisor   light: an assassin's cloak - loose hood with a peak, shoulder mantle, long
              coat tails; a slim breastplate, bracers, hidden blades
    chariot   spear-general silhouette: crested winged helmet + tassel, 3D scale mail
              with a mirror plate, round shoulder bosses, long front apron, cape
    horse     light, tanky cloak: mantle with the hood down, pauldrons riding OVER the
              cloak, a fitted cuirass, scale waist, greaves
    cannon    medium: cuirass + faulds, a fuller left pauldron, kettle hat, bandolier
    elephant  light: long black coat, 3D scale vest, straw-hat shape, quiver
    general   the Chariot's silhouette, more ornate (gold-trimmed scales, layered bosses,
              closed helm with a face mask)

LAYERS - the rule that stops clipping
-------------------------------------
Every garment is assigned a layer, a distance from the skin (LAYER below). After a part
is built it is *conformed*: each vertex is pushed out to at least its layer's distance
from the body (and, for fitted parts, pulled in to within a little of it). Its weights are
copied from the body underneath (follow_body), so the part bends exactly like the skin
and every layer keeps its order in motion. To fix a clip between two kinds of garment,
change their LAYER numbers - nothing else needs to move.
"""

from __future__ import annotations

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

import xq_wardrobe as W
from xq_wardrobe import (WardrobeBuilder, _box, _chain_weights, _cyl, _drape_cloth, _rigid, _skirt_weights,
                         _skirt_wrap, _sphere, _thicken)

SILVER = "XQ_Armor_Silver"
STEEL = "XQ_Armor_SilverDark"
CLOTH = "PH_Cloth_BlackLinen"
LEATHER = "PH_Leather_Black"
GOLD = "XQ_Armor_Gold"
STRAW = "PH_Cloth_Straw"
VELVET_BLACK = "PH_Cloth_VelvetBlack"
CRIMSON = "PH_Cloth_Crimson"

# distance of each garment layer from the skin (m), innermost first
LAYER = {
    "suit": 0.006,        # (cloth under the armour - not used: the revamp is plate only)
    "plate": 0.009,       # cuirass, vambraces, greaves, pauldron cap      (+PLATE thick)
    "scale": 0.011,       # 3D scale mail base (scales stand up to ~0.015 proud)
    "lame": 0.008,        # each further pauldron / fauld lame sits this much higher
    "detail": 0.018,      # rivets, ridges, rims on top of plates
    "over": 0.040,        # (cloth over the armour - not used)
    "overplate": 0.040,   # (plates over a cloak - not used)
}
PLATE = 0.0065            # plate thickness
SUIT_THICK = 0.003        # black inner layer: same inner surface as the plates, thinner
FIT_SLACK = 0.006         # fitted parts may stand this far beyond their layer, no further

_SOLID = {
    # the same metal / roughness as the Dragon's XQ_Armor_Gold / GoldDeep, silver instead of gold
    # (similar brightness to the gold so it doesn't wash out)
    SILVER: dict(color=(0.74, 0.76, 0.80), metal=1.0, rough=0.18),
    STEEL: dict(color=(0.30, 0.31, 0.35), metal=0.96, rough=0.24),
}
_PBR = {
    CLOTH: dict(base=(0.055, 0.055, 0.062), rough=0.86, metal=0.0, sheen=0.3,
                diff="rough_linen_Diffuse_1k.png", norm="rough_linen_nor_gl_1k.png",
                rgh="rough_linen_Rough_1k.png"),
    LEATHER: dict(base=(0.10, 0.095, 0.09), rough=0.5, metal=0.0, sheen=0.12,
                  diff="brown_leather_Diffuse_1k.png", norm="brown_leather_nor_gl_1k.png",
                  rgh="brown_leather_Rough_1k.png"),
    VELVET_BLACK: dict(base=(0.040, 0.038, 0.046), rough=0.82, metal=0.0, sheen=0.9,
                       diff="velour_velvet_Diffuse_1k.png", norm="velour_velvet_nor_gl_1k.png",
                       rgh="velour_velvet_Rough_1k.png"),
    CRIMSON: dict(base=(0.46, 0.035, 0.055), rough=0.78, metal=0.0, sheen=0.4,
                  diff="rough_linen_Diffuse_1k.png", norm="rough_linen_nor_gl_1k.png",
                  rgh="rough_linen_Rough_1k.png"),
    STRAW: dict(base=(0.86, 0.70, 0.40), rough=0.82, metal=0.0, sheen=0.25,
                diff="rough_linen_Diffuse_1k.png", norm="rough_linen_nor_gl_1k.png",
                rgh="rough_linen_Rough_1k.png"),
}


def register_materials() -> None:
    """Add the silver / steel / black-cloth / black-leather specs to xq_wardrobe. Called
    right before building: reloading xq_wardrobe (xq_body.build_armor does) resets its
    tables, which used to drop these materials from the export."""
    W._SOLID_MATS.update(_SOLID)
    W._PH_PBR_SPECS.update(_PBR)


register_materials()

HEAD_C = Vector((0.0, 0.006, 1.712))      # cranium centre of xq_body


# ── the body: weights and the layer rule ─────────────────────────────────────
_BODY = {}            # set by set_body(): a BVH of the bound body and its vertex weights


def set_body(body: bpy.types.Object) -> None:
    from mathutils.bvhtree import BVHTree
    me = body.data
    names = {g.index: g.name for g in body.vertex_groups}
    weights = [[(names[g.group], g.weight) for g in v.groups if g.weight > 1e-4] for v in me.vertices]
    verts = [v.co.copy() for v in me.vertices]
    polys = [tuple(p.vertices) for p in me.polygons]
    _BODY.clear()
    _BODY.update(bvh=BVHTree.FromPolygons(verts, polys), verts=verts, polys=polys, weights=weights,
                 vnorms=[v.normal.copy() for v in me.vertices], profile={})


def _smooth_normal(fi, loc):
    """The body's interpolated (smooth) normal at a surface point of face fi: offsets along
    it give an even, unfaceted layer."""
    acc, tot = Vector(), 0.0
    for vi in _BODY["polys"][fi]:
        w = 1.0 / max((_BODY["verts"][vi] - loc).length, 1e-5)
        acc += _BODY["vnorms"][vi] * w
        tot += w
    return (acc / tot).normalized() if tot > 0 and acc.length > 1e-8 else None


def _body_weights(co):
    hit = _BODY["bvh"].find_nearest(co)
    if hit is None or hit[2] is None:
        return None
    loc, _n, fi, _d = hit
    acc, tot = {}, 0.0
    for vi in _BODY["polys"][fi]:
        w = 1.0 / max((_BODY["verts"][vi] - loc).length, 1e-4)
        tot += w
        for name, gw in _BODY["weights"][vi]:
            acc[name] = acc.get(name, 0.0) + gw * w
    return sorted(((n, w / tot) for n, w in acc.items()), key=lambda x: -x[1])[:4] or None


def follow_body(fallback=None):
    """Weights of the nearest point on the body surface: the part bends like the skin."""
    def fn(co):
        w = _body_weights(co) if _BODY else None
        return w or (fallback(co) if fallback else [("Chest", 1.0)])
    return fn


def follow_torso():
    """Body weights limited to the torso bones (spine, chest, hips, neck, collarbones). Bands
    and plates on the trunk must not pick up a thigh near the seat or an arm near the armpit,
    or a raised leg drags them off the waist."""
    def fn(co):
        w = _body_weights(co) if _BODY else None
        if w:
            w = [(n, x) for n, x in w if n.startswith(TORSO_G)]
            t = sum(x for _n, x in w)
            if t > 1e-4:
                return [(n, x / t) for n, x in w]
        return _torso_w()(co)
    return fn


def follow_point(p, fallback=None):
    """One body point's weights for every vertex: a rigid piece riding on the body there
    (a scale, a rivet, a boss) moves with the skin under it without bending."""
    w = (_body_weights(Vector(p)) if _BODY else None) or (fallback(Vector(p)) if fallback else [("Chest", 1.0)])
    return lambda _co: w


MAX_MOVE = 0.05          # conform never moves a vertex further than this (m)


def conform(bm, off: float, slack=None):
    """THE LAYER RULE. Push every vertex out to at least `off` from the skin; with `slack`,
    also pull it in to within off + slack (fitted, never bulky). Apply to a part's
    single-sided sheet BEFORE it is thickened.

    Moves are capped at MAX_MOVE, and a vertex is only pushed when it is close to the
    skin it is measured against: across a gap (armpit, between the legs) the nearest
    skin can belong to another limb, and following it would tear the garment."""
    if not _BODY:
        return
    if "xq_skin" in bm.verts.layers.int:
        slack = None
    bvh = _BODY["bvh"]
    for v in bm.verts:
        hit = bvh.find_nearest(v.co)
        if hit is None or hit[0] is None:
            continue
        p, n = hit[0], (_smooth_normal(hit[2], hit[0]) if hit[2] is not None else None) or hit[1]
        d = (v.co - p).dot(n)
        if (v.co - p).length > off + MAX_MOVE + 0.03:
            continue                                  # measured against some other part of the body
        if -MAX_MOVE < d < off:
            v.co = v.co + n * (off - d)
        elif slack is not None and d > off + slack:
            v.co = v.co - n * min(MAX_MOVE, d - off - slack)


def safe_thicken(bm, t: float):
    """Give a sheet thickness `t` outward (along unit vertex normals) with walls on its
    open edges. Unlike bmesh solidify, which scales offsets by the corner angle and can
    shoot vertices metres away on sheets fitted into creases, every vertex moves by t."""
    if t <= 0:
        return bm
    bm.normal_update()
    faces = list(bm.faces)
    verts = list(bm.verts)
    normals = {v: (v.normal.copy() if v.normal.length > 1e-6 else Vector((0, 0, 1))) for v in verts}
    border = [e for e in bm.edges if len(e.link_faces) == 1]
    ret = bmesh.ops.duplicate(bm, geom=faces)
    vmap = ret["vert_map"]
    for v in verts:
        if v in vmap:
            vmap[v].co = v.co + normals[v] * t
    bmesh.ops.reverse_faces(bm, faces=faces)              # the original is now the inner side
    for e in border:
        a, b = e.verts
        if a not in vmap or b not in vmap:
            continue
        try:
            bm.faces.new((a, b, vmap[b], vmap[a]))
        except ValueError:
            pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def layered(bm, off: float, thickness: float, slack=None):
    conform(bm, off, slack)
    return safe_thicken(bm, thickness)


def _with_thighs(base_fn, z_top, z_bot, amount=0.6, reach=0.12, ramp=1.0):
    """Skirt parts that also ride on the thighs, so a lifted knee pushes them. `ramp` < 1
    hands the plate to the thigh sooner below the belt (tassets ride on the thigh)."""
    def fn(co):
        t = min(1.0, max(0.0, (z_top - co.z) / max(z_top - z_bot, 1e-4))) ** ramp
        side = "L" if co.x > 0 else "R"
        k = amount * t * min(1.0, abs(co.x) / reach)
        centre = amount * t * max(0.0, 1.0 - abs(co.x) / reach) * 0.5
        rest = max(0.0, 1.0 - k - 2 * centre)
        out = [(b, w * rest) for b, w in base_fn(co)]
        if k > 0:
            out.append((f"Thigh_{side}", k))
        if centre > 0:
            out += [("Thigh_L", centre), ("Thigh_R", centre)]
        return out
    return fn


def _tasset_w(z_top, left_share, thigh=1.0, hinge=0.035):
    """Weights for ONE plate hanging from the belt (a tasset). The whole plate gets the same
    split, so it moves rigidly and never shears: a thin hinge strip at the belt rides on the
    hips, the rest follows the thigh(s) - `left_share` of it the left thigh, the rest the right,
    `thigh` how much thigh (back plates keep some hips so they don't swing into the seat)."""
    def fn(co):
        t = min(1.0, max(0.0, (z_top - co.z) / hinge))
        t = t * t * (3.0 - 2.0 * t) * thigh
        out = []
        if t < 1.0:
            out.append(("Hips", 1.0 - t))
        if left_share > 0.0:
            out.append(("Thigh_L", t * left_share))
        if left_share < 1.0:
            out.append(("Thigh_R", t * (1.0 - left_share)))
        return out
    return fn


def _side_share(x, centre=0.035):
    """1 = over the left thigh, 0 = over the right, 0.5 = between them."""
    if x > centre:
        return 1.0
    if x < -centre:
        return 0.0
    return 0.5


def _arm_w(side: str):
    def fn(co):
        x = abs(co.x)
        if x < 0.16:
            return [("Chest", 1.0)]
        if x < 0.20:
            u = (x - 0.16) / 0.04
            return [(f"Clavicle_{side}", 1.0 - u), (f"UpperArm_{side}", u)]
        if x < 0.40:
            return [(f"UpperArm_{side}", 1.0)]
        if x < 0.48:
            u = (x - 0.40) / 0.08
            return [(f"UpperArm_{side}", 1.0 - u), (f"LowerArm_{side}", u)]
        if x < 0.67:
            return [(f"LowerArm_{side}", 1.0)]
        u = min(1.0, (x - 0.67) / 0.04)
        return [(f"LowerArm_{side}", 1.0 - u), (f"Hand_{side}", u)]
    return fn


def _leg_w(side: str):
    return _chain_weights(["Hips", f"Thigh_{side}", f"Thigh_{side}", f"Calf_{side}"], [0.98, 0.90, 0.58, 0.50])


def _torso_w():
    return _chain_weights(["Chest", "Spine_02", "Spine_01", "Hips"], [1.40, 1.26, 1.12, 1.00])


def _head_w():
    return _chain_weights(["Head", "Neck"], [1.63, 1.56])


# ── shapes ───────────────────────────────────────────────────────────────────
def _shell(center, radii, cut, thickness=0.010, seg=(36, 20), rot_deg=(0, 0, 0)):
    """A sphere shell (helmets, hoods, pauldron caps). cut(x, y, z) on the UNIT sphere
    says which faces to remove (front is -y). thickness 0 leaves a sheet (to conform)."""
    from mathutils import Euler
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg[0], v_segments=seg[1], radius=1.0)
    gone = [f for f in bm.faces if cut(*f.calc_center_median())]
    bmesh.ops.delete(bm, geom=gone, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for lp in f.loops:
            c = lp.vert.co
            lp[uv].uv = ((math.atan2(c.y, c.x) + math.pi) / math.pi, c.z + 1.0)
    m = (Matrix.Translation(Vector(center)) @ Euler(tuple(math.radians(a) for a in rot_deg)).to_matrix().to_4x4()
         @ Matrix.Diagonal((radii[0], radii[1], radii[2], 1.0)))
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    bm.normal_update()
    _thicken(bm, thickness)
    return bm


def _helmet_cut(face_w=0.62, face_top=0.42, face_bot=-0.75, neck=-0.62):
    def cut(x, y, z):
        if z < neck and y > -0.2:
            return True
        return y < -0.30 and face_bot < z < face_top and abs(x) < face_w
    return cut


TORSO_PROFILE = ((0.86, 0.150, 0.110), (0.98, 0.168, 0.118), (1.10, 0.150, 0.110), (1.22, 0.166, 0.120),
                 (1.34, 0.184, 0.128), (1.42, 0.186, 0.126), (1.50, 0.150, 0.108))     # z, half-width, half-depth


TORSO_G = ("Hips", "Spine_01", "Spine_02", "Chest", "Neck", "Clavicle_")


def _body_profile(z):
    """(half-width, half-depth) of the real torso at height z (cached)."""
    key = round(z, 3)
    cache = _BODY["profile"]
    if key not in cache:
        xs, ys = [], []
        for co, w in zip(_BODY["verts"], _BODY["weights"]):
            if abs(co.z - z) >= 0.012:
                continue
            if (abs(co.x) < 0.30) if z < 1.25 else sum(gw for n, gw in w if n.startswith(TORSO_G)) >= 0.5:
                xs.append(abs(co.x))
                ys.append(co.y)
        cache[key] = (max(xs), 0.5 * (max(ys) - min(ys))) if xs else None
    return cache[key]


def _profile_at(z, prof=TORSO_PROFILE):
    if _BODY and prof is TORSO_PROFILE:
        bp = _body_profile(z)
        if bp:
            return bp
    if z <= prof[0][0]:
        return prof[0][1:]
    for (za, xa, ya), (zb, xb, yb) in zip(prof, prof[1:]):
        if za <= z <= zb:
            u = (z - za) / (zb - za)
            u = u * u * (3 - 2 * u)
            return xa + (xb - xa) * u, ya + (yb - ya) * u
    return prof[-1][1:]


def _skin_sheet(groups, planes=(), box=None, relax=10, share=0.5, smooth=30, below=None):
    """A sheet copied from the body's OWN surface: the faces whose skinning is mostly on
    `groups` (bone-name prefixes) inside `box`, trimmed by clean plane cuts (`planes`: (point,
    normal) - the side the normal points to is cut away), the remaining ragged edges relaxed
    into smooth curves. Conformed to a layer it fits the body exactly - same shape, same
    anatomy - and its skinning is the body's."""
    verts, polys, weights = _BODY["verts"], _BODY["polys"], _BODY["weights"]
    bm = bmesh.new()
    vmap = {}
    for poly in polys:
        c = sum((verts[i] for i in poly), Vector()) / len(poly)
        if box is not None and not box(c):
            continue
        if below is None or c.z >= below:              # under the arms every face counts: hips +
            sh = sum(sum(w for n, w in weights[i] if n.startswith(groups)) for i in poly) / len(poly)
            if sh < share:                             # thigh roots make one full ring
                continue
        for i in poly:
            if i not in vmap:
                vmap[i] = bm.verts.new(verts[i])
        try:
            bm.faces.new([vmap[i] for i in poly])
        except ValueError:
            pass
    cuts = [(Vector(co), Vector(no).normalized()) for co, no in planes]
    for co, no in cuts:
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=co, plane_no=no,
                               clear_outer=True, dist=1e-5)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.0025)       # slivers left by the cuts
    bmesh.ops.dissolve_degenerate(bm, dist=0.0005, edges=bm.edges[:])
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    if len(bm.faces):                                  # drop stray islands (keep the biggest piece)
        bm.faces.ensure_lookup_table()
        seen, islands = set(), []
        for f in bm.faces:
            if f in seen:
                continue
            stack, isl = [f], []
            seen.add(f)
            while stack:
                g_ = stack.pop()
                isl.append(g_)
                for e in g_.edges:
                    for h in e.link_faces:
                        if h not in seen:
                            seen.add(h)
                            stack.append(h)
            islands.append(isl)
        islands.sort(key=len, reverse=True)
        small = [f for isl in islands[1:] if len(isl) < 0.15 * len(islands[0]) for f in isl]
        if small:
            bmesh.ops.delete(bm, geom=small, context="FACES")
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")

    def on_cut(v):
        return any(abs((v.co - co).dot(no)) < 2e-3 for co, no in cuts)
    for _ in range(relax):                             # ragged face edges -> smooth curves
        moved = {}
        for v in bm.verts:
            if not v.is_boundary or on_cut(v):
                continue
            nb = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
            if len(nb) == 2:
                moved[v] = v.co * 0.5 + (nb[0].co + nb[1].co) * 0.25
        for v, c in moved.items():
            v.co = c
    bvh = _BODY["bvh"]
    for v in bm.verts:                                 # edges back onto the skin
        if v.is_boundary:
            hit = bvh.find_nearest(v.co)
            if hit is not None and hit[0] is not None:
                v.co = hit[0]
    # Shrink-wrap: smooth, then push anything that sank into the body back onto the skin,
    # over and over. The sheet tightens like cling film over the high points (chest,
    # shoulder blades, seat) and bridges the hollows between them, as a real plate does,
    # instead of copying every muscle lump. The edges stay where they are.
    inner = [v for v in bm.verts if not v.is_boundary]
    for _ in range(smooth):
        new = {}
        for v in inner:
            nb = [e.other_vert(v) for e in v.link_edges]
            if nb:
                avg = sum((u.co for u in nb), Vector()) / len(nb)
                new[v] = v.co + (avg - v.co) * 0.5
        for v, c in new.items():
            hit = bvh.find_nearest(c)
            if hit is not None and hit[0] is not None and hit[2] is not None:
                n = _smooth_normal(hit[2], hit[0]) or hit[1]
                if (c - hit[0]).dot(n) < 0.0:
                    c = hit[0].copy()
            v.co = c
    bm.verts.layers.int.new("xq_skin")
    uvl = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        n = f.normal
        ax = max(range(3), key=lambda k: abs(n[k]))
        for lp in f.loops:
            co = lp.vert.co
            uv = (co.y, co.z) if ax == 0 else (co.x, co.z) if ax == 1 else (co.x, co.y)
            lp[uvl].uv = (uv[0] * 4.0, uv[1] * 4.0)
    bm.normal_update()
    return bm


def _diag_band(center, tilt_deg, width, z_lo=0.95, z_hi=1.62):
    """A strap / bandolier: the band of the torso's own surface between two parallel planes
    tilted `tilt_deg` about the body's front axis - it wraps over the shoulder and around the
    chest and back exactly on the body (no straight plank standing off it)."""
    a = math.radians(tilt_deg)
    n = Vector((math.cos(a), 0.0, -math.sin(a)))
    c = Vector(center)
    return _skin_sheet(TORSO_G, ((c + n * (width / 2), n), (c - n * (width / 2), -n)),
                       box=lambda q: z_lo < q.z < z_hi and abs(q.x) < 0.30, relax=0, smooth=10, below=1.20)


def _hang_straight(bm, spread=0.12):
    """A band hangs straight down like metal: no vertex sits further in than the band's
    widest outline at its angle (it doesn't follow the belly or the small of the back in)."""
    cx = sum((v.co.x for v in bm.verts), 0.0) / max(len(bm.verts), 1)
    cy = sum((v.co.y for v in bm.verts), 0.0) / max(len(bm.verts), 1)
    polar = [(v, math.atan2(v.co.x - cx, -(v.co.y - cy)), math.hypot(v.co.x - cx, v.co.y - cy)) for v in bm.verts]
    for v, a, r in polar:
        rmax = max(r2 for _v, a2, r2 in polar if abs(math.remainder(a2 - a, 2 * math.pi)) < spread)
        if rmax > r:
            k = rmax / max(r, 1e-6)
            v.co.x = cx + (v.co.x - cx) * k
            v.co.y = cy + (v.co.y - cy) * k
    return bm


def _z_cuts(z0, z1):
    return (((0, 0, z1), (0, 0, 1)), ((0, 0, z0), (0, 0, -1)))


def _torso_sheet(z0, z1, g=1.0, seg=40, rings=14, pad=0.03):
    """A single-sided tube around the torso (to be conformed to a layer): the body's own
    torso surface between z0 and z1 when the body is known."""
    if _BODY:
        cuts = _z_cuts(z0, z1)
        if z1 > 1.34:                                   # a clean, sloped armhole on each side
            cuts += tuple(((sg * 0.172, 0, 1.40), (sg, 0, 0.45)) for sg in (1.0, -1.0))
        return _skin_sheet(TORSO_G, cuts, box=lambda c: z0 - 0.04 < c.z < z1 + 0.04 and abs(c.x) < 0.30,
                           below=1.20)
    bm = _cyl(1.0, 1.0, z1 - z0, seg=seg, loc=(0, 0, 0.5 * (z0 + z1)), cap=False, uv_scale=(3.0, 2.0))
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1e-6],
                              cuts=rings - 1, use_grid_fill=False)
    for v in bm.verts:
        hx, hy = _profile_at(v.co.z)
        v.co.x *= (hx + pad) * g
        v.co.y = v.co.y * (hy + pad) * g + 0.004
    return bm


def _band_sheet(z, h, g=1.0, pad=0.03, seg=40):
    if _BODY:
        return _hang_straight(_skin_sheet(TORSO_G, _z_cuts(z - h / 2, z + h / 2),
                                          box=lambda c: abs(c.z - z) < h / 2 + 0.04 and abs(c.x) < 0.30,
                                          relax=0, smooth=12, below=1.20))
    hx, hy = _profile_at(z)
    bm = _cyl(1.0, 1.0, h, seg=seg, loc=(0, 0, z), cap=False, uv_scale=(4.0, 0.8))
    for v in bm.verts:
        v.co.x *= (hx + pad) * g
        v.co.y = v.co.y * (hy + pad) * g + 0.004
    return bm


def _front_only(bm, y_max=0.02):
    """Keep the front (y < y_max) with one clean cut."""
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, y_max, 0),
                           plane_no=(0, 1, 0), clear_outer=True, dist=1e-5)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    return bm


def _arm_sheet(side, x0, x1, r0, r1, seg=20, z=1.44, rings=6):
    sgn = 1.0 if side == "L" else -1.0
    if _BODY:
        return _skin_sheet((f"UpperArm_{side}", f"LowerArm_{side}", f"Hand_{side}"),
                           (((sgn * x1, 0, 0), (sgn, 0, 0)), ((sgn * x0, 0, 0), (-sgn, 0, 0))),
                           box=lambda c: sgn * c.x > 0 and x0 - 0.04 < abs(c.x) < x1 + 0.04 and c.z > 1.2,
                           smooth=5)
    bm = _cyl(r0, r1, abs(x1 - x0), seg=seg, loc=(sgn * 0.5 * (x0 + x1), 0.0, z),
              rot_deg=(0, sgn * 90, 0), cap=False, uv_scale=(2.0, 1.5))
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) > 1e-6],
                              cuts=rings, use_grid_fill=False)
    return bm


def _leg_sheet(side, z0, z1, r0, r1, seg=20, x=0.10, y=0.0, rings=8):
    sgn = 1.0 if side == "L" else -1.0
    if _BODY:
        cuts = (((0, 0, z1), (0, 0, 1)),) + ((((0, 0, z0), (0, 0, -1)),) if z0 > 0.0 else ())
        return _skin_sheet((f"Thigh_{side}", f"Calf_{side}", f"Foot_{side}", f"Toes_{side}"), cuts,
                           box=lambda c: sgn * c.x > 0 and z0 - 0.04 < c.z < z1 + 0.04, smooth=5)
    bm = _cyl(r0, r1, z1 - z0, seg=seg, loc=(sgn * x, y, 0.5 * (z0 + z1)), cap=False, uv_scale=(2.0, 2.0))
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1e-6],
                              cuts=rings, use_grid_fill=False)
    return bm


def _surface_frame(p):
    """(point on skin, outward normal, up-tangent, side-tangent) nearest to p."""
    p = Vector(p)
    if _BODY:
        hit = _BODY["bvh"].find_nearest(p)
        if hit is not None and hit[0] is not None:
            loc, n = hit[0], hit[1].normalized()
        else:
            loc, n = p, Vector((p.x, p.y, 0)).normalized()
    else:
        loc, n = p, Vector((p.x, p.y - 0.004, 0)).normalized()
    up = Vector((0, 0, 1)) - n * n.z
    up = up.normalized() if up.length > 1e-4 else Vector((0, 1, 0))
    side = up.cross(n).normalized()
    return loc, n, up, side


def _scale_mesh(w, h, t=0.005, tilt=11.0):
    """One 3D armour scale in a local frame (x = across, y = up the body, z = out):
    a domed teardrop with a centre ridge, its tip pointing down and lifted off the skin."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=7, radius=1.0)
    for v in bm.verts:
        x, y, z = v.co
        if z < 0:
            z *= 0.25                                    # flat underside
        if y < 0:
            x *= 1.0 + 0.55 * y                          # taper to a point at the bottom
        z += 0.35 * max(0.0, 1.0 - abs(x) * 2.2) * max(0.0, z)    # raised centre ridge
        v.co = Vector((x * w / 2, y * h / 2 - h * 0.18, z * t))
    tilt_m = Matrix.Rotation(math.radians(-tilt), 4, "X")     # tip out, away from the skin
    bmesh.ops.transform(bm, matrix=tilt_m, verts=bm.verts)
    return bm


def _rivet(p, r=0.0055):
    return _sphere(r, r, r * 0.7, loc=tuple(p), u=8, v=5)


def _on_surface(p, off):
    loc, n, _u, _s = _surface_frame(p)
    return loc + n * off


# ── garments ─────────────────────────────────────────────────────────────────
def black_suit(wb, sleeve_end=0.67, pants_bot=0.36, tunic_bot=0.86):
    """The black inner layer: a body suit (torso, arms to the wrist, legs to the boot tops,
    collar) fitted ON THE PLATE LAYER. It shares the plates' inner surface and is only
    SUIT_THICK thick, so every plate rises flush out of it - one continuous armoured skin
    that fits the body, like the Dragon's scale suit."""
    g = wb.morph.girth * wb.morph.torso
    lg = wb.morph.girth * wb.morph.limbs
    off = LAYER["plate"]
    wb.add_bmesh(layered(_torso_sheet(tunic_bot, 1.50, g), off, SUIT_THICK, FIT_SLACK * 0.5), CLOTH,
                 follow_torso())
    collar = _cyl(0.066 * g, 0.060 * g, 0.07, seg=28, loc=(0, 0.006, 1.535), cap=False)
    wb.add_bmesh(layered(collar, off, SUIT_THICK, FIT_SLACK * 0.5), CLOTH, follow_body(_rigid("Chest")))
    for side in ("L", "R"):
        s_ = _arm_sheet(side, 0.14, sleeve_end, 0.075 * lg, 0.042 * lg, rings=12)
        wb.add_bmesh(layered(s_, off, SUIT_THICK, FIT_SLACK * 0.5), CLOTH, follow_body(_arm_w(side)))
        p_ = _leg_sheet(side, pants_bot, 0.97, 0.056 * lg, 0.108 * lg, y=-0.002, rings=14)
        wb.add_bmesh(layered(p_, off, SUIT_THICK, FIT_SLACK * 0.5), CLOTH, follow_body(_leg_w(side)))


def cape(wb, mat=CLOTH, length=1.0, width_top=0.34, width_bot=0.70, clasp=SILVER, folds=5):
    z_end = 1.44 - 0.96 * length
    chains = ["Chest", "Jig_Cape_01", "Jig_Cape_02", "Jig_Cape_03"]
    zs = [1.44, 1.44 - 0.32 * length, 1.44 - 0.65 * length, z_end]
    bm = _drape_cloth(Vector((0.0, 0.17, 1.47)), Vector((0.0, 0.26 + 0.08 * length, z_end)),
                      width_top, width_bot, curve_y=0.14 * length, folds=folds, fold_amp=0.022,
                      arch_y=-0.04, rows=12, cols=12, thickness=0.0, uv_scale=(2.5, 3.0))
    wb.add_bmesh(layered(bm, LAYER["over"], 0.012), mat, _chain_weights(chains, zs))
    for sgn in (1.0, -1.0):
        p = _on_surface((sgn * 0.15, 0.07, 1.48), LAYER["over"] + 0.012)
        c = _cyl(0.028, 0.028, 0.016, seg=16, loc=tuple(p), rot_deg=(20, sgn * 15, 0))
        wb.add_bmesh(c, clasp, follow_point(p))


def mantle(wb, mat=CLOTH, z0=1.30, flare=1.0, hood_down=False):
    """A short shoulder cape over the armour (the OVER layer): it lies on the shoulders,
    bends with the arms (body weights) and never sinks into the plates beneath."""
    g = wb.morph.girth * wb.morph.torso
    m = _cyl(1.0, 1.0, 1.53 - z0, seg=44, loc=(0, 0, 0.5 * (z0 + 1.53)), cap=False)
    bmesh.ops.subdivide_edges(m, edges=[e for e in m.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1e-6],
                              cuts=8, use_grid_fill=False)
    for v in m.verts:
        u = (1.53 - v.co.z) / (1.53 - z0)
        hx, hy = _profile_at(min(1.47, v.co.z))
        k_s = math.sin(min(1.0, u * 1.4) * math.pi / 2)
        rx = 0.09 + ((hx + 0.06) * flare - 0.09) * k_s
        ry = 0.085 + ((hy + 0.06) * flare - 0.085) * k_s
        ang = math.atan2(v.co.x, -v.co.y)
        k = 1.0 + 0.03 * u * math.sin(ang * 9)
        v.co.x *= rx * g * k
        v.co.y = v.co.y * ry * g * k + 0.006
    wb.add_bmesh(layered(m, LAYER["over"], 0.010), mat, follow_body(_rigid("Chest")))
    if hood_down:
        h = _shell((0, 0.14 * g, 1.47), (0.11 * g, 0.06, 0.08), lambda x, y, z: y < -0.3, 0.0, rot_deg=(-25, 0, 0))
        wb.add_bmesh(layered(h, LAYER["over"] + 0.01, 0.010), mat, _chain_weights(["Chest", "Jig_Cape_01"], [1.50, 1.38]))


def hood(wb, mat=CLOTH, peak=0.05, deep=1.0):
    """An assassin's hood: a roomy cowl around the head, its face opening cut by one clean,
    tilted plane (the top overhangs the brow), pinched into a peak, gathered behind the neck,
    with a soft rolled hem and a cowl that drapes over the shoulders."""
    c = HEAD_C + Vector((0, 0.028, 0.020))
    r = (0.126 * deep, 0.142 * deep, 0.134 * deep)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=32, radius=1.0)
    bmesh.ops.transform(bm, matrix=Matrix.Translation(c) @ Matrix.Diagonal((r[0], r[1], r[2], 1.0)), verts=bm.verts)
    # face opening: one plane, tilted so the hood's top reaches further forward than its chin
    n_face = Vector((0.0, -1.0, -0.42)).normalized()
    p_face = c + Vector((0.0, -r[1] * 0.30, 0.0))
    res = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=p_face,
                                 plane_no=n_face, clear_outer=True)
    # bottom: open below the jaw at the back
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                           plane_co=c + Vector((0, 0, -r[2] * 0.78)), plane_no=Vector((0, 0, -1)), clear_outer=True)
    for v in bm.verts:
        up = (v.co.z - c.z) / r[2]
        fwd = (c.y - v.co.y) / r[1]
        if up > 0.25 and fwd > -0.1:                 # the peak over the brow, pinched to a point
            t = (up - 0.25) / 0.75 * min(1.0, fwd + 0.1)
            pinch = max(0.0, 1.0 - abs(v.co.x) / 0.06)
            v.co.y -= peak * t * (0.5 + 0.9 * pinch)
            v.co.z -= 0.018 * t
        if fwd < -0.4 and up < 0.1:                  # loose fabric gathered behind the neck
            v.co.y += 0.012 * (-(fwd + 0.4))
    uvl = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for lp in f.loops:
            co = lp.vert.co
            lp[uvl].uv = ((math.atan2(co.x, co.y - c.y) + math.pi) * 0.8, co.z * 3.0)
    bm.normal_update()
    safe_thicken(bm, 0.010)
    wb.add_bmesh(bm, mat, _head_w())
    # rolled hem around the opening: a soft tube on the cut plane
    hem = _cyl(1.0, 1.0, 0.012, seg=48, cap=False)
    edge = []
    for v in hem.verts:
        ang = math.atan2(v.co.y, v.co.x)
        edge.append(ang)
    for v in hem.verts:
        ang = math.atan2(v.co.y, v.co.x)
        # ellipse where the face plane cuts the hood ellipsoid (approximation)
        ex, ez = r[0] * 0.92, r[2] * 0.86
        local = Vector((math.cos(ang) * ex, 0.0, math.sin(ang) * ez + v.co.z * 0.6))
        tilt = Matrix.Rotation(math.atan2(0.42, 1.0), 4, "X")
        v.co = p_face + (tilt @ local)
    safe_thicken(hem, 0.006)
    wb.add_bmesh(hem, mat, _head_w())
    shoulder_cowl(wb, mat)


def shoulder_cowl(wb, mat=CLOTH):
    """The short black cape over the shoulders (wide at the bottom, narrow at the neck)."""
    if _BODY:
        # the shoulder cape is the body's own neck / shoulder / upper-arm surface, cut level
        # under the shoulders: it lies on them and bends with the arms
        cowl = _skin_sheet(TORSO_G + ("UpperArm_",), (((0, 0, 1.565), (0, 0, 1)), ((0, 0, 1.355), (0, 0, -1)),
                                                      ((0.265, 0, 0), (1, 0, 0)), ((-0.265, 0, 0), (-1, 0, 0))),
                           box=lambda q: 1.31 < q.z < 1.61 and abs(q.x) < 0.31, smooth=20)
        wb.add_bmesh(layered(cowl, LAYER["detail"] + 0.010, 0.008), mat, follow_body(_rigid("Chest")))
        return
    cowl = _cyl(0.205, 0.110, 0.12, seg=40, loc=(0, 0.020, 1.52), cap=False)
    for v in cowl.verts:
        k = 1.0 + 0.04 * math.sin(math.atan2(v.co.x, -v.co.y) * 7)
        v.co.x *= k
        v.co.y = 0.020 + (v.co.y - 0.020) * k
    wb.add_bmesh(layered(cowl, LAYER["detail"] + 0.012, 0.010), mat,
                 follow_body(_chain_weights(["Neck", "Chest"], [1.60, 1.50])))


def cloth_skirt(wb, z_top=0.99, z_bot=0.55, flare=1.30, gap_front=0.30, mat=CLOTH, under_plates=False):
    if under_plates:
        flare = min(flare, 1.08)
    g = wb.morph.girth * wb.morph.torso
    sk = _skirt_wrap(0.19 * g, 0.145 * g, z_top, z_bot, flare=flare, gap_front=gap_front,
                     thickness=0.0, uv_scale=(3.0, 2.0))
    wb.add_bmesh(layered(sk, LAYER["suit"] + 0.006, 0.010), mat,
                 _with_thighs(_skirt_weights(z_top, z_bot), z_top, z_bot, amount=0.55))


# ── helmets ─────────────────────────────────────────────────────────────────
def closed_helm(wb, mat=SILVER, trim=STEEL, gold=None):
    """Covers the whole head; a face mask with eye slits, brow and cheek ridges."""
    c = HEAD_C + Vector((0, 0.002, 0.010))
    r = (0.102, 0.114, 0.110)
    wb.add_bmesh(_shell(c, r, lambda x, y, z: z < -0.80 and y > -0.3, 0.007), mat, _head_w())

    def mask_cut(x, y, z):
        if y > -0.15 or z > 0.40 or z < -0.85:
            return True
        return 0.06 < z < 0.20 and 0.12 < abs(x) < 0.56
    wb.add_bmesh(_shell(c + Vector((0, -0.006, -0.004)), (r[0] * 1.06, r[1] * 1.06, r[2] * 1.04), mask_cut, 0.009),
                 trim, _head_w())
    ridge = _box(0.012, 0.020, 0.09, loc=(0, c.y - r[1] * 1.06 - 0.004, c.z - 0.03), rot_deg=(-12, 0, 0), bevel=0.005)
    wb.add_bmesh(ridge, gold or mat, _head_w(), flat=True)
    for sgn in (1, -1):
        b = _box(0.062, 0.018, 0.012, loc=(sgn * 0.040, c.y - r[1] * 0.98, c.z + 0.030),
                 rot_deg=(0, sgn * -10, sgn * -18), bevel=0.004)
        wb.add_bmesh(b, gold or mat, _head_w(), flat=True)
        for k in range(3):                              # breaths in the cheek
            s = _box(0.022, 0.012, 0.004, loc=(sgn * 0.045, c.y - r[1] * 0.92, c.z - 0.045 - 0.014 * k),
                     rot_deg=(0, 0, sgn * -25), bevel=0.0015)
            wb.add_bmesh(s, STEEL, _head_w(), flat=True)
    for i in range(2):
        ng = _shell(c + Vector((0, 0.010, -0.08 - 0.03 * i)), (r[0] * (1.10 + 0.05 * i), r[1] * (1.06 + 0.05 * i), 0.07),
                    lambda x, y, z: z > 0.4, thickness=0.009)
        wb.add_bmesh(ng, trim if i else mat, _chain_weights(["Head", "Neck"], [1.66, 1.58]))
    return c, r


def _torus(R, r, center, seg=64, ring=10):
    """A tube ring (rolled rims): major radius R in the xy plane around `center`."""
    bm = bmesh.new()
    rows = []
    for i in range(seg):
        a = 2 * math.pi * i / seg
        row = []
        for j in range(ring):
            b = 2 * math.pi * j / ring
            rr = R + r * math.cos(b)
            row.append(bm.verts.new((center[0] + rr * math.cos(a), center[1] + rr * math.sin(a),
                                     center[2] + r * math.sin(b))))
        rows.append(row)
    for i in range(seg):
        for j in range(ring):
            a, b = rows[i][j], rows[(i + 1) % seg][j]
            c, d = rows[(i + 1) % seg][(j + 1) % ring], rows[i][(j + 1) % ring]
            bm.faces.new((a, b, c, d))
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for lp in f.loops:
            co = lp.vert.co
            lp[uv].uv = (math.atan2(co.y - center[1], co.x - center[0]) * 2.0, co.z * 8.0)
    bm.normal_update()
    return bm


def conical_straw_hat(wb, c, radius=0.255, apex=0.150, base=-0.012, sag=0.80):
    """A conical (douli) straw hat: a woven straw cone, slightly hollowed so it reads as
    plaited straw rather than a metal cone, on a leather head ring. The metal still shows:
    a rolled silver rim, a silver crown cap with a finial, and a silver band round the cone."""
    def z_at(r):                                   # cone profile: apex at r = 0, a slight hollow
        u = min(1.0, r / radius)
        return c.z + apex - (apex - base) * (u ** sag)
    seg, rings = 72, 16
    bm = bmesh.new()
    tip = bm.verts.new((c.x, c.y, z_at(0.0)))
    grid = []
    for i in range(1, rings + 1):
        r = radius * i / rings
        row = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            weave = 0.0011 * math.sin(a * 36 + i * 1.7) * (i / rings)       # plaited ridges
            row.append(bm.verts.new((c.x + r * math.cos(a), c.y + r * math.sin(a), z_at(r) + weave)))
        grid.append(row)
    for j in range(seg):
        bm.faces.new((tip, grid[0][j], grid[0][(j + 1) % seg]))
    for i in range(rings - 1):
        for j in range(seg):
            bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][(j + 1) % seg], grid[i][(j + 1) % seg]))
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for lp in f.loops:
            co = lp.vert.co
            lp[uv].uv = ((co.x - c.x) * 9.0, (co.y - c.y) * 9.0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:                                 # outward = up
        if f.normal.z < 0:
            f.normal_flip()
    bm.normal_update()
    safe_thicken(bm, 0.006)
    wb.add_bmesh(bm, STRAW, _head_w())
    # woven straw rings (raised plaits) between the metal
    for rr in (0.090, 0.145, 0.200):
        wb.add_bmesh(_torus(rr, 0.0034, (c.x, c.y, z_at(rr) + 0.0068), seg=72, ring=8), STRAW, _head_w())
    # silver: the rolled rim, a band round the cone, the crown cap and finial
    wb.add_bmesh(_torus(radius, 0.0065, (c.x, c.y, z_at(radius) + 0.001), seg=96, ring=12), SILVER, _head_w())
    wb.add_bmesh(_torus(0.118, 0.0055, (c.x, c.y, z_at(0.118) + 0.0065), seg=72, ring=10), SILVER, _head_w())
    cap_r = 0.045
    cap = _cyl(cap_r, 0.006, (apex - base) * (cap_r / radius) ** sag + 0.008, seg=48,
               loc=(c.x, c.y, z_at(cap_r / 2) + 0.006))
    wb.add_bmesh(cap, SILVER, _head_w())
    wb.add_bmesh(_sphere(0.012, 0.012, 0.012, loc=(c.x, c.y, c.z + apex + 0.016), u=16, v=10), SILVER, _head_w())
    wb.add_bmesh(_cyl(0.004, 0.004, 0.020, seg=10, loc=(c.x, c.y, c.z + apex + 0.004)), STEEL, _head_w())
    # the leather head ring the cone rests on
    ring = _cyl(0.104, 0.100, max(0.02, z_at(0.122) - (c.z + 0.02)), seg=48,
                loc=(c.x, c.y, 0.5 * (z_at(0.122) + c.z + 0.02)), cap=False)
    for v in ring.verts:
        v.co.y = c.y + (v.co.y - c.y) * 1.10
    safe_thicken(ring, 0.005)
    wb.add_bmesh(ring, LEATHER, _head_w())


def face_mask(wb, mat=SILVER, trim=STEEL):
    """A face plate: a silver mask moulded to the face (it is the face's own shape, lifted
    clear of it), with almond eye slits, a brow line, a nose ridge, cheek rivets and a
    leather strap round the back of the head."""
    c = HEAD_C + Vector((0.0, 0.0, -0.026))      # reaches down under the chin
    r = (0.098, 0.110, 0.126)

    m = _shell(c, r, lambda x, y, z: 0.20 < z < 0.33 and 0.13 < abs(x) < 0.50 and y < 0,   # eye slits
               thickness=0.0, seg=(96, 64))
    for co, no in (((0, c.y - r[1] * 0.24, 0), (0, 1, 0)),                    # the front of the face only,
                   ((0, 0, c.z + r[2] * 0.57), (0, 0.35, 1)),                 # clean edges: brow line,
                   ((0, 0, c.z - r[2] * 0.97), (0, 0.25, -1))):               # under the chin
        bmesh.ops.bisect_plane(m, geom=m.verts[:] + m.edges[:] + m.faces[:], plane_co=co,
                               plane_no=Vector(no).normalized(), clear_outer=True)
    bmesh.ops.delete(m, geom=[v for v in m.verts if not v.link_faces], context="VERTS")
    wb.add_bmesh(layered(m, 0.006, 0.0055, 0.006), mat, _head_w())
    # brow line over the eyes and a ridge down the nose
    brow = _shell(c, (r[0] * 1.06, r[1] * 1.06, r[2] * 1.06),
                  lambda x, y, z: y > -0.35 or not (0.35 < z < 0.40) or abs(x) > 0.62, thickness=0.0, seg=(72, 48))
    wb.add_bmesh(layered(brow, 0.0115, 0.003), trim, _head_w())
    ridge = _shell(c, (r[0] * 1.06, r[1] * 1.06, r[2] * 1.06),
                   lambda x, y, z: y > -0.3 or abs(x) > 0.05 or not (-0.38 < z < 0.35), thickness=0.0, seg=(96, 48))
    wb.add_bmesh(layered(ridge, 0.0115, 0.003), trim, _head_w())
    for sgn in (1, -1):                               # rivets at the temples and cheeks
        for zz in (0.034, -0.046):
            p = _on_surface((sgn * 0.085, c.y - 0.05, c.z + zz), 0.014)
            wb.add_bmesh(_rivet(p, 0.0055), trim, _head_w())
    strap = _shell(c, (r[0] * 1.03, r[1] * 1.03, r[2] * 1.03),
                   lambda x, y, z: y < -0.30 or not (0.075 < z < 0.20), thickness=0.0, seg=(72, 48))
    wb.add_bmesh(layered(strap, 0.005, 0.004), LEATHER, _head_w())


def _along(bm, p0, p1):
    """Move a mesh built along +z from the origin so it runs from p0 to p1."""
    d = (Vector(p1) - Vector(p0))
    q = d.normalized().to_track_quat("Z", "Y")
    bmesh.ops.transform(bm, matrix=Matrix.Translation(Vector(p0)) @ q.to_matrix().to_4x4(), verts=bm.verts)
    return bm


def _flat_plate(points, origin, right, up, thickness=0.006):
    """A flat cut-out plate (crests, horns, flaps): a 2D outline (u, v) placed on the plane
    origin + u * right + v * up and given thickness along right x up."""
    bm = bmesh.new()
    o, R, U = Vector(origin), Vector(right).normalized(), Vector(up).normalized()
    vs = [bm.verts.new(o + R * u + U * v) for u, v in points]
    f = bm.faces.new(vs)
    bmesh.ops.triangulate(bm, faces=[f], quad_method="BEAUTY", ngon_method="BEAUTY")
    uv = bm.loops.layers.uv.new("UVMap")
    for fc in bm.faces:
        for lp in fc.loops:
            rel = lp.vert.co - o
            lp[uv].uv = (rel.dot(R) * 8.0, rel.dot(U) * 8.0)
    n = R.cross(U)
    for fc in bm.faces:
        if fc.normal.dot(n) < 0:
            fc.normal_flip()
    bm.normal_update()
    safe_thicken(bm, thickness)
    return bm


def _face_sheet(c, r, cut, planes, seg=(96, 64)):
    """A sheet over the face: an ellipsoid with `cut` holes (unit coords), trimmed by clean
    planes; conformed by the caller so it is moulded to the face."""
    m = _shell(c, r, cut, thickness=0.0, seg=seg)
    for co, no in planes:
        bmesh.ops.bisect_plane(m, geom=m.verts[:] + m.edges[:] + m.faces[:], plane_co=co,
                               plane_no=Vector(no).normalized(), clear_outer=True)
    bmesh.ops.delete(m, geom=[v for v in m.verts if not v.link_faces], context="VERTS")
    return m


def _throat_guard(wb, mat=STEEL, lace=SILVER, rows=4, z_top=1.578, yc=0.004, trim=None):
    """The yodare-kake under a samurai mask: laced lames hanging from the chin, each wider
    than the one above, over the throat and the top of the chest."""
    w = _chain_weights(["Head", "Neck"], [1.66, 1.58])
    for i in range(rows):
        zt = z_top - 0.024 * i
        r0 = 0.074 + 0.013 * i
        ring = _cyl(r0 + 0.016, r0, 0.028, seg=56, loc=(0.0, yc, zt - 0.014), cap=False)
        bmesh.ops.delete(ring, geom=[f for f in ring.faces
                                     if abs(math.atan2(f.calc_center_median().x, -(f.calc_center_median().y - yc)))
                                     > math.radians(88)], context="FACES")
        bmesh.ops.delete(ring, geom=[v for v in ring.verts if not v.link_faces], context="VERTS")
        _thicken(ring, 0.005)
        wb.add_bmesh(ring, mat, w)
        if trim:                                        # a bright hem on the lowest lame
            if i == rows - 1:
                hem = _cyl(r0 + 0.018, r0 + 0.017, 0.006, seg=56, loc=(0.0, yc, zt - 0.027), cap=False)
                bmesh.ops.delete(hem, geom=[f for f in hem.faces
                                            if abs(math.atan2(f.calc_center_median().x, -(f.calc_center_median().y - yc)))
                                            > math.radians(88)], context="FACES")
                _thicken(hem, 0.005)
                wb.add_bmesh(hem, trim, w)
        for k in range(9):                              # lacing knots in a row on each lame
            a = math.radians(-72 + 18 * k)
            rr = r0 + 0.010
            p = (math.sin(a) * rr, yc - math.cos(a) * rr - 0.004, zt - 0.015)
            wb.add_bmesh(_sphere(0.0042, 0.0042, 0.0042, loc=p, u=8, v=5), lace, w)


def ninja_hood(wb, mat=CLOTH, plate=STEEL, trim=SILVER, wrap_only=False):
    """A ninja's hood (zukin): black cloth wrapped over the whole head, face and neck, the
    body's own head surface lifted clear of it, so it shows the nose and chin through the
    cloth. Only a narrow strip is left open for the eyes. A dark-steel brow plate sits above
    the strip and a knot with two trailing tails ties it off at the back of the head."""
    c = HEAD_C + Vector((0.0, 0.0, -0.026))
    r = (0.098, 0.110, 0.126)
    eye_lo, eye_hi = c.z + r[2] * 0.15, c.z + r[2] * 0.375

    def keep(q):
        if q.z < 1.43:
            return False
        return not (q.y < HEAD_C.y - 0.035 and eye_lo < q.z < eye_hi)   # the eye strip
    if _BODY:
        h = _skin_sheet(("Head", "Jaw", "Neck"), (((0, 0, 1.465), (0, 0, -1)),), box=keep, smooth=14, relax=12)
    else:
        h = _shell(c, (r[0] * 1.08, r[1] * 1.08, r[2] * 1.2),
                   lambda x, y, z: z < -0.95 or (y < -0.3 and 0.15 < z < 0.375), thickness=0.0, seg=(64, 40))
    wb.add_bmesh(layered(h, 0.007, 0.005, 0.006), mat, follow_body(_head_w()))
    if wrap_only:                                        # just the wrap, worn under a hood
        return
    # brow plate (hachigane) over the forehead, with a rivet at each end
    bp = _shell(c, (r[0] * 1.08, r[1] * 1.08, r[2] * 1.08),
                lambda x, y, z: y > -0.25 or abs(x) > 0.62 or not (0.43 < z < 0.62), thickness=0.0, seg=(96, 64))
    wb.add_bmesh(layered(bp, 0.0135, 0.004), plate, _head_w())
    for sgn in (1, -1):
        p = _on_surface((sgn * 0.060, c.y - 0.08, c.z + r[2] * 0.53), 0.019)
        wb.add_bmesh(_rivet(p, 0.0055), trim, _head_w())
    # the knot at the back of the head and its two tails
    k = _on_surface((0.0, c.y + 0.11, c.z + 0.025), 0.016)
    wb.add_bmesh(_sphere(0.022, 0.016, 0.018, loc=tuple(k), u=14, v=10), mat, _head_w())
    for sgn, ang in ((1, 8), (-1, -12)):
        t = _box(0.026, 0.007, 0.15, loc=(k.x + sgn * 0.012, k.y + 0.010, k.z - 0.072), rot_deg=(4, ang, 0),
                 bevel=0.003)
        wb.add_bmesh(t, mat, _chain_weights(["Head", "Neck"], [1.72, 1.60]))


def menpo(wb, mat=SILVER, trim=STEEL):
    """A samurai half-mask (menpo): moulded over the nose, cheeks, mouth and chin, its top
    edge under the eyes rising along the cheekbones; a raised nose, a mouth slot, a
    moustache, cheek tabs flaring out at the top corners and laced throat plates below."""
    c = HEAD_C + Vector((0.0, 0.0, -0.026))
    r = (0.098, 0.110, 0.126)
    m = _face_sheet(c, r, lambda x, y, z: -0.50 < z < -0.38 and abs(x) < 0.30 and y < 0,      # mouth slot
                    (((0, c.y - 0.045, 0), (0, 1, 0)),                                         # to the jaw sides
                     ((0, c.y - r[1], c.z + r[2] * 0.06), (0, -0.5, 1)),                      # under the eyes
                     ((0, 0, c.z - r[2] * 0.97), (0, 0.25, -1))))                             # under the chin
    wb.add_bmesh(layered(m, 0.006, 0.006, 0.006), mat, _head_w())
    # the nose: a raised, pointed plate over the mask's nose
    tip = _on_surface((0.0, -0.22, 1.672), 0.016)
    top = _on_surface((0.0, -0.22, 1.700), 0.012)
    nose = _flat_plate(((-0.016, 0.0), (0.016, 0.0), (0.006, 0.030), (0.0, 0.034), (-0.006, 0.030)),
                       tip - Vector((0, 0, 0.004)), (1, 0, 0), (top - tip).normalized(), 0.010)
    wb.add_bmesh(nose, mat, _head_w())
    # moustache over the mouth slot (dark), curling up at the ends
    for sgn in (1, -1):
        pts = []
        for k in range(7):
            t = k / 6
            pts.append((sgn * (0.004 + 0.040 * t), 0.006 * math.sin(t * math.pi) + 0.010 * t * t))
        for k in range(6, -1, -1):
            t = k / 6
            pts.append((sgn * (0.004 + 0.040 * t), 0.006 * math.sin(t * math.pi) + 0.010 * t * t - 0.008 + 0.004 * t))
        if sgn < 0:
            pts.reverse()
        o = _on_surface((0.0, -0.22, 1.642), 0.012)
        wb.add_bmesh(_flat_plate(pts, o, (1, 0, 0), (0, -0.25, 1), 0.006), LEATHER, _head_w())
    # cheek tabs flaring out at the top corners
    for sgn in (1, -1):
        o = _on_surface((sgn * 0.090, c.y - 0.040, 1.700), 0.010)
        side = Vector((sgn * 0.82, -0.57, 0.0))
        tab = _flat_plate(((0.0, -0.012), (0.036, -0.016), (0.040, 0.016), (0.0, 0.014)), o, side, (0, 0, 1), 0.005)
        wb.add_bmesh(tab, trim, _head_w())
        wb.add_bmesh(_rivet(o + side * 0.020 + Vector((0, -0.006, 0)), 0.0045), mat, _head_w())
    # the strap round the back of the head that ties it on
    strap = _shell(c, (r[0] * 1.03, r[1] * 1.03, r[2] * 1.03),
                   lambda x, y, z: y < -0.10 or not (0.0 < z < 0.10), thickness=0.0, seg=(72, 48))
    wb.add_bmesh(layered(strap, 0.005, 0.004), LEATHER, _head_w())
    _throat_guard(wb, trim, mat)


def oni_mask(wb, mat=STEEL, gold=GOLD):
    """The General's demon mask (oni menpo): a full dark-steel face with slanted, furious eye
    slits under gold frowning brows, a hooked nose, gold cheek creases, a snarling mouth set
    with gold fangs, and gold-laced throat plates."""
    c = HEAD_C + Vector((0.0, 0.0, -0.026))
    r = (0.098, 0.110, 0.126)

    def cut(x, y, z):
        if y > 0:
            return False
        ax = abs(x)
        if 0.13 < ax < 0.55 and 0.05 + 0.26 * (ax - 0.13) < z < 0.05 + 0.26 * (ax - 0.13) + 0.13 * math.sin(math.pi * (ax - 0.13) / 0.42) ** 0.5:
            return True                                  # slanted eye slits
        return -0.50 < z < -0.36 and ax < 0.40           # the snarl
    m = _face_sheet(c, r, cut, (((0, c.y - r[1] * 0.20, 0), (0, 1, 0)),
                                ((0, 0, c.z + r[2] * 0.60), (0, 0.35, 1)),
                                ((0, 0, c.z - r[2] * 0.97), (0, 0.25, -1))))
    wb.add_bmesh(layered(m, 0.006, 0.006, 0.006), mat, _head_w())
    # gold frowning brows: a V over the eyes, the inner ends low
    for sgn in (1, -1):
        o = _on_surface((sgn * 0.010, -0.22, 1.7085), 0.013)
        dirv = Vector((sgn * 0.93, 0.26, 0.24)).normalized()
        brow = _flat_plate(((0.0, -0.004), (0.062, 0.000), (0.066, 0.010), (0.0, 0.010)), o, dirv,
                           Vector((0, -0.3, 1)), 0.008)
        wb.add_bmesh(brow, gold, _head_w())
    # a hooked nose
    tip = _on_surface((0.0, -0.22, 1.668), 0.020)
    top = _on_surface((0.0, -0.22, 1.708), 0.010)
    nose = _flat_plate(((-0.018, 0.0), (0.018, 0.0), (0.008, 0.032), (0.0, 0.044), (-0.008, 0.032)),
                       tip - Vector((0, 0, 0.004)), (1, 0, 0), (top - tip).normalized(), 0.012)
    wb.add_bmesh(nose, mat, _head_w())
    # gold creases sweeping down the cheeks from the nose
    for sgn in (1, -1):
        for k, (zz, ln) in enumerate(((1.668, 0.040), (1.650, 0.034))):
            o = _on_surface((sgn * (0.022 + 0.006 * k), -0.22, zz), 0.011)
            crease = _flat_plate(((0.0, -0.002), (ln, -0.010), (ln, -0.006), (0.0, 0.003)), o,
                                 Vector((sgn * 0.90, 0.35, -0.25)).normalized(), Vector((0, -0.2, 1)), 0.004)
            wb.add_bmesh(crease, gold, _head_w())
    # gold fangs in the snarl: two down from the upper lip, two up from the lower
    z_up, z_lo = c.z + r[2] * -0.36, c.z + r[2] * -0.50
    for sx in (-0.036, 0.036, -0.014, 0.014):
        upper = abs(sx) > 0.02
        p = _on_surface((sx, -0.22, z_up if upper else z_lo), 0.006)
        fang = _cyl(0.0005, 0.0055, 0.022, seg=10) if upper else _cyl(0.0055, 0.0005, 0.018, seg=10)
        bmesh.ops.transform(fang, matrix=Matrix.Translation(p + Vector((0, 0, -0.009 if upper else 0.008))),
                            verts=fang.verts)
        wb.add_bmesh(fang, gold, _head_w())
    for sgn in (1, -1):                                  # gold studs at the temples
        p = _on_surface((sgn * 0.088, c.y - 0.04, 1.705), 0.012)
        wb.add_bmesh(_rivet(p, 0.0065), gold, _head_w())
    _throat_guard(wb, mat, gold, rows=4, trim=gold)


def kabuto(wb, mat=SILVER, trim=STEEL, gold=GOLD):
    """A samurai kabuto: a ridged bowl with a brow visor, a gold maedate crest (a sword blade
    on an ornate base) between two sweeping kuwagata horns, turned-back fukigaeshi flaps with
    gold crests, and a flared shikoro neck guard of stepped lames."""
    c = HEAD_C + Vector((0.0, 0.004, 0.034))
    r = (0.108, 0.120, 0.116)
    hw = _head_w()
    wb.add_bmesh(_shell(c, r, lambda x, y, z: z < -0.22, 0.007, seg=(72, 36)), mat, hw)
    for k in range(16):                                  # ridges (suji) down the bowl
        a = TAU * k / 16
        pts = [Vector((c.x + math.sin(a) * math.cos(e) * (r[0] + 0.0045), c.y - math.cos(a) * math.cos(e) * (r[1] + 0.0045),
                       c.z + math.sin(e) * (r[2] + 0.0045))) for e in (-0.20 + (math.pi / 2 - 0.10) * j / 20 for j in range(21))]
        wb.add_bmesh(_tube(pts, 0.0042, seg=8), trim, hw)
    wb.add_bmesh(_sphere(0.018, 0.018, 0.010, loc=(c.x, c.y, c.z + r[2] + 0.004), u=16, v=8), gold, hw)  # tehen
    zb = c.z - 0.22 * r[2]
    band = _cyl(r[0] * 1.02, r[0] * 1.02, 0.018, seg=72, loc=(c.x, c.y, zb + 0.010), cap=False)
    for v in band.verts:
        v.co.y = c.y + (v.co.y - c.y) * (r[1] / r[0])
    _thicken(band, 0.006)
    wb.add_bmesh(band, gold, hw)
    # brow visor (mabizashi): a curved plate over the forehead
    vis = _shell(c + Vector((0, -0.006, 0.0)), (r[0] * 1.10, r[1] * 1.14, r[2] * 0.9),
                 lambda x, y, z: y > -0.50 or not (-0.30 < z < -0.12), 0.006, seg=(72, 48))
    wb.add_bmesh(vis, mat, hw)
    # shikoro: stepped lames flaring over the sides and back of the neck, laced hems
    lw, front = _chain_weights(["Head", "Neck"], [1.60, 1.54]), math.radians(60)
    for i in range(4):
        zt, rt = zb - 0.002 - 0.027 * i, r[0] * 1.02 + 0.006 + 0.016 * i
        rows = [[Vector((c.x + math.sin(a) * (rt + 0.024 * v ** 1.2), c.y + 0.006 - math.cos(a) * (rt + 0.024 * v ** 1.2) * 1.08,
                         zt - 0.035 * v)) for a in (front + (TAU - 2 * front) * j / 56 for j in range(57))]
                for v in (k / 5 for k in range(6))]
        _sheet(wb, rows, trim if i % 2 else mat, lw, 0.0048, rim=gold if i == 3 else trim, rim_r=0.0030,
               centre=lambda q: Vector((c.x, c.y, q.z)))
    # fukigaeshi: the top lame's front ends turned back in a curl, with a gold crest each
    for sgn in (1, -1):
        rt = r[0] * 1.02 + 0.012
        o = Vector((c.x + sgn * math.sin(front) * rt, c.y + 0.006 - math.cos(front) * rt * 1.08, zb - 0.020))
        rows = []
        for k in range(9):
            u = k / 8
            q = o + Vector((sgn * (0.052 * math.sin(u * 1.45)), -0.014 * math.sin(u * math.pi * 0.9) + 0.022 * u * u, 0))
            h = 0.021 + 0.007 * u
            rows.append([q + Vector((0, 0, h * (1 - 2 * j / 6))) for j in range(7)])
        fw = _rigid("Head")
        _sheet(wb, rows, mat, fw, 0.0048, rim=gold, rim_r=0.0030, centre=lambda q: Vector((q.x, c.y + 0.4, q.z)))
        p = rows[5][3]
        _rosette(wb, p + Vector((0, -0.006, 0)), Vector((sgn * -0.10, -1, 0)).normalized(), 0.0125, gold, trim, fw)
    # maedate: a gold sword-blade crest on an ornate base, at the front of the bowl
    base = Vector((c.x, c.y - r[1] * 1.02, c.z + 0.030))
    up = Vector((0.0, 0.22, 1.0)).normalized()
    right = Vector((1.0, 0.0, 0.0))
    ornament = ((-0.074, 0.030), (-0.058, 0.058), (-0.034, 0.050), (-0.018, 0.066), (0.0, 0.058),
                (0.018, 0.066), (0.034, 0.050), (0.058, 0.058), (0.074, 0.030), (0.052, 0.006),
                (0.020, -0.004), (0.0, -0.012), (-0.020, -0.004), (-0.052, 0.006))
    wb.add_bmesh(_flat_plate(ornament, base, right, up, 0.006), gold, hw)
    blade = ((-0.012, 0.052), (0.012, 0.052), (0.016, 0.110), (0.022, 0.170), (0.0, 0.230),
             (-0.022, 0.170), (-0.016, 0.110))
    wb.add_bmesh(_flat_plate(blade, base - up.cross(right) * 0.004, right, up, 0.006), gold, hw)
    slot = ((-0.004, 0.110), (0.004, 0.110), (0.004, 0.190), (0.0, 0.200), (-0.004, 0.190))   # the blade's slot
    wb.add_bmesh(_flat_plate(slot, base - up.cross(right) * 0.011, right, up, 0.002), trim, hw)
    for sgn in (1, -1):                                  # kuwagata: horns sweeping up and out
        pts_o, pts_i = [], []
        for k in range(11):
            t = k / 10
            x = sgn * (0.040 + 0.110 * t ** 0.9)
            y = 0.012 + 0.150 * t ** 1.6
            wdt = 0.026 * (1.0 - t) ** 0.8 + 0.002
            nx, ny = -sgn * 0.75, 0.66
            pts_o.append((x + nx * wdt * 0.5 * -1, y + ny * wdt * 0.5 * -1))
            pts_i.append((x + nx * wdt * 0.5, y + ny * wdt * 0.5))
        pts = pts_o + pts_i[::-1]
        if sgn < 0:
            pts.reverse()
        horn_right = Vector((math.cos(math.radians(sgn * 18)), math.sin(math.radians(abs(18))), 0.0))
        wb.add_bmesh(_flat_plate(pts, base + up.cross(right) * 0.008, horn_right, up, 0.005), gold, hw)


# ── clean plates ─────────────────────────────────────────────────────────────
# Plates are smooth surfaces wrapped around the body on an even grid: the outline of the body
# is measured in slices, hollows are bridged (a convex hull per slice, as sheet metal does) and
# the plate is a grid at a set distance from it. Edges are therefore clean curves, finished
# with a rolled rim (`_tube`).
def _part(key, test):
    """A BVH of just the body faces that pass test(centre, weights) - rays can't hit another limb."""
    from mathutils.bvhtree import BVHTree
    cache = _BODY.setdefault("parts", {})
    if key not in cache:
        verts, weights = _BODY["verts"], _BODY["weights"]
        keep = [p for p in _BODY["polys"]
                if test(sum((verts[i] for i in p), Vector()) / len(p), [weights[i] for i in p])]
        cache[key] = BVHTree.FromPolygons(verts, keep)
    return cache[key]


def _share(ws, prefixes):
    return sum(sum(w for n, w in vw if n.startswith(prefixes)) for vw in ws) / len(ws)


def _trunk_bvh():
    return _part("trunk", lambda c, ws: _share(ws, TORSO_G + (("Thigh_",) if c.z < 1.2 else ())) >= 0.5)


def _arm_bvh(side):
    sgn = 1.0 if side == "L" else -1.0
    return _part("arm" + side, lambda c, ws: sgn * c.x > 0.10 and c.z > 1.25)


def _leg_bvh(side):
    sgn = 1.0 if side == "L" else -1.0
    return _part("leg" + side, lambda c, ws: sgn * c.x > 0.0 and c.z < 0.80)


def _smooth01(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def _hull_radii(radii):
    """Radii of the convex hull of a closed outline given as radii at even angles."""
    n = len(radii)
    known = [k for k in range(n) if radii[k] is not None]
    pts = sorted((radii[k] * math.cos(2 * math.pi * k / n), radii[k] * math.sin(2 * math.pi * k / n)) for k in known)

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    hull = half(pts) + half(pts[::-1])
    res = []
    for k in range(n):
        dx, dy = math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)
        best = 0.0
        for (ax, ay), (bx, by) in zip(hull, hull[1:] + hull[:1]):
            ex, ey = bx - ax, by - ay
            den = dx * ey - dy * ex
            if abs(den) < 1e-12:
                continue
            t, s = (ax * ey - ay * ex) / den, (ax * dy - ay * dx) / den
            if t > best and -1e-6 <= s <= 1.0 + 1e-6:
                best = t
        res.append(best)
    return res


class _Wrap:
    """The smoothed outline of a body part along an axis. frame(t) -> (centre, e1, e2): angle 0
    looks along e1, 90 degrees along e2. at(phi, t, off) is a point `off` outside the outline."""

    def __init__(self, bvh, frame, t0, t1, rows=24, n=96, blur=3, reach=0.42):
        self.frame, self.t0, self.t1, self.rows, self.n = frame, t0, t1, rows, n
        grid = []
        for r in range(rows + 1):
            c, e1, e2 = frame(t0 + (t1 - t0) * r / rows)
            rad = []
            for k in range(n):
                d = e1 * math.cos(2 * math.pi * k / n) + e2 * math.sin(2 * math.pi * k / n)
                hit = bvh.ray_cast(c + d * reach, -d, reach)
                rad.append(reach - hit[3] if hit[0] is not None else None)
            grid.append(_hull_radii(rad))
        for _ in range(blur):
            old = [list(q) for q in grid]
            for r in range(rows + 1):
                up, dn = old[max(r - 1, 0)], old[min(r + 1, rows)]
                for k in range(n):
                    avg = (up[k] + dn[k] + old[r][k] * 2 + old[r][k - 1] + old[r][(k + 1) % n]) / 6
                    grid[r][k] = max(avg, old[r][k] - 0.0015)
        self.grid = grid

    def radius(self, phi, t):
        a = (phi / (2 * math.pi) * self.n) % self.n
        b = min(max((t - self.t0) / (self.t1 - self.t0), 0.0), 1.0) * self.rows
        k, r = int(a), min(int(b), self.rows - 1)
        u, v = a - k, b - r
        k %= self.n
        g0, g1, k1 = self.grid[r], self.grid[r + 1], (k + 1) % self.n
        return (g0[k] * (1 - u) + g0[k1] * u) * (1 - v) + (g1[k] * (1 - u) + g1[k1] * u) * v

    def at(self, phi, t, off=0.0, radius=None):
        c, e1, e2 = self.frame(t)
        return c + (e1 * math.cos(phi) + e2 * math.sin(phi)) * ((radius or self.radius(phi, t)) + off)

    def basis(self, phi, t, off=0.0):
        """(point, normal, along +t, sideways) on the smoothed surface."""
        p = self.at(phi, t, off)
        s = (self.at(phi + 0.04, t, off) - self.at(phi - 0.04, t, off)).normalized()
        a = (self.at(phi, t + 0.006, off) - self.at(phi, t - 0.006, off)).normalized()
        n = s.cross(a).normalized()
        c = self.frame(t)[0]
        if n.dot(p - c) < 0:
            n = -n
        a = (a - n * a.dot(n)).normalized()
        return p, n, a, a.cross(n).normalized()


def _torso_wrap():
    if "wrap" not in _BODY:
        _BODY["wrap"] = _Wrap(_trunk_bvh(), lambda z: (Vector((0, 0.010, z)), Vector((0, -1, 0)), Vector((1, 0, 0))),
                              0.90, 1.52, rows=44)
    return _BODY["wrap"]


def _limb_wrap(kind, side):
    key = "wrap_" + kind + side
    if key not in _BODY:
        sgn = 1.0 if side == "L" else -1.0
        if kind == "arm":                                # t = distance from the spine; 0 deg = up
            _BODY[key] = _Wrap(_arm_bvh(side), lambda t: (Vector((sgn * t, 0.0, 1.44)), Vector((0, 0, 1)),
                                                          Vector((0, -1, 0))), 0.13, 0.69, rows=48, n=64)
        else:                                            # t = height; 0 deg = front, 90 = outside
            _BODY[key] = _Wrap(_leg_bvh(side), lambda z: (Vector((sgn * 0.10, 0.02 * _smooth01(0.52, 0.09, z), z)),
                                                          Vector((0, -1, 0)), Vector((sgn, 0, 0))),
                               0.10, 0.62, rows=44, n=64)
    return _BODY[key]


def _sheet(wb, rows, mat, wfn, thick=PLATE, closed=False, rim=None, rim_r=0.0028, sides=True, centre=None,
           top=True, bottom=True):
    """Add a plate through rows of points, with a rolled rim along its edges."""
    bm = _grid_cloth(rows, closed=closed)
    mid = sum((q for row in rows for q in row), Vector()) / sum(len(row) for row in rows)
    _outward(bm, centre or (lambda q, m=mid: m))
    fs = sum((f.normal * f.calc_area() for f in bm.faces), Vector())
    wb.add_bmesh(safe_thicken(bm, thick), mat, wfn)
    if not rim:
        return fs

    def inset(r, c):                                     # the middle of the plate's edge
        a, b = rows[max(r - 1, 0)][c], rows[min(r + 1, len(rows) - 1)][c]
        n_c = len(rows[0])
        e, f = (rows[r][(c - 1) % n_c], rows[r][(c + 1) % n_c]) if closed else \
            (rows[r][max(c - 1, 0)], rows[r][min(c + 1, n_c - 1)])
        n = (b - a).cross(f - e)
        if n.length < 1e-12:
            return rows[r][c]
        n.normalize()
        ctr = (centre or (lambda q: mid))(rows[r][c])
        return rows[r][c] + n * (thick * 0.5 * (1 if n.dot(rows[r][c] - ctr) > 0 else -1))
    n_r, n_c = len(rows), len(rows[0])
    if closed:
        for r in ([0] if top else []) + ([n_r - 1] if bottom else []):
            loop = [inset(r, c) for c in range(n_c)]
            wb.add_bmesh(_tube(loop + loop[:1], rim_r), rim, wfn)
    else:
        first, last = [inset(0, c) for c in range(n_c)], [inset(n_r - 1, c) for c in range(n_c)]
        if sides:
            right, left = [inset(r, n_c - 1) for r in range(1, n_r - 1)], [inset(r, 0) for r in range(1, n_r - 1)]
            loop = first + right + last[::-1] + left[::-1]
            wb.add_bmesh(_tube(loop + loop[:1], rim_r), rim, wfn)
        else:
            for k, line in ((top, first), (bottom, last)):
                if k:
                    wb.add_bmesh(_tube(line, rim_r), rim, wfn)
    return fs


def _taper(points, radius_fn, seg=8):
    """A tube whose thickness varies along it: ridges, strands, spikes."""
    bm = _tube(points, 1.0, seg)
    bm.verts.ensure_lookup_table()
    for i, q in enumerate(points):
        for j in range(seg):
            v = bm.verts[i * seg + j]
            v.co = Vector(q) + (v.co - Vector(q)) * radius_fn(i / (len(points) - 1))
    bm.normal_update()
    return bm


def _ridge(wb, points, r, mat, wfn):
    wb.add_bmesh(_taper(points, lambda t: max(0.0003, r * math.sin(math.pi * min(1.0, max(0.0, t))) ** 0.45)), mat, wfn)


def _rosette(wb, p, n, r, mat, rim, wfn):
    """A round boss: a low dome in a rolled ring."""
    dome = _sphere(r * 0.80, r * 0.80, r * 0.34, u=28, v=12)
    wb.add_bmesh(_along(dome, p, p + n), mat, wfn)
    wb.add_bmesh(_along(_cyl(r, r * 0.96, r * 0.16, seg=32), p, p + n), rim, wfn)
    wb.add_bmesh(_along(_torus(r, r * 0.12, (0, 0, r * 0.06), seg=36, ring=8), p, p + n), rim, wfn)


def _fixed(wfn, p):
    """One point's weights for a whole rigid piece."""
    w = wfn(Vector(p))
    return lambda _co: w


TAU = 2.0 * math.pi


def _vest_top(phi, front, back, side=1.335):
    """Upper edge of a chest plate: up over the chest and shoulder blades, scooped under the arms."""
    base = back + (front - back) * _smooth01(-0.35, 0.35, math.cos(phi))
    return base + (side - base) * _smooth01(0.60, 0.95, abs(math.sin(phi)))


def _arc_phis(z, n, shift=0.0):
    """n angles evenly spaced along the torso's outline (not by angle) at height z."""
    w, m = _torso_wrap(), 240
    pts = [w.at(TAU * k / m, z) for k in range(m + 1)]
    acc = [0.0]
    for a, b in zip(pts, pts[1:]):
        acc.append(acc[-1] + (b - a).length)
    out, k = [], 0
    for i in range(n):
        s = acc[-1] * (((i + shift) / n) % 1.0)
        k = next(j for j in range(m) if acc[j + 1] >= s)
        out.append(TAU * (k + (s - acc[k]) / max(acc[k + 1] - acc[k], 1e-9)) / m)
    return out, acc[-1] / n


def belt(wb, z=0.99, mat=LEATHER, buckle=SILVER, width=0.07, studs=SILVER):
    """A straight belt with a framed buckle and studs."""
    w, n = _torso_wrap(), 96
    wfn, off = follow_torso(), LAYER["plate"] + 0.012
    rad = [max(w.radius(TAU * c / n, z + width * k) for k in (-0.5, -0.25, 0, 0.25, 0.5)) for c in range(n)]
    rows = [[w.at(TAU * c / n, z + width * (0.5 - r / 6), off + 0.0035 * math.sin(math.pi * r / 6), rad[c])
             for c in range(n)] for r in range(7)]
    axis = lambda q: Vector((0, 0.01, q.z))
    _sheet(wb, rows, mat, wfn, 0.006, closed=True, rim=mat, rim_r=0.0034, centre=axis)
    front = w.at(0.0, z, off + 0.012, rad[0])
    fw = _fixed(wfn, front)
    wb.add_bmesh(_box(0.072, 0.010, width * 1.05, loc=tuple(front), bevel=0.004), buckle, fw, flat=True)
    wb.add_bmesh(_box(0.050, 0.008, width * 0.68, loc=tuple(front + Vector((0, -0.005, 0))), bevel=0.003), STEEL, fw, flat=True)
    wb.add_bmesh(_box(0.010, 0.012, width * 0.80, loc=tuple(front + Vector((0, -0.007, 0))), bevel=0.003), buckle, fw, flat=True)
    phis, _ = _arc_phis(z, 18)
    for i, phi in enumerate(phis):
        if i in (0, 1, 17):
            continue
        p = w.at(phi, z, off + 0.0100, rad[int(round(phi / TAU * n)) % n])
        wb.add_bmesh(_sphere(0.0062, 0.0062, 0.0062, loc=tuple(p), u=12, v=8), studs, _fixed(wfn, p))


def cuirass(wb, z0=1.12, z1=1.47, mat=SILVER, trim=STEEL, back=True, faulds=0, gold=None, ridge=True):
    """A smooth breast- and backplate with a keel down the front, rolled edges, and overlapping
    faulds below that flare a little at the hem."""
    w, n, n_r = _torso_wrap(), 96, 26
    wfn = follow_torso()
    axis = lambda q: Vector((0, 0.01, q.z))
    band = z1 < 1.20                                      # a plain belly band, no arm holes

    def off(phi, v):
        a = math.remainder(phi, TAU)
        keel = 0.009 * math.exp(-(a / 0.16) ** 2) * math.sin(math.pi * min(1.0, v * 0.9 + 0.12)) if ridge else 0.0
        return LAYER["plate"] + 0.002 + keel
    rows = []
    for r in range(n_r + 1):
        v = r / n_r
        row = []
        for c in range(n):
            phi = TAU * c / n
            top = z1 if band else _vest_top(phi, z1, z1)
            row.append(w.at(phi, top + (z0 - top) * v, off(phi, v)))
        rows.append(row)
    _sheet(wb, rows, mat, wfn, closed=True, rim=gold or trim, rim_r=0.0044, centre=axis)
    if ridge:
        pts = [w.at(0.0, z1 - 0.055 + (z0 + 0.03 - z1 + 0.055) * i / 24, 0.0) for i in range(25)]
        pts = [q + Vector((0, -(off(0.0, (z1 - q.z) / (z1 - z0)) + PLATE), 0)) for q in pts]
        _ridge(wb, pts, 0.0036, gold or trim, wfn)
    for phi in _arc_phis(z0, 16, 0.5)[0]:
        p = w.at(phi, z0 + 0.016, LAYER["plate"] + PLATE + 0.003)
        wb.add_bmesh(_rivet(p, 0.0048), gold or trim, _fixed(wfn, p))
    for k in range(faulds):
        zt, h = z0 + 0.004 - 0.040 * k, 0.050
        rad = [max(w.radius(TAU * c / n, zt - h * j) for j in (0, 0.5, 1.0)) for c in range(n)]
        lift = LAYER["plate"] + 0.0022 * (faulds - 1 - k)
        rows = [[w.at(TAU * c / n, zt - h * r / 5, lift + 0.0040 * (r / 5) ** 1.5, rad[c] * (r / 5) + w.radius(TAU * c / n, zt - h * r / 5) * (1 - r / 5))
                 for c in range(n)] for r in range(6)]
        _sheet(wb, rows, mat if k % 2 == 0 else trim, wfn, 0.0045, closed=True, rim=trim, rim_r=0.0028, top=False,
               centre=axis)


def gorget(wb, mat=SILVER, trim=STEEL, lift=0.0):
    """A plate collar: a rolled neck, sloping over the collarbones to a shallow point front and back."""
    n_r, n_c = 12, 80
    rows = []
    for r in range(n_r + 1):
        v = r / n_r
        row = []
        for c in range(n_c):
            sx, cy = math.sin(TAU * c / n_c), math.cos(TAU * c / n_c)
            low = 1.420 if cy > 0 else 1.420 + 0.024 * min(1.0, -cy * 2.5)
            hem = low - 0.022 * max(0.0, 1.0 - abs(sx) * 2.2) + (1.498 - low) * abs(sx) ** 1.8
            row.append(Vector((sx * (0.076 + 0.080 * v ** 0.9), 0.010 - cy * (0.080 + 0.052 * v ** 0.7),
                               1.552 + (hem - 1.552) * v ** 1.1)))
        rows.append(row)
    bm = _grid_cloth(rows, closed=True)
    _outward(bm, lambda q: Vector((q.x * 0.6, 0.01, 1.36)))
    bm.verts.ensure_lookup_table()
    grid = [[bm.verts[r * n_c + c] for c in range(n_c)] for r in range(n_r + 1)]
    off = LAYER["plate"] + 0.013 + lift
    for _ in range(14):
        conform(bm, off, 0.012)
        new = {}
        for r in range(n_r + 1):
            for c in range(n_c):
                a, b = grid[r][c - 1].co, grid[r][(c + 1) % n_c].co
                if 0 < r < n_r:
                    new[grid[r][c]] = grid[r][c].co * 0.4 + (a + b + grid[r - 1][c].co + grid[r + 1][c].co) * 0.15
                else:
                    new[grid[r][c]] = grid[r][c].co * 0.5 + (a + b) * 0.25
        for v, q in new.items():
            v.co = q
    pts = [[v.co.copy() for v in row] for row in grid]
    bm.free()

    def wfn(co):
        side = "L" if co.x > 0 else "R"
        k = 0.45 * _smooth01(0.05, 0.15, abs(co.x))
        return [("Chest", 1.0 - k), (f"Clavicle_{side}", k)]
    _sheet(wb, pts, mat, wfn, 0.0055, closed=True, rim=trim, rim_r=0.0042,
           centre=lambda q: Vector((q.x * 0.6, 0.01, 1.36)))
    for sgn in (1, -1):
        p = pts[n_r - 2][int(n_c * (0.115 if sgn > 0 else 0.885))]
        wb.add_bmesh(_sphere(0.0065, 0.0065, 0.0065, loc=(p.x, p.y - 0.005, p.z + 0.002), u=12, v=8), trim, _fixed(wfn, p))


def scale_mail(wb, z0, z1, rows, cols, arc=1.0, mat=SILVER, alt=None, alt_rule=None, w=None, h=None,
               base=True, base_mat=STEEL, back_top=None):
    """3D scale armour like the Dragon's: even rows of domed teardrop scales on a smooth backing,
    each row laid over the one below."""
    wr, n = _torso_wrap(), 96
    wfn = follow_torso()
    waist = z1 < 1.20
    back = back_top or z1
    top = (lambda phi: z1) if waist else (lambda phi: _vest_top(phi, z1, back))
    if base:
        rows_ = [[wr.at(TAU * c / n, top(TAU * c / n) + (z0 - 0.012 - top(TAU * c / n)) * r / 22, LAYER["plate"])
                  for c in range(n)] for r in range(23)]
        _sheet(wb, rows_, base_mat, wfn, 0.004, closed=True, rim=None if waist else base_mat, rim_r=0.0046, bottom=False,
               centre=lambda q: Vector((0, 0.01, q.z)))
    dz = (z1 - z0) / rows
    extra = max(0, math.ceil((back - z1) / dz)) + 1 if not waist else 0
    for r in range(-extra, rows):
        z = z1 - dz * (r + 0.5)
        phis, step = _arc_phis(z, cols, 0.5 * (r % 2))
        for c, phi in enumerate(phis):
            lim, over = top(phi) - dz * 0.35, 0.0
            if z - 0.80 * dz > lim:
                continue
            zz = min(z, lim)                                   # the first scale tucks up under the rim
            if zz < z:
                over = 0.0020
            p, nrm, up, side = wr.basis(phi, zz, LAYER["scale"] + 0.0050 + over)
            sc = _scale_mesh(step * 1.16, dz * 1.72, t=0.0062, tilt=9.0)
            frame = Matrix((side, up, nrm)).transposed().to_4x4()
            bmesh.ops.transform(sc, matrix=Matrix.Translation(p) @ frame, verts=sc.verts)
            k = c if c <= cols // 2 else c - cols              # the pattern is centred on the chest
            use = alt if (alt and alt_rule and alt_rule(r, k)) else mat
            wb.add_bmesh(sc, use, _fixed(wfn, p))


def _shoulder_w(side):
    """Chest -> collarbone -> upper arm, an even fold over the joint."""
    def fn(co):
        arm = _smooth01(0.135, 0.225, abs(co.x))
        clav = (1.0 - arm) * 0.8
        return [q for q in (("Chest", 1.0 - arm - clav), (f"Clavicle_{side}", clav), (f"UpperArm_{side}", arm))
                if q[1] > 1e-3]
    return fn


def pauldron(wb, side, lames=3, mat=SILVER, trim=STEEL, base_layer=None, boss=False, spike=False,
             scales=False, gold=None):
    """A domed shoulder cap over the joint, with curved lames below it, each tucked under the
    one above. `scales`: the lames between cap and hem are dressed with scale mail."""
    w, wfn, edge = _limb_wrap("arm", side), _shoulder_w(side), gold or trim
    n_c = 36
    axis = lambda q: Vector((q.x, 0.0, 1.43))

    def cap(phi, v):
        t = 0.150 + 0.112 * v
        return 0.0285 - 0.0115 * v + 0.007 * math.sin(math.pi * v) * math.cos(phi * 0.8), t

    def band(t0, t1, a0, a1, off, n_r):
        out = []
        for r in range(n_r + 1):
            v = r / n_r
            k = _smooth01(0.0, 0.75, v)
            lo, hi = (math.radians(a0[j] + (a1[j] - a0[j]) * k) for j in (0, 1))     # back edge, front edge
            out.append([w.at(q, t0 + (t1 - t0) * v, off(q, v)) for q in (lo + (hi - lo) * c / n_c for c in range(n_c + 1))])
        return out
    last = 0.262
    for i in range(lames):                                 # lames first: they sit under the cap
        t0 = 0.246 + 0.034 * i
        t1 = last = t0 + 0.050
        end = i == lames - 1
        _sheet(wb, band(t0, t1, (-128 + 4 * i, 94 - 3 * i), (-126 + 4 * i, 92 - 3 * i), lambda phi, v: 0.0075 + 0.0105 * v, 6),
               edge if end else mat, wfn, 0.0048, rim=trim if (end and not gold) else edge, rim_r=0.0026, centre=axis)
        if scales and not end:
            for k in range(10):
                phi = math.radians(-116 + 22 * k)
                p, nrm, along, sd = w.basis(phi, 0.5 * (t0 + t1) + 0.010, 0.0205)
                sc = _scale_mesh(0.031, 0.044, t=0.0055, tilt=7.0)
                frame = Matrix((sd, -along, nrm)).transposed().to_4x4()
                bmesh.ops.transform(sc, matrix=Matrix.Translation(p) @ frame, verts=sc.verts)
                wb.add_bmesh(sc, gold if (gold and k % 2) else mat, _fixed(wfn, p))
        else:
            for a in (-108, 76):
                p = w.at(math.radians(a), t1 - 0.012, 0.0215)
                wb.add_bmesh(_sphere(0.0046, 0.0046, 0.0046, loc=tuple(p), u=10, v=7), edge, _fixed(wfn, p))
    _sheet(wb, band(0.150, 0.262, (-62, 42), (-124, 90), lambda phi, v: cap(phi, v)[0], 14), mat, wfn, 0.0055, rim=edge, rim_r=0.0034,
           centre=axis)
    if boss:
        p, nrm, _a, _s = w.basis(math.radians(12), 0.232, 0.0330)
        _rosette(wb, p, nrm, 0.030, edge, mat, _fixed(wfn, p))
    if spike:
        p, nrm, _a, _s = w.basis(math.radians(-6), 0.180, 0.030)
        wb.add_bmesh(_along(_cyl(0.011, 0.0015, 0.050, seg=16, loc=(0, 0, 0.025)), p, p + nrm), edge, _fixed(wfn, p))
        wb.add_bmesh(_along(_torus(0.011, 0.003, (0, 0, 0.001), seg=24, ring=6), p, p + nrm), edge, _fixed(wfn, p))


def vambraces(wb, mat=SILVER, trim=STEEL, length=0.21, gold=None):
    """Smooth forearm guards, flared toward the elbow, with rolled ends and a raised spine."""
    x1, n = 0.675, 48
    for side in ("L", "R"):
        w, wfn = _limb_wrap("arm", side), _rigid(f"LowerArm_{side}")

        def off(phi, v):
            return LAYER["plate"] + 0.0055 * v ** 2 + 0.004 * math.exp(-(math.remainder(phi, TAU) / 0.35) ** 2)
        rows = [[w.at(TAU * c / n, x1 - length * r / 14, off(TAU * c / n, r / 14)) for c in range(n)] for r in range(15)]
        axis = lambda q: Vector((q.x, 0, 1.44))
        _sheet(wb, rows, mat, wfn, 0.0055, closed=True, rim=gold or trim, rim_r=0.0050, centre=axis)
        _ridge(wb, [w.at(0.0, x1 - 0.016 - (length - 0.032) * i / 16, off(0, i / 16) + 0.0055) for i in range(17)],
               0.0032, gold or trim, wfn)
        for v in (0.12, 0.88):                             # a slim band near each end
            ring = [w.at(TAU * c / n, x1 - length * v, off(TAU * c / n, v) + 0.0050) for c in range(n)]
            wb.add_bmesh(_tube(ring + ring[:1], 0.0018, seg=6), gold or trim, wfn)


def boots(wb, mat=LEATHER, trim=STEEL, top=0.36):
    """Fitted leather boots with a rolled steel cuff."""
    for side in ("L", "R"):
        wfn = follow_body(W._boot_weights(side))
        foot = _leg_sheet(side, -1.0, 0.18, 0.046, 0.052, y=0.012)
        wb.add_bmesh(layered(foot, LAYER["plate"] - 0.004, PLATE, FIT_SLACK), mat, wfn)
        w = _limb_wrap("leg", side)
        rows = [[w.at(TAU * c / 48, top + (0.135 - top) * r / 20, LAYER["plate"] - 0.0030 * _smooth01(0.8, 1.0, r / 20))
                 for c in range(48)] for r in range(21)]
        _sheet(wb, rows, mat, wfn, 0.0048, closed=True, centre=lambda q, sg=(1.0 if side == "L" else -1.0): Vector((sg * 0.10, 0.01, q.z)))
        ring = [w.at(TAU * c / 48, top, LAYER["plate"] + 0.0030) for c in range(48)]
        wb.add_bmesh(_tube(ring + ring[:1], 0.0062, seg=10), trim, wfn)


def greaves(wb, mat=SILVER, trim=STEEL, boot=LEATHER, knee=True, gold=None):
    """Shin plates with a keel, pointed under the knee, and a domed knee cop with side bosses."""
    boots(wb, boot, trim)
    edge, n_c = gold or trim, 26
    for side in ("L", "R"):
        w, wfn = _limb_wrap("leg", side), follow_body(_leg_w(side))
        axis = lambda q, s=(1.0 if side == "L" else -1.0): Vector((s * 0.10, 0.01, q.z))

        def off(phi):
            return LAYER["plate"] + 0.007 + 0.008 * math.exp(-(phi / 0.22) ** 2)
        rows = []
        for r in range(19):
            v = r / 18
            row = []
            for c in range(n_c + 1):
                phi = math.radians(98) * (2 * c / n_c - 1)
                top, bot = 0.438 + 0.030 * math.cos(phi) ** 2, 0.150 - 0.012 * math.cos(phi) ** 2
                row.append(w.at(phi, top + (bot - top) * v, off(phi)))
            rows.append(row)
        _sheet(wb, rows, mat, wfn, 0.0055, rim=edge, rim_r=0.0032, centre=axis)
        _ridge(wb, [w.at(0.0, 0.445 - 0.285 * i / 20, off(0.0) + 0.0055) for i in range(21)], 0.0032, edge, wfn)
        if not knee:
            continue
        kw = lambda _co, s=side: [(f"Thigh_{s}", 0.5), (f"Calf_{s}", 0.5)]
        rows = []
        for r in range(13):
            v = r / 12
            a = math.radians(84) * math.sqrt(max(0.0, 1.0 - 0.72 * abs(2 * v - 1) ** 2.4))
            rows.append([w.at(a * (2 * c / n_c - 1), 0.582 - 0.112 * v,
                              0.015 + 0.015 * math.sin(math.pi * v) ** 0.8 * max(0.0, math.cos(a * (2 * c / n_c - 1))))
                         for c in range(n_c + 1)])
        _sheet(wb, rows, mat, kw, 0.0055, rim=edge, rim_r=0.0032, centre=axis)
        for a in (-80, 80):
            p, nrm, _a, _s = w.basis(math.radians(a), 0.526, 0.021)
            _rosette(wb, p, nrm, 0.017, edge, mat, kw)


def _hang_profile(th, z_top, z_bot, off, n_r, flare=0.0016):
    """How far a hanging plate stands from the axis at each height: clear of the hip and thigh,
    never swinging back in below the widest point."""
    bvh, out, rad = _BODY["bvh"], [], 0.0
    d = Vector((math.sin(th), -math.cos(th), 0.0))
    for r in range(n_r + 1):
        z = z_top + (z_bot - z_top) * r / n_r
        o = Vector((0.0, 0.01, z))
        hit = bvh.ray_cast(o + d * 0.5, -d, 0.5)
        if hit[0] is not None:
            rad = max(rad, 0.5 - hit[3] + off)
        rad += flare
        out.append(rad)
    return out


def plate_skirt(wb, z_top=0.99, z_bot=0.60, n=7, mat=SILVER, trim=STEEL, front_gap=0.0, flare=1.04, back=True):
    """Hanging tasset plates that overlap like tiles: gently curved, rounded at the bottom, with
    a rolled rim. Each one rides on the thigh under it."""
    span = 1.94 if back else 1.24
    step = math.pi * span / n
    n_c, n_r = 10, 14
    for i in range(n):
        th = math.pi * -span / 2 + step * (i + 0.5)
        if abs(th) < front_gap:
            continue
        off = LAYER["plate"] + 0.013 + 0.0075 * (i % 2)
        cols = []
        for c in range(n_c + 1):
            u = 2 * c / n_c - 1
            a = th + u * step * 0.60
            d = Vector((math.sin(a), -math.cos(a), 0.0))
            low = z_bot + 0.030 * abs(u) ** 5
            prof = _hang_profile(a, z_top, low, off, n_r)
            cols.append([Vector((0, 0.01, z_top + (low - z_top) * r / n_r)) + d * prof[r] for r in range(n_r + 1)])
        rows = _smooth_grid([[cols[c][r] for c in range(n_c + 1)] for r in range(n_r + 1)], 6)
        x = math.sin(th) * 0.17
        wfn = _tasset_w(z_top, _side_share(x), thigh=1.0 if math.cos(th) > -0.3 else 0.45, hinge=0.06)
        axis = lambda q: Vector((0, 0.01, q.z))
        _sheet(wb, rows, mat, wfn, 0.0048, rim=trim, rim_r=0.0030, centre=axis)
        for c in (2, n_c - 2):
            q = rows[2][c]
            p = q + (q - axis(q)).normalized() * 0.006
            wb.add_bmesh(_sphere(0.0045, 0.0045, 0.0045, loc=tuple(p), u=10, v=7), trim, _fixed(wfn, p))


def front_tasset(wb, z_top=0.97, z_bot=0.48, w=0.17, mat=SILVER, trim=STEEL, gold=None):
    """A long plate apron in three hinged sections, each overlapping the next, the last pointed."""
    edge, wfn = gold or trim, _tasset_w(z_top, 0.5, hinge=0.06)
    bvh, n_s, y = _BODY["bvh"], 40, 0.0
    ys = []
    for k in range(n_s + 1):                               # the hang line down the front
        z = z_top + (z_bot - z_top) * k / n_s
        for x in (-0.06, 0.0, 0.06):
            hit = bvh.ray_cast(Vector((x, -0.6, z)), Vector((0, 1, 0)), 0.62)
            if hit[0] is not None:
                y = min(y, hit[0].y)
        y -= 0.0006
        ys.append(y)

    def at(x, z, lift):
        k = min(max((z_top - z) / (z_top - z_bot), 0.0), 1.0) * n_s
        a = min(int(k), n_s - 1)
        return Vector((x, ys[a] + (ys[a + 1] - ys[a]) * (k - a) - lift + 2.2 * x * x, z))
    seg, n_c = (z_top - z_bot) / 3, 12
    for i in range(3):
        zt, zb = z_top - seg * i + (0.018 if i else 0.0), z_top - seg * (i + 1)
        lift, tip = LAYER["plate"] + 0.022 - 0.0065 * i, 0.055 if i == 2 else 0.010
        rows = []
        for r in range(11):
            v = r / 10
            half = 0.5 * w * (1.0 - 0.09 * (i + v))
            rows.append([at(half * u, zt + (zb + tip * abs(u) ** 1.4 - zt) * v, lift + 0.004 * v)
                         for u in (2 * c / n_c - 1 for c in range(n_c + 1))])
        ctr = lambda q: Vector((q.x, 0.3, q.z))
        _sheet(wb, rows, mat, wfn, 0.0048, rim=edge, rim_r=0.0030, centre=ctr)
        _ridge(wb, [rows[r][n_c // 2] + Vector((0, -0.0052, 0)) for r in range(1, 10)], 0.0034 if gold else 0.0026, edge, wfn)
        for c in (1, n_c - 1):
            p = rows[2][c] + Vector((0, -0.0065, 0))
            wb.add_bmesh(_sphere(0.0042, 0.0042, 0.0042, loc=tuple(p), u=10, v=7), edge, _fixed(wfn, p))


def _strap(wb, centre, tilt_deg, width, off, mat, thick=0.004, trim=None, under=0.0):
    """A strap worn across the body: a taut loop in a tilted plane, over one shoulder and under
    the other arm. Returns at(angle, off) -> (point, outward), angle 0 = up the slope."""
    a, bvh = math.radians(tilt_deg), _trunk_bvh()
    nrm = Vector((math.cos(a), 0.0, -math.sin(a)))
    e1, e2 = Vector((math.sin(a), 0.0, math.cos(a))), Vector((0, -1, 0))
    c0 = Vector(centre) + Vector((0, 0.01, 0))
    w = _Wrap(bvh, lambda t: (c0 + nrm * t, e1, e2), -width / 2, width / 2, rows=4, n=96, blur=2)
    wfn = follow_torso()
    tw = _torso_wrap()

    def clear(q, o):                                      # outside the (upright) plates under it
        if q.z > 1.47:
            return q
        flat = Vector((q.x, q.y - 0.01, 0.0))
        need = tw.radius(math.atan2(flat.x, -flat.y), q.z) + o
        return q + flat.normalized() * max(0.0, need - flat.length)
    rows = [[clear(w.at(TAU * c / 96, -width / 2 + width * r / 4, off), off) for c in range(96)] for r in range(5)]
    for _ in range(4):                                    # taut: smoothed along its length
        rows = _smooth_grid(rows, 2, wrap=True)
        rows = [[clear(q, off) for q in row] for row in rows]
    rows = _smooth_grid(rows, 1, wrap=True)
    if under:                                             # it passes beneath the shoulder guard
        rows = [[q + (c0 - q).normalized() * under * _smooth01(1.42, 1.47, q.z) for q in row] for row in rows]
    _sheet(wb, rows, mat, wfn, thick, closed=True, rim=trim or mat, rim_r=0.0022, centre=lambda q: c0)

    def at(phi, o):
        k = phi / TAU * 96
        a_, b_ = rows[2][int(k) % 96], rows[2][(int(k) + 1) % 96]
        p = a_.lerp(b_, k - int(k))
        d = (p - c0).normalized()
        return p + d * (o - off), d, nrm
    return at


# ── clean helmets ────────────────────────────────────────────────────────────
def _dome_at(c, r, th, z, grow=0.0):
    """A point on a helmet skull: an oval dome above its widest line, near-straight sides below."""
    k = (z - c.z) / r[2]
    f = math.sqrt(max(0.0, 1.0 - min(1.0, k) ** 2)) if k > 0 else 1.0 - 0.10 * k * k
    return Vector((c.x + math.sin(th) * (r[0] * f + grow), c.y - math.cos(th) * (r[1] * f + grow), z))


def _open_skull(wb, c, r, mat, trim, z_lo, brow, half, wfn, narrow=0.012):
    """A skull whose face opening is one clean arch with a rolled edge."""
    n_c, zs = 80, []
    n1, n2 = 34, 22
    zs = [z_lo + (brow - z_lo) * (1 - (1 - k / n1) ** 1.8) for k in range(n1 + 1)]
    a0 = math.asin((brow - c.z) / r[2])
    zs += [c.z + r[2] * math.sin(a0 + (math.pi / 2 - a0) * k / n2) for k in range(1, n2 + 1)]
    rows, left, right = [], [], []
    for z in zs:
        h = 0.0
        if z < brow:
            t = (z - z_lo) / (brow - z_lo)
            h = (half - narrow * (1.0 - t) ** 2) * (1.0 - t ** 5) ** 0.5
        k = max(1e-4, abs(_dome_at(c, r, math.pi / 2, z).x - c.x))
        th0 = math.asin(min(0.95, h / k))
        row = [_dome_at(c, r, th0 + (TAU - 2 * th0) * j / n_c, z) for j in range(n_c + 1)]
        rows.append(row)
        if z <= brow:
            left.append(row[0])
            right.append(row[-1])
    bm = _grid_cloth(rows)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.0004)
    _outward(bm, lambda q: Vector(c))
    wb.add_bmesh(safe_thicken(bm, 0.006), mat, wfn)
    out = lambda q: q + (q - Vector((c.x, c.y, q.z))).normalized() * 0.003
    loop = [out(q) for q in left + right[::-1][1:] + rows[0][::-1][1:]]
    wb.add_bmesh(_tube(loop + loop[:1], 0.0040), trim, wfn)


def _oval_band(wb, c, r, z0, z1, mat, wfn, grow=0.006, thick=0.004, rim=None):
    rows = [[_dome_at(c, r, TAU * j / 80, z1 + (z0 - z1) * k / 3, grow) for j in range(80)] for k in range(4)]
    _sheet(wb, rows, mat, wfn, thick, closed=True, rim=rim or mat, rim_r=0.0024, centre=lambda q: Vector((c.x, c.y, q.z)))


def _neck_lames(wb, c, rx, ry, z_top, n, mat, trim, h=0.034, flare=0.012, arc=112.0, step=0.010):
    """Flared lames over the nape, each tucked under the one above, with rolled hems."""
    wfn = _chain_weights(["Head", "Neck"], [1.60, 1.54])
    for i in range(n):
        zt, grow = z_top - (h - 0.008) * i, step * i
        rows = []
        for k in range(5):
            v = k / 4
            g = grow + flare * v
            rows.append([Vector((c.x + math.sin(a) * (rx + g), c.y - math.cos(a) * (ry + g), zt - h * v))
                         for a in (math.pi + math.radians(arc) * (2 * j / 40 - 1) for j in range(41))])
        _sheet(wb, rows, trim if i % 2 else mat, wfn, 0.0045, rim=trim, rim_r=0.0028,
               centre=lambda q: Vector((c.x, c.y, q.z)))


def _crest_fin(wb, c, r, h, mat, wfn, a0=38.0, a1=150.0, t=0.009):
    """A curved crest along the middle of the skull, tapering into it at both ends."""
    n = 24
    low, high = [], []
    for k in range(n + 1):
        u = k / n
        a = math.radians(a0 + (a1 - a0) * u)
        g = h * math.sin(math.pi * u) ** 0.6
        low.append((-math.cos(a) * (r[1] - 0.003), math.sin(a) * (r[2] - 0.003)))
        high.append((-math.cos(a) * (r[1] + 0.005 + g), math.sin(a) * (r[2] + 0.005 + g)))
    rows = [[Vector((c.x + s * t / 2 * (1.0 if e == 0 else 0.45), c.y + q[0], c.z + q[1])) for q in line]
            for s, e, line in ((-1, 0, low), (-1, 1, high), (1, 1, high), (1, 0, low))]
    bm = _grid_cloth(rows)
    _outward(bm, lambda q: Vector((c.x, q.y, q.z - 0.01)))
    wb.add_bmesh(bm, mat, wfn)


def open_helmet(wb, mat=SILVER, trim=STEEL, cheeks=True, neck_guard=True, size=1.0, gold=None):
    """Covers the head, cheeks and neck and leaves the face open in one arch: a riveted brow
    band, ribs running up to the crown and a lamed neck guard."""
    c = HEAD_C + Vector((0, 0.004, 0.012))
    r = (0.098 * size, 0.114 * size, 0.108 * size)
    wfn, brow = _rigid("Head"), c.z + 0.030
    _open_skull(wb, c, r, mat, trim, c.z - 0.092, brow, 0.056, wfn)
    _oval_band(wb, c, r, brow - 0.002, brow + 0.018, gold or trim, wfn)
    for k in range(12):
        p = _dome_at(c, r, TAU * (k + 0.5) / 12, brow + 0.008, 0.0115)
        wb.add_bmesh(_sphere(0.0044, 0.0044, 0.0044, loc=tuple(p), u=10, v=7), mat, wfn)
    a0 = math.asin((brow + 0.018 - c.z) / r[2])
    for k in range(6):
        th = TAU * k / 6
        pts = [_dome_at(c, r, th, c.z + r[2] * math.sin(a0 + (math.pi / 2 - a0) * j / 14), 0.0055) for j in range(15)]
        pts[-1] = Vector((c.x, c.y, c.z + r[2] + 0.005))
        wb.add_bmesh(_tube(pts, 0.0040, seg=8), trim, wfn)
    if neck_guard:
        _neck_lames(wb, c, r[0] + 0.004, r[1] + 0.004, c.z - 0.040, 3, mat, trim)
    return c, r


def kettle_hat(wb, mat=SILVER, trim=STEEL):
    """A kettle hat turned from one piece: a dome that sweeps out into a sloping brim."""
    c, wfn = HEAD_C + Vector((0, 0.004, 0.022)), _rigid("Head")
    r = (0.101, 0.113, 0.098)
    prof = [(math.cos(math.pi / 2 * k / 16), math.sin(math.pi / 2 * k / 16) * r[2], 0.0) for k in range(16, -1, -1)]
    prof += [(1.0, -0.014, 0.001), (1.0, -0.022, 0.006), (1.0, -0.028, 0.018), (1.0, -0.033, 0.034),
             (1.0, -0.039, 0.052), (1.0, -0.046, 0.070)]
    rows = [[Vector((c.x + math.sin(a) * (r[0] * f + g), c.y - math.cos(a) * (r[1] * f + g), c.z + z))
             for a in (TAU * j / 80 for j in range(80))] for f, z, g in ((max(f, 0.012), z, g) for f, z, g in prof)]
    _sheet(wb, rows, mat, wfn, 0.0055, closed=True, rim=trim, rim_r=0.0046, top=False,
           centre=lambda q: Vector((c.x, c.y, c.z - 0.09)))
    cap = _sphere(0.010, 0.010, 0.005, loc=(c.x, c.y, c.z + r[2] + 0.004), u=16, v=8)
    wb.add_bmesh(cap, trim, wfn)
    _oval_band(wb, c, r, c.z - 0.010, c.z + 0.012, trim, wfn, grow=0.0065)
    _crest_fin(wb, c, r, 0.016, trim, wfn, a0=48, a1=150)
    # goggles pushed up on the dome, on their own strap
    _oval_band(wb, c, r, c.z + 0.026, c.z + 0.037, LEATHER, wfn, grow=0.0065, thick=0.003)
    for sgn in (1, -1):
        th, z = sgn * math.radians(22), c.z + 0.036
        p = _dome_at(c, r, th, z, 0.006)
        n = (p - Vector((c.x, c.y + 0.0, c.z - 0.012))).normalized()
        wb.add_bmesh(_along(_cyl(0.022, 0.020, 0.018, seg=28, loc=(0, 0, 0.007)), p, p + n), LEATHER, wfn)
        wb.add_bmesh(_along(_torus(0.0205, 0.0042, (0, 0, 0.016), seg=36, ring=8), p, p + n), mat, wfn)
        wb.add_bmesh(_along(_sphere(0.018, 0.018, 0.006, loc=(0, 0, 0.015), u=24, v=10), p, p + n), trim, wfn)


def _leaf(length, width, angle_deg, n=10):
    """The outline of a feather blade pointing along angle_deg in its plane."""
    a = math.radians(angle_deg)
    d, s = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    side = [(length * k / n, width * 0.5 * (0.35 + 0.65 * math.sin(math.pi * min(1.0, k / n * 1.25) ** 0.9 * 0.8)) * (1.0 - (k / n) ** 4))
            for k in range(n + 1)]
    pts = [(t, h) for t, h in side] + [(t, -h) for t, h in side[::-1][1:]]
    return [(d[0] * t + s[0] * h, d[1] * t + s[1] * h) for t, h in pts]


def crest_and_wings(wb, c, r, mat=SILVER, trim=STEEL, wing_len=0.10, crest_h=0.045, gold=None):
    """Three swept feather blades on each side of the helmet, fanned from one boss."""
    wfn = _rigid("Head")
    for sgn in (1, -1):
        root = _dome_at(c, r, sgn * math.radians(96), c.z + 0.040, 0.010)
        right = Vector((sgn * 0.66, 0.75, 0.0))
        for k, (ang, ln, wd) in enumerate(((66, 1.25, 0.034), (43, 1.05, 0.031), (20, 0.80, 0.027))):
            o = root + Vector((sgn * 0.0030 * (2 - k), 0, 0))
            wb.add_bmesh(_flat_plate(_leaf(wing_len * ln, wd, ang), o, right, (0, 0, 1), 0.0045),
                         mat if k % 2 == 0 else (gold or trim), wfn, flat=True)
        n = Vector((sgn, 0.0, 0.0))
        _rosette(wb, root + n * 0.004, n, 0.015, gold or trim, mat, wfn)


def plume(wb, start, mid, end, w0=0.05, w1=0.09, mat=CLOTH):
    """A horsehair tail: tapered strands that leave the finial together and fan as they fall."""
    a, b, d = Vector(start), Vector(mid), Vector(end)
    for k in range(11):
        s = (k - 5) / 5.0
        lift = 0.012 * math.cos(s * math.pi / 2)
        pts = []
        for i in range(19):
            t = i / 18 * (1.0 - 0.10 * abs(s) - 0.05 * (k % 2))
            q = a * (1 - t) ** 2 + (b * 2 - (a + d) * 0.5) * 2 * t * (1 - t) + d * t * t
            pts.append(q + Vector((s * (0.5 * w0 * 0.25 + 0.5 * w1 * t ** 1.3), 0, lift * math.sin(math.pi * min(1, t * 1.2)))))
        wb.add_bmesh(_taper(pts, lambda t: 0.0060 + 0.0075 * math.sin(math.pi * min(1.0, t)) ** 0.8 - 0.0045 * t ** 6, seg=8),
                     mat, _chain_weights(["Head", "Head"], [1.8, 1.6]))


def knight_helm(wb, mat=SILVER, trim=STEEL):
    """A knight's closed helm: a round skull with a crest, a pointed visor split by one eye slit,
    side pivots, a chin plate and lames over the nape."""
    c, wfn = HEAD_C + Vector((0.0, 0.004, 0.010)), _rigid("Head")
    r = (0.104, 0.118, 0.112)
    _open_skull(wb, c, r, mat, trim, c.z - 0.088, c.z + 0.052, 0.076, wfn, narrow=0.0)
    ctr = lambda q: Vector((c.x, c.y, q.z))

    def visor(z_top, z_bot, arc, grow0, grow1, beak0, beak1, shrink0, shrink1, n_r=10):
        rows, n = [], 48
        for k in range(n_r + 1):
            v = k / n_r
            row = []
            for j in range(n + 1):
                u = 2 * j / n - 1
                th = math.radians(arc) * u
                s = shrink0 + (shrink1 - shrink0) * v
                g = grow0 + (grow1 - grow0) * v
                nose = (beak0 + (beak1 - beak0) * v) * max(0.0, 1.0 - abs(u) * 1.15) ** 1.35
                row.append(Vector((c.x + math.sin(th) * (r[0] + g) * s, c.y - math.cos(th) * (r[1] + g) * s - nose,
                                   z_top + (z_bot - z_top) * v)))
            rows.append(row)
        return rows
    chin = visor(c.z - 0.060, c.z - 0.134, 104, 0.002, 0.002, 0.014, 0.004, 0.90, 0.76)
    _sheet(wb, chin, mat, wfn, 0.0055, rim=trim, rim_r=0.0034, centre=ctr)
    upper = visor(c.z + 0.064, c.z + 0.021, 92, 0.007, 0.012, 0.004, 0.030, 0.98, 1.0, 6)
    lower = visor(c.z + 0.008, c.z - 0.080, 92, 0.012, 0.008, 0.034, 0.014, 1.0, 0.90)
    for rows in (upper, lower):
        _sheet(wb, rows, mat, wfn, 0.0055, rim=trim, rim_r=0.0036, centre=ctr)
    for sgn in (1, -1):
        for k in range(4):                                # breathing slots on both cheeks
            j = 24 + sgn * (5 + 3 * k)
            pts = [lower[i][j] + (lower[i][j] - ctr(lower[i][j])).normalized() * 0.0052 for i in range(4, 8)]
            _ridge(wb, pts, 0.0026, trim, wfn)
        p = Vector((c.x + sgn * (r[0] + 0.014), c.y - 0.004, c.z + 0.014))
        _rosette(wb, p, Vector((sgn, 0, 0)), 0.021, trim, mat, wfn)
    _crest_fin(wb, c, r, 0.020, trim, wfn, a0=48, a1=156)
    _neck_lames(wb, c, r[0] + 0.004, r[1] + 0.004, c.z - 0.050, 3, mat, trim, arc=80)


def mirror_plate(wb, mat=SILVER, rim=STEEL, z=1.30, r=0.058, gold=None):
    """The round chest 'mirror': a polished dome in a rolled ring, with a small centre boss."""
    p, n, up, sd = _torso_wrap().basis(0.0, z, LAYER["scale"] + 0.013)
    fw, edge = _fixed(follow_torso(), p), gold or rim
    wb.add_bmesh(_along(_cyl(r, r, 0.010, seg=48), p, p + n), rim, fw)
    wb.add_bmesh(_along(_sphere(r * 0.92, r * 0.92, 0.016, loc=(0, 0, 0.003), u=48, v=16), p, p + n), mat, fw)
    wb.add_bmesh(_along(_torus(r, 0.0052, (0, 0, 0.005), seg=56, ring=10), p, p + n), edge, fw)
    wb.add_bmesh(_along(_torus(r * 0.50, 0.0026, (0, 0, 0.0165), seg=40, ring=8), p, p + n), edge, fw)
    wb.add_bmesh(_along(_sphere(r * 0.24, r * 0.24, 0.008, loc=(0, 0, 0.018), u=24, v=10), p, p + n), edge, fw)


# ── the Advisor: a lean hooded assassin, cut from clean cloth grids ──────────
def _lerp_curve(curve, z):
    """A smooth curve through [(z, value), ...] sorted by z (cubic, no flat spots at the points)."""
    if z <= curve[0][0]:
        return curve[0][1]
    if z >= curve[-1][0]:
        return curve[-1][1]
    k = next(i for i in range(len(curve) - 1) if z <= curve[i + 1][0])

    def slope(i):
        a, b = curve[max(i - 1, 0)], curve[min(i + 1, len(curve) - 1)]
        return (b[1] - a[1]) / (b[0] - a[0])
    (za, a), (zb, b) = curve[k], curve[k + 1]
    h, u = zb - za, (z - za) / (zb - za)
    return ((1 + 2 * u) * (1 - u) ** 2 * a + u * (1 - u) ** 2 * h * slope(k)
            + u * u * (3 - 2 * u) * b + u * u * (u - 1) * h * slope(k + 1))


def _grid_cloth(rows, closed=False, uv=3.0):
    """A cloth sheet through rows of points (one face per cell, UVs in metres * uv)."""
    bm = bmesh.new()
    vs = [[bm.verts.new(q) for q in row] for row in rows]
    layer = bm.loops.layers.uv.new("UVMap")
    n = len(rows[0])
    for r in range(len(rows) - 1):
        for c in range(n if closed else n - 1):
            d = (c + 1) % n
            f = bm.faces.new((vs[r][c], vs[r][d], vs[r + 1][d], vs[r + 1][c]))
            for lp, (i, j) in zip(f.loops, ((r, c), (r, c + 1), (r + 1, c + 1), (r + 1, c))):
                lp[layer].uv = (j * 0.02 * uv, -Vector(rows[i][j % n]).z * uv)
    bm.normal_update()
    return bm


def _tube(points, radius, seg=8):
    """A round cord through `points` (hems, piping)."""
    pts = [Vector(q) for q in points]
    rows = []
    for i, q in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        a = t.cross(Vector((0, 0, 1)) if abs(t.z) < 0.9 else Vector((0, 1, 0))).normalized()
        b = t.cross(a)
        rows.append([q + (a * math.cos(k) + b * math.sin(k)) * radius
                     for k in (2 * math.pi * j / seg for j in range(seg))])
    return _grid_cloth(rows, closed=True)


def _outward(bm, centre):
    """Face a cloth sheet away from `centre` (a function of the point), so thickness grows out."""
    bm.normal_update()
    score = sum(f.normal.dot(f.calc_center_median() - centre(f.calc_center_median())) * f.calc_area()
                for f in bm.faces)
    if score < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.normal_update()
    return bm


def _smooth_grid(rows, times=2, wrap=False):
    """Relax a grid of points sideways (along each row), ends kept."""
    for _ in range(times):
        for row in rows:
            n = len(row)
            old = [Vector(q) for q in row]
            for c in range(n):
                if wrap or 0 < c < n - 1:
                    row[c] = old[c] * 0.5 + (old[(c - 1) % n] + old[(c + 1) % n]) * 0.25
    return rows


def assassin_hood(wb, mat=CLOTH, hem=STEEL):
    """A close, deep hood: rings around the head whose front is left open in one clean arch
    from the throat to the brow. The brow reaches past the face, so the eyes sit in shadow."""
    rx = [(1.490, 0.080), (1.503, 0.108), (1.530, 0.100), (1.57, 0.088), (1.65, 0.093), (1.74, 0.090)]
    fr = [(1.490, 0.080), (1.503, 0.106), (1.530, 0.100), (1.57, 0.101), (1.65, 0.120), (1.74, 0.136)]
    bk = [(1.490, 0.080), (1.503, 0.110), (1.530, 0.104), (1.57, 0.097), (1.65, 0.112), (1.74, 0.130)]
    z0, z1, z_dome, n_r, n_c = 1.490, 1.862, 1.740, 48, 72
    lo, brow = 1.553, 1.806                               # the opening runs between these heights
    rows, edge_l, edge_r = [], [], []
    for r in range(n_r + 1):
        k = r / n_r
        if k < 0.55:                                      # sides, then a round crown
            z, dome = z0 + (z_dome - z0) * k / 0.55, 1.0
        else:
            a_ = (k - 0.55) / 0.45 * math.pi / 2
            z, dome = z_dome + (z1 - z_dome) * math.sin(a_), max(0.004, math.cos(a_))
        half = 0.0
        if lo < z < brow:
            t = (z - lo) / (brow - lo)
            half = 0.060 * (math.sin(math.pi * t ** 0.80) ** 0.62)
        a, f, b = (_lerp_curve(q, z) * dome for q in (rx, fr, bk))
        th0 = math.asin(min(0.92, half / max(a, 1e-4)))
        row = []
        for c in range(n_c + 1):
            th = th0 + (2 * math.pi - 2 * th0) * c / n_c
            sx, cy = math.sin(th), math.cos(th)
            # the crown is pinched along the middle (a sewn ridge, not a ball)
            pin = 1.0 - 0.30 * (1.0 - dome) * abs(sx)
            # gathered cloth: rolls around the neck, soft folds fanning out from the throat
            low = max(0.0, min(1.0, (1.62 - z) / 0.09))
            roll = 1.0 + low * (0.055 * math.sin((z - 1.49) * 125.0 + 1.3 * cy) + 0.020 * math.sin(5 * th + z * 40))
            sag = 0.014 * max(0.0, -cy) * math.sin(max(0.0, min(1.0, (z - 1.60) / 0.16)) * math.pi)
            row.append(Vector((sx * a * pin * roll, 0.010 - cy * ((f if cy > 0 else b) * roll + sag), z + 0.014 * max(0.0, cy) * dome * max(0.0, k - 0.35))))
        rows.append(row)
        if half > 0:
            edge_l.append(row[0])
            edge_r.append(row[-1])
    bm = _grid_cloth(rows)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.0008)
    _outward(bm, lambda q: Vector((0, 0.01, 1.69)))
    wfn = _chain_weights(["Head", "Neck", "Chest"], [1.62, 1.565, 1.510])
    wb.add_bmesh(safe_thicken(bm, 0.006), mat, wfn)
    loop = edge_l + edge_r[::-1] + edge_l[:1]             # a fine cord around the opening
    wb.add_bmesh(_tube(loop, 0.0032), hem, wfn)


def shoulder_mantle(wb, mat=LEATHER, trim=STEEL, clasp=SILVER):
    """A short mantle: from the neck over both shoulders, pointed at the chest and between the
    shoulder blades. Over the arms it ends on top of the arm, so it folds down with it."""
    n_r, n_c = 14, 72
    rows = []
    for r in range(n_r + 1):
        v = r / n_r
        row = []
        for c in range(n_c):
            th = 2 * math.pi * c / n_c
            sx, cy = math.sin(th), math.cos(th)
            side = abs(sx) ** 1.8
            hem = 1.375 - 0.045 * max(0.0, 1.0 - abs(sx) * 2.4) + (1.487 - 1.375) * side   # dips front / back
            x = sx * (0.080 + (0.212 - 0.080) * v ** 0.85)
            y = 0.010 - cy * (0.082 + (0.150 - 0.082) * v ** 0.7)
            z = 1.545 + (hem - 1.545) * v ** 1.15
            row.append(Vector((x, y, z)))
        rows.append(row)
    bm = _grid_cloth(rows, closed=True)
    _outward(bm, lambda q: Vector((q.x * 0.6, 0.01, 1.36)))
    off = LAYER["plate"] + 0.022
    inner = [v for v in bm.verts if not v.is_boundary]
    for _ in range(8):                                    # settle on the body like cloth
        conform(bm, off, 0.016)
        new = {v: v.co * 0.5 + sum((e.other_vert(v).co for e in v.link_edges), Vector()) / len(v.link_edges) * 0.5
               for v in inner}
        for v, q in new.items():
            v.co = q
    conform(bm, off, 0.006)                               # the hem lies close, it doesn't wing out
    ring = [v for v in bm.verts if v.is_boundary]
    for _ in range(6):
        new = {v: v.co * 0.5 + sum((e.other_vert(v).co for e in v.link_edges if e.is_boundary), Vector()) * 0.25
               for v in ring}
        for v, q in new.items():
            v.co = q
    bm.verts.ensure_lookup_table()
    rim = [bm.verts[n_r * n_c + c].co.copy() for c in range(n_c)]

    def wfn(co):
        """Chest -> collarbone -> upper arm, blended by distance from the spine: an even fold
        over the shoulder joint (the skin's own weights jump at the armpit and crumple cloth)."""
        def ramp(a, b):
            t = min(1.0, max(0.0, (abs(co.x) - a) / (b - a)))
            return t * t * (3.0 - 2.0 * t)
        side = "L" if co.x > 0 else "R"
        arm = 0.80 * ramp(0.10, 0.215)
        clav = (1.0 - arm) * 0.6 * ramp(0.03, 0.14)
        return [q for q in (("Chest", 1.0 - arm - clav), (f"Clavicle_{side}", clav), (f"UpperArm_{side}", arm))
                if q[1] > 1e-3]
    bm.normal_update()
    wb.add_bmesh(safe_thicken(bm, 0.0045), mat, wfn)
    wb.add_bmesh(_tube(rim + rim[:1], 0.0035), trim, wfn)
    p = _on_surface((0.0, -0.12, 1.485), off + 0.008)     # one round clasp at the throat
    n = _surface_frame(p)[1]
    wb.add_bmesh(_along(_cyl(0.021, 0.018, 0.008, seg=28, loc=(0, 0, 0.004)), p, p + n), clasp, follow_point(p))
    wb.add_bmesh(_sphere(0.009, 0.009, 0.009, loc=tuple(p + n * 0.008), u=14, v=10), CRIMSON, follow_point(p))


def draped_cape(wb, mat=VELVET_BLACK, z_top=1.480, z_end=0.36, w_top=0.18, w_bot=0.64, folds=5, lift=0.011, hem=None, fall=0.035):
    """A cape that is worn, not hung behind: it starts on top of the shoulders (under the
    mantle), lies on the back and falls straight from its furthest point. The part on the back
    has the torso's own skinning and hands over smoothly to the cape bones, so no pose opens a
    gap between the shoulders and the cloth."""
    bvh = _BODY["bvh"]
    n_r, n_c = 30, 28
    off = LAYER["plate"] + lift
    grid = []
    for c in range(n_c + 1):
        u = -1.0 + 2.0 * c / n_c
        col, y = [], None
        for r in range(n_r + 1):
            v = r / n_r
            z = z_top + (z_end - z_top) * v
            x = u * 0.5 * (w_top + (w_bot - w_top) * v ** 0.6)
            hit = bvh.ray_cast(Vector((min(0.15, max(-0.15, x)), 0.6, z)), Vector((0, -1, 0)), 0.7)
            skin = hit[0].y + off if hit[0] is not None else None
            if y is None:
                y = skin if skin is not None else 0.06
            else:                                         # falls straight, never back in
                y = max(y + fall * (z_top - z_end) / n_r, skin if skin is not None else -1.0)
            col.append(Vector((x, y, z)))
        grid.append(col)
    rows = _smooth_grid([[grid[c][r] for c in range(n_c + 1)] for r in range(n_r + 1)], 5)
    for r, row in enumerate(rows):
        v = r / n_r
        k = max(0.0, v - 0.16) / 0.84
        for c, q in enumerate(row):
            u = -1.0 + 2.0 * c / n_c
            q.y += 0.024 * k * (1.0 + math.cos(u * math.pi * folds))      # folds only stand outward
            q.y -= 0.035 * k * u * u                                       # sides curl in around the body
            q.z -= 0.050 * k ** 4 * (1.0 - abs(u))                         # a slightly pointed hem
    bm = _grid_cloth(rows)
    _outward(bm, lambda q: q - Vector((0, 1, 0)))
    skin_w = follow_torso()
    chain = _chain_weights(["Jig_Cape_01", "Jig_Cape_02", "Jig_Cape_03"], [1.12, 0.80, 0.46])

    def wfn(co):
        t = min(1.0, max(0.0, (1.40 - co.z) / 0.26))
        t = t * t * (3.0 - 2.0 * t)
        acc = {}
        for part, k in ((skin_w(co), 1.0 - t), (chain(co), t)):
            for name, w in part:
                if w * k > 1e-3:
                    acc[name] = acc.get(name, 0.0) + w * k
        best = sorted(acc.items(), key=lambda q: -q[1])[:4]
        tot = sum(w for _n, w in best)
        return [(n, w / tot) for n, w in best]
    if hem:                                               # a rolled cord along the collar and sides
        side_l, side_r = [r[0] for r in rows], [r[-1] for r in rows]
        wb.add_bmesh(_tube(side_l[::-1] + rows[0][1:-1] + side_r, 0.0042), hem, wfn)
    wb.add_bmesh(safe_thicken(bm, 0.005), mat, wfn)


def dragon_cape(armature, col):
    """The Dragon's red cape, cut like the Advisor's so it lies on the shoulders (over the
    scales). Uses the materials that came in with its outfit."""
    mats = {m.name: m for m in bpy.data.materials}
    wb = WardrobeBuilder("queen", None, mats)
    draped_cape(wb, "PH_Cloth_VelvetRed", z_top=1.495, z_end=0.30, w_top=0.30, w_bot=0.84, lift=0.046, hem=GOLD, fall=0.17)
    return wb.build_object("Queen_Cape", armature, col)


def coat_tails(wb, mat=CLOTH, trim=STEEL, z_top=1.005):
    """Split coat-tails: two narrow front panels and two longer back ones. Each hangs from the
    waist, clears the hip under it and swings with its own thigh, so legs never cut through."""
    bvh = _BODY["bvh"]
    n_r, n_c = 18, 12
    for sgn, share in ((1.0, 1.0), (-1.0, 0.0)):
        for a0, a1, z_mid, tip, layer, thigh in ((14, 84, 0.60, 0.07, 0.012, 1.0), (74, 176, 0.57, 0.07, 0.007, 0.92)):
            cols = []
            for c in range(n_c + 1):
                u = c / n_c
                col, rad = [], 0.0
                for r in range(n_r + 1):
                    v = r / n_r
                    mid = 0.5 * (a0 + a1)
                    th = math.radians(mid + (a0 + (a1 - a0) * u - mid) * (1.0 - 0.20 * v))   # tapers down
                    d = Vector((sgn * math.sin(th), -math.cos(th), 0.0))
                    z_bot = z_mid - tip * (1.0 - abs(2.0 * u - 1.0))
                    z = z_top + (z_bot - z_top) * v
                    o = Vector((0.0, 0.01, z))
                    hit = bvh.ray_cast(o + d * 0.5, -d, 0.5)
                    if hit[0] is not None:
                        rad = max(rad, 0.5 - hit[3] + LAYER["plate"] + layer)
                    rad += 0.0016
                    col.append(o + d * rad)
                cols.append(col)
            rows = _smooth_grid([[cols[c][r] for c in range(n_c + 1)] for r in range(n_r + 1)], 4)
            bm = _grid_cloth(rows)
            _outward(bm, lambda q: Vector((0, 0.01, q.z)))
            wfn = _tasset_w(z_top - 0.02, share, thigh=thigh, hinge=0.10)
            wb.add_bmesh(safe_thicken(bm, 0.0045), mat, wfn)
            out = [(q.co if hasattr(q, "co") else q) for q in
                   [row[0] for row in rows] + rows[-1][1:-1] + [row[-1] for row in rows][::-1]]
            wb.add_bmesh(_tube(out, 0.0024, seg=6), trim, wfn)


def waist_sash(wb, mat=CRIMSON, strap=LEATHER, buckle=SILVER):
    """A crimson sash wound twice round the waist, a slim belt over it and two tails in front."""
    for z, h, lift in ((1.052, 0.050, 0.008), (1.012, 0.050, 0.012)):
        wb.add_bmesh(layered(_band_sheet(z, h), LAYER["plate"] + lift, 0.005, 0.004), mat, follow_torso())
    wb.add_bmesh(layered(_band_sheet(1.030, 0.024), LAYER["plate"] + 0.019, 0.004, 0.003), strap, follow_torso())
    p = _on_surface((0.0, -0.2, 1.030), LAYER["plate"] + 0.026)
    n = _surface_frame(p)[1]
    ring = _along(_torus(0.024, 0.0048, (0, 0, 0), seg=36, ring=8), p, p + n)
    wb.add_bmesh(ring, buckle, follow_point(p))
    bvh = _BODY["bvh"]
    for x0, w, z_end, lift in ((0.016, 0.060, 0.60, 0.022), (-0.020, 0.050, 0.70, 0.017)):
        rows, y = [], 0.0
        for r in range(15):
            v = r / 14
            z = 1.005 + (z_end - 1.005) * v
            hit = bvh.ray_cast(Vector((x0, -0.6, z)), Vector((0, 1, 0)), 0.7)
            if hit[0] is not None:
                y = min(y, hit[0].y - LAYER["plate"] - lift)
            rows.append([Vector((x0 + (u - 0.5) * w * (0.8 + 0.35 * v), y - 0.004 * math.cos((u - 0.5) * 9) * v,
                                 z - 0.030 * (v ** 6) * u)) for u in (i / 6 for i in range(7))])
        bm = _outward(_grid_cloth(rows), lambda q: q + Vector((0, 1, 0)))
        wb.add_bmesh(safe_thicken(bm, 0.004), mat, _tasset_w(0.985, 0.5, thigh=0.85, hinge=0.12))


def assassin_vest(wb, mat=LEATHER, trim=STEEL):
    """A fitted leather vest with a stitched front and one slim strap across the chest."""
    wb.add_bmesh(layered(_torso_sheet(1.00, 1.50), LAYER["plate"] - 0.002, 0.005, FIT_SLACK), mat, follow_torso())
    for x in (-0.012, 0.012):                             # the front closure
        pts = [_on_surface((x, -0.25, 1.06 + 0.30 * i / 16), LAYER["plate"] + 0.004) for i in range(17)]
        ys = [q.y for q in pts]                           # a straight, even seam (depth smoothed)
        for _ in range(6):
            ys = [min(ys[i], (ys[max(i - 1, 0)] + ys[i] + ys[min(i + 1, 16)]) / 3) for i in range(17)]
        pts = [Vector((x, ys[i], 1.06 + 0.30 * i / 16)) for i in range(17)]
        wb.add_bmesh(_tube(pts, 0.0022, seg=6), trim, follow_torso())
    strap = _diag_band((0, 0, 1.24), 38, 0.030, z_lo=1.03, z_hi=1.52)
    wb.add_bmesh(layered(strap, LAYER["plate"] + 0.006, 0.004), mat, follow_torso())


# ── the pieces ───────────────────────────────────────────────────────────────
def _finial(wb, p, h):
    """A turned spike on a round foot, at the crown of a helmet."""
    w = _rigid("Head")
    wb.add_bmesh(_sphere(0.020, 0.020, 0.009, loc=tuple(p), u=24, v=10), STEEL, w)
    wb.add_bmesh(_taper([p + Vector((0, 0, h * k / 12)) for k in range(13)],
                        lambda t: 0.0115 * (1 - t) ** 1.3 + 0.0016, seg=16), STEEL, w)


def build_soldier(wb):
    """Medium coverage: torso, shoulders, forearms, shins and head are plated."""
    cuirass(wb, z0=1.12, z1=1.47, faulds=3)
    gorget(wb)
    belt(wb, z=0.99)
    plate_skirt(wb, z_top=0.985, z_bot=0.74, n=7, back=False)
    for s in ("L", "R"):
        pauldron(wb, s, lames=2)
    vambraces(wb)
    greaves(wb)
    open_helmet(wb, cheeks=True, neck_guard=True)
    _finial(wb, HEAD_C + Vector((0, 0.004, 0.120)), 0.052)


def build_advisor(wb):
    """A lean hooded assassin: a face wrap in the shadow of a deep hood, a short mantle over a
    fitted leather vest, a crimson sash, split coat-tails and a cape that lies on the shoulders."""
    ninja_hood(wb, wrap_only=True)
    assassin_vest(wb)
    draped_cape(wb)
    shoulder_mantle(wb)
    assassin_hood(wb)
    waist_sash(wb)
    coat_tails(wb)
    vambraces(wb, mat=STEEL, trim=SILVER, length=0.20)
    boots(wb, top=0.42)


def build_horse(wb):
    """Light coverage under a heavy cloak; the pauldrons ride OVER the cloak."""
    cuirass(wb, z0=1.14, z1=1.46)
    scale_mail(wb, 1.02, 1.14, rows=3, cols=30)
    belt(wb)
    for s in ("L", "R"):
        pauldron(wb, s, lames=2)
    vambraces(wb, length=0.20)
    greaves(wb, knee=True)
    knight_helm(wb)


def build_elephant(wb):
    """Light: a 3D scale vest, bracers and a quiver; a straw hat."""
    scale_mail(wb, 1.06, 1.42, rows=7, cols=30, arc=1.0, back_top=1.53)   # closed, up to the neck at the back
    belt(wb, mat=LEATHER, buckle=SILVER, width=0.08)
    for s in ("L", "R"):
        pauldron(wb, s, lames=1)
    vambraces(wb, length=0.17)
    boots(wb)
    # a conical straw hat with silver trim
    c = HEAD_C + Vector((0, 0.004, 0.0))
    conical_straw_hat(wb, c)
    for sgn in (1, -1):                                   # a beaded chin cord along the jaw
        pts = [_on_surface((sgn * (0.090 - 0.078 * t ** 1.5), 0.0 - 0.085 * t, 1.725 - 0.118 * t ** 0.8), 0.0045)
               for t in (i / 20 for i in range(21))]
        wb.add_bmesh(_tube(pts, 0.0022, seg=6), LEATHER, _rigid("Head"))
        for i in range(2, 21, 3):
            wb.add_bmesh(_sphere(0.0062, 0.0062, 0.0062, loc=tuple(pts[i]), u=12, v=8), SILVER if i % 2 else STEEL,
                         _rigid("Head"))
    quiver(wb)


def build_cannon(wb):
    """Medium coverage; the left (bracing) shoulder carries more lames, a bandolier of shells."""
    cuirass(wb, z0=1.12, z1=1.47, faulds=3)
    gorget(wb, lift=0.007)                                # over the bandolier
    belt(wb)
    pauldron(wb, "L", lames=3)
    pauldron(wb, "R", lames=1)
    vambraces(wb)
    greaves(wb)
    kettle_hat(wb)
    at = _strap(wb, (0, 0, 1.33), 42, 0.042, LAYER["plate"] + PLATE + 0.006, LEATHER, under=0.016)
    for i in range(6):                                    # shells in loops down the chest
        p, n, along = at(math.radians(52 + 15 * i), LAYER["plate"] + PLATE + 0.020)
        fw = _fixed(follow_torso(), p)
        wb.add_bmesh(_along(_cyl(0.0088, 0.0088, 0.046, seg=20), p, p + along), SILVER, fw)
        wb.add_bmesh(_along(_sphere(0.0088, 0.0088, 0.011, loc=(0, 0, 0.023), u=20, v=10), p, p + along), SILVER, fw)
        wb.add_bmesh(_along(_cyl(0.0102, 0.0102, 0.004, seg=20, loc=(0, 0, -0.024)), p, p + along), STEEL, fw)
        wb.add_bmesh(_along(_cyl(0.0104, 0.0104, 0.016, seg=20, loc=(0, 0, -0.004)), p, p + along), LEATHER, fw)


def quiver(wb):
    """A quiver slung across the back over the scales, from the left hip up to the right
    shoulder: silver rims, arrows standing out of its mouth, held by the strap it hangs from."""
    w = _torso_wrap()
    clear = LAYER["scale"] + 0.020 + 0.043
    p0, p1 = w.at(math.radians(158), 1.05, clear), w.at(math.radians(208), 1.41, clear)
    d = (p1 - p0).normalized()
    ride = _fixed(follow_torso(), w.at(math.pi, 1.27))
    ln = (p1 - p0).length
    wb.add_bmesh(_along(_cyl(0.038, 0.047, ln, seg=36, loc=(0, 0, ln / 2)), p0, p1), LEATHER, ride)
    wb.add_bmesh(_along(_sphere(0.038, 0.038, 0.016, loc=(0, 0, 0), u=32, v=12), p0, p1), SILVER, ride)
    for t, rr in ((0.0, 0.0385), (0.24, 0.0410), (0.76, 0.0455), (1.0, 0.0475)):
        q = p0 + (p1 - p0) * t
        wb.add_bmesh(_along(_torus(rr, 0.0042, (0, 0, 0), seg=44, ring=8), q, q + d), SILVER, ride)
    wb.add_bmesh(_along(_cyl(0.044, 0.044, 0.004, seg=36), p1 - d * 0.012, p1), CLOTH, ride)     # dark inside
    side = d.cross(Vector((0, 1, 0))).normalized()
    out = side.cross(d).normalized()
    for k in range(7):                                    # one arrow in the middle, six around it
        a, rad = TAU * k / 6, 0.0 if k == 6 else 0.025
        off = side * math.cos(a) * rad + out * math.sin(a) * rad
        a0, a1 = p1 - d * 0.06 + off, p1 + d * (0.120 + 0.016 * (k % 3)) + off * 1.35
        dd = (a1 - a0).normalized()
        wb.add_bmesh(_along(_cyl(0.0028, 0.0028, (a1 - a0).length, seg=10, loc=(0, 0, (a1 - a0).length / 2)), a0, a1), STEEL, ride)
        for f in range(3):
            fa = a + TAU * f / 3
            fv = (side * math.cos(fa) + out * math.sin(fa)).normalized()
            wb.add_bmesh(_flat_plate(((0.0, 0.0), (0.011, 0.012), (0.011, 0.046), (0.0, 0.054)), a1 - dd * 0.060, fv, dd, 0.0014),
                         STRAW, ride)
    at = _strap(wb, (0, 0, 1.33), -42, 0.032, LAYER["scale"] + 0.019, LEATHER)
    p, n, along = at(math.radians(78), LAYER["scale"] + 0.024)     # a small buckle on the chest
    wb.add_bmesh(_along(_torus(0.017, 0.0032, (0, 0, 0), seg=32, ring=8), p, p + n), SILVER, _fixed(follow_torso(), p))


def _spear_general(wb, ornate: bool):
    gold = GOLD if ornate else None
    # 3D scale mail chest (gold chevrons on the General), mirror plates, belt
    scale_mail(wb, 1.10, 1.46, rows=8 if ornate else 7, cols=28 if ornate else 26, arc=1.0,
               alt=gold, alt_rule=(lambda r, c: (c + r) % 7 == 0 or (c - r) % 7 == 0) if ornate else None)
    mirror_plate(wb, z=1.33, r=0.056 if ornate else 0.050, gold=gold)
    if ornate:
        mirror_plate(wb, z=1.17, r=0.038, gold=gold)
    gorget(wb, trim=gold or STEEL)
    belt(wb, z=1.04, mat=LEATHER, buckle=gold or SILVER, width=0.08, studs=gold or SILVER)
    cuirass(wb, z0=0.96, z1=1.08, back=True, faulds=0, gold=gold, ridge=False)       # belly band
    front_tasset(wb, z_top=0.97, z_bot=0.44 if ornate else 0.48, w=0.18 if ornate else 0.16, gold=gold)
    plate_skirt(wb, z_top=0.98, z_bot=0.64, n=10 if ornate else 8, back=True, front_gap=0.42,
                trim=gold or STEEL, flare=1.12)
    for s in ("L", "R"):
        pauldron(wb, s, lames=3, boss=True, scales=True, spike=ornate, gold=gold)
    vambraces(wb, length=0.22, gold=gold)
    greaves(wb, gold=gold)
    if ornate:
        kabuto(wb, gold=GOLD)
        oni_mask(wb)
    else:
        c, r = open_helmet(wb, cheeks=True, neck_guard=True, size=1.02)
        crest_and_wings(wb, c, r, wing_len=0.105)
        _finial(wb, Vector((0, c.y, c.z + r[2])), 0.060)
        plume(wb, (0, c.y + 0.002, c.z + r[2] + 0.050), (0, c.y + 0.15, c.z + r[2] + 0.085),
              (0, c.y + 0.29, c.z - 0.02), 0.045, 0.085, STEEL)
        wb.add_bmesh(_torus(0.010, 0.0042, (0, c.y, c.z + r[2] + 0.048), seg=24, ring=8), SILVER, _rigid("Head"))


def build_chariot(wb):
    _spear_general(wb, ornate=False)


def build_general(wb):
    _spear_general(wb, ornate=True)


BUILDERS = {
    "soldier": build_soldier, "advisor": build_advisor, "horse": build_horse, "cannon": build_cannon,
    "elephant": build_elephant, "chariot": build_chariot, "general": build_general,
}


def build_armor_outfit(piece: str, morph, armature: bpy.types.Object, col: bpy.types.Collection):
    register_materials()
    mats = W.ensure_materials()
    wb = WardrobeBuilder(piece, morph, mats)
    BUILDERS[piece](wb)
    return wb.build_object(f"{piece.capitalize()}_Outfit", armature, col)


def hide_covered_body(body: bpy.types.Object, outfits, reach=0.05, z_max=1.55) -> int:
    """Delete body faces that sit under the clothing / plates (rest pose): a vertex is
    covered when a ray along its normal hits the outfit within `reach`. Covered skin can
    never poke through in motion if it is not there. The head (above z_max) is kept,
    and one ring of covered faces next to bare skin too, so no seam opens at hems."""
    from mathutils.bvhtree import BVHTree
    verts, polys = [], []
    for o in outfits:
        off = len(verts)
        verts += [v.co.copy() for v in o.data.vertices]
        polys += [tuple(off + i for i in p.vertices) for p in o.data.polygons]
    if not polys:
        return 0
    bvh = BVHTree.FromPolygons(verts, polys)
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.normal_update()
    dl = bm.verts.layers.deform.active
    thigh = {g.index for g in body.vertex_groups if g.name.startswith("Thigh_")}
    covered = set()
    for v in bm.verts:
        if v.co.z > z_max:
            continue
        if dl is not None and sum(w for g, w in v[dl].items() if g in thigh) > 0.25:
            continue                     # thigh skin slides out from under belts and hip plates
        hit = bvh.ray_cast(v.co + v.normal * 0.002, v.normal, reach)
        if hit[0] is not None:
            covered.add(v)
    edge = {v for v in covered if any(e.other_vert(v) not in covered for e in v.link_edges)}
    inner = covered - edge
    gone = [f for f in bm.faces if all(v in inner for v in f.verts)]
    bmesh.ops.delete(bm, geom=gone, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(body.data)
    bm.free()
    body.data.update()
    print(f"  {body.name}: removed {len(gone)} hidden faces under the outfit")
    return len(gone)


NECK_LINE = (1.596, 0.33)   # suit collar: z at the neck's centre, rise toward the nape (per m of y)
WRIST_X = 0.688              # suit cuffs, just short of the hands


def paint_suit(body: bpy.types.Object) -> int:
    """The black suit IS the body: paint the body's own faces with the black cloth material
    everywhere except the head, the hands and the feet (inside the boots). No separate layer,
    so nothing can ever sit between the suit and the skin; the plates sit on the body directly."""
    register_materials()
    mats = W.ensure_materials()
    cloth = mats.get(CLOTH) or bpy.data.materials.get(CLOTH)
    me = body.data
    if cloth.name not in [m.name for m in me.materials if m]:
        me.materials.append(cloth)
    slot = [m.name if m else "" for m in me.materials].index(cloth.name)
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    # clean, straight seams (the weights are interpolated onto the new edge vertices):
    # a collar line just under the jaw, higher at the nape, and a cuff at each wrist
    neck_co, neck_no = Vector((0, 0, NECK_LINE[0])), Vector((0, -NECK_LINE[1], 1)).normalized()
    for co, no in ((neck_co, neck_no), ((WRIST_X, 0, 0), (1, 0, 0)), ((-WRIST_X, 0, 0), (-1, 0, 0))):
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=co, plane_no=no,
                               dist=1e-5)
    n = 0
    for f in bm.faces:
        c = f.calc_center_median()
        head = (c - neck_co).dot(neck_no) > 0 and abs(c.x) < 0.2
        hands = abs(c.x) > WRIST_X
        feet = c.z < 0.28
        for lp in f.loops:                       # a simple projection so the weave tiles over the body
            co = lp.vert.co
            lp[uv].uv = (co.x * 3.0 + co.y * 2.0, co.z * 3.0)
        if not (head or hands or feet):
            f.material_index = slot
            n += 1
    bm.to_mesh(me)
    bm.free()
    me.update()
    print(f"  {body.name}: {n} faces painted as the black suit")
    return n
