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
    vec3 fresV = F0 + (max(vec3(smoothPow), F0) - F0) * pow(1.0 - NdotV, 4.5);
    vec3 ibl = envCol * fresV * (0.14 + 0.65 * smoothPow);

    // Dramatic backlit rim highlight carving vertical pillars, edges & cliffs without washing out flat rough ground!
    float backMask = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.2);
    float fresRim = pow(1.0 - NdotV, 3.4);
    float flatGroundMask = 1.0 - smoothstep(0.62, 0.90, Ng.y) * smoothstep(0.38, 0.68, rough);
    vec3 rim = u_rimColor * fresRim * (0.14 + 0.46 * backMask) * u_rimStrength * (1.0 - shadow * 0.65)
             * (0.28 + 0.72 * (1.0 - rough * 0.65)) * mix(0.16, 1.0, flatGroundMask);

    vec3 color = ambient + ibl + lit * direct + rim;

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
        for (int i = 0; i < 2; ++i) {
            if (i >= u_gelCount) break;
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
        for (int e = 0; e < 16; ++e) {
            if (e >= u_emitCount) break;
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
        for (int i = 0; i < 14; ++i) {
            if (i >= u_arenaLightCount) break;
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
