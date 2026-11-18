#version 330
// Floating Spirit Talisman Kanji Shader: borderless candlelight waver + subtle arcade glow.
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_seed;
uniform float u_alpha;
uniform vec3 u_coreColor;
uniform vec3 u_glowColor;
uniform vec3 u_accentColor;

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
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 3; ++i) {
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
    float t = u_time + u_seed * 7.13;

    // Candle-flame wavering warp: gentle horizontal/vertical shimmer rising upward.
    float heightMask = smoothstep(0.15, 0.90, fragTexCoord.y);
    float n1 = fbm(vec2(fragTexCoord.x * 4.5, fragTexCoord.y * 5.2 - t * 2.0)) - 0.5;
    float n2 = fbm(vec2(fragTexCoord.x * 5.5 + 3.1, fragTexCoord.y * 4.2 - t * 2.5)) - 0.5;
    float swayX = (sin(fragTexCoord.y * 10.5 - t * 4.4) * 0.007
                 + sin(fragTexCoord.y * 19.0 - t * 7.6) * 0.0035
                 + n1 * 0.018) * (0.35 + 0.85 * heightMask);
    float swayY = cos(fragTexCoord.x * 11.0 - t * 3.6) * 0.004 + n2 * 0.012;
    vec2 uv = fragTexCoord + vec2(swayX, swayY);

    float core = sampleGlyph(uv);

    // Dual-ring radial aura for a soft, borderless talisman glow.
    float auraInner = 0.0;
    float auraOuter = 0.0;
    for (int i = 0; i < 8; ++i) {
        float ang = float(i) * 0.78539816 + t * 0.35;
        vec2 dir = vec2(cos(ang), sin(ang));
        auraInner += sampleGlyph(uv + dir * 0.022);
        auraOuter += sampleGlyph(uv + dir * 0.052 + vec2(0.0, -0.010));
    }
    auraInner /= 8.0;
    auraOuter /= 8.0;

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
    float outAlpha = clamp(core * 0.94 + auraInner * 0.55 + auraOuter * 0.28, 0.0, 1.0) * edgeFade * u_alpha;

    if (outAlpha < 0.005) discard;
    finalColor = vec4(rgb, outAlpha);
}
