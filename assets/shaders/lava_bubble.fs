#version 330
// 3D Swelling Molten Lava Bubble Dome Shader.
// Renders thick viscous lava blisters inflating out of the pit surface: dark stretched
// basalt skin near the base thinning into blinding hot crimson-orange-gold at the apex
// right before bursting.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform float u_time;
uniform float u_phase;      // 0..1 inflation progress (glows hottest right before popping at 1.0)
uniform float u_seed;
uniform vec3 u_viewPos;
uniform int u_hdrMode;

float hash21(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.5);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
        mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x),
        u.y
    );
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(vec3(0.35, 0.88, -0.32));

    float apex = clamp(fragTexCoord.y, 0.0, 1.0);
    float phase = clamp(u_phase, 0.0, 1.0);
    float n1 = vnoise(vec2(fragTexCoord.x * 8.0 + u_seed, apex * 5.0 - u_time * 1.4));
    float n2 = vnoise(vec2(fragTexCoord.x * 16.0 - u_seed * 2.1, apex * 9.0 + u_time * 2.0));
    float crustWeb = n1 * 0.65 + n2 * 0.35;

    // Stretched dark basalt crust breaks apart as the bubble inflates toward popping
    float stretchThin = smoothstep(0.10, 0.88, apex * 0.82 + phase * 0.55 - crustWeb * 0.36);
    float cracks = 1.0 - smoothstep(0.0, 0.16, abs(crustWeb - 0.50));
    float heat = clamp(stretchThin * 0.95 + cracks * (0.45 + 0.45 * phase) + phase * phase * 0.35, 0.0, 1.0);

    // Glossy viscous liquid magma specular + hot Fresnel rim
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.4);
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 44.0);

    vec3 darkSkin = vec3(0.06, 0.025, 0.020) * (0.45 + 0.65 * max(dot(N, L), 0.0));
    vec3 cDeepRed  = vec3(0.95, 0.07, 0.010);
    vec3 cHotRed   = vec3(1.85, 0.26, 0.025);
    vec3 cFieryOrg = vec3(2.65, 0.88, 0.11);
    vec3 cGoldApex = vec3(3.35, 2.05, 0.62);

    vec3 magma = mix(cDeepRed, cHotRed, smoothstep(0.10, 0.45, heat));
    magma = mix(magma, cFieryOrg, smoothstep(0.45, 0.78, heat));
    magma = mix(magma, cGoldApex, smoothstep(0.78, 1.00, heat));

    vec3 col = mix(darkSkin, magma, smoothstep(0.12, 0.55, heat));
    col += vec3(1.55, 0.45, 0.08) * fresnel * (0.55 + 0.65 * phase);
    col += vec3(1.40, 0.85, 0.38) * spec * 0.65;

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + col * 0.32);
    }
    finalColor = vec4(col, 1.0);
}
