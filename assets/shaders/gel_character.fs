#version 330 core
// Personified Character Gel Subsurface Shader (CLAUDE.md §9.2) + Cracking Material
// Progression (§11.4). Applied exclusively to character BODY meshes.
//   HP > 75%        clean translucent gel
//   25% .. 75%      procedural hairline fractures
//   HP < 25%        deep glowing magma / energy fissures
in vec3 fragPosition;
in vec3 fragLocalPos;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;     // Crimson (1.0, 0.16, 0.29) or Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform float u_hpRatio;      // 0..1
uniform float u_hitFlash;     // 0..1 white flash on damage / clash
uniform float u_shatter;      // 0..1 death dissolve
uniform float u_ghost;        // >0: Advisor shadow-blur after-image
uniform vec3 u_pointPos;        // dynamic flash light (clash sparks / muzzle flash)
uniform vec3 u_pointColor;
uniform float u_pointIntensity;

vec3 pointLight(vec3 N, vec3 P) {
    if (u_pointIntensity <= 0.0) return vec3(0.0);
    vec3 d = u_pointPos - P;
    float dist = length(d);
    float att = clamp(1.0 - dist / 4.0, 0.0, 1.0);      // R = 4.0 m
    return u_pointColor * u_pointIntensity * 0.08 * att * att * max(dot(N, d / max(dist, 1e-4)), 0.0);
}

vec3 hash3(vec3 p) {
    p = vec3(dot(p, vec3(127.1, 311.7, 74.7)), dot(p, vec3(269.5, 183.3, 246.1)), dot(p, vec3(113.5, 271.9, 124.6)));
    return fract(sin(p) * 43758.5453123);
}

// Distance to the nearest Voronoi cell border (crack network).
float voronoiEdge(vec3 p) {
    vec3 ip = floor(p);
    vec3 fp = fract(p);
    float d1 = 8.0, d2 = 8.0;
    for (int z = -1; z <= 1; ++z)
    for (int y = -1; y <= 1; ++y)
    for (int x = -1; x <= 1; ++x) {
        vec3 g = vec3(x, y, z);
        vec3 r = g + hash3(ip + g) - fp;
        float d = dot(r, r);
        if (d < d1) { d2 = d1; d1 = d; } else if (d < d2) { d2 = d; }
    }
    return sqrt(d2) - sqrt(d1);
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 3.0);

    // Key light from above-front so the gel volume reads in the arena.
    vec3 L = normalize(vec3(0.3, 1.0, 0.5));
    float wrap = clamp((dot(N, L) + 0.4) / 1.4, 0.0, 1.0);

    vec3 innerGlow = u_teamColor * (0.45 + 0.25 * sin(u_time * 3.0));
    vec3 rimGlow = u_teamColor * fresnel * 2.5;
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.05), u_teamColor * 0.35, fresnel);
    vec3 color = baseGel * (0.6 + 0.8 * wrap) + innerGlow * 0.6 * (0.5 + 0.5 * wrap) + rimGlow;

    // Specular sheen on the gel surface.
    vec3 H = normalize(L + V);
    color += vec3(0.9) * pow(max(dot(N, H), 0.0), 48.0) * 0.6;

    // ── Cracking progression ─────────────────────────────────────────────
    float damage = 1.0 - u_hpRatio;
    if (u_hpRatio <= 0.75) {
        float e = voronoiEdge(fragLocalPos * 9.0);
        float hair = 1.0 - smoothstep(0.0, 0.035, e);
        float stage = smoothstep(0.75, 0.55, u_hpRatio);     // fade fractures in
        color = mix(color, vec3(0.01, 0.01, 0.015), hair * stage * 0.85);
        color += u_teamColor * hair * stage * 0.35;
    }
    if (u_hpRatio < 0.25) {
        float e = voronoiEdge(fragLocalPos * 4.0 + vec3(0.0, u_time * 0.05, 0.0));
        float fissure = 1.0 - smoothstep(0.0, 0.09, e);
        float pulse = 0.7 + 0.3 * sin(u_time * 6.0 + fragLocalPos.y * 8.0);
        float stage = smoothstep(0.25, 0.10, u_hpRatio) * 0.6 + 0.4;
        vec3 magma = mix(vec3(1.0, 0.25, 0.02), vec3(1.0, 0.85, 0.3), fissure);
        color = mix(color, magma * 3.0 * pulse, fissure * stage);
    }

    color += pointLight(N, fragPosition);
    color = mix(color, vec3(1.6), u_hitFlash * 0.7);

    float alpha = 0.88;
    if (u_shatter > 0.0) {
        float n = hash3(floor(fragLocalPos * 14.0)).x;
        if (n < u_shatter) discard;
        color += vec3(1.0, 0.6, 0.3) * (1.0 - smoothstep(u_shatter, u_shatter + 0.06, n)) * 2.0;
    }
    if (u_ghost > 0.0) {
        color = mix(vec3(0.02, 0.0, 0.05), u_teamColor * 0.8, fresnel + 0.2);
        alpha = 0.32 * u_ghost;
    }
    finalColor = vec4(color, alpha);
}
