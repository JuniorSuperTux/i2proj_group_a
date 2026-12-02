#version 330
// Colossal World Backdrop Shader (giant impaled swords, celestial gears, pagodas, karst peaks).
// Renders massive distant monuments with dramatic silhouette contrast, strong sunlit rim edges,
// glowing HDR emissive cores (e.g., crossguard gems, lantern windows), and deep aerial perspective
// so bases dissolve smoothly into the luminous horizon mist just like an anime film.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform sampler2D texture0;
uniform int u_hasAlbedoMap;
uniform vec3 u_emissiveFactor;
uniform vec3 u_monumentGlow;       // Per-battlefield HDR accent multiplier for glowing cores
uniform float u_metallic;
uniform float u_roughness;

uniform vec3 u_viewPos;
uniform vec3 u_sunDir;
uniform vec3 u_lightColor;
uniform vec3 u_skyAmbient;
uniform vec3 u_bounceColor;
uniform vec3 u_rimColor;
uniform float u_rimStrength;
uniform vec3 u_fogColor;
uniform vec3 u_fogSunColor;
uniform vec4 u_fogParams;          // (density, heightFalloff, baseY, maxOpacity)
uniform float u_time;
uniform int u_hdrMode;
uniform float u_fade;              // 0..1 smooth mist-wash + dithered dissolve across scene handoff

float interleavedGradientNoise(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

void main() {
    float fade = clamp(u_fade, 0.0, 1.0);
    if (fade < 0.999) {
        if (fade <= 0.001 || interleavedGradientNoise(gl_FragCoord.xy) > fade) {
            discard;
        }
    }

    vec3 albedo = colDiffuse.rgb;
    if (u_hasAlbedoMap != 0) {
        albedo *= texture(texture0, fragTexCoord).rgb;
    }
    albedo = pow(max(albedo, vec3(0.0)), vec3(1.4));

    vec3 N = normalize(fragNormal);
    vec3 toFrag = fragPosition - u_viewPos;
    float dist = length(toFrag);
    vec3 rd = toFrag / max(dist, 1e-4);
    vec3 V = -rd;
    vec3 L = normalize(u_sunDir);

    float NdotL = max(dot(N, L), 0.0);
    float NdotV = max(dot(N, V), 0.0);
    float HdotN = max(dot(N, normalize(L + V)), 0.0);

    // Rich dark anime-film silhouette on shadow side + crisp sunlit bevel edges
    float upH = clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 shadowCol = albedo * mix(u_bounceColor * 0.48, u_skyAmbient * 0.78, upH) * 0.65;
    vec3 directCol = albedo * u_lightColor * (NdotL * 0.82);
    float specPow = mix(14.0, 64.0, 1.0 - clamp(u_roughness, 0.1, 0.95));
    vec3 specCol = u_lightColor * pow(HdotN, specPow) * (0.14 + 0.55 * u_metallic) * NdotL;

    // Iconic backlit anime-film rim edge carving colossal swords/gears/peaks from the sky
    float backLit = pow(clamp(dot(rd, L) * 0.5 + 0.5, 0.0, 1.0), 2.4);
    float rim = pow(1.0 - NdotV, 3.2) * (0.20 + 0.90 * backLit) * u_rimStrength;
    vec3 color = shadowCol + directCol + specCol + u_rimColor * rim * 0.55;

    // Glowing HDR monument cores (sword hilts, armillary cores, pagoda lanterns)
    float emLen = length(u_emissiveFactor);
    if (emLen > 0.01) {
        float pulse = 0.90 + 0.10 * sin(u_time * 2.2 + fragPosition.x * 0.04 + fragPosition.z * 0.04);
        vec3 core = u_emissiveFactor * u_monumentGlow * 1.95 * pulse;
        color += core;
    }

    // Layered aerial perspective: keep upper silhouettes bold & moody while melting bases into horizon haze!
    float baseY = u_fogParams.z;
    float hFalloff = u_fogParams.y * 0.72;
    float density = u_fogParams.x * 0.52;
    float distFog = 1.0 - exp(-max(dist - 48.0, 0.0) * density);
    float lowMist = exp(-max(fragPosition.y - (baseY - 10.0), 0.0) * hFalloff);
    float fogAmt = clamp(max(distFog * 0.56, lowMist * 0.92), 0.0, 0.86);

    float sunScatter = pow(max(dot(rd, L), 0.0), 4.5);
    vec3 fogCol = mix(u_fogColor, u_fogSunColor, clamp(sunScatter * 0.85, 0.0, 1.0));
    float corePunch = clamp(emLen * 0.65, 0.0, 0.58) * fade;
    color = mix(color, fogCol, fogAmt * (1.0 - corePunch));
    if (fade < 0.999) {
        // Wash fading silhouettes into the horizon mist so dithered pixels blend softly into the sky dome
        float wash = (1.0 - fade) * (1.0 - fade);
        color = mix(color, fogCol, wash * 0.85);
    }

    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.48);
    }
    finalColor = vec4(color, 1.0);
}
