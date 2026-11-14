"""AAA character wardrobes, Poly Haven props/fabrics, and secondary jiggle rigging.

Builds per-piece layered garments (capes, trench/scholar coats, wide sleeves,
tassets, fitted armored boots, headgear, belt gear, glowing lantern/rune cores)
and decimated Poly Haven 3D assets directly rigged onto the 54 core bones plus
19 shared ``Jig_*`` secondary bones in ``XQ_Armature``.
"""

from __future__ import annotations

import math
import os

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

from xq_common import ASSETS, deselect_all, link

TEX_DIR = os.path.join(ASSETS, "textures", "polyhaven")

# Canonical material specs used when creating clean glTF-compatible PBR shaders.
_PH_PBR_SPECS = {
    "PH_Cloth_VelvetRed": dict(
        base=(0.55, 0.06, 0.09), rough=0.82, metal=0.0, sheen=0.9,
        diff="velour_velvet_Diffuse_1k.png",
        norm="velour_velvet_nor_gl_1k.png",
        rgh="velour_velvet_Rough_1k.png",
    ),
    "PH_Cloth_Jacquard": dict(
        base=(0.68, 0.14, 0.18), rough=0.68, metal=0.04, sheen=0.65,
        diff="quatrefoil_jacquard_fabric_Diffuse_1k.png",
        norm="quatrefoil_jacquard_fabric_nor_gl_1k.png",
        rgh="quatrefoil_jacquard_fabric_Rough_1k.png",
    ),
    "PH_Cloth_FloralBlack": dict(
        base=(0.24, 0.25, 0.30), rough=0.72, metal=0.02, sheen=0.45,
        diff="floral_jacquard_Diffuse_1k.png",
        norm="floral_jacquard_nor_gl_1k.png",
        rgh="floral_jacquard_Rough_1k.png",
    ),
    "PH_Cloth_SilkGold": dict(
        base=(0.95, 0.78, 0.36), rough=0.38, metal=0.12, sheen=0.85,
        diff="crepe_satin_Diffuse_1k.png",
        norm="crepe_satin_nor_gl_1k.png",
        rgh="crepe_satin_Rough_1k.png",
    ),
    "PH_Leather_Red": dict(
        base=(0.68, 0.16, 0.14), rough=0.46, metal=0.0, sheen=0.15,
        diff="leather_red_03_coll1_1k.png",
        norm="leather_red_03_nor_gl_1k.png",
        rgh="leather_red_03_Rough_1k.png",
    ),
    "PH_Leather_Brown": dict(
        base=(0.52, 0.34, 0.22), rough=0.52, metal=0.0, sheen=0.12,
        diff="brown_leather_Diffuse_1k.png",
        norm="brown_leather_nor_gl_1k.png",
        rgh="brown_leather_Rough_1k.png",
    ),
    "PH_Cloth_Linen": dict(
        base=(0.48, 0.56, 0.66), rough=0.88, metal=0.0, sheen=0.25,
        diff="rough_linen_Diffuse_1k.png",
        norm="rough_linen_nor_gl_1k.png",
        rgh="rough_linen_Rough_1k.png",
    ),
    "PH_Cloth_Denim": dict(
        base=(0.26, 0.28, 0.34), rough=0.84, metal=0.0, sheen=0.2,
        diff="denim_fabric_06_Diffuse_1k.png",
        norm="denim_fabric_06_nor_gl_1k.png",
        rgh="denim_fabric_06_Rough_1k.png",
    ),
    "PH_Metal_Worn": dict(
        base=(0.66, 0.68, 0.72), rough=0.34, metal=0.92, sheen=0.0,
        diff="metal_plate_02_Diffuse_1k.png",
        norm="metal_plate_02_nor_gl_1k.png",
        rgh="metal_plate_02_Rough_1k.png",
        met="metal_plate_02_Metal_1k.png",
    ),
}

_SOLID_MATS = {
    "XQ_Armor_Gold":     dict(color=(0.98, 0.70, 0.18), metal=1.0, rough=0.18),
    "XQ_Armor_GoldDeep": dict(color=(0.76, 0.44, 0.10), metal=0.96, rough=0.24),
    "XQ_Armor_DarkIron": dict(color=(0.18, 0.19, 0.23), metal=0.90, rough=0.32),
    "XQ_Armor_Bronze":   dict(color=(0.62, 0.40, 0.20), metal=0.94, rough=0.28),
    "XQ_Armor_Ivory":    dict(color=(0.88, 0.83, 0.70), metal=0.05, rough=0.38),
    "XQ_Armor_Ruby":     dict(color=(0.85, 0.06, 0.08), metal=0.55, rough=0.14),
    "XQ_Glow_Lantern":   dict(color=(1.0, 0.55, 0.12), metal=0.0, rough=0.2, emit=(1.0, 0.50, 0.10), emit_str=3.5),
    "XQ_Glow_Ember":     dict(color=(1.0, 0.28, 0.08), metal=0.0, rough=0.18, emit=(1.0, 0.24, 0.06), emit_str=3.0),
    "XQ_Glow_Arcane":    dict(color=(0.18, 0.88, 1.0), metal=0.0, rough=0.18, emit=(0.15, 0.85, 1.0), emit_str=3.0),
}


def _load_image(filename: str, colorspace: str) -> bpy.types.Image | None:
    path = os.path.join(TEX_DIR, filename)
    if not os.path.exists(path):
        return None
    for img in bpy.data.images:
        if bpy.path.abspath(img.filepath) == path:
            img.colorspace_settings.name = colorspace
            return img
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


def _make_ph_material(name: str, spec: dict) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.use_fake_user = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    bsdf.inputs["Metallic"].default_value = spec.get("metal", 0.0)
    bsdf.inputs["Roughness"].default_value = spec.get("rough", 0.5)
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = spec.get("sheen", 0.0)

    diff_img = _load_image(spec["diff"], "sRGB") if spec.get("diff") else None
    if diff_img:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = diff_img
        if spec["base"] != (1.0, 1.0, 1.0):
            mix = nt.nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.inputs["Factor"].default_value = 1.0
            mix.inputs["B"].default_value = (*spec["base"], 1.0)
            nt.links.new(tex.outputs["Color"], mix.inputs["A"])
            nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
        else:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (*spec["base"], 1.0)

    rgh_img = _load_image(spec["rgh"], "Non-Color") if spec.get("rgh") else None
    if rgh_img:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = rgh_img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])

    met_img = _load_image(spec["met"], "Non-Color") if spec.get("met") else None
    if met_img:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = met_img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])

    nor_img = _load_image(spec["norm"], "Non-Color") if spec.get("norm") else None
    if nor_img:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = nor_img
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.inputs["Strength"].default_value = 0.75
        nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def _make_solid_material(name: str, spec: dict) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.use_fake_user = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (*spec["color"], 1.0)
    bsdf.inputs["Metallic"].default_value = spec.get("metal", 0.0)
    bsdf.inputs["Roughness"].default_value = spec.get("rough", 0.3)
    if "emit" in spec:
        bsdf.inputs["Emission Color"].default_value = (*spec["emit"], 1.0)
        bsdf.inputs["Emission Strength"].default_value = spec.get("emit_str", 2.0)
    return mat


def _clean_ph_prop_materials() -> None:
    """Fix imported PH prop materials so they export cleanly with Raylib glTF."""
    for mname in list(bpy.data.materials.keys()):
        mat = bpy.data.materials[mname]
        if not mat.use_nodes or not mat.node_tree:
            continue
        nt = mat.node_tree
        for n in list(nt.nodes):
            if n.type == "MAPPING":
                n.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
            elif n.type == "DISPLACEMENT":
                nt.nodes.remove(n)
    # Assign rubber_boots materials cleanly in PH_Library
    ph = bpy.data.collections.get("PH_Library")
    if ph:
        rb = bpy.data.materials.get("rubber_boots")
        rb_dirty = bpy.data.materials.get("rubber_boots_dirty")
        for o in ph.objects:
            if o.type != "MESH":
                continue
            if "rubber_boots" in o.name and any(m is None for m in o.data.materials):
                target = rb_dirty if "dirt" in o.name else rb
                if target:
                    o.data.materials.clear()
                    o.data.materials.append(target)


def ensure_materials() -> dict[str, bpy.types.Material]:
    out = {}
    for k, s in _PH_PBR_SPECS.items():
        out[k] = _make_ph_material(k, s)
    for k, s in _SOLID_MATS.items():
        out[k] = _make_solid_material(k, s)
    _clean_ph_prop_materials()
    for m in bpy.data.materials:
        out.setdefault(m.name, m)
    return out


# ── Mesh + Weight Collector ───────────────────────────────────────────────────
class WardrobeBuilder:
    """Accumulates custom procedural meshes & decimated PH props with per-vertex multi-bone weights."""

    def __init__(self, piece: str, morph, mats: dict[str, bpy.types.Material]):
        self.piece = piece
        self.morph = morph
        self.mats = mats
        self.bm = bmesh.new()
        self.uv_layer = self.bm.loops.layers.uv.new("UVMap")
        self.mat_names: list[str] = []
        self.weights: dict[str, list[tuple[int, float]]] = {}
        self.flats: list[bool] = []

    def _mat_idx(self, name: str) -> int:
        if name not in self.mat_names:
            self.mat_names.append(name)
        return self.mat_names.index(name)

    def add_bmesh(self, sub: bmesh.types.BMesh, mat_name: str, weight_fn, flat: bool = False,
                  uv_layer_name: str = "UVMap") -> None:
        """Append ``sub`` (with UVs if present, else spherical/box UV) and compute vertex weights."""
        mi = self._mat_idx(mat_name)
        sub_uv = sub.loops.layers.uv.get(uv_layer_name) or (sub.loops.layers.uv[0] if sub.loops.layers.uv else None)

        vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
        self.bm.verts.ensure_lookup_table()
        base_idx = len(self.bm.verts)
        for i, v in enumerate(sub.verts):
            nv = self.bm.verts.new(v.co)
            vmap[v] = nv
            vi = base_idx + i
            for bname, w in weight_fn(v.co):
                if w > 1e-4:
                    self.weights.setdefault(bname, []).append((vi, float(w)))

        for f in sub.faces:
            try:
                nf = self.bm.faces.new([vmap[v] for v in f.verts])
            except ValueError:
                continue
            nf.material_index = mi
            nf.smooth = not flat
            if sub_uv:
                for sl, nl in zip(f.loops, nf.loops):
                    nl[self.uv_layer].uv = sl[sub_uv].uv
            else:
                for nl in nf.loops:
                    co = nl.vert.co
                    nl[self.uv_layer].uv = (co.x * 2.5 + co.y * 1.5, co.z * 2.5)
        sub.free()

    def add_ph_asset(self, ph_obj_names: list[str], loc, rot_deg, scale, weight_fn,
                     decimate_faces: int = 850, center_base: bool = False,
                     mat_override: dict[str, str] | None = None,
                     use_world_offset: bool = True, uv_scale: float = 1.0) -> None:
        """Clone Poly Haven parts, decimate preserving UVs, place, and skin."""
        ph_col = bpy.data.collections.get("PH_Library")
        if not ph_col:
            return
        rot_m = Euler(tuple(math.radians(a) for a in rot_deg)).to_matrix().to_4x4()
        scl_m = Matrix.Diagonal((scale[0], scale[1], scale[2], 1.0)) if isinstance(scale, (tuple, list)) else Matrix.Scale(scale, 4)
        world_m = Matrix.Translation(Vector(loc)) @ rot_m @ scl_m

        for obj_name in ph_obj_names:
            src = bpy.data.objects.get(obj_name)
            if not src or src.type != "MESH":
                continue
            mesh_copy = src.data.copy()
            tmp = bpy.data.objects.new("ph_tmp", mesh_copy)
            bpy.context.scene.collection.objects.link(tmp)
            try:
                if len(mesh_copy.polygons) > decimate_faces:
                    ratio = max(0.08, decimate_faces / len(mesh_copy.polygons))
                    dec = tmp.modifiers.new("Dec", "DECIMATE")
                    dec.ratio = ratio
                    dec.use_collapse_triangulate = True
                    deselect_all()
                    bpy.context.view_layer.objects.active = tmp
                    tmp.select_set(True)
                    bpy.ops.object.modifier_apply(modifier="Dec")

                sub = bmesh.new()
                sub.from_mesh(tmp.data)
                if center_base:
                    xs = [v.co.x for v in sub.verts]
                    ys = [v.co.y for v in sub.verts]
                    zs = [v.co.z for v in sub.verts]
                    cx = 0.5 * (min(xs) + max(xs))
                    cy = 0.5 * (min(ys) + max(ys))
                    cz = min(zs)
                    bmesh.ops.transform(sub, matrix=Matrix.Translation((-cx, -cy, -cz)), verts=sub.verts)
                elif use_world_offset:
                    bmesh.ops.transform(sub, matrix=src.matrix_world, verts=sub.verts)
                bmesh.ops.transform(sub, matrix=world_m, verts=sub.verts)

                sub_uv = sub.loops.layers.uv[0] if sub.loops.layers.uv else None
                if sub_uv and uv_scale != 1.0:
                    for f in sub.faces:
                        for l in f.loops:
                            l[sub_uv].uv = (l[sub_uv].uv[0] * uv_scale, l[sub_uv].uv[1] * uv_scale)

                # Group faces per slot index so multi-material PH assets retain separate materials
                src_mats = [m.name if m else "PH_Leather_Brown" for m in tmp.data.materials] or ["PH_Leather_Brown"]
                vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
                self.bm.verts.ensure_lookup_table()
                base_idx = len(self.bm.verts)
                for i, v in enumerate(sub.verts):
                    vmap[v] = self.bm.verts.new(v.co)
                    vi = base_idx + i
                    for bname, w in weight_fn(v.co):
                        if w > 1e-4:
                            self.weights.setdefault(bname, []).append((vi, float(w)))

                for f in sub.faces:
                    orig_mname = src_mats[min(f.material_index, len(src_mats) - 1)]
                    mname = (mat_override or {}).get(orig_mname, orig_mname)
                    mi = self._mat_idx(mname)
                    try:
                        nf = self.bm.faces.new([vmap[v] for v in f.verts])
                    except ValueError:
                        continue
                    nf.material_index = mi
                    nf.smooth = True
                    if sub_uv:
                        for sl, nl in zip(f.loops, nf.loops):
                            nl[self.uv_layer].uv = sl[sub_uv].uv
                sub.free()
            finally:
                bpy.data.objects.remove(tmp, do_unlink=True)
                if mesh_copy.users == 0:
                    bpy.data.meshes.remove(mesh_copy)

    def build_object(self, name: str, armature: bpy.types.Object, col: bpy.types.Collection) -> bpy.types.Object:
        bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces)
        mesh = bpy.data.meshes.new(f"{self.piece}_outfit")
        self.bm.to_mesh(mesh)
        self.bm.free()
        for mname in self.mat_names:
            mesh.materials.append(self.mats.get(mname) or bpy.data.materials.get(mname))
        obj = bpy.data.objects.new(name, mesh)
        link(obj, col)

        for bname, pairs in self.weights.items():
            vg = obj.vertex_groups.get(bname) or obj.vertex_groups.new(name=bname)
            for vi, w in pairs:
                vg.add([vi], w, "REPLACE")

        obj.parent = armature
        mod = obj.modifiers.new("Armature", "ARMATURE")
        mod.object = armature
        deselect_all()
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
        return obj


# ── Geometric Procedural Helpers ─────────────────────────────────────────────
def _box(sx, sy, sz, loc=(0, 0, 0), rot_deg=(0, 0, 0), bevel=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        n = f.normal
        for l in f.loops:
            c = l.vert.co
            if abs(n.z) > 0.5:
                l[uv].uv = (c.x + 0.5, c.y + 0.5)
            elif abs(n.y) > 0.5:
                l[uv].uv = (c.x + 0.5, c.z + 0.5)
            else:
                l[uv].uv = (c.y + 0.5, c.z + 0.5)
    bmesh.ops.transform(bm, matrix=Matrix.Diagonal((sx, sy, sz, 1.0)), verts=bm.verts)
    if bevel > 0.0:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=2, affect="EDGES")
    m = Matrix.Translation(Vector(loc)) @ Euler(tuple(math.radians(a) for a in rot_deg)).to_matrix().to_4x4()
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return bm


def _cyl(r1, r2, h, seg=24, loc=(0, 0, 0), rot_deg=(0, 0, 0), cap=True, uv_scale=(2.0, 1.5)):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=cap, cap_tris=False, segments=seg, radius1=r1, radius2=r2, depth=h)
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for l in f.loops:
            c = l.vert.co
            ang = (math.atan2(c.y, c.x) + math.pi) / (2.0 * math.pi)
            l[uv].uv = (ang * uv_scale[0], ((c.z / max(h, 1e-4)) + 0.5) * uv_scale[1])
    m = Matrix.Translation(Vector(loc)) @ Euler(tuple(math.radians(a) for a in rot_deg)).to_matrix().to_4x4()
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return bm


def _sphere(rx, ry, rz, loc=(0, 0, 0), rot_deg=(0, 0, 0), u=24, v=14):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0)
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for l in f.loops:
            c = l.vert.co
            ang = (math.atan2(c.y, c.x) + math.pi) / (2.0 * math.pi)
            l[uv].uv = (ang * 2.0, (c.z * 0.5 + 0.5) * 2.0)
    m = (Matrix.Translation(Vector(loc))
         @ Euler(tuple(math.radians(a) for a in rot_deg)).to_matrix().to_4x4()
         @ Matrix.Diagonal((rx, ry, rz, 1.0)))
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return bm


def _thicken(bm: bmesh.types.BMesh, thickness: float) -> None:
    """Solidify open cloth sheets into watertight 2-sided shells with crisp hem seams."""
    if thickness <= 0:
        return
    bm.normal_update()
    bmesh.ops.solidify(bm, geom=list(bm.faces), thickness=thickness)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    sharp = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > math.radians(38.0)]
    if sharp:
        bmesh.ops.split_edges(bm, edges=sharp)


def _drape_cloth(p0: Vector, p1: Vector, w0: float, w1: float, curve_y: float = 0.14,
                 folds: int = 5, fold_amp: float = 0.018, arch_y: float = -0.05,
                 rows: int = 12, cols: int = 12, thickness: float = 0.010,
                 uv_scale: tuple[float, float] = (2.4, 3.0)) -> bmesh.types.BMesh:
    """Create a curved, fluted 3D cloth panel hanging from p0 down to p1."""
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    grid = []
    for r in range(rows + 1):
        v = r / rows
        center = p0.lerp(p1, v)
        center.y += curve_y * (v ** 1.35)
        half_w = 0.5 * (w0 + (w1 - w0) * (v ** 0.9))
        row_verts = []
        for c in range(cols + 1):
            u = (c / cols) * 2.0 - 1.0  # -1 .. 1
            x = center.x + u * half_w
            # Wrap around body near top + pleated cloth wave near hem
            y = center.y + arch_y * (1.0 - v * 0.45) * (1.0 - u * u)
            y += fold_amp * (0.2 + 0.8 * v) * math.sin(u * math.pi * folds)
            z = center.z - 0.025 * (1.0 - abs(u)) * (v ** 1.6)
            row_verts.append(bm.verts.new((x, y, z)))
        grid.append(row_verts)

    for r in range(rows):
        for c in range(cols):
            f = bm.faces.new((grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]))
            uvs = [
                ((c / cols) * uv_scale[0], (1.0 - r / rows) * uv_scale[1]),
                (((c + 1) / cols) * uv_scale[0], (1.0 - r / rows) * uv_scale[1]),
                (((c + 1) / cols) * uv_scale[0], (1.0 - (r + 1) / rows) * uv_scale[1]),
                ((c / cols) * uv_scale[0], (1.0 - (r + 1) / rows) * uv_scale[1]),
            ]
            for l, t in zip(f.loops, uvs):
                l[uv].uv = t
    bm.normal_update()
    _thicken(bm, thickness)
    return bm


def _skirt_wrap(rx: float, ry: float, z_top: float, z_bot: float, flare: float = 1.48,
                gap_front: float = 0.34, gap_back: float = 0.06, pleats: int = 10,
                rows: int = 9, cols: int = 24, thickness: float = 0.011,
                uv_scale: tuple[float, float] = (3.5, 2.0)) -> bmesh.types.BMesh:
    """Sculpted split war-skirt / coat hem wrapping around hips from -Y front slit."""
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    # Angle 0 is front (-Y); wrap clockwise/ccw leaving a front slit gap_front rad each side
    ang_start = gap_front
    ang_end = math.pi - gap_back
    panels = [(ang_start, ang_end), (-ang_end, -ang_start)]
    for a0, a1 in panels:
        grid = []
        for r in range(rows + 1):
            v = r / rows
            z = z_top + (z_bot - z_top) * v
            fl = 1.0 + (flare - 1.0) * (v ** 1.15)
            row_v = []
            for c in range(cols // 2 + 1):
                u = c / (cols // 2)
                theta = a0 + (a1 - a0) * u
                pleat = 1.0 + 0.055 * v * math.sin(u * math.pi * pleats)
                x = math.sin(theta) * rx * fl * pleat
                y = -math.cos(theta) * ry * fl * pleat
                row_v.append(bm.verts.new((x, y, z)))
            grid.append(row_v)
        for r in range(rows):
            for c in range(cols // 2):
                f = bm.faces.new((grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]))
                uvs = [
                    (c / (cols // 2) * uv_scale[0], (1.0 - v_i) * uv_scale[1])
                    for c, v_i in [(c, r / rows), (c + 1, r / rows), (c + 1, (r + 1) / rows), (c, (r + 1) / rows)]
                ]
                for l, t in zip(f.loops, uvs):
                    l[uv].uv = t
    bm.normal_update()
    _thicken(bm, thickness)
    return bm


# ── Weight Functions ─────────────────────────────────────────────────────────
def _chain_weights(chain_bones: list[str], z_points: list[float]):
    """Smooth piecewise-linear bone weight function by Z height (top-down)."""
    def fn(co: Vector):
        z = co.z
        if z >= z_points[0]:
            return [(chain_bones[0], 1.0)]
        for i in range(len(z_points) - 1):
            z_hi, z_lo = z_points[i], z_points[i + 1]
            if z >= z_lo:
                t = (z_hi - z) / max(z_hi - z_lo, 1e-4)
                return [(chain_bones[i], 1.0 - t), (chain_bones[i + 1], t)]
        return [(chain_bones[-1], 1.0)]
    return fn


def _skirt_weights(z_top: float, z_bot: float):
    """Smoothly blend hips at top into Jig_Skirt_F/B and Jig_Hip_L/R around circumference."""
    def fn(co: Vector):
        t = min(1.0, max(0.0, (z_top - co.z) / max(z_top - z_bot, 1e-4)))
        if t < 0.08:
            return [("Hips", 1.0)]
        # Determine dominant radial sector
        fw = max(0.0, -co.y)
        bw = max(0.0, co.y)
        lw = max(0.0, co.x)
        rw = max(0.0, -co.x)
        candidates = []
        if fw >= max(lw, rw) * 0.65 and fw > 0.01:
            b1, b2 = "Jig_Skirt_F_01", "Jig_Skirt_F_02"
            w_sector = fw
        elif bw >= max(lw, rw) * 0.65 and bw > 0.01:
            b1, b2 = "Jig_Skirt_B_01", "Jig_Skirt_B_02"
            w_sector = bw
        elif co.x >= 0:
            b1, b2 = "Jig_Hip_L", "Jig_Hip_L"
            w_sector = lw
        else:
            b1, b2 = "Jig_Hip_R", "Jig_Hip_R"
            w_sector = rw
        if b1 == b2:
            return [("Hips", max(0.0, 1.0 - t * 1.3)), (b1, min(1.0, t * 1.3))]
        if t < 0.52:
            u = t / 0.52
            return [("Hips", 1.0 - u), (b1, u)]
        u = (t - 0.52) / 0.48
        return [(b1, 1.0 - u), (b2, u)]
    return fn


def _boot_weights(side: str):
    """Smooth shin/ankle/toe weights matching leg bones so feet bend naturally."""
    sfx = f"_{side}"
    def fn(co: Vector):
        z, y = co.z, co.y
        if z > 0.14:
            return [(f"Calf{sfx}", 1.0)]
        if z > 0.075:
            u = (0.14 - z) / 0.065
            return [(f"Calf{sfx}", 1.0 - u), (f"Foot{sfx}", u)]
        if y > -0.105:
            return [(f"Foot{sfx}", 1.0)]
        u = min(1.0, (-0.105 - y) / 0.05)
        return [(f"Foot{sfx}", 1.0 - u), (f"Toes{sfx}", u)]
    return fn


def _rigid(bone: str):
    return lambda _co: [(bone, 1.0)]


def _blend(b1: str, w1: float, b2: str, w2: float):
    return lambda _co: [(b1, w1), (b2, w2)]


# ── Shared Outfit Components ─────────────────────────────────────────────────
def _add_torso_core(wb: WardrobeBuilder, torso_mat: str, trim_mat: str, glow_mat: str,
                    belt_mat: str = "PH_Leather_Brown", collar: bool = True) -> None:
    g = wb.morph.girth * wb.morph.torso
    # Full fitted cuirass / brigandine tunic reaching cleanly down to the waist belt (no midriff gap)
    bm = _cyl(0.155 * g, 0.184 * g, 0.49, seg=24, loc=(0, 0.004, 1.225), uv_scale=(3.2, 2.2))
    for v in bm.verts:
        v.co.x *= 1.18
        v.co.y *= 0.82
    wb.add_bmesh(bm, torso_mat, _chain_weights(["Chest", "Spine_02", "Spine_01", "Hips"], [1.39, 1.25, 1.12, 1.00]))

    # Ornate front sternum trim + glowing arcane/ember core medallion (Jig_Pendant)
    plate = _box(0.18 * g, 0.045, 0.14, loc=(0, -0.135 * g, 1.36), rot_deg=(-8, 0, 0), bevel=0.012)
    wb.add_bmesh(plate, trim_mat, _rigid("Chest"))
    ring = _cyl(0.046, 0.046, 0.022, seg=18, loc=(0, -0.155 * g, 1.33), rot_deg=(82, 0, 0))
    wb.add_bmesh(ring, trim_mat, _blend("Chest", 0.35, "Jig_Pendant", 0.65))
    gem = _sphere(0.032, 0.018, 0.032, loc=(0, -0.165 * g, 1.33), rot_deg=(-8, 0, 0))
    wb.add_bmesh(gem, glow_mat, _blend("Chest", 0.25, "Jig_Pendant", 0.75))

    # High collar wrapping neck if enabled
    if collar:
        col_m = _cyl(0.092 * g, 0.105 * g, 0.09, seg=20, loc=(0, 0.01, 1.50), cap=False)
        for v in col_m.verts:
            if v.co.y < -0.02:
                v.co.z -= 0.025  # open front V-notch
        _thicken(col_m, 0.012)
        wb.add_bmesh(col_m, torso_mat, _rigid("Chest"))

    # Waist belt & front buckle + hip pouches
    belt = _cyl(0.160 * g, 0.155 * g, 0.075, seg=24, loc=(0, 0.002, 0.99), uv_scale=(4.0, 0.8))
    for v in belt.verts:
        v.co.x *= 1.16
        v.co.y *= 0.84
    wb.add_bmesh(belt, belt_mat, _rigid("Hips"))
    buckle = _box(0.085, 0.030, 0.072, loc=(0, -0.142 * g, 0.99), bevel=0.008)
    wb.add_bmesh(buckle, trim_mat, _rigid("Hips"))


def _add_pauldrons(wb: WardrobeBuilder, mat_main: str, mat_trim: str, scale: float = 1.0, spikes: bool = False) -> None:
    g = wb.morph.girth
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        cbone, jbone = f"Clavicle_{side}", f"Jig_Pauldron_{side}"
        wfn = lambda _co, cb=cbone, jb=jbone: (
            [(cb, 0.45), (jb, 0.55)] if abs(_co.x) < 0.24 else [(cb, 0.15), (jb, 0.85)]
        )
        # Upper arched shield dome
        dome = _sphere(0.105 * scale, 0.105 * scale, 0.055 * scale,
                       loc=(sgn * 0.21 * g, 0.0, 1.49), rot_deg=(0, sgn * 22, 0))
        wb.add_bmesh(dome, mat_main, wfn)
        # Lower overlapping lame
        lame = _sphere(0.085 * scale, 0.095 * scale, 0.042 * scale,
                       loc=(sgn * 0.27 * g, 0.0, 1.435), rot_deg=(0, sgn * 38, 0))
        wb.add_bmesh(lame, mat_trim, _blend(cbone, 0.15, jbone, 0.85))
        if spikes:
            spk = _cyl(0.025 * scale, 0.004, 0.09 * scale, seg=12,
                       loc=(sgn * 0.24 * g, 0.0, 1.56), rot_deg=(0, sgn * 28, 0))
            wb.add_bmesh(spk, mat_trim, _blend(cbone, 0.2, jbone, 0.8))


def _add_gauntlets(wb: WardrobeBuilder, mat_arm: str, mat_trim: str, sash_mat: str | None = None) -> None:
    g = wb.morph.limbs * wb.morph.girth
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        lbone, sbone = f"LowerArm_{side}", f"Jig_Sleeve_{side}"
        br = _cyl(0.046 * g, 0.056 * g, 0.21, seg=16, loc=(sgn * 0.57, 0.0, 1.44),
                  rot_deg=(0, sgn * -90, 0), uv_scale=(2.0, 1.5))
        wb.add_bmesh(br, mat_arm, _rigid(lbone))
        cuff = _cyl(0.054 * g, 0.054 * g, 0.04, seg=16, loc=(sgn * 0.67, 0.0, 1.44),
                    rot_deg=(0, sgn * -90, 0))
        wb.add_bmesh(cuff, mat_trim, _rigid(lbone))
        if sash_mat:
            rib = _drape_cloth(
                Vector((sgn * 0.64, 0.02, 1.41)),
                Vector((sgn * 0.66, 0.08, 1.13)),
                0.08, 0.13, curve_y=0.04, folds=3, fold_amp=0.01,
                rows=6, cols=6, thickness=0.008, uv_scale=(1.5, 2.0),
            )
            wb.add_bmesh(rib, sash_mat, _chain_weights([lbone, sbone], [1.41, 1.24]))


def _add_boots(wb: WardrobeBuilder, mat_boot: str, mat_trim: str, use_ph_boots: str | None = None,
               shin_armor: bool = True) -> None:
    g = wb.morph.limbs * wb.morph.girth
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        if use_ph_boots:
            ph_obj = f"{use_ph_boots}_{side.lower()}_LOD0"
            if use_ph_boots == "rubber_boots_dirt" and side == "L":
                ph_obj = "rubber_boots_dirty_l_LOD0"
            elif use_ph_boots == "rubber_boots_dirt" and side == "R":
                ph_obj = "rubber_boots_dirt_r_LOD0"
            wb.add_ph_asset(
                [ph_obj],
                loc=(sgn * 0.10, -0.062, -0.002),
                rot_deg=(0, 0, 0),  # rubber_boots local toe already points -Y
                scale=(1.58 * g, 1.38, 1.24),
                weight_fn=_boot_weights(side),
                decimate_faces=900,
                center_base=True,
            )
        else:
            # Sculpted knee-high leather/metal combat boots enclosing foot/toe completely
            shaft = _cyl(0.062 * g, 0.076 * g, 0.35, seg=18, loc=(sgn * 0.10, 0.015, 0.25), uv_scale=(2.0, 2.0))
            wb.add_bmesh(shaft, mat_boot, _boot_weights(side))
            foot = _box(0.118 * g, 0.265, 0.102, loc=(sgn * 0.10, -0.072, 0.052), bevel=0.022)
            wb.add_bmesh(foot, mat_boot, _boot_weights(side))
            sole = _box(0.124 * g, 0.275, 0.024, loc=(sgn * 0.10, -0.072, 0.012), bevel=0.007)
            wb.add_bmesh(sole, "XQ_Armor_DarkIron", _boot_weights(side))
            cuff = _cyl(0.080 * g, 0.082 * g, 0.05, seg=18, loc=(sgn * 0.10, 0.01, 0.41))
            wb.add_bmesh(cuff, mat_trim, _rigid(f"Calf_{side}"))

        if shin_armor:
            greave = _cyl(0.058 * g, 0.070 * g, 0.27, seg=14, loc=(sgn * 0.10, -0.008, 0.27))
            for v in greave.verts:
                if v.co.y > 0.015:
                    v.co.y = 0.015
            wb.add_bmesh(greave, mat_trim, _rigid(f"Calf_{side}"))
            knee = _sphere(0.062 * g, 0.055, 0.058, loc=(sgn * 0.10, -0.045, 0.50))
            wb.add_bmesh(knee, mat_trim, _rigid(f"Calf_{side}"))


def _add_cape(wb: WardrobeBuilder, mat_cape: str, length: float = 1.0, width_top: float = 0.34,
              width_bot: float = 0.68, arch_y: float = -0.04) -> None:
    z_end = 1.44 - 0.96 * length
    chains = ["Chest", "Jig_Cape_01", "Jig_Cape_02", "Jig_Cape_03"]
    zs = [1.44, 1.44 - 0.32 * length, 1.44 - 0.65 * length, z_end]
    bm = _drape_cloth(
        Vector((0.0, 0.165, 1.46)),
        Vector((0.0, 0.25 + 0.08 * length, z_end)),
        width_top, width_bot, curve_y=0.14 * length, folds=5, fold_amp=0.022,
        arch_y=arch_y, rows=12, cols=12, thickness=0.012, uv_scale=(2.5, 3.0),
    )
    wb.add_bmesh(bm, mat_cape, _chain_weights(chains, zs))
    # Shoulder clasps pinned rigidly to chest
    for sgn in (1.0, -1.0):
        clasp = _cyl(0.028, 0.028, 0.016, seg=12, loc=(sgn * 0.14, 0.06, 1.47), rot_deg=(20, sgn * 15, 0))
        wb.add_bmesh(clasp, "XQ_Armor_Gold", _rigid("Chest"))


def _add_plume(wb: WardrobeBuilder, start: Vector, mid: Vector, end: Vector,
               w0: float, w1: float, mat_name: str, fold_amp: float = 0.015) -> None:
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    rows, cols = 10, 6
    grid = []
    for r in range(rows + 1):
        t = r / rows
        # Quadratic bezier start -> mid -> end
        p = ((1 - t) ** 2) * start + (2 * (1 - t) * t) * mid + (t ** 2) * end
        hw = 0.5 * (w0 + (w1 - w0) * math.sin(t * math.pi * 0.85))
        row_v = []
        for c in range(cols + 1):
            u = (c / cols) * 2.0 - 1.0
            x = p.x + u * hw
            z = p.z + fold_amp * math.sin(u * math.pi * 2.0) * (0.3 + 0.7 * t)
            row_v.append(bm.verts.new((x, p.y, z)))
        grid.append(row_v)
    for r in range(rows):
        for c in range(cols):
            f = bm.faces.new((grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]))
            for l in f.loops:
                l[uv].uv = (c / cols * 2.0, (1.0 - r / rows) * 2.5)
    bm.normal_update()
    _thicken(bm, 0.010)
    def wfn(co: Vector):
        dy = co.y - start.y
        tot = max(0.05, end.y - start.y)
        u = min(1.0, max(0.0, dy / tot))
        if u < 0.45:
            t = u / 0.45
            return [("Head", 1.0 - t), ("Jig_Plume_01", t)]
        t = (u - 0.45) / 0.55
        return [("Jig_Plume_01", 1.0 - t), ("Jig_Plume_02", t)]
    wb.add_bmesh(bm, mat_name, wfn)


# ── Per-Character Tailored Wardrobes ─────────────────────────────────────────
def _build_general(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Cloth_Jacquard", "XQ_Armor_Gold", "XQ_Glow_Ember", "PH_Leather_Red", collar=True)
    _add_pauldrons(wb, "XQ_Armor_Gold", "XQ_Armor_GoldDeep", scale=1.18, spikes=True)
    _add_gauntlets(wb, "XQ_Armor_Gold", "XQ_Armor_GoldDeep")
    _add_boots(wb, "PH_Leather_Brown", "XQ_Armor_Gold", use_ph_boots=None, shin_armor=True)
    _add_cape(wb, "PH_Cloth_Jacquard", length=1.08, width_top=0.38, width_bot=0.78)
    # Armored split waist tassets + leather sash skirt
    sk = _skirt_wrap(0.185 * g, 0.14 * g, 0.99, 0.56, flare=1.42, gap_front=0.32, uv_scale=(3.0, 2.0))
    wb.add_bmesh(sk, "PH_Leather_Red", _skirt_weights(0.99, 0.56))
    # Imperial war helmet + sweeping dragon crest & triple-jointed crimson plume
    dome = _sphere(0.118, 0.125, 0.10, loc=(0, 0.0, 1.74))
    wb.add_bmesh(dome, "XQ_Armor_Gold", _rigid("Head"))
    brim = _cyl(0.135, 0.118, 0.04, seg=24, loc=(0, -0.01, 1.70))
    wb.add_bmesh(brim, "XQ_Armor_GoldDeep", _rigid("Head"))
    finial = _cyl(0.028, 0.008, 0.11, seg=12, loc=(0, 0.0, 1.87))
    wb.add_bmesh(finial, "XQ_Armor_Gold", _rigid("Head"))
    _add_plume(wb, Vector((0, 0.01, 1.91)), Vector((0, 0.22, 1.92)), Vector((0, 0.44, 1.68)),
               0.06, 0.11, "PH_Cloth_VelvetRed")
    # Poly Haven Imperial Chronometer Pocket Watch on Jig_Pendant + Dagger on hip
    wb.add_ph_asset(["pocket_watch_frame", "pocket_watch_ring", "pocket_watch_button"],
                    loc=(0.11, -0.15 * g, 1.00), rot_deg=(12, 0, -10), scale=1.35,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=750)
    wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                    loc=(-0.225 * g, -0.02, 0.88), rot_deg=(165, 18, 0), scale=0.85,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=750)


def _build_advisor(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Cloth_FloralBlack", "PH_Cloth_SilkGold", "XQ_Glow_Arcane", "PH_Cloth_SilkGold", collar=True)
    # Crossed leather assassin chest straps
    for ang in (36, -36):
        strap = _box(0.048, 0.24 * g, 0.34, loc=(0, 0.0, 1.30), rot_deg=(0, ang, 0), bevel=0.006)
        wb.add_bmesh(strap, "PH_Leather_Brown", _rigid("Chest"))
    # Sleek embroidered scholar gauntlets + silk cuffs
    _add_gauntlets(wb, "PH_Cloth_FloralBlack", "PH_Cloth_SilkGold")
    # Tailored split scholar coat + silk lining
    sk = _skirt_wrap(0.17 * g, 0.135 * g, 1.00, 0.42, flare=1.45, gap_front=0.38, pleats=12)
    wb.add_bmesh(sk, "PH_Cloth_Jacquard", _skirt_weights(1.00, 0.42))
    _add_boots(wb, "PH_Leather_Brown", "PH_Cloth_Linen", use_ph_boots=None, shin_armor=False)
    # Official Song-dynasty tall cap with springy Jig_HatWing_L/R wings!
    cap_base = _box(0.15, 0.18, 0.075, loc=(0, 0.0, 1.81), bevel=0.015)
    wb.add_bmesh(cap_base, "PH_Cloth_FloralBlack", _rigid("Head"))
    cap_top = _box(0.12, 0.13, 0.065, loc=(0, 0.02, 1.86), bevel=0.014)
    wb.add_bmesh(cap_top, "PH_Cloth_SilkGold", _rigid("Head"))
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        wing = _box(0.24, 0.012, 0.042, loc=(sgn * 0.18, 0.06, 1.80), rot_deg=(0, 0, sgn * -14), bevel=0.004)
        wfn = lambda _co, s=side, sg=sgn: (
            [("Head", 0.7), (f"Jig_HatWing_{s}", 0.3)] if sg * _co.x < 0.14
            else [("Head", 0.15), (f"Jig_HatWing_{s}", 0.85)]
        )
        wb.add_bmesh(wing, "PH_Cloth_FloralBlack", wfn)
    # Poly Haven Round Spectacles on face + Dual Daggers & Astrolabe Compass on waist!
    wb.add_ph_asset(["round_spectacles"],
                    loc=(0.0, -0.115, 1.725), rot_deg=(0, 0, 0), scale=0.84,
                    weight_fn=_rigid("Head"), decimate_faces=800,
                    mat_override={"round_spectacles_glass": "XQ_Glow_Arcane"})
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                        loc=(sgn * 0.215 * g, -0.02, 0.89), rot_deg=(160, sgn * -22, 0), scale=0.82,
                        weight_fn=_rigid(f"Jig_Hip_{side}"), decimate_faces=700)
    wb.add_ph_asset(["seadogs_compass", "seadogs_compass_lid", "seadogs_compass_needle"],
                    loc=(0.08, -0.15 * g, 0.94), rot_deg=(85, 0, 15), scale=1.25,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=650)


def _build_elephant(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Metal_Worn", "XQ_Armor_Bronze", "XQ_Glow_Ember", "PH_Leather_Brown", collar=True)
    _add_pauldrons(wb, "PH_Metal_Worn", "XQ_Armor_Bronze", scale=1.42, spikes=True)
    _add_gauntlets(wb, "PH_Metal_Worn", "XQ_Armor_Bronze")
    _add_boots(wb, "PH_Leather_Brown", "PH_Metal_Worn", use_ph_boots="rubber_boots", shin_armor=True)
    # Short brutal red war-cape
    _add_cape(wb, "PH_Cloth_VelvetRed", length=0.72, width_top=0.42, width_bot=0.62)
    # Heavy studded leather war kilt + hanging iron thigh plates
    kilt = _skirt_wrap(0.20 * g, 0.155 * g, 0.99, 0.62, flare=1.32, gap_front=0.28, pleats=8)
    wb.add_bmesh(kilt, "PH_Leather_Brown", _skirt_weights(0.99, 0.62))
    # Giant tusked juggernaut helm with glowing furnace eye slit
    helm = _sphere(0.13, 0.135, 0.115, loc=(0, 0.0, 1.73))
    wb.add_bmesh(helm, "PH_Metal_Worn", _rigid("Head"))
    visor = _box(0.13, 0.03, 0.022, loc=(0, -0.125, 1.725))
    wb.add_bmesh(visor, "XQ_Glow_Ember", _rigid("Head"))
    for sgn in (1.0, -1.0):
        tusk = _cyl(0.026, 0.004, 0.22, seg=12, loc=(sgn * 0.095, -0.11, 1.69), rot_deg=(-45, sgn * 18, sgn * -22))
        wb.add_bmesh(tusk, "XQ_Armor_Ivory", _rigid("Head"))
    _add_plume(wb, Vector((0, 0.05, 1.83)), Vector((0, 0.18, 1.82)), Vector((0, 0.30, 1.62)),
               0.06, 0.08, "PH_Cloth_VelvetRed")
    # Poly Haven Kite Shield strapped onto Jig_Pack + Heavy Thermos gourd on hip
    wb.add_ph_asset(["kite_shield_body", "kite_shield_clamps_and_bolts", "kite_shield_metal_trim"],
                    loc=(0.0, 0.275 * g, 1.24), rot_deg=(-8, 180, 14), scale=0.58,
                    weight_fn=_blend("Chest", 0.3, "Jig_Pack", 0.7), decimate_faces=900)
    wb.add_ph_asset(["modified_thermos"],
                    loc=(-0.24 * g, 0.02, 0.88), rot_deg=(18, -12, 0), scale=0.85,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=700)


def _build_horse(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Leather_Red", "XQ_Armor_Gold", "XQ_Glow_Arcane", "PH_Leather_Brown", collar=True)
    _add_pauldrons(wb, "PH_Leather_Red", "XQ_Armor_Gold", scale=0.92, spikes=False)
    _add_gauntlets(wb, "PH_Leather_Brown", "XQ_Armor_Gold")
    _add_boots(wb, "PH_Leather_Brown", "XQ_Armor_Gold", use_ph_boots="rubber_boots", shin_armor=True)
    # Long windswept cavalry scarf cape
    _add_cape(wb, "PH_Cloth_VelvetRed", length=1.12, width_top=0.22, width_bot=0.40)
    sk = _skirt_wrap(0.165 * g, 0.13 * g, 0.98, 0.64, flare=1.38, gap_front=0.48, pleats=8)
    wb.add_bmesh(sk, "PH_Cloth_Denim", _skirt_weights(0.98, 0.64))
    # Aerodynamic winged cavalry crest helm + glowing visor + flowing golden horsetail plume
    helm = _sphere(0.112, 0.12, 0.098, loc=(0, -0.005, 1.74))
    wb.add_bmesh(helm, "PH_Leather_Red", _rigid("Head"))
    vis = _box(0.11, 0.03, 0.020, loc=(0, -0.112, 1.72))
    wb.add_bmesh(vis, "XQ_Glow_Arcane", _rigid("Head"))
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        wg = _box(0.015, 0.14, 0.055, loc=(sgn * 0.11, 0.04, 1.78), rot_deg=(-22, 0, sgn * 16), bevel=0.005)
        wb.add_bmesh(wg, "XQ_Armor_Gold", _blend("Head", 0.5, f"Jig_HatWing_{side}", 0.5))
    _add_plume(wb, Vector((0, 0.02, 1.85)), Vector((0, 0.24, 1.88)), Vector((0, 0.50, 1.62)),
               0.05, 0.10, "PH_Cloth_SilkGold")
    # Hip Dagger + Seadog's Compass
    wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                    loc=(0.215 * g, -0.02, 0.89), rot_deg=(160, 20, 0), scale=0.82,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=700)
    wb.add_ph_asset(["seadogs_compass", "seadogs_compass_lid"],
                    loc=(-0.165 * g, -0.04, 0.92), rot_deg=(85, 0, -25), scale=1.20,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=650)


def _build_chariot(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Metal_Worn", "XQ_Armor_Gold", "XQ_Glow_Ember", "PH_Leather_Brown", collar=True)
    _add_pauldrons(wb, "PH_Metal_Worn", "XQ_Armor_Gold", scale=1.28, spikes=True)
    _add_gauntlets(wb, "PH_Metal_Worn", "XQ_Armor_Gold")
    _add_boots(wb, "PH_Leather_Brown", "PH_Metal_Worn", use_ph_boots=None, shin_armor=True)
    _add_cape(wb, "PH_Cloth_Jacquard", length=1.02, width_top=0.36, width_bot=0.72)
    sk = _skirt_wrap(0.19 * g, 0.145 * g, 0.99, 0.54, flare=1.40, gap_front=0.30, pleats=10)
    wb.add_bmesh(sk, "PH_Metal_Worn", _skirt_weights(0.99, 0.54))
    # Siege Sallet / Barbute helm with glowing visor slit + sweeping crimson plume
    helm = _sphere(0.122, 0.128, 0.112, loc=(0, 0.0, 1.74))
    wb.add_bmesh(helm, "PH_Metal_Worn", _rigid("Head"))
    crest = _box(0.032, 0.22, 0.048, loc=(0, 0.01, 1.85), bevel=0.008)
    wb.add_bmesh(crest, "XQ_Armor_Gold", _rigid("Head"))
    vis = _box(0.12, 0.03, 0.020, loc=(0, -0.118, 1.725))
    wb.add_bmesh(vis, "XQ_Glow_Ember", _rigid("Head"))
    _add_plume(wb, Vector((0, 0.04, 1.87)), Vector((0, 0.22, 1.86)), Vector((0, 0.42, 1.65)),
               0.055, 0.10, "PH_Cloth_VelvetRed")
    # Diagonal Poly Haven Kite Shield on Jig_Pack + Lantern on hip + Dagger on other hip
    wb.add_ph_asset(["kite_shield_body", "kite_shield_clamps_and_bolts", "kite_shield_metal_trim"],
                    loc=(0.02, 0.28 * g, 1.25), rot_deg=(-8, 180, 20), scale=0.60,
                    weight_fn=_blend("Chest", 0.25, "Jig_Pack", 0.75), decimate_faces=900)
    wb.add_ph_asset(["Lantern_01", "Lantern_01_glass"],
                    loc=(0.24 * g, -0.04, 0.73), rot_deg=(0, 8, 15), scale=0.76,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=900,
                    mat_override={"Lantern_01_glass": "XQ_Glow_Lantern"})
    wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                    loc=(-0.22 * g, -0.02, 0.89), rot_deg=(162, 15, 0), scale=0.82,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=700)


def _build_cannon(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Cloth_Denim", "XQ_Armor_Bronze", "XQ_Glow_Lantern", "PH_Leather_Brown", collar=True)
    # Cross-chest leather bandolier + back fuel/munitions pack (Jig_Pack)
    band = _box(0.065, 0.26 * g, 0.38, loc=(0, 0.0, 1.32), rot_deg=(0, 34, 0), bevel=0.01)
    wb.add_bmesh(band, "PH_Leather_Brown", _rigid("Chest"))
    pack = _box(0.22, 0.12, 0.26, loc=(0, 0.18 * g, 1.28), bevel=0.02)
    wb.add_bmesh(pack, "PH_Leather_Brown", _blend("Chest", 0.35, "Jig_Pack", 0.65))
    vent = _cyl(0.036, 0.036, 0.18, seg=14, loc=(0, 0.24 * g, 1.30), rot_deg=(0, 90, 0))
    wb.add_bmesh(vent, "XQ_Glow_Lantern", _blend("Chest", 0.3, "Jig_Pack", 0.7))
    _add_pauldrons(wb, "PH_Leather_Brown", "XQ_Armor_Bronze", scale=0.95)
    _add_gauntlets(wb, "PH_Leather_Brown", "XQ_Armor_Bronze")
    _add_boots(wb, "rubber_boots", "XQ_Armor_Bronze", use_ph_boots="rubber_boots", shin_armor=False)
    # Long flared trench coat tails!
    coat = _skirt_wrap(0.18 * g, 0.145 * g, 1.00, 0.38, flare=1.55, gap_front=0.38, pleats=10)
    wb.add_bmesh(coat, "PH_Cloth_Denim", _skirt_weights(1.00, 0.38))
    # Poly Haven Fisherman's Hat + Round Spectacles (glowing amber lenses!) + Gas Mask canister
    wb.add_ph_asset(["fishermans_hat"],
                    loc=(0.0, 0.0, 1.795), rot_deg=(-4, 0, 180), scale=1.08,
                    weight_fn=lambda _co: (
                        [("Head", 0.45), ("Jig_HatWing_L", 0.55)] if _co.x > 0.11
                        else ([("Head", 0.45), ("Jig_HatWing_R", 0.55)] if _co.x < -0.11 else [("Head", 1.0)])
                    ),
                    decimate_faces=1000)
    wb.add_ph_asset(["round_spectacles"],
                    loc=(0.0, -0.118, 1.725), rot_deg=(0, 0, 0), scale=0.88,
                    weight_fn=_rigid("Head"), decimate_faces=750,
                    mat_override={"round_spectacles_glass": "XQ_Glow_Lantern"})
    # Poly Haven Old Gas Mask filter/respirator scaled cleanly in front of lower face
    wb.add_ph_asset(["old_gas_mask"],
                    loc=(0.0, -0.095, 1.68), rot_deg=(0, 0, 180), scale=0.66,
                    weight_fn=lambda _co: [("Head", 1.0)] if _co.z > 1.54 else [("Chest", 0.5), ("Jig_Pendant", 0.5)],
                    decimate_faces=1100)
    # Stick Grenades hanging outside coat skirts + Thermos canister
    wb.add_ph_asset(["stick_grenade_LOD0"],
                    loc=(0.225 * g, -0.03, 0.84), rot_deg=(12, 18, 0), scale=0.85,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=550)
    wb.add_ph_asset(["stick_grenade_LOD0"],
                    loc=(0.205 * g, 0.06, 0.85), rot_deg=(-12, 22, 0), scale=0.85,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=550)
    wb.add_ph_asset(["modified_thermos"],
                    loc=(-0.22 * g, 0.01, 0.89), rot_deg=(14, -15, 0), scale=0.82,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=650)


def _build_soldier(wb: WardrobeBuilder):
    g = wb.morph.girth * wb.morph.torso
    _add_torso_core(wb, "PH_Cloth_Linen", "XQ_Armor_Bronze", "XQ_Glow_Lantern", "PH_Leather_Brown", collar=True)
    _add_pauldrons(wb, "PH_Leather_Brown", "XQ_Armor_Bronze", scale=0.88)
    _add_gauntlets(wb, "PH_Leather_Brown", "PH_Cloth_Linen")
    _add_boots(wb, "rubber_boots_dirty", "PH_Leather_Brown", use_ph_boots="rubber_boots_dirt", shin_armor=False)
    # Short rugged travel poncho / shoulder cape
    _add_cape(wb, "PH_Cloth_Denim", length=0.82, width_top=0.34, width_bot=0.58)
    # Quilted infantry tunic skirt
    sk = _skirt_wrap(0.17 * g, 0.135 * g, 0.99, 0.56, flare=1.35, gap_front=0.30, pleats=9)
    wb.add_bmesh(sk, "PH_Cloth_Linen", _skirt_weights(0.99, 0.56))
    # Classic wide Conical Douli war hat + crimson trailing headband ribbons (Jig_Plume_01/02)
    douli = _cyl(0.24, 0.015, 0.11, seg=28, loc=(0, -0.005, 1.82), uv_scale=(3.0, 2.0))
    wb.add_bmesh(douli, "PH_Leather_Brown", _rigid("Head"))
    apex = _cyl(0.025, 0.004, 0.05, seg=12, loc=(0, -0.005, 1.89))
    wb.add_bmesh(apex, "XQ_Armor_Bronze", _rigid("Head"))
    _add_plume(wb, Vector((0, 0.08, 1.74)), Vector((0, 0.24, 1.72)), Vector((0, 0.42, 1.46)),
               0.05, 0.08, "PH_Cloth_VelvetRed")
    # Swinging Poly Haven Lantern_01 with GLOWING amber core + Hip Dagger + Thermos canteen!
    wb.add_ph_asset(["Lantern_01", "Lantern_01_glass"],
                    loc=(0.24 * g, -0.03, 0.72), rot_deg=(0, -10, 12), scale=0.86,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=950,
                    mat_override={"Lantern_01_glass": "XQ_Glow_Lantern"})
    wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                    loc=(-0.22 * g, -0.02, 0.89), rot_deg=(164, 18, 0), scale=0.80,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=700)
    wb.add_ph_asset(["modified_thermos"],
                    loc=(-0.20 * g, 0.08, 0.90), rot_deg=(12, -16, 0), scale=0.72,
                    weight_fn=_rigid("Jig_Hip_R"), decimate_faces=600)


def _build_queen(wb: WardrobeBuilder):
    """Layered imperial Valkyrie garments & PH props complementing Queen's Dragon Scale Armor."""
    g = wb.morph.girth * wb.morph.torso
    # Luxurious Crimson Velvet & Gold Satin royal Phoenix train cape (Jig_Cape_01..03)
    _add_cape(wb, "PH_Cloth_VelvetRed", length=1.18, width_top=0.34, width_bot=0.84)
    # Flowing side waist Silk Sashes (Jig_Hip_L / Jig_Hip_R) + rear Silk Skirt panel (Jig_Skirt_B)
    for sgn, side in ((1.0, "L"), (-1.0, "R")):
        sash = _drape_cloth(
            Vector((sgn * 0.14 * g, 0.02, 1.00)),
            Vector((sgn * 0.28 * g, 0.22, 0.36)),
            0.12, 0.20, curve_y=0.14, folds=3, fold_amp=0.014,
            rows=10, cols=6, thickness=0.009, uv_scale=(1.6, 2.8),
        )
        wb.add_bmesh(sash, "PH_Cloth_SilkGold", _chain_weights(["Hips", f"Jig_Hip_{side}"], [1.00, 0.72]))
        # Floating forearm satin ribbons (Jig_Sleeve_L/R)
        wrib = _drape_cloth(
            Vector((sgn * 0.62, 0.02, 1.41)),
            Vector((sgn * 0.65, 0.10, 1.12)),
            0.06, 0.10, curve_y=0.05, folds=2, fold_amp=0.008,
            rows=6, cols=4, thickness=0.007, uv_scale=(1.5, 2.0),
        )
        wb.add_bmesh(wrib, "PH_Cloth_VelvetRed", _chain_weights([f"LowerArm_{side}", f"Jig_Sleeve_{side}"], [1.41, 1.22]))
        # Crown horn crimson silk streamers (Jig_HatWing_L/R)
        hrib = _drape_cloth(
            Vector((sgn * 0.11, 0.04, 1.78)),
            Vector((sgn * 0.25, 0.26, 1.50)),
            0.045, 0.065, curve_y=0.12, folds=2, fold_amp=0.008,
            rows=7, cols=4, thickness=0.007, uv_scale=(1.2, 2.5),
        )
        wb.add_bmesh(hrib, "PH_Cloth_SilkGold", _chain_weights(["Head", f"Jig_HatWing_{side}"], [1.78, 1.62]))
    # Sculpted Velvet & Gold Dragon Valkyrie boots fitting Calf/Foot/Toes!
    _add_boots(wb, "PH_Cloth_VelvetRed", "XQ_Armor_Gold", use_ph_boots=None, shin_armor=True)
    # Glowing Ember Crown Rune Core on chest clasp (Jig_Pendant)
    gem = _sphere(0.036, 0.018, 0.042, loc=(0, -0.155 * g, 1.37))
    wb.add_bmesh(gem, "XQ_Glow_Ember", _blend("Chest", 0.35, "Jig_Pendant", 0.65))
    # Ornate Royal Dagger on left waist (Jig_Hip_L)
    wb.add_ph_asset(["ornate_medieval_dagger", "ornate_medieval_dagger_scabbard"],
                    loc=(0.215 * g, -0.02, 0.89), rot_deg=(162, -16, 0), scale=0.80,
                    weight_fn=_rigid("Jig_Hip_L"), decimate_faces=700)


_BUILDERS = {
    "general":  _build_general,
    "advisor":  _build_advisor,
    "elephant": _build_elephant,
    "horse":    _build_horse,
    "chariot":  _build_chariot,
    "cannon":   _build_cannon,
    "soldier":  _build_soldier,
    "queen":    _build_queen,
}


def reweight_queen_armor(arm_obj: bpy.types.Object) -> None:
    """Blend Queen_Armor pauldron wing tips / belt hip tassets softly onto Jig_* bones."""
    if not arm_obj or arm_obj.type != "MESH":
        return
    # Ensure groups exist cleanly
    vgroups = arm_obj.vertex_groups
    for jname in ("Jig_Pauldron_L", "Jig_Pauldron_R", "Jig_Hip_L", "Jig_Hip_R", "Jig_Plume_01", "Jig_Plume_02"):
        if jname not in vgroups:
            vgroups.new(name=jname)
    for v in arm_obj.data.vertices:
        c = v.co
        # Upper outer pauldron wing flare gets subtle bounce from Jig_Pauldron_L/R
        if c.z > 1.42 and abs(c.x) > 0.22:
            t = min(0.75, (abs(c.x) - 0.22) * 5.0)
            gname = "Jig_Pauldron_L" if c.x > 0 else "Jig_Pauldron_R"
            cbone = "Clavicle_L" if c.x > 0 else "Clavicle_R"
            for vg in vgroups:
                vg.remove([v.index])
            if cbone in vgroups:
                vgroups[cbone].add([v.index], 1.0 - t, "REPLACE")
            vgroups[gname].add([v.index], t, "REPLACE")
        # Flowing belt scale flare at outer hips
        elif 0.60 < c.z < 0.94 and abs(c.x) > 0.14:
            t = min(0.80, (0.94 - c.z) * 2.5)
            gname = "Jig_Hip_L" if c.x > 0 else "Jig_Hip_R"
            for vg in vgroups:
                vg.remove([v.index])
            if "Hips" in vgroups:
                vgroups["Hips"].add([v.index], 1.0 - t, "REPLACE")
            vgroups[gname].add([v.index], t, "REPLACE")
    deselect_all()
    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)


def build_outfit(piece: str, morph, armature: bpy.types.Object, col: bpy.types.Collection) -> bpy.types.Object:
    """Build textured AAA clothes, Poly Haven props, boots, headgear & Jig_* weights for ``piece``."""
    mats = ensure_materials()
    wb = WardrobeBuilder(piece, morph, mats)
    _BUILDERS[piece](wb)
    return wb.build_object(f"{piece.capitalize()}_Outfit", armature, col)
