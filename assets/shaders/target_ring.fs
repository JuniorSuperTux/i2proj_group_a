#version 330
// Flying General Target Ring Shader (CLAUDE.md Section 9.6)
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec3 u_ringColor;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    float dr = max(fwidth(r), 1e-4);

    float w1 = max(0.02, dr * 1.15);
    float w2 = max(0.01, dr * 1.15);
    float ring1 = (smoothstep(0.44 - w1, 0.44, r) - smoothstep(0.46, 0.46 + w1, r)) * clamp(0.02 / w1, 0.4, 1.0);
    float ring2 = (smoothstep(0.37 - w2, 0.37, r) - smoothstep(0.38, 0.38 + w2, r)) * clamp(0.01 / w2, 0.4, 1.0);

    float angle = atan(uv.y, uv.x);
    float rotatingDashes = sin(angle * 10.0 + u_time * 5.0);

    float pulse = 0.75 + 0.25 * sin(u_time * 6.0);
    float alpha = (ring1 * max(rotatingDashes, 0.3) + ring2 * 0.6) * pulse;
    alpha += exp(-abs(r - 0.45) * 30.0) * 0.25 * pulse;
    if (alpha < 0.02) discard;

    finalColor = vec4(u_ringColor * 3.0, alpha);
}
