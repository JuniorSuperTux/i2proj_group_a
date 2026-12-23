"""Pieces cast off the board: per-battlefield fall animations (CLAUDE.md 11.3 / 12.2).

  SEA  — splash droplets, ripple rings, wet puddles on the plateaus, slow sink.
  SKY  — long tumble down to the cloud deck, ring of expanding cloud puffs,
         then the piece dwindles away into the clouds.
  LAVA — red-hot flare, glowing ember sparks, rising smoke, molten ripples,
         slow charring sink; sparks landing on wood leave glowing scorch marks.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import pyray as rl

from ..combat.audio import sfx
from ..game.pieces import Piece, Side
from . import layout
from .environment import Env
from .environment import spec as env_spec

GRAVITY = 9.81
MAX_DROPLETS = 400
MAX_PUDDLES = 48
MAX_PUFFS = 160


@dataclass
class Faller:
    piece: Piece
    pos: list
    vel: list
    axis: tuple
    angle: float
    spin: float
    uv: tuple
    splashed: bool = False
    under: float = 0.0          # seconds since hitting the surface
    sounds: int = 0             # (34) water sound stages played: 1 splash, 2 plop, 3 bubbles
    heat: float = 0.0           # LAVA: emissive glow 0..1
    scale: float = 1.0


@dataclass
class Droplet:
    pos: list
    vel: list
    size: float
    life: float
    ember: bool = False


@dataclass
class Ripple:
    x: float
    z: float
    radius: float
    age: float = 0.0
    duration: float = 1.6
    delay: float = 0.0
    color: tuple = (0.70, 0.90, 1.0)
    seed: float = field(default_factory=random.random)


@dataclass
class Puddle:
    x: float
    z: float
    radius: float
    age: float = 0.0
    duration: float = 5.0
    style: int = 1              # 1 = wet puddle, 2 = glowing scorch
    seed: float = field(default_factory=random.random)


@dataclass
class Puff:
    pos: list
    vel: list
    size: float
    grow: float
    life: float
    max_life: float
    color: tuple                # RGBA 0-255
    delay: float = 0.0


class SplashSystem:
    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.quality_tier: int = 2
        self.fallers: list[Faller] = []
        self.droplets: list[Droplet] = []
        self.ripples: list[Ripple] = []
        self.puddles: list[Puddle] = []
        self.puffs: list[Puff] = []
        self.rng = random.Random()

    @property
    def level(self) -> float:
        return env_spec(self.env).surface_y

    @property
    def active(self) -> bool:
        return bool(self.fallers or self.droplets or self.ripples or self.puffs)

    def clear(self) -> None:
        self.fallers.clear()
        self.droplets.clear()
        self.ripples.clear()
        self.puddles.clear()
        self.puffs.clear()

    # -- spawning ---------------------------------------------------------------
    def drop(self, piece: Piece, pos, vel, uv=(0.0, 0.0)) -> None:
        r = self.rng
        ax = (r.uniform(-1, 1), r.uniform(-0.3, 0.3), r.uniform(-1, 1))
        L = math.sqrt(sum(c * c for c in ax)) or 1.0
        spin = r.uniform(260, 520) * r.choice((-1, 1)) * (0.6 if self.env is Env.SKY else 1.0)
        self.fallers.append(Faller(piece=piece, pos=list(pos), vel=list(vel), axis=tuple(c / L for c in ax),
                                   angle=0.0, spin=spin, uv=uv))

    def impact(self, x: float, z: float, strength: float = 1.0) -> None:
        {Env.SEA: self._splash_sea, Env.SKY: self._burst_clouds, Env.LAVA: self._flare_lava}[self.env](x, z, strength)

    # Backwards-compatible name used by the boot warm-up.
    def splash(self, x: float, z: float, strength: float = 1.0) -> None:
        self.impact(x, z, strength)

    def _q_scale(self) -> float:
        return (0.45, 0.70, 0.90, 1.00)[max(0, min(3, int(self.quality_tier)))]

    def _splash_sea(self, x, z, strength) -> None:
        r = self.rng
        y = self.level
        qs = self._q_scale()
        max_d = max(60, int(MAX_DROPLETS * qs))
        for _ in range(max(6, int(r.randint(24, 36) * strength * qs))):
            if len(self.droplets) >= max_d:
                break
            a = r.uniform(0, 2 * math.pi)
            out = r.uniform(0.6, 2.6) * strength
            self.droplets.append(Droplet(pos=[x + math.cos(a) * 0.15, y + 0.02, z + math.sin(a) * 0.15],
                                         vel=[math.cos(a) * out, r.uniform(2.2, 5.5) * strength, math.sin(a) * out],
                                         size=r.uniform(0.025, 0.06), life=r.uniform(1.0, 2.0)))
        for _ in range(max(3, int(10 * strength * qs))):
            if len(self.droplets) >= max_d:
                break
            self.droplets.append(Droplet(pos=[x, y + 0.05, z],
                                         vel=[r.uniform(-0.4, 0.4), r.uniform(4.5, 7.0) * strength, r.uniform(-0.4, 0.4)],
                                         size=r.uniform(0.02, 0.04), life=1.6))
        for i, (rad, dur) in enumerate(((1.4, 1.3), (2.3, 1.8), (3.2, 2.4))):
            self.ripples.append(Ripple(x, z, rad * strength, duration=dur, delay=i * 0.16))

    def _burst_clouds(self, x, z, strength) -> None:
        r = self.rng
        y = self.level + 0.3
        qs = self._q_scale()
        max_p = max(32, int(MAX_PUFFS * qs))
        n = max(6, int(r.randint(14, 20) * qs))
        for i in range(n):
            if len(self.puffs) >= max_p:
                break
            a = 2 * math.pi * i / n + r.uniform(-0.2, 0.2)
            out = r.uniform(1.0, 2.4)
            life = r.uniform(1.4, 2.2)
            self.puffs.append(Puff(pos=[x + math.cos(a) * 0.3, y + r.uniform(-0.1, 0.3), z + math.sin(a) * 0.3],
                                   vel=[math.cos(a) * out, r.uniform(0.3, 1.2), math.sin(a) * out],
                                   size=r.uniform(0.7, 1.2), grow=r.uniform(1.0, 1.8), life=life, max_life=life,
                                   color=(255, 255, 255, 235)))
        for _ in range(max(2, int(6 * qs))):  # puffs dragged up through the hole
            if len(self.puffs) >= max_p:
                break
            life = r.uniform(1.0, 1.6)
            self.puffs.append(Puff(pos=[x + r.uniform(-0.3, 0.3), y, z + r.uniform(-0.3, 0.3)],
                                   vel=[r.uniform(-0.3, 0.3), r.uniform(1.5, 2.6), r.uniform(-0.3, 0.3)],
                                   size=r.uniform(0.5, 0.8), grow=0.9, life=life, max_life=life,
                                   color=(240, 246, 255, 220), delay=r.uniform(0.0, 0.25)))
        for i, (rad, dur) in enumerate(((2.2, 1.6), (3.6, 2.2))):
            self.ripples.append(Ripple(x, z, rad, duration=dur, delay=i * 0.2, color=(1.0, 1.0, 1.0)))

    def _flare_lava(self, x, z, strength) -> None:
        r = self.rng
        y = self.level
        qs = self._q_scale()
        max_d = max(60, int(MAX_DROPLETS * qs))
        max_p = max(32, int(MAX_PUFFS * qs))
        for _ in range(max(6, int(r.randint(20, 30) * strength * qs))):
            if len(self.droplets) >= max_d:
                break
            a = r.uniform(0, 2 * math.pi)
            out = r.uniform(0.4, 2.0)
            self.droplets.append(Droplet(pos=[x, y + 0.05, z],
                                         vel=[math.cos(a) * out, r.uniform(2.5, 6.0), math.sin(a) * out],
                                         size=r.uniform(0.02, 0.05), life=r.uniform(0.9, 1.8), ember=True))
        for _ in range(max(3, int(r.randint(8, 12) * qs))):
            if len(self.puffs) >= max_p:
                break
            life = r.uniform(2.0, 3.2)
            self.puffs.append(Puff(pos=[x + r.uniform(-0.3, 0.3), y + 0.2, z + r.uniform(-0.3, 0.3)],
                                   vel=[r.uniform(-0.25, 0.25), r.uniform(0.6, 1.3), r.uniform(-0.25, 0.25)],
                                   size=r.uniform(0.4, 0.7), grow=r.uniform(0.8, 1.4), life=life, max_life=life,
                                   color=(40, 34, 32, 190), delay=r.uniform(0.0, 0.6)))
        for i, (rad, dur) in enumerate(((1.2, 1.6), (2.0, 2.2), (2.8, 2.8))):
            self.ripples.append(Ripple(x, z, rad, duration=dur, delay=i * 0.25, color=(1.0, 0.45, 0.08)))

    # -- simulation -------------------------------------------------------------------
    def update(self, dt: float) -> None:
        level = self.level
        env = self.env
        keep = []
        for f in self.fallers:
            if not f.splashed:
                f.vel[1] -= GRAVITY * dt * (0.8 if env is Env.SKY else 1.0)
                if env is Env.SKY:  # high-altitude wind drift
                    f.vel[0] += 0.6 * dt
                f.angle += f.spin * dt
                for i in range(3):
                    f.pos[i] += f.vel[i] * dt
                if f.pos[1] <= level + 0.05:
                    f.splashed = True
                    self.impact(f.pos[0], f.pos[2], min(1.3, 0.7 + abs(f.vel[1]) * 0.08))
                    if env is Env.SEA:
                        sfx("splash", 0.8 + 0.2 * random.random())
                        f.sounds = 1
                    elif env is Env.LAVA:
                        sfx("splash", 0.35, pitch=0.65)
                        sfx("lava")
                    else:
                        sfx("cloud", 0.9, pitch=0.7)
                    if env is Env.SKY:
                        f.vel = [f.vel[0] * 0.5, f.vel[1] * 0.5, f.vel[2] * 0.5]
                    else:
                        f.vel = [f.vel[0] * 0.15, -0.5 if env is Env.SEA else -0.12, f.vel[2] * 0.15]
                        f.spin *= 0.2
            else:
                f.under += dt
                if env is Env.SEA and 0 < f.sounds < 3:
                    if f.sounds == 1 and f.under > 0.16:
                        sfx("plop", 0.5 + 0.4 * random.random())   # (34) droplets falling back
                        f.sounds = 2
                    elif f.sounds == 2 and f.under > 0.45:
                        sfx("bubbles", 0.6 + 0.3 * random.random())   # (34) the piece sinking
                        f.sounds = 3
                if env is Env.SKY:
                    f.vel[1] -= GRAVITY * 0.4 * dt
                    f.scale = max(0.0, 1.0 - f.under / 1.3)
                elif env is Env.LAVA:
                    f.heat = min(1.0, f.heat + dt * 2.5)
                    f.vel[1] = max(-0.16, f.vel[1] * 0.98)
                    f.spin *= 0.98
                else:
                    f.vel[1] = max(-0.45, f.vel[1] * 0.97)
                for i in range(3):
                    f.pos[i] += f.vel[i] * dt
                f.angle += f.spin * dt
            limit = {Env.SEA: 2.6, Env.SKY: 1.35, Env.LAVA: 3.2}[env]
            if f.under < limit:
                keep.append(f)
        self.fallers = keep

        alive = []
        for d in self.droplets:
            d.life -= dt
            d.vel[1] -= GRAVITY * dt * (0.7 if d.ember else 1.0)
            for i in range(3):
                d.pos[i] += d.vel[i] * dt
            if d.vel[1] < 0:
                on = layout.on_plateau(d.pos[0], d.pos[2])
                if on and abs(d.pos[1] - layout.BOARD_TOP) < 0.12:
                    if len(self.puddles) < MAX_PUDDLES and self.rng.random() < (0.45 if d.ember else 0.55):
                        self.puddles.append(Puddle(d.pos[0], d.pos[2], self.rng.uniform(0.08, 0.22) if d.ember
                                                   else self.rng.uniform(0.10, 0.26),
                                                   duration=self.rng.uniform(3.5, 6.0), style=2 if d.ember else 1))
                    continue
                if not on and d.pos[1] <= level:
                    if self.rng.random() < 0.15 and len(self.ripples) < 60:
                        col = (1.0, 0.45, 0.08) if d.ember else (0.70, 0.90, 1.0)
                        self.ripples.append(Ripple(d.pos[0], d.pos[2], self.rng.uniform(0.25, 0.5), duration=0.8,
                                                   color=col))
                    continue
            if d.life > 0:
                alive.append(d)
        self.droplets = alive

        for p in self.puffs:
            if p.delay > 0:
                p.delay -= dt
                continue
            p.life -= dt
            for i in range(3):
                p.pos[i] += p.vel[i] * dt
                p.vel[i] *= math.exp(-1.6 * dt)
            p.size += p.grow * dt
        self.puffs = [p for p in self.puffs if p.life > 0][-MAX_PUFFS:]

        for rp in self.ripples:
            if rp.delay > 0:
                rp.delay -= dt
            else:
                rp.age += dt
        self.ripples = [rp for rp in self.ripples if rp.age < rp.duration]
        for p in self.puddles:
            p.age += dt
        self.puddles = [p for p in self.puddles if p.age < p.duration]

    # -- drawing --------------------------------------------------------------------------
    def _faller_transform(self, f: Faller):
        s = max(f.scale, 0.001)
        m = rl.matrix_scale(s, s, s)
        m = rl.matrix_multiply(m, rl.matrix_rotate_y(math.pi if f.piece.side is Side.BLACK else 0.0))
        m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(*f.axis), math.radians(f.angle)))
        return rl.matrix_multiply(m, rl.matrix_translate(*f.pos))

    def draw_depth(self, assets) -> None:
        for f in self.fallers:
            if not f.splashed:
                assets.mesh_for(f.piece.kind).draw(assets.depth_mat, self._faller_transform(f))

    def draw_opaque(self, assets) -> None:
        w = assets.wood
        for f in self.fallers:
            w.set_vec("u_uvOffset", f.uv)
            if f.heat > 0:
                h = f.heat
                w.set_vec("u_emissive", (1.6 * h, 0.35 * h * h, 0.05 * h))
                w.set_vec("u_tintColor", (1.0 - 0.75 * h, 1.0 - 0.8 * h, 1.0 - 0.8 * h))  # charring
            assets.draw_piece(f.piece.kind, f.piece.side, self._faller_transform(f))
            if f.heat > 0:
                w.set_vec("u_emissive", (0.0, 0.0, 0.0))
                w.set_vec("u_tintColor", (1.0, 1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))

    def draw_under_water(self, assets) -> None:
        """Puddles / scorch marks sit on the wood; drawn before the surface."""
        if not self.puddles:
            return
        rp = assets.ripple
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        for p in self.puddles:
            rp.set_int("u_style", p.style)
            rp.set_float("u_age", p.age / p.duration)
            rp.set_float("u_seed", p.seed * 10.0)
            s = p.radius * 2.0
            t = rl.matrix_multiply(rl.matrix_scale(s, 1.0, s), rl.matrix_translate(p.x, layout.BOARD_TOP + 0.004, p.z))
            assets.quad.draw(assets.ripple_mat, t)
        rl.end_blend_mode()

    def draw_transparent(self, assets) -> None:
        level = self.level
        if self.ripples:
            rp = assets.ripple
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            rp.set_int("u_style", 0)
            for r in self.ripples:
                if r.delay > 0:
                    continue
                rp.set_float("u_age", r.age / r.duration)
                rp.set_float("u_seed", r.seed)
                rp.set_vec("u_color", r.color)
                s = r.radius * 2.0
                t = rl.matrix_multiply(rl.matrix_scale(s, 1.0, s), rl.matrix_translate(r.x, level + 0.09, r.z))
                assets.quad.draw(assets.ripple_mat, t)
            rl.end_blend_mode()
        if self.droplets:
            dp = assets.droplet
            for ember in (False, True):
                batch = [d for d in self.droplets if d.ember is ember]
                if not batch:
                    continue
                rl.begin_blend_mode(rl.BLEND_ADDITIVE if ember else rl.BLEND_ALPHA)
                if ember:
                    dp.set_vec("u_tint", (1.0, 0.45, 0.08))
                    dp.set_float("u_emissive", 2.2)
                else:
                    dp.set_vec("u_tint", (0.30, 0.62, 0.75))
                    dp.set_float("u_emissive", 0.0)
                for d in batch:
                    dp.set_float("u_alpha", min(1.0, d.life * 2.0))
                    sp = math.sqrt(d.vel[0] ** 2 + d.vel[1] ** 2 + d.vel[2] ** 2)
                    stretch = 1.0 + min(1.8, sp * 0.18)
                    t = rl.matrix_multiply(rl.matrix_scale(d.size, d.size * stretch, d.size), rl.matrix_translate(*d.pos))
                    assets.sphere.draw(assets.droplet_mat, t)
                rl.end_blend_mode()
        if self.puffs and assets.camera is not None:
            rl.begin_blend_mode(rl.BLEND_ALPHA)
            cam = assets.camera
            for p in sorted(self.puffs, key=lambda q: -((q.pos[0] - cam.position.x) ** 2 + (q.pos[2] - cam.position.z) ** 2)):
                if p.delay > 0:
                    continue
                k = p.life / p.max_life
                a = int(p.color[3] * min(1.0, k * 1.8) * min(1.0, (1 - k) * 6 + 0.2))
                rl.draw_billboard(cam, assets.puff_tex, rl.Vector3(*p.pos), p.size,
                                  rl.Color(p.color[0], p.color[1], p.color[2], a))
            rl.end_blend_mode()
