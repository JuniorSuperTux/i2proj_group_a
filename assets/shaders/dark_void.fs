#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    
    // Deep obsidian space base
    vec3 color = vec3(0.015, 0.015, 0.025);
    
    // Ambient floating particle glow
    float dist = length(uv);
    float pulse = 0.05 * sin(u_time * 1.5 + dist * 8.0);
    color += vec3(0.02, 0.05, 0.1) * (1.0 / (dist + 0.5)) + pulse;
    
    // Dark vignette
    vec2 v_uv = fragTexCoord * (1.0 - fragTexCoord.yx);
    float vig = v_uv.x * v_uv.y * 15.0;
    vig = clamp(pow(vig, 0.25), 0.0, 1.0);
    
    finalColor = vec4(color * vig, 1.0);
}
