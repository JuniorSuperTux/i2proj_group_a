#version 330
// Tileable water normal map baker (periodic sine octaves on the unit square).
in vec2 fragTexCoord;
out vec4 finalColor;
const float TAU = 6.28318530718;

float h(vec2 uv) {
    float v = 0.0;
    v += sin(TAU * (uv.x * 3.0 + uv.y * 2.0)) * 0.50;
    v += sin(TAU * (uv.x * -2.0 + uv.y * 5.0) + 1.3) * 0.35;
    v += sin(TAU * (uv.x * 7.0 + uv.y * 3.0) + 2.1) * 0.20;
    v += sin(TAU * (uv.x * 5.0 - uv.y * 9.0) + 0.4) * 0.12;
    v += sin(TAU * (uv.x * 13.0 + uv.y * 11.0) + 4.0) * 0.06;
    return v;
}

void main() {
    float e = 1.0 / 512.0;
    float c = h(fragTexCoord);
    float dx = h(fragTexCoord + vec2(e, 0.0)) - c;
    float dy = h(fragTexCoord + vec2(0.0, e)) - c;
    vec3 n = normalize(vec3(-dx * 22.0, -dy * 22.0, 1.0));
    finalColor = vec4(n * 0.5 + 0.5, 1.0);
}
