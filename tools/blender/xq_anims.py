"""
Animation library (Combat Physics Spec §3.1).

Clips are authored with an IK control rig (hand / foot targets + poles) and then
baked to plain FK pose keys on the shared 54-bone armature, so the exported clips
contain bone transforms only.

Three weapon families, every one two-handed (CLAUDE.md 18):
    blade   — short weapon, left hand stacked under the right (Soldier, Advisor,
              Elephant, Horse, Queen)
    polearm — long shaft, left hand down the shaft (General, Chariot)
    cannon  — mortar held still, left hand under the barrel (Cannon)

Key-pose vocabulary (all positions in ARMATURE space, chest-relative at rest,
character faces -Y, LEFT = +X):
    hips   (dx, dy, dz) offset from rest   spine / chest / head  [(axis, deg), ...]
    hR     (wrist_pos, blade_dir, palm_normal); the left hand follows (left_hand)
    fR/fL  ankle position                   grip  0 = open hand, 1 = fist
"""

from __future__ import annotations

import math

import bpy
from mathutils import Matrix, Quaternion, Vector

from xq_common import FPS, collection, deselect_all, link, quat_from_axes
from xq_rig import ARMATURE_NAME

# Revision 7 (CLAUDE.md 18): every piece holds ONE weapon with BOTH hands.
#   blade   — short two-handed grip, left hand stacked under the right
#             (Soldier, Advisor, Elephant, Horse, Queen)
#   polearm — long shaft, left hand 0.38 m down the shaft (General, Chariot)
#   cannon  — mortar held still, left hand braced under the barrel (Cannon)
FAMILIES = ("blade", "polearm", "cannon")
COMMON_CLIPS = ["Anim_Idle", "Anim_Run", "Anim_Block_Hold", "Anim_HitStop_Recoil", "Anim_Shatter_Death",
                "Anim_Air_Idle"]
FAMILY_CLIPS = {
    "blade": COMMON_CLIPS + ["Anim_Attack_Swing", "Anim_Air_Swing"],
    "polearm": COMMON_CLIPS + ["Anim_Attack_Swing", "Anim_Air_Swing"],
    "cannon": COMMON_CLIPS + ["Anim_Cannon_Fire"],
}
CLIP_NAMES = sorted({c for v in FAMILY_CLIPS.values() for c in v})
LOOPING = {"Anim_Idle", "Anim_Run", "Anim_Block_Hold", "Anim_Air_Idle"}
# Left wrist along the weapon axis from the right wrist (negative = toward the pommel).
LEFT_GRIP = {"blade": -0.10, "polearm": -0.38, "cannon": 0.24}
POLE_GRIP_SPACING = 0.38

REST_FEET = {"L": (0.10, 0.02, 0.09), "R": (-0.10, 0.02, 0.09)}
POLE_ARM_REST = {"L": (0.55, 0.45, 0.95), "R": (-0.55, 0.45, 0.95)}


# ── Pose vocabulary helpers ──────────────────────────────────────────────────
def V(*a):
    return Vector(a)


def mirror_hand(h):
    """Mirror a right-hand spec to the left (x → -x)."""
    p, d, n = h
    return (V(-p[0], p[1], p[2]), V(-d[0], d[1], d[2]), V(-n[0], n[1], n[2]))


def guard_blade():
    hR = (V(-0.10, -0.34, 1.12), V(0.15, -0.60, 0.79), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 5)], chest=[("Z", -10)], head=[("Z", 8)],
                hR=hR, fL=(0.16, -0.12, 0.09), fR=(-0.14, 0.14, 0.09), grip=1.0)


def guard_pole():
    hR = (V(-0.20, -0.36, 1.26), V(0.05, -0.75, 0.66), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 5)], chest=[("Z", -12)], head=[("Z", 10)],
                hR=hR, fL=(0.16, -0.12, 0.09), fR=(-0.14, 0.14, 0.09), grip=1.0)


def guard_cannon():
    hR = (V(-0.14, -0.30, 1.04), V(0.0, -0.95, 0.30), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 4)], chest=[("Z", -6)], head=[("Z", 4)],
                hR=hR, fL=(0.16, -0.14, 0.09), fR=(-0.15, 0.16, 0.09), grip=1.0)


GUARD = {"blade": guard_blade, "polearm": guard_pole, "cannon": guard_cannon}


def P(base, **over):
    out = dict(base)
    out.update(over)
    return out


def swing_pose(g, theta, lift=0.0, lunge=0.0, step=0.0, radius=0.42, height=1.12, air=False):
    """One key of the two-handed forward sweep (CLAUDE.md 18.2).

    theta: blade heading in degrees, 0 = straight ahead, negative = the fighter's
    right, positive = left. The hands ride a smaller arc in front of the chest
    and the chest turns with the blade, so the whole sweep stays in front of the
    fighter instead of wrapping around it."""
    t = math.radians(theta)
    d = V(math.sin(t), -math.cos(t), lift)
    th = math.radians(theta * 0.55)
    p = V(math.sin(th) * radius, -0.02 - math.cos(th) * radius, height + lift * 0.25)
    pose = P(g, hR=(p, d, V(0, 0, -1)), chest=[("Z", max(-42.0, min(42.0, theta * 0.48)))],
             spine=[("X", 6 + 10 * lunge)], head=[("Z", -theta * 0.25)],
             hips=(0, 0.04 - 0.14 * lunge, -0.07 - 0.05 * lunge))
    if air:
        pose.update(fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0))
    else:
        pose.update(fL=(0.17, -0.12 - 0.28 * step, 0.09), fR=(-0.14, 0.16 + 0.04 * step, 0.09))
    return pose


def _swing_keys(g, air=False):
    """Wind-up on the right, a flat sweep across the front, finish on the left."""
    S = lambda th, **k: swing_pose(g, th, air=air, **k)
    # theta is the arm/blade heading before the chest turn; with the chest the
    # blade sweeps roughly -85..+80 degrees: a wide arc that stays in front.
    if air:
        return (32, [(0, P(g, fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0))),
                     (5, S(-68, lift=0.20)), (8, S(-38, lift=0.02)), (10, S(-8, lift=-0.08)), (12, S(22, lift=-0.10)),
                     (14, S(48, lift=-0.12)), (16, S(62, lift=-0.12)), (22, S(62, lift=-0.05)),
                     (32, P(g, fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0)))])
    return (36, [(0, g),
                 (7, S(-70, lift=0.60, lunge=-0.3)),
                 (10, S(-46, lift=0.42, lunge=0.2, step=0.3)),
                 (12, S(-22, lift=0.33, lunge=0.6, step=0.7)),
                 (14, S(0, lift=0.30, lunge=1.0, step=1.0)),
                 (16, S(22, lift=0.29, lunge=1.0, step=1.0)),
                 (18, S(44, lift=0.27, lunge=0.9, step=1.0)),
                 (20, S(60, lift=0.25, lunge=0.8, step=1.0)),
                 (26, S(62, lift=0.28, lunge=0.6, step=1.0)),
                 (36, g)])


def _cannon_fire_keys(g):
    """Bring the mortar up, hold it still, fire on frame 10 with a recoil kick, settle."""
    aim = P(g, hR=(V(-0.10, -0.44, 1.30), V(0.0, -1.0, 0.04), V(1, 0, 0)), chest=[("Z", -4)],
            spine=[("X", 3)], head=[("X", 4)], hips=(0, 0.03, -0.08), fL=(0.17, -0.20, 0.09), fR=(-0.15, 0.18, 0.09))
    kick = P(aim, hR=(V(-0.10, -0.32, 1.37), V(0.0, -0.93, 0.36), V(1, 0, 0)), spine=[("X", -7)],
             hips=(0, 0.08, -0.08), head=[("X", -6)])
    return (40, [(0, g), (6, aim), (10, aim), (13, kick), (22, aim), (28, aim), (40, g)])


def _clips(family):
    g = GUARD[family]()
    C = {}
    C["Anim_Idle"] = (120, [(0, g), (60, P(g, hips=(0, 0.02, -0.075), spine=[("X", 7)])), (120, g)])
    lean = [("X", 16)]
    run_h = (V(-0.25, -0.15, 1.00), V(0.30, -0.45, 0.84), V(1, 0, 0)) if family != "cannon" else \
        (V(-0.16, -0.26, 1.00), V(0.0, -0.95, 0.28), V(1, 0, 0))
    C["Anim_Run"] = (40, [
        (0,  P(g, hips=(0, -0.05, -0.07), spine=lean, hR=run_h, fL=(0.10, -0.32, 0.12), fR=(-0.10, 0.30, 0.26))),
        (10, P(g, hips=(0, -0.05, -0.02), spine=lean, hR=run_h, fL=(0.10, -0.02, 0.09), fR=(-0.10, -0.05, 0.30))),
        (20, P(g, hips=(0, -0.05, -0.07), spine=lean, hR=run_h, fL=(0.10, 0.30, 0.26), fR=(-0.10, -0.32, 0.12))),
        (30, P(g, hips=(0, -0.05, -0.02), spine=lean, hR=run_h, fL=(0.10, -0.05, 0.30), fR=(-0.10, -0.02, 0.09))),
        (40, None),
    ])
    blk = P(g, hips=(0, 0.04, -0.12), spine=[("X", 10)], chest=[("Z", 0)], head=[("X", 8)],
            hR=(V(-0.22, -0.36, 1.25), V(-1.0, 0.0, 0.15), V(0, -1, 0)))
    C["Anim_Block_Hold"] = (30, [(0, blk), (15, P(blk, hips=(0, 0.04, -0.13))), (30, blk)])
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
    if family == "cannon":
        C["Anim_Cannon_Fire"] = _cannon_fire_keys(g)
    else:
        C["Anim_Attack_Swing"] = _swing_keys(g)
        C["Anim_Air_Swing"] = _swing_keys(g, air=True)
    return C


def left_hand(hR, family):
    """Second hand on the same weapon: along the weapon axis from the right wrist."""
    p, d, n = hR
    d = Vector(d).normalized()
    return (Vector(p) + d * LEFT_GRIP[family], d, -Vector(n))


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
    hL = left_hand(hR, family)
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
    for family in FAMILIES:
        clips = _clips(family)
        for name in FAMILY_CLIPS[family]:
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
