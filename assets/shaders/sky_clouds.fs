#version 330
// SKY battlefield surface (CLAUDE.md 12.1), upgraded with 6-Step Volumetric
// Cloud Ray Marching, Beer-Lambert Extinction, Self-Shadowing & Silver-Lining Phase.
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
uniform vec3 u_lightColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;
uniform vec3 u_skyAmbient;
uniform vec3 u_fogColor;
uniform vec3 u_fogSunColor;
uniform vec2 u_fadeCenter;
uniform vec2 u_fadeRange;
uniform int u_rayTracing;
uniform int u_quality;
uniform int u_hdrMode;

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    int oct = (u_quality >= 3) ? 5 : ((u_quality == 2) ? 4 : ((u_quality == 1) ? 3 : 2));
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) {
        if (i >= oct) break;
        v += a * noise(p);
        p = p * 2.07 + vec2(3.1, 1.7);
        a *= 0.5;
    }
    return v;
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    if (u_quality <= 0) {
        return (p.z - 0.003 > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    }
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    if (u_quality == 1) {
        float s = 0.0;
        s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2(-1.4, -1.4) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2( 1.4, -1.4) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2(-1.4,  1.4) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2( 1.4,  1.4) * texel).r) ? 1.0 : 0.0;
        return s * 0.25;
    }
    if (u_quality == 2) {
        float s = 0.0;
        for (int x = -1; x <= 1; ++x)
            for (int y = -1; y <= 1; ++y)
                s += (p.z - 0.003 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 2.4).r) ? 1.0 : 0.0;
        return s / 9.0;
    }
    // Wide 9-tap Poisson PCF on ULTRA (same smooth penumbra as 5x5 grid with 2.78x fewer shadow fetches)
    const vec2 P9[9] = vec2[9](
        vec2( 0.00,  0.00),
        vec2(-0.95, -0.35), vec2( 0.92, -0.40), vec2(-0.35,  0.95), vec2( 0.42,  0.91),
        vec2(-1.85,  0.70), vec2( 1.80,  0.75), vec2(-0.80, -1.85), vec2( 0.85, -1.80)
    );
    float s = 0.0;
    for (int i = 0; i < 9; ++i) {
        s += (p.z - 0.003 > texture(u_shadowMap, p.xy + P9[i] * texel * 2.4).r) ? 1.0 : 0.0;
    }
    return s / 9.0;
}

float fbmLow(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 3; i++) {
        v += a * noise(p);
        p = p * 2.04 + vec2(3.1, 1.7);
        a *= 0.5;
    }
    return v;
}

float cloudDensity(vec3 p, float t, vec2 warp) {
    vec2 uv = p.xz + warp * (1.8 - 0.4 * p.y) + vec2(t * 0.02, -t * 0.01);
    float base = fbm(uv * 1.3);
    float billow = noise(uv * 3.8 - vec2(t * 0.03, t * 0.015)) * 0.25;
    float vProfile = sin(clamp(p.y, 0.0, 1.0) * 3.14159);
    return clamp((base + billow - 0.30) * 1.65 * vProfile, 0.0, 1.0);
}

float cloudDensityFast(vec3 p, float t, vec2 warp) {
    vec2 uv = p.xz + warp * (1.8 - 0.4 * p.y) + vec2(t * 0.02, -t * 0.01);
    float base = fbmLow(uv * 1.3);
    float vProfile = sin(clamp(p.y, 0.0, 1.0) * 3.14159);
    return clamp((base - 0.24) * 1.65 * vProfile, 0.0, 1.0);
}

void main() {
    float t = u_time;
    vec3 V = normalize(u_viewPos - fragPosition);
    vec2 w0 = fragPosition.xz * 0.16;
    vec2 warp = vec2(fbm(w0 + vec2(t * 0.012, 0.0)), fbm(w0 + vec2(5.2, t * 0.009)));

    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(vec3(0.35, 1.0, -0.25));
    vec3 shadowBlue = (u_isDirectional != 0) ? (u_skyAmbient * 1.65 + vec3(0.14, 0.12, 0.18)) : vec3(0.42, 0.55, 0.76);
    vec3 sunLit = (u_isDirectional != 0) ? (u_lightColor * 0.95 + vec3(0.15, 0.08, 0.04)) : vec3(1.0, 0.97, 0.91);

    float h = fbm(w0 * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    float puff = smoothstep(0.25, 0.85, h);
    float e = 0.05;
    float hx = fbm((w0 + vec2(e, 0.0)) * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    float hz = fbm((w0 + vec2(0.0, e)) * 1.3 + warp * 1.8 + vec2(t * 0.02, -t * 0.01));
    vec3 N = normalize(vec3((h - hx) * 9.0, 1.0, (h - hz) * 9.0) + (normalize(fragNormal) - vec3(0, 1, 0)));
    float diff = clamp(dot(N, L) * 0.6 + 0.4, 0.0, 1.0);
    float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0);
    vec3 surfCol = mix(shadowBlue, sunLit, diff * (0.55 + 0.45 * puff));
    vec3 col = surfCol;

    if (u_rayTracing != 0 && u_quality > 0) {
        vec3 rayDir = -V;
        rayDir.y = min(rayDir.y, -0.22);
        float cosTheta = dot(-V, L);
        float phase = 0.65 + 0.55 * pow(clamp(cosTheta * 0.5 + 0.5, 0.0, 1.0), 3.0);
        float transmittance = 1.0;
        vec3 scattered = vec3(0.0);
        int steps = (u_quality >= 3) ? 5 : ((u_quality == 2) ? 4 : 3);
        float stepDepth = 1.0 / float(steps);
        for (int i = 0; i < 5; ++i) {
            if (i >= steps || transmittance < 0.04) break;
            float u = (float(i) + 0.5) * stepDepth;
            vec2 parallaxXZ = w0 + rayDir.xz * (u * 0.22 / max(-rayDir.y, 0.22));
            vec3 sampleP = vec3(parallaxXZ.x, u, parallaxXZ.y);
            float dens = cloudDensity(sampleP, t, warp);
            if (dens > 0.01) {
                vec3 lightP = vec3(parallaxXZ.x + L.x * 0.09, max(0.05, u - 0.22), parallaxXZ.y + L.z * 0.09);
                float lightOcc = cloudDensityFast(lightP, t, warp);
                float lightTrans = exp(-lightOcc * 2.1);
                float powder = 1.0 - exp(-dens * 3.2);
                vec3 stepCol = mix(shadowBlue, sunLit * phase, lightTrans * (0.45 + 0.55 * powder));
                float alphaStep = 1.0 - exp(-dens * 1.35);
                scattered += transmittance * stepCol * alphaStep;
                transmittance *= (1.0 - alphaStep);
            }
        }
        col = mix(surfCol, scattered / max(1.0 - transmittance, 0.15), 1.0 - transmittance);
    }

    col += vec3(1.0, 0.9, 0.75) * rim * 0.28;
    float shadow = shadowAt(fragPosLightSpace);
    col *= 1.0 - 0.38 * shadow;

    float d = length(fragPosition.xz - u_fadeCenter);
    if (u_isDirectional != 0) {
        float fogAmt = smoothstep(u_fadeRange.x * 0.65, u_fadeRange.y * 0.96, d);
        vec3 rdW = normalize(fragPosition - u_viewPos);
        float sunSc = pow(max(dot(rdW, normalize(u_sunDir)), 0.0), 4.0);
        vec3 horizFog = mix(u_fogColor, u_fogSunColor, clamp(sunSc * 0.72, 0.0, 1.0));
        col = mix(col, horizFog, fogAmt * 0.82);
    }
    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.80), vec3(0.0)) * 0.42);
    }
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(col, fade * clamp(0.76 + 0.24 * puff, 0.0, 1.0));
}
