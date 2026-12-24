#version 330
// Ray-Marched 3D Volumetric Pyroclastic Fireball & Atomic Mushroom Cloud Shader.
//   u_mode == 0: Towering Atomic Bomb Mushroom Cloud (deeply sculpted cauliflower ash billows,
//                blazing blackbody nuclear fire fissures & glowing underside, pinched convective
//                suction stem, wide ground base-surge skirt, and delicate Wilson vapor collars)
//   u_mode == 1: Fierce RPG / Shell Pyroclastic Fireball (billowing fiery blast + dark smoke mantle)
in vec2 fragTexCoord;
in vec4 fragColor;

out vec4 finalColor;

uniform float u_time;
uniform float u_progress;   // 0..1 expansion phase
uniform float u_fade;       // 1..0 lifetime fade
uniform int u_mode;         // 0 = atomic mushroom cloud, 1 = RPG blast fireball
uniform int u_quality;
uniform int u_hdrMode;

float hash3(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.x + p.y) * p.z);
}

float noise3d(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(hash3(i), hash3(i + vec3(1, 0, 0)), f.x),
                  mix(hash3(i + vec3(0, 1, 0)), hash3(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(hash3(i + vec3(0, 0, 1)), hash3(i + vec3(1, 0, 1)), f.x),
                  mix(hash3(i + vec3(0, 1, 1)), hash3(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
}

float fbm2(vec3 p) {
    float v = 0.58 * noise3d(p);
    p = p * 2.03 + vec3(1.7, -2.3, 1.1);
    v += 0.30 * noise3d(p);
    return v * 1.136;
}

float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}

float sdTorus(vec3 p, vec2 t) {
    vec2 q = vec2(length(p.xz) - t.x, p.y);
    return length(q) - t.y;
}

// Atomic bomb mushroom cloud in normalized space [-1, 1]^3 (y = -0.92 is ground)
float sdAtomicCloud(vec3 p, float prog, out float heatOut, out float vaporOut, out float lobeOut) {
    float rise = clamp(prog, 0.0, 1.0);
    float riseEase = 1.0 - pow(1.0 - rise, 2.1);

    // 1. Wide rolling ground base-surge dust skirt hugging the floor
    vec3 pSurge = p - vec3(0.0, -0.82, 0.0);
    float surgeR = 0.22 + 0.54 * riseEase;
    float dSurge = sdTorus(pSurge * vec3(1.0, 2.4, 1.0), vec2(surgeR * 0.78, 0.14 + 0.07 * riseEase)) * 0.50;
    float dFoot = length((p - vec3(0.0, -0.76, 0.0)) / vec3(1.35, 0.72, 1.35)) - (0.26 + 0.12 * (1.0 - riseEase * 0.4));
    float dBase = smin(dSurge, dFoot, 0.14);

    // 2. Tall pinched convective suction stem (flared at base, slim waist, flaring into cap)
    float stemTop = -0.48 + 0.88 * riseEase;
    float clampedY = clamp(p.y, -0.82, stemTop);
    float uStem = clamp((clampedY + 0.82) / max(stemTop + 0.82, 0.05), 0.0, 1.0);
    float stemR = mix(0.24, 0.095, smoothstep(0.0, 0.48, uStem));
    stemR = mix(stemR, 0.16, smoothstep(0.74, 1.0, uStem));
    stemR *= (0.72 + 0.28 * riseEase);
    float dStem = length(p - vec3(0.0, clampedY, 0.0)) - stemR;

    // 3. Classic overhanging cauliflower mushroom cap + rolling toroidal rim
    vec3 pCapC = p - vec3(0.0, stemTop + 0.14 * riseEase, 0.0);
    float capR = 0.24 + 0.42 * riseEase;
    // Wide slightly flattened domed crown
    float dCrown = (length(pCapC / vec3(1.42, 0.72, 1.42)) - capR) * 0.68;
    // Bulging toroidal underside curl (classic rolling nuclear vortex)
    float dTorus = sdTorus(pCapC - vec3(0.0, -0.10 * riseEase, 0.0),
                           vec2(capR * 0.90, 0.15 + 0.11 * riseEase));
    float dCap = smin(dCrown, dTorus, 0.14);

    float d = smin(dBase, dStem, 0.12);
    d = smin(d, dCap, 0.15);

    // 4. Delicate wispy Wilson condensation vapor skirt around the stem (only evaluate noise inside band)
    float collarY = mix(-0.34, 0.02, riseEase);
    float collarR = 0.30 + 0.28 * riseEase;
    float dCollar = sdTorus((p - vec3(0.0, collarY, 0.0)) * vec3(1.0, 4.2, 1.0), vec2(collarR, 0.055)) * 0.36;
    vaporOut = 0.0;
    if (u_quality > 0 && dCollar < 0.055 && rise > 0.12) {
        float vNoise = fbm2(p * 5.2 + vec3(u_time * 0.4, 0.0, -u_time * 0.3));
        vaporOut = smoothstep(0.05, -0.02, dCollar) * smoothstep(0.28, 0.72, vNoise)
                 * smoothstep(0.12, 0.40, rise) * smoothstep(0.0, 0.45, u_fade);
    }

    // Empty-space skip: outside the maximum billow displacement band, avoid all 3D noise evaluations!
    if (d > 0.24) {
        lobeOut = 0.5;
        heatOut = 0.0;
        return d - 0.16;
    }

    // Deep billowing cauliflower lobes (quality-scaled octaves)
    vec3 adv = p * 3.4 - vec3(0.0, u_time * 1.45, 0.0);
    float bigLobes = (u_quality > 0) ? fbm2(adv) : noise3d(adv);
    float fineFolds = (u_quality >= 2 && d < 0.12) ? noise3d(adv * 2.35 + vec3(2.9, -u_time * 1.1, 1.7)) : 0.5;
    float billow = (bigLobes - 0.46) * 0.28 + (fineFolds - 0.5) * 0.10;
    lobeOut = clamp(bigLobes * 0.75 + fineFolds * 0.25, 0.0, 1.0);
    float dFinal = d - billow;

    // Internal incandescent nuclear fire: blazing inside deep fissures, underside of cap, and stem core
    float deepCore = clamp(1.0 - (d + 0.16) * 2.8, 0.0, 1.0);
    float underCap = smoothstep(stemTop + 0.18, stemTop - 0.06, p.y) * smoothstep(stemTop - 0.28, stemTop - 0.02, p.y);
    float stemGlow = exp(-dot(p.xz, p.xz) / max(stemR * stemR * 1.15, 0.01)) * smoothstep(stemTop + 0.12, -0.82, p.y);
    // Cracks between dark cauliflower lobes glow white-orange hot!
    float crackGlow = smoothstep(0.62, 0.28, bigLobes);
    float cool = mix(1.0, 0.34, smoothstep(0.20, 1.0, 1.0 - u_fade));
    heatOut = clamp((deepCore * 0.52 + underCap * 0.60 + stemGlow * 0.56 + crackGlow * 0.42 * deepCore) * cool, 0.0, 1.0);
    heatOut = mix(1.0, heatOut, smoothstep(0.0, 0.22, rise));
    return dFinal;
}

// Jagged, multi-lobe turbulent RPG detonation fire-plume (non-spherical, deeply emissive)
float sdBlastBall(vec3 p, float prog, out float heatOut, out float lobeOut) {
    float expn = 1.0 - pow(1.0 - clamp(prog, 0.0, 1.0), 2.1);
    vec3 q = p - vec3(0.0, -0.34 + 0.30 * expn, 0.0);

    // 1. Wide horizontal shock-plume base hugging the detonation plane
    vec3 qBase = q - vec3(0.0, -0.14, 0.0);
    float dSkirt = length(qBase / vec3(1.45, 0.42, 1.45)) - (0.20 + 0.34 * expn);

    // 2. Asymmetric fiery jets shooting upward and diagonally outward (breaks spherical look!)
    float spread = 0.16 + 0.42 * expn;
    vec3 j1 = (q - vec3(0.02, 0.24 * expn, 0.0)) / vec3(0.62, 1.38, 0.62);
    vec3 j2 = (q - vec3(spread * 0.72, spread * 0.58, 0.10)) / vec3(0.75, 0.95, 0.75);
    vec3 j3 = (q - vec3(-spread * 0.78, spread * 0.44, -0.08)) / vec3(0.82, 0.85, 0.75);
    vec3 j4 = (q - vec3(spread * 0.32, spread * 0.96, -0.12)) / vec3(0.55, 1.05, 0.58);
    vec3 j5 = (q - vec3(-spread * 0.38, spread * 0.88, 0.14)) / vec3(0.58, 0.98, 0.58);

    float d = smin(dSkirt, length(j1) - (0.18 + 0.22 * expn), 0.16);
    d = smin(d, length(j2) - (0.12 + 0.16 * expn), 0.15);
    d = smin(d, length(j3) - (0.12 + 0.16 * expn), 0.15);
    d = smin(d, length(j4) - (0.10 + 0.14 * expn), 0.14);
    d = smin(d, length(j5) - (0.10 + 0.14 * expn), 0.14);

    if (d > 0.34) {
        lobeOut = 0.5;
        heatOut = 0.0;
        return d - 0.24;
    }

    // 3. Deep multi-octave upward-advected turbulent flame tendrils carving torn voids
    vec3 adv = p * 3.1 - vec3(0.0, u_time * 3.8 + expn * 1.6, 0.0);
    float nBig = (u_quality > 0) ? fbm2(adv) : noise3d(adv);
    float nFine = (u_quality >= 2 && d < 0.20) ? noise3d(adv * 2.45 + vec3(3.1, -u_time * 2.5, -1.9)) : 0.5;
    float turb = nBig * 0.65 + nFine * 0.35;
    lobeOut = turb;

    // Strong turbulent carving tears the outer silhouette into ragged wispy tongues of fire
    float erode = mix(0.30, 0.56, expn);
    float dFinal = d - (turb - 0.48) * 0.52 + (0.42 - nFine) * erode * 0.45;

    // Rich fiery temperature gradient: incandescent yellow-white core fading to deep orange-red flame tongues
    float core = clamp(1.0 - (d + 0.06) * 2.5, 0.0, 1.0);
    float cool = mix(1.0, 0.24, smoothstep(0.16, 0.95, prog));
    heatOut = clamp((core * 0.78 + turb * 0.34) * cool, 0.0, 1.0);
    heatOut = mix(0.95, heatOut, smoothstep(0.0, 0.14, prog));
    return dFinal;
}

vec3 blackbody(float temp) {
    vec3 c = mix(vec3(0.14, 0.03, 0.01), vec3(0.95, 0.18, 0.02), smoothstep(0.05, 0.40, temp));
    c = mix(c, vec3(1.0, 0.58, 0.09), smoothstep(0.36, 0.72, temp));
    c = mix(c, vec3(1.0, 0.94, 0.76), smoothstep(0.70, 0.98, temp));
    return c;
}

void main() {
    vec2 uv = (fragTexCoord - 0.5) * 2.0;
    float uvLen = length(uv);
    if (uvLen > 0.995) discard;

    // fragTexCoord.y = 0 at billboard bottom, 1 at top -> +uv.y is world +Y (up)
    vec3 ro = vec3(uv.x, uv.y, -1.65);
    vec3 rd = normalize(vec3(uv.x * 0.14, uv.y * 0.14, 1.0));

    // Start marching right at the bounding sphere entry to skip empty air in front of the cloud
    float sphereHalf = sqrt(max(0.0, 1.18 - uvLen * uvLen));
    float t = max(0.32, 1.65 - sphereHalf);
    float tMax = min(2.95, 1.65 + sphereHalf);
    int maxSteps = (u_quality >= 3) ? 14 : ((u_quality == 2) ? 11 : ((u_quality == 1) ? 9 : 6));
    float stepScale = 14.0 / float(maxSteps);
    vec3 accumCol = vec3(0.0);
    float trans = 1.0;

    vec3 sunDir = normalize(vec3(-0.45, 0.80, -0.40));

    for (int i = 0; i < 14; ++i) {
        if (i >= maxSteps) break;
        vec3 p = ro + rd * t;
        float heat = 0.0;
        float vapor = 0.0;
        float lobe = 0.5;
        float sd = (u_mode == 0) ? sdAtomicCloud(p, u_progress, heat, vapor, lobe)
                                 : sdBlastBall(p, u_progress, heat, lobe);

        if (vapor > 0.02 && u_mode == 0) {
            float va = vapor * 0.32;
            vec3 vCol = vec3(0.88, 0.92, 0.98);
            accumCol += trans * vCol * va;
            trans *= (1.0 - va * 0.65);
        }

        if (sd < 0.045) {
            float dens = clamp((-sd + 0.045) * 5.8, 0.0, 1.0);
            float litH = clamp(dot(normalize(p + vec3(0.0, 0.15, 0.0)), sunDir) * 0.5 + 0.5, 0.0, 1.0);
            float heightGrad = clamp((p.y + 0.85) * 0.62, 0.0, 1.0);
            // Rich dark charcoal/ash for atomic mushroom (u_mode==0); rich fiery orange-crimson wisps for RPG blast (u_mode==1)
            vec3 ashDark = (u_mode == 0) ? vec3(0.05, 0.042, 0.046) : vec3(0.24, 0.05, 0.015);
            vec3 ashWarm = (u_mode == 0) ? vec3(0.36, 0.24, 0.19) : vec3(0.92, 0.28, 0.04);
            vec3 smokeCol = mix(ashDark, ashWarm, clamp(litH * 0.55 * lobe + (1.0 - heightGrad) * 0.30, 0.0, 1.0));

            // Incandescent blackbody fire shining through crevices & fiery tendrils (vivid orange-gold without white clipping)
            float fireMask = (u_mode == 0) ? smoothstep(0.32, 0.84, heat) : smoothstep(0.22, 0.72, heat);
            vec3 fireCol = blackbody(heat) * ((u_mode == 0) ? (1.25 + 2.8 * pow(heat, 2.2))
                                                            : (1.15 + 1.55 * pow(heat, 2.0)));
            vec3 voxelCol = mix(smokeCol, fireCol, fireMask);

            float stepAlpha = 1.0 - exp(-dens * (u_mode == 0 ? 1.55 : 0.72) * stepScale);
            accumCol += trans * voxelCol * stepAlpha;
            trans *= (1.0 - stepAlpha * (u_mode == 0 ? 0.94 : 0.78));
            if (trans < 0.025) break;
        }
        t += ((sd > 0.14) ? max(0.13, sd * 0.76) : max(0.082, sd * 0.54 + 0.062)) * stepScale;
        if (t > tMax) break;
    }

    float radialFade = 1.0 - smoothstep(0.84, 1.0, uvLen);
    float boxFade = (1.0 - smoothstep(0.82, 0.99, abs(uv.x))) * (1.0 - smoothstep(0.84, 0.99, abs(uv.y)));
    float edgeFade = radialFade * boxFade;
    float alpha = clamp((1.0 - trans) * u_fade * edgeFade, 0.0, 1.0);
    if (alpha < 0.01) discard;
    vec3 outRgb = accumCol / max(1.0 - trans, 0.08);
    if (u_hdrMode == 0) {
        outRgb = outRgb / (vec3(1.0) + max(outRgb - vec3(0.80), vec3(0.0)) * 0.42);
    }
    finalColor = vec4(outRgb, alpha);
}
