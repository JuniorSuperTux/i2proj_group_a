#version 330
// Personified Character Gel Subsurface Shader (CLAUDE.md Section 9.2), lit by the
// board spotlight and battlefield bounce light (Section 1.2), and extended with
// the cracking progression (13.4), shatter dissolve, hit flash, the Advisor's
// shadow after-images and the clash flash light (14.7).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in vec3 fragLocalPos;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;     // Crimson Red (1.0, 0.16, 0.29) or Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform sampler2D u_emblemTex; // Embedded Kanji Glyph Texture (the piece's own glyph inlay)

uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_spotlightDir;
uniform float u_cosInner;
uniform float u_cosOuter;
uniform vec3 u_lightColor;
uniform vec3 u_bounceColor;

uniform float u_hpRatio;      // 1 = intact
uniform float u_hitFlash;
uniform float u_shatter;      // 0..1 death dissolve
uniform float u_ghost;        // >0: shadow after-image
uniform vec3 u_ghostTint;     // non-zero: dash after-image colour (19.1, Sandevistan style)
uniform vec3 u_flashPos;      // dynamic flash light (clash sparks / muzzle flash)
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    float bias = max(0.0015 * (1.0 - dot(N, L)), 0.0005);
    float s = 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    for (int x = -1; x <= 1; ++x)
        for (int y = -1; y <= 1; ++y)
            s += p.z - bias > texture(u_shadowMap, p.xy + vec2(x, y) * texel).r ? 1.0 : 0.0;
    return s / 9.0;
}

vec3 hash3(vec3 p) {
    p = vec3(dot(p, vec3(127.1, 311.7, 74.7)), dot(p, vec3(269.5, 183.3, 246.1)), dot(p, vec3(113.5, 271.9, 124.6)));
    return fract(sin(p) * 43758.5453123);
}

float voronoiEdge(vec3 p) {
    vec3 ip = floor(p), fp = fract(p);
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
    vec3 L = normalize(u_spotlightPos - fragPosition);

    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 3.0);

    // Section 9.2 gel body
    vec3 innerGlow = u_teamColor * (0.45 + 0.25 * sin(u_time * 3.0));
    vec3 rimGlow = u_teamColor * fresnel * 2.5;
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.05), u_teamColor * 0.35, fresnel);

    // Emblem: the piece glyph inlay projected onto the chest (bind pose; models face +Z).
    vec2 euv = vec2((fragLocalPos.x + 0.17) / 0.34, 1.0 - (fragLocalPos.y - 1.12) / 0.34);
    float inside = step(0.0, euv.x) * step(euv.x, 1.0) * step(0.0, euv.y) * step(euv.y, 1.0);
    float front = smoothstep(0.02, 0.08, fragLocalPos.z) * inside;
    vec4 emblem = texture(u_emblemTex, clamp(euv, 0.0, 1.0));
    vec3 emblemGlow = emblem.rgb * u_teamColor * 4.0 * emblem.a * front;

    // House lighting: warm spotlight cone with PCF shadows + battlefield bounce.
    float theta = dot(-L, normalize(u_spotlightDir));
    float spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
    spot = spot * spot * (3.0 - 2.0 * spot);
    float wrap = clamp((dot(N, L) + 0.35) / 1.35, 0.0, 1.0);
    float lit = (1.0 - shadowAt(fragPosLightSpace, N, L)) * spot;
    vec3 H = normalize(L + V);
    vec3 sheen = u_lightColor * pow(max(dot(N, H), 0.0), 60.0) * 0.55;
    float side = 1.0 - clamp(N.y, 0.0, 1.0);

    vec3 color = baseGel * (0.55 + 0.9 * wrap * lit) + innerGlow * 0.6 + rimGlow + emblemGlow
               + u_teamColor * u_lightColor * wrap * lit * 0.22 + sheen * lit
               + u_bounceColor * (0.4 + 0.8 * side) * 0.35
               + u_teamColor * u_lightColor * spot * 0.18 * (0.5 + 0.5 * NdotV);   // soft spot fill on vertical faces

    // Cracking progression (13.4)
    if (u_hpRatio <= 0.75) {
        float hair = 1.0 - smoothstep(0.0, 0.035, voronoiEdge(fragLocalPos * 9.0));
        float stage = smoothstep(0.75, 0.55, u_hpRatio);
        color = mix(color, vec3(0.01, 0.01, 0.015), hair * stage * 0.85);
        color += u_teamColor * hair * stage * 0.35;
    }
    if (u_hpRatio < 0.25) {
        float fissure = 1.0 - smoothstep(0.0, 0.09, voronoiEdge(fragLocalPos * 4.0 + vec3(0.0, u_time * 0.05, 0.0)));
        float pulse = 0.7 + 0.3 * sin(u_time * 6.0 + fragLocalPos.y * 8.0);
        float stage = smoothstep(0.25, 0.10, u_hpRatio) * 0.6 + 0.4;
        vec3 magma = mix(vec3(1.0, 0.25, 0.02), vec3(1.0, 0.85, 0.3), fissure);
        color = mix(color, magma * 3.0 * pulse, fissure * stage);
    }

    // Clash / muzzle flash light (R = 4 m)
    if (u_flashIntensity > 0.0) {
        vec3 d = u_flashPos - fragPosition;
        float dist = length(d);
        float att = clamp(1.0 - dist / 4.0, 0.0, 1.0);
        color += u_flashColor * u_flashIntensity * 0.08 * att * att * max(dot(N, d / max(dist, 1e-4)), 0.0);
    }
    color = mix(color, vec3(1.6), u_hitFlash * 0.7);

    float alpha = 0.85;
    if (u_shatter > 0.0) {
        float n = hash3(floor(fragLocalPos * 14.0)).x;
        if (n < u_shatter) discard;
        color += vec3(1.0, 0.6, 0.3) * (1.0 - smoothstep(u_shatter, u_shatter + 0.06, n)) * 2.0;
    }
    if (u_ghost > 0.0) {
        if (dot(u_ghostTint, u_ghostTint) > 0.0) {
            // Dash after-image: flat neon silhouette with a hot rim and scanlines.
            float scan = 0.75 + 0.25 * step(0.5, fract(gl_FragCoord.y * 0.25));
            color = u_ghostTint * (0.55 + 2.2 * fresnel) * scan;
            alpha = (0.18 + 0.55 * fresnel) * u_ghost;
        } else {
            color = mix(vec3(0.02, 0.0, 0.05), u_teamColor * 0.8, fresnel + 0.2);
            alpha = 0.32 * u_ghost;
        }
    }
    finalColor = vec4(color, alpha);
}
