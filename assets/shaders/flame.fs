#version 330
// Real-time Wavering 3D Fire Fragment Shader.
// Animated hot white-gold base -> blazing amber mid -> flickering crimson flame tips.
in vec3 fragPosition;
in vec2 fragTexCoord;
in float fragTip;

out vec4 finalColor;

uniform float u_time;
uniform int u_hdrMode;

float hash21(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.5);
    return fract(p.x * p.y);
}

float noise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(hash21(i), hash21(i + vec2(1.0, 0.0)), f.x),
        mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), f.x),
        f.y
    );
}

void main() {
    float t = u_time;
    vec2 nUV = vec2(fragTexCoord.x * 5.0 + fragPosition.x * 0.7, fragTip * 3.2 - t * 4.6);
    float n1 = noise2(nUV);
    float n2 = noise2(nUV * 2.1 + vec2(t * 1.4, -t * 3.8));
    float flicker = n1 * 0.65 + n2 * 0.35;

    // Erode upper tips organically so flames look wispy & dancing instead of solid cones
    float alphaCut = smoothstep(0.95, 0.38, fragTip - (flicker - 0.5) * 0.38);
    if (alphaCut < 0.08) discard;

    // Physical blackbody fire color ramp: incandescent white-yellow core -> rich amber -> deep crimson tip
    vec3 colBase = vec3(2.8, 2.35, 1.15);
    vec3 colMid  = vec3(2.4, 1.05, 0.20);
    vec3 colTip  = vec3(1.5, 0.24, 0.04);

    float heat = clamp(1.0 - fragTip * 0.92 + (flicker - 0.45) * 0.45, 0.0, 1.0);
    vec3 col = mix(colTip, colMid, smoothstep(0.08, 0.52, heat));
    col = mix(col, colBase, smoothstep(0.55, 0.96, heat));
    col *= (0.88 + 0.28 * flicker);

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + col * 0.45);
    }
    finalColor = vec4(col, 1.0);
}
