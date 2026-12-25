#version 330
// Rounded wood-lacquer + Frutiger Aero glass panel rendered in a single SDF pass.
// Fills corner-to-corner inside the rounded border with zero inner-rectangle seams.

in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec2 u_size;           // panel width, height in screen pixels
uniform float u_radius;        // corner radius in screen pixels
uniform float u_borderThick;   // border stroke width in screen pixels
uniform vec4 u_baseColor;      // translucent body RGBA (0..1)
uniform vec4 u_sheenColor;     // upper Frutiger Aero specular tint RGB + max alpha
uniform vec4 u_borderColor;    // carved brass / accent rim RGBA (0..1)
uniform float u_botAlpha;      // bottom inner lacquer shadow max alpha (0..1)
uniform float u_topLineAlpha;  // crisp top inner glass hairline alpha (0..1)
uniform int u_compact;         // 1 = compact glossy dome (<= 90px), 0 = tall smooth fade
uniform int u_quality;         // 0=low, 1=medium, 2=high, 3=ultra
uniform int u_hdrMode;         // 0=SDR, 1=HDR
uniform int u_rayTracing;      // 0=off, 1=GI ambient glass reflection boost

float sdRoundedBox(vec2 p, vec2 halfSize, float r) {
    vec2 q = abs(p) - (halfSize - vec2(r));
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec4 blendOver(vec4 src, vec4 dst) {
    float outA = src.a + dst.a * (1.0 - src.a);
    vec3 outRgb = (outA > 1e-5)
        ? (src.rgb * src.a + dst.rgb * dst.a * (1.0 - src.a)) / outA
        : vec3(0.0);
    return vec4(outRgb, outA);
}

void main() {
    vec2 size = max(u_size, vec2(2.0));
    float r = clamp(u_radius, 0.0, min(size.x, size.y) * 0.5);
    vec2 local = fragTexCoord * size;
    vec2 p = local - size * 0.5;

    float d = sdRoundedBox(p, size * 0.5, r);
    float aa = max(fwidth(d), 0.75);
    float outerMask = 1.0 - smoothstep(-aa * 0.5, aa * 0.5, d);
    if (outerMask <= 0.002) discard;

    float hdrBoost = (u_hdrMode != 0) ? 1.12 : 1.0;

    // 1. Base translucent wood/aqua lacquer body (fills 100% corner-to-corner)
    vec4 col = u_baseColor;

    // 2. Frutiger Aero upper specular sheen (MEDIUM+)
    if (u_quality >= 1) {
        float sheenAmt = 0.0;
        if (u_compact != 0) {
            float sheenH = max(3.0, size.y * 0.44);
            float dome = 1.0 - smoothstep(sheenH - 1.5, sheenH + 0.5, local.y);
            float grad = mix(0.74, 1.0, clamp(1.0 - local.y / max(sheenH, 1.0), 0.0, 1.0));
            sheenAmt = dome * grad;
        } else {
            float sheenH = min(130.0, size.y * 0.34);
            float t = clamp(1.0 - local.y / max(sheenH, 1.0), 0.0, 1.0);
            sheenAmt = t * (0.65 + 0.35 * t);
        }
        float qSheen = (u_quality == 1) ? 0.78 : 1.0;
        if (sheenAmt > 0.001 && u_sheenColor.a > 0.001) {
            col = blendOver(vec4(u_sheenColor.rgb, clamp(u_sheenColor.a * sheenAmt * qSheen * hdrBoost, 0.0, 1.0)), col);
        }
    }

    // 3. Bottom inner lacquer depth shadow (HIGH+)
    if (u_quality >= 2) {
        float botAmt = 0.0;
        float distBot = size.y - local.y;
        if (u_compact != 0) {
            float botH = max(2.0, size.y * 0.22);
            botAmt = 1.0 - smoothstep(botH - 1.5, botH + 0.5, distBot);
        } else {
            float botH = min(90.0, size.y * 0.20);
            botAmt = clamp(1.0 - distBot / max(botH, 1.0), 0.0, 1.0);
        }
        if (botAmt > 0.001 && u_botAlpha > 0.001) {
            col = blendOver(vec4(4.0 / 255.0, 3.0 / 255.0, 5.0 / 255.0, u_botAlpha * botAmt), col);
        }
    }

    // 4. Crisp inner glass specular hairline following the top rim & upper corner curves (HIGH+)
    if (u_quality >= 2 && u_topLineAlpha > 0.001) {
        float rimCenter = -(u_borderThick + 0.85);
        float rimBand = 1.0 - smoothstep(0.0, 1.15, abs(d - rimCenter));
        float topOnly = 1.0 - smoothstep(max(r * 0.55, 2.0), max(r * 1.15, 4.0), local.y);
        float hlA = clamp(u_topLineAlpha * rimBand * topOnly * hdrBoost, 0.0, 1.0);
        if (hlA > 0.001) {
            col = blendOver(vec4(238.0 / 255.0, 252.0 / 255.0, 255.0 / 255.0, hlA), col);
        }
    }

    // 5. ULTRA + GI subtle diagonal frosted-glass caustic reflection band
    if (u_quality >= 3) {
        float diag = (fragTexCoord.x * 0.72 + fragTexCoord.y * 0.55);
        float band = exp(-pow((diag - 0.38) / 0.14, 2.0));
        float giMul = (u_rayTracing != 0) ? 1.35 : 0.85;
        float caA = clamp(u_sheenColor.a * 0.28 * band * giMul * hdrBoost, 0.0, 0.18);
        if (caA > 0.001) {
            col = blendOver(vec4(u_sheenColor.rgb, caA), col);
        }
    }

    // 6. Carved brass / accent outer border (exact SDF rim, zero gap, zero poking out)
    float borderMask = smoothstep(-u_borderThick - aa * 0.5, -u_borderThick + aa * 0.5, d);
    if (borderMask > 0.001 && u_borderColor.a > 0.001) {
        col = blendOver(vec4(u_borderColor.rgb, u_borderColor.a * borderMask), col);
    }

    finalColor = vec4(col.rgb, col.a * outerMask);
}
