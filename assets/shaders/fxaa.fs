#version 330
// FXAA 3.11 Quality post pass with optional anti-aliased rounded-corner viewport masking.
in vec2 fragTexCoord;
out vec4 finalColor;
uniform sampler2D texture0;
uniform vec2 u_resolution;
uniform int u_fxaa;            // 1 = FXAA 3.11 Quality, 0 = direct sample
uniform vec2 u_dstSize;        // destination viewport size in screen pixels
uniform float u_cornerRadius;  // rounded corner radius in screen pixels (<= 0 disables clip)

float fxaaLuma(vec3 c) {
    vec3 t = max(c, vec3(0.0));
    t = t / (vec3(1.0) + t);
    return sqrt(dot(t, vec3(0.299, 0.587, 0.114)));
}

float roundedMask(vec2 uv, vec2 size, float radius) {
    if (radius <= 0.0 || size.x <= 1.0 || size.y <= 1.0) return 1.0;
    float r = min(radius, min(size.x, size.y) * 0.5);
    vec2 p = (uv - 0.5) * size;
    vec2 q = abs(p) - (size * 0.5 - vec2(r));
    float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
    float aa = max(fwidth(d), 0.75);
    return 1.0 - smoothstep(-aa * 0.5, aa * 0.5, d);
}

void main() {
    float maskA = roundedMask(fragTexCoord, u_dstSize, u_cornerRadius);
    if (maskA <= 0.002) discard;

    vec2 uv = fragTexCoord;
    vec3 rgbM = texture(texture0, uv).rgb;
    if (u_fxaa == 0) {
        finalColor = vec4(rgbM, maskA);
        return;
    }

    vec2 px = 1.0 / max(u_resolution, vec2(1.0));
    float lumaM  = fxaaLuma(rgbM);
    float lumaN  = fxaaLuma(texture(texture0, uv + vec2( 0.0, -1.0) * px).rgb);
    float lumaS  = fxaaLuma(texture(texture0, uv + vec2( 0.0,  1.0) * px).rgb);
    float lumaW  = fxaaLuma(texture(texture0, uv + vec2(-1.0,  0.0) * px).rgb);
    float lumaE  = fxaaLuma(texture(texture0, uv + vec2( 1.0,  0.0) * px).rgb);

    float lumaMin = min(lumaM, min(min(lumaN, lumaS), min(lumaW, lumaE)));
    float lumaMax = max(lumaM, max(max(lumaN, lumaS), max(lumaW, lumaE)));
    float lumaRange = lumaMax - lumaMin;
    if (lumaRange < max(0.0312, lumaMax * 0.125)) {
        finalColor = vec4(rgbM, maskA);
        return;
    }

    float lumaNW = fxaaLuma(texture(texture0, uv + vec2(-1.0, -1.0) * px).rgb);
    float lumaNE = fxaaLuma(texture(texture0, uv + vec2( 1.0, -1.0) * px).rgb);
    float lumaSW = fxaaLuma(texture(texture0, uv + vec2(-1.0,  1.0) * px).rgb);
    float lumaSE = fxaaLuma(texture(texture0, uv + vec2( 1.0,  1.0) * px).rgb);

    float lumaNS = lumaN + lumaS;
    float lumaWE = lumaW + lumaE;
    float lumaNWSW = lumaNW + lumaSW;
    float lumaNENE = lumaNW + lumaNE;
    float lumaSESE = lumaSW + lumaSE;
    float lumaNESE = lumaNE + lumaSE;

    // Subpixel aliasing factor
    float subpixA = (2.0 * (lumaNS + lumaWE) + lumaNWSW + lumaNESE) * (1.0 / 12.0);
    float subpixB = clamp(abs(subpixA - lumaM) / lumaRange, 0.0, 1.0);
    float subpixC = (-2.0 * subpixB + 3.0) * subpixB * subpixB;
    float subpixBlend = subpixC * subpixC * 0.75;

    // Horizontal vs vertical edge orientation
    float edgeHorz = abs(-2.0 * lumaW + lumaNWSW) + abs(-2.0 * lumaM + lumaNS) * 2.0 + abs(-2.0 * lumaE + lumaNESE);
    float edgeVert = abs(-2.0 * lumaN + lumaNENE) + abs(-2.0 * lumaM + lumaWE) * 2.0 + abs(-2.0 * lumaS + lumaSESE);
    bool isHorz = (edgeHorz >= edgeVert);

    float luma1 = isHorz ? lumaN : lumaW;
    float luma2 = isHorz ? lumaS : lumaE;
    float grad1 = abs(luma1 - lumaM);
    float grad2 = abs(luma2 - lumaM);
    bool is1Steepest = (grad1 >= grad2);
    float gradScaled = 0.25 * max(grad1, grad2);

    float stepLen = isHorz ? px.y : px.x;
    float lumaLocalAvg;
    if (is1Steepest) {
        stepLen = -stepLen;
        lumaLocalAvg = 0.5 * (luma1 + lumaM);
    } else {
        lumaLocalAvg = 0.5 * (luma2 + lumaM);
    }

    vec2 curUv = uv;
    if (isHorz) curUv.y += stepLen * 0.5;
    else        curUv.x += stepLen * 0.5;

    vec2 off = isHorz ? vec2(px.x, 0.0) : vec2(0.0, px.y);
    vec2 uv1 = curUv - off;
    vec2 uv2 = curUv + off;
    float lumaEnd1 = fxaaLuma(texture(texture0, uv1).rgb) - lumaLocalAvg;
    float lumaEnd2 = fxaaLuma(texture(texture0, uv2).rgb) - lumaLocalAvg;
    bool reached1 = abs(lumaEnd1) >= gradScaled;
    bool reached2 = abs(lumaEnd2) >= gradScaled;

    const float STEPS[9] = float[9](1.0, 1.0, 1.0, 1.5, 2.0, 2.0, 2.0, 4.0, 8.0);
    for (int i = 0; i < 9; ++i) {
        if (reached1 && reached2) break;
        if (!reached1) {
            uv1 -= off * STEPS[i];
            lumaEnd1 = fxaaLuma(texture(texture0, uv1).rgb) - lumaLocalAvg;
            reached1 = abs(lumaEnd1) >= gradScaled;
        }
        if (!reached2) {
            uv2 += off * STEPS[i];
            lumaEnd2 = fxaaLuma(texture(texture0, uv2).rgb) - lumaLocalAvg;
            reached2 = abs(lumaEnd2) >= gradScaled;
        }
    }

    float dist1 = isHorz ? (uv.x - uv1.x) : (uv.y - uv1.y);
    float dist2 = isHorz ? (uv2.x - uv.x) : (uv2.y - uv.y);
    bool isDir1 = dist1 < dist2;
    float distMin = min(dist1, dist2);
    float edgeLen = max(dist1 + dist2, 1e-5);
    float pixelOff = -distMin / edgeLen + 0.5;

    bool isLumaMLtAvg = lumaM < lumaLocalAvg;
    bool goodSpan = ((isDir1 ? lumaEnd1 : lumaEnd2) < 0.0) != isLumaMLtAvg;
    float finalBlend = max(goodSpan ? pixelOff : 0.0, subpixBlend);

    vec2 finalUv = uv;
    if (isHorz) finalUv.y += finalBlend * stepLen;
    else        finalUv.x += finalBlend * stepLen;

    finalColor = vec4(texture(texture0, finalUv).rgb, maskA);
}
