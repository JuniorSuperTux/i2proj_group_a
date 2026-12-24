#version 330
// Metallic & Sculpted Trim PBR Shader for 3D Battlefield Clocks
// (SEA Shrine brass inlay & sundial ring, SKY Celestial Armillary Orrery brass/pearls,
//  LAVA forged obsidian-iron anchor stones & bezels).
// Follows all Graphics Settings: u_quality (0..3), u_rayTracing (0/1), u_hdrMode (0/1).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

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

uniform vec3 u_viewPos;
uniform float u_time;
uniform vec3 u_baseColor;
uniform vec3 u_emissiveColor;
uniform float u_metallic;
uniform float u_roughness;
uniform float u_alpha;
uniform float u_rainStrength;
uniform float u_lightning;
uniform int u_quality;
uniform int u_rayTracing;
uniform int u_hdrMode;

const vec2 POISSON[8] = vec2[8](
    vec2(-0.326, -0.406), vec2(-0.840,  0.074), vec2(-0.203,  0.621), vec2( 0.962, -0.195),
    vec2( 0.473, -0.480), vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2(-0.792, -0.598)
);

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

float hash21(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float calcShadow(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    float bias = max(0.0014 * (1.0 - dot(N, L)), 0.0004);
    if (u_quality <= 0) {
        return (p.z - bias > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    }
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    if (u_quality == 1 || u_rayTracing == 0) {
        float s = 0.0;
        s += (p.z - bias > texture(u_shadowMap, p.xy + vec2(-0.6, -0.6) * texel).r) ? 1.0 : 0.0;
        s += (p.z - bias > texture(u_shadowMap, p.xy + vec2( 0.6, -0.6) * texel).r) ? 1.0 : 0.0;
        s += (p.z - bias > texture(u_shadowMap, p.xy + vec2(-0.6,  0.6) * texel).r) ? 1.0 : 0.0;
        s += (p.z - bias > texture(u_shadowMap, p.xy + vec2( 0.6,  0.6) * texel).r) ? 1.0 : 0.0;
        return s * 0.25;
    }
    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);
    int taps = (u_quality >= 3) ? 8 : 4;
    float s = 0.0;
    for (int i = 0; i < 8; ++i) {
        if (i >= taps) break;
        int idx = (taps == 4) ? i * 2 : i;
        vec2 off = rot * POISSON[idx] * texel * 1.65;
        s += (p.z - bias > texture(u_shadowMap, p.xy + off).r) ? 1.0 : 0.0;
    }
    return s / float(taps);
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.001);

    vec3 L;
    float atten = 1.0;
    if (u_isDirectional != 0) {
        L = normalize(u_sunDir);
        atten = max(u_sunIntensity, 0.5);
    } else {
        vec3 toL = u_spotlightPos - fragPosition;
        float dist = length(toL);
        L = toL / max(dist, 0.001);
        float spot = smoothstep(u_cosOuter, u_cosInner, dot(-L, normalize(u_spotlightDir)));
        atten = spot / (1.0 + 0.0025 * dist * dist);
    }

    float rough = clamp(u_roughness, 0.06, 0.92);
    if (u_rainStrength > 0.01) {
        rough = mix(rough, max(0.08, rough * 0.52), u_rainStrength * max(N.y, 0.0));
    }

    float metal = clamp(u_metallic, 0.0, 1.0);
    vec3 F0 = mix(vec3(0.04), u_baseColor, metal);
    vec3 H = normalize(L + V);
    float NdotL = max(dot(N, L), 0.0);
    float NdotH = max(dot(N, H), 0.0);
    float HdotV = max(dot(H, V), 0.0);

    // Subtle brushed grain modulation on HIGH / ULTRA
    float brush = 1.0;
    if (u_quality >= 2) {
        float g = sin((fragTexCoord.x * 96.0 + fragTexCoord.y * 14.0)) * 0.055;
        float micro = (hash21(floor(fragTexCoord * 180.0)) - 0.5) * 0.04;
        brush = 1.0 + g + micro;
    }

    // GGX specular
    float a2 = rough * rough * rough * rough;
    float denom = NdotH * NdotH * (a2 - 1.0) + 1.0;
    float D = a2 / max(3.14159265 * denom * denom, 0.0005);
    vec3 F = F0 + (vec3(1.0) - F0) * pow(1.0 - HdotV, 5.0);
    float k = (rough + 1.0) * (rough + 1.0) * 0.125;
    float G = (NdotV / (NdotV * (1.0 - k) + k)) * (NdotL / (NdotL * (1.0 - k) + k));
    vec3 spec = (D * G * F) / max(4.0 * NdotV * NdotL, 0.02);

    vec3 diff = (vec3(1.0) - F) * (1.0 - metal) * u_baseColor * 0.31831;
    float shadow = calcShadow(fragPosLightSpace, N, L);
    vec3 direct = (diff + spec * brush) * u_lightColor * atten * NdotL * (1.0 - 0.72 * shadow);

    // Hemisphere sky + bounce ambient
    float hemi = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 envDiff = mix(u_bounceColor * 1.15, u_skyAmbient * 1.25 + vec3(0.06), hemi);
    vec3 ambient = u_baseColor * envDiff * (1.0 - metal * 0.55);

    // Analytic sky / environment reflection (enhanced when Global Illumination / RT is ON)
    vec3 R = reflect(-V, N);
    float fresnel = pow(1.0 - NdotV, 4.0);
    vec3 envSpecCol = mix(u_bounceColor * 1.4, u_lightColor * 0.72 + u_skyAmbient * 0.85, smoothstep(-0.25, 0.65, R.y));
    float envGain = (u_rayTracing != 0 && u_quality >= 1) ? mix(0.95, 0.28, rough) : mix(0.45, 0.12, rough);
    vec3 envSpec = F * envSpecCol * envGain * (0.45 + 0.55 * fresnel);

    // Rim & lightning sheen
    vec3 rim = u_rimColor * pow(1.0 - NdotV, 3.0) * u_rimStrength * (0.18 + 0.35 * metal);
    vec3 lightFlash = vec3(0.65, 0.84, 1.0) * u_lightning * (0.28 + 0.55 * fresnel) * u_rainStrength;

    vec3 col = ambient + direct + envSpec + rim + lightFlash + u_emissiveColor;

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.80), vec3(0.0)) * 0.45);
    }

    finalColor = vec4(col, clamp(u_alpha, 0.0, 1.0));
}
