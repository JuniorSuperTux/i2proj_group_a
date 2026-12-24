#version 330
// Surface-Embedded Magma-Fissure Runic Dial Shader (LAVA Battlefield Chess Clock).
// Blends seamlessly into lava.fs: cooled obsidian crust disc with jagged equatorial
// fault crack and twin semi-circular molten rune arcs that cool/solidify into dark
// volcanic slag as each player's time drains.
// Follows Graphics Settings: u_quality (0..3), u_rayTracing (0/1), u_hdrMode (0/1).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_lightColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;

uniform float u_topFrac;       // 0..1 remaining time for far/top half
uniform float u_botFrac;       // 0..1 remaining time for near/bottom half
uniform float u_topActive;     // 0..1 active blend for top half
uniform float u_botActive;     // 0..1 active blend for bottom half
uniform int u_topUrgency;      // 0 normal, 1 low, 2 critical, 3 flagged
uniform int u_botUrgency;
uniform float u_running;       // 1 when actively counting down, 0 when paused/animating
uniform float u_alpha;
uniform int u_quality;
uniform int u_rayTracing;
uniform int u_hdrMode;

const float PI = 3.14159265359;

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }

float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
               mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    int oct = (u_quality >= 3) ? 5 : ((u_quality == 2) ? 4 : ((u_quality == 1) ? 3 : 2));
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; ++i) {
        if (i >= oct) break;
        v += a * noise(p);
        p = p * 2.04 + vec2(1.7, 6.3);
        a *= 0.5;
    }
    return v;
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    if (u_quality <= 0) {
        return (p.z - 0.002 > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    }
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float s = 0.0;
    s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.7, -0.7) * texel).r) ? 1.0 : 0.0;
    s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.7, -0.7) * texel).r) ? 1.0 : 0.0;
    s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.7,  0.7) * texel).r) ? 1.0 : 0.0;
    s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.7,  0.7) * texel).r) ? 1.0 : 0.0;
    return s * 0.25;
}

void main() {
    // Local disc coordinates in [-1..1]
    vec2 q = (fragTexCoord - vec2(0.5)) * 2.0;
    float r = length(q);
    if (r > 1.0) discard;

    // Organic fractured perimeter mask so the obsidian dial merges naturally into lava.fs
    float edgeNoise = (u_quality >= 1) ? (fbm(q * 3.8 + vec2(2.1, -1.4)) - 0.5) * 0.14 : 0.0;
    float effR = r + edgeNoise;
    float discAlpha = 1.0 - smoothstep(0.84, 0.99, effR);
    if (discAlpha < 0.01) discard;

    // Optional fissure parallax shift when GI / RT enabled on MED+
    vec3 V = normalize(u_viewPos - fragPosition);
    vec2 pOff = vec2(0.0);
    if (u_rayTracing != 0 && u_quality >= 1) {
        pOff = -V.xz / max(V.y, 0.30) * 0.028;
    }
    vec2 qP = q + pOff;
    float rP = length(qP);
    float ang = atan(qP.y, qP.x); // -PI..PI; top half = y < 0 (far), bottom half = y > 0 (near)

    // Basalt crust grain
    float crustN = fbm(qP * 4.5 + vec2(u_time * 0.012, -u_time * 0.009));
    float fineCrack = 1.0 - smoothstep(0.0, 0.042, abs(fbm(qP * 5.2 - vec2(u_time * 0.015)) - 0.5));

    // Equatorial jagged fault seam separating top (far) and bottom (near) halves
    float jag = (noise(vec2(qP.x * 6.5, 1.3)) - 0.5) * 0.095 + (noise(vec2(qP.x * 16.0, 4.7)) - 0.5) * 0.035;
    float seamD = abs(qP.y - jag);
    float seamGlow = (1.0 - smoothstep(0.008, 0.045, seamD)) * smoothstep(0.90, 0.72, rP);

    // Outer perimeter lava moat glow where the basalt dial meets the caldera
    float moatGlow = smoothstep(0.76, 0.87, effR) * (1.0 - smoothstep(0.89, 0.98, effR));

    // Dual semi-circular carved runic timer tracks (radius 0.61..0.77)
    float ringD = abs(rP - 0.69);
    float inTrack = 1.0 - smoothstep(0.068, 0.088, ringD);
    float innerGroove = 1.0 - smoothstep(0.032, 0.062, ringD);

    // Determine whether pixel belongs to top half (qP.y < jag) or bottom half
    bool isTop = (qP.y < jag);
    float halfFrac = isTop ? clamp(u_topFrac, 0.0, 1.0) : clamp(u_botFrac, 0.0, 1.0);
    float halfAct  = isTop ? u_topActive : u_botActive;
    int halfUrg    = isTop ? u_topUrgency : u_botUrgency;

    // Progress angle normalized 0..1 across each semi-circle (with clean 0.16 rad gap at equator)
    float margin = 0.17;
    float usable = PI - 2.0 * margin;
    float localA = isTop ? (-ang - margin) : (ang - margin);
    float normA = localA / usable;
    float inArcBounds = step(0.0, normA) * step(normA, 1.0);

    // Carved rune notch dividers (12 segments per half)
    float segVal = normA * 12.0;
    float notchGap = smoothstep(0.04, 0.09, fract(segVal)) * (1.0 - smoothstep(0.91, 0.96, fract(segVal)));
    float arcChannel = inTrack * inArcBounds * (0.25 + 0.75 * notchGap);

    // Remaining time burns incandescent; elapsed cools to dark basalt slag
    float litEdge = 1.0 - smoothstep(halfFrac - 0.018, halfFrac + 0.010, normA);
    float moltenHead = exp(-abs(normA - halfFrac) * 26.0) * step(0.01, halfFrac) * step(halfFrac, 0.99);

    // Traveling magma pulse along the active arc when the clock is counting
    float surge = 0.0;
    if (u_running > 0.5 && halfAct > 0.2 && halfFrac > 0.01) {
        float wavePos = fract(u_time * (halfUrg >= 2 ? 1.45 : 0.55));
        surge = exp(-abs(normA - wavePos * halfFrac) * 18.0) * litEdge * halfAct;
    }

    // Subtle volcanic tick marks around inner ring (r ~ 0.54)
    float innerRing = (1.0 - smoothstep(0.008, 0.018, abs(rP - 0.54))) * (0.35 + 0.65 * notchGap) * inArcBounds;

    // Basalt stone lighting (matching lava.fs)
    vec3 N = normalize(fragNormal);
    if (u_rayTracing != 0 && u_quality >= 2) {
        float bump = (crustN - 0.5) * 0.35;
        N = normalize(N + vec3(bump * qP.x, 0.0, bump * qP.y));
    }
    vec3 Ls = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(u_spotlightPos - fragPosition);
    float diff = max(dot(N, Ls), 0.0);
    float spec = pow(max(dot(N, normalize(Ls + V)), 0.0), 36.0);
    float shadow = shadowAt(fragPosLightSpace);

    vec3 basalt = mix(vec3(0.038, 0.024, 0.024), vec3(0.145, 0.072, 0.056), crustN);
    // Recessed carved channel is darker obsidian when cooled
    basalt = mix(basalt, vec3(0.022, 0.014, 0.014), arcChannel * (1.0 - litEdge) * 0.75);
    vec3 col = basalt * (0.34 + 0.90 * diff * (1.0 - 0.6 * shadow)) + u_lightColor * spec * 0.18;

    // Heat color ramp for active / low / critical / flagged molten fissures
    float pulse = 0.84 + 0.16 * sin(u_time * (halfUrg >= 2 ? 12.0 : 2.6) + crustN * 8.0);
    vec3 moltenLo = vec3(0.96, 0.22, 0.03);
    vec3 moltenHi = vec3(1.55, 0.98, 0.38);
    if (halfUrg == 1) {
        moltenHi = vec3(1.65, 1.15, 0.42);
    } else if (halfUrg == 2) {
        float beat = 0.5 + 0.5 * sin(u_time * 13.0);
        moltenLo = vec3(1.25, 0.12, 0.04);
        moltenHi = mix(vec3(1.75, 0.72, 0.20), vec3(2.10, 1.75, 1.25), beat);
    } else if (halfUrg == 3) {
        moltenLo = vec3(0.45, 0.04, 0.02);
        moltenHi = vec3(0.95, 0.14, 0.06);
    }

    float heat = clamp(
        arcChannel * litEdge * (0.45 + 0.65 * innerGroove) * mix(0.34, 1.05, halfAct)
        + moltenHead * arcChannel * (0.45 + 0.65 * halfAct)
        + surge * arcChannel * 0.65
        + innerRing * litEdge * (0.22 + 0.45 * halfAct),
        0.0, 1.35
    );
    vec3 arcCol = mix(moltenLo, moltenHi, clamp(heat * 0.85, 0.0, 1.0)) * pulse;
    col += arcCol * heat * (u_isDirectional != 0 ? 1.45 : 1.15);

    // Equatorial seam + fine basalt subsurface glow + perimeter lava contact
    float seamPulse = 0.72 + 0.28 * sin(u_time * 3.1 + qP.x * 5.0);
    vec3 seamCol = mix(vec3(0.95, 0.24, 0.03), vec3(1.45, 0.88, 0.30), seamGlow);
    col += seamCol * seamGlow * 1.15 * seamPulse;
    col += vec3(0.85, 0.22, 0.03) * fineCrack * (0.18 + 0.14 * max(u_topActive, u_botActive)) * (1.0 - arcChannel);
    col += vec3(1.15, 0.36, 0.06) * moatGlow * (0.85 + 0.25 * sin(u_time * 2.1 + ang * 3.0));

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.75), vec3(0.0)) * 0.48);
    }

    finalColor = vec4(col, clamp(discAlpha * u_alpha, 0.0, 1.0));
}
