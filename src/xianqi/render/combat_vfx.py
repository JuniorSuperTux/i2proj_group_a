"""
Weapon VFX & persistent element effects (CLAUDE.md 14.7, Section 7).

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

import pyray as rl
from raylib import ffi
from raylib import rl as C

from ..combat.mathx import add, cross, length, mul, norm, rand_unit, sub
from .gl import ShaderProgram

TRAIL_SEGMENTS = 18
BURN_RADIUS = 1.2
BURN_LIFE = 3.0
BURN_DPS = 10.0
ARC_SPEED = 18.0
MAX_PARTICLES = 1000
_SHOCKWAVE_SEGS = 32
_SHOCKWAVE_CS = tuple(
    (math.cos(2.0 * math.pi * j / _SHOCKWAVE_SEGS), math.sin(2.0 * math.pi * j / _SHOCKWAVE_SEGS))
    for j in range(_SHOCKWAVE_SEGS)
)


def _taper(u: float) -> float:
    """Ribbon alpha along a slash (0 = start, 1 = end): smooth fall-off over the last 35%."""
    t = max(0.0, min(1.0, (1.0 - u) / 0.35))
    return t * t * (3.0 - 2.0 * t)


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
    dps: float = BURN_DPS
    max_life: float = BURN_LIFE
    radius: float = BURN_RADIUS
    _grid_key: tuple | None = None
    _grid_verts: list | None = None


@dataclass
class Projectile:
    pos: tuple
    vel: tuple
    owner: int
    damage: float
    color: tuple
    kind: str                     # "bolt" | "shell" | "wave"
    life: float = 1.6
    trail: deque = field(default_factory=lambda: deque(maxlen=16))
    gravity: float = 0.0
    radius: float = 0.18
    # shells (CLAUDE.md 17.5): two damage rings around the blast; may hurt the shooter
    blast: tuple = (0.0, 0.0, 0.0, 0.0)   # (inner r, outer r, inner dmg, outer dmg)
    self_hit: bool = False
    done: bool = False                    # reached the floor / end of life: detonate
    big: float = 1.0                      # visual size multiplier
    hit: set = field(default_factory=set)  # waves: fighters already hit
    age: float = 0.0
    base_speed: float = 24.0
    is_rpg: bool = False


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


def _normal_from_height(img):
    """Flow normal map for the gale shader, computed once from the noise image."""
    w, h = img.width, img.height
    cols = C.LoadImageColors(img)
    hgt = [cols[k].r / 255.0 for k in range(w * h)]
    C.UnloadImageColors(cols)
    out = C.GenImageColor(w, h, (128, 128, 255, 255))
    buf = bytearray(w * h * 4)
    idx = 0
    for y in range(h):
        row = y * w
        ym1 = ((y - 1) % h) * w
        yp1 = ((y + 1) % h) * w
        for x in range(w):
            dx = hgt[row + (x + 1) % w] - hgt[row + (x - 1) % w]
            dy = hgt[yp1 + x] - hgt[ym1 + x]
            nx, ny = -dx * 4.0, -dy * 4.0
            inv_l = 1.0 / math.sqrt(nx * nx + ny * ny + 1.0)
            buf[idx] = int((nx * inv_l * 0.5 + 0.5) * 255.0)
            buf[idx + 1] = int((ny * inv_l * 0.5 + 0.5) * 255.0)
            buf[idx + 2] = int((inv_l * 0.5 + 0.5) * 255.0)
            buf[idx + 3] = 255
            idx += 4
    ffi.memmove(out.data, bytes(buf), w * h * 4)
    tex = C.LoadTextureFromImage(out)
    C.UnloadImage(out)
    C.SetTextureWrap(tex, C.TEXTURE_WRAP_REPEAT)
    C.SetTextureFilter(tex, C.TEXTURE_FILTER_BILINEAR)
    return tex


def create_vfx_gpu_resources() -> dict:
    """Create shared shaders and procedural noise/normal textures for VFXSystem."""
    img = C.GenImagePerlinNoise(128, 128, 0, 0, 6.0)
    noise_tex = C.LoadTextureFromImage(img)
    C.SetTextureWrap(noise_tex, C.TEXTURE_WRAP_REPEAT)
    C.SetTextureFilter(noise_tex, C.TEXTURE_FILTER_BILINEAR)
    normal_tex = _normal_from_height(img)
    C.UnloadImage(img)
    return {
        "trail_sh": ShaderProgram(None, "weapon_trail.fs"),
        "spark_sh": ShaderProgram(None, "clash_spark.fs"),
        "burn_sh": ShaderProgram(None, "burn_decal.fs"),
        "gale_sh": ShaderProgram(None, "gale_refraction.fs"),
        "arc_sh": ShaderProgram(None, "dragon_arc.fs"),
        "soft_sh": ShaderProgram(None, "soft_particle.fs"),
        "fireball_sh": ShaderProgram(None, "raymarch_fireball.fs"),
        "bow_sigil_sh": ShaderProgram(None, "bow_charge_sigil.fs"),
        "noise_tex": noise_tex,
        "normal_tex": normal_tex,
    }


def unload_vfx_gpu_resources(res: dict) -> None:
    for key in ("trail_sh", "spark_sh", "burn_sh", "gale_sh", "arc_sh", "soft_sh", "fireball_sh", "bow_sigil_sh"):
        res[key].unload()
    C.UnloadTexture(res["noise_tex"])
    C.UnloadTexture(res["normal_tex"])


class VFXSystem:
    def __init__(self, assets=None) -> None:
        if assets is not None and hasattr(assets, "get_vfx_resources"):
            res = assets.get_vfx_resources()
            self._owns_gpu = False
        else:
            res = create_vfx_gpu_resources()
            self._owns_gpu = True
        self._gpu_res = res
        self.trail_sh = res["trail_sh"]
        self.spark_sh = res["spark_sh"]
        self.burn_sh = res["burn_sh"]
        self.gale_sh = res["gale_sh"]
        self.arc_sh = res["arc_sh"]
        self.soft_sh = res["soft_sh"]
        self.fireball_sh = res["fireball_sh"]
        self.bow_sigil_sh = res["bow_sigil_sh"]
        self.noise_tex = res["noise_tex"]
        self.normal_tex = res["normal_tex"]

        self.trails: dict[tuple, WeaponTrail] = {}
        self.particles: list[Particle] = []
        self.steel_sparks: list[Particle] = []
        self.sparks: list[list] = []            # [pos, age]
        self.burns: list[BurnDecal] = []
        self.arcs: list[list] = []              # [origin, forward, age, life]
        self.slashes: list[list] = []           # lingering slash residue ribbons (22)
        self.stabs: list[list] = []             # faint spear after-images: [a, b, width, age, life, color]
        self.shockwaves: list[list] = []        # [pos, age]
        self.projectiles: list[Projectile] = []
        self.cones: list[list] = []             # [start, end, age]
        self.ghosts: list[list] = []            # [rig, pos, yaw, tint, life, age]
        self.nukes: list[list] = []             # [pos, radius, age]
        self.fireballs: list[list] = []         # [pos, radius, age, max_life]
        self.gales: list[list] = []             # [world_pos, age]
        self.bow_bursts: list[list] = []        # [pos, age, life, col_f, max_size]
        self.bow_sigils: list[tuple] = []       # per-frame [(pos, charge, full_t, col_f, size)]
        self.flashes: list[Flash] = []
        self.time = 0.0
        self._terrain = None

    @staticmethod
    def _normal_from_height(img):
        """Flow normal map for the gale shader, computed once from the noise image."""
        return _normal_from_height(img)

    def unload(self) -> None:
        if self._owns_gpu:
            unload_vfx_gpu_resources(self._gpu_res)
            self._owns_gpu = False

    def clear(self) -> None:
        for lst in (self.particles, getattr(self, "steel_sparks", []), self.sparks, self.burns, self.arcs,
                    self.slashes, self.stabs, self.shockwaves, self.projectiles,
                    self.cones, self.ghosts, self.gales, self.flashes, self.nukes,
                    getattr(self, "fireballs", []), self.bow_bursts):
            lst.clear()
        self.bow_sigils.clear()
        self.trails.clear()

    # ── Spawners ────────────────────────────────────────────────────────────
    def trail(self, key, tip, base, active: bool) -> None:
        self.trails.setdefault(key, WeaponTrail()).sample(tip, base, active)

    def flash(self, pos, color, intensity: float, duration: float) -> None:
        self.flashes.append(Flash(pos, color, intensity, duration, duration))

    def clash(self, pos) -> None:
        """Photorealistic high-carbon steel-on-steel clash burst:
        - Razor-sharp white-hot contact core + cinema anamorphic lens spike
        - 68 ultra-fine velocity-stretched incandescent steel spark needles with gravity & floor bounce
        - Subtle warm golden-white flash light (zero floating cartoon rings)."""
        self.sparks.append([pos, 0.0, (1.50, 1.22, 0.68), 1.10])
        self.flash(pos, (1.0, 0.90, 0.64), 22.0, 0.16)
        steel = getattr(self, "steel_sparks", None)
        if steel is None:
            steel = self.steel_sparks = []
        # Primary high-speed incandescent steel spark needles (real thin filaments that arc & bounce off stone!)
        for i in range(68):
            d = rand_unit()
            # Natural katana deflection shower: fast outward spray with slight upward bias
            vy = d[1] * random.uniform(2.5, 9.0) + random.uniform(1.2, 4.4)
            spd = random.uniform(4.8, 16.5)
            vel = (d[0] * spd, vy, d[2] * spd)
            life = random.uniform(0.28, 0.72)
            # Starts blazing white-gold; _draw_steel_sparks cools physically toward molten amber-orange
            col = (255, 250, 232) if (i % 6 != 0) else (212, 246, 255)
            steel.append(Particle(pos, vel, life, life, random.uniform(0.0045, 0.0092),
                                  col, "steel_spark", gravity=15.5))
        # Fine close-in micro-glitter shards right at the blade kiss
        for _ in range(14):
            d = rand_unit()
            vel = mul(d, random.uniform(1.8, 5.4))
            life = random.uniform(0.16, 0.30)
            self.particles.append(Particle(pos, vel, life, life, random.uniform(0.012, 0.022),
                                           (255, 240, 185), "glitter", gravity=4.0))

    def blade_charge_sparks(self, base, tip, dt: float, intensity: float = 1.0) -> None:
        """Emit live sizzling steel sparks & bright metallic glint beads directly off a parry-charged weapon."""
        if dt <= 0.0 or random.random() > min(1.0, dt * 42.0 * intensity):
            return
        u = random.uniform(0.15, 0.98)
        p = (base[0] + (tip[0] - base[0]) * u,
             base[1] + (tip[1] - base[1]) * u,
             base[2] + (tip[2] - base[2]) * u)
        d = rand_unit()
        vel = (d[0] * random.uniform(0.9, 3.2), random.uniform(0.8, 2.6), d[2] * random.uniform(0.9, 3.2))
        life = random.uniform(0.18, 0.38)
        steel = getattr(self, "steel_sparks", None)
        if steel is None:
            steel = self.steel_sparks = []
        col = (255, 246, 200) if random.random() < 0.75 else (185, 245, 255)
        steel.append(Particle(p, vel, life, life, random.uniform(0.0042, 0.0078),
                              col, "steel_spark", gravity=10.5))

    def telegraph_glint(self, pos, kind: str = "heavy") -> None:
        """Crisp ~160 ms weapon-tip star flare warning before heavy/special/ult strikes."""
        if kind == "ult":
            col = (1.85, 0.36, 0.88)
            flash_c = (1.0, 0.26, 0.58)
            sz = 0.88
        else:
            col = (1.55, 1.38, 0.78)
            flash_c = (1.0, 0.90, 0.58)
            sz = 0.64
        self.sparks.append([pos, 0.08, col, sz])
        self.flash(pos, flash_c, 16.0 if kind == "ult" else 11.0, 0.11)

    def biome_step(self, pos, env: str, strength: float = 1.0, kind: str = "step") -> None:
        """Biome-matched footstep, dash-kick, and landing bursts (Sea spray / Lava ash / Sky cloud wisps)."""
        s = max(0.25, min(2.0, float(strength)))
        env_l = str(env or "sea").lower()
        n = 5 if kind == "step" else (12 if kind == "dash" else 14)
        base_p = (pos[0], pos[1] + 0.05, pos[2])
        if env_l == "sea":
            # Translucent glossy aqua water sprays & mist beads
            for _ in range(n):
                ang = random.uniform(0.0, math.tau)
                spd = random.uniform(0.7, 2.4 if kind == "step" else 4.2) * s
                vy = random.uniform(1.0, 2.8 if kind == "step" else 4.0) * s
                col = (180, 240, 255) if random.random() < 0.65 else (235, 252, 255)
                self.particles.append(Particle(base_p, (math.cos(ang) * spd, vy, math.sin(ang) * spd),
                                               random.uniform(0.24, 0.44), 0.44,
                                               random.uniform(0.025, 0.052) * s, col, "droplet", gravity=10.5))
            if kind in ("dash", "land"):
                self.shockwaves.append([(pos[0], pos[1] + 0.04, pos[2]), 0.0, 0.36 * s, (150, 236, 255)])
        elif env_l == "lava":
            # Glowing volcanic embers & fine scorched cinder kicks
            for i in range(n):
                ang = random.uniform(0.0, math.tau)
                spd = random.uniform(0.8, 2.6 if kind == "step" else 4.4) * s
                vy = random.uniform(0.9, 2.6 if kind == "step" else 3.8) * s
                if i % 3 == 0:
                    self.particles.append(Particle(base_p, (math.cos(ang) * spd, vy, math.sin(ang) * spd),
                                                   random.uniform(0.28, 0.52), 0.52,
                                                   random.uniform(0.03, 0.058) * s,
                                                   (255, random.randint(110, 190), 36), "ember", gravity=4.2))
                else:
                    self.particles.append(Particle(base_p, (math.cos(ang) * spd * 0.6, vy * 0.5, math.sin(ang) * spd * 0.6),
                                                   random.uniform(0.32, 0.56), 0.56,
                                                   random.uniform(0.08, 0.15) * s, (85, 62, 52), "smoke", grow=0.22))
            if kind in ("dash", "land"):
                self.shockwaves.append([(pos[0], pos[1] + 0.04, pos[2]), 0.0, 0.36 * s, (255, 145, 58)])
        else:
            # Sky: dreamy iridescent pastel cloud-vapor wisps & pearlescent motes
            for i in range(n):
                ang = random.uniform(0.0, math.tau)
                spd = random.uniform(0.5, 2.0 if kind == "step" else 3.6) * s
                vy = random.uniform(0.4, 1.5 if kind == "step" else 2.2) * s
                if i % 3 == 0:
                    col = random.choice(((210, 244, 255), (255, 232, 248), (242, 250, 255)))
                    self.particles.append(Particle(base_p, (math.cos(ang) * spd, vy, math.sin(ang) * spd),
                                                   random.uniform(0.30, 0.52), 0.52,
                                                   random.uniform(0.03, 0.055) * s, col, "glitter", gravity=0.6))
                else:
                    self.particles.append(Particle(base_p, (math.cos(ang) * spd * 0.7, vy * 0.6, math.sin(ang) * spd * 0.7),
                                                   random.uniform(0.30, 0.50), 0.50,
                                                   random.uniform(0.09, 0.16) * s, (226, 238, 255), "wisp", grow=0.26))
            if kind in ("dash", "land"):
                self.shockwaves.append([(pos[0], pos[1] + 0.04, pos[2]), 0.0, 0.38 * s, (200, 240, 255)])

    def muzzle(self, pos, forward, backblast: bool = False, scale: float = 1.0) -> None:
        self.flash(pos, (1.0, 0.65, 0.22), 34.0 * scale, 0.11)
        # Sleek emissive fiery muzzle flare wisps + bright sparks (light wispy heat haze, never thick grey balls)
        for _ in range(int(14 * scale)):
            v = add(mul(forward, random.uniform(2.5, 7.2) * scale), mul(rand_unit(), 1.1 * scale))
            col = (255, 232, 145) if random.random() < 0.38 else (255, random.randint(120, 178), 38)
            self.particles.append(Particle(pos, add(v, (0, 0.25, 0)), 0.34, 0.34,
                                           random.uniform(0.11, 0.22) * scale, col, "wisp", grow=0.45 * scale))
        for _ in range(int(5 * scale)):
            v = add(mul(forward, random.uniform(1.5, 4.0) * scale), mul(rand_unit(), 0.7 * scale))
            self.particles.append(Particle(pos, add(v, (0, 0.45, 0)), 0.55, 0.55,
                                           random.uniform(0.11, 0.19) * scale, (170, 118, 82),
                                           "smoke", grow=0.42 * scale))
        for _ in range(int(16 * scale)):
            v = add(mul(forward, random.uniform(5.5, 12.0) * scale), mul(rand_unit(), 2.6 * scale))
            col = (255, 244, 185) if random.random() < 0.4 else (255, random.randint(130, 195), 40)
            self.particles.append(Particle(pos, v, 0.26, 0.26, 0.055 * scale, col, "ember"))
        if backblast:
            # Iconic RPG rear vent backblast: incandescent orange-gold exhaust wisps & streaking sparks
            back = mul(forward, -1.0)
            vent = add(pos, mul(back, 0.72))
            for _ in range(int(14 * scale)):
                v = add(mul(back, random.uniform(5.2, 11.5) * scale), mul(rand_unit(), 1.6 * scale))
                col = (255, 215, 115) if random.random() < 0.35 else (255, random.randint(105, 165), 32)
                self.particles.append(Particle(vent, add(v, (0, 0.22, 0)), 0.36, 0.36,
                                               random.uniform(0.12, 0.24) * scale, col, "wisp", grow=0.55 * scale))
            for _ in range(int(5 * scale)):
                v = add(mul(back, random.uniform(4.0, 8.5) * scale), mul(rand_unit(), 1.2 * scale))
                self.particles.append(Particle(vent, add(v, (0, 0.35, 0)), 0.52, 0.52,
                                               random.uniform(0.12, 0.20) * scale, (185, 130, 92),
                                               "smoke", grow=0.48 * scale))
            for _ in range(int(16 * scale)):
                v = add(mul(back, random.uniform(6.5, 14.0) * scale), mul(rand_unit(), 2.4 * scale))
                self.particles.append(Particle(vent, v, 0.24, 0.24, 0.05 * scale,
                                               (255, random.randint(165, 235), 75), "spark", gravity=3.0))

    @staticmethod
    def _bow_sigil_color(side: int, ult: bool) -> tuple[float, float, float]:
        if ult:
            return (1.0, 0.34, 0.22) if side == 0 else (0.18, 0.94, 1.0)
        # Radiant luminous gold-amber (Red) / luminous jade-gold (Black) — high contrast across all arenas
        return (1.0, 0.86, 0.22) if side == 0 else (0.55, 1.0, 0.36)

    def set_bow_sigils(self, fighters) -> None:
        """Collect active aiming archers' 3D charge sigils for this frame."""
        out = []
        for f in fighters:
            rig = f.rig
            if not getattr(rig, "visible", True) or not getattr(rig, "bow_drawn", False):
                continue
            pos = getattr(rig, "bow_tip_world", None)
            if pos is None:
                continue
            chg = max(0.0, min(1.0, float(getattr(rig, "bow_charge", 0.0))))
            full_t = max(0.0, float(getattr(rig, "bow_full_t", 0.0)))
            ult = bool(getattr(rig, "bow_ult", False))
            side = 0 if getattr(rig, "side", None) is not None and int(rig.side) == 0 else 1
            col_f = self._bow_sigil_color(side, ult)
            size = 0.54 * rig.scale
            out.append((pos, chg, full_t, col_f, size))
        self.bow_sigils = out

    def bow_release(self, pos, forward, side: int = 0, ult: bool = False, spread: bool = False) -> None:
        """Sleek luminous emissive energy wisps, starlight glitters & forward streaks on bow release (no grey smoke)."""
        col_f = self._bow_sigil_color(side, ult)
        col_u8 = (int(col_f[0] * 255), int(col_f[1] * 255), int(col_f[2] * 255))
        bright_u8 = (255, 250, 215)
        self.flash(pos, col_f, 18.0 if spread else 13.0, 0.09)
        if spread:
            self.bow_bursts.append([pos, 0.0, 0.26, col_f, 0.90 * (1.15 if ult else 1.0)])
        n_wisp = 14 if spread else 8
        for i in range(n_wisp):
            vel = add(mul(forward, random.uniform(2.2, 6.2)), mul(rand_unit(), random.uniform(0.4, 1.5)))
            lf = random.uniform(0.22, 0.42)
            sz = random.uniform(0.032, 0.068)
            pcol = bright_u8 if (i % 3 == 0) else col_u8
            kind = "glitter" if (i % 2 == 0) else "ember"
            self.particles.append(Particle(pos, vel, lf, lf, sz, pcol, kind, grow=0.06, gravity=0.35))
        for _ in range(10 if spread else 6):
            vel = add(mul(forward, random.uniform(6.0, 12.5)), mul(rand_unit(), 1.8))
            self.particles.append(Particle(pos, vel, 0.20, 0.20, 0.028, bright_u8, "spark", gravity=1.8))

    def bow_burst(self, pos, forward, charge: float = 1.0, side: int = 0, ult: bool = False,
                  spread: bool = False) -> None:
        """Explosive shockwave dome + radiant orb spray on charged bow release."""
        c = max(0.25, min(1.0, charge))
        col_f = self._bow_sigil_color(side, ult)
        col_u8 = (int(col_f[0] * 255), int(col_f[1] * 255), int(col_f[2] * 255))
        bright_u8 = (255, 250, 210)
        max_size = (0.95 if spread else 1.25 + 2.35 * c) * (1.18 if ult else 1.0)
        life = 0.30 if spread else (0.38 + 0.20 * c)
        self.bow_bursts.append([pos, 0.0, life, col_f, max_size])
        self.flash(pos, col_f, (20.0 + 22.0 * c) * (1.2 if ult else 1.0), 0.12 + 0.06 * c)
        # Radiant floating orbs + star glitters bursting radially around the release point
        n_orbs = 18 if spread else int(22 + 24 * c)
        for i in range(n_orbs):
            d = rand_unit()
            spd = random.uniform(1.6, 5.4) * (0.75 + 0.55 * c)
            vel = add(mul(d, spd), mul(forward, random.uniform(0.5, 2.8)))
            lf = random.uniform(0.28, 0.62)
            sz = random.uniform(0.045, 0.105) * (0.8 + 0.45 * c)
            pcol = bright_u8 if (i % 3 == 0) else col_u8
            kind = "glitter" if (i % 4 == 0) else "ember"
            self.particles.append(Particle(pos, vel, lf, lf, sz, pcol, kind, gravity=0.8))
        for _ in range(10 if spread else int(12 + 12 * c)):
            d = rand_unit()
            vel = add(mul(d, random.uniform(3.5, 8.5)), mul(forward, 3.0))
            self.particles.append(Particle(pos, vel, 0.26, 0.26, 0.035, bright_u8, "spark", gravity=3.0))

    def explosion(self, pos, size: float = 1.0) -> None:
        """Layered RPG / shell blast: volumetric pyroclastic fireball, double shockwave, shrapnel & billowing smoke."""
        if not hasattr(self, "fireballs"):
            self.fireballs = []
        blast_r = max(1.05, 1.45 * size)
        blast_life = 0.78 + 0.30 * min(size, 2.2)
        self.fireballs.append([(pos[0], pos[1], pos[2]), blast_r, 0.0, blast_life])
        self.flash(add(pos, (0.0, 0.45 * size, 0.0)), (1.0, 0.62, 0.20), 38.0 * min(size, 2.6), 0.20 + 0.06 * size)
        # Double blast ring: hot inner detonation wave + fast outer pressure shockwave
        self.shockwaves.append([(pos[0], pos[1] + 0.03, pos[2]), 0.0, size * 1.15, (255, 175, 75)])
        self.shockwaves.append([(pos[0], pos[1] + 0.06, pos[2]), 0.0, size * 0.68, (255, 235, 175)])
        # Glowing fiery wisps rising around the detonation plume + minimal whisper-thin heat veil
        for _ in range(int(26 * min(size, 2.2))):
            d = rand_unit()
            v = (d[0] * random.uniform(2.2, 6.8) * size, random.uniform(2.0, 7.2) * size,
                 d[2] * random.uniform(2.2, 6.8) * size)
            col = (255, 224, 125) if random.random() < 0.38 else (255, random.randint(95, 165), 28)
            self.particles.append(Particle(add(pos, (0.0, 0.18, 0.0)), v, random.uniform(0.38, 0.74), 0.74,
                                           random.uniform(0.16, 0.30) * size, col, "wisp", grow=0.48 * size))
        for _ in range(int(3 * min(size, 2.0))):
            d = rand_unit()
            v = (d[0] * random.uniform(1.2, 3.0) * size, random.uniform(2.6, 5.8) * size,
                 d[2] * random.uniform(1.2, 3.0) * size)
            self.particles.append(Particle(add(pos, (0.0, 0.35, 0.0)), v, 0.78, 0.78,
                                           random.uniform(0.18, 0.28) * size, (155, 96, 62),
                                           "smoke", grow=0.45 * size))
        # Blazing fiery core embers & streaking high-velocity shrapnel sparks
        for _ in range(int(26 * min(size, 2.2))):
            v = add(mul(rand_unit(), random.uniform(3.0, 9.5) * size), (0.0, random.uniform(1.5, 4.5), 0.0))
            col = (255, 240, 150) if random.random() < 0.4 else (255, random.randint(105, 175), 28)
            self.particles.append(Particle(pos, v, random.uniform(0.32, 0.62), 0.62,
                                           random.uniform(0.055, 0.115) * min(size, 1.6), col, "ember", gravity=5.0))
        for _ in range(int(10 * min(size, 2.0))):
            v = add(mul(rand_unit(), random.uniform(3.5, 8.5) * size), (0.0, random.uniform(1.5, 4.5), 0.0))
            self.particles.append(Particle(pos, v, 0.36, 0.36, 0.06 * min(size, 1.4),
                                           (255, 235, 155), "glitter", gravity=2.2))
        for _ in range(int(18 * min(size, 2.0))):
            v = add(mul(rand_unit(), random.uniform(6.0, 14.0) * size), (0.0, random.uniform(2.0, 6.0), 0.0))
            self.particles.append(Particle(pos, v, 0.42, 0.42, 0.04, (255, 225, 130), "spark", gravity=8.0))
        for _ in range(int(14 * min(size, 2.0))):
            v = add(mul(rand_unit(), random.uniform(3.0, 8.0) * size), (0.0, random.uniform(3.0, 7.5), 0.0))
            self.particles.append(Particle(add(pos, (0.0, 0.12, 0.0)), v, 1.15, 1.15,
                                           random.uniform(0.04, 0.095) * min(size, 1.5),
                                           random.choice([(55, 50, 48), (110, 68, 38), (220, 120, 35)]),
                                           "chunk", gravity=11.5))

    def dragon_arc(self, origin, forward, size: float = 1.0, life: float = 0.45, speed: float = ARC_SPEED) -> None:
        f = norm((forward[0], 0.0, forward[2]))
        self.arcs.append([origin, f, 0.0, life, size, speed])

    def slash_residue(self, center, forward, a0: float, a1: float, r_in: float, r_out: float, h0: float, h1: float,
                      life: float, color=(1.0, 0.85, 0.6), smoke: int = 0, smoke_rgb=(225, 225, 235),
                      glow: float = 1.0) -> None:
        """A cut that lingers (22): a glowing ribbon along the slash arc (a0 -> a1 degrees
        from the facing, + = left, height h0 -> h1) that fades over `life`, with smoke
        drifting off it."""
        f = norm((forward[0], 0.0, forward[2]))
        left = (f[2], 0.0, -f[0])
        cx, _, cz = center
        fx, _, fz = f
        lx, _, lz = left
        n = 24
        pts = []
        tapers = []
        for j in range(n + 1):
            u = j / n
            ang = math.radians(a0 + (a1 - a0) * u)
            ca, sa = math.cos(ang), math.sin(ang)
            dx, dz = fx * ca + lx * sa, fz * ca + lz * sa
            h = h0 + (h1 - h0) * u
            pts.append(((cx + dx * r_out, h, cz + dz * r_out), (cx + dx * r_in, h, cz + dz * r_in)))
            tapers.append(int(255 * _taper(u)))
        verts = tuple(
            (pts[j][0], pts[j + 1][0], pts[j + 1][1], pts[j][1],
             1.0 - j / n, 1.0 - (j + 1) / n, tapers[j], tapers[j + 1])
            for j in range(n)
        )
        self.slashes.append([center, f, a0, a1, r_in, r_out, h0, h1, 0.0, life, color, glow, verts])
        for i in range(smoke):
            u = random.random()
            a = math.radians(a0 + (a1 - a0) * u)
            d = add(mul(f, math.cos(a)), mul(left, math.sin(a)))
            r = r_in + (r_out - r_in) * random.uniform(0.35, 1.0)
            p = (center[0] + d[0] * r, h0 + (h1 - h0) * u + random.uniform(-0.1, 0.1), center[2] + d[2] * r)
            v = (d[0] * random.uniform(0.05, 0.25), random.uniform(0.08, 0.3), d[2] * random.uniform(0.05, 0.25))
            lf = life * random.uniform(0.6, 1.0)
            self.particles.append(Particle(p, v, lf, lf, random.uniform(0.10, 0.20), smoke_rgb, "smoke",
                                           grow=random.uniform(0.05, 0.14)))

    def stab_residue(self, a, b, life: float, color=(1.0, 1.0, 1.0), width: float = 0.14) -> None:
        """A faint spear after-image from a to b that fades out (Horse flurry, 22)."""
        self.stabs.append([a, b, width, 0.0, life, color])

    def shockwave(self, pos) -> None:
        self.shockwaves.append([(pos[0], pos[1] + 0.02, pos[2]), 0.0, 1.0, (200, 170, 130)])
        for _ in range(26):
            d = norm((random.uniform(-1, 1), 0.0, random.uniform(-1, 1)))
            v = add(mul(d, random.uniform(2.0, 5.0)), (0, random.uniform(2.5, 6.0), 0))
            g = random.randint(40, 70)
            self.particles.append(Particle((pos[0], pos[1] + 0.05, pos[2]), v, 1.1, 1.1, random.uniform(0.04, 0.1),
                                           (g + 20, g + 10, g), "chunk", gravity=9.81))
        for _ in range(14):
            d = norm((random.uniform(-1, 1), 0.0, random.uniform(-1, 1)))
            self.particles.append(Particle((pos[0], pos[1] + 0.1, pos[2]), add(mul(d, 2.5), (0, 0.6, 0)), 1.3, 1.3, 0.35,
                                           (110, 95, 80), "smoke", grow=1.0))

    def burn(self, pos, owner: int, life: float = BURN_LIFE, dps: float = BURN_DPS) -> None:
        if any(math.hypot(b.pos[0] - pos[0], b.pos[2] - pos[2]) < 0.7 for b in self.burns):
            return
        by = self._terrain.floor_y(pos[0], pos[2]) if self._terrain is not None else pos[1]
        self.burns.append(BurnDecal((pos[0], by + 0.015, pos[2]), life, owner, dps, life))

    def projectile(self, pos, direction, owner: int, damage: float, kind: str, blast=None,
                   self_hit: bool = False, big: float = 1.0, speed: float = 24.0, life: float = 1.6) -> None:
        if kind == "bolt":
            self.projectiles.append(Projectile(pos, mul(norm(direction), 32.0), owner, damage, (0, 229, 255), "bolt",
                                               life=0.9, radius=0.15))
        elif kind == "wave":
            d = norm((direction[0], 0.0, direction[2]))
            self.projectiles.append(Projectile(pos, mul(d, speed), owner, damage, (255, 190, 70), "wave",
                                               life=life, radius=0.0, big=big))
        else:
            # Flat trajectory: RPG rockets accelerate cleanly out of the tube while staying dead-on the crosshair.
            d_n = norm(direction)
            is_rpg = bool(self_hit)
            init_spd = speed * 0.74 if is_rpg else speed
            self.projectiles.append(Projectile(pos, mul(d_n, init_spd), owner, damage, (255, 145, 38),
                                               "shell", life=life, gravity=0.0, radius=0.25 * big,
                                               blast=blast or (0.0, 0.0, 0.0, 0.0), self_hit=self_hit, big=big,
                                               base_speed=speed, is_rpg=is_rpg))

    def focus_cone(self, start, end) -> None:
        self.cones.append([start, end, 0.0])

    def ghost(self, rig, pos, yaw, tint=(0.0, 0.0, 0.0), life: float = 0.3) -> None:
        self.ghosts.append([rig, pos, yaw, tint, life, 0.0])
        if len(self.ghosts) > 40:
            self.ghosts.pop(0)

    def nuke(self, pos, radius: float) -> None:
        """Cannon ult atomic bomb detonation: blinding nuclear flash, Wilson shock dome, base surge & mushroom cloud."""
        self.nukes.append([(pos[0], pos[1], pos[2]), radius, 0.0])
        self.flash((pos[0], pos[1] + 4.5, pos[2]), (1.0, 0.86, 0.58), 95.0, 0.95)
        # Triple concentric nuclear Mach-stem shockwave rings
        self.shockwaves.append([(pos[0], pos[1] + 0.04, pos[2]), 0.0, radius / 1.9, (255, 245, 210)])
        self.shockwaves.append([(pos[0], pos[1] + 0.08, pos[2]), 0.0, radius / 2.6, (255, 165, 65)])
        self.shockwaves.append([(pos[0], pos[1] + 0.12, pos[2]), 0.0, radius / 3.4, (255, 95, 30)])
        # Ground base-surge radial ash/dust cloud rolling outward across the floor
        for _ in range(32):
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(4.5, 13.5)
            v = (math.cos(ang) * spd, random.uniform(0.2, 2.2), math.sin(ang) * spd)
            g = random.randint(42, 86)
            self.particles.append(Particle(add(pos, (math.cos(ang) * 0.8, 0.35, math.sin(ang) * 0.8)), v,
                                           2.7, 2.7, random.uniform(0.65, 1.15), (g + 24, g + 10, g),
                                           "smoke", grow=1.05))
        # Convective rising stem smoke + nuclear ash billowing high into the mushroom cap
        for _ in range(24):
            ang = random.uniform(0.0, math.tau)
            r0 = random.uniform(0.2, 1.8)
            v = (math.cos(ang) * random.uniform(0.3, 2.0), random.uniform(5.5, 12.5),
                 math.sin(ang) * random.uniform(0.3, 2.0))
            g = random.randint(36, 78)
            self.particles.append(Particle(add(pos, (math.cos(ang) * r0, 0.6, math.sin(ang) * r0)), v,
                                           2.8, 2.8, random.uniform(0.55, 1.00), (g + 28, g + 8, g - 6),
                                           "smoke", grow=0.95))
        # Blazing incandescent nuclear embers & fallout sparks
        for _ in range(52):
            d = norm((random.uniform(-1, 1), random.uniform(0.15, 1.3), random.uniform(-1, 1)))
            col = (255, 245, 190) if random.random() < 0.3 else (255, random.randint(95, 180), 30)
            self.particles.append(Particle(add(pos, (0, 1.2, 0)), mul(d, random.uniform(7.0, 20.0)),
                                           random.uniform(1.0, 1.8), 1.8, random.uniform(0.09, 0.17),
                                           col, "ember", gravity=6.5))
        for _ in range(32):
            d = norm((random.uniform(-1, 1), random.uniform(0.2, 1.1), random.uniform(-1, 1)))
            self.particles.append(Particle(add(pos, (0, 0.8, 0)), mul(d, random.uniform(9.0, 22.0)),
                                           0.95, 0.95, 0.06, (255, 235, 150), "spark", gravity=9.0))

    def pickup(self, pos, color) -> None:
        """Pickup feedback (19.6): a ring of glow and plus signs floating upward."""
        self.shockwaves.append([(pos[0], pos[1] + 0.05, pos[2]), 0.0, 0.45, color])
        self.flash(add(pos, (0, 1.0, 0)), tuple(c / 255 for c in color), 14.0, 0.4)
        for _ in range(16):
            p = add(pos, (random.uniform(-0.6, 0.6), random.uniform(0.2, 1.6), random.uniform(-0.6, 0.6)))
            self.particles.append(Particle(p, (0, random.uniform(0.6, 1.3), 0), 1.2, 1.2, 0.11, color, "plus"))

    def materialize(self, pos, color) -> None:
        """Spawn ring and ember burst as a piece materializes into a fighter."""
        self.shockwaves.append([(pos[0], pos[1] + 0.05, pos[2]), 0.0, 0.55, color])
        self.flash(add(pos, (0, 1.0, 0)), tuple(c / 255 for c in color), 16.0, 0.45)
        for _ in range(24):
            ang = random.uniform(0.0, math.tau)
            r = random.uniform(0.15, 0.75)
            p = add(pos, (math.cos(ang) * r, random.uniform(0.1, 1.4), math.sin(ang) * r))
            v = (math.cos(ang) * random.uniform(0.4, 1.4), random.uniform(1.0, 2.6), math.sin(ang) * random.uniform(0.4, 1.4))
            self.particles.append(Particle(p, v, 0.9, 0.9, random.uniform(0.05, 0.09), color, "ember", gravity=-0.6))

    def gale(self, world_pos) -> None:
        self.gales.append([world_pos, 0.0])

    def water_splash(self, pos, strength: float = 1.0) -> None:
        """Emit upward water spray droplets at (x, y, z) on water entry / impact."""
        n = max(4, min(28, int(8 + 14 * strength)))
        for _ in range(n):
            ang = random.uniform(0.0, 2.0 * math.pi)
            out = random.uniform(0.5, 2.4) * (0.6 + 0.4 * strength)
            vy = random.uniform(1.8, 4.8) * (0.55 + 0.45 * strength)
            life = random.uniform(0.35, 0.75)
            col = (random.randint(150, 215), random.randint(220, 248), 255)
            self.particles.append(Particle(
                (pos[0] + math.cos(ang) * 0.12, pos[1] + 0.05, pos[2] + math.sin(ang) * 0.12),
                (math.cos(ang) * out, vy, math.sin(ang) * out),
                life, life, random.uniform(0.035, 0.075), col, "droplet", gravity=11.0,
            ))

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float, terrain=None) -> None:
        self.time += dt
        self._terrain = terrain
        smoke_drag = math.exp(-dt * 2.0)
        smoke_lift = 0.6 * dt
        for p in self.particles:
            p.life -= dt
            vx, vy, vz = p.vel
            vy -= p.gravity * dt
            kind = p.kind
            if kind == "smoke":
                vx *= smoke_drag
                vy = vy * smoke_drag + smoke_lift
                vz *= smoke_drag
            px = p.pos[0] + vx * dt
            py = p.pos[1] + vy * dt
            pz = p.pos[2] + vz * dt
            if kind == "blood" and py < 0.02 and vy < 0.0:
                py = 0.02
                vx = vy = vz = 0.0
                p.gravity = 0.0   # splat
                if p.life > 0.22:
                    p.life = 0.22
            elif kind == "chunk" and py < 0.03:
                py = 0.03
                vx *= 0.5
                vy *= -0.3
                vz *= 0.5
            p.vel = (vx, vy, vz)
            p.pos = (px, py, pz)
            p.size += p.grow * dt
        self.particles = [p for p in self.particles if p.life > 0]
        if len(self.particles) > MAX_PARTICLES:          # worst-case ult moments stay cheap
            self.particles = self.particles[-MAX_PARTICLES:]
        steel_sparks = getattr(self, "steel_sparks", None)
        if steel_sparks:
            drag = math.exp(-dt * 2.4)
            alive_sparks = []
            for p in steel_sparks:
                p.life -= dt
                if p.life <= 0.0:
                    continue
                vx = p.vel[0] * drag
                vy = p.vel[1] - p.gravity * dt
                vz = p.vel[2] * drag
                px = p.pos[0] + vx * dt
                py = p.pos[1] + vy * dt
                pz = p.pos[2] + vz * dt
                floor_y = terrain.surface_y(px, pz) if terrain is not None else 0.0
                if py < floor_y + 0.025 and vy < 0.0:
                    py = floor_y + 0.025
                    vy = -vy * 0.42
                    vx *= 0.74
                    vz *= 0.74
                p.vel = (vx, vy, vz)
                p.pos = (px, py, pz)
                alive_sparks.append(p)
            self.steel_sparks = alive_sparks[-160:] if len(alive_sparks) > 160 else alive_sparks
        for g in self.ghosts:
            g[5] += dt
        self.ghosts = [g for g in self.ghosts if g[5] < g[4]]
        for n in self.nukes:
            n[2] += dt
        self.nukes = [n for n in self.nukes if n[2] < 5.2]
        fireballs = getattr(self, "fireballs", None)
        if fireballs:
            for fb in fireballs:
                fb[2] += dt
            self.fireballs = [fb for fb in fireballs if fb[2] < fb[3]]
        for b in self.bow_bursts:
            b[1] += dt
        self.bow_bursts = [b for b in self.bow_bursts if b[1] < b[2]]
        for e in self.sparks:
            e[1] += dt
        self.sparks = [e for e in self.sparks if e[1] < 0.28]
        for lst, limit in ((self.cones, 0.6), (self.gales, 0.4)):
            for e in lst:
                e[-1] += dt
            lst[:] = [e for e in lst if e[-1] < limit]
        for e in self.shockwaves:
            e[1] += dt
        self.shockwaves = [e for e in self.shockwaves if e[1] < 0.6]
        for a in self.arcs:
            a[2] += dt
        self.arcs = [a for a in self.arcs if a[2] < a[3]]
        for sl in self.slashes:
            sl[8] += dt
        self.slashes = [sl for sl in self.slashes if sl[8] < sl[9]]
        for st in self.stabs:
            st[3] += dt
        self.stabs = [st for st in self.stabs if st[3] < st[4]]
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
            if pr_.done:
                continue
            pr_.age += dt
            pr_.trail.appendleft(pr_.pos)
            if pr_.kind == "shell" and pr_.is_rpg and pr_.age < 0.22:
                # RPG rocket motor ignition acceleration along the exact aim line
                u_acc = min(1.0, pr_.age / 0.15)
                want_spd = pr_.base_speed * (0.74 + 0.44 * (1.0 - (1.0 - u_acc) ** 2))
                pr_.vel = mul(norm(pr_.vel), want_spd)
            pr_.vel = (pr_.vel[0], pr_.vel[1] - pr_.gravity * dt, pr_.vel[2])
            pr_.pos = add(pr_.pos, mul(pr_.vel, dt))
            pr_.life -= dt
            if pr_.kind == "shell":
                d_s = norm(pr_.vel)
                tail_p = sub(pr_.pos, mul(d_s, 0.52 * pr_.big))
                # Sleek glowing emissive rocket exhaust wisps + delicate warm heat-haze trail
                for _ in range(2):
                    drift = (random.uniform(-0.45, 0.45), random.uniform(0.15, 0.60), random.uniform(-0.45, 0.45))
                    off_t = sub(tail_p, mul(d_s, random.uniform(0.0, 0.38) * pr_.big))
                    wcol = (255, 215, 115) if random.random() < 0.4 else (255, random.randint(105, 168), 32)
                    self.particles.append(Particle(off_t, add(mul(d_s, -2.8), drift),
                                                   0.36, 0.36, random.uniform(0.08, 0.15) * pr_.big,
                                                   wcol, "wisp", grow=0.28 * pr_.big))
                if random.random() < 0.50:
                    drift = (random.uniform(-0.35, 0.35), random.uniform(0.25, 0.65), random.uniform(-0.35, 0.35))
                    self.particles.append(Particle(tail_p, add(mul(d_s, -1.6), drift),
                                                   0.52, 0.52, random.uniform(0.09, 0.14) * pr_.big,
                                                   (190, 138, 96), "smoke", grow=0.35 * pr_.big))
                for _ in range(2):
                    ev = add(mul(d_s, -random.uniform(4.8, 9.5)), mul(rand_unit(), 1.1 * pr_.big))
                    ecol = (255, 244, 180) if random.random() < 0.4 else (255, random.randint(115, 185), 32)
                    self.particles.append(Particle(tail_p, ev, 0.20, 0.20,
                                                   random.uniform(0.04, 0.075) * pr_.big, ecol, "ember"))
                if random.random() < 0.65:
                    sv = add(mul(d_s, -random.uniform(6.5, 12.0)), mul(rand_unit(), 1.6 * pr_.big))
                    self.particles.append(Particle(tail_p, sv, 0.17, 0.17, 0.032 * pr_.big,
                                                   (255, 225, 125), "spark", gravity=2.6))
                floor_y = terrain.surface_y(pr_.pos[0], pr_.pos[2]) if terrain is not None else 0.0
                wy = terrain.water_level(pr_.pos[0], pr_.pos[2]) if terrain is not None else None
                hit_y = max(floor_y, wy) if wy is not None else floor_y
                if pr_.pos[1] <= hit_y + 0.02 or pr_.life <= 0.0 or max(abs(pr_.pos[0]), abs(pr_.pos[2])) > 16.0:
                    pr_.pos = (pr_.pos[0], max(hit_y + 0.02, pr_.pos[1]), pr_.pos[2])
                    pr_.done = True               # the combat engine detonates it (17.5)
            elif pr_.kind == "wave" and random.random() < 0.8:
                side = (pr_.vel[2], 0.0, -pr_.vel[0])
                off = mul(norm(side), random.uniform(-1.6, 1.6) * pr_.big)
                self.particles.append(Particle(add(pr_.pos, off), (0, 0.8, 0), 0.35, 0.35, 0.07,
                                               (255, random.randint(140, 220), 60), "ember"))
        self.projectiles = [p for p in self.projectiles
                            if p.kind == "shell" or (
                                p.life > 0 and p.pos[1] > (terrain.surface_y(p.pos[0], p.pos[2]) if terrain is not None else 0.0) - 0.1
                            )]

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
        C.rlDisableBackfaceCulling()
        C.rlDisableDepthMask()

        self._draw_burns()
        self._draw_shockwaves()
        self._draw_cones()
        # Alpha-blended pyroclastic smoke/fireballs & towering atomic mushroom clouds first
        C.BeginBlendMode(C.BLEND_ALPHA)
        self._draw_particles(right, up, additive=False)
        self._draw_fireballs(right, up)
        self._draw_nukes_alpha(right, up)
        C.EndBlendMode()
        # Additive incandescent cores, Wilson pressure domes, weapon trails, rocket flames & sparks
        C.BeginBlendMode(C.BLEND_ADDITIVE)
        self._draw_nukes_glow(right, up)
        self._draw_trails()
        self._draw_slashes()
        self._draw_stabs(up)
        self._draw_arcs()
        self._draw_projectiles(fwd, up)
        self._draw_particles(right, up, additive=True)
        self._draw_steel_sparks(cam_pos)
        self._draw_sparks(right, up)
        self._draw_bow_sigils_and_bursts(right, up)
        C.EndBlendMode()
        C.rlDrawRenderBatchActive()
        C.rlEnableDepthMask()
        C.rlEnableBackfaceCulling()

    def _quad(self, a, b, c, d, uv=((0, 0), (1, 0), (1, 1), (0, 1)), color=(255, 255, 255, 255)) -> None:
        C.rlColor4ub(*color)
        for p, t in zip((a, b, c, d), uv):
            C.rlTexCoord2f(*t)
            C.rlVertex3f(*p)

    def _draw_trails(self) -> None:
        for key, tr in self.trails.items():
            s = list(tr.samples)
            if len(s) < 2:
                continue
            color = key[2] if len(key) > 2 else (1.0, 0.8, 0.5)
            self.trail_sh.set_vec("u_trailColor", color)
            self.trail_sh.set_vec("u_tailColor", (0.0, 0.0, 0.0))
            self.trail_sh.set_float("u_intensity", 1.0)
            C.BeginShaderMode(self.trail_sh.shader)
            C.rlBegin(rl.RL_QUADS)
            n = len(s) - 1
            for i in range(n):
                (t0, b0), (t1, b1) = s[i], s[i + 1]
                x0, x1 = i / n, (i + 1) / n
                self._quad(t0, t1, b1, b0, ((x0, 0), (x1, 0), (x1, 1), (x0, 1)))
            C.rlEnd()
            C.EndShaderMode()

    def _draw_slashes(self) -> None:
        """Residue ribbons: brightest at the end of the sweep, thinning toward its start,
        flaring briefly then fading out over their life."""
        if not self.slashes:
            return
        rlColor4ub = C.rlColor4ub
        rlTexCoord2f = C.rlTexCoord2f
        rlVertex3f = C.rlVertex3f
        for sl in self.slashes:
            age, life, color, gain, verts = sl[8], sl[9], sl[10], sl[11], sl[12]
            t = age / life
            glow = (1.0 - t) ** 1.4 * (1.0 + 1.5 * max(0.0, 0.12 - age) / 0.12)
            self.trail_sh.set_vec("u_trailColor", color)
            self.trail_sh.set_vec("u_tailColor", (0.0, 0.0, 0.0))
            self.trail_sh.set_float("u_intensity", 0.9 * glow * gain)
            C.BeginShaderMode(self.trail_sh.shader)
            C.rlBegin(rl.RL_QUADS)
            for o0, o1, i1, i0, x0, x1, ab0, ab1 in verts:
                rlColor4ub(255, 255, 255, ab0)
                rlTexCoord2f(x0, 0.0)
                rlVertex3f(o0[0], o0[1], o0[2])
                rlColor4ub(255, 255, 255, ab1)
                rlTexCoord2f(x1, 0.0)
                rlVertex3f(o1[0], o1[1], o1[2])
                rlTexCoord2f(x1, 1.0)
                rlVertex3f(i1[0], i1[1], i1[2])
                rlColor4ub(255, 255, 255, ab0)
                rlTexCoord2f(x0, 1.0)
                rlVertex3f(i0[0], i0[1], i0[2])
            C.rlEnd()
            C.EndShaderMode()

    def _draw_stabs(self, up) -> None:
        self.trail_sh.set_vec("u_tailColor", (0.0, 0.0, 0.0))
        for a, b, width, age, life, color in self.stabs:
            t = age / life
            self.trail_sh.set_vec("u_trailColor", color)
            self.trail_sh.set_float("u_intensity", 0.45 * (1.0 - t) ** 1.5)
            d = norm(sub(b, a))
            side = norm(cross(d, up))
            if length(side) < 1e-4:
                side = (1.0, 0.0, 0.0)
            w = mul(side, width * (1.0 + 0.6 * t))
            C.BeginShaderMode(self.trail_sh.shader)
            C.rlBegin(rl.RL_QUADS)
            n = 8
            for j in range(n):
                u0, u1 = j / n, (j + 1) / n
                p0, p1 = add(a, mul(sub(b, a), u0)), add(a, mul(sub(b, a), u1))
                al0, al1 = min(1.0, u0 * 4.0) * _taper(u0), min(1.0, u1 * 4.0) * _taper(u1)
                for (p, uv, al) in ((add(p0, w), (1.0 - u0, 0), al0), (add(p1, w), (1.0 - u1, 0), al1),
                                    (sub(p1, w), (1.0 - u1, 1), al1), (sub(p0, w), (1.0 - u0, 1), al0)):
                    C.rlColor4ub(255, 255, 255, int(255 * al))
                    C.rlTexCoord2f(*uv)
                    C.rlVertex3f(*p)
            C.rlEnd()
            C.EndShaderMode()

    def _billboard(self, center, right, up, size, color=(255, 255, 255, 255)) -> None:
        r, u = mul(right, size), mul(up, size)
        self._quad(sub(sub(center, r), u), add(sub(center, u), r), add(add(center, r), u), sub(add(center, u), r),
                   color=color)

    def _draw_steel_sparks(self, cam_pos) -> None:
        """Render velocity-aligned 3D incandescent steel spark filaments with physical blackbody cooling
        (blazing white-hot -> molten gold-yellow -> deep forged orange-amber)."""
        sparks = getattr(self, "steel_sparks", None)
        if not sparks:
            return
        rlColor4ub = C.rlColor4ub
        rlVertex3f = C.rlVertex3f
        cx, cy, cz = cam_pos
        C.rlBegin(rl.RL_QUADS)
        for p in sparks:
            t = max(0.0, min(1.0, p.life / max(1e-4, p.max_life)))
            vx, vy, vz = p.vel
            spd = math.sqrt(vx * vx + vy * vy + vz * vz)
            if spd < 0.15:
                continue
            # Streak length scales physically with speed (fast sparks stretch into razor-thin burning needles)
            tail_dt = min(0.064, 0.024 + 0.0030 * spd) * (0.55 + 0.45 * t)
            hx, hy, hz = p.pos
            tx, ty, tz = hx - vx * tail_dt, hy - vy * tail_dt, hz - vz * tail_dt
            # Camera-facing perpendicular side vector for the 3D ribbon filament
            dx, dy, dz = hx - tx, hy - ty, hz - tz
            ex, ey, ez = cx - hx, cy - hy, cz - hz
            sx = dy * ez - dz * ey
            sy = dz * ex - dx * ez
            sz = dx * ey - dy * ex
            sl = math.sqrt(sx * sx + sy * sy + sz * sz)
            if sl < 1e-5:
                continue
            w = max(0.0035, p.size * (0.60 + 0.55 * t)) / sl
            sx, sy, sz = sx * w, sy * w, sz * w

            # Physical blackbody cooling curve: white-hot (t~1) -> bright gold (t~0.6) -> molten orange (t~0.2)
            base_c = p.color
            if base_c[2] > 240 and base_c[0] < 230:
                # Subtle cool prismatic glint filament
                hr, hg, hb = 235, 252, 255
                tr, tg, tb = 110, 220, 255
            else:
                hr = 255
                hg = int(125 + 130 * (t ** 0.65))
                hb = int(32 + 218 * (t ** 1.6))
                tr = 255
                tg = int(75 + 115 * (t ** 0.9))
                tb = int(12 + 85 * (t ** 2.0))
            ha = int(255 * min(1.0, t * 1.9))
            ta = int(35 * (t * t))

            rlColor4ub(hr, hg, hb, ha)
            rlVertex3f(hx + sx, hy + sy, hz + sz)
            rlVertex3f(hx - sx, hy - sy, hz - sz)
            rlColor4ub(tr, tg, tb, ta)
            rlVertex3f(tx - sx * 0.18, ty - sy * 0.18, tz - sz * 0.18)
            rlVertex3f(tx + sx * 0.18, ty + sy * 0.18, tz + sz * 0.18)
        C.rlEnd()

    def _draw_sparks(self, right, up) -> None:
        for entry in self.sparks:
            pos, age = entry[0], entry[1]
            col = entry[2] if len(entry) > 2 else (1.5, 1.3, 0.8)
            sz = entry[3] if len(entry) > 3 else 1.25
            self.spark_sh.set_float("u_flashAge", age)
            self.spark_sh.set_vec("u_sparkColor", col)
            C.BeginShaderMode(self.spark_sh.shader)
            C.rlBegin(rl.RL_QUADS)
            self._billboard(pos, right, up, sz)
            C.rlEnd()
            C.EndShaderMode()

    def _draw_bow_sigils_and_bursts(self, right, up) -> None:
        """Draw fade-in shrinking ring -> radiant 6-petal emblem, full-charge ring, & release explosions."""
        if not self.bow_sigils and not self.bow_bursts:
            return
        sh = self.bow_sigil_sh
        sh.set_float("u_time", self.time)
        if self.bow_sigils:
            sh.set_int("u_mode", 0)
            for pos, chg, full_t, col_f, size in self.bow_sigils:
                sh.set_float("u_charge", chg)
                sh.set_float("u_fullTime", full_t)
                sh.set_vec("u_color", col_f)
                C.BeginShaderMode(sh.shader)
                C.rlBegin(rl.RL_QUADS)
                self._billboard(pos, right, up, size)
                C.rlEnd()
                C.EndShaderMode()
            # Crisp expanding shock ring that sweeps outward and fades quickly on hitting 100% charge
            sh.set_int("u_mode", 2)
            sh.set_float("u_fullTime", 0.0)
            for pos, chg, full_t, col_f, size in self.bow_sigils:
                if chg >= 0.99 and 0.0 <= full_t < 0.24:
                    sh.set_float("u_charge", full_t / 0.24)
                    sh.set_vec("u_color", col_f)
                    C.BeginShaderMode(sh.shader)
                    C.rlBegin(rl.RL_QUADS)
                    self._billboard(pos, right, up, size * 1.95)
                    C.rlEnd()
                    C.EndShaderMode()
        if self.bow_bursts:
            sh.set_int("u_mode", 1)
            sh.set_float("u_fullTime", 0.0)
            for pos, age, life, col_f, max_size in self.bow_bursts:
                u = max(0.0, min(1.0, age / max(1e-3, life)))
                sh.set_float("u_charge", u)
                sh.set_vec("u_color", col_f)
                C.BeginShaderMode(sh.shader)
                C.rlBegin(rl.RL_QUADS)
                self._billboard(pos, right, up, max_size)
                C.rlEnd()
                C.EndShaderMode()

    def _draw_particles(self, right, up, additive: bool) -> None:
        particles = self.particles
        if not particles:
            return
        rx, ry, rz = right
        ux, uy, uz = up
        ru_x, ru_y, ru_z = rx + ux, ry + uy, rz + uz
        rmu_x, rmu_y, rmu_z = rx - ux, ry - uy, rz - uz
        rlColor4ub = C.rlColor4ub
        rlTexCoord2f = C.rlTexCoord2f
        rlVertex3f = C.rlVertex3f

        self.soft_sh.set_float("u_time", self.time)
        self.soft_sh.set_int("u_wispy", 1)
        C.BeginShaderMode(self.soft_sh.shader)
        C.rlSetTexture(self.noise_tex.id)
        C.rlBegin(rl.RL_QUADS)
        if additive:
            for p in particles:
                kind = p.kind
                if kind == "ember":
                    s = p.size
                    a = int(max(0.0, min(255.0, 255.0 * (p.life / p.max_life))))
                elif kind == "wisp":
                    t = p.life / p.max_life
                    s = p.size * 1.15
                    a = int(max(0.0, min(255.0, 185.0 * (t ** 0.85))))
                elif kind == "blood":
                    s = p.size * 2.2
                    a = int(max(0.0, min(255.0, 70.0 * (p.life / p.max_life))))
                else:
                    continue
                px, py, pz = p.pos
                cr, cg, cb = p.color[0], p.color[1], p.color[2]
                rlColor4ub(int(cr), int(cg), int(cb), a)
                rlTexCoord2f(0.0, 0.0)
                rlVertex3f(px - ru_x * s, py - ru_y * s, pz - ru_z * s)
                rlTexCoord2f(1.0, 0.0)
                rlVertex3f(px + rmu_x * s, py + rmu_y * s, pz + rmu_z * s)
                rlTexCoord2f(1.0, 1.0)
                rlVertex3f(px + ru_x * s, py + ru_y * s, pz + ru_z * s)
                rlTexCoord2f(0.0, 1.0)
                rlVertex3f(px - rmu_x * s, py - rmu_y * s, pz - rmu_z * s)
        else:
            for p in particles:
                kind = p.kind
                if kind == "smoke":
                    t = p.life / p.max_life
                    a = int(max(0.0, min(255.0, 82.0 * (t ** 1.15))))
                elif kind == "droplet":
                    t = p.life / p.max_life
                    a = int(max(0.0, min(255.0, 210.0 * (1.0 if t * 1.5 > 1.0 else t * 1.5))))
                elif kind == "blood":
                    t = p.life / p.max_life
                    a = int(max(0.0, min(255.0, 235.0 * (1.0 if t * 1.6 > 1.0 else t * 1.6))))
                else:
                    continue
                s = p.size
                px, py, pz = p.pos
                cr, cg, cb = p.color[0], p.color[1], p.color[2]
                rlColor4ub(int(cr), int(cg), int(cb), a)
                rlTexCoord2f(0.0, 0.0)
                rlVertex3f(px - ru_x * s, py - ru_y * s, pz - ru_z * s)
                rlTexCoord2f(1.0, 0.0)
                rlVertex3f(px + rmu_x * s, py + rmu_y * s, pz + rmu_z * s)
                rlTexCoord2f(1.0, 1.0)
                rlVertex3f(px + ru_x * s, py + ru_y * s, pz + ru_z * s)
                rlTexCoord2f(0.0, 1.0)
                rlVertex3f(px - rmu_x * s, py - rmu_y * s, pz - rmu_z * s)
        C.rlEnd()
        C.rlSetTexture(0)
        C.EndShaderMode()

        if additive:
            C.rlBegin(rl.RL_QUADS)
            for p in particles:
                kind = p.kind
                if kind == "plus":                  # floating plus signs (pickups, boost)
                    t = p.life / p.max_life
                    s = p.size
                    col = _c(p.color, 255 * min(1.0, t * 2.0))
                    c = p.pos
                    self._quad(add(sub(c, mul(right, s)), mul(up, s * 0.28)), add(add(c, mul(right, s)), mul(up, s * 0.28)),
                               sub(add(c, mul(right, s)), mul(up, s * 0.28)), sub(sub(c, mul(right, s)), mul(up, s * 0.28)),
                               color=col)
                    self._quad(add(sub(c, mul(right, s * 0.28)), mul(up, s)), add(add(c, mul(right, s * 0.28)), mul(up, s)),
                               sub(add(c, mul(right, s * 0.28)), mul(up, s)), sub(sub(c, mul(right, s * 0.28)), mul(up, s)),
                               color=col)
                elif kind == "glitter":             # twinkling four-point stars (stun, dissolve)
                    t = p.life / p.max_life
                    tw = 0.5 + 0.5 * math.sin(self.time * 30.0 + p.pos[0] * 50.0)
                    s = p.size * (0.6 + tw)
                    col = _c(p.color, 255 * t * (0.4 + 0.6 * tw))
                    c = p.pos
                    self._quad(sub(c, mul(right, s * 2)), add(c, mul(up, s * 0.25)), add(c, mul(right, s * 2)),
                               sub(c, mul(up, s * 0.25)), color=col)
                    self._quad(sub(c, mul(up, s * 2)), add(c, mul(right, s * 0.25)), add(c, mul(up, s * 2)),
                               sub(c, mul(right, s * 0.25)), color=col)
            C.rlEnd()
            for p in particles:
                if p.kind == "spark":
                    tail = (p.pos[0] - p.vel[0] * 0.025, p.pos[1] - p.vel[1] * 0.025, p.pos[2] - p.vel[2] * 0.025)
                    C.DrawLine3D(p.pos, tail, _c(p.color, 255 * p.life / p.max_life))
        else:
            for p in particles:
                if p.kind == "chunk":
                    C.DrawCube(p.pos, p.size, p.size, p.size, _c(p.color))

    def _draw_burns(self) -> None:
        if not self.burns:
            return
        self.burn_sh.set_float("u_time", self.time)
        ter = self._terrain
        has_terrain = ter is not None and (ter.height_fn is not None or ter.boxes or ter.water_fn is not None)
        ter_key = (id(ter), getattr(ter, "version", 0), len(ter.boxes)) if has_terrain else None
        for b in self.burns:
            self.burn_sh.set_float("u_lifeTime", 3.0 * b.life / max(b.max_life, 1e-3))   # shader fades over 3 s
            self.burn_sh.set_float("u_seed", (math.sin(b.pos[0] * 12.9898 + b.pos[2] * 78.233) * 43758.5453) % 1.0)
            C.BeginShaderMode(self.burn_sh.shader)
            C.rlSetTexture(self.noise_tex.id)
            C.rlBegin(rl.RL_QUADS)
            x, y, z = b.pos
            R = b.radius
            if not has_terrain:
                self._quad((x - R, y, z - R), (x - R, y, z + R), (x + R, y, z + R), (x + R, y, z - R))
            else:
                n = 4
                inv_n = 1.0 / n
                if b._grid_key != ter_key or b._grid_verts is None:
                    step = (2.0 * R) / n
                    b._grid_verts = [
                        [
                            (
                                x - R + i * step,
                                ter.decal_y(x - R + i * step, z - R + j * step, sample_r=0.25, lift=0.04),
                                z - R + j * step,
                            )
                            for j in range(n + 1)
                        ]
                        for i in range(n + 1)
                    ]
                    b._grid_key = ter_key
                verts = b._grid_verts
                for i in range(n):
                    u0, u1 = i * inv_n, (i + 1) * inv_n
                    for j in range(n):
                        v0, v1 = j * inv_n, (j + 1) * inv_n
                        self._quad(
                            verts[i][j], verts[i][j + 1], verts[i + 1][j + 1], verts[i + 1][j],
                            ((u0, v0), (u0, v1), (u1, v1), (u1, v0)),
                        )
            C.rlEnd()
            C.EndShaderMode()
        C.rlSetTexture(0)

    def _crescent(self, center, f, r_out: float, depth: float, life: float) -> None:
        side = (f[2], 0.0, -f[0])
        self.arc_sh.set_float("u_life", life)
        C.BeginShaderMode(self.arc_sh.shader)
        C.rlBegin(rl.RL_QUADS)
        n = 18
        for j in range(n):
            a0 = math.radians(-65 + 130 * j / n)
            a1 = math.radians(-65 + 130 * (j + 1) / n)
            d0 = add(mul(f, math.cos(a0)), mul(side, math.sin(a0)))
            d1 = add(mul(f, math.cos(a1)), mul(side, math.sin(a1)))
            # crescent: outer edge bows forward around the moving centre
            o0, o1 = add(center, mul(d0, r_out)), add(center, mul(d1, r_out))
            i0, i1 = sub(o0, mul(f, depth)), sub(o1, mul(f, depth))
            self._quad(i0, i1, o1, o0, ((j / n, 0), ((j + 1) / n, 0), ((j + 1) / n, 1), (j / n, 1)))
        C.rlEnd()
        C.EndShaderMode()

    def _draw_arcs(self) -> None:
        self.arc_sh.set_float("u_time", self.time)
        self.arc_sh.set_vec("u_arcColor", (0.0, 0.0, 0.0))
        for origin, f, age, life, size, speed in self.arcs:
            center = add(origin, mul(f, speed * age))
            r_out = (1.0 + 2.2 * (age / life)) * size
            self._crescent(center, f, r_out * 0.35, 0.35 * size, 1.0 - age / life)

    def _draw_shockwaves(self) -> None:
        if not self.shockwaves:
            return
        ter = self._terrain
        has_terrain = ter is not None and (ter.height_fn is not None or ter.boxes or ter.water_fn is not None)
        decal_fast = getattr(ter, "decal_y_fast", None) if has_terrain else None
        decal_slow = ter.decal_y if has_terrain else None
        rlColor4ub = C.rlColor4ub
        rlVertex3f = C.rlVertex3f
        sin = math.sin
        pi = math.pi
        cs_list = _SHOCKWAVE_CS
        n = _SHOCKWAVE_SEGS
        C.rlBegin(rl.RL_QUADS)
        for pos, age, size, rgb in self.shockwaves:
            t = age / 0.6
            R = (0.4 + 4.0 * t) * size
            r_in = R - (0.5 * (1.0 - t) + 0.1) * size
            a = int(max(0.0, min(255.0, 200.0 * (1.0 - t))))
            rlColor4ub(int(rgb[0]), int(rgb[1]), int(rgb[2]), a)
            lift = 0.15 * sin(t * pi)
            px, base_y, pz = pos[0], pos[1], pos[2]
            if has_terrain:
                ring = []
                if decal_fast is not None:
                    for c, s in cs_list:
                        ix, iz = px + c * r_in, pz + s * r_in
                        ox, oz = px + c * R, pz + s * R
                        yi = decal_fast(ix, iz, 0.035)
                        if base_y > yi:
                            yi = base_y
                        yo = decal_fast(ox, oz, 0.035)
                        if base_y > yo:
                            yo = base_y
                        ring.append((ix, yi, iz, ox, yo + lift, oz))
                else:
                    for c, s in cs_list:
                        ix, iz = px + c * r_in, pz + s * r_in
                        ox, oz = px + c * R, pz + s * R
                        yi = decal_slow(ix, iz, sample_r=0.20, lift=0.035)
                        if base_y > yi:
                            yi = base_y
                        yo = decal_slow(ox, oz, sample_r=0.20, lift=0.035)
                        if base_y > yo:
                            yo = base_y
                        ring.append((ix, yi, iz, ox, yo + lift, oz))
            else:
                yi = 0.03 if base_y < 0.03 else base_y
                yo = yi + lift
                ring = [(px + c * r_in, yi, pz + s * r_in, px + c * R, yo, pz + s * R) for c, s in cs_list]
            for j in range(n):
                v0 = ring[j]
                v1 = ring[(j + 1) % n]
                rlVertex3f(v0[0], v0[1], v0[2])
                rlVertex3f(v1[0], v1[1], v1[2])
                rlVertex3f(v1[3], v1[4], v1[5])
                rlVertex3f(v0[3], v0[4], v0[5])
        C.rlEnd()

    def _draw_cones(self) -> None:
        C.BeginBlendMode(C.BLEND_ADDITIVE)
        for start, end, age in self.cones:
            t = age / 0.6
            a = 120 * (1.0 - t)
            C.DrawCylinderEx(start, end, 0.02, 0.45, 20, _c((255, 240, 200), a * 0.5))
            C.DrawCylinderEx(start, end, 0.01, 0.18, 12, _c((255, 255, 230), a))
            pulse = 0.25 + 0.08 * math.sin(age * 30)
            C.DrawCircle3D(end, pulse, norm(sub(start, end)), 0.0, _c((255, 230, 120), 255 * (1 - t)))
            C.DrawSphere(end, 0.05, _c((255, 255, 220), 255 * (1 - t)))
        C.EndBlendMode()

    def draw_ribbon_trail(self, pts, width: float, color, fwd=(0.0, 0.0, 1.0), intensity: float = 1.65,
                          tail_color=(0.0, 0.0, 0.0)) -> None:
        """Render a thick, tapered, glowy 3D chromatic trail along pts[0=head..n=tail]."""
        if len(pts) < 2:
            return
        self.trail_sh.set_vec("u_trailColor", color)
        self.trail_sh.set_vec("u_tailColor", tail_color)
        self.trail_sh.set_float("u_intensity", intensity)
        n = len(pts) - 1
        sides = []
        for i in range(len(pts)):
            a = pts[max(0, i - 1)]
            b = pts[min(n, i + 1)]
            t = sub(b, a)
            s = cross(t, fwd)
            if length(s) < 1e-4:
                s = cross(t, (0.0, 1.0, 0.0))
            if length(s) < 1e-4:
                s = (1.0, 0.0, 0.0)
            s = norm(s)
            u = i / n
            w = width * (1.0 - 0.72 * u)
            sides.append(mul(s, w))
        C.BeginShaderMode(self.trail_sh.shader)
        C.rlBegin(rl.RL_QUADS)
        for i in range(n):
            p0, p1 = pts[i], pts[i + 1]
            s0, s1 = sides[i], sides[i + 1]
            x0, x1 = i / n, (i + 1) / n
            a0, a1 = (1.0 - x0 * 0.4), (1.0 - x1 * 0.4)
            for p, uv, al in ((add(p0, s0), (x0, 0), a0), (add(p1, s1), (x1, 0), a1),
                              (sub(p1, s1), (x1, 1), a1), (sub(p0, s0), (x0, 1), a0)):
                C.rlColor4ub(255, 255, 255, int(255 * al))
                C.rlTexCoord2f(*uv)
                C.rlVertex3f(*p)
        C.rlEnd()
        C.EndShaderMode()

    def _draw_projectiles(self, fwd=(0.0, 0.0, 1.0), up=(0.0, 1.0, 0.0)) -> None:
        for p in self.projectiles:
            col_f = (p.color[0] / 255.0, p.color[1] / 255.0, p.color[2] / 255.0)
            tail_f = (min(1.0, col_f[0] * 0.45 + 0.55), min(1.0, col_f[1] * 0.35 + 0.15), min(1.0, col_f[2] * 0.5 + 0.45))
            pts = [p.pos] + list(p.trail) if not p.done else list(p.trail)
            w = (0.12 if p.kind == "bolt" else 0.15) * p.big
            self.draw_ribbon_trail(pts, w, col_f, fwd, intensity=1.18 * p.big, tail_color=tail_f)
            if p.kind == "bolt":
                d = norm(p.vel)
                tail = sub(p.pos, mul(d, 0.45 * p.big))
                C.DrawCylinderEx(tail, p.pos, 0.022 * p.big, 0.034 * p.big, 6, _c(p.color, 240))
                C.DrawSphere(p.pos, 0.06 * p.big, _c((min(255, p.color[0] + 90), min(255, p.color[1] + 90), min(255, p.color[2] + 90)), 220))
                C.DrawSphere(p.pos, 0.15 * p.big, _c(p.color, 110))
            elif p.kind == "wave":
                f = norm(p.vel)
                fade = min(1.0, p.life / 0.3)
                self.arc_sh.set_float("u_time", self.time)
                self.arc_sh.set_vec("u_arcColor", col_f)
                for h, k in ((0.0, 1.0), (0.55, 0.8), (-0.55, 0.8)):      # stacked crescents = a wall of wind
                    self._crescent(add(p.pos, (0.0, h * p.big, 0.0)), f, 2.0 * p.big * k, 0.7 * p.big, fade)
                self.arc_sh.set_vec("u_arcColor", (0.0, 0.0, 0.0))
            elif not p.done:
                # RPG rocket motor flickering incandescent exhaust plume + nozzle glow
                d = norm(p.vel)
                s = p.big
                nozzle = sub(p.pos, mul(d, 0.50 * s))
                flicker = 0.84 + 0.30 * math.sin(self.time * 58.0 + p.pos[0] * 7.0)
                outer_end = sub(nozzle, mul(d, 1.35 * s * flicker))
                mid_end = sub(nozzle, mul(d, 0.82 * s * flicker))
                core_end = sub(nozzle, mul(d, 0.44 * s * flicker))
                # Outer fiery orange-red jet plume
                C.DrawCylinderEx(nozzle, outer_end, 0.13 * s, 0.015 * s, 10, (255, 95, 20, 165))
                # Mid bright amber-gold Mach exhaust cone
                C.DrawCylinderEx(nozzle, mid_end, 0.095 * s, 0.012 * s, 8, (255, 195, 65, 215))
                # Blinding white-yellow inner rocket core
                C.DrawCylinderEx(nozzle, core_end, 0.055 * s, 0.008 * s, 8, (255, 250, 215, 245))
                # Radiant nozzle glow halo
                C.DrawSphere(nozzle, 0.16 * s * flicker, (255, 175, 55, 145))
                C.DrawSphere(nozzle, 0.28 * s * flicker, (255, 95, 20, 58))

    # ── Gale refraction post pass (screen space) ────────────────────────────
    def has_gale(self) -> bool:
        return bool(self.gales)

    def draw_gale(self, scene_tex, camera, sw: int, sh: int) -> None:
        if not self.gales:
            return
        self.gale_sh.set_float("u_time", self.time)
        self.gale_sh.set_float("u_distortionStrength", 0.035)
        self.gale_sh.set_vec("u_resolution", (float(rl.get_render_width()), float(rl.get_render_height())))
        for pos, age in self.gales:
            sp = C.GetWorldToScreen(pos, camera)
            size = 110.0 * (1.0 - age / 0.4 * 0.4)
            self.gale_sh.set_float("u_fade", 1.0 - age / 0.4)
            C.BeginShaderMode(self.gale_sh.shader)
            C.SetShaderValueTexture(self.gale_sh.shader, self.gale_sh.loc("u_normalDistort"), self.normal_tex)
            C.rlSetTexture(scene_tex.id)
            C.rlBegin(rl.RL_QUADS)
            C.rlColor4ub(255, 255, 255, 255)
            x0, y0, x1, y1 = sp.x - size, sp.y - size * 0.6, sp.x + size, sp.y + size * 0.6
            for (x, y), (u, v) in (((x0, y0), (0, 0)), ((x0, y1), (0, 1)), ((x1, y1), (1, 1)), ((x1, y0), (1, 0))):
                C.rlTexCoord2f(u, v)
                C.rlVertex2f(x, y)
            C.rlEnd()
            C.rlSetTexture(0)
            C.EndShaderMode()

    def draw_ghosts(self) -> None:
        """After-images: redraw the rig at recent transforms. Tinted ghosts are the
        dash trail (neon cyan / magenta / yellow, 19.1); untinted ones the Advisor blur."""
        if not self.ghosts:
            return
        C.rlDrawRenderBatchActive()
        C.rlDisableDepthMask()
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        for rig, pos, yaw, tint, life, age in self.ghosts:
            cur_pos, cur_yaw = rig.position, rig.yaw
            rig.set_transform(pos, yaw)
            fade = 1.0 - age / life
            rig.assets.gel.set_float("u_ghost", fade)
            rig.assets.gel.set_vec("u_ghostTint", tint)
            rig.model.transform = rig.world
            C.DrawModel(rig.model, (0.0, 0.0, 0.0), 1.0, (255, 255, 255, 255))
            rig.model.transform = rl.matrix_identity()
            rig.set_transform(cur_pos, cur_yaw)
        rl.end_blend_mode()
        if self.ghosts:
            self.ghosts[0][0].assets.gel.set_float("u_ghost", 0.0)
            self.ghosts[0][0].assets.gel.set_vec("u_ghostTint", (0.0, 0.0, 0.0))

    def _draw_fireballs(self, right, up) -> None:
        """Alpha-blended volumetric pyroclastic blast clouds for RPG & shell detonations."""
        fireballs = getattr(self, "fireballs", None)
        if not fireballs:
            return
        sh = self.fireball_sh
        sh.set_float("u_time", self.time)
        sh.set_int("u_mode", 1)
        for pos, radius, age, max_life in fireballs:
            prog = min(1.0, age / max(max_life * 0.65, 0.15))
            fade = max(0.0, 1.0 - max(0.0, (age - max_life * 0.30)) / max(max_life * 0.70, 0.15))
            sh.set_float("u_progress", prog)
            sh.set_float("u_fade", fade)
            C.BeginShaderMode(sh.shader)
            C.rlBegin(rl.RL_QUADS)
            lift = radius * (0.30 + 0.40 * prog)
            size = radius * (0.85 + 0.72 * (1.0 - (1.0 - prog) ** 2))
            self._billboard(add(pos, (0.0, lift, 0.0)), right, up, size)
            C.rlEnd()
            C.EndShaderMode()

    def _draw_nukes_alpha(self, right, up) -> None:
        """Alpha-blended towering volumetric atomic mushroom cloud (dark ash folds + incandescent fissures + Wilson collar)."""
        if not self.nukes:
            return
        sh = self.fireball_sh
        sh.set_float("u_time", self.time)
        sh.set_int("u_mode", 0)
        for pos, radius, age in self.nukes:
            t_rise = min(1.0, age / 1.55)
            fade = max(0.0, 1.0 - max(0.0, age - 2.8) / 2.4)
            sh.set_float("u_progress", t_rise)
            sh.set_float("u_fade", fade)
            C.BeginShaderMode(sh.shader)
            C.rlBegin(rl.RL_QUADS)
            cloud_h = max(radius * 1.95, 11.2) * (0.50 + 0.56 * (1.0 - (1.0 - t_rise) ** 2.1))
            center = add(pos, (0.0, cloud_h * 0.50, 0.0))
            size = max(radius * (1.28 + 0.50 * t_rise), cloud_h * 0.64)
            self._billboard(center, right, up, size)
            C.rlEnd()
            C.EndShaderMode()

    def _draw_nukes_glow(self, right, up) -> None:
        """Additive atomic detonation layers: fast blinding flash, delicate Wilson pressure dome & ground RPG flash."""
        for pos, radius, age in self.nukes:
            # 1. Blinding initial white-gold hemispherical nuclear flash (clears by 0.42s so mushroom shines cleanly)
            if age < 0.42:
                pf = max(0.0, 1.0 - age / 0.42)
                pr = radius * (0.16 + 0.72 * (1.0 - (1.0 - min(1.0, age / 0.22)) ** 2))
                C.DrawSphere(add(pos, (0.0, pr * 0.25, 0.0)), pr, _c((255, 244, 200), 155 * pf * pf))
                C.DrawSphere(add(pos, (0.0, pr * 0.28, 0.0)), pr * 0.55, _c((255, 255, 250), 210 * pf * pf))
            # 2. Delicate expanding hemispherical Wilson pressure shockwave dome (0.04 -> 0.95 s)
            if 0.04 < age < 0.95:
                wu = (age - 0.04) / 0.91
                wf = math.sin(wu * math.pi) * (1.0 - wu)
                wr = radius * (0.55 + 2.25 * wu)
                C.DrawSphere(add(pos, (0.0, 0.2, 0.0)), wr, _c((210, 232, 255), 34 * wf))
            # 3. Warm ground-zero molten crater glow beneath the rising suction stem
            if age < 3.6:
                gf = max(0.0, 1.0 - age / 3.6)
                C.DrawSphere(add(pos, (0.0, 0.4, 0.0)), radius * 0.48, _c((255, 130, 35), 48 * gf))
        # Blinding ground flash core for RPG fireballs (instant crisp detonation flare)
        for pos, radius, age, max_life in getattr(self, "fireballs", ()):
            if age < 0.22:
                ff = max(0.0, 1.0 - age / 0.22)
                fr = radius * (0.28 + 0.50 * (1.0 - ff))
                C.DrawSphere(add(pos, (0.0, 0.25, 0.0)), fr, _c((255, 238, 165), 165 * ff * ff))
                C.DrawSphere(add(pos, (0.0, 0.25, 0.0)), fr * 0.55, _c((255, 255, 235), 215 * ff))
