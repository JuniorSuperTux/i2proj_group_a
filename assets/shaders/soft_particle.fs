#version 330 core
// Soft round billboard particle (smoke puffs, embers, ghost glints). Colour/alpha from
// the vertex colour; radial falloff from the quad UV.
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

void main() {
    float r = length(fragTexCoord - vec2(0.5)) * 2.0;
    float a = smoothstep(1.0, 0.0, r);
    a *= a;
    if (a * fragColor.a < 0.01) discard;
    finalColor = vec4(fragColor.rgb, fragColor.a * a);
}
