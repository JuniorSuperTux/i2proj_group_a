#version 330
// Floating Spirit Talisman Kanji Shader: borderless candlelight waver + subtle arcade glow.
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_seed;
uniform float u_alpha;
uniform float u_dissolve;
uniform float u_wobble;        // 1.0 = candlelight flame waver (fighters), 0.0 = rock-steady (hazard warnings)
uniform vec3 u_coreColor;
uniform vec3 u_glowColor;
uniform vec3 u_accentColor;
uniform int u_quality;

float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
}

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
               mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    int oct = (u_quality > 0) ? 3 : 2;
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 3; ++i) {
        if (i >= oct) break;
        v += a * noise(p);
        p *= 2.04;
        a *= 0.5;
    }
    return v;
}

float sampleGlyph(vec2 uv) {
    if (uv.x < 0.01 || uv.x > 0.99 || uv.y < 0.01 || uv.y > 0.99) return 0.0;
    return texture(texture0, uv).a;
}

void main() {
    if (u_alpha <= 0.004 || u_dissolve >= 0.999) discard;
    float t = u_time + u_seed * 7.13;

    // Candle-flame wavering warp (suppressed when u_wobble == 0 for steady hazard warning signs).
    float wobble = clamp(u_wobble, 0.0, 1.0);
    float heightMask = smoothstep(0.15, 0.90, fragTexCoord.y);
    float n1 = fbm(vec2(fragTexCoord.x * 4.5, fragTexCoord.y * 5.2 - t * 2.0)) - 0.5;
    float n2 = fbm(vec2(fragTexCoord.x * 5.5 + 3.1, fragTexCoord.y * 4.2 - t * 2.5)) - 0.5;
    float swayX = (sin(fragTexCoord.y * 10.5 - t * 4.4) * 0.007
                 + sin(fragTexCoord.y * 19.0 - t * 7.6) * 0.0035
                 + n1 * 0.018) * (0.35 + 0.85 * heightMask) * wobble;
    float swayY = (cos(fragTexCoord.x * 11.0 - t * 3.6) * 0.004 + n2 * 0.012) * wobble;
    vec2 uv = fragTexCoord + vec2(swayX, swayY);

    float core = sampleGlyph(uv);

    // Dual-ring radial aura for a soft, borderless talisman glow (4 taps on LOW/MED, 8 on HIGH/ULTRA).
    float auraInner = 0.0;
    float auraOuter = 0.0;
    int auraStep = (u_quality >= 2) ? 1 : 2;
    float auraNorm = (u_quality >= 2) ? 0.125 : 0.25;
    for (int i = 0; i < 8; i += auraStep) {
        float ang = float(i) * 0.78539816 + t * 0.35;
        vec2 dir = vec2(cos(ang), sin(ang));
        auraInner += sampleGlyph(uv + dir * 0.022);
        auraOuter += sampleGlyph(uv + dir * 0.052 + vec2(0.0, -0.010));
    }
    auraInner *= auraNorm;
    auraOuter *= auraNorm;

    // Subtle rising flame wisps & candlelight brightness flicker.
    float wisp = fbm(vec2(uv.x * 6.5, uv.y * 6.5 - t * 2.7));
    float flicker = 0.86 + 0.09 * sin(t * 6.4) + 0.05 * sin(t * 14.1 + n1 * 6.0);
    float innerPulse = 0.82 + 0.32 * wisp;

    float bodyMask = smoothstep(0.18, 0.85, core);
    vec3 bodyCol = mix(u_glowColor, u_coreColor, smoothstep(0.38, 0.95, core)) * innerPulse;
    vec3 haloCol = u_glowColor * auraInner * 0.85 + u_accentColor * auraOuter * 0.65;

    vec3 rgb = (bodyCol * bodyMask + haloCol * (1.0 - bodyMask * 0.35)) * flicker;
    float edgeFade = smoothstep(0.00, 0.04, fragTexCoord.x) * smoothstep(1.00, 0.96, fragTexCoord.x)
                   * smoothstep(0.00, 0.04, fragTexCoord.y) * smoothstep(1.00, 0.96, fragTexCoord.y);
    float baseAlpha = clamp(core * 0.94 + auraInner * 0.55 + auraOuter * 0.28, 0.0, 1.0);

    float outAlpha = baseAlpha;
    if (u_dissolve > 0.001) {
        float dEase = smoothstep(0.0, 1.0, u_dissolve);
        float sandGrain = hash(floor(uv * 120.0));
        float windField = fbm(uv * 6.5 + vec2(-t * 0.9, t * 0.6));
        // Diagonal wind-gust sweep: erodes smoothly from bottom-right across to top-left.
        float sweepCoord = (1.0 - uv.x) * 0.42 + (1.0 - uv.y) * 0.58;
        float erodeField = sweepCoord * 0.56 + windField * 0.24 + sandGrain * 0.24;
        float front = dEase * 1.28 - 0.14;
        float remain = smoothstep(front - 0.02, front + 0.09, erodeField);
        float crumbleRim = smoothstep(front - 0.16, front, erodeField) * (1.0 - remain);

        // Motion-smeared wind-blown sand streaks whipping off the Kanji in a curved gust.
        float windStreaks = 0.0;
        vec2 gustDir = vec2(0.24, -0.18);
        for (int k = 1; k <= 5; ++k) {
            float fk = float(k);
            float frac = fk / 5.0;
            vec2 curve = vec2(sin(dEase * 3.8 + fk * 0.7) * 0.035, -0.04 * frac * dEase);
            vec2 srcUv = uv - (gustDir * dEase * (0.35 + 0.85 * frac) + curve);
            float srcGlyph = sampleGlyph(srcUv);
            float streakMask = hash(floor((srcUv + vec2(t * 0.18, -t * 0.10)) * vec2(65.0, 130.0)));
            float speck = step(0.84 - 0.03 * fk, streakMask);
            windStreaks += srcGlyph * speck * (1.15 - 0.16 * fk);
        }
        windStreaks *= sin(clamp(u_dissolve, 0.0, 1.0) * 3.14159);

        vec3 sandGlow = mix(u_accentColor, u_coreColor, 0.65)
                      * (crumbleRim * (core + auraInner * 0.75) * 2.5 + windStreaks * 1.65);
        rgb = rgb * remain + sandGlow * flicker;
        float tailFade = 1.0 - smoothstep(0.82, 1.0, u_dissolve);
        outAlpha = clamp(baseAlpha * remain + crumbleRim * (core * 0.85 + auraInner * 0.40) + windStreaks * 0.85, 0.0, 1.0)
                 * tailFade;
    }

    outAlpha *= edgeFade * u_alpha;
    if (outAlpha < 0.005) discard;
    finalColor = vec4(rgb, outAlpha);
}
