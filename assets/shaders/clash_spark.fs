#version 330
// Photorealistic High-Carbon Steel Clash Optical Flash + Anamorphic Glint + Fine Spark Needles
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_flashAge;  // 0.0 (impact) .. 0.26 (end)
uniform vec3 u_sparkColor; // incandescent steel-white/gold core tint

float _shHash(float n) { return fract(sin(n * 127.1) * 43758.5453); }

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    float p = clamp(u_flashAge / 0.24, 0.0, 1.0);
    float ease = 1.0 - pow(1.0 - p, 2.8);
    float fade = pow(1.0 - p, 1.55);

    // 1. Tight, intense white-hot steel-on-steel contact spark core
    float coreR = mix(0.026, 0.008, ease);
    float core = exp(-(r * r) / max(0.00012, coreR * coreR)) * (1.0 - p * 0.55);
    float halo = exp(-(r * r) / 0.0085) * 0.42 * (1.0 - p);

    // 2. Crisp cinema anamorphic horizontal steel-glint flare + delicate 4-point optical star
    float anamH = exp(-abs(uv.y) * 95.0) * exp(-abs(uv.x) * 4.8) * (1.0 - p * 0.55);
    float anamV = exp(-abs(uv.x) * 115.0) * exp(-abs(uv.y) * 9.5) * 0.55 * (1.0 - p * 0.65);

    // 3. Razor-thin hair-like spark needles right around the steel kiss (never chunky cartoon triangles!)
    float ang = atan(uv.y, uv.x);
    float jitter = _shHash(floor((ang + 3.14159265) * 7.5));
    float needleLen = 0.10 + 0.22 * jitter;
    float needleMask = smoothstep(needleLen, 0.015, r) * smoothstep(0.008, 0.030, r);
    float needles = pow(abs(sin(ang * 17.0 + jitter * 5.0)), 46.0) * needleMask * (1.0 - p * 0.5);

    // 4. Whisper-thin optical chromatic shock ring (airy Frutiger Aero crystal shimmer)
    float rWave = 0.04 + ease * 0.34;
    float wR = exp(-pow((r - (rWave + 0.005)) / 0.006, 2.0));
    float wG = exp(-pow((r - rWave) / 0.0055, 2.0));
    float wB = exp(-pow((r - (rWave - 0.006)) / 0.006, 2.0));
    vec3 ripple = vec3(wR * 1.15, wG * 1.05, wB * 1.30) * 0.52 * (1.0 - p);

    vec3 whiteHot = vec3(1.65, 1.56, 1.40);
    vec3 goldAmber = vec3(1.42, 0.88, 0.32);
    vec3 aeroGlint = vec3(0.55, 0.94, 1.18);

    vec3 col = whiteHot * (core * 2.4 + anamH * 1.75 + anamV * 1.1)
             + mix(u_sparkColor, goldAmber, 0.55) * (halo + needles * 1.8)
             + ripple * mix(goldAmber, aeroGlint, 0.45);
    col *= fade;

    float alpha = clamp(max(max(col.r, col.g), col.b), 0.0, 1.0);
    if (alpha < 0.01) discard;
    finalColor = vec4(col, alpha);
}
