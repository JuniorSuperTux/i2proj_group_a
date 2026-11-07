#version 330
// Flying General Target Ring Shader (CLAUDE.md Section 9.6)
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec3 u_ringColor;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);

    float ring1 = smoothstep(0.42, 0.44, r) - smoothstep(0.46, 0.48, r);
    float ring2 = smoothstep(0.36, 0.37, r) - smoothstep(0.38, 0.39, r);

    float angle = atan(uv.y, uv.x);
    float rotatingDashes = sin(angle * 10.0 + u_time * 5.0);

    float pulse = 0.75 + 0.25 * sin(u_time * 6.0);
    float alpha = (ring1 * max(rotatingDashes, 0.3) + ring2 * 0.6) * pulse;
    alpha += exp(-abs(r - 0.45) * 30.0) * 0.25 * pulse;
    if (alpha < 0.02) discard;

    finalColor = vec4(u_ringColor * 3.0, alpha);
}
