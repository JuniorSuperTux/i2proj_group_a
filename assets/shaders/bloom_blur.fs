#version 330
// Separable 5-tap Hardware-Bilinear Gaussian Blur (equivalent to 9-tap kernel with 45% fewer fetches).
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;
uniform vec2 u_texelStep;   // (dx, 0) for horizontal or (0, dy) for vertical

void main() {
    vec2 o1 = u_texelStep * 1.38461538;
    vec2 o2 = u_texelStep * 3.23076923;
    vec3 sum = texture(texture0, fragTexCoord).rgb * 0.22702703;
    sum += texture(texture0, clamp(fragTexCoord + o1, vec2(0.001), vec2(0.999))).rgb * 0.31621622;
    sum += texture(texture0, clamp(fragTexCoord - o1, vec2(0.001), vec2(0.999))).rgb * 0.31621622;
    sum += texture(texture0, clamp(fragTexCoord + o2, vec2(0.001), vec2(0.999))).rgb * 0.07027027;
    sum += texture(texture0, clamp(fragTexCoord - o2, vec2(0.001), vec2(0.999))).rgb * 0.07027027;
    finalColor = vec4(sum, 1.0);
}
