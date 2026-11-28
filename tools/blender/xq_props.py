"""
Arena props for the duel kits and pickups (CLAUDE.md 19).

Authored in Blender space (Z up, forward -Y) and exported as rigid GLBs to
assets/models/props/<name>.glb; the glTF exporter turns them Y-up for raylib.

    pill            heal pickup (green capsule)
    soda_can        enhancement pickup (blue can)
    meteor          General ultimate (rock with molten cracks)
    atomic_bomb     Cannon ultimate (fat bomb, nose down)
    war_chariot     Chariot ultimate (body + shafts + scythes; wheels separate)
    chariot_wheel   spun at runtime
    watchtower      Elephant special structure (2.4 m square, 3.25 m deck)
"""

from __future__ import annotations

import math
import random

import bmesh
from mathutils import Matrix, Vector

from xq_common import collection
from xq_weapons import Builder

PROP_MATS = {
    "pill_green":   dict(color=(0.15, 0.95, 0.35), metallic=0.0, roughness=0.15),
    "pill_white":   dict(color=(0.92, 0.95, 0.92), metallic=0.0, roughness=0.20),
    "can_blue":     dict(color=(0.10, 0.45, 1.00), metallic=0.8, roughness=0.25),
    "can_silver":   dict(color=(0.80, 0.82, 0.86), metallic=1.0, roughness=0.20),
    "meteor_rock":  dict(color=(0.16, 0.13, 0.12), metallic=0.0, roughness=0.90),
    "bomb_olive":   dict(color=(0.28, 0.33, 0.20), metallic=0.55, roughness=0.42),
    "bomb_yellow":  dict(color=(0.98, 0.80, 0.08), metallic=0.25, roughness=0.35),
    "bomb_steel":   dict(color=(0.14, 0.15, 0.17), metallic=0.82, roughness=0.32),
    "bomb_red":     dict(color=(0.86, 0.10, 0.08), metallic=0.35, roughness=0.32),
    "rpg_olive":    dict(color=(0.24, 0.30, 0.17), metallic=0.45, roughness=0.45),
    "rpg_copper":   dict(color=(0.82, 0.44, 0.18), metallic=0.88, roughness=0.26),
    "rpg_steel":    dict(color=(0.18, 0.19, 0.21), metallic=0.85, roughness=0.30),
    "chariot_wood": dict(color=(0.36, 0.12, 0.05), metallic=0.0, roughness=0.55),
    "horse_coat":   dict(color=(0.30, 0.17, 0.09), metallic=0.0, roughness=0.60),
    "horse_mane":   dict(color=(0.05, 0.04, 0.04), metallic=0.0, roughness=0.70),
    "missile_white": dict(color=(0.88, 0.89, 0.90), metallic=0.4, roughness=0.30),
    "missile_red":  dict(color=(0.80, 0.08, 0.08), metallic=0.5, roughness=0.30),
    "nuke_black":   dict(color=(0.06, 0.06, 0.07), metallic=0.7, roughness=0.35),
    "hazard_yellow": dict(color=(1.00, 0.78, 0.05), metallic=0.2, roughness=0.40),
}


def _cylz(b: Builder, m, z0, z1, r0, r1=None, seg=24, x=0.0, y=0.0):
    r1 = r0 if r1 is None else r1
    tmp = bmesh.new()
    bmesh.ops.create_cone(tmp, cap_ends=True, segments=seg, radius1=r0, radius2=r1, depth=abs(z1 - z0))
    flip = Matrix.Identity(4) if z1 > z0 else Matrix.Rotation(math.pi, 4, "X")
    b._merge(tmp, m, Matrix.Translation((x, y, (z0 + z1) / 2)) @ flip)


def _cylx(b: Builder, m, x0, x1, r, seg=20, y=0.0, z=0.0):
    tmp = bmesh.new()
    bmesh.ops.create_cone(tmp, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=abs(x1 - x0))
    b._merge(tmp, m, Matrix.Translation(((x0 + x1) / 2, y, z)) @ Matrix.Rotation(math.radians(90), 4, "Y"))


def pill():
    b = Builder()
    r, half = 0.16, 0.16
    _cylx(b, "pill_green", -half, 0.0, r)
    _cylx(b, "pill_white", 0.0, half, r)
    b.sphere("pill_green", (-half, 0, 0), r)
    b.sphere("pill_white", (half, 0, 0), r)
    return b


def soda_can():
    b = Builder()
    _cylz(b, "can_blue", 0.03, 0.42, 0.15)
    _cylz(b, "can_silver", 0.0, 0.03, 0.13, 0.15)
    _cylz(b, "can_silver", 0.42, 0.46, 0.15, 0.12)
    _cylz(b, "can_silver", 0.46, 0.475, 0.12)
    b.box("can_silver", (0.0, 0.03, 0.482), (0.05, 0.08, 0.01))          # ring pull
    _cylz(b, "pill_white", 0.17, 0.27, 0.152)                             # label band
    return b


def meteor():
    b = Builder()
    tmp = bmesh.new()
    bmesh.ops.create_icosphere(tmp, subdivisions=3, radius=0.7)
    rnd = random.Random(7)
    bumps = [(Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))).normalized(),
              rnd.uniform(0.06, 0.18)) for _ in range(14)]
    for v in tmp.verts:
        n = v.co.normalized()
        dent = sum(h * max(0.0, n.dot(d)) ** 6 for d, h in bumps)
        v.co = n * (0.7 + 0.08 * math.sin(n.x * 9) * math.cos(n.y * 7) - dent)
    b._merge(tmp, "meteor_rock", Matrix.Identity(4))
    for d, h in bumps[:6]:
        b.sphere("emissive_lava", tuple(d * (0.7 - h * 0.6)), 0.08 + h * 0.4, (1.0, 1.0, 0.5))
    return b


def atomic_bomb():
    """Cannon ult: iconic Fat Man / Mk-4 tactical atomic bomb, nose pointing down (-Z)."""
    b = Builder()
    # Heavy bulbous steel casing (Fat Man egg silhouette, nose at -Z, tail at +Z)
    b.sphere("bomb_olive", (0, 0, 0.0), 0.82, (1.0, 1.0, 1.32))
    # Armored equatorial bolted steel seam & hazard stripes
    b.torus("bomb_steel", (0, 0, 0.0), 0.825, 0.036, axis="Z", seg=32)
    b.torus("bomb_yellow", (0, 0, -0.34), 0.77, 0.055, axis="Z", seg=32)
    b.torus("nuke_black", (0, 0, -0.45), 0.725, 0.032, axis="Z", seg=32)
    b.torus("bomb_yellow", (0, 0, 0.38), 0.76, 0.048, axis="Z", seg=32)
    # 12 equatorial rivets + 4 radar/altimeter antenna nubs around upper belly
    for k in range(12):
        a = k * (2.0 * math.pi / 12.0)
        b.sphere("bomb_steel", (math.cos(a) * 0.84, math.sin(a) * 0.84, 0.0), 0.034)
    for k in range(4):
        a = k * (math.pi / 2.0) + math.pi / 4.0
        b.box("bomb_steel", (math.cos(a) * 0.78, math.sin(a) * 0.78, -0.18), (0.07, 0.16, 0.05),
              rot=(0, 0, a))
    # Armored nose fuse cap + crimson arming tip + 4 impact fuse prongs (pointing down -Z)
    _cylz(b, "bomb_steel", -1.16, -0.96, 0.24, 0.40, seg=24)
    _cylz(b, "bomb_red", -1.28, -1.16, 0.09, 0.24, seg=20)
    b.sphere("bomb_red", (0, 0, -1.29), 0.095)
    for k in range(4):
        a = k * (math.pi / 2.0)
        b.box("bomb_steel", (math.cos(a) * 0.19, math.sin(a) * 0.19, -1.19), (0.025, 0.08, 0.18),
              rot=(math.sin(a) * 0.35, -math.cos(a) * 0.35, a))
    # Tapered tail neck
    _cylz(b, "bomb_steel", 0.90, 1.38, 0.48, 0.30, seg=24)
    _cylz(b, "bomb_olive", 1.38, 1.72, 0.30, 0.18, seg=24)
    # Cruciform inner tail fins
    for k in range(4):
        a = k * (math.pi / 2.0)
        b.box("bomb_olive", (math.cos(a) * 0.40, math.sin(a) * 0.40, 1.54), (0.045, 0.72, 0.68),
              rot=(0, 0, a + math.pi / 2.0))
    # Iconic Fat Man California-parachute / square box-shroud stabilizer assembly
    shroud_r = 0.74
    shroud_z = 1.62
    shroud_h = 0.56
    for s in (-1, 1):
        b.box("bomb_olive", (0, s * shroud_r, shroud_z), (shroud_r * 2.04, 0.045, shroud_h))
        b.box("bomb_olive", (s * shroud_r, 0, shroud_z), (0.045, shroud_r * 2.04, shroud_h))
        b.box("bomb_yellow", (0, s * (shroud_r + 0.01), shroud_z + 0.19), (shroud_r * 2.06, 0.055, 0.075))
        b.box("bomb_yellow", (s * (shroud_r + 0.01), 0, shroud_z + 0.19), (0.055, shroud_r * 2.06, 0.075))
    # Rear cross-strut & steel corner ribs on the box shroud
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.box("bomb_steel", (sx * shroud_r, sy * shroud_r, shroud_z), (0.08, 0.08, shroud_h + 0.04))
    return b


def war_chariot():
    b = Builder()
    b.box("chariot_wood", (0, 0.2, 0.75), (1.6, 1.3, 0.12))               # floor
    b.box("chariot_wood", (0, -0.42, 1.05), (1.6, 0.08, 0.6))             # front guard
    for s in (-1, 1):
        b.box("chariot_wood", (s * 0.78, 0.2, 1.0), (0.06, 1.3, 0.45))    # side rails
        b.box("engraved_gold", (s * 0.80, 0.2, 1.24), (0.08, 1.35, 0.05))
        b.cyl("chariot_wood", 0.0, -2.4, 0.05, x=s * 0.45, z=0.85)        # draft shafts (forward -Y)
    _cylx(b, "rough_iron", -1.15, 1.15, 0.06, z=0.55)                     # axle
    for s in (-1, 1):                                                      # hub scythes
        b.box("worn_steel", (s * 1.35, 0.0, 0.55), (0.45, 0.06, 0.03))
    _cylz(b, "chariot_wood", 1.2, 3.0, 0.03, x=0.6, y=0.65)              # banner pole
    b.box("silk_red", (0.6, 0.98, 2.65), (0.02, 0.65, 0.6))
    return b


def chariot_wheel():
    b = Builder()
    b.torus("chariot_wood", (0, 0, 0), 0.55, 0.05, axis="X", seg=28, side=8)
    _cylx(b, "bronze", -0.10, 0.10, 0.09)
    for k in range(8):
        a = k * math.pi / 4
        b.box("chariot_wood", (0, math.cos(a) * 0.27, math.sin(a) * 0.27), (0.04, 0.03, 0.54), rot=(a, 0, 0))
    return b


def watchtower():
    b = Builder()
    h, s = 3.25, 1.2
    for x in (-1, 1):
        for y in (-1, 1):
            b.box("chariot_wood", (x * (s - 0.1), y * (s - 0.1), h / 2), (0.2, 0.2, h))
    b.box("chariot_wood", (0, 0, h - 0.12), (2 * s, 2 * s, 0.25))         # deck
    for z in (0.9, 1.9):                                                  # cross braces
        for y in (-1, 1):
            b.box("leather_straps", (0, y * (s - 0.1), z), (2 * s, 0.08, 0.08))
        for x in (-1, 1):
            b.box("leather_straps", (x * (s - 0.1), 0, z), (0.08, 2 * s, 0.08))
    for x in (-1, 1):                                                     # railing
        b.box("engraved_gold", (x * (s - 0.05), 0, h + 0.35), (0.06, 2 * s, 0.06))
    for y in (-1, 1):
        b.box("engraved_gold", (0, y * (s - 0.05), h + 0.35), (2 * s, 0.06, 0.06))
    for k in range(9):                                                    # ladder rungs (front)
        b.box("bronze", (0, -s - 0.02, 0.3 + k * 0.33), (0.6, 0.05, 0.05))
    _cylz(b, "chariot_wood", h, h + 1.6, 0.03, x=s - 0.1, y=s - 0.1)
    b.box("silk_red", (s - 0.1, s - 0.45, h + 1.3), (0.02, 0.6, 0.45))
    return b


PROPS = {"pill": pill, "soda_can": soda_can, "meteor": meteor, "atomic_bomb": atomic_bomb,
         "war_chariot": war_chariot, "chariot_wheel": chariot_wheel, "watchtower": watchtower}


def horse():
    """War horse the Horse piece rides during its ultimate (23). Faces -Y; legs are a
    separate prop (horse_leg) swung at runtime."""
    b = Builder()
    b.sphere("horse_coat", (0, 0.0, 1.15), 0.34, (0.95, 2.3, 1.0))                              # barrel
    b.sphere("horse_coat", (0, -0.62, 1.22), 0.30, (0.9, 1.1, 1.05))                            # chest
    b.sphere("horse_coat", (0, 0.62, 1.20), 0.31, (0.95, 1.1, 1.05))                            # hindquarters
    b.box("horse_coat", (0, -0.95, 1.62), (0.22, 0.30, 0.80), rot=(math.radians(32), 0, 0))     # neck
    b.box("horse_coat", (0, -1.30, 1.98), (0.20, 0.52, 0.24), rot=(math.radians(22), 0, 0))     # head
    for s in (-1, 1):
        b.box("horse_coat", (s * 0.07, -1.10, 2.16), (0.05, 0.05, 0.14))                        # ears
    b.box("horse_mane", (0, -0.84, 1.80), (0.06, 0.20, 0.75), rot=(math.radians(32), 0, 0))     # mane
    b.box("horse_mane", (0, 1.04, 1.05), (0.10, 0.12, 0.70), rot=(math.radians(18), 0, 0))      # tail
    b.box("silk_red", (0, 0.05, 1.47), (0.66, 0.80, 0.04))                                      # saddle cloth
    b.box("leather_straps", (0, 0.05, 1.52), (0.50, 0.58, 0.08))                                # saddle
    b.box("engraved_gold", (0, -1.48, 1.90), (0.22, 0.04, 0.10), rot=(math.radians(22), 0, 0))  # bridle band
    return b


def horse_leg():
    """One leg, pivot (hip / shoulder) at the origin, hanging down -Z."""
    b = Builder()
    _cylz(b, "horse_coat", -0.50, 0.0, 0.065, 0.095, seg=10)
    _cylz(b, "horse_coat", -0.92, -0.50, 0.045, 0.06, seg=10)
    _cylz(b, "horse_mane", -1.0, -0.92, 0.065, 0.06, seg=10)
    return b


def _cyly(b, m, y0, y1, r0, r1=None, seg=24):
    """Cone / cylinder along Blender Y from y0 (radius r0) to y1 (radius r1)."""
    r1 = r0 if r1 is None else r1
    tmp = bmesh.new()
    bmesh.ops.create_cone(tmp, cap_ends=True, segments=seg, radius1=r0, radius2=r1, depth=abs(y1 - y0))
    # create_cone runs along +Z from radius1 (-depth/2) to radius2 (+depth/2): turn +Z toward y1 - y0
    rot = Matrix.Rotation(math.radians(-90 if y1 > y0 else 90), 4, "X")
    b._merge(tmp, m, Matrix.Translation((0, (y0 + y1) / 2, 0)) @ rot)


def siege_missile():
    """Chariot ult (25): the Chariot turned rocket. Nose along -Y (Blender) = +Z runtime
    after the exporter, ~2.3 m long so it reads at duel distance."""
    b = Builder()
    _cyly(b, "missile_white", 0.90, -0.85, 0.20)                          # body
    _cyly(b, "missile_red", -0.85, -1.25, 0.20, 0.02)                     # nose cone
    _cyly(b, "missile_red", -0.30, -0.40, 0.205)                          # red band
    _cyly(b, "engraved_gold", 0.55, 0.62, 0.205)                          # gold band
    _cyly(b, "rough_iron", 0.90, 1.08, 0.17, 0.12, seg=20)                # nozzle
    for k in range(4):                                                    # tail fins + canards
        a = k * math.pi / 2 + math.pi / 4
        b.box("missile_red", (math.cos(a) * 0.32, 0.72, math.sin(a) * 0.32), (0.03, 0.42, 0.26),
              rot=(0, math.pi / 2 - a, 0))
        b.box("missile_white", (math.cos(a) * 0.25, -0.45, math.sin(a) * 0.25), (0.02, 0.22, 0.10),
              rot=(0, math.pi / 2 - a, 0))
    return b


def mini_nuke():
    """Cannon ult (25): a slim mini nuke that slots into the mortar bore (r 0.065).
    Nose along -Y (Blender), centred on its 0.34 m length."""
    b = Builder()
    _cyly(b, "nuke_black", 0.10, -0.08, 0.055)                            # body
    _cyly(b, "hazard_yellow", -0.08, -0.17, 0.055, 0.012, seg=20)         # warhead nose
    _cyly(b, "hazard_yellow", 0.02, -0.01, 0.056)                         # stripe
    _cyly(b, "nuke_black", 0.10, 0.17, 0.045, 0.03, seg=16)               # tail
    for k in range(4):
        a = k * math.pi / 2
        b.box("hazard_yellow", (math.cos(a) * 0.05, 0.14, math.sin(a) * 0.05), (0.008, 0.07, 0.03),
              rot=(0, math.pi / 2 - a, 0))
    return b


def rpg_rocket():
    """Cannon basic/special RPG-7 style rocket warhead. Nose along -Y (Blender) = +Z runtime."""
    b = Builder()
    # Piezoelectric nose standoff fuse probe & tip cap
    _cyly(b, "rpg_steel", -0.44, -0.56, 0.022, 0.010, seg=14)
    _cyly(b, "rpg_copper", -0.56, -0.60, 0.014, 0.008, seg=12)
    # Iconic bulbous PG-7V shaped-charge warhead
    _cyly(b, "rpg_olive", -0.22, -0.44, 0.105, 0.022, seg=24)             # forward nose cone
    _cyly(b, "rpg_olive", -0.10, -0.22, 0.105, 0.105, seg=24)             # warhead collar
    _cyly(b, "hazard_yellow", -0.13, -0.19, 0.108, 0.108, seg=24)         # stenciled yellow band
    _cyly(b, "bomb_red", -0.22, -0.25, 0.104, 0.095, seg=24)              # red arming stripe
    _cyly(b, "rpg_olive", 0.04, -0.10, 0.044, 0.105, seg=24)              # tapered aft cone
    # Rocket motor tube + booster collar + nozzle throat
    _cyly(b, "rpg_steel", 0.38, 0.04, 0.038, 0.042, seg=20)               # booster shaft
    _cyly(b, "rpg_copper", 0.12, 0.06, 0.046, 0.046, seg=20)              # copper booster collar
    _cyly(b, "rpg_steel", 0.48, 0.38, 0.056, 0.038, seg=20)               # flared exhaust bell
    _cyly(b, "emissive_lava", 0.49, 0.41, 0.036, 0.026, seg=16)           # white-hot exhaust throat
    # 4 deployed rear stabilizer fins
    for k in range(4):
        a = k * (math.pi / 2.0) + math.pi / 4.0
        b.box("rpg_steel", (math.cos(a) * 0.095, 0.36, math.sin(a) * 0.095), (0.012, 0.19, 0.12),
              rot=(0, math.pi / 2.0 - a, 0))
    return b


PROPS.update({"horse": horse, "horse_leg": horse_leg, "siege_missile": siege_missile,
              "mini_nuke": mini_nuke, "rpg_rocket": rpg_rocket})


def build_all():
    import xq_weapons
    xq_weapons.MATS.update(PROP_MATS)
    col = collection("XQ_Props", clear=True)
    out = {}
    for name, fn in PROPS.items():
        out[name] = fn().to_object(f"P_{name}", col)
    print("props:", len(out))
    return out
