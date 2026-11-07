#version 330
// Splash ripples on the battlefield surface, wet puddles and glowing scorch
// marks on the plateaus (CLAUDE.md 11.3 / 12.2).
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_age;      // 0..1 normalised lifetime
uniform int u_style;      // 0 = expanding ripple rings, 1 = puddle on wood, 2 = glowing scorch
uniform float u_seed;
uniform vec3 u_color;     // ring colour per battlefield (12.2)

float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233)) + u_seed) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv) * 2.0;           // 0 centre .. 1 edge
    if (u_style == 0) {
        float a = 0.0;
        for (int i = 0; i < 3; i++) {
            float front = u_age * (1.0 - 0.22 * float(i));
            float w = 0.035 + 0.05 * u_age;
            a += exp(-pow((r - front) / w, 2.0)) * (1.0 - 0.3 * float(i));
        }
        a *= (1.0 - u_age) * smoothstep(1.0, 0.85, r);
        a += (1.0 - smoothstep(0.0, max(u_age * 0.6, 0.05), r)) * 0.08 * (1.0 - u_age) * (1.0 - u_age);
        if (a < 0.01) discard;
        finalColor = vec4(u_color, clamp(a, 0.0, 1.0) * 0.55);
    } else if (u_style == 2) {
        float edge = 0.55 + 0.3 * noise(uv * 9.0);
        float m = 1.0 - smoothstep(edge - 0.15, edge, r);
        float glow = (1.0 - smoothstep(0.0, edge * 0.7, r)) * (1.0 - smoothstep(0.0, 0.6, u_age));
        float a = m * (1.0 - smoothstep(0.6, 1.0, u_age));
        if (a < 0.01) discard;
        vec3 c = mix(vec3(0.03, 0.015, 0.01), vec3(1.0, 0.42, 0.06) * 1.6, glow);
        finalColor = vec4(c, a * (0.6 + 0.4 * glow));
    } else {
        float edge = 0.62 + 0.25 * noise(uv * 7.0) + 0.1 * noise(uv * 17.0);
        float m = 1.0 - smoothstep(edge - 0.12, edge, r);
        float fadeOut = 1.0 - smoothstep(0.55, 1.0, u_age);
        float rim = smoothstep(edge - 0.25, edge - 0.05, r) * m;
        float a = m * fadeOut;
        if (a < 0.01) discard;
        // dark wet wood with a cool glossy rim highlight
        vec3 c = mix(vec3(0.02, 0.03, 0.05), vec3(0.45, 0.70, 0.85), rim * 0.6);
        finalColor = vec4(c, a * (0.45 + 0.35 * rim));
    }
}
