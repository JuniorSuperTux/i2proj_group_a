#version 330 core
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_teamColor;  // Red (1.0, 0.16, 0.29) or Blue/Cyan (0.0, 0.9, 1.0)
uniform float u_time;
uniform sampler2D u_emblemTexture; // Embedded Xianqi Kanji Glyph Texture

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    
    // Translucent Gel Subsurface Scattering (SSS) Approximation
    float fresnel = pow(1.0 - max(dot(N, V), 0.0), 2.5);
    vec3 innerGlow = u_teamColor * (0.4 + 0.3 * sin(u_time * 2.0));
    vec3 rimColor = u_teamColor * fresnel * 2.0;
    
    // Sample Embedded Kanji Emblem Glyph
    vec4 emblem = texture(u_emblemTexture, fragTexCoord);
    vec3 emblemGlow = emblem.rgb * u_teamColor * 3.0 * emblem.a;
    
    // Combine translucent gel body + inner SSS + emblem + rim glow
    vec3 baseGel = mix(vec3(0.02, 0.02, 0.04), u_teamColor * 0.3, fresnel);
    vec3 finalRGB = baseGel + innerGlow * 0.5 + rimColor + emblemGlow;
    
    finalColor = vec4(finalRGB, 0.85); // 85% alpha for jelly translucency
}
