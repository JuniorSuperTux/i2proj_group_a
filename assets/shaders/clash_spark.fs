#version 330 core
// Weapon Clash Flash & Spark Shader (Combat Physics Spec §6.2).
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_flashAge;  // 0.0 (impact) .. 0.15 (end)
uniform vec3 u_sparkColor; // bright gold/white (1.5, 1.3, 0.8)

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);

    float ageProgress = u_flashAge / 0.15;
    float expandRadius = ageProgress * 0.5;

    // Expanding shockwave ring
    float ring = smoothstep(expandRadius - 0.05, expandRadius, r) -
                 smoothstep(expandRadius, expandRadius + 0.05, r);

    // Bright central starburst core
    float core = smoothstep(0.12 * (1.0 - ageProgress), 0.0, r);

    // Radial spark rays
    float angle = atan(uv.y, uv.x);
    float rays = pow(abs(sin(angle * 12.0)), 8.0) * smoothstep(0.5, 0.1, r);

    float totalIntensity = (core * 4.0 + ring * 2.0 + rays * (1.0 - ageProgress)) * (1.0 - ageProgress);
    if (totalIntensity < 0.01) discard;

    finalColor = vec4(u_sparkColor * totalIntensity, clamp(totalIntensity, 0.0, 1.0));
}
