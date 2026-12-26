#version 330
// SKY battlefield backdrop (CLAUDE.md 12.1): bright zenith-to-horizon gradient,
// warm sun glow and faint high cirrus streaks.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;
uniform float u_christmas;      // 1 = Christmas Eve night sky

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_resolution;          // (0,0) bottom-left
    vec2 c = (gl_FragCoord.xy - 0.5 * u_resolution) / u_resolution.y;
    vec3 zenith = vec3(0.10, 0.28, 0.58);
    vec3 horizon = vec3(0.62, 0.78, 0.92);
    vec3 col = mix(horizon, zenith, smoothstep(0.15, 1.0, uv.y));
    vec2 sun = vec2(0.42, 0.38);
    float d = length(c - sun);
    col += vec3(1.0, 0.86, 0.62) * (0.55 * exp(-d * 7.0) + 0.18 * exp(-d * 2.2));
    float cirrus = noise(vec2(c.x * 3.0 + u_time * 0.01, c.y * 22.0)) * noise(vec2(c.x * 7.0 - u_time * 0.015, c.y * 9.0));
    col += vec3(1.0) * smoothstep(0.35, 0.8, cirrus) * 0.12 * smoothstep(0.3, 0.8, uv.y);
    if (u_christmas > 0.5) {
        col = mix(vec3(0.20, 0.17, 0.30), vec3(0.018, 0.035, 0.11), smoothstep(0.05, 0.95, uv.y));
        float n = noise(vec2(c.x * 1.7 + u_time * 0.02, c.y * 1.3 - u_time * 0.01));
        float band = exp(-pow((n - 0.5) * 6.0, 2.0)) * smoothstep(0.25, 0.75, uv.y);
        col += mix(vec3(0.06, 0.42, 0.26), vec3(0.18, 0.12, 0.46), smoothstep(0.45, 1.0, uv.y)) * band * 0.42;
        vec2 g = c * 62.0, id = floor(g);
        float h = hash(id);
        float tw = 0.55 + 0.45 * sin(u_time * (1.5 + 3.0 * h) + h * 60.0);
        col += vec3(0.9, 0.95, 1.0) * step(0.955, h) * smoothstep(0.16, 0.0, length(fract(g) - 0.5)) * tw;
    }
    finalColor = vec4(col, 1.0);
}
