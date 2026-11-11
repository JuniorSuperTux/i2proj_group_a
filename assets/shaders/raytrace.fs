#version 330
// Unified 3D Screen-Space Ray-Tracing & FXAA Post-Processing Pass.
// Reconstructs exact 3D world positions and geometric normals from the hardware
// depth buffer and ray-marches reflections (SSR), contact shadows, ambient
// occlusion (SSAO), and indirect color bounce (SSGI) across all 3D geometry.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;     // Rendered 3D scene color texture
uniform sampler2D u_depthTex;   // Hardware 24-bit depth texture
uniform vec2 u_resolution;
uniform mat4 u_vp;
uniform mat4 u_invVP;
uniform vec3 u_viewPos;
uniform vec3 u_lightPos;
uniform int u_rayTracing;
uniform int u_fxaa;

float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

vec3 sampleFXAA(vec2 uv, vec2 px) {
    vec3 rgbM = texture(texture0, uv).rgb;
    vec3 rgbNW = texture(texture0, uv + vec2(-1.0, -1.0) * px).rgb;
    vec3 rgbNE = texture(texture0, uv + vec2( 1.0, -1.0) * px).rgb;
    vec3 rgbSW = texture(texture0, uv + vec2(-1.0,  1.0) * px).rgb;
    vec3 rgbSE = texture(texture0, uv + vec2( 1.0,  1.0) * px).rgb;
    float lM = luma(rgbM), lNW = luma(rgbNW), lNE = luma(rgbNE), lSW = luma(rgbSW), lSE = luma(rgbSE);
    float lMin = min(lM, min(min(lNW, lNE), min(lSW, lSE)));
    float lMax = max(lM, max(max(lNW, lNE), max(lSW, lSE)));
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

vec3 worldFromDepth(vec2 uv, float d) {
    vec4 clip = vec4(uv * 2.0 - 1.0, d * 2.0 - 1.0, 1.0);
    vec4 w = u_invVP * clip;
    return w.xyz / max(w.w, 1e-6);
}

const vec3 HEMI_DIRS[6] = vec3[6](
    vec3( 0.52,  0.38,  0.76),
    vec3(-0.61,  0.42,  0.67),
    vec3( 0.18, -0.68,  0.71),
    vec3(-0.34, -0.55,  0.76),
    vec3( 0.78, -0.15,  0.61),
    vec3(-0.22,  0.75,  0.62)
);

void main() {
    vec2 px = 1.0 / max(u_resolution, vec2(1.0));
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

    // Reconstruct 3D world position and silhouette-safe geometric normal
    float dL = texture(u_depthTex, fragTexCoord - vec2(px.x, 0.0)).r;
    float dR = texture(u_depthTex, fragTexCoord + vec2(px.x, 0.0)).r;
    float dD = texture(u_depthTex, fragTexCoord - vec2(0.0, px.y)).r;
    float dU = texture(u_depthTex, fragTexCoord + vec2(0.0, px.y)).r;

    vec3 P = worldFromDepth(fragTexCoord, dC);
    float viewDist = length(u_viewPos - P);
    if (viewDist > 42.0) {
        finalColor = vec4(baseCol, 1.0);
        return;
    }

    vec3 dPx = (abs(dR - dC) < abs(dC - dL))
             ? (worldFromDepth(fragTexCoord + vec2(px.x, 0.0), dR) - P)
             : (P - worldFromDepth(fragTexCoord - vec2(px.x, 0.0), dL));
    vec3 dPy = (abs(dU - dC) < abs(dC - dD))
             ? (worldFromDepth(fragTexCoord + vec2(0.0, px.y), dU) - P)
             : (P - worldFromDepth(fragTexCoord - vec2(0.0, px.y), dD));

    float maxStepWorld = 0.018 * viewDist;
    if (length(dPx) > maxStepWorld || length(dPy) > maxStepWorld || length(dPx) < 1e-6 || length(dPy) < 1e-6) {
        finalColor = vec4(baseCol, 1.0);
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

    float occ = 0.0;
    vec3 giBounce = vec3(0.0);
    for (int i = 0; i < 6; ++i) {
        vec3 h = HEMI_DIRS[i];
        vec2 rotXY = vec2(ca * h.x - sa * h.y, sa * h.x + ca * h.y);
        vec3 sampleDir = normalize(T * rotXY.x + B * rotXY.y + N * h.z);
        float rad = (0.10 + 0.055 * float(i)) * clamp(viewDist * 0.14, 0.6, 1.8);
        vec3 sampleP = P + N * 0.02 + sampleDir * rad;

        vec4 clip = u_vp * vec4(sampleP, 1.0);
        if (clip.w <= 0.05) continue;
        vec3 ndc = clip.xyz / clip.w;
        vec2 uv = ndc.xy * 0.5 + 0.5;
        if (uv.x < 0.005 || uv.x > 0.995 || uv.y < 0.005 || uv.y > 0.995) continue;

        float rayZ = ndc.z * 0.5 + 0.5;
        float sceneZ = texture(u_depthTex, uv).r;
        if (sceneZ < 0.9992 && rayZ > sceneZ) {
            vec3 occP = worldFromDepth(uv, sceneZ);
            vec3 toOcc = occP - P;
            float dist = length(toOcc);
            float heightAbove = dot(toOcc, N);
            if (heightAbove > 0.035 && dist > 0.03 && dist < 0.75) {
                float w = (1.0 - smoothstep(0.05, 0.75, dist)) * smoothstep(0.035, 0.10, heightAbove);
                occ += w;
                vec3 sCol = texture(texture0, uv).rgb;
                float sPeak = max(sCol.r, max(sCol.g, sCol.b));
                float sSat = sPeak - min(sCol.r, min(sCol.g, sCol.b));
                float emBoost = 1.0 + 1.8 * smoothstep(0.45, 0.90, sPeak) * smoothstep(0.20, 0.65, sSat);
                giBounce += sCol * w * emBoost;
            }
        }
    }
    float aoFactor = 1.0 - clamp((occ / 6.0) * 0.42, 0.0, 0.28);

    // -----------------------------------------------------------------------
    // 2. 3D Screen-Space Ray-Marched Contact Shadows toward Spotlight
    // -----------------------------------------------------------------------
    vec3 L = normalize(u_lightPos - P);
    float contactShadow = 0.0;
    if (dot(N, L) > 0.08) {
        for (int i = 1; i <= 5; ++i) {
            float tS = (float(i) + jitter * 0.5 - 0.25) * 0.11;
            vec3 rayP = P + N * 0.02 + L * tS;
            vec4 clip = u_vp * vec4(rayP, 1.0);
            if (clip.w <= 0.05) break;
            vec3 ndc = clip.xyz / clip.w;
            vec2 uv = ndc.xy * 0.5 + 0.5;
            if (uv.x < 0.005 || uv.x > 0.995 || uv.y < 0.005 || uv.y > 0.995) break;
            float rayZ = ndc.z * 0.5 + 0.5;
            float sceneZ = texture(u_depthTex, uv).r;
            if (sceneZ < 0.9992 && rayZ > sceneZ) {
                vec3 occP = worldFromDepth(uv, sceneZ);
                float thick = length(rayP - occP);
                if (dot(occP - P, N) > 0.04 && thick < 0.14) {
                    contactShadow = max(contactShadow, (1.0 - float(i - 1) / 5.0) * 0.22);
                }
            }
        }
    }

    // -----------------------------------------------------------------------
    // 3. 3D Screen-Space Ray-Marched Reflections (SSR) with Binary Refinement
    // -----------------------------------------------------------------------
    vec3 R = reflect(-V, N);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = 0.04 + 0.96 * pow(1.0 - NdotV, 4.0);
    bool isHorizontal = N.y > 0.78;
    float reflStrength = isHorizontal
                       ? clamp(0.24 + 0.36 * fresnel, 0.0, 0.52)
                       : clamp(0.12 + 0.28 * fresnel, 0.0, 0.36);

    vec3 ssrCol = vec3(0.0);
    float ssrWeight = 0.0;
    float ssrEmissive = 0.0;

    if (dot(R, N) > 0.04 && R.y > -0.30) {
        vec3 startP = P + N * 0.025;
        float t = 0.06 + jitter * 0.04;
        float stepSize = 0.10;
        float tPrev = t;

        for (int i = 0; i < 26; ++i) {
            vec3 rayP = startP + R * t;
            vec4 clip = u_vp * vec4(rayP, 1.0);
            if (clip.w <= 0.05) break;
            vec3 ndc = clip.xyz / clip.w;
            vec2 uv = ndc.xy * 0.5 + 0.5;
            if (uv.x < 0.01 || uv.x > 0.99 || uv.y < 0.01 || uv.y > 0.99) break;

            float rayZ = ndc.z * 0.5 + 0.5;
            float sceneZ = texture(u_depthTex, uv).r;
            if (sceneZ < 0.9992 && rayZ > sceneZ) {
                vec3 sceneP = worldFromDepth(uv, sceneZ);
                float abovePlane = dot(sceneP - P, N);
                float distToHit = length(rayP - sceneP);
                float maxThick = 0.44 + t * 0.06;
                if (abovePlane > 0.05 && distToHit < maxThick) {
                    // 5-step binary search refinement between tPrev and t
                    float tA = tPrev, tB = t;
                    vec2 bestUV = uv;
                    for (int b = 0; b < 5; ++b) {
                        float tMid = 0.5 * (tA + tB);
                        vec4 cMid = u_vp * vec4(startP + R * tMid, 1.0);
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
                    float distFade = exp(-tHit * 0.14);

                    // 3-tap micro-gloss kernel for smooth lacquer/metal reflection
                    vec2 blur = px * clamp(tHit * 0.45, 0.5, 2.0);
                    vec3 c0 = texture(texture0, bestUV).rgb;
                    vec3 c1 = texture(texture0, bestUV + vec2(blur.x, 0.0)).rgb;
                    vec3 c2 = texture(texture0, bestUV - vec2(blur.x, 0.0)).rgb;
                    ssrCol = 0.5 * c0 + 0.25 * (c1 + c2);
                    float cPeak = max(ssrCol.r, max(ssrCol.g, ssrCol.b));
                    float cSat = cPeak - min(ssrCol.r, min(ssrCol.g, ssrCol.b));
                    ssrEmissive = smoothstep(0.45, 0.92, cPeak) * smoothstep(0.22, 0.65, cSat);
                    ssrWeight = edgeFade * distFade * reflStrength;
                    break;
                }
            }
            tPrev = t;
            t += stepSize;
            stepSize *= 1.10;
            if (t > 14.5) break;
        }
    }

    vec3 outCol = baseCol * aoFactor * (1.0 - contactShadow);
    outCol += (giBounce / 6.0) * 0.11 * (0.40 + 0.60 * baseCol);
    if (ssrWeight > 0.001) {
        outCol = mix(outCol, ssrCol, ssrWeight * 0.58)
               + ssrCol * (ssrWeight * (0.52 + 0.65 * ssrEmissive));
    }

    finalColor = vec4(outCol, 1.0);
}
