"""AAA Graphics Quality presets (LOW / MEDIUM / HIGH / ULTRA).

`ULTRA` preserves the original uncompromised cinematic graphics (native resolution,
2048px PCSS contact-hardening shadows, 8-tap point-light shadow PCF across all
14 arena lights, 20-octave storm clouds, half-res 18-tap god rays + dual bloom,
edge lens chromatic aberration, and full-res global illumination).

Lower tiers progressively scale 3D render resolution (while keeping 2D HUD/UI at
100% native sharpness), shadow resolutions, PCF tap counts, active point lights,
bloom/god-ray passes, and GI defaults so integrated GPUs (e.g. XQ_NO_PRIME) run
smoothly at 55-90+ FPS.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QualityPreset:
    key: str                     # "low" | "medium" | "high" | "ultra"
    label: str                   # "LOW" | "MEDIUM" | "HIGH" | "ULTRA"
    short_tag: str               # FPS overlay tag
    tier: int                    # Shader u_quality uniform: 0=low, 1=medium, 2=high, 3=ultra
    render_scale: float          # 3D framebuffer scale (HUD always renders at 1.0 native)
    shadow_size: int             # Directional sun / spotlight shadow map resolution
    pt_shadow_size: int          # 2x2 point-light atlas resolution (0 = disabled; analytic only)
    max_arena_lights: int        # Max point lights shaded on arena floor
    max_char_lights: int         # Max point lights shaded on fighters
    bloom_divisor: int           # 2 = half-res (Ultra), 4 = quarter-res (Low/Med/High)
    bloom_dual_pass: bool        # True = 2 isotropic + 2 anamorphic blur passes (Ultra)
    godrays_enabled: bool        # Screen-space crepuscular sun shafts
    mote_ratio: float            # Fraction of ambient drifting motes drawn
    default_rt: bool             # Recommended Global Illumination state when selecting tier
    default_rt_half: bool        # Recommended GI resolution when selecting tier
    default_fxaa: bool           # Recommended FXAA state when selecting tier
    summary: str                 # Concise Settings tooltip description


QUALITY_ORDER: tuple[str, ...] = ("low", "medium", "high", "ultra")

PRESETS: dict[str, QualityPreset] = {
    "low": QualityPreset(
        key="low",
        label="LOW",
        short_tag="LOW",
        tier=0,
        render_scale=0.70,
        shadow_size=1024,
        pt_shadow_size=0,
        max_arena_lights=4,
        max_char_lights=4,
        bloom_divisor=4,
        bloom_dual_pass=False,
        godrays_enabled=False,
        mote_ratio=0.25,
        default_rt=False,
        default_rt_half=True,
        default_fxaa=True,
        summary="70% 3D scale (native HUD), 1K shadows, 4 hero lights, soft bloom. Max FPS on integrated GPUs.",
    ),
    "medium": QualityPreset(
        key="medium",
        label="MEDIUM",
        short_tag="MED",
        tier=1,
        render_scale=0.85,
        shadow_size=1024,
        pt_shadow_size=512,
        max_arena_lights=6,
        max_char_lights=4,
        bloom_divisor=4,
        bloom_dual_pass=False,
        godrays_enabled=True,
        mote_ratio=0.55,
        default_rt=False,
        default_rt_half=True,
        default_fxaa=True,
        summary="85% 3D scale (native HUD), 1K soft shadows, point-light shadows & god rays. Smooth ~60 FPS on iGPU.",
    ),
    "high": QualityPreset(
        key="high",
        label="HIGH",
        short_tag="HIGH",
        tier=2,
        render_scale=1.00,
        shadow_size=2048,
        pt_shadow_size=1024,
        max_arena_lights=14,
        max_char_lights=6,
        bloom_divisor=4,
        bloom_dual_pass=False,
        godrays_enabled=True,
        mote_ratio=1.00,
        default_rt=True,
        default_rt_half=True,
        default_fxaa=True,
        summary="100% native resolution, 2K shadows, 1K soft point-light shadow atlas, all lights & half-res GI.",
    ),
    "ultra": QualityPreset(
        key="ultra",
        label="ULTRA",
        short_tag="ULTRA",
        tier=3,
        render_scale=1.00,
        shadow_size=2048,
        pt_shadow_size=1024,
        max_arena_lights=14,
        max_char_lights=14,
        bloom_divisor=2,
        bloom_dual_pass=True,
        godrays_enabled=True,
        mote_ratio=1.00,
        default_rt=True,
        default_rt_half=False,
        default_fxaa=True,
        summary="Uncompromised original graphics: 2K PCSS shadows, 8-tap point shadows, half-res bloom/god rays & full-res GI.",
    ),
}


def parse_quality(value: str | None) -> str:
    v = (value or "high").strip().lower()
    return v if v in PRESETS else "high"


def get_quality_preset(value: str | None) -> QualityPreset:
    return PRESETS[parse_quality(value)]
