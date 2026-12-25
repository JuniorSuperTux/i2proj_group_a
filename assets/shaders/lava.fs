#version 330
// LAVA battlefield surface (CLAUDE.md 12.1), upgraded with 6-Step Parallax
// Occlusion Ray Marching into deep molten fissures & crust relief normals.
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
uniform int u_isDirectional;
uniform vec3 u_sunDir;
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
        p = p * 2.03 + vec2(1.3, 7.1);
        a *= 0.5;
    }
    return v;
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    if (u_quality <= 0) {
        return (p.z - 0.002 > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    }
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    if (u_quality == 1) {
        float s = 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.75, -0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.75, -0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.75,  0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.75,  0.75) * texel).r) ? 1.0 : 0.0;
        return s * 0.25;
    }
    float s = 0.0;
    for (int x = -1; x <= 1; ++x)
        for (int y = -1; y <= 1; ++y)
            s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
    return s / 9.0;
}

// Returns vec3(height, primaryNoise, secondaryCrackNoise) so callers avoid recomputing both fbms
vec3 crustSample(vec2 w, vec2 flow) {
    float n1 = fbm(w + flow * 2.2);
    float n2 = fbm(w * 2.3 - flow);
    float c1 = smoothstep(0.0, 0.045, abs(n1 - 0.5));
    float c2 = smoothstep(0.0, 0.025, abs(n2 - 0.5));
    return vec3(clamp(min(c1, 0.35 + 0.65 * c2), 0.0, 1.0), n1, n2);
}

void main() {
    float t = u_time;
    vec2 w0 = fragPosition.xz * 0.35;
    vec2 flow = vec2(fbm(w0 * 0.5 + t * 0.02), fbm(w0 * 0.5 - t * 0.017 + 4.0));

    vec3 V = normalize(u_viewPos - fragPosition);
    vec2 parallaxDir = -V.xz / max(V.y, 0.28) * 0.085;

    vec2 w = w0;
    vec3 cs = crustSample(w, flow);
    if (u_rayTracing != 0 && u_quality > 0) {
        int steps = (u_quality >= 3) ? 4 : ((u_quality == 2) ? 3 : 2);
        float curLayer = 1.0;
        float stepLayer = 1.0 / float(steps);
        vec2 dW = parallaxDir * stepLayer;
        for (int i = 0; i < 4; ++i) {
            if (i >= steps || curLayer <= cs.x) break;
            w += dW;
            curLayer -= stepLayer;
            cs = crustSample(w, flow);
        }
    }

    float h = cs.x;
    float n = cs.y;
    float crack = 1.0 - smoothstep(0.0, 0.045, abs(n - 0.5));
    float crack2 = 1.0 - smoothstep(0.0, 0.022, abs(cs.z - 0.5));
    float subMagma = (u_rayTracing != 0 && u_quality >= 2)
                   ? (1.0 - smoothstep(0.0, 0.075, abs(fbm((w0 + parallaxDir * 0.85) + flow * 2.2) - 0.5)))
                   : 0.0;
    float trough = clamp(-fragWave * 0.5 + 0.5, 0.0, 1.0);
    float heat = clamp(crack * 0.88 + crack2 * 0.48 + subMagma * 0.32 + trough * 0.22, 0.0, 1.0);
    heat *= 0.76 + 0.24 * sin(t * 1.7 + n * 12.0);

    vec3 N = normalize(fragNormal);
    if (u_rayTracing != 0 && u_quality >= 2) {
        // Screen-space derivative crust normal avoids 4 extra full-octave fbm calls per pixel
        vec3 dPdx = dFdx(fragPosition);
        vec3 dPdy = dFdy(fragPosition);
        float dhx = dFdx(h);
        float dhy = dFdy(h);
        vec3 grad = vec3(dhx / max(length(dPdx.xz), 0.04), 0.0, dhy / max(length(dPdy.xz), 0.04));
        N = normalize(fragNormal - clamp(grad, vec3(-1.5), vec3(1.5)) * 0.45);
    }

    vec3 crust = mix(vec3(0.045, 0.028, 0.028), vec3(0.17, 0.085, 0.065), fbm(w * 4.0));
    vec3 Ls = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(u_spotlightPos - fragPosition);
    float diff = max(dot(N, Ls), 0.0);
    float spec = pow(max(dot(N, normalize(Ls + V)), 0.0), 48.0) * (1.0 - heat);
    float shadow = shadowAt(fragPosLightSpace);
    vec3 col = crust * (0.35 + 0.92 * diff * (1.0 - 0.6 * shadow)) + u_lightColor * spec * 0.24;

    vec3 molten = mix(vec3(0.95, 0.18, 0.02), vec3(1.35, 0.92, 0.34), heat * heat);
    molten += vec3(0.55, 0.35, 0.12) * pow(heat, 4.0);
    col = mix(col, molten * (u_isDirectional != 0 ? 1.85 : 1.38), heat);

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.75), vec3(0.0)) * 0.48);
    }

    float d = length(fragPosition.xz - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(col, fade);
}
