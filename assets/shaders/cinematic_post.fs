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
uniform float u_dreamBlur;         // 0..1 toned-down Pro-Mist sunlight softness + horizon DoF blur
uniform float u_lensFlare;         // 0..1 physical camera lens sunlight artifacts (active across all arenas)
uniform vec2 u_sunScreenUV;        // Sun position in screen UV [0,1]
uniform float u_sunVisible;        // 0..1 visibility when sun is in front of camera
uniform vec3 u_sunColor;           // Sunlight tint for physical lens veiling glare
uniform float u_rainLens;          // 0..1 subtle peripheral camera-lens rainwater droplets (Sea combat)
uniform float u_time;
uniform mat4 u_invVP;              // Inverse view-projection matrix for world-space fog & SSAO
uniform vec3 u_viewPos;            // Camera world position
uniform vec3 u_sunDir;             // Normalized direction toward sun/moon for Mie in-scattering
uniform vec3 u_heightFogColor;     // Thin height-hugging aerial mist tint
uniform vec3 u_heightFogSunColor;  // Directional Mie scatter color in fog
uniform vec4 u_heightFogParams;    // (density, heightFalloff, baseY, maxOpacity)
uniform float u_ssaoStrength;      // 0..1 fast depth-buffer ambient occlusion (quality-scaled)
uniform float u_aeroSheen;         // 0..1 dreamy Frutiger Aero crystalline sheen
uniform float u_hitPulse;          // 0..1 radial chromatic/prismatic pulse on heavy hits & Perfect Parry
uniform vec3 u_hitPulseColor;      // Pulse tint (prismatic aqua-gold on parry, crimson-amber on heavy hit)

const vec2 BOKEH8[8] = vec2[8](
    vec2( 1.000,  0.000), vec2( 0.707,  0.707),
    vec2( 0.000,  1.000), vec2(-0.707,  0.707),
    vec2(-1.000,  0.000), vec2(-0.707, -0.707),
    vec2( 0.000, -1.000), vec2( 0.707, -0.707)
);

float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

float fxaaLuma(vec3 c) {
    vec3 t = max(c, vec3(0.0));
    t = t / (vec3(1.0) + t);
    return sqrt(dot(t, vec3(0.299, 0.587, 0.114)));
}

vec3 sampleFXAA(vec2 uv, vec2 px) {
    vec3 rgbM = texture(texture0, uv).rgb;
    float lumaM = fxaaLuma(rgbM);
    float lumaN = fxaaLuma(texture(texture0, uv + vec2( 0.0, -1.0) * px).rgb);
    float lumaS = fxaaLuma(texture(texture0, uv + vec2( 0.0,  1.0) * px).rgb);
    float lumaW = fxaaLuma(texture(texture0, uv + vec2(-1.0,  0.0) * px).rgb);
    float lumaE = fxaaLuma(texture(texture0, uv + vec2( 1.0,  0.0) * px).rgb);

    float lumaMin = min(lumaM, min(min(lumaN, lumaS), min(lumaW, lumaE)));
    float lumaMax = max(lumaM, max(max(lumaN, lumaS), max(lumaW, lumaE)));
    float lumaRange = lumaMax - lumaMin;
    if (lumaRange < max(0.0312, lumaMax * 0.125)) return rgbM;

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

    float subpixA = (2.0 * (lumaNS + lumaWE) + lumaNWSW + lumaNESE) * (1.0 / 12.0);
    float subpixB = clamp(abs(subpixA - lumaM) / lumaRange, 0.0, 1.0);
    float subpixC = (-2.0 * subpixB + 3.0) * subpixB * subpixB;
    float subpixBlend = subpixC * subpixC * 0.75;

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

    return texture(texture0, finalUv).rgb;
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

// Smooth hexagonal aperture SDF for realistic cinema-lens iris ghosts
float hexBokeh(vec2 p, float rad, float soft) {
    p = abs(p);
    float d = max(dot(p, vec2(0.8660254, 0.5)), p.y);
    return 1.0 - smoothstep(rad - soft, rad + soft, d);
}

// Peripheral camera-lens sliding rainwater droplets (returns xy = refractive normal offset, z = droplet rim glint)
float _lensHash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

vec3 _lensDropLayer(vec2 uv, float t, vec2 grid) {
    vec2 st = uv * grid;
    vec2 id = floor(st);
    float n = _lensHash(id);
    // Keep droplets sparse, tiny, and organic (only ~22% of outer peripheral cells)
    if (n < 0.78) return vec3(0.0);
    float tt = t * (0.16 + 0.15 * fract(n * 17.3)) + n * 6.28318;
    float cyc = fract(tt * 0.20);
    vec2 gv = fract(st) - 0.5;

    // Gentle organic wiggle as the bead slides slowly downward on the lens
    float xOff = (fract(n * 31.7) - 0.5) * 0.44 + sin(uv.y * 16.0 + n * 19.0) * 0.04;
    float yOff = 0.36 - cyc * 0.72;
    vec2 d = (gv - vec2(xOff, yOff)) * vec2(1.0, 1.28);
    float r = length(d);
    float dropR = mix(0.055, 0.095, fract(n * 53.1));
    float life = smoothstep(0.0, 0.14, cyc) * (1.0 - smoothstep(0.76, 1.0, cyc));
    // Soft out-of-focus convex lens bead (no artificial hollow bubble outline!)
    float mask = smoothstep(dropR, dropR * 0.15, r) * life;

    // Subtle drying trail behind the sliding bead
    float above = smoothstep(yOff, yOff + 0.20, gv.y) * (1.0 - smoothstep(yOff + 0.20, yOff + 0.40, gv.y));
    float trail = exp(-pow((gv.x - xOff) / (dropR * 0.30), 2.0)) * above * life * 0.24;

    vec2 nrm = (d / max(dropR, 1e-4)) * mask + vec2((gv.x - xOff) * 2.0, 0.0) * trail;
    // Tiny directional upper-left pinpoint specular dot on the convex water meniscus (never a 360-deg bubble circle)
    float specDot = exp(-dot(d - vec2(-dropR * 0.28, dropR * 0.30), d - vec2(-dropR * 0.28, dropR * 0.30)) / (dropR * dropR * 0.18)) * mask;
    return vec3(nrm, specDot);
}

// Exact scalar linear eye-space depth in meters from u_invVP's bottom row (1 MAD + 1 RCP, zero mat4 mul!)
float linEyeZ(float depth) {
    return 1.0 / max(u_invVP[2][3] * (depth * 2.0 - 1.0) + u_invVP[3][3], 1e-5);
}

// Fast world-space position reconstruction from hardware depth buffer (only called for distant fog pixels)
vec3 reconstructWorldPos(vec2 uv, float depth) {
    vec4 clip = vec4(uv * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
    vec4 wp = u_invVP * clip;
    return wp.xyz / max(wp.w, 1e-5);
}

const vec2 SSAO6[6] = vec2[6](
    vec2( 1.0000,  0.0000), vec2( 0.5000,  0.8660),
    vec2(-0.5000,  0.8660), vec2(-1.0000,  0.0000),
    vec2(-0.5000, -0.8660), vec2( 0.5000, -0.8660)
);
const vec2 SSAO4[4] = vec2[4](
    vec2( 1.0000,  0.0000), vec2( 0.0000,  1.0000),
    vec2(-1.0000,  0.0000), vec2( 0.0000, -1.0000)
);

// Fast bilateral depth-buffer SSAO (uses scalar linEyeZ per tap -> 6x faster than world-pos reconstruction)
float computeSSAO(vec2 uv, float dCenter, float linZ, vec2 px) {
    if (u_ssaoStrength <= 0.005 || dCenter >= 0.9985 || linZ >= 42.0) return 1.0;
    float distFade = 1.0 - smoothstep(26.0, 42.0, linZ);
    if (distFade <= 0.005) return 1.0;

    int taps = (u_quality >= 3) ? 6 : ((u_quality >= 1) ? 4 : 0);
    if (taps <= 0) return 1.0;
    float ang = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);

    // Project a ~0.46 m world-space sampling kernel into screen pixels
    float radPx = clamp(0.46 * u_resolution.y / max(linZ, 1.4), 2.5, 20.0);
    float occ = 0.0;
    float rangeM = clamp(0.55 + linZ * 0.035, 0.55, 2.2);
    float bias = 0.035 + linZ * 0.004;

    for (int i = 0; i < 6; ++i) {
        if (i >= taps) break;
        vec2 baseDir = (taps == 6) ? SSAO6[i] : SSAO4[i & 3];
        vec2 dir = rot * baseDir;
        float rScale = ((i & 1) == 0) ? 0.55 : 1.0;
        vec2 suv = clamp(uv + dir * (radPx * rScale) * px, vec2(0.002), vec2(0.998));
        float sD = texture(u_depthTex, suv).r;
        if (sD >= 0.9985) continue;
        float sLinZ = linEyeZ(sD);
        // Positive delta means neighbor is closer to the camera (occluding this surface)
        float delta = linZ - sLinZ;
        float rangeW = smoothstep(rangeM, 0.0, abs(delta));
        occ += smoothstep(bias, bias + rangeM * 0.55, delta) * rangeW;
    }
    float ao = clamp((occ / float(taps)) * 1.45 * u_ssaoStrength * distFade, 0.0, 0.62);
    return 1.0 - ao;
}

// Thin layered height-hugging aerial fog + drifting low mist (0-9 m around fighters stays 100% crisp)
vec3 applyHeightFog(vec3 col, vec3 worldPos, float dist, float dCenter) {
    if (u_heightFogParams.x <= 1e-5 || dCenter >= 0.9992) return col;
    float clearMask = smoothstep(8.2, 16.5, dist);
    if (clearMask <= 0.002) return col;

    vec3 viewDir = (worldPos - u_viewPos) / max(dist, 1e-4);
    float hRel = max(0.0, worldPos.y - u_heightFogParams.z);
    float heightBand = exp(-hRel * max(u_heightFogParams.y, 0.01));

    // Gentle 2-octave drifting mist curl in world XZ (zero texture fetches)
    float w1 = sin(worldPos.x * 0.14 + u_time * 0.34 + cos(worldPos.z * 0.11 - u_time * 0.22));
    float w2 = cos(worldPos.z * 0.17 - u_time * 0.26 + sin(worldPos.x * 0.13 + u_time * 0.19));
    float mistCurl = 0.68 + 0.32 * (w1 * w2);

    // Thin low-altitude ground veil (skims gracefully 0..3 m above cobblestones, water, or rocks)
    float lowVeil = exp(-hRel * 0.42) * smoothstep(9.0, 26.0, dist) * 0.18 * mistCurl;

    float dEff = max(0.0, dist - 8.2);
    float expFog = 1.0 - exp(-dEff * u_heightFogParams.x * (0.48 + 0.92 * heightBand * mistCurl));
    float fogFactor = clamp((expFog + lowVeil) * clearMask, 0.0, u_heightFogParams.w);

    // Directional Mie sunlight/moonlight forward scattering + subtle dreamy Frutiger Aero pearl lift
    float sunAmt = pow(max(dot(viewDir, normalize(u_sunDir)), 0.0), 5.5);
    vec3 fogRgb = mix(u_heightFogColor, u_heightFogSunColor, clamp(sunAmt * 0.72, 0.0, 0.85));
    if (u_aeroSheen > 0.005) {
        vec3 aeroMist = mix(vec3(0.58, 0.88, 1.02), vec3(0.95, 0.84, 1.04), clamp(viewDir.y * 1.4 + 0.4, 0.0, 1.0));
        fogRgb = mix(fogRgb, fogRgb * 0.78 + aeroMist * 0.28, u_aeroSheen * 0.35 * heightBand);
    }
    return mix(col, fogRgb, fogFactor);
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
        // ULTRA edge-only lens chromatic aberration (FXAA off)
        vec2 caOff = centered * (r2 * 4.0) * px;
        hdr.r = texture(texture0, clamp(fragTexCoord + caOff, vec2(0.001), vec2(0.999))).r;
        hdr.g = texture(texture0, fragTexCoord).g;
        hdr.b = texture(texture0, clamp(fragTexCoord - caOff, vec2(0.001), vec2(0.999))).b;
    } else {
        hdr = (u_fxaa != 0) ? sampleFXAA(fragTexCoord, px) : texture(texture0, fragTexCoord).rgb;
        if (u_quality >= 3) {
            // Keep center 100% pure FXAA 3.11; blend subtle chromatic aberration only near screen corners
            float edgeCA = smoothstep(0.08, 0.42, r2) * 0.65;
            if (edgeCA > 0.005) {
                vec2 caOff = centered * (r2 * 4.0) * px;
                hdr.r = mix(hdr.r, texture(texture0, clamp(fragTexCoord + caOff, vec2(0.001), vec2(0.999))).r, edgeCA);
                hdr.b = mix(hdr.b, texture(texture0, clamp(fragTexCoord - caOff, vec2(0.001), vec2(0.999))).b, edgeCA);
            }
        }
    }
    if (u_useRtHalf != 0) {
        hdr = applyRtHalf(hdr, fragTexCoord);
    }

    // Unified depth-buffer SSAO & thin layered height-hugging aerial mist
    float dScene = texture(u_depthTex, fragTexCoord).r;
    if (dScene < 0.9992 && (u_ssaoStrength > 0.005 || u_heightFogParams.x > 1e-5)) {
        float linZ = linEyeZ(dScene);
        if (u_ssaoStrength > 0.005) {
            float ao = computeSSAO(fragTexCoord, dScene, linZ, px);
            // Slightly cool crystalline ambient tint inside AO crevices rather than muddy black
            hdr *= mix(vec3(0.76, 0.86, 0.96), vec3(1.0), ao);
        }
        // Skip world-space reconstruction & fog math completely for foreground pixels (< 7.8 m)!
        if (u_heightFogParams.x > 1e-5 && linZ > 7.8) {
            vec3 wp = reconstructWorldPos(fragTexCoord, dScene);
            float wDist = length(wp - u_viewPos);
            hdr = applyHeightFog(hdr, wp, wDist, dScene);
        }
    }

    // Radial chromatic / prismatic impact pulse (heavy strikes, Perfect Parry / Deflect, K.O.)
    if (u_hitPulse > 0.005) {
        float hp = clamp(u_hitPulse, 0.0, 1.2);
        float edgeR = length(centered);
        vec2 radDir = (edgeR > 1e-4) ? (centered / edgeR) : vec2(0.0);
        vec2 pOff = radDir * (hp * (3.5 + 14.0 * edgeR)) * px;
        float rS = texture(texture0, clamp(fragTexCoord + pOff, vec2(0.002), vec2(0.998))).r;
        float bS = texture(texture0, clamp(fragTexCoord - pOff, vec2(0.002), vec2(0.998))).b;
        hdr.r = mix(hdr.r, rS, clamp(hp * 0.65, 0.0, 0.72));
        hdr.b = mix(hdr.b, bS, clamp(hp * 0.65, 0.0, 0.72));
        // Luminous glassy rim shock ring radiating outward on impact / deflect
        float ringMask = smoothstep(0.18, 0.68, edgeR) * hp;
        hdr += u_hitPulseColor * (ringMask * 0.24);
    }

    // Subtle peripheral camera-lens rainwater droplets in Sea combat (quality-scaled: off on LOW, 1 layer MED, 2 HIGH/ULTRA)
    if (u_quality > 0 && u_rainLens > 0.005) {
        float aspectL = u_resolution.x / max(u_resolution.y, 1.0);
        float edgeR = length(centered * vec2(aspectL, 1.0));
        float edgeMask = smoothstep(0.42, 0.78, edgeR) * clamp(u_rainLens, 0.0, 1.0);
        if (edgeMask > 0.005) {
            vec2 luv = vec2(fragTexCoord.x * aspectL, fragTexCoord.y);
            vec3 d1 = _lensDropLayer(luv, u_time, vec2(6.5, 4.2));
            vec3 d2 = (u_quality >= 2) ? _lensDropLayer(luv + vec2(2.7, 1.4), u_time * 1.15, vec2(10.5, 6.8)) : vec3(0.0);
            vec2 refractOff = (d1.xy * 0.015 + d2.xy * 0.009) * edgeMask;
            float dropCov = clamp((length(d1.xy) + length(d2.xy) * 0.75) * edgeMask, 0.0, 1.0);
            if (dropCov > 0.008) {
                vec2 ruv = clamp(fragTexCoord - refractOff, vec2(0.002), vec2(0.998));
                vec3 refrCol = texture(texture0, ruv).rgb;
                hdr = mix(hdr, refrCol * 1.06, dropCov * 0.72);
                float rimGlint = (d1.z + d2.z * 0.75) * edgeMask;
                hdr += u_sunColor * (rimGlint * 0.14);
            }
        }
    }

    vec3 bloom = texture(u_bloomTex, fragTexCoord).rgb;
    vec3 anam = texture(u_anamorphicTex, fragTexCoord).rgb;

    // 1. Subtle Cinematic Sunlight Blur & Pro-Mist Highlight Diffusion (quality-scaled: off LOW, 4-tap MED, 8-tap HIGH/ULTRA)
    vec3 sunVeil = vec3(0.0);
    if (u_quality > 0 && u_dreamBlur > 0.005) {
        float db = clamp(u_dreamBlur, 0.0, 1.2);
        float dCenter = dScene;
        float invD = 1.0 / max(1.0 - dCenter, 1e-5);
        // Keep arena foreground & fighters sharp while distant monuments & sky drift gently soft
        float farDoF = smoothstep(280.0, 960.0, invD) * db;
        float ang = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) * 6.2831853;
        float ca = cos(ang), sa = sin(ang);
        mat2 rot = mat2(ca, -sa, sa, ca);

        // Two-ring golden-angle bokeh for silky optical diffusion without washing out color saturation
        float radInner = (2.0 + 2.2 * farDoF) * db;
        float radOuter = (4.4 + 4.4 * farDoF) * db;
        vec3 dofAcc = hdr;
        float dofW = 1.0;
        vec3 glareAcc = vec3(0.0);
        float glareW = 0.0;

        int bokehStep = (u_quality >= 2) ? 1 : 2;
        for (int i = 0; i < 8; i += bokehStep) {
            vec2 dir = rot * BOKEH8[i];
            float r = ((i & 1) == 0) ? radInner : radOuter;
            vec2 suv = clamp(fragTexCoord + dir * r * px, vec2(0.002), vec2(0.998));
            vec3 sCol = texture(texture0, suv).rgb;
            float sD = texture(u_depthTex, suv).r;
            float sInvD = 1.0 / max(1.0 - sD, 1e-5);

            float sFar = smoothstep(245.0, 880.0, sInvD);
            float wDof = mix(0.13, 1.0, sFar) * (((i & 1) == 0) ? 1.0 : 0.62);
            dofAcc += sCol * wDof;
            dofW += wDof;

            // Bright direct & reflected sunlight peaks bleed softly into creamy optical blur
            float sLum = luma(sCol);
            float hl = smoothstep(0.55, 1.36, sLum);
            float wGlare = (0.16 + 1.30 * hl * hl) * (((i & 1) == 0) ? 1.0 : 0.70);
            glareAcc += sCol * hl * wGlare;
            glareW += wGlare;
        }
        vec3 dofBlur = dofAcc / max(dofW, 1e-4);
        vec3 sunHighlightBlur = glareAcc / max(glareW, 1e-4);

        float centerHl = smoothstep(0.58, 1.38, luma(hdr));
        hdr = mix(hdr, dofBlur, clamp(farDoF * 0.43 + centerHl * 0.17 * db, 0.0, 0.52));
        // Luminous creamy optical halation on direct & reflected sunlight while preserving rich midtone colors
        hdr += sunHighlightBlur * (0.18 * db);
        sunVeil += bloom * (0.12 * db);
    }

    // 2. Universal Physical Camera Lens Sunlight Artifacts (quality-scaled: off LOW, streamlined MED, full HIGH/ULTRA)
    if (u_quality > 0 && u_lensFlare > 0.005 && u_sunVisible > 0.01) {
        float lf = clamp(u_lensFlare, 0.0, 1.2);
        float aspect = u_resolution.x / max(u_resolution.y, 1.0);
        vec2 asp = vec2(aspect, 1.0);
        vec2 dSun = (fragTexCoord - u_sunScreenUV) * asp;
        float sunDist = length(dSun);

        // Sun occlusion check against depth buffer (1-tap MED, 5-tap HIGH/ULTRA)
        vec2 sUVc = clamp(u_sunScreenUV, vec2(0.01), vec2(0.99));
        float sunOpen = smoothstep(0.9965, 0.9992, texture(u_depthTex, sUVc).r);
        if (u_quality >= 2) {
            sunOpen += smoothstep(0.9965, 0.9992, texture(u_depthTex, clamp(sUVc + vec2( 0.018,  0.0), vec2(0.01), vec2(0.99))).r);
            sunOpen += smoothstep(0.9965, 0.9992, texture(u_depthTex, clamp(sUVc + vec2(-0.018,  0.0), vec2(0.01), vec2(0.99))).r);
            sunOpen += smoothstep(0.9965, 0.9992, texture(u_depthTex, clamp(sUVc + vec2( 0.0,  0.024), vec2(0.01), vec2(0.99))).r);
            sunOpen += smoothstep(0.9965, 0.9992, texture(u_depthTex, clamp(sUVc + vec2( 0.0, -0.024), vec2(0.01), vec2(0.99))).r);
            sunOpen *= 0.2;
        }
        sunOpen = clamp(sunOpen, 0.0, 1.0);
        float onScreen = smoothstep(-0.35, 0.08, u_sunScreenUV.x) * (1.0 - smoothstep(0.92, 1.35, u_sunScreenUV.x))
                       * smoothstep(-0.35, 0.08, u_sunScreenUV.y) * (1.0 - smoothstep(0.92, 1.35, u_sunScreenUV.y));
        float flareGain = u_sunVisible * onScreen * mix(0.18, 1.0, sunOpen) * lf;

        vec3 sunTint = normalize(max(u_sunColor, vec3(0.05))) * 1.15;

        // Subtle sunlit optical veiling glare (restrained so original colors stay crisp!)
        float broadWash = exp(-sunDist * 2.25) * 0.085 + exp(-sunDist * 6.0) * 0.14;
        sunVeil += sunTint * broadWash * flareGain;

        // 6-blade aperture diffraction starburst radiating from the sun/moon core
        float sunAng = atan(dSun.y, dSun.x);
        float spikes6 = pow(abs(cos(sunAng * 3.0 + 0.22)), 18.0);
        float spikes12 = pow(abs(cos(sunAng * 6.0 - 0.15)), 28.0) * 0.45;
        float starEnv = exp(-sunDist * 3.4) * (1.0 - smoothstep(0.0, 0.012, sunDist) * 0.25);
        vec3 starCol = mix(sunTint, sunTint * vec3(1.06, 0.92, 1.12), clamp(sunDist * 2.2, 0.0, 1.0));
        sunVeil += starCol * (spikes6 + spikes12) * starEnv * 0.34 * flareGain * sunOpen;

        // Delicate horizontal anamorphic lens streak across the sun/moon
        float anamLine = exp(-abs(dSun.y) * 54.0) * exp(-abs(dSun.x) * 2.2);
        sunVeil += mix(sunTint, vec3(0.92, 0.96, 1.18), 0.35) * anamLine * 0.24 * flareGain * sunOpen;

        if (u_quality >= 2) {
            // Iridescent circular lens-coating rainbow halo ring around the sun
            float haloR = smoothstep(0.052, 0.0, abs(sunDist - 0.31));
            float haloG = smoothstep(0.052, 0.0, abs(sunDist - 0.325));
            float haloB = smoothstep(0.052, 0.0, abs(sunDist - 0.342));
            sunVeil += vec3(haloR * 1.05, haloG * 0.94, haloB * 1.16) * 0.068 * flareGain * sunOpen;

            // Multi-element optical-axis hexagonal lens ghosts with real chromatic dispersion
            vec2 axis = vec2(0.5) - u_sunScreenUV;
            vec2 pA = (fragTexCoord - (u_sunScreenUV + axis * 0.58)) * asp;
            float gAr = hexBokeh(pA + axis * 0.006, 0.052, 0.018);
            float gAg = hexBokeh(pA,                0.050, 0.018);
            float gAb = hexBokeh(pA - axis * 0.006, 0.048, 0.018);
            sunVeil += vec3(gAr * 1.10, gAg * 0.86, gAb * 0.98) * sunTint * 0.072 * flareGain * sunOpen;

            vec2 pB = (fragTexCoord - (u_sunScreenUV + axis * 1.18)) * asp;
            float gBr = hexBokeh(pB + axis * 0.008, 0.032, 0.008);
            float gBg = hexBokeh(pB,                0.030, 0.008);
            float gBb = hexBokeh(pB - axis * 0.008, 0.028, 0.008);
            sunVeil += vec3(gBr * 0.72, gBg * 1.00, gBb * 1.22) * 0.095 * flareGain * sunOpen;

            vec2 pC = (fragTexCoord - (u_sunScreenUV + axis * 1.65)) * asp;
            float rC = length(pC);
            float ringC = smoothstep(0.022, 0.0, abs(rC - 0.095)) + hexBokeh(pC, 0.092, 0.026) * 0.36;
            vec3 colC = vec3(
                smoothstep(0.024, 0.0, abs(rC - 0.092)) * 1.05,
                smoothstep(0.024, 0.0, abs(rC - 0.097)) * 0.86,
                smoothstep(0.024, 0.0, abs(rC - 0.103)) * 1.18
            );
            sunVeil += (colC * 0.078 + sunTint * ringC * 0.032) * flareGain * sunOpen;

            vec2 pD = (fragTexCoord - (u_sunScreenUV + axis * 2.08)) * asp;
            float gD = hexBokeh(pD, 0.018, 0.006);
            sunVeil += sunTint * vec3(1.12, 0.96, 0.88) * gD * 0.11 * flareGain * sunOpen;
        }
    }

    // Subtle dreamy Frutiger Aero crystalline sheen on luminous speculars & sunlit edges
    if (u_aeroSheen > 0.005) {
        float hlLift = smoothstep(0.62, 1.45, luma(hdr)) * clamp(u_aeroSheen, 0.0, 1.0);
        vec3 iris = mix(vec3(0.78, 0.98, 1.08), vec3(1.06, 0.92, 1.08),
                        clamp(fragTexCoord.y * 0.8 + fragTexCoord.x * 0.2, 0.0, 1.0));
        sunVeil += (bloom * iris * 0.16 + hdr * iris * 0.055) * hlLift;
    }

    vec3 col;
    float contrastAmt;
    float satAmt;
    if (u_hdrMode != 0) {
        col = (hdr + sunVeil + bloom * u_bloomIntensity + anam * u_anamorphicTint * u_anamorphicStrength) * u_exposure;
        col = acesFilm(col);
        contrastAmt = 0.16;
        satAmt = 1.08 + 0.06 * clamp(u_dreamBlur, 0.0, 1.0);
    } else {
        col = (hdr + sunVeil * 0.88 + bloom * (u_bloomIntensity * 0.85) + anam * u_anamorphicTint * (u_anamorphicStrength * 0.75)) * (u_exposure * 1.12);
        col = col / (vec3(1.0) + max(col - vec3(0.65), vec3(0.0)) * 0.55);
        contrastAmt = 0.14;
        satAmt = 1.06 + 0.07 * clamp(u_dreamBlur, 0.0, 1.0);
    }
    col = mix(col, col * col * (3.0 - 2.0 * col), contrastAmt);
    float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = mix(vec3(l), col, satAmt);
    col *= 1.0 - smoothstep(0.22, 0.86, r2) * u_vignetteStrength;
    finalColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
