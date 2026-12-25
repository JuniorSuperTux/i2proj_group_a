#version 330
// Unified 3D Screen-Space Ray-Tracing & FXAA Post-Processing Pass.
// Reconstructs exact 3D world positions and geometric normals from the hardware
// depth buffer and ray-marches reflections (SSR), contact shadows, ambient
// occlusion (SSAO), and indirect color bounce (SSGI) across all 3D geometry.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;     // Rendered 3D scene color texture
uniform sampler2D u_depthTex;   // Hardware 24-bit depth texture
uniform sampler2D u_rtHalfTex;  // Half-resolution RT buffer: rgb = additive*0.5, a = multiplier
uniform vec2 u_resolution;
uniform vec2 u_halfRes;
uniform mat4 u_vp;
uniform mat4 u_invVP;
uniform vec3 u_viewPos;
uniform vec3 u_lightPos;
uniform int u_rayTracing;
uniform int u_fxaa;
uniform int u_rtFull;           // 1 = full-quality RT (single pass, u_pass 0): longer SSR march, no distance fades, micro-gloss
uniform int u_pass;             // 0 = single-pass legacy, 1 = half-res RT, 2 = full-res FXAA + composite
uniform int u_quality;          // 0=LOW, 1=MED, 2=HIGH, 3=ULTRA (uncompromised original march)

float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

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

vec3 worldFromDepth(vec2 uv, float d) {
    vec4 clip = vec4(uv * 2.0 - 1.0, d * 2.0 - 1.0, 1.0);
    vec4 w = u_invVP * clip;
    return w.xyz / max(w.w, 1e-6);
}

const vec3 HEMI_DIRS[10] = vec3[10](
    vec3( 0.52,  0.38,  0.76),
    vec3(-0.61,  0.42,  0.67),
    vec3( 0.18, -0.68,  0.71),
    vec3(-0.34, -0.55,  0.76),
    vec3( 0.78, -0.15,  0.61),
    vec3(-0.22,  0.75,  0.62),
    // extra samples, full RT only (golden-angle spiral over the upper hemisphere)
    vec3( 0.05, -0.12,  0.99),
    vec3( 0.88,  0.40,  0.25),
    vec3(-0.84, -0.30,  0.45),
    vec3( 0.30, -0.90,  0.32)
);

void main() {
    vec2 px = 1.0 / max(u_resolution, vec2(1.0));
    if (u_pass == 2) {
        vec3 baseCol = (u_fxaa != 0) ? sampleFXAA(fragTexCoord, px) : texture(texture0, fragTexCoord).rgb;
        if (u_rayTracing == 0) {
            finalColor = vec4(baseCol, 1.0);
            return;
        }
        float dC = texture(u_depthTex, fragTexCoord).r;
        if (dC >= 0.9992) {
            finalColor = vec4(baseCol, 1.0);
            return;
        }
        vec2 halfSize = max(u_halfRes, vec2(1.0));
        vec2 halfPx = 1.0 / halfSize;
        vec2 f = fragTexCoord * halfSize - 0.5;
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
        finalColor = vec4(baseCol * rtVal.a + rtVal.rgb * 2.0, 1.0);
        return;
    }

    bool halfPass = (u_pass == 1);
    bool fullRT = (u_rtFull != 0);
    vec3 baseCol = (!halfPass && u_fxaa != 0) ? sampleFXAA(fragTexCoord, px) : texture(texture0, fragTexCoord).rgb;
    if (u_rayTracing == 0) {
        finalColor = halfPass ? vec4(0.0, 0.0, 0.0, 1.0) : vec4(baseCol, 1.0);
        return;
    }

    float dC = texture(u_depthTex, fragTexCoord).r;
    if (dC >= 0.9992) {
        finalColor = halfPass ? vec4(0.0, 0.0, 0.0, 1.0) : vec4(baseCol, 1.0);
        return;
    }

    // Reconstruct 3D world position and silhouette-safe geometric normal
    float dL = texture(u_depthTex, fragTexCoord - vec2(px.x, 0.0)).r;
    float dR = texture(u_depthTex, fragTexCoord + vec2(px.x, 0.0)).r;
    float dD = texture(u_depthTex, fragTexCoord - vec2(0.0, px.y)).r;
    float dU = texture(u_depthTex, fragTexCoord + vec2(0.0, px.y)).r;

    vec3 P = worldFromDepth(fragTexCoord, dC);
    float viewDist = length(u_viewPos - P);
    if (viewDist > 42.0) {
        finalColor = halfPass ? vec4(0.0, 0.0, 0.0, 1.0) : vec4(baseCol, 1.0);
        return;
    }

    vec3 dPxR = worldFromDepth(fragTexCoord + vec2(px.x, 0.0), dR) - P;
    vec3 dPxL = P - worldFromDepth(fragTexCoord - vec2(px.x, 0.0), dL);
    vec3 dPyU = worldFromDepth(fragTexCoord + vec2(0.0, px.y), dU) - P;
    vec3 dPyD = P - worldFromDepth(fragTexCoord - vec2(0.0, px.y), dD);

    float lRx = dot(dPxR, dPxR), lLx = dot(dPxL, dPxL);
    float lUy = dot(dPyU, dPyU), lDy = dot(dPyD, dPyD);
    vec3 dPx = (lRx < lLx) ? dPxR : dPxL;
    vec3 dPy = (lUy < lDy) ? dPyU : dPyD;

    float maxStepWorld = 0.075 * viewDist;
    float maxStep2 = maxStepWorld * maxStepWorld;
    if (dot(dPx, dPx) > maxStep2 || dot(dPy, dPy) > maxStep2 || dot(dPx, dPx) < 1e-10 || dot(dPy, dPy) < 1e-10) {
        finalColor = halfPass ? vec4(0.0, 0.0, 0.0, 1.0) : vec4(baseCol, 1.0);
        return;
    }

    vec3 N = normalize(cross(dPx, dPy));
    vec3 V = (u_viewPos - P) / max(viewDist, 1e-4);
    if (dot(N, V) < 0.0) N = -N;

    float jitter = ign(gl_FragCoord.xy);

    // -----------------------------------------------------------------------
    // 1. 3D Screen-Space Ray-Marched Ambient Occlusion & Indirect GI Bounce
    // -----------------------------------------------------------------------
    vec3 upVec = abs(N.y) < 0.95 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0);
    vec3 T = normalize(cross(upVec, N));
    vec3 B = cross(N, T);
    float ang = jitter * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    vec3 Trot = T * ca + B * sa;
    vec3 Brot = -T * sa + B * ca;
    vec4 cT = u_vp * vec4(Trot, 0.0);
    vec4 cB = u_vp * vec4(Brot, 0.0);
    vec4 cN = u_vp * vec4(N, 0.0);

    vec4 clipOrigin = u_vp * vec4(P + N * 0.02, 1.0);
    float occ = 0.0;
    vec3 giBounce = vec3(0.0);
    bool ultraRT = (fullRT && u_quality >= 3);
    float radScale = clamp(viewDist * 0.14, 0.6, 1.8);
    int aoN = ultraRT ? 8 : (fullRT ? 6 : 4);
    for (int i = 0; i < 8; ++i) {
        if (i >= aoN) break;
        vec3 h = HEMI_DIRS[i];
        float rad = ultraRT
                  ? ((0.10 + 0.055 * float(i < 6 ? i : i - 5) + (i < 6 ? 0.0 : 0.027)) * radScale)
                  : ((0.10 + 0.065 * float(i)) * radScale);

        vec4 clip = clipOrigin + (cT * h.x + cB * h.y + cN * h.z) * rad;
        if (clip.w <= 0.05) continue;
        vec3 ndc = clip.xyz / clip.w;
        vec2 uv = ndc.xy * 0.5 + 0.5;
        if (uv.x < 0.005 || uv.x > 0.995 || uv.y < 0.005 || uv.y > 0.995) continue;

        float rayZ = ndc.z * 0.5 + 0.5;
        float sceneZ = texture(u_depthTex, uv).r;
        if (sceneZ < 0.9992 && rayZ > sceneZ) {
            vec3 occP = worldFromDepth(uv, sceneZ);
            vec3 toOcc = occP - P;
            float dist2 = dot(toOcc, toOcc);
            float heightAbove = dot(toOcc, N);
            if (heightAbove > 0.035 && dist2 > 0.0009 && dist2 < 0.5625) {
                float dist = sqrt(dist2);
                float w = (1.0 - smoothstep(0.05, 0.75, dist)) * smoothstep(0.035, 0.10, heightAbove);
                occ += w;
                vec3 sCol = texture(texture0, uv).rgb;
                float sPeak = max(sCol.r, max(sCol.g, sCol.b));
                float sSat = sPeak - min(sCol.r, min(sCol.g, sCol.b));
                float emBoost = 1.0 + 2.1 * smoothstep(0.42, 0.90, sPeak) * smoothstep(0.18, 0.62, sSat);
                giBounce += sCol * w * emBoost;
            }
        }
    }
    float invAO = 1.0 / float(aoN);
    float aoFactor = 1.0 - clamp((occ * invAO) * 0.42, 0.0, 0.28);

    // -----------------------------------------------------------------------
    // 2. 3D Screen-Space Ray-Marched Contact Shadows toward Spotlight
    //    Uses projective linearity: clip(P + L*t) == c0 + dc * t (0 loop matmuls)
    // -----------------------------------------------------------------------
    vec3 L = normalize(u_lightPos - P);
    float contactShadow = 0.0;
    if ((fullRT || viewDist < 26.0) && dot(N, L) > 0.08) {
        float cShadowFade = fullRT ? 1.0 : 1.0 - smoothstep(20.0, 26.0, viewDist);
        vec4 cS0 = clipOrigin;
        vec4 cSd = u_vp * vec4(L, 0.0);
        int csN = ultraRT ? 6 : (fullRT ? 5 : 4);
        float csStep = ultraRT ? 0.090 : (fullRT ? 0.105 : 0.135);
        for (int i = 1; i <= 6; ++i) {
            if (i > csN) break;
            float tS = (float(i) + jitter * 0.5 - 0.25) * csStep;
            vec4 clip = cS0 + cSd * tS;
            if (clip.w <= 0.05) break;
            vec3 ndc = clip.xyz / clip.w;
            vec2 uv = ndc.xy * 0.5 + 0.5;
            if (uv.x < 0.005 || uv.x > 0.995 || uv.y < 0.005 || uv.y > 0.995) break;
            float rayZ = ndc.z * 0.5 + 0.5;
            float sceneZ = texture(u_depthTex, uv).r;
            if (sceneZ < 0.9992 && rayZ > sceneZ) {
                vec3 occP = worldFromDepth(uv, sceneZ);
                vec3 rayP = P + N * 0.02 + L * tS;
                float thick = length(rayP - occP);
                if (dot(occP - P, N) > 0.04 && thick < 0.14) {
                    contactShadow = max(contactShadow, (1.0 - float(i - 1) / float(csN)) * 0.24 * cShadowFade);
                }
            }
        }
    }

    // -----------------------------------------------------------------------
    // 3. 3D Screen-Space Ray-Marched Reflections (SSR) with Binary Refinement
    //    Linear clip-space interpolation eliminates all 33 loop matrix multiplies.
    // -----------------------------------------------------------------------
    // Smooth transition on undulating hill slopes (no hard binary N.y > 0.78 reflection step!)
    float horizFactor = smoothstep(0.68, 0.88, N.y);
    vec3 Nrefl = normalize(mix(N, vec3(0.0, 1.0, 0.0), 0.55 * horizFactor));
    vec3 R = reflect(-V, Nrefl);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = 0.04 + 0.96 * pow(1.0 - NdotV, 4.0);
    float reflStrength = mix(
        clamp(0.06 + 0.44 * fresnel, 0.0, 0.48),
        clamp(0.20 + 0.42 * fresnel, 0.0, 0.58),
        horizFactor
    );
    if (!fullRT) reflStrength *= 1.0 - smoothstep(20.0, 28.0, viewDist);

    vec3 ssrCol = vec3(0.0);
    float ssrWeight = 0.0;
    float ssrEmissive = 0.0;

    if (((fullRT && viewDist < 42.0) || (viewDist < 28.0 && reflStrength > 0.01)) && dot(R, Nrefl) > 0.04 && R.y > -0.35) {
        vec3 startP = P + N * 0.025;
        vec4 cR0 = u_vp * vec4(startP, 1.0);
        vec4 cRd = u_vp * vec4(R, 0.0);
        float stepSize = ultraRT ? 0.052 : (fullRT ? 0.055 : 0.085);
        float t = 0.04 + jitter * stepSize;
        float tPrev = 0.02;
        int maxSteps = ultraRT ? 32 : (fullRT ? 24 : 14);
        int maxBin = ultraRT ? 6 : (fullRT ? 5 : 3);
        float stepGrow = ultraRT ? 1.082 : (fullRT ? 1.095 : 1.145);

        for (int i = 0; i < 32; ++i) {
            if (i >= maxSteps) break;
            vec4 clip = cR0 + cRd * t;
            if (clip.w <= 0.05) break;
            vec3 ndc = clip.xyz / clip.w;
            vec2 uv = ndc.xy * 0.5 + 0.5;
            if (uv.x < 0.01 || uv.x > 0.99 || uv.y < 0.01 || uv.y > 0.99) break;

            float rayZ = ndc.z * 0.5 + 0.5;
            float sceneZ = texture(u_depthTex, uv).r;
            if (sceneZ < 0.9992 && rayZ > sceneZ) {
                vec3 sceneP = worldFromDepth(uv, sceneZ);
                float abovePlane = dot(sceneP - P, N);
                vec3 rayP = startP + R * t;
                float distToHit = length(rayP - sceneP);
                float maxThick = 0.42 + t * 0.055;
                if (abovePlane > 0.04 && distToHit < maxThick) {
                    float tA = tPrev, tB = t;
                    vec2 bestUV = uv;
                    for (int b = 0; b < 6; ++b) {
                        if (b >= maxBin) break;
                        float tMid = 0.5 * (tA + tB);
                        vec4 cMid = cR0 + cRd * tMid;
                        vec3 nMid = cMid.xyz / max(cMid.w, 1e-5);
                        vec2 uvMid = nMid.xy * 0.5 + 0.5;
                        float zMid = nMid.z * 0.5 + 0.5;
                        float sMid = texture(u_depthTex, uvMid).r;
                        if (zMid > sMid) {
                            tB = tMid;
                            bestUV = uvMid;
                        } else {
                            tA = tMid;
                        }
                    }
                    float tHit = 0.5 * (tA + tB);
                    vec2 edge = smoothstep(vec2(0.01), vec2(0.09), bestUV)
                              * (1.0 - smoothstep(vec2(0.91), vec2(0.99), bestUV));
                    float edgeFade = edge.x * edge.y;
                    float distFade = exp(-tHit * 0.11);

                    if (ultraRT) {
                        vec2 blur = px * clamp(0.65 + tHit * 0.35, 0.7, 2.1);
                        vec3 c0 = texture(texture0, bestUV).rgb;
                        vec3 c1 = texture(texture0, bestUV + vec2( blur.x,  blur.y)).rgb;
                        vec3 c2 = texture(texture0, bestUV + vec2(-blur.x,  blur.y)).rgb;
                        vec3 c3 = texture(texture0, bestUV + vec2( blur.x, -blur.y)).rgb;
                        vec3 c4 = texture(texture0, bestUV + vec2(-blur.x, -blur.y)).rgb;
                        ssrCol = 0.36 * c0 + 0.16 * (c1 + c2 + c3 + c4);
                    } else {
                        ssrCol = texture(texture0, bestUV).rgb;
                    }
                    float cPeak = max(ssrCol.r, max(ssrCol.g, ssrCol.b));
                    float cSat = cPeak - min(ssrCol.r, min(ssrCol.g, ssrCol.b));
                    ssrEmissive = smoothstep(0.42, 0.90, cPeak) * smoothstep(0.18, 0.62, cSat);
                    ssrWeight = edgeFade * distFade * reflStrength;
                    break;
                }
            }
            tPrev = t;
            t += stepSize;
            stepSize *= stepGrow;
            if (t > 16.5) break;
        }
    }

    vec3 giAdd = (giBounce * invAO) * 0.12 * (0.40 + 0.60 * baseCol);
    if (halfPass) {
        float ssrW72 = ssrWeight * 0.72;
        float M = aoFactor * (1.0 - contactShadow) * (1.0 - ssrW72);
        vec3 A = giAdd * (1.0 - ssrW72) + ssrCol * (ssrW72 + ssrWeight * ssrEmissive * 0.68);
        finalColor = vec4(clamp(A * 0.5, 0.0, 1.0), clamp(M, 0.0, 1.0));
        return;
    }

    vec3 outCol = baseCol * aoFactor * (1.0 - contactShadow) + giAdd;
    if (ssrWeight > 0.001) {
        outCol = mix(outCol, ssrCol, ssrWeight * 0.72)
               + ssrCol * (ssrWeight * ssrEmissive * 0.68);
    }
    finalColor = vec4(outCol, 1.0);
}
