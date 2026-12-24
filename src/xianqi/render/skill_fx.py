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
        ra = getattr(self.ca, "render", None)
        f.set_float("u_time", self.time)
        f.set_vec("u_fieldColor", color)
        f.set_float("u_intensity", intensity)
        f.set_int("u_mode", mode)
        f.set_int("u_quality", int(getattr(ra, "quality_tier", 2)) if ra is not None else 2)
        f.set_int("u_hdrMode", 1 if (ra is not None and getattr(ra, "hdr_mode", False)) else 0)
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
        quad_cache = getattr(self, "_quad_cache", None)
        if quad_cache is None:
            quad_cache = self._quad_cache = {}
        flat_cache = getattr(self, "_flat_cache", None)
        if flat_cache is None:
            flat_cache = self._flat_cache = {}
        if getattr(self, "_quad_terrain", None) is not terrain:
            quad_cache.clear()
            flat_cache.clear()
            self._quad_terrain = terrain
        ra = getattr(getattr(self, "ca", None), "render", None)
        tier = max(0, min(3, int(getattr(ra, "quality_tier", 2))))
        max_n = (6, 8, 10, 12)[tier]
        n = min(max_n, 4 if r <= 1.2 else (8 if r <= 2.8 else (10 if r <= 5.0 else 12)))
        key = (id(terrain), getattr(terrain, "version", 0), n, round(x, 2), round(z, 2), round(r, 2), round(lift, 3))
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

    _METAL_PROPS = frozenset({"atomic_bomb", "siege_missile", "rpg_rocket"})

    def _draw_metal_model(self, model, m, *, is_weapon: bool, roughness: float, min_metal: float,
                          emissive: float, emissive_col, team_col=None) -> None:
        prog = self.ca.metal
        prog.set_int("u_hasAlbedoMap", 0)
        prog.set_int("u_hasNormalMap", 0)
        prog.set_int("u_hasMRMap", 0)
        prog.set_float("u_hitFlash", 0.0)
        prog.set_float("u_dissolve", 0.0)
        prog.set_float("u_burn", 0.0)
        prog.set_float("u_parryGlow", 0.0)
        prog.set_vec("u_emissiveColor", emissive_col)
        if team_col is not None:
            prog.set_vec("u_teamColor", team_col)
        prog.set_int("u_isWeapon", 1 if is_weapon else 0)
        prog.set_float("u_roughness", roughness)
        for i in range(model.meshCount):
            mat = model.materials[model.meshMaterial[i]]
            mat.shader = prog.shader
            metal = float(mat.maps[rl.MATERIAL_MAP_METALNESS].value)
            prog.set_float("u_metallic", max(min_metal, metal))
            prog.set_float("u_emissive", emissive)
            C.DrawMesh(model.meshes[i], mat, m)
        prog.set_float("u_emissive", 0.0)

    def prop(self, name: str, m, emissive: float = 0.0, emissive_col=(1.0, 0.45, 0.08)) -> None:
        model = self.ca.prop(name)
        if model is None:
            return
        is_ord = name in self._METAL_PROPS
        self._draw_metal_model(
            model, m,
            is_weapon=is_ord,
            roughness=0.15 if is_ord else 0.48,
            min_metal=0.80 if is_ord else 0.0,
            emissive=emissive,
            emissive_col=emissive_col,
        )

    def prop_depth(self, name: str, m, depth_mat) -> None:
        model = self.ca.prop(name)
        if model is None:
            return
        for i in range(model.meshCount):
            C.DrawMesh(model.meshes[i], depth_mat, m)

    # -- per frame ------------------------------------------------------------------------
    def update(self, dt: float, engine) -> None:
        """Particles that belong to entities (framerate-independent and quality-scaled)."""
        self.time += dt
        ter = getattr(engine, "terrain", None)
        if ter is not None:
            self._terrain = ter
        v = self.vfx
        tier = max(0, min(3, int(getattr(getattr(self.ca, "render", None), "quality_tier", 2))))
        rate_k = dt * 60.0 * (0.40, 0.65, 0.88, 1.00)[tier]

        def _take(base_per_60hz: float) -> int:
            f = base_per_60hz * rate_k
            n = int(f)
            return n + (1 if random.random() < (f - n) else 0)

        for e in engine.entities:
            if e.kind == "meteor" and e.delay <= e.age < e.delay + E.METEOR_FALL and random.random() < 0.9 * rate_k:
                p = self._meteor_pos(e, ter)
                v.particles.append(Particle(p, (random.uniform(-1, 1), 2.0, random.uniform(-1, 1)), 0.5, 0.5, 0.35,
                                            (255, random.randint(100, 170), 30), "ember", grow=0.5))
                v.particles.append(Particle(p, (0, 1.0, 0), 1.0, 1.0, 0.4, (70, 60, 55), "smoke", grow=1.0))
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL and random.random() < rate_k:
                p = self._mini_pos(e, ter)
                v.particles.append(Particle(p, (random.uniform(-0.5, 0.5), 1.0, random.uniform(-0.5, 0.5)), 0.3, 0.3,
                                            0.18, (255, random.randint(110, 180), 30), "ember", grow=0.4))
            elif e.kind == "kunai":
                team = TEAM8.get(e.owner, (190, 240, 255))              # team smoke trail (25)
                for _ in range(_take(2.0)):
                    p = add(e.p, (random.uniform(-0.05, 0.05), random.uniform(-0.05, 0.05), random.uniform(-0.05, 0.05)))
                    v.particles.append(Particle(p, (random.uniform(-0.2, 0.2), 0.35, random.uniform(-0.2, 0.2)),
                                                0.7, 0.7, random.uniform(0.07, 0.12), team, "smoke", grow=0.7))
                if random.random() < 0.6 * rate_k:
                    v.particles.append(Particle(e.p, (0, 0.3, 0), 0.25, 0.25, 0.04, (190, 240, 255), "spark"))
            elif e.kind in ("chariot", "achariot") and e.age >= e.delay_t and random.random() < 0.8 * rate_k:
                p = e.pos()
                by = ter.floor_y(p[0], p[2]) if ter is not None else 0.0
                v.particles.append(Particle((p[0] + random.uniform(-1, 1), by + 0.1, p[2] + random.uniform(-1, 1)),
                                            (0, 0.8, 0), 0.9, 0.9, 0.45, (150, 130, 105), "smoke", grow=1.2))
            elif e.kind == "spikes" and random.random() < 0.7 * rate_k:
                fr = e.front()
                if fr is not None:
                    axis, c = fr
                    o = random.uniform(-15, 15)
                    px, pz = (o, c) if axis == "z" else (c, o)
                    py = (ter.surface_y(px, pz) if ter is not None else 0.0) + 0.1
                    v.particles.append(Particle((px, py, pz), (random.uniform(-1, 1), random.uniform(2, 5), random.uniform(-1, 1)),
                                                0.9, 0.9, 0.08, (120, 100, 80), "chunk", gravity=9.81))
            elif e.kind == "bomb" and e.age < E.BOMB_DELAY:
                u = e.age / E.BOMB_DELAY
                by = ter.floor_y(e.x, e.z) if ter is not None else 0.0
                y = by + 24.0 * (1.0 - u) ** 1.6 + 0.8
                if random.random() < rate_k:
                    tail_p = (e.x + random.uniform(-0.18, 0.18), y + 1.8, e.z + random.uniform(-0.18, 0.18))
                    v.particles.append(Particle(tail_p, (random.uniform(-0.6, 0.6), 2.5, random.uniform(-0.6, 0.6)),
                                                0.85, 0.85, 0.34, (195, 195, 200), "smoke", grow=1.15))
                if random.random() < 0.75 * rate_k:
                    nose_p = (e.x + random.uniform(-0.35, 0.35), y - 0.8, e.z + random.uniform(-0.35, 0.35))
                    v.particles.append(Particle(nose_p, (random.uniform(-1.5, 1.5), 4.0, random.uniform(-1.5, 1.5)),
                                                0.28, 0.28, 0.08, (255, random.randint(140, 220), 65), "ember"))
            elif e.kind == "net":
                if e.caught is None and not e.landed:
                    if random.random() < 0.75 * rate_k:
                        r = e.radius()
                        a = random.uniform(0.0, math.tau)
                        sp = (e.p[0] + math.cos(a) * r * 0.85, e.p[1] + random.uniform(-0.12, 0.12),
                              e.p[2] + math.sin(a) * r * 0.85)
                        v.particles.append(Particle(sp, (random.uniform(-0.6, 0.6), random.uniform(-0.3, 0.8),
                                                         random.uniform(-0.6, 0.6)),
                                                    0.30, 0.30, 0.04, (255, 215, 115), "spark", gravity=2.0))
                elif e.caught is not None and random.random() < 0.35 * rate_k:
                    a = random.uniform(0.0, math.tau)
                    y0 = e.caught.position[1]
                    sp = (e.p[0] + math.cos(a) * 0.72, y0 + random.uniform(0.15, 1.95), e.p[2] + math.sin(a) * 0.72)
                    v.particles.append(Particle(sp, (math.cos(a) * 0.4, random.uniform(0.6, 1.5), math.sin(a) * 0.4),
                                                0.40, 0.40, 0.045, (255, 215, 110), "ember"))
            elif e.kind == "field" and not e.pushed:
                c = e.center(engine)
                for _ in range(_take(3.0)):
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
        self._draw_metal_model(
            model, m,
            is_weapon=True,
            roughness=0.12,
            min_metal=0.84,
            emissive=emissive,
            emissive_col=col,
            team_col=col,
        )

    @staticmethod
    def _aim_matrix(d, pos, s=1.0):
        """Model +Z (blade axis) pointed along d, placed at pos."""
        yaw = math.atan2(d[0], d[2])
        pitch = -math.degrees(math.asin(max(-1.0, min(1.0, d[1]))))
        return compose(scale((s, s, s)), rot_axis("X", pitch), rot_y(yaw), translate(pos))

    def _draw_rider_props(self, engine) -> None:
        """Advisor's floating blades."""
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
                y = by + 24.0 * (1.0 - u) ** 1.6 + 1.05
                # Nose-down Fat Man atomic bomb (tail box-shroud pointing skyward)
                self.prop("atomic_bomb", compose(scale(1.18), rot_y(e.age * 2.2), translate((e.x, y, e.z))))
            elif e.kind == "net":
                self._draw_net_solid(e, terrain)
            elif e.kind == "spears" and self.spear_model is not None:
                spear_col = TEAM.get(e.owner, (0.7, 0.9, 1.0))
                for hx, hy, hz, a in e.heads(engine):
                    spin = e.age * 18.0
                    m = compose(scale((1.2, 1.2, 2.2)), rot_axis("Z", math.degrees(spin)),
                                rot_y(math.pi / 2 - a), translate((hx - math.cos(a) * 1.1, hy, hz - math.sin(a) * 1.1)))
                    self._model(self.spear_model, m, emissive=0.55, col=spear_col)
        # Solid 3D RPG rocket warheads for live Cannon shells
        for pr in getattr(self.vfx, "projectiles", ()):
            if pr.kind == "shell" and not pr.done:
                d = norm(pr.vel)
                s = 1.15 * (0.95 + 0.35 * max(0.0, pr.big - 1.0))
                roll = math.degrees(getattr(pr, "age", 0.0) * 16.0)
                self.prop("rpg_rocket", compose(rot_axis("Z", roll), self._aim_matrix(d, pr.pos, s)), emissive=0.0)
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
                fill_u = min(1.0, e.age / E.BOMB_DELAY)
                self._floor_quad(e.x, e.z, E.BOMB_R, 3, (1.0, 0.32, 0.08), fill=fill_u)
                self._floor_quad(e.x, e.z, E.BOMB_R * 0.45, 3, (1.0, 0.85, 0.15), fill=fill_u)
                if e.age < E.BOMB_DELAY:
                    by = self._terrain.floor_y(e.x, e.z) if self._terrain is not None else 0.0
                    y_b = by + 24.0 * (1.0 - fill_u) ** 1.6 + 1.05
                    # Supersonic Mach condensation cone + nose re-entry glow
                    C.DrawCylinderEx((e.x, y_b - 1.35, e.z), (e.x, y_b + 0.55, e.z), 0.16, 1.65, 16,
                                     (255, 240, 210, 68))
                    C.DrawSphere((e.x, y_b - 1.45, e.z), 0.55, (255, 185, 70, 95))
                    # Vertical nuclear drop targeting beam
                    C.DrawCylinderEx((e.x, by + 0.05, e.z), (e.x, y_b - 1.2, e.z), 0.14, 0.05, 8,
                                     (255, 90, 30, int(90 * (0.4 + 0.6 * fill_u))))
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL:
                self._floor_quad(e.x, e.z, E.MiniMeteor.R, 3, (1.0, 0.45, 0.1), fill=e.age / E.MiniMeteor.FALL)
            elif e.kind == "achariot" and e.age < 0.5:
                self._lane_quad(e.start, e.d, e.length, E.CHARIOT_HALF_W, col, life=1.0 - e.age / 0.5)
            elif e.kind == "net":
                self._draw_net_fx(e, col, fwd)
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
        # Restore transparent-pass depth mask OFF so subsequent light halos, motes, ghosts,
        # combat VFX, and rain NEVER write invisible square quads to the depth buffer!
        C.rlDrawRenderBatchActive()
        C.rlDisableDepthMask()

    def _draw_net_solid(self, e, terrain=None) -> None:
        """Elephant special: solid 3D unfolding bola-snare in flight/on ground, snapping shut into
        a heavy forged-iron & bronze domed prison cage around the caught enemy."""
        ter = terrain if terrain is not None else self._terrain
        iron = (56, 60, 70, 255)
        iron_dark = (36, 39, 46, 255)
        bronze = (196, 152, 68, 255)
        gold = (238, 196, 92, 255)
        rope = (212, 178, 108, 255)

        if e.caught is not None:
            f = e.caught
            # Punchy 0.22s clamp-shut animation with slight elastic settle
            u = min(1.0, getattr(e, "catch_age", 1.0) / 0.22)
            ease = 1.0 - (1.0 - u) ** 3
            overshoot = 1.0 + 0.08 * math.sin(u * math.pi) if u < 1.0 else 1.0
            # Subtle metallic rattle right before breaking free
            rattle = 0.0
            if e.hold < 0.28:
                rattle = 0.028 * math.sin(self.time * 62.0) * (1.0 - e.hold / 0.28)
            cx = f.position[0] + rattle
            cz = f.position[2] - rattle * 0.7
            y0 = f.position[1]
            # Snap from wide unfolded snare (1.40 m) into tight prison cage (0.72 m)
            R = (1.40 + (0.72 - 1.40) * ease) * overshoot
            H = 1.88 * ease
            y_top = y0 + H
            dome_h = 0.44 * ease
            y_apex = y_top + dome_h
            n_bars = 8

            ring_bot = []
            ring_mid1 = []
            ring_mid2 = []
            ring_top = []
            ring_dome = []
            for k in range(n_bars):
                a = k * (math.tau / n_bars) + 0.2
                ca, sa = math.cos(a), math.sin(a)
                ring_bot.append((cx + ca * R, y0 + 0.05, cz + sa * R))
                ring_mid1.append((cx + ca * R, y0 + H * 0.34, cz + sa * R))
                ring_mid2.append((cx + ca * R, y0 + H * 0.68, cz + sa * R))
                ring_top.append((cx + ca * R, y_top, cz + sa * R))
                ring_dome.append((cx + ca * (R * 0.54), y_top + dome_h * 0.68, cz + sa * (R * 0.54)))

            # 8 heavy forged-iron vertical prison bars + bronze collars + ground anchor spikes
            for k in range(n_bars):
                a = k * (math.tau / n_bars) + 0.2
                ca, sa = math.cos(a), math.sin(a)
                pb, pt = ring_bot[k], ring_top[k]
                C.DrawCylinderEx((pb[0], y0, pb[2]), pt, 0.032, 0.030, 8, iron)
                # Decorative bronze cuff rivets at base, waist, and crown
                C.DrawSphere(ring_bot[k], 0.054, bronze)
                C.DrawSphere(ring_mid1[k], 0.042, bronze)
                C.DrawSphere(ring_mid2[k], 0.042, bronze)
                C.DrawSphere(ring_top[k], 0.054, gold)
                # Ground-anchoring iron claws pinning the cage to the floor
                claw_tip = (cx + ca * (R + 0.28), y0 - 0.04, cz + sa * (R + 0.28))
                C.DrawCylinderEx((pb[0], y0 + 0.16, pb[2]), claw_tip, 0.034, 0.008, 6, iron_dark)

            # Heavy octagonal bottom collar, top collar, and two mid-height reinforcement rings
            for k in range(n_bars):
                kn = (k + 1) % n_bars
                C.DrawCylinderEx(ring_bot[k], ring_bot[kn], 0.044, 0.044, 8, iron_dark)
                C.DrawCylinderEx(ring_top[k], ring_top[kn], 0.042, 0.042, 8, iron_dark)
                C.DrawCylinderEx(ring_mid1[k], ring_mid1[kn], 0.025, 0.025, 6, bronze)
                C.DrawCylinderEx(ring_mid2[k], ring_mid2[kn], 0.025, 0.025, 6, bronze)
                # Diagonal criss-cross iron chain straps across the mid panels (real cage lattice)
                C.DrawCylinderEx(ring_mid1[k], ring_mid2[kn], 0.016, 0.016, 5, rope)
                C.DrawCylinderEx(ring_mid2[k], ring_mid1[kn], 0.016, 0.016, 5, rope)

            # Domed iron crown roof converging into the ornate golden Imperial Padlock keystone
            apex = (cx, y_apex, cz)
            for k in range(n_bars):
                kn = (k + 1) % n_bars
                C.DrawCylinderEx(ring_top[k], ring_dome[k], 0.028, 0.024, 6, iron)
                C.DrawCylinderEx(ring_dome[k], apex, 0.024, 0.018, 6, bronze)
                C.DrawCylinderEx(ring_dome[k], ring_dome[kn], 0.020, 0.020, 6, bronze)

            # Ornate golden padlock/seal crown on top
            C.DrawCylinderEx((cx, y_apex - 0.06, cz), (cx, y_apex + 0.14, cz), 0.16, 0.13, 10, gold)
            C.DrawSphere((cx, y_apex + 0.16, cz), 0.11, bronze)
            C.DrawCylinderEx((cx - 0.08, y_apex + 0.14, cz), (cx - 0.08, y_apex + 0.30, cz), 0.024, 0.024, 6, iron)
            C.DrawCylinderEx((cx + 0.08, y_apex + 0.14, cz), (cx + 0.08, y_apex + 0.30, cz), 0.024, 0.024, 6, iron)
            C.DrawCylinderEx((cx - 0.08, y_apex + 0.30, cz), (cx + 0.08, y_apex + 0.30, cz), 0.024, 0.024, 6, iron)
            return

        r = e.radius()
        p = e.p
        n_arms = 6

        if e.landed:
            # Ground-deployed snare trap conforming to terrain with 6 driven iron stakes
            cy = ter.surface_y(p[0], p[2]) if ter is not None else p[1]
            hub = (p[0], cy + 0.09, p[2])
            C.DrawCylinderEx((p[0], cy, p[2]), (p[0], cy + 0.12, p[2]), 0.18, 0.14, 10, bronze)
            C.DrawSphere((p[0], cy + 0.13, p[2]), 0.09, gold)
            outer_pts = []
            mid_pts = []
            for k in range(n_arms):
                a = k * (math.tau / n_arms) + e.age * 0.4
                ca, sa = math.cos(a), math.sin(a)
                mx, mz = p[0] + ca * (r * 0.52), p[2] + sa * (r * 0.52)
                ox, oz = p[0] + ca * r, p[2] + sa * r
                my = (ter.surface_y(mx, mz) if ter is not None else cy) + 0.06
                oy = (ter.surface_y(ox, oz) if ter is not None else cy) + 0.06
                mid_pts.append((mx, my, mz))
                outer_pts.append((ox, oy, oz))
                # Driven iron corner stake + bronze cap
                C.DrawCylinderEx((ox, oy - 0.10, oz), (ox, oy + 0.24, oz), 0.048, 0.024, 6, iron_dark)
                C.DrawSphere((ox, oy + 0.24, oz), 0.055, gold)
            for k in range(n_arms):
                kn = (k + 1) % n_arms
                C.DrawCylinderEx(hub, mid_pts[k], 0.022, 0.020, 6, rope)
                C.DrawCylinderEx(mid_pts[k], outer_pts[k], 0.020, 0.020, 6, rope)
                C.DrawCylinderEx(mid_pts[k], mid_pts[kn], 0.018, 0.018, 6, rope)
                C.DrawCylinderEx(outer_pts[k], outer_pts[kn], 0.026, 0.026, 6, bronze)
                C.DrawCylinderEx(mid_pts[k], outer_pts[kn], 0.014, 0.014, 5, rope)
            return

        # In flight: spinning, unfolding 3D parabolic bola-cage oriented along velocity
        fwd_v = norm(e.v)
        ref = (0.0, 1.0, 0.0) if abs(fwd_v[1]) < 0.9 else (1.0, 0.0, 0.0)
        right_v = norm(cross(fwd_v, ref))
        up_v = cross(right_v, fwd_v)
        spin = e.age * 11.5
        billow = 0.88 * min(1.0, 0.42 + e.age * 2.8)

        # Leading bronze-and-iron lock hub
        hub = add(p, mul(fwd_v, billow * 0.48))
        C.DrawSphere(hub, 0.125, gold)
        C.DrawCylinderEx(sub(hub, mul(fwd_v, 0.11)), add(hub, mul(fwd_v, 0.11)), 0.085, 0.06, 8, iron_dark)

        mid_pts = []
        outer_pts = []
        for k in range(n_arms):
            a = spin + k * (math.tau / n_arms)
            radial = add(mul(right_v, math.cos(a)), mul(up_v, math.sin(a)))
            # Deep sweeping capture dome so it reads boldly from both side and behind
            mp = add(add(p, mul(radial, r * 0.58)), mul(fwd_v, billow * 0.06))
            op = add(add(p, mul(radial, r)), mul(fwd_v, -billow * 0.72))
            mid_pts.append(mp)
            outer_pts.append(op)
            # Heavy bronze-capped iron bola anchor weight at each outer corner
            C.DrawSphere(op, 0.095, iron_dark)
            C.DrawCylinderEx(op, add(op, mul(radial, 0.16)), 0.062, 0.014, 6, bronze)

        for k in range(n_arms):
            kn = (k + 1) % n_arms
            C.DrawCylinderEx(hub, mid_pts[k], 0.024, 0.020, 6, bronze)
            C.DrawCylinderEx(mid_pts[k], outer_pts[k], 0.020, 0.022, 6, rope)
            C.DrawCylinderEx(mid_pts[k], mid_pts[kn], 0.018, 0.018, 6, rope)
            C.DrawCylinderEx(outer_pts[k], outer_pts[kn], 0.022, 0.022, 6, gold)
            C.DrawCylinderEx(mid_pts[k], outer_pts[kn], 0.014, 0.014, 5, rope)

    def _draw_net_fx(self, e, col, fwd) -> None:
        """Elephant special additive energy overlay: flight ribbon + ground ring + cage lock glow."""
        gold_f = (1.0, 0.78, 0.26)
        if e.caught is not None:
            f = e.caught
            u = min(1.0, getattr(e, "catch_age", 1.0) / 0.22)
            ease = 1.0 - (1.0 - u) ** 3
            cx, y0, cz = f.position
            R = 1.40 + (0.72 - 1.40) * ease
            H = 1.88 * ease
            snap_flash = max(0.0, 1.0 - getattr(e, "catch_age", 1.0) / 0.35)
            pulse = 0.65 + 0.35 * math.sin(self.time * 8.0)
            # Glowing imperial containment seal on the ground beneath the cage
            self._floor_quad(cx, cz, R + 0.28, 3, gold_f, life=0.85 + 0.15 * pulse, fill=1.0 - (e.hold / max(e.max_hold, 0.1)))
            # Subtle translucent energy accent along the iron bars + padlock aura (lets solid metal shine!)
            bar_a = int(28 + 115 * snap_flash + 16 * pulse)
            bar_col = _c((255, 200, 78), bar_a)
            for k in range(8):
                a = k * (math.tau / 8.0) + 0.2
                x, z = cx + math.cos(a) * R, cz + math.sin(a) * R
                C.DrawCylinderEx((x, y0 + 0.04, z), (x, y0 + H, z), 0.038, 0.038, 6, bar_col)
            # Crisp subtle halo around the top padlock crown
            C.DrawSphere((cx, y0 + H + 0.44 * ease + 0.12, cz), 0.19 + 0.12 * snap_flash,
                         _c((255, 215, 95), int(62 + 95 * snap_flash)))
            # Expanding clamp shock-ring at waist height during the snap-shut transition
            if snap_flash > 0.02:
                self._draw_ground_ring(cx, cz, R + (1.0 - snap_flash) * 0.65,
                                       _c((255, 225, 130), int(230 * snap_flash)), lift=1.05)
            return

        r = e.radius()
        p = e.p
        if not e.landed:
            # Kinetic golden/team ribbon trail following the thrown snare pod
            pts = [p] + list(getattr(e, "trail", ()))
            self.vfx.draw_ribbon_trail(pts, 0.22, gold_f, fwd, intensity=1.15, tail_color=col)
            C.DrawSphere(p, 0.20, _c((255, 215, 105), 115))
            # Crisp landing projection ring directly beneath the flying net
            self._floor_quad(p[0], p[2], r, 3, gold_f, life=0.55, fill=0.18)
        else:
            # Pulsing armed snare trap circle on the ground
            fill = min(1.0, getattr(e, "landed_age", 0.0) / 0.5)
            self._floor_quad(p[0], p[2], r + 0.18, 3, gold_f, life=0.85, fill=0.35 + 0.35 * fill)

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
        tier = max(0, min(3, int(getattr(getattr(self.ca, "render", None), "quality_tier", 2))))
        step = 2 if tier == 0 else 1
        offs = (-0.6, 0.6) if tier == 0 else (-0.9, -0.3, 0.3, 0.9)
        collars: list[tuple[tuple, float]] = []
        for i in range(-16, 17, step):
            for k, off in enumerate(offs):
                h = 1.6 * max(0.0, 1.0 - abs(off) / 1.3) * (0.7 + 0.3 * math.sin(i * 1.7 + k))
                if axis == "z":
                    px, pz = i * 0.95 + 0.3 * k, c + off
                else:
                    px, pz = c + off, i * 0.95 + 0.3 * k
                py = ter.surface_y(px, pz) if ter is not None else 0.0
                base = (px, py, pz)
                C.DrawCylinderEx(base, add(base, (0.0, h, 0.0)), 0.26, 0.0, 6, (150, 130, 110, 255))
                collars.append((base, h))
        if collars and tier > 0:
            C.rlDisableDepthMask()
            for base, h in collars:
                C.DrawCylinderEx(base, add(base, (0.0, h * 0.4, 0.0)), 0.3, 0.2, 6, (255, 150, 60, 60))
            C.rlEnableDepthMask()
