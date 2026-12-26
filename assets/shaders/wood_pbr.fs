#version 330
// Wood PBR, PCSS Shadow & Analytic SDF Ray-Marched Reflection/Shadow Shader
// (CLAUDE.md Section 9.1).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform sampler2D u_albedoMap;   // Wood grain texture
uniform sampler2D u_overlayMap;  // Inlay: board lines / piece glyph (rgb + coverage)
uniform sampler2D u_normalMap;   // Wood normal map
uniform sampler2D u_shadowMap;   // Spotlight depth texture

uniform vec3 u_spotlightPos;     // above grid centre, y = 14 (or 22 in arena)
uniform vec3 u_spotlightDir;
uniform float u_cosInner;        // cos(25 deg)
uniform float u_cosOuter;        // cos(42 deg)
uniform vec3 u_lightColor;       // warm sunlight
uniform vec3 u_bounceColor;      // cool aquatic reflection
uniform int u_isDirectional;     // 1 = cinematic directional key sun + hemisphere fill + rim
uniform vec3 u_sunDir;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform float u_rimStrength;
uniform float u_sunIntensity;
uniform float u_time;
uniform vec3 u_causticColor;
uniform float u_causticStrength;
uniform float u_boardRimStrength; // >0: subtle Red crimson-gold / Black cyan-jade territory rim glow
uniform float u_boardFocusStrength; // >0: overhead hero spotlight focus illuminating the chessboard plateaus & pieces
uniform int u_hdrMode;
uniform int u_quality;
uniform vec3 u_viewPos;
uniform vec3 u_tintColor;        // red lacquer / dark walnut tint
uniform vec2 u_uvScale;
uniform vec2 u_uvOffset;
uniform float u_overlayEmissive;
uniform float u_neon;           // (30) Dragon piece: the glyph inlay glows like a neon tube
uniform vec3 u_emissive;
uniform float u_alpha;
uniform int u_rayTracing;

// Analytic SDF scene primitives for board piece / wall reflections, soft shadows & AO:
// u_discs[i]   = (cx, base_y, cz, signed_radius)  (+r = Red rosewood/gold, -r = Black ebony/cyan)
// u_boxMin[i]  = (x0, y0, z0, 0.0), u_boxMax[i] = (x1, y1, z1, side_sign)
uniform vec4 u_discs[32];
uniform int u_discCount;
uniform vec4 u_boxMin[12];
uniform vec4 u_boxMax[12];
uniform int u_boxCount;

// Dynamic combat flash light (clash sparks / muzzle / explosions)
uniform vec3 u_flashPos;
uniform vec3 u_flashColor;
uniform float u_flashIntensity;

// Fighter gel capsules in the 3D combat arena (reflected on wood floor & walls/pillars)
uniform vec3 u_gelBase[2];
uniform vec3 u_gelTop[2];
uniform vec3 u_gelColor[2];
uniform int u_gelCount;

// Glowing board emitters: selected piece(s), available move position dots & capture rings
// u_emitPos[i] = (x, y, z, radius), u_emitCol[i] = (r, g, b, intensity)
uniform vec4 u_emitPos[32];
uniform vec4 u_emitCol[32];
uniform int u_emitCount;

// Decorative corner shrine lanterns casting real light pools, lacquer reflections & soft shadows onto the board
// u_boardLightPos[i] = (x, y, z, radius), u_boardLightCol[i] = (r, g, b, intensity)
uniform vec4 u_boardLightPos[8];
uniform vec4 u_boardLightCol[8];
uniform int u_boardLightCount;
uniform float u_boardLightBoost;

// Sea rainfall shallow-puddle water film & expanding concentric raindrop ripples (0 = dry, 1 = Sea rain)
uniform float u_rainStrength;
uniform float u_lightning;

// Sky dynamic board snow accumulation & piece-carved trails (0 = clear, 1 = Sky winter snow)
uniform sampler2D u_snowMap;
uniform float u_snowStrength;
uniform vec4 u_snowBounds;       // (x0, z0, inv_w, inv_h) mapping world XZ to u_snowMap UV

const vec2 POISSON[8] = vec2[8](
    vec2(-0.326, -0.406), vec2(-0.840,  0.074), vec2(-0.203,  0.621), vec2( 0.962, -0.195),
    vec2( 0.473, -0.480), vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2(-0.792, -0.598)
);

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

float CalculateShadowPCF(vec3 projCoords, float bias, vec2 texelSize) {
    if (u_quality <= 0) {
        return projCoords.z - bias > texture(u_shadowMap, projCoords.xy).r ? 1.0 : 0.0;
    }
    if (u_quality == 1) {
        float s = 0.0;
        s += projCoords.z - bias > texture(u_shadowMap, projCoords.xy + vec2(-0.5, -0.5) * texelSize).r ? 1.0 : 0.0;
        s += projCoords.z - bias > texture(u_shadowMap, projCoords.xy + vec2( 0.5, -0.5) * texelSize).r ? 1.0 : 0.0;
        s += projCoords.z - bias > texture(u_shadowMap, projCoords.xy + vec2(-0.5,  0.5) * texelSize).r ? 1.0 : 0.0;
        s += projCoords.z - bias > texture(u_shadowMap, projCoords.xy + vec2( 0.5,  0.5) * texelSize).r ? 1.0 : 0.0;
        return s * 0.25;
    }
    float shadow = 0.0;
    for (int x = -1; x <= 1; ++x) {
        for (int y = -1; y <= 1; ++y) {
            float pcfDepth = texture(u_shadowMap, projCoords.xy + vec2(x, y) * texelSize).r;
            shadow += projCoords.z - bias > pcfDepth ? 1.0 : 0.0;
        }
    }
    return shadow / 9.0;
}

float CalculateShadow(vec4 fragPosLS, vec3 N, vec3 L) {
    vec3 projCoords = fragPosLS.xyz / fragPosLS.w;
    projCoords = projCoords * 0.5 + 0.5;
    if (projCoords.z > 1.0) return 0.0;
    if (projCoords.x < 0.0 || projCoords.x > 1.0 || projCoords.y < 0.0 || projCoords.y > 1.0) return 0.0;

    float currentDepth = projCoords.z;
    float bias = max(0.0012 * (1.0 - dot(N, L)), 0.00035);
    vec2 texelSize = 1.0 / vec2(textureSize(u_shadowMap, 0));

    if (u_rayTracing == 0 || u_quality < 2) {
        return CalculateShadowPCF(projCoords, bias, texelSize);
    }

    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    float ca = cos(ang), sa = sin(ang);
    mat2 rot = mat2(ca, -sa, sa, ca);

    if (u_quality == 2) {
        float shadow = 0.0;
        for (int i = 0; i < 4; ++i) {
            vec2 off = rot * POISSON[i * 2] * texelSize * 1.45;
            float pcfDepth = texture(u_shadowMap, projCoords.xy + off).r;
            shadow += currentDepth - bias > pcfDepth ? 1.0 : 0.0;
        }
        return shadow * 0.25;
    }

    float blockerSum = 0.0;
    int blockers = 0;
    for (int i = 0; i < 4; ++i) {
        vec2 off = rot * POISSON[i * 2] * texelSize * 2.2;
        float d = texture(u_shadowMap, projCoords.xy + off).r;
        if (currentDepth - bias > d) {
            blockerSum += d;
            blockers++;
        }
    }
    if (blockers == 0) return 0.0;

    float avgBlocker = blockerSum / float(blockers);
    float penumbra = clamp((currentDepth - avgBlocker) * 35.0 / max(avgBlocker, 0.05), 0.65, 2.6);

    float shadow = 0.0;
    for (int i = 0; i < 8; ++i) {
        vec2 off = rot * POISSON[i] * texelSize * penumbra;
        float pcfDepth = texture(u_shadowMap, projCoords.xy + off).r;
        shadow += currentDepth - bias > pcfDepth ? 1.0 : 0.0;
    }
    return shadow / 8.0;
}

float sdPieceDisc(vec3 p, vec3 c, float r) {
    float h = r * (0.24 / 0.42);
    float bev = min(0.06, h * 0.3);
    vec2 d = vec2(length(p.xz - c.xz) - (r - bev), abs(p.y - (c.y + h * 0.5)) - (h * 0.5 - bev));
    return min(max(d.x, d.y), 0.0) + length(max(d, 0.0)) - bev;
}

float sdBox3(vec3 p, vec3 bmin, vec3 bmax) {
    vec3 c = (bmin + bmax) * 0.5;
    vec3 e = (bmax - bmin) * 0.5;
    vec3 q = abs(p - c) - e;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0);
}

// Clean, exact SDF piece/wall reflections, soft shadows & AO (no milky sky wash or sphere blobs)
void evaluateRayMarchedEffects(
    vec3 origin, vec3 Ng, vec3 R, vec3 L,
    out float sdfShadow, out float sdfAO, out vec3 reflectedCol, out float reflHitWeight
) {
    sdfShadow = 0.0;
    sdfAO = 1.0;
    reflectedCol = vec3(0.0);
    reflHitWeight = 0.0;

    if (u_rayTracing == 0 || (u_discCount + u_boxCount == 0)) return;

    float minShadowRes = 1.0;
    float aoOcc = 0.0;
    float minCone = 1e5;
    int bestMat = 0;      // 1 = Red wood, 2 = Black wood
    float bestT = 7.0;
    vec3 bestN = vec3(0.0, 1.0, 0.0);
    vec3 bestHitP = origin;

    vec3 pAO = origin + Ng * 0.08;

    // 1. Evaluate 3D Xianqi piece discs (runtime-bounded so Apple Silicon's LLVM GLSL->Metal
    //    backend does not full-unroll 32x3 iterations and hang during pipeline compilation).
    float discMaxD2 = (u_quality >= 3) ? 6.0 : 4.2;
    int discN = clamp(u_discCount, 0, 32);
    for (int i = 0; i < discN; ++i) {
        vec4 dc = u_discs[i];
        float r = abs(dc.w);
        vec2 toXZ = dc.xz - origin.xz;
        float distXZ2 = dot(toXZ, toXZ);
        if (distXZ2 > discMaxD2) continue;
        if (distXZ2 < r * r * 0.96 && abs(origin.y - (dc.y + 0.12)) < 0.22) continue;

        float h = r * (0.24 / 0.42);
        vec3 center = vec3(dc.x, dc.y + h * 0.5, dc.z);

        if (distXZ2 < (r + 0.32) * (r + 0.32)) {
            float dAO = sdPieceDisc(pAO, dc.xyz, r);
            aoOcc += max(0.0, (0.12 - dAO) / 0.12) * 0.48;
        }

        vec3 oc = center - origin;
        float tL = dot(oc, L);
        if (tL > 0.02 && tL < 2.5) {
            vec3 pL = origin + L * tL;
            float dL = sdPieceDisc(pL, dc.xyz, r);
            minShadowRes = min(minShadowRes, max(0.0, 10.0 * dL / tL));
        }

        float tR = dot(oc, R);
        if (tR > 0.02 && tR < bestT + 0.5) {
            vec3 pClosest = origin + R * tR;
            if (dot(pClosest - center, pClosest - center) < (r + 0.22) * (r + 0.22)) {
                float tStart = max(0.025, tR - r * 1.05);
                float tStep = r * 0.52;
                for (int s = 0; s < 3; ++s) {
                    float ts = tStart + float(s) * tStep;
                    vec3 ps = origin + R * ts;
                    float ds = sdPieceDisc(ps, dc.xyz, r);
                    float cone = max(0.0, ds) / max(ts, 0.08);
                    if (cone < minCone) {
                        minCone = cone;
                        bestT = ts;
                        bestMat = dc.w >= 0.0 ? 1 : 2;
                        bestHitP = ps;
                        bestN = normalize(ps - center);
                    }
                }
            }
        }
    }

    // 2. Evaluate Arena Walls & Pillars (exact ray-box slab intersection + AO)
    int boxN = clamp(u_boxCount, 0, 12);
    for (int i = 0; i < boxN; ++i) {
        vec3 bmin = u_boxMin[i].xyz;
        vec3 bmax = u_boxMax[i].xyz;
        if (sdBox3(origin, bmin, bmax) < 0.03) continue;

        float dAO = sdBox3(pAO, bmin, bmax);
        if (dAO < 0.30) {
            aoOcc += max(0.0, (0.26 - dAO) / 0.26) * 0.38;
        }

        vec3 invR = 1.0 / (R + vec3(1e-6));
        vec3 t0s = (bmin - origin) * invR;
        vec3 t1s = (bmax - origin) * invR;
        vec3 tsmaller = min(t0s, t1s);
        vec3 tbigger = max(t0s, t1s);
        float tEnter = max(0.04, max(tsmaller.x, max(tsmaller.y, tsmaller.z)));
        float tExit = min(7.0, min(tbigger.x, min(tbigger.y, tbigger.z)));
        if (tEnter < tExit && tEnter < bestT) {
            vec3 ps = origin + R * tEnter;
            minCone = 0.0;
            bestT = tEnter;
            bestMat = u_boxMax[i].w >= 0.0 ? 1 : 2;
            bestHitP = ps;
            vec3 bc = (bmin + bmax) * 0.5;
            vec3 be = (bmax - bmin) * 0.5;
            vec3 rel = (ps - bc) / max(be, vec3(0.01));
            bestN = normalize(rel * rel * rel);
        }
    }

    sdfAO = clamp(1.0 - aoOcc * 0.55, 0.38, 1.0);
    sdfShadow = 1.0 - clamp(minShadowRes, 0.0, 1.0);

    if (minCone < 0.08 && bestMat > 0) {
        reflHitWeight = (1.0 - smoothstep(0.0, 0.08, minCone)) * exp(-bestT * 0.32);
        float hitDiff = max(dot(bestN, L), 0.0) * 0.75 + 0.25;
        float rimBand = smoothstep(0.16, 0.22, fract(bestHitP.y * 4.0));
        if (bestMat == 1) {
            reflectedCol = mix(vec3(0.54, 0.20, 0.12), vec3(0.95, 0.76, 0.38), rimBand * 0.55) * hitDiff * u_lightColor;
        } else {
            reflectedCol = mix(vec3(0.16, 0.12, 0.10), vec3(0.45, 0.88, 1.0), rimBand * 0.50) * hitDiff * u_lightColor;
        }
        int emitN = clamp(u_emitCount, 0, 32);
        for (int e = 0; e < emitN; ++e) {
            if (u_emitPos[e].w > 0.38 && length(bestHitP.xz - u_emitPos[e].xz) < 0.48) {
                reflectedCol += u_emitCol[e].rgb * u_emitCol[e].a * 1.45;
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Super-Shallow Puddle Raindrop Capillary Ripples (Sébastien Lagarde style
// 2x2 jittered Voronoi rings — zero cell-edge clipping, crystal-clear optics!)
// ---------------------------------------------------------------------------
vec3 _hash32(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yxz + 33.33);
    return fract((p3.xxy + p3.yzz) * p3.zyx);
}

float _wetNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = _hash32(i).x;
    float b = _hash32(i + vec2(1.0, 0.0)).x;
    float c = _hash32(i + vec2(0.0, 1.0)).x;
    float d = _hash32(i + vec2(1.0, 1.0)).x;
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

// Returns vec3(gradX, gradZ, ringEnergy) for one rotated layer of shallow-puddle concentric rings
vec3 _shallowRippleLayer(vec2 p, float t, float rate, float seedOff) {
    vec2 ps = p - 0.5;
    vec2 i0 = floor(ps);
    vec2 grad = vec2(0.0);
    float energy = 0.0;

    for (int oy = 0; oy <= 1; ++oy) {
        for (int ox = 0; ox <= 1; ++ox) {
            vec2 cell = i0 + vec2(float(ox), float(oy));
            vec3 h = _hash32(cell + vec2(seedOff, seedOff * 1.73));
            float cyc = fract(t * rate * (0.78 + 0.44 * h.z) + h.z);
            float duty = 0.62;
            if (cyc >= duty) continue;
            float u = cyc / duty;   // 0..1 normalized ripple lifetime

            // Change drop center each cycle so impacts scatter organically across the board
            float cycId = floor(t * rate * (0.78 + 0.44 * h.z) + h.z);
            vec3 hc = _hash32(cell + vec2(cycId * 19.19, cycId * 7.31 + seedOff));
            vec2 center = cell + 0.5 + (hc.xy - 0.5) * 0.54;
            vec2 d = p - center;
            float dist = length(d);
            if (dist > 0.48) continue;

            // Capillary wave deceleration: tight, crisp shallow-puddle rings (real 1-2mm water film)
            float R = pow(u, 0.76) * 0.40;
            float df = dist - R;
            float ringW = 0.036 + 0.032 * u;
            float env = exp(-(df * df) / (ringW * ringW));
            float life = smoothstep(0.0, 0.04, u) * pow(1.0 - u, 1.85);
            // Smooth radial bound fade so zero clipping ever occurs
            float boundFade = 1.0 - smoothstep(0.34, 0.46, dist);
            float amp = env * life * boundFade;
            if (amp < 0.002) continue;

            float freq = 72.0;
            float ph = df * freq;
            float s = sin(ph);
            float c = cos(ph);
            // Exact physical radial slope dh/dr -> creates bright lit crescent + dark shadow trough!
            float dhdr = amp * (c * 1.35 - (df / max(ringW, 0.01)) * s * 0.48);
            vec2 dir = (dist > 1e-4) ? (d / dist) : vec2(0.0);
            grad += dir * dhdr;
            energy += amp * clamp(c, 0.0, 1.0);

            // Tiny crisp central impact dimple during the first 10% of impact
            if (u < 0.11 && dist < 0.075) {
                float imp = (1.0 - u / 0.11) * exp(-(dist * dist) / 0.0008);
                grad -= dir * imp * 1.6;
                energy += imp * 0.85;
            }
        }
    }
    return vec3(grad, energy);
}

vec3 evaluateBoardPuddleRipples(vec2 worldXZ, float t) {
    // 1..3 irrationally rotated fine layers scaled by u_quality; looped via runtime count
    // so the ripple body is emitted once instead of inlined 3x into main().
    const vec4 RIP_ROT[3] = vec4[3](
        vec4( 0.8660,  0.5000, 1.48, 1.05),
        vec4(-0.3420,  0.9397, 2.28, 1.32),
        vec4( 0.6428, -0.7660, 3.35, 1.62)
    );
    const vec3 RIP_META[3] = vec3[3](
        vec3(11.7, 1.00, 0.95),
        vec3(37.3, 0.82, 0.75),
        vec3(73.9, 0.58, 0.50)
    );

    vec2 grad = vec2(0.0);
    float en = 0.0;
    int nLayers = clamp(u_quality + 1, 1, 3);
    for (int l = 0; l < nLayers; ++l) {
        vec4 rp = RIP_ROT[l];
        vec3 rm = RIP_META[l];
        vec2 rotXZ = vec2(rp.x * worldXZ.x + rp.y * worldXZ.y, -rp.y * worldXZ.x + rp.x * worldXZ.y);
        vec3 layer = _shallowRippleLayer(rotXZ * rp.z, t, rp.w, rm.x);
        vec2 invG = vec2(rp.x * layer.x - rp.y * layer.y, rp.y * layer.x + rp.x * layer.y);
        grad += invG * rm.y;
        en += layer.z * rm.z;
    }
    return vec3(grad, clamp(en, 0.0, 1.6));
}

void main() {
    vec2 uv = fragTexCoord * u_uvScale + u_uvOffset;
    vec3 albedo = texture(u_albedoMap, uv).rgb * u_tintColor;

    vec3 Ng = normalize(fragNormal);
    bool isPieceSurface = (fragPosition.y > 0.005) || (Ng.y < 0.985);

    // Inlay overlay only on up-facing surfaces (plateau tops, piece caps).
    vec4 ov = texture(u_overlayMap, fragTexCoord);
    float topMask = smoothstep(0.82, 0.95, Ng.y);
    float oa = ov.a * topMask;
    albedo = mix(albedo, ov.rgb, oa);

    // Sea rainfall super-shallow water film: crystal-clear optics, subtle wet-wood pore darkening,
    // and concentric capillary raindrop ripples (suppressed cleanly underneath chess pieces!)
    float rainStr = clamp(u_rainStrength, 0.0, 1.0);
    float rainBoard = rainStr * topMask * (isPieceSurface ? 0.0 : 1.0);
    float rainPiece = rainStr * (isPieceSurface ? 1.0 : 0.0);
    float shelterMask = 1.0;
    float pieceMeniscus = 0.0;
    vec3 puddleRip = vec3(0.0);
    float puddleFilm = 0.0;
    if (rainBoard > 0.005) {
        // Broad, clean, super-shallow rainwater sheet coating the whole wooden board (no muddy blotches)
        float n1 = _wetNoise(fragPosition.xz * 0.34 + vec2(3.1, 7.4));
        float n2 = _wetNoise(fragPosition.xz * 0.85 - vec2(1.7, 5.2));
        puddleFilm = mix(0.68, 1.0, smoothstep(0.18, 0.82, n1 * 0.68 + n2 * 0.32));

        // Rain cannot strike the wood directly underneath standing chess pieces; add crisp wet base meniscus
        int shelterN = clamp(u_discCount, 0, 32);
        for (int i = 0; i < shelterN; ++i) {
            vec4 dc = u_discs[i];
            if (dc.y > 0.18) continue;   // lifted/dragged piece does not shelter the board
            float dr = abs(dc.w);
            float dXZ = length(fragPosition.xz - dc.xz);
            shelterMask *= smoothstep(dr * 0.86, dr * 1.18, dXZ);
            pieceMeniscus = max(pieceMeniscus, exp(-pow((dXZ - dr * 1.04) / 0.075, 2.0)));
        }

        puddleRip = evaluateBoardPuddleRipples(fragPosition.xz, u_time);
        // Subtle physical wet-wood porosity darkening (keeps gold inlaid grid lines 100% crisp & luminous!)
        albedo = mix(albedo, albedo * vec3(0.84, 0.87, 0.91), rainBoard * (0.62 + 0.25 * puddleFilm) * (1.0 - oa));
    } else if (rainPiece > 0.005) {
        // Wet pieces: subtle rich damp rosewood/ebony darkening while preserving engraved glyphs 100%
        albedo = mix(albedo, albedo * vec3(0.89, 0.91, 0.94), rainPiece * 0.45 * (1.0 - oa));
    }

    // Sky interactive board snow: dynamic accumulating drifts + piece-carved trails & pushed ridges!
    float snowStr = clamp(u_snowStrength, 0.0, 1.0);
    float snowBoard = snowStr * topMask * (isPieceSurface ? 0.0 : 1.0);
    float snowPiece = snowStr * (isPieceSurface ? 1.0 : 0.0);
    float snowCov = 0.0;
    float snowRidgeVal = 0.5;
    vec2 snowGrad = vec2(0.0);
    if (snowBoard > 0.005) {
        vec2 sUV = (fragPosition.xz - u_snowBounds.xy) * u_snowBounds.zw;
        if (sUV.x >= 0.0 && sUV.x <= 1.0 && sUV.y >= 0.0 && sUV.y <= 1.0) {
            vec3 sData = texture(u_snowMap, sUV).rgb;
            float sDepth = sData.r;
            snowRidgeVal = sData.g;
            float sFresh = sData.b;

            // Organic powdery micro-edge breakup so snow fringes & carved tracks look soft and tactile
            float edgeNoise = _wetNoise(fragPosition.xz * 4.8 + vec2(2.1, -3.7));
            if (u_quality >= 1) {
                edgeNoise = edgeNoise * 0.65 + _wetNoise(fragPosition.xz * 12.5 - vec2(5.3, 1.9)) * 0.35;
            }
            float rawCov = smoothstep(0.08, 0.62, sDepth + (edgeNoise - 0.5) * 0.16);
            // Keep inlaid gold grid lines & palace diagonals clearly readable even through winter drifts
            float linePeek = mix(1.0, 0.28, oa);
            snowCov = clamp(rawCov * linePeek * snowBoard, 0.0, 0.88);

            // 4-tap finite-difference normal relief for carved tracks & pushed-up snowbanks (MEDIUM+)
            if (u_quality >= 1 && (snowCov > 0.03 || sFresh > 0.03)) {
                vec2 texel = 1.0 / max(vec2(textureSize(u_snowMap, 0)), vec2(1.0));
                vec2 hL = texture(u_snowMap, clamp(sUV - vec2(texel.x, 0.0), vec2(0.0), vec2(1.0))).rg;
                vec2 hR = texture(u_snowMap, clamp(sUV + vec2(texel.x, 0.0), vec2(0.0), vec2(1.0))).rg;
                vec2 hD = texture(u_snowMap, clamp(sUV - vec2(0.0, texel.y), vec2(0.0), vec2(1.0))).rg;
                vec2 hU = texture(u_snowMap, clamp(sUV + vec2(0.0, texel.y), vec2(0.0), vec2(1.0))).rg;
                float zL = hL.x * 0.85 + (hL.y - 0.5) * 0.85;
                float zR = hR.x * 0.85 + (hR.y - 0.5) * 0.85;
                float zD = hD.x * 0.85 + (hD.y - 0.5) * 0.85;
                float zU = hU.x * 0.85 + (hU.y - 0.5) * 0.85;
                snowGrad = vec2(zR - zL, zU - zD) * (2.25 * snowBoard);
            }

            // Sculpted alpine snow albedo: soft ice-blue troughs & crisp sunlit ivory snowbanks (never blown-out white)
            vec3 snowCol = mix(vec3(0.68, 0.77, 0.89), vec3(0.86, 0.90, 0.96), clamp(snowRidgeVal * 1.15, 0.0, 1.0));
            albedo = mix(albedo, snowCol, snowCov);
        }
    } else if (snowPiece > 0.005 && topMask > 0.35) {
        // Subtle frost dusting strictly along the outer wooden bevel of Sky pieces (never obscures glyphs!)
        float radial = length(fragTexCoord - vec2(0.5)) * 2.0;
        float bevelFrost = smoothstep(0.68, 0.96, radial) * topMask * (1.0 - oa) * snowPiece * 0.42;
        snowCov = bevelFrost;
        albedo = mix(albedo, vec3(0.92, 0.96, 1.00), bevelFrost);
    }

    // Wood grain normal perturbation (world-space TBN).
    vec3 nm = texture(u_normalMap, uv).xyz * 2.0 - 1.0;
    vec3 T = abs(Ng.y) < 0.95 ? normalize(cross(vec3(0.0, 1.0, 0.0), Ng)) : normalize(cross(Ng, vec3(0.0, 0.0, 1.0)));
    vec3 B = cross(Ng, T);
    vec3 N = normalize(T * nm.x * 0.55 + B * nm.y * 0.55 + Ng * max(nm.z, 0.2));
    N = normalize(mix(N, Ng, oa * 0.7));
    // Smooth water film normal (Nw): flat thin water sheet perturbed solely by crisp capillary raindrop ripples!
    vec3 Nw = Ng;
    if (rainBoard > 0.005) {
        float ripAmp = (0.48 * rainBoard * puddleFilm) * shelterMask;
        Nw = normalize(Ng + vec3(-puddleRip.x, 0.0, -puddleRip.y) * ripAmp);
        // Subtle dampening of raw wood bump underneath the smooth water film
        N = normalize(mix(N, Nw, 0.24 * rainBoard * puddleFilm * (1.0 - oa)));
    } else if (rainPiece > 0.005 && topMask > 0.5) {
        // Delicate micro-ripple / wet clear-coat bead shimmer on wet piece tops
        vec3 pRip = _shallowRippleLayer(fragPosition.xz * 3.4, u_time, 1.25, 91.2);
        Nw = normalize(Ng + vec3(-pRip.x, 0.0, -pRip.y) * (0.16 * rainPiece * topMask));
    }
    if (snowCov > 0.01 && snowBoard > 0.005) {
        // Soften wood-grain bumps under snow & sculpt 3D normals on carved piece trenches & ridges
        vec3 Nsnow = normalize(Ng + vec3(-snowGrad.x, 0.0, -snowGrad.y));
        N = normalize(mix(N, Nsnow, clamp(snowCov * 0.90 + length(snowGrad) * 0.45, 0.0, 0.96)));
    }

    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L;
    float spot;
    if (u_isDirectional != 0) {
        L = normalize(u_sunDir);
        spot = 1.0;
    } else {
        L = normalize(u_spotlightPos - fragPosition);
        float theta = dot(-L, normalize(u_spotlightDir));
        spot = clamp((theta - u_cosOuter) / max(u_cosInner - u_cosOuter, 1e-4), 0.0, 1.0);
        spot = spot * spot * (3.0 - 2.0 * spot);
    }

    float diff = max(dot(N, L), 0.0);
    float keyGain = (u_isDirectional != 0) ? (1.06 * max(u_sunIntensity, 0.5)) : 1.35;
    vec3 diffuse = diff * albedo * u_lightColor * keyGain;

    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 32.0);
    float coat = pow(max(dot(Ng, H), 0.0), 140.0);       // lacquer clear-coat
    // Snow is powdery matte (damps wood lacquer glare where covered) with sunlit micro-crystal glints
    float lacquerVis = 1.0 - snowCov * 0.85;
    vec3 specular = u_lightColor * (0.18 * spec * (1.0 - oa) + (u_isDirectional != 0 ? 0.28 : 0.22) * coat) * lacquerVis;
    if (snowCov > 0.12 && u_quality >= 2) {
        vec2 spCell = floor(fragPosition.xz * 32.0);
        vec3 spH = _hash32(spCell);
        vec3 spN = normalize(vec3(spH.x - 0.5, 0.86, spH.y - 0.5));
        float spGlint = pow(max(dot(spN, H), 0.0), 54.0) * step(0.64, spH.z);
        specular += (u_lightColor * 0.85 + vec3(0.30, 0.42, 0.62)) * spGlint * snowCov * (u_hdrMode != 0 ? 1.15 : 0.62);
    }
    if (rainBoard > 0.005) {
        // Crystal-clear shallow puddle water film specular + razor-sharp moonlight glint on ripple rings!
        float waterCoat = pow(max(dot(Nw, H), 0.0), 210.0);
        float ripGlint = pow(max(dot(Nw, H), 0.0), 520.0);
        specular += u_lightColor * (waterCoat * 0.42 + ripGlint * 1.05) * rainBoard * puddleFilm;
    } else if (rainPiece > 0.005) {
        float pieceWetCoat = pow(max(dot(Nw, H), 0.0), 220.0);
        specular += u_lightColor * (pieceWetCoat * 0.32) * rainPiece;
    }

    vec3 reflN = (rainBoard > 0.005) ? mix(N, Nw, 0.84) : mix(N, Ng, 0.65);
    vec3 R = reflect(-V, reflN);
    float pcssShadow = CalculateShadow(fragPosLightSpace, Ng, L);
    float sdfShadow = 0.0, sdfAO = 1.0, reflHitWeight = 0.0;
    vec3 reflected = vec3(0.0);
    evaluateRayMarchedEffects(fragPosition, Ng, R, L, sdfShadow, sdfAO, reflected, reflHitWeight);
    float shadow = max(pcssShadow, sdfShadow * 0.80);

    // Ambient void / cinematic hemisphere fill + aquatic/lava bounce that favours side faces near the surface.
    float side = 1.0 - clamp(Ng.y, 0.0, 1.0);
    float fres3 = pow(1.0 - max(dot(Ng, V), 0.0), 3.0);
    vec3 ambient;
    if (u_isDirectional != 0) {
        float upH = clamp(Ng.y * 0.5 + 0.5, 0.0, 1.0);
        vec3 hemi = mix(u_bounceColor * (0.65 + 0.90 * side), u_skyAmbient * 1.45, upH);
        ambient = (albedo * (vec3(0.05, 0.045, 0.07) + hemi)
                 + u_rimColor * fres3 * (0.24 * u_rimStrength)
                 + u_bounceColor * fres3 * (0.35 * side)) * sdfAO;
        // Soft animated water/lava caustic bounce dancing across wood rims and undersides
        if (u_causticStrength > 0.005) {
            float rimMask = clamp(side * 1.15 + smoothstep(0.05, -0.45, fragPosition.y) * 0.55, 0.0, 1.0);
            vec2 cp = fragPosition.xz * 1.45 + vec2(fragPosition.y * 1.8);
            float c1 = sin(cp.x * 2.7 + u_time * 1.9 + sin(cp.y * 2.1 - u_time * 1.3));
            float c2 = sin(cp.y * 3.1 - u_time * 1.6 + cos(cp.x * 2.4 + u_time * 1.4));
            float caust = pow(clamp(0.5 + 0.5 * (c1 * c2), 0.0, 1.0), 3.0);
            ambient += u_causticColor * caust * rimMask * u_causticStrength * (0.55 + 0.45 * sdfAO);
        }
        // Subtle team territory lantern rim lighting (crimson-gold on Red plateau, cyan-jade on Black plateau)
        if (u_boardRimStrength > 0.005) {
            float redMask = smoothstep(-5.35, -4.65, fragPosition.z);
            vec3 terrCol = mix(vec3(0.14, 0.86, 1.00), vec3(1.00, 0.36, 0.24), redMask);
            float edgeGlow = pow(1.0 - max(dot(Ng, V), 0.0), 2.4) * (0.45 + 0.55 * side);
            ambient += terrCol * edgeGlow * (0.28 * u_boardRimStrength) * sdfAO;
        }
    } else {
        ambient = (albedo * vec3(0.08, 0.06, 0.12)
                 + albedo * u_bounceColor * (0.9 + 1.6 * side)
                 + u_bounceColor * fres3 * 0.9) * sdfAO;
    }

    vec3 lighting = ambient + (1.0 - shadow) * spot * (diffuse + specular);
    // Subtle self-luminous board presence (boosts rich wood saturation & inlaid gold glow without white washout)
    if (u_isDirectional != 0 && u_boardFocusStrength > 0.005) {
        vec2 bRel = (fragPosition.xz - vec2(4.0, -5.0)) / vec2(6.2, 7.2);
        float boardMask = 1.0 - smoothstep(0.75, 1.35, length(bRel));
        float fStr = u_boardFocusStrength * boardMask;
        // Preserve deep rosewood / dark walnut richness using squared-chroma self-luminance (zero chalky wash)
        float lum = max(dot(albedo, vec3(0.299, 0.587, 0.114)), 0.001);
        vec3 richWood = mix(albedo, albedo * (albedo / lum), 0.35);
        float topGlow = 0.55 + 0.45 * clamp(Ng.y, 0.0, 1.0);
        // Subtle glowing inlaid gold lines & glyphs + rich warm lacquer edge sheen
        lighting += richWood * (0.26 * fStr * topGlow * (1.0 - oa) * (0.62 + 0.38 * sdfAO))
                  + ov.rgb * oa * (0.46 * fStr);
    }

    // Super-shallow puddle water film sky reflection & physically directional capillary ripple crescents!
    // (No painted 360-deg white circles: lit side of each ripple glints sharply, far side dips subtly dark!)
    if (rainBoard > 0.005) {
        float NwdV = max(dot(Nw, V), 0.0);
        float waterFres = 0.03 + 0.97 * pow(1.0 - NwdV, 3.8);
        vec3 Rw = reflect(-V, Nw);
        vec3 skyRefl = mix(u_rimColor * 0.54, u_skyAmbient * 2.15, clamp(Rw.y * 1.35, 0.0, 1.0));
        skyRefl += u_lightColor * pow(max(dot(Rw, L), 0.0), 42.0) * (0.72 * (1.0 - shadow * 0.78));
        if (u_lightning > 0.005) {
            skyRefl += vec3(0.45, 0.68, 1.15) * u_lightning * 0.72;
        }

        // Pure directional slope contrast across the capillary ripple: bright specular crescent facing L/V,
        // subtle cool shadow trough facing away — exactly how real water behaves in a 1-2mm shallow puddle!
        vec2 slopeXZ = Nw.xz;
        float dirLightSlope = dot(slopeXZ, normalize(L.xz + V.xz * 0.45 + vec2(1e-5)));
        float litCrescent = pow(clamp(dirLightSlope * 2.4, 0.0, 1.0), 1.45);
        float darkTrough = clamp(-dirLightSlope * 1.9, 0.0, 0.34);

        float filmMask = rainBoard * puddleFilm * (1.0 - oa * 0.65);
        // Subtle dark trough dip on shadow side of each wave crest
        lighting *= (1.0 - darkTrough * 0.42 * filmMask * shelterMask);
        // Smooth liquid sky mirror reflection (perturbed naturally by Nw)
        lighting = mix(lighting, skyRefl, clamp(waterFres * 0.36 * filmMask * sdfAO, 0.0, 0.38));
        // Razor-crisp directional silver/moonlight glint along the sun/sky-facing arc of each ripple!
        vec3 glintTint = mix(skyRefl, u_lightColor * 1.25, 0.55);
        lighting += glintTint * (litCrescent * 0.52 * rainBoard * shelterMask * (1.0 - oa * 0.55) * (0.55 + 0.45 * sdfAO));
        // Subtle wet meniscus hugging each standing piece's base
        lighting += (u_rimColor * 0.20 + u_lightColor * 0.12) * pieceMeniscus * rainBoard * 0.24 * (1.0 - oa * 0.5);
    } else if (rainPiece > 0.005) {
        float pFres = pow(1.0 - max(dot(Nw, V), 0.0), 3.6);
        vec3 pSky = mix(u_rimColor * 0.45, u_skyAmbient * 1.9, clamp(Ng.y, 0.0, 1.0));
        lighting += pSky * pFres * (0.28 * rainPiece * (1.0 - oa * 0.5));
    }

    if (reflHitWeight > 0.001) {
        float wetReflBoost = 1.0 + 0.55 * rainBoard * puddleFilm;
        lighting = mix(lighting, reflected, clamp(reflHitWeight * 0.38 * wetReflBoost, 0.0, 0.62))
                 + reflected * (reflHitWeight * 0.18 * wetReflBoost);
    }

    if (u_flashIntensity > 0.0) {
        vec3 flVec = u_flashPos - fragPosition;
        float flDist = length(flVec);
        vec3 flDir = flVec / max(flDist, 1e-4);
        float flAtt = clamp(1.0 - flDist / 7.5, 0.0, 1.0);
        float flSpec = pow(max(dot(N, normalize(flDir + V)), 0.0), 64.0);
        lighting += u_flashColor * u_flashIntensity * 0.065 * flAtt * flAtt
                  * (albedo * max(dot(N, flDir), 0.0) + vec3(0.8) * flSpec);
    }

    // Decorative corner shrine lanterns casting real pools of light, glossy wood streaks & soft shadows onto the board
    if (u_boardLightCount > 0 && u_boardLightBoost > 0.005) {
        bool onBoardTop = (fragPosition.y <= 0.03) && (Ng.y > 0.72);
        int lightN = clamp(u_boardLightCount, 0, 8);
        int shadowDiscN = clamp(u_discCount, 0, 32);
        for (int i = 0; i < lightN; ++i) {
            vec3 lpos = u_boardLightPos[i].xyz;
            float lrad = max(u_boardLightPos[i].w, 0.5);
            // Slightly elevated effective bloom point above lantern cap so light washes cleanly across the flat plateau top
            vec3 lEff = vec3(lpos.x, lpos.y + (onBoardTop ? 0.42 : 0.16), lpos.z);
            vec3 toL = lEff - fragPosition;
            float dist = length(toL);
            if (dist >= lrad) continue;
            vec3 Ll = toL / max(dist, 1e-4);
            float att = clamp(1.0 - dist / lrad, 0.0, 1.0);
            att = att * att * (0.55 + 0.45 * att);

            // Fast analytic soft piece shadow cast inward across the board away from the corner lantern
            // Only enabled at HIGH/ULTRA (u_quality >= 2) to avoid an 8x32 cliff on MEDIUM iGPU;
            // runtime-bounded and branch-structured so Apple Silicon's LLVM backend does not unroll 8x32.
            float lOcc = 1.0;
            if (u_quality >= 2 && onBoardTop && shadowDiscN > 0 && att > 0.08) {
                vec2 seg = lpos.xz - fragPosition.xz;
                float segLen = length(seg);
                if (segLen > 0.35) {
                    vec2 segDir = seg / segLen;
                    float segMax = segLen - 0.15;
                    for (int d = 0; d < shadowDiscN && lOcc >= 0.22; ++d) {
                        vec4 dc = u_discs[d];
                        vec2 toD = dc.xz - fragPosition.xz;
                        float proj = dot(toD, segDir);
                        if (proj > 0.18 && proj < segMax) {
                            vec2 perpV = toD - segDir * proj;
                            float dr = abs(dc.w);
                            float penMax = dr * (0.95 + proj * 0.12) + 0.16;
                            float perp2 = dot(perpV, perpV);
                            if (perp2 < penMax * penMax) {
                                float block = 1.0 - smoothstep(dr * 0.52, penMax, sqrt(perp2));
                                lOcc *= (1.0 - block * 0.62);
                            }
                        }
                    }
                }
            }

            vec3 lcol = u_boardLightCol[i].rgb * (u_boardLightCol[i].a * u_boardLightBoost);
            float wrapDiff = clamp((dot(N, Ll) + 0.28) / 1.28, 0.0, 1.0);
            vec3 Hl = normalize(Ll + V);
            float specL = pow(max(dot(N, Hl), 0.0), 34.0);
            float coatL = pow(max(dot(Ng, Hl), 0.0), 100.0);
            // Warm golden lantern reflections dancing across the shallow water film & concentric ripples!
            float wetL = (rainBoard > 0.005)
                       ? (pow(max(dot(Nw, Hl), 0.0), 165.0) * 0.72 + pow(max(dot(Nw, Hl), 0.0), 420.0) * 1.10) * rainBoard * puddleFilm
                       : 0.0;
            // Warm corner light pool (albedo-preserving with subtle golden lift so dark ebony corners also glow warm yellow)
            vec3 diffPool = albedo * (wrapDiff * 0.82) + vec3(0.085, 0.068, 0.024) * (wrapDiff * (1.0 - oa));
            vec3 specPool = vec3(0.24 * specL * (1.0 - oa * 0.65) + 0.30 * coatL + wetL);
            lighting += lcol * (att * lOcc) * (diffPool + specPool) * (0.62 + 0.38 * sdfAO);
        }
    }

    float fresnelW = 0.08 + 0.92 * pow(1.0 - max(dot(Ng, V), 0.0), 3.5);

    // Ray-traced reflections & area glow of combat gel bodies on wood floor & arena walls/pillars
    if (u_rayTracing != 0 && u_gelCount > 0) {
        int gelN = clamp(u_gelCount, 0, 2);
        for (int i = 0; i < gelN; ++i) {
            vec3 a = u_gelBase[i], b = u_gelTop[i], gCol = u_gelColor[i];
            vec3 ba = b - a;
            float baba = max(dot(ba, ba), 1e-4);
            vec3 oa = fragPosition - a;
            float bard = dot(ba, R);
            float denom = baba - bard * bard;
            float s = (denom > 1e-5) ? clamp((dot(ba, oa) - bard * dot(R, oa)) / denom, 0.0, 1.0) : 0.5;
            vec3 cSeg = a + ba * s;
            float tR = dot(cSeg - fragPosition, R);
            if (tR > 0.01 && tR < 15.0) {
                vec3 pRay = fragPosition + R * tR;
                cSeg = a + ba * clamp(dot(pRay - a, ba) / baba, 0.0, 1.0);
                float dRay = length(pRay - cSeg);
                float coreHit = smoothstep(0.52, 0.14, dRay);
                float haloHit = exp(-dRay * dRay / (0.92 * 0.92)) * 0.42;
                float attR = exp(-tR * 0.13);
                lighting += gCol * (coreHit * 0.95 + haloHit) * attR * (0.42 + 0.58 * fresnelW);
            }
            vec3 nearPt = a + ba * clamp(dot(fragPosition - a, ba) / baba, 0.0, 1.0);
            vec3 toG = nearPt - fragPosition;
            float distG = length(toG);
            vec3 Lg = toG / max(distG, 1e-4);
            float attG = clamp(1.0 - distG / 6.2, 0.0, 1.0);
            float diffG = max(dot(N, Lg), 0.0);
            float specG = pow(max(dot(N, normalize(Lg + V)), 0.0), 36.0);
            lighting += gCol * attG * attG * (albedo * diffG * 0.50 + vec3(0.42) * specG + gCol * 0.16 * diffG);
        }
    }

    // Ray-traced reflections of glowing selected piece, move dots & combat projectiles
    if (u_rayTracing != 0 && u_emitCount > 0) {
        bool isPiece = (fragPosition.y > 0.005) || (Ng.y < 0.985);
        float sideMask = 1.0 - smoothstep(0.80, 0.97, Ng.y);
        vec2 Vxz = normalize(V.xz + vec2(1e-5));
        vec2 Nxz = (length(Ng.xz) > 1e-3) ? normalize(Ng.xz) : vec2(0.0, 1.0);
        float capRim = smoothstep(0.26, 0.41, length(fragTexCoord - vec2(0.5)) * 0.84) * 0.65;
        float rimWeight = max(sideMask, capRim);

        int emitN = clamp(u_emitCount, 0, 32);
        for (int i = 0; i < emitN; ++i) {
            vec3 epos = u_emitPos[i].xyz;
            float erad = u_emitPos[i].w;
            vec3 toE = epos - fragPosition;
            float dist2 = dot(toE, toE);

            if (erad > 0.40) {
                // Selected glowing piece emitter OR large combat orb/nuke: reflect onto pieces & floor
                if (dist2 > 36.0) continue;
                if (isPiece && epos.y < 0.25 && dot(toE.xz, toE.xz) < 0.16) continue;
                vec3 ecol = u_emitCol[i].rgb * u_emitCol[i].a;
                float dist = sqrt(dist2);
                vec3 Le = toE / max(dist, 1e-4);
                float tR = dot(toE, R);
                vec3 pClose = fragPosition + R * max(0.0, tR);
                float dRay = length(pClose - epos);
                float rHit = (tR > 0.0) ? exp(-dRay * dRay / (erad * erad * 1.8)) * exp(-tR * 0.22) : 0.0;

                if (isPiece && epos.y < 0.25) {
                    vec2 Lxz = normalize(toE.xz + vec2(1e-5));
                    vec2 Hxz = normalize(Lxz + Vxz);
                    float facing = max(dot(Nxz, Lxz), 0.0);
                    float cylSpec = pow(max(dot(Nxz, Hxz), 0.0), 16.0) * smoothstep(0.0, 0.3, facing);
                    float cylDiff = pow(facing, 2.0);
                    vec3 He = normalize(Le + V);
                    float capSpec = pow(max(dot(N, He), 0.0), 24.0) * max(dot(N, Le) + 0.35, 0.0);
                    float att = clamp(1.0 - (dist - 0.42) / 4.4, 0.0, 1.0);
                    att = att * att;
                    lighting += ecol * att * (rimWeight * (cylSpec * 1.45 + cylDiff * 0.72)
                              + (1.0 - sideMask) * capSpec * 0.80 + rHit * 0.90);
                } else {
                    float attB = clamp(1.0 - dist / 4.8, 0.0, 1.0);
                    float diffE = max(dot(N, Le), 0.0);
                    lighting += ecol * (rHit * (0.65 + 0.35 * fresnelW) + attB * attB * (0.28 * diffE + 0.14));
                }
            } else if (epos.y > 0.22) {
                // Airborne glowing combat projectile emitter: reflect vividly on arena floor, walls & pillars
                if (dist2 > 36.0) continue;
                vec3 ecol = u_emitCol[i].rgb * u_emitCol[i].a;
                float dist = sqrt(dist2);
                vec3 Le = toE / max(dist, 1e-4);
                float tR = dot(toE, R);
                vec3 pClose = fragPosition + R * max(0.0, tR);
                float dRay = length(pClose - epos);
                float rHit = (tR > 0.0) ? exp(-dRay * dRay / (erad * erad * 3.2)) * exp(-tR * 0.18) : 0.0;
                float attP = clamp(1.0 - dist / 5.5, 0.0, 1.0);
                attP *= attP;
                float diffP = max(dot(N, Le), 0.0);
                float specP = pow(max(dot(N, normalize(Le + V)), 0.0), 28.0);
                lighting += ecol * (rHit * (0.85 + 0.55 * fresnelW) + attP * (diffP * 0.42 * albedo + specP * 0.55));
            } else {
                // Available move position dots (erad ~ 0.15) & capture target rings (erad ~ 0.36)
                if (!isPiece) continue;
                vec2 dXZ = toE.xz;
                float dXZ2 = dot(dXZ, dXZ);
                if (dXZ2 > 10.24) continue;
                vec3 ecol = u_emitCol[i].rgb * u_emitCol[i].a;
                float distXZ = sqrt(dXZ2);
                if (distXZ < 0.36) {
                    if (erad > 0.30) {
                        lighting += ecol * rimWeight * 0.65;
                    }
                    continue;
                }
                vec2 Lxz = dXZ / max(distXZ, 1e-4);
                vec2 Hxz = normalize(Lxz + Vxz);
                float facingDot = max(dot(Nxz, Lxz), 0.0);
                float cylDotSpec = pow(max(dot(Nxz, Hxz), 0.0), 26.0) * smoothstep(0.0, 0.32, facingDot);
                float cylDotRim  = pow(facingDot, 3.8);

                float tR = dot(toE, R);
                vec3 pClose = fragPosition + R * max(0.0, tR);
                float dRay = length(pClose - epos);
                float rayDot = (tR > 0.0) ? exp(-dRay * dRay / (erad * erad * 2.4)) * exp(-tR * 0.32) : 0.0;

                float attDot = clamp(1.0 - (distXZ - 0.42) / 2.55, 0.0, 1.0);
                attDot = attDot * attDot;
                lighting += ecol * attDot * (rimWeight * (cylDotSpec * 1.75 + cylDotRim * 0.72) + rayDot * 0.95);
            }
        }
    }

    float rimEmissive = 1.0 + 1.15 * pow(1.0 - max(dot(Ng, V), 0.0), 2.2);
    lighting += ov.rgb * oa * u_overlayEmissive + u_emissive * rimEmissive;
    // neon: the glyph replaces the lit wood with its own light, so reflections can't wash
    // the team colour out to pink / white
    lighting = mix(lighting, ov.rgb * u_neon, clamp(ov.a * topMask * step(0.001, u_neon), 0.0, 1.0));
    if (u_hdrMode == 0) {
        // Gentle SDR soft-shoulder above 0.75 so highlights stay vibrant without harsh clipping
        lighting = lighting / (vec3(1.0) + max(lighting - vec3(0.75), vec3(0.0)) * 0.45);
    }
    finalColor = vec4(lighting, u_alpha);
}
