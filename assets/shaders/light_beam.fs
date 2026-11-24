#version 330
// Volumetric Sky-Piercing Celestial Pillar Light Beam Shader (Additive).
// Renders soft, view-angle-faded beams shooting from the Sky Imperial Palace obelisk crowns
// all the way up until the rays meet the sky dome, with animated rising light filaments.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_beamColor;
uniform vec3 u_coreColor;
uniform float u_time;
uniform float u_beamIntensity;
uniform float u_yMin;
uniform float u_yMax;
uniform int u_hdrMode;

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash12(i);
    float b = hash12(i + vec2(1.0, 0.0));
    float c = hash12(i + vec2(0.0, 1.0));
    float d = hash12(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    // Soft cylindrical edge falloff so beam edges dissolve seamlessly with zero hard polygon outline
    float facing = abs(dot(N, V));
    float edgeSoft = pow(clamp(facing, 0.0, 1.0), 1.65);
    float coreHot = pow(clamp(facing, 0.0, 1.0), 4.2);

    float hNorm = clamp((fragPosition.y - u_yMin) / max(u_yMax - u_yMin, 1.0), 0.0, 1.0);
    // Smooth launch fade at very base (0..1%) and luminous dome-touch dissipation at the top (82%..100%)
    float baseFade = smoothstep(0.0, 0.012, hNorm);
    float topFade = 1.0 - smoothstep(0.84, 1.0, hNorm);
    // Bright emitter burst near the pillar crown + subtle luminous flare where ray kisses the sky dome
    float crownBoost = 1.0 + 1.45 * exp(-hNorm * 24.0);
    float domeKiss = 1.0 + 0.55 * exp(-pow((hNorm - 0.80) * 6.5, 2.0));

    // Animated upward-streaming celestial light filaments along the ray
    float uAng = fragTexCoord.x * 6.0;
    float stream1 = vnoise(vec2(uAng, fragPosition.y * 0.16 - u_time * 2.4));
    float stream2 = vnoise(vec2(uAng * 2.0 + 3.7, fragPosition.y * 0.34 - u_time * 4.1));
    float filaments = 0.72 + 0.28 * (stream1 * 0.65 + stream2 * 0.35);

    vec3 col = mix(u_beamColor, u_coreColor, coreHot * 0.85);
    float energy = edgeSoft * baseFade * topFade * crownBoost * domeKiss * filaments * u_beamIntensity;
    vec3 outCol = col * energy;

    if (u_hdrMode == 0) {
        outCol = outCol / (vec3(1.0) + outCol * 0.38);
    }
    finalColor = vec4(outCol, clamp(energy * 0.9, 0.0, 1.0));
}
