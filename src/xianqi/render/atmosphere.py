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
    # Optional toned-down cinematic Pro-Mist sunlight softness & horizon DoF blur (0 = off)
    dream_blur: float = 0.0
    # Physical camera lens sunlight/moonlight flare artifacts (active across ALL battlefields!)
    lens_flare: float = 0.95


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
        dream_blur=0.28,
        lens_flare=0.92,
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
        dream_blur=0.32,
        lens_flare=0.96,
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


# Curated per-(Env, Arena) artistic atmosphere overrides (entire Sky Dreamcore lineup!)
_ENV_ARENA_OVERRIDES: dict[tuple[Env, Arena], dict] = {
    (Env.SKY, Arena.IMPERIAL_PALACE): dict(
        name="Celestial Pastel Pantheon",
        sun_dir=_norm3(0.46, 0.24, -0.85),
        sun_color=(1.26, 1.00, 0.84),
        sun_intensity=1.24,
        sky_ambient=(0.24, 0.34, 0.68),
        ground_bounce=(0.44, 0.34, 0.56),
        rim_color=(1.34, 0.96, 1.04),
        rim_strength=1.18,
        sky_tex_key="sky",
        sky_zenith=(0.12, 0.24, 0.58),
        sky_mid=(0.38, 0.36, 0.68),
        sky_horizon=(1.02, 0.72, 0.76),
        sky_cloud_lit=(1.20, 0.92, 0.90),
        sky_cloud_dark=(0.24, 0.28, 0.52),
        sky_exposure=0.94,
        sky_star_strength=0.34,
        fog_color=(0.48, 0.42, 0.66),
        fog_sun_color=(1.14, 0.86, 0.84),
        fog_density=0.0033,
        fog_height_falloff=0.078,
        fog_base_y=-2.2,
        fog_max_opacity=0.76,
        bloom_threshold=0.98,
        bloom_intensity=0.44,
        anamorphic_tint=(1.12, 0.86, 0.96),
        anamorphic_strength=0.40,
        godray_strength=0.38,
        exposure=1.01,
        vignette_strength=0.25,
        monument_glow=(1.40, 1.12, 0.94),
        mote_color=(255, 232, 210),
        mote_rise=0.20,
        dream_blur=0.72,
        lens_flare=1.0,
    ),
    (Env.SKY, Arena.RIVERSIDE): dict(
        name="Opal Aurora Dreamcore",
        sun_dir=_norm3(0.50, 0.25, -0.83),
        sun_color=(1.16, 1.00, 1.10),
        sun_intensity=1.22,
        sky_ambient=(0.22, 0.40, 0.70),
        ground_bounce=(0.34, 0.48, 0.64),
        rim_color=(0.94, 1.18, 1.38),
        rim_strength=1.20,
        sky_tex_key="sky",
        sky_zenith=(0.10, 0.24, 0.56),
        sky_mid=(0.30, 0.48, 0.74),
        sky_horizon=(0.90, 0.74, 0.94),
        sky_cloud_lit=(1.12, 0.96, 1.12),
        sky_cloud_dark=(0.20, 0.34, 0.58),
        sky_exposure=0.94,
        sky_star_strength=0.42,
        fog_color=(0.42, 0.50, 0.72),
        fog_sun_color=(0.98, 0.86, 1.06),
        fog_density=0.0038,
        fog_height_falloff=0.080,
        fog_base_y=-1.2,
        fog_max_opacity=0.78,
        bloom_threshold=0.98,
        bloom_intensity=0.42,
        anamorphic_tint=(0.86, 1.02, 1.24),
        anamorphic_strength=0.38,
        godray_strength=0.36,
        exposure=1.02,
        vignette_strength=0.24,
        monument_glow=(0.86, 1.26, 1.44),
        mote_color=(214, 242, 255),
        mote_rise=0.16,
        dream_blur=0.74,
        lens_flare=1.0,
    ),
    (Env.SKY, Arena.BATTLE_SCARRED_LAND): dict(
        name="Liminal Pastel Dreamcore",
        sun_dir=_norm3(0.54, 0.25, -0.80),
        sun_color=(1.22, 0.96, 0.92),
        sun_intensity=1.24,
        sky_ambient=(0.30, 0.38, 0.68),
        ground_bounce=(0.50, 0.38, 0.58),
        rim_color=(1.32, 0.88, 1.10),
        rim_strength=1.20,
        sky_tex_key="sky",
        sky_zenith=(0.15, 0.28, 0.62),
        sky_mid=(0.44, 0.38, 0.70),
        sky_horizon=(1.02, 0.72, 0.84),
        sky_cloud_lit=(1.18, 0.92, 0.98),
        sky_cloud_dark=(0.28, 0.30, 0.56),
        sky_exposure=0.94,
        sky_star_strength=0.28,
        fog_color=(0.52, 0.44, 0.68),
        fog_sun_color=(1.10, 0.84, 0.92),
        fog_density=0.0034,
        fog_height_falloff=0.078,
        fog_base_y=-2.0,
        fog_max_opacity=0.76,
        bloom_threshold=0.96,
        bloom_intensity=0.44,
        anamorphic_tint=(1.10, 0.80, 1.00),
        anamorphic_strength=0.40,
        godray_strength=0.38,
        exposure=1.01,
        vignette_strength=0.25,
        monument_glow=(1.38, 1.10, 1.28),
        mote_color=(255, 224, 246),
        mote_rise=0.18,
        dream_blur=0.78,
        lens_flare=1.0,
    ),
}


def _rotate_y(v: tuple[float, float, float], ang: float) -> tuple[float, float, float]:
    c, s = math.cos(ang), math.sin(ang)
    return _norm3(v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c)


def get_atmosphere(env: Env, arena: Arena | None = None) -> AtmospherePreset:
    """Return the tailored cinematic AtmospherePreset for a combat arena + battlefield."""
    if arena is not None and (env, arena) in _ENV_ARENA_OVERRIDES:
        return AtmospherePreset(**_ENV_ARENA_OVERRIDES[(env, arena)])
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
# Physical Arena Light Fixtures -> Real 3D Point Lights
# Each tuple: (x, y, z, radius, r, g, b, base_intensity) in Raylib world coords,
# matching exact lantern / flame / planet / obelisk / orb / jellyfish positions.
# Indices 0..3 receive the 4 hardware PointShadowRig depth shadow maps!
# ---------------------------------------------------------------------------
SKY_PALACE_PILLAR_TOPS: tuple[tuple[float, float, float], ...] = (
    ( 11.20, 5.65,  0.00),
    (  5.60, 5.65, -9.70),
    ( -5.60, 5.65, -9.70),
    (-11.20, 5.65,  0.00),
    ( -5.60, 5.65,  9.70),
    (  5.60, 5.65,  9.70),
)

_ARENA_LIGHTS: dict[tuple[Env, Arena], list[tuple[float, float, float, float, float, float, float, float]]] = {
    (Env.LAVA, Arena.IMPERIAL_PALACE): [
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
    (Env.LAVA, Arena.RIVERSIDE): [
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
    (Env.LAVA, Arena.BATTLE_SCARRED_LAND): [
        # 4 Rugged Forged-Iron War-Pyre Tripod Cauldrons (broad warm firelight across plain & hills)
        (-6.60, 2.50,  5.20, 17.5, 1.00, 0.60, 0.22, 2.65),
        ( 6.60, 3.20, -5.20, 17.5, 1.00, 0.60, 0.22, 2.65),
        (-5.00, 2.55, -6.50, 17.5, 1.00, 0.60, 0.22, 2.65),
        ( 6.80, 2.88,  5.00, 17.5, 1.00, 0.60, 0.22, 2.65),
        # 2 Crater Lava-Pool Up-Glows
        (-9.50, 0.65, -9.00, 14.5, 1.00, 0.44, 0.12, 2.0),
        ( 9.50, 0.65,  9.00, 14.5, 1.00, 0.44, 0.12, 2.0),
    ],
    (Env.SKY, Arena.IMPERIAL_PALACE): [
        # 4 Symmetric Hero Obelisk Pillar Crowns (beam emitters with real point-light shadows!)
        (  5.60, 5.85, -9.70, 15.0, 0.54, 0.88, 1.00, 1.30),
        ( -5.60, 5.85, -9.70, 15.0, 0.54, 0.88, 1.00, 1.30),
        ( -5.60, 5.85,  9.70, 15.0, 0.54, 0.88, 1.00, 1.30),
        (  5.60, 5.85,  9.70, 15.0, 0.54, 0.88, 1.00, 1.30),
        # 2 East/West Obelisk Pillar Crowns
        ( 11.20, 5.85,  0.00, 14.5, 0.54, 0.88, 1.00, 1.20),
        (-11.20, 5.85,  0.00, 14.5, 0.54, 0.88, 1.00, 1.20),
        # North Orrery Golden Sun Orb (radiant warm golden light over north plinth & terrace)
        (  0.00, 3.40,-13.00, 20.0, 1.00, 0.72, 0.16, 2.35),
        # Colossal Horizon Ringed Yellow Planet (broad warm solar-gold illumination!)
        ( 19.00,14.50,-34.00, 68.0, 1.00, 0.74, 0.16, 13.5),
    ],
    (Env.SKY, Arena.BATTLE_SCARRED_LAND): [
        # Opalescent Dreamcore Crater Crystals (subtle lavender-pearl local shimmer)
        (  7.20, 1.45,  5.80, 11.5, 0.86, 0.64, 1.00, 0.85),
        # Luminous Pastel Dream Moon / Horizon Shattered Star (soft warm peach-rose corona)
        (-16.00,13.50,-33.00, 56.0, 1.00, 0.82, 0.88, 2.50),
    ],
    (Env.SEA, Arena.IMPERIAL_PALACE): [
        # 4 Alternating Hero Nautilus Pillar Orbs (glowing aqua pearls with real point-light shadows!)
        ( 10.53, 6.55, -4.36, 13.5, 0.16, 0.90, 1.00, 1.05),  # Orb 0
        ( -4.36, 6.55,-10.53, 13.5, 0.16, 0.90, 1.00, 1.05),  # Orb 2
        (-10.53, 6.55,  4.36, 13.5, 0.16, 0.90, 1.00, 1.05),  # Orb 4
        (  4.36, 6.55, 10.53, 13.5, 0.16, 0.90, 1.00, 1.05),  # Orb 6
        # 4 Remaining Nautilus Pillar Orbs
        (  4.36, 6.55,-10.53, 13.0, 0.16, 0.90, 1.00, 0.92),  # Orb 1
        (-10.53, 6.55, -4.36, 13.0, 0.16, 0.90, 1.00, 0.92),  # Orb 3
        ( -4.36, 6.55, 10.53, 13.0, 0.16, 0.90, 1.00, 0.92),  # Orb 5
        ( 10.53, 6.55,  4.36, 13.0, 0.16, 0.90, 1.00, 0.92),  # Orb 7
        # 4 Inner Floating Colonnade Jellyfish (bioluminescent light sources!)
        (  8.85, 5.85, -3.66, 13.0, 0.22, 0.88, 1.00, 1.15),  # Colonnade_Jelly_0
        ( -3.66, 6.85, -8.85, 13.0, 0.22, 0.88, 1.00, 1.15),  # Colonnade_Jelly_2
        ( -8.85, 6.35,  3.66, 13.0, 0.22, 0.88, 1.00, 1.15),  # Colonnade_Jelly_4
        (  3.66, 5.85,  8.85, 13.0, 0.22, 0.88, 1.00, 1.15),  # Colonnade_Jelly_6
        # 2 Outer Giant Floating Jellyfish (sweeping deep-sea bioluminescent glow!)
        (-20.50,10.20,-18.00, 36.0, 0.16, 0.90, 1.00, 3.60),  # Outer_Giant_Jelly_NW
        ( 21.00,10.84,-16.50, 36.0, 0.34, 0.72, 1.00, 3.60),  # Outer_Giant_Jelly_NE
    ],
}


def get_arena_lights(env: Env, arena: Arena | None, t: float = 0.0):
    """Return `(pos_rad_vec4s, col_int_vec4s)` for physical light fixtures in the arena."""
    if arena is None or (env, arena) not in _ARENA_LIGHTS:
        return [], []
    pos_out = []
    col_out = []
    for idx, (x, y, z, rad, r, g, b, intensity) in enumerate(_ARENA_LIGHTS[(env, arena)]):
        if env is Env.LAVA:
            # Gentle organic firelight flicker
            mod = 0.92 + 0.08 * math.sin(t * (5.2 + (idx % 4) * 1.1) + idx * 2.17) + 0.04 * math.sin(t * 11.3 + idx * 4.1)
        elif env is Env.SEA:
            # Smooth bioluminescent breathing pulse (jellyfish & pearl orbs)
            mod = 0.88 + 0.14 * math.sin(t * (2.2 + (idx % 3) * 0.45) + idx * 1.65)
        else:
            # Serene celestial solar/beam shimmer
            mod = 0.94 + 0.06 * math.sin(t * (2.0 + (idx % 4) * 0.35) + idx * 1.35)
        pos_out.append((x, y, z, rad))
        col_out.append((r, g, b, intensity * mod))
    return pos_out[:14], col_out[:14]
