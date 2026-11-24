#version 330
// Final Cinematic HDR Composite:
// Combines HDR scene + multi-radius bloom + warm horizontal anamorphic streak
// + subtle edge lens chromatic aberration + ACES filmic tone mapping + grading + vignette.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;        // Full-res HDR scene (post-RT / FXAA)
uniform sampler2D u_bloomTex;      // Soft isotropic HDR bloom
uniform sampler2D u_anamorphicTex; // Wide horizontal anamorphic streak flare
uniform vec2 u_resolution;

uniform float u_bloomIntensity;
uniform vec3 u_anamorphicTint;
uniform float u_anamorphicStrength;
uniform float u_exposure;
uniform float u_vignetteStrength;
uniform float u_letterbox;         // 0..1 cinematic widescreen bars (intro / ult)
uniform int u_hdrMode;             // 1 = 16-bit HDR + ACES filmic, 0 = SDR-calibrated output

// Narkowicz ACES Filmic Tone Mapping approximation (cinematic anime/film response)
vec3 acesFilm(vec3 x) {
    const float a = 2.51;
    const float b = 0.03;
    const float c = 2.43;
    const float d = 0.59;
    const float e = 0.14;
    return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

void main() {
    // Smooth cinematic letterbox bars during intro & ultimate activations
    if (u_letterbox > 0.002) {
        float barH = 0.095 * u_letterbox;
        if (fragTexCoord.y < barH || fragTexCoord.y > 1.0 - barH) {
            finalColor = vec4(0.01, 0.01, 0.015, 1.0);
            return;
        }
    }

    vec2 centered = fragTexCoord - vec2(0.5);
    float r2 = dot(centered, centered);

    // Ultra-subtle edge-only lens chromatic aberration (0 in center, ~1.5 px at corners)
    vec2 px = 1.0 / max(u_resolution, vec2(1.0));
    vec2 caOff = centered * (r2 * 4.5) * px;
    vec3 hdr;
    hdr.r = texture(texture0, clamp(fragTexCoord + caOff, vec2(0.001), vec2(0.999))).r;
    hdr.g = texture(texture0, fragTexCoord).g;
    hdr.b = texture(texture0, clamp(fragTexCoord - caOff, vec2(0.001), vec2(0.999))).b;

    vec3 bloom = texture(u_bloomTex, fragTexCoord).rgb;
    vec3 anam = texture(u_anamorphicTex, fragTexCoord).rgb;

    // Combine scene + soft glow + subtle horizontal horizon flare
    if (u_hdrMode != 0) {
        vec3 col = hdr
                 + bloom * u_bloomIntensity
                 + anam * u_anamorphicTint * u_anamorphicStrength;
        // Full HDR exposure & ACES filmic tone mapping
        col *= u_exposure;
        col = acesFilm(col);
        // Subtle cinematic S-curve contrast & saturation lift
        col = mix(col, col * col * (3.0 - 2.0 * col), 0.16);
        float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = mix(vec3(l), col, 1.08);
        float vig = 1.0 - smoothstep(0.22, 0.86, r2) * u_vignetteStrength;
        col *= vig;
        finalColor = vec4(clamp(col, 0.0, 1.0), 1.0);
    } else {
        // SDR-calibrated composite: soft-compressed 8-bit scene + gentle SDR bloom,
        // preserving rich skies, crisp silhouettes, and readable shadows on non-HDR screens.
        vec3 col = hdr
                 + bloom * (u_bloomIntensity * 0.85)
                 + anam * u_anamorphicTint * (u_anamorphicStrength * 0.75);
        col *= u_exposure * 1.12;
        // Gentle SDR highlight rolloff (prevents crushing mids since inputs are already SDR-rolled)
        col = col / (vec3(1.0) + max(col - vec3(0.65), vec3(0.0)) * 0.55);
        col = mix(col, col * col * (3.0 - 2.0 * col), 0.14);
        float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = mix(vec3(l), col, 1.06);
        float vig = 1.0 - smoothstep(0.22, 0.86, r2) * u_vignetteStrength;
        col *= vig;
        finalColor = vec4(clamp(col, 0.0, 1.0), 1.0);
    }
}
