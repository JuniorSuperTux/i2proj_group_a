#version 330
// Dark Cosmic Void Shader (CLAUDE.md Section 9.5)
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;
uniform vec3 u_glow;    // per-battlefield glow tint (12.1)
uniform vec3 u_base;

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    vec3 color = u_base;

    float dist = length(uv);
    float pulse = 0.04 * sin(u_time * 1.2 + dist * 6.0);
    color += u_glow * (1.0 / (dist + 0.4)) + pulse * u_glow * 4.0;

    vec2 v_uv = fragTexCoord * (1.0 - fragTexCoord.yx);
    float vig = pow(max(v_uv.x * v_uv.y * 16.0, 0.0), 0.22);

    finalColor = vec4(color * vig, 1.0);
}
