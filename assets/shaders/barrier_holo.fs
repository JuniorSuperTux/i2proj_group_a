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

float sampleText(vec2 uv) {
    if (uv.y < 0.03 || uv.y > 0.97) return 0.0;
    return texture(texture0, vec2(fract(uv.x), uv.y)).a;
}

void main() {
    float v = fragTexCoord.y;
    // Scroll in the forward direction of the >>>> cyberpunk chevrons
    float u = fragTexCoord.x - u_time * u_scrollSpeed;

    // Crisp glowing top and bottom border lines framing each strip:
    // ------------------------------- ...
    // DO NOT PASS >>>> 立入禁止 >>>> ...
    // ------------------------------- ...
    float dTop = abs(v - 0.085);
    float dBot = abs(v - 0.915);
    float dLine = min(dTop, dBot);
    float lineCore = 1.0 - smoothstep(0.016, 0.030, dLine);
    float lineGlow = exp(-dLine * 26.0) * 0.65;

    // Subtle holographic dash/energy pulse traveling along the two border lines
    float linePulse = 0.84 + 0.16 * sin(u * 18.849556 - u_time * 3.2);
    float lines = clamp(lineCore + lineGlow, 0.0, 1.0) * linePulse;

    // Main warning text + soft holographic aura spread
    vec2 textUv = vec2(u, v);
    float textCore = sampleText(textUv);
    float textGlow = 0.0;
    vec2 spread = vec2(0.0024, 0.018);
    textGlow += sampleText(textUv + vec2( spread.x,  0.0));
    textGlow += sampleText(textUv + vec2(-spread.x,  0.0));
    textGlow += sampleText(textUv + vec2( 0.0,  spread.y));
    textGlow += sampleText(textUv + vec2( 0.0, -spread.y));
    textGlow *= 0.25;

    // Fine holographic scanlines + gentle traveling shimmer wave around the encirclement
    float scan = 0.88 + 0.12 * sin(v * 92.0 + u_time * 6.0);
    float sweep = 0.88 + 0.12 * sin(fragTexCoord.x * 1.570796 - u_time * 1.4);

    // Subtle dark-tinted translucent glass backing strictly between the two lines so text stays
    // crisp against bright Sky backdrops as well as dark Lava/Sea arenas.
    float insideBand = smoothstep(0.06, 0.11, v) * (1.0 - smoothstep(0.89, 0.94, v));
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
                * sideFade;
    if (alpha < 0.004) discard;
    finalColor = vec4(color, alpha);
}
