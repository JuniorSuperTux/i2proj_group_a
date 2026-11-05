#version 330 core
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec3 u_ringColor; // Bright Emissive Red (1.0, 0.0, 0.1)

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    
    // Animated dual ring highlight
    float ring1 = smoothstep(0.42, 0.44, r) - smoothstep(0.46, 0.48, r);
    float ring2 = smoothstep(0.36, 0.37, r) - smoothstep(0.38, 0.39, r);
    
    // Rotating dash pattern
    float angle = atan(uv.y, uv.x);
    float pattern = sin(angle * 12.0 + u_time * 6.0);
    
    float alpha = (ring1 * max(pattern, 0.2) + ring2 * 0.5);
    if (alpha < 0.05) discard;
    
    finalColor = vec4(u_ringColor * 2.5, alpha);
}
