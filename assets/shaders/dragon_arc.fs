#version 330 core
// General — Dragon Wind Arc (Combat Physics Spec §4.2.1): emissive fresnel-style edge
// glow with scrolling dragon-scale noise inside a golden-crimson crescent.
in vec2 fragTexCoord;   // x along the arc (0..1), y across (0 = inner, 1 = outer edge)
out vec4 finalColor;

uniform float u_time;
uniform float u_life;   // 1 → 0

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }

void main() {
    float across = fragTexCoord.y;
    float along = fragTexCoord.x;
    float edge = pow(across, 4.0);                         // bright leading edge
    float body = smoothstep(0.0, 0.4, across) * (1.0 - smoothstep(0.85, 1.0, across));
    vec2 cell = vec2(along * 24.0 - u_time * 6.0, across * 5.0);
    vec2 f = fract(cell) - 0.5;
    float scale = smoothstep(0.5, 0.2, length(f)) * (0.5 + 0.5 * hash(floor(cell)));
    float tips = sin(along * 3.14159);
    vec3 gold = vec3(1.0, 0.78, 0.25), crimson = vec3(1.0, 0.12, 0.18);
    vec3 col = mix(crimson, gold, edge + 0.3 * scale);
    float a = (edge * 1.5 + body * 0.35 * scale) * tips * u_life;
    if (a < 0.01) discard;
    finalColor = vec4(col * 2.2, clamp(a, 0.0, 1.0));
}
