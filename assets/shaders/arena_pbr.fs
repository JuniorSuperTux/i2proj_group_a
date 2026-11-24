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

const vec2 POISSON[12] = vec2[12](
    vec2(-0.326, -0.406), vec2(-0.840, -0.074), vec2(-0.696,  0.457),
    vec2(-0.203,  0.621), vec2( 0.962, -0.195), vec2( 0.473, -0.480),
    vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2( 0.507,  0.064),
    vec2( 0.896,  0.412), vec2(-0.322, -0.933), vec2(-0.792, -0.598)
);

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

vec3 perturbNormal(vec3 N, vec2 uv) {
    vec3 mapN = texture(texture2, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.85;
    vec3 dp1 = dFdx(fragPosition);
    vec3 dp2 = dFdy(fragPosition);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
    vec3 dp2perp = cross(dp2, N);
    vec3 dp1perp = cross(N, dp1);
    vec3 T = dp2perp * duv1.x + dp1perp * duv2.x;
    vec3 B = dp2perp * duv1.y + dp1perp * duv2.y;
    float maxL = max(dot(T, T), dot(B, B));
    if (maxL < 1e-8) return N;
    float invmax = inversesqrt(maxL);
    return normalize(mat3(T * invmax, B * invmax, N) * mapN);
}

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.002 || p.x > 0.998 || p.y < 0.002 || p.y > 0.998) return 0.0;
    float bias = max(0.0020 * (1.0 - dot(N, L)), 0.00055);
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));

    // Fade shadow gently near the shadow frustum border
    vec2 edge = smoothstep(vec2(0.002), vec2(0.06), p.xy) * (1.0 - smoothstep(vec2(0.94), vec2(0.998), p.xy));
    float borderFade = edge.x * edge.y;

    if (u_rayTracing == 0) {
        float s = 0.0;
        for (int x = -1; x <= 1; ++x)
            for (int y = -1; y <= 1; ++y)
                s += (p.z - bias > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.4).r) ? 1.0 : 0.0;
        return (s / 9.0) * borderFade;
    }

    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);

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

void main() {
    vec3 albedo = colDiffuse.rgb;
    if (u_hasAlbedoMap != 0) {
        albedo *= texture(texture0, fragTexCoord).rgb;
    }
    // Convert sRGB-authored textures gently toward linear for richer filmic contrast
    vec3 albedoLin = pow(max(albedo, vec3(0.0)), vec3(1.55));

    vec3 Ng = normalize(fragNormal);
    vec3 N = (u_hasNormalMap != 0) ? perturbNormal(Ng, fragTexCoord) : Ng;
    vec3 V = normalize(u_viewPos - fragPosition);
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
    float shadow = shadowAt(fragPosLightSpace, Ng, L);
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
    vec3 direct = (kD * albedoLin * NdotL * 1.10 + spec * 0.85) * u_lightColor * max(u_sunIntensity, 0.85);

    // Rich hemisphere ambient: cool zenith sky above, glowing sea/cloud/magma bounce below
    float upH = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 hemiAmb = mix(u_bounceColor * 1.25, u_skyAmbient * 1.35, upH);
    vec3 ambient = albedoLin * hemiAmb * (1.0 - 0.55 * metal);

    // Subtle IBL environment reflection on wet stone / marble / metal arena trim
    vec3 R = reflect(-V, N);
    float envUp = clamp(R.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 envCol = mix(u_bounceColor * 1.15, mix(u_fogColor, u_skyAmbient * 1.6, envUp), smoothstep(-0.1, 0.4, R.y));
    envCol += u_lightColor * pow(max(dot(R, L), 0.0), mix(8.0, 96.0, 1.0 - rough)) * (0.65 - 0.50 * rough);
    vec3 fresV = F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(1.0 - NdotV, 4.0);
    vec3 ibl = envCol * fresV * (0.28 + 0.55 * (1.0 - rough));

    // Dramatic backlit rim highlight carving pillars, edges, and cliffs against the horizon
    float backMask = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.2);
    float fresRim = pow(1.0 - NdotV, 3.2);
    vec3 rim = u_rimColor * fresRim * (0.14 + 0.46 * backMask) * u_rimStrength * (1.0 - shadow * 0.65) * (0.35 + 0.65 * (1.0 - rough * 0.5));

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

    // Emissive surfaces (lanterns, magma veins, palace trim, glowing runes) -> HDR > 1.0 for bloom!
    vec3 em = u_emissiveFactor;
    if (u_hasEmissiveMap != 0) {
        em *= texture(u_emissiveMap, fragTexCoord).rgb;
    }
    color += em * 2.25;

    // Distance + height exponential atmospheric fog with sun Mie in-scattering
    float dist = length(u_viewPos - fragPosition);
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
