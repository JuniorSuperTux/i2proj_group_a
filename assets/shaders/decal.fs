#version 330
// Emissive textured decal (river calligraphy floating over the water).
in vec2 fragTexCoord;
out vec4 finalColor;
uniform sampler2D texture0;
uniform vec3 u_color;
uniform float u_time;
uniform float u_intensity;
void main() {
    vec4 t = texture(texture0, fragTexCoord);
    float shimmer = 0.80 + 0.20 * sin(u_time * 1.7 + fragTexCoord.x * 12.0);
    if (t.a < 0.01) discard;
    finalColor = vec4(u_color * u_intensity * shimmer, t.a);
}
