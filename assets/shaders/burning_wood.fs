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
uniform int u_quality;
uniform int u_hdrMode;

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
    int oct = (u_quality >= 2) ? 4 : ((u_quality == 1) ? 3 : 2);
    float v = 0.0;
    float a = 0.52;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 4; ++i) {
        if (i >= oct) break;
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

    // Tight glowing fissures between warm fire-lit charred wood blocks
    float longCrack = 1.0 - smoothstep(0.0, 0.145, abs(grain - 0.50));
    float xCrack    = 1.0 - smoothstep(0.0, 0.125, abs(crossSplit - 0.50));
    float fissure   = clamp(longCrack * 0.95 + xCrack * 0.75, 0.0, 1.0);
    float pocket = smoothstep(0.32, 0.72, fineChar * 0.65 + fragColor.b * 0.35);

    // Warm fiery directional lighting on charred wood so tumbling 3D faces glow brightly instead of reading pitch black
    vec3 Lfire = normalize(vec3(0.42, -0.48, 0.76));   // bright fiery glow from front/below
    vec3 Lsky  = normalize(vec3(-0.35, 0.78, 0.52));   // warm smoky upper bounce light
    float diffFire = max(dot(N, Lfire), 0.0);
    float diffSky  = max(dot(N, Lsky), 0.0);
    float rim = pow(1.0 - NdotV, 2.2);

    // Fire-illuminated ember-charcoal surface with glowing crimson-umber warmth & bright ash grain highlights
    vec3 charcoal = mix(vec3(0.085, 0.028, 0.016), vec3(0.24, 0.082, 0.042), fineChar);
    vec3 ashRidge = vec3(0.42, 0.18, 0.095) * smoothstep(0.52, 0.85, grain) * (0.35 + 0.65 * diffSky);
    vec3 litChar = charcoal * (0.58 + 1.55 * diffFire * vec3(1.35, 0.50, 0.20) + 0.72 * diffSky * vec3(1.05, 0.68, 0.45))
                 + ashRidge * 0.62;

    // Vivid incandescent burning wood: glowing magma-red fissures, smoldering wood grain & blazing splinter tips
    float edgeHeat = smoothstep(0.48, 0.94, fragColor.r);
    float crackBake = smoothstep(0.40, 0.90, fragColor.g);
    float breathe = 0.88 + 0.12 * sin(u_time * 5.2 + u_seed * 19.0 + fragTexCoord.y * 5.0);

    float burn = clamp(
        (fissure * (0.68 + 0.62 * pocket) + edgeHeat * (0.62 + 0.44 * fineChar) + crackBake * 0.36 * pocket + 0.14 * pocket)
        * (0.95 * u_heat) * breathe,
        0.0, 1.55
    );
    float emberMask = smoothstep(0.16, 0.66, burn);

    // Radiant fiery ember palette (smoldering crimson -> vivid lava-orange -> blazing gold-white core)
    vec3 colDarkCrimson = vec3(0.68, 0.06, 0.012);
    vec3 colBurnRed     = vec3(1.28, 0.24, 0.025);
    vec3 colHotOrange   = vec3(1.85, 0.62, 0.065);
    vec3 colAmberCore   = vec3(2.35, 1.28, 0.34);

    vec3 emberCol = mix(colDarkCrimson, colBurnRed, smoothstep(0.16, 0.48, burn));
    emberCol = mix(emberCol, colHotOrange, smoothstep(0.48, 0.92, burn));
    emberCol = mix(emberCol, colAmberCore, smoothstep(0.92, 1.38, burn));

    // Fiery rim glow wrapping around every tumbling splinter silhouette
    vec3 rimGlow = colHotOrange * rim * (0.34 + 0.72 * edgeHeat) * u_heat;

    vec3 outCol = mix(litChar, emberCol, emberMask) + rimGlow;
    if (u_hdrMode == 0) {
        outCol = outCol / (vec3(1.0) + outCol * 0.26);
    }
    finalColor = vec4(outCol, 1.0);
}
