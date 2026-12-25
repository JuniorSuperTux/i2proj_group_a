"""
RPG-style per-piece Dynamic Cinematic Intro (`Anim_Intro`, 180f / 3.00s @ 60fps)
and seamless looping Idle (`Anim_Idle`, 210f / 3.50s @ 60fps) animation suite for
all 8 XIANQI: CHAOS combat mannequins.

Supports full-body acrobatics (360-deg backflips, aerial tornado spins, parabolic
jumps, superhero landings via hips-relative airborne legs) AND genuine weapon
tricks (360/720/1080-deg WeaponSocket spins + parabolic mid-air weapon tosses
and catches — all baked cleanly onto the canonical 73-bone XQ_Armature so they
work identically in Blender and the Raylib game engine!).

Every piece has its own signature RPG archetype, tempo, weight class & distinct idle:
    general  — [Grounded Warlord] Back-turned slow pivot -> 360-deg one-handed spear spin -> thunderous stomp plant -> taunting beckon
    advisor  — [Acrobatic Shinobi] Shadow crouch -> 360-deg tucked ninja backflip (720-deg Jian spin) -> dead-still freeze -> Jian sky-toss w/ seal -> flash-catch slash
    elephant — [Zen Ronin Archer] Grounded hat-brim lift -> 360-deg bow palm-roll -> high kyudo raise -> smooth grounded full-draw V & sniper sweep
    horse    — [Kinetic Dragoon] Sprinter coil -> +0.92m tornado corkscrew + 1080-deg helicopter spin -> low slide-stop -> 720-deg figure-8 twirl -> bouncy lunge point
    chariot  — [Heavy Juggernaut] Grounded 2-step heavy shoulder-carry walk-in -> colossal wind-up -> crushing horizontal cleave & anvil slam
    cannon   — [Swagger Gunner] Grounded hip-cocked stance -> casual one-handed 360-deg RPG air-flip onto shoulder -> playful left-right sweep -> optic scope lock
    soldier  — [Disciplined Iaido] Military attention -> blinding grounded quick-draw lunge cut & freeze -> 720-deg Wushu blade salute -> crisp 360-deg chiburi flick
    queen    — [Ethereal Valkyrie] Aristocratic back-glance -> weightless +0.62m levitation pirouette + telekinetic 720-deg orbiting Chainblade -> Sovereign Decree

Coordinate convention (Blender, matching xq_rig / xq_anims):
    Z up, character faces -Y, character LEFT = +X, RIGHT = -X, height ~1.80 m.
    Planted ankle height z = 0.09 m (flat sole rests cleanly at z = 0.00 m).
"""

from __future__ import annotations

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bmesh
import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

import xq_anims
import xq_smooth
import xq_common
import xq_rig
import xq_weapons

FPS = xq_common.FPS  # 60
INTRO_FRAMES = 180   # 3.00 s cinematic RPG intro
IDLE_FRAMES = 210    # 3.50 s cyclic RPG idle
PREVIEW_IDLE_LOOPS = 2
PREVIEW_FRAMES = INTRO_FRAMES + IDLE_FRAMES * PREVIEW_IDLE_LOOPS  # 600f = 10.00 s

PIECES = ("general", "advisor", "elephant", "horse", "chariot", "cannon", "soldier", "queen")
TAU = 2.0 * math.pi


def V(*a) -> Vector:
    return Vector(a)


# ── AAA Kinetic Easing, Wave Shapers & Math Helpers ──────────────────────────

def ease_linear(t: float) -> float:
    return max(0.0, min(1.0, t))


def ease_smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def ease_smoother(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    u = 1.0 - t
    return 1.0 - u * u * u


def ease_out_quart(t: float) -> float:
    """Ballistic rocket takeoff: explodes fast off the ground and hangs cleanly at apex!"""
    t = max(0.0, min(1.0, t))
    u = 1.0 - t
    return 1.0 - u * u * u * u


def ease_in_cubic(t: float) -> float:
    """Gravity-accelerated drop / heavy impact strike!"""
    t = max(0.0, min(1.0, t))
    return t * t * t


def ease_impact(t: float) -> float:
    """Heavy accelerating slam into crisp contact."""
    t = max(0.0, min(1.0, t))
    return t ** 3.4


def ease_out_back(t: float, s: float = 1.65) -> float:
    """Snappy energetic overshoot + crisp settle (fighting-game pose pop!)."""
    t = max(0.0, min(1.0, t))
    u = t - 1.0
    return 1.0 + u * u * ((s + 1.0) * u + s)


def ease_spring(t: float) -> float:
    """Agile martial-arts elastic overshoot & vibrant settle."""
    return ease_out_back(t, s=2.25)


def ease_anticipation(t: float, s: float = 1.85) -> float:
    """Coils slightly backward before snapping into launch!"""
    t = max(0.0, min(1.0, t))
    return t * t * ((s + 1.0) * t - s)


def ease_snap(t: float) -> float:
    """Razor-fast burst deceleration."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 4.2


def ease_whip(t: float) -> float:
    """AAA Sakuga whip: brief 14% pullback -> explosive mid-burst -> crisp +8% overshoot settle!"""
    t = max(0.0, min(1.0, t))
    if t < 0.16:
        u = t / 0.16
        return -0.065 * math.sin(math.pi * u)
    u = (t - 0.16) / 0.84
    return ease_out_back(1.0 - (1.0 - u) ** 2.15, s=1.45)


def ease_slash(t: float) -> float:
    """Blistering fighting-game attack stroke: lightning acceleration + crisp razor overshoot stop!"""
    t = max(0.0, min(1.0, t))
    if t < 0.12:
        u = t / 0.12
        return -0.05 * math.sin(math.pi * u)
    u = (t - 0.12) / 0.88
    return ease_out_back(1.0 - (1.0 - u) ** 3.2, s=1.25)


def ease_rebound(t: float) -> float:
    """Energetic damped-spring landing/catch bounce."""
    t = max(0.0, min(1.0, t))
    if t >= 0.999:
        return 1.0
    return 1.0 - math.exp(-6.2 * t) * math.cos(2.15 * math.pi * t) * (1.0 - t)


EASINGS = {
    "linear": ease_linear,
    "smooth": ease_smooth,
    "smoother": ease_smoother,
    "out_cubic": ease_out_cubic,
    "out_quart": ease_out_quart,
    "in_cubic": ease_in_cubic,
    "impact": ease_impact,
    "out_back": ease_out_back,
    "spring": ease_spring,
    "anticipation": ease_anticipation,
    "snap": ease_snap,
    "whip": ease_whip,
    "slash": ease_slash,
    "rebound": ease_rebound,
}


# Non-linear periodic wave shapers for vigorous, living RPG idles (all strictly C1 cyclic on u in [0, 1])
def _breath_wave(u: float, freq: float = 2.0, phase: float = 0.0) -> float:
    """Asymmetric athletic breath: brisk energetic inhale, punchy controlled exhale."""
    th = TAU * freq * u + phase
    return 0.78 * math.sin(th) + 0.28 * math.sin(2.0 * th - 0.45)


def _bounce_wave(u: float, freq: float = 3.0, phase: float = 0.0) -> float:
    """Springy boxer/martial-arts rhythm: snappy push-up, sharper drop into knees."""
    th = TAU * freq * u + phase
    # Asymmetric sharp trough, lively spring crest
    return 0.72 * math.sin(th) - 0.30 * math.cos(2.0 * th) + 0.10 * math.sin(3.0 * th)


def _alert_glance(u: float, freq: float = 1.0, phase: float = 0.0, crisp: float = 2.4) -> float:
    """Sharp RPG alert head/weapon micro-shift: snaps cleanly to side, holds, snaps back."""
    s = math.sin(TAU * freq * u + phase)
    return math.tanh(crisp * s) / math.tanh(crisp)


def _slerp_dir(a: Vector, b: Vector, t: float) -> Vector:
    va = Vector(a).normalized()
    vb = Vector(b).normalized()
    dot = max(-1.0, min(1.0, va.dot(vb)))
    if dot > 0.9995:
        return va.lerp(vb, t).normalized()
    if dot < -0.9995:
        ortho = Vector((0.0, 0.0, 1.0)) if abs(va.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        axis = va.cross(ortho).normalized()
        return (Quaternion(axis, math.pi * t) @ va).normalized()
    # Allow crisp overshoot/anticipation slightly outside [0, 1] safely!
    tc = max(-0.18, min(1.18, t))
    theta = math.acos(dot)
    sin_t = math.sin(theta)
    w0 = math.sin((1.0 - tc) * theta) / sin_t
    w1 = math.sin(tc * theta) / sin_t
    return (va * w0 + vb * w1).normalized()


def _lerp_vec(a, b, t: float) -> Vector:
    va, vb = Vector(a), Vector(b)
    return va + (vb - va) * t


def _lerp_hand(ha, hb, t: float, u_raw: float, arc=(0.0, 0.0, 0.0)):
    pa, da, na = ha
    pb, db, nb = hb
    p = _lerp_vec(pa, pb, t) + Vector(arc) * math.sin(math.pi * max(0.0, min(1.0, u_raw)))
    d = _slerp_dir(da, db, t)
    n = _slerp_dir(na, nb, t)
    return (p, d, n)


def _rots_to_dict(steps) -> dict[str, float]:
    out = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    for ax, deg in (steps or ()):
        out[ax] += deg
    return out


def _lerp_rots(ra, rb, t: float) -> list[tuple[str, float]]:
    da, db = _rots_to_dict(ra), _rots_to_dict(rb)
    out = []
    for ax in ("X", "Y", "Z"):
        val = da[ax] + (db[ax] - da[ax]) * t
        if abs(val) > 1e-4:
            out.append((ax, val))
    return out


def _hand_from_shaft(hR, offset: float, palm_flip: bool = True):
    p, d, n = hR
    dn = Vector(d).normalized()
    nn = (-Vector(n) if palm_flip else Vector(n)).normalized()
    return (Vector(p) + dn * offset, dn, nn)


def _offset_hand(h, dp=(0.0, 0.0, 0.0), dd=(0.0, 0.0, 0.0)):
    p, d, n = h
    return (Vector(p) + Vector(dp), (Vector(d) + Vector(dd)).normalized(), Vector(n).normalized())


def fist_R(p, fwd=0.0, tilt_x=0.0):
    return (V(*p), V(tilt_x, -0.25 - fwd, 0.96).normalized(), V(1, 0, 0))


def fist_L(p, fwd=0.0, tilt_x=0.0):
    return (V(*p), V(-tilt_x, -0.25 - fwd, 0.96).normalized(), V(-1, 0, 0))


def palm_L(p, d=(0.0, -0.65, 0.76), n=(0.0, -0.76, -0.65)):
    return (V(*p), V(*d).normalized(), V(*n).normalized())


def palm_R(p, d=(0.0, -0.65, 0.76), n=(0.0, -0.76, -0.65)):
    return (V(*p), V(*d).normalized(), V(*n).normalized())


def _resolve_left(pose: dict) -> dict:
    out = dict(pose)
    if "hL" not in out:
        lg = out.get("left_grip", None)
        lgl = out.get("left_grip_local", None)
        if lgl is not None:
            out["left_grip_local"] = tuple(lgl)
            out["hL"] = _hand_from_shaft(out["hR"], -lgl[1], palm_flip=False)
        elif lg is not None:
            out["left_grip_local"] = (0.0, -float(lg), 0.0)
            out["hL"] = _hand_from_shaft(out["hR"], lg, palm_flip=(lg <= 0.0))
    return out


def _shifted_u(u: float, lead: float) -> float:
    """Shift normalized phase `u` forward (`lead > 0`) or lag behind (`lead < 0`), preserving exact 0 and 1 endpoints!"""
    if abs(lead) < 1e-4 or u <= 0.0 or u >= 1.0:
        return max(0.0, min(1.0, u))
    if lead > 0.0:
        # Leads early: reaches completion faster, then settles smoothly
        return min(1.0, u / (1.0 - lead))
    # Lags behind: brief anticipation drag before whipping swiftly to catch up at u=1
    lag = -lead
    return max(0.0, (u - lag) / (1.0 - lag))


def interpolate_pose(pa: dict, pb: dict, efn, u_raw: float, *,
                     arc_R=(0.0, 0.0, 0.0), arc_L=(0.0, 0.0, 0.0),
                     lock_shaft: float | tuple | None = None,
                     jump_h: float = 0.0,
                     overlap: float = 0.09,
                     squash: float = 0.0,
                     wsR_spin: tuple[float, float, float] | None = None,
                     wsL_spin: tuple[float, float, float] | None = None,
                     wsR_toss: tuple[float, float, float] | None = None,
                     wsL_toss: tuple[float, float, float] | None = None) -> dict:
    """
    AAA Kinetic pose interpolator with per-body-part overlapping action:
      - Hips & legs LEAD the motion (`+overlap`)
      - Spine & chest drive the core wave (`u_raw`)
      - Arms & hands WHIP slightly behind (`-overlap * 0.85`) with crisp overshoot
      - Head & weapon sockets FOLLOW THROUGH (`-overlap * 1.15`) so motion NEVER looks robotic!
      - `squash`: adds crisp agile knee-dip / landing compression pulse (`-squash * sin(pi * u^0.7)^2`)
      - `jump_h`: asymmetric ballistic arc lift (fast launch -> hang at apex -> snappy drop)
    """
    a, b = _resolve_left(pa), _resolve_left(pb)
    ov = max(0.0, min(0.18, float(overlap)))

    t_core = efn(u_raw)
    t_hips = efn(_shifted_u(u_raw, +ov * 0.90))
    t_arm = efn(_shifted_u(u_raw, -ov * 0.75))
    t_head = efn(_shifted_u(u_raw, -ov * 1.10))
    t_lin = max(0.0, min(1.0, u_raw))

    out = {}
    hp = _lerp_vec(a.get("hips", (0, 0, 0)), b.get("hips", (0, 0, 0)), t_hips)
    if abs(jump_h) > 1e-4:
        # Ballistic jump parabola with slight apex hang
        hp.z += 4.0 * t_lin * (1.0 - t_lin) * jump_h
    if abs(squash) > 1e-4:
        # Snappy athletic dip / impact compression pulse (peaks early at u~0.35, springs up cleanly!)
        hp.z -= squash * (math.sin(math.pi * (t_lin ** 0.72)) ** 1.6)
    out["hips"] = tuple(hp)

    out["hipsrot"] = _lerp_rots(a.get("hipsrot", []), b.get("hipsrot", []), t_hips)
    for k in ("spine", "chest", "clavL", "clavR"):
        out[k] = _lerp_rots(a.get(k, []), b.get(k, []), t_core)
    out["head"] = _lerp_rots(a.get("head", []), b.get("head", []), t_head)
    for k in ("rfL", "rfR"):
        out[k] = _lerp_rots(a.get(k, []), b.get(k, []), max(0.0, min(1.0, t_hips)))

    out["hR"] = _lerp_hand(a["hR"], b["hR"], t_arm, u_raw, arc=arc_R)
    if lock_shaft is not None:
        if isinstance(lock_shaft, (tuple, list)):
            out["left_grip_local"] = tuple(lock_shaft)
            out["hL"] = _hand_from_shaft(out["hR"], -lock_shaft[1], palm_flip=False)
        else:
            out["left_grip_local"] = (0.0, -float(lock_shaft), 0.0)
            out["hL"] = _hand_from_shaft(out["hR"], float(lock_shaft), palm_flip=(float(lock_shaft) <= 0.0))
    else:
        out["hL"] = _lerp_hand(a["hL"], b["hL"], t_arm, u_raw, arc=arc_L)

    aw_a = float(a.get("air_w", 0.0))
    aw_b = float(b.get("air_w", 0.0))
    out["air_w"] = max(0.0, min(1.0, aw_a + (aw_b - aw_a) * max(0.0, min(1.0, t_hips))))

    t_foot = max(0.0, min(1.0, t_hips))
    for k in ("fL", "fR"):
        def_f = xq_anims.REST_FEET[k[-1]]
        va, vb = Vector(a.get(k, def_f)), Vector(b.get(k, def_f))
        p = va.lerp(vb, t_foot)
        if out["air_w"] < 0.05:
            planar = math.hypot(vb.x - va.x, vb.y - va.y)
            if planar > 0.05 and va.z <= 0.12 and vb.z <= 0.12:
                # Snappy agile footwork arc: quick knee-lift -> crisp athletic plant!
                step_arc = math.sin(math.pi * (t_foot ** 0.72)) ** 1.35
                p.z += min(0.13, planar * 0.40) * step_arc
        out[k] = tuple(p)

    t_pole = max(0.0, min(1.0, t_core))
    for k, default in (
        ("pole_R", xq_anims.POLE_ARM_REST["R"]),
        ("pole_L", xq_anims.POLE_ARM_REST["L"]),
        ("lpole_L", (0.14, -0.70, 0.55)),
        ("lpole_R", (-0.14, -0.70, 0.55)),
    ):
        out[k] = tuple(_lerp_vec(a.get(k, default), b.get(k, default), t_pole))

    t_grip = max(0.0, min(1.0, t_arm))
    for k in ("gripR", "gripL"):
        ga = a.get(k, a.get("grip", 1.0))
        gb = b.get(k, b.get("grip", 1.0))
        out[k] = max(0.0, min(1.0, ga + (gb - ga) * t_grip))

    # Weapon socket rotation: snappy wrist-flick spin acceleration & crisp catch-stop!
    t_ws_rot = ease_out_cubic(max(0.0, min(1.0, t_core))) if ov > 0.01 else t_lin
    for key, spin_over in (("wsR_rot", wsR_spin), ("wsL_rot", wsL_spin)):
        ra = Vector(a.get(key, (0.0, 0.0, 0.0)))
        rb = Vector(b.get(key, (0.0, 0.0, 0.0)))
        rv = ra + (rb - ra) * t_ws_rot
        if spin_over is not None:
            rv = ra + Vector(spin_over) * ease_snap(u_raw)
        if rv.length > 1e-4:
            out[key] = tuple(rv)

    # Weapon socket world-space translation (true ballistic apex-hang on airborne tosses!)
    for key, toss_over in (("wsR_off", wsR_toss), ("wsL_off", wsL_toss)):
        oa = Vector(a.get(key, (0.0, 0.0, 0.0)))
        ob = Vector(b.get(key, (0.0, 0.0, 0.0)))
        # Tosses rocket up fast and hang dramatically near peak before accelerating down!
        t_off = max(0.0, min(1.0, t_core))
        ov_vec = oa + (ob - oa) * t_off
        if toss_over is not None:
            ov_vec = ov_vec + Vector(toss_over) * (4.0 * u_raw * (1.0 - u_raw))
        if ov_vec.length > 1e-4:
            out[key] = tuple(ov_vec)

    return out


def sample_segments(segments: list[tuple], total_frames: int, step: int = 1) -> list[tuple[int, dict]]:
    """Sample all keyframe segments cleanly at `step=1` with kinetic overlap & overshoot."""
    sampled: dict[int, dict] = {}
    for idx in range(len(segments) - 1):
        f0, p0 = segments[idx][0], segments[idx][1]
        f1, p1 = segments[idx + 1][0], segments[idx + 1][1]
        opts = segments[idx + 1][2] if len(segments[idx + 1]) > 2 and segments[idx + 1][2] else {}
        efn = EASINGS[opts.get("ease", "whip")]
        span = max(1, f1 - f0)
        # Disable overlap on very short pure-hold segments or explicit overlap=0
        default_ov = 0.0 if (p0 is p1) else 0.09
        frames = list(range(f0, f1, step)) + [f1]
        for f in frames:
            u = (f - f0) / span
            if f == f0 and idx == 0:
                pose = _resolve_left(p0)
            elif f == f1:
                pose = _resolve_left(p1)
            else:
                pose = interpolate_pose(
                    p0, p1, efn, u,
                    arc_R=opts.get("arc_R", (0.0, 0.0, 0.0)),
                    arc_L=opts.get("arc_L", (0.0, 0.0, 0.0)),
                    lock_shaft=opts.get("lock_shaft", None),
                    jump_h=opts.get("jump_h", 0.0),
                    overlap=opts.get("overlap", default_ov),
                    squash=opts.get("squash", 0.0),
                    wsR_spin=opts.get("wsR_spin", None),
                    wsL_spin=opts.get("wsL_spin", None),
                    wsR_toss=opts.get("wsR_toss", None),
                    wsL_toss=opts.get("wsL_toss", None),
                )
            sampled[f] = pose
    if total_frames not in sampled:
        sampled[total_frames] = _resolve_left(segments[-1][1])
    return sorted(sampled.items(), key=lambda x: x[0])


# ── Extended Pose Application (flips, aerial legs, weapon spins/tosses, exact grip) ──

def apply_pose_ext(arm: bpy.types.Object, ctrls: dict, pose: dict) -> None:
    pb = arm.pose.bones
    for b in pb:
        b.rotation_quaternion = Quaternion()
        b.location = (0.0, 0.0, 0.0)

    # Always break Blender's 180-deg straight-limb T-pose IK singularity on elbows & knees
    pb["LowerArm_R"].rotation_quaternion = Quaternion((0.96, 0.0, 0.0, 0.28))
    pb["LowerArm_L"].rotation_quaternion = Quaternion((0.98, 0.0, 0.0, -0.20))
    pb["Calf_L"].rotation_quaternion = Quaternion((0.995, 0.10, 0.0, 0.0))
    pb["Calf_R"].rotation_quaternion = Quaternion((0.995, 0.10, 0.0, 0.0))

    hips = Vector(pose.get("hips", (0.0, 0.0, 0.0)))
    pb["Hips"].location = xq_anims._rest_rot(arm, "Hips").inverted() @ hips
    if pose.get("hipsrot"):
        pb["Hips"].rotation_quaternion = xq_anims._local_rot(arm, "Hips", pose["hipsrot"])

    spine = pose.get("spine", [])
    half = [(ax, deg * 0.5) for ax, deg in spine]
    pb["Spine_01"].rotation_quaternion = xq_anims._local_rot(arm, "Spine_01", half)
    pb["Spine_02"].rotation_quaternion = xq_anims._local_rot(arm, "Spine_02", half)
    pb["Chest"].rotation_quaternion = xq_anims._local_rot(arm, "Chest", pose.get("chest", []))

    for side in ("L", "R"):
        cl = pose.get(f"clav{side}")
        if cl:
            pb[f"Clavicle_{side}"].rotation_quaternion = xq_anims._local_rot(arm, f"Clavicle_{side}", cl)

    head = pose.get("head", [])
    pb["Neck"].rotation_quaternion = xq_anims._local_rot(arm, "Neck", [(a, d * 0.4) for a, d in head])
    pb["Head"].rotation_quaternion = xq_anims._local_rot(arm, "Head", [(a, d * 0.6) for a, d in head])

    bpy.context.view_layer.update()
    D_chest = arm.pose.bones["Chest"].matrix @ arm.data.bones["Chest"].matrix_local.inverted()
    Dq_chest = D_chest.to_quaternion()
    D_hips = arm.pose.bones["Hips"].matrix @ arm.data.bones["Hips"].matrix_local.inverted()
    Dq_hips = D_hips.to_quaternion()

    resolved = _resolve_left(pose)
    for side in ("R", "L"):
        p, d, n = resolved[f"h{side}"]
        e = ctrls[f"IK_Hand_{side}"]
        e.location = D_chest @ Vector(p)
        e.rotation_quaternion = Dq_chest @ xq_anims._hand_target_rot(arm, side, d, n)
        ctrls[f"Pole_Arm_{side}"].location = D_chest @ Vector(pose.get(f"pole_{side}", xq_anims.POLE_ARM_REST[side]))
        ah = pose.get(f"ah{side}")
        if ah is not None:
            e.location = Vector(ah[0])
            e.rotation_quaternion = Dq_chest @ xq_anims._hand_target_rot(arm, side, ah[1], ah[2])
        if f"apole_{side}" in pose:
            ctrls[f"Pole_Arm_{side}"].location = Vector(pose[f"apole_{side}"])

    # Feet & knees: when `air_w > 0`, blend smoothly into hips-relative space so legs flip/spin cleanly!
    air_w = max(0.0, min(1.0, float(pose.get("air_w", 0.0))))
    for side, sx in (("L", 1), ("R", -1)):
        e = ctrls[f"IK_Foot_{side}"]
        f_raw = Vector(pose.get(f"f{side}", xq_anims.REST_FEET[side]))
        lp_raw = Vector(pose.get(f"lpole_{side}", (sx * 0.14, -0.70, 0.55)))
        if air_w > 1e-4:
            f_pos = f_raw.lerp(D_hips @ f_raw, air_w)
            lp_pos = lp_raw.lerp(D_hips @ lp_raw, air_w)
        else:
            f_pos, lp_pos = f_raw, lp_raw
        e.location = f_pos
        ctrls[f"Pole_Leg_{side}"].location = lp_pos

        rf = pose.get(f"rf{side}")
        q_local = xq_common.quat_from_axes(rf) if rf else Quaternion()
        q_grounded = q_local @ xq_anims._rest_rot(arm, f"Foot_{side}")
        if air_w > 1e-4:
            q_air = Dq_hips @ q_grounded
            e.rotation_quaternion = q_grounded.slerp(q_air, air_w)
        else:
            e.rotation_quaternion = q_grounded

    # Finger curl (0.0 = open palm for weapon tosses/beckons, 1.0 = tight fist)
    for side in ("L", "R"):
        g = pose.get(f"grip{side}", pose.get("grip", 1.0))
        for finger, steps in xq_anims.GRIP_CURL.items():
            n = 3 if finger != "Pinky" else 2
            for i in range(1, n + 1):
                bn = f"{finger}_0{i}_{side}"
                scaled = [(ax, deg * g * (1.0 if i == 1 or finger != "Thumb" else 0.6)) for ax, deg in steps]
                pb[bn].rotation_quaternion = xq_anims._local_rot(arm, bn, scaled, mirror=(side == "R"))

    # Weapon socket tricks: local spin (rx, ry, rz) & world-space airborne toss offset!
    has_ws = any(k in pose for k in ("wsR_rot", "wsL_rot", "wsR_off", "wsL_off"))
    if has_ws:
        bpy.context.view_layer.update()
        for side in ("R", "L"):
            rot_deg = pose.get(f"ws{side}_rot")
            off_w = pose.get(f"ws{side}_off")
            ws_pb = pb[f"WeaponSocket_{side}"]
            if rot_deg:
                rx, ry, rz = rot_deg
                ws_pb.rotation_quaternion = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_quaternion()
            if off_w:
                hand_pb = pb[f"Hand_{side}"]
                hand_rest = arm.data.bones[f"Hand_{side}"].matrix_local
                ws_rest = arm.data.bones[f"WeaponSocket_{side}"].matrix_local
                # Rest-aligned parent matrix of WeaponSocket in armature space
                M_ws_base = hand_pb.matrix @ (hand_rest.inverted() @ ws_rest)
                ws_pb.location = M_ws_base.to_3x3().inverted() @ Vector(off_w)

    # Exact 2-pass weapon-grip lock for two-handed holds (disabled when right weapon is tossed/spinning!)
    lgl = pose.get("left_grip_local")
    if lgl is not None and not pose.get("wsR_off"):
        bpy.context.view_layer.update()
        ws_pose = arm.pose.bones["WeaponSocket_R"]
        ws_data = arm.data.bones["WeaponSocket_R"]
        D_ws = ws_pose.matrix @ ws_data.matrix_local.inverted()
        M_weapon = D_ws @ Matrix.Translation(ws_data.head_local)
        p_grip = M_weapon @ Vector(lgl)
        w_dir = (M_weapon.to_3x3() @ Vector((0.0, -1.0, 0.0))).normalized()
        w_palm = (M_weapon.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
        qL = xq_anims._hand_target_rot(arm, "L", w_dir, w_palm)
        eL = ctrls["IK_Hand_L"]
        eL.rotation_quaternion = qL
        eL.location = p_grip
        bpy.context.view_layer.update()
        actual_wsL = arm.pose.bones["WeaponSocket_L"].head
        eL.location = eL.location + (p_grip - actual_wsL)
        bpy.context.view_layer.update()


def _bake_sampled_clip(arm, ctrls, action_name: str, length: int, keys: list[tuple[int, dict]],
                       cyclic: bool) -> tuple[bpy.types.Action, dict]:
    scn = bpy.context.scene
    xq_anims._clear_anim([arm, *ctrls.values()])
    xq_anims.set_constraints_enabled(arm, True)

    max_stretch = 0.0
    max_stretch_info = ""
    min_foot_z = 99.0
    recs = []
    for frame, pose in keys:
        apply_pose_ext(arm, ctrls, pose)
        recs.append((frame, xq_smooth.record(arm, ctrls)))
    # Take the single-frame jerks out of the sampled choreography (xq_smooth).
    for frame, fr in enumerate(xq_smooth.densify(arm, ctrls, action_name, length, recs, cyclic=cyclic,
                                                 sigma=1.0 if cyclic else 1.7, lags=False)):
        xq_smooth.apply(arm, ctrls, fr, shoulders=False)
        for side in ("L", "R"):
            sh = arm.pose.bones[f"UpperArm_{side}"].head
            tgt = ctrls[f"IK_Hand_{side}"].location
            ratio = (tgt - sh).length / 0.52
            if ratio > max_stretch:
                max_stretch = ratio
                max_stretch_info = f"f{frame}:{side}"
            fz = ctrls[f"IK_Foot_{side}"].location.z
            if fz < min_foot_z:
                min_foot_z = fz
        xq_anims._key_all(arm, ctrls, frame)

    scn.frame_start, scn.frame_end = 0, length
    xq_common.deselect_all()
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    xq_anims._select_pose_bones(arm, True)
    bpy.ops.nla.bake(frame_start=0, frame_end=length, step=1, only_selected=False,
                     visual_keying=True, clear_constraints=False, clear_parents=False,
                     use_current_action=False, bake_types={"POSE"})
    bpy.ops.object.mode_set(mode="OBJECT")

    act = arm.animation_data.action
    xq_smooth.despike(arm, act)
    old = bpy.data.actions.get(action_name)
    if old is not None and old != act:
        bpy.data.actions.remove(old)
    act.name = action_name
    act.use_fake_user = True
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, length
    act.use_cyclic = cyclic
    return act, dict(max_arm_stretch=round(max_stretch, 3), worst=max_stretch_info, min_foot_z=round(min_foot_z, 3))


# ══════════════════════════════════════════════════════════════════════════════
#  PER-PIECE VIGOROUS RPG IDLE LOOPS (210 frames = 3.50s, C1 cyclic, non-linear!)
# ══════════════════════════════════════════════════════════════════════════════

def idle_pose(piece: str, u: float) -> dict:
    """Vigorous, asymmetric, living RPG combat idle pose for `piece` at phase `u in [0, 1]`."""
    th1 = TAU * u
    b1 = math.sin(th1)
    br2 = _breath_wave(u, 2.0)
    br2_lag = _breath_wave(u, 2.0, -0.55)
    bnc3 = _bounce_wave(u, 3.0)
    bnc4 = _bounce_wave(u, 4.0)
    gl1 = _alert_glance(u, 1.0, 0.35, crisp=2.6)
    gl2 = _alert_glance(u, 2.0, 0.70, crisp=2.2)

    if piece == "general":
        # Commanding warlord vitality: brisk authoritative chest swell, crisp alert head scan, weighted spear settle!
        sway = 0.028 * gl1
        hR = (
            V(-0.16 + 0.014 * gl1, -0.24 - 0.012 * br2_lag, 1.08 + 0.020 * br2_lag),
            V(0.64 + 0.045 * gl1, -0.34, 0.69 + 0.038 * br2_lag).normalized(),
            V(0.74, 0.36, -0.56).normalized(),
        )
        return dict(
            hips=(sway, 0.02 - 0.008 * br2, -0.055 - 0.015 * br2),
            hipsrot=[("Z", -10.0 - 3.8 * gl1), ("Y", 2.4 * gl1)],
            spine=[("X", 3.5 + 2.4 * br2)],
            chest=[("Z", -8.0 - 4.2 * gl1), ("X", -3.4 * br2)],
            clavL=[("Z", 3.4 * br2_lag)], clavR=[("Z", -3.4 * br2_lag)],
            head=[("Z", 16.0 + 11.0 * gl1 + 3.0 * gl2), ("X", 1.5 + 2.6 * br2_lag)],
            hR=hR, left_grip=0.30,
            fL=(0.20, -0.14, 0.09), fR=(-0.18, 0.14, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -16.0)],
            pole_R=(-0.56, 0.35, 0.96), pole_L=(0.56, 0.28, 1.02),
            lpole_L=(0.24, -0.70, 0.55), lpole_R=(-0.22, -0.70, 0.55),
            gripR=1.0, gripL=1.0,
        )

    if piece == "advisor":
        # Coiled hyper-alert shinobi: springy 3x predator crouch bounce, darting sharp glances, live wrist glint!
        coil = 0.024 * bnc3
        sway = 0.034 * gl1
        hR = (
            V(-0.26 + 0.018 * gl1, -0.20 - 0.020 * bnc3, 1.06 + 0.022 * br2_lag),
            V(-0.22 + 0.065 * gl2, -0.82, -0.52 + 0.065 * bnc3).normalized(),
            V(0.95, -0.20, 0.22).normalized(),
        )
        hL = palm_L(
            (0.24 + 0.018 * gl1, -0.28 - 0.016 * bnc3, 1.32 + 0.024 * br2_lag),
            d=(-0.22 + 0.05 * gl2, -0.68, 0.70 + 0.04 * bnc3), n=(0.75, -0.45, -0.48),
        )
        return dict(
            hips=(sway, 0.02 - 0.016 * bnc3, -0.130 - coil),
            hipsrot=[("Z", -22.0 - 4.8 * gl1), ("Y", -3.2 * gl1)],
            spine=[("X", 12.0 + 3.0 * bnc3)],
            chest=[("Z", -12.0 - 4.5 * gl1), ("X", -2.4 * br2)],
            clavL=[("Z", 2.8 * bnc3)], clavR=[("Z", -2.8 * bnc3)],
            head=[("Z", 32.0 + 10.5 * gl2), ("X", -6.0 + 2.6 * bnc3)],
            hR=hR, hL=hL,
            fL=(0.18, -0.22, 0.09), fR=(-0.19, 0.20, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -32.0)],
            pole_R=(-0.56, 0.48, 1.06), pole_L=(0.54, 0.22, 1.04),
            lpole_L=(0.22, -0.72, 0.50), lpole_R=(-0.28, -0.64, 0.50),
            gripR=1.0, gripL=0.22,
        )

    if piece == "elephant":
        # Razor-ready zen ronin: crisp alert eye-snaps across horizon, agile springy knee readiness, taut bow grip!
        sway = 0.024 * gl1
        hL = (
            V(0.36 + 0.016 * gl1, -0.26 - 0.014 * br2_lag, 1.14 + 0.022 * br2_lag),
            V(0.34 + 0.045 * gl1, -0.36, 0.87 + 0.032 * br2_lag).normalized(),
            V(0.32, -0.90, -0.28).normalized(),
        )
        hR = fist_R((-0.26 + 0.014 * gl1, -0.06 + 0.016 * br2, 1.02 + 0.018 * br2_lag), fwd=0.18 + 0.06 * br2)
        return dict(
            hips=(sway, 0.02 - 0.008 * br2, -0.060 - 0.016 * br2),
            hipsrot=[("Z", -14.0 - 3.6 * gl1)],
            spine=[("X", 3.0 + 2.0 * br2)],
            chest=[("Z", -10.0 - 4.2 * gl1), ("X", -2.8 * br2)],
            clavL=[("Z", 2.8 * br2_lag)], clavR=[("Z", -2.8 * br2_lag)],
            head=[("Z", 22.0 + 13.5 * gl1), ("X", 3.5 + 3.0 * gl2)],
            hR=hR, hL=hL,
            fL=(0.18, -0.16, 0.09), fR=(-0.17, 0.18, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.52, 0.44, 0.98), pole_L=(0.58, 0.34, 1.00),
            lpole_L=(0.20, -0.70, 0.55), lpole_R=(-0.22, -0.68, 0.55),
            gripR=0.52, gripL=1.0,
        )

    if piece == "horse":
        # Electric 4x boxer-rhythm agile dragoon bounce — spring-loaded, itching to strike!
        sway = 0.038 * gl1
        hR = (
            V(-0.14 + 0.020 * gl1, -0.14 - 0.020 * bnc4, 1.15 + 0.028 * bnc4),
            V(0.72 + 0.06 * gl2, -0.64, 0.26 + 0.075 * bnc4).normalized(),
            V(0.66, 0.72, -0.20).normalized(),
        )
        return dict(
            hips=(sway, -0.02 - 0.018 * bnc4, -0.105 - 0.032 * bnc4),
            hipsrot=[("Z", -22.0 - 5.5 * gl1), ("Y", 3.8 * gl1)],
            spine=[("X", 11.0 + 3.4 * bnc4)],
            chest=[("Z", -20.0 - 5.2 * gl1), ("X", -2.8 * bnc4)],
            clavL=[("Z", 3.6 * bnc4)], clavR=[("Z", -3.6 * bnc4)],
            head=[("Z", 40.0 + 9.5 * gl2), ("X", -5.0 + 3.2 * bnc4)],
            hR=hR, left_grip=0.28,
            fL=(0.17, -0.22, 0.09), fR=(-0.16, 0.20, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.46, 1.04), pole_L=(0.54, 0.26, 1.00),
            lpole_L=(0.18, -0.72, 0.52), lpole_R=(-0.22, -0.66, 0.52),
            gripR=1.0, gripL=1.0,
        )

    if piece == "chariot":
        # Explosive heavy titan breathing: sharp powerful inhale heave + heavy iron settle!
        heave = _breath_wave(u, 1.0)
        heave_lag = _breath_wave(u, 1.0, -0.45)
        sway = 0.020 * gl1
        hR = (
            V(-0.14 + 0.012 * gl1, -0.14 - 0.010 * heave_lag, 1.22 - 0.024 * heave_lag),
            V(0.74 + 0.032 * gl1, -0.65, -0.18 - 0.055 * heave_lag).normalized(),
            V(0.65, 0.74, 0.16).normalized(),
        )
        return dict(
            hips=(sway, 0.02 - 0.010 * heave, -0.118 - 0.022 * heave),
            hipsrot=[("Z", -20.0 - 3.0 * gl1), ("Y", 2.2 * gl1)],
            spine=[("X", 10.0 + 4.2 * heave)],
            chest=[("Z", -20.0 - 3.6 * gl1), ("X", -4.8 * heave)],
            clavL=[("Z", 6.2 * heave_lag)], clavR=[("Z", -6.2 * heave_lag)],
            head=[("Z", 38.0 + 7.5 * gl1), ("X", -4.0 + 3.4 * heave_lag)],
            hR=hR, left_grip_local=(0.0, -0.28, 0.0),
            fL=(0.25, -0.16, 0.09), fR=(-0.24, 0.16, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.60, 0.42, 1.06), pole_L=(0.56, 0.26, 1.04),
            lpole_L=(0.30, -0.70, 0.52), lpole_R=(-0.30, -0.70, 0.52),
            gripR=1.0, gripL=1.0,
        )

    if piece == "cannon":
        # Funky, energetic rogue demolitionist groove — snappy hip bounce, cheeky head-bob & quick aim snaps!
        sway = 0.042 * gl1
        scan = 0.14 * gl1
        hR = (
            V(-0.10 + 0.018 * gl1, -0.14 - 0.014 * bnc3, 1.24 + 0.024 * bnc3),
            V(0.58 + scan, -0.78, 0.22 + 0.06 * bnc3).normalized(),
            V(0.80, 0.60, 0.0).normalized(),
        )
        return dict(
            hips=(sway - 0.015, 0.04 - 0.012 * bnc3, -0.075 - 0.022 * bnc3),
            hipsrot=[("Z", -18.0 - 5.2 * gl1), ("Y", 3.8 * gl1)],
            spine=[("X", 2.0 + 2.4 * bnc3)],
            chest=[("Z", -18.0 - 6.2 * gl1), ("X", -3.0 * bnc3)],
            clavL=[("Z", 3.2 * bnc3)], clavR=[("Z", -3.2 * bnc3)],
            head=[("Z", 34.0 + 13.5 * gl1), ("X", 1.5 + 3.4 * bnc3), ("Y", -4.5 * gl1)],
            hR=hR, left_grip_local=(0.0, -0.24, -0.095),
            fL=(0.20, -0.18, 0.09), fR=(-0.19, 0.18, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.44, 0.98), pole_L=(0.50, 0.24, 0.92),
            lpole_L=(0.24, -0.70, 0.55), lpole_R=(-0.24, -0.68, 0.55),
            gripR=1.0, gripL=1.0,
        )

    if piece == "soldier":
        # Crisp spring-loaded martial infantry readiness — brisk breathing, sharp alert blade & stance tension!
        sway = 0.026 * gl1
        hR = (
            V(-0.22 + 0.015 * gl1, -0.32 - 0.016 * bnc3, 1.20 + 0.022 * br2_lag),
            V(0.24 + 0.05 * gl2, -0.68, 0.69 + 0.048 * br2_lag).normalized(),
            V(0.92, 0.26, -0.26).normalized(),
        )
        hL = fist_L((0.20 + 0.014 * gl1, -0.28 - 0.014 * bnc3, 1.22 + 0.020 * br2_lag), fwd=0.22 + 0.05 * bnc3)
        return dict(
            hips=(sway, 0.02 - 0.010 * bnc3, -0.082 - 0.018 * bnc3),
            hipsrot=[("Z", -10.0 - 3.6 * gl1)],
            spine=[("X", 7.0 + 2.4 * bnc3)],
            chest=[("Z", -10.0 - 4.2 * gl1), ("X", -2.4 * br2)],
            clavL=[("Z", 2.8 * br2_lag)], clavR=[("Z", -2.8 * br2_lag)],
            head=[("Z", 18.0 + 9.5 * gl2), ("X", -2.0 + 2.2 * bnc3)],
            hR=hR, hL=hL,
            fL=(0.17, -0.16, 0.09), fR=(-0.16, 0.17, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -18.0)],
            pole_R=(-0.54, 0.42, 0.98), pole_L=(0.50, 0.34, 1.00),
            lpole_L=(0.18, -0.70, 0.55), lpole_R=(-0.18, -0.68, 0.55),
            gripR=1.0, gripL=0.88,
        )

    if piece == "queen":
        # Vivacious aristocratic poise: fluid double-wave hip & wrist elegance + imperious sharp chin-turns!
        sway = 0.036 * b1 + 0.010 * math.sin(2.0 * th1)
        hR = (
            V(-0.30 + 0.018 * b1, -0.18 - 0.016 * br2_lag, 1.08 + 0.024 * br2_lag),
            V(-0.38 + 0.065 * gl1, -0.62, -0.68 + 0.05 * br2_lag).normalized(),
            V(0.85, -0.45, -0.26).normalized(),
        )
        hL = palm_L(
            (0.28 + 0.024 * b1, -0.16 - 0.016 * br2_lag, 1.20 + 0.028 * br2_lag),
            d=(0.45 + 0.06 * gl1, -0.52, 0.72 + 0.05 * br2_lag), n=(-0.45, -0.82, -0.35),
        )
        return dict(
            hips=(sway + 0.015, 0.01 - 0.008 * br2, -0.045 - 0.014 * br2),
            hipsrot=[("Z", -16.0 - 5.2 * gl1), ("Y", -3.0 - 3.2 * b1)],
            spine=[("X", 2.0 + 2.0 * br2)],
            chest=[("Z", -10.0 - 4.8 * gl1), ("X", -2.5 - 3.0 * br2)],
            clavL=[("Z", 3.6 * br2_lag)], clavR=[("Z", -3.6 * br2_lag)],
            head=[("Z", 24.0 + 11.5 * gl1), ("X", -4.0 + 2.8 * br2_lag), ("Y", 4.0 * b1)],
            hR=hR, hL=hL,
            fL=(0.15, -0.16, 0.09), fR=(-0.16, 0.16, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -26.0)],
            pole_R=(-0.58, 0.42, 1.08), pole_L=(0.56, 0.34, 1.06),
            lpole_L=(0.18, -0.70, 0.56), lpole_R=(-0.22, -0.66, 0.56),
            gripR=1.0, gripL=0.18,
        )

    raise ValueError(f"Unknown piece: {piece}")


# ══════════════════════════════════════════════════════════════════════════════
#  8 VIGOROUS AAA RPG ARCHETYPE CINEMATIC INTROS (180 frames = 3.00s -> Idle[0])
# ══════════════════════════════════════════════════════════════════════════════

def intro_segments(piece: str) -> list[tuple]:
    end_pose = idle_pose(piece, 0.0)

    # ── 1. GENERAL [Imperious Warlord]: Snappy Pivot, 720-deg Blur Spin, Stomp & Double-Taunt ──
    if piece == "general":
        p_back = dict(
            hips=(0.0, 0.02, -0.03), hipsrot=[("Z", 155.0)], spine=[("X", -2.0)],
            chest=[("Z", 14.0)], head=[("Z", -58.0), ("X", -2.0)],
            hR=(V(-0.26, -0.18, 1.12), V(-0.06, -0.08, 0.99).normalized(), V(1, 0, 0)),
            hL=fist_L((0.26, -0.04, 1.00)),
            fL=(-0.16, 0.14, 0.09), fR=(0.16, -0.14, 0.09),
            rfL=[("Z", 155.0)], rfR=[("Z", 145.0)],
            pole_R=(-0.56, 0.38, 1.00), pole_L=(0.56, 0.36, 1.00),
            lpole_L=(-0.22, 0.68, 0.55), lpole_R=(0.24, 0.66, 0.55),
            gripR=1.0, gripL=0.75,
        )
        # Brief coiled turn-load (living start — zero dead statue!)
        p_back_coil = dict(
            p_back,
            hips=(0.01, 0.02, -0.08), hipsrot=[("Z", 162.0)],
            chest=[("Z", 18.0)], head=[("Z", -64.0), ("X", -4.0)],
        )
        p_pivot_mid = dict(
            hips=(0.0, 0.01, -0.06), hipsrot=[("Z", 62.0)], spine=[("X", 4.0)],
            chest=[("Z", -14.0)], head=[("Z", -44.0), ("X", -2.0)],
            hR=(V(-0.28, -0.22, 1.18), V(-0.04, -0.12, 0.99).normalized(), V(1, 0, 0)),
            hL=palm_L((0.36, -0.14, 1.18), d=(0.60, -0.45, 0.66), n=(-0.4, -0.8, -0.4)),
            fL=(0.08, -0.20, 0.16), fR=(-0.08, 0.16, 0.09),
            rfL=[("Z", 55.0)], rfR=[("Z", 60.0)],
            pole_R=(-0.56, 0.36, 1.00), pole_L=(0.56, 0.32, 1.02),
            lpole_L=(0.62, -0.26, 0.55), lpole_R=(0.58, -0.08, 0.55),
            gripR=1.0, gripL=0.18,
        )
        # Snaps front into blazing 720-deg one-handed War Spear blur-spin!
        p_face_spin = dict(
            hips=(-0.02, 0.00, -0.06), hipsrot=[("Z", -16.0)], spine=[("X", -3.0)],
            chest=[("Z", -12.0)], clavR=[("Z", -8.0)], head=[("Z", 24.0), ("X", -4.0)],
            hR=(V(-0.32, -0.24, 1.24), V(0.06, -0.14, 0.99).normalized(), V(1, 0, 0)),
            hL=palm_L((0.36, -0.14, 1.22), d=(0.62, -0.38, 0.68), n=(-0.3, -0.8, -0.5)),
            fL=(0.20, -0.18, 0.09), fR=(-0.18, 0.16, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -18.0)],
            pole_R=(-0.58, 0.32, 1.08), pole_L=(0.58, 0.30, 1.04),
            lpole_L=(0.24, -0.70, 0.55), lpole_R=(-0.22, -0.68, 0.55),
            gripR=0.85, gripL=0.15,
            wsR_rot=(720.0, 0.0, 0.0),
        )
        # Sharp high-knee chamber loading the thunderous stomp!
        p_chamber = dict(
            p_face_spin,
            hips=(-0.03, 0.02, -0.01), spine=[("X", -8.0)], clavR=[("Z", -14.0)],
            hR=(V(-0.32, -0.22, 1.46), V(0.08, -0.16, 0.98).normalized(), V(1, 0, 0)),
            fL=(0.23, -0.26, 0.29), rfL=[("Z", 14.0), ("X", 22.0)],
            lpole_L=(0.28, -0.76, 0.64),
        )
        # EXPLOSIVE 10-frame grounded Earth-Plant Stomp & Spear Slam!
        p_stomp = dict(
            hips=(-0.02, -0.06, -0.24), hipsrot=[("Z", -18.0)], spine=[("X", 18.0)],
            chest=[("Z", -14.0)], head=[("Z", 28.0), ("X", -14.0)],
            hR=(V(-0.28, -0.24, 1.02), V(-0.04, -0.08, 0.99).normalized(), V(1, 0, 0)),
            hL=palm_L((0.36, -0.26, 1.12), d=(0.35, -0.78, 0.52), n=(-0.2, -0.7, -0.68)),
            fL=(0.23, -0.28, 0.09), fR=(-0.19, 0.18, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.58, 0.36, 0.98), pole_L=(0.56, 0.30, 1.02),
            lpole_L=(0.28, -0.74, 0.44), lpole_R=(-0.24, -0.68, 0.46),
            gripR=1.0, gripL=0.15,
            wsR_rot=(720.0, 0.0, 0.0),
        )
        # Elastic rebound into tall imperious double-flick beckon!
        p_beckon_open = dict(
            hips=(-0.01, -0.01, -0.04), hipsrot=[("Z", -14.0)], spine=[("X", -3.0)],
            chest=[("Z", -10.0)], head=[("Z", 22.0), ("X", -6.0)],
            hR=(V(-0.28, -0.22, 1.06), V(-0.04, -0.08, 0.99).normalized(), V(1, 0, 0)),
            hL=palm_L((0.26, -0.38, 1.32), d=(0.12, -0.94, 0.32), n=(0.0, 0.32, 0.95)),
            fL=(0.22, -0.22, 0.09), fR=(-0.19, 0.16, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -18.0)],
            pole_R=(-0.58, 0.36, 0.98), pole_L=(0.54, 0.22, 1.04),
            lpole_L=(0.26, -0.70, 0.54), lpole_R=(-0.24, -0.68, 0.54),
            gripR=1.0, gripL=0.05,
            wsR_rot=(720.0, 0.0, 0.0),
        )
        p_beckon_curl = dict(
            p_beckon_open,
            hips=(-0.01, 0.00, -0.06),
            head=[("Z", 22.0), ("X", -10.0)],
            hL=palm_L((0.22, -0.30, 1.36), d=(0.06, -0.70, 0.71), n=(0.0, 0.70, 0.71)),
            gripL=0.88,
        )
        # Snappy 360-deg palm-spin hoist slapping the War Spear into two hands!
        p_hoist_snap = dict(
            hips=(0.01, 0.00, -0.10), hipsrot=[("Z", -16.0)], spine=[("X", 6.0)],
            chest=[("Z", -12.0)], head=[("Z", 24.0), ("X", 0.0)],
            hR=(V(-0.18, -0.24, 1.12), V(0.56, -0.34, 0.75).normalized(), V(0.78, 0.34, -0.52).normalized()),
            left_grip=0.30,
            fL=(0.20, -0.16, 0.09), fR=(-0.18, 0.14, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -16.0)],
            pole_R=(-0.56, 0.36, 0.96), pole_L=(0.56, 0.28, 1.02),
            lpole_L=(0.24, -0.70, 0.54), lpole_R=(-0.22, -0.70, 0.54),
            gripR=1.0, gripL=1.0,
            wsR_rot=(1080.0, 0.0, 0.0),
        )
        # Crisp intimidating warlord spear thrust-check forward!
        p_thrust_check = dict(
            p_hoist_snap,
            hips=(0.02, -0.07, -0.14), hipsrot=[("Z", 2.0)], spine=[("X", 12.0)],
            chest=[("Z", 6.0)], head=[("Z", -8.0), ("X", -4.0)],
            hR=(V(-0.15, -0.20, 1.14), V(0.66, -0.64, 0.39).normalized(), V(0.68, 0.66, -0.32).normalized()),
            left_grip=0.28,
            fL=(0.21, -0.24, 0.09),
        )
        p_end_aligned = dict(end_pose, wsR_rot=(1080.0, 0.0, 0.0))
        return [
            (0, p_back),
            (10, p_back_coil, {"ease": "smooth", "overlap": 0.06}),
            (24, p_pivot_mid, {"ease": "out_cubic", "overlap": 0.11}),
            (40, p_face_spin, {"ease": "slash", "arc_R": (-0.08, -0.06, 0.08), "overlap": 0.12}),
            (50, p_chamber, {"ease": "anticipation", "overlap": 0.10}),
            (60, p_stomp, {"ease": "impact", "squash": 0.04, "overlap": 0.08}),
            (74, p_beckon_open, {"ease": "rebound", "overlap": 0.11}),
            (86, p_beckon_curl, {"ease": "slash", "overlap": 0.08}),
            (96, p_beckon_open, {"ease": "spring", "overlap": 0.08}),
            (108, p_beckon_curl, {"ease": "slash", "overlap": 0.08}),
            (128, p_hoist_snap, {"ease": "whip", "arc_R": (0.06, -0.08, 0.10), "squash": 0.04, "overlap": 0.12}),
            (142, p_thrust_check, {"ease": "slash", "lock_shaft": 0.28, "overlap": 0.10}),
            (154, p_thrust_check, {"ease": "smooth", "lock_shaft": 0.28, "overlap": 0.04}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "spring", "lock_shaft": 0.30, "overlap": 0.10}),
        ]

    # ── 2. ADVISOR [Phantom Shinobi]: Ballistic Backflip, 1080-deg Toss & Blistering X-Slash Combo ──
    if piece == "advisor":
        p_crouch = dict(
            hips=(0.02, 0.04, -0.28), hipsrot=[("Z", -26.0)], spine=[("X", 28.0)],
            chest=[("Z", -14.0)], head=[("Z", 36.0), ("X", -18.0)],
            hR=(V(-0.26, 0.02, 1.04), V(-0.18, 0.72, -0.67).normalized(), V(1, 0, 0)),
            hL=palm_L((0.12, -0.32, 1.12), d=(-0.15, -0.5, 0.85), n=(0.8, -0.4, 0.4)),
            fL=(0.18, -0.28, 0.09), fR=(-0.20, 0.24, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -34.0)],
            pole_R=(-0.56, 0.52, 1.12), pole_L=(0.48, 0.20, 1.00),
            lpole_L=(0.24, -0.74, 0.44), lpole_R=(-0.32, -0.60, 0.44),
            gripR=1.0, gripL=0.20,
        )
        p_coil_dip = dict(p_crouch, hips=(0.02, 0.05, -0.33), spine=[("X", 34.0)])
        # Ballistic rocket backflip (+1.02m) with dramatic apex hang (`out_quart`) + 720-deg Jian spin!
        p_flip_mid = dict(
            hips=(0.0, 0.02, 1.02), hipsrot=[("X", -180.0), ("Z", -12.0)], spine=[("X", 36.0)],
            chest=[("Z", 0.0)], head=[("Z", 10.0), ("X", 22.0)],
            hR=(V(-0.34, -0.20, 1.24), V(-0.35, -0.70, 0.62).normalized(), V(0.9, -0.3, -0.3)),
            hL=palm_L((0.34, -0.20, 1.24), d=(0.35, -0.70, 0.62), n=(-0.9, -0.3, -0.3)),
            air_w=1.0,
            fL=(0.16, -0.28, 0.48), fR=(-0.16, -0.22, 0.44),
            rfL=[("X", 38.0)], rfR=[("X", 38.0)],
            pole_R=(-0.58, 0.34, 1.14), pole_L=(0.58, 0.34, 1.14),
            lpole_L=(0.24, -0.82, 0.68), lpole_R=(-0.24, -0.82, 0.68),
            gripR=1.0, gripL=0.18,
            wsR_rot=(360.0, 0.0, 0.0),
        )
        # Gravity-accelerated drop straight into razor 3-point shinobi landing squash!
        p_land = dict(
            hips=(0.0, -0.04, -0.32), hipsrot=[("X", -360.0), ("Z", -20.0)], spine=[("X", 34.0)],
            chest=[("Z", -12.0)], head=[("Z", 30.0), ("X", -22.0)],
            hR=(V(-0.30, 0.04, 1.06), V(-0.25, 0.72, -0.64).normalized(), V(1, 0, 0)),
            hL=palm_L((0.18, -0.32, 1.06), d=(0.0, -0.65, -0.76), n=(0.0, -0.76, 0.65)),
            air_w=0.0,
            fL=(0.18, -0.30, 0.09), fR=(-0.22, 0.26, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -36.0)],
            pole_R=(-0.58, 0.50, 1.14), pole_L=(0.52, 0.24, 1.04),
            lpole_L=(0.24, -0.76, 0.42), lpole_R=(-0.34, -0.60, 0.42),
            gripR=1.0, gripL=0.12,
            wsR_rot=(720.0, 0.0, 0.0),
        )
        p_land_rebound = dict(p_land, hips=(0.01, -0.03, -0.25), spine=[("X", 26.0)])
        # Lightning upward spring flicking Jian +0.92m spinning 1080 deg while flashing Kuji hand seal!
        p_toss_peak = dict(
            hips=(-0.03, 0.0, -0.03), hipsrot=[("X", -360.0), ("Z", 14.0)], spine=[("X", -5.0)],
            chest=[("Z", 14.0)], head=[("Z", -22.0), ("X", -24.0)],
            hR=palm_R((-0.20, -0.34, 1.38), d=(0.0, -0.5, 0.86), n=(0.8, -0.4, 0.4)),
            hL=palm_L((0.08, -0.32, 1.38), d=(-0.15, -0.25, 0.96), n=(0.8, -0.5, 0.3)),
            fL=(0.16, -0.20, 0.09), fR=(-0.20, 0.16, 0.09),
            rfL=[("Z", 10.0)], rfR=[("Z", -26.0)],
            pole_R=(-0.54, 0.28, 1.06), pole_L=(0.48, 0.20, 1.06),
            gripR=0.05, gripL=0.18,
            wsR_off=(0.04, -0.26, 0.92), wsR_rot=(1080.0, 0.0, 0.0),
        )
        # Agile side-step feint under the spinning sword!
        p_feint_step = dict(
            p_toss_peak,
            hips=(0.06, -0.02, -0.10), hipsrot=[("X", -360.0), ("Z", -16.0)],
            chest=[("Z", -12.0)], head=[("Z", 24.0), ("X", -20.0)],
            fL=(0.24, -0.24, 0.09), fR=(-0.14, 0.20, 0.09),
            wsR_off=(-0.02, -0.24, 0.72), wsR_rot=(1440.0, 0.0, 0.0),
        )
        # HIT 1: Blinding 10-frame diagonal catch-slash right-to-left!
        p_slash_1 = dict(
            hips=(0.03, -0.06, -0.18), hipsrot=[("X", -360.0), ("Z", 28.0)], spine=[("X", 16.0)],
            chest=[("Z", 28.0)], head=[("Z", -48.0), ("X", -6.0)],
            hR=(V(0.08, -0.36, 1.24), V(0.86, -0.44, 0.26).normalized(), V(0.25, 0.80, 0.54).normalized()),
            hL=palm_L((0.34, -0.06, 1.20), d=(0.55, -0.4, 0.72), n=(-0.4, -0.8, -0.4)),
            fL=(0.18, -0.26, 0.09), fR=(-0.19, 0.20, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -30.0)],
            pole_R=(-0.48, 0.24, 1.02), pole_L=(0.56, 0.34, 1.04),
            gripR=1.0, gripL=0.20,
            wsR_off=(0.0, 0.0, 0.0), wsR_rot=(1440.0, 0.0, 0.0),
        )
        # HIT 2: Lightning 12-frame reverse-grip backhand X-slash left-to-right + 360-deg wrist flip!
        p_slash_2 = dict(
            hips=(-0.03, -0.06, -0.20), hipsrot=[("X", -360.0), ("Z", -34.0)], spine=[("X", 18.0)],
            chest=[("Z", -26.0)], head=[("Z", 52.0), ("X", -10.0)],
            hR=(V(-0.34, -0.20, 1.12), V(-0.62, -0.68, -0.39).normalized(), V(0.88, -0.42, 0.22).normalized()),
            hL=palm_L((0.26, -0.34, 1.32), d=(-0.20, -0.78, 0.59), n=(0.75, -0.45, -0.48)),
            fL=(0.20, -0.28, 0.09), fR=(-0.22, 0.22, 0.09),
            rfL=[("Z", 10.0)], rfR=[("Z", -36.0)],
            pole_R=(-0.58, 0.44, 1.08), pole_L=(0.54, 0.22, 1.06),
            gripR=1.0, gripL=0.20,
            wsR_rot=(1800.0, 0.0, 0.0),
        )
        p_slash_2_settle = dict(p_slash_2, hips=(-0.02, -0.04, -0.15), head=[("Z", 46.0), ("X", -6.0)])
        p_end_aligned = dict(
            end_pose,
            hipsrot=[("X", -360.0), ("Z", -22.0)],
            wsR_rot=(1800.0, 0.0, 0.0),
        )
        return [
            (0, p_crouch),
            (9, p_coil_dip, {"ease": "smooth", "overlap": 0.04}),
            (29, p_flip_mid, {"ease": "out_quart", "jump_h": 0.16, "overlap": 0.06}),
            (46, p_land, {"ease": "in_cubic", "jump_h": 0.10, "squash": 0.05, "overlap": 0.06}),
            (56, p_land_rebound, {"ease": "rebound", "overlap": 0.08}),
            (72, p_toss_peak, {"ease": "out_quart", "arc_R": (-0.08, -0.10, 0.12), "overlap": 0.12}),
            (88, p_feint_step, {"ease": "whip", "overlap": 0.12}),
            (99, p_slash_1, {"ease": "slash", "arc_R": (-0.06, -0.10, 0.05), "squash": 0.04, "overlap": 0.12}),
            (113, p_slash_2, {"ease": "slash", "arc_R": (-0.12, -0.12, 0.06), "squash": 0.04, "overlap": 0.12}),
            (136, p_slash_2_settle, {"ease": "rebound", "overlap": 0.08}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "spring", "overlap": 0.10}),
        ]

    # ── 3. ELEPHANT [Agile Ronin Archer]: Crisp Brim-Flick, 720-deg Roll, Full-Draw & 2-Target Snap ──
    if piece == "elephant":
        p_shadow = dict(
            hips=(0.01, 0.02, -0.03), hipsrot=[("Z", -10.0)], spine=[("X", 2.0)],
            chest=[("Z", -6.0)], head=[("Z", 14.0), ("X", 18.0)],
            hL=(V(0.36, -0.22, 1.10), V(0.28, -0.28, 0.92).normalized(), V(0.28, -0.94, -0.18).normalized()),
            hR=(V(-0.18, -0.22, 1.60), V(0.62, 0.38, -0.68).normalized(), V(0.72, -0.58, 0.38).normalized()),
            fL=(0.15, -0.06, 0.09), fR=(-0.15, 0.08, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -16.0)],
            pole_R=(-0.48, -0.16, 1.32), pole_L=(0.58, 0.34, 1.00),
            gripR=0.58, gripL=1.0,
        )
        p_shadow_dip = dict(p_shadow, hips=(0.01, 0.02, -0.06), head=[("Z", 16.0), ("X", 22.0)])
        # Crisp brim-flick + snappy foot-slide + rapid 720-deg Ivory Warbow wrist roll!
        p_brim_roll = dict(
            hips=(0.0, 0.02, -0.12), hipsrot=[("Z", -28.0)], spine=[("X", 6.0)],
            chest=[("Z", -18.0)], head=[("Z", 44.0), ("X", -4.0)],
            hL=(V(0.34, -0.34, 1.24), V(0.06, -0.24, 0.97).normalized(), V(0.24, -0.95, -0.18).normalized()),
            hR=fist_R((-0.20, 0.08, 1.60), fwd=-0.55),
            fL=(0.18, -0.24, 0.09), fR=(-0.21, 0.26, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -38.0)],
            pole_R=(-0.50, 0.24, 1.42), pole_L=(0.56, 0.20, 1.08),
            lpole_L=(0.22, -0.74, 0.48), lpole_R=(-0.26, -0.64, 0.48),
            gripR=0.78, gripL=0.72,
            wsL_rot=(720.0, 0.0, 0.0),
        )
        # Swift sweeping Kyudo overhead raise (Uchiokoshi) nocking arrow cleanly!
        p_kyudo_raise = dict(
            hips=(-0.01, 0.02, -0.05), hipsrot=[("Z", -28.0)], spine=[("X", -5.0), ("Z", -8.0)],
            chest=[("Z", -20.0)], clavL=[("Z", 8.0)], clavR=[("Z", -6.0)],
            head=[("Z", 54.0), ("X", -12.0)],
            hL=(V(0.26, -0.36, 1.62), V(-0.34, -0.22, 0.91).normalized(), V(0.25, -0.95, -0.16).normalized()),
            hR=(V(-0.08, -0.22, 1.62), V(0.45, -0.82, 0.35).normalized(), V(0.85, 0.45, -0.25).normalized()),
            fL=(0.18, -0.24, 0.09), fR=(-0.21, 0.26, 0.09),
            rfL=[("Z", 10.0)], rfR=[("Z", -38.0)],
            pole_R=(-0.52, 0.22, 1.44), pole_L=(0.54, 0.06, 1.38),
            lpole_L=(0.22, -0.72, 0.52), lpole_R=(-0.26, -0.64, 0.52),
            gripR=0.88, gripL=1.0,
            wsL_rot=(720.0, 0.0, 0.0),
        )
        # Explosive athletic drop into taut Full-Draw V!
        p_full_draw = dict(
            hips=(-0.02, 0.03, -0.14), hipsrot=[("Z", -28.0)], spine=[("X", 4.0), ("Z", -12.0)],
            chest=[("Z", -24.0)], clavR=[("Z", -6.0)], clavL=[("Z", 4.0)],
            head=[("Z", 62.0), ("X", 0.0)],
            hL=(V(0.30, -0.40, 1.42), V(-0.48, -0.20, 0.85).normalized(), V(0.25, -0.95, -0.16).normalized()),
            hR=(V(-0.12, -0.02, 1.49), V(0.28, -0.95, 0.06).normalized(), V(0.95, 0.28, 0.0).normalized()),
            fL=(0.18, -0.28, 0.09), fR=(-0.21, 0.26, 0.09),
            rfL=[("Z", 10.0)], rfR=[("Z", -38.0)],
            pole_R=(-0.54, 0.52, 1.44), pole_L=(0.56, 0.02, 1.24),
            lpole_L=(0.22, -0.74, 0.48), lpole_R=(-0.26, -0.64, 0.48),
            gripR=0.92, gripL=1.0,
            wsL_rot=(720.0, 0.0, 0.0),
        )
        # Rapid Sniper Target-Acquire #1 (snaps right!) & #2 (snaps left!)
        p_snap_right = dict(
            p_full_draw,
            hips=(-0.03, 0.03, -0.12), hipsrot=[("Z", -38.0)],
            chest=[("Z", -28.0)], head=[("Z", 68.0), ("X", -2.0)],
        )
        p_snap_left = dict(
            p_full_draw,
            hips=(0.02, 0.02, -0.12), hipsrot=[("Z", -8.0)],
            chest=[("Z", -8.0)], head=[("Z", 36.0), ("X", 2.0)],
        )
        # Crisp bow-settle 360-deg flourish as arrow eases down
        p_settle_spin = dict(
            end_pose,
            hips=(0.01, 0.02, -0.09),
            wsL_rot=(1080.0, 0.0, 0.0),
        )
        p_end_aligned = dict(end_pose, wsL_rot=(1080.0, 0.0, 0.0))
        return [
            (0, p_shadow),
            (11, p_shadow_dip, {"ease": "smooth", "overlap": 0.05}),
            (32, p_brim_roll, {"ease": "whip", "arc_R": (-0.08, 0.06, 0.06), "squash": 0.03, "overlap": 0.12}),
            (54, p_kyudo_raise, {"ease": "whip", "arc_L": (0.06, -0.08, 0.10), "overlap": 0.11}),
            (78, p_full_draw, {"ease": "slash", "squash": 0.04, "overlap": 0.11}),
            (92, p_snap_right, {"ease": "slash", "overlap": 0.10}),
            (108, p_snap_left, {"ease": "slash", "overlap": 0.10}),
            (122, p_full_draw, {"ease": "spring", "overlap": 0.09}),
            (148, p_settle_spin, {"ease": "whip", "arc_L": (0.04, -0.06, 0.06), "overlap": 0.11}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "rebound", "overlap": 0.08}),
        ]

    # ── 4. HORSE [Kinetic Dragoon]: Ballistic Tornado, Blistering 720-deg Fig-8 & Double Jab-Lunge ──
    if piece == "horse":
        p_coil = dict(
            hips=(0.02, -0.04, -0.28), hipsrot=[("Z", -24.0)], spine=[("X", 30.0)],
            chest=[("Z", -18.0)], head=[("Z", 38.0), ("X", -22.0)],
            hR=(V(-0.24, -0.10, 1.06), V(-0.24, 0.72, -0.65).normalized(), V(1, 0, 0)),
            hL=fist_L((0.24, -0.22, 1.08), fwd=0.4),
            fL=(0.18, -0.32, 0.09), fR=(-0.18, 0.26, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -30.0)],
            pole_R=(-0.58, 0.50, 1.12), pole_L=(0.52, 0.26, 1.04),
            lpole_L=(0.22, -0.76, 0.42), lpole_R=(-0.28, -0.62, 0.44),
            gripR=1.0, gripL=0.90,
        )
        p_coil_load = dict(p_coil, hips=(0.02, -0.05, -0.33), spine=[("X", 35.0)])
        # Rocket-launch +0.98m tornado corkscrew (`out_quart` hang!) + 1080-deg helicopter spear blur!
        p_tornado_mid = dict(
            hips=(0.0, -0.02, 0.98), hipsrot=[("Z", 156.0), ("Y", 14.0)], spine=[("X", -6.0)],
            chest=[("Z", 16.0)], clavR=[("Z", -12.0)], head=[("Z", -18.0), ("X", -10.0)],
            hR=(V(-0.18, -0.14, 1.70), V(0.18, -0.96, 0.20).normalized(), V(0.95, 0.18, -0.24).normalized()),
            hL=palm_L((0.36, -0.08, 1.18), d=(0.65, -0.35, 0.68), n=(-0.4, -0.8, -0.4)),
            air_w=1.0,
            fL=(0.22, -0.34, 0.44), fR=(-0.20, 0.24, 0.24),
            rfL=[("X", 28.0)], rfR=[("X", 40.0)],
            pole_R=(-0.50, 0.18, 1.38), pole_L=(0.56, 0.34, 1.04),
            lpole_L=(0.26, -0.80, 0.64), lpole_R=(-0.24, -0.66, 0.52),
            gripR=1.0, gripL=0.22,
            wsR_rot=(0.0, 0.0, 540.0),
        )
        # Ballistic slam into low skidding split-lunge stop!
        p_skid_lunge = dict(
            hips=(0.02, -0.09, -0.30), hipsrot=[("Z", 334.0)], spine=[("X", 24.0)],
            chest=[("Z", -26.0)], head=[("Z", 50.0), ("X", -16.0)],
            hR=(V(-0.22, -0.14, 1.12), V(0.72, -0.64, 0.26).normalized(), V(0.66, 0.72, -0.20).normalized()),
            hL=fist_L((0.28, -0.24, 1.12)),
            air_w=0.0,
            fL=(0.20, -0.36, 0.09), fR=(-0.20, 0.28, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -36.0)],
            pole_R=(-0.58, 0.38, 1.06), pole_L=(0.54, 0.26, 1.02),
            lpole_L=(0.22, -0.78, 0.42), lpole_R=(-0.26, -0.62, 0.44),
            gripR=1.0, gripL=1.0,
            wsR_rot=(0.0, 0.0, 1080.0),
        )
        # Pops upright ripping a blistering 720-deg figure-8 spear flourish + boxer foot-switch!
        p_fig8_step = dict(
            hips=(-0.06, 0.0, -0.06), hipsrot=[("Z", 356.0)], spine=[("X", 5.0)],
            chest=[("Z", 16.0)], head=[("Z", -20.0), ("X", -4.0)],
            hR=(V(-0.18, -0.24, 1.24), V(0.42, -0.74, 0.52).normalized(), V(0.84, 0.48, -0.25).normalized()),
            hL=palm_L((0.32, -0.18, 1.22), d=(0.5, -0.5, 0.7), n=(-0.4, -0.8, -0.4)),
            fL=(0.14, -0.16, 0.09), fR=(-0.22, 0.12, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.56, 0.34, 1.06), pole_L=(0.54, 0.26, 1.04),
            gripR=1.0, gripL=0.20,
            wsR_rot=(720.0, 0.0, 1080.0),
        )
        # Rapid lightning jab-feint #1!
        p_jab_1 = dict(
            hips=(0.01, -0.12, -0.16), hipsrot=[("Z", 336.0)], spine=[("X", 16.0)],
            chest=[("Z", -18.0)], head=[("Z", 42.0), ("X", -10.0)],
            hR=(V(-0.12, -0.26, 1.26), V(0.76, -0.62, 0.18).normalized(), V(0.62, 0.76, -0.14).normalized()),
            left_grip=0.28,
            fL=(0.19, -0.34, 0.09), fR=(-0.18, 0.24, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -32.0)],
            pole_R=(-0.54, 0.42, 1.06), pole_L=(0.54, 0.24, 1.04),
            gripR=1.0, gripL=1.0,
            wsR_rot=(720.0, 0.0, 1080.0),
        )
        # Agile pull-back coil + 360-deg spear whip before explosive lunge point #2!
        p_pull_spin = dict(
            hips=(-0.03, 0.04, -0.14), hipsrot=[("Z", 322.0)], spine=[("X", 8.0)],
            chest=[("Z", -30.0)], head=[("Z", 56.0), ("X", -6.0)],
            hR=(V(-0.20, -0.06, 1.22), V(0.66, -0.68, 0.32).normalized(), V(0.68, 0.68, -0.26).normalized()),
            hL=fist_L((0.24, -0.24, 1.22)),
            fL=(0.16, -0.20, 0.09), fR=(-0.20, 0.22, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -34.0)],
            pole_R=(-0.58, 0.46, 1.06), pole_L=(0.54, 0.26, 1.04),
            gripR=1.0, gripL=0.90,
            wsR_rot=(1080.0, 0.0, 1080.0),
        )
        # Explosive Dragoon Lunge Point #2!
        p_point = dict(
            hips=(-0.01, -0.12, -0.20), hipsrot=[("Z", 332.0)], spine=[("X", 20.0)],
            chest=[("Z", -24.0)], head=[("Z", 50.0), ("X", -12.0)],
            hR=(V(-0.14, -0.14, 1.22), V(0.80, -0.58, 0.14).normalized(), V(0.58, 0.80, -0.10).normalized()),
            left_grip=0.28,
            fL=(0.18, -0.38, 0.09), fR=(-0.18, 0.26, 0.09),
            rfL=[("Z", 4.0)], rfR=[("Z", -36.0)],
            pole_R=(-0.54, 0.44, 1.04), pole_L=(0.54, 0.24, 1.04),
            lpole_L=(0.20, -0.78, 0.44), lpole_R=(-0.24, -0.64, 0.46),
            gripR=1.0, gripL=1.0,
            wsR_rot=(1080.0, 0.0, 1080.0),
        )
        p_point_bounce = dict(p_point, hips=(-0.01, -0.10, -0.15))
        p_end_aligned = dict(
            end_pose,
            hipsrot=[("Z", 338.0)],  # 338 == -22 deg exact!
            wsR_rot=(1080.0, 0.0, 1080.0),
        )
        return [
            (0, p_coil),
            (8, p_coil_load, {"ease": "smooth", "overlap": 0.04}),
            (30, p_tornado_mid, {"ease": "out_quart", "jump_h": 0.14, "overlap": 0.06}),
            (48, p_skid_lunge, {"ease": "in_cubic", "jump_h": 0.10, "squash": 0.05, "overlap": 0.06}),
            (68, p_fig8_step, {"ease": "whip", "arc_R": (-0.08, -0.08, 0.10), "overlap": 0.12}),
            (80, p_jab_1, {"ease": "slash", "squash": 0.03, "overlap": 0.11}),
            (96, p_pull_spin, {"ease": "whip", "arc_R": (-0.06, 0.06, 0.08), "overlap": 0.12}),
            (110, p_point, {"ease": "slash", "squash": 0.04, "overlap": 0.11}),
            (132, p_point_bounce, {"ease": "rebound", "lock_shaft": 0.28, "overlap": 0.07}),
            (156, p_end_aligned, {"ease": "whip", "jump_h": 0.22, "squash": 0.04, "lock_shaft": 0.28, "overlap": 0.09}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "rebound", "lock_shaft": 0.28, "overlap": 0.05}),
        ]

    # ── 5. CHARIOT [Siege Juggernaut]: Heavy Stomp, Explosive Cleave & Earth-Shattering Anvil Slam ──
    if piece == "chariot":
        p_back_sh = dict(
            hips=(0.03, 0.36, -0.05), hipsrot=[("Z", -16.0)], spine=[("X", -2.0)],
            chest=[("Z", -8.0)], head=[("Z", 22.0), ("X", 4.0)],
            hR=(V(-0.22, -0.22, 1.38), V(-0.24, 0.88, 0.41).normalized(), V(0.95, 0.26, -0.14).normalized()),
            hL=fist_L((0.26, -0.04, 1.02)),
            fL=(0.24, 0.26, 0.09), fR=(-0.24, 0.44, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.44, -0.10, 1.02), pole_L=(0.56, 0.38, 0.98),
            lpole_L=(0.28, -0.30, 0.54), lpole_R=(-0.28, -0.18, 0.54),
            gripR=1.0, gripL=0.85,
        )
        p_step1_lift = dict(
            hips=(-0.04, 0.22, -0.02), hipsrot=[("Z", -10.0), ("Y", -5.0)], spine=[("X", 4.0)],
            chest=[("Z", -4.0)], head=[("Z", 14.0), ("X", 2.0)],
            hR=(V(-0.22, -0.22, 1.38), V(-0.24, 0.88, 0.41).normalized(), V(0.95, 0.26, -0.14).normalized()),
            hL=fist_L((0.28, -0.10, 1.08)),
            fL=(0.25, 0.00, 0.30), fR=(-0.24, 0.44, 0.09),
            rfL=[("Z", 18.0), ("X", 18.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.44, -0.10, 1.02), pole_L=(0.56, 0.36, 1.00),
            lpole_L=(0.30, -0.60, 0.64), lpole_R=(-0.28, -0.20, 0.54),
            gripR=1.0, gripL=0.90,
        )
        # 10-frame THUNDEROUS left-boot stomp!
        p_step1_stomp = dict(
            hips=(0.02, 0.04, -0.22), hipsrot=[("Z", -22.0)], spine=[("X", 14.0)],
            chest=[("Z", -14.0)], head=[("Z", 32.0), ("X", -8.0)],
            hR=(V(-0.22, -0.22, 1.34), V(-0.24, 0.88, 0.41).normalized(), V(0.95, 0.26, -0.14).normalized()),
            hL=fist_L((0.26, -0.16, 1.08)),
            fL=(0.25, -0.18, 0.09), fR=(-0.24, 0.44, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.44, -0.10, 1.02), pole_L=(0.56, 0.32, 1.02),
            lpole_L=(0.30, -0.72, 0.44), lpole_R=(-0.28, -0.24, 0.48),
            gripR=1.0, gripL=0.95,
        )
        # Deep coiled 180-deg torso wind-up loading colossal iron torque!
        p_wind = dict(
            hips=(-0.04, 0.02, -0.16), hipsrot=[("Z", -46.0)], spine=[("X", 14.0)],
            chest=[("Z", -34.0)], head=[("Z", 66.0), ("X", -8.0)],
            hR=(V(-0.18, -0.10, 1.24), V(0.62, -0.68, 0.39).normalized(), V(0.64, 0.70, -0.32).normalized()),
            left_grip=0.28,
            fL=(0.25, -0.16, 0.09), fR=(-0.24, 0.16, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -26.0)],
            pole_R=(-0.60, 0.36, 1.12), pole_L=(0.54, 0.24, 1.10),
            lpole_L=(0.30, -0.70, 0.50), lpole_R=(-0.30, -0.66, 0.50),
            gripR=1.0, gripL=1.0,
        )
        # 12-frame VIOLENT grounded horizontal power cleave!
        p_cleave_mid = dict(
            hips=(0.04, -0.04, -0.10), hipsrot=[("Z", 26.0)], spine=[("X", 4.0)],
            chest=[("Z", 30.0)], clavR=[("Z", -8.0)], head=[("Z", -46.0), ("X", -4.0)],
            hR=(V(-0.08, -0.28, 1.38), V(0.84, -0.52, 0.16).normalized(), V(0.48, 0.84, -0.25).normalized()),
            left_grip=0.28,
            fL=(0.25, -0.18, 0.09), fR=(-0.24, 0.16, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.58, 0.26, 1.20), pole_L=(0.56, 0.22, 1.20),
            lpole_L=(0.32, -0.70, 0.52), lpole_R=(-0.30, -0.68, 0.52),
            gripR=1.0, gripL=1.0,
        )
        # High overhead momentum carry preparing the crushing Anvil Slam!
        p_raise_high = dict(
            hips=(0.00, 0.02, -0.02), hipsrot=[("Z", -16.0)], spine=[("X", -10.0)],
            chest=[("Z", -14.0)], clavR=[("Z", -12.0)], clavL=[("Z", 12.0)],
            head=[("Z", 26.0), ("X", -16.0)],
            hR=(V(-0.14, -0.22, 1.62), V(0.56, -0.54, 0.63).normalized(), V(0.68, 0.68, -0.28).normalized()),
            left_grip=0.28,
            fL=(0.25, -0.18, 0.09), fR=(-0.24, 0.16, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.58, 0.22, 1.34), pole_L=(0.56, 0.20, 1.34),
            lpole_L=(0.32, -0.70, 0.55), lpole_R=(-0.30, -0.68, 0.55),
            gripR=1.0, gripL=1.0,
        )
        # 12-frame EARTH-SHATTERING Anvil Slam!
        p_anvil = dict(
            hips=(0.00, -0.05, -0.28), hipsrot=[("Z", -20.0)], spine=[("X", 26.0)],
            chest=[("Z", -20.0)], head=[("Z", 38.0), ("X", -18.0)],
            hR=(V(-0.14, -0.12, 1.18), V(0.74, -0.60, -0.30).normalized(), V(0.62, 0.74, 0.26).normalized()),
            left_grip=0.28,
            fL=(0.26, -0.20, 0.09), fR=(-0.25, 0.18, 0.09),
            rfL=[("Z", 20.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.60, 0.42, 1.08), pole_L=(0.56, 0.28, 1.06),
            lpole_L=(0.34, -0.72, 0.42), lpole_R=(-0.34, -0.72, 0.42),
            gripR=1.0, gripL=1.0,
        )
        p_anvil_heave = dict(
            p_anvil,
            hips=(0.00, -0.03, -0.20),
            spine=[("X", 18.0)],
            clavL=[("Z", 6.0)], clavR=[("Z", -6.0)],
        )
        return [
            (0, p_back_sh),
            (16, p_step1_lift, {"ease": "anticipation", "overlap": 0.10}),
            (26, p_step1_stomp, {"ease": "impact", "squash": 0.05, "overlap": 0.08}),
            (50, p_wind, {"ease": "whip", "arc_R": (-0.10, -0.08, 0.16), "overlap": 0.12}),
            (64, p_wind, {"ease": "smooth", "lock_shaft": 0.28, "overlap": 0.04}),
            (76, p_cleave_mid, {"ease": "slash", "lock_shaft": 0.28, "squash": 0.04, "overlap": 0.12}),
            (92, p_raise_high, {"ease": "out_cubic", "lock_shaft": 0.28, "overlap": 0.11}),
            (104, p_anvil, {"ease": "impact", "lock_shaft": 0.28, "squash": 0.06, "overlap": 0.09}),
            (134, p_anvil_heave, {"ease": "rebound", "lock_shaft": 0.28, "overlap": 0.08}),
            (INTRO_FRAMES, end_pose, {"ease": "spring", "lock_shaft": 0.28, "overlap": 0.10}),
        ]

    # ── 6. CANNON [Swagger Gunner]: Ballistic One-Handed RPG Flip, Snappy Whip-Aims & Recoil Gag ──
    if piece == "cannon":
        fg = (0.0, -0.24, -0.095)
        p_swag = dict(
            hips=(-0.05, 0.02, -0.04), hipsrot=[("Z", -16.0), ("Y", 6.0)], spine=[("X", -3.0)],
            chest=[("Z", -6.0)], head=[("Z", 20.0), ("X", 4.0), ("Y", -6.0)],
            hR=(V(-0.28, -0.10, 1.06), V(-0.08, -0.72, -0.69).normalized(), V(1, 0, 0)),
            hL=fist_L((0.26, -0.02, 1.04)),
            fL=(0.18, -0.12, 0.09), fR=(-0.18, 0.14, 0.09),
            rfL=[("Z", 16.0)], rfR=[("Z", -20.0)],
            pole_R=(-0.58, 0.44, 1.02), pole_L=(0.56, 0.28, 1.06),
            gripR=1.0, gripL=0.72,
        )
        p_hip_bump = dict(p_swag, hips=(-0.07, 0.03, -0.11), hipsrot=[("Z", -22.0), ("Y", 9.0)])
        # Ballistic rocket flip of the heavy Dragon-RPG (+0.78m with dramatic apex hang!)
        p_toss_up = dict(
            hips=(-0.02, 0.02, -0.04), hipsrot=[("Z", -14.0), ("Y", 3.0)], spine=[("X", -8.0)],
            chest=[("Z", -8.0)], head=[("Z", 20.0), ("X", -26.0), ("Y", -4.0)],
            hR=palm_R((-0.22, -0.22, 1.52), d=(0.0, -0.4, 0.92), n=(0.8, -0.4, 0.4)),
            hL=palm_L((0.26, -0.24, 1.36), d=(0.2, -0.5, 0.84), n=(-0.8, -0.4, 0.4)),
            fL=(0.20, -0.18, 0.09), fR=(-0.19, 0.18, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -24.0)],
            pole_R=(-0.54, 0.30, 1.14), pole_L=(0.54, 0.24, 1.10),
            gripR=0.05, gripL=0.15,
            wsR_off=(0.06, -0.18, 0.78), wsR_rot=(180.0, 0.0, 0.0),
        )
        # Gravity catch slamming the Dragon-RPG onto his shoulder with bouncy knee-dip!
        p_shoulder_catch = dict(
            hips=(0.0, 0.05, -0.22), hipsrot=[("Z", -18.0)], spine=[("X", 10.0)],
            chest=[("Z", -18.0)], clavR=[("Z", -8.0)], head=[("Z", 34.0), ("X", 4.0), ("Y", -8.0)],
            hR=(V(-0.10, -0.16, 1.44), V(0.60, -0.79, 0.12).normalized(), V(0.80, 0.60, 0.0).normalized()),
            left_grip_local=fg,
            fL=(0.20, -0.22, 0.09), fR=(-0.20, 0.20, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.34, 1.12), pole_L=(0.48, 0.16, 1.08),
            lpole_L=(0.24, -0.74, 0.44), lpole_R=(-0.24, -0.66, 0.44),
            gripR=1.0, gripL=1.0,
            wsR_off=(0.0, 0.0, 0.0), wsR_rot=(360.0, 0.0, 0.0),
        )
        p_catch_pop = dict(p_shoulder_catch, hips=(0.01, 0.03, -0.07), spine=[("X", 2.0)])
        # Snappy rogue whip-aim LEFT!
        p_sweep_left = dict(
            hips=(0.04, 0.01, -0.11), hipsrot=[("Z", 18.0), ("Y", -4.0)], spine=[("X", 3.0)],
            chest=[("Z", 14.0)], clavR=[("Z", -6.0)], head=[("Z", -24.0), ("X", 4.0), ("Y", -6.0)],
            hR=(V(-0.10, -0.16, 1.44), V(0.56, -0.82, 0.14).normalized(), V(0.82, 0.56, 0.0).normalized()),
            left_grip_local=fg,
            fL=(0.20, -0.20, 0.09), fR=(-0.20, 0.20, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.34, 1.12), pole_L=(0.48, 0.16, 1.08),
            gripR=1.0, gripL=1.0,
            wsR_rot=(360.0, 0.0, 0.0),
        )
        # Snappy whip-aim RIGHT!
        p_sweep_right = dict(
            hips=(-0.04, 0.04, -0.12), hipsrot=[("Z", -38.0), ("Y", 4.0)], spine=[("X", 5.0)],
            chest=[("Z", -28.0)], clavR=[("Z", -6.0)], head=[("Z", 56.0), ("X", 4.0), ("Y", -6.0)],
            hR=(V(-0.10, -0.16, 1.44), V(0.62, -0.78, 0.10).normalized(), V(0.78, 0.62, 0.0).normalized()),
            left_grip_local=fg,
            fL=(0.20, -0.20, 0.09), fR=(-0.20, 0.20, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.34, 1.12), pole_L=(0.48, 0.16, 1.08),
            gripR=1.0, gripL=1.0,
            wsR_rot=(360.0, 0.0, 0.0),
        )
        # Dead-center optic scope lock + playful cheeky "boom" recoil kick pantomime!
        p_lock = dict(
            hips=(0.00, 0.04, -0.09), hipsrot=[("Z", -18.0)], spine=[("X", 3.0)],
            chest=[("Z", -18.0)], clavR=[("Z", -6.0)], head=[("Z", 34.0), ("X", 5.0), ("Y", -7.0)],
            hR=(V(-0.10, -0.16, 1.44), V(0.60, -0.79, 0.12).normalized(), V(0.80, 0.60, 0.0).normalized()),
            left_grip_local=fg,
            fL=(0.20, -0.20, 0.09), fR=(-0.20, 0.20, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.56, 0.34, 1.12), pole_L=(0.48, 0.16, 1.08),
            gripR=1.0, gripL=1.0,
            wsR_rot=(360.0, 0.0, 0.0),
        )
        p_recoil_gag = dict(
            p_lock,
            hips=(-0.02, 0.10, -0.13), spine=[("X", -10.0)],
            hR=(V(-0.10, -0.10, 1.48), V(0.58, -0.74, 0.34).normalized(), V(0.80, 0.56, -0.22).normalized()),
            head=[("Z", 32.0), ("X", -8.0), ("Y", -10.0)],
        )
        p_end_aligned = dict(end_pose, wsR_rot=(360.0, 0.0, 0.0))
        return [
            (0, p_swag),
            (12, p_hip_bump, {"ease": "anticipation", "overlap": 0.08}),
            (34, p_toss_up, {"ease": "out_quart", "arc_R": (-0.06, -0.08, 0.10), "overlap": 0.11}),
            (49, p_shoulder_catch, {"ease": "in_cubic", "squash": 0.05, "overlap": 0.09}),
            (62, p_catch_pop, {"ease": "rebound", "lock_shaft": fg, "overlap": 0.08}),
            (78, p_sweep_left, {"ease": "slash", "lock_shaft": fg, "overlap": 0.12}),
            (94, p_sweep_right, {"ease": "slash", "lock_shaft": fg, "overlap": 0.12}),
            (108, p_lock, {"ease": "spring", "lock_shaft": fg, "overlap": 0.10}),
            (120, p_recoil_gag, {"ease": "slash", "lock_shaft": fg, "overlap": 0.10}),
            (142, p_lock, {"ease": "rebound", "lock_shaft": fg, "overlap": 0.08}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "spring", "lock_shaft": fg, "overlap": 0.10}),
        ]

    # ── 7. SOLDIER [Disciplined Iaido]: 10f Flash Draw-Cut, Counter-Slash Combo & 720-deg Salute ──
    if piece == "soldier":
        p_iaido_ready = dict(
            hips=(0.0, 0.02, -0.04), hipsrot=[("Z", -16.0)], spine=[("X", 2.0)],
            chest=[("Z", -10.0)], head=[("Z", 24.0), ("X", 2.0)],
            hR=(V(0.06, -0.24, 1.04), V(0.45, 0.62, -0.64).normalized(), V(0.85, -0.45, 0.26).normalized()),
            hL=fist_L((0.20, -0.14, 1.04)),
            fL=(0.13, -0.04, 0.09), fR=(-0.13, 0.04, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -16.0)],
            pole_R=(-0.48, 0.34, 1.00), pole_L=(0.50, 0.36, 1.00),
            gripR=1.0, gripL=0.92,
        )
        p_iai_coil = dict(p_iaido_ready, hips=(0.0, 0.03, -0.13), hipsrot=[("Z", -24.0)], spine=[("X", 10.0)])
        # HIT 1: 10-FRAME BLINDING IAI-NUKI QUICK-DRAW STEP-LUNGE CUT!
        p_iai_cut = dict(
            hips=(0.02, -0.09, -0.24), hipsrot=[("Z", 30.0)], spine=[("X", 20.0)],
            chest=[("Z", 28.0)], head=[("Z", -50.0), ("X", -12.0)],
            hR=(V(-0.34, -0.26, 1.18), V(-0.78, -0.60, 0.16).normalized(), V(0.20, -0.42, -0.88).normalized()),
            hL=fist_L((0.26, 0.08, 1.08), fwd=-0.4),
            fL=(0.18, -0.38, 0.09), fR=(-0.18, 0.26, 0.09),
            rfL=[("Z", 6.0)], rfR=[("Z", -26.0)],
            pole_R=(-0.56, 0.30, 1.04), pole_L=(0.54, 0.44, 1.04),
            lpole_L=(0.22, -0.78, 0.44), lpole_R=(-0.22, -0.64, 0.46),
            gripR=1.0, gripL=0.90,
        )
        p_iai_tension = dict(p_iai_cut, hips=(0.02, -0.08, -0.21))
        # HIT 2: 12-FRAME BLISTERING REVERSE DIAGONAL COUNTER-SLASH!
        p_counter_slash = dict(
            hips=(-0.02, -0.06, -0.18), hipsrot=[("Z", -32.0)], spine=[("X", 14.0)],
            chest=[("Z", -26.0)], head=[("Z", 52.0), ("X", -8.0)],
            hR=(V(0.08, -0.34, 1.34), V(0.76, -0.54, 0.36).normalized(), V(0.32, 0.78, 0.54).normalized()),
            hL=fist_L((0.26, -0.22, 1.18), fwd=0.25),
            fL=(0.17, -0.24, 0.09), fR=(-0.18, 0.22, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -24.0)],
            pole_R=(-0.48, 0.24, 1.08), pole_L=(0.54, 0.34, 1.02),
            lpole_L=(0.20, -0.74, 0.48), lpole_R=(-0.22, -0.66, 0.48),
            gripR=1.0, gripL=0.92,
        )
        # Blazing 720-deg wrist-spin snapping dead-vertical into Wushu Blade Salute!
        p_salute = dict(
            hips=(0.00, 0.01, -0.05), hipsrot=[("Z", -10.0)], spine=[("X", 1.0)],
            chest=[("Z", -6.0)], head=[("Z", 14.0), ("X", -2.0)],
            hR=(V(-0.08, -0.36, 1.24), V(0.06, -0.14, 0.99).normalized(), V(1, 0, 0)),
            hL=palm_L((0.06, -0.34, 1.22), d=(-0.45, -0.25, 0.86), n=(0.8, -0.4, 0.4)),
            fL=(0.15, -0.12, 0.09), fR=(-0.15, 0.14, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -16.0)],
            pole_R=(-0.50, 0.30, 0.98), pole_L=(0.48, 0.28, 0.98),
            gripR=1.0, gripL=0.10,
            wsR_rot=(720.0, 0.0, 0.0),
        )
        p_salute_nod = dict(p_salute, head=[("Z", 14.0), ("X", 8.0)])
        # Crisp 14-frame razor 360-deg Chiburi blade-dust whip-flick!
        p_chiburi = dict(
            hips=(-0.02, 0.02, -0.11), hipsrot=[("Z", -16.0)], spine=[("X", 8.0)],
            chest=[("Z", -14.0)], head=[("Z", 24.0), ("X", -2.0)],
            hR=(V(-0.34, -0.20, 1.08), V(-0.56, -0.46, -0.69).normalized(), V(0.80, -0.45, -0.38).normalized()),
            hL=fist_L((0.20, -0.28, 1.22), fwd=0.22),
            fL=(0.17, -0.16, 0.09), fR=(-0.16, 0.17, 0.09),
            rfL=[("Z", 8.0)], rfR=[("Z", -18.0)],
            pole_R=(-0.56, 0.42, 1.00), pole_L=(0.50, 0.34, 1.00),
            gripR=1.0, gripL=0.88,
            wsR_rot=(1080.0, 0.0, 0.0),
        )
        p_chiburi_settle = dict(p_chiburi, hips=(-0.01, 0.02, -0.07))
        p_end_aligned = dict(end_pose, wsR_rot=(1080.0, 0.0, 0.0))
        return [
            (0, p_iaido_ready),
            (12, p_iai_coil, {"ease": "anticipation", "overlap": 0.06}),
            (22, p_iai_cut, {"ease": "slash", "arc_R": (0.04, -0.16, 0.08), "squash": 0.04, "overlap": 0.12}),
            (36, p_iai_tension, {"ease": "rebound", "overlap": 0.05}),
            (48, p_counter_slash, {"ease": "slash", "arc_R": (-0.10, -0.14, 0.10), "squash": 0.03, "overlap": 0.12}),
            (70, p_salute, {"ease": "whip", "arc_R": (-0.06, -0.08, 0.08), "overlap": 0.11}),
            (92, p_salute_nod, {"ease": "spring", "overlap": 0.07}),
            (106, p_chiburi, {"ease": "slash", "arc_R": (-0.10, -0.04, 0.06), "squash": 0.03, "overlap": 0.12}),
            (128, p_chiburi_settle, {"ease": "rebound", "overlap": 0.07}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "spring", "arc_R": (-0.06, -0.08, 0.06), "overlap": 0.10}),
        ]

    # ── 8. QUEEN [Ethereal Valkyrie]: Soaring Levitation Swirl, Sweeping Orbiting Blade & Razor Decree ──
    if piece == "queen":
        p_turn = dict(
            hips=(0.03, 0.02, -0.02), hipsrot=[("Z", -36.0), ("Y", -3.0)], spine=[("X", -2.0)],
            chest=[("Z", -22.0), ("X", -3.0)], head=[("Z", 54.0), ("X", -5.0), ("Y", 4.0)],
            hR=(V(-0.28, 0.02, 1.06), V(-0.20, 0.42, -0.88).normalized(), V(0.95, 0.25, -0.18).normalized()),
            hL=palm_L((0.14, -0.22, 1.30), d=(-0.32, -0.42, 0.85), n=(0.45, -0.82, -0.35)),
            fL=(0.14, -0.14, 0.09), fR=(-0.18, 0.18, 0.09),
            rfL=[("Z", 18.0)], rfR=[("Z", -42.0)],
            pole_R=(-0.58, 0.46, 1.08), pole_L=(0.48, 0.26, 1.02),
            gripR=1.0, gripL=0.14,
        )
        p_turn_flick = dict(p_turn, hips=(0.04, 0.02, -0.05), hipsrot=[("Z", -42.0), ("Y", -4.0)])
        # Soaring ballistic levitation swirl (`out_quart` rise to +0.68m!) launching the Chainblade into orbit!
        p_levitate_1 = dict(
            hips=(0.0, 0.0, 0.68), hipsrot=[("Z", 124.0), ("Y", -5.0)], spine=[("X", -10.0)],
            chest=[("Z", 14.0), ("X", -6.0)], clavL=[("Z", 10.0)], clavR=[("Z", -10.0)],
            head=[("Z", -18.0), ("X", -8.0)],
            hR=palm_R((-0.34, -0.26, 1.44), d=(-0.6, -0.5, 0.62), n=(0.4, -0.8, -0.4)),
            hL=palm_L((0.36, -0.18, 1.38), d=(0.65, -0.45, 0.62), n=(-0.4, -0.8, -0.4)),
            air_w=1.0,
            fL=(0.14, -0.24, 0.30), fR=(-0.14, 0.14, 0.14),
            rfL=[("X", 44.0)], rfR=[("X", 48.0)],
            pole_R=(-0.58, 0.28, 1.16), pole_L=(0.58, 0.28, 1.16),
            lpole_L=(0.20, -0.78, 0.62), lpole_R=(-0.18, -0.70, 0.56),
            gripR=0.05, gripL=0.10,
            wsR_off=(-0.36, -0.36, 0.24), wsR_rot=(0.0, 0.0, 360.0),
        )
        # Dynamic hover command sweeping the orbiting Gold Chainblade across her front (`right -> left`)!
        p_levitate_2 = dict(
            p_levitate_1,
            hips=(0.0, 0.0, 0.72), hipsrot=[("Z", 254.0), ("Y", 4.0)],
            chest=[("Z", -12.0), ("X", -4.0)], head=[("Z", 18.0), ("X", -6.0)],
            wsR_off=(0.26, -0.40, 0.18), wsR_rot=(0.0, 0.0, 720.0),
        )
        # Swirling descending spiral catch landing feather-light on toes!
        p_touchdown = dict(
            hips=(-0.02, -0.02, -0.09), hipsrot=[("Z", 344.0)], spine=[("X", -2.0)],
            chest=[("Z", 22.0), ("X", -4.0)], clavL=[("Z", 8.0)], clavR=[("Z", -10.0)],
            head=[("Z", -30.0), ("X", -4.0)],
            hR=(V(-0.14, -0.34, 1.56), V(0.46, -0.62, 0.64).normalized(), V(0.55, 0.68, -0.48).normalized()),
            hL=palm_L((0.36, -0.10, 1.24), d=(0.68, -0.36, 0.64), n=(-0.25, -0.85, -0.46)),
            air_w=0.0,
            fL=(0.16, -0.20, 0.09), fR=(-0.16, 0.16, 0.09),
            rfL=[("Z", 12.0)], rfR=[("Z", -22.0)],
            pole_R=(-0.50, 0.16, 1.28), pole_L=(0.58, 0.30, 1.08),
            gripR=1.0, gripL=0.15,
            wsR_off=(0.0, 0.0, 0.0), wsR_rot=(0.0, 0.0, 1080.0),
        )
        # 14-frame RAZOR-SHARP Whip-Flourish into Piercing Sovereign Decree (`slash`!)
        p_decree = dict(
            hips=(0.01, -0.05, -0.04), hipsrot=[("Z", 342.0), ("Y", -3.0)], spine=[("X", 0.0)],
            chest=[("Z", -14.0), ("X", -5.0)], head=[("Z", 30.0), ("X", -7.0), ("Y", 4.0)],
            hR=(V(-0.18, -0.38, 1.36), V(0.14, -0.98, 0.10).normalized(), V(0.96, 0.16, -0.22).normalized()),
            hL=palm_L((0.26, -0.06, 1.12), d=(0.45, -0.45, 0.77), n=(-0.4, -0.85, -0.34)),
            fL=(0.16, -0.24, 0.09), fR=(-0.17, 0.18, 0.09),
            rfL=[("Z", 14.0)], rfR=[("Z", -28.0)],
            pole_R=(-0.54, 0.32, 1.14), pole_L=(0.56, 0.36, 1.04),
            gripR=1.0, gripL=0.16,
            wsR_rot=(0.0, 0.0, 1080.0),
        )
        p_decree_hold = dict(p_decree, hips=(0.02, -0.04, -0.06), head=[("Z", 32.0), ("X", -10.0), ("Y", 5.0)])
        p_end_aligned = dict(
            end_pose,
            hipsrot=[("Z", 344.0), ("Y", -3.0)],  # 344 == -16 deg exact!
            wsR_rot=(0.0, 0.0, 1080.0),
        )
        return [
            (0, p_turn),
            (12, p_turn_flick, {"ease": "anticipation", "overlap": 0.07}),
            (44, p_levitate_1, {"ease": "out_quart", "jump_h": 0.10, "overlap": 0.09}),
            (72, p_levitate_2, {"ease": "smooth", "jump_h": 0.06, "overlap": 0.09}),
            (96, p_touchdown, {"ease": "in_cubic", "squash": 0.04, "overlap": 0.09}),
            (110, p_decree, {"ease": "slash", "arc_R": (-0.10, -0.10, 0.06), "overlap": 0.12}),
            (142, p_decree_hold, {"ease": "rebound", "overlap": 0.08}),
            (INTRO_FRAMES, p_end_aligned, {"ease": "spring", "arc_R": (-0.08, -0.04, -0.06), "overlap": 0.10}),
        ]

    raise ValueError(f"Unknown piece: {piece}")


def build_piece_clip_keys(piece: str) -> tuple[list[tuple[int, dict]], list[tuple[int, dict]]]:
    intro_keys = sample_segments(intro_segments(piece), INTRO_FRAMES, step=1)
    idle_keys = [(f, _resolve_left(idle_pose(piece, f / IDLE_FRAMES))) for f in range(0, IDLE_FRAMES, 2)]
    idle_keys.append((IDLE_FRAMES, _resolve_left(idle_pose(piece, 0.0))))
    return intro_keys, idle_keys


# ── Seamlessness & Loop Verification ─────────────────────────────────────────

def _action_pose_snapshot(arm: bpy.types.Object, action: bpy.types.Action, frame: int) -> dict:
    xq_anims.set_constraints_enabled(arm, False)
    arm.animation_data.action = action
    xq_anims._assign_slot(arm)
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()
    return {pb.name: (pb.location.copy(), pb.rotation_quaternion.copy()) for pb in arm.pose.bones}


def _max_pose_diff(snap_a: dict, snap_b: dict) -> tuple[float, float]:
    max_loc = 0.0
    max_deg = 0.0
    for k, (la, qa) in snap_a.items():
        lb, qb = snap_b[k]
        max_loc = max(max_loc, (la - lb).length)
        d = max(-1.0, min(1.0, abs(qa.dot(qb))))
        max_deg = max(max_deg, math.degrees(2.0 * math.acos(d)))
    return round(max_loc, 5), round(max_deg, 4)


def _close_action_seam(arm: bpy.types.Object, action: bpy.types.Action, end_frame: int,
                       target_snap: dict, blend_frames: int = 14) -> None:
    """Smoothly absorb any tiny IK solver warm-start hysteresis over the last `blend_frames` so end == target exactly."""
    xq_anims.set_constraints_enabled(arm, False)
    arm.animation_data.action = action
    xq_anims._assign_slot(arm)

    scn = bpy.context.scene
    end_snap = _action_pose_snapshot(arm, action, end_frame)
    deltas = {}
    for bn, (lt, qt) in target_snap.items():
        le, qe = end_snap[bn]
        dloc = lt - le
        qt_aligned = qt.copy()
        if qt_aligned.dot(qe) < 0.0:
            qt_aligned.negate()
        dq = qt_aligned @ qe.inverted()
        if dq.w < 0.0:
            dq.negate()
        deltas[bn] = (dloc, dq)

    start_f = max(1, end_frame - blend_frames)
    id_q = Quaternion()
    # Read all frames first before writing so updates are completely independent
    orig_frames: dict[int, dict] = {}
    for f in range(start_f, end_frame + 1):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        orig_frames[f] = {pb.name: (pb.location.copy(), pb.rotation_quaternion.copy()) for pb in arm.pose.bones}

    for f in range(start_f, end_frame + 1):
        w = ease_smooth((f - start_f) / max(1, end_frame - start_f))
        scn.frame_set(f)
        for pb in arm.pose.bones:
            cl, cq = orig_frames[f][pb.name]
            dloc, dq = deltas[pb.name]
            nl = cl + dloc * w
            nq = id_q.slerp(dq, w) @ cq
            if nq.dot(cq) < 0.0:
                nq.negate()
            pb.location = nl
            pb.rotation_quaternion = nq
            pb.keyframe_insert("location", frame=f)
            pb.keyframe_insert("rotation_quaternion", frame=f)


def _stitch_preview_action(arm: bpy.types.Object, act_intro: bpy.types.Action,
                           act_idle: bpy.types.Action, piece: str) -> bpy.types.Action:
    """Compose `Preview_Intro_To_Idle` directly from finalized `Anim_Intro` + 2x `Anim_Idle` with exact 0.000-deg seams."""
    xq_anims.set_constraints_enabled(arm, False)
    scn = bpy.context.scene

    # Sample finalized intro (0..INTRO_FRAMES) and idle (0..IDLE_FRAMES)
    intro_snaps = []
    arm.animation_data.action = act_intro
    xq_anims._assign_slot(arm)
    for f in range(0, INTRO_FRAMES + 1):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        intro_snaps.append({pb.name: (pb.location.copy(), pb.rotation_quaternion.copy()) for pb in arm.pose.bones})

    idle_snaps = []
    arm.animation_data.action = act_idle
    xq_anims._assign_slot(arm)
    for f in range(0, IDLE_FRAMES + 1):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        idle_snaps.append({pb.name: (pb.location.copy(), pb.rotation_quaternion.copy()) for pb in arm.pose.bones})

    pname = f"{piece}|Preview_Intro_To_Idle"
    old = bpy.data.actions.get(pname)
    if old is not None:
        bpy.data.actions.remove(old)
    act_prev = bpy.data.actions.new(pname)
    act_prev.use_fake_user = True
    arm.animation_data.action = act_prev
    xq_anims._assign_slot(arm)

    prev_q: dict[str, Quaternion] = {}

    def _write_snap(frame: int, snap: dict):
        for pb in arm.pose.bones:
            loc, q = snap[pb.name]
            q_out = q.copy()
            if pb.name in prev_q and q_out.dot(prev_q[pb.name]) < 0.0:
                q_out.negate()
            prev_q[pb.name] = q_out.copy()
            pb.location = loc
            pb.rotation_quaternion = q_out
            pb.keyframe_insert("location", frame=frame)
            pb.keyframe_insert("rotation_quaternion", frame=frame)

    for f in range(0, INTRO_FRAMES + 1):
        _write_snap(f, intro_snaps[f])
    for loop_i in range(PREVIEW_IDLE_LOOPS):
        base = INTRO_FRAMES + loop_i * IDLE_FRAMES
        for f in range(1, IDLE_FRAMES + 1):
            _write_snap(base + f, idle_snaps[f])

    act_prev.use_frame_range = True
    act_prev.frame_start, act_prev.frame_end = 0, PREVIEW_FRAMES
    act_prev.use_cyclic = False
    return act_prev


# ══════════════════════════════════════════════════════════════════════════════
#  BLENDER SHOWCASE BUILDER
# ══════════════════════════════════════════════════════════════════════════════

def _clear_scene_completely():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    for m in list(bpy.data.meshes):
        if m.users == 0:
            bpy.data.meshes.remove(m)
    for a in list(bpy.data.armatures):
        if a.users == 0:
            bpy.data.armatures.remove(a)


def _make_gel_preview_mat(piece: str, team_idx: int) -> bpy.types.Material:
    mname = f"XQ_Gel_Preview_{piece}"
    mat = bpy.data.materials.get(mname) or bpy.data.materials.new(mname)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.35
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (0.04, 0.045, 0.065, 1.0)
    rim_rgb = (1.0, 0.16, 0.29, 1.0) if (team_idx % 2 == 0) else (0.08, 0.85, 1.0, 1.0)
    ramp.color_ramp.elements[1].position = 0.92
    ramp.color_ramp.elements[1].color = rim_rgb

    bsdf.inputs["Base Color"].default_value = (0.07, 0.075, 0.105, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.24
    bsdf.inputs["Metallic"].default_value = 0.10
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.65
        bsdf.inputs["Coat Roughness"].default_value = 0.12
    bsdf.inputs["Emission Strength"].default_value = 0.85
    nt.links.new(lw.outputs["Facing"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _import_glb_meshes_for_piece(piece: str, arm: bpy.types.Object, col: bpy.types.Collection,
                                 team_idx: int = 0) -> list[bpy.types.Object]:
    glb_path = os.path.join(xq_common.CHAR_DIR, f"character_{piece}.glb")
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glb_path)
    new_objs = [o for o in bpy.data.objects if o not in before]
    kept = []
    for o in new_objs:
        if o.type == "MESH" and not o.name.startswith("Icosphere") and not o.data.name.startswith("Icosphere"):
            mw = o.matrix_world.copy()
            for c in list(o.users_collection):
                c.objects.unlink(o)
            col.objects.link(o)
            o.name = f"{piece}_{o.name}"
            o.parent = arm
            o.matrix_world = mw
            for mod in list(o.modifiers):
                if mod.type == "ARMATURE":
                    o.modifiers.remove(mod)
            am = o.modifiers.new("Armature", "ARMATURE")
            am.object = arm
            if "body" in o.name.lower():
                o.data.materials.clear()
                o.data.materials.append(_make_gel_preview_mat(piece, team_idx))
            kept.append(o)
    for o in new_objs:
        if o not in kept:
            bpy.data.objects.remove(o, do_unlink=True)
    return kept


def _attach_glb_weapons_for_piece(piece: str, arm: bpy.types.Object, col: bpy.types.Collection) -> list[bpy.types.Object]:
    attached = []
    kit = xq_weapons.WEAPON_KITS[piece]
    for part_id, _fn, bone_name, _mirror, _off, _rot in kit:
        if piece == "queen" and part_id == "segment":
            continue
        w_path = os.path.join(xq_common.WEAPON_DIR, f"W_{piece}_{part_id}.glb")
        if not os.path.exists(w_path):
            continue
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=w_path)
        new_objs = [o for o in bpy.data.objects if o not in before]
        w_obj = next((o for o in new_objs if o.type == "MESH"), None)
        for o in new_objs:
            if o != w_obj:
                bpy.data.objects.remove(o, do_unlink=True)
        if w_obj is None:
            continue
        for c in list(w_obj.users_collection):
            c.objects.unlink(w_obj)
        col.objects.link(w_obj)
        w_obj.name = f"W_{piece}_{part_id}"
        _parent_to_bone(w_obj, arm, bone_name)
        attached.append(w_obj)

        if piece == "queen" and part_id == "sword":
            seg_path = os.path.join(xq_common.WEAPON_DIR, "W_queen_segment.glb")
            if os.path.exists(seg_path):
                before_s = set(bpy.data.objects)
                bpy.ops.import_scene.gltf(filepath=seg_path)
                s_objs = [o for o in bpy.data.objects if o not in before_s]
                s_mesh_obj = next((o for o in s_objs if o.type == "MESH"), None)
                if s_mesh_obj:
                    s_data = s_mesh_obj.data
                    for o in s_objs:
                        bpy.data.objects.remove(o, do_unlink=True)
                    for i in range(xq_weapons.DRAGON_PLATES):
                        seg = bpy.data.objects.new(f"W_queen_seg_{i}", s_data)
                        col.objects.link(seg)
                        seg.parent = w_obj
                        seg.location = (0.0, -0.08 - i * (xq_weapons.DRAGON_PLATE_LEN + 0.008), 0.0)
                        attached.append(seg)

        if piece == "elephant" and part_id == "bow":
            cdata = bpy.data.curves.new("W_elephant_bowstring", type="CURVE")
            cdata.dimensions = "3D"
            cdata.bevel_depth = 0.004
            cdata.bevel_resolution = 3
            spl = cdata.splines.new("POLY")
            spl.points.add(2)
            spl.points[0].co = (0.0, -0.88, 0.17, 1.0)
            spl.points[1].co = (0.0,  0.00, 0.17, 1.0)
            spl.points[2].co = (0.0,  0.88, 0.17, 1.0)
            cdata.materials.append(xq_common.material("Bowstring_Gold", (1.0, 0.85, 0.35),
                                                      metallic=0.3, roughness=0.25,
                                                      emission=(1.0, 0.80, 0.25), emission_strength=2.2))
            sobj = bpy.data.objects.new("W_elephant_bowstring", cdata)
            col.objects.link(sobj)
            sobj.parent = w_obj
            sobj.shape_key_add(name="Basis")
            sk = sobj.shape_key_add(name="Drawn")
            sk.data[1].co = Vector((0.0, 0.0, 0.54))
            # Synced with Elephant's snappy Kyudo full-draw & 2-target snap-acquire (f56 -> f78 full draw -> f124 hold -> f142 release)
            for f_k, val in ((0, 0.0), (54, 0.0), (78, 1.0), (124, 1.0), (142, 0.0), (PREVIEW_FRAMES, 0.0)):
                sk.value = val
                sk.keyframe_insert("value", frame=f_k)
            attached.append(sobj)

    return attached


def _parent_to_bone(obj: bpy.types.Object, arm: bpy.types.Object, bone_name: str) -> None:
    b = arm.data.bones[bone_name]
    obj.parent = arm
    obj.parent_type = "BONE"
    obj.parent_bone = bone_name
    obj.matrix_parent_inverse = (arm.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
    obj.matrix_basis = Matrix.Translation(b.head_local)


def _setup_showcase_stage(scn: bpy.types.Scene) -> bpy.types.Collection:
    col = bpy.data.collections.new("XQ_Stage")
    scn.collection.children.link(col)

    world = bpy.data.worlds.get("XQ_Void") or bpy.data.worlds.new("XQ_Void")
    scn.world = world
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    bg_cam = nt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs["Color"].default_value = (0.035, 0.042, 0.065, 1.0)
    bg_cam.inputs["Strength"].default_value = 1.0
    bg_env = nt.nodes.new("ShaderNodeBackground")
    bg_env.inputs["Color"].default_value = (0.42, 0.48, 0.62, 1.0)
    bg_env.inputs["Strength"].default_value = 1.65
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(bg_env.outputs["Background"], mix.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=28.0)
    fmesh = bpy.data.meshes.new("Stage_Floor")
    bm.to_mesh(fmesh)
    bm.free()
    fmat = xq_common.material("Stage_Obsidian", (0.065, 0.072, 0.095), metallic=0.18, roughness=0.34)
    fmesh.materials.append(fmat)
    floor = bpy.data.objects.new("Stage_Floor", fmesh)
    col.objects.link(floor)
    floor.location = (0.0, 0.0, -0.002)

    def _add_sun(name: str, direction_from, energy: float, color, angle_deg: float = 12.0):
        ld = bpy.data.lights.new(name, type="SUN")
        ld.energy = energy
        ld.color = color
        ld.angle = math.radians(angle_deg)
        lo = bpy.data.objects.new(name, ld)
        col.objects.link(lo)
        lo.location = Vector(direction_from)
        lo.rotation_euler = (-Vector(direction_from)).to_track_quat("-Z", "Y").to_euler()

    _add_sun("Key_WarmSun",    ( 4.0, -7.0, 7.5), 4.2, (1.00, 0.94, 0.86), 14.0)
    _add_sun("Fill_CoolFront", (-4.5, -6.5, 4.0), 1.8, (0.78, 0.88, 1.00), 28.0)
    _add_sun("Rim_CyanBack",   ( 6.0,  6.5, 4.5), 2.8, (0.35, 0.85, 1.00), 10.0)
    _add_sun("Rim_CrimsonBack",(-6.0,  6.5, 4.5), 2.4, (1.00, 0.34, 0.42), 10.0)

    return col


def _make_pedestal(col: bpy.types.Collection, piece: str, x: float, y: float) -> None:
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.72, radius2=0.68, depth=0.04)
    mesh = bpy.data.meshes.new(f"Pedestal_{piece}")
    bm.to_mesh(mesh)
    bm.free()
    mat = xq_common.material("Pedestal_Slate", (0.08, 0.085, 0.105), metallic=0.35, roughness=0.32)
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(f"Pedestal_{piece}", mesh)
    col.objects.link(obj)
    obj.location = (x, y, -0.02)


def _add_camera(col: bpy.types.Collection, name: str, loc, target, lens=42.0) -> bpy.types.Object:
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.clip_start = 0.05
    cd.clip_end = 200.0
    co = bpy.data.objects.new(name, cd)
    col.objects.link(co)
    co.location = Vector(loc)
    direction = Vector(target) - Vector(loc)
    co.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return co


def build_showcase(save_path: str | None = None, pieces: tuple[str, ...] = PIECES) -> dict:
    """Build the complete 8-mannequin dynamic RPG Intro + Idle showcase scene in active XQ_Pipeline scene."""
    scn = xq_common.pipeline_scene()
    _clear_scene_completely()
    scn.render.fps = FPS
    scn.render.fps_base = 1.0
    scn.render.engine = "BLENDER_EEVEE"

    master_arm = xq_rig.build_armature(name="XQ_BakeMaster", col_name="XQ_BakeTmp")
    ctrls = xq_anims.build_control_rig(master_arm)
    # Exact mirrored anatomical elbow pole angles (L=180 deg, R=0 deg) -> natural down-back elbows
    master_arm.pose.bones["LowerArm_L"].constraints["IK"].pole_angle = math.radians(180)
    master_arm.pose.bones["LowerArm_R"].constraints["IK"].pole_angle = math.radians(0)

    report = {}
    baked_actions: dict[str, dict[str, bpy.types.Action]] = {}
    for p in pieces:
        intro_keys, idle_keys = build_piece_clip_keys(p)
        act_intro, st_intro = _bake_sampled_clip(master_arm, ctrls, f"{p}|Anim_Intro", INTRO_FRAMES, intro_keys, cyclic=False)
        act_idle, st_idle = _bake_sampled_clip(master_arm, ctrls, f"{p}|Anim_Idle", IDLE_FRAMES, idle_keys, cyclic=True)

        snap_idle_0 = _action_pose_snapshot(master_arm, act_idle, 0)
        _close_action_seam(master_arm, act_idle, IDLE_FRAMES, snap_idle_0, blend_frames=14)
        _close_action_seam(master_arm, act_intro, INTRO_FRAMES, snap_idle_0, blend_frames=14)

        snap_intro_end = _action_pose_snapshot(master_arm, act_intro, INTRO_FRAMES)
        snap_idle_end = _action_pose_snapshot(master_arm, act_idle, IDLE_FRAMES)
        handoff_diff = _max_pose_diff(snap_intro_end, snap_idle_0)
        loop_diff = _max_pose_diff(snap_idle_0, snap_idle_end)

        act_prev = _stitch_preview_action(master_arm, act_intro, act_idle, p)
        baked_actions[p] = dict(intro=act_intro, idle=act_idle, preview=act_prev)
        report[p] = dict(intro=st_intro, idle=st_idle, handoff_diff=handoff_diff, loop_diff=loop_diff)
        print(f"[BAKE] {p:8s} | intro={st_intro} | idle={st_idle} | handoff_err={handoff_diff} | loop_err={loop_diff}")

    for col_name in ("XQ_BakeTmp", "XQ_AnimCtrl"):
        c = bpy.data.collections.get(col_name)
        if c:
            for o in list(c.all_objects):
                bpy.data.objects.remove(o, do_unlink=True)
            bpy.data.collections.remove(c)
    for a in list(bpy.data.actions):
        if not a.use_fake_user:
            bpy.data.actions.remove(a)

    stage_col = _setup_showcase_stage(scn)
    cam_col = bpy.data.collections.new("XQ_Cameras")
    scn.collection.children.link(cam_col)

    spacing = 2.80  # extra spacing so wide spinning spears, Guan Dao cyclones & weapon tosses never collide!
    n = len(pieces)
    for idx, p in enumerate(pieces):
        x = (idx - (n - 1) * 0.5) * spacing
        y = abs(x) * 0.12
        col = bpy.data.collections.new(f"Mannequin_{p}")
        scn.collection.children.link(col)

        arm = xq_rig.build_armature(name=f"XQ_Arm_{p}", col_name=f"Mannequin_{p}")
        arm.data.display_type = "STICK"
        arm.show_in_front = False
        arm.hide_render = True

        _import_glb_meshes_for_piece(p, arm, col, team_idx=idx)
        _attach_glb_weapons_for_piece(p, arm, col)
        _make_pedestal(stage_col, p, x, y)

        arm.location = (x, y, 0.0)
        if arm.animation_data is None:
            arm.animation_data_create()
        arm.animation_data.action = baked_actions[p]["preview"]
        xq_anims._assign_slot(arm)

        # Slightly pulled back close-up camera to frame high jumps, backflips & sky-tossed weapons!
        _add_camera(cam_col, f"Cam_{p}", (x + 1.35, y - 4.55, 1.80), (x, y, 1.30), lens=38.0)

    cam_lineup = _add_camera(cam_col, "Cam_Lineup", (0.0, -25.0, 3.6), (0.0, 0.3, 1.38), lens=33.0)
    scn.camera = cam_lineup
    scn.frame_start = 0
    scn.frame_end = PREVIEW_FRAMES
    scn.frame_set(0)

    if save_path:
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=save_path)
        print("Saved showcase .blend:", save_path)

    return report


def export_showcase_clips(pieces: tuple[str, ...] = PIECES) -> dict:
    """Export baked `{piece}|Anim_Intro` and `{piece}|Anim_Idle` actions to GLB + manifest.json."""
    import json
    import struct
    import xq_export

    arm = xq_rig.build_armature(name="XQ_ShowcaseExportArm", col_name="XQ_ExportTmp")
    arm.location = (0.0, 0.0, 0.0)
    arm.rotation_euler = (0.0, 0.0, 0.0)
    arm.scale = (1.0, 1.0, 1.0)
    arm.data.pose_position = "POSE"
    if arm.animation_data is None:
        arm.animation_data_create()

    ref_order = None
    sample_char = os.path.join(xq_common.CHAR_DIR, "character_general.glb")
    if os.path.exists(sample_char):
        with open(sample_char, "rb") as f:
            f.read(12)
            jlen, _ = struct.unpack("<II", f.read(8))
            cg = json.loads(f.read(jlen))
        ref_order = [cg["nodes"][j]["name"] for j in cg["skins"][0]["joints"]]

    table: dict[str, dict[str, dict]] = {}
    for p in pieces:
        out_dir = os.path.join(xq_common.ANIM_DIR, "showcase", p)
        os.makedirs(out_dir, exist_ok=True)
        for clip_name, is_loop in (("Anim_Intro", False), ("Anim_Idle", True)):
            act_name = f"{p}|{clip_name}"
            act = bpy.data.actions.get(act_name)
            if act is None:
                raise RuntimeError(f"Missing action {act_name!r} in active blend file")
            arm.animation_data.action = act
            xq_anims._assign_slot(arm)
            path = os.path.join(out_dir, f"{clip_name}.glb")
            xq_export._export(
                path,
                [arm],
                export_animations=True,
                export_animation_mode="ACTIVE_ACTIONS",
                export_force_sampling=True,
                export_frame_step=1,
                export_frame_range=False,
                export_anim_slide_to_zero=True,
                export_optimize_animation_size=False,
                export_materials="NONE",
            )
            if ref_order is not None:
                xq_export._align_skin_joints(path, ref_order)
            frames = int(round(act.frame_end - act.frame_start)) + 1
            rel = os.path.relpath(path, xq_common.ASSETS).replace("\\", "/")
            table.setdefault(p, {})[clip_name] = dict(
                file=rel,
                frames=frames,
                fps=FPS,
                loop=is_loop,
            )
            print(f"[EXPORT] {act_name:22s} -> {rel} ({frames}f, loop={is_loop})")

    col_tmp = bpy.data.collections.get("XQ_ExportTmp")
    if col_tmp:
        for o in list(col_tmp.all_objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(col_tmp)

    manifest_path = os.path.join(xq_common.ASSETS, "models", "manifest.json")
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    manifest["showcase_clips"] = table
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    print("Updated manifest showcase_clips:", manifest_path)
    return table


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ["showcase"]
    cmd = argv[0] if argv else "showcase"
    blend_out = os.path.join(xq_common.BLEND_DIR, "xianqi_intro_idle_draft.blend")
    if cmd == "showcase":
        build_showcase(save_path=blend_out)
    elif cmd == "export":
        export_showcase_clips()
