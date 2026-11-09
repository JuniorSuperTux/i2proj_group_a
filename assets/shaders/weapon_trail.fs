#version 330
// Weapon Trajectory Ribbon Shader (CLAUDE.md Section 9.3).
// Reserved for the 3D arena combat phase (Domain 5: weapon swing trails).
in vec2 fragTexCoord;
in vec4 fragColor;              // vertex alpha: lets residue ribbons taper their ends (22)
out vec4 finalColor;

uniform vec3 u_trailColor;
uniform float u_intensity;

void main() {
    float headToTailFade = 1.0 - fragTexCoord.x;
    float edgeFade = sin(fragTexCoord.y * 3.14159);

    float alpha = pow(headToTailFade, 1.5) * edgeFade * fragColor.a;
    vec3 coreGlow = mix(u_trailColor, vec3(1.0), pow(headToTailFade, 4.0));

    if (alpha < 0.01) discard;
    finalColor = vec4(coreGlow * u_intensity * 2.0, alpha);
}
