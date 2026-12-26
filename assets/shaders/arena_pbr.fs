#version 330
// Cinematic Arena PBR + PCSS Shadows + Emissive + Atmospheric Fog Shader.
// Replaces Raylib's default unlit shader on custom 3D arena GLBs so every
// battlefield receives dramatic directional key lighting, normal mapping,
// hemisphere sky/bounce fill, cast shadows, HDR emissive glow, and horizon haze.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 colDiffuse;            // glTF baseColorFactor
uniform sampler2D texture0;         // Albedo map
uniform sampler2D texture1;         // Metallic-Roughness map (G=rough, B=metal)
uniform sampler2D texture2;         // Tangent-space normal map
uniform sampler2D u_emissiveMap;    // Emissive map (optional)
uniform int u_hasAlbedoMap;
uniform int u_hasNormalMap;
uniform int u_hasMRMap;
uniform int u_hasEmissiveMap;
uniform float u_metallic;
uniform float u_roughness;
uniform vec3 u_emissiveFactor;

uniform sampler2D u_shadowMap;
uniform vec3 u_viewPos;
uniform vec3 u_spotlightPos;
uniform vec3 u_spotlightDir;
uniform float u_cosInner;
uniform float u_cosOuter;
uniform vec3 u_lightColor;
uniform vec3 u_bounceColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform float u_rimStrength;
uniform float u_sunIntensity;
uniform int u_rayTracing;
uniform int u_hdrMode;
uniform int u_quality;              // 0=LOW, 1=MEDIUM, 2=HIGH, 3=ULTRA (uncompromised original)
uniform float u_time;
uniform float u_rainStrength;       // 0=dry, 1=Sea storm rain (wet porosity, puddles, ripples, drips)
uniform float u_snowStrength;       // 0=clear, 1=Sky natural alpine snowdrift accumulation
uniform float u_lightning;          // 0..1 distant storm sheet-lightning reflection pulse

// Atmospheric fog (matching post-process & sky dome)
uniform vec3 u_fogColor;
uniform vec3 u_fogSunColor;
uniform vec4 u_fogParams;           // (density, heightFalloff, baseY, maxOpacity)

// Dynamic combat lights (clash flash, fighter gel bodies, active projectiles)
uniform vec3 u_flashPos;
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

uniform vec3 u_gelBase[2];
uniform vec3 u_gelTop[2];
uniform vec3 u_gelColor[2];
uniform int u_gelCount;

uniform vec4 u_emitPos[16];
uniform vec4 u_emitCol[16];
uniform int u_emitCount;

// Themed arena light fixtures (streetlamps, hanging lanterns, fire braziers)
uniform vec4 u_arenaLightPos[14];   // (x, y, z, radius)
uniform vec4 u_arenaLightCol[14];   // (r, g, b, intensity)
uniform int u_arenaLightCount;

// Single 2x2 hardware depth shadow atlas (1024x1024 = 4x 512x512) + fighter shadow casters
uniform sampler2D u_ptShadowAtlas;
uniform mat4 u_ptShadowVP[4];
uniform int u_ptShadowCount;
uniform vec3 u_casterBase[2];
uniform vec3 u_casterTop[2];
uniform float u_casterAlpha[2];
uniform int u_casterCount;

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

const vec2 POISSON3[3] = vec2[3](
    vec2( 0.00,  0.75), vec2(-0.65, -0.38), vec2( 0.65, -0.38)
);

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

vec3 _rainHash32(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yxz + 33.33);
    return fract((p3.xxy + p3.yzz) * p3.zyx);
}

float _rainNoise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = _rainHash32(i).x;
    float b = _rainHash32(i + vec2(1.0, 0.0)).x;
    float c = _rainHash32(i + vec2(0.0, 1.0)).x;
    float d = _rainHash32(i + vec2(1.0, 1.0)).x;
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

vec3 _arenaPuddleRippleLayer(vec2 p, float t, float rate, float seedOff) {
    vec2 ps = p - 0.5;
    vec2 i0 = floor(ps);
    vec2 grad = vec2(0.0);
    float energy = 0.0;
    for (int oy = 0; oy <= 1; ++oy) {
        for (int ox = 0; ox <= 1; ++ox) {
            vec2 cell = i0 + vec2(float(ox), float(oy));
            vec3 h = _rainHash32(cell + vec2(seedOff, seedOff * 1.67));
            float cyc = fract(t * rate * (0.76 + 0.48 * h.z) + h.z);
            float duty = 0.64;
            if (cyc >= duty) continue;
            float u = cyc / duty;
            float cycId = floor(t * rate * (0.76 + 0.48 * h.z) + h.z);
            vec3 hc = _rainHash32(cell + vec2(cycId * 13.7, cycId * 9.3 + seedOff));
            vec2 center = cell + 0.5 + (hc.xy - 0.5) * 0.54;
            vec2 d = p - center;
            float dist = length(d);
            if (dist > 0.48) continue;
            float R = pow(u, 0.76) * 0.40;
            float df = dist - R;
            float ringW = 0.038 + 0.034 * u;
            float env = exp(-(df * df) / (ringW * ringW));
            float life = smoothstep(0.0, 0.04, u) * pow(1.0 - u, 1.80) * (1.0 - smoothstep(0.34, 0.46, dist));
            float amp = env * life;
            if (amp < 0.002) continue;
            float ph = df * 68.0;
            float c = cos(ph), s = sin(ph);
            vec2 dir = (dist > 1e-4) ? (d / dist) : vec2(0.0);
            grad += dir * amp * (c * 1.35 - (df / max(ringW, 0.01)) * s * 0.48);
            energy += amp * clamp(c, 0.0, 1.0);
        }
    }
    return vec3(grad, energy);
}

vec3 evaluateArenaPuddleRipples(vec2 xz, float t) {
    const mat2 R1 = mat2( 0.8660, -0.5000,  0.5000,  0.8660);
    const mat2 R2 = mat2(-0.3420, -0.9397,  0.9397, -0.3420);
    vec3 l1 = _arenaPuddleRippleLayer(R1 * xz * 1.38, t, 1.08, 13.1);
    vec3 l2 = _arenaPuddleRippleLayer(R2 * xz * 2.18, t, 1.38, 41.7);
    vec2 g = transpose(R1) * l1.xy * 1.0 + transpose(R2) * l2.xy * 0.78;
    return vec3(g, clamp(l1.z + l2.z * 0.75, 0.0, 1.5));
}

vec3 perturbNormal(vec3 N, vec2 uv, float strength) {
    vec3 mapN = texture(texture2, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.85 * strength;
    vec3 dp1 = dFdx(fragPosition);
    vec3 dp2 = dFdy(fragPosition);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
    // Scale derivatives by 2^10 before multiplying so dot(T,T) (which scales as dist^4)
    // never underflows float32 at close camera distances or high resolutions.
    vec3 dp2perp = cross(dp2, N) * 1024.0;
    vec3 dp1perp = cross(N, dp1) * 1024.0;
    vec2 duv1s = duv1 * 1024.0;
    vec2 duv2s = duv2 * 1024.0;
    vec3 T = dp2perp * duv1s.x + dp1perp * duv2s.x;
    vec3 B = dp2perp * duv1s.y + dp1perp * duv2s.y;
    float maxL = max(dot(T, T), dot(B, B));
    if (maxL < 1e-12) return N;
    float invmax = inversesqrt(maxL);
    return normalize(mat3(T * invmax, B * invmax, N) * mapN);
}

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.002 || p.x > 0.998 || p.y < 0.002 || p.y > 0.998) return 0.0;
    float bias = max(0.0020 * (1.0 - dot(N, L)), 0.00055);

    // Fade shadow gently near the shadow frustum border
    vec2 edge = smoothstep(vec2(0.002), vec2(0.06), p.xy) * (1.0 - smoothstep(vec2(0.94), vec2(0.998), p.xy));
    float borderFade = edge.x * edge.y;

    if (u_quality <= 0) {
        return ((p.z - bias > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0) * borderFade;
    }

    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);

    if (u_quality >= 3 && u_rayTracing != 0) {
        // ULTRA: uncompromised original 18-tap PCSS contact-hardening shadows
        float blockerSum = 0.0;
        int blockers = 0;
        for (int i = 0; i < 6; ++i) {
            float d = texture(u_shadowMap, p.xy + rot * POISSON[i * 2] * texel * 2.4).r;
            if (p.z - bias > d) {
                blockerSum += d;
                blockers++;
            }
        }
        if (blockers == 0) return 0.0;
        float avgBlocker = blockerSum / float(blockers);
        float penumbra = clamp((p.z - avgBlocker) * 28.0 / max(avgBlocker, 0.05), 0.9, 3.2);
        float s = 0.0;
        for (int i = 0; i < 12; ++i)
            s += (p.z - bias > texture(u_shadowMap, p.xy + rot * POISSON[i] * texel * penumbra).r) ? 1.0 : 0.0;
        return (s / 12.0) * borderFade;
    }

    vec2 spread = texel * ((u_rayTracing != 0) ? 1.85 : 1.35);
    float s = 0.0;
    for (int i = 0; i < 4; ++i)
        s += (p.z - bias > texture(u_shadowMap, p.xy + rot * POISSON4[i] * spread).r) ? 1.0 : 0.0;
    return (s * 0.25) * borderFade;
}

float ptHardwareShadow(int idx, vec3 worldPos, vec3 N, vec3 L) {
    if (idx >= u_ptShadowCount || u_quality <= 0) return 0.0;
    vec4 ls = u_ptShadowVP[idx] * vec4(worldPos + N * 0.045, 1.0);
    if (ls.w <= 0.05) return 0.0;
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 0.999 || p.z < 0.001 || p.x < 0.006 || p.x > 0.994 || p.y < 0.006 || p.y > 0.994) return 0.0;
    vec2 edge = smoothstep(vec2(0.006), vec2(0.08), p.xy) * (1.0 - smoothstep(vec2(0.92), vec2(0.994), p.xy));
    float borderFade = edge.x * edge.y;
    float bias = max(0.0028 * (1.0 - max(dot(N, L), 0.0)), 0.0009);
    vec2 qOff = vec2(float(idx & 1) * 0.5, float(idx >> 1) * 0.5);
    vec2 uvBase = qOff + p.xy * 0.5;

    if (u_quality == 1) {
        // MEDIUM: crisp single-tap point shadow from 512px atlas
        return ((p.z - bias > texture(u_ptShadowAtlas, uvBase).r) ? 1.0 : 0.0) * borderFade;
    }

    vec2 qMin = qOff + vec2(0.002);
    vec2 qMax = qOff + vec2(0.498);
    float ang = ign(gl_FragCoord.xy + vec2(float(idx) * 19.3)) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);
    vec2 texel = (1.0 / vec2(textureSize(u_ptShadowAtlas, 0))) * 1.85;

    if (u_quality >= 3) {
        // ULTRA: uncompromised 8-tap rotated Poisson PCF
        float s = 0.0;
        for (int k = 0; k < 8; ++k) {
            vec2 uv = clamp(uvBase + rot * POISSON[k] * texel, qMin, qMax);
            s += (p.z - bias > texture(u_ptShadowAtlas, uv).r) ? 1.0 : 0.0;
        }
        return (s * 0.125) * borderFade;
    }

    // HIGH: 3-tap IGN-rotated soft PCF
    float s = 0.0;
    for (int k = 0; k < 3; ++k) {
        vec2 uv = clamp(uvBase + rot * POISSON3[k] * texel, qMin, qMax);
        s += (p.z - bias > texture(u_ptShadowAtlas, uv).r) ? 1.0 : 0.0;
    }
    return (s * 0.3333333) * borderFade;
}

float ptAnalyticCapsuleShadow(vec3 P, vec3 Ldir, float maxDist) {
    float occ = 0.0;
    vec3 orig = P + Ldir * 0.06;
    for (int c = 0; c < 2; ++c) {
        if (c >= u_casterCount) break;
        vec3 a = u_casterBase[c];
        vec2 dXZ = P.xz - a.xz;
        if (dot(dXZ, dXZ) > 100.0) continue; // >10m from fighter cannot lie in its shadow
        vec3 b = u_casterTop[c];
        vec3 ba = b - a;
        float baba = max(dot(ba, ba), 1e-4);
        vec3 oa = orig - a;
        float bard = dot(ba, Ldir);
        float denom = baba - bard * bard;
        float s = (denom > 1e-5) ? clamp((dot(ba, oa) - bard * dot(Ldir, oa)) / denom, 0.0, 1.0) : 0.5;
        vec3 cSeg = a + ba * s;
        float t = dot(cSeg - orig, Ldir);
        if (t <= 0.08 || t >= maxDist - 0.25) continue;
        float ca = clamp(u_casterAlpha[c], 0.0, 1.0);
        if (ca <= 0.005) continue;
        vec3 pRay = orig + Ldir * t;
        float s2 = clamp(dot(pRay - a, ba) / baba, 0.0, 1.0);
        float d = length(pRay - (a + ba * s2));
        float capR = mix(0.10, 0.34, ca);
        float penumbra = 0.14 + 0.065 * t;
        float sh = 1.0 - smoothstep(capR - 0.08, capR + penumbra, d);
        occ = max(occ, sh * 0.82 * ca);
    }
    return occ;
}

void main() {
    vec3 albedo = colDiffuse.rgb;
    if (u_hasAlbedoMap != 0) {
        albedo *= texture(texture0, fragTexCoord).rgb;
    }
    vec3 albedoLin = (u_quality >= 3) ? pow(max(albedo, vec3(0.0)), vec3(1.55)) : (albedo * mix(vec3(1.0), albedo, 0.55));

    vec3 toView = u_viewPos - fragPosition;
    float dist = length(toView);
    vec3 V = toView / max(dist, 1e-4);
    vec3 Ng = normalize(fragNormal);
    float nrmFade = (u_quality >= 3) ? 1.0
                  : ((u_quality == 2) ? (1.0 - smoothstep(42.0, 72.0, dist))
                                      : (1.0 - smoothstep(30.0, 54.0, dist)));
    vec3 N = (u_hasNormalMap != 0 && u_quality > 0 && nrmFade > 0.002) ? perturbNormal(Ng, fragTexCoord, nrmFade) : Ng;
    float NdotV = max(dot(N, V), 0.0);

    float rough = clamp(u_roughness, 0.08, 0.96);
    float metal = clamp(u_metallic, 0.0, 1.0);
    if (u_hasMRMap != 0) {
        vec4 mr = texture(texture1, fragTexCoord);
        rough = clamp(mr.g * rough, 0.08, 0.96);
        metal = clamp(mr.b * metal, 0.0, 1.0);
    }

    // Physically-based Sea rainfall wetness: porous stone darkening, glossy organic puddles,
    // animated concentric raindrop ripples & glistening vertical water rivulets on walls/pillars!
    float rainStr = clamp(u_rainStrength, 0.0, 1.0);
    float puddleMask = 0.0;
    float puddleRippleEnergy = 0.0;
    if (rainStr > 0.005) {
        float upSlope = smoothstep(0.64, 0.90, Ng.y);
        float wallMask = 1.0 - smoothstep(0.24, 0.62, abs(Ng.y));
        float wetFade = 1.0 - smoothstep(32.0, 62.0, dist);

        // Plan B wet terrain: ~85% damp glistening hard stone/earth (receives upward micro-splashes)
        // + ~15% rare low-lying rainwater puddles on truly flat depressions (subtle ripples).
        float flatPool = smoothstep(0.88, 0.97, Ng.y);
        float lowBias = 1.0 - smoothstep(1.2, 4.8, fragPosition.y) * 0.45;
        float pn1 = _rainNoise2(fragPosition.xz * 0.17 + vec2(4.2, -2.8));
        float pn2 = _rainNoise2(fragPosition.xz * 0.44 - vec2(1.9, 6.3));
        float puddleField = pn1 * 0.68 + pn2 * 0.32;
        puddleMask = smoothstep(0.60, 0.77, puddleField) * flatPool * lowBias * rainStr;
        float wetMask = clamp(upSlope * 0.96 + (1.0 - upSlope) * 0.62, 0.0, 1.0) * rainStr;

        // 1. Porosity darkening on damp dielectrics (wet stone/earth becomes deeply rich; metals untouched)
        float porosity = clamp((rough - 0.16) / 0.70, 0.0, 1.0) * (1.0 - metal);
        albedoLin *= mix(1.0, mix(0.56, 0.42, puddleMask), porosity * wetMask);

        // 2. Wet specular smoothness: damp stones glisten, rare puddles turn into crisp liquid mirrors
        float dampRough = max(0.15, rough * 0.38);
        rough = mix(rough, dampRough, wetMask * (1.0 - puddleMask));
        rough = mix(rough, 0.055, puddleMask);

        // 3. Only the rare ~15% pooled puddles flatten stone crevices & carry subtle raindrop ripples
        if (flatPool > 0.05 && wetFade > 0.01 && puddleMask > 0.18) {
            N = normalize(mix(N, Ng, puddleMask * 0.88));
            if (u_quality > 0) {
                vec3 pRip = evaluateArenaPuddleRipples(fragPosition.xz, u_time);
                float ripWeight = (0.34 * smoothstep(0.22, 0.68, puddleMask)) * flatPool * rainStr * wetFade;
                N = normalize(N + vec3(-pRip.x, 0.0, -pRip.y) * ripWeight);
                puddleRippleEnergy = pRip.z * 0.72 * smoothstep(0.28, 0.72, puddleMask) * flatPool * rainStr * wetFade;
            }
        }

        // 4. Vertical surface rain rivulets trickling down pillars, cliffs & walls
        if (wallMask > 0.05 && u_quality > 0 && wetFade > 0.01) {
            float horizCoord = fragPosition.x * 1.15 + fragPosition.z * 0.85;
            float streakCol = _rainNoise2(vec2(horizCoord * 3.8, floor(fragPosition.y * 0.35)));
            float dripFlow = _rainNoise2(vec2(horizCoord * 4.5, fragPosition.y * 0.55 + u_time * 0.95));
            float rivulet = smoothstep(0.56, 0.86, streakCol * 0.55 + dripFlow * 0.55) * wallMask * rainStr * wetFade;
            rough = mix(rough, 0.09, rivulet * 0.85);
            N = normalize(N + vec3(0.0, -0.14 * rivulet, 0.0));
        }

        NdotV = max(dot(N, V), 0.0);
    }

    // Natural IRL alpine snow accumulation across Sky battlefields & floating mountain shrines:
    // settles on upward slopes, windward ledges, ridges & perimeter banks with organic patchy drifts.
    float snowStr = clamp(u_snowStrength, 0.0, 1.0);
    float snowCov = 0.0;
    float snowSparkle = 0.0;
    if (snowStr > 0.005) {
        float upSlope = smoothstep(0.46, 0.84, Ng.y);
        float windward = clamp(dot(Ng.xz, vec2(-0.84, -0.44)), -0.35, 0.45) * 0.20;
        vec2 windUV = vec2(
            fragPosition.x * 0.88 + fragPosition.z * 0.47,
            -fragPosition.x * 0.47 + fragPosition.z * 0.88
        );
        float macroDrift = _rainNoise2(windUV * 0.14 + vec2(7.3, -4.1));
        float midDrift = (u_quality >= 1) ? _rainNoise2(windUV * 0.42 - vec2(2.7, 9.4)) : macroDrift;
        float fineBreak = (u_quality >= 2) ? _rainNoise2(fragPosition.xz * 1.65 + vec2(3.1, 1.9)) : 0.5;
        float driftField = macroDrift * 0.56 + midDrift * 0.30 + fineBreak * 0.14;

        float rDist = length(fragPosition.xz);
        float edgeBank = smoothstep(3.2, 13.5, rDist) * 0.24;
        float elevBias = smoothstep(0.18, 2.50, fragPosition.y) * 0.22;
        float rawSnow = (driftField + edgeBank + elevBias + windward) * upSlope;

        float thickBlanket = smoothstep(0.44, 0.74, rawSnow);
        float frostDust = smoothstep(0.30, 0.52, rawSnow) * 0.34;
        snowCov = clamp(max(thickBlanket, frostDust), 0.0, 1.0) * snowStr;

        // Polished gold/metal trim resists deep snow burial, keeping a light frost sheen
        snowCov *= mix(1.0, 0.28, smoothstep(0.55, 0.88, metal));

        vec3 snowAlbedoLin = vec3(0.76, 0.83, 0.94);
        albedoLin = mix(albedoLin, snowAlbedoLin, snowCov * 0.90);
        rough = mix(rough, 0.82, snowCov * 0.92);
        metal = mix(metal, 0.0, snowCov * 0.95);

        vec3 snowN = Ng;
        if (u_quality >= 2 && thickBlanket > 0.05) {
            float sL = _rainNoise2((windUV + vec2(0.12, 0.0)) * 0.85);
            float sR = _rainNoise2((windUV - vec2(0.12, 0.0)) * 0.85);
            float sU = _rainNoise2((windUV + vec2(0.0, 0.12)) * 1.55);
            float sD = _rainNoise2((windUV - vec2(0.0, 0.12)) * 1.55);
            snowN = normalize(Ng + vec3((sL - sR) * 0.18, 0.0, (sU - sD) * 0.24) * thickBlanket);
        }
        N = normalize(mix(N, snowN, snowCov * 0.82));
        NdotV = max(dot(N, V), 0.0);

        // Sunlit ice-crystal micro-sparkles across snowdrifts (HIGH/ULTRA)
        if (u_quality >= 2 && snowCov > 0.25) {
            float spFade = 1.0 - smoothstep(14.0, 34.0, dist);
            if (spFade > 0.01) {
                vec3 cellH = _rainHash32(floor(fragPosition.xz * 22.0 + vec2(floor(fragPosition.y * 8.0) * 17.3)));
                vec3 flakeN = normalize(vec3(cellH.x - 0.5, 0.85, cellH.y - 0.5));
                vec3 viewH = normalize(normalize(u_sunDir) + V);
                float glint = pow(max(dot(flakeN, viewH), 0.0), 48.0);
                snowSparkle = smoothstep(0.62, 0.95, glint) * step(0.62, cellH.z) * snowCov * spFade;
            }
        }
    }

    vec3 L;
    float spot = 1.0;
    if (u_isDirectional != 0) {
        L = normalize(u_sunDir);
    } else {
        L = normalize(u_spotlightPos - fragPosition);
        float theta = dot(-L, normalize(u_spotlightDir));
        spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
        spot = spot * spot * (3.0 - 2.0 * spot);
    }

    vec3 H = normalize(L + V);
    float NdotL = max(dot(N, L), 0.0);
    float NdotH = max(dot(N, H), 0.0);
    float shadow = (NdotL > 0.002) ? shadowAt(fragPosLightSpace, Ng, L) : 0.0;
    float lit = (1.0 - shadow * 0.85) * spot;

    // Cook-Torrance inspired GGX specular + energy-conserving diffuse
    float a = rough * rough;
    float a2 = a * a;
    float denom = NdotH * NdotH * (a2 - 1.0) + 1.0;
    float D = a2 / max(3.14159265 * denom * denom, 1e-4);
    vec3 F0 = mix(vec3(0.04), albedoLin, metal);
    vec3 F = F0 + (1.0 - F0) * pow(1.0 - max(dot(H, V), 0.0), 5.0);
    float specVis = 0.25 / max(NdotL * NdotV + 0.12, 0.12);
    vec3 spec = D * F * specVis * NdotL;
    spec = min(spec, vec3(3.5));

    vec3 kD = (vec3(1.0) - F) * (1.0 - metal);
    // Keep specular physically energy-scaled on rough matte terrain (snow/sand/stone) so grazing sun
    // doesn't turn rough ground into a moving wet-plastic specular stripe!
    float specRoughMask = mix(0.22, 1.0, pow(1.0 - rough, 1.6));
    vec3 direct = (kD * albedoLin * NdotL * 1.10 + spec * (0.85 * specRoughMask)) * u_lightColor * max(u_sunIntensity, 0.85);

    // Rich hemisphere ambient: cool zenith sky above, glowing sea/cloud/magma bounce below
    float upH = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 hemiAmb = mix(u_bounceColor * 1.25, u_skyAmbient * 1.35, upH);
    vec3 ambient = albedoLin * hemiAmb * (1.0 - 0.55 * metal);

    // Physically grounded IBL reflection (strong on polished marble/metal, calm on rough matte terrain)
    float smoothPow = pow(1.0 - rough, 1.85);
    vec3 R = reflect(-V, N);
    float envUp = clamp(R.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 envCol = mix(u_bounceColor * 1.15, mix(u_fogColor, u_skyAmbient * 1.6, envUp), smoothstep(-0.1, 0.4, R.y));
    envCol += u_lightColor * pow(max(dot(R, L), 0.0), mix(12.0, 96.0, 1.0 - rough)) * (0.42 * smoothPow) * (1.0 - shadow * 0.85);
    if (u_lightning > 0.005) {
        envCol += vec3(0.95, 1.35, 2.05) * u_lightning * (0.75 + 1.25 * puddleMask);
    }
    vec3 fresV = F0 + (max(vec3(smoothPow), F0) - F0) * pow(1.0 - NdotV, 4.5);
    vec3 ibl = envCol * fresV * (0.14 + 0.65 * smoothPow + 0.44 * puddleMask);
    if (puddleRippleEnergy > 0.01) {
        // Pure directional specular crescent along the moonlit side of each puddle ripple (zero chalky 360-deg rings!)
        float ripDirLit = clamp(dot(N.xz, normalize(L.xz + V.xz * 0.4 + vec2(1e-5))) * 2.2, 0.0, 1.0);
        ibl += (u_lightColor * 0.32 + u_rimColor * 0.18) * (ripDirLit * puddleRippleEnergy) * (0.30 + 0.70 * fresV.r) * (1.0 - shadow * 0.60);
    }

    // Dramatic backlit rim highlight carving vertical pillars, edges & cliffs without washing out flat rough ground!
    float backMask = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.2);
    float fresRim = pow(1.0 - NdotV, 3.4);
    float flatGroundMask = 1.0 - smoothstep(0.62, 0.90, Ng.y) * smoothstep(0.38, 0.68, rough);
    vec3 rim = u_rimColor * fresRim * (0.14 + 0.46 * backMask) * u_rimStrength * (1.0 - shadow * 0.65)
             * (0.28 + 0.72 * (1.0 - rough * 0.65)) * mix(0.16, 1.0, flatGroundMask);

    vec3 color = ambient + ibl + lit * direct + rim;
    if (snowCov > 0.01) {
        // Soft velvety snow subsurface wrap (cool alpine shadows + warm golden sunlight wrap)
        float wrapL = clamp((dot(N, L) + 0.55) / 1.55, 0.0, 1.0);
        vec3 snowWrap = mix(vec3(0.24, 0.36, 0.56), u_lightColor * 0.42, wrapL * (1.0 - shadow * 0.65));
        color += snowWrap * snowCov * 0.22;
        if (snowSparkle > 0.005) {
            color += (u_lightColor * 0.85 + vec3(0.35, 0.45, 0.60)) * snowSparkle * (1.0 - shadow * 0.70)
                   * (u_hdrMode != 0 ? 1.35 : 0.75);
        }
    }

    // Blazing overhead storm-sky flash directly illuminating every stone, pillar, cliff & wet puddle in combat!
    if (u_lightning > 0.005) {
        vec3 flashDir = normalize(vec3(u_sunDir.x * 0.45, 0.88, u_sunDir.z * 0.45));
        float flashNdotL = clamp(dot(N, flashDir) * 0.72 + 0.28, 0.0, 1.0);
        float flashSpec = pow(max(dot(N, normalize(flashDir + V)), 0.0), mix(16.0, 76.0, 1.0 - rough));
        color += vec3(0.72, 0.94, 1.38) * u_lightning
               * (albedoLin * flashNdotL * 0.68 + vec3(0.45 + 0.58 * puddleMask) * flashSpec * (1.0 - rough * 0.52));
    }

    // Dynamic combat flash light
    if (u_flashIntensity > 0.0) {
        vec3 flVec = u_flashPos - fragPosition;
        float flDist = length(flVec);
        vec3 flDir = flVec / max(flDist, 1e-4);
        float flAtt = clamp(1.0 - flDist / 9.5, 0.0, 1.0);
        float flSpec = pow(max(dot(N, normalize(flDir + V)), 0.0), mix(16.0, 64.0, 1.0 - rough));
        color += u_flashColor * u_flashIntensity * 0.11 * flAtt * flAtt
               * (albedoLin * max(dot(N, flDir), 0.0) + vec3(0.65) * flSpec);
    }

    // Fighter glowing gel bodies reflect & cast color onto arena floor and pillars
    if (u_rayTracing != 0 && u_gelCount > 0) {
        int gelN = clamp(u_gelCount, 0, 2);
        for (int i = 0; i < gelN; ++i) {
            vec3 a = u_gelBase[i], b = u_gelTop[i], gCol = u_gelColor[i];
            vec3 ba = b - a;
            vec3 nearPt = a + ba * clamp(dot(fragPosition - a, ba) / max(dot(ba, ba), 1e-4), 0.0, 1.0);
            vec3 toG = nearPt - fragPosition;
            float distG = length(toG);
            if (distG > 7.5) continue;
            vec3 Lg = toG / max(distG, 1e-4);
            float attG = clamp(1.0 - distG / 7.5, 0.0, 1.0);
            attG *= attG;
            float diffG = max(dot(N, Lg), 0.0);
            float specG = pow(max(dot(N, normalize(Lg + V)), 0.0), mix(14.0, 48.0, 1.0 - rough));
            color += gCol * attG * (albedoLin * diffG * 0.55 + vec3(0.35) * specG * (1.0 - rough * 0.6));
        }
    }

    // Active combat emitters (weapon trails, slashes, projectiles)
    if (u_rayTracing != 0 && u_emitCount > 0) {
        int emitN = clamp(u_emitCount, 0, 16);
        for (int e = 0; e < emitN; ++e) {
            vec3 ep = u_emitPos[e].xyz;
            vec3 toE = ep - fragPosition;
            float d2 = dot(toE, toE);
            if (d2 > 42.25) continue;
            float dist = sqrt(d2);
            vec3 Le = toE / max(dist, 1e-4);
            float att = clamp(1.0 - dist / 6.5, 0.0, 1.0);
            att *= att;
            vec3 ec = u_emitCol[e].rgb * u_emitCol[e].a;
            float diffE = max(dot(N, Le), 0.0);
            float specE = pow(max(dot(N, normalize(Le + V)), 0.0), mix(16.0, 56.0, 1.0 - rough));
            color += ec * att * (albedoLin * diffE * 0.42 + vec3(0.38) * specE * (1.0 - rough * 0.5));
        }
    }

    // Physical arena light sources (palace streetlamps, sconces, braziers, war-pyres) with real shadows!
    if (u_arenaLightCount > 0) {
        float specPowPt = mix(14.0, 56.0, 1.0 - rough);
        vec3 specBasePt = mix(vec3(0.06), albedoLin, metal) * (0.45 + 0.75 * (1.0 - rough));
        bool ultraQ = (u_quality >= 3);
        int lightN = clamp(u_arenaLightCount, 0, 14);
        for (int i = 0; i < lightN; ++i) {
            vec3 lp = u_arenaLightPos[i].xyz;
            float rad = max(u_arenaLightPos[i].w, 1.0);
            vec3 toL = lp - fragPosition;
            float d2 = dot(toL, toL);
            if (d2 > rad * rad) continue;
            float distL = sqrt(d2);
            float u = 1.0 - distL / rad;
            float att = u * u * (3.0 - 2.0 * u) / (1.0 + 0.024 * d2);
            float effAtt = att * u_arenaLightCol[i].a;
            if (effAtt < 0.016) continue;
            vec3 Lpt = toL / max(distL, 1e-4);
            float ndlRaw = dot(N, Lpt);
            float wrapDiff = clamp((ndlRaw + 0.36) * 0.735294, 0.0, 1.0);
            if (wrapDiff <= 0.002) continue;
            float shHW = (i < 4) ? ptHardwareShadow(i, fragPosition, Ng, Lpt) : 0.0;
            bool doCap = ultraQ ? (shHW < 0.85) : (i < 4 && shHW < 0.85 && effAtt > 0.045);
            float shCap = doCap ? ptAnalyticCapsuleShadow(fragPosition, Lpt, distL) : 0.0;
            float ptVis = 1.0 - clamp(max(shHW * 0.88, shCap), 0.0, 0.90);
            if (ptVis <= 0.01) continue;
            vec3 lcol = u_arenaLightCol[i].rgb * (effAtt * ptVis);
            vec3 contrib = albedoLin * (wrapDiff * 1.55);
            if (ndlRaw > 0.01 && (ultraQ || i < 4)) {
                float ndh = max(dot(N, normalize(Lpt + V)), 0.0);
                float sp;
                if (ultraQ) {
                    sp = pow(ndh, specPowPt);
                } else {
                    float s2 = ndh * ndh;
                    float s4 = s2 * s2;
                    float s8 = s4 * s4;
                    sp = mix(s8, s8 * s8, 1.0 - rough);
                }
                contrib += specBasePt * (sp * ndlRaw);
            }
            color += lcol * contrib;
        }
    }

    // Emissive surfaces (lanterns, magma veins, palace trim, glowing runes) -> HDR > 1.0 for bloom!
    vec3 em = u_emissiveFactor;
    if (u_hasEmissiveMap != 0) {
        em *= texture(u_emissiveMap, fragTexCoord).rgb;
    }
    color += em * 2.25;

    // Distance + height exponential atmospheric fog with sun Mie in-scattering
    float density = u_fogParams.x;
    float hFalloff = u_fogParams.y;
    float baseY = u_fogParams.z;
    float maxOp = u_fogParams.w;
    if (density > 0.0) {
        float heightFactor = exp(-max(fragPosition.y - baseY, 0.0) * hFalloff);
        float fogAmt = 1.0 - exp(-dist * density * (0.45 + 0.95 * heightFactor));
        // Gently fade outer non-playable skirts past 28 m into the luminous horizon haze
        float skirtFade = smoothstep(26.0, 52.0, length(fragPosition.xz)) * 0.42;
        fogAmt = clamp(max(fogAmt, skirtFade * heightFactor), 0.0, maxOp);
        vec3 rayDir = (fragPosition - u_viewPos) / max(dist, 1e-4);
        float sunScatter = pow(max(dot(rayDir, normalize(u_sunDir)), 0.0), 5.0);
        vec3 fogCol = mix(u_fogColor, u_fogSunColor, clamp(sunScatter * 0.85, 0.0, 1.0));
        color = mix(color, fogCol, fogAmt);
    }

    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.42);
    }
    finalColor = vec4(color, colDiffuse.a);
}
