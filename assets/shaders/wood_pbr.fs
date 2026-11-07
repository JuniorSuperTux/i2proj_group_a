#version 330
// Wood PBR & Spotlight Shadow Shader (CLAUDE.md Section 9.1), extended with
// the spot cone, wood normal map, inlay overlay (grid lines / glyphs) and the
// cool aquatic bounce light from the river.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform sampler2D u_albedoMap;   // Wood grain texture
uniform sampler2D u_overlayMap;  // Inlay: board lines / piece glyph (rgb + coverage)
uniform sampler2D u_normalMap;   // Wood normal map
uniform sampler2D u_shadowMap;   // Spotlight depth texture

uniform vec3 u_spotlightPos;     // above grid centre, y = 14
uniform vec3 u_spotlightDir;
uniform float u_cosInner;        // cos(25 deg)
uniform float u_cosOuter;        // cos(42 deg)
uniform vec3 u_lightColor;       // warm sunlight
uniform vec3 u_bounceColor;      // cool aquatic reflection
uniform vec3 u_viewPos;
uniform vec3 u_tintColor;        // red lacquer / dark walnut tint
uniform vec2 u_uvScale;
uniform vec2 u_uvOffset;
uniform float u_overlayEmissive;
uniform vec3 u_emissive;
uniform float u_alpha;

float CalculateShadow(vec4 fragPosLS, vec3 N, vec3 L) {
    vec3 projCoords = fragPosLS.xyz / fragPosLS.w;
    projCoords = projCoords * 0.5 + 0.5;
    if (projCoords.z > 1.0) return 0.0;
    if (projCoords.x < 0.0 || projCoords.x > 1.0 || projCoords.y < 0.0 || projCoords.y > 1.0) return 0.0;

    float currentDepth = projCoords.z;
    float bias = max(0.0012 * (1.0 - dot(N, L)), 0.0004);

    float shadow = 0.0;
    vec2 texelSize = 1.0 / vec2(textureSize(u_shadowMap, 0));
    for (int x = -1; x <= 1; ++x) {
        for (int y = -1; y <= 1; ++y) {
            float pcfDepth = texture(u_shadowMap, projCoords.xy + vec2(x, y) * texelSize).r;
            shadow += currentDepth - bias > pcfDepth ? 1.0 : 0.0;
        }
    }
    return shadow / 9.0;
}

void main() {
    vec2 uv = fragTexCoord * u_uvScale + u_uvOffset;
    vec3 albedo = texture(u_albedoMap, uv).rgb * u_tintColor;

    vec3 Ng = normalize(fragNormal);

    // Inlay overlay only on up-facing surfaces (plateau tops, piece caps).
    vec4 ov = texture(u_overlayMap, fragTexCoord);
    float topMask = smoothstep(0.82, 0.95, Ng.y);
    float oa = ov.a * topMask;
    albedo = mix(albedo, ov.rgb, oa);

    // Wood grain normal perturbation (cheap world-space TBN).
    vec3 nm = texture(u_normalMap, uv).xyz * 2.0 - 1.0;
    vec3 T = abs(Ng.y) < 0.95 ? normalize(cross(vec3(0.0, 1.0, 0.0), Ng)) : normalize(cross(Ng, vec3(0.0, 0.0, 1.0)));
    vec3 B = cross(Ng, T);
    vec3 N = normalize(T * nm.x * 0.55 + B * nm.y * 0.55 + Ng * max(nm.z, 0.2));
    N = normalize(mix(N, Ng, oa * 0.7));

    vec3 L = normalize(u_spotlightPos - fragPosition);
    vec3 V = normalize(u_viewPos - fragPosition);

    float theta = dot(-L, normalize(u_spotlightDir));
    float spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
    spot = spot * spot * (3.0 - 2.0 * spot);

    float diff = max(dot(N, L), 0.0);
    vec3 diffuse = diff * albedo * u_lightColor * 1.35;

    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 32.0);
    float coat = pow(max(dot(Ng, H), 0.0), 140.0);       // lacquer clear-coat
    vec3 specular = u_lightColor * (0.18 * spec * (1.0 - oa) + 0.22 * coat);

    // Ambient void + aquatic bounce that favours side faces near the water.
    float side = 1.0 - clamp(Ng.y, 0.0, 1.0);
    vec3 ambient = albedo * vec3(0.08, 0.06, 0.12)
                 + albedo * u_bounceColor * (0.9 + 1.6 * side)
                 + u_bounceColor * pow(1.0 - max(dot(Ng, V), 0.0), 3.0) * 0.9;

    float shadow = CalculateShadow(fragPosLightSpace, Ng, L);
    vec3 lighting = ambient + (1.0 - shadow) * spot * (diffuse + specular);
    lighting += ov.rgb * oa * u_overlayEmissive + u_emissive;

    finalColor = vec4(lighting, u_alpha);
}
