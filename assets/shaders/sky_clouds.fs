#version 330
// SKY battlefield surface (CLAUDE.md 12.1): a billowing cloud sea far below the
// plateaus. Domain-warped fbm puffs lit from above, blue self-shadowing in the
// valleys, silver rims at grazing angles, fading into the sky backdrop.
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
    for (int i = 0; i < 5; i++) { v += a * noise(p); p = p * 2.07 + vec2(3.1, 1.7); a *= 0.5; }
    return v;
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float s = 0.0;
    for (int x = -2; x <= 2; ++x)
        for (int y = -2; y <= 2; ++y)
            s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 3.0).r) ? 1.0 : 0.0;
    return s / 25.0;
}

void main() {
    float t = u_time;
    vec2 w = fragPosition.xz * 0.16;
    vec2 warp = vec2(fbm(w + vec2(t * 0.012, 0.0)), fbm(w + vec2(5.2, t * 0.009)));
    float h = fbm(w * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    float puff = smoothstep(0.25, 0.85, h);

    // Height-field normal from the cloud density for billow lighting.
    float e = 0.05;
    float hx = fbm((w + vec2(e, 0.0)) * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    float hz = fbm((w + vec2(0.0, e)) * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    vec3 N = normalize(vec3((h - hx) * 9.0, 1.0, (h - hz) * 9.0) + (normalize(fragNormal) - vec3(0, 1, 0)));

    vec3 L = normalize(vec3(0.35, 1.0, -0.25));
    float diff = clamp(dot(N, L) * 0.6 + 0.4, 0.0, 1.0);
    vec3 V = normalize(u_viewPos - fragPosition);
    float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0);

    vec3 shadowBlue = vec3(0.45, 0.58, 0.78);
    vec3 lit = vec3(1.0, 0.97, 0.92);
    vec3 col = mix(shadowBlue, lit, diff * (0.55 + 0.45 * puff));
    col = mix(col * 0.85, col, puff);
    col += vec3(1.0, 0.9, 0.75) * rim * 0.25;
    float shadow = shadowAt(fragPosLightSpace);
    col *= 1.0 - 0.35 * shadow;

    float d = length(fragPosition.xz - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(col, fade * (0.75 + 0.25 * puff));
}
