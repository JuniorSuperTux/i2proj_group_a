#version 330
// AAA Woven Cloth, Jacquard Brocade, Velvet, Silk & Oiled Leather Shader
// for skinned character apparel (capes, coats, sleeves, hats, leather boots).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in vec3 fragLocalPos;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform sampler2D texture0;       // Albedo / Diffuse
uniform sampler2D texture2;       // Tangent-space normal map (+Y GL)
uniform sampler2D u_roughnessMap; // Roughness map (G channel)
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
uniform int u_hdrMode;

uniform float u_roughness;
uniform float u_sheenStrength;    // 0.15 leather, 0.45 linen, 0.85 velvet/satin
uniform vec3 u_sheenColor;
uniform float u_subsurface;       // thin-cloth backlit rim transmittance
uniform float u_time;
uniform float u_hitFlash;
uniform float u_burn;
uniform float u_dissolve;
uniform vec3 u_dissolveColor;
uniform int u_rayTracing;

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

vec3 perturbNormal(vec3 N, vec2 uv) {
    vec3 mapN = texture(texture2, uv).xyz * 2.0 - 1.0;
    mapN.xy *= 0.95;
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

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    float bias = max(0.0016 * (1.0 - dot(N, L)), 0.0005);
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
        float penumbra = clamp((p.z - avgBlocker) * 28.0 / max(avgBlocker, 0.05), 0.7, 2.5);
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

float ptShadowCloth(int idx, vec3 worldPos, vec3 N, vec3 L) {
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

void main() {
    vec3 albedo = colDiffuse.rgb;
    if (u_hasAlbedoMap != 0) {
        albedo *= texture(texture0, fragTexCoord).rgb;
    }
    vec3 N = normalize(fragNormal);
    if (!gl_FrontFacing) N = -N;
    vec3 V = normalize(u_viewPos - fragPosition);
    if (u_hasNormalMap != 0 && u_quality > 0) {
        N = perturbNormal(N, fragTexCoord);
    }
    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(u_spotlightPos - fragPosition);
    vec3 H = normalize(L + V);

    float rough = clamp(u_roughness, 0.12, 0.96);
    if (u_hasMRMap != 0) {
        rough = clamp(mix(rough, texture(u_roughnessMap, fragTexCoord).g, 0.80), 0.14, 0.96);
    }

    float spot = 1.0;
    if (u_isDirectional == 0) {
        float theta = dot(-L, normalize(u_spotlightDir));
        spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
        spot = spot * spot * (3.0 - 2.0 * spot);
    }
    float lit = (1.0 - shadowAt(fragPosLightSpace, N, L)) * spot;

    // Wrapped tactile diffuse scattering + broad specular sheen (leather / satin / velvet)
    float wrap = mix(0.15, 0.42, rough);
    float diffWrap = clamp((dot(N, L) + wrap) / (1.0 + wrap), 0.0, 1.0);
    float NdotV = max(dot(N, V), 0.0);
    float NdotH = max(dot(N, H), 0.0);

    float specPow = mix(64.0, 10.0, rough);
    float specAmt = mix(0.45, 0.04, rough);
    vec3 specLobe = u_lightColor * pow(NdotH, specPow) * specAmt * (0.25 + 0.75 * max(dot(N, L), 0.0));

    // Charlie-style retro-reflective velvet / silk fuzz rim sheen
    float fuzz = pow(1.0 - NdotV, mix(2.2, 3.8, 1.0 - rough));
    vec3 sheen = u_sheenColor * u_sheenStrength * fuzz * (0.35 + 0.65 * spot);

    // Backlit fabric translucency for thin capes & sash silhouettes
    float backlit = pow(clamp(dot(-V, L) * 0.5 + 0.5, 0.0, 1.0), 2.4) * pow(1.0 - NdotV, 1.6);
    vec3 sss = albedo * u_lightColor * backlit * u_subsurface * spot;

    float side = 1.0 - clamp(N.y, 0.0, 1.0);
    vec3 skyFill = (u_isDirectional != 0) ? (u_skyAmbient * 1.25) : vec3(0.08, 0.07, 0.11);
    vec3 ambient = albedo * skyFill
                 + albedo * u_bounceColor * (0.65 + 0.90 * side);
    vec3 fill = albedo * u_lightColor * spot * 0.14 * (0.4 + 0.6 * NdotV);
    vec3 sunRim = (u_isDirectional != 0)
                ? (u_rimColor * pow(1.0 - NdotV, 2.6) * (0.20 + 0.95 * backlit) * u_rimStrength * 0.72)
                : vec3(0.0);

    vec3 color = ambient * 0.65 + fill + lit * (albedo * diffWrap * u_lightColor * 1.15 + specLobe) + sheen + sss + sunRim;

    // RT gel proximity tint + active arena emitters
    if (u_rayTracing != 0 && u_gelCount > 0) {
        for (int i = 0; i < 2; ++i) {
            if (i >= u_gelCount) break;
            vec3 a = u_gelBase[i], b = u_gelTop[i], gCol = u_gelColor[i];
            vec3 ba = b - a;
            vec3 nearPt = a + ba * clamp(dot(fragPosition - a, ba) / max(dot(ba, ba), 1e-4), 0.1, 0.9);
            vec3 toG = nearPt - fragPosition;
            float distG = length(toG);
            float att = clamp(1.0 - distG / 6.5, 0.0, 1.0);
            float rimG = pow(1.0 - NdotV, 2.0) * max(dot(N, toG / max(distG, 1e-4)) * 0.5 + 0.5, 0.0);
            color += gCol * att * (rimG * 0.35 + max(dot(N, toG / max(distG, 1e-4)), 0.0) * albedo * 0.14);
        }
    }
    if (u_rayTracing != 0 && u_emitCount > 0) {
        int emitN = clamp(u_emitCount, 0, 16);
        for (int e = 0; e < emitN; ++e) {
            vec3 ep = u_emitPos[e].xyz;
            vec3 toE = ep - fragPosition;
            float d2 = dot(toE, toE);
            if (d2 > 36.0) continue;
            float dist = sqrt(d2);
            float att = clamp(1.0 - dist / 6.0, 0.0, 1.0);
            att *= att;
            vec3 Le = toE / max(dist, 1e-4);
            vec3 ec = u_emitCol[e].rgb * u_emitCol[e].a;
            color += ec * att * (max(dot(N, Le), 0.0) * albedo * 0.45 + pow(1.0 - NdotV, 2.2) * 0.25);
        }
    }
    if (u_arenaLightCount > 0) {
        float rimBase = pow(1.0 - NdotV, 2.2);
        int lightN = clamp(u_arenaLightCount, 0, 14);
        for (int i = 0; i < lightN; ++i) {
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
            float ndl = dot(N, Lpt);
            float wrapL = clamp((ndl + 0.30) * 0.76923, 0.0, 1.0);
            if (wrapL <= 0.002) continue;
            float ptVis = 1.0 - ((i < 4) ? ptShadowCloth(i, fragPosition, N, Lpt) : 0.0);
            float rimL = rimBase * max(ndl * 0.5 + 0.5, 0.0);
            color += u_arenaLightCol[i].rgb * (effAtt * ptVis) * (albedo * wrapL * 0.95 + u_sheenColor * rimL * 0.25);
        }
    }
    if (u_flashIntensity > 0.0) {
        vec3 d = u_flashPos - fragPosition;
        float att = clamp(1.0 - length(d) / 4.5, 0.0, 1.0);
        color += u_flashColor * u_flashIntensity * 0.08 * att * att * max(dot(N, normalize(d)), 0.0);
    }

    if (u_burn > 0.004) {
        float b = clamp(u_burn, 0.0, 1.0);
        float throb = 0.54 + 0.46 * sin(u_time * 9.6 - fragLocalPos.y * 4.8);
        vec3 bp = fragLocalPos * 9.0 - vec3(0.0, u_time * 3.1, 0.0);
        float g1 = abs(dot(sin(bp), cos(bp.yzx)));
        float emberEdge = 1.0 - smoothstep(0.03, 0.34, g1);
        float heatRim = pow(1.0 - max(dot(N, V), 0.0), 2.15) * (0.62 + 0.68 * throb);
        vec3 scorchCol = mix(vec3(1.35, 0.14, 0.015), vec3(2.65, 0.76, 0.08), smoothstep(0.25, 0.90, emberEdge * throb));
        // Subtle heat-char darken on fabric + blazing molten rim & crawling ember filaments
        color = mix(color, color * vec3(0.52, 0.30, 0.24), b * 0.35);
        color += scorchCol * (emberEdge * 0.58 * throb + heatRim * 1.45) * b;
        color += vec3(0.55, 0.09, 0.01) * (0.35 + 0.55 * throb) * b;
    }

    color = mix(color, vec3(1.45), u_hitFlash * 0.65);
    if (u_dissolve > 0.0) {
        float n = 0.65 * dnoise(fragLocalPos * 12.0) + 0.35 * dhash(floor(fragLocalPos * 36.0));
        if (n < u_dissolve) discard;
        float edge = 1.0 - smoothstep(u_dissolve, u_dissolve + 0.12, n);
        color += u_dissolveColor * edge * 5.5;
    }
    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + max(color - vec3(0.85), vec3(0.0)) * 0.42);
    }
    finalColor = vec4(color, 1.0);
}
