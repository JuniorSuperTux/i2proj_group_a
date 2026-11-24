"""Cinematic combat lighting, sky, fog, bloom & color-grading presets.

Each (Env, Arena) pair gets a curated anime-film lighting setup:
  - SKY  : Golden-hour twilight sunset (teal-indigo zenith, burning amber-peach horizon)
  - SEA  : Moonlit storm twilight (Prussian-blue zenith, misty silver-cyan horizon)
  - LAVA : Volcanic cinder dusk (charred violet-ash sky, glowing ember horizon & magma bounce)

Sun azimuths are tuned per Arena so the hero colossal backdrop monuments sit
silhouetted in dramatic backlight during combat and the duel intro.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..game.arena import Arena
from ..render.environment import Env


def _norm3(x: float, y: float, z: float) -> tuple[float, float, float]:
    L = math.sqrt(x * x + y * y + z * z) or 1.0
    return (x / L, y / L, z / L)


@dataclass(frozen=True)
class AtmospherePreset:
    name: str
    # Primary directional sun / moon vector (pointing TOWARD the light source)
    sun_dir: tuple[float, float, float]
    sun_color: tuple[float, float, float]       # HDR key light RGB
    sun_intensity: float                        # Direct key multiplier
    # Hemisphere ambient fill (cool zenith vs warm/aquatic/magma ground bounce)
    sky_ambient: tuple[float, float, float]
    ground_bounce: tuple[float, float, float]
    rim_color: tuple[float, float, float]       # Grazing silhouette backlight tint
    rim_strength: float
    # 3D Sky dome palette & panorama texture key
    sky_tex_key: str                            # "sky" | "sea" | "lava"
    sky_zenith: tuple[float, float, float]
    sky_mid: tuple[float, float, float]
    sky_horizon: tuple[float, float, float]
    sky_cloud_lit: tuple[float, float, float]
    sky_cloud_dark: tuple[float, float, float]
    sky_exposure: float
    sky_star_strength: float
    # Atmospheric height + distance fog & Mie sun in-scattering
    fog_color: tuple[float, float, float]
    fog_sun_color: tuple[float, float, float]
    fog_density: float                          # Exponential distance fog rate
    fog_height_falloff: float                   # Vertical decay rate
    fog_base_y: float                           # Height where mist is thickest
    fog_max_opacity: float                      # Cap so distant silhouettes remain readable
    # HDR Bloom, Anamorphic Halation & Color Grading
    bloom_threshold: float
    bloom_intensity: float
    anamorphic_tint: tuple[float, float, float]
    anamorphic_strength: float
    godray_strength: float
    exposure: float
    vignette_strength: float
    # Emissive accent tint for colossal backdrop monuments (sword cores, lanterns, rings)
    monument_glow: tuple[float, float, float]
    # Ambient drifting air particles
    mote_color: tuple[int, int, int]
    mote_rise: float                            # Vertical drift speed (+ rises like embers)


_BASE_BY_ENV: dict[Env, dict] = {
    Env.SKY: dict(
        name="Golden Twilight",
        sun_dir=_norm3(0.58, 0.19, -0.79),
        sun_color=(1.35, 0.76, 0.40),
        sun_intensity=1.32,
        sky_ambient=(0.11, 0.21, 0.36),
        ground_bounce=(0.34, 0.20, 0.22),
        rim_color=(1.42, 0.78, 0.40),
        rim_strength=1.18,
        sky_tex_key="sky",
        sky_zenith=(0.035, 0.085, 0.18),
        sky_mid=(0.11, 0.16, 0.26),
        sky_horizon=(1.05, 0.48, 0.24),
        sky_cloud_lit=(1.18, 0.56, 0.30),
        sky_cloud_dark=(0.055, 0.075, 0.13),
        sky_exposure=0.92,
        sky_star_strength=0.14,
        fog_color=(0.38, 0.24, 0.26),
        fog_sun_color=(1.25, 0.64, 0.32),
        fog_density=0.0038,
        fog_height_falloff=0.085,
        fog_base_y=-2.5,
        fog_max_opacity=0.78,
        bloom_threshold=1.08,
        bloom_intensity=0.38,
        anamorphic_tint=(1.15, 0.66, 0.38),
        anamorphic_strength=0.36,
        godray_strength=0.28,
        exposure=1.02,
        vignette_strength=0.32,
        monument_glow=(1.65, 0.72, 0.20),
        mote_color=(255, 206, 140),
        mote_rise=0.22,
    ),
    Env.SEA: dict(
        name="Eclipse Moonlit Storm",
        sun_dir=_norm3(-0.54, 0.22, -0.81),
        sun_color=(0.68, 0.94, 1.32),
        sun_intensity=1.24,
        sky_ambient=(0.06, 0.15, 0.30),
        ground_bounce=(0.06, 0.24, 0.34),
        rim_color=(0.58, 1.02, 1.45),
        rim_strength=1.18,
        sky_tex_key="sea",
        sky_zenith=(0.015, 0.038, 0.095),
        sky_mid=(0.045, 0.11, 0.22),
        sky_horizon=(0.24, 0.54, 0.76),
        sky_cloud_lit=(0.42, 0.74, 1.02),
        sky_cloud_dark=(0.02, 0.045, 0.10),
        sky_exposure=0.94,
        sky_star_strength=0.68,
        fog_color=(0.09, 0.20, 0.32),
        fog_sun_color=(0.48, 0.84, 1.18),
        fog_density=0.0044,
        fog_height_falloff=0.088,
        fog_base_y=0.2,
        fog_max_opacity=0.80,
        bloom_threshold=1.02,
        bloom_intensity=0.38,
        anamorphic_tint=(0.48, 0.88, 1.22),
        anamorphic_strength=0.34,
        godray_strength=0.26,
        exposure=1.05,
        vignette_strength=0.34,
        monument_glow=(0.28, 1.25, 1.65),
        mote_color=(150, 228, 255),
        mote_rise=0.14,
    ),
    Env.LAVA: dict(
        name="Volcanic Cinder Dusk",
        sun_dir=_norm3(0.46, 0.18, -0.87),
        sun_color=(1.42, 0.60, 0.24),
        sun_intensity=1.34,
        sky_ambient=(0.18, 0.10, 0.15),
        ground_bounce=(0.68, 0.24, 0.07),
        rim_color=(1.50, 0.52, 0.18),
        rim_strength=1.24,
        sky_tex_key="lava",
        sky_zenith=(0.035, 0.015, 0.04),
        sky_mid=(0.16, 0.055, 0.05),
        sky_horizon=(1.05, 0.28, 0.08),
        sky_cloud_lit=(1.22, 0.38, 0.12),
        sky_cloud_dark=(0.045, 0.018, 0.025),
        sky_exposure=0.92,
        sky_star_strength=0.22,
        fog_color=(0.30, 0.10, 0.07),
        fog_sun_color=(1.32, 0.42, 0.12),
        fog_density=0.0044,
        fog_height_falloff=0.082,
        fog_base_y=-0.6,
        fog_max_opacity=0.80,
        bloom_threshold=1.02,
        bloom_intensity=0.44,
        anamorphic_tint=(1.28, 0.42, 0.14),
        anamorphic_strength=0.38,
        godray_strength=0.28,
        exposure=1.05,
        vignette_strength=0.34,
        monument_glow=(1.65, 0.44, 0.10),
        mote_color=(255, 140, 56),
        mote_rise=0.72,
    ),
}

# Arena-specific refinements so every single one of the 9 battlefields has a unique signature
_ARENA_TWEAKS: dict[Arena, dict] = {
    Arena.IMPERIAL_PALACE: dict(
        sun_yaw_offset=-0.18,
        bloom_bonus=0.05,
        fog_mult=0.92,
        monument_tint=(1.08, 1.00, 0.88),
    ),
    Arena.RIVERSIDE: dict(
        sun_yaw_offset=0.22,
        bloom_bonus=0.02,
        fog_mult=1.16,
        monument_tint=(0.94, 1.04, 1.08),
    ),
    Arena.BATTLE_SCARRED_LAND: dict(
        sun_yaw_offset=0.04,
        bloom_bonus=0.08,
        fog_mult=1.00,
        monument_tint=(1.10, 0.96, 0.90),
    ),
}


def _rotate_y(v: tuple[float, float, float], ang: float) -> tuple[float, float, float]:
    c, s = math.cos(ang), math.sin(ang)
    return _norm3(v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c)


def get_atmosphere(env: Env, arena: Arena | None = None) -> AtmospherePreset:
    """Return the tailored cinematic AtmospherePreset for a combat arena + battlefield."""
    base = dict(_BASE_BY_ENV.get(env, _BASE_BY_ENV[Env.SKY]))
    if arena is not None and arena in _ARENA_TWEAKS:
        tw = _ARENA_TWEAKS[arena]
        base["sun_dir"] = _rotate_y(base["sun_dir"], tw["sun_yaw_offset"])
        base["bloom_intensity"] = base["bloom_intensity"] + tw["bloom_bonus"]
        base["fog_density"] = base["fog_density"] * tw["fog_mult"]
        mg = base["monument_glow"]
        mt = tw["monument_tint"]
        base["monument_glow"] = (mg[0] * mt[0], mg[1] * mt[1], mg[2] * mt[2])
    return AtmospherePreset(**base)


# ---------------------------------------------------------------------------
# Physical Arena Light Fixtures -> Real 3D Point Lights (Lava Battlefield)
# Each tuple: (x, y, z, radius, r, g, b, base_intensity) in Raylib world coords,
# matching the exact lantern / flame-core positions exported from Blender MCP.
# ---------------------------------------------------------------------------
_LAVA_ARENA_LIGHTS: dict[Arena, list[tuple[float, float, float, float, float, float, float, float]]] = {
    Arena.IMPERIAL_PALACE: [
        # 4 Mounted Pillar Sconces reaching inward over the central duel circle
        (-6.78, 3.31, -6.78, 15.0, 1.00, 0.66, 0.26, 2.2),
        ( 6.78, 3.31, -6.78, 15.0, 1.00, 0.66, 0.26, 2.2),
        (-6.78, 3.31,  6.78, 15.0, 1.00, 0.66, 0.26, 2.2),
        ( 6.78, 3.31,  6.78, 15.0, 1.00, 0.66, 0.26, 2.2),
        # 2 South Gate Imperial Streetlamps
        (-3.30, 3.22, 11.94, 14.0, 1.00, 0.62, 0.22, 1.9),
        ( 3.30, 3.22, 11.94, 14.0, 1.00, 0.62, 0.22, 1.9),
        # 6 East/West Colonnade Dragon-Hook Streetlamps
        (-11.44, 3.22,  0.00, 13.5, 1.00, 0.60, 0.20, 1.8),
        ( 11.44, 3.22,  0.00, 13.5, 1.00, 0.60, 0.20, 1.8),
        (-11.44, 3.22, -6.50, 13.0, 1.00, 0.58, 0.20, 1.6),
        ( 11.44, 3.22, -6.50, 13.0, 1.00, 0.58, 0.20, 1.6),
        (-11.44, 3.22,  6.50, 13.0, 1.00, 0.58, 0.20, 1.6),
        ( 11.44, 3.22,  6.50, 13.0, 1.00, 0.58, 0.20, 1.6),
        # 2 North Throne Golden Lotus Censers (bright warm firelight!)
        (-4.20, 2.15, -11.80, 16.5, 1.00, 0.70, 0.30, 3.4),
        ( 4.20, 2.15, -11.80, 16.5, 1.00, 0.70, 0.30, 3.4),
    ],
    Arena.RIVERSIDE: [
        # 4 Sculpted Volcanic Obsidian Shrine Braziers (wide, bright pools illuminating bridge & canyon banks!)
        (-4.40, 2.55, -3.50, 19.0, 1.00, 0.64, 0.26, 3.8),
        ( 4.40, 2.63,  3.50, 19.0, 1.00, 0.64, 0.26, 3.8),
        (-9.80, 2.55,  4.40, 18.0, 1.00, 0.62, 0.24, 3.4),
        ( 9.80, 2.55, -4.40, 18.0, 1.00, 0.62, 0.24, 3.4),
        # 4 Existing Corner Hilltop Braziers (strong firelight illuminating upper volcanic canyon slopes)
        (-8.50, 4.45,  12.00, 18.0, 1.00, 0.58, 0.20, 3.2),
        ( 8.50, 4.95,  12.00, 18.0, 1.00, 0.58, 0.20, 3.2),
        (-8.50, 4.92, -12.00, 18.0, 1.00, 0.58, 0.20, 3.2),
        ( 8.50, 4.52, -12.00, 18.0, 1.00, 0.58, 0.20, 3.2),
    ],
    Arena.BATTLE_SCARRED_LAND: [
        # 4 Rugged Forged-Iron War-Pyre Tripod Cauldrons (broad warm firelight across plain & hills)
        (-6.60, 2.50,  5.20, 17.5, 1.00, 0.60, 0.22, 2.65),
        ( 6.60, 3.20, -5.20, 17.5, 1.00, 0.60, 0.22, 2.65),
        (-5.00, 2.55, -6.50, 17.5, 1.00, 0.60, 0.22, 2.65),
        ( 6.80, 2.88,  5.00, 17.5, 1.00, 0.60, 0.22, 2.65),
        # 2 Crater Lava-Pool Up-Glows
        (-9.50, 0.65, -9.00, 14.5, 1.00, 0.44, 0.12, 2.0),
        ( 9.50, 0.65,  9.00, 14.5, 1.00, 0.44, 0.12, 2.0),
    ],
}


def get_arena_lights(env: Env, arena: Arena | None, t: float = 0.0):
    """Return `(pos_rad_vec4s, col_int_vec4s)` for physical light fixtures in the arena."""
    if env is not Env.LAVA or arena not in _LAVA_ARENA_LIGHTS:
        return [], []
    pos_out = []
    col_out = []
    for idx, (x, y, z, rad, r, g, b, intensity) in enumerate(_LAVA_ARENA_LIGHTS[arena]):
        # Gentle organic firelight flicker
        flicker = 0.92 + 0.08 * math.sin(t * (5.2 + (idx % 4) * 1.1) + idx * 2.17) + 0.04 * math.sin(t * 11.3 + idx * 4.1)
        pos_out.append((x, y, z, rad))
        col_out.append((r, g, b, intensity * flicker))
    return pos_out[:14], col_out[:14]
