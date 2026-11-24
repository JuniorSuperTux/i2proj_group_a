#version 330
// Final Fused Cinematic Post-Processing Composite:
// Combines optional FXAA + optional depth-aware half-res RT bilateral composite
// + quarter-res bloom + wide horizontal anamorphic streak + ACES / SDR tone mapping + vignette.
// Fusing FXAA & half-res RT here eliminates an entire full-resolution 1080p render pass!
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;        // Full-res scene color (raw or full-res RT)
uniform sampler2D u_bloomTex;      // Soft isotropic bloom (quarter-res)
uniform sampler2D u_anamorphicTex; // Wide horizontal anamorphic streak flare (quarter-res)
uniform sampler2D u_rtHalfTex;     // Optional half-res RT buffer (rgb = additive*0.5, a = multiplier)
uniform sampler2D u_depthTex;      // Hardware 24-bit depth buffer
uniform vec2 u_resolution;
uniform vec2 u_halfRes;

uniform float u_bloomIntensity;
uniform vec3 u_anamorphicTint;
uniform float u_anamorphicStrength;
uniform float u_exposure;
uniform float u_vignetteStrength;
uniform float u_letterbox;         // 0..1 cinematic widescreen bars (intro / ult)
uniform int u_hdrMode;             // 1 = 16-bit HDR + ACES filmic, 0 = SDR-calibrated output
uniform int u_fxaa;                // 1 = apply fast FXAA directly here
uniform int u_useRtHalf;           // 1 = composite u_rtHalfTex via bilateral depth upsample
uniform int u_quality;             // 3 = ULTRA (enables edge lens chromatic aberration)

float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

vec3 sampleFXAA(vec2 uv, vec2 px) {
    vec3 rgbM  = texture(texture0, uv).rgb;
    vec3 rgbNW = texture(texture0, uv + vec2(-1.0, -1.0) * px).rgb;
    vec3 rgbNE = texture(texture0, uv + vec2( 1.0, -1.0) * px).rgb;
    vec3 rgbSW = texture(texture0, uv + vec2(-1.0,  1.0) * px).rgb;
    vec3 rgbSE = texture(texture0, uv + vec2( 1.0,  1.0) * px).rgb;
    float lM = luma(rgbM), lNW = luma(rgbNW), lNE = luma(rgbNE), lSW = luma(rgbSW), lSE = luma(rgbSE);
    float lMin = min(lM, min(min(lNW, lNE), min(lSW, lSE)));
    float lMax = max(lM, max(max(lNW, lNE), max(lSW, lSE)));
    if (lMax - lMin < max(0.0312, lMax * 0.125)) return rgbM;
    vec2 dir = vec2(-((lNW + lNE) - (lSW + lSE)), ((lNW + lSW) - (lNE + lSE)));
    float reduce = max((lNW + lNE + lSW + lSE) * 0.03125, 1.0 / 128.0);
    float rcp = 1.0 / (min(abs(dir.x), abs(dir.y)) + reduce);
    dir = clamp(dir * rcp, vec2(-8.0), vec2(8.0)) * px;
    vec3 a = 0.5 * (texture(texture0, uv + dir * (1.0 / 3.0 - 0.5)).rgb +
                    texture(texture0, uv + dir * (2.0 / 3.0 - 0.5)).rgb);
    vec3 b = a * 0.5 + 0.25 * (texture(texture0, uv + dir * -0.5).rgb +
                               texture(texture0, uv + dir *  0.5).rgb);
    float lB = luma(b);
    return (lB < lMin || lB > lMax) ? a : b;
}

vec3 applyRtHalf(vec3 baseCol, vec2 uv) {
    float dC = texture(u_depthTex, uv).r;
    if (dC >= 0.9992) return baseCol;
    vec2 halfSize = max(u_halfRes, vec2(1.0));
    vec2 halfPx = 1.0 / halfSize;
    vec2 f = uv * halfSize - 0.5;
    vec2 bIdx = floor(f);
    vec2 fr = clamp(f - bIdx, 0.0, 1.0);
    float linC = 1.0 / max(1.0 - dC, 1e-4);
    vec4 rtSum = vec4(0.0);
    float wSum = 0.0;
    vec2 uvMin = 0.5 * halfPx;
    vec2 uvMax = 1.0 - uvMin;
    for (int oy = 0; oy <= 1; ++oy) {
        float wy = (oy == 0) ? (1.0 - fr.y) : fr.y;
        for (int ox = 0; ox <= 1; ++ox) {
            float wx = (ox == 0) ? (1.0 - fr.x) : fr.x;
            vec2 uvT = clamp((bIdx + vec2(float(ox) + 0.5, float(oy) + 0.5)) * halfPx, uvMin, uvMax);
            float dT = texture(u_depthTex, uvT).r;
            if (dT < 0.9992) {
                float linT = 1.0 / max(1.0 - dT, 1e-4);
                float relErr = abs(linC - linT) / max(linC, 1.0);
                float w = (wx * wy) * exp(-relErr * 24.0);
                rtSum += texture(u_rtHalfTex, uvT) * w;
                wSum += w;
            }
        }
    }
    vec4 rtVal = (wSum > 1e-4) ? (rtSum / wSum) : vec4(0.0, 0.0, 0.0, 1.0);
    return baseCol * rtVal.a + rtVal.rgb * 2.0;
}

// Narkowicz ACES Filmic Tone Mapping approximation (cinematic anime/film response)
vec3 acesFilm(vec3 x) {
    const float a = 2.51;
    const float b = 0.03;
    const float c = 2.43;
    const float d = 0.59;
    const float e = 0.14;
    return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

void main() {
    // Smooth cinematic letterbox bars during intro & ultimate activations
    if (u_letterbox > 0.002) {
        float barH = 0.095 * u_letterbox;
        if (fragTexCoord.y < barH || fragTexCoord.y > 1.0 - barH) {
            finalColor = vec4(0.01, 0.01, 0.015, 1.0);
            return;
        }
    }

    vec2 centered = fragTexCoord - vec2(0.5);
    float r2 = dot(centered, centered);
    vec2 px = 1.0 / max(u_resolution, vec2(1.0));

    vec3 hdr;
    if (u_quality >= 3 && u_fxaa == 0) {
        // ULTRA: original edge-only lens chromatic aberration (when FXAA already ran in full-RT pass)
        vec2 caOff = centered * (r2 * 4.5) * px;
        hdr.r = texture(texture0, clamp(fragTexCoord + caOff, vec2(0.001), vec2(0.999))).r;
        hdr.g = texture(texture0, fragTexCoord).g;
        hdr.b = texture(texture0, clamp(fragTexCoord - caOff, vec2(0.001), vec2(0.999))).b;
    } else {
        hdr = (u_fxaa != 0) ? sampleFXAA(fragTexCoord, px) : texture(texture0, fragTexCoord).rgb;
        if (u_quality >= 3) {
            vec2 caOff = centered * (r2 * 4.5) * px;
            hdr.r = mix(hdr.r, texture(texture0, clamp(fragTexCoord + caOff, vec2(0.001), vec2(0.999))).r, 0.75);
            hdr.b = mix(hdr.b, texture(texture0, clamp(fragTexCoord - caOff, vec2(0.001), vec2(0.999))).b, 0.75);
        }
    }
    if (u_useRtHalf != 0) {
        hdr = applyRtHalf(hdr, fragTexCoord);
    }

    vec3 bloom = texture(u_bloomTex, fragTexCoord).rgb;
    vec3 anam = texture(u_anamorphicTex, fragTexCoord).rgb;

    if (u_hdrMode != 0) {
        vec3 col = hdr
                 + bloom * u_bloomIntensity
                 + anam * u_anamorphicTint * u_anamorphicStrength;
        col *= u_exposure;
        col = acesFilm(col);
        col = mix(col, col * col * (3.0 - 2.0 * col), 0.16);
        float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = mix(vec3(l), col, 1.08);
        float vig = 1.0 - smoothstep(0.22, 0.86, r2) * u_vignetteStrength;
        col *= vig;
        finalColor = vec4(clamp(col, 0.0, 1.0), 1.0);
    } else {
        vec3 col = hdr
                 + bloom * (u_bloomIntensity * 0.85)
                 + anam * u_anamorphicTint * (u_anamorphicStrength * 0.75);
        col *= u_exposure * 1.12;
        col = col / (vec3(1.0) + max(col - vec3(0.65), vec3(0.0)) * 0.55);
        col = mix(col, col * col * (3.0 - 2.0 * col), 0.14);
        float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = mix(vec3(l), col, 1.06);
        float vig = 1.0 - smoothstep(0.22, 0.86, r2) * u_vignetteStrength;
        col *= vig;
        finalColor = vec4(clamp(col, 0.0, 1.0), 1.0);
    }
}
