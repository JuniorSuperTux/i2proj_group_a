"""
Weapon VFX & persistent element effects (Combat Physics Spec §4, §6; CLAUDE.md §7).

    WeaponTrail      ribbon quad strip from sampled tip/base vertices (weapon_trail.fs)
    clash            camera-facing spark flash (clash_spark.fs) + spark streaks + flash light
    BurnDecal        Queen ground burns, R = 1.2 m, 3.0 s, 10 DPS (burn_decal.fs)
    DragonArc        General crescent expanding forward at 18 m/s (dragon_arc.fs)
    muzzle           Cannon point light I = 25, (1.0, 0.6, 0.2), 0.08 s + smoke burst
    gale ripples     Horse screen-space refraction (gale_refraction.fs, needs scene RT)
    shockwave        Elephant expanding ground ring + stone splinters
    ghosts / bolts   Advisor shadow-blur after-images + cyan crossbow tracers
    focus cone       Soldier piercing focus beam on the target's weak point
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field

import pyray as pr
import raylib as rl
from raylib import ffi

from src.characters.character import ShaderBox
from src.combat.mathx import add, cross, length, lerp3, mul, norm, rand_unit, sub

TRAIL_SEGMENTS = 18
BURN_RADIUS = 1.2
BURN_LIFE = 3.0
BURN_DPS = 10.0
ARC_SPEED = 18.0


def _c(rgb, a=255):
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]), int(max(0, min(255, a))))


@dataclass
class Particle:
    pos: tuple
    vel: tuple
    life: float
    max_life: float
    size: float
    color: tuple
    kind: str = "smoke"          # smoke | ember | spark | chunk
    grow: float = 0.0
    gravity: float = 0.0


@dataclass
class BurnDecal:
    pos: tuple
    life: float = BURN_LIFE
    owner: int = 0


@dataclass
class Projectile:
    pos: tuple
    vel: tuple
    owner: int
    damage: float
    color: tuple
    kind: str                     # "bolt" | "shell"
    life: float = 1.6
    trail: deque = field(default_factory=lambda: deque(maxlen=10))
    gravity: float = 0.0
    radius: float = 0.18


@dataclass
class Flash:
    pos: tuple
    color: tuple
    intensity: float
    life: float
    max_life: float


class WeaponTrail:
    def __init__(self) -> None:
        self.samples: deque = deque(maxlen=TRAIL_SEGMENTS)

    def sample(self, tip, base, active: bool) -> None:
        if active:
            self.samples.appendleft((tip, base))
        elif self.samples:
            self.samples.pop()
            if self.samples:
                self.samples.pop()


class VFXSystem:
    def __init__(self) -> None:
        self.trail_sh = ShaderBox("base.vs", "weapon_trail.fs")
        self.spark_sh = ShaderBox("base.vs", "clash_spark.fs")
        self.burn_sh = ShaderBox("base.vs", "burn_decal.fs")
        self.gale_sh = ShaderBox("base.vs", "gale_refraction.fs")
        self.arc_sh = ShaderBox("base.vs", "dragon_arc.fs")
        self.soft_sh = ShaderBox("base.vs", "soft_particle.fs")
        img = rl.GenImagePerlinNoise(128, 128, 0, 0, 6.0)
        self.noise_tex = rl.LoadTextureFromImage(img)
        rl.SetTextureWrap(self.noise_tex, rl.TEXTURE_WRAP_REPEAT)
        rl.SetTextureFilter(self.noise_tex, rl.TEXTURE_FILTER_BILINEAR)
        self.normal_tex = self._normal_from_height(img)
        rl.UnloadImage(img)

        self.trails: dict[tuple, WeaponTrail] = {}
        self.particles: list[Particle] = []
        self.sparks: list[list] = []            # [pos, age]
        self.burns: list[BurnDecal] = []
        self.arcs: list[list] = []              # [origin, forward, age, life]
        self.shockwaves: list[list] = []        # [pos, age]
        self.projectiles: list[Projectile] = []
        self.cones: list[list] = []             # [start, end, age]
        self.ghosts: list[list] = []            # [rig, pos, yaw, age]
        self.gales: list[list] = []             # [world_pos, age]
        self.flashes: list[Flash] = []
        self.time = 0.0

    @staticmethod
    def _normal_from_height(img):
        """Flow normal map for the gale shader, computed once from the noise image."""
        w, h = img.width, img.height
        cols = rl.LoadImageColors(img)
        hgt = [[cols[y * w + x].r / 255.0 for x in range(w)] for y in range(h)]
        rl.UnloadImageColors(cols)
        out = rl.GenImageColor(w, h, (128, 128, 255, 255))
        for y in range(h):
            for x in range(w):
                dx = hgt[y][(x + 1) % w] - hgt[y][(x - 1) % w]
                dy = hgt[(y + 1) % h][x] - hgt[(y - 1) % h][x]
                n = norm((-dx * 4.0, -dy * 4.0, 1.0))
                rl.ImageDrawPixel(ffi.addressof(out), x, y,
                                  (int((n[0] * 0.5 + 0.5) * 255), int((n[1] * 0.5 + 0.5) * 255),
                                   int((n[2] * 0.5 + 0.5) * 255), 255))
        tex = rl.LoadTextureFromImage(out)
        rl.UnloadImage(out)
        rl.SetTextureWrap(tex, rl.TEXTURE_WRAP_REPEAT)
        rl.SetTextureFilter(tex, rl.TEXTURE_FILTER_BILINEAR)
        return tex

    def unload(self) -> None:
        for s in (self.trail_sh, self.spark_sh, self.burn_sh, self.gale_sh, self.arc_sh, self.soft_sh):
            s.unload()
        rl.UnloadTexture(self.noise_tex)
        rl.UnloadTexture(self.normal_tex)

    def clear(self) -> None:
        for lst in (self.particles, self.sparks, self.burns, self.arcs, self.shockwaves, self.projectiles,
                    self.cones, self.ghosts, self.gales, self.flashes):
            lst.clear()
        self.trails.clear()

    # ── Spawners ────────────────────────────────────────────────────────────
    def trail(self, key, tip, base, active: bool) -> None:
        self.trails.setdefault(key, WeaponTrail()).sample(tip, base, active)

    def flash(self, pos, color, intensity: float, duration: float) -> None:
        self.flashes.append(Flash(pos, color, intensity, duration, duration))

    def clash(self, pos) -> None:
        self.sparks.append([pos, 0.0])
        self.flash(pos, (1.0, 0.85, 0.5), 25.0, 0.12)
        for _ in range(28):
            d = rand_unit()
            self.particles.append(Particle(pos, mul(d, random.uniform(3.0, 9.0)), 0.35, 0.35, 0.03,
                                           (255, 220, 140), "spark", gravity=6.0))

    def muzzle(self, pos, forward) -> None:
        self.flash(pos, (1.0, 0.6, 0.2), 25.0, 0.08)            # I = 25, RGB (1, .6, .2), 0.08 s
        for _ in range(16):
            v = add(mul(forward, random.uniform(0.5, 2.5)), mul(rand_unit(), 0.6))
            g = random.randint(60, 110)
            self.particles.append(Particle(pos, add(v, (0, 0.4, 0)), 1.4, 1.4, random.uniform(0.15, 0.3),
                                           (g, g, g + 8), "smoke", grow=0.9))
        for _ in range(10):
            self.particles.append(Particle(pos, add(mul(forward, 6.0), mul(rand_unit(), 2.5)), 0.25, 0.25, 0.05,
                                           (255, 170, 60), "ember"))

    def explosion(self, pos) -> None:
        self.flash(pos, (1.0, 0.55, 0.15), 30.0, 0.15)
        for _ in range(22):
            v = mul(rand_unit(), random.uniform(1.0, 4.0))
            g = random.randint(50, 90)
            self.particles.append(Particle(pos, add(v, (0, 1.0, 0)), 1.2, 1.2, 0.3, (g, g, g), "smoke", grow=1.2))
        for _ in range(18):
            self.particles.append(Particle(pos, mul(rand_unit(), random.uniform(3, 8)), 0.4, 0.4, 0.06,
                                           (255, 150, 40), "ember", gravity=4.0))

    def dragon_arc(self, origin, forward) -> None:
        f = norm((forward[0], 0.0, forward[2]))
        self.arcs.append([origin, f, 0.0, 0.45])

    def shockwave(self, pos) -> None:
        self.shockwaves.append([(pos[0], 0.02, pos[2]), 0.0])
        for _ in range(26):
            d = norm((random.uniform(-1, 1), 0.0, random.uniform(-1, 1)))
            v = add(mul(d, random.uniform(2.0, 5.0)), (0, random.uniform(2.5, 6.0), 0))
            g = random.randint(40, 70)
            self.particles.append(Particle((pos[0], 0.05, pos[2]), v, 1.1, 1.1, random.uniform(0.04, 0.1),
                                           (g + 20, g + 10, g), "chunk", gravity=9.81))
        for _ in range(14):
            d = norm((random.uniform(-1, 1), 0.0, random.uniform(-1, 1)))
            self.particles.append(Particle((pos[0], 0.1, pos[2]), add(mul(d, 2.5), (0, 0.6, 0)), 1.3, 1.3, 0.35,
                                           (110, 95, 80), "smoke", grow=1.0))

    def burn(self, pos, owner: int) -> None:
        if any(length(sub(b.pos, pos)) < 0.7 for b in self.burns):
            return
        self.burns.append(BurnDecal((pos[0], 0.015, pos[2]), BURN_LIFE, owner))

    def projectile(self, pos, direction, owner: int, damage: float, kind: str) -> None:
        if kind == "bolt":
            self.projectiles.append(Projectile(pos, mul(norm(direction), 32.0), owner, damage, (0, 229, 255), "bolt",
                                               life=0.9, radius=0.15))
        else:
            self.projectiles.append(Projectile(pos, mul(norm(direction), 20.0), owner, damage, (255, 150, 40), "shell",
                                               life=1.4, gravity=3.0, radius=0.25))

    def focus_cone(self, start, end) -> None:
        self.cones.append([start, end, 0.0])

    def ghost(self, rig, pos, yaw) -> None:
        self.ghosts.append([rig, pos, yaw, 0.0])

    def gale(self, world_pos) -> None:
        self.gales.append([world_pos, 0.0])

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        self.time += dt
        for p in self.particles:
            p.life -= dt
            p.vel = (p.vel[0], p.vel[1] - p.gravity * dt, p.vel[2])
            if p.kind == "smoke":
                p.vel = mul(p.vel, math.exp(-dt * 2.0))
                p.vel = (p.vel[0], p.vel[1] + 0.6 * dt, p.vel[2])
            p.pos = add(p.pos, mul(p.vel, dt))
            if p.kind == "chunk" and p.pos[1] < 0.03:
                p.pos = (p.pos[0], 0.03, p.pos[2])
                p.vel = (p.vel[0] * 0.5, -p.vel[1] * 0.3, p.vel[2] * 0.5)
            p.size += p.grow * dt
        self.particles = [p for p in self.particles if p.life > 0]
        for lst, limit in ((self.sparks, 0.15), (self.shockwaves, 0.6), (self.cones, 0.6),
                           (self.ghosts, 0.3), (self.gales, 0.4)):
            for e in lst:
                e[-1] += dt
            lst[:] = [e for e in lst if e[-1] < limit]
        for a in self.arcs:
            a[2] += dt
        self.arcs = [a for a in self.arcs if a[2] < a[3]]
        for b in self.burns:
            b.life -= dt
            if random.random() < dt * 14:
                off = (random.uniform(-0.8, 0.8), 0.0, random.uniform(-0.8, 0.8))
                self.particles.append(Particle(add(b.pos, off), (0, random.uniform(0.6, 1.6), 0), 0.6, 0.6, 0.07,
                                               (255, random.randint(90, 180), 20), "ember"))
        self.burns = [b for b in self.burns if b.life > 0]
        for f in self.flashes:
            f.life -= dt
        self.flashes = [f for f in self.flashes if f.life > 0]
        for pr_ in self.projectiles:
            pr_.trail.appendleft(pr_.pos)
            pr_.vel = (pr_.vel[0], pr_.vel[1] - pr_.gravity * dt, pr_.vel[2])
            pr_.pos = add(pr_.pos, mul(pr_.vel, dt))
            pr_.life -= dt
            if pr_.kind == "shell" and random.random() < 0.6:
                self.particles.append(Particle(pr_.pos, (0, 0.3, 0), 0.5, 0.5, 0.08, (90, 90, 95), "smoke", grow=0.4))
        for pr_ in [p for p in self.projectiles if p.pos[1] <= 0.02 and p.kind == "shell"]:
            self.explosion(pr_.pos)
        self.projectiles = [p for p in self.projectiles if p.life > 0 and p.pos[1] > 0.02]

    def active_light(self):
        """Strongest current flash → (pos, color, intensity) for the scene shaders."""
        if not self.flashes:
            return None
        f = max(self.flashes, key=lambda f: f.intensity * f.life / f.max_life)
        return f.pos, f.color, f.intensity * (f.life / f.max_life)

    # ── Draw (inside BeginMode3D) ───────────────────────────────────────────
    def draw_world(self, camera) -> None:
        cam_pos = (camera.position.x, camera.position.y, camera.position.z)
        fwd = norm(sub((camera.target.x, camera.target.y, camera.target.z), cam_pos))
        right = norm(cross(fwd, (0.0, 1.0, 0.0)))
        up = cross(right, fwd)
        rl.rlDisableBackfaceCulling()
        rl.rlDisableDepthMask()

        self._draw_burns()
        self._draw_shockwaves()
        self._draw_cones()
        rl.BeginBlendMode(rl.BLEND_ADDITIVE)
        self._draw_trails()
        self._draw_arcs()
        self._draw_projectiles()
        self._draw_particles(right, up, additive=True)
        self._draw_sparks(right, up)
        rl.EndBlendMode()
        self._draw_particles(right, up, additive=False)
        rl.rlEnableDepthMask()
        rl.rlEnableBackfaceCulling()

    def _quad(self, a, b, c, d, uv=((0, 0), (1, 0), (1, 1), (0, 1)), color=(255, 255, 255, 255)) -> None:
        rl.rlColor4ub(*color)
        for p, t in zip((a, b, c, d), uv):
            rl.rlTexCoord2f(*t)
            rl.rlVertex3f(*p)

    def _draw_trails(self) -> None:
        for key, tr in self.trails.items():
            s = list(tr.samples)
            if len(s) < 2:
                continue
            color = key[2] if len(key) > 2 else (1.0, 0.8, 0.5)
            self.trail_sh.v3("u_trailColor", color)
            self.trail_sh.f("u_intensity", 1.0)
            rl.BeginShaderMode(self.trail_sh.shader)
            rl.rlBegin(rl.RL_QUADS)
            n = len(s) - 1
            for i in range(n):
                (t0, b0), (t1, b1) = s[i], s[i + 1]
                x0, x1 = i / n, (i + 1) / n
                self._quad(t0, t1, b1, b0, ((x0, 0), (x1, 0), (x1, 1), (x0, 1)))
            rl.rlEnd()
            rl.EndShaderMode()

    def _billboard(self, center, right, up, size, color=(255, 255, 255, 255)) -> None:
        r, u = mul(right, size), mul(up, size)
        self._quad(sub(sub(center, r), u), add(sub(center, u), r), add(add(center, r), u), sub(add(center, u), r),
                   color=color)

    def _draw_sparks(self, right, up) -> None:
        for pos, age in self.sparks:
            self.spark_sh.f("u_flashAge", age)
            self.spark_sh.v3("u_sparkColor", (1.5, 1.3, 0.8))
            rl.BeginShaderMode(self.spark_sh.shader)
            rl.rlBegin(rl.RL_QUADS)
            self._billboard(pos, right, up, 0.9)
            rl.rlEnd()
            rl.EndShaderMode()

    def _draw_particles(self, right, up, additive: bool) -> None:
        rl.BeginShaderMode(self.soft_sh.shader)
        rl.rlBegin(rl.RL_QUADS)
        for p in self.particles:
            t = p.life / p.max_life
            if p.kind in ("ember",) and additive:
                self._billboard(p.pos, right, up, p.size, _c(p.color, 255 * t))
            elif p.kind == "smoke" and not additive:
                self._billboard(p.pos, right, up, p.size, _c(p.color, 150 * t))
        rl.rlEnd()
        rl.EndShaderMode()
        if additive:
            for p in self.particles:
                if p.kind == "spark":
                    tail = sub(p.pos, mul(p.vel, 0.025))
                    rl.DrawLine3D(p.pos, tail, _c(p.color, 255 * p.life / p.max_life))
        else:
            for p in self.particles:
                if p.kind == "chunk":
                    rl.DrawCube(p.pos, p.size, p.size, p.size, _c(p.color))

    def _draw_burns(self) -> None:
        self.burn_sh.f("u_time", self.time)
        rl.rlSetTexture(self.noise_tex.id)
        for b in self.burns:
            self.burn_sh.f("u_lifeTime", b.life)
            rl.BeginShaderMode(self.burn_sh.shader)
            rl.rlSetTexture(self.noise_tex.id)
            rl.rlBegin(rl.RL_QUADS)
            x, y, z = b.pos
            R = BURN_RADIUS
            self._quad((x - R, y, z - R), (x - R, y, z + R), (x + R, y, z + R), (x + R, y, z - R))
            rl.rlEnd()
            rl.EndShaderMode()
        rl.rlSetTexture(0)

    def _draw_arcs(self) -> None:
        self.arc_sh.f("u_time", self.time)
        for origin, f, age, life in self.arcs:
            center = add(origin, mul(f, ARC_SPEED * age))
            r_out = 1.0 + 2.2 * (age / life)
            side = (f[2], 0.0, -f[0])
            self.arc_sh.f("u_life", 1.0 - age / life)
            rl.BeginShaderMode(self.arc_sh.shader)
            rl.rlBegin(rl.RL_QUADS)
            n = 18
            for j in range(n):
                a0 = math.radians(-65 + 130 * j / n)
                a1 = math.radians(-65 + 130 * (j + 1) / n)
                d0 = add(mul(f, math.cos(a0)), mul(side, math.sin(a0)))
                d1 = add(mul(f, math.cos(a1)), mul(side, math.sin(a1)))
                # crescent: outer edge bows forward around the moving centre
                o0, o1 = add(center, mul(d0, r_out * 0.35)), add(center, mul(d1, r_out * 0.35))
                i0, i1 = sub(o0, mul(f, 0.35)), sub(o1, mul(f, 0.35))
                self._quad(i0, i1, o1, o0, ((j / n, 0), ((j + 1) / n, 0), ((j + 1) / n, 1), (j / n, 1)))
            rl.rlEnd()
            rl.EndShaderMode()

    def _draw_shockwaves(self) -> None:
        for pos, age in self.shockwaves:
            t = age / 0.6
            R = 0.4 + 4.0 * t
            w = 0.5 * (1.0 - t) + 0.1
            col = _c((200, 170, 130), 200 * (1.0 - t))
            rl.rlBegin(rl.RL_QUADS)
            n = 40
            for j in range(n):
                a0, a1 = 2 * math.pi * j / n, 2 * math.pi * (j + 1) / n
                c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
                lift = 0.15 * math.sin(t * math.pi)
                self._quad((pos[0] + c0 * (R - w), 0.03, pos[2] + s0 * (R - w)),
                           (pos[0] + c1 * (R - w), 0.03, pos[2] + s1 * (R - w)),
                           (pos[0] + c1 * R, 0.03 + lift, pos[2] + s1 * R),
                           (pos[0] + c0 * R, 0.03 + lift, pos[2] + s0 * R), color=col)
            rl.rlEnd()

    def _draw_cones(self) -> None:
        rl.BeginBlendMode(rl.BLEND_ADDITIVE)
        for start, end, age in self.cones:
            t = age / 0.6
            a = 120 * (1.0 - t)
            rl.DrawCylinderEx(start, end, 0.02, 0.45, 20, _c((255, 240, 200), a * 0.5))
            rl.DrawCylinderEx(start, end, 0.01, 0.18, 12, _c((255, 255, 230), a))
            pulse = 0.25 + 0.08 * math.sin(age * 30)
            rl.DrawCircle3D(end, pulse, norm(sub(start, end)), 0.0, _c((255, 230, 120), 255 * (1 - t)))
            rl.DrawSphere(end, 0.05, _c((255, 255, 220), 255 * (1 - t)))
        rl.EndBlendMode()

    def _draw_projectiles(self) -> None:
        for p in self.projectiles:
            pts = list(p.trail)
            for i in range(len(pts) - 1):
                a = 255 * (1.0 - i / len(pts))
                rl.DrawLine3D(pts[i], pts[i + 1], _c(p.color, a))
            if p.kind == "bolt":
                tail = sub(p.pos, mul(norm(p.vel), 0.35))
                rl.DrawCylinderEx(tail, p.pos, 0.012, 0.02, 6, _c(p.color))
                rl.DrawSphere(p.pos, 0.05, _c((200, 255, 255)))
            else:
                rl.DrawSphere(p.pos, 0.09, _c((255, 200, 120)))
                rl.DrawSphere(p.pos, 0.18, _c(p.color, 90))

    # ── Gale refraction post pass (screen space) ────────────────────────────
    def has_gale(self) -> bool:
        return bool(self.gales)

    def draw_gale(self, scene_tex, camera, sw: int, sh: int) -> None:
        if not self.gales:
            return
        self.gale_sh.f("u_time", self.time)
        self.gale_sh.f("u_distortionStrength", 0.035)
        loc_res = self.gale_sh.loc("u_resolution")
        buf = ffi.new("float[2]", [float(pr.get_render_width()), float(pr.get_render_height())])
        rl.SetShaderValue(self.gale_sh.shader, loc_res, buf, rl.SHADER_UNIFORM_VEC2)
        for pos, age in self.gales:
            sp = rl.GetWorldToScreen(pos, camera)
            size = 110.0 * (1.0 - age / 0.4 * 0.4)
            self.gale_sh.f("u_fade", 1.0 - age / 0.4)
            rl.BeginShaderMode(self.gale_sh.shader)
            rl.SetShaderValueTexture(self.gale_sh.shader, self.gale_sh.loc("u_normalDistort"), self.normal_tex)
            rl.rlSetTexture(scene_tex.id)
            rl.rlBegin(rl.RL_QUADS)
            rl.rlColor4ub(255, 255, 255, 255)
            x0, y0, x1, y1 = sp.x - size, sp.y - size * 0.6, sp.x + size, sp.y + size * 0.6
            for (x, y), (u, v) in (((x0, y0), (0, 0)), ((x0, y1), (0, 1)), ((x1, y1), (1, 1)), ((x1, y0), (1, 0))):
                rl.rlTexCoord2f(u, v)
                rl.rlVertex2f(x, y)
            rl.rlEnd()
            rl.rlSetTexture(0)
            rl.EndShaderMode()

    def draw_ghosts(self, light) -> None:
        """Advisor shadow-blur after-images: redraw the rig at recent transforms."""
        for rig, pos, yaw, age in self.ghosts:
            cur_pos, cur_yaw = rig.position, rig.yaw
            rig.set_transform(pos, yaw)
            rig.assets.gel.f("u_ghost", 1.0 - age / 0.3 * 0.5)
            rig.draw(light)
            rig.set_transform(cur_pos, cur_yaw)
            rig.assets.gel.f("u_ghost", 0.0)
