#version 330
// Realistic Drifting Elemental Transition Shader (Sky Clouds & Sea Water-Vapor Mist).
// Strictly off-screen right entry -> full seamless coverage at s=0.50 -> off-screen left exit
// (ZERO 'nothing -> begin' fade-in pop and ZERO 'begin -> switch' brightness/texture jump!).
// Note: Lava uses the dedicated true-3D burning wood ember transition (`LavaWoodTransition`).
in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec2 u_resolution;
uniform float u_time;
uniform float u_sweep;       // 0.0 -> 0.5 (instant swap) -> 1.0
uniform float u_envMode;     // 0 = Sea water-vapor mist (水氣/水霧), 1 = Sky clouds
uniform vec3 u_mistDark;
uniform vec3 u_mistMid;
uniform vec3 u_mistBright;
uniform vec3 u_accentGlow;
uniform int u_quality;

float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
}

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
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
        p = rot * p * 2.04 + vec2(7.3, 4.1);
        a *= 0.48;
    }
    return v;
}

float fbm5(vec2 p) {
    int oct = (u_quality >= 3) ? 5 : ((u_quality == 2) ? 4 : ((u_quality == 1) ? 3 : 2));
    float v = 0.0;
    float a = 0.52;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 5; ++i) {
        if (i >= oct) break;
        v += a * vnoise(p);
        p = rot * p * 2.03 + vec2(5.7, 3.3);
        a *= 0.48;
    }
    return v;
}

// Unified physical directional cloud shading (identical before, during & after s=0.50!)
vec3 shadeRealCloud(float sunDiff, float heightBias, float edgeFactor) {
    float lit = clamp(0.50 + sunDiff * 1.65 + heightBias * 0.26, 0.0, 1.0);
    vec3 col = mix(u_mistDark, u_mistMid, smoothstep(0.12, 0.58, lit));
    col = mix(col, u_mistBright, smoothstep(0.45, 0.92, lit));
    col += u_accentGlow * edgeFactor * (0.45 + 0.55 * lit) * 0.22;
    return col;
}

// ---------------------------------------------------------------------------
// SKY: Individual Fluffy Cumulus Clouds Strictly Floating In From Right -> Out Left
// ---------------------------------------------------------------------------
vec4 renderSkyClouds(vec2 q, float s, float halfW) {
    vec3 accCol = vec3(0.0);
    float accA = 0.0;

    // 1. 30 individual sculpted cumulus clouds; EVERY cloud starts strictly outside +halfW
    //    and exits strictly past -halfW so s=0.0 has ZERO pop-in anywhere on screen!
    int maxClouds = (u_quality >= 2) ? 30 : ((u_quality == 1) ? 20 : 14);
    for (int i = 0; i < 30; ++i) {
        if (i >= maxClouds) break;
        float fi = float(i);
        float layer = floor(fi / 7.5);                  // 0 = distant sheer .. 3 = close foreground
        float h1 = hash11(fi * 17.3 + 1.9);
        float h2 = hash11(fi * 31.7 + 4.2);
        float h3 = hash11(fi * 53.1 + 8.7);
        float h4 = hash11(fi * 71.9 + 5.1);

        float dur = mix(0.48, 0.34, layer / 3.0) + h4 * 0.08;
        float spread = max(0.02, 0.50 - dur * 0.52);
        float tMid = 0.50 + (h1 - 0.5) * 2.0 * spread * mix(1.0, 0.65, layer / 3.0);
        float sEnter = tMid - dur * 0.5;
        float sExit  = tMid + dur * 0.5;
        if (s <= sEnter || s >= sExit) continue;

        float u = (s - sEnter) / max(sExit - sEnter, 1e-4);
        float rx = (0.30 + h3 * 0.26) * (0.82 + layer * 0.28);
        float ry = rx * (0.46 + h4 * 0.16);

        // Strictly off-screen right at u=0 -> strictly off-screen left at u=1
        float xSpan = halfW + rx * 1.48;
        float cx = xSpan * (1.0 - 2.0 * u);
        float cy = (h2 - 0.5) * 1.14 + sin(u * 3.14159 + fi) * 0.03;

        vec2 p = (q - vec2(cx, cy)) / vec2(rx, ry);
        if (dot(p, p) > 3.6) continue;

        float d0 = length(p - vec2( 0.00,  0.14)) / 0.76;
        float d1 = length((p - vec2(-0.58, -0.08)) * vec2(1.02, 1.24)) / 0.66;
        float d2 = length((p - vec2( 0.56, -0.05)) * vec2(1.00, 1.20)) / 0.68;
        float d3 = length((p - vec2(-0.18,  0.32)) * vec2(1.10, 1.18)) / 0.55;
        float dBase = min(min(d0, d1), min(d2, d3));

        vec2 nPos = p * 2.0 + vec2(fi * 6.3, fi * 3.1);
        float n0 = fbm5(nPos);
        float nSun = fbm4(nPos + vec2(0.14, 0.16));
        float d = dBase - (n0 - 0.46) * 0.52;
        float shapeA = 1.0 - smoothstep(0.52, 1.24, d);
        if (shapeA <= 0.002) continue;

        float closeness = exp(-pow((tMid - 0.50) / 0.28, 2.0));
        float layerOp = mix(0.26, 0.90, clamp(0.30 * (layer / 3.0) + 0.70 * closeness, 0.0, 1.0));
        float ca = shapeA * layerOp;

        float edgeWisp = smoothstep(0.04, 0.45, shapeA) * (1.0 - smoothstep(0.55, 0.96, shapeA));
        vec3 cCol = shadeRealCloud((n0 - nSun), p.y * 0.62, edgeWisp);

        accCol += cCol * ca * (1.0 - accA);
        accA += ca * (1.0 - accA);
    }

    // 2. Wind-drifting dense inner cloud deck whose leading edge ALSO enters strictly from
    //    the right edge (frontX > +halfW) and exits strictly off the left edge (tailX < -halfW),
    //    using the exact same shadeRealCloud() lighting so s=0.50 has zero brightness discontinuity!
    vec2 pDeck = q * 1.80 + vec2(s * 4.2, -s * 0.16);
    float n0 = fbm5(pDeck);
    float nSun = fbm4(pDeck + vec2(0.16, 0.18));
    float edgeWarp = (n0 - 0.50) * 0.85;

    float frontX = mix(halfW + 0.70, -(halfW + 0.70), smoothstep(0.14, 0.46, s));
    float tailX  = mix(halfW + 0.70, -(halfW + 0.70), smoothstep(0.54, 0.86, s));
    float inFront = smoothstep(frontX - 0.48, frontX + 0.48, q.x + edgeWarp);
    float inTail  = 1.0 - smoothstep(tailX - 0.48, tailX + 0.48, q.x + edgeWarp);
    float deckA = clamp(inFront * inTail, 0.0, 1.0);
    if (deckA > 0.002) {
        float edgeWisp = smoothstep(0.05, 0.45, deckA) * (1.0 - smoothstep(0.55, 0.95, deckA));
        vec3 dCol = shadeRealCloud((n0 - nSun), q.y * 0.45, edgeWisp);
        accCol += dCol * deckA * (1.0 - accA);
        accA += deckA * (1.0 - accA);
    }

    vec3 finalCol = (accA > 1e-4) ? (accCol / accA) : u_mistMid;
    return vec4(finalCol, clamp(accA, 0.0, 1.0));
}

// ---------------------------------------------------------------------------
// SEA: Authentic Flowing Water Vapor / Ocean Mist (水氣 / 水霧)
// Based on the silky 4-layer curl-warped fluid vapor model (no curtain wipe!),
// with a wide gradual entry/exit curve so gossamer 水氣 wisps drift in naturally
// from the right, thicken organically to dense sea-fog across 0.48..0.52, and thin away.
// ---------------------------------------------------------------------------
vec4 renderSeaMist(vec2 q, float s, float halfW) {
    // Wide, gentle directional breeze envelope (starts silky-clear at s=0, drifts in from right +q.x,
    // thickens gradually without any vertical wipe wall, and clears cleanly by s=1.0).
    float rightBias = clamp(q.x / max(halfW, 0.5), -1.0, 1.0);
    float sWind = s + rightBias * 0.085;
    float enterEnv = smoothstep(0.02, 0.44, sWind);
    float exitEnv  = 1.0 - smoothstep(0.56, 0.98, sWind);
    float dirEnv = clamp(enterEnv * exitEnv, 0.0, 1.0);
    if (dirEnv <= 0.001) return vec4(0.0);

    vec3 accCol = vec3(0.0);
    float accA = 0.0;

    // 2..4 continuous curl-warped fluid water-vapor layers drifting right -> left at parallax speeds
    int maxLayers = (u_quality >= 2) ? 4 : ((u_quality == 1) ? 3 : 2);
    for (int l = 0; l < 4; ++l) {
        if (l >= maxLayers) break;
        float fl = float(l);
        float speed = 1.65 + fl * 1.15;
        vec2 scale = vec2(1.25 + fl * 0.55, 2.35 + fl * 0.85);
        vec2 p = q * scale + vec2(s * speed + fl * 3.7, -s * (0.14 + 0.08 * fl) + fl * 2.1);

        // Two-stage fluid curl warping -> silky organic 水氣/水霧 tendrils (1-stage on LOW)
        vec2 w1 = vec2(
            fbm4(p * 0.85 + vec2(1.7, 4.3)),
            fbm4(p * 0.85 + vec2(6.2, 2.1) - vec2(s * 0.6, 0.0))
        );
        vec2 w2 = (u_quality > 0) ? vec2(
            fbm4(p * 1.55 + w1 * 1.35 + vec2(3.1, 7.4)),
            fbm4(p * 1.55 - w1 * 1.10 + vec2(8.5, 1.9))
        ) : w1;
        float vapor = fbm5(p + w2 * 1.30);
        float fineWisp = (u_quality > 0) ? fbm4(p * 2.65 + w1 * 1.75 - vec2(s * 0.95, 0.0)) : vapor;

        // Stagger layers gently so gossamer filaments appear first, thicker vapor builds behind them
        float layerPhase = clamp((dirEnv - fl * 0.045) / max(1.0 - fl * 0.045, 0.2), 0.0, 1.0);
        float thresh = mix(0.76, 0.14, smoothstep(0.0, 0.90, layerPhase));
        float vDensity = smoothstep(thresh, thresh + 0.44, vapor * 0.72 + fineWisp * 0.28);

        float layerWeight = (0.34 + 0.19 * (fl / 3.0)) * smoothstep(0.0, 0.34, layerPhase);
        float la = clamp(vDensity * layerWeight, 0.0, 1.0);
        if (la <= 0.002) continue;

        // Natural cool silver-white moonlit water-vapor lighting (silky humid air, never neon cyan)
        float softLit = clamp(0.42 + (vapor - fineWisp) * 0.92 + (q.y + 0.5) * 0.30 + 0.16 * (fl / 3.0), 0.0, 1.0);
        vec3 vCol = mix(u_mistDark, u_mistMid, smoothstep(0.12, 0.60, softLit));
        vCol = mix(vCol, u_mistBright, smoothstep(0.48, 0.95, softLit));
        float rim = smoothstep(0.05, 0.45, vDensity) * (1.0 - smoothstep(0.55, 0.95, vDensity));
        vCol += u_accentGlow * rim * 0.09;

        accCol += vCol * la * (1.0 - accA);
        accA += la * (1.0 - accA);
    }

    // Wide, seamless in-fog core across s=0.30..0.70 (100% opaque across 0.475..0.525) using the
    // exact same silver-white curling vapor shading so there is zero brightness or texture jump at swap!
    float coreSeal = smoothstep(0.30, 0.475, s) * (1.0 - smoothstep(0.525, 0.70, s));
    if (coreSeal > 0.001) {
        vec2 pCore = q * vec2(1.55, 2.20) + vec2(s * 3.6, -s * 0.22);
        vec2 cw = vec2(fbm4(pCore * 1.15), fbm4(pCore * 1.15 + 4.1));
        float cVap = fbm5(pCore + cw * 1.05);
        float cLit = clamp(0.46 + (cVap - 0.5) * 0.68 + (q.y + 0.5) * 0.26, 0.0, 1.0);
        vec3 cCol = mix(u_mistMid, u_mistBright, smoothstep(0.24, 0.88, cLit));
        float ca = smoothstep(0.0, 1.0, coreSeal);
        accCol += cCol * ca * (1.0 - accA);
        accA += ca * (1.0 - accA);
    }

    // Soft out-of-focus drifting moisture droplets catching moonlight inside the humid mist
    vec2 dg = (q + vec2(s * 2.8, -s * 0.25)) * 22.0;
    vec2 did = floor(dg);
    vec2 df = fract(dg) - 0.5;
    float dh = hash21(did);
    if (dh > 0.91 && accA > 0.08) {
        vec2 off = hash22(did + 7.3) - 0.5;
        float dist = length(df - off * 0.55);
        float drop = smoothstep(0.22, 0.02, dist) * (0.45 + 0.55 * sin(u_time * 6.0 + dh * 31.0));
        accCol += u_mistBright * drop * 0.20 * accA;
    }

    float endFade = smoothstep(0.0, 0.08, s) * (1.0 - smoothstep(0.92, 1.0, s));
    float finalA = clamp(accA * endFade, 0.0, 1.0);
    vec3 finalCol = (accA > 1e-4) ? (accCol / accA) : u_mistMid;
    return vec4(finalCol, finalA);
}

void main() {
    float s = clamp(u_sweep, 0.0, 1.0);
    if (s <= 0.001 || s >= 0.999) discard;

    float halfW = 0.5 * u_resolution.x / max(u_resolution.y, 1.0);
    vec2 q = (gl_FragCoord.xy - 0.5 * u_resolution) / max(u_resolution.y, 1.0);

    vec4 res = (u_envMode > 0.5) ? renderSkyClouds(q, s, halfW) : renderSeaMist(q, s, halfW);
    if (res.a <= 0.002) discard;
    finalColor = res;
}
