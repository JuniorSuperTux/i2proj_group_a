#version 330 core
// Dark Cosmic Void backdrop (CLAUDE.md §9.5).
// Screen-space variant: the vignette UV comes from gl_FragCoord instead of
// fragTexCoord, so it works on a plain full-screen rectangle.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    vec3 color = vec3(0.01, 0.01, 0.018);

    float dist = length(uv);
    float pulse = 0.04 * sin(u_time * 1.2 + dist * 6.0);
    color += vec3(0.015, 0.04, 0.08) * (1.0 / (dist + 0.4)) + pulse;

    vec2 suv = gl_FragCoord.xy / u_resolution.xy;
    vec2 v_uv = suv * (1.0 - suv.yx);
    float vig = pow(v_uv.x * v_uv.y * 16.0, 0.22);

    finalColor = vec4(max(color, 0.0) * vig, 1.0);
}
