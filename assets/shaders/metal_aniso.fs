#version 330
// Metallic Anisotropic Shader — weapons and armor plates (CLAUDE.md Section 5,
// Domain 4). Upgraded with PCSS Contact-Hardening Shadows and Crisp Specular Reflections.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 colDiffuse;         // glTF base colour
uniform vec3 u_viewPos;
uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_spotlightDir;
uniform float u_cosInner;
uniform float u_cosOuter;
uniform vec3 u_lightColor;
uniform vec3 u_bounceColor;

uniform float u_metallic;        // glTF metalness
uniform float u_emissive;        // >0 for the Queen's lava blades
uniform vec3 u_emissiveColor;
uniform float u_time;
uniform float u_hitFlash;
uniform float u_dissolve;        // 0 = solid, 1 = gone (weapon vanish / appear, 19.2)
uniform vec3 u_dissolveColor;    // glowing edge colour (team)
uniform int u_rayTracing;
uniform vec3 u_teamColor;        // Dragon eye glow (25)

uniform vec3 u_flashPos;
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

// Fighter gel capsules for metallic reflection of glowing gel avatars
uniform vec3 u_gelBase[2];
uniform vec3 u_gelTop[2];
uniform vec3 u_gelColor[2];
uniform int u_gelCount;

const vec2 POISSON[12] = vec2[12](
    vec2(-0.326, -0.406), vec2(-0.840, -0.074), vec2(-0.696,  0.457),
    vec2(-0.203,  0.621), vec2( 0.962, -0.195), vec2( 0.473, -0.480),
    vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2( 0.507,  0.064),
    vec2( 0.896,  0.412), vec2(-0.322, -0.933), vec2(-0.792, -0.598)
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
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));

    if (u_rayTracing == 0) {
        float s = 0.0;
        for (int x = -1; x <= 1; ++x)
            for (int y = -1; y <= 1; ++y)
                s += p.z - bias > texture(u_shadowMap, p.xy + vec2(x, y) * texel).r ? 1.0 : 0.0;
        return s / 9.0;
    }

    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);

    float blockerSum = 0.0;
    int blockers = 0;
    for (int i = 0; i < 6; ++i) {
        float d = texture(u_shadowMap, p.xy + rot * POISSON[i * 2] * texel * 2.2).r;
        if (p.z - bias > d) {
            blockerSum += d;
            blockers++;
        }
    }
    if (blockers == 0) return 0.0;
    float avgBlocker = blockerSum / float(blockers);
    float penumbra = clamp((p.z - avgBlocker) * 30.0 / max(avgBlocker, 0.05), 0.7, 2.6);

    float s = 0.0;
    for (int i = 0; i < 12; ++i)
        s += p.z - bias > texture(u_shadowMap, p.xy + rot * POISSON[i] * texel * penumbra).r ? 1.0 : 0.0;
    return s / 12.0;
}

void main() {
    vec3 albedo = colDiffuse.rgb;
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(u_spotlightPos - fragPosition);
    vec3 H = normalize(L + V);

    float theta = dot(-L, normalize(u_spotlightDir));
    float spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
    spot = spot * spot * (3.0 - 2.0 * spot);
    float lit = (1.0 - shadowAt(fragPosLightSpace, N, L)) * spot;
    float diff = max(dot(N, L), 0.0);

    // Kajiya-Kay anisotropic streak along a brushed tangent + clear-coat glint.
    vec3 T = normalize(cross(N, vec3(0.0, 1.0, 0.001)));
    float TdotH = dot(T, H);
    float aniso = pow(sqrt(max(1.0 - TdotH * TdotH, 0.0)), 64.0);
    float coat = pow(max(dot(N, H), 0.0), 140.0);

    float NdotV = max(dot(N, V), 0.0);
    vec3 F0 = mix(vec3(0.04), albedo, u_metallic);
    vec3 fresnel = F0 + (vec3(1.0) - F0) * pow(1.0 - NdotV, 5.0);

    vec3 diffuse = albedo * (1.0 - u_metallic * 0.8) * diff * u_lightColor * 1.4;
    vec3 specular = u_lightColor * fresnel * (aniso * 1.5 + coat * 1.2);

    float side = 1.0 - clamp(N.y, 0.0, 1.0);
    vec3 ambient = albedo * vec3(0.08, 0.06, 0.12)
                 + albedo * u_bounceColor * (0.9 + 1.6 * side)
                 + mix(albedo, vec3(1.0), 0.3) * u_bounceColor * pow(1.0 - NdotV, 3.0) * (0.6 + u_metallic);

    // Soft spot fill so side-on plates read under the overhead spotlight.
    vec3 fill = albedo * u_lightColor * spot * (0.28 + 0.22 * NdotV) * (1.0 - 0.5 * u_metallic)
              + F0 * u_lightColor * spot * 0.35 * pow(1.0 - NdotV, 2.0);
    vec3 color = ambient * 0.6 + fill + lit * (diffuse + specular);
    if (u_rayTracing != 0 && u_gelCount > 0) {
        vec3 R = reflect(-V, N);
        for (int i = 0; i < 2; ++i) {
            if (i >= u_gelCount) break;
            vec3 a = u_gelBase[i], b = u_gelTop[i], gCol = u_gelColor[i];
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
            vec3 Lg = toG / max(distG, 1e-4);
            float att = clamp(1.0 - distG / 8.5, 0.0, 1.0);
            float rayHit = exp(-max(0.0, dRay - 0.12) * max(0.0, dRay - 0.12) / (0.42 * 0.42));
            vec3 Hg = normalize(Lg + V);
            float specG = pow(max(dot(N, Hg), 0.0), 32.0);
            float diffG = max(dot(N, Lg), 0.0);
            color += gCol * att * (
                rayHit * fresnel * (0.45 + 0.55 * u_metallic)
              + (specG * 0.65 + diffG * 0.28) * mix(vec3(1.0), albedo, 0.4)
            );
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
    color = mix(color, vec3(1.5), u_hitFlash * 0.6);
    if (u_dissolve > 0.0) {
        float n = 0.65 * dnoise(fragPosition * 14.0) + 0.35 * dhash(floor(fragPosition * 40.0));
        if (n < u_dissolve) discard;
        float edge = 1.0 - smoothstep(u_dissolve, u_dissolve + 0.12, n);
        color += u_dissolveColor * edge * 6.0;
    }
    finalColor = vec4(color, 1.0);
}
