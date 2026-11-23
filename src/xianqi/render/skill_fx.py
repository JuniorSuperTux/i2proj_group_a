"""Visuals for the duel kits' skill entities, pickups, floor marks and the Cannon's
targeting circle (CLAUDE.md 19.7). Logic lives in combat/entities.py; this module
only draws (and emits particles into the shared VFXSystem).
"""

from __future__ import annotations

import math
import random

import pyray as rl
from raylib import rl as C

from ..combat import entities as E
from ..combat.fighter import State
from ..combat.mathx import add, compose, cross, mul, norm, rot_axis, rot_y, scale, sub, translate
from ..game.pieces import Side
from .combat_vfx import Particle
from .gl import ShaderProgram

TEAM = {0: (1.0, 0.16, 0.29), 1: (0.0, 0.9, 1.0)}
TEAM8 = {0: (255, 42, 75), 1: (0, 229, 255)}
PICKUP_COL = {"heal": (60, 255, 120), "boost": (60, 150, 255)}


def _c(rgb, a=255):
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]), int(max(0, min(255, a))))


class SkillRenderer:
    def __init__(self, combat_assets, vfx) -> None:
        self.ca = combat_assets
        self.vfx = vfx
        if hasattr(combat_assets, "get_skill_shaders"):
            self.ground, self.field_sh = combat_assets.get_skill_shaders()
            self._owns_shaders = False
        else:
            self.ground = ShaderProgram(None, "ground_fx.fs")
            self.field_sh = ShaderProgram(None, "raymarch_field.fs")
            self._owns_shaders = True
        self.time = 0.0
        self._terrain = None
        self._quad_terrain = None
        self._quad_cache: dict = {}
        self._flat_cache: dict = {}
        spear = combat_assets.manifest["weapons"].get("horse/spear")
        self.spear_model = combat_assets.weapon_model(spear["file"]) if spear else None
        jian = combat_assets.manifest["weapons"].get("advisor/sword")
        self.blade_model = combat_assets.weapon_model(jian["file"]) if jian else None

    def unload(self) -> None:
        if self._owns_shaders:
            self.ground.unload()
            self.field_sh.unload()
            self._owns_shaders = False

    def _sphere_billboard(self, center, radius: float, mode: int, color, intensity: float = 1.0) -> None:
        cam = self.ca.render.camera
        if cam is None:
            return
        cam_pos = (cam.position.x, cam.position.y, cam.position.z)
        fwd = norm(sub((cam.target.x, cam.target.y, cam.target.z), cam_pos))
        right = norm(cross(fwd, (0.0, 1.0, 0.0)))
        up = cross(right, fwd)
        f = self.field_sh
        f.set_float("u_time", self.time)
        f.set_vec("u_fieldColor", color)
        f.set_float("u_intensity", intensity)
        f.set_int("u_mode", mode)
        r = mul(right, radius * 1.08)
        u = mul(up, radius * 1.08)
        C.BeginShaderMode(f.shader)
        C.rlBegin(rl.RL_QUADS)
        C.rlColor4ub(255, 255, 255, 255)
        for p, (tx, ty) in ((sub(sub(center, r), u), (0, 0)), (add(sub(center, u), r), (1, 0)),
                            (add(add(center, r), u), (1, 1)), (sub(add(center, u), r), (0, 1))):
            C.rlTexCoord2f(tx, ty)
            C.rlVertex3f(*p)
        C.rlEnd()
        C.EndShaderMode()

    # -- helpers ------------------------------------------------------------------------
    def _build_floor_grid(self, terrain, x: float, z: float, r: float, lift: float):
        """Subdivide a floor decal over [x-r, x+r] x [z-r, z+r] so it conforms to slopes & low platforms."""
        flat_cache = getattr(self, "_flat_cache", None)
        if flat_cache is None:
            flat_cache = self._flat_cache = {}
        if getattr(self, "_quad_terrain", None) is not terrain:
            self._quad_cache.clear()
            flat_cache.clear()
            self._quad_terrain = terrain
        n = 4 if r <= 1.2 else (8 if r <= 2.8 else (10 if r <= 5.0 else 12))
        key = (id(terrain), getattr(terrain, "version", 0), round(x, 2), round(z, 2), round(r, 2), round(lift, 3))
        cached = self._quad_cache.pop(key, None)
        if cached is not None:
            self._quad_cache[key] = cached
            return cached
        while len(self._quad_cache) >= 512:
            evicted = next(iter(self._quad_cache))
            del self._quad_cache[evicted]
            flat_cache.pop(evicted, None)

        step = (2.0 * r) / n
        hstep = 0.5 * step
        m = 2 * n + 3
        x0, z0 = x - r - hstep, z - r - hstep
        ensure_cache = getattr(terrain, "_ensure_decal_cache", None)
        if ensure_cache is not None:
            ensure_cache()
        cmax = getattr(terrain, "_decal_cell_max", None)
        cell_max = getattr(terrain, "decal_floor_cell_max", None)
        max_p = (m - 1) * hstep
        if cmax is not None and -20.0 <= x0 and x0 + max_p < 20.0 and -20.0 <= z0 and z0 + max_p < 20.0:
            ix_list = [min(159, max(0, int((x0 + i * hstep + 20.0) * 4.0))) for i in range(m)]
            iz_list = [min(159, max(0, int((z0 + j * hstep + 20.0) * 4.0))) for j in range(m)]
            raw = [[cmax[ix * 160 + iz] for iz in iz_list] for ix in ix_list]
        elif cell_max is not None:
            raw = [
                [cell_max(x0 + i * hstep, z0 + j * hstep) for j in range(m)]
                for i in range(m)
            ]
        else:
            x1, z1 = x + r + hstep, z + r + hstep
            pad = 0.45
            boxes = [
                b
                for b in terrain.boxes
                if b.x1 + pad >= x0 and b.x0 - pad <= x1 and b.z1 + pad >= z0 and b.z0 - pad <= z1
            ]
            hfn = terrain.height_fn
            wfn = terrain.water_fn
            raw = []
            for i in range(m):
                px = x0 + i * hstep
                p_boxes = [b for b in boxes if b.x0 - pad <= px <= b.x1 + pad]
                row = []
                for j in range(m):
                    pz = z0 + j * hstep
                    g = hfn(px, pz) if hfn is not None else 0.0
                    if wfn is not None:
                        wy = wfn(px, pz)
                        if wy is not None and wy > g:
                            g = wy
                    for b in p_boxes:
                        if b.z0 - pad <= pz <= b.z1 + pad and b.contains_xz(px, pz, pad):
                            btop = terrain._effective_box_top(b, px, pz)
                            if btop <= g + 0.95 and b.base <= g + 0.95 and btop > g:
                                g = btop
                    row.append(g)
                raw.append(row)

        inv_n = 1.0 / n
        bx = x - r
        bz = z - r
        verts = []
        min_py = float("inf")
        max_py = -float("inf")
        for i in range(n + 1):
            px = bx + i * step
            u = i * inv_n
            vi = 2 * i
            r0, r1, r2 = raw[vi], raw[vi + 1], raw[vi + 2]
            vrow = []
            for j in range(n + 1):
                vj = 2 * j
                py = max(
                    r0[vj], r1[vj], r2[vj],
                    r0[vj + 1], r1[vj + 1], r2[vj + 1],
                    r0[vj + 2], r1[vj + 2], r2[vj + 2],
                ) + lift
                if py < min_py:
                    min_py = py
                if py > max_py:
                    max_py = py
                vrow.append(((px, py, bz + j * step), u, j * inv_n))
            verts.append(vrow)

        quads = tuple(
            (
                *verts[i][j],
                *verts[i][j + 1],
                *verts[i + 1][j + 1],
                *verts[i + 1][j],
            )
            for i in range(n)
            for j in range(n)
        )
        self._quad_cache[key] = quads
        flat_cache[key] = max_py if (max_py - min_py) < 1e-4 else None
        return quads

    def _emit_floor_quad_verts(self, ter, x: float, z: float, r: float, lift: float, rlTexCoord2f, rlVertex3f) -> None:
        if ter is None or (ter.height_fn is None and not ter.boxes and ter.water_fn is None):
            y = lift
        else:
            quads = self._build_floor_grid(ter, x, z, r, lift)
            key = (id(ter), getattr(ter, "version", 0), round(x, 2), round(z, 2), round(r, 2), round(lift, 3))
            y = self._flat_cache.get(key)
            if y is None:
                for p00, u0, v0, p01, u1, v1, p11, u2, v2, p10, u3, v3 in quads:
                    rlTexCoord2f(u0, v0)
                    rlVertex3f(p00[0], p00[1], p00[2])
                    rlTexCoord2f(u1, v1)
                    rlVertex3f(p01[0], p01[1], p01[2])
                    rlTexCoord2f(u2, v2)
                    rlVertex3f(p11[0], p11[1], p11[2])
                    rlTexCoord2f(u3, v3)
                    rlVertex3f(p10[0], p10[1], p10[2])
                return
        rlTexCoord2f(0.0, 0.0)
        rlVertex3f(x - r, y, z - r)
        rlTexCoord2f(0.0, 1.0)
        rlVertex3f(x - r, y, z + r)
        rlTexCoord2f(1.0, 1.0)
        rlVertex3f(x + r, y, z + r)
        rlTexCoord2f(1.0, 0.0)
        rlVertex3f(x + r, y, z - r)

    def _floor_quad(self, x, z, r, mode, color, life=1.0, fill=0.0, seed=0.0, y=None, terrain=None) -> None:
        lift = y if y is not None else (0.035 if mode in (1, 2) else (0.05 if mode == 0 else 0.045))
        ter = terrain if terrain is not None else self._terrain
        g = self.ground
        g.set_float("u_time", self.time)
        g.set_int("u_mode", mode)
        g.set_vec("u_color", color)
        g.set_float("u_life", life)
        g.set_float("u_fill", fill)
        g.set_float("u_seed", seed)
        g.set_int("u_batchMarks", 0)
        C.BeginShaderMode(g.shader)
        C.rlBegin(rl.RL_QUADS)
        C.rlColor4ub(255, 255, 255, 255)
        self._emit_floor_quad_verts(ter, x, z, r, lift, C.rlTexCoord2f, C.rlVertex3f)
        C.rlEnd()
        C.EndShaderMode()

    def _draw_marks(self, marks, ter) -> None:
        if not marks:
            return
        scorch = []
        stain = []
        for m in marks:
            if m[3] == "scorch":
                scorch.append(m)
            else:
                stain.append(m)
        g = self.ground
        g.set_float("u_time", self.time)
        g.set_float("u_life", 1.0)
        g.set_float("u_fill", 0.0)
        g.set_int("u_batchMarks", 1)
        rlColor4ub = C.rlColor4ub
        rlTexCoord2f = C.rlTexCoord2f
        rlVertex3f = C.rlVertex3f
        for mode, bucket, default_col in ((1, scorch, (1.0, 0.5, 0.2)), (2, stain, (1.0, 1.0, 1.0))):
            if not bucket:
                continue
            g.set_int("u_mode", mode)
            C.BeginShaderMode(g.shader)
            C.rlBegin(rl.RL_QUADS)
            for idx, (x, z, r, _kind, owner) in enumerate(bucket):
                if idx > 0 and idx % 20 == 0:
                    C.rlEnd()
                    C.rlBegin(rl.RL_QUADS)
                col = TEAM.get(owner, default_col)
                seed = (x * 0.37 + z) if mode == 1 else (x * 0.11 + z * 0.7)
                sb = max(0, min(255, int(((seed % 64.0) / 64.0) * 255.0)))
                rlColor4ub(
                    max(0, min(255, int(col[0] * 255.0 + 0.5))),
                    max(0, min(255, int(col[1] * 255.0 + 0.5))),
                    max(0, min(255, int(col[2] * 255.0 + 0.5))),
                    sb,
                )
                self._emit_floor_quad_verts(ter, x, z, r, 0.035, rlTexCoord2f, rlVertex3f)
            C.rlEnd()
            C.EndShaderMode()
        g.set_int("u_batchMarks", 0)

    def _lane_quad(self, start, d, length, half_w, color, life=1.0, terrain=None) -> None:
        ter = terrain if terrain is not None else self._terrain
        g = self.ground
        g.set_float("u_time", self.time)
        g.set_int("u_mode", 4)
        g.set_vec("u_color", color)
        g.set_float("u_life", life)
        side = (-d[2], 0.0, d[0])
        C.BeginShaderMode(g.shader)
        C.rlBegin(rl.RL_QUADS)
        C.rlColor4ub(255, 255, 255, 255)
        if ter is None or (ter.height_fn is None and not ter.boxes and ter.water_fn is None):
            end = add(start, mul(d, length))
            pts = [add(start, mul(side, -half_w)), add(start, mul(side, half_w)), add(end, mul(side, half_w)),
                   add(end, mul(side, -half_w))]
            uvs = ((0, 0), (0, 1), (length / 6.0, 1), (length / 6.0, 0))
            for p, (u, v) in zip(pts, uvs):
                C.rlTexCoord2f(u, v)
                C.rlVertex3f(p[0], 0.035, p[2])
        else:
            n_len = max(4, min(32, int(math.ceil(length / 0.9))))
            n_w = 4
            u_max = length / 6.0
            lane_cache = getattr(self, "_lane_cache", None)
            if lane_cache is None:
                lane_cache = self._lane_cache = {}
            if getattr(self, "_lane_terrain", None) is not ter:
                lane_cache.clear()
                self._lane_terrain = ter
            lkey = (
                id(ter), getattr(ter, "version", 0),
                round(start[0], 2), round(start[2], 2),
                round(d[0], 3), round(d[2], 3),
                round(length, 2), round(half_w, 2),
            )
            quad_verts = lane_cache.pop(lkey, None)
            if quad_verts is None:
                verts = []
                for i in range(n_len + 1):
                    frac_l = i / n_len
                    along = frac_l * length
                    u = frac_l * u_max
                    cx, cz = start[0] + d[0] * along, start[2] + d[2] * along
                    row = []
                    for j in range(n_w + 1):
                        v = j / n_w
                        lat = -half_w + 2.0 * half_w * v
                        px, pz = cx + side[0] * lat, cz + side[2] * lat
                        py = ter.decal_y(px, pz, sample_r=0.35, lift=0.045)
                        row.append((px, py, pz, u, v))
                    verts.append(row)
                quad_verts = tuple(
                    pt
                    for i in range(n_len)
                    for j in range(n_w)
                    for pt in (verts[i][j], verts[i][j + 1], verts[i + 1][j + 1], verts[i + 1][j])
                )
                while len(lane_cache) >= 64:
                    del lane_cache[next(iter(lane_cache))]
            lane_cache[lkey] = quad_verts
            rlTexCoord2f = C.rlTexCoord2f
            rlVertex3f = C.rlVertex3f
            for px, py, pz, u, v in quad_verts:
                rlTexCoord2f(u, v)
                rlVertex3f(px, py, pz)
        C.rlEnd()
        C.EndShaderMode()

    def _draw_ground_ring(self, cx: float, cz: float, r: float, color, terrain=None, lift: float = 0.08,
                          segs: int = 36) -> None:
        if r <= 1e-3:
            return
        ter = terrain if terrain is not None else self._terrain
        if ter is None or (ter.height_fn is None and not ter.boxes and ter.water_fn is None):
            C.DrawCircle3D((cx, lift, cz), r, (1, 0, 0), 90.0, color)
            return
        pts = []
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            px, pz = cx + math.cos(a) * r, cz + math.sin(a) * r
            py = ter.decal_y(px, pz, sample_r=0.20, lift=lift)
            pts.append((px, py, pz))
        for i in range(segs):
            C.DrawLine3D(pts[i], pts[(i + 1) % segs], color)

    _METAL_PROPS = frozenset({"mini_nuke", "atomic_bomb", "siege_missile"})

    def prop(self, name: str, m, emissive: float = 0.0, emissive_col=(1.0, 0.45, 0.08)) -> None:
        model = self.ca.prop(name)
        if model is None:
            return
        prog = self.ca.metal
        is_ord = name in self._METAL_PROPS
        prog.set_float("u_hitFlash", 0.0)
        prog.set_float("u_dissolve", 0.0)
        prog.set_vec("u_emissiveColor", emissive_col)
        prog.set_int("u_isWeapon", 1 if is_ord else 0)
        prog.set_float("u_roughness", 0.15 if is_ord else 0.48)
        for i in range(model.meshCount):
            mi = model.meshMaterial[i]
            mat = model.materials[mi]
            mat.shader = prog.shader
            metal = float(mat.maps[rl.MATERIAL_MAP_METALNESS].value)
            prog.set_float("u_metallic", max(0.80, metal) if is_ord else metal)
            prog.set_float("u_emissive", emissive)
            C.DrawMesh(model.meshes[i], mat, m)
        prog.set_float("u_emissive", 0.0)

    def prop_depth(self, name: str, m, depth_mat) -> None:
        model = self.ca.prop(name)
        if model is None:
            return
        for i in range(model.meshCount):
            C.DrawMesh(model.meshes[i], depth_mat, m)

    # -- per frame ------------------------------------------------------------------------
    def update(self, dt: float, engine) -> None:
        """Particles that belong to entities (meteor trails, chariot dust, spike debris...)."""
        self.time += dt
        ter = getattr(engine, "terrain", None)
        if ter is not None:
            self._terrain = ter
        v = self.vfx
        for e in engine.entities:
            if e.kind == "meteor" and e.delay <= e.age < e.delay + E.METEOR_FALL and random.random() < 0.9:
                p = self._meteor_pos(e, ter)
                v.particles.append(Particle(p, (random.uniform(-1, 1), 2.0, random.uniform(-1, 1)), 0.5, 0.5, 0.35,
                                            (255, random.randint(100, 170), 30), "ember", grow=0.5))
                v.particles.append(Particle(p, (0, 1.0, 0), 1.0, 1.0, 0.4, (70, 60, 55), "smoke", grow=1.0))
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL:
                p = self._mini_pos(e, ter)
                v.particles.append(Particle(p, (random.uniform(-0.5, 0.5), 1.0, random.uniform(-0.5, 0.5)), 0.3, 0.3,
                                            0.18, (255, random.randint(110, 180), 30), "ember", grow=0.4))
            elif e.kind == "kunai":
                team = TEAM8.get(e.owner, (190, 240, 255))              # team smoke trail (25)
                for _ in range(2):
                    p = add(e.p, (random.uniform(-0.05, 0.05), random.uniform(-0.05, 0.05), random.uniform(-0.05, 0.05)))
                    v.particles.append(Particle(p, (random.uniform(-0.2, 0.2), 0.35, random.uniform(-0.2, 0.2)),
                                                0.7, 0.7, random.uniform(0.07, 0.12), team, "smoke", grow=0.7))
                if random.random() < 0.6:
                    v.particles.append(Particle(e.p, (0, 0.3, 0), 0.25, 0.25, 0.04, (190, 240, 255), "spark"))
            elif e.kind in ("chariot", "achariot") and e.age >= e.delay_t and random.random() < 0.8:
                p = e.pos()
                by = ter.floor_y(p[0], p[2]) if ter is not None else 0.0
                v.particles.append(Particle((p[0] + random.uniform(-1, 1), by + 0.1, p[2] + random.uniform(-1, 1)),
                                            (0, 0.8, 0), 0.9, 0.9, 0.45, (150, 130, 105), "smoke", grow=1.2))
            elif e.kind == "spikes" and random.random() < 0.7:
                fr = e.front()
                if fr is not None:
                    axis, c = fr
                    o = random.uniform(-15, 15)
                    px, pz = (o, c) if axis == "z" else (c, o)
                    py = (ter.surface_y(px, pz) if ter is not None else 0.0) + 0.1
                    v.particles.append(Particle((px, py, pz), (random.uniform(-1, 1), random.uniform(2, 5), random.uniform(-1, 1)),
                                                0.9, 0.9, 0.08, (120, 100, 80), "chunk", gravity=9.81))
            elif e.kind == "field" and not e.pushed:
                c = e.center(engine)
                for _ in range(3):
                    a = random.uniform(0, 2 * math.pi)
                    rad = random.uniform(2.0, E.FIELD_R)
                    p = (c[0] + math.cos(a) * rad, c[1] + random.uniform(0.25, 1.6), c[2] + math.sin(a) * rad)
                    inward = ((c[0] - p[0]) / max(rad, 1e-3), (c[1] + 0.9 - p[1]) * 0.4, (c[2] - p[2]) / max(rad, 1e-3))
                    tang = (-math.sin(a), 0.0, math.cos(a))
                    vel = (inward[0] * 8.5 + tang[0] * 5.0, inward[1] * 2.5, inward[2] * 8.5 + tang[2] * 5.0)
                    v.particles.append(Particle(p, vel, 0.32, 0.32, random.uniform(0.04, 0.07), TEAM8[e.owner], "ember"))

    def _draw_force_field(self, e, engine, col, fwd) -> None:
        c = e.center(engine)
        if not e.pushed:
            pu = e.pull_progress(engine)
            self._floor_quad(c[0], c[2], E.FIELD_R, 5, col, life=0.75 + 0.25 * pu, fill=pu)
            tail_col = (col[0] * 0.45, col[1] * 0.45, col[2] * 0.45)
            segs = 12
            for arm in range(3):
                base_ang = arm * (2.0 * math.pi / 3.0) + e.age * 10.5
                pts = []
                for i in range(segs):
                    s = i / (segs - 1)
                    ang = base_ang - s * 2.4
                    rad = 1.15 + (E.FIELD_R - 1.35) * (s ** 1.1) * (1.0 - 0.35 * pu)
                    py = c[1] + 0.55 + 0.85 * s
                    pts.append((c[0] + math.cos(ang) * rad, py, c[2] + math.sin(ang) * rad))
                self.vfx.draw_ribbon_trail(pts, 0.14 + 0.08 * pu, col, fwd,
                                           intensity=0.95 + 0.6 * pu, tail_color=tail_col)
            # Subtle inward-collapsing ground guide rings synced with the pull.
            for k in range(2):
                phase = (e.age * 2.2 + k * 0.5) % 1.0
                rr = E.FIELD_R * (1.0 - phase)
                if rr > 0.6:
                    self._draw_ground_ring(c[0], c[2], rr, _c([v * 255 for v in col], 140 * math.sin(phase * math.pi)),
                                           lift=0.14)
        else:
            bu = e.burst_progress()
            fade = max(0.0, 1.0 - bu)
            self._floor_quad(c[0], c[2], E.FIELD_R * (0.9 + 0.2 * bu), 5, col, life=fade, fill=1.0)
            self._sphere_billboard(add(c, (0.0, 0.75, 0.0)), E.FIELD_R * (0.25 + 0.95 * bu), 1, col,
                                   intensity=1.25 * fade)
            self._draw_ground_ring(c[0], c[2], E.FIELD_R * (0.15 + 0.95 * bu),
                                   _c([v * 255 for v in col], 235 * fade), lift=0.85 * (1.0 - bu * 0.5))

    def _mini_pos(self, e, terrain=None):
        u = min(1.0, max(0.0, e.age / E.MiniMeteor.FALL))
        ter = terrain if terrain is not None else self._terrain
        by = ter.floor_y(e.x, e.z) if ter is not None else 0.0
        return (e.x - 2.0 * (1 - u), by + 12.0 * (1 - u) + 0.3, e.z - 1.5 * (1 - u))

    def _model(self, model, m, emissive=0.0, col=(1.0, 0.45, 0.08)) -> None:
        prog = self.ca.metal
        prog.set_float("u_hitFlash", 0.0)
        prog.set_float("u_dissolve", 0.0)
        prog.set_vec("u_emissiveColor", col)
        prog.set_vec("u_teamColor", col)
        prog.set_int("u_isWeapon", 1)
        prog.set_float("u_roughness", 0.12)
        for i in range(model.meshCount):
            mat = model.materials[model.meshMaterial[i]]
            mat.shader = prog.shader
            prog.set_float("u_metallic", max(0.84, float(mat.maps[rl.MATERIAL_MAP_METALNESS].value)))
            prog.set_float("u_emissive", emissive)
            C.DrawMesh(model.meshes[i], mat, m)
        prog.set_float("u_emissive", 0.0)

    @staticmethod
    def _aim_matrix(d, pos, s=1.0):
        """Model +Z (blade axis) pointed along d, placed at pos."""
        yaw = math.atan2(d[0], d[2])
        pitch = -math.degrees(math.asin(max(-1.0, min(1.0, d[1]))))
        return compose(scale((s, s, s)), rot_axis("X", pitch), rot_y(yaw), translate(pos))

    def _draw_rider_props(self, engine) -> None:
        """Advisor's floating blades and the Horse's war horse (23)."""
        t = self.time
        for f in engine.fighters:
            if f.state == State.DEATH:
                continue
            if f.blades_left > 0 and f.ult_left > 0.0 and self.blade_model is not None:
                n = f.blades_left
                team = TEAM[0 if f.rig.side is Side.RED else 1]
                for k in range(n):
                    spread = math.radians((k - (n - 1) / 2) * 17.0)
                    a = f.yaw + spread
                    base = (f.position[0] + math.sin(a) * 0.75, f.position[1] + 1.55 * f.rig.scale
                            + 0.07 * math.sin(t * 3.0 + k), f.position[2] + math.cos(a) * 0.75)
                    d = (math.sin(a) * 0.93, 0.36, math.cos(a) * 0.93)
                    self._model(self.blade_model, self._aim_matrix(d, base, 0.85), emissive=0.6, col=team)
            if f.mounted:
                self._draw_horse(f)
            if f.state == State.MISSILE:
                self._draw_missile(f)

    def _draw_missile(self, f) -> None:
        """Chariot ult (25): the rocket the Chariot became, rolling as it flies."""
        from ..battle.data import MISSILE_MORPH, MISSILE_SCALE
        u = (f.state_time - MISSILE_MORPH * 0.5) / (MISSILE_MORPH * 0.5)
        if u <= 0.0:
            return
        s = MISSILE_SCALE * min(1.0, u) ** 0.5
        c = add(f.position, (0.0, 1.0, 0.0))
        self.prop("siege_missile", compose(rot_axis("Z", math.degrees(f.state_time * 4.0)),
                                           self._aim_matrix(f.missile_dir, c, s)), emissive=0.0)

    def _draw_horse(self, f) -> None:
        body = compose(rot_y(f.yaw), translate((f.position[0], f.position[1], f.position[2])))
        self.prop("horse", body)
        g = f.gallop * 2.6
        run = min(1.0, math.hypot(f.velocity[0], f.velocity[2]) / 3.0)
        for (x, z), ph in (((0.19, 0.62), 0.0), ((-0.19, 0.62), math.pi), ((0.19, -0.60), math.pi * 0.5),
                           ((-0.19, -0.60), math.pi * 1.5)):
            swing = 38.0 * run * math.sin(g + ph)
            self.prop("horse_leg", compose(rot_axis("X", swing), translate((x, 0.98, z)), body))

    def _meteor_pos(self, e, terrain=None):
        u = min(1.0, max(0.0, (e.age - e.delay) / E.METEOR_FALL))
        ter = terrain if terrain is not None else self._terrain
        by = ter.floor_y(e.x, e.z) if ter is not None else 0.0
        return (e.x - 6.0 * (1 - u), by + 28.0 * (1 - u) + 0.4, e.z - 4.0 * (1 - u))

    # -- drawing ----------------------------------------------------------------------------------
    def draw_opaque(self, engine, terrain) -> None:
        """Props that cast shadows and write depth (chariots, meteors, bombs, towers, spears)."""
        self._terrain = terrain
        for b in terrain.towers() if terrain else ():
            cx, cz = b.center
            by = terrain.surface_y(cx, cz)
            self.prop("watchtower", translate((cx, by, cz)))
        for e in engine.entities:
            if e.kind == "meteor" and e.delay <= e.age < e.delay + E.METEOR_FALL + 0.05:
                p = self._meteor_pos(e, terrain)
                spin = e.age * 5.0
                self.prop("meteor", compose(rot_axis("X", math.degrees(spin)), rot_y(spin * 0.7), translate(p)),
                          emissive=1.2)
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL + 0.02:
                p = self._mini_pos(e, terrain)
                self.prop("meteor", compose(scale(0.42), rot_axis("X", e.age * 600.0), translate(p)), emissive=1.4)
            elif e.kind == "kunai" and self.blade_model is not None:
                team = TEAM.get(e.owner, (0.8, 0.95, 1.0))
                self._model(self.blade_model, self._aim_matrix(e.d, e.p, 0.85), emissive=0.8, col=team)
            elif e.kind in ("chariot", "achariot") and e.age >= e.delay_t:
                p = e.pos()
                yaw = math.atan2(-e.d[0], -e.d[2])                     # model faces -Z (Blender -Y)
                base = compose(rot_y(yaw), translate(p))
                self.prop("war_chariot", base)
                spin = e.prog / 0.55
                for s in (-1, 1):
                    w = compose(rot_axis("X", math.degrees(-spin)), translate((s * 1.05, 0.55, 0.0)), base)
                    self.prop("chariot_wheel", w)
            elif e.kind == "bomb" and e.age < E.BOMB_DELAY:
                u = e.age / E.BOMB_DELAY
                by = terrain.floor_y(e.x, e.z) if terrain is not None else 0.0
                y = by + 24.0 * (1.0 - u) ** 1.6 + 0.8
                self.prop("atomic_bomb", compose(rot_axis("X", 180.0), rot_y(e.age), translate((e.x, y, e.z))))
            elif e.kind == "spears" and self.spear_model is not None:
                spear_col = TEAM.get(e.owner, (0.7, 0.9, 1.0))
                for hx, hy, hz, a in e.heads(engine):
                    spin = e.age * 18.0
                    m = compose(scale((1.2, 1.2, 2.2)), rot_axis("Z", math.degrees(spin)),
                                rot_y(math.pi / 2 - a), translate((hx - math.cos(a) * 1.1, hy, hz - math.sin(a) * 1.1)))
                    self._model(self.spear_model, m, emissive=0.55, col=spear_col)
        self._draw_rider_props(engine)

    def draw_depth(self, engine, terrain, depth_mat) -> None:
        for b in terrain.towers() if terrain else ():
            cx, cz = b.center
            by = terrain.surface_y(cx, cz)
            self.prop_depth("watchtower", translate((cx, by, cz)), depth_mat)
        for e in engine.entities:
            if e.kind in ("chariot", "achariot") and e.age >= e.delay_t:
                yaw = math.atan2(-e.d[0], -e.d[2])
                self.prop_depth("war_chariot", compose(rot_y(yaw), translate(e.pos())), depth_mat)

    def draw_pickups(self, state, t: float, terrain=None) -> None:
        ter = terrain if terrain is not None else getattr(state, "terrain", None) or self._terrain
        for pk in state.pickups:
            col = PICKUP_COL[pk.kind]
            grow = min(1.0, (state.elapsed - pk.spawned_at) / 0.6)
            base_y = ter.floor_y(pk.x, pk.z) if ter is not None else 0.0
            y = base_y + 1.0 + 0.18 * math.sin(t * 2.0 + pk.x)
            spin = t * 1.2 + pk.x
            m = compose(scale(1.4 * grow), rot_axis("Z", 35.0) if pk.kind == "heal" else rl.matrix_identity(),
                        rot_y(spin), translate((pk.x, y, pk.z)))
            self.prop("pill" if pk.kind == "heal" else "soda_can", m, emissive=0.9,
                      emissive_col=tuple(c / 255 for c in col))

    def draw_transparent(self, engine, state, fighters, t: float) -> None:
        self._terrain = getattr(engine, "terrain", None) or getattr(state, "terrain", None)
        C.rlDisableDepthMask()
        self._draw_marks(engine.marks, self._terrain)
        for pk in state.pickups:                                  # glowing ground indicators
            col = tuple(c / 255 for c in PICKUP_COL[pk.kind])
            self._floor_quad(pk.x, pk.z, 1.0, 3, col, fill=0.6 + 0.2 * math.sin(t * 3.0))
        spikes, arrows = [], []
        cam = self.ca.render.camera
        fwd = norm(sub((cam.target.x, cam.target.y, cam.target.z), (cam.position.x, cam.position.y, cam.position.z))) if cam is not None else (0.0, 0.0, 1.0)
        C.rlDisableBackfaceCulling()
        C.BeginBlendMode(C.BLEND_ADDITIVE)
        for e in engine.entities:
            col = TEAM.get(e.owner, (1.0, 0.6, 0.2))
            if e.kind == "zone":
                self._floor_quad(e.x, e.z, e.r, 0, col, life=min(1.0, (e.life - e.age) / 0.6), seed=e.x)
            elif e.kind == "meteor" and e.age < e.delay + E.METEOR_FALL:
                self._floor_quad(e.x, e.z, E.METEOR_R, 3, (1.0, 0.45, 0.1), fill=min(1.0, e.age / (e.delay + E.METEOR_FALL)))
            elif e.kind == "chariot" and e.age < E.CHARIOT_DELAY + 0.6:
                self._lane_quad(e.start, e.d, e.length, E.CHARIOT_HALF_W, (1.0, 0.25, 0.15),
                                life=1.0 if e.age < E.CHARIOT_DELAY else max(0.0, 1.0 - (e.age - E.CHARIOT_DELAY) / 0.6))
            elif e.kind == "bomb":
                self._floor_quad(e.x, e.z, E.BOMB_R, 3, (1.0, 0.85, 0.2), fill=min(1.0, e.age / E.BOMB_DELAY))
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL:
                self._floor_quad(e.x, e.z, E.MiniMeteor.R, 3, (1.0, 0.45, 0.1), fill=e.age / E.MiniMeteor.FALL)
            elif e.kind == "achariot" and e.age < 0.5:
                self._lane_quad(e.start, e.d, e.length, E.CHARIOT_HALF_W, col, life=1.0 - e.age / 0.5)
            elif e.kind == "net":
                self._draw_net(e, col)
            elif e.kind == "kunai":
                tail_c = (1.0, 0.65, 0.15) if e.owner == 0 else (0.55, 0.25, 1.0)
                self.vfx.draw_ribbon_trail([e.p] + list(e.trail), 0.13, col, fwd, intensity=1.25, tail_color=tail_c)
                C.DrawSphere(e.p, 0.048, _c([min(255, int(v * 255 + 75)) for v in col], 210))
                C.DrawSphere(e.p, 0.145, _c([v * 255 for v in col], 115))
            elif e.kind == "lasers":
                self._draw_lasers(e, col)
            elif e.kind == "bubble":
                p = (e.x, e.y, e.z)
                self._sphere_billboard(p, E.BUBBLE_R, 0, col, intensity=0.95)
            elif e.kind == "field":
                self._draw_force_field(e, engine, col, fwd)
            elif e.kind == "spikes":
                spikes.append(e)
            elif e.kind == "bolt":                          # arrows (20.3)
                glow = TEAM8.get(e.owner, (255, 255, 255)) if e.ult else (255, 190, 60)   # ult: team trail (24)
                head_c = col if e.ult else (1.0, 0.68, 0.15)
                tail_c = (1.0, 0.78, 0.18) if (e.ult and e.owner == 0) else ((0.65, 0.25, 1.0) if e.ult else (col[0], max(0.22, col[1]), max(0.35, col[2])))
                self.vfx.draw_ribbon_trail([e.p] + list(e.trail), 0.16 if e.ult else 0.10, head_c, fwd,
                                           intensity=1.30 if e.ult else 1.10, tail_color=tail_c)
                C.DrawSphere(e.p, 0.06 if e.ult else 0.04, _c(glow, 200))
                C.DrawSphere(e.p, 0.15 if e.ult else 0.10, _c(glow, 105))
                L = math.sqrt(sum(v * v for v in e.v)) or 1.0
                d = (e.v[0] / L, e.v[1] / L, e.v[2] / L)
                tail = (e.p[0] - d[0] * 0.8, e.p[1] - d[1] * 0.8, e.p[2] - d[2] * 0.8)
                arrows.append((tail, e.p, d, e.ult, glow))
            elif e.kind == "push" and e.age < 0.6:
                rr = 5.5 * e.age / 0.6
                self._draw_ground_ring(e.x, e.z, rr, _c([v * 255 for v in col], 255 * (1 - e.age / 0.6)), lift=0.10)
        for f in fighters:                                         # nuke targeting circle, seen by both players
            if f.state == State.ULT_TARGET and f.aim_point is not None:
                ax, az = max(-14.5, min(14.5, f.aim_point[0])), max(-14.5, min(14.5, f.aim_point[2]))
                owner = 0 if f.rig.side is Side.RED else 1
                self._floor_quad(ax, az, E.BOMB_R, 3, TEAM[owner], fill=0.25 + 0.15 * math.sin(t * 6.0))
        C.EndBlendMode()
        C.rlEnableBackfaceCulling()
        C.rlEnableDepthMask()
        for e in spikes:                                           # solid rock spikes
            self._draw_spikes(e)
        for tail, tip, d, ult, glow in arrows:                     # solid luminous/metallic arrows
            shaft_c = (235, 245, 255, 255) if ult else (225, 195, 130, 255)
            C.DrawCylinderEx(tail, tip, 0.018, 0.018, 6, shaft_c)
            C.DrawCylinderEx(tip, (tip[0] + d[0] * 0.14, tip[1] + d[1] * 0.14, tip[2] + d[2] * 0.14), 0.042, 0.0, 6,
                             (240, 248, 255, 255))
            for k in (-1, 1):
                C.DrawCylinderEx(tail, (tail[0] + d[0] * 0.18, tail[1] + d[1] * 0.18 + 0.038 * k, tail[2] + d[2] * 0.18),
                                 0.005, 0.036, 4, _c(glow, 255))

    def _draw_net(self, e, col) -> None:
        """Elephant net (24): a rope mesh in flight / on the ground, wrapped round whoever it caught."""
        rope = (230, 205, 140, 230)
        if e.caught is not None:
            c = e.p
            for k in range(5):                                 # rings around the body
                y = c[1] - 0.8 + k * 0.4
                C.DrawCircle3D((c[0], y, c[2]), 0.45, (1, 0, 0), 90.0, rope)
            for k in range(8):                                 # vertical ropes
                a = k * math.pi / 4
                x, z = c[0] + math.cos(a) * 0.45, c[2] + math.sin(a) * 0.45
                C.DrawLine3D((x, c[1] - 0.85, z), (x, c[1] + 0.9, z), rope)
            return
        r = e.radius()
        p = e.p
        n = 6
        for i in range(n + 1):                                 # square rope grid, flat
            o = -r + 2 * r * i / n
            sag = 0.0 if e.landed else -0.15 * (1 - (o / r) ** 2)
            C.DrawLine3D((p[0] + o, p[1] + sag, p[2] - r), (p[0] + o, p[1] + sag, p[2] + r), rope)
            C.DrawLine3D((p[0] - r, p[1] + sag, p[2] + o), (p[0] + r, p[1] + sag, p[2] + o), rope)
        for sx in (-1, 1):                                     # weights at the corners
            for sz in (-1, 1):
                C.DrawSphere((p[0] + sx * r, p[1], p[2] + sz * r), 0.06, (90, 80, 70, 255))

    def _draw_lasers(self, e, col) -> None:
        fade = max(0.0, 1.0 - e.age / E.LASER_LIFE)
        y = e.y + 1.0
        o = (e.x, y, e.z)
        for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            end = (e.x + d[0] * 40.0, y, e.z + d[1] * 40.0)
            w = 0.35 * (0.6 + 0.4 * math.sin(self.time * 60.0))
            C.DrawCylinderEx(o, end, w * 1.8, w * 1.8, 10, _c([v * 255 for v in col], 70 * fade))
            C.DrawCylinderEx(o, end, w * 0.6, w * 0.6, 8, _c((255, 255, 255), 220 * fade))

    def _draw_spikes(self, e, terrain=None) -> None:
        fr = e.front()
        if fr is None:
            return
        ter = terrain if terrain is not None else self._terrain
        axis, c = fr
        for i in range(-16, 17):
            for k, off in enumerate((-0.9, -0.3, 0.3, 0.9)):
                h = 1.6 * max(0.0, 1.0 - abs(off) / 1.3) * (0.7 + 0.3 * math.sin(i * 1.7 + k))
                if axis == "z":
                    px, pz = i * 0.95 + 0.3 * k, c + off
                else:
                    px, pz = c + off, i * 0.95 + 0.3 * k
                py = ter.surface_y(px, pz) if ter is not None else 0.0
                base = (px, py, pz)
                C.DrawCylinderEx(base, add(base, (0.0, h, 0.0)), 0.26, 0.0, 6, (150, 130, 110, 255))
                C.DrawCylinderEx(base, add(base, (0.0, h * 0.4, 0.0)), 0.3, 0.2, 6, (255, 150, 60, 60))
