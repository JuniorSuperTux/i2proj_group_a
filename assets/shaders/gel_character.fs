#version 330
// Personified Character Gel Subsurface Shader (CLAUDE.md Section 9.2), upgraded with
// PCSS Contact-Hardening Shadows and Refracted Interior Subsurface Ray Marching.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in vec3 fragLocalPos;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;     // Crimson Red (1.0, 0.16, 0.29) or Cyan (0.0, 0.9, 1.0)
uniform float u_time;

uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_spotlightDir;
uniform float u_cosInner;
uniform float u_cosOuter;
uniform vec3 u_lightColor;
uniform vec3 u_bounceColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;
uniform vec3 u_rimColor;
uniform float u_rimStrength;
uniform int u_hdrMode;

uniform float u_hpRatio;      // 1 = intact
uniform float u_hitFlash;
uniform float u_burn;         // 0..1 active burning status (throbbing molten heat & scorching veins)
uniform float u_shatter;      // 0..1 death dissolve
uniform float u_ghost;        // >0: shadow after-image
uniform vec3 u_ghostTint;     // non-zero: dash after-image colour (19.1, Sandevistan style)
uniform vec3 u_flashPos;      // dynamic flash light (clash sparks / muzzle flash)
uniform vec3 u_flashColor;
uniform float u_flashIntensity;
uniform int u_rayTracing;

// Opponent gel capsule for inter-character gel-on-gel reflection & subsurface scatter
uniform vec3 u_oppGelBase;
uniform vec3 u_oppGelTop;
uniform vec3 u_oppGelColor;

uniform vec4 u_arenaLightPos[14];
uniform vec4 u_arenaLightCol[14];
uniform int u_arenaLightCount;
uniform sampler2D u_ptShadowAtlas;
uniform mat4 u_ptShadowVP[4];
uniform int u_ptShadowCount;
uniform int u_quality;

const vec2 POISSON[12] = vec2[12](
    vec2(-0.326, -0.406), vec2(-0.840, -0.074), vec2(-0.696,  0.457),
    vec2(-0.203,  0.621), vec2( 0.962, -0.195), vec2( 0.473, -0.480),
    vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2( 0.507,  0.064),
    vec2( 0.896,  0.412), vec2(-0.322, -0.933), vec2(-0.792, -0.598)
);

const vec2 POISSON4[4] = vec2[4](
    vec2(-0.62, -0.45), vec2( 0.68, -0.32),
    vec2(-0.34,  0.71), vec2( 0.44,  0.64)
);

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    float bias = max(0.0014 * (1.0 - dot(N, L)), 0.00045);
    if (u_quality <= 0) return (p.z - bias > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);
    if (u_quality >= 3 && u_rayTracing != 0) {
        float blockerSum = 0.0; int blockers = 0;
        for (int i = 0; i < 6; ++i) {
            float d = texture(u_shadowMap, p.xy + rot * POISSON[i * 2] * texel * 2.2).r;
            if (p.z - bias > d) { blockerSum += d; blockers++; }
        }
        if (blockers == 0) return 0.0;
        float avgBlocker = blockerSum / float(blockers);
        float penumbra = clamp((p.z - avgBlocker) * 32.0 / max(avgBlocker, 0.05), 0.7, 2.8);
        float s = 0.0;
        for (int i = 0; i < 12; ++i)
            s += p.z - bias > texture(u_shadowMap, p.xy + rot * POISSON[i] * texel * penumbra).r ? 1.0 : 0.0;
        return s / 12.0;
    }
    vec2 spread = texel * ((u_rayTracing != 0) ? 1.7 : 1.25);
    float s = 0.0;
    for (int i = 0; i < 4; ++i)
        s += p.z - bias > texture(u_shadowMap, p.xy + rot * POISSON4[i] * spread).r ? 1.0 : 0.0;
    return s * 0.25;
}

float ptShadowGel(int idx, vec3 worldPos, vec3 N, vec3 L) {
    if (idx >= u_ptShadowCount || u_quality <= 0) return 0.0;
    vec4 ls = u_ptShadowVP[idx] * vec4(worldPos + N * 0.05, 1.0);
    if (ls.w <= 0.05) return 0.0;
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 0.999 || p.z < 0.001 || p.x < 0.01 || p.x > 0.99 || p.y < 0.01 || p.y > 0.99) return 0.0;
    float bias = max(0.0032 * (1.0 - max(dot(N, L), 0.0)), 0.0012);
    vec2 qOff = vec2(float(idx & 1) * 0.5, float(idx >> 1) * 0.5);
    float d = texture(u_ptShadowAtlas, qOff + p.xy * 0.5).r;
    return (p.z - bias > d) ? 0.78 : 0.0;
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
    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(u_spotlightPos - fragPosition);

    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 3.0);

    vec3 R_in = refract(-V, N, 1.0 / 1.38);
    if (dot(R_in, R_in) < 1e-4) R_in = -V;

    float subVeins = 0.0;
    if (u_rayTracing != 0) {
        // Analytical 1..3-layer refracted 3D gyroid energy filaments (quality-scaled)
        int maxSteps = (u_quality >= 2) ? 3 : ((u_quality == 1) ? 2 : 1);
        float weightSum = 0.0;
        vec3 flow = vec3(0.0, u_time * 1.4, u_time * 0.35);
        for (int step = 1; step <= 3; ++step) {
            if (step > maxSteps) break;
            vec3 p1 = (fragLocalPos + R_in * (float(step) * 0.036)) * 13.5 - flow;
            float g1 = abs(dot(sin(p1), cos(p1.yzx)));
            float g2 = abs(dot(sin(p1 * 1.7 + 1.3), cos(p1.zxy * 1.7)));
            float vein = 1.0 - smoothstep(0.03, 0.34, min(g1, g2 * 1.15));
            float w = exp(-float(step) * 0.45);
            subVeins += vein * w;
            weightSum += w;
        }
        subVeins /= max(weightSum, 1e-4);
    }

    float rtBoost = (u_rayTracing != 0) ? 1.42 : 1.0;
    float pulse = 0.52 + 0.26 * sin(u_time * 3.0);
    vec3 innerGlow = u_teamColor * (pulse * rtBoost + subVeins * 0.58 * (0.45 + 0.55 * NdotV));
    vec3 rimGlow = u_teamColor * fresnel * (2.65 * rtBoost);
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.05), u_teamColor * (0.38 * rtBoost), fresnel);

    float spot = 1.0;
    if (u_isDirectional == 0) {
        float theta = dot(-L, normalize(u_spotlightDir));
        spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
        spot = spot * spot * (3.0 - 2.0 * spot);
    }
    float wrap = clamp((dot(N, L) + 0.35) / 1.35, 0.0, 1.0);
    float lit = (1.0 - shadowAt(fragPosLightSpace, N, L)) * spot;
    vec3 H = normalize(L + V);
    vec3 sheen = u_lightColor * pow(max(dot(N, H), 0.0), 48.0) * 0.55;
    float side = 1.0 - clamp(N.y, 0.0, 1.0);
    float backSun = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.4);
    vec3 sunRim = (u_isDirectional != 0)
                ? (u_rimColor * fresnel * (0.28 + 0.95 * backSun) * u_rimStrength * 0.65)
                : vec3(0.0);

    vec3 color = baseGel * (0.55 + 0.9 * wrap * lit) + innerGlow * 0.82 + rimGlow + sunRim
               + u_teamColor * u_lightColor * wrap * lit * 0.25 + sheen * lit
               + u_bounceColor * (0.4 + 0.8 * side) * 0.35
               + u_teamColor * u_lightColor * spot * 0.22 * (0.5 + 0.5 * NdotV);

    // Ray-traced inter-character reflection: reflect the opponent's glowing gel body
    if (u_rayTracing != 0 && dot(u_oppGelColor, u_oppGelColor) > 0.01) {
        vec3 R = reflect(-V, N);
        vec3 ba = u_oppGelTop - u_oppGelBase;
        float baba = max(dot(ba, ba), 1e-4);
        vec3 oa = fragPosition - u_oppGelBase;
        float bard = dot(ba, R);
        float denom = baba - bard * bard;
        float s = (denom > 1e-5) ? clamp((dot(ba, oa) - bard * dot(R, oa)) / denom, 0.0, 1.0) : 0.5;
        vec3 cSeg = u_oppGelBase + ba * s;
        float tR = max(0.0, dot(cSeg - fragPosition, R));
        vec3 pRay = fragPosition + R * tR;
        cSeg = u_oppGelBase + ba * clamp(dot(pRay - u_oppGelBase, ba) / baba, 0.0, 1.0);
        float dRay = length(pRay - cSeg);

        vec3 oppNear = u_oppGelBase + ba * clamp(dot(fragPosition - u_oppGelBase, ba) / baba, 0.15, 0.85);
        vec3 toOpp = oppNear - fragPosition;
        float distOpp = length(toOpp);
        vec3 L_opp = toOpp / max(distOpp, 1e-4);
        float attOpp = clamp(1.0 - distOpp / 9.5, 0.0, 1.0);
        attOpp = sqrt(attOpp);

        float rayHit = exp(-max(0.0, dRay - 0.16) * max(0.0, dRay - 0.16) / (0.45 * 0.45))
                     * step(0.0, dot(R, L_opp));
        float facingOpp = max(dot(N, L_opp), 0.0);
        vec3 H_opp = normalize(L_opp + V);
        float specOpp = pow(max(dot(N, H_opp), 0.0), 22.0);
        float rimOpp = pow(1.0 - NdotV, 2.0) * smoothstep(-0.25, 0.65, dot(N, L_opp));

        color += u_oppGelColor * attOpp * (
            rayHit * (0.32 + 0.48 * fresnel) * smoothstep(-0.15, 0.45, dot(N, L_opp))
          + specOpp * 0.62 * (0.3 + 0.7 * facingOpp)
          + rimOpp * 0.42
          + facingOpp * 0.20
        );
    }

    if (u_hpRatio <= 0.75) {
        float edgeH = (u_quality > 0)
            ? voronoiEdge(fragLocalPos * 9.0)
            : abs(dot(sin(fragLocalPos * 14.0), cos(fragLocalPos.yzx * 14.0))) * 0.14;
        float hair = 1.0 - smoothstep(0.0, 0.035, edgeH);
        float stage = smoothstep(0.75, 0.55, u_hpRatio);
        color = mix(color, vec3(0.01, 0.01, 0.015), hair * stage * 0.85);
        color += u_teamColor * hair * stage * 0.4;
    }
    if (u_hpRatio < 0.25) {
        vec3 fp = fragLocalPos * 4.0 + vec3(0.0, u_time * 0.05, 0.0);
        float edgeF = (u_quality > 0)
            ? voronoiEdge(fp)
            : abs(dot(sin(fp * 2.2), cos(fp.yzx * 2.2))) * 0.22;
        float fissure = 1.0 - smoothstep(0.0, 0.09, edgeF);
        float pulseMagma = 0.7 + 0.3 * sin(u_time * 6.0 + fragLocalPos.y * 8.0);
        float stage = smoothstep(0.25, 0.10, u_hpRatio) * 0.6 + 0.4;
        vec3 magma = mix(vec3(1.0, 0.25, 0.02), vec3(1.0, 0.85, 0.3), fissure);
        color = mix(color, magma * 3.0 * pulseMagma, fissure * stage);
    }

    if (u_arenaLightCount > 0) {
        int lightN = clamp(u_arenaLightCount, 0, 14);
        for (int i = 0; i < lightN; ++i) {
            vec3 lp = u_arenaLightPos[i].xyz;
            float rad = max(u_arenaLightPos[i].w, 1.0);
            vec3 toL = lp - fragPosition;
            float d2 = dot(toL, toL);
            if (d2 > rad * rad) continue;
            float dist = sqrt(d2);
            float u = 1.0 - dist / rad;
            float effAtt = (u * u / (1.0 + 0.038 * d2)) * u_arenaLightCol[i].a;
            if (effAtt < 0.015) continue;
            vec3 Lpt = toL / max(dist, 1e-4);
            float ptVis = 1.0 - ((i < 4) ? ptShadowGel(i, fragPosition, N, Lpt) : 0.0);
            float sp = pow(max(dot(N, normalize(Lpt + V)), 0.0), 28.0);
            color += u_arenaLightCol[i].rgb * (effAtt * ptVis) * (sp * 0.35 + fresnel * 0.22);
        }
    }
    if (u_flashIntensity > 0.0) {
        vec3 d = u_flashPos - fragPosition;
        float att = clamp(1.0 - length(d) / 4.0, 0.0, 1.0);
        color += u_flashColor * u_flashIntensity * 0.08 * att * att * max(dot(N, normalize(d)), 0.0);
    }
    if (u_burn > 0.004) {
        float b = clamp(u_burn, 0.0, 1.0);
        // Organic throbbing thermal heartbeat + rising convection wave up the mannequin
        float throb = 0.56 + 0.44 * sin(u_time * 9.6 - fragLocalPos.y * 4.8);
        float surge = 0.72 + 0.28 * sin(u_time * 4.2 + fragLocalPos.y * 2.1);

        // Rising 3D gyroid scorching ember veins crawling upward through the gel body
        vec3 bp = fragLocalPos * 10.5 - vec3(0.0, u_time * 3.4, 0.0);
        float bg1 = abs(dot(sin(bp), cos(bp.yzx)));
        float bg2 = abs(dot(sin(bp * 1.85 + vec3(1.7, -u_time * 2.1, 0.9)), cos(bp.zxy * 1.85)));
        float emberVein = 1.0 - smoothstep(0.02, 0.36, min(bg1, bg2 * 1.12));
        float charPatch = smoothstep(0.32, 0.78, bg1) * b;

        // Intense throbbing thermal Fresnel rim wrapping the entire body silhouette
        float heatRim = pow(1.0 - NdotV, 2.1) * (0.65 + 0.65 * throb);
        vec3 moltenRed = vec3(1.55, 0.14, 0.015);
        vec3 moltenOrg = vec3(2.85, 0.78, 0.075);
        vec3 moltenHot = vec3(3.65, 2.25, 0.68);

        // Darken cool pockets subtly for rich charred contrast, then ignite glowing molten veins & rim
        color = mix(color, color * vec3(0.45, 0.26, 0.22), charPatch * 0.48);
        vec3 veinCol = mix(moltenRed, moltenOrg, smoothstep(0.25, 0.75, emberVein * throb));
        veinCol = mix(veinCol, moltenHot, smoothstep(0.75, 1.0, emberVein * throb));
        color += veinCol * emberVein * b * (0.72 + 0.55 * throb) * surge;
        color += mix(moltenRed, moltenOrg, 0.52 + 0.38 * throb) * heatRim * b * 1.65;
        // Whole-body throbbing sub-surface thermal glow so burning is unmistakable from any angle
        color = mix(color, color + moltenRed * (0.42 + 0.48 * throb), b * 0.78);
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
            float scan = 0.75 + 0.25 * step(0.5, fract(gl_FragCoord.y * 0.25));
            color = u_ghostTint * (0.55 + 2.2 * fresnel) * scan;
            alpha = (0.18 + 0.55 * fresnel) * u_ghost;
        } else {
            color = mix(vec3(0.02, 0.0, 0.05), u_teamColor * 0.8, fresnel + 0.2);
            alpha = 0.32 * u_ghost;
        }
    }
    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + max(color - vec3(0.85), vec3(0.0)) * 0.42);
    }
    finalColor = vec4(color, alpha);
}
