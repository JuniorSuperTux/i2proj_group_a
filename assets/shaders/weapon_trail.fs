#version 330
// Weapon Trajectory Ribbon Shader (CLAUDE.md Section 9.3).
// Reserved for the 3D arena combat phase (Domain 5: weapon swing trails).
in vec2 fragTexCoord;
in vec4 fragColor;              // vertex alpha: lets residue ribbons taper their ends (22)
out vec4 finalColor;

uniform vec3 u_trailColor;
uniform vec3 u_tailColor;       // optional secondary chromatic tail hue
uniform float u_intensity;

void main() {
    float headToTailFade = 1.0 - fragTexCoord.x;
    float edgeFade = sin(fragTexCoord.y * 3.14159);
    float centerBand = pow(edgeFade, 4.2);

    float alpha = pow(headToTailFade, 1.25) * pow(edgeFade, 0.85) * fragColor.a;
    vec3 sec = (dot(u_tailColor, u_tailColor) > 0.01)
             ? u_tailColor
             : (u_trailColor * 0.65 + vec3(0.18, 0.06, 0.34) * (1.0 - u_trailColor));
    vec3 chroma = mix(sec * 1.10, u_trailColor * 1.25, pow(headToTailFade, 0.70));
    vec3 hotCore = mix(u_trailColor, vec3(1.0), 0.35);
    vec3 coreGlow = mix(chroma, hotCore, pow(headToTailFade, 2.6) * centerBand * 0.72);

    if (alpha < 0.01) discard;
    finalColor = vec4(coreGlow * u_intensity * 1.25, alpha);
}
