#version 330
// Procedural wood texture baker: u_mode 0 = albedo, 1 = tangent-space normal.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec3 u_light;
uniform vec3 u_dark;
uniform vec3 u_fleck;     // lacquer / gold flecks
uniform float u_seed;
uniform float u_ringFreq;
uniform int u_mode;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7)) + u_seed * 17.13) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 6; i++) { v += a * noise(p); p = p * 2.03 + vec2(1.7, 9.2); a *= 0.5; }
    return v;
}
float grain(vec2 uv) {
    float warp = fbm(uv * vec2(1.6, 5.0)) * 2.4;
    float rings = uv.y * u_ringFreq + warp * 3.2 + 0.7 * sin(uv.x * 3.1 + u_seed);
    float r = fract(rings);
    float band = smoothstep(0.0, 0.18, r) * (1.0 - smoothstep(0.5, 1.0, r));
    float pores = noise(uv * vec2(9.0, 260.0)) * 0.5 + noise(uv * vec2(4.0, 120.0)) * 0.5;
    return clamp(0.62 * band + 0.38 * pores, 0.0, 1.0);
}

void main() {
    vec2 uv = fragTexCoord;
    if (u_mode == 0) {
        float g = grain(uv);
        vec3 c = mix(u_dark, u_light, g);
        float fleck = smoothstep(0.82, 0.95, noise(uv * vec2(14.0, 340.0))) * smoothstep(0.4, 0.8, g);
        c = mix(c, u_fleck, fleck * 0.45);
        c *= 0.88 + 0.24 * fbm(uv * 3.0);
        finalColor = vec4(c, 1.0);
    } else {
        float e = 1.0 / 1024.0;
        float h = grain(uv);
        float hx = grain(uv + vec2(e, 0.0));
        float hy = grain(uv + vec2(0.0, e));
        vec3 n = normalize(vec3((h - hx) * 2.2, (h - hy) * 2.2, 1.0));
        finalColor = vec4(n * 0.5 + 0.5, 1.0);
    }
}
