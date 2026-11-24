#version 330
// Shadow-map depth pass with optional ordered-dither alpha fade (smooth PCF shadow emergence).
out vec4 finalColor;

uniform float u_shadowAlpha;

const float BAYER4[16] = float[16](
     0.0/16.0,  8.0/16.0,  2.0/16.0, 10.0/16.0,
    12.0/16.0,  4.0/16.0, 14.0/16.0,  6.0/16.0,
     3.0/16.0, 11.0/16.0,  1.0/16.0,  9.0/16.0,
    15.0/16.0,  7.0/16.0, 13.0/16.0,  5.0/16.0
);

void main() {
    if (u_shadowAlpha < 0.995) {
        if (u_shadowAlpha <= 0.005) discard;
        ivec2 p = ivec2(gl_FragCoord.xy) & 3;
        if (u_shadowAlpha <= BAYER4[p.y * 4 + p.x]) discard;
    }
    finalColor = vec4(1.0);
}
