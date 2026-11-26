"""
Procedural weapon meshes + socket / physics-chain metadata (Combat Physics Spec §2).

Every weapon PART is authored in its socket's rest frame:
    grip at the origin, blade/shaft pointing along -Y (forward), blade flat in the
    XY plane, cutting edge toward -X for right-hand parts (+X for left-hand parts).
At runtime the part is placed with:  M = M_char · (Pose_socket · Bind_socket⁻¹) · T(bind_head)

Materials are procedural PBR stand-ins named after the Poly Haven assets listed in
the spec (enable Poly Haven in the Blender MCP panel to swap in real textures).

Secondary-physics "bones" (tassels, chains, ribbons, rings, banners, fuses, flame
nodes) are exported as node chains in weapons.json and simulated at runtime with
Verlet integration — no skinning needed for the rigid weapon meshes.
"""

from __future__ import annotations

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from xq_common import b2r, collection, link, material

# ── Materials (Poly Haven stand-ins) ─────────────────────────────────────────
MATS = {
    "metal_plate_02":       dict(color=(0.62, 0.62, 0.66), metallic=1.0, roughness=0.32),
    "wood_lacquer":         dict(color=(0.45, 0.04, 0.03), metallic=0.0, roughness=0.25),
    "jade_ornament":        dict(color=(0.20, 0.75, 0.50), metallic=0.0, roughness=0.15),
    "steel_black":          dict(color=(0.08, 0.08, 0.09), metallic=1.0, roughness=0.35),
    "rock_boulder_01":      dict(color=(0.10, 0.09, 0.11), metallic=0.0, roughness=0.85),
    "rough_iron":           dict(color=(0.30, 0.29, 0.28), metallic=0.9, roughness=0.70),
    "damascus_steel":       dict(color=(0.70, 0.71, 0.74), metallic=1.0, roughness=0.22),
    "leather_straps":       dict(color=(0.24, 0.13, 0.06), metallic=0.0, roughness=0.75),
    "dark_metal_scratched": dict(color=(0.18, 0.18, 0.20), metallic=1.0, roughness=0.50),
    "bronze":               dict(color=(0.70, 0.45, 0.20), metallic=1.0, roughness=0.35),
    "cast_iron":            dict(color=(0.14, 0.13, 0.13), metallic=0.9, roughness=0.60),
    "brass_ornate":         dict(color=(0.85, 0.65, 0.25), metallic=1.0, roughness=0.25),
    "worn_steel":           dict(color=(0.55, 0.55, 0.57), metallic=1.0, roughness=0.45),
    "bamboo_wood":          dict(color=(0.68, 0.55, 0.30), metallic=0.0, roughness=0.55),
    "emissive_lava":        dict(color=(1.00, 0.35, 0.05), metallic=0.0, roughness=0.40,
                                 emission=(1.0, 0.4, 0.05), emission_strength=4.0),
    "engraved_gold":        dict(color=(1.00, 0.76, 0.30), metallic=1.0, roughness=0.20),
    "silk_red":             dict(color=(0.80, 0.05, 0.08), metallic=0.0, roughness=0.60),
    "mirror_steel":         dict(color=(0.86, 0.88, 0.92), metallic=1.0, roughness=0.06),
    "polished_gold":        dict(color=(1.00, 0.70, 0.18), metallic=1.0, roughness=0.10),
}


def mat(name):
    spec = dict(MATS[name])
    return material(f"PH_{name}", spec.pop("color"), **spec)


# ── Geometry primitives (into a shared bmesh, tagged by material index) ──────
class Builder:
    def __init__(self):
        self.bm = bmesh.new()
        self.mats: list[str] = []

    def _mi(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def _merge(self, tmp: bmesh.types.BMesh, m: str, xf: Matrix):
        bmesh.ops.transform(tmp, matrix=xf, verts=tmp.verts)
        mesh = bpy.data.meshes.new("tmp")
        tmp.to_mesh(mesh)
        tmp.free()
        idx = self._mi(m)
        for p in mesh.polygons:
            p.material_index = idx
        self.bm.from_mesh(mesh)
        bpy.data.meshes.remove(mesh)

    def cyl(self, m, y0, y1, r0, r1=None, seg=20, x=0.0, z=0.0):
        """Cylinder/cone along Y from y0 to y1."""
        r1 = r0 if r1 is None else r1
        tmp = bmesh.new()
        bmesh.ops.create_cone(tmp, cap_ends=True, segments=seg, radius1=r0, radius2=r1, depth=abs(y1 - y0))
        # cone is along Z centred at origin: rotate so +Z → direction y0→y1
        sign = 1 if y1 > y0 else -1
        xf = Matrix.Translation((x, (y0 + y1) / 2, z)) @ Matrix.Rotation(math.radians(-90 * sign), 4, "X")
        self._merge(tmp, m, xf)

    def box(self, m, center, size, rot=(0, 0, 0)):
        tmp = bmesh.new()
        bmesh.ops.create_cube(tmp, size=1.0)
        from mathutils import Euler
        xf = Matrix.Translation(center) @ Euler(rot).to_matrix().to_4x4() @ Matrix.Diagonal((*size, 1))
        self._merge(tmp, m, xf)

    def sphere(self, m, center, radius, scale=(1, 1, 1)):
        tmp = bmesh.new()
        bmesh.ops.create_uvsphere(tmp, u_segments=16, v_segments=10, radius=radius)
        xf = Matrix.Translation(center) @ Matrix.Diagonal((*scale, 1))
        self._merge(tmp, m, xf)

    def torus(self, m, center, R, r, axis="Y", seg=20, side=8):
        tmp = bmesh.new()
        rings = []
        for i in range(seg):
            a = 2 * math.pi * i / seg
            ring = []
            for j in range(side):
                b = 2 * math.pi * j / side
                p = Vector(((R + r * math.cos(b)) * math.cos(a), (R + r * math.cos(b)) * math.sin(a), r * math.sin(b)))
                ring.append(tmp.verts.new(p))
            rings.append(ring)
        for i in range(seg):
            for j in range(side):
                tmp.faces.new((rings[i][j], rings[(i + 1) % seg][j], rings[(i + 1) % seg][(j + 1) % side],
                               rings[i][(j + 1) % side]))
        rot = {"Z": Matrix.Identity(4), "Y": Matrix.Rotation(math.radians(90), 4, "X"),
               "X": Matrix.Rotation(math.radians(90), 4, "Y")}[axis]
        self._merge(tmp, m, Matrix.Translation(center) @ rot)

    def blade(self, m, edge_pts, spine_pts, thick):
        """
        Wedge blade in the XY plane. edge_pts / spine_pts: lists of (x, y) from base to
        tip (same length). Edge side is sharp (z=0), spine side has thickness.
        """
        tmp = bmesh.new()
        n = len(edge_pts)
        top_s = [tmp.verts.new((x, y, thick / 2)) for x, y in spine_pts]
        bot_s = [tmp.verts.new((x, y, -thick / 2)) for x, y in spine_pts]
        top_e = [tmp.verts.new((x, y, thick * 0.08)) for x, y in edge_pts]
        bot_e = [tmp.verts.new((x, y, -thick * 0.08)) for x, y in edge_pts]
        for i in range(n - 1):
            tmp.faces.new((top_s[i], top_s[i + 1], top_e[i + 1], top_e[i]))
            tmp.faces.new((bot_s[i], bot_e[i], bot_e[i + 1], bot_s[i + 1]))
            tmp.faces.new((top_e[i], top_e[i + 1], bot_e[i + 1], bot_e[i]))
            tmp.faces.new((top_s[i], bot_s[i], bot_s[i + 1], top_s[i + 1]))
        tmp.faces.new((top_s[0], top_e[0], bot_e[0], bot_s[0]))
        tmp.faces.new((top_s[-1], bot_s[-1], bot_e[-1], top_e[-1]))
        bmesh.ops.remove_doubles(tmp, verts=tmp.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(tmp, faces=tmp.faces)
        self._merge(tmp, m, Matrix.Identity(4))

    def to_object(self, name, col, mirror_x=False):
        if mirror_x:
            bmesh.ops.transform(self.bm, matrix=Matrix.Diagonal((-1, 1, 1, 1)), verts=self.bm.verts)
            bmesh.ops.reverse_faces(self.bm, faces=self.bm.faces)
        mesh = bpy.data.meshes.new(name)
        self.bm.to_mesh(mesh)
        self.bm.free()
        for mname in self.mats:
            mesh.materials.append(mat(mname))
        for p in mesh.polygons:
            p.use_smooth = False
        obj = bpy.data.objects.new(name, mesh)
        link(obj, col)
        return obj


def _curve(length, base_w, tip_w, curve, n=10, y0=0.0):
    """Edge/spine point lists for a (curved) blade from y0 going -Y."""
    edge, spine = [], []
    for i in range(n + 1):
        t = i / n
        y = y0 - length * t
        bow = curve * math.sin(t * math.pi * 0.5) ** 2
        w = base_w + (tip_w - base_w) * t
        if i == n:
            w = 0.0
        edge.append((-w * 0.5 + bow, y))
        spine.append((w * 0.5 + bow, y))
    return edge, spine


# ── Weapon part definitions ──────────────────────────────────────────────────
# Each returns (Builder, meta). meta: tip/base (blade segment), obb_width/thick,
# chains: [{name, nodes:[(x,y,z)...], behavior}], emitters.

def guandao():
    b = Builder()
    b.cyl("wood_lacquer", 0.95, -0.55, 0.019)
    b.cyl("engraved_gold", 0.98, 0.93, 0.024)
    b.cyl("metal_plate_02", -0.50, -0.62, 0.030, 0.026)                 # dragon-mouth collar
    b.sphere("engraved_gold", (0, -0.60, 0), 0.04, (1.2, 1.0, 1.0))
    b.box("engraved_gold", (0.025, -0.62, 0.0), (0.05, 0.03, 0.03))     # dragon snout
    e, s = _curve(0.48, 0.12, 0.05, 0.05, n=12, y0=-0.62)
    b.blade("metal_plate_02", [(x - 0.03, y) for x, y in e], [(x - 0.03, y) for x, y in s], 0.014)
    chains = [dict(name="GuanDao_Tassel", count=3, anchor=(0.0, -0.58, -0.04), seg=0.07,
                   behavior="spring_damper", color="silk_red")]
    return b, dict(base=(0, -0.62, 0), tip=(0.02, -1.10, 0), width=0.13, thick=0.03, chains=chains)


def dagger():
    b = Builder()
    b.cyl("steel_black", 0.10, -0.02, 0.014)
    b.sphere("jade_ornament", (0, 0.11, 0), 0.022)
    b.box("jade_ornament", (0, -0.03, 0), (0.07, 0.016, 0.02))
    e, s = _curve(0.22, 0.035, 0.012, 0.0, n=6, y0=-0.04)
    b.blade("steel_black", e, s, 0.008)
    chains = [dict(name="Dagger_Chain", count=2, anchor=(0.0, 0.13, 0.0), seg=0.05,
                   behavior="hinge_chain", color="jade_ornament")]
    return b, dict(base=(0, -0.04, 0), tip=(0, -0.26, 0), width=0.04, thick=0.02, chains=chains)


def crossbow():
    b = Builder()
    # Wrist-mounted: sits on top of the forearm, attached to LowerArm_L.
    b.box("steel_black", (0, -0.05, 0.05), (0.04, 0.22, 0.03))
    b.box("jade_ornament", (0, -0.15, 0.05), (0.20, 0.02, 0.015))
    b.cyl("steel_black", -0.05, -0.18, 0.006, x=0.0, z=0.075)
    return b, dict(base=(0, 0.04, 0.05), tip=(0, -0.18, 0.05), width=0.2, thick=0.04, chains=[])


def warhammer():
    b = Builder()
    b.cyl("rough_iron", 0.16, -0.42, 0.022)
    b.cyl("leather_straps", 0.10, -0.08, 0.026)
    b.box("rock_boulder_01", (0, -0.50, 0), (0.30, 0.16, 0.16))
    b.box("rough_iron", (0.155, -0.50, 0), (0.02, 0.18, 0.18))
    b.box("rough_iron", (-0.155, -0.50, 0), (0.02, 0.18, 0.18))
    chains = [dict(name="Hammer_Ribbon", count=4, anchor=(0.0, 0.16, 0.0), seg=0.06,
                   behavior="cloth_trail", color="silk_red")]
    return b, dict(base=(0, -0.42, 0), tip=(0, -0.60, 0), width=0.32, thick=0.18, chains=chains)


def scimitar():
    b = Builder()
    b.cyl("leather_straps", 0.10, -0.03, 0.015)
    b.sphere("bronze", (0, 0.11, 0), 0.02)
    b.box("bronze", (0, -0.04, 0), (0.09, 0.02, 0.025))
    e, s = _curve(0.62, 0.045, 0.06, 0.09, n=12, y0=-0.05)
    b.blade("damascus_steel", e, s, 0.008)
    return b, dict(base=(0, -0.05, 0), tip=(0.09, -0.67, 0), width=0.07, thick=0.02, chains=[])


def lance():
    b = Builder()
    # Slung across the back, attached to Chest.
    b.cyl("leather_straps", 0.9, -0.9, 0.016)
    b.cyl("damascus_steel", -0.9, -1.15, 0.03, 0.0)
    chains = [dict(name="Lance_Banner", count=3, anchor=(0.0, -0.85, 0.0), seg=0.09,
                   behavior="wind_sway", color="silk_red")]
    return b, dict(base=(0, -0.9, 0), tip=(0, -1.15, 0), width=0.06, thick=0.06, chains=chains)


def glaive():
    b = Builder()
    b.cyl("dark_metal_scratched", 0.85, -0.40, 0.021)
    b.cyl("bronze", -0.38, -0.46, 0.028)
    edge = [(-0.02 - 0.10 * math.sin(t * math.pi) * 0.6 - 0.05 * t, -0.46 - 0.62 * t) for t in [i / 10 for i in range(11)]]
    spine = [(0.03, -0.46 - 0.62 * t) for t in [i / 10 for i in range(11)]]
    edge[-1] = (0.03, -1.08)
    b.blade("dark_metal_scratched", edge, spine, 0.02)
    chains = [dict(name="Glaive_Ring", count=5, anchor=(0.045, -0.55, 0.0), seg=0.09,
                   behavior="ring_clatter", color="bronze", along=(0.0, -1.0, 0.0))]
    return b, dict(base=(0, -0.46, 0), tip=(-0.04, -1.08, 0), width=0.18, thick=0.03, chains=chains)


def hand_mortar():
    b = Builder()
    b.cyl("cast_iron", 0.30, -0.55, 0.065, 0.075, seg=24)
    b.cyl("brass_ornate", -0.55, -0.64, 0.10, 0.085, seg=24)          # dragon-mouth muzzle
    b.cyl("brass_ornate", 0.05, -0.02, 0.078, seg=24)
    b.cyl("brass_ornate", -0.30, -0.36, 0.082, seg=24)
    b.box("wood_lacquer", (0, 0.36, -0.03), (0.06, 0.18, 0.09))         # stock
    chains = [dict(name="Cannon_Fuse", count=3, anchor=(0.0, 0.22, 0.07), seg=0.03,
                   behavior="fuse_wiggle", color="brass_ornate")]
    return b, dict(base=(0, 0.0, 0), tip=(0, -0.64, 0), width=0.2, thick=0.2, chains=chains,
                   muzzle=(0, -0.66, 0))


def dao_sabre():
    b = Builder()
    b.cyl("bamboo_wood", 0.12, -0.03, 0.016)
    b.torus("worn_steel", (0, -0.04, 0), 0.035, 0.008, axis="Y")
    e, s = _curve(0.60, 0.045, 0.07, 0.07, n=12, y0=-0.05)
    b.blade("worn_steel", e, s, 0.009)
    return b, dict(base=(0, -0.05, 0), tip=(0.07, -0.65, 0), width=0.07, thick=0.02, chains=[])


def jian():
    """Advisor (22): a slim straight jian - long needle point, mirror steel, jade guard."""
    b = Builder()
    b.cyl("silk_red", 0.13, -0.02, 0.014)
    b.sphere("jade_ornament", (0, 0.145, 0), 0.02)
    b.box("jade_ornament", (0, -0.035, 0), (0.11, 0.02, 0.026))
    n = 14
    edge, spine = [], []
    for i in range(n + 1):
        t = i / n
        w = 0.034 * (1.0 - t ** 2.2) + 0.002            # straight, then a long tapering needle point
        y = -0.05 - 0.78 * t
        edge.append((-w * 0.5, y))
        spine.append((w * 0.5, y))
    edge[-1] = spine[-1] = (0.0, -0.83)
    b.blade("mirror_steel", edge, spine, 0.008)
    b.blade("mirror_steel", spine, edge, 0.008)         # double-edged
    return b, dict(base=(0, -0.05, 0), tip=(0, -0.83, 0), width=0.04, thick=0.012, chains=[])


def _gold_plate(b, y0, length, w0, w1):
    """One segment of the Dragon's blade: a gold plate with a hooked barb at its tip."""
    edge = [(-w0 * 0.5, y0), (-w1 * 0.5, y0 - length * 0.75), (-w1 * 0.75, y0 - length * 0.92), (0.0, y0 - length)]
    spine = [(w0 * 0.5, y0), (w1 * 0.5, y0 - length * 0.75), (w1 * 0.35, y0 - length * 0.92), (0.0, y0 - length)]
    b.blade("polished_gold", edge, spine, 0.022)
    b.blade("polished_gold", spine, edge, 0.022)


DRAGON_PLATES, DRAGON_PLATE_LEN = 6, 0.26


def gold_chainblade():
    """Dragon / Queen (22): the hilt of an original segmented gold sword. Its blade is six
    barbed plates on a cable, drawn at runtime (gold_segment): touching at rest, flying apart
    on a lengthening cable when it extends - the plates never change size."""
    b = Builder()
    b.cyl("leather_straps", 0.24, -0.02, 0.019)
    b.sphere("polished_gold", (0, 0.255, 0), 0.032)
    b.box("polished_gold", (0, -0.045, 0), (0.24, 0.035, 0.045))
    b.cyl("polished_gold", -0.02, -0.08, 0.028, 0.02)
    tip = -0.08 - DRAGON_PLATES * (DRAGON_PLATE_LEN + 0.01)
    return b, dict(base=(0, -0.08, 0), tip=(0, tip, 0), width=0.12, thick=0.03, chains=[])


def gold_segment():
    """One blade plate (the blade is DRAGON_PLATES of these)."""
    b = Builder()
    _gold_plate(b, 0.0, DRAGON_PLATE_LEN, 0.12, 0.095)
    return b, dict(base=(0, 0.0, 0), tip=(0, -DRAGON_PLATE_LEN, 0), width=0.12, thick=0.03, chains=[])


def short_spear():
    b = Builder()
    b.cyl("bamboo_wood", 0.55, -0.60, 0.016)
    b.cyl("worn_steel", -0.60, -0.82, 0.026, 0.0, seg=4)
    b.cyl("silk_red", -0.56, -0.60, 0.024)
    chains = [dict(name="Spear_Pendant", count=2, anchor=(0.0, -0.58, -0.02), seg=0.06,
                   behavior="pendulum", color="silk_red")]
    return b, dict(base=(0, -0.60, 0), tip=(0, -0.82, 0), width=0.05, thick=0.05, chains=chains)


def broadsword():
    b = Builder()
    b.cyl("engraved_gold", 0.13, -0.03, 0.017)
    b.sphere("engraved_gold", (0, 0.14, 0), 0.026)
    b.box("engraved_gold", (0, -0.04, 0), (0.16, 0.025, 0.03))
    e, s = _curve(0.80, 0.085, 0.07, 0.0, n=8, y0=-0.06)
    b.blade("emissive_lava", e, s, 0.012)
    nodes = [dict(name="Blade_Flame_Nodes", count=6, anchor=(0.0, -0.12, 0.0), seg=0.12,
                  behavior="flame", color="emissive_lava", along=(0.0, -1.0, 0.0))]
    return b, dict(base=(0, -0.06, 0), tip=(0, -0.86, 0), width=0.09, thick=0.02, chains=nodes)


def long_spear():
    """Horse: a long cavalry spear (two-handed, polearm grip)."""
    b = Builder()
    b.cyl("leather_straps", 0.70, -0.75, 0.017)
    b.cyl("bronze", -0.72, -0.78, 0.024)
    b.cyl("silk_red", -0.74, -0.80, 0.03, 0.02)
    edge = [(-0.035 * math.sin(t * math.pi) - 0.004, -0.78 - 0.30 * t) for t in [i / 8 for i in range(9)]]
    spine = [(0.035 * math.sin(t * math.pi) + 0.004, -0.78 - 0.30 * t) for t in [i / 8 for i in range(9)]]
    edge[-1] = spine[-1] = (0.0, -1.08)
    b.blade("damascus_steel", edge, spine, 0.016)
    chains = [dict(name="Spear_Banner", count=3, anchor=(0.0, -0.74, -0.03), seg=0.08,
                   behavior="wind_sway", color="silk_red")]
    return b, dict(base=(0, -0.78, 0), tip=(0, -1.08, 0), width=0.08, thick=0.03, chains=chains)


def war_spear():
    """General (23): a heavy gold-fitted war spear with a broad leaf blade and a red tassel."""
    b = Builder()
    b.cyl("wood_lacquer", 0.78, -0.78, 0.02)
    b.cyl("engraved_gold", 0.84, 0.76, 0.012, 0.03)
    b.cyl("engraved_gold", -0.74, -0.84, 0.03, 0.026)
    b.sphere("engraved_gold", (0, -0.86, 0), 0.042)
    n = 10
    edge = [(-0.06 * math.sin((i / n) ** 0.7 * math.pi) - 0.004, -0.86 - 0.44 * i / n) for i in range(n + 1)]
    spine = [(0.06 * math.sin((i / n) ** 0.7 * math.pi) + 0.004, -0.86 - 0.44 * i / n) for i in range(n + 1)]
    edge[-1] = spine[-1] = (0.0, -1.30)
    b.blade("metal_plate_02", edge, spine, 0.018)
    b.blade("metal_plate_02", spine, edge, 0.018)
    chains = [dict(name="GuanDao_Tassel", count=3, anchor=(0.0, -0.82, -0.04), seg=0.08,
                   behavior="spring_damper", color="silk_red")]
    return b, dict(base=(0, -0.86, 0), tip=(0, -1.30, 0), width=0.13, thick=0.03, chains=chains)


def kanabo():
    """Advisor: a studded iron-bound war club, swung two-handed."""
    b = Builder()
    b.cyl("leather_straps", 0.14, -0.06, 0.020)
    b.cyl("cast_iron", -0.06, -0.70, 0.030, 0.062, seg=16)
    for i in range(6):
        y = -0.18 - i * 0.095
        r = 0.034 + 0.0045 * i
        for k in range(8):
            a = 2 * math.pi * (k + 0.5 * (i % 2)) / 8
            b.sphere("brass_ornate", (math.cos(a) * r * 1.35, y, math.sin(a) * r * 1.35), 0.012)
    b.cyl("brass_ornate", -0.70, -0.74, 0.064, 0.05)
    return b, dict(base=(0, -0.10, 0), tip=(0, -0.74, 0), width=0.14, thick=0.14, chains=[])


def arbalest():
    """Elephant: a heavy two-handed crossbow (stock along -Y, limbs across the front)."""
    b = Builder()
    b.box("wood_lacquer", (0, 0.10, -0.02), (0.06, 0.30, 0.08))          # butt stock
    b.box("wood_lacquer", (0, -0.22, 0.0), (0.05, 0.42, 0.05))           # tiller
    b.box("rough_iron", (0, -0.40, 0.0), (0.09, 0.05, 0.07))             # bow mount
    for s in (-1, 1):
        b.box("dark_metal_scratched", (s * 0.20, -0.40 + 0.03, 0.0), (0.34, 0.035, 0.03), rot=(0, 0, s * 0.18))
    b.cyl("leather_straps", -0.32, -0.32, 0.003)
    b.box("steel_black", (0, -0.30, 0.035), (0.012, 0.40, 0.012))        # loaded bolt
    b.cyl("worn_steel", -0.50, -0.56, 0.012, 0.0, seg=4)
    return b, dict(base=(0, 0.0, 0), tip=(0, -0.56, 0), width=0.6, thick=0.1, chains=[],
                   muzzle=(0, -0.58, 0.035))


def longbow():
    """Elephant (20.3): an ornate imperial recurve warbow held in the LEFT fist.
    Socket frame: grip at origin, limbs along +-Y (-Y = top limb, +Y = bottom limb),
    belly toward -Z (forward), string side toward +Z (back at the archer).
    The string and nocked arrow are drawn at runtime from `bow_tips`."""
    b = Builder()
    b.cyl("leather_straps", 0.11, -0.11, 0.030)                          # thick leather-wrapped riser grip
    # Sculpted golden riser collars, arrow-rest shelf & center crest
    for s in (1, -1):
        b.cyl("engraved_gold", s * 0.105, s * 0.135, 0.036, 0.033)
        b.box("engraved_gold", (0.0, s * 0.14, -0.022), (0.068, 0.045, 0.026))
    b.box("engraved_gold", (0.0, 0.0, -0.034), (0.062, 0.16, 0.024))     # riser belly plate
    b.box("emissive_lava", (0.0, 0.0, -0.047), (0.026, 0.09, 0.012))     # glowing centerpiece rune
    b.box("engraved_gold", (-0.028, -0.055, -0.015), (0.032, 0.018, 0.042))  # arrow rest shelf

    n = 14
    for s in (1, -1):
        prev = None
        for i in range(n + 1):
            t = i / n
            y = s * (0.11 + 0.77 * t)
            flick = max(0.0, (t - 0.68) / 0.32)
            z = 0.22 * t * t - 0.055 * math.sin(t * math.pi) - 0.05 * flick * flick
            if prev is not None:
                (py, pz) = prev
                L = math.hypot(y - py, z - pz)
                ang = math.atan2(z - pz, y - py)
                w_x = 0.058 * (1.0 - 0.44 * t)
                t_z = 0.034 * (1.0 - 0.46 * t)
                cy, cz = (y + py) / 2, (z + pz) / 2
                # Main lacquered crimson limb body
                b.box("wood_lacquer", (0.0, cy, cz), (w_x, L + 0.006, t_z), rot=(ang, 0, 0))
                # Gilded spine inlay along outer belly so limbs read cleanly from every angle
                nx = -math.sin(ang) * s
                nz = -math.cos(ang) * s
                b.box("engraved_gold", (0.0, cy + nx * t_z * 0.42, cz + nz * t_z * 0.42),
                      (w_x * 0.46, L + 0.004, t_z * 0.34), rot=(ang, 0, 0))
                # Ornate limb bands & glowing ember inlays along the limbs
                if i in (4, 8, 11):
                    b.box("engraved_gold", (0.0, cy, cz), (w_x * 1.18, 0.028, t_z * 1.20), rot=(ang, 0, 0))
                if i in (5, 9):
                    b.box("emissive_lava", (0.0, cy + nx * t_z * 0.56, cz + nz * t_z * 0.56),
                          (w_x * 0.28, L * 0.78, 0.010), rot=(ang, 0, 0))
            prev = (y, z)
        # Recurve horn siyah finial & golden nock
        b.sphere("engraved_gold", (0.0, s * 0.88, 0.17), 0.024)
        b.box("engraved_gold", (0.0, s * 0.915, 0.155), (0.024, 0.065, 0.018), rot=(s * -0.45, 0, 0))
        b.sphere("emissive_lava", (0.0, s * 0.88, 0.145), 0.014)
    return b, dict(base=(0, 0.0, 0), tip=(0, -0.88, 0.17), width=0.07, thick=0.07, chains=[],
                   muzzle=(0, -0.04, -0.06), bow_tips=[(0.0, 0.88, 0.17), (0.0, -0.88, 0.17)])


# piece -> list of (part_id, builder_fn, attach_bone, mirror_x, offset, rot_steps)
# offset / rot_steps are in RAYLIB model axes (Y up, character faces +Z), applied
# at the attach bone's bind-pose head: M = D_bone · T(head + offset) · R(steps).
# Revision 7 (CLAUDE.md 18): one weapon per piece, held two-handed. It rides the
# right socket; the left hand grips the same weapon (xq_anims.left_hand).
# Revision 8 (CLAUDE.md 19): the General fights with two burning chains that are
# simulated at runtime (no rigid part); the Pawn carries a second sword on its back
# that only comes out for the special.
WEAPON_KITS = {
    "general":  [("spear", war_spear, "WeaponSocket_R", False, (0, 0, 0), [])],          # spear (23)
    "advisor":  [("sword", jian, "WeaponSocket_R", False, (0, 0, 0), [])],             # sharp jian (22)
    "elephant": [("bow", longbow, "WeaponSocket_L", False, (0, 0, 0), [])],
    "horse":    [("spear", long_spear, "WeaponSocket_R", False, (0, 0, 0), [])],
    "chariot":  [("guandao", guandao, "WeaponSocket_R", False, (0, 0, 0), [])],
    "cannon":   [("mortar", hand_mortar, "WeaponSocket_R", False, (0, 0, 0), [])],
    "soldier":  [("sword", dao_sabre, "WeaponSocket_R", False, (0, 0, 0), [])],      # one-handed (22)
    "queen":    [("sword", gold_chainblade, "WeaponSocket_R", False, (0, 0, 0), []),     # extending gold blade (22)
                 ("segment", gold_segment, "WeaponSocket_R", False, (0, 0, 0), [])],
}
# When a part is drawn: "special" = only during the special, "not_special" = otherwise.
PART_SHOW = {"soldier/sword_L": "special", "soldier/sword_back": "not_special", "queen/segment": "never"}
PIECE_FAMILY = {"general": "polearm", "chariot": "polearm", "horse": "polearm", "cannon": "cannon",
                "advisor": "sword", "soldier": "sword", "queen": "csword", "elephant": "bow"}


def _mirror_pt(p, mirror):
    return (-p[0], p[1], p[2]) if mirror else tuple(p)


def build_all():
    col = collection("XQ_Weapons", clear=True)
    parts = {}
    for piece, kit in WEAPON_KITS.items():
        for part_id, fn, bone, mirror, off, rot in kit:
            b, meta = fn()
            obj = b.to_object(f"W_{piece}_{part_id}", col, mirror_x=mirror)
            base = Vector(_mirror_pt(meta["base"], mirror))
            tip = Vector(_mirror_pt(meta["tip"], mirror))
            axis = (tip - base).normalized()
            chains = []
            for ch in meta["chains"]:
                anchor = Vector(_mirror_pt(ch["anchor"], mirror))
                along = Vector(ch.get("along", (0, 0, -1)))   # default: hang down
                nodes = [anchor + along * ch["seg"] * i for i in range(ch["count"] + 1)]
                chains.append(dict(name=ch["name"], bones=[f"{ch['name']}_{i + 1:02d}" for i in range(ch["count"])],
                                   behavior=ch["behavior"], color=ch["color"], segment=ch["seg"],
                                   nodes=[b2r(n) for n in nodes]))
            parts[f"{piece}/{part_id}"] = dict(
                piece=piece, part=part_id, file=f"weapons/{obj.name}.glb", attach_bone=bone,
                offset=list(off), rot_steps=[[ax, deg] for ax, deg in rot],
                blade_base=b2r(base), blade_tip=b2r(tip),
                obb=dict(center=b2r((base + tip) / 2), axis=b2r(axis),
                         half_extents=[round((tip - base).length / 2 + 0.03, 4),
                                       round(meta["width"] / 2 + 0.02, 4), round(meta["thick"] / 2 + 0.02, 4)]),
                chains=chains,
                muzzle=b2r(_mirror_pt(meta["muzzle"], mirror)) if "muzzle" in meta else None,
                show=PART_SHOW.get(f"{piece}/{part_id}", "always"),
                bow_tips=[b2r(_mirror_pt(t, mirror)) for t in meta["bow_tips"]] if "bow_tips" in meta else None,
                object=obj.name,
            )
    print("weapon parts:", len(parts))
    return parts


def attach_preview(piece: str, armature) -> None:
    """Parent a piece's weapon parts to their bones (Blender preview only)."""
    from xq_common import quat_from_axes
    for obj in bpy.data.collections["XQ_Weapons"].objects:
        obj.hide_viewport = True
    for part_id, _fn, bone, _mirror, off, rot in WEAPON_KITS[piece]:
        obj = bpy.data.objects[f"W_{piece}_{part_id}"]
        obj.hide_viewport = False
        b = armature.data.bones[bone]
        # raylib → Blender axes for the attach offset / rotation steps
        off_b = Vector((off[0], -off[2], off[1]))
        steps_b = [({"X": "X", "Y": "Z", "Z": "Y"}[ax], -deg if ax == "Z" else deg) for ax, deg in rot]
        local = Matrix.Translation(b.head_local + off_b) @ quat_from_axes(steps_b).to_matrix().to_4x4()
        obj.parent = armature
        obj.parent_type = "BONE"
        obj.parent_bone = bone
        obj.matrix_parent_inverse = (armature.matrix_world @ b.matrix_local
                                     @ Matrix.Translation((0, b.length, 0))).inverted()
        obj.matrix_basis = local
