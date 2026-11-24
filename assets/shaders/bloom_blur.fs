#version 330
// Separable 9-tap HDR Gaussian Blur (supports wide horizontal anamorphic stretch).
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;
uniform vec2 u_texelStep;   // (dx, 0) for horizontal or (0, dy) for vertical

void main() {
    const float W[5] = float[5](0.22702703, 0.19459459, 0.12162162, 0.05405405, 0.01621622);
    vec3 sum = texture(texture0, fragTexCoord).rgb * W[0];
    for (int i = 1; i < 5; ++i) {
        vec2 off = u_texelStep * float(i);
        sum += texture(texture0, clamp(fragTexCoord + off, vec2(0.001), vec2(0.999))).rgb * W[i];
        sum += texture(texture0, clamp(fragTexCoord - off, vec2(0.001), vec2(0.999))).rgb * W[i];
    }
    finalColor = vec4(sum, 1.0);
}
