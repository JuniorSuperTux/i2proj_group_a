#version 330
// Rotating Holographic Combat Barrier Band Shader — Style B: Imperial Seal & Talismanic Ward.
// Procedural interlocking Chinese Meander / Fretwork (回紋) top & bottom rails + crisp inner
// scroll hairlines framing calligraphic "DO NOT PASS", pulsing diamond talisman nodes, and a
// carved Imperial Seal Stamp ("立入禁止").
in vec3 fragPosition;
in vec2 fragTexCoord;
in vec3 fragNormal;

out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_scrollSpeed;   // horizontal scroll speed in texture repeats / sec
uniform vec3 u_color;          // arena-matched barrier holographic tint
uniform float u_alpha;         // intro fade-in multiplier (0..1, fades in after barrier finishes building)
uniform int u_hdrMode;
uniform int u_quality;

// Sample packed RGBA channels from the strip texture:
//   r = typography ("DO NOT PASS" + "立入禁止")
//   g = Imperial Seal Stamp frame & inner wash
//   b = diamond talisman divider nodes & whiskers
vec3 sampleStrip(vec2 uv) {
    if (uv.y < 0.03 || uv.y > 0.97) return vec3(0.0);
    // texture0 uses TEXTURE_WRAP_REPEAT; continuous uv avoids fract() dFdx mipmap seams.
    return texture(texture0, uv).rgb;
}

float sdHSeg(vec2 p, float x0, float x1, float y, float ax) {
    float dx = max(max(x0 - p.x, p.x - x1), 0.0) * ax;
    float dy = abs(p.y - y);
    return length(vec2(dx, dy));
}

float sdVSeg(vec2 p, float x, float y0, float y1, float ax) {
    float dx = abs(p.x - x) * ax;
    float dy = max(max(y0 - p.y, p.y - y1), 0.0);
    return length(vec2(dx, dy));
}

// Analytical Chinese Meander / Key Fretwork (回紋) signed distance in one cell [0..1] x [0..1].
// fv = 0 sits at the outer border edge; fv = 1 sits toward the center scroll.
float meanderDistance(vec2 cellUv) {
    const float ax = 2.05; // horizontal-to-vertical aspect ratio of one key cell
    float d = sdHSeg(cellUv, 0.00, 0.84, 0.12, ax);       // outer top bar
    d = min(d, sdVSeg(cellUv, 0.84, 0.12, 0.88, ax));     // right vertical drop
    d = min(d, sdHSeg(cellUv, 0.22, 0.84, 0.88, ax));     // inner bottom return
    d = min(d, sdVSeg(cellUv, 0.22, 0.48, 0.88, ax));     // inner left rise
    d = min(d, sdHSeg(cellUv, 0.22, 0.56, 0.48, ax));     // spiral hook inward
    return d;
}

void main() {
    float fadeAlpha = clamp(u_alpha, 0.0, 1.0);
    if (fadeAlpha < 0.004) discard;

    float v = fragTexCoord.y;
    float u = fragTexCoord.x - u_time * u_scrollSpeed;

    // Screen-space UV footprint per pixel: prevents Nyquist aliasing across the 32 m arena.
    float dv = max(fwidth(v), 1e-4);

    // Feather outer quad silhouette over ~1 screen pixel to prevent hard polygon stair-stepping.
    float edgeFeather = max(0.024, dv * 0.95);
    float quadMask = smoothstep(0.0, edgeFeather, v) * smoothstep(0.0, edgeFeather, 1.0 - v);

    // -----------------------------------------------------------------------
    // 1. Procedural Chinese Meander / Fretwork (回紋) Top & Bottom Rails
    // -----------------------------------------------------------------------
    const float FRET_LO = 0.020;
    const float FRET_HI = 0.132;
    const float FRET_SPAN = FRET_HI - FRET_LO;
    const float N_FRET = 36.0; // integer count per texture repeat -> seamless wrap

    float inTopFret = step(FRET_LO - 0.02, v) * step(v, FRET_HI + 0.02);
    float inBotFret = step(1.0 - FRET_HI - 0.02, v) * step(v, 1.0 - FRET_LO + 0.02);

    float fvTop = (v - FRET_LO) / FRET_SPAN;
    float fvBot = ((1.0 - FRET_LO) - v) / FRET_SPAN;
    float inFretBand = clamp(inTopFret + inBotFret, 0.0, 1.0);
    float fv = (v < 0.5) ? fvTop : fvBot;

    // Scroll fretwork smoothly in sync with the ward ribbon
    float fu = fract(u * N_FRET);
    float dFret = meanderDistance(vec2(fu, clamp(fv, -0.25, 1.25)));

    float dvCell = dv / FRET_SPAN;
    float strokeHalf = max(0.085, dvCell * 0.65);
    float fretAA = max(0.055, dvCell * 1.05);
    float fretEnergyKeep = clamp(0.085 / strokeHalf, 0.45, 1.0);
    float fretDetailed = (1.0 - smoothstep(strokeHalf - fretAA * 0.5, strokeHalf + fretAA * 0.5, dFret))
                       * fretEnergyKeep;
    float fretBandMask = smoothstep(-0.08, 0.06, fv) * (1.0 - smoothstep(0.94, 1.08, fv));
    // Smoothly transition fine keywork into an energy-conserving solid bar before Nyquist aliasing
    float fretLOD = 1.0 - smoothstep(0.026, 0.068, dv);
    float fretCore = mix(0.46, fretDetailed, fretLOD) * fretBandMask * inFretBand;
    float fretGlow = (u_quality > 0)
        ? exp(-dFret * 4.2) * 0.42 * fretBandMask * inFretBand * mix(0.55, 1.0, fretLOD)
        : 0.0;

    // -----------------------------------------------------------------------
    // 2. Crisp Inner Scroll Hairlines (dTop / dBot)
    // -----------------------------------------------------------------------
    float dTop = abs(v - 0.156);
    float dBot = abs(v - 0.844);
    float dLine = min(dTop, dBot);
    float baseHalfW = 0.008;
    float filterHalfW = max(baseHalfW, dv * 0.68);
    float lineAA = max(0.008, dv * 1.00);
    float lineKeep = clamp(baseHalfW / filterHalfW, 0.34, 1.0);
    float lineCore = (1.0 - smoothstep(filterHalfW - lineAA * 0.55, filterHalfW + lineAA * 0.55, dLine)) * lineKeep;
    float lineGlow = (u_quality > 0)
        ? exp(-dLine * (30.0 / max(1.0, dv * 16.0))) * 0.45 * clamp(lineKeep * 1.15, 0.38, 1.0)
        : 0.0;

    // Traveling ward pulse along the fretwork & hairlines
    float railPulse = 0.86 + 0.14 * sin(u * 18.849556 - u_time * 3.0);
    float railMask = clamp(fretCore + fretGlow + lineCore + lineGlow, 0.0, 1.0) * railPulse;

    // -----------------------------------------------------------------------
    // 3. Calligraphic Text (R), Imperial Seal Stamp (G), Talisman Nodes (B)
    // -----------------------------------------------------------------------
    vec2 textUv = vec2(u, v);
    vec3 samp = sampleStrip(textUv);
    float textCore = samp.r;
    float sealRaw  = samp.g;
    float nodeCore = samp.b;

    // Split Imperial Seal G-channel into crisp border/notches vs subtle translucent stamp wash
    float sealFrame = smoothstep(0.42, 0.72, sealRaw);
    float sealWash  = clamp(sealRaw * 1.25, 0.0, 0.38) * (1.0 - sealFrame * 0.65);

    // Holographic aura spread around text, seal frame, and diamond nodes (MEDIUM+)
    float textGlow = 0.0;
    float sealGlow = 0.0;
    float nodeGlow = 0.0;
    if (u_quality > 0) {
        vec2 spread = vec2(0.0022, 0.016);
        vec3 s1 = sampleStrip(textUv + vec2( spread.x,  0.0));
        vec3 s2 = sampleStrip(textUv + vec2(-spread.x,  0.0));
        vec3 s3 = sampleStrip(textUv + vec2( 0.0,  spread.y));
        vec3 s4 = sampleStrip(textUv + vec2( 0.0, -spread.y));
        vec3 avg = (s1 + s2 + s3 + s4) * 0.25;
        textGlow = avg.r;
        sealGlow = smoothstep(0.32, 0.78, avg.g);
        nodeGlow = avg.b;
    }

    // Pulsing energy cadence for diamond talisman nodes
    float nodePulse = 0.76 + 0.24 * sin(u * 12.56637 - u_time * 4.2);

    // Fine scanlines + soft sweeping sheen (HIGH/ULTRA)
    float scan = 1.0;
    float sweep = 1.0;
    if (u_quality >= 2) {
        float scanFade = 1.0 - smoothstep(0.014, 0.042, dv);
        scan = 1.0 - 0.10 * scanFade + 0.10 * scanFade * sin(v * 96.0 + u_time * 5.2);
        sweep = 0.88 + 0.12 * sin(fragTexCoord.x * 1.570796 - u_time * 1.35);
    }

    // Soft ink-dark translucent scroll backing (feathered smoothly at outer edges)
    // Deeper backing opacity ensures bold typography reads effortlessly against bright Sky clouds.
    float scrollBack = smoothstep(0.015, 0.15, v) * (1.0 - smoothstep(0.85, 0.985, v));
    float backingAlpha = scrollBack * 0.58;

    // -----------------------------------------------------------------------
    // 4. Arena-Harmonized Imperial Color Composition
    // -----------------------------------------------------------------------
    vec3 baseCol = (dot(u_color, u_color) > 1e-4) ? u_color : vec3(0.18, 0.90, 1.0);
    vec3 coreHot = mix(baseCol, vec3(1.0, 0.98, 0.94), 0.72);
    vec3 backingCol = baseCol * 0.035 + vec3(0.006, 0.008, 0.014);

    // Harmonized Imperial Seal accent: rich cinnabar-vermilion on SEA/SKY, molten imperial gold on LAVA
    float isLava = clamp((baseCol.r - baseCol.g * 1.4) * 2.0, 0.0, 1.0);
    vec3 sealAccent = mix(vec3(1.0, 0.24, 0.16), vec3(1.0, 0.80, 0.16), isLava);
    vec3 sealCol = (u_quality > 0) ? mix(baseCol, sealAccent, 0.78) : baseCol;
    vec3 sealHot = mix(sealCol, vec3(1.0, 0.92, 0.82), 0.28);

    vec3 fretRgb = mix(baseCol * 1.32, coreHot * 1.38, fretCore * 0.25);
    vec3 lineRgb = mix(baseCol * 1.15, coreHot * 1.32, lineCore * 0.45);
    vec3 textRgb = mix(baseCol * 1.35, vec3(1.0, 0.99, 0.96) * 1.68, smoothstep(0.16, 0.76, textCore));
    vec3 sealRgb = mix(sealCol * 1.25, sealHot * 1.48, sealFrame * 0.75);
    vec3 nodeRgb = mix(baseCol * 1.42, coreHot * 1.65, nodeCore * 0.65) * nodePulse;

    vec3 emissive =
          fretRgb * (fretCore * 1.20 + fretGlow * 0.60) * railPulse
        + lineRgb * (lineCore * 0.90 + lineGlow * 0.42) * railPulse
        + sealRgb * (sealFrame * 1.28 + sealGlow * 0.52 + sealWash * 0.88)
        + nodeRgb * (nodeCore * 1.24 + nodeGlow * 0.52)
        + textRgb * (textCore * 1.42 + textGlow * 0.58);
    emissive *= scan * sweep;

    float fgCoverage = clamp(
        fretCore + fretGlow * 0.55 + lineCore * 0.85 + lineGlow * 0.40
        + sealFrame * 0.96 + sealGlow * 0.44 + sealWash * 0.78
        + nodeCore * 0.94 + nodeGlow * 0.44
        + textCore * 0.98 + textGlow * 0.46,
        0.0, 1.0
    );

    vec3 color = mix(backingCol, emissive, clamp(fgCoverage * 1.15, 0.0, 1.0));
    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.22);
    }

    float sideFade = gl_FrontFacing ? 1.0 : 0.72;
    float alpha = clamp(max(backingAlpha, fgCoverage * 0.96), 0.0, 0.96)
                * sideFade * quadMask * fadeAlpha;
    if (alpha < 0.004) discard;
    finalColor = vec4(color, alpha);
}
