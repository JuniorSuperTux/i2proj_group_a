#version 330
// Metallic Anisotropic Shader — weapons and armor plates (CLAUDE.md Section 5,
// Domain 4). Shares the board spotlight cone, PCF shadows and bounce light with
// wood_pbr.fs so steel, brass and lacquer sit in the same scene light.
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
uniform float u_dissolve;         // 0 = solid, 1 = gone (weapon vanish / appear, 19.2)
uniform vec3 u_dissolveColor;     // glowing edge colour (team)

float dhash(vec3 p) { return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
float dnoise(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(dhash(i), dhash(i + vec3(1, 0, 0)), f.x), mix(dhash(i + vec3(0, 1, 0)), dhash(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(dhash(i + vec3(0, 0, 1)), dhash(i + vec3(1, 0, 1)), f.x), mix(dhash(i + vec3(0, 1, 1)), dhash(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
}
uniform vec3 u_flashPos;
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

float shadowAt(vec4 ls, vec3 N, vec3 L) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    float bias = max(0.0015 * (1.0 - dot(N, L)), 0.0005);
    float s = 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    for (int x = -1; x <= 1; ++x)
        for (int y = -1; y <= 1; ++y)
            s += p.z - bias > texture(u_shadowMap, p.xy + vec2(x, y) * texel).r ? 1.0 : 0.0;
    return s / 9.0;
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

    vec3 specColor = mix(vec3(0.04), albedo, u_metallic);
    vec3 diffuse = albedo * (1.0 - u_metallic * 0.8) * diff * u_lightColor * 1.35;
    vec3 specular = u_lightColor * specColor * (aniso * 1.4 + coat * 1.2);
    float side = 1.0 - clamp(N.y, 0.0, 1.0);
    vec3 ambient = albedo * vec3(0.08, 0.06, 0.12)
                 + albedo * u_bounceColor * (0.9 + 1.6 * side)
                 + mix(albedo, vec3(1.0), 0.3) * u_bounceColor * pow(1.0 - max(dot(N, V), 0.0), 3.0) * (0.6 + u_metallic);

    // Soft spot fill so side-on plates read under the overhead spotlight.
    vec3 fill = albedo * u_lightColor * spot * (0.28 + 0.22 * max(dot(N, V), 0.0)) * (1.0 - 0.5 * u_metallic)
              + specColor * u_lightColor * spot * 0.35 * pow(1.0 - max(dot(N, V), 0.0), 2.0);
    vec3 color = ambient * 0.6 + fill + lit * (diffuse + specular);
    if (u_emissive > 0.0) {
        float flicker = 0.85 + 0.15 * sin(u_time * 17.0 + fragPosition.y * 9.0);
        color += u_emissiveColor * u_emissive * flicker;
    }
    if (u_flashIntensity > 0.0) {
        vec3 d = u_flashPos - fragPosition;
        float dist = length(d);
        float att = clamp(1.0 - dist / 4.0, 0.0, 1.0);
        color += u_flashColor * u_flashIntensity * 0.08 * att * att * max(dot(N, d / max(dist, 1e-4)), 0.0);
    }
    color = mix(color, vec3(1.5), u_hitFlash * 0.6);
    if (u_dissolve > 0.0) {
        // Digital dissolve: blocky cells blink out from the tip, edges burn in the team colour.
        float n = 0.65 * dnoise(fragPosition * 14.0) + 0.35 * dhash(floor(fragPosition * 40.0));
        if (n < u_dissolve) discard;
        float edge = 1.0 - smoothstep(u_dissolve, u_dissolve + 0.12, n);
        color += u_dissolveColor * edge * 6.0;
    }
    finalColor = vec4(color, 1.0);
}
