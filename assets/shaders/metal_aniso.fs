#version 330 core
// Metallic Anisotropic Shader — weapons & armor plates (CLAUDE.md §5, Domain 4).
// Base colour comes from the glTF material (raylib `colDiffuse`).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform vec3 u_viewPos;
uniform float u_metallic;     // 0 = dielectric (wood, silk, jade), 1 = metal
uniform float u_emissive;     // >0 for glowing parts (Queen's blazing blades)
uniform vec3 u_emissiveColor;
uniform float u_time;
uniform float u_hitFlash;
uniform vec3 u_pointPos;        // dynamic flash light (clash sparks / muzzle flash)
uniform vec3 u_pointColor;
uniform float u_pointIntensity;

vec3 pointLight(vec3 N, vec3 P) {
    if (u_pointIntensity <= 0.0) return vec3(0.0);
    vec3 d = u_pointPos - P;
    float dist = length(d);
    float att = clamp(1.0 - dist / 4.0, 0.0, 1.0);      // R = 4.0 m
    return u_pointColor * u_pointIntensity * 0.08 * att * att * max(dot(N, d / max(dist, 1e-4)), 0.0);
}

void main() {
    vec3 albedo = colDiffuse.rgb;
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(vec3(0.3, 1.0, 0.5));
    vec3 L2 = normalize(vec3(-0.6, 0.3, -0.7));           // cool rim/back light

    float diff = max(dot(N, L), 0.0);
    vec3 H = normalize(L + V);

    // Kajiya-Kay style anisotropic highlight along a brushed tangent.
    vec3 T = normalize(cross(N, vec3(0.0, 1.0, 0.001)));
    float TdotH = dot(T, H);
    float aniso = pow(sqrt(max(1.0 - TdotH * TdotH, 0.0)), 64.0);
    float iso = pow(max(dot(N, H), 0.0), 24.0);

    vec3 specColor = mix(vec3(0.04), albedo, u_metallic);
    vec3 diffuse = albedo * (1.0 - u_metallic * 0.85) * (0.25 + 0.75 * diff);
    vec3 spec = specColor * (aniso * 1.6 + iso * 0.8) * (0.3 + 0.7 * diff);
    float fres = pow(1.0 - max(dot(N, V), 0.0), 4.0);
    vec3 env = mix(vec3(0.05, 0.07, 0.10), vec3(0.35, 0.33, 0.30), N.y * 0.5 + 0.5) * specColor * (0.4 + fres);
    vec3 rim = vec3(0.10, 0.25, 0.35) * max(dot(N, L2), 0.0) * 0.4;

    vec3 color = diffuse + spec + env + rim;
    if (u_emissive > 0.0) {
        float flicker = 0.85 + 0.15 * sin(u_time * 17.0 + fragPosition.y * 9.0);
        color += u_emissiveColor * u_emissive * flicker;
    }
    color += pointLight(N, fragPosition);
    color = mix(color, vec3(1.5), u_hitFlash * 0.6);
    finalColor = vec4(color, 1.0);
}
