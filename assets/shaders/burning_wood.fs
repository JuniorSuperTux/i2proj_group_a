#version 330
// 3D Burning Charred Wood Piece Shader (for Lava combat -> board transition).
// Renders realistic matte dark charred wood / burnt firewood with 3D directional lighting,
// rough alligator-char bark ridges, and glowing red-hot embers smoldering inside deep cracks
// and along snapped jagged splinter edges.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragColor;

out vec4 finalColor;

uniform vec3 u_viewPos;
uniform float u_time;
uniform float u_heat;   // per-piece burn intensity variation (0.70..1.38)
uniform float u_seed;   // per-piece procedural variation seed

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float fbm4(vec2 p) {
    float v = 0.0;
    float a = 0.52;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 4; ++i) {
        v += a * vnoise(p);
        p = rot * p * 2.05 + vec2(5.1, 3.7);
        a *= 0.48;
    }
    return v;
}

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);

    // High-detail charred wood fiber grain + alligator-char bark cracks (stays crisp even inches from lens!)
    vec2 gUV = vec2(fragTexCoord.x * 20.0 + u_seed * 3.1, fragTexCoord.y * 7.5 + u_seed * 1.7);
    float grain = fbm4(gUV);
    float crossSplit = fbm4(vec2(fragTexCoord.x * 8.5 + u_seed, fragTexCoord.y * 24.0 - u_seed * 2.1));
    float fineChar = fbm4(gUV * 2.6 + vec2(grain * 1.2, 2.3));

    // Tight glowing fissures between matte dark charred wood blocks (authentic burnt firewood!)
    float longCrack = 1.0 - smoothstep(0.0, 0.095, abs(grain - 0.50));
    float xCrack    = 1.0 - smoothstep(0.0, 0.080, abs(crossSplit - 0.50));
    float fissure   = clamp(longCrack * 0.85 + xCrack * 0.62, 0.0, 1.0);
    float pocket = smoothstep(0.42, 0.78, fineChar * 0.65 + fragColor.b * 0.35);

    // 3D directional lighting on matte dark charcoal-black wood so tumbling 3D faces read clearly
    vec3 Lfire = normalize(vec3(0.45, -0.58, 0.68));   // warm fiery glow from below/front
    vec3 Lsky  = normalize(vec3(-0.35, 0.82, 0.45));   // subtle smoky upper rim light
    float diffFire = max(dot(N, Lfire), 0.0);
    float diffSky  = max(dot(N, Lsky), 0.0);
    float rim = pow(1.0 - NdotV, 2.8);

    // Deep dark matte charcoal wood surface (~65-70% of each piece) with subtle ash-grey grain highlights
    vec3 charcoal = mix(vec3(0.015, 0.008, 0.007), vec3(0.068, 0.036, 0.028), fineChar);
    vec3 ashRidge = vec3(0.14, 0.095, 0.082) * smoothstep(0.60, 0.88, grain) * (0.20 + 0.80 * diffSky);
    vec3 litChar = charcoal * (0.34 + 1.10 * diffFire * vec3(1.20, 0.38, 0.16) + 0.58 * diffSky * vec3(0.85, 0.72, 0.66))
                 + ashRidge * 0.45;

    // Realistic red-burning wood: charred dark surface split by glowing red fissures & hot snapped tips!
    float edgeHeat = smoothstep(0.64, 0.98, fragColor.r);
    float crackBake = smoothstep(0.55, 0.95, fragColor.g);
    float breathe = 0.84 + 0.16 * sin(u_time * 4.8 + u_seed * 19.0 + fragTexCoord.y * 5.0);

    float burn = clamp(
        (fissure * (0.46 + 0.56 * pocket) + edgeHeat * (0.42 + 0.36 * fineChar) + crackBake * 0.22 * pocket)
        * (0.64 * u_heat) * breathe,
        0.0, 1.30
    );
    float emberMask = smoothstep(0.28, 0.74, burn);

    // Deep burning-wood red palette (smoldering dark red -> vivid burning red -> hot orange-red veins)
    vec3 colDarkCrimson = vec3(0.38, 0.016, 0.003);
    vec3 colBurnRed     = vec3(0.95, 0.085, 0.010);
    vec3 colHotOrange   = vec3(1.38, 0.30, 0.024);
    vec3 colAmberCore   = vec3(1.70, 0.64, 0.10);

    vec3 emberCol = mix(colDarkCrimson, colBurnRed, smoothstep(0.24, 0.56, burn));
    emberCol = mix(emberCol, colHotOrange, smoothstep(0.56, 0.96, burn));
    emberCol = mix(emberCol, colAmberCore, smoothstep(0.98, 1.28, burn));

    // Subtle glowing red rim along jagged burning splinter edges
    vec3 rimGlow = colBurnRed * rim * (0.14 + 0.62 * edgeHeat) * u_heat;

    vec3 outCol = mix(litChar, emberCol, emberMask) + rimGlow;
    outCol = outCol / (vec3(1.0) + outCol * 0.36);
    finalColor = vec4(outCol, 1.0);
}
