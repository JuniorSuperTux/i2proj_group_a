"""
Fluid motion library (CLAUDE.md 22): locomotion, jump, fall, dash and climbing for
every weapon family, plus the one-handed "sword" family (Soldier).

Poses use the xq_anims key vocabulary (armature space, character faces -Y,
LEFT = +X) with a few extra keys handled by xq_anims.apply_pose:
    hipsrot  [(axis, deg)]   pelvis rotation (whole-body twist / tilt)
    lpole_L/R (x, y, z)      knee pole targets
    gripL / gripR            per-hand finger curl (0 open .. 1 fist)

Gaits are generated procedurally and keyed every few frames, so walk / run cycles
are continuous curves (heel strike, push-off, hip bob and sway, pelvis/shoulder
counter-rotation, arm swing) instead of a handful of stiff key poses.
"""

from __future__ import annotations

import math

from mathutils import Vector


def V(*a):
    return Vector(a)


def mirror_hand(h):
    p, d, n = h
    return (V(-p[0], p[1], p[2]), V(-d[0], d[1], d[2]), V(-n[0], n[1], n[2]))


def P(base, **over):
    out = dict(base)
    out.update(over)
    return out


def lerp(a, b, t):
    return a + (b - a) * t


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


TAU = 2.0 * math.pi

# ── free hands ───────────────────────────────────────────────────────────────
def fist_R(p, fwd=0.0):
    """Relaxed right fist at p: thumb up, palm toward the body, knuckles forward."""
    return (V(*p), V(0.0, -0.25 - fwd, 0.97), V(1, 0, 0))


def fist_L(p, fwd=0.0):
    q = V(-p[0], p[1], p[2])
    return mirror_hand(fist_R(q, fwd))


# ── weapon carry per family during locomotion ────────────────────────────────
def _carry(family, g):
    """Which hands swing freely while moving: returns (swing_R, swing_L) flags."""
    return {"sword": (0.9, 1.0), "csword": (0.9, 1.0), "blade": (0.25, 0.0), "polearm": (0.2, 0.0), "cannon": (0.15, 0.0),
            "chains": (1.0, 1.0), "bow": (1.0, 0.45)}[family]


def _swing_hand(h, side, amt, fwd, up):
    """Offset an authored hand spec forward/back (+fwd = forward) and up."""
    p, d, n = h
    return (V(p[0], p[1] - fwd * amt, p[2] + up * amt), d, n)


# ── gait ──────────────────────────────────────────────────────────────────────
WALK = dict(frames=56, L=0.30, stance=0.60, lift=0.10, bob=0.022, sway=0.028, pelvis=7.0, chest=9.0, lean=5.0,
            crouch=-0.025, arm_f=0.16, arm_b=0.13, arm_up=0.02, elbow=0.0)
RUN = dict(frames=36, L=0.38, stance=0.36, lift=0.28, bob=0.032, sway=0.018, pelvis=12.0, chest=17.0, lean=34.0,
           crouch=-0.075, arm_f=0.40, arm_b=0.30, arm_up=0.24, elbow=1.0)


def _foot(phase, side, G):
    """Ankle target for one foot. Left foot is forward at phase 0."""
    ph = (phase + (0.0 if side == "L" else 0.5)) % 1.0
    x = 0.105 if side == "L" else -0.105
    L, st = G["L"], G["stance"]
    if ph < st:                                   # planted: slides back under the body
        u = ph / st
        y = lerp(-L, L, u)
        z = 0.09
    else:                                         # swing: lift, heel kick, reach forward
        u = (ph - st) / (1.0 - st)
        y = lerp(L, -L, ease(u))
        z = 0.09 + G["lift"] * math.sin(math.pi * u) ** 1.3
        y += 0.10 * G["lift"] * math.sin(math.pi * u) * (1.0 - u)      # heel kicks back early
    return (x, 0.02 + y, z)


def gait_pose(g, family, phase, G, hands=None):
    c = math.cos(TAU * phase)
    s2 = math.cos(2 * TAU * phase)
    run = G is RUN
    # Hips: low just after foot strike, high mid-swing; sway over the planted foot.
    dz = G["crouch"] - G["bob"] * (math.cos(2 * TAU * (phase - (0.08 if run else 0.0))))
    dx = G["sway"] * math.sin(TAU * phase)
    pose = P(g, hips=(dx, 0.02 - (0.03 if run else 0.0), dz),
             hipsrot=[("Z", -G["pelvis"] * c), ("Y", -2.5 * math.sin(TAU * phase))],
             spine=[("X", G["lean"] + (2.5 if run else 1.0) * s2)],
             chest=[("Z", G["chest"] * c), ("X", 3.0 if run else 0.0)],
             head=[("Z", -0.5 * G["chest"] * c + 0.5 * G["pelvis"] * c), ("X", -G["lean"] * 0.75)],
             fL=_foot(phase, "L", G), fR=_foot(phase, "R", G))
    hR = pose["hR"] if hands is None else hands[0]
    hL = pose.get("hL") if hands is None else hands[1]
    sR, sL = _carry(family, g)
    # Opposite arm to leg: the right arm swings forward with the left leg (phase 0).
    fwd_R = c * (G["arm_f"] if c > 0 else G["arm_b"])
    fwd_L = -c * (G["arm_f"] if c < 0 else G["arm_b"])
    up_R = G["arm_up"] * max(0.0, c)
    up_L = G["arm_up"] * max(0.0, -c)
    if sR > 0.0:
        pose["hR"] = _swing_hand(hR, "R", sR, fwd_R, up_R)
    if hL is not None and sL > 0.0:
        pose["hL"] = _swing_hand(hL, "L", sL, fwd_L, up_L)
    elif hL is not None:
        pose["hL"] = hL
    return pose


def _loop(fn, frames, step=3):
    keys = [(f, fn(f / frames)) for f in range(0, frames, step)]
    keys.append((frames, None))
    return (frames, keys)


def run_hands(family, g):
    """Weapon carry for walk / run (hR, hL or None = left follows the weapon)."""
    if family in ("sword", "csword"):
        return ((V(-0.27, -0.10, 0.98), V(0.06, -0.62, -0.78), V(1, 0, 0)), fist_L((0.24, -0.08, 1.02)))
    if family == "blade":
        return ((V(-0.22, -0.20, 1.02), V(0.30, -0.45, 0.84), V(1, 0, 0)), None)
    if family == "polearm":
        return ((V(-0.24, -0.30, 1.04), V(0.30, -0.55, 0.78), V(1, 0, 0)), None)
    if family == "cannon":
        return ((V(-0.16, -0.26, 1.00), V(0.0, -0.95, 0.28), V(1, 0, 0)), None)
    return (g["hR"], g.get("hL"))


def run_hands_fast(family, g):
    """Running: free fists come up to chest height with bent elbows."""
    hR, hL = run_hands(family, g)
    if family in ("sword", "csword"):
        return ((V(-0.27, -0.02, 1.02), V(-0.06, 0.55, -0.83), V(1, 0, 0)), fist_L((0.22, -0.10, 1.12)))
    if family == "chains":
        return (fist_R((-0.24, -0.08, 1.08)), fist_L((0.24, -0.08, 1.08)))
    if family == "bow":
        return (fist_R((-0.22, -0.10, 1.12)), hL)
    return (hR, hL)


# ── one-shots: jump, fall, dash ──────────────────────────────────────────────
def jump_keys(g, family):
    hR, hL = run_hands_fast(family, g)
    up = lambda h, a: _swing_hand(h, "R", 1.0, 0.10 * a, 0.18 * a) if h is not None else None
    push = P(g, hips=(0, 0.0, -0.02), spine=[("X", 10)], hipsrot=[("X", 0.0)], head=[("X", -6)],
             fL=(0.11, -0.04, 0.14), fR=(-0.11, 0.10, 0.20), hR=up(hR, 0.4), hL=up(hL, 0.4),
             lpole_L=(0.14, -0.70, 0.55), lpole_R=(-0.14, -0.70, 0.55))
    rise = P(push, spine=[("X", 4)], fL=(0.12, -0.16, 0.48), fR=(-0.12, 0.06, 0.36), hR=up(hR, 1.0), hL=up(hL, 1.0),
             head=[("X", -2)])
    tuck = P(rise, spine=[("X", 9)], fL=(0.12, -0.14, 0.56), fR=(-0.12, -0.02, 0.48), hips=(0, 0.0, 0.02))
    if family not in ("sword", "csword", "chains", "bow"):
        for k in (push, rise, tuck):
            k.pop("hL", None)
    if hL is None:
        for k in (push, rise, tuck):
            k.pop("hL", None)
    return (30, [(0, push), (7, rise), (16, tuck), (30, "hold")])


def fall_keys(g, family):
    hR, hL = run_hands_fast(family, g)
    out = lambda h, s, a: _swing_hand(h, s, 1.0, -0.04 * a, 0.10 * a) if h is not None else None
    a = P(g, hips=(0, 0.0, 0.0), spine=[("X", 6)], head=[("X", -4)], fL=(0.12, -0.18, 0.34), fR=(-0.12, 0.10, 0.24),
          hR=out(hR, "R", 1.0), hL=out(hL, "L", 1.0))
    b = P(a, spine=[("X", 3)], fL=(0.12, -0.12, 0.28), fR=(-0.12, 0.04, 0.30),
          hR=out(hR, "R", 1.4), hL=out(hL, "L", 0.6))
    for k in (a, b):
        if k.get("hL") is None:
            k.pop("hL", None)
    return (40, [(0, a), (20, b), (40, None)])


def dash_keys(g, family):
    """Explosive burst: drop and drive, two long strides, torso low and forward."""
    hR, hL = run_hands_fast(family, g)
    trail = (V(-0.28, 0.14, 0.92), V(-0.10, 0.75, -0.65), V(1, 0, 0))
    if family in ("sword", "csword", "blade"):
        hR = trail
    lean = dict(spine=[("X", 46)], chest=[("X", 12)], head=[("X", -36)])
    hl_back = fist_L((0.26, 0.16, 0.95)) if family in ("sword", "csword", "chains") else hL
    k0 = P(g, hips=(0, -0.10, -0.26), hipsrot=[("Z", -8)], fL=(0.11, -0.30, 0.10), fR=(-0.11, 0.30, 0.22),
           hR=hR, hL=hl_back, **lean)
    k1 = P(k0, hips=(0, -0.16, -0.30), hipsrot=[("Z", 8)], fL=(0.11, 0.44, 0.30), fR=(-0.11, -0.50, 0.14))
    k2 = P(k0, hips=(0, -0.16, -0.28), hipsrot=[("Z", -8)], fL=(0.11, -0.50, 0.14), fR=(-0.11, 0.44, 0.30))
    for k in (k0, k1, k2):
        if k.get("hL") is None:
            k.pop("hL", None)
    return (16, [(0, k0), (6, k1), (12, k2), (16, "hold")])


# ── climbing: steady, step-by-step rock climb ────────────────────────────────
WALL_Y = -0.27             # wrist distance from the root toward the wall
TOES_DOWN = [math.cos(math.radians(22.5)), math.sin(math.radians(22.5)), 0.0, 0.0]   # foot pitched 45 deg toes-down


def _climb_hand(side, z, x, reach):
    """Open hand flat on the wall, fingers up; lifts off the wall mid-reach."""
    arc = math.sin(math.pi * reach)
    y = WALL_Y + 0.16 * arc                                       # peel well off the wall mid-reach
    x = abs(x) + 0.06 * arc                                       # and swing out a little
    tilt = 0.6 * arc                                              # wrist turns palm-down while moving
    h = (V(-x, y, z), V(1.0, 0.0, 0.08 + tilt), V(0, -1.0 + tilt, -tilt))   # right: thumb in, palm to the wall
    return h if side == "R" else mirror_hand(h)


def _climb_pose(g, t, top=False):
    HI, LO = (1.42, 1.12) if top else (1.95, 1.10)
    FHI, FLO = (0.50, 0.13) if top else (0.68, 0.08)
    FREACH = 0.26 if top else 1.0 - 0.6 * (FHI - FLO) / (HI - LO)

    def limb(u_t, start, reach_len, hi, lo):
        """Contact for most of the cycle (sliding hi -> lo), then a quick reach back up."""
        u = (u_t - start) % 1.0
        if u < reach_len:                        # reaching: lo -> hi with ease
            r = ease(u / reach_len)
            return lerp(lo, hi + 0.03, r) - 0.03 * r * r, u / reach_len
        v = (u - reach_len) / (1.0 - reach_len)
        return lerp(hi, lo, v), 0.0

    zR, rR = limb(t, 0.00, 0.40, HI, LO)
    zL, rL = limb(t, 0.50, 0.40, HI, LO)
    fLz, sL = limb(t, 0.22, FREACH, FHI, FLO)
    fRz, sR = limb(t, 0.72, FREACH, FHI, FLO)
    # Weight shifts toward the supporting side; the hips rise as a leg pushes.
    shift = 0.05 * math.sin(TAU * (t - 0.12))
    lift = 0.03 * math.sin(2 * TAU * (t - 0.18))
    look = 14.0 * math.cos(TAU * t)          # head turns toward the reaching hand
    return P(g, hips=(shift, -0.07, -0.02 + lift),
             hipsrot=[("Y", -6.0 * math.sin(TAU * (t - 0.12))), ("Z", 4.0 * math.cos(TAU * t))],
             spine=[("X", -6.0), ("Y", 5.0 * math.sin(TAU * (t - 0.05)))],
             chest=[("Z", -6.0 * math.cos(TAU * t)), ("X", -2.0)],
             head=[("X", -24.0 - 6.0 * max(rR, rL)), ("Z", look)],
             hR=_climb_hand("R", zR, (0.26 if top else 0.20) + 0.03 * rR, rR),
             hL=_climb_hand("L", zL, (0.26 if top else 0.20) + 0.03 * rL, rL),
             fL=(0.15, -0.26 + 0.05 * math.sin(math.pi * sL), fLz),
             fR=(-0.15, -0.26 + 0.05 * math.sin(math.pi * sR), fRz),
             # elbows down and out, knees out to the sides (frog stance)
             pole_R=(-0.50, 0.30, 0.80) if top else (-0.55, -0.05, 1.00),
             pole_L=(0.50, 0.30, 0.80) if top else (0.55, -0.05, 1.00),
             lpole_L=(0.32, -0.70, 0.50), lpole_R=(-0.32, -0.70, 0.50),
             gripR=0.30 + 0.45 * rR, gripL=0.30 + 0.45 * rL)        # fingers curl while reaching, open to grip


def climb_keys(g, family, top=False):
    """72-frame (56-frame near top) loop: R hand reaches, L foot steps up, L hand reaches, R foot steps up.
    Planted hands and feet slide down in body space (the body is rising past them),
    so in game they look fixed on the wall while the climber moves up."""
    N = 56 if top else 72
    return _loop(lambda t: _climb_pose(g, t, top=top), N, step=2)


_CLIMB_LEFT_GRIP = {"blade": -0.10, "polearm": -0.38, "cannon": 0.24}


def _guard_hands(g, family):
    hR = g["hR"]
    if "hL" in g:
        return hR, g["hL"]
    p, d, n = hR
    d = Vector(d).normalized()
    return hR, (Vector(p) + d * _CLIMB_LEFT_GRIP[family], d, -Vector(n))


def _lerp_hand(ha, hb, t, z_lift=0.0):
    pa, da, na = ha
    pb, db, nb = hb
    p = Vector(pa).lerp(Vector(pb), t) + Vector((0.0, 0.0, z_lift))
    d = Vector(da).lerp(Vector(db), t)
    d = d.normalized() if d.length > 1e-4 else Vector(db).normalized()
    n = Vector(na).lerp(Vector(nb), t)
    n = n.normalized() if n.length > 1e-4 else Vector(nb).normalized()
    return (p, d, n)


def climb_enter_keys(g, family):
    """0.40s (24-frame) transition from locomotion into wall climb.
    Right hand braces on the wall at chest height while the left hand arcs cleanly overhead
    to grab the high hold, then pulls in smoothly to frame 0 of Anim_Climb."""
    approach = P(
        g, hips=(0.0, -0.01, -0.06), hipsrot=[("Z", -3.0)],
        spine=[("X", 10.0)], chest=[("Z", -3.0), ("X", 2.0)], head=[("X", -12.0)],
        hR=(V(-0.22, -0.26, 1.18), V(0.70, -0.60, 0.38).normalized(), V(0.0, -1.0, 0.0)),
        hL=(V(0.22, -0.26, 1.24), V(-0.70, -0.60, 0.38).normalized(), V(0.0, -1.0, 0.0)),
        fL=(0.14, -0.18, 0.11), fR=(-0.14, 0.10, 0.12),
        pole_R=(-0.48, 0.18, 0.92), pole_L=(0.48, 0.18, 0.92),
        lpole_L=(0.20, -0.70, 0.55), lpole_R=(-0.20, -0.70, 0.55),
        gripR=0.55, gripL=0.55,
    )
    plant_reach = P(
        approach, hips=(-0.01, -0.05, -0.05), hipsrot=[("Y", 2.0), ("Z", 2.0)],
        spine=[("X", 3.0), ("Y", -1.0)], chest=[("Z", -3.0), ("X", 0.0)], head=[("X", -18.0), ("Z", 6.0)],
        hR=_climb_hand("R", 1.24, 0.21, 0.04),
        hL=_climb_hand("L", 1.54, 0.22, 0.25),
        fL=(0.15, -0.25, 0.30), fR=(-0.15, -0.06, 0.16),
        pole_R=(-0.52, 0.04, 0.96), pole_L=(0.52, 0.04, 0.96),
        lpole_L=(0.28, -0.70, 0.52), lpole_R=(-0.28, -0.70, 0.52),
        gripR=0.35, gripL=0.48,
    )
    high_grab = P(
        plant_reach, hips=(-0.022, -0.065, -0.045), hipsrot=[("Y", 3.5), ("Z", 3.5)],
        spine=[("X", -4.0), ("Y", -1.4)], chest=[("Z", -5.0), ("X", -1.5)], head=[("X", -22.0), ("Z", 11.0)],
        hR=_climb_hand("R", 1.15, 0.20, 0.0),
        hL=_climb_hand("L", 1.85, 0.20, 0.12),
        fL=(0.15, -0.26, 0.36), fR=(-0.15, -0.22, 0.32),
        pole_R=(-0.54, -0.04, 0.99), pole_L=(0.54, -0.04, 0.99),
        lpole_L=(0.31, -0.70, 0.50), lpole_R=(-0.31, -0.70, 0.50),
        gripR=0.31, gripL=0.40,
    )
    latch = _climb_pose(g, 0.0)
    pull_in = P(
        latch, hips=(-0.030, -0.07, -0.045),
        hR=_climb_hand("R", 1.12, 0.20, 0.0),
        hL=_climb_hand("L", 1.82, 0.20, 0.03),
        fL=(0.15, -0.26, 0.38), fR=(-0.15, -0.215, 0.36),
        gripR=0.30, gripL=0.34,
    )
    return (24, [(0, approach), (6, plant_reach), (13, high_grab), (19, pull_in), (24, latch)])


def climb_exit_keys(g, family):
    """0.40s (24-frame) mantle/vault transition from climbing onto the ledge and back to weapon guard."""
    g_hR, g_hL = _guard_hands(g, family)
    ledge_catch = P(
        g, hips=(0.0, -0.07, -0.05), hipsrot=[("Y", 2.0), ("Z", 2.0)],
        spine=[("X", -2.0)], chest=[("Z", -2.0), ("X", 0.0)], head=[("X", -16.0), ("Z", 4.0)],
        hR=_climb_hand("R", 1.28, 0.22, 0.04),
        hL=_climb_hand("L", 1.36, 0.22, 0.04),
        fL=(0.15, -0.26, 0.44), fR=(-0.15, -0.21, 0.26),
        pole_R=(-0.52, 0.12, 0.92), pole_L=(0.52, 0.12, 0.92),
        lpole_L=(0.28, -0.70, 0.52), lpole_R=(-0.28, -0.70, 0.52),
        gripR=0.35, gripL=0.35,
    )
    press_R = (V(-0.24, -0.32, 0.95), V(0.10, -0.96, -0.24).normalized(), V(0.0, 0.24, -0.97).normalized())
    press_L = (V(0.24, -0.32, 0.97), V(-0.10, -0.96, -0.24).normalized(), V(0.0, 0.24, -0.97).normalized())
    mantle_press = P(
        ledge_catch, hips=(0.015, -0.04, -0.10), hipsrot=[("Y", -4.0), ("Z", 4.0)],
        spine=[("X", 20.0)], chest=[("Z", -4.0), ("X", 6.0)], head=[("X", -14.0), ("Z", 2.0)],
        hR=press_R, hL=press_L,
        fL=(0.16, -0.25, 0.36), fR=(-0.14, 0.02, 0.20),
        pole_R=(-0.46, 0.34, 1.08), pole_L=(0.46, 0.34, 1.08),
        lpole_L=(0.24, -0.70, 0.55), lpole_R=(-0.24, -0.70, 0.55),
        gripR=0.45, gripL=0.45,
    )
    step_up = P(
        g, hips=(0.01, 0.0, -0.11), hipsrot=[("Z", -4.0)],
        spine=[("X", 14.0)], chest=[("Z", -6.0), ("X", 2.0)], head=[("X", -6.0), ("Z", 4.0)],
        hR=_lerp_hand(press_R, g_hR, 0.52, z_lift=0.05),
        hL=_lerp_hand(press_L, g_hL, 0.52, z_lift=0.05),
        fL=(0.16, -0.20, 0.10), fR=(-0.14, 0.14, 0.18),
        pole_R=(-0.52, 0.40, 0.95), pole_L=(0.52, 0.40, 0.95),
        lpole_L=(0.17, -0.70, 0.55), lpole_R=(-0.17, -0.70, 0.55),
        gripR=0.78, gripL=0.78,
    )
    settle = P(
        g, hips=(0.0, 0.015, -0.085),
        hR=_lerp_hand(press_R, g_hR, 0.90),
        hL=_lerp_hand(press_L, g_hL, 0.90),
        fL=(0.16, -0.14, 0.09), fR=(-0.14, 0.16, 0.09),
        pole_R=(-0.55, 0.44, 0.95), pole_L=(0.55, 0.44, 0.95),
        lpole_L=(0.13, -0.70, 0.55), lpole_R=(-0.13, -0.70, 0.55),
        gripR=0.95, gripL=0.95,
    )
    stand = P(
        g,
        pole_R=(-0.55, 0.45, 0.95), pole_L=(0.55, 0.45, 0.95),
        lpole_L=(0.12, -0.70, 0.55), lpole_R=(-0.12, -0.70, 0.55),
    )
    return (24, [(0, ledge_catch), (6, mantle_press), (13, step_up), (19, settle), (24, stand)])


# ── mocap run (Quaternius UAL Sprint_Loop, CC0) ──────────────────────────────
MOCAP_DIR = __import__("os").path.join(__import__("os").path.dirname(__file__), "mocap")


def _load_mocap(name):
    import json
    import os
    with open(os.path.join(MOCAP_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)["frames"]


def _pole(joint, a, b, push=0.5):
    """Pole target beyond a bent joint: away from the a-b midpoint through the joint."""
    j, a, b = V(*joint), V(*a), V(*b)
    d = j - (a + b) * 0.5
    if d.length < 1e-4:
        d = V(0, -1, 0)
    return tuple(j + d.normalized() * push)


FOREARM = 0.24           # m elbow -> wrist


def _calm(q, family, bone):
    """Two-handed weapons: halve the sprinter's shoulder twist so the weapon doesn't
    swing around (the legs and pelvis keep the full motion)."""
    if family in ("sword", "csword", "chains", "bow") or bone not in ("Spine_02", "Chest"):
        return q
    from mathutils import Quaternion
    return list(Quaternion().slerp(Quaternion(q), 0.5))


def mocap_run_keys(g, family, clip="ual_sprint_loop.json"):
    """Run cycle driven by real motion capture: pelvis, spine, neck and head rotations,
    foot placement and roll, knee direction; free arms pump with the mocap arms while
    weapon hands keep their grip (chest-relative carry)."""
    frames = _load_mocap(clip)
    hands = run_hands_fast(family, g)
    keys = []
    for i, f in enumerate(frames):
        po = f["pelvis_off"]
        hip_c = V(po[0], po[1], 0.93 + po[2])
        pose = P(g, hips=(po[0], 0.0, po[2]), hipsrot=[],
                 rawrot={b: _calm(f[b], family, b) for b in ("Hips", "Spine_01", "Spine_02", "Chest", "Neck", "Head")},
                 spine=[], chest=[], head=[])
        for side, sx in (("L", 1), ("R", -1)):
            ank = f["ankle_" + side]
            pose["f" + side] = (ank[0] * 1.12, ank[1], max(0.075, ank[2] - 0.014))
            pose["rf" + side] = f["rot_foot_" + side]
            hip = (hip_c[0] + sx * 0.09, hip_c[1], hip_c[2])
            pose["lpole_" + side] = _pole(f["knee_" + side], hip, ank, 0.6)
        free = {"sword": ("L",), "csword": ("L",), "chains": ("L", "R"), "bow": ("R",)}.get(family, ())
        for side, sx in (("L", 1), ("R", -1)):
            wr, el = f["wrist_" + side], f["elbow_" + side]
            sh = (sx * 0.19 + po[0], po[1], 1.44 + po[2])
            # Runner's arms (22): the mocap upper arm swings as captured; the forearm hangs
            # ~90 degrees forward from the elbow (pumping fist), so the elbow is clearly bent.
            sh = tuple(f["shoulder_" + side])
            up = V(*el) - V(*sh)
            up = up.normalized() if up.length > 1e-4 else V(0, 0, -1)
            lat = V(1, 0, 0)
            fore = up.cross(lat) if sx > 0 else lat.cross(up) * -1.0
            if fore.y > 0:                          # forearm must point forward (-Y), not back
                fore = -fore
            fore = (fore.normalized() * 0.9 + V(0, 0, 0.25)).normalized()
            wr = tuple(V(*el) + fore * FOREARM)
            el = tuple(V(*el) + up * 0.02 - fore * 0.25)     # pole: behind the elbow
            if side in free:
                pose["ah" + side] = (tuple(wr), f["rot_hand_" + side])
                pose["apole_" + side] = el
            elif family in ("sword", "csword") and side == "R":
                # Sword hand pumps with the mocap arm; the blade trails low behind.
                pose["ah" + side] = (tuple(wr), V(-0.06, 0.55, -0.83), V(1, 0, 0))
                pose["apole_" + side] = el
            elif family == "bow" and side == "L":
                bh = g["hL"]
                pose["ah" + side] = (tuple(wr), bh[1], bh[2])
                pose["apole_" + side] = _pole(el, sh, wr, 0.5)
        if family not in ("sword", "csword", "chains", "bow"):
            pose["hR"] = hands[0]
            pose.pop("hL", None)
        pose["gripL"] = pose["gripR"] = 0.85 if family in ("chains",) else pose.get("grip", 1.0)
        if family in ("sword", "csword"):
            pose["gripL"] = 0.8
        keys.append((i * 1, pose))
    n = len(frames)
    keys.append((n, None))
    return (n, keys)


def locomotion(g, family):
    hands_w = run_hands(family, g)
    hands_r = run_hands_fast(family, g)
    if hands_w[1] is None:
        hands_w = (hands_w[0], None)
    C = {}
    C["Anim_Walk"] = _loop(lambda ph: _strip(gait_pose(g, family, ph, WALK, hands_w)), WALK["frames"])
    C["Anim_Run"] = mocap_run_keys(g, family)              # real sprint (Quaternius UAL, CC0)
    C["Anim_Jump"] = jump_keys(g, family)
    C["Anim_Fall"] = fall_keys(g, family)
    C["Anim_Dash"] = dash_keys(g, family)
    C["Anim_Climb"] = climb_keys(g, family)
    C["Anim_Climb_Top"] = climb_keys(g, family, top=True)
    C["Anim_Climb_Enter"] = climb_enter_keys(g, family)
    C["Anim_Climb_Exit"] = climb_exit_keys(g, family)
    return C


def _strip(pose):
    if pose.get("hL") is None:
        pose.pop("hL", None)
    return pose


# ── Sword family (Soldier): one-handed sabre, whole-body swings ───────────────
def guard_sword():
    hR = (V(-0.24, -0.30, 1.10), V(0.15, -0.70, 0.70), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.07), spine=[("X", 7)], chest=[("Z", -8)], head=[("Z", 6)],
                hipsrot=[("Z", -6)], hR=hR, hL=fist_L((0.22, -0.22, 1.10)),
                fL=(0.15, -0.14, 0.09), fR=(-0.15, 0.16, 0.09), grip=1.0, gripL=0.75)


def _body_turn(theta):
    hips_z = max(-40.0, min(40.0, theta * 0.30))
    chest_z = max(-50.0, min(50.0, theta * 0.36))
    return hips_z, chest_z


def _sword_hand(theta, lift, back=False, radius=0.42):
    """Sword hand on the slash arc. theta is the blade's WORLD heading (0 = ahead,
    - = right, + = left): the pelvis + chest turn carries part of it, so the blade
    and hand are authored relative to the turned chest."""
    turn = sum(_body_turn(theta))
    a = math.radians(max(-70.0, min(42.0, theta * 0.95 - turn)))
    p = V(math.sin(a) * radius - 0.08, -0.02 - math.cos(a) * radius, 1.18 + 0.30 * lift)
    b = math.radians(theta - turn)
    d = V(math.sin(b), -math.cos(b), lift)
    n = V(0, 0, 1) if back else V(0, 0, -1)
    return (p, d.normalized(), n)


def slash(g, theta, lift=0.0, lunge=0.0, step=0.0, back=False, crouch=0.0, air=False, step_foot="L", reach=0.42):
    """One key of a whole-body slash: pelvis and chest drive the blade, the free arm
    counterbalances, the front foot steps in on the strike."""
    hips_z, chest_z = _body_turn(theta)
    # free arm: forward/across while winding right, pulled back and out on the follow-through
    k = max(-1.0, min(1.0, theta / 110.0))
    hl = fist_L((0.20 + 0.16 * max(0.0, k), -0.26 + 0.40 * max(0.0, k) + 0.08 * min(0.0, k), 1.12 + 0.06 * abs(k)))
    pose = P(g, hR=_sword_hand(theta, lift, back, reach), hL=hl,
             hipsrot=[("Z", hips_z), ("Y", -4.0 * k)],
             chest=[("Z", chest_z), ("Y", -6.0 * lift * (1 if theta < 0 else -1))],
             spine=[("X", 8 + 14 * lunge + 6 * max(0.0, -lift))],
             head=[("Z", -(hips_z + chest_z) * 0.75), ("X", -6 * lunge)],
             hips=(0.03 * k, 0.03 - 0.16 * lunge, -0.08 - 0.10 * crouch - 0.04 * lunge))
    if air:
        pose.update(fL=(0.12, -0.14, 0.48), fR=(-0.12, 0.08, 0.38), hips=(0, 0, 0.0))
    else:
        if step_foot == "L":
            pose.update(fL=(0.16, -0.14 - 0.34 * step, 0.09), fR=(-0.15, 0.16 + 0.06 * step, 0.09))
        else:
            pose.update(fR=(-0.18 - 0.06 * step, -0.02 - 0.30 * step, 0.09), fL=(0.15, 0.10 + 0.06 * step, 0.09))
    return pose


def _sweep(g, th0, th1, l0, l1, t0, t1, *, wind=None, end=24, back=False, lunge=1.0, step_foot="L",
           over=0.12, air=False, crouch=0.0, reach=0.42, n=5, planted=False):
    """Wind-up -> fast sweep over frames t0..t1 -> follow-through overshoot -> settle."""
    keys = [(0, slash(g, 0.0, 0.0, air=air) if air else g)]
    w0 = th0 + (th0 - th1) * 0.10
    wf, wl = (wind if wind is not None else (max(2, t0 - 3), l0 + 0.05))
    keys.append((wf, slash(g, w0, wl, lunge=-0.25 * lunge, step=0.0, back=back, crouch=crouch, air=air,
                           step_foot=step_foot, reach=reach)))
    for i in range(n + 1):
        u = i / n
        e = u ** 0.85
        keys.append((round(t0 + (t1 - t0) * u),
                     slash(g, lerp(th0, th1, e), lerp(l0, l1, e), lunge=lunge * min(1.0, 0.15 + 1.3 * u),
                           step=0.0 if planted else min(1.0, 0.2 + 1.2 * u), back=back, crouch=crouch, air=air,
                           step_foot=step_foot, reach=reach)))
    ft = min(end - 6, t1 + 4)
    keys.append((ft, slash(g, th1 + (th1 - th0) * over, l1 - 0.05, lunge=lunge * 0.7, step=0.0 if planted else 1.0,
                           back=back, crouch=crouch, air=air, step_foot=step_foot, reach=reach)))
    keys.append((end, slash(g, 0.0, 0.0, air=True) if air else g))
    return (end, keys)


# -- csword family (Dragon / Queen): extending gold blade, planted whip-swings --
def guard_csword():
    hR = (V(-0.26, -0.26, 1.04), V(0.20, -0.75, 0.30), V(1, 0, 0))
    return dict(hips=(0, 0.02, -0.08), spine=[("X", 6)], chest=[("Z", -12)], head=[("Z", 10)],
                hipsrot=[("Z", -10)], hR=hR, hL=fist_L((0.22, -0.16, 1.06)),
                fL=(0.17, -0.16, 0.09), fR=(-0.17, 0.18, 0.09), grip=1.0, gripL=0.75)


# Mirrored in src/xianqi/combat/fighter.py CSWORD_WINDOWS.
CSWORD_WINDOWS = {"Anim_Combo_1": ((6, 13),), "Anim_Combo_2": ((6, 13),), "Anim_Combo_3": ((15, 21),),
                  "Anim_Air_Swing": ((5, 11),), "Anim_Special_Spin": ((36, 42),)}


def csword_clips(g):
    """Whip-swings with the arm at full stretch and the feet planted: the blade does the
    travelling (it extends at runtime), not the fighter."""
    C = {}
    C["Anim_Combo_1"] = _sweep(g, -125, 110, 0.35, 0.22, 6, 13, wind=(3, 0.5), end=26, lunge=0.35, reach=0.50,
                               planted=True, over=0.10)
    C["Anim_Combo_2"] = _sweep(g, 110, -120, -0.45, 0.95, 6, 13, wind=(3, -0.55), end=26, lunge=0.35, reach=0.50,
                               planted=True, back=True, step_foot="R")
    C["Anim_Combo_3"] = _leap_cleave(g)
    C["Anim_Air_Swing"] = _sweep(g, -110, 95, 0.30, -0.10, 5, 11, wind=(2, 0.4), end=24, air=True, lunge=0.0,
                                 reach=0.50)
    S = lambda th, lf, **kw: slash(g, th, lf, **kw)
    out = P(S(-100, 0.12, lunge=0.0, air=True), spine=[("X", 2)], head=[("X", -8)],
            hL=fist_L((0.50, 0.10, 1.25)),
            fL=(0.20, -0.14, 0.26), fR=(-0.18, 0.12, 0.22))             # compact spin: knees bent, arm trailing
    k = [(0, g), (6, out)]
    for f in range(10, 34, 6):
        bob = out["hips"]
        k.append((f, P(out, hips=(bob[0], bob[1], bob[2] - 0.02 * ((f // 6) % 2)))))
    for i in range(5):
        u = i / 4
        k.append((36 + round(6 * u), S(lerp(-115, 110, u), lerp(0.15, 0.08, u), lunge=0.4 + 0.6 * u, crouch=0.6)))
    k.append((46, S(125, 0.0, lunge=0.8)))
    k.append((58, g))
    C["Anim_Special_Spin"] = (58, k)
    return C


def _leap_cleave(g):
    """Dragon combo 3 (25): crouch, leap (the jump itself is a runtime impulse), both arms
    swing far up and back over the head with the chest arched, then a huge overhead
    cleave down the centre line into a landing crouch. Hit frames 15-21."""
    def hands(p, d):
        p, d = V(*p), V(*d).normalized()
        return dict(hR=(p, d, V(1, 0, 0)), hL=fist_L((p.x + 0.09, p.y + 0.03, p.z - 0.05)))
    air = dict(fL=(0.13, -0.10, 0.34), fR=(-0.13, 0.12, 0.26))
    crouch = P(g, **hands((-0.10, -0.24, 0.92), (0.1, -0.6, -0.8)), spine=[("X", 22)], head=[("X", -12)],
               hips=(0, 0.02, -0.24), chest=[("Z", 0)], hipsrot=[("Z", 0)])
    rise = P(g, **hands((-0.06, -0.10, 1.80), (0.0, -0.2, 1.0)), spine=[("X", -4)], head=[("X", -10)],
             hips=(0, 0.0, 0.0), chest=[("Z", 0)], hipsrot=[("Z", 0)], **air)
    cock = P(rise, **hands((-0.04, 0.12, 1.96), (0.0, 0.85, 0.5)), spine=[("X", -18)], head=[("X", -16)])
    over = P(rise, **hands((-0.06, -0.20, 1.92), (0.0, -0.7, 0.7)), spine=[("X", 4)], head=[("X", -4)])
    mid = P(rise, **hands((-0.08, -0.48, 1.42), (0.0, -0.9, -0.4)), spine=[("X", 20)], head=[("X", 4)])
    low = P(g, **hands((-0.08, -0.46, 0.98), (0.0, -0.5, -0.86)), spine=[("X", 34)], head=[("X", 10)],
            hips=(0, 0.04, -0.20), chest=[("Z", 0)], hipsrot=[("Z", 0)],
            fL=(0.17, -0.26, 0.09), fR=(-0.17, 0.20, 0.09))
    return (38, [(0, g), (4, crouch), (8, rise), (13, cock), (16, over), (18, mid), (21, low), (28, low), (38, g)])


# Active (hit) frames per sword clip; mirrored in src/xianqi/combat/fighter.py SWORD_WINDOWS.
SWORD_WINDOWS = {
    "Anim_Combo_1": ((5, 10),), "Anim_Combo_2": ((5, 10),), "Anim_Combo_3": ((8, 14),),
    "Anim_Air_Swing": ((5, 10),),
    "Anim_Special_Spiral": ((6, 11), (17, 22), (29, 36)),
    "Anim_Ult_Cast": ((22, 29),),
}


def sword_clips(g):
    C = {}
    # Fast left-right-left chain: each swing ~0.37 s, the whole body drives the blade.
    C["Anim_Combo_1"] = _sweep(g, -105, 85, 0.45, -0.12, 5, 10, wind=(2, 0.55), end=22)            # R -> L
    C["Anim_Combo_2"] = _sweep(g, 95, -100, 0.30, 0.18, 5, 10, wind=(2, 0.35), end=22, back=True,
                               step_foot="R")                                                       # L -> R
    C["Anim_Combo_3"] = _sweep(g, -115, 95, 0.85, -0.35, 8, 14, wind=(4, 1.0), end=30, lunge=1.5,
                               crouch=0.6, over=0.16)                                               # big R -> L (left-right-LEFT)
    C["Anim_Air_Swing"] = _sweep(g, -100, 85, 0.35, -0.20, 5, 10, wind=(2, 0.45), end=24, air=True, lunge=0.0)

    # Special "spiral cloud": coil, then three flowing slashes - rising, falling, wide.
    S = lambda th, lf, **kw: slash(g, th, lf, **kw)
    k = [(0, g), (4, S(-125, -0.30, lunge=-0.3, crouch=1.0))]
    for i in range(4):                                    # 1: rising diagonal R -> L
        u = i / 3
        k.append((6 + round(5 * u), S(lerp(-115, 90, u), lerp(-0.30, 0.75, u), lunge=0.5 + 0.6 * u, step=u,
                                      crouch=1.0 - u)))
    k.append((14, S(105, 0.95, lunge=0.6, step=1.0)))
    for i in range(4):                                    # 2: falling diagonal L -> R (backhand)
        u = i / 3
        k.append((17 + round(5 * u), S(lerp(100, -95, u), lerp(0.90, -0.30, u), lunge=0.6 + 0.4 * u, step=1.0,
                                       back=True, step_foot="R", crouch=0.5 * u)))
    k.append((25, S(-120, -0.15, lunge=0.2, step=0.4, crouch=0.9)))
    for i in range(5):                                    # 3: wide horizontal R -> L, lunging
        u = i / 4
        k.append((29 + round(7 * u), S(lerp(-120, 110, u), lerp(0.15, 0.05, u), lunge=0.4 + 1.1 * u, step=u,
                                       crouch=0.6 - 0.6 * u)))
    k.append((40, S(125, 0.0, lunge=1.0, step=1.0)))
    k.append((54, g))
    C["Anim_Special_Spiral"] = (54, k)

    # Advisor ult throw (23): the free left hand flicks a blade forward.
    cock = P(g, hL=(V(0.06, -0.02, 1.42), V(0.0, -0.3, 0.95), V(0, 0, -1)), chest=[("Z", 14)],
             hipsrot=[("Z", 6)], head=[("Z", -10)])
    flick = P(g, hL=(V(0.10, -0.56, 1.42), V(0.0, -1.0, 0.1), V(0, 0, -1)), chest=[("Z", -16)],
              hipsrot=[("Z", -8)], spine=[("X", 10)], head=[("Z", 12)], gripL=0.2)
    C["Anim_Throw"] = (18, [(0, g), (4, cock), (8, flick), (11, flick), (18, g)])

    # Ultimate: one huge ~200 degree slice - deep coil, a held beat, then an explosive sweep.
    coil = S(-125, 0.05, lunge=-0.4, crouch=1.4)
    coil["hL"] = fist_L((0.30, -0.42, 1.30))           # free hand aims at the enemy
    held = P(coil, hips=(coil["hips"][0], coil["hips"][1] + 0.02, coil["hips"][2] - 0.02))
    k = [(0, g), (10, coil), (19, held)]
    for i in range(6):
        u = i / 5
        k.append((22 + round(7 * u), S(lerp(-115, 100, u ** 0.9), lerp(0.20, 0.10, u), lunge=0.3 + 1.4 * u,
                                       step=u, crouch=1.2 * (1 - u))))
    k.append((34, S(118, 0.0, lunge=1.5, step=1.0)))
    k.append((44, P(S(110, 0.0, lunge=1.2, step=1.0), spine=[("X", 18)])))
    k.append((60, g))
    C["Anim_Ult_Cast"] = (60, k)
    return C
