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
        self.ground = ShaderProgram(None, "ground_fx.fs")
        self.field_sh = ShaderProgram(None, "raymarch_field.fs")
        self.time = 0.0
        spear = combat_assets.manifest["weapons"].get("horse/spear")
        self.spear_model = combat_assets.weapon_model(spear["file"]) if spear else None
        jian = combat_assets.manifest["weapons"].get("advisor/sword")
        self.blade_model = combat_assets.weapon_model(jian["file"]) if jian else None

    def unload(self) -> None:
        self.ground.unload()
        self.field_sh.unload()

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
    def _floor_quad(self, x, z, r, mode, color, life=1.0, fill=0.0, seed=0.0, y=0.03) -> None:
        g = self.ground
        g.set_float("u_time", self.time)
        g.set_int("u_mode", mode)
        g.set_vec("u_color", color)
        g.set_float("u_life", life)
        g.set_float("u_fill", fill)
        g.set_float("u_seed", seed)
        C.BeginShaderMode(g.shader)
        C.rlBegin(rl.RL_QUADS)
        C.rlColor4ub(255, 255, 255, 255)
        for (px, pz), (u, v) in (((x - r, z - r), (0, 0)), ((x - r, z + r), (0, 1)), ((x + r, z + r), (1, 1)),
                                 ((x + r, z - r), (1, 0))):
            C.rlTexCoord2f(u, v)
            C.rlVertex3f(px, y, pz)
        C.rlEnd()
        C.EndShaderMode()

    def _lane_quad(self, start, d, length, half_w, color, life=1.0) -> None:
        g = self.ground
        g.set_float("u_time", self.time)
        g.set_int("u_mode", 4)
        g.set_vec("u_color", color)
        g.set_float("u_life", life)
        side = (-d[2], 0.0, d[0])
        end = add(start, mul(d, length))
        pts = [add(start, mul(side, -half_w)), add(start, mul(side, half_w)), add(end, mul(side, half_w)),
               add(end, mul(side, -half_w))]
        uvs = ((0, 0), (0, 1), (length / 6.0, 1), (length / 6.0, 0))
        C.BeginShaderMode(g.shader)
        C.rlBegin(rl.RL_QUADS)
        C.rlColor4ub(255, 255, 255, 255)
        for p, (u, v) in zip(pts, uvs):
            C.rlTexCoord2f(u, v)
            C.rlVertex3f(p[0], 0.035, p[2])
        C.rlEnd()
        C.EndShaderMode()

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
        v = self.vfx
        for e in engine.entities:
            if e.kind == "meteor" and e.delay <= e.age < e.delay + E.METEOR_FALL and random.random() < 0.9:
                p = self._meteor_pos(e)
                v.particles.append(Particle(p, (random.uniform(-1, 1), 2.0, random.uniform(-1, 1)), 0.5, 0.5, 0.35,
                                            (255, random.randint(100, 170), 30), "ember", grow=0.5))
                v.particles.append(Particle(p, (0, 1.0, 0), 1.0, 1.0, 0.4, (70, 60, 55), "smoke", grow=1.0))
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL:
                p = self._mini_pos(e)
                v.particles.append(Particle(p, (random.uniform(-0.5, 0.5), 1.0, random.uniform(-0.5, 0.5)), 0.3, 0.3,
                                            0.18, (255, random.randint(110, 180), 30), "ember", grow=0.4))
            elif e.kind == "nuke" and not e.done:
                v.particles.append(Particle(e.p, (random.uniform(-0.4, 0.4), 0.6, random.uniform(-0.4, 0.4)), 0.9, 0.9,
                                            0.3, (110, 105, 100), "smoke", grow=1.0))
                v.particles.append(Particle(e.p, mul(e.d, -4.0), 0.25, 0.25, 0.14, (255, 160, 50), "ember"))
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
                v.particles.append(Particle(add(p, (random.uniform(-1, 1), 0.1, random.uniform(-1, 1))),
                                            (0, 0.8, 0), 0.9, 0.9, 0.45, (150, 130, 105), "smoke", grow=1.2))
            elif e.kind == "spikes" and random.random() < 0.7:
                fr = e.front()
                if fr is not None:
                    axis, c = fr
                    o = random.uniform(-15, 15)
                    p = (o, 0.1, c) if axis == "z" else (c, 0.1, o)
                    v.particles.append(Particle(p, (random.uniform(-1, 1), random.uniform(2, 5), random.uniform(-1, 1)),
                                                0.9, 0.9, 0.08, (120, 100, 80), "chunk", gravity=9.81))
            elif e.kind == "field" and random.random() < 0.6:
                c = e.center(engine)
                a = random.uniform(0, 2 * math.pi)
                p = (c[0] + math.cos(a) * E.FIELD_R, 0.4 + random.uniform(0, 1.5), c[2] + math.sin(a) * E.FIELD_R)
                vel = ((c[0] - p[0]) * 1.4, 0.0, (c[2] - p[2]) * 1.4)
                v.particles.append(Particle(p, vel, 0.7, 0.7, 0.05, TEAM8[e.owner], "spark"))

    def _mini_pos(self, e):
        u = min(1.0, max(0.0, e.age / E.MiniMeteor.FALL))
        return (e.x - 2.0 * (1 - u), 12.0 * (1 - u) + 0.3, e.z - 1.5 * (1 - u))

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
            if f.kit.kit == "cannon" and (f.state == State.ULT_TARGET or f.nuke_ready):
                self._draw_cannon_nuke(f)
            if f.state == State.MISSILE:
                self._draw_missile(f)

    def _draw_cannon_nuke(self, f) -> None:
        """Cannon ult (25): the free hand takes a mini nuke from the hip and slots it down the
        mortar (Anim_Nuke_Load); afterwards its nose peeks out of the muzzle while aiming."""
        part = next((p for p in f.rig.weapons if p.meta.get("muzzle")), None)
        if part is None or part.matrix is None:
            return
        from ..combat.mathx import norm as _n, xform_point
        muzzle = xform_point(part.matrix, part.meta["muzzle"])
        grip = xform_point(part.matrix, (0.0, 0.0, 0.0))
        d = _n(sub(muzzle, grip))
        fr = f.frame if (f.state == State.ULT_TARGET and f.rig.clip == "Anim_Nuke_Load") else 99.0
        inside = add(muzzle, mul(d, -0.12))                 # nose just out of the bore
        if fr < 5.0:
            return
        if fr < 19.0:
            hand = add(f.rig.bone_world("Hand_L"), (0.0, 0.05, 0.0))
            u = max(0.0, min(1.0, (fr - 9.0) / 8.0))
            nd = _n(add(mul((0.0, 1.0, 0.0), 1.0 - u), mul(d, u)))
            self.prop("mini_nuke", self._aim_matrix(nd, hand))
            return
        u = min(1.0, (fr - 19.0) / 5.0)
        above = add(muzzle, mul(d, 0.22))
        p = add(mul(above, 1.0 - u), mul(inside, u))        # dropped down the barrel
        self.prop("mini_nuke", self._aim_matrix(d, p))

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

    def _meteor_pos(self, e):
        u = min(1.0, max(0.0, (e.age - e.delay) / E.METEOR_FALL))
        return (e.x - 6.0 * (1 - u), 28.0 * (1 - u) + 0.4, e.z - 4.0 * (1 - u))

    # -- drawing ----------------------------------------------------------------------------------
    def draw_opaque(self, engine, terrain) -> None:
        """Props that cast shadows and write depth (chariots, meteors, bombs, towers, spears)."""
        for b in terrain.towers() if terrain else ():
            cx, cz = b.center
            self.prop("watchtower", translate((cx, 0.0, cz)))
        for e in engine.entities:
            if e.kind == "meteor" and e.delay <= e.age < e.delay + E.METEOR_FALL + 0.05:
                p = self._meteor_pos(e)
                spin = e.age * 5.0
                self.prop("meteor", compose(rot_axis("X", math.degrees(spin)), rot_y(spin * 0.7), translate(p)),
                          emissive=1.2)
            elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL + 0.02:
                p = self._mini_pos(e)
                self.prop("meteor", compose(scale(0.42), rot_axis("X", e.age * 600.0), translate(p)), emissive=1.4)
            elif e.kind == "nuke" and not e.done:
                s = min(1.7, 1.0 + e.age * 6.0)                        # mini nuke out of the mortar (25)
                self.prop("mini_nuke", compose(rot_axis("Z", math.degrees(e.age * 9.0)), self._aim_matrix(e.d, e.p, s)),
                          emissive=0.15)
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
                y = 24.0 * (1.0 - u) ** 1.6 + 0.8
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
            self.prop_depth("watchtower", translate((cx, 0.0, cz)), depth_mat)
        for e in engine.entities:
            if e.kind in ("chariot", "achariot") and e.age >= e.delay_t:
                yaw = math.atan2(-e.d[0], -e.d[2])
                self.prop_depth("war_chariot", compose(rot_y(yaw), translate(e.pos())), depth_mat)

    def draw_pickups(self, state, t: float) -> None:
        for pk in state.pickups:
            col = PICKUP_COL[pk.kind]
            grow = min(1.0, (state.elapsed - pk.spawned_at) / 0.6)
            y = 1.0 + 0.18 * math.sin(t * 2.0 + pk.x)
            spin = t * 1.2 + pk.x
            m = compose(scale(1.4 * grow), rot_axis("Z", 35.0) if pk.kind == "heal" else rl.matrix_identity(),
                        rot_y(spin), translate((pk.x, y, pk.z)))
            self.prop("pill" if pk.kind == "heal" else "soda_can", m, emissive=0.9,
                      emissive_col=tuple(c / 255 for c in col))

    def draw_transparent(self, engine, state, fighters, t: float) -> None:
        C.rlDisableDepthMask()
        for (x, z, r, kind, owner) in engine.marks:
            if kind == "scorch":
                self._floor_quad(x, z, r, 1, TEAM.get(owner, (1, 0.5, 0.2)), seed=x * 0.37 + z)
            else:
                self._floor_quad(x, z, r, 2, TEAM.get(owner, (1, 1, 1)), seed=x * 0.11 + z * 0.7)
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
            elif e.kind == "nuke" and not e.done:
                C.DrawSphere(e.p, 0.19, (255, 185, 70, 170))
                C.DrawSphere(e.p, 0.38, (255, 75, 20, 80))
            elif e.kind == "lasers":
                self._draw_lasers(e, col)
            elif e.kind == "bubble":
                p = (e.x, e.y, e.z)
                self._sphere_billboard(p, E.BUBBLE_R, 0, col, intensity=0.95)
            elif e.kind == "field":
                c = e.center(engine)
                pulse = 0.5 + 0.5 * math.sin(e.age * 8.0)
                R_ = E.FIELD_R * (1.0 if e.age < e.life - 0.6 else 1.2)
                self._sphere_billboard(add(c, (0, 0.2, 0)), R_, 1, col, intensity=0.55 + 0.25 * pulse)
                for k in range(3):
                    rr = E.FIELD_R * ((e.age * 0.6 + k / 3) % 1.0)
                    C.DrawCircle3D((c[0], 0.08, c[2]), E.FIELD_R - rr, (1, 0, 0), 90.0, _c([v * 255 for v in col], 160))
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
                C.DrawCircle3D((e.x, 0.1, e.z), rr, (1, 0, 0), 90.0, _c([v * 255 for v in col], 255 * (1 - e.age / 0.6)))
        for f in fighters:                                         # nuke laser sight, seen by both players (24)
            loaded = f.kit.kit == "cannon" and (f.nuke_ready or f.state == State.ULT_TARGET)
            if loaded and f.aim_point is not None and f.state != State.DEATH:
                from ..battle.data import NUKE_LOAD
                ax, az = max(-14.5, min(14.5, f.aim_point[0])), max(-14.5, min(14.5, f.aim_point[2]))
                ready = f.nuke_ready or f.state_time >= NUKE_LOAD
                self._floor_quad(ax, az, E.BOMB_R, 3, (1.0, 0.08, 0.05),
                                 fill=(0.3 + 0.15 * math.sin(t * 8.0)) if ready else 0.1, life=1.0 if ready else 0.4)
                part = next((p for p in f.rig.weapons if p.meta.get("muzzle")), None)
                if ready and part is not None and part.matrix is not None:
                    from ..combat.mathx import xform_point
                    m = xform_point(part.matrix, part.meta["muzzle"])
                    tgt = (ax, max(0.03, f.aim_point[1]), az)
                    C.DrawCylinderEx(m, tgt, 0.012, 0.012, 6, (255, 30, 20, 255))
                    C.DrawCylinderEx(m, tgt, 0.04, 0.04, 6, (255, 40, 30, 70))
                    C.DrawSphere(tgt, 0.12 + 0.03 * math.sin(t * 12.0), (255, 40, 30, 220))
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

    def _draw_spikes(self, e) -> None:
        fr = e.front()
        if fr is None:
            return
        axis, c = fr
        for i in range(-16, 17):
            for k, off in enumerate((-0.9, -0.3, 0.3, 0.9)):
                h = 1.6 * max(0.0, 1.0 - abs(off) / 1.3) * (0.7 + 0.3 * math.sin(i * 1.7 + k))
                if axis == "z":
                    base = (i * 0.95 + 0.3 * k, 0.0, c + off)
                else:
                    base = (c + off, 0.0, i * 0.95 + 0.3 * k)
                C.DrawCylinderEx(base, add(base, (0.0, h, 0.0)), 0.26, 0.0, 6, (150, 130, 110, 255))
                C.DrawCylinderEx(base, add(base, (0.0, h * 0.4, 0.0)), 0.3, 0.2, 6, (255, 150, 60, 60))
