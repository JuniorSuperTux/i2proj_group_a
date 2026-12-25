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

import xq_motion
import xq_smooth
from xq_common import FPS, collection, deselect_all, link, quat_from_axes
from xq_rig import ARMATURE_NAME

# Revision 8 (CLAUDE.md 19): five weapon families.
#   blade    — two-handed blade / club, left hand stacked under the right
#              (Pawn sword, Advisor kanabo, Queen broadsword); the Pawn's special
#              swings two swords with independent hands
#   polearm  — long shaft, left hand down the shaft (Chariot Guan Dao, Horse spear)
#   chains   — two burning chains, one per hand, hands move independently (General)
#   bow      — longbow in the left hand, right hand draws the string (Elephant, 20.3)
#   cannon   — mortar held still, left hand braced under the barrel (Cannon)
#   sword    — one-handed sabre, free left hand (Soldier, CLAUDE.md 22)
FAMILIES = ("blade", "polearm", "chains", "bow", "cannon", "sword", "csword")
COMMON_CLIPS = ["Anim_Idle", "Anim_Walk", "Anim_Run", "Anim_Jump", "Anim_Fall", "Anim_Dash", "Anim_Climb",
                "Anim_Climb_Top", "Anim_Climb_Enter", "Anim_Climb_Exit", "Anim_Block_Hold", "Anim_HitStop_Recoil",
                "Anim_Shatter_Death", "Anim_Air_Idle", "Anim_Ult_Cast"]
COMBO = ["Anim_Combo_1", "Anim_Combo_2", "Anim_Combo_3", "Anim_Combo_4"]
FAMILY_CLIPS = {
    "blade": COMMON_CLIPS + COMBO + ["Anim_Air_Swing", "Anim_Special_Dual", "Anim_Special_Upswing", "Anim_Heli_Spin"],
    "polearm": COMMON_CLIPS + COMBO + ["Anim_Air_Swing", "Anim_Special_Plant", "Anim_Special_Plunge",
                                       "Anim_Special_Flurry", "Anim_Special_Slam"],
    "chains": COMMON_CLIPS + COMBO[:3] + ["Anim_Air_Swing", "Anim_Chain_Whirl"],
    "bow": COMMON_CLIPS + ["Anim_Aim_Enter", "Anim_Aim_Hold", "Anim_Aim_Walk", "Anim_Bow_Shoot",
                           "Anim_Bow_Combo_1", "Anim_Bow_Combo_2", "Anim_Bow_Combo_3"],
    "cannon": COMMON_CLIPS + ["Anim_Cannon_Fire", "Anim_Nuke_Load"],
    "sword": COMMON_CLIPS + COMBO[:3] + ["Anim_Air_Swing", "Anim_Special_Spiral", "Anim_Throw"],
    "csword": COMMON_CLIPS + COMBO[:3] + ["Anim_Air_Swing", "Anim_Special_Spin"],
}
CLIP_NAMES = sorted({c for v in FAMILY_CLIPS.values() for c in v})
LOOPING = {"Anim_Idle", "Anim_Walk", "Anim_Run", "Anim_Fall", "Anim_Climb", "Anim_Climb_Top", "Anim_Block_Hold", "Anim_Air_Idle", "Anim_Heli_Spin",
           "Anim_Special_Plunge", "Anim_Chain_Whirl", "Anim_Aim_Hold", "Anim_Aim_Walk"}
# Left wrist along the weapon axis from the right wrist (negative = toward the pommel).
# "chains" has no shared weapon: both hands are authored explicitly.
LEFT_GRIP = {"blade": -0.10, "polearm": -0.38, "bow": None, "cannon": 0.24, "chains": None, "sword": None, "csword": None}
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
    # Hands well in front of the chest: the left hand rides the shaft 0.38 m back
    # and must stay outside the torso (it used to sink into it: the "one arm" bug).
    hR = (V(-0.16, -0.56, 1.20), V(0.22, -0.80, 0.56), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 5)], chest=[("Z", -12)], head=[("Z", 10)],
                hR=hR, fL=(0.16, -0.12, 0.09), fR=(-0.14, 0.14, 0.09), grip=1.0)


def guard_chains():
    hR = (V(-0.34, -0.16, 0.98), V(-0.25, -0.35, -0.90), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 6)], chest=[("Z", 0)], head=[("Z", 0)],
                hR=hR, hL=mirror_hand(hR), fL=(0.17, -0.12, 0.09), fR=(-0.15, 0.14, 0.09), grip=1.0)


def guard_bow():
    # Bow carried cleanly outside the left shoulder/cape so its full curved length
    # and bowstring read unmistakably from the default third-person camera.
    hL = (V(0.48, -0.26, 1.16), V(0.28, -0.32, 0.90).normalized(), V(0.35, -0.88, -0.32).normalized())
    hR = (V(-0.27, -0.10, 1.00), V(0.0, -0.45, -0.89), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 4)], chest=[("Z", -8)], head=[("Z", 8)],
                hR=hR, hL=hL, fL=(0.16, -0.14, 0.09), fR=(-0.15, 0.16, 0.09), grip=1.0)


def guard_cannon():
    hR = (V(-0.14, -0.30, 1.04), V(0.0, -0.95, 0.30), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.06), spine=[("X", 4)], chest=[("Z", -6)], head=[("Z", 4)],
                hR=hR, fL=(0.16, -0.14, 0.09), fR=(-0.15, 0.16, 0.09), grip=1.0)


GUARD = {"blade": guard_blade, "polearm": guard_pole, "chains": guard_chains, "bow": guard_bow,
         "cannon": guard_cannon, "sword": xq_motion.guard_sword, "csword": xq_motion.guard_csword}


def P(base, **over):
    out = dict(base)
    out.update(over)
    return out


def _hand(theta, lift=0.0, radius=0.42, height=1.12, back=False, side="R", wrist_lag=0.0, roll_tilt=0.0):
    """Hand spec on an organic front sweep arc (theta 0 = ahead, - = right, + = left)."""
    t = math.radians(theta + wrist_lag)
    d = V(math.sin(t), -math.cos(t), lift).normalized()
    th = math.radians(theta * 0.56)
    fwd_proj = 0.07 * max(0.0, math.cos(th))
    p = V(math.sin(th) * radius, -0.02 - math.cos(th) * radius - fwd_proj, height + lift * 0.28)
    base_n = V(0, 0, 1) if back else V(0, 0, -1)
    if abs(roll_tilt) > 1e-4:
        side_v = V(math.cos(t), math.sin(t), 0.0)
        n = (base_n * math.cos(roll_tilt) + side_v * math.sin(roll_tilt)).normalized()
    else:
        n = base_n
    h = (p, d, n)
    return mirror_hand(h) if side == "L" else h


def swing_pose(g, theta, lift=0.0, lunge=0.0, step=0.0, radius=0.42, height=1.12, air=False, back=False,
               *, hips_theta=None, wrist_lag=0.0, bank=0.0, roll_tilt=0.0):
    """One key of an organic two-handed sweep: pelvis leads chest torque, torso banks into
    the swing arc, and hands punch outward through the strike apex."""
    h_th = theta if hips_theta is None else hips_theta
    hips_z = max(-36.0, min(36.0, h_th * 0.30))
    chest_z = max(-48.0, min(48.0, theta * 0.44))
    pose = P(g,
             hR=_hand(theta, lift, radius, height, back, wrist_lag=wrist_lag, roll_tilt=roll_tilt),
             hipsrot=[("Z", hips_z), ("Y", bank * 0.35)],
             chest=[("Z", chest_z), ("Y", bank)],
             spine=[("X", 7 + 13 * lunge + 5 * max(0.0, -lift))],
             head=[("Z", -(hips_z + chest_z) * 0.45), ("X", -5 * lunge)],
             hips=(0.03 * max(-1.0, min(1.0, theta / 90.0)), 0.04 - 0.18 * lunge, -0.07 - 0.07 * max(0.0, lunge)))
    return _legs(pose, air, step)


def _legs(pose, air, step=0.0):
    if air:
        pose.update(fL=(0.12, -0.15, 0.50), fR=(-0.12, 0.10, 0.40), hips=(0, 0, 0.0))
    else:
        pose.update(fL=(0.17, -0.12 - 0.32 * step, 0.09), fR=(-0.14, 0.16 + 0.06 * step, 0.09))
    return pose


def _sweep(g, th0, th1, lift0, lift1, wind_lift, length=36, t_wind=7, t0=10, t1=20, back=False, air=False,
           lunge=1.0, radius=0.42, height=1.12, keys=8, arc_dip=-0.20):
    """Organic two-handed whip-snap sweep (polearm / blade): deep coil -> hip-first explosive
    elliptical arc with parabolic dip & wrist snap -> heavy overshoot -> human recovery settle."""
    sgn = 1.0 if th1 >= th0 else -1.0
    slope_tilt = max(-0.48, min(0.48, (lift1 - lift0) * 0.45 * sgn))
    S = lambda th, lf, ln, st, r=radius, **kw: swing_pose(
        g, th, lift=lf, lunge=ln, step=st, radius=r, height=height, air=air, back=back, **kw
    )
    w0 = th0 + (th0 - th1) * 0.16
    out = [(0, g if not air else _legs(dict(g), True)),
           (t_wind, S(w0, wind_lift, -0.35 * lunge, 0.0, radius * 0.80,
                      hips_theta=w0 * 0.90, wrist_lag=-24.0 * sgn, bank=-6.0 * sgn, roll_tilt=slope_tilt * 0.5))]
    seen = {0, t_wind}
    for i in range(keys + 1):
        u = i / keys
        f = round(t0 + (t1 - t0) * u)
        if f in seen:
            continue
        seen.add(f)
        e = xq_motion._whip_ease(u)
        e_hips = xq_motion._whip_ease(min(1.0, u * 1.24))
        bell = math.sin(math.pi * u)
        th = th0 + (th1 - th0) * e
        th_h = th0 + (th1 - th0) * e_hips
        lf = lift0 + (lift1 - lift0) * e + arc_dip * bell
        r_dyn = radius * (0.82 + 0.36 * (bell ** 0.85) + 0.08 * e)
        w_lag = (-24.0 + 40.0 * min(1.0, max(0.0, (u - 0.18) / 0.62))) * sgn
        out.append((f, S(th, lf, lunge * (-0.10 + 1.35 * min(1.0, u * 1.35)), min(1.0, u * 1.5),
                         r_dyn, hips_theta=th_h, wrist_lag=w_lag, bank=(9.0 * bell + 4.0 * e) * sgn,
                         roll_tilt=slope_tilt * (0.7 + 0.5 * bell))))
    ft = min(length - 5, t1 + 5)
    if ft not in seen:
        th_over = th1 + (th1 - th0) * 0.14
        out.append((ft, S(th_over, lift1 - 0.06, lunge * 0.85, 1.0, radius * 0.92,
                          hips_theta=th_over * 0.92, wrist_lag=18.0 * sgn, bank=6.0 * sgn, roll_tilt=slope_tilt * 0.3)))
    rt = min(length - 2, ft + max(2, (length - ft) // 2))
    if rt > ft and rt < length:
        out.append((rt, S(th1 * 0.45, lift1 * 0.45, lunge * 0.3, 0.5, radius * 0.90,
                          hips_theta=th1 * 0.4, wrist_lag=3.0 * sgn, bank=2.0 * sgn)))
    out.append((length, g if not air else _legs(dict(g), True)))
    return (length, out)


def _thrust(g, length=34):
    S = lambda r, lf, ln, st: swing_pose(g, 0.0, lift=lf, lunge=ln, step=st, radius=r)
    return (length, [(0, g), (7, S(0.18, 0.18, -0.4, 0.0)), (11, S(0.32, 0.12, 0.6, 0.6)),
                     (14, S(0.62, 0.10, 1.3, 1.0)), (18, S(0.72, 0.10, 1.4, 1.0)), (26, S(0.55, 0.12, 0.8, 1.0)),
                     (length, g)])


def _melee_combo(g, family):
    C = {}
    C["Anim_Combo_1"] = _sweep(g, -70, 62, 0.42, 0.25, 0.60)                              # forehand R -> L
    C["Anim_Combo_2"] = _sweep(g, 62, -70, 0.40, 0.28, 0.62, back=True)                   # backhand L -> R
    C["Anim_Combo_3"] = _thrust(g) if family == "polearm" else \
        _sweep(g, -55, 55, -0.05, 0.85, 0.0)                                              # thrust / rising cut
    C["Anim_Combo_4"] = _sweep(g, -105, 100, 0.40, 0.30, 0.65, length=46, t_wind=9, t0=13, t1=27,
                               lunge=1.4, keys=8)                                         # wide finisher
    C["Anim_Air_Swing"] = _sweep(g, -68, 62, 0.0, -0.12, 0.2, length=32, t_wind=6, t0=8, t1=16, air=True,
                                 lunge=0.0)
    return C


def _dual_swing(g):
    """Pawn special: second sword drawn, two crossing double swings."""
    def both(th, lift, back=False, step=1.0, lunge=1.0):
        pose = P(g, hR=_hand(th, lift, back=back), hL=_hand(th, lift, back=back, side="L"),
                 chest=[("Z", 0)], spine=[("X", 6 + 10 * lunge)], hips=(0, 0.04 - 0.12 * lunge, -0.08))
        return _legs(pose, False, step)
    k = [(0, g), (6, both(-80, 0.6, step=0.0, lunge=-0.2))]
    for i, f in enumerate(range(12, 21, 2)):                     # cross: right sweeps left, left sweeps right
        k.append((f, both(-80 + 150 * i / 4, 0.35)))
    k.append((26, both(78, 0.62, back=True)))
    for i, f in enumerate(range(32, 41, 2)):                     # uncross
        k.append((f, both(78 - 150 * i / 4, 0.33, back=True)))
    k += [(50, both(-75, 0.35, back=True, lunge=0.5)), (64, g)]
    return (64, k)


def _upswing(g):
    S = lambda th, lf, ln, r=0.42, h=1.12: swing_pose(g, th, lift=lf, lunge=ln, step=0.6, radius=r, height=h)
    return (40, [(0, g), (8, P(S(-40, -0.55, 0.3), hips=(0, 0.0, -0.30), spine=[("X", 24)])),
                 (13, S(-15, 0.0, 0.8)), (16, S(0, 0.7, 0.6)), (19, S(5, 1.4, 0.2, 0.30, 1.35)),
                 (24, S(5, 1.5, 0.0, 0.28, 1.40)), (40, g)])


def _heli(g):
    up = (V(0.0, -0.06, 1.88), V(1.0, 0.0, 0.05), V(0, 0, -1))
    a = P(g, hR=up, spine=[("X", -4)], head=[("X", -10)])
    return (20, [(0, _legs(a, True)), (10, _legs(P(a, spine=[("X", 0)]), True)), (20, None)])


def _plant(g):
    hi = (V(-0.08, -0.30, 1.75), V(0.0, -0.25, 0.97), V(1, 0, 0))
    down = (V(-0.06, -0.55, 1.02), V(0.0, -0.18, -0.98), V(1, 0, 0))
    return (52, [(0, g), (12, P(g, hR=hi, spine=[("X", -8)])),
                 (20, P(g, hR=down, spine=[("X", 26)], hips=(0, -0.06, -0.22), fL=(0.18, -0.38, 0.09))),
                 (40, P(g, hR=down, spine=[("X", 24)], hips=(0, -0.06, -0.22), fL=(0.18, -0.38, 0.09))), (52, g)])


def _flurry(g, stabs=4, every=8):
    """Horse "Dragon Flurry" (22): braced lunge stance, the spear stabs in and out of a
    cone in front, each stab fanned to a slightly different angle."""
    fan = [0, -14, 12, -6, 16, -16, 6, -10]
    keys = [(0, g), (4, swing_pose(g, 0.0, lift=0.12, lunge=0.4, step=1.0, radius=0.20))]
    for i in range(stabs):
        f0 = 4 + i * every
        th = fan[i % len(fan)]
        lf = 0.10 + 0.06 * ((i * 37) % 3 - 1)
        keys.append((f0 + 1, swing_pose(g, th, lift=lf, lunge=0.6, step=1.0, radius=0.18)))
        keys.append((f0 + 4, swing_pose(g, th, lift=lf, lunge=1.4, step=1.0, radius=0.70)))
        keys.append((f0 + 6, swing_pose(g, th, lift=lf, lunge=1.1, step=1.0, radius=0.40)))
    end = 4 + stabs * every + 10
    keys.append((end, g))
    return (end, keys)


def _plunge(g):
    hR = (V(-0.10, -0.56, 1.04), V(0.0, -1.0, 0.02), V(1, 0, 0))
    a = P(g, hR=hR, spine=[("X", 26)], hips=(0, -0.10, -0.20), chest=[("Z", -10)])
    return (20, [(0, P(a, fL=(0.15, -0.45, 0.12), fR=(-0.13, 0.30, 0.30))),
                 (10, P(a, fL=(0.15, 0.10, 0.30), fR=(-0.13, -0.42, 0.12))), (20, None)])


def _chain_keys(g, frames, poses):
    return [(f, _legs(P(g, **p), p.pop("_air", False) if "_air" in p else False)) for f, p in zip(frames, poses)]


def _chains(g):
    wide = lambda z=1.30: dict(hR=(V(-0.66, -0.05, z), V(-0.95, -0.2, 0.2), V(0, 0, -1)),
                               hL=mirror_hand((V(-0.66, -0.05, z), V(-0.95, -0.2, 0.2), V(0, 0, -1))))
    cross = lambda z=1.05: dict(hR=(V(0.30, -0.46, z), V(0.8, -0.6, -0.1), V(0, 0, -1)),
                                hL=mirror_hand((V(0.30, -0.46, z), V(0.8, -0.6, -0.1), V(0, 0, -1))))
    mid = lambda z=1.10: dict(hR=(V(-0.20, -0.55, z), V(-0.2, -1.0, 0.0), V(0, 0, -1)),
                              hL=mirror_hand((V(-0.20, -0.55, z), V(-0.2, -1.0, 0.0), V(0, 0, -1))))
    lean = dict(spine=[("X", 14)], hips=(0, -0.08, -0.10))
    C = {}
    C["Anim_Combo_1"] = (36, [(0, g), (7, _legs(P(g, **wide()), False)), (11, _legs(P(g, **wide(1.2), **lean), False, 0.5)),
                              (15, _legs(P(g, **mid(), **lean), False, 1.0)), (19, _legs(P(g, **cross(), **lean), False, 1.0)),
                              (26, _legs(P(g, **cross(1.0)), False, 1.0)), (36, g)])
    C["Anim_Combo_2"] = (36, [(0, g), (7, _legs(P(g, **cross(1.25)), False)), (11, _legs(P(g, **cross(1.15), **lean), False, 0.5)),
                              (15, _legs(P(g, **mid(), **lean), False, 1.0)), (19, _legs(P(g, **wide(1.15), **lean), False, 1.0)),
                              (26, _legs(P(g, **wide(1.1)), False, 1.0)), (36, g)])
    over = dict(hR=(V(-0.20, 0.08, 1.92), V(-0.1, 0.4, 0.9), V(1, 0, 0)),
                hL=mirror_hand((V(-0.20, 0.08, 1.92), V(-0.1, 0.4, 0.9), V(1, 0, 0))))
    slam = dict(hR=(V(-0.22, -0.58, 0.80), V(0.0, -0.6, -0.8), V(1, 0, 0)),
                hL=mirror_hand((V(-0.22, -0.58, 0.80), V(0.0, -0.6, -0.8), V(1, 0, 0))))
    C["Anim_Combo_3"] = (44, [(0, g), (10, _legs(P(g, **over, spine=[("X", -12)]), False)),
                              (16, _legs(P(g, **mid(1.3), spine=[("X", 10)]), False, 0.7)),
                              (21, _legs(P(g, **slam, spine=[("X", 30)], hips=(0, -0.10, -0.22)), False, 1.0)),
                              (32, _legs(P(g, **slam, spine=[("X", 26)], hips=(0, -0.10, -0.20)), False, 1.0)), (44, g)])
    C["Anim_Air_Swing"] = (32, [(0, _legs(dict(g), True)), (5, _legs(P(g, **wide()), True)),
                                (10, _legs(P(g, **mid()), True)), (14, _legs(P(g, **cross()), True)),
                                (22, _legs(P(g, **cross()), True)), (32, _legs(dict(g), True))])
    whirl = P(g, hR=(V(-0.72, -0.05, 1.32), V(-1.0, 0.0, 0.05), V(0, 0, -1)),
              hL=mirror_hand((V(-0.72, -0.05, 1.32), V(-1.0, 0.0, 0.05), V(0, 0, -1))), spine=[("X", 2)])
    C["Anim_Chain_Whirl"] = (20, [(0, _legs(P(whirl), False)), (10, _legs(P(whirl, hips=(0, 0.02, -0.04)), False)),
                                  (20, None)])
    return C


def _cannon_fire_keys(g):
    """Bring the mortar up, hold it still, fire on frame 10 with a recoil kick, settle."""
    aim = P(g, hR=(V(-0.10, -0.44, 1.30), V(0.0, -1.0, 0.04), V(1, 0, 0)), chest=[("Z", -4)],
            spine=[("X", 3)], head=[("X", 4)], hips=(0, 0.03, -0.08), fL=(0.17, -0.20, 0.09), fR=(-0.15, 0.18, 0.09))
    kick = P(aim, hR=(V(-0.10, -0.32, 1.37), V(0.0, -0.93, 0.36), V(1, 0, 0)), spine=[("X", -7)],
             hips=(0, 0.08, -0.08), head=[("X", -6)])
    return (40, [(0, g), (6, aim), (10, aim), (13, kick), (22, aim), (28, aim), (40, g)])


def _nuke_load_keys(g):
    """Cannon ult (25): tip the mortar muzzle-up, the free hand takes a mini nuke from the
    hip, lifts it over the muzzle and slots it down the barrel, then the mortar comes up
    to aim and holds there (the clip's last frame is held while aiming)."""
    fist = xq_motion.fist_L
    up = (V(-0.10, -0.22, 1.05), V(0.05, -0.30, 0.95).normalized(), V(1, 0, 0))
    aim = P(g, hR=(V(-0.10, -0.44, 1.30), V(0.0, -1.0, 0.04), V(1, 0, 0)), chest=[("Z", -4)],
            spine=[("X", 3)], head=[("X", 4)], hips=(0, 0.03, -0.08))
    tip = P(g, hR=up, chest=[("Z", 8)], spine=[("X", 6)], head=[("X", 14)])
    grab = P(tip, hL=fist((0.24, 0.04, 0.95)), chest=[("Z", 14)])
    carry = P(tip, hL=fist((0.22, -0.30, 1.36)), chest=[("Z", 11)], head=[("X", 4)])   # up in front, clear of the barrel
    lift = P(tip, hL=fist((0.00, -0.36, 1.82)), head=[("X", -6)])
    push = P(tip, hL=fist((-0.04, -0.40, 1.71)), head=[("X", 2)])
    return (44, [(0, g), (5, grab), (8, grab), (13, carry), (18, lift), (21, push), (24, push), (30, tip), (38, aim), (44, aim)])


def _bow(g):
    """Drawn bow (tight over-the-shoulder sideways archery stance):
    - Pelvis & chest opened right (-62 deg total sideways archery stance) so the left
      shoulder points straight at the target and the right shoulder/elbow clear the
      over-the-right-shoulder camera sightline.
    - Bow canted diagonally 38 deg (top limb tilted inward/right) so both limbs, the
      drawn string V, and the full nocked arrow sit clearly visible beside the crosshair.
    - Draw hand anchored beside the right cheek straight behind the bow grip so the
      nocked arrow points dead straight along -Y toward the reticle."""
    chest_yaw_rad = math.radians(-62.0)   # hipsrot(-22) + spine(-14) + chest(-26)
    inv_z = Matrix.Rotation(-chest_yaw_rad, 3, "Z")
    cant = math.radians(38.0)
    bow_d_world = V(-math.sin(cant), -0.04, math.cos(cant)).normalized()
    bow_n_world = V(0.0, -1.0, 0.0)
    bow_d_local = (inv_z @ bow_d_world).normalized()
    bow_n_local = (inv_z @ bow_n_world).normalized()
    draw_d_local = (inv_z @ V(0.0, -1.0, 0.0)).normalized()
    draw_n_local = (inv_z @ V(1.0, 0.0, 0.0)).normalized()
    rel_d_local = (inv_z @ V(-0.35, 0.92, 0.08)).normalized()

    bow_ahL = (V(-0.17, -0.58, 1.44), bow_d_local, bow_n_local)
    draw_ahR = (V(-0.15, -0.06, 1.50), draw_d_local, draw_n_local)
    rel_ahR = (V(-0.28, 0.16, 1.51), rel_d_local, draw_n_local)
    rel_ahL = (V(-0.15, -0.56, 1.47), (inv_z @ V(-math.sin(cant) * 0.9, 0.04, math.cos(cant))).normalized(), bow_n_local)

    aim = P(g, ahL=bow_ahL, ahR=draw_ahR, ik_bend=True,
            hipsrot=[("Z", -22)], spine=[("X", 2), ("Z", -14)], chest=[("Z", -26)],
            head=[("Z", 60), ("X", 2)],
            hips=(0.0, 0.03, -0.07), fL=(0.14, -0.28, 0.09), fR=(-0.18, 0.24, 0.09),
            apole_R=(-0.05, 0.95, 0.20), apole_L=(0.55, -0.22, 1.15))
    # Dedicated raise-nock-draw transition (15 frames = 0.25 s at 60 fps) so switching
    # into aim ALWAYS plays a clear, fluid draw animation whether idle or moving.
    inv_mid = Matrix.Rotation(-math.radians(-33.0), 3, "Z")
    cant_mid = math.radians(20.0)
    lift_d_local = (inv_mid @ V(-math.sin(cant_mid), -0.14, math.cos(cant_mid)).normalized()).normalized()
    lift_n_local = (inv_mid @ V(0.10, -0.99, -0.08).normalized()).normalized()
    lift = P(g, ik_bend=True,
             ahL=(V(0.12, -0.48, 1.32), lift_d_local, lift_n_local),
             ahR=(V(-0.04, -0.34, 1.38), (inv_mid @ V(0.20, -0.96, 0.18).normalized()).normalized(), draw_n_local),
             hipsrot=[("Z", -12)], spine=[("X", 3), ("Z", -7)], chest=[("Z", -14)],
             head=[("Z", 31), ("X", 2)],
             hips=(0.0, 0.02, -0.065), fL=(0.15, -0.20, 0.09), fR=(-0.16, 0.20, 0.09),
             apole_R=(-0.22, 0.72, 0.35), apole_L=(0.50, -0.20, 1.12))

    inv_pull = Matrix.Rotation(-math.radians(-54.0), 3, "Z")
    cant_pull = math.radians(33.0)
    pull_d_local = (inv_pull @ V(-math.sin(cant_pull), -0.06, math.cos(cant_pull)).normalized()).normalized()
    pull_n_local = (inv_pull @ V(0.0, -1.0, 0.0)).normalized()
    pull = P(aim,
             ahL=(V(-0.13, -0.56, 1.42), pull_d_local, pull_n_local),
             ahR=(V(-0.13, -0.22, 1.47), (inv_pull @ V(0.0, -1.0, 0.0)).normalized(), (inv_pull @ V(1.0, 0.0, 0.0)).normalized()),
             hipsrot=[("Z", -19)], spine=[("X", 2), ("Z", -12)], chest=[("Z", -23)],
             head=[("Z", 52), ("X", 2)],
             apole_R=(-0.10, 0.88, 0.24), apole_L=(0.54, -0.22, 1.14))

    release = P(aim, ahR=rel_ahR, ahL=rel_ahL, spine=[("X", 0), ("Z", -16)], chest=[("Z", -30)])

    # ── 3-hit continuous hip-fire bow combo (distinct stances + 3-arrow triangle finisher) ──
    # Clips end in poised archery follow-through stances (not low side-carry `g`) so
    # continuous combos flow smoothly without abruptly dropping the bow to the side.
    # Combo 1 (18 frames): brisk upright snap-shot (bow canted 24 deg, quick forward step)
    c1_inv = Matrix.Rotation(-math.radians(-42.0), 3, "Z")
    c1_cant = math.radians(24.0)
    c1_d = (c1_inv @ V(-math.sin(c1_cant), -0.05, math.cos(c1_cant)).normalized()).normalized()
    c1_n = (c1_inv @ V(0.0, -1.0, 0.0)).normalized()
    c1_ready = P(g, ik_bend=True,
                 ahL=(V(-0.02, -0.52, 1.36), c1_d, c1_n),
                 ahR=(V(-0.14, -0.26, 1.40), (c1_inv @ V(0.0, -1.0, 0.0)).normalized(), (c1_inv @ V(1.0, 0.0, 0.0)).normalized()),
                 hipsrot=[("Z", -12)], spine=[("X", 4), ("Z", -8)], chest=[("Z", -16)],
                 head=[("Z", 36), ("X", 2)], hips=(0.0, -0.02, -0.07),
                 fL=(0.15, -0.28, 0.09), fR=(-0.16, 0.20, 0.09),
                 apole_R=(-0.14, 0.80, 0.24), apole_L=(0.50, -0.22, 1.14))
    c1_draw = P(c1_ready,
                ahL=(V(-0.04, -0.58, 1.42), c1_d, c1_n),
                ahR=(V(-0.14, -0.10, 1.46), (c1_inv @ V(0.0, -1.0, 0.0)).normalized(), (c1_inv @ V(1.0, 0.0, 0.0)).normalized()),
                hipsrot=[("Z", -14)], spine=[("X", 4), ("Z", -10)], chest=[("Z", -18)],
                head=[("Z", 40), ("X", 2)], hips=(0.0, -0.03, -0.07),
                fL=(0.15, -0.32, 0.09), fR=(-0.16, 0.22, 0.09))
    c1_rel = P(c1_draw,
               ahL=(V(-0.03, -0.56, 1.46), (c1_inv @ V(-math.sin(c1_cant), 0.06, math.cos(c1_cant)).normalized()).normalized(), c1_n),
               ahR=(V(-0.30, 0.14, 1.47), (c1_inv @ V(-0.4, 0.9, 0.1).normalized()).normalized(), (c1_inv @ V(1.0, 0.0, 0.0)).normalized()),
               chest=[("Z", -22)], spine=[("X", 1), ("Z", -12)])

    # Combo 2 (20 frames): stylish low-canted cross-step sideways sweep (bow ~70 deg)
    c2_inv = Matrix.Rotation(-math.radians(-68.0), 3, "Z")
    c2_cant = math.radians(70.0)
    c2_d = (c2_inv @ V(-math.sin(c2_cant), -0.06, math.cos(c2_cant)).normalized()).normalized()
    c2_n = (c2_inv @ V(0.0, -1.0, 0.0)).normalized()
    c2_wind = P(g, ik_bend=True,
                ahL=(V(-0.10, -0.54, 1.34), (c2_inv @ V(-math.sin(math.radians(48.0)), -0.05, math.cos(math.radians(48.0))).normalized()).normalized(), c2_n),
                ahR=(V(-0.18, -0.24, 1.36), (c2_inv @ V(0.0, -1.0, 0.0)).normalized(), (c2_inv @ V(0.0, 0.0, 1.0)).normalized()),
                hipsrot=[("Z", -22)], spine=[("X", 8), ("Z", -12)], chest=[("Z", -24)],
                head=[("Z", 56), ("X", -2)], hips=(0.03, -0.04, -0.12),
                fL=(0.18, -0.34, 0.09), fR=(-0.20, 0.24, 0.09),
                apole_R=(-0.12, 0.86, 0.18), apole_L=(0.54, -0.24, 1.06))
    c2_draw = P(c2_wind,
                ahL=(V(-0.18, -0.58, 1.28), c2_d, c2_n),
                ahR=(V(-0.20, -0.04, 1.32), (c2_inv @ V(0.0, -1.0, 0.0)).normalized(), (c2_inv @ V(0.0, 0.0, 1.0)).normalized()),
                hipsrot=[("Z", -26)], spine=[("X", 10), ("Z", -14)], chest=[("Z", -28)],
                head=[("Z", 64), ("X", -4)], hips=(0.04, -0.06, -0.15),
                fL=(0.20, -0.38, 0.09), fR=(-0.22, 0.26, 0.09),
                apole_R=(-0.10, 0.90, 0.15), apole_L=(0.55, -0.25, 1.02))
    c2_rel = P(c2_draw,
               ahL=(V(-0.20, -0.55, 1.33), (c2_inv @ V(-math.sin(c2_cant), 0.08, math.cos(c2_cant)).normalized()).normalized(), c2_n),
               ahR=(V(-0.40, 0.22, 1.32), (c2_inv @ V(-0.5, 0.85, 0.0).normalized()).normalized(), (c2_inv @ V(0.0, 0.0, 1.0)).normalized()),
               chest=[("Z", -34)], hips=(0.02, -0.04, -0.11))

    # Combo 3 (24 frames): dynamic hop & wide horizontal 3-arrow triangle volley finisher (~82 deg)
    c3_inv = Matrix.Rotation(-math.radians(-52.0), 3, "Z")
    c3_cant = math.radians(82.0)
    c3_d = (c3_inv @ V(-math.sin(c3_cant), -0.04, math.cos(c3_cant)).normalized()).normalized()
    c3_n = (c3_inv @ V(0.0, -1.0, 0.0)).normalized()
    c3_wind = P(g, ik_bend=True,
                ahL=(V(-0.02, -0.50, 1.30), (c3_inv @ V(-0.80, -0.10, 0.58).normalized()).normalized(), c3_n),
                ahR=(V(-0.18, -0.24, 1.32), (c3_inv @ V(0.0, -1.0, 0.0)).normalized(), (c3_inv @ V(0.0, 0.0, 1.0)).normalized()),
                hipsrot=[("Z", -18)], spine=[("X", 12), ("Z", -10)], chest=[("Z", -22)],
                head=[("Z", 48), ("X", -4)], hips=(0.0, 0.0, -0.16),
                fL=(0.16, -0.24, 0.09), fR=(-0.16, 0.20, 0.09),
                apole_R=(-0.22, 0.74, 0.20), apole_L=(0.52, -0.20, 1.04))
    c3_draw = P(g, ik_bend=True,
                ahL=(V(-0.08, -0.64, 1.56), c3_d, c3_n),
                ahR=(V(-0.12, -0.04, 1.58), (c3_inv @ V(0.0, -1.0, 0.0)).normalized(), (c3_inv @ V(0.0, 0.0, 1.0)).normalized()),
                hipsrot=[("Z", -20)], spine=[("X", -8), ("Z", -12)], chest=[("Z", -20)],
                head=[("Z", 50), ("X", 8)], hips=(0.0, 0.06, 0.16),
                fL=(0.18, -0.28, 0.34), fR=(-0.18, 0.24, 0.26),
                apole_R=(-0.12, 0.92, 0.40), apole_L=(0.56, -0.24, 1.32))
    c3_rel = P(c3_draw,
               ahL=(V(0.06, -0.58, 1.60), (c3_inv @ V(-0.94, 0.14, 0.28).normalized()).normalized(), c3_n),
               ahR=(V(-0.42, 0.26, 1.58), (c3_inv @ V(-0.6, 0.8, 0.1).normalized()).normalized(), (c3_inv @ V(0.0, 0.0, 1.0)).normalized()),
               spine=[("X", -10), ("Z", -15)], chest=[("Z", -28)], hips=(0.0, 0.09, 0.10),
               fL=(0.18, -0.30, 0.20), fR=(-0.18, 0.26, 0.16))
    c3_land = P(c3_rel,
                ahL=(V(-0.02, -0.56, 1.42), (c3_inv @ V(-0.65, -0.06, 0.75).normalized()).normalized(), c3_n),
                ahR=(V(-0.24, 0.06, 1.44), (c3_inv @ V(-0.3, 0.9, 0.1).normalized()).normalized(), (c3_inv @ V(1.0, 0.0, 0.0)).normalized()),
                spine=[("X", 2), ("Z", -10)], chest=[("Z", -20)], head=[("Z", 46), ("X", 2)],
                hips=(0.0, 0.03, -0.07), fL=(0.16, -0.26, 0.09), fR=(-0.16, 0.22, 0.09))

    walk = []
    for f, (fl, fr, dz) in zip((0, 10, 20, 30), (((0.14, -0.30, 0.11), (-0.18, 0.22, 0.14), -0.06),
                                                 ((0.14, -0.06, 0.09), (-0.18, 0.04, 0.20), -0.04),
                                                 ((0.14, 0.14, 0.14), (-0.18, -0.20, 0.11), -0.06),
                                                 ((0.14, -0.02, 0.20), (-0.18, -0.02, 0.09), -0.04))):
        walk.append((f, P(aim, fL=fl, fR=fr, hips=(0.0, 0.02, dz))))
    walk.append((40, None))
    return {"Anim_Aim_Enter": (15, [(0, g), (5, lift), (10, pull), (15, aim)]),
            "Anim_Aim_Hold": (40, [(0, aim), (20, P(aim, hips=(0.0, 0.03, -0.085))), (40, None)]),
            "Anim_Aim_Walk": (40, walk),
            "Anim_Bow_Shoot": (20, [(0, aim), (3, release), (12, P(release, ahR=draw_ahR, ahL=bow_ahL)), (20, aim)]),
            "Anim_Bow_Combo_1": (18, [(0, c1_ready), (4, c1_draw), (7, c1_rel), (18, c1_rel)]),
            "Anim_Bow_Combo_2": (20, [(0, c2_wind), (5, c2_draw), (8, c2_rel), (20, c2_rel)]),
            "Anim_Bow_Combo_3": (24, [(0, c3_wind), (7, c3_draw), (10, c3_rel), (17, c3_land), (24, c3_land)])}


def _rot_add(rots, axis, deg):
    out = list(rots)
    for i, (a, d) in enumerate(out):
        if a == axis:
            out[i] = (a, d + deg)
            return out
    return out + [(axis, deg)]


def _hand_off(h, off, tilt):
    p, d, n = h
    return (Vector(p) + Vector(off), (Vector(d) + Vector(tilt)).normalized(), Vector(n))


def _idle_keys(g, length=180, step=15):
    """(29) Living guard stance, 3 s loop: two breaths (chest rises, hips settle), one slow
    weight shift between the planted feet with the chest counter-turning, the head scanning
    left and right, and the weapon hand drifting / tilting a little. Every term is periodic
    in the loop, so the last key equals the first."""
    keys = []
    hx, hy, hz = g.get("hips", (0, 0, 0))
    for f in range(0, length, step):
        u = 2.0 * math.pi * f / length
        breath = math.sin(2.0 * u)
        sway = math.sin(u)
        look = 9.0 * math.sin(u + 0.6) + 3.0 * math.sin(3.0 * u)
        pose = P(g, hips=(hx + 0.022 * sway, hy, hz - 0.010 - 0.010 * breath),
                 spine=_rot_add(g.get("spine", []), "X", 1.5 * breath),
                 chest=_rot_add(_rot_add(g.get("chest", []), "Z", -3.5 * sway), "X", -1.8 * breath),
                 head=_rot_add(_rot_add(g.get("head", []), "Z", look), "X", 2.0 * math.sin(2.0 * u + 1.2)))
        bob = (0.0, 0.0, 0.012 * breath)
        tilt = (0.05 * math.sin(u + 1.0), 0.0, 0.04 * math.sin(2.0 * u + 0.5))
        pose["hR"] = _hand_off(g["hR"], bob, tilt)
        if "hL" in g:
            pose["hL"] = _hand_off(g["hL"], bob, (-tilt[0], tilt[1], tilt[2]))
        keys.append((f, pose))
    keys.append((length, None))
    return (length, keys)


def _common(g, family):
    C = {}
    C["Anim_Idle"] = _idle_keys(g)
    lean = [("X", 16)]
    run_h = {"blade": (V(-0.25, -0.15, 1.00), V(0.30, -0.45, 0.84), V(1, 0, 0)),
             "polearm": (V(-0.25, -0.30, 1.02), V(0.30, -0.55, 0.78), V(1, 0, 0)),
             "cannon": (V(-0.16, -0.26, 1.00), V(0.0, -0.95, 0.28), V(1, 0, 0)),
             "bow": None,
             "chains": None,
             "sword": None,
             "csword": None}[family]
    hands = {} if run_h is None else dict(hR=run_h)
    C["Anim_Run"] = (40, [
        (0,  P(g, hips=(0, -0.05, -0.07), spine=lean, fL=(0.10, -0.32, 0.12), fR=(-0.10, 0.30, 0.26), **hands)),
        (10, P(g, hips=(0, -0.05, -0.02), spine=lean, fL=(0.10, -0.02, 0.09), fR=(-0.10, -0.05, 0.30), **hands)),
        (20, P(g, hips=(0, -0.05, -0.07), spine=lean, fL=(0.10, 0.30, 0.26), fR=(-0.10, -0.32, 0.12), **hands)),
        (30, P(g, hips=(0, -0.05, -0.02), spine=lean, fL=(0.10, -0.05, 0.30), fR=(-0.10, -0.02, 0.09), **hands)),
        (40, None),
    ])
    # Dash (19.1): crouched forward lean so the silhouette drops, fast long strides,
    # weapon trailing low behind.
    trail = (V(-0.26, 0.12, 0.92), V(-0.10, 0.75, -0.65), V(1, 0, 0))
    dh = dict(hR=trail) if family != "chains" else dict(hR=trail, hL=mirror_hand(trail))
    if family == "cannon":
        dh = dict(hR=(V(-0.14, -0.22, 0.96), V(0.0, -0.9, -0.2), V(1, 0, 0)))
    if family == "bow":
        dh = dict(hR=trail, hL=(V(0.24, 0.05, 0.95), V(0.0, 0.4, 0.9), V(0, -1, 0)))
    # Whole upper body pitched forward (20.7): spine + chest lean, head up to look ahead.
    dl = [("X", 50)]
    lean = dict(spine=dl, chest=[("X", 16)], head=[("X", -38)])
    C["Anim_Dash"] = (16, [
        (0, P(g, hips=(0, -0.14, -0.34), fL=(0.11, -0.52, 0.16), fR=(-0.11, 0.46, 0.36), **lean, **dh)),
        (8, P(g, hips=(0, -0.14, -0.31), fL=(0.11, 0.46, 0.36), fR=(-0.11, -0.52, 0.16), **lean, **dh)),
        (16, None)])
    # Climb (19.2, 20.6): facing the wall, hands reaching up alternately close to the
    # body, elbows tucked in and down (poles in front and low), legs pushing.
    up = lambda x, z: (V(x, -0.30, z), V(0.0, -0.2, 1.0), V(0, -1, 0))
    tuck = dict(pole_R=(-0.16, -0.30, 0.95), pole_L=(0.16, -0.30, 0.95))
    C["Anim_Climb"] = (40, [
        (0, P(g, hR=up(-0.15, 1.90), hL=up(0.15, 1.58), spine=[("X", -4)], chest=[("Z", 0)], head=[("X", -14)],
              fL=(0.13, -0.26, 0.55), fR=(-0.13, -0.26, 0.22), hips=(0, 0.0, -0.04), **tuck)),
        (20, P(g, hR=up(-0.15, 1.58), hL=up(0.15, 1.90), spine=[("X", -4)], chest=[("Z", 0)], head=[("X", -14)],
               fL=(0.13, -0.26, 0.22), fR=(-0.13, -0.26, 0.55), hips=(0, 0.0, 0.02), **tuck)),
        (40, None)])
    blk = P(g, hips=(0, 0.04, -0.12), spine=[("X", 10)], chest=[("Z", 0)], head=[("X", 8)],
            hR=(V(-0.22, -0.40, 1.25), V(-1.0, 0.0, 0.15), V(0, -1, 0)))
    C["Anim_Block_Hold"] = (30, [(0, blk), (15, P(blk, hips=(0, 0.04, -0.13))), (30, blk)])
    air = P(g, hips=(0, 0, 0.0), spine=[("X", 8)], fL=(0.12, -0.10, 0.46), fR=(-0.12, 0.10, 0.38))
    air2 = P(air, spine=[("X", 4)], fL=(0.12, -0.13, 0.42), fR=(-0.12, 0.13, 0.34))
    C["Anim_Air_Idle"] = (60, [(0, air), (30, air2), (60, None)])
    C["Anim_HitStop_Recoil"] = (16, [
        (0, g),
        (3, P(g, hips=(0, 0.12, -0.07), spine=[("X", -16)], head=[("X", -18)],
              hR=(V(-0.25, -0.30, 1.20), V(0.05, -0.55, 0.83), V(1, 0, 0)))),
        (16, g),
    ])
    C["Anim_Shatter_Death"] = (72, [
        (0, g),
        (10, P(g, hips=(0, 0.16, -0.06), spine=[("X", -22)], head=[("X", -20)])),
        (30, P(g, hips=(0, 0.02, -0.42), spine=[("X", 30)], head=[("X", 10)], grip=0.4,
               hR=(V(-0.22, -0.30, 0.80), V(0.1, -0.5, -0.85), V(1, 0, 0)))),
        (50, P(g, hips=(0, -0.15, -0.66), spine=[("X", 60)], head=[("X", 30)], grip=0.0,
               hR=(V(-0.20, -0.42, 0.45), V(0.2, -0.7, -0.7), V(1, 0, 0)))),
        (72, "hold"),
    ])
    sky = (V(-0.10, -0.18, 1.95), V(0.0, -0.1, 1.0), V(1, 0, 0))
    cast = P(g, hR=sky, spine=[("X", -10)], head=[("X", -22)], chest=[("Z", 0)])
    if family in ("chains", "sword", "csword"):
        cast["hL"] = mirror_hand(sky)
    if family == "bow":
        cast["hL"] = (V(0.14, -0.20, 1.95), V(0.0, -0.1, 1.0), V(0, -1, 0))
    C["Anim_Ult_Cast"] = (48, [(0, g), (10, cast), (34, P(cast, hips=(0, 0.02, -0.03))), (48, g)])
    return C


def _clips(family):
    g = GUARD[family]()
    C = _common(g, family)
    # Fluid locomotion, jump / fall, dash and climbing for every family (22).
    C.update(xq_motion.locomotion(g, family))
    if family == "sword":
        C.update(xq_motion.sword_clips(g))
    if family == "csword":
        C.update(xq_motion.csword_clips(g))
    if family in ("blade", "polearm"):
        C.update(_melee_combo(g, family))
    if family == "blade":
        C["Anim_Special_Dual"] = _dual_swing(g)
        C["Anim_Special_Upswing"] = _upswing(g)
        C["Anim_Heli_Spin"] = _heli(g)
    if family == "polearm":
        C["Anim_Special_Plant"] = _plant(g)
        C["Anim_Special_Plunge"] = _plunge(g)
        C["Anim_Special_Flurry"] = _flurry(g)
        # Chariot special (23): spear raised overhead, then a straight vertical slam while lunging.
        C["Anim_Special_Slam"] = _sweep(g, -6, 6, 2.6, -0.9, 3.0, length=46, t_wind=10, t0=14, t1=21,
                                        lunge=1.5, radius=0.5)
    if family == "chains":
        C.update(_chains(g))
    if family == "bow":
        C.update(_bow(g))
    if family == "cannon":
        C["Anim_Cannon_Fire"] = _cannon_fire_keys(g)
        C["Anim_Nuke_Load"] = _nuke_load_keys(g)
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
    if pose.get("ik_bend"):
        # Break the T-pose 180-deg straight-arm singularity for tight close-to-shoulder IK draws
        pb["LowerArm_R"].rotation_quaternion = Quaternion((0.96, 0.0, 0.0, 0.28))
        pb["LowerArm_L"].rotation_quaternion = Quaternion((0.98, 0.0, 0.0, -0.20))
    hips = Vector(pose.get("hips", (0, 0, 0)))
    pb["Hips"].location = _rest_rot(arm, "Hips").inverted() @ hips
    if pose.get("hipsrot"):                      # pelvis twist / tilt: the whole body turns (22)
        pb["Hips"].rotation_quaternion = _local_rot(arm, "Hips", pose["hipsrot"])
    spine = pose.get("spine", [])
    half = [(ax, deg * 0.5) for ax, deg in spine]
    pb["Spine_01"].rotation_quaternion = _local_rot(arm, "Spine_01", half)
    pb["Spine_02"].rotation_quaternion = _local_rot(arm, "Spine_02", half)
    pb["Chest"].rotation_quaternion = _local_rot(arm, "Chest", pose.get("chest", []))
    head = pose.get("head", [])
    pb["Neck"].rotation_quaternion = _local_rot(arm, "Neck", [(a, d * 0.4) for a, d in head])
    pb["Head"].rotation_quaternion = _local_rot(arm, "Head", [(a, d * 0.6) for a, d in head])

    # Mocap (22): raw armature-space rotation deltas per bone override the vocabulary.
    for bone, q in pose.get("rawrot", {}).items():
        r = _rest_rot(arm, bone)
        pb[bone].rotation_quaternion = r.inverted() @ Quaternion(q) @ r
    # Hand targets are authored chest-relative: carry them with the posed chest.
    bpy.context.view_layer.update()
    D = arm.pose.bones["Chest"].matrix @ arm.data.bones["Chest"].matrix_local.inverted()
    Dq = D.to_quaternion()
    hR = pose["hR"]
    hL = pose["hL"] if "hL" in pose else left_hand(hR, family)
    for side, h in (("R", hR), ("L", hL)):
        p, d, n = h
        e = ctrls[f"IK_Hand_{side}"]
        e.location = D @ Vector(p)
        e.rotation_quaternion = Dq @ _hand_target_rot(arm, side, d, n)
        ctrls[f"Pole_Arm_{side}"].location = D @ Vector(pose.get(f"pole_{side}", POLE_ARM_REST[side]))
        ah = pose.get(f"ah{side}")                 # absolute (mocap) hand target
        if ah is not None:
            e.location = Vector(ah[0])
            if len(ah) == 2:                        # mocap rotation delta
                e.rotation_quaternion = Quaternion(ah[1]) @ _rest_rot(arm, f"Hand_{side}")
            else:                                   # weapon orientation, chest-relative
                e.rotation_quaternion = Dq @ _hand_target_rot(arm, side, ah[1], ah[2])
        if f"apole_{side}" in pose:
            ctrls[f"Pole_Arm_{side}"].location = Vector(pose[f"apole_{side}"])
    for side, sx in (("L", 1), ("R", -1)):
        e = ctrls[f"IK_Foot_{side}"]
        e.location = Vector(pose.get(f"f{side}", REST_FEET[side]))
        e.rotation_quaternion = _rest_rot(arm, f"Foot_{side}")
        if f"rf{side}" in pose:                    # mocap foot roll (heel strike / toe-off)
            e.rotation_quaternion = Quaternion(pose[f"rf{side}"]) @ _rest_rot(arm, f"Foot_{side}")
        ctrls[f"Pole_Leg_{side}"].location = Vector(pose.get(f"lpole_{side}", (sx * 0.12, -0.70, 0.55)))
    for side in ("L", "R"):
        g = pose.get(f"grip{side}", pose.get("grip", 1.0))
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


# The one-handed families swing ~200 degrees in 5-7 frames: they need a rounder curve.
FAMILY_SIGMA = {"sword": 1.55, "csword": 1.6}


def bake_clip(arm, ctrls, family, name, length, keys):
    scn = bpy.context.scene
    _clear_anim([arm, *ctrls.values()])
    first = None
    last_pose = None
    recs, derived_left = [], True
    for frame, pose in keys:
        if pose is None:
            pose = first
        elif pose == "hold":
            pose = last_pose
        if first is None:
            first = pose
        last_pose = pose
        derived_left = derived_left and "hL" not in pose and "ahL" not in pose
        apply_pose(arm, ctrls, pose, family)
        recs.append((frame, xq_smooth.record(arm, ctrls)))
    # Key poses -> one smoothed control pose per frame (xq_smooth).
    for frame, fr in enumerate(xq_smooth.densify(arm, ctrls, name, length, recs, derived_left=derived_left,
                                                 cyclic=name in LOOPING,
                                                 sigma=FAMILY_SIGMA.get(family))):
        xq_smooth.apply(arm, ctrls, fr)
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
    xq_smooth.despike(arm, act)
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
