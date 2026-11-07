#version 330
// LAVA battlefield surface (CLAUDE.md 12.1): slow-churning dark crust broken by
// glowing molten cracks that pulse and flow, hotter in the troughs, with heat
// shimmer and received shadows.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in float fragWave;
in float fragChop;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_lightColor;
uniform vec2 u_fadeCenter;
uniform vec2 u_fadeRange;

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { v += a * noise(p); p = p * 2.03 + vec2(1.3, 7.1); a *= 0.5; }
    return v;
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float s = 0.0;
    for (int x = -1; x <= 1; ++x)
        for (int y = -1; y <= 1; ++y)
            s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
    return s / 9.0;
}

void main() {
    float t = u_time;
    vec2 w = fragPosition.xz * 0.35;
    vec2 flow = vec2(fbm(w * 0.5 + t * 0.02), fbm(w * 0.5 - t * 0.017 + 4.0));
    float n = fbm(w + flow * 2.2);
    // Cracks: thin ridges where the noise crosses its midline.
    float crack = 1.0 - smoothstep(0.0, 0.04, abs(n - 0.5));
    float crack2 = 1.0 - smoothstep(0.0, 0.02, abs(fbm(w * 2.3 - flow) - 0.5));
    float trough = clamp(-fragWave * 0.5 + 0.5, 0.0, 1.0);
    float heat = clamp(crack * 0.85 + crack2 * 0.45 + trough * 0.22, 0.0, 1.0);
    heat *= 0.75 + 0.25 * sin(t * 1.7 + n * 12.0);

    vec3 crust = mix(vec3(0.05, 0.03, 0.03), vec3(0.16, 0.08, 0.06), fbm(w * 4.0));
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 Ls = normalize(u_spotlightPos - fragPosition);
    float diff = max(dot(N, Ls), 0.0);
    float spec = pow(max(dot(N, normalize(Ls + V)), 0.0), 40.0) * (1.0 - heat);
    float shadow = shadowAt(fragPosLightSpace);
    vec3 col = crust * (0.35 + 0.9 * diff * (1.0 - 0.6 * shadow)) + u_lightColor * spec * 0.12;

    vec3 molten = mix(vec3(0.9, 0.18, 0.02), vec3(1.0, 0.75, 0.25), heat * heat);
    col = mix(col, molten * 1.35, heat);

    float d = length(fragPosition.xz - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(col, fade);
}
