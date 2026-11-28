"""
Skill entities (CLAUDE.md 19.5): everything a kit leaves in the arena.

Pure simulation: each entity advances itself and asks the engine (`eng`) to deal
damage, apply statuses or spawn follow-ups. Damage only lands on the
authoritative side (host / sandbox); the guest runs the same entities for the
visuals. The host spawns every entity and sends it to the guest as an
{"e": "ent", "k": kind, "a": args} event, so both machines simulate the same thing
(`make(kind, args)` rebuilds it).

Rendering lives in render/skill_fx.py.
"""

from __future__ import annotations

import math
import random

ARENA = 15.6

# Tunables (19.5)
METEOR_DELAY, METEOR_FALL, METEOR_R, METEOR_DMG = 1.4, 0.45, 2.4, 30.0
ZONE_DPS = 12.0
CHARIOT_DELAY, CHARIOT_SPEED, CHARIOT_HALF_W, CHARIOT_DMG = 1.6, 26.0, 1.2, 55.0
LASER_LIFE, LASER_W, LASER_H, LASER_DMG = 0.5, 0.7, 1.5, 40.0
BUBBLE_R, BUBBLE_SPEED, BUBBLE_LIFE, BUBBLE_DMG = 0.5, 9.0, 5.0, 20.0
FIELD_R, FIELD_LIFE, FIELD_PULL, FIELD_PUSH = 6.0, 3.5, 16.0, 14.0
FIELD_ULT_LIFE, FIELD_PUSH_FRAME, FIELD_BURST_SEC = 1.60, 29.0, 0.42
SPIKE_SWEEP, SPIKE_HALF_W, SPIKE_DMG, SPIKE_STUN = 1.4, 1.2, 30.0, 1.2
SPEAR_OUT, SPEAR_HOLD, SPEAR_R, SPEAR_DMG = 0.9, 0.4, 9.0, 16.0
BOMB_DELAY, BOMB_R, BOMB_DMG = 1.2, 6.5, 80.0
BOLT_SPEED = 42.0


def _seg_dist(p, a, b) -> float:
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    L2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2 or 1e-9
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1] + (p[2] - a[2]) * ab[2]) / L2))
    return math.dist(p, (a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t))


def _planar(a, b) -> float:
    return math.hypot(a[0] - b[0], a[2] - b[2])


class Ent:
    kind = "ent"

    def __init__(self, owner: int, args: list) -> None:
        self.owner = owner            # Side value of the caster
        self.args = list(args)
        self.age = 0.0
        self.alive = True

    def net(self) -> dict:
        return {"e": "ent", "k": self.kind, "o": self.owner, "a": [round(v, 3) if isinstance(v, float) else v
                                                                     for v in self.args]}

    def update(self, dt: float, eng) -> None:
        self.age += dt


class Zone(Ent):
    """Burning ground in the caster's team colour: damage per second while you stand in it."""
    kind = "zone"

    def __init__(self, owner, args):            # x, z, radius, dps, life
        super().__init__(owner, args)
        self.x, self.z, self.r, self.dps, self.life = args

    def update(self, dt, eng):
        super().update(dt, eng)
        if self.age >= self.life:
            self.alive = False


class Meteor(Ent):
    """General ult: a warning ring, then a meteor drops, knocks back, leaves a burning crater."""
    kind = "meteor"

    def __init__(self, owner, args):            # x, z, delay
        super().__init__(owner, args)
        self.x, self.z, self.delay = args
        self.done = False

    def update(self, dt, eng):
        super().update(dt, eng)
        if not self.done and self.age >= self.delay + METEOR_FALL:
            self.done = True
            by = eng.terrain.floor_y(self.x, self.z) if eng.terrain is not None else 0.0
            p = (self.x, by, self.z)
            eng.fx_impact(p, METEOR_R, "meteor")
            for f in eng.enemies_of(self.owner):
                if _planar(f.position, p) < METEOR_R + 0.3 and f.position[1] - by < 2.5:
                    away = eng.away(p, f.position)
                    eng.damage_side(self.owner, f, METEOR_DMG, knock=(away[0] * 7, 8.0, away[2] * 7))
            if eng.authoritative:
                eng.spawn(Zone(self.owner, [self.x, self.z, METEOR_R * 0.8, ZONE_DPS, 3.5]))
                eng.add_mark(self.x, self.z, METEOR_R * 0.9, "scorch", self.owner)
        if self.age > self.delay + METEOR_FALL + 0.2:
            self.alive = False


class ChariotRun(Ent):
    """Chariot ult: one lane through the enemy along one of 8 axes; a war chariot thunders down it."""
    kind = "chariot"
    delay_t = CHARIOT_DELAY

    def __init__(self, owner, args):            # cx, cz (point on the lane), angle, cast_id
        super().__init__(owner, args)
        cx, cz, ang, self.cast = args
        self.d = (math.cos(ang), 0.0, math.sin(ang))
        # lane from edge to edge through (cx, cz)
        t0 = self._edge(cx, cz, -1)
        self.start = (cx - self.d[0] * t0, 0.0, cz - self.d[2] * t0)
        self.length = t0 + self._edge(cx, cz, 1)
        self.c = (cx, 0.0, cz)
        self.prog = 0.0

    def _edge(self, cx, cz, sign) -> float:
        ts = []
        for v, d in ((cx, self.d[0] * sign), (cz, self.d[2] * sign)):
            if abs(d) > 1e-6:
                ts.append(((ARENA if d > 0 else -ARENA) - v) / d)
        return max(0.5, min(ts)) if ts else ARENA

    def pos(self):
        s = self.prog
        return (self.start[0] + self.d[0] * s, 0.0, self.start[2] + self.d[2] * s)

    def update(self, dt, eng):
        super().update(dt, eng)
        if self.age < CHARIOT_DELAY:
            return
        self.prog += CHARIOT_SPEED * dt
        p = self.pos()
        side = (-self.d[2], 0.0, self.d[0])
        for f in eng.enemies_of(self.owner):
            rel = (f.position[0] - p[0], 0.0, f.position[2] - p[2])
            along = rel[0] * self.d[0] + rel[2] * self.d[2]
            lat = rel[0] * side[0] + rel[2] * side[2]
            if abs(along) < 1.4 and abs(lat) < CHARIOT_HALF_W + 0.3 and eng.once(("chariot", self.cast), f):
                # Undodgeable inside the lane (no height test), one hit per cast.
                eng.damage_side(self.owner, f, CHARIOT_DMG, controls=False,
                                knock=(self.d[0] * 9, 7.5, self.d[2] * 9))
        if self.prog > self.length + 2.0:
            self.alive = False


class Lasers(Ent):
    """Chariot special: four beams along the arena axes from the planted Guan Dao."""
    kind = "lasers"

    def __init__(self, owner, args):            # x, y, z
        super().__init__(owner, args)
        self.x, self.y, self.z = args
        self.hit = False
        self.sounded = False

    def update(self, dt, eng):
        super().update(dt, eng)
        if not self.sounded:
            self.sounded = True
            eng.sfx_at("laser", (self.x, self.y, self.z), 1.0)       # (33) the beams fire
        if not self.hit:
            self.hit = True
            for f in eng.enemies_of(self.owner):
                dx, dz = f.position[0] - self.x, f.position[2] - self.z
                on_line = min(abs(dx), abs(dz)) < LASER_W
                if on_line and f.position[1] - self.y < LASER_H:      # jump over it to dodge
                    eng.damage_side(self.owner, f, LASER_DMG)
        if self.age > LASER_LIFE:
            self.alive = False


class Bubble(Ent):
    """Pawn special: a translucent ball that rolls and bounces around the arena, then pops."""
    kind = "bubble"

    def __init__(self, owner, args):            # x, z, dx, dz
        super().__init__(owner, args)
        self.x, self.z, dx, dz = args
        L = math.hypot(dx, dz) or 1.0
        self.vx, self.vz = dx / L * BUBBLE_SPEED, dz / L * BUBBLE_SPEED
        self.y = BUBBLE_R

    def update(self, dt, eng):
        super().update(dt, eng)
        nx, nz = self.x + self.vx * dt, self.z + self.vz * dt
        if abs(nx) > ARENA - BUBBLE_R:
            self.vx = -self.vx
            nx = self.x
        if abs(nz) > ARENA - BUBBLE_R:
            self.vz = -self.vz
            nz = self.z
        if eng.terrain is not None and eng.terrain.blocks((nx, 0.3, nz)):
            if eng.terrain.blocks((nx, 0.3, self.z)):
                self.vx = -self.vx
            else:
                self.vz = -self.vz
            nx, nz = self.x, self.z
        self.x, self.z = nx, nz
        self.y = BUBBLE_R + abs(math.sin(self.age * 5.0)) * 0.7 * max(0.2, 1.0 - self.age / BUBBLE_LIFE)
        p = (self.x, self.y, self.z)
        for f in eng.enemies_of(self.owner):
            if any(math.dist(c, p) < r + BUBBLE_R for c, r in f.rig.hurt_spheres()):
                eng.damage_side(self.owner, f, BUBBLE_DMG)
                self.pop(eng)
                return
        if self.age >= BUBBLE_LIFE:
            self.pop(eng)

    def pop(self, eng):
        self.alive = False
        eng.fx_impact((self.x, self.y, self.z), 1.0, "bubble", self.owner)
        if eng.authoritative:
            eng.add_mark(self.x, self.z, 1.1, "stain", self.owner)


class ForceField(Ent):
    """Soldier ult: pulls enemies in during the gale cleave wind-up, then blasts them outward."""
    kind = "field"

    def __init__(self, owner, args):            # life
        super().__init__(owner, args)
        self.life = args[0]
        self.pushed = False
        self.push_age = 0.0
        self._max_frame = 0.0

    def center(self, eng):
        f = eng.fighter_of(self.owner)
        return f.position if f is not None else (0.0, 0.0, 0.0)

    def pull_progress(self, eng) -> float:
        if self.pushed:
            return 1.0
        caster = eng.fighter_of(self.owner)
        if caster is not None and caster.state.name == "ULT_CAST":
            return min(0.99, max(0.0, caster.frame / FIELD_PUSH_FRAME))
        push_at = max(0.01, (self.life - 0.6) if self.life > 1.8 else 0.50)
        return min(0.99, max(0.0, self.age / push_at))

    def burst_progress(self) -> float:
        if not self.pushed:
            return 0.0
        return min(1.0, max(0.0, (self.age - self.push_age) / FIELD_BURST_SEC))

    def update(self, dt, eng):
        super().update(dt, eng)
        c = self.center(eng)
        caster = eng.fighter_of(self.owner)
        if not self.pushed and caster is not None and caster.state.name in ("DEATH", "STUN"):
            self.alive = False
            return
        if caster is not None and caster.state.name == "ULT_CAST":
            self._max_frame = max(self._max_frame, caster.frame)
            should_push = caster.frame >= FIELD_PUSH_FRAME
        elif self.life <= 1.8 and caster is not None:
            if not self.pushed and self._max_frame < FIELD_PUSH_FRAME - 1.5:
                self.alive = False
                return
            should_push = not self.pushed
        else:
            push_at = max(0.0, self.life - 0.6)
            should_push = self.age >= push_at

        for f in eng.enemies_of(self.owner):
            d = _planar(f.position, c)
            if f.state.name == "DEATH":
                continue
            if not self.pushed and not should_push:
                if d > FIELD_R or abs(f.position[1] - c[1]) > 4.0 or f.invulnerable or f.state.name == "CLIMB":
                    continue
                if d > 1.35 and eng.authoritative:
                    to = ((c[0] - f.position[0]) / max(d, 1e-3), 0.0, (c[2] - f.position[2]) / max(d, 1e-3))
                    resist = 0.15 if f.dashing else 1.0
                    falloff = 0.45 + 0.55 * max(0.0, 1.0 - d / FIELD_R)
                    k = FIELD_PULL * dt * resist * falloff
                    vx, vy, vz = f.velocity
                    f.velocity = (vx + to[0] * k, vy, vz + to[2] * k)
                    if not f.dashing and f.state.name == "RUN":
                        step = min(d - 1.35, 1.4 * dt * falloff)
                        nx = max(-ARENA + 0.3, min(ARENA - 0.3, f.position[0] + to[0] * step))
                        nz = max(-ARENA + 0.3, min(ARENA - 0.3, f.position[2] + to[2] * step))
                        cand = (nx, f.position[1], nz)
                        if eng.terrain is None or not eng.terrain.blocks(cand):
                            f.position = cand
            elif should_push and not self.pushed:
                if d > FIELD_R + 0.6 or abs(f.position[1] - c[1]) > 4.0:
                    continue
                if d > 1e-3:
                    away = ((f.position[0] - c[0]) / d, 0.0, (f.position[2] - c[2]) / d)
                elif caster is not None:
                    away = caster.rig.forward()
                else:
                    away = (1.0, 0.0, 0.0)
                eng.knock_side(self.owner, f, (away[0] * FIELD_PUSH, 5.0, away[2] * FIELD_PUSH))

        if should_push and not self.pushed:
            self.pushed = True
            self.push_age = self.age
            eng.fx_impact(c, FIELD_R, "field_push", self.owner)
        if self.pushed and self.age >= self.push_age + FIELD_BURST_SEC:
            self.alive = False
        elif self.age >= self.life:
            self.alive = False


class SpikeWave(Ent):
    """Advisor ult: a band of ground spikes sweeps top to bottom, then left to right."""
    kind = "spikes"

    def __init__(self, owner, args):
        super().__init__(owner, args)

    def front(self):
        """(axis, coordinate) of the moving band, or None when finished."""
        t = self.age
        if t < SPIKE_SWEEP:
            return "z", -ARENA + 2 * ARENA * t / SPIKE_SWEEP
        t -= SPIKE_SWEEP + 0.25
        if 0.0 <= t < SPIKE_SWEEP:
            return "x", -ARENA + 2 * ARENA * t / SPIKE_SWEEP
        return None

    def update(self, dt, eng):
        super().update(dt, eng)
        fr = self.front()
        if fr is None:
            if self.age > 2 * SPIKE_SWEEP + 0.8:
                self.alive = False
            return
        axis, c = fr
        for f in eng.enemies_of(self.owner):
            v = f.position[2] if axis == "z" else f.position[0]
            if abs(v - c) < SPIKE_HALF_W and f.position[1] - f.ground < 1.0 and eng.once(("spike", id(self), axis), f):
                eng.damage_side(self.owner, f, SPIKE_DMG, stun=SPIKE_STUN, knock=(0.0, 6.0, 0.0))


class Spears(Ent):
    """Horse ult: eight spinning spears fly out like a windmill and come back like boomerangs."""
    kind = "spears"

    def __init__(self, owner, args):            # yaw0
        super().__init__(owner, args)
        self.yaw0 = args[0]
        self.total = SPEAR_OUT * 2 + SPEAR_HOLD

    def radius(self) -> float:
        t = self.age
        if t < SPEAR_OUT:                                       # fast -> slow
            u = t / SPEAR_OUT
            return SPEAR_R * (1 - (1 - u) ** 3)
        if t < SPEAR_OUT + SPEAR_HOLD:
            return SPEAR_R
        u = min(1.0, (t - SPEAR_OUT - SPEAR_HOLD) / SPEAR_OUT)  # slow -> fast
        return SPEAR_R * (1 - u ** 3)

    def heads(self, eng):
        c = eng.fighter_of(self.owner).position if eng.fighter_of(self.owner) else (0, 0, 0)
        r = self.radius()
        rot = self.yaw0 + self.age * 2.2
        return [(c[0] + math.cos(rot + k * math.pi / 4) * r, c[1] + 1.1, c[2] + math.sin(rot + k * math.pi / 4) * r,
                 rot + k * math.pi / 4) for k in range(8)]

    def update(self, dt, eng):
        super().update(dt, eng)
        back = self.age > SPEAR_OUT + SPEAR_HOLD
        for hx, hy, hz, a in self.heads(eng):
            # The whole spinning spear (about 2.4 m long) hits, not just its point.
            tail = (hx - math.cos(a) * 2.4, hy, hz - math.sin(a) * 2.4)
            for f in eng.enemies_of(self.owner):
                if any(_seg_dist(c, tail, (hx, hy, hz)) < r + 0.45 for c, r in f.rig.hurt_spheres()) \
                        and eng.once(("spear", id(self), back), f):
                    eng.damage_side(self.owner, f, SPEAR_DMG, stun=0.8, knock=(0.0, 9.0, 0.0))
        if self.age >= self.total:
            self.alive = False


class Bomb(Ent):
    """Cannon ult: the chosen circle stays marked while the bomb falls; huge blast, burn, push out."""
    kind = "bomb"

    def __init__(self, owner, args):            # x, z
        super().__init__(owner, args)
        self.x, self.z = args
        self.done = False
        self.whistled = False

    def update(self, dt, eng):
        super().update(dt, eng)
        if not self.whistled:                  # falling-bomb whistle, 1.2 s = BOMB_DELAY
            self.whistled = True
            eng.sfx_at("nuke_drop", (self.x, 0.0, self.z), 1.0)
        if not self.done and self.age >= BOMB_DELAY:
            self.done = True
            by = eng.terrain.floor_y(self.x, self.z) if eng.terrain is not None else 0.0
            p = (self.x, by, self.z)
            eng.fx_impact(p, BOMB_R, "nuke", self.owner)
            for f in eng.all_fighters():
                if f is eng.fighter_of(self.owner):
                    continue
                d = _planar(f.position, p)
                if d < BOMB_R:
                    away = eng.away(p, f.position)
                    eng.damage_side(self.owner, f, BOMB_DMG, burn=(12.0, 4.0),
                                    knock=(away[0] * 16.0, 0.0, away[2] * 16.0))
            if eng.authoritative:
                eng.spawn(Zone(self.owner, [self.x, self.z, BOMB_R * 0.7, 10.0, 4.0]))
                eng.add_mark(self.x, self.z, BOMB_R, "scorch", self.owner)
        if self.age > BOMB_DELAY + 0.3:
            self.alive = False


class Bolt(Ent):
    """Elephant crossbow bolt. Charged damage; ult bolts pierce, burn and set the floor alight."""
    kind = "bolt"

    def __init__(self, owner, args):            # x, y, z, dx, dy, dz, dmg, ult(0/1)
        super().__init__(owner, args)
        x, y, z, dx, dy, dz, self.dmg, ult = args
        L = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        self.p = (x, y, z)
        self.v = (dx / L * BOLT_SPEED, dy / L * BOLT_SPEED, dz / L * BOLT_SPEED)
        self.ult = bool(ult)
        self.trail = [self.p]
        self.hit: set = set()

    def update(self, dt, eng):
        super().update(dt, eng)
        p = self.p
        self.p = (p[0] + self.v[0] * dt, p[1] + self.v[1] * dt - 1.5 * dt * dt, p[2] + self.v[2] * dt)
        self.trail = ([self.p] + self.trail)[:8]
        for f in eng.enemies_of(self.owner):
            if id(f) in self.hit:
                continue
            if any(math.dist(c, self.p) < r + 0.35 for c, r in f.rig.hurt_spheres()):   # bigger arrow hitbox (20.3)
                self.hit.add(id(f))
                eng.damage_side(self.owner, f, self.dmg, point=self.p)
                eng.fx_impact(self.p, 0.3, "bolt_hit", self.owner)
                self.alive = False
                return
        blocked = eng.terrain is not None and eng.terrain.blocks(self.p)
        floor_y = eng.terrain.surface_y(self.p[0], self.p[2]) if eng.terrain is not None else 0.0
        if self.p[1] <= floor_y + 0.02 or blocked or self.age > 1.4 or max(abs(self.p[0]), abs(self.p[2])) > ARENA + 2:
            if self.p[1] <= floor_y + 0.02 or blocked:
                eng.fx_impact(self.p, 0.3, "bolt_hit", self.owner)
            self.alive = False


class PushField(Ent):
    """Elephant special: a wide push (no damage); a watchtower rises underneath the Elephant."""
    kind = "push"

    def __init__(self, owner, args):            # x, z
        super().__init__(owner, args)
        self.x, self.z = args
        self.done = False

    def update(self, dt, eng):
        super().update(dt, eng)
        if not self.done:
            self.done = True
            p = (self.x, 0.0, self.z)
            for f in eng.enemies_of(self.owner):
                if _planar(f.position, p) < 5.5:
                    a = eng.away(p, f.position)
                    eng.knock_side(self.owner, f, (a[0] * 13.0, 5.0, a[2] * 13.0))
            if eng.terrain is not None:
                eng.terrain.add_tower(self.x, self.z)
                me = eng.fighter_of(self.owner)
                if me is not None:
                    me.position = (self.x, eng.terrain.ground_y(self.x, self.z, 99.0), self.z)
                    me.velocity = (0.0, 0.0, 0.0)
        if self.age > 0.6:
            self.alive = False


class Kunai(Ent):
    """Advisor ult blade (23): flies straight at the crosshair, one hit."""
    kind = "kunai"

    def __init__(self, owner, args):            # x, y, z, dx, dy, dz
        super().__init__(owner, args)
        x, y, z, dx, dy, dz = args
        from ..battle.data import KUNAI_SPEED
        L = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        self.d = (dx / L, dy / L, dz / L)
        self.p = (x, y, z)
        self.v = tuple(c * KUNAI_SPEED for c in self.d)
        self.trail = [self.p]

    def update(self, dt, eng):
        super().update(dt, eng)
        from ..battle.data import KUNAI_DMG
        p = self.p
        self.p = (p[0] + self.v[0] * dt, p[1] + self.v[1] * dt, p[2] + self.v[2] * dt)
        self.trail = ([self.p] + self.trail)[:10]
        for f in eng.enemies_of(self.owner):
            if any(_seg_dist(c, p, self.p) < r + 0.3 for c, r in f.rig.hurt_spheres()):
                eng.damage_side(self.owner, f, KUNAI_DMG, point=self.p, shake=0.05)
                eng.fx_impact(self.p, 0.3, "bolt_hit", self.owner)
                self.alive = False
                return
        blocked = eng.terrain is not None and eng.terrain.blocks(self.p)
        floor_y = eng.terrain.surface_y(self.p[0], self.p[2]) if eng.terrain is not None else 0.0
        if self.p[1] <= floor_y + 0.02 or blocked or self.age > 1.2 or max(abs(self.p[0]), abs(self.p[2])) > ARENA + 2:
            eng.fx_impact(self.p, 0.3, "bolt_hit", self.owner)
            self.alive = False


class MiniMeteor(Ent):
    """General ult (23): a small, fast meteor dropped at the crosshair."""
    kind = "mmeteor"
    FALL, R, DMG = 0.32, 1.3, 12.0

    def __init__(self, owner, args):            # x, z
        super().__init__(owner, args)
        self.x, self.z = args
        self.done = False

    def update(self, dt, eng):
        super().update(dt, eng)
        if not self.done and self.age >= self.FALL:
            self.done = True
            by = eng.terrain.floor_y(self.x, self.z) if eng.terrain is not None else 0.0
            p = (self.x, by, self.z)
            eng.vfx.explosion(p, size=0.6)
            eng.sfx_at("explosion", p, 0.45, pitch=1.2)               # (33) mini meteor
            eng.vfx.shockwaves.append([(p[0], by + 0.02, p[2]), 0.0, 0.35, (255, 140, 40)])
            eng.shake.kick(0.03)
            eng.water_impacts.append((self.x, by, self.z, self.R, 1.1))
            for f in eng.enemies_of(self.owner):
                if _planar(f.position, p) < self.R + 0.3 and f.position[1] - by < 2.5:
                    away = eng.away(p, f.position)
                    eng.damage_side(self.owner, f, self.DMG, knock=(away[0] * 4, 3.5, away[2] * 4), shake=0.03)
            if eng.authoritative:
                eng.add_mark(self.x, self.z, self.R * 0.7, "scorch", self.owner)
        if self.age > self.FALL + 0.1:
            self.alive = False


class AimedChariot(Ent):
    """Chariot ult (23): one war chariot launched from the Chariot toward the crosshair."""
    kind = "achariot"
    delay_t = 0.0

    def __init__(self, owner, args):            # sx, sz, angle, cast_id
        super().__init__(owner, args)
        sx, sz, ang, self.cast = args
        self.d = (math.cos(ang), 0.0, math.sin(ang))
        self.start = (sx, 0.0, sz)
        ts = []
        for v, d in ((sx, self.d[0]), (sz, self.d[2])):
            if abs(d) > 1e-6:
                ts.append(((ARENA if d > 0 else -ARENA) - v) / d)
        self.length = max(1.0, min(ts)) if ts else ARENA
        self.prog = 0.0

    def pos(self):
        return (self.start[0] + self.d[0] * self.prog, 0.0, self.start[2] + self.d[2] * self.prog)

    def update(self, dt, eng):
        super().update(dt, eng)
        self.prog += CHARIOT_SPEED * dt
        p = self.pos()
        front = (p[0] + self.d[0] * 1.4, 0.8, p[2] + self.d[2] * 1.4)
        if (eng.terrain is not None and eng.terrain.blocks(front)) or self.prog > self.length:
            eng.fx_impact((front[0], 0.8, front[2]), 1.5, "chariot_break", self.owner)   # shatters (24)
            self.alive = False
            return
        side = (-self.d[2], 0.0, self.d[0])
        for f in eng.enemies_of(self.owner):
            rel = (f.position[0] - p[0], 0.0, f.position[2] - p[2])
            along = rel[0] * self.d[0] + rel[2] * self.d[2]
            lat = rel[0] * side[0] + rel[2] * side[2]
            if abs(along) < 1.4 and abs(lat) < CHARIOT_HALF_W + 0.3 and eng.once(("achariot", self.cast), f):
                eng.damage_side(self.owner, f, CHARIOT_DMG, controls=False,
                                knock=(self.d[0] * 9, 7.5, self.d[2] * 9))
        if self.prog > self.length + 1.0:
            self.alive = False


class Net(Ent):
    """Elephant special (24): a thrown snare cage; unfolds in flight and clamps shut around whoever it catches."""
    kind = "net"

    def __init__(self, owner, args):            # x, y, z, dx, dy, dz
        super().__init__(owner, args)
        x, y, z, dx, dy, dz = args
        from ..battle.data import NET_SPEED, NET_STUN
        L = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        self.start = (x, y, z)
        self.p = (x, y, z)
        self.v = (dx / L * NET_SPEED, dy / L * NET_SPEED + 2.5, dz / L * NET_SPEED)
        self.trail = [self.p]
        self.launched = False
        self.caught = None                     # fighter it cages
        self.landed = False
        self.landed_age = 0.0
        self.catch_age = 0.0
        self.hold = 0.0
        self.max_hold = NET_STUN

    def radius(self) -> float:
        from ..battle.data import NET_R
        return NET_R * min(1.0, 0.25 + self.age * 3.0)

    def update(self, dt, eng):
        super().update(dt, eng)
        from ..battle.data import NET_SLOW, NET_STUN
        if not self.launched:
            self.launched = True
            eng.fx_impact(self.p, 0.8, "net_launch", self.owner)
        if self.caught is not None:
            self.catch_age += dt
            self.hold -= dt
            f = self.caught
            self.p = (f.position[0], f.position[1] + 0.9, f.position[2])
            if self.hold <= 0.0 or f.state.name == "DEATH":
                eng.fx_impact(self.p, 1.0, "net_break", self.owner)
                self.alive = False
            return
        if not self.landed:
            p = self.p
            self.v = (self.v[0], self.v[1] - 9.0 * dt, self.v[2])
            self.p = (p[0] + self.v[0] * dt, p[1] + self.v[1] * dt, p[2] + self.v[2] * dt)
            self.trail = ([self.p] + self.trail)[:12]
            floor_y = eng.terrain.surface_y(self.p[0], self.p[2]) if eng.terrain is not None else 0.0
            if self.p[1] <= floor_y + 0.05 or (eng.terrain is not None and eng.terrain.blocks(self.p)):
                self.landed = True
                self.p = (self.p[0], floor_y + 0.05, self.p[2])
                eng.water_impacts.append((self.p[0], self.p[1], self.p[2], 0.8, 0.7))
        else:
            self.landed_age += dt
        reach = self.radius() + (0.6 if self.landed else 0.4)
        for f in eng.enemies_of(self.owner):
            c = (f.position[0], f.position[1] + 0.9, f.position[2])
            if math.dist(c, self.p) < reach + 0.5 and f.state.name != "DEATH":
                self.caught = f
                self.catch_age = 0.0
                self.hold = NET_STUN
                self.max_hold = NET_STUN
                if eng.scoring:
                    f.apply_stun(NET_STUN)
                    f.slow_t = max(f.slow_t, NET_STUN + NET_SLOW)
                eng.fx_impact(c, 1.2, "net", self.owner)
                return
        if self.landed and self.age > 0.6 or self.age > 2.0:
            self.alive = False


class Blast(Ent):
    """Chariot missile explosion (24); the caster is immune."""
    kind = "blast"

    def __init__(self, owner, args):            # x, y, z
        super().__init__(owner, args)
        self.p = tuple(args)
        self.done = False

    def update(self, dt, eng):
        super().update(dt, eng)
        from ..battle.data import MISSILE_DMG, MISSILE_R
        if not self.done:
            self.done = True
            eng.fx_impact(self.p, MISSILE_R, "missile", self.owner)
            for f in eng.enemies_of(self.owner):
                c = (f.position[0], f.position[1] + 0.9, f.position[2])
                if math.dist(c, self.p) < MISSILE_R + 0.4:
                    away = eng.away(self.p, f.position)
                    eng.damage_side(self.owner, f, MISSILE_DMG, knock=(away[0] * 12.0, 7.0, away[2] * 12.0),
                                    burn=(8.0, 2.5))
            if eng.authoritative:
                eng.add_mark(self.p[0], self.p[2], MISSILE_R * 0.8, "scorch", self.owner)
        if self.age > 0.2:
            self.alive = False


KINDS = {c.kind: c for c in (Zone, Meteor, ChariotRun, Lasers, Bubble, ForceField, SpikeWave, Spears, Bomb, Bolt,
                             PushField, Kunai, MiniMeteor, AimedChariot, Net, Blast)}


def make(kind: str, owner: int, args: list) -> Ent | None:
    cls = KINDS.get(kind)
    if cls is None:
        return None
    try:
        return cls(owner, args)
    except (TypeError, ValueError):
        return None


def meteor_shower(target, rng: random.Random, n: int = 16) -> list[tuple]:
    """Positions + delays for the General's ult: scattered over the map, a few near the target."""
    out = []
    for i in range(n):
        if i < 4:
            x = target[0] + rng.uniform(-2.5, 2.5)
            z = target[2] + rng.uniform(-2.5, 2.5)
        else:
            x, z = rng.uniform(-13.5, 13.5), rng.uniform(-13.5, 13.5)
        out.append((max(-14.5, min(14.5, x)), max(-14.5, min(14.5, z)), METEOR_DELAY + i * 0.12))
    return out
