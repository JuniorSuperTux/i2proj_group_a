#version 330
// Personified Character Gel Subsurface Shader (CLAUDE.md Section 9.2).
// Reserved for the 3D arena combat phase (Domain 1: combat personifications).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;     // Crimson Red (1.0, 0.16, 0.29) or Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform sampler2D u_emblemTex; // Embedded Kanji Glyph Texture

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);

    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 3.0);

    vec3 innerGlow = u_teamColor * (0.45 + 0.25 * sin(u_time * 3.0));
    vec3 rimGlow = u_teamColor * fresnel * 2.5;

    vec4 emblem = texture(u_emblemTex, fragTexCoord);
    vec3 emblemGlow = emblem.rgb * u_teamColor * 4.0 * emblem.a;

    vec3 baseGel = mix(vec3(0.02, 0.02, 0.05), u_teamColor * 0.35, fresnel);
    vec3 finalRGB = baseGel + innerGlow * 0.6 + rimGlow + emblemGlow;

    finalColor = vec4(finalRGB, 0.85);
}
