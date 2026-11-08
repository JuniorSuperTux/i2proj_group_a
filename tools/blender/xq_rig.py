"""
Unified 54-bone humanoid armature (Combat Physics Spec §1.1).

Bone budget (54):
    Core 25   Root, Hips, Spine_01, Spine_02, Chest, Neck, Head,
              Clavicle/UpperArm/LowerArm/Hand/WeaponSocket _L/_R (10),
              Thigh/Calf/Foot/Toes _L/_R (8)
    Face 1    Jaw
    Hands 28  per hand: Thumb_01-03, Index_01-03, Middle_01-03, Ring_01-03, Pinky_01-02

Rest pose is a T-pose, character faces -Y, LEFT = +X, ~1.80 m tall.
WeaponSocket bones point forward (-Y) out of the closed fist: a weapon authored with
its grip at the origin and blade along -Y sits correctly in the hand at rest.
"""

from __future__ import annotations

import bpy
from mathutils import Vector

from xq_common import collection, link, deselect_all

ARMATURE_NAME = "XQ_Armature"

# (name, parent, head, tail, deform) — left side only for limbs; mirrored below.
_CORE = [
    ("Root",     None,       (0, 0, 0.00), (0, 0, 0.20), False),
    ("Hips",     "Root",     (0, 0, 0.97), (0, 0, 1.08), True),
    ("Spine_01", "Hips",     (0, 0, 1.08), (0, 0, 1.20), True),
    ("Spine_02", "Spine_01", (0, 0, 1.20), (0, 0, 1.32), True),
    ("Chest",    "Spine_02", (0, 0, 1.32), (0, 0, 1.47), True),
    ("Neck",     "Chest",    (0, 0, 1.47), (0, -0.01, 1.58), True),
    ("Head",     "Neck",     (0, -0.01, 1.58), (0, 0, 1.80), True),
    ("Jaw",      "Head",     (0, -0.02, 1.63), (0, -0.09, 1.60), True),
]

_LEFT = [
    ("Clavicle_L",     "Chest",       (0.03, 0.0, 1.43), (0.17, 0.0, 1.44), True),
    ("UpperArm_L",     "Clavicle_L",  (0.17, 0.0, 1.44), (0.44, 0.0, 1.44), True),
    ("LowerArm_L",     "UpperArm_L",  (0.44, 0.0, 1.44), (0.69, 0.0, 1.44), True),
    ("Hand_L",         "LowerArm_L",  (0.69, 0.0, 1.44), (0.78, 0.0, 1.44), True),
    ("WeaponSocket_L", "Hand_L",      (0.765, 0.0, 1.43), (0.765, -0.12, 1.43), False),
    ("Thigh_L",        "Hips",        (0.10, 0.0, 0.95), (0.10, 0.0, 0.52), True),
    ("Calf_L",         "Thigh_L",     (0.10, 0.0, 0.52), (0.10, 0.02, 0.09), True),
    ("Foot_L",         "Calf_L",      (0.10, 0.02, 0.09), (0.10, -0.10, 0.03), True),
    ("Toes_L",         "Foot_L",      (0.10, -0.10, 0.03), (0.10, -0.18, 0.03), True),
]


def _finger_bones() -> list[tuple]:
    bones = []
    # Thumb angles out forward from the palm.
    t0 = Vector((0.715, -0.03, 1.43))
    tdir = Vector((0.45, -0.85, -0.25)).normalized()
    prev, p = "Hand_L", t0
    for i, seg in enumerate((0.035, 0.03, 0.025), start=1):
        q = p + tdir * seg
        bones.append((f"Thumb_0{i}_L", prev, tuple(p), tuple(q), True))
        prev, p = f"Thumb_0{i}_L", q
    for name, y, segs in (("Index", -0.03, (0.035, 0.025, 0.02)),
                          ("Middle", -0.01, (0.038, 0.027, 0.021)),
                          ("Ring", 0.01, (0.035, 0.025, 0.02)),
                          ("Pinky", 0.03, (0.03, 0.022))):
        prev, p = "Hand_L", Vector((0.78, y, 1.44))
        for i, seg in enumerate(segs, start=1):
            q = p + Vector((seg, 0.0, -seg * 0.08))
            bones.append((f"{name}_0{i}_L", prev, tuple(p), tuple(q), True))
            prev, p = f"{name}_0{i}_L", q
    return bones


def _mirror(entry):
    name, parent, h, t, deform = entry
    m = lambda s: s[:-2] + "_R" if s and s.endswith("_L") else s
    return (m(name), m(parent), (-h[0], h[1], h[2]), (-t[0], t[1], t[2]), deform)


def bone_table() -> list[tuple]:
    left = _LEFT + _finger_bones()
    return _CORE + left + [_mirror(b) for b in left]


BONE_NAMES = [b[0] for b in bone_table()]
assert len(BONE_NAMES) == 54, len(BONE_NAMES)


def build_armature(name: str = ARMATURE_NAME, col_name: str = "XQ_Rig") -> bpy.types.Object:
    col = collection(col_name, clear=True)
    arm_data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, arm_data)
    link(arm, col)
    arm_data.display_type = "STICK"
    arm.show_in_front = True

    deselect_all()
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones
    for bname, parent, head, tail, deform in bone_table():
        b = eb.new(bname)
        b.head, b.tail = Vector(head), Vector(tail)
        b.roll = 0.0
        b.use_deform = deform
        if parent:
            b.parent = eb[parent]
            b.use_connect = (Vector(head) - eb[parent].tail).length < 1e-4 and not bname.startswith("WeaponSocket")
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm
