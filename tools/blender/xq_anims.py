"""
Animation library (Combat Physics Spec §3.1).

Clips are authored with an IK control rig (hand / foot targets + poles) and then
baked to plain FK pose keys on the shared 54-bone armature, so the exported clips
contain bone transforms only.

Two weapon families share the same 10 clip names:
    dual    — one weapon per hand / one-handed weapons (Soldier, Advisor, Elephant,
              Horse, Queen)
    polearm — two-handed long weapons held by WeaponSocket_R with the left hand on
              the shaft (General, Chariot, Cannon)

Key-pose vocabulary (all positions in ARMATURE space, chest-relative at rest,
character faces -Y, LEFT = +X):
    hips   (dx, dy, dz) offset from rest   spine / chest / head  [(axis, deg), ...]
    hR/hL  (wrist_pos, blade_dir, palm_normal)
    fR/fL  ankle position                   grip  0 = open hand, 1 = fist
"""

from __future__ import annotations

import math

import bpy
from mathutils import Matrix, Quaternion, Vector

from xq_common import FPS, collection, deselect_all, link, quat_from_axes
from xq_rig import ARMATURE_NAME

CLIP_NAMES = [
    "Anim_Idle", "Anim_Run", "Anim_Attack_Light_01", "Anim_Attack_Light_02",
    "Anim_Attack_Heavy", "Anim_Special_Launch", "Anim_Air_Hover_Attack",
    "Anim_Block_Hold", "Anim_HitStop_Recoil", "Anim_Shatter_Death", "Anim_Air_Idle",
]
LOOPING = {"Anim_Idle", "Anim_Run", "Anim_Air_Hover_Attack", "Anim_Block_Hold", "Anim_Air_Idle"}
FAMILIES = ("dual", "polearm")
POLE_GRIP_SPACING = 0.38   # left wrist sits this far down the shaft from the right

REST_FEET = {"L": (0.10, 0.02, 0.09), "R": (-0.10, 0.02, 0.09)}
POLE_ARM_REST = {"L": (0.55, 0.45, 0.95), "R": (-0.55, 0.45, 0.95)}


# ── Pose vocabulary helpers ──────────────────────────────────────────────────
def V(*a):
    return Vector(a)


def mirror_hand(h):
    """Mirror a right-hand spec to the left (x → -x)."""
    p, d, n = h
    return (V(-p[0], p[1], p[2]), V(-d[0], d[1], d[2]), V(-n[0], n[1], n[2]))


def guard_dual():
    hR = (V(-0.25, -0.34, 1.30), V(-0.10, -0.60, 0.80), V(1, 0, 0))
    hL = (V(0.27, -0.26, 1.22), V(0.15, -0.70, 0.55), V(-1, 0, 0))
    return dict(hips=(0, 0.02, -0.05), spine=[("X", 4)], chest=[("Z", -6)], head=[("Z", 6)],
                hR=hR, hL=hL, fL=(0.15, -0.10, 0.09), fR=(-0.14, 0.12, 0.09), grip=1.0)


def guard_pole():
    hR = (V(-0.20, -0.36, 1.26), V(0.05, -0.75, 0.66), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 5)], chest=[("Z", -12)], head=[("Z", 10)],
                hR=hR, fL=(0.16, -0.12, 0.09), fR=(-0.14, 0.14, 0.09), grip=1.0)


def P(base, **over):
    out = dict(base)
    out.update(over)
    return out


def _clips_dual():
    g = guard_dual()
    gb = P(g, hips=(0, 0.02, -0.065), spine=[("X", 6)])
    C = {}
    C["Anim_Idle"] = (120, [(0, g), (60, gb), (120, g)])
    lean = [("X", 16)]
    C["Anim_Run"] = (40, [
        (0,  P(g, hips=(0, -0.05, -0.07), spine=lean, fL=(0.10, -0.32, 0.12), fR=(-0.10, 0.30, 0.26),
               hR=(V(-0.30, -0.18, 1.00), V(-0.05, 0.6, -0.8), V(1, 0, 0)),
               hL=(V(0.30, 0.12, 0.98), V(0.05, 0.6, -0.8), V(-1, 0, 0)))),
        (10, P(g, hips=(0, -0.05, -0.02), spine=lean, fL=(0.10, -0.02, 0.09), fR=(-0.10, -0.05, 0.30),
               hR=(V(-0.30, -0.05, 0.98), V(-0.05, 0.7, -0.7), V(1, 0, 0)),
               hL=(V(0.30, -0.02, 0.98), V(0.05, 0.7, -0.7), V(-1, 0, 0)))),
        (20, P(g, hips=(0, -0.05, -0.07), spine=lean, fL=(0.10, 0.30, 0.26), fR=(-0.10, -0.32, 0.12),
               hR=(V(-0.30, 0.12, 0.98), V(-0.05, 0.6, -0.8), V(1, 0, 0)),
               hL=(V(0.30, -0.18, 1.00), V(0.05, 0.6, -0.8), V(-1, 0, 0)))),
        (30, P(g, hips=(0, -0.05, -0.02), spine=lean, fL=(0.10, -0.05, 0.30), fR=(-0.10, -0.02, 0.09),
               hR=(V(-0.30, -0.02, 0.98), V(-0.05, 0.7, -0.7), V(1, 0, 0)),
               hL=(V(0.30, -0.05, 0.98), V(0.05, 0.7, -0.7), V(-1, 0, 0)))),
        (40, None),  # = frame 0 (loop)
    ])
    C["Anim_Attack_Light_01"] = (30, [
        (0, g),
        (6, P(g, chest=[("Z", -35)], hips=(0, 0.04, -0.07),
              hR=(V(-0.52, 0.02, 1.25), V(-0.45, 0.45, 0.75), V(0, 0, -1)))),
        (11, P(g, chest=[("Z", 10)], hips=(0, -0.04, -0.08),
               hR=(V(-0.10, -0.52, 1.20), V(0.6, -0.8, 0.0), V(0, 0, -1)))),
        (15, P(g, chest=[("Z", 35)], hips=(0, -0.05, -0.08),
               hR=(V(0.30, -0.30, 1.15), V(0.9, 0.3, 0.0), V(0, 0, -1)))),
        (30, g),
    ])
    C["Anim_Attack_Light_02"] = (30, [
        (0, g),
        (6, P(g, chest=[("Z", -20)], spine=[("X", -4)],
              hR=(V(-0.40, -0.08, 1.55), V(-0.30, 0.20, 0.90), V(1, 0, 0)))),
        (12, P(g, chest=[("Z", 15)], spine=[("X", 12)], hips=(0, -0.05, -0.10),
               hR=(V(0.02, -0.50, 1.05), V(0.5, -0.6, -0.6), V(0.6, 0.5, 0)))),
        (17, P(g, chest=[("Z", 28)], spine=[("X", 16)], hips=(0, -0.05, -0.10),
               hR=(V(0.28, -0.25, 0.88), V(0.6, 0.2, -0.75), V(0.6, 0.2, 0.75)))),
        (30, g),
    ])
    up = (V(-0.12, 0.02, 1.85), V(0.0, 0.6, 0.8), V(1, 0, 0))
    down = (V(-0.13, -0.55, 1.05), V(0.0, -0.88, -0.45), V(1, 0, 0))
    C["Anim_Attack_Heavy"] = (54, [
        (0, g),
        (12, P(g, hips=(0, 0.04, -0.02), spine=[("X", -14)], chest=[("Z", 0)], hR=up, hL=mirror_hand(up),
               fL=(0.18, -0.15, 0.09), fR=(-0.18, 0.15, 0.09))),
        (22, P(g, hips=(0, -0.06, -0.24), spine=[("X", 36)], chest=[("Z", 0)], hR=down, hL=mirror_hand(down),
               fL=(0.22, -0.20, 0.09), fR=(-0.20, 0.18, 0.09))),
        (36, P(g, hips=(0, -0.06, -0.22), spine=[("X", 32)], chest=[("Z", 0)], hR=down, hL=mirror_hand(down),
               fL=(0.22, -0.20, 0.09), fR=(-0.20, 0.18, 0.09))),
        (54, g),
    ])
    low = (V(-0.25, -0.35, 0.78), V(0.0, -0.5, -0.85), V(1, 0, 0))
    high = (V(-0.20, -0.28, 1.85), V(0.0, -0.2, 1.0), V(1, 0, 0))
    C["Anim_Special_Launch"] = (48, [
        (0, g),
        (10, P(g, hips=(0, -0.02, -0.26), spine=[("X", 22)], hR=low, hL=mirror_hand(low))),
        (20, P(g, hips=(0, -0.02, 0.35), spine=[("X", -10)], hR=high, hL=mirror_hand(high),
               fL=(0.12, -0.05, 0.42), fR=(-0.12, 0.08, 0.36))),
        (32, P(g, hips=(0, 0.0, 0.42), spine=[("X", -4)], hR=high, hL=mirror_hand(high),
               fL=(0.12, -0.12, 0.62), fR=(-0.12, 0.05, 0.55))),
        (48, g),
    ])
    tuck = dict(fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0))
    a = (V(-0.48, -0.10, 1.40), V(-0.7, -0.4, 0.6), V(0, 0, -1))
    b = (V(0.15, -0.50, 1.10), V(0.8, -0.6, -0.1), V(0, 0, -1))
    C["Anim_Air_Hover_Attack"] = (40, [
        (0, P(g, **tuck, chest=[("Z", -25)], hR=a, hL=mirror_hand(b))),
        (10, P(g, **tuck, chest=[("Z", 25)], hR=b, hL=mirror_hand(a))),
        (20, P(g, **tuck, chest=[("Z", -15)], spine=[("X", 10)], hR=a, hL=mirror_hand(b))),
        (30, P(g, **tuck, chest=[("Z", 20)], spine=[("X", 10)], hR=b, hL=mirror_hand(a))),
        (40, None),
    ])
    blk = P(g, hips=(0, 0.04, -0.12), spine=[("X", 10)], chest=[("Z", 0)], head=[("X", 8)],
            hR=(V(-0.12, -0.36, 1.30), V(0.9, -0.1, 0.42), V(0, -1, 0)),
            hL=(V(0.12, -0.33, 1.16), V(-0.9, -0.1, 0.42), V(0, -1, 0)))
    C["Anim_Block_Hold"] = (30, [(0, blk), (15, P(blk, hips=(0, 0.04, -0.13))), (30, blk)])
    # Airborne / falling without attacking: knees drawn up, weapons held ready,
    # slow drift so hovering never reads as an attack.
    air = P(g, hips=(0, 0, 0.0), spine=[("X", 8)], fL=(0.12, -0.10, 0.46), fR=(-0.12, 0.10, 0.38))
    air2 = P(air, spine=[("X", 4)], fL=(0.12, -0.13, 0.42), fR=(-0.12, 0.13, 0.34))
    C["Anim_Air_Idle"] = (60, [(0, air), (30, air2), (60, None)])
    C["Anim_HitStop_Recoil"] = (16, [
        (0, g),
        (3, P(g, hips=(0, 0.12, -0.07), spine=[("X", -16)], head=[("X", -18)],
              hR=(V(-0.40, -0.10, 1.25), V(-0.3, -0.5, 0.8), V(1, 0, 0)),
              hL=(V(0.40, -0.05, 1.20), V(0.3, -0.5, 0.8), V(-1, 0, 0)))),
        (16, g),
    ])
    limp_R = (V(-0.24, -0.08, 0.80), V(0.0, -0.3, -0.95), V(1, 0, 0))
    C["Anim_Shatter_Death"] = (72, [
        (0, g),
        (10, P(g, hips=(0, 0.16, -0.06), spine=[("X", -22)], head=[("X", -20)])),
        (30, P(g, hips=(0, 0.02, -0.42), spine=[("X", 30)], head=[("X", 10)], grip=0.2,
               hR=limp_R, hL=mirror_hand(limp_R))),
        (50, P(g, hips=(0, -0.15, -0.66), spine=[("X", 60)], head=[("X", 30)], grip=0.0,
               hR=(V(-0.25, -0.40, 0.45), V(0, -0.8, -0.6), V(1, 0, 0)),
               hL=(V(0.25, -0.40, 0.45), V(0, -0.8, -0.6), V(-1, 0, 0)))),
        (72, "hold"),
    ])
    return C


def _clips_pole():
    g = guard_pole()
    C = {}
    C["Anim_Idle"] = (120, [(0, g), (60, P(g, hips=(0, 0.02, -0.075), spine=[("X", 7)])), (120, g)])
    lean = [("X", 16)]
    run_h = (V(-0.25, -0.15, 1.00), V(0.30, -0.45, 0.84), V(1, 0, 0))
    C["Anim_Run"] = (40, [
        (0,  P(g, hips=(0, -0.05, -0.07), spine=lean, hR=run_h, fL=(0.10, -0.32, 0.12), fR=(-0.10, 0.30, 0.26))),
        (10, P(g, hips=(0, -0.05, -0.02), spine=lean, hR=run_h, fL=(0.10, -0.02, 0.09), fR=(-0.10, -0.05, 0.30))),
        (20, P(g, hips=(0, -0.05, -0.07), spine=lean, hR=run_h, fL=(0.10, 0.30, 0.26), fR=(-0.10, -0.32, 0.12))),
        (30, P(g, hips=(0, -0.05, -0.02), spine=lean, hR=run_h, fL=(0.10, -0.05, 0.30), fR=(-0.10, -0.02, 0.09))),
        (40, None),
    ])
    C["Anim_Attack_Light_01"] = (32, [
        (0, g),
        (7, P(g, chest=[("Z", -40)], hR=(V(-0.42, 0.05, 1.15), V(-0.7, 0.6, 0.35), V(0, 0, -1)))),
        (12, P(g, chest=[("Z", 5)], hips=(0, -0.05, -0.08),
               hR=(V(-0.08, -0.48, 1.15), V(0.7, -0.7, 0.1), V(0, 0, -1)))),
        (17, P(g, chest=[("Z", 38)], hips=(0, -0.05, -0.08),
               hR=(V(0.22, -0.25, 1.10), V(0.9, 0.35, 0.1), V(0, 0, -1)))),
        (32, g),
    ])
    C["Anim_Attack_Light_02"] = (30, [
        (0, g),
        (6, P(g, chest=[("Z", -25)], hips=(0, 0.06, -0.06), hR=(V(-0.20, 0.05, 1.12), V(0.0, -1.0, 0.1), V(1, 0, 0)))),
        (12, P(g, chest=[("Z", -5)], hips=(0, -0.14, -0.10), spine=[("X", 12)], fL=(0.16, -0.38, 0.09),
               hR=(V(-0.08, -0.62, 1.22), V(0.05, -1.0, 0.05), V(1, 0, 0)))),
        (18, P(g, chest=[("Z", -5)], hips=(0, -0.12, -0.10), spine=[("X", 10)], fL=(0.16, -0.38, 0.09),
               hR=(V(-0.10, -0.55, 1.20), V(0.05, -1.0, 0.1), V(1, 0, 0)))),
        (30, g),
    ])
    C["Anim_Attack_Heavy"] = (56, [
        (0, g),
        (14, P(g, hips=(0, 0.04, -0.02), spine=[("X", -14)], chest=[("Z", -5)],
               hR=(V(-0.10, 0.0, 1.80), V(0, 0.5, 0.86), V(1, 0, 0)))),
        (24, P(g, hips=(0, -0.06, -0.24), spine=[("X", 36)], chest=[("Z", -5)],
               fL=(0.22, -0.22, 0.09), fR=(-0.20, 0.18, 0.09),
               hR=(V(-0.10, -0.55, 1.05), V(0, -0.9, -0.42), V(1, 0, 0)))),
        (38, P(g, hips=(0, -0.06, -0.22), spine=[("X", 32)], chest=[("Z", -5)],
               fL=(0.22, -0.22, 0.09), fR=(-0.20, 0.18, 0.09),
               hR=(V(-0.10, -0.53, 1.05), V(0, -0.9, -0.42), V(1, 0, 0)))),
        (56, g),
    ])
    C["Anim_Special_Launch"] = (48, [
        (0, g),
        (10, P(g, hips=(0, -0.02, -0.26), spine=[("X", 22)], hR=(V(-0.20, -0.35, 0.80), V(0, -0.6, -0.8), V(1, 0, 0)))),
        (20, P(g, hips=(0, -0.02, 0.35), spine=[("X", -10)], fL=(0.12, -0.05, 0.42), fR=(-0.12, 0.08, 0.36),
               hR=(V(-0.15, -0.25, 1.70), V(0, -0.3, 0.95), V(1, 0, 0)))),
        (32, P(g, hips=(0, 0.0, 0.42), spine=[("X", -4)], fL=(0.12, -0.12, 0.62), fR=(-0.12, 0.05, 0.55),
               hR=(V(-0.15, -0.22, 1.72), V(0, -0.2, 0.98), V(1, 0, 0)))),
        (48, g),
    ])
    tuck = dict(fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0))
    C["Anim_Air_Hover_Attack"] = (40, [
        (0, P(g, **tuck, chest=[("Z", -35)], hR=(V(-0.38, -0.10, 1.25), V(-0.8, -0.5, 0.3), V(0, 0, -1)))),
        (12, P(g, **tuck, chest=[("Z", 30)], hR=(V(0.22, -0.25, 1.20), V(0.8, -0.5, 0.3), V(0, 0, -1)))),
        (20, P(g, **tuck, chest=[("Z", 30)], spine=[("X", 10)], hR=(V(0.22, -0.25, 1.20), V(0.8, -0.5, 0.3), V(0, 0, -1)))),
        (32, P(g, **tuck, chest=[("Z", -35)], spine=[("X", 10)], hR=(V(-0.38, -0.10, 1.25), V(-0.8, -0.5, 0.3), V(0, 0, -1)))),
        (40, None),
    ])
    blk = P(g, hips=(0, 0.04, -0.12), spine=[("X", 10)], chest=[("Z", 0)], head=[("X", 8)],
            hR=(V(-0.22, -0.36, 1.25), V(-1.0, 0.0, 0.15), V(0, -1, 0)))
    C["Anim_Block_Hold"] = (30, [(0, blk), (15, P(blk, hips=(0, 0.04, -0.13))), (30, blk)])
    # Airborne / falling without attacking: knees drawn up, weapons held ready,
    # slow drift so hovering never reads as an attack.
    air = P(g, hips=(0, 0, 0.0), spine=[("X", 8)], fL=(0.12, -0.10, 0.46), fR=(-0.12, 0.10, 0.38))
    air2 = P(air, spine=[("X", 4)], fL=(0.12, -0.13, 0.42), fR=(-0.12, 0.13, 0.34))
    C["Anim_Air_Idle"] = (60, [(0, air), (30, air2), (60, None)])
    C["Anim_HitStop_Recoil"] = (16, [
        (0, g),
        (3, P(g, hips=(0, 0.12, -0.07), spine=[("X", -16)], head=[("X", -18)],
              hR=(V(-0.25, -0.15, 1.20), V(0.05, -0.55, 0.83), V(1, 0, 0)))),
        (16, g),
    ])
    C["Anim_Shatter_Death"] = (72, [
        (0, g),
        (10, P(g, hips=(0, 0.16, -0.06), spine=[("X", -22)], head=[("X", -20)])),
        (30, P(g, hips=(0, 0.02, -0.42), spine=[("X", 30)], head=[("X", 10)], grip=0.4,
               hR=(V(-0.22, -0.20, 0.80), V(0.1, -0.5, -0.85), V(1, 0, 0)))),
        (50, P(g, hips=(0, -0.15, -0.66), spine=[("X", 60)], head=[("X", 30)], grip=0.0,
               hR=(V(-0.20, -0.42, 0.45), V(0.2, -0.7, -0.7), V(1, 0, 0)))),
        (72, "hold"),
    ])
    return C


def pole_left_hand(hR):
    p, d, n = hR
    d = Vector(d).normalized()
    return (Vector(p) - d * POLE_GRIP_SPACING, d, -Vector(n))


# ── Control rig ──────────────────────────────────────────────────────────────
CTRL = ["IK_Hand_L", "IK_Hand_R", "IK_Foot_L", "IK_Foot_R",
        "Pole_Arm_L", "Pole_Arm_R", "Pole_Leg_L", "Pole_Leg_R"]


def _bone_parent_matrix(arm, bone_name):
    b = arm.data.bones[bone_name]
    return arm.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))


def build_control_rig(arm):
    col = collection("XQ_AnimCtrl", clear=True)
    ctrls = {}
    for name in CTRL:
        e = bpy.data.objects.new(name, None)
        e.empty_display_type = "SPHERE" if name.startswith("Pole") else "ARROWS"
        e.empty_display_size = 0.05
        e.rotation_mode = "QUATERNION"
        link(e, col)
        # NOTE: deliberately NOT parented to the Chest bone — that creates an
        # armature<->empty dependency cycle and the bake reads stale targets.
        # Chest-relative placement is computed in apply_pose() instead.
        ctrls[name] = e
    for s, sx in (("L", 1), ("R", -1)):
        ctrls[f"Pole_Arm_{s}"].location = POLE_ARM_REST[s]
        ctrls[f"Pole_Leg_{s}"].location = (sx * 0.12, -0.70, 0.55)
        ctrls[f"IK_Foot_{s}"].location = REST_FEET[s]

    for s in ("L", "R"):
        pb = arm.pose.bones[f"LowerArm_{s}"]
        for c in list(pb.constraints):
            pb.constraints.remove(c)
        ik = pb.constraints.new("IK")
        ik.target = ctrls[f"IK_Hand_{s}"]
        ik.pole_target = ctrls[f"Pole_Arm_{s}"]
        ik.pole_angle = math.radians(-90 if s == "L" else -90)
        ik.chain_count = 2
        hb = arm.pose.bones[f"Hand_{s}"]
        for c in list(hb.constraints):
            hb.constraints.remove(c)
        cr = hb.constraints.new("COPY_ROTATION")
        cr.target = ctrls[f"IK_Hand_{s}"]

        cb = arm.pose.bones[f"Calf_{s}"]
        for c in list(cb.constraints):
            cb.constraints.remove(c)
        ik = cb.constraints.new("IK")
        ik.target = ctrls[f"IK_Foot_{s}"]
        ik.pole_target = ctrls[f"Pole_Leg_{s}"]
        ik.pole_angle = math.radians(-90)
        ik.chain_count = 2
        fb = arm.pose.bones[f"Foot_{s}"]
        for c in list(fb.constraints):
            fb.constraints.remove(c)
        cr = fb.constraints.new("COPY_ROTATION")
        cr.target = ctrls[f"IK_Foot_{s}"]
    return ctrls


def _rest_rot(arm, bone):
    return arm.data.bones[bone].matrix_local.to_quaternion()


def _hand_target_rot(arm, side, d, n):
    d = Vector(d).normalized()
    n = Vector(n)
    n = (n - d * n.dot(d))
    if n.length < 1e-4:
        n = Vector((0, 0, -1)) - d * d.z
    n.normalize()
    B = Matrix((d, n, d.cross(n))).transposed()
    d0, n0 = Vector((0, -1, 0)), Vector((0, 0, -1))
    B0 = Matrix((d0, n0, d0.cross(n0))).transposed()
    R = B @ B0.inverted() @ _rest_rot(arm, f"Hand_{side}").to_matrix()
    return R.to_quaternion()


def _local_rot(arm, bone, steps, mirror=False):
    if mirror:
        steps = [(ax, deg if ax == "X" else -deg) for ax, deg in steps]
    q = quat_from_axes(steps)
    r = _rest_rot(arm, bone)
    return r.inverted() @ q @ r


GRIP_CURL = {"Thumb": [("Z", 30), ("X", 25)], "Index": [("Y", 75)], "Middle": [("Y", 80)],
             "Ring": [("Y", 80)], "Pinky": [("Y", 80)]}


def apply_pose(arm, ctrls, pose, family):
    pb = arm.pose.bones
    for b in pb:
        b.rotation_quaternion = Quaternion()
        b.location = (0, 0, 0)
    hips = Vector(pose.get("hips", (0, 0, 0)))
    pb["Hips"].location = _rest_rot(arm, "Hips").inverted() @ hips
    spine = pose.get("spine", [])
    half = [(ax, deg * 0.5) for ax, deg in spine]
    pb["Spine_01"].rotation_quaternion = _local_rot(arm, "Spine_01", half)
    pb["Spine_02"].rotation_quaternion = _local_rot(arm, "Spine_02", half)
    pb["Chest"].rotation_quaternion = _local_rot(arm, "Chest", pose.get("chest", []))
    head = pose.get("head", [])
    pb["Neck"].rotation_quaternion = _local_rot(arm, "Neck", [(a, d * 0.4) for a, d in head])
    pb["Head"].rotation_quaternion = _local_rot(arm, "Head", [(a, d * 0.6) for a, d in head])

    # Hand targets are authored chest-relative: carry them with the posed chest.
    bpy.context.view_layer.update()
    D = arm.pose.bones["Chest"].matrix @ arm.data.bones["Chest"].matrix_local.inverted()
    Dq = D.to_quaternion()
    hR = pose["hR"]
    hL = pole_left_hand(hR) if family == "polearm" else pose["hL"]
    for side, h in (("R", hR), ("L", hL)):
        p, d, n = h
        e = ctrls[f"IK_Hand_{side}"]
        e.location = D @ Vector(p)
        e.rotation_quaternion = Dq @ _hand_target_rot(arm, side, d, n)
        ctrls[f"Pole_Arm_{side}"].location = D @ Vector(POLE_ARM_REST[side])
    for side in ("L", "R"):
        e = ctrls[f"IK_Foot_{side}"]
        e.location = Vector(pose.get(f"f{side}", REST_FEET[side]))
        e.rotation_quaternion = _rest_rot(arm, f"Foot_{side}")
    g = pose.get("grip", 1.0)
    for side in ("L", "R"):
        for finger, steps in GRIP_CURL.items():
            n = 3 if finger != "Pinky" else 2
            for i in range(1, n + 1):
                bn = f"{finger}_0{i}_{side}"
                scaled = [(ax, deg * g * (1.0 if i == 1 or finger != "Thumb" else 0.6)) for ax, deg in steps]
                pb[bn].rotation_quaternion = _local_rot(arm, bn, scaled, mirror=(side == "R"))


def _key_all(arm, ctrls, frame):
    for b in arm.pose.bones:
        b.keyframe_insert("rotation_quaternion", frame=frame)
        b.keyframe_insert("location", frame=frame)
    for e in ctrls.values():
        e.keyframe_insert("location", frame=frame)
        e.keyframe_insert("rotation_quaternion", frame=frame)


def _clear_anim(objs):
    for o in objs:
        if o.animation_data:
            o.animation_data.action = None


def _select_pose_bones(arm, state=True):
    for b in arm.data.bones:
        try:
            b.select = state
        except AttributeError:
            pass
    for pb in arm.pose.bones:
        if hasattr(pb, "select"):
            try:
                pb.select = state
            except Exception:
                pass


def bake_clip(arm, ctrls, family, name, length, keys):
    scn = bpy.context.scene
    _clear_anim([arm, *ctrls.values()])
    first = None
    last_pose = None
    for frame, pose in keys:
        if pose is None:
            pose = first
        elif pose == "hold":
            pose = last_pose
        if first is None:
            first = pose
        last_pose = pose
        apply_pose(arm, ctrls, pose, family)
        bpy.context.view_layer.update()
        _key_all(arm, ctrls, frame)

    scn.frame_start, scn.frame_end = 0, length
    deselect_all()
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    _select_pose_bones(arm, True)
    bpy.ops.nla.bake(frame_start=0, frame_end=length, step=1, only_selected=False,
                     visual_keying=True, clear_constraints=False, clear_parents=False,
                     use_current_action=False, bake_types={"POSE"})
    bpy.ops.object.mode_set(mode="OBJECT")
    act = arm.animation_data.action
    full = f"{family}|{name}"
    old = bpy.data.actions.get(full)
    if old is not None and old != act:
        bpy.data.actions.remove(old)
    act.name = full
    act.use_fake_user = True
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, length
    act.use_cyclic = name in LOOPING
    return act


def set_constraints_enabled(arm, enabled: bool):
    for pb in arm.pose.bones:
        for c in pb.constraints:
            c.enabled = enabled


def build_all():
    arm = bpy.data.objects[ARMATURE_NAME]
    ctrls = build_control_rig(arm)
    # Drop previous authoring actions
    for a in list(bpy.data.actions):
        if not a.use_fake_user:
            bpy.data.actions.remove(a)
    made = []
    set_constraints_enabled(arm, True)
    for family, clips in (("dual", _clips_dual()), ("polearm", _clips_pole())):
        for name in CLIP_NAMES:
            length, keys = clips[name]
            made.append(bake_clip(arm, ctrls, family, name, length, keys).name)
    _clear_anim([arm, *ctrls.values()])
    for a in list(bpy.data.actions):
        if not a.use_fake_user:
            bpy.data.actions.remove(a)
    set_constraints_enabled(arm, False)
    for pb in arm.pose.bones:
        pb.rotation_quaternion = Quaternion()
        pb.location = (0, 0, 0)
    print("baked clips:", len(made))
    return made


def preview(family: str, name: str, frame: int):
    """Pose the armature at a frame of a baked clip (for screenshots)."""
    arm = bpy.data.objects[ARMATURE_NAME]
    set_constraints_enabled(arm, False)
    if arm.animation_data is None:
        arm.animation_data_create()
    arm.animation_data.action = bpy.data.actions[f"{family}|{name}"]
    _assign_slot(arm)
    bpy.context.scene.frame_set(frame)


def _assign_slot(obj):
    ad = obj.animation_data
    act = ad.action
    if act is not None and hasattr(ad, "action_slot") and getattr(act, "slots", None):
        if ad.action_slot is None and len(act.slots):
            ad.action_slot = act.slots[0]
