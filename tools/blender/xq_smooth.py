"""
Motion smoothing shared by every baked clip.

Clips are authored as a few key poses. Interpolating those directly looks mechanical:
the hands cut straight through a turning body, every joint starts and stops on the same
frame, planted feet slide to their next spot and held poses freeze. `densify` turns the
key poses into one control pose per frame instead:

    * hand and elbow targets are interpolated relative to the CHEST, so they travel on the
      arc the body carries them along;
    * keys are joined by a curve that keeps its speed through them (monotone cubic, so a
      planted foot can never dip under the floor);
    * a small Gaussian removes the remaining speed jumps (loops are filtered cyclically,
      one-shots keep their exact first and last pose);
    * overlapping action: the head and the free hand trail the chest by a frame or two;
    * shoulders follow raised / reaching hands; a foot that travels along the floor steps;
    * a held pose keeps breathing a little instead of freezing.

A two-handed grip is re-derived from the right hand, so it never slips.
Timing is untouched: hit windows in combat/fighter.py stay valid.
"""

from __future__ import annotations

import math

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

BODY = ("Hips", "Spine_01", "Spine_02", "Chest", "Neck", "Head")
SIDES = ("L", "R")

SIGMA = 1.15                 # frames: enough to round a speed jump, too little to blur a strike
NO_STEP = ("Climb", "Air", "Jump", "Fall", "Dash", "Run", "Walk", "Plunge", "Heli")   # own foot paths
NO_BREATH = ("Death", "Climb", "Jump", "Fall", "Dash", "Aim_Enter", "Run", "Walk")
STEP_LIFT = 0.34             # step height per metre travelled
STEP_MAX = 0.085


# ── recording: one key pose -> plain numbers ─────────────────────────────────
def _chest(arm):
    return arm.pose.bones["Chest"].matrix @ arm.data.bones["Chest"].matrix_local.inverted()


def record(arm, ctrls):
    """Read the control rig right after a key pose was applied."""
    bpy.context.view_layer.update()
    Di = _chest(arm).inverted()
    Dq = Di.to_quaternion()
    r = {"hips": np.array(arm.pose.bones["Hips"].location)}
    for b in arm.pose.bones:
        r["q:" + b.name] = np.array(b.rotation_quaternion)
        if b.name.startswith("WeaponSocket"):
            r["l:" + b.name] = np.array(b.location)
    for s in SIDES:
        h = ctrls[f"IK_Hand_{s}"]
        r["p:hand" + s] = np.array(Di @ h.location)
        r["q!hand" + s] = np.array(Dq @ h.rotation_quaternion)
        r["p:pole" + s] = np.array(Di @ ctrls[f"Pole_Arm_{s}"].location)
        f = ctrls[f"IK_Foot_{s}"]
        r["p:foot" + s] = np.array(f.location)
        r["q!foot" + s] = np.array(f.rotation_quaternion)
        r["p:knee" + s] = np.array(ctrls[f"Pole_Leg_{s}"].location)
    return r


# ── curves ───────────────────────────────────────────────────────────────────
def _tangents(t, v, cyclic):
    """Monotone (Fritsch-Carlson, harmonic mean) tangents: smooth through moving keys, flat
    at a turning point, never overshooting."""
    n = len(t)
    m = np.zeros_like(v)
    if n < 2:
        return m
    h = np.diff(t)[:, None]
    d = np.diff(v, axis=0) / h
    a, b = d[:-1], d[1:]
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    same = a * b > 1e-12
    with np.errstate(divide="ignore", invalid="ignore"):
        hm = (w1 + w2) / (w1 / a + w2 / b)
    m[1:-1] = np.where(same, hm, 0.0)
    if cyclic:
        a, b = d[-1], d[0]
        m[0] = m[-1] = np.where(a * b > 1e-12, 2 * a * b / np.where(np.abs(a + b) < 1e-12, 1.0, a + b), 0.0)
    return m


def _sample(t, v, length, cyclic):
    m = _tangents(t, v, cyclic)
    out = np.empty((length + 1, v.shape[1]))
    for f in range(length + 1):
        i = min(max(int(np.searchsorted(t, f, side="right")) - 1, 0), len(t) - 2)
        h = t[i + 1] - t[i]
        u = min(1.0, max(0.0, (f - t[i]) / h))
        u2, u3 = u * u, u * u * u
        out[f] = ((2 * u3 - 3 * u2 + 1) * v[i] + (u3 - 2 * u2 + u) * h * m[i]
                  + (3 * u2 - 2 * u3) * v[i + 1] + (u3 - u2) * h * m[i + 1])
    return out


def _gauss(x, sigma, cyclic):
    if sigma <= 0.0 or len(x) < 4:
        return x
    k = int(math.ceil(sigma * 3))
    w = np.exp(-0.5 * (np.arange(-k, k + 1) / sigma) ** 2)
    w /= w.sum()
    n = len(x) - 1
    idx = np.arange(-k, n + k + 1)
    if cyclic:
        pad = x[idx % n]
    else:                                    # odd reflection keeps both end poses exact
        pad = x[np.clip(np.where(idx < 0, -idx, np.where(idx > n, 2 * n - idx, idx)), 0, n)]
        lo, hi = idx < 0, idx > n
        pad = pad.copy()
        pad[lo] = 2 * x[0] - pad[lo]
        pad[hi] = 2 * x[n] - pad[hi]
    return np.stack([np.convolve(pad[:, c], w, "valid") for c in range(x.shape[1])], 1)


def _delay(x, frames, cyclic):
    """Trail by `frames`, easing in and out so one-shots still start and end on their pose."""
    n = len(x) - 1
    out = np.empty_like(x)
    for f in range(n + 1):
        lag = frames if cyclic else frames * min(1.0, f / (3.0 * frames), (n - f) / (3.0 * frames))
        s = f - lag
        if cyclic:
            s %= n
        i = min(int(s), n - 1)
        out[f] = x[i] + (x[i + 1] - x[i]) * (s - i)
    return out


def _unit(q):
    return q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9)


def _continuous(q):
    q = q.copy()
    for i in range(1, len(q)):
        if np.dot(q[i], q[i - 1]) < 0.0:
            q[i] = -q[i]
    return q


# ── extra life ───────────────────────────────────────────────────────────────
def _steps(foot, t, keys):
    """A planted foot that moves to a new spot lifts on the way."""
    for i in range(len(t) - 1):
        a, b = keys[i], keys[i + 1]
        if a[2] > 0.13 or b[2] > 0.13:
            continue
        # merge consecutive keys of one step so it lifts once
        if i and np.hypot(*(keys[i] - keys[i - 1])[:2]) > 0.02 and keys[i - 1][2] <= 0.13:
            continue
        j = i + 1
        while j + 1 < len(t) and np.hypot(*(keys[j + 1] - keys[j])[:2]) > 0.02 and keys[j + 1][2] <= 0.13:
            if np.dot((keys[j + 1] - keys[j])[:2], (keys[i + 1] - keys[i])[:2]) < 0:
                break                                       # stepping back is another step
            j += 1
        dist = float(np.hypot(*(keys[j] - keys[i])[:2]))
        if dist < 0.05:
            continue
        lift = min(STEP_MAX, STEP_LIFT * dist)
        for f in range(int(t[i]), int(t[j]) + 1):
            u = (f - t[i]) / (t[j] - t[i])
            foot[f, 2] += lift * math.sin(math.pi * u) ** 2


def _still_spans(t, tracks):
    out, i = [], 0
    while i < len(t) - 1:
        j = i
        while j + 1 < len(t) and all(np.abs(v[j + 1] - v[i]).max() < 1e-4 for v in tracks):
            j += 1
        if t[j] - t[i] >= 6:
            out.append((int(t[i]), int(t[j])))
        i = max(j, i + 1)
    return out


def _turn(q, axis, rad):
    """Rotate bone-local (rest-relative) quaternion `q` by `rad` about an axis given in bone space."""
    return Quaternion(q) @ Quaternion(axis, rad)


def densify(arm, ctrls, name, length, recs, *, derived_left=False, cyclic=False, sigma=None, lags=True):
    """[(frame, record)] -> list of per-frame records."""
    t = np.array([f for f, _ in recs], float)
    sig = SIGMA if sigma is None else sigma
    if len(t) > length * 0.8:
        sig = max(sig, 1.0)                          # motion capture: only take the jitter out
    out = {}
    raw = {k: np.stack([r[k] for _, r in recs]) for k in recs[0][1]}
    for k in raw:
        if k[0] == "q":
            raw[k] = _continuous(raw[k])
    for k, v in raw.items():
        if np.ptp(v, axis=0).max() < 1e-7:
            out[k] = np.repeat(v[:1], length + 1, 0)
            continue
        closed = cyclic and np.abs(v[0] - v[-1]).max() < 1e-4
        x = _sample(t, v, length, closed)
        if k.startswith("p:foot") and not any(w in name for w in NO_STEP):
            _steps(x, t, v)
        x = _gauss(x, sig, closed)
        if lags:
            lag = {"q:Neck": 0.8, "q:Head": 1.6}.get(k, 0.0)
            if k in ("p:handL", "q!handL") and not derived_left:
                lag = 0.0 if "Bow" in name or "Aim" in name or "Nuke" in name or "Climb" in name else 1.0
            if lag:
                x = _delay(x, lag, closed)
        out[k] = _unit(x) if k[0] == "q" else x
    if not any(w in name for w in NO_BREATH) and not cyclic:
        for a, b in _still_spans(t, [raw["p:handR"], raw["hips"], raw["q:Chest"]]):
            for f in range(a, b + 1):
                u = (f - a) / (b - a)
                # Settles into the pose; a hold in the middle of a clip comes back out of it.
                w = u * u * (3 - 2 * u) if b >= length else math.sin(math.pi * u) ** 2
                out["hips"][f] += np.array(arm.data.bones["Hips"].matrix_local.to_quaternion().inverted()
                                           @ Vector((0.0, 0.0, -0.014 * w)))
                ax = arm.data.bones["Chest"].matrix_local.to_quaternion().inverted() @ Vector((1, 0, 0))
                out["q:Chest"][f] = np.array(_turn(out["q:Chest"][f], ax, math.radians(2.2) * w))
    frames = [{k: v[f] for k, v in out.items()} for f in range(length + 1)]
    if derived_left:
        r = recs[0][1]
        R0 = Matrix.LocRotScale(Vector(r["p:handR"]), Quaternion(r["q!handR"]), None)
        L0 = Matrix.LocRotScale(Vector(r["p:handL"]), Quaternion(r["q!handL"]), None)
        K = R0.inverted() @ L0
        for fr in frames:
            M = Matrix.LocRotScale(Vector(fr["p:handR"]), Quaternion(fr["q!handR"]).normalized(), None) @ K
            fr["p:handL"], fr["q!handL"] = np.array(M.translation), np.array(M.to_quaternion())
    return frames


def _shoulders(arm, fr):
    """Collar bones follow the hands: up with a raised arm, forward with a reach."""
    for s, sx in (("L", 1.0), ("R", -1.0)):
        x, y, z = fr["p:hand" + s]
        smooth = lambda v: (lambda c: c * c * (3 - 2 * c))(max(0.0, min(1.0, v)))
        up = 15.0 * smooth((z - 1.12) / 0.65) - 3.0
        fwd = 11.0 * smooth((-y - 0.16) / 0.42) - 4.0 * smooth((y + 0.02) / 0.3)
        cross = 5.0 * smooth(-x * sx / 0.3)              # reaching across the body
        rest = arm.data.bones[f"Clavicle_{s}"].matrix_local.to_quaternion()
        q = Quaternion((0, 0, 1), math.radians(-sx * (fwd + cross))) @ Quaternion((0, 1, 0), math.radians(-sx * up))
        arm.pose.bones[f"Clavicle_{s}"].rotation_quaternion = rest.inverted() @ q @ rest


def apply(arm, ctrls, fr, shoulders=True):
    pb = arm.pose.bones
    for b in pb:
        b.rotation_quaternion = Quaternion(fr["q:" + b.name])
        b.location = Vector(fr["l:" + b.name]) if "l:" + b.name in fr else (0, 0, 0)
    pb["Hips"].location = Vector(fr["hips"])
    if shoulders:
        _shoulders(arm, fr)
    bpy.context.view_layer.update()
    D = _chest(arm)
    Dq = D.to_quaternion()
    for s in SIDES:
        h = ctrls[f"IK_Hand_{s}"]
        h.location = D @ Vector(fr["p:hand" + s])
        h.rotation_quaternion = Dq @ Quaternion(fr["q!hand" + s])
        ctrls[f"Pole_Arm_{s}"].location = D @ Vector(fr["p:pole" + s])
        f = ctrls[f"IK_Foot_{s}"]
        f.location = Vector(fr["p:foot" + s])
        f.rotation_quaternion = Quaternion(fr["q!foot" + s])
        ctrls[f"Pole_Leg_{s}"].location = Vector(fr["p:knee" + s])
    bpy.context.view_layer.update()


# ── after the bake: elbows that flip ─────────────────────────────────────────
ARMS = tuple(f"{b}_{s}" for b in ("UpperArm", "LowerArm", "Hand") for s in SIDES)


def despike(arm, act, limit=0.30, rounds=4):
    """When a hand passes close to its shoulder the IK elbow can swing round within one frame.
    Spread only those moments over their neighbours; the rest of the clip is left as baked."""
    curves = act.layers[0].strips[0].channelbag(arm.animation_data.action_slot).fcurves
    for bone in ARMS:
        path = f'pose.bones["{bone}"].rotation_quaternion'
        fcs = [curves.find(path, index=i) for i in range(4)]
        if any(fc is None for fc in fcs):
            continue
        co = []
        for fc in fcs:
            c = np.empty(len(fc.keyframe_points) * 2)
            fc.keyframe_points.foreach_get("co", c)
            co.append(c)
        q = _continuous(np.stack([c[1::2] for c in co], 1))
        if len(q) < 8:
            continue
        hit = False
        for _ in range(rounds):
            acc = np.zeros(len(q))
            acc[1:-1] = 2.0 * np.linalg.norm(q[2:] - 2.0 * q[1:-1] + q[:-2], axis=1)
            m = np.clip((acc - limit) / limit, 0.0, 1.0)
            if m.max() <= 0.0:
                break
            hit = True
            m = np.max([np.roll(m, k) for k in (-2, -1, 0, 1, 2)], axis=0)
            m = _gauss(m[:, None], 1.2, False)
            q = _unit(q + (_gauss(q, 1.8, False) - q) * np.clip(m, 0.0, 1.0))
        if not hit:
            continue
        for i, fc in enumerate(fcs):
            co[i][1::2] = q[:, i]
            fc.keyframe_points.foreach_set("co", co[i])
            fc.update()
