#version 330
// Metallic Anisotropic Shader — weapons and armor plates (CLAUDE.md Section 5,
// Domain 4). Upgraded with PCSS Contact-Hardening Shadows and Crisp Specular Reflections.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 colDiffuse;         // glTF base colour
uniform sampler2D texture0;      // Albedo / Diffuse texture
uniform sampler2D texture1;      // Metallic texture (glTF B channel)
uniform sampler2D texture2;      // Tangent-space normal map (+Y GL)
uniform sampler2D u_roughnessMap;// Roughness texture (glTF G channel)
uniform int u_hasAlbedoMap;
uniform int u_hasNormalMap;
uniform int u_hasMRMap;

uniform vec3 u_viewPos;
uniform sampler2D u_shadowMap;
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

uniform float u_metallic;        // glTF metalness
uniform float u_roughness;       // 0.12 = honed weapon blade, 0.48 = brushed forged armor
uniform int u_isWeapon;          // 0 = armor plate, 1 = weapon / metal projectile
uniform float u_polish;          // 0 = forged armour, 1 = polished mirror plate (silver armour)
// Image-based reflections for polished plate: the arena's real 360 sky panorama (mip-blurred by
// roughness), graded like cinematic_sky.fs so the armour reflects the sky the player sees.
uniform sampler2D u_envPano;
uniform int u_hasEnvPano;
uniform float u_envAz;           // panorama azimuth offset (sun azimuth - 0.35, as the sky dome)
uniform vec3 u_envZenith;
uniform vec3 u_envMid;
uniform vec3 u_envHorizon;
uniform vec3 u_envCloud;
uniform float u_envExposure;
uniform float u_emissive;        // >0 for the Queen's lava blades & glowing projectiles
uniform vec3 u_emissiveColor;
uniform float u_time;
uniform float u_hitFlash;
uniform float u_burn;
uniform float u_parryGlow;       // 0..1 live weapon-edge steel glint & counter-charge surge (replaces parry text)
uniform vec3 u_parryColor;       // warm incandescent white-gold / prismatic aqua steel glint tint
uniform float u_dissolve;        // 0 = solid, 1 = gone (weapon vanish / appear, 19.2)
uniform vec3 u_dissolveColor;    // glowing edge colour (team)
uniform int u_rayTracing;
uniform vec3 u_teamColor;        // Wearer team color (also Dragon eye glow, 25)

uniform vec3 u_flashPos;
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

// Fighter gel capsules for metallic reflection of glowing gel avatars
uniform vec3 u_gelBase[2];
uniform vec3 u_gelTop[2];
uniform vec3 u_gelColor[2];
uniform int u_gelCount;

// Active glowing projectile emitters in the arena
uniform vec4 u_emitPos[16];
uniform vec4 u_emitCol[16];
uniform int u_emitCount;

// Themed arena light fixtures (streetlamps, sconces, braziers)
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

float dhash(vec3 p) { return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
float dnoise(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(dhash(i), dhash(i + vec3(1, 0, 0)), f.x), mix(dhash(i + vec3(0, 1, 0)), dhash(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(dhash(i + vec3(0, 0, 1)), dhash(i + vec3(1, 0, 1)), f.x), mix(dhash(i + vec3(0, 1, 1)), dhash(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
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
        float penumbra = clamp((p.z - avgBlocker) * 30.0 / max(avgBlocker, 0.05), 0.7, 2.6);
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

float ptShadowChar(int idx, vec3 worldPos, vec3 N, vec3 L) {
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

vec3 perturbNormal(vec3 N, vec3 V, vec2 uv) {
    vec3 mapN = texture(texture2, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.85;
    vec3 dp1 = dFdx(fragPosition);
    vec3 dp2 = dFdy(fragPosition);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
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

// Karis 2014, "Physically Based Shading on Mobile": analytic fit of the split-sum
// environment BRDF (Lazarov) - how much of the prefiltered environment a surface reflects.
vec3 envBRDFApprox(vec3 specColor, float rough, float NoV) {
    const vec4 c0 = vec4(-1.0, -0.0275, -0.572, 0.022);
    const vec4 c1 = vec4(1.0, 0.0425, 1.04, -0.04);
    vec4 r = rough * c0 + c1;
    float a004 = min(r.x * r.x, exp2(-9.28 * NoV)) * r.x + r.y;
    vec2 AB = vec2(-1.04, 1.04) * a004 + r.zw;
    return specColor * AB.x + AB.y;
}

// The environment seen along R: the graded sky panorama above the horizon (blurrier for rougher
// metal), a lit ground below it.
vec3 sampleEnv(vec3 R, float rough) {
    R = normalize(R);
    float elev = R.y;
    vec3 sky = mix(u_envHorizon, u_envMid, smoothstep(0.0, 0.35, elev));
    sky = mix(sky, u_envZenith, smoothstep(0.35, 1.0, elev));
    if (u_hasEnvPano != 0) {
        float az = atan(R.z, R.x) - u_envAz;
        float u = fract(az / 6.2831853 + 0.5);
        float v = clamp(0.5 - asin(clamp(elev, -1.0, 1.0)) / 3.14159265, 0.002, 0.998);
        vec3 pano = textureLod(u_envPano, vec2(u, v), rough * 7.0).rgb;
        pano = pow(max(pano, vec3(0.0)), vec3(2.2));
        float pl = dot(pano, vec3(0.299, 0.587, 0.114));
        vec3 graded = mix(u_envZenith * 0.75, u_envMid * 1.15, smoothstep(0.04, 0.30, pl));
        graded = mix(graded, u_envCloud * 0.95, smoothstep(0.32, 0.85, pl));
        graded = mix(graded, pano * 0.85, 0.30);
        sky = mix(sky, graded, smoothstep(-0.02, 0.14, elev) * 0.82);
    }
    vec3 ground = u_bounceColor * 1.6 + u_skyAmbient * 0.85;
    return mix(ground, sky, smoothstep(-0.12, 0.05, elev)) * u_envExposure;
}

void main() {
    vec3 albedo = colDiffuse.rgb;
    if (u_hasAlbedoMap != 0) {
        albedo *= texture(texture0, fragTexCoord).rgb;
    }
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    if (u_hasNormalMap != 0) {
        N = perturbNormal(N, V, fragTexCoord);
    }
    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(u_spotlightPos - fragPosition);
    vec3 H = normalize(L + V);

    bool isWeapon = (u_isWeapon != 0);
    float baseRough = (u_roughness > 0.001) ? u_roughness : (isWeapon ? 0.14 : 0.46);
    float mapMetal = u_metallic;
    if (u_hasMRMap != 0) {
        baseRough = clamp(mix(baseRough, texture(u_roughnessMap, fragTexCoord).g, 0.78), 0.06, 0.92);
        mapMetal = clamp(mix(u_metallic, texture(texture1, fragTexCoord).b, 0.75), 0.0, 1.0);
    }
    float brush = dnoise(fragPosition * vec3(42.0, 14.0, 42.0));
    float rough = clamp(baseRough + (brush - 0.5) * (isWeapon ? 0.04 : 0.10), 0.06, 0.88);
    float smoothK = 1.0 - rough;

    float spot = 1.0;
    if (u_isDirectional == 0) {
        float theta = dot(-L, normalize(u_spotlightDir));
        spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
        spot = spot * spot * (3.0 - 2.0 * spot);
    }
    float lit = (1.0 - shadowAt(fragPosLightSpace, N, L)) * spot;
    float diff = max(dot(N, L), 0.0);

    // Brushed metallic anisotropic highlight + sharpness modulated by surface roughness.
    vec3 T = normalize(cross(N, vec3(0.0, 1.0, 0.001)));
    float TdotH = dot(T, H);
    float anisoExp = mix(20.0, 96.0, smoothK);
    float coatExp = mix(28.0, 180.0, smoothK);
    float aniso = pow(sqrt(max(1.0 - TdotH * TdotH, 0.0)), anisoExp);
    float coat = pow(max(dot(N, H), 0.0), coatExp);

    float NdotV = max(dot(N, V), 0.0);
    float effMetal = isWeapon ? max(mapMetal, 0.72) : mix(min(mapMetal, 0.86), max(mapMetal, 0.97), u_polish);
    vec3 F0 = mix(vec3(0.04), isWeapon ? max(albedo, vec3(0.32)) : albedo, effMetal);
    vec3 fresnel = F0 + (vec3(1.0) - F0) * pow(1.0 - NdotV, 5.0);

    vec3 diffuse = albedo * (1.0 - effMetal * 0.76) * diff * u_lightColor * (isWeapon ? 1.05 : 1.15);
    float specScale = isWeapon ? 1.75 : mix(0.36 + 0.42 * smoothK, 1.35, u_polish);
    vec3 specular = u_lightColor * fresnel * (aniso * specScale + coat * (isWeapon ? 1.45 : mix(0.22, 1.25, u_polish)));

    float side = 1.0 - clamp(N.y, 0.0, 1.0);
    vec3 skyFill = (u_isDirectional != 0) ? u_skyAmbient : vec3(0.07, 0.06, 0.10);
    vec3 ambient = (albedo * skyFill * 1.15
                 + albedo * u_bounceColor * (0.55 + 0.85 * side)) * mix(1.0, 0.12, u_polish);

    // Subtle directional fill without washing armor plates out into shiny plastic.
    vec3 fill = albedo * u_lightColor * spot * (0.14 + 0.12 * NdotV) * (1.0 - 0.55 * effMetal) * mix(1.0, 0.25, u_polish);

    // Procedural Arena / Studio Environment Reflection (sky-matched in directional mode)
    vec3 R = reflect(-V, N);
    float envUp = smoothstep(-0.10, 0.78, R.y);
    float skySpot = pow(max(dot(R, L), 0.0), mix(14.0, 96.0, smoothK));
    float az = atan(R.z, R.x);
    float studioBand = smoothstep(0.35, 0.95, sin(az * 2.0 + R.y * 5.0));
    float horizonStrip = pow(clamp(1.0 - abs(R.y - 0.14) * 4.2, 0.0, 1.0), 2.2);
    float rimStrip = pow(clamp(1.0 - abs(R.y + 0.06) * 5.5, 0.0, 1.0), 2.5);
    vec3 envTop = (u_isDirectional != 0) ? (u_skyAmbient * 2.4) : vec3(0.18, 0.28, 0.42);
    vec3 envHoriz = (u_isDirectional != 0) ? u_rimColor : vec3(0.48, 0.70, 0.95);
    vec3 envSky = mix(vec3(0.02, 0.05, 0.10), envTop, envUp)
                + u_lightColor * skySpot * (isWeapon ? 2.4 : mix(0.48, 1.9, u_polish))
                + envHoriz * horizonStrip * (isWeapon ? (0.85 + 0.95 * studioBand) : mix(0.28, 0.75 + 0.85 * studioBand, u_polish))
                + u_lightColor * rimStrip * (isWeapon ? 0.65 : mix(0.18, 0.55, u_polish));
    vec3 envGround = mix(vec3(0.05, 0.03, 0.03), u_bounceColor * 1.5, 0.70);
    vec3 litGround = u_bounceColor * 1.6 + skyFill * 0.85 + u_lightColor * 0.10;
    envGround = mix(envGround, litGround, u_polish);
    float chromeBands = 0.55 + 0.45 * smoothstep(-0.2, 0.6, sin(az * 3.0 + R.y * 7.0));
    envSky *= mix(1.0, chromeBands, u_polish);
    vec3 envCol = mix(envGround, envSky, smoothstep(-0.18, 0.18, R.y));
    float envGain = isWeapon ? (0.68 + 0.78 * smoothK) : mix(0.10 + 0.18 * smoothK, 0.62 + 0.70 * smoothK, u_polish);
    vec3 envRefl = envCol * fresnel * envGain * mix(0.65, 1.0, spot * 0.65 + 0.35);

    // Backlit cinematic sun silhouette rim on armor and blades
    float backSun = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.2);
    vec3 sunRim = (u_isDirectional != 0)
                ? (u_rimColor * pow(1.0 - NdotV, 3.0) * (0.25 + 1.05 * backSun) * u_rimStrength * (isWeapon ? 0.95 : 0.72))
                : vec3(0.0);

    vec3 color = ambient * 0.62 + fill + envRefl + lit * (diffuse + specular) + sunRim;
    if (u_polish > 0.001) {
        // 1) interpolated / skinned normals can face away from the eye at silhouettes; the
        //    reflection would then point INTO the model. Bend such normals back toward the view.
        vec3 Np = N;
        float nv = dot(Np, V);
        if (nv < 0.05) Np = normalize(Np + V * (0.05 - nv));
        float NoVp = clamp(dot(Np, V), 1e-3, 1.0);
        vec3 Rp = reflect(-V, Np);
        // 2) horizon fade: reflections that would come from below the surface are occluded
        float horizon = clamp(1.0 + dot(Rp, normalize(fragNormal)), 0.0, 1.0);
        horizon *= horizon;
        // 3) metal = coloured specular only (no diffuse); split-sum environment reflection
        vec3 specColor = mix(vec3(0.04), albedo, effMetal);
        vec3 ibl = sampleEnv(Rp, rough) * envBRDFApprox(specColor, rough, NoVp) * horizon;
        // shadowed parts still reflect the sky, a little dimmer
        ibl *= mix(0.7, 1.0, lit);
        vec3 polished = ibl + lit * specular + sunRim * 0.6 + ambient * 0.25;
        color = mix(color, polished, u_polish);
    }
    if (u_rayTracing != 0 && u_gelCount > 0) {
        for (int i = 0; i < 2; ++i) {
            if (i >= u_gelCount) break;
            vec3 a = u_gelBase[i], b = u_gelTop[i], gCol = u_gelColor[i];
            // Prevent wearer's own inner gel capsule from tinting armor helmets/plates neon pink/cyan.
            bool isSelfGel = !isWeapon && (dot(gCol - u_teamColor, gCol - u_teamColor) < 0.06);
            vec3 ba = b - a;
            float baba = max(dot(ba, ba), 1e-4);
            vec3 oa = fragPosition - a;
            float bard = dot(ba, R);
            float denom = baba - bard * bard;
            float s = (denom > 1e-5) ? clamp((dot(ba, oa) - bard * dot(R, oa)) / denom, 0.0, 1.0) : 0.5;
            vec3 cSeg = a + ba * s;
            float tR = max(0.0, dot(cSeg - fragPosition, R));
            vec3 pRay = fragPosition + R * tR;
            cSeg = a + ba * clamp(dot(pRay - a, ba) / baba, 0.0, 1.0);
            float dRay = length(pRay - cSeg);

            vec3 nearPt = a + ba * clamp(dot(fragPosition - a, ba) / baba, 0.1, 0.9);
            vec3 toG = nearPt - fragPosition;
            float distG = length(toG);
            if (isSelfGel) {
                // Only faint grazing rim glint from own energy core
                color += gCol * fresnel * 0.08;
                continue;
            }
            vec3 Lg = toG / max(distG, 1e-4);
            float att = clamp(1.0 - distG / 8.5, 0.0, 1.0);
            float coneW = isWeapon ? 0.30 : 0.52;
            float rayHit = exp(-max(0.0, dRay - 0.10) * max(0.0, dRay - 0.10) / (coneW * coneW))
                         * step(0.0, dot(R, Lg));
            vec3 Hg = normalize(Lg + V);
            float specG = pow(max(dot(N, Hg), 0.0), mix(18.0, 64.0, smoothK));
            float diffG = max(dot(N, Lg), 0.0);
            float gelGain = isWeapon ? 1.15 : 0.42;
            color += gCol * att * gelGain * (
                rayHit * fresnel * (0.50 + 0.65 * effMetal)
              + specG * (isWeapon ? 0.72 : 0.25) * F0
              + diffG * (isWeapon ? 0.12 : 0.08) * albedo
            );
        }
    }
    if (u_rayTracing != 0 && u_emitCount > 0) {
        for (int e = 0; e < 16; ++e) {
            if (e >= u_emitCount) break;
            vec3 ep = u_emitPos[e].xyz;
            vec3 toE = ep - fragPosition;
            float d2 = dot(toE, toE);
            if (d2 > 42.25) continue; // > 6.5m
            float dist = sqrt(d2);
            vec3 Le = toE / max(dist, 1e-4);
            float att = clamp(1.0 - dist / 6.5, 0.0, 1.0);
            att *= att;
            float tR = max(0.0, dot(toE, R));
            float dRay = length((fragPosition + R * tR) - ep);
            float er = max(u_emitPos[e].w, 0.18);
            float rHit = (tR > 0.0) ? exp(-dRay * dRay / (er * er * (isWeapon ? 2.2 : 3.2))) : 0.0;
            vec3 He = normalize(Le + V);
            float specE = pow(max(dot(N, He), 0.0), mix(20.0, 72.0, smoothK));
            vec3 ec = u_emitCol[e].rgb * u_emitCol[e].a;
            color += ec * att * (rHit * fresnel * (isWeapon ? 1.45 : 0.45)
                   + specE * F0 * (isWeapon ? 1.15 : 0.35)
                   + max(dot(N, Le), 0.0) * albedo * (isWeapon ? 0.22 : 0.16));
        }
    }
    if (u_arenaLightCount > 0) {
        float spPow = mix(18.0, 56.0, smoothK);
        for (int i = 0; i < 14; ++i) {
            if (i >= u_arenaLightCount) break;
            vec3 lp = u_arenaLightPos[i].xyz;
            float rad = max(u_arenaLightPos[i].w, 1.0);
            vec3 toL = lp - fragPosition;
            float d2 = dot(toL, toL);
            if (d2 > rad * rad) continue;
            float dist = sqrt(d2);
            float u = 1.0 - dist / rad;
            float effAtt = (u * u / (1.0 + 0.032 * d2)) * u_arenaLightCol[i].a;
            if (effAtt < 0.015) continue;
            vec3 Lpt = toL / max(dist, 1e-4);
            float ndl = max(dot(N, Lpt), 0.0);
            if (ndl <= 0.005) continue;
            float ptVis = 1.0 - ((i < 4) ? ptShadowChar(i, fragPosition, N, Lpt) : 0.0);
            float sp = pow(max(dot(N, normalize(Lpt + V)), 0.0), spPow);
            color += u_arenaLightCol[i].rgb * (effAtt * ptVis) * (albedo * (1.0 - effMetal * 0.65) * ndl * 0.85 + F0 * sp * (isWeapon ? 1.1 : 0.45));
        }
    }
    if (u_emissive > 0.0) {
        float flicker = 0.85 + 0.15 * sin(u_time * 17.0 + fragPosition.y * 9.0);
        color += u_emissiveColor * u_emissive * flicker;
    }
    if (u_flashIntensity > 0.0) {
        vec3 d = u_flashPos - fragPosition;
        float att = clamp(1.0 - length(d) / 4.5, 0.0, 1.0);
        color += u_flashColor * u_flashIntensity * 0.08 * att * att * max(dot(N, normalize(d)), 0.0);
    }
    if (colDiffuse.a < 0.1) {          // glow-marked material (Dragon's hollow eyes, 25)
        color = u_teamColor * (1.25 + 0.25 * sin(u_time * 3.0));
    }
    if (u_burn > 0.004) {
        float b = clamp(u_burn, 0.0, 1.0);
        float throb = 0.54 + 0.46 * sin(u_time * 9.6 - fragPosition.y * 4.5);
        float heatRim = pow(1.0 - max(dot(N, V), 0.0), 2.2) * (0.65 + 0.65 * throb);
        float band = 0.5 + 0.5 * sin(fragPosition.y * 9.5 - u_time * 7.2 + fragPosition.x * 4.0);
        vec3 redHot = mix(vec3(1.35, 0.14, 0.015), vec3(2.55, 0.72, 0.08), band * throb);
        color += redHot * (heatRim * 1.40 + (0.22 + 0.38 * throb) * band) * b;
    }
    if (isWeapon && u_parryGlow > 0.004) {
        float pg = clamp(u_parryGlow, 0.0, 1.4);
        // Travelling mirror-bright tempered-steel sheen sweeping along the blade length
        float sweepPhase = fragPosition.y * 9.5 + fragPosition.x * 5.0 + fragPosition.z * 5.0 - u_time * 13.5;
        float glintBand = pow(0.5 + 0.5 * sin(sweepPhase), 6.0);
        // Crisp Fresnel razor-edge gleam along the honed steel bevel
        float edgeSheen = pow(1.0 - max(dot(N, V), 0.0), 2.0);
        // High-frequency incandescent steel sparkle on the initial parry impact burst (pg > 0.65)
        float impactBurst = smoothstep(0.55, 1.0, pg);
        vec3 hotCore = vec3(1.65, 1.56, 1.38);
        vec3 glintCol = mix(u_parryColor, hotCore, 0.45 * glintBand + 0.40 * impactBurst);
        color += glintCol * (edgeSheen * 1.65 + glintBand * 1.45 + impactBurst * 0.95) * pg;
    }
    color = mix(color, vec3(1.5), u_hitFlash * 0.6);
    if (u_dissolve > 0.0) {
        float n = 0.65 * dnoise(fragPosition * 14.0) + 0.35 * dhash(floor(fragPosition * 40.0));
        if (n < u_dissolve) discard;
        float edge = 1.0 - smoothstep(u_dissolve, u_dissolve + 0.12, n);
        color += u_dissolveColor * edge * 6.0;
    }
    finalColor = vec4(color, 1.0);
}
