#version 330
// Dynamic River Water Shader (CLAUDE.md Section 9.4), plus spotlight glints,
// soft received shadows and a radial fade into the obsidian void.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform sampler2D u_waterNormal;
uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_lightColor;
uniform vec2 u_fadeCenter;
uniform vec2 u_fadeRange;      // (start, end) radius of the fade to void

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float s = 0.0;
    for (int x = -2; x <= 2; ++x)
        for (int y = -2; y <= 2; ++y)
            s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
    return s / 25.0;
}

void main() {
    // Dual scroll normal map for flowing current (flow along +X).
    vec2 uv1 = fragTexCoord * 4.0 + vec2(u_time * 0.08, u_time * 0.02);
    vec2 uv2 = fragTexCoord * 4.0 - vec2(u_time * 0.04, u_time * 0.06);

    vec3 normal1 = texture(u_waterNormal, uv1).rgb * 2.0 - 1.0;
    vec3 normal2 = texture(u_waterNormal, uv2).rgb * 2.0 - 1.0;
    vec3 Nt = normalize(normal1 + normal2);
    // Tangent (z-up) -> world (y-up), combined with the displaced geometric normal.
    vec3 N = normalize(vec3(Nt.x * 0.6, Nt.z, Nt.y * 0.6) + (normalize(fragNormal) - vec3(0.0, 1.0, 0.0)));

    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(vec3(0.3, 1.0, 0.4));

    // Fresnel reflection term
    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 4.0);

    // Water colour depth gradient
    vec3 deepWater = vec3(0.02, 0.08, 0.15);
    vec3 shallowWater = vec3(0.05, 0.25, 0.35);
    vec3 waterColor = mix(deepWater, shallowWater, fresnel);

    // Specular wave highlights
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 128.0);
    vec3 specular = vec3(0.8, 0.95, 1.0) * spec;

    // Spotlight glints + caustic shimmer under the warm sun.
    vec3 Ls = normalize(u_spotlightPos - fragPosition);
    vec3 Hs = normalize(Ls + V);
    float glint = pow(max(dot(N, Hs), 0.0), 300.0) * 0.6;
    float caustic = pow(abs(sin(uv1.x * 9.0 + Nt.x * 3.0) * sin(uv2.y * 9.0 + Nt.y * 3.0)), 6.0);
    float shadow = shadowAt(fragPosLightSpace);
    vec3 sun = u_lightColor * (glint * 1.4 + caustic * 0.05) * (1.0 - shadow);

    vec3 rgb = (waterColor + specular * 0.35 + sun) * (1.0 - 0.55 * shadow);

    float d = length(fragPosition.xz - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(rgb, 0.88 * fade);
}
