"""
Queen: agile gold dragon-scale armour + dragon-head helm (generated, Blender Z-up, faces -Y).

Every piece is a closed solid weighted 100% to one bone, like the other accessories:
scale-mail torso and skirt, layered scale pauldrons, scaled sleeves and thighs,
vambraces, gauntlets, knee cops, greaves, sabatons, a collar and a dragon helm with
snout, jaw, teeth, ruby eyes, swept horns, cheek fins and a dorsal crest.

`build(morph)` returns [(bone, material_index, bmesh)] with:
    0 = polished gold (scales), 1 = deep gold (under-plates), 2 = ruby (eyes).
"""

from __future__ import annotations

import math

import bmesh
from mathutils import Matrix, Vector

GOLD, DEEP, RUBY, CORE = 0, 1, 2, 3          # CORE = glowing gel inside the helm, seen through the eyes (26)
EYE_N = lambda sx: Vector((sx * 0.78, -0.30, 0.55)).normalized()
EYE_C = lambda sx: Vector((sx * 0.082, -0.092, 1.764))
EYE_HOLE = (0.036, 0.021)

# Leaf-shaped scale outline: u across [-1, 1], v down [0 top .. 1 pointed tip].
_OUTLINE = [(0.0, -0.06), (0.55, -0.02), (0.92, 0.22), (0.88, 0.55), (0.50, 0.84), (0.0, 1.0),
            (-0.50, 0.84), (-0.88, 0.55), (-0.92, 0.22), (-0.55, -0.02)]


def _finish(bm):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def scale(anchor, U, V, N, w, h, tilt=0.35, curve=0.10, thick=0.006):
    """One overlapping scale: top edge at `anchor`, hanging along V, bulging along N."""
    bm = bmesh.new()
    anchor, U, V, N = Vector(anchor), Vector(U).normalized(), Vector(V).normalized(), Vector(N).normalized()

    def pt(u, v, lift):
        bulge = curve * (1.0 - u * u) * w + tilt * max(v, 0.0) * h * 0.25 + lift
        return anchor + U * (u * w * 0.5) + V * (v * h) + N * bulge

    front = [bm.verts.new(pt(u, v, 0.0)) for u, v in _OUTLINE]
    back = [bm.verts.new(pt(u, v, -thick)) for u, v in _OUTLINE]
    fc = bm.verts.new(pt(0.0, 0.48, thick * 1.6))           # raised central ridge
    rc = bm.verts.new(pt(0.0, 0.84, thick * 0.9))
    bc = bm.verts.new(pt(0.0, 0.48, -thick))
    n = len(_OUTLINE)
    for i in range(n):
        j = (i + 1) % n
        hub = rc if i in (3, 4, 5, 6) else fc
        bm.faces.new((hub, front[i], front[j]))
        bm.faces.new((bc, back[j], back[i]))
        bm.faces.new((front[i], back[i], back[j], front[j]))
    bm.faces.new((fc, front[3], rc))
    bm.faces.new((fc, rc, front[7]))
    return _finish(bm)


def loft(points, radii, seg=16, up=(0, 0, 1), cap=True):
    """Tube through `points`; radii[i] = (a, b) ellipse (side, up) or a float. 0 radius -> tip."""
    bm = bmesh.new()
    P = [Vector(p) for p in points]
    rings = []
    upv = Vector(up)
    for i, p in enumerate(P):
        t = (P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]).normalized()
        side = t.cross(upv)
        if side.length < 1e-4:
            side = t.cross(Vector((1, 0, 0)))
        side.normalize()
        u2 = side.cross(t).normalized()
        r = radii[i]
        a, b = (r, r) if isinstance(r, (int, float)) else r
        if a < 1e-5 and b < 1e-5:
            rings.append([bm.verts.new(p)])
            continue
        rings.append([bm.verts.new(p + side * (a * math.cos(2 * math.pi * k / seg))
                                   + u2 * (b * math.sin(2 * math.pi * k / seg))) for k in range(seg)])
    for r0, r1 in zip(rings, rings[1:]):
        if len(r0) == 1 and len(r1) == 1:
            continue
        if len(r0) == 1:
            for k in range(seg):
                bm.faces.new((r0[0], r1[k], r1[(k + 1) % seg]))
        elif len(r1) == 1:
            for k in range(seg):
                bm.faces.new((r0[k], r0[(k + 1) % seg], r1[0]))
        else:
            for k in range(seg):
                bm.faces.new((r0[k], r0[(k + 1) % seg], r1[(k + 1) % seg], r1[k]))
    if cap:
        for ring in (rings[0], rings[-1]):
            if len(ring) > 2:
                bm.faces.new(ring)
    return _finish(bm)


def ellipsoid(center, radii, rot=Matrix.Identity(3), u=20, v=12):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0)
    m = Matrix.Translation(Vector(center)) @ rot.to_4x4() @ Matrix.Diagonal((*radii, 1.0))
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return _finish(bm)


def horn(base, ctrl, tip, r0, seg=10, steps=8):
    """Quadratic-Bezier horn tapering to a point."""
    b, c, t = Vector(base), Vector(ctrl), Vector(tip)
    pts, rad = [], []
    for i in range(steps + 1):
        s = i / steps
        pts.append(b * (1 - s) ** 2 + c * 2 * s * (1 - s) + t * s * s)
        rad.append(r0 * (1.0 - s) ** 0.9)
    return loft(pts, rad, seg=seg, up=(1, 0, 0))


def _rot_from(x, y, z):
    return Matrix((x, y, z)).transposed()


# ── body surfaces ─────────────────────────────────────────────────────────────
def _interp(table, z):
    for (z0, a0, b0), (z1, a1, b1) in zip(table, table[1:]):
        if z0 >= z >= z1:
            f = (z0 - z) / (z0 - z1)
            return a0 + (a1 - a0) * f, b0 + (b1 - b0) * f
    return table[0][1:] if z > table[0][0] else table[-1][1:]


def _torso_bone(z):
    return "Chest" if z > 1.30 else "Spine_02" if z > 1.17 else "Spine_01" if z > 1.04 else "Hips"


def build(morph) -> list:
    """Agile cut: small flat scales hugging the body, sleek blade pauldrons, split tassets."""
    g, gt = morph.girth, morph.girth * morph.torso
    lm = morph.limbs
    out = []
    add = out.append

    # Torso radii (half-width X, half-depth Y): tight over the skin mesh, narrow waist.
    T = [(1.52, 0.140, 0.110), (1.45, 0.188, 0.130), (1.36, 0.205, 0.144), (1.24, 0.182, 0.128),
         (1.10, 0.158, 0.114), (0.98, 0.176, 0.124), (0.88, 0.182, 0.128)]
    T = [(z, a * gt, b * gt) for z, a, b in T]

    # Fitted under-cuirass (deep gold), one per spine bone.
    for z0, z1, bone in ((1.53, 1.29, "Chest"), (1.31, 1.16, "Spine_02"), (1.18, 1.03, "Spine_01"), (1.05, 0.86, "Hips")):
        zs = [z0 - (z0 - z1) * i / 4 for i in range(5)]
        add((bone, DEEP, loft([(0, 0, z) for z in zs],
                              [tuple(r * 0.95 for r in _interp(T, z)) for z in zs], seg=28, up=(0, -1, 0))))

    # Torso: small, flat, close-set scales with a pointed tip.
    w, h, step = 0.050, 0.066, 0.032
    z, row = 1.50, 0
    while z > 0.94:
        a, b = _interp(T, z)
        perim = math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b)))
        n = max(10, round(perim / (w * 0.80)))
        for k in range(n):
            th = 2 * math.pi * (k + 0.5 * (row % 2)) / n
            p = Vector((a * math.sin(th), -b * math.cos(th), z))
            N = Vector((math.sin(th) / a, -math.cos(th) / b, 0.0)).normalized()
            U = Vector((0, 0, 1)).cross(N).normalized()
            if abs(p.x) > a * 0.80 and z > 1.38:           # free armpits for the arms
                continue
            add((_torso_bone(z - h * 0.4), GOLD, scale(p, U, (0, 0, -1), N, w, h, tilt=0.14, curve=0.06, thick=0.004)))
        z -= step
        row += 1

    # Sternum ridge: a line of narrow plates down the front, like a dragon's belly keel.
    for i in range(8):
        zc = 1.46 - i * 0.055
        a, b = _interp(T, zc)
        add((_torso_bone(zc - 0.03), DEEP, scale((0, -b - 0.006, zc), (1, 0, 0), (0, 0, -1), (0, -1, 0),
                                                 0.036, 0.06, tilt=0.2, curve=0.10, thick=0.005)))

    # Slim high collar of upswept scales.
    add(("Chest", DEEP, loft([(0, 0.0, 1.48), (0, 0.004, 1.54), (0, 0.006, 1.60), (0, 0.004, 1.63)],
                             [(0.140 * gt, 0.115 * gt), (0.084, 0.078), (0.074, 0.070), (0.072, 0.068)], seg=24, up=(0, -1, 0))))
    for k in range(16):
        th = 2 * math.pi * k / 16
        p = Vector((0.078 * math.sin(th), -0.074 * math.cos(th) + 0.004, 1.615))
        N = Vector((math.sin(th), -math.cos(th), 0.3)).normalized()
        U = Vector((0, 0, 1)).cross(N).normalized()
        add(("Neck", GOLD, scale(p, U, (N.x * 0.3, N.y * 0.3, -1), N, 0.036, 0.05, tilt=0.3, thick=0.004)))

    # Narrow belt and buckle.
    ring = [(0.180 * gt * math.sin(2 * math.pi * i / 32), -0.127 * gt * math.cos(2 * math.pi * i / 32), 0.93)
            for i in range(33)]
    add(("Hips", DEEP, loft(ring, [(0.008, 0.014)] * 33, seg=8, up=(0, 0, 1), cap=False)))
    add(("Hips", GOLD, ellipsoid((0, -0.130 * gt, 0.93), (0.030, 0.010, 0.022), u=12, v=8)))
    add(("Hips", RUBY, ellipsoid((0, -0.140 * gt, 0.93), (0.011, 0.006, 0.011), u=10, v=6)))

    # Split tassets: four strips of long pointed plates (front and back of each leg),
    # open at the sides so the legs move freely. They ride the thighs.
    for sx, sd in ((1, "L"), (-1, "R")):
        for front in (True, False):
            th0 = math.radians(28 if front else 152) * sx
            for row in range(3):
                zr = 0.915 - row * 0.075
                a, b = 0.182 * gt + row * 0.012, 0.128 * gt + row * 0.012
                for k in (-1, 0, 1):
                    th = th0 + math.radians(17) * (k + 0.5 * (row % 2) - 0.25) * sx
                    p = Vector((a * math.sin(th), -b * math.cos(th), zr))
                    N = Vector((math.sin(th) / a, -math.cos(th) / b, 0.15)).normalized()
                    U = Vector((0, 0, 1)).cross(N).normalized()
                    bone = "Hips" if row == 0 else "Thigh_" + sd
                    add((bone, GOLD, scale(p, U, (N.x * 0.15, N.y * 0.15, -1), N, 0.050, 0.11 - row * 0.012,
                                           tilt=0.2, curve=0.07, thick=0.004)))

    for sx, sd in ((1, "L"), (-1, "R")):
        # Pauldron: a small shoulder cap plus long, narrow scale blades swept back and out.
        c = Vector((0.205 * sx * g, 0.0, 1.47))
        add(("Clavicle_" + sd, DEEP, ellipsoid(c, (0.075, 0.080, 0.050),
                                                Matrix.Rotation(math.radians(-24 * sx), 3, "Y"), u=18, v=10)))
        for ri, (ox, oz, ln, cnt) in enumerate(((0.17, 1.535, 0.15, 4), (0.215, 1.515, 0.16, 5), (0.26, 1.49, 0.14, 5))):
            for k in range(cnt):
                yy = (k - (cnt - 1) / 2) * 0.034
                p = Vector((ox * sx * g, yy, oz))
                down = Vector((0.75 * sx, 0.25 + yy * 2.0, -0.62)).normalized()   # outward, back, down
                N = Vector((0.35 * sx, yy * 1.5, 0.94)).normalized()
                U = N.cross(down).normalized()
                bone = ("Clavicle_" if ri < 2 else "UpperArm_") + sd
                add((bone, GOLD, scale(p, U, down, N, 0.036, ln, tilt=0.25, curve=0.10, thick=0.005)))
        # Two thin swept spikes off the back of the shoulder.
        for k, (oy, ln) in enumerate(((0.035, 0.11), (0.06, 0.08))):
            base = Vector((0.21 * sx * g, oy, 1.53 - k * 0.02))
            add(("Clavicle_" + sd, GOLD, horn(base, base + Vector((0.03 * sx, 0.05, 0.03)),
                                               base + Vector((0.06 * sx, ln, 0.04)), 0.010, seg=6, steps=5)))

        # Shoulder-joint guard so the armpit never shows gel.
        add(("UpperArm_" + sd, DEEP, ellipsoid((0.215 * sx * g, 0.0, 1.43), (0.075, 0.072, 0.072), u=16, v=10)))
        # Upper arm: fitted scale sleeve.
        add(("UpperArm_" + sd, DEEP, loft([(0.24 * sx, 0, 1.44), (0.44 * sx, 0, 1.44)],
                                          [0.064 * lm, 0.050 * lm], seg=16, up=(0, 0, 1))))
        x, row = 0.27, 0
        while x < 0.44:
            r = (0.066 - (x - 0.27) * 0.075) * lm
            for k in range(11):
                th = 2 * math.pi * (k + 0.5 * (row % 2)) / 11
                N = Vector((0.0, math.cos(th), math.sin(th)))
                p = Vector((x * sx * g, 0.0, 1.44)) + N * r
                U = N.cross(Vector((sx, 0, 0))).normalized()
                add(("UpperArm_" + sd, GOLD, scale(p, U, (sx, 0, 0), N, 0.038, 0.05, tilt=0.15, curve=0.06, thick=0.004)))
            x += 0.028
            row += 1
        # Small pointed elbow guard.
        add(("LowerArm_" + sd, GOLD, scale((0.43 * sx, 0.046, 1.465), (0, 0, -1), (sx * 0.6, 0.3, -0.5), (0, 1, 0.1),
                                           0.045, 0.07, tilt=0.3, curve=0.18, thick=0.005)))
        # Slim bracer with overlapping blade scales along the outside of the forearm.
        xs = [0.47, 0.57, 0.67, 0.70]
        add(("LowerArm_" + sd, DEEP, loft([(xv * sx, 0, 1.44) for xv in xs],
                                          [0.046, 0.043, 0.041, 0.045], seg=18, up=(0, 0, 1))))
        for xv in (0.48, 0.53, 0.58, 0.63):
            for th in (0.0, 0.85, -0.85):
                N = Vector((0.0, -math.sin(th), math.cos(th)))
                p = Vector((xv * sx, 0, 1.44)) + N * 0.045
                U = N.cross(Vector((sx, 0, 0))).normalized()
                add(("LowerArm_" + sd, GOLD, scale(p, U, (sx, 0, 0), N, 0.032, 0.07, tilt=0.2, curve=0.08, thick=0.004)))
        # Light gauntlet: back-of-hand plate and a thin cuff.
        add(("Hand_" + sd, GOLD, ellipsoid((0.75 * sx, 0.0, 1.458), (0.042, 0.034, 0.011), u=14, v=8)))
        add(("Hand_" + sd, GOLD, loft([(0.69 * sx, 0, 1.44), (0.715 * sx, 0, 1.44)],
                                      [0.046, 0.042], seg=18, up=(0, 0, 1))))

        # Thighs: fitted scales.
        lx = 0.10 * sx
        add(("Thigh_" + sd, DEEP, loft([(lx, 0, 0.92), (lx, 0, 0.72), (lx, 0, 0.53)],
                                       [0.088 * g, 0.077 * g, 0.064 * g], seg=18, up=(0, -1, 0))))
        zt, row = 0.86, 0
        while zt > 0.55:
            r = (0.062 + (zt - 0.55) * 0.10) * lm * g + 0.008
            for k in range(13):
                th = 2 * math.pi * (k + 0.5 * (row % 2)) / 13
                N = Vector((math.sin(th), -math.cos(th), 0.0))
                p = Vector((lx, 0.0, zt)) + N * r
                U = Vector((0, 0, 1)).cross(N).normalized()
                add(("Thigh_" + sd, GOLD, scale(p, U, (0, 0, -1), N, 0.040, 0.052, tilt=0.15, curve=0.06, thick=0.004)))
            zt -= 0.032
            row += 1
        # Knee sleeve (covers the joint from behind) and pointed knee guard.
        add(("Calf_" + sd, DEEP, loft([(lx, 0, 0.62), (lx, 0, 0.52), (lx, 0.004, 0.46)],
                                      [(0.068, 0.068), (0.066, 0.066), (0.064, 0.062)], seg=18, up=(0, -1, 0))))
        # Pointed knee guard.
        add(("Calf_" + sd, GOLD, scale((lx, -0.054, 0.565), (1, 0, 0), (0, -0.15, -1), (0, -1, 0.1),
                                       0.060, 0.10, tilt=0.3, curve=0.16, thick=0.006)))
        # Slim greave: fitted shell, front keel and scales up the shin.
        zs = [0.50, 0.38, 0.24, 0.12]
        add(("Calf_" + sd, DEEP, loft([(lx, 0.010 * (0.5 - zv), zv) for zv in zs],
                                      [(0.064, 0.062), (0.058, 0.056), (0.049, 0.049), (0.051, 0.053)],
                                      seg=20, up=(0, -1, 0))))
        add(("Calf_" + sd, GOLD, loft([(lx, -0.054, 0.48), (lx, -0.050, 0.30), (lx, -0.047, 0.14)],
                                      [(0.005, 0.008), (0.005, 0.008), (0.004, 0.007)], seg=8, up=(0, -1, 0))))
        for zv in (0.47, 0.42, 0.37, 0.32, 0.27, 0.22, 0.17):
            r = 0.049 + (zv - 0.17) * 0.04
            for th in (-1.05, -0.55, 0.55, 1.05, math.pi - 0.6, math.pi + 0.6, math.pi):
                N = Vector((math.sin(th), -math.cos(th), 0.0))
                p = Vector((lx, 0.0, zv)) + N * r
                U = Vector((0, 0, 1)).cross(N).normalized()
                add(("Calf_" + sd, GOLD, scale(p, U, (0, 0, -1), N, 0.032, 0.05, tilt=0.15, curve=0.06, thick=0.004)))
        # Light pointed boots.
        add(("Foot_" + sd, DEEP, loft([(lx, 0.04, 0.115), (lx, -0.02, 0.075), (lx, -0.09, 0.055)],
                                      [(0.052, 0.050), (0.050, 0.044), (0.046, 0.036)], seg=16, up=(0, 0, 1))))
        for i, yv in enumerate((-0.01, -0.045, -0.08)):
            add(("Foot_" + sd, GOLD, scale((lx, yv, 0.105 - i * 0.016), (1, 0, 0), (0, -1, -0.35), (0, -0.3, 1),
                                          0.085, 0.045, tilt=0.2, curve=0.2, thick=0.005)))
        add(("Toes_" + sd, GOLD, loft([(lx, -0.10, 0.045), (lx, -0.15, 0.035), (lx, -0.215, 0.026)],
                                      [(0.044, 0.038), (0.038, 0.032), 0.0], seg=14, up=(0, 0, 1))))

    out.extend(_dragon_helm())
    return out


# ── dragon helm (Head bone): faceted low-poly dragon head ───────────────────
def facet(points, radii, seg=5, up=(0, 0, 1), jitter=0.12, seed=0):
    """Low-poly loft: few sides, deterministic vertex jitter, flat shaded by the builder."""
    import random
    rnd = random.Random(seed)
    bm = loft(points, radii, seg=seg, up=up)
    for v in bm.verts:
        v.co += Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))) * jitter * 0.02
    return _finish(bm)


def _eye_frame(N):
    """Rotation whose local Z is the eye normal and local X runs front-back along the head."""
    N = Vector(N).normalized()
    U = Vector((0, 0, 1)).cross(N)
    U = (U if U.length > 1e-4 else Vector((1, 0, 0))).normalized()
    W = N.cross(U).normalized()
    return _rot_from(U, W, N)


def _punch_eyes(bm):
    """Cut the two eye holes out of a helm piece: refine it, then delete the faces inside
    each eye's elliptical cylinder (26)."""
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=6, use_grid_fill=True)
    a, b = EYE_HOLE
    dead = []
    for f in bm.faces:
        c = f.calc_center_median()
        for sx in (1, -1):
            N, C0 = EYE_N(sx), EYE_C(sx)
            R = _eye_frame(N)
            rel = R.transposed() @ (c - C0)
            if (rel.x / a) ** 2 + (rel.y / b) ** 2 < 1.0 and abs(rel.z) < 0.05:
                dead.append(f)
                break
    if dead:
        bmesh.ops.delete(bm, geom=dead, context="FACES")
    return bm


def ring(center, N, a, b, r, seg=20, side=6):
    """Elliptical torus (a, b semi-axes, tube radius r) facing N."""
    bm = bmesh.new()
    R = _eye_frame(N)
    c = Vector(center)
    rings = []
    for i in range(seg):
        t = 2 * math.pi * i / seg
        p = Vector((a * math.cos(t), b * math.sin(t), 0.0))
        out = Vector((math.cos(t) / a, math.sin(t) / b, 0.0)).normalized()
        rings.append([bm.verts.new(c + R @ (p + out * (r * math.cos(2 * math.pi * k / side))
                                         + Vector((0, 0, r * math.sin(2 * math.pi * k / side)))))
                      for k in range(side)])
    for i in range(seg):
        r0, r1 = rings[i], rings[(i + 1) % seg]
        for k in range(side):
            bm.faces.new((r0[k], r1[k], r1[(k + 1) % side], r0[(k + 1) % side]))
    return _finish(bm)


def spike(base, tip, r0, seg=4, bend=(0, 0, 0), seed=0):
    b, t = Vector(base), Vector(tip)
    mid = (b + t) * 0.5 + Vector(bend)
    return facet([b, mid, t], [r0, r0 * 0.55, 0.0], seg=seg, up=(1, 0, 0) if abs((t - b).normalized().x) < 0.9 else (0, 0, 1),
                 jitter=0.0, seed=seed)


def _dragon_helm() -> list:
    H = "Head"
    out = []
    add = lambda mat, bm, flat=True: out.append((H, mat, bm, flat))
    sd = [0]

    def seed():
        sd[0] += 1
        return sd[0]

    # Rear neck guard + its scales (smooth, matches the body armour).
    add(DEEP, loft([(0, 0.03, 1.66), (0, 0.06, 1.58), (0, 0.075, 1.52)],
                   [(0.102, 0.088), (0.096, 0.080), (0.100, 0.070)], seg=20, up=(0, 1, 0)), False)
    for ri, zr in enumerate((1.64, 1.60, 1.56, 1.52)):
        for k in range(7):
            th = math.radians(-80 + 160 * (k + 0.5 * (ri % 2)) / 6.5)
            N = Vector((math.sin(th), math.cos(th), 0.25)).normalized()
            p = Vector((0, 0.05 + ri * 0.01, zr)) + Vector((math.sin(th) * 0.106, math.cos(th) * 0.090, 0.0))
            U = Vector((0, 0, 1)).cross(N).normalized()
            add(GOLD, scale(p, U, (N.x * 0.4, N.y * 0.4, -1), N, 0.055, 0.06, tilt=0.5, thick=0.005), False)

    # Skull: hexagonal faceted block, wide at the cheeks, flat across the top.
    add(GOLD, _punch_eyes(facet([(0, 0.14, 1.74), (0, 0.06, 1.75), (0, -0.03, 1.74), (0, -0.10, 1.73)],
                    [(0.085, 0.10), (0.125, 0.135), (0.125, 0.125), (0.105, 0.10)], seg=6, up=(0, 0, 1), seed=seed())))
    # Snout: tapering pentagonal muzzle with a ridge, ending in a blunt beak.
    add(GOLD, _punch_eyes(facet([(0, -0.08, 1.735), (0, -0.16, 1.725), (0, -0.24, 1.712), (0, -0.30, 1.70), (0, -0.345, 1.69)],
                    [(0.090, 0.066), (0.072, 0.054), (0.056, 0.044), (0.040, 0.034), (0.012, 0.012)],
                    seg=5, up=(0, 0, 1), seed=seed())))
    # Glowing gel inside the head, right behind each eye hole (26).
    for sx in (1, -1):
        N, C0 = EYE_N(sx), EYE_C(sx)
        # a glowing cup: deepest in the middle, its rim just under the hole's edge
        add(CORE, ellipsoid(C0 - N * 0.012, (0.040, 0.025, 0.010), _eye_frame(N)), False)
    add(GOLD, facet([(0, -0.07, 1.79), (0, -0.18, 1.775), (0, -0.28, 1.745)],
                    [(0.022, 0.018), (0.018, 0.016), (0.008, 0.008)], seg=4, up=(0, 0, 1), seed=seed()))
    # Nose horn and nostril spurs.
    add(GOLD, spike((0, -0.29, 1.735), (0, -0.335, 1.815), 0.022, bend=(0, -0.01, 0.0), seed=seed()))
    for sx in (1, -1):
        add(GOLD, spike((sx * 0.026, -0.315, 1.718), (sx * 0.034, -0.34, 1.765), 0.011, seed=seed()))
    # Lower jaw (slightly open) with a chin spike.
    add(GOLD, facet([(0, -0.05, 1.628), (0, -0.14, 1.614), (0, -0.22, 1.606), (0, -0.285, 1.612)],
                    [(0.085, 0.026), (0.062, 0.022), (0.042, 0.018), (0.008, 0.008)], seg=4, up=(0, 0, 1), seed=seed()))
    add(GOLD, spike((0, -0.17, 1.60), (0, -0.21, 1.50), 0.024, bend=(0, -0.015, 0), seed=seed()))
    # Teeth.
    for sx in (1, -1):
        for i, yv in enumerate((-0.13, -0.18, -0.23, -0.275)):
            xw = 0.058 - i * 0.010
            ln = 0.034 if i in (0, 3) else 0.022
            add(GOLD, spike((sx * xw, yv, 1.672 - i * 0.006), (sx * xw, yv - 0.006, 1.672 - i * 0.006 - ln), 0.008, seed=seed()))
            if i < 3:
                add(GOLD, spike((sx * (xw - 0.010), yv - 0.02, 1.628), (sx * (xw - 0.010), yv - 0.018, 1.628 + ln * 0.8),
                                0.007, seed=seed()))
    for sx in (1, -1):
        # Brow blades: thin angular plates over the eyes, swept back over the skull.
        add(GOLD, facet([(sx * 0.060, -0.15, 1.775), (sx * 0.095, -0.05, 1.80), (sx * 0.13, 0.06, 1.83), (sx * 0.16, 0.16, 1.86)],
                        [(0.026, 0.010), (0.034, 0.012), (0.026, 0.010), 0.0], seg=4, up=(0, 0, 1), seed=seed()))
        # Hollow eyes (26): real holes through the helm (_punch_eyes) framed by a gold rim;
        # the glowing gel core inside shows through them.
        N, C0 = EYE_N(sx), EYE_C(sx)
        add(GOLD, ring(C0 + N * 0.004, N, 0.043, 0.027, 0.0080))
        # Main horns: rise from the crown, sweep back, then kink upward (low-poly, 4 sides).
        add(GOLD, facet([(sx * 0.060, 0.00, 1.84), (sx * 0.085, 0.10, 1.93), (sx * 0.100, 0.19, 2.00),
                         (sx * 0.104, 0.21, 2.10), (sx * 0.100, 0.20, 2.20)],
                        [0.036, 0.030, 0.024, 0.014, 0.0], seg=4, up=(1, 0, 0), jitter=0.0, seed=seed()))
        # Fan of side spikes radiating back from the cheeks and skull.
        for k, (yb, zb, d, ln, r0) in enumerate((
                (0.03, 1.80, (0.55, 0.70, 0.45), 0.20, 0.026),
                (0.06, 1.75, (0.70, 0.70, 0.12), 0.24, 0.028),
                (0.05, 1.69, (0.75, 0.62, -0.12), 0.22, 0.026),
                (0.02, 1.64, (0.70, 0.55, -0.40), 0.17, 0.022),
                (-0.03, 1.60, (0.55, 0.45, -0.70), 0.12, 0.018))):
            base = Vector((sx * 0.105, yb, zb))
            tip = base + Vector((sx * d[0], d[1], d[2])).normalized() * ln
            add(GOLD, spike(base, tip, r0, seed=seed()))
        # Jaw-hinge spurs.
        add(GOLD, spike((sx * 0.08, -0.04, 1.62), (sx * 0.15, 0.03, 1.55), 0.018, seed=seed()))
    # Crown crest: a central spike and a row of smaller ones down the back of the skull.
    for k, (yb, zb, ln) in enumerate(((-0.04, 1.86, 0.10), (0.04, 1.87, 0.12), (0.11, 1.84, 0.10), (0.16, 1.79, 0.07))):
        base = Vector((0, yb, zb))
        tip = base + Vector((0, 0.45 + k * 0.15, 0.9 - k * 0.15)).normalized() * ln
        add(GOLD, spike(base, tip, 0.022, seed=seed()))
    return out
