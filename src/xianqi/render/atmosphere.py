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
from dataclasses import dataclass, replace

from ..game.arena import Arena
from ..render.environment import Env
from . import festive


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
    # Optional distant storm forked-lightning intensity, random seed & world azimuth (Sea board & arenas)
    lightning_flash: float = 0.0
    lightning_seed: float = 0.25
    lightning_az: float = -1.5708
    # Subtle peripheral camera-lens rainwater droplets (Sea combat arenas only; 0 = off)
    rain_lens: float = 0.0
    # Unified screen-space thin height fog max opacity & dreamy Frutiger Aero sheen
    post_fog_max: float = 0.34
    aero_sheen: float = 0.42
    # Christmas night: strength of the aurora curtains and the guiding star (0 = off)
    aurora: float = 0.0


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
        fog_density=0.0052,
        fog_height_falloff=0.095,
        fog_base_y=0.35,
        fog_max_opacity=0.80,
        post_fog_max=0.36,
        aero_sheen=0.52,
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
        rain_lens=0.58,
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
        fog_density=0.0050,
        fog_height_falloff=0.090,
        fog_base_y=-0.35,
        fog_max_opacity=0.80,
        post_fog_max=0.34,
        aero_sheen=0.24,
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
        fog_density=0.0042,
        fog_height_falloff=0.085,
        fog_base_y=-1.2,
        fog_max_opacity=0.76,
        post_fog_max=0.38,
        aero_sheen=0.68,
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
        fog_density=0.0046,
        fog_height_falloff=0.085,
        fog_base_y=-0.8,
        fog_max_opacity=0.78,
        post_fog_max=0.40,
        aero_sheen=0.72,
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
        fog_density=0.0042,
        fog_height_falloff=0.085,
        fog_base_y=-1.2,
        fog_max_opacity=0.76,
        post_fog_max=0.38,
        aero_sheen=0.70,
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
    """Combat atmosphere, in its Christmas dress when the SKY toggle is on."""
    mood = _arena_atmosphere(env, arena)
    return _christmas_night(mood, False) if festive.active(env) else mood


def _arena_atmosphere(env: Env, arena: Arena | None = None) -> AtmospherePreset:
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


# Curated cinematic atmosphere presets for the 3D chessboard phase (Sea / Sky / Lava)
_BOARD_BY_ENV: dict[Env, dict] = {
    Env.SEA: dict(
        name="Abyssal Storm Board",
        sun_dir=_norm3(-0.56, 0.36, -0.74),
        sun_color=(0.76, 0.98, 1.34),
        sun_intensity=1.28,
        sky_ambient=(0.09, 0.20, 0.36),
        ground_bounce=(0.08, 0.28, 0.40),
        rim_color=(0.56, 1.04, 1.48),
        rim_strength=1.15,
        sky_tex_key="sea",
        sky_zenith=(0.015, 0.042, 0.105),
        sky_mid=(0.052, 0.125, 0.245),
        sky_horizon=(0.24, 0.56, 0.78),
        sky_cloud_lit=(0.44, 0.76, 1.05),
        sky_cloud_dark=(0.022, 0.048, 0.105),
        sky_exposure=0.95,
        sky_star_strength=0.62,
        fog_color=(0.09, 0.21, 0.33),
        fog_sun_color=(0.48, 0.84, 1.18),
        fog_density=0.0036,
        fog_height_falloff=0.072,
        fog_base_y=-0.5,
        fog_max_opacity=0.78,
        bloom_threshold=0.98,
        bloom_intensity=0.40,
        anamorphic_tint=(0.48, 0.88, 1.24),
        anamorphic_strength=0.32,
        godray_strength=0.22,
        exposure=1.06,
        vignette_strength=0.26,
        monument_glow=(0.28, 1.28, 1.72),
        mote_color=(148, 232, 255),
        mote_rise=0.16,
        dream_blur=0.20,
        lens_flare=0.82,
        post_fog_max=0.22,
        aero_sheen=0.45,
    ),
    Env.SKY: dict(
        name="Celestial Pastel Board",
        sun_dir=_norm3(0.52, 0.38, -0.76),
        sun_color=(1.28, 0.98, 0.86),
        sun_intensity=1.24,
        sky_ambient=(0.24, 0.36, 0.68),
        ground_bounce=(0.46, 0.36, 0.58),
        rim_color=(1.36, 0.96, 1.06),
        rim_strength=1.15,
        sky_tex_key="sky",
        sky_zenith=(0.12, 0.25, 0.58),
        sky_mid=(0.38, 0.38, 0.70),
        sky_horizon=(1.02, 0.74, 0.80),
        sky_cloud_lit=(1.20, 0.94, 0.94),
        sky_cloud_dark=(0.24, 0.28, 0.54),
        sky_exposure=0.94,
        sky_star_strength=0.30,
        fog_color=(0.48, 0.44, 0.68),
        fog_sun_color=(1.12, 0.86, 0.88),
        fog_density=0.0030,
        fog_height_falloff=0.068,
        fog_base_y=-3.8,
        fog_max_opacity=0.74,
        bloom_threshold=0.96,
        bloom_intensity=0.42,
        anamorphic_tint=(1.12, 0.86, 0.98),
        anamorphic_strength=0.36,
        godray_strength=0.32,
        exposure=1.02,
        vignette_strength=0.22,
        monument_glow=(1.42, 1.12, 0.96),
        mote_color=(255, 232, 214),
        mote_rise=0.18,
        dream_blur=0.52,
        lens_flare=0.92,
        post_fog_max=0.22,
        aero_sheen=0.62,
    ),
    Env.LAVA: dict(
        name="Volcanic Caldera Board",
        sun_dir=_norm3(0.48, 0.35, -0.80),
        sun_color=(1.40, 0.68, 0.32),
        sun_intensity=1.30,
        sky_ambient=(0.20, 0.11, 0.16),
        ground_bounce=(0.76, 0.28, 0.08),
        rim_color=(1.52, 0.56, 0.18),
        rim_strength=1.22,
        sky_tex_key="lava",
        sky_zenith=(0.04, 0.018, 0.045),
        sky_mid=(0.18, 0.06, 0.055),
        sky_horizon=(1.06, 0.30, 0.09),
        sky_cloud_lit=(1.24, 0.40, 0.14),
        sky_cloud_dark=(0.05, 0.02, 0.028),
        sky_exposure=0.93,
        sky_star_strength=0.20,
        fog_color=(0.32, 0.11, 0.07),
        fog_sun_color=(1.32, 0.44, 0.14),
        fog_density=0.0038,
        fog_height_falloff=0.072,
        fog_base_y=-0.8,
        fog_max_opacity=0.78,
        bloom_threshold=0.98,
        bloom_intensity=0.44,
        anamorphic_tint=(1.28, 0.44, 0.15),
        anamorphic_strength=0.36,
        godray_strength=0.26,
        exposure=1.05,
        vignette_strength=0.28,
        monument_glow=(1.68, 0.46, 0.10),
        mote_color=(255, 146, 58),
        mote_rise=0.65,
        dream_blur=0.24,
        lens_flare=0.90,
        post_fog_max=0.22,
        aero_sheen=0.20,
    ),
}


def _christmas_night(base: AtmospherePreset, board: bool) -> AtmospherePreset:
    """Clear Christmas Eve over the clouds: moonlit indigo sky, aurora, warm glow on the horizon."""
    return replace(
        base,
        name="Christmas Eve",
        sun_color=(0.82, 0.94, 1.26) if board else (0.80, 0.94, 1.30),
        sun_intensity=1.16 if board else 1.22,
        sky_ambient=(0.24, 0.32, 0.56) if board else (0.18, 0.27, 0.48),
        ground_bounce=(0.34, 0.34, 0.52) if board else (0.30, 0.30, 0.44),
        rim_color=(0.78, 1.00, 1.36),
        rim_strength=1.10,
        sky_zenith=(0.012, 0.030, 0.105),
        sky_mid=(0.040, 0.085, 0.215),
        sky_horizon=(0.42, 0.33, 0.44),
        sky_cloud_lit=(0.34, 0.42, 0.66),
        sky_cloud_dark=(0.030, 0.045, 0.110),
        sky_exposure=0.96,
        sky_star_strength=1.35,
        fog_color=(0.16, 0.20, 0.36),
        fog_sun_color=(0.46, 0.56, 0.84),
        monument_glow=(1.50, 0.92, 0.42),
        anamorphic_tint=(0.92, 0.94, 1.18),
        mote_color=(255, 232, 190),
        lens_flare=0.30,
        godray_strength=0.12,
        dream_blur=min(base.dream_blur, 0.20),
        aurora=1.0,
    )


def get_board_atmosphere(env: Env) -> AtmospherePreset:
    """Return the tailored cinematic AtmospherePreset for the 3D chessboard phase."""
    mood = AtmospherePreset(**_BOARD_BY_ENV.get(env, _BOARD_BY_ENV[Env.SEA]))
    return _christmas_night(mood, True) if festive.active(env) else mood


def lerp_atmosphere(a: AtmospherePreset, b: AtmospherePreset, t: float) -> AtmospherePreset:
    """Smoothly interpolate every atmosphere, lighting, fog, bloom & exposure parameter."""
    k = max(0.0, min(1.0, float(t)))
    if k <= 1e-5:
        return a
    if k >= 1.0 - 1e-5:
        return b

    def lf(x: float, y: float) -> float:
        return x + (y - x) * k

    def l3(u: tuple[float, float, float], v: tuple[float, float, float]) -> tuple[float, float, float]:
        return (u[0] + (v[0] - u[0]) * k, u[1] + (v[1] - u[1]) * k, u[2] + (v[2] - u[2]) * k)

    sd = l3(a.sun_dir, b.sun_dir)
    return AtmospherePreset(
        name=b.name if k >= 0.5 else a.name,
        sun_dir=_norm3(*sd),
        sun_color=l3(a.sun_color, b.sun_color),
        sun_intensity=lf(a.sun_intensity, b.sun_intensity),
        sky_ambient=l3(a.sky_ambient, b.sky_ambient),
        ground_bounce=l3(a.ground_bounce, b.ground_bounce),
        rim_color=l3(a.rim_color, b.rim_color),
        rim_strength=lf(a.rim_strength, b.rim_strength),
        sky_tex_key=b.sky_tex_key if k >= 0.5 else a.sky_tex_key,
        sky_zenith=l3(a.sky_zenith, b.sky_zenith),
        sky_mid=l3(a.sky_mid, b.sky_mid),
        sky_horizon=l3(a.sky_horizon, b.sky_horizon),
        sky_cloud_lit=l3(a.sky_cloud_lit, b.sky_cloud_lit),
        sky_cloud_dark=l3(a.sky_cloud_dark, b.sky_cloud_dark),
        sky_exposure=lf(a.sky_exposure, b.sky_exposure),
        sky_star_strength=lf(a.sky_star_strength, b.sky_star_strength),
        fog_color=l3(a.fog_color, b.fog_color),
        fog_sun_color=l3(a.fog_sun_color, b.fog_sun_color),
        fog_density=lf(a.fog_density, b.fog_density),
        fog_height_falloff=lf(a.fog_height_falloff, b.fog_height_falloff),
        fog_base_y=lf(a.fog_base_y, b.fog_base_y),
        fog_max_opacity=lf(a.fog_max_opacity, b.fog_max_opacity),
        bloom_threshold=lf(a.bloom_threshold, b.bloom_threshold),
        bloom_intensity=lf(a.bloom_intensity, b.bloom_intensity),
        anamorphic_tint=l3(a.anamorphic_tint, b.anamorphic_tint),
        anamorphic_strength=lf(a.anamorphic_strength, b.anamorphic_strength),
        godray_strength=lf(a.godray_strength, b.godray_strength),
        exposure=lf(a.exposure, b.exposure),
        vignette_strength=lf(a.vignette_strength, b.vignette_strength),
        monument_glow=l3(a.monument_glow, b.monument_glow),
        mote_color=(
            int(round(lf(a.mote_color[0], b.mote_color[0]))),
            int(round(lf(a.mote_color[1], b.mote_color[1]))),
            int(round(lf(a.mote_color[2], b.mote_color[2]))),
        ),
        mote_rise=lf(a.mote_rise, b.mote_rise),
        dream_blur=lf(a.dream_blur, b.dream_blur),
        lens_flare=lf(a.lens_flare, b.lens_flare),
        lightning_flash=lf(a.lightning_flash, b.lightning_flash),
        lightning_seed=b.lightning_seed if k >= 0.5 else a.lightning_seed,
        lightning_az=b.lightning_az if k >= 0.5 else a.lightning_az,
        rain_lens=lf(a.rain_lens, b.rain_lens),
        post_fog_max=lf(a.post_fog_max, b.post_fog_max),
        aero_sheen=lf(a.aero_sheen, b.aero_sheen),
        aurora=lf(a.aurora, b.aurora),
    )


def apply_lightning_mood(
    base: AtmospherePreset,
    flash: float,
    seed: float = 0.25,
    az: float = -1.5708,
) -> AtmospherePreset:
    """Dramatically surge world lighting (sun key, sky ambient, rim, bounce & fog) during a thunderbolt."""
    f = max(0.0, min(1.0, float(flash)))
    if f <= 0.005:
        return base

    # Blazing electric storm-light surge dramatically lighting up the entire combat battlefield,
    # fighters, wet board, ocean & monuments while keeping storm-cloud contrast so the bolt pops!
    sc = base.sun_color
    sa = base.sky_ambient
    gb = base.ground_bounce
    rc = base.rim_color
    fc = base.fog_color
    fsc = base.fog_sun_color
    return replace(
        base,
        sun_color=(sc[0] + 1.18 * f, sc[1] + 1.48 * f, sc[2] + 2.15 * f),
        sun_intensity=base.sun_intensity + 0.88 * f,
        sky_ambient=(sa[0] + 0.28 * f, sa[1] + 0.42 * f, sa[2] + 0.68 * f),
        ground_bounce=(gb[0] + 0.16 * f, gb[1] + 0.30 * f, gb[2] + 0.50 * f),
        rim_color=(rc[0] + 1.05 * f, rc[1] + 1.42 * f, rc[2] + 2.10 * f),
        rim_strength=base.rim_strength + 0.75 * f,
        fog_color=(fc[0] + 0.12 * f, fc[1] + 0.20 * f, fc[2] + 0.34 * f),
        fog_sun_color=(fsc[0] + 0.42 * f, fsc[1] + 0.62 * f, fsc[2] + 0.98 * f),
        bloom_intensity=base.bloom_intensity + 0.16 * f,
        exposure=base.exposure + 0.08 * f,
        lightning_flash=f,
        lightning_seed=seed,
        lightning_az=az,
    )


# The 8 corner spots of the plateaus (lamps normally, fir trees at Christmas): x, z
BOARD_CORNERS = ((-1.02, 0.96), (9.02, 0.96), (-1.02, -4.44), (9.02, -4.44),
                 (-1.02, -5.56), (9.02, -5.56), (-1.02, -10.96), (9.02, -10.96))


def christmas_board_lights(t: float, scale: float):
    """Warm fairy-light glow from the 8 corner trees that replace the lamps."""
    pos, col = [], []
    for i, (x, z) in enumerate(BOARD_CORNERS):
        mod = 0.92 + 0.08 * math.sin(t * (1.9 + (i % 3) * 0.4) + i * 1.45)
        pos.append((x, 0.85, z, 6.6))
        col.append((1.00, 0.74, 0.42, 1.55 * mod * scale))
    return pos, col


# Christmas light fixtures in the SKY arenas: the four candy-cane masts, then the big hanging star.
XMAS_MAST = 16.9            # |x| = |z| of the masts, outside the fighting barrier
XMAS_MAST_TOP = 7.6         # height of the string lights above the arena floor
XMAS_STAR_Y = 7.4


def _christmas_arena_lights(t: float) -> tuple[list, list]:
    pos, col = [(0.0, XMAS_STAR_Y, 0.0, 17.0)], [(1.0, 0.80, 0.46, 1.9)]
    for i, (sx, sz) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        mod = 0.93 + 0.07 * math.sin(t * 1.7 + i * 1.6)
        pos.append((sx * (XMAS_MAST - 2.6), XMAS_MAST_TOP - 1.6, sz * (XMAS_MAST - 2.6), 15.0))
        col.append((1.00, 0.66, 0.38, 1.9 * mod))
    return pos, col


def get_board_lights(env: Env, t: float = 0.0, scale: float = 1.0):
    """Return `(pos_rad_vec4s, col_int_vec4s)` for the 8 corner shrine lanterns around the dual plateaus."""
    if scale <= 0.005:
        return [], []
    if festive.active(env):
        return christmas_board_lights(t, scale)
    # World positions match the Blender corner lantern cores (rx = bx, ry = bz, rz = -by)
    red_corners = ((-1.02, 0.28, 0.96), (9.02, 0.28, 0.96), (-1.02, 0.28, -4.44), (9.02, 0.28, -4.44))
    blk_corners = ((-1.02, 0.28, -5.56), (9.02, 0.28, -5.56), (-1.02, 0.28, -10.96), (9.02, 0.28, -10.96))
    if env is Env.LAVA:
        red_rgb, blk_rgb, base_i, rad = (1.00, 0.42, 0.12), (0.24, 0.84, 1.00), 1.95, 7.2
    elif env is Env.SKY:
        red_rgb, blk_rgb, base_i, rad = (1.00, 0.62, 0.44), (0.44, 0.90, 1.00), 1.45, 6.8
    else:
        # Sea chessboard: warm yellowish corner lantern light that clearly lights the corners without washing out wood colors
        red_rgb, blk_rgb, base_i, rad = (1.00, 0.84, 0.42), (1.00, 0.84, 0.42), 1.65, 5.4
    y_lift = 0.05 if env is Env.SEA else 0.0
    pos_out, col_out = [], []
    for idx, (x, y, z) in enumerate(red_corners + blk_corners):
        rgb = red_rgb if idx < 4 else blk_rgb
        if env is Env.LAVA:
            mod = 0.90 + 0.10 * math.sin(t * (5.4 + idx * 0.7) + idx * 1.9) + 0.04 * math.sin(t * 11.7 + idx * 3.1)
        else:
            mod = 0.90 + 0.10 * math.sin(t * (2.3 + (idx % 3) * 0.45) + idx * 1.45)
        pos_out.append((x, y + y_lift, z, rad))
        col_out.append((rgb[0], rgb[1], rgb[2], base_i * mod * scale))
    return pos_out, col_out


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
    """Light fixtures of the arena, plus the string lights and big star at Christmas."""
    pos, col = _arena_fixture_lights(env, arena, t)
    if festive.active(env):
        xp, xc = _christmas_arena_lights(t)
        keep = 14 - len(xp)
        pos, col = pos[:keep] + xp, col[:keep] + xc
    return pos, col


def _arena_fixture_lights(env: Env, arena: Arena | None, t: float = 0.0):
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
