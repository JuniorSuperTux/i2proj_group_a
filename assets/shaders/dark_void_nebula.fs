#version 330
// Low-resolution cached nebula layer for dark_void.fs.
// Outputs (nebula_rgb, cloud_density) via raw RGBA write so full-res void
// compositing can apply sharp stars, core glow and vignette cheaply.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;
uniform vec3 u_glow;    // per-battlefield glow tint (12.1)
uniform vec3 u_base;
uniform int u_quality;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    int oct = (u_quality >= 3) ? 5 : ((u_quality == 2) ? 4 : ((u_quality == 1) ? 3 : 2));
    float v = 0.0, a = 0.5;
    mat2 r = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 5; ++i) {
        if (i >= oct) break;
        v += a * noise(p); p = r * p * 2.03 + 11.7; a *= 0.5;
    }
    return v;
}

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    float t = u_time * 0.015;

    vec2 q = vec2(fbm(uv * 1.6 + t), fbm(uv * 1.6 - t + 4.3));
    float n = fbm(uv * 2.2 + q * 1.8 + vec2(t * 2.0, -t));
    float n2 = fbm(uv * 3.7 - q * 1.2 + 8.0);
    float lanes = smoothstep(0.35, 0.75, fbm(uv * 5.0 + q * 3.0 + 2.0));

    vec3 c1 = u_glow * 6.0 + vec3(0.05, 0.0, 0.08);
    vec3 c2 = vec3(0.35, 0.10, 0.55) * 0.55;
    vec3 c3 = vec3(0.05, 0.25, 0.45) * 0.5;
    vec3 neb = mix(c2, c1, smoothstep(0.3, 0.8, n));
    neb = mix(neb, c3, smoothstep(0.55, 0.85, n2) * 0.6);
    float density = smoothstep(0.38, 0.95, n) * (1.0 - 0.75 * lanes);
    vec3 color = u_base + neb * density * 0.75;

    finalColor = vec4(color, density);
}
