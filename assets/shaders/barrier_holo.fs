#version 330
// Rotating Holographic Combat Barrier Band Shader.
// Renders top & bottom warning strips ("DO NOT PASS >>>> 立入禁止 >>>>") framed by crisp top/bottom
// holographic lines, slowly rotating continuously around the entire arena encirclement.
in vec3 fragPosition;
in vec2 fragTexCoord;
in vec3 fragNormal;

out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_scrollSpeed;   // horizontal scroll speed in texture repeats / sec
uniform vec3 u_color;          // arena-matched barrier holographic tint
uniform int u_hdrMode;
uniform int u_quality;

float sampleText(vec2 uv) {
    if (uv.y < 0.03 || uv.y > 0.97) return 0.0;
    // texture0 uses TEXTURE_WRAP_REPEAT; sampling continuous uv avoids fract() dFdx mipmap seams.
    return texture(texture0, uv).a;
}

void main() {
    float v = fragTexCoord.y;
    // Scroll in the forward direction of the >>>> cyberpunk chevrons
    float u = fragTexCoord.x - u_time * u_scrollSpeed;

    // Screen-space derivative of v (UV span covered by 1 pixel): prevents Nyquist aliasing /
    // choppy broken straight lines when viewing the 0.42 m band from across the 32 m arena.
    float dv = max(fwidth(v), 1e-4);

    // Analytically anti-aliased glowing top and bottom border lines framing each strip:
    // ------------------------------- ...
    // DO NOT PASS >>>> 立入禁止 >>>> ...
    // ------------------------------- ...
    float dTop = abs(v - 0.115);
    float dBot = abs(v - 0.885);
    float dLine = min(dTop, dBot);
    float baseHalfW = 0.020;
    float filterHalfW = max(baseHalfW, dv * 0.72);
    float aa = max(0.010, dv * 1.05);
    float energyKeep = clamp(baseHalfW / filterHalfW, 0.36, 1.0);
    float lineCore = (1.0 - smoothstep(filterHalfW - aa * 0.55, filterHalfW + aa * 0.55, dLine)) * energyKeep;
    float glowScale = 26.0 / max(1.0, dv * 16.0);
    float lineGlow = exp(-dLine * glowScale) * 0.65 * clamp(energyKeep * 1.15, 0.42, 1.0);

    // Feather outer quad boundaries over ~1 screen pixel so the triangle silhouette itself
    // never clips the line glow into hard stair-steps in non-MSAA render targets.
    float edgeFeather = max(0.035, dv * 0.95);
    float quadMask = smoothstep(0.0, edgeFeather, v) * smoothstep(0.0, edgeFeather, 1.0 - v);

    // Subtle holographic dash/energy pulse traveling along the two border lines
    float linePulse = 0.84 + 0.16 * sin(u * 18.849556 - u_time * 3.2);
    float lines = clamp(lineCore + lineGlow, 0.0, 1.0) * linePulse;

    // Main warning text + soft holographic aura spread (skipped on LOW for fillrate savings)
    vec2 textUv = vec2(u, v);
    float textCore = sampleText(textUv);
    float textGlow = 0.0;
    if (u_quality > 0) {
        vec2 spread = vec2(0.0024, 0.018);
        textGlow += sampleText(textUv + vec2( spread.x,  0.0));
        textGlow += sampleText(textUv + vec2(-spread.x,  0.0));
        textGlow += sampleText(textUv + vec2( 0.0,  spread.y));
        textGlow += sampleText(textUv + vec2( 0.0, -spread.y));
        textGlow *= 0.25;
    }

    // Fine holographic scanlines (smoothly attenuated before they Moire-alias at distance) + traveling shimmer
    float scanFade = 1.0 - smoothstep(0.014, 0.042, dv);
    float scan = 1.0 - 0.12 * scanFade + 0.12 * scanFade * sin(v * 92.0 + u_time * 6.0);
    float sweep = 0.88 + 0.12 * sin(fragTexCoord.x * 1.570796 - u_time * 1.4);

    // Subtle dark-tinted translucent glass backing strictly between the two lines so text stays
    // crisp against bright Sky backdrops as well as dark Lava/Sea arenas.
    float edgeAA = max(0.025, dv * 0.85);
    float insideBand = smoothstep(0.115 - edgeAA, 0.115 + edgeAA, v)
                     * (1.0 - smoothstep(0.885 - edgeAA, 0.885 + edgeAA, v));
    float backingAlpha = insideBand * 0.20;

    vec3 baseCol = (dot(u_color, u_color) > 1e-4) ? u_color : vec3(0.18, 0.90, 1.0);
    vec3 coreHot = mix(baseCol, vec3(1.0, 0.98, 0.95), 0.68);
    vec3 backingCol = baseCol * 0.14;

    float glyphEnergy = clamp(textCore * 1.15 + textGlow * 0.55, 0.0, 1.4);
    vec3 textRgb = mix(baseCol * 1.45, coreHot * 1.85, smoothstep(0.25, 0.88, textCore));
    vec3 lineRgb = mix(baseCol * 1.35, coreHot * 1.70, lineCore);

    float fgMask = clamp(textCore + textGlow * 0.45 + lines, 0.0, 1.0);
    vec3 fgRgb = (textRgb * glyphEnergy + lineRgb * (lineCore * 1.25 + lineGlow * 0.65)) * scan * sweep;
    vec3 color = mix(backingCol, fgRgb, clamp(fgMask * 1.25, 0.0, 1.0));

    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.28);
    }

    float sideFade = gl_FrontFacing ? 1.0 : 0.72;
    float alpha = clamp(max(backingAlpha, textCore * 0.96 + textGlow * 0.44 + lineCore * 0.94 + lineGlow * 0.45), 0.0, 0.96)
                * sideFade * quadMask;
    if (alpha < 0.004) discard;
    finalColor = vec4(color, alpha);
}
