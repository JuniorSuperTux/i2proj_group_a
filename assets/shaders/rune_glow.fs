#version 330
// HDR Glowing Rune, Lantern Fire-Core, Arcane Crystal & Visor Shader
// Animated 3D Voronoi plasma + Fresnel crystal refraction + breathing HDR core.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in vec3 fragLocalPos;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform vec3 u_viewPos;
uniform float u_time;
uniform vec3 u_teamColor;
uniform vec3 u_glowColor;       // Primary emissive colour (amber fire, ember ruby, arcane cyan)
uniform float u_glowIntensity;  // HDR multiplier (e.g. 2.2 .. 3.8)
uniform int u_glowMode;         // 0 = lantern fire, 1 = arcane plasma crystal, 2 = visor slit
uniform float u_hitFlash;
uniform float u_dissolve;
uniform vec3 u_dissolveColor;
uniform int u_hdrMode;

float hash3(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.x + p.y) * p.z);
}

float vnoise3(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(hash3(i), hash3(i + vec3(1, 0, 0)), f.x),
                  mix(hash3(i + vec3(0, 1, 0)), hash3(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(hash3(i + vec3(0, 0, 1)), hash3(i + vec3(1, 0, 1)), f.x),
                  mix(hash3(i + vec3(0, 1, 1)), hash3(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.2);

    vec3 baseCol = (length(u_glowColor) > 0.01) ? u_glowColor : colDiffuse.rgb;
    float pulse = 1.0;
    float swirl = 0.5;

    if (u_glowMode == 0) {
        // Warm rising lantern candle flame plasma
        vec3 p = fragLocalPos * 14.0 - vec3(0.0, u_time * 4.5, 0.0);
        swirl = 0.65 * vnoise3(p) + 0.35 * vnoise3(p * 2.3 + vec3(0.0, -u_time * 3.0, 0.0));
        pulse = 0.85 + 0.18 * sin(u_time * 11.0 + fragPosition.y * 12.0) + 0.12 * cos(u_time * 17.3);
    } else if (u_glowMode == 1) {
        // Arcane crystal / ember rune medallion with drifting internal energy filaments
        vec3 p = fragLocalPos * 18.0 + vec3(sin(u_time * 1.4), cos(u_time * 1.1), u_time * 1.6);
        float n1 = vnoise3(p);
        float n2 = vnoise3(p * 2.4 - u_time * 2.2);
        swirl = smoothstep(0.35, 0.88, 0.55 * n1 + 0.45 * n2);
        pulse = 0.88 + 0.15 * sin(u_time * 4.2);
    } else {
        // Sharp cyber-helm / spectacle glowing visor sweep
        float sweep = 0.5 + 0.5 * sin(fragLocalPos.x * 26.0 - u_time * 5.0);
        swirl = mix(0.75, 1.0, sweep);
        pulse = 0.94 + 0.08 * sin(u_time * 6.0);
    }

    vec3 hotCore = mix(baseCol, vec3(1.0, 0.96, 0.88), clamp(swirl * 0.65 + (1.0 - NdotV) * 0.25, 0.0, 0.85));
    vec3 rimGlow = mix(baseCol, u_teamColor, 0.25) * fresnel * 1.45;
    vec3 color = (hotCore * (0.75 + 0.65 * swirl) + rimGlow) * u_glowIntensity * pulse;

    color = mix(color, vec3(1.6), u_hitFlash * 0.6);
    if (u_dissolve > 0.0) {
        float n = 0.65 * vnoise3(fragLocalPos * 12.0) + 0.35 * hash3(floor(fragLocalPos * 36.0));
        if (n < u_dissolve) discard;
        float edge = 1.0 - smoothstep(u_dissolve, u_dissolve + 0.12, n);
        color += u_dissolveColor * edge * 6.0;
    }
    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + max(color - vec3(0.75), vec3(0.0)) * 0.45);
    }
    finalColor = vec4(color, 1.0);
}
