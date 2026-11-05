#version 330 core
in vec2 fragTexCoord;
in vec3 fragPosition;
out vec4 finalColor;

uniform float u_damageRatio; // 0.0 = Intact, 1.0 = Destroyed
uniform sampler2D u_crackNoise;

void main() {
    float noise = texture(u_crackNoise, fragTexCoord * 4.0).r;
    
    // Calculate fissure threshold based on damage ratio
    float crackThreshold = 1.0 - u_damageRatio;
    
    if (noise > crackThreshold) {
        // Glowing magma/energy fissure interior
        float intensity = (noise - crackThreshold) / (1.0 - crackThreshold);
        vec3 glowColor = mix(vec3(1.0, 0.2, 0.0), vec3(1.0, 0.8, 0.0), intensity);
        finalColor = vec4(glowColor * 3.0, 1.0);
    } else {
        discard; // Base gel shader renders underneath
    }
}
