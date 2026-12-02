#version 330
// Volumetric Board Lantern Light Ray Shader (Additive).
// Renders soft, grazing-faded conical light shafts beaming from the Sea chessboard's
// 8 corner shrine lanterns inward across the lacquered rosewood & smoked-ebony plateaus.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_rayColor;
uniform vec3 u_coreColor;
uniform float u_time;
uniform float u_rayIntensity;
uniform float u_phase;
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
    // Soft view-angle Fresnel falloff so cone silhouettes melt invisibly into the air
    float facing = abs(dot(N, V));
    float edgeSoft = pow(clamp(facing, 0.0, 1.0), 1.85);
    float coreHot = pow(clamp(facing, 0.0, 1.0), 4.4);

    // fragTexCoord.y runs 0.0 (at lantern bulb) -> 1.0 (far tip across the chessboard)
    float tRay = clamp(fragTexCoord.y, 0.0, 1.0);
    float baseFade = smoothstep(0.0, 0.055, tRay);
    float tipFade = pow(1.0 - tRay, 1.75);
    float bulbBurst = 1.0 + 1.55 * exp(-tRay * 6.5);

    // Subtle animated misty light filaments streaming outward from the lantern across the board
    float uAng = fragTexCoord.x * 5.0 + u_phase;
    float s1 = vnoise(vec2(uAng, tRay * 4.5 - u_time * 1.15));
    float s2 = vnoise(vec2(uAng * 2.1 + 3.7, tRay * 8.0 - u_time * 1.95));
    float filaments = 0.76 + 0.24 * (s1 * 0.65 + s2 * 0.35);

    vec3 col = mix(u_rayColor, u_coreColor, coreHot * 0.80 * (1.0 - tRay * 0.55));
    float energy = edgeSoft * baseFade * tipFade * bulbBurst * filaments * u_rayIntensity;
    vec3 outCol = col * energy;

    if (u_hdrMode == 0) {
        outCol = outCol / (vec3(1.0) + outCol * 0.35);
    }
    finalColor = vec4(outCol, clamp(energy * 0.9, 0.0, 1.0));
}
