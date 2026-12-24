#version 330
// Procedural 7-Segment Digital Clock Display Shader for 3D Battlefield Clocks.
// Renders razor-sharp digital MM:SS (or S:T.d under 10s), ghosted unlit segments,
// active-turn indicator, and segmented time-remaining bar tailored per battlefield:
//   u_style = 0 : SEA  (recessed lacquered wooden shrine digital glass + rain sheen)
//   u_style = 1 : SKY  (celestial twilight pearl-indigo digital tablet + gold filigree)
//   u_style = 2 : LAVA (charred volcanic obsidian tablet + seared molten rune numerals)
// Follows Graphics Settings: u_quality (0..3), u_rayTracing (0/1), u_hdrMode (0/1).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 u_digits;         // 4 digits: (d0, d1, d2, d3); negative = blank
uniform int u_sepMode;         // 0 = none, 1 = colon, 2 = decimal dot (between d2 and d3)
uniform float u_frac;          // 0..1 remaining time ratio
uniform float u_active;        // 0..1 active turn weight
uniform int u_urgency;         // 0 = normal, 1 = low (<=30s), 2 = critical (<=10s), 3 = flagged
uniform int u_style;           // 0 = SEA, 1 = SKY, 2 = LAVA
uniform vec3 u_teamColor;      // Red accent or Black cyan accent
uniform float u_sideSign;      // +1 Red, -1 Black
uniform float u_time;
uniform vec3 u_viewPos;
uniform float u_alpha;
uniform float u_rainStrength;
uniform float u_lightning;
uniform int u_quality;
uniform int u_rayTracing;
uniform int u_hdrMode;

float hash21(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float clockNoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
               mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x), u.y);
}

// Chamfered 7-segment bar SDF (horizontal when horiz=true, vertical when false)
float sdSegH(vec2 p, vec2 c, float hw, float hh) {
    vec2 q = abs(p - c);
    float d = max(q.x - hw, q.y - hh);
    // 45-degree chamfered digital tips
    float ch = (q.x + q.y) - (hw + hh * 0.65);
    return max(d, ch * 0.7071);
}

float sdSegV(vec2 p, vec2 c, float hw, float hh) {
    return sdSegH(p.yx, c.yx, hh, hw);
}

// Bitmask for 7 segments: bit0=top, 1=topL, 2=topR, 3=mid, 4=botL, 5=botR, 6=bot
int digitMask(int d) {
    if (d == 0) return 1 + 2 + 4 + 16 + 32 + 64;
    if (d == 1) return 4 + 32;
    if (d == 2) return 1 + 4 + 8 + 16 + 64;
    if (d == 3) return 1 + 4 + 8 + 32 + 64;
    if (d == 4) return 2 + 4 + 8 + 32;
    if (d == 5) return 1 + 2 + 8 + 32 + 64;
    if (d == 6) return 1 + 2 + 8 + 16 + 32 + 64;
    if (d == 7) return 1 + 4 + 32;
    if (d == 8) return 127;
    if (d == 9) return 1 + 2 + 4 + 8 + 32 + 64;
    return 0;
}

// Returns vec2(litDist, allSegsDist) in local digit space [-0.5..0.5, -0.5..0.5]
vec2 evalDigit(vec2 p, int digit) {
    // Slight digital italic slant
    p.x -= p.y * 0.08;
    float hw = 0.255;
    float hh = 0.056;
    float vx = 0.295;
    float vy = 0.205;
    float dTop  = sdSegH(p, vec2(0.0,  0.41), hw, hh);
    float dMid  = sdSegH(p, vec2(0.0,  0.00), hw * 0.94, hh);
    float dBot  = sdSegH(p, vec2(0.0, -0.41), hw, hh);
    float dTopL = sdSegV(p, vec2(-vx,  vy), hh, 0.175);
    float dTopR = sdSegV(p, vec2( vx,  vy), hh, 0.175);
    float dBotL = sdSegV(p, vec2(-vx, -vy), hh, 0.175);
    float dBotR = sdSegV(p, vec2( vx, -vy), hh, 0.175);

    float dAll = min(min(min(dTop, dMid), dBot), min(min(dTopL, dTopR), min(dBotL, dBotR)));
    if (digit < 0 || digit > 9) {
        return vec2(1e4, dAll);
    }
    int mask = digitMask(digit);
    float dLit = 1e4;
    if ((mask & 1)  != 0) dLit = min(dLit, dTop);
    if ((mask & 2)  != 0) dLit = min(dLit, dTopL);
    if ((mask & 4)  != 0) dLit = min(dLit, dTopR);
    if ((mask & 8)  != 0) dLit = min(dLit, dMid);
    if ((mask & 16) != 0) dLit = min(dLit, dBotL);
    if ((mask & 32) != 0) dLit = min(dLit, dBotR);
    if ((mask & 64) != 0) dLit = min(dLit, dBot);
    return vec2(dLit, dAll);
}

float sdBox2(vec2 p, vec2 b) {
    vec2 q = abs(p) - b;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
}

void main() {
    vec2 uv = fragTexCoord;
    // Flip Y so uv.y = 1 is top of screen and 0 is bottom
    vec2 p = vec2(uv.x, 1.0 - uv.y);

    // Outer rounded frame mask
    float frameD = sdBox2(p - vec2(0.5), vec2(0.475, 0.455)) - 0.025;
    if (frameD > 0.012) discard;
    float edgeAlpha = 1.0 - smoothstep(-0.005, 0.010, frameD);

    // Choose background material matching surrounding battlefield aesthetic
    vec3 bgCol;
    vec3 borderCol;
    if (u_style == 0) {
        // SEA: dark lacquered wood-recessed shrine display glass with warm bronze inlay trim
        vec3 baseWood = (u_sideSign > 0.0) ? vec3(0.085, 0.036, 0.026) : vec3(0.032, 0.044, 0.056);
        bgCol = mix(baseWood * 0.55, baseWood, 1.0 - length(p - vec2(0.5)) * 0.9);
        if (u_quality >= 2) {
            float grain = clockNoise(vec2(p.x * 26.0, p.y * 6.0));
            bgCol *= 0.88 + 0.22 * grain;
        }
        borderCol = mix(vec3(0.55, 0.42, 0.22), vec3(1.0, 0.80, 0.40), u_active);
    } else if (u_style == 1) {
        // SKY: celestial deep twilight-indigo glass with gilded gold-pearl rim
        bgCol = mix(vec3(0.055, 0.052, 0.115), vec3(0.11, 0.09, 0.19), p.y);
        if (u_quality >= 2) {
            float shimmer = clockNoise(p * 14.0 + vec2(u_time * 0.18, -u_time * 0.12));
            bgCol += vec3(0.05, 0.04, 0.08) * shimmer;
        }
        borderCol = mix(vec3(0.68, 0.58, 0.40), vec3(1.0, 0.90, 0.68), u_active);
    } else {
        // LAVA: charred volcanic obsidian slate with faint subsurface ember glow
        bgCol = vec3(0.035, 0.018, 0.015);
        if (u_quality >= 1) {
            float n = clockNoise(p * 11.0 + vec2(u_time * 0.08, -u_time * 0.05));
            float vein = 1.0 - smoothstep(0.0, 0.055, abs(n - 0.5));
            bgCol += vec3(0.32, 0.08, 0.015) * vein * (0.45 + 0.55 * u_active);
        }
        borderCol = mix(vec3(0.42, 0.20, 0.12), vec3(1.0, 0.54, 0.18), u_active);
    }

    // Active-turn LED colour & urgency ramp
    vec3 digitCol = u_teamColor;
    float pulse = 1.0;
    if (u_urgency == 1) {
        digitCol = mix(u_teamColor, vec3(1.0, 0.84, 0.34), 0.78);
        pulse = 0.92 + 0.08 * sin(u_time * 5.0);
    } else if (u_urgency == 2) {
        float beat = 0.5 + 0.5 * sin(u_time * 13.0);
        digitCol = mix(vec3(1.0, 0.18, 0.22), vec3(1.0, 0.92, 0.82), beat * 0.55);
        pulse = 0.88 + 0.38 * beat;
    } else if (u_urgency == 3) {
        digitCol = vec3(1.0, 0.16, 0.22);
        pulse = 0.72 + 0.28 * sin(u_time * 4.0);
    }

    // Evaluate 4 digital characters laid out across upper-center band (p.y in [0.30..0.86]).
    // Unrolled scalar slots for strict macOS OpenGL 3.3 Core GLSL compatibility.
    float dy = (p.y - 0.585) / 0.52;
    float dLit = 1e4;
    float dGhost = 1e4;

    float x0 = (u_sepMode == 2) ? 0.165 : 0.175;
    float x1 = (u_sepMode == 2) ? 0.355 : 0.365;
    float x2 = (u_sepMode == 2) ? 0.610 : 0.635;
    float x3 = (u_sepMode == 2) ? 0.845 : 0.825;

    int d0 = (u_digits.x < -0.5) ? -1 : int(u_digits.x + 0.5);
    int d1 = (u_digits.y < -0.5) ? -1 : int(u_digits.y + 0.5);
    int d2 = (u_digits.z < -0.5) ? -1 : int(u_digits.z + 0.5);
    int d3 = (u_digits.w < -0.5) ? -1 : int(u_digits.w + 0.5);

    if (abs(dy) < 0.72) {
        vec2 dp0 = vec2((p.x - x0) / 0.215, dy);
        if (abs(dp0.x) < 0.70) {
            vec2 r0 = evalDigit(dp0, d0);
            dLit = min(dLit, r0.x);
            dGhost = min(dGhost, r0.y);
        }
        vec2 dp1 = vec2((p.x - x1) / 0.215, dy);
        if (abs(dp1.x) < 0.70) {
            vec2 r1 = evalDigit(dp1, d1);
            dLit = min(dLit, r1.x);
            dGhost = min(dGhost, r1.y);
        }
        vec2 dp2 = vec2((p.x - x2) / 0.215, dy);
        if (abs(dp2.x) < 0.70) {
            vec2 r2 = evalDigit(dp2, d2);
            dLit = min(dLit, r2.x);
            dGhost = min(dGhost, r2.y);
        }
        vec2 dp3 = vec2((p.x - x3) / 0.215, dy);
        if (abs(dp3.x) < 0.70) {
            vec2 r3 = evalDigit(dp3, d3);
            dLit = min(dLit, r3.x);
            dGhost = min(dGhost, r3.y);
        }
    }

    // Colon or decimal separator
    float sepLit = 1e4;
    float sepGhost = 1e4;
    vec2 cpTop = vec2((p.x - 0.500) / 0.215, (p.y - 0.660) / 0.52);
    vec2 cpBot = vec2((p.x - 0.500) / 0.215, (p.y - 0.505) / 0.52);
    float dColon = min(length(cpTop) - 0.052, length(cpBot) - 0.052);
    sepGhost = dColon;
    if (u_sepMode >= 1) {
        float blink = (u_active > 0.5 && u_urgency < 3) ? step(0.18, fract(u_time)) : 1.0;
        if (u_sepMode == 2 || blink > 0.5) {
            sepLit = min(sepLit, dColon);
        }
    }
    if (u_sepMode == 2) {
        vec2 decP = vec2((p.x - 0.732) / 0.215, (p.y - 0.375) / 0.52);
        sepLit = min(sepLit, length(decP) - 0.055);
    }
    dLit = min(dLit, sepLit);
    dGhost = min(dGhost, sepGhost);

    // Crisp anti-aliased segment core + optional soft bloom halo scaled by u_quality
    float segCore = 1.0 - smoothstep(-0.018, 0.018, dLit);
    float segGhost = (1.0 - smoothstep(-0.014, 0.018, dGhost)) * (1.0 - segCore);
    float segHalo = 0.0;
    if (u_quality >= 1) {
        segHalo = exp(-max(dLit, 0.0) * 14.0) * (0.28 + 0.34 * u_active);
    }
    if (u_quality >= 3) {
        segHalo += exp(-max(dLit, 0.0) * 6.0) * (0.14 + 0.16 * u_active);
    }

    // Segmented digital progress bar along bottom strip (p.y in [0.13..0.22])
    float barMask = 0.0;
    float barLit = 0.0;
    if (p.y > 0.115 && p.y < 0.235 && p.x > 0.08 && p.x < 0.92) {
        float bx = (p.x - 0.08) / 0.84;
        float cells = 16.0;
        float cellU = fract(bx * cells);
        float cellIdx = (floor(bx * cells) + 0.5) / cells;
        float inCell = step(0.12, cellU) * step(cellU, 0.88) *
                       smoothstep(0.12, 0.135, p.y) * (1.0 - smoothstep(0.215, 0.23, p.y));
        barMask = inCell;
        barLit = inCell * step(cellIdx, clamp(u_frac, 0.0, 1.0) + 0.001);
    }

    // Subtle inner rim & filigree corners
    float innerRim = smoothstep(-0.022, -0.006, frameD) * (1.0 - smoothstep(-0.004, 0.006, frameD));
    float activeGlow = 0.38 + 0.62 * u_active;
    float litIntensity = mix(0.62, 1.65, u_active) * pulse;
    if (u_urgency >= 2) litIntensity *= 1.25;

    vec3 col = bgCol;
    // Recessed vignette inside glass
    float vig = 1.0 - smoothstep(0.32, 0.58, length((p - vec2(0.5)) * vec2(0.95, 1.15)));
    col *= (0.72 + 0.28 * vig);

    // Unlit ghost digital segments (classic authentic digital clock feel)
    col += mix(vec3(0.09, 0.09, 0.11), u_teamColor * 0.12, 0.45) * segGhost;
    col += vec3(0.08, 0.08, 0.10) * (barMask - barLit);

    // Lit digital segments + bright inner filament + bloom halo
    vec3 hotCore = mix(digitCol, vec3(1.0, 0.98, 0.94), 0.42 * u_active);
    col += hotCore * segCore * litIntensity;
    col += digitCol * segHalo * (0.85 * pulse);
    col += mix(digitCol, vec3(1.0, 0.96, 0.88), 0.22) * barLit * (0.45 + 0.85 * u_active) * pulse;

    // Fine digital scanlines on MEDIUM+ for crisp hardware feel (SEA & SKY)
    if (u_quality >= 1 && u_style != 2) {
        float scan = 0.94 + 0.06 * sin(p.y * 120.0);
        col *= scan;
    }

    // Border bezel glow
    col = mix(col, borderCol * (0.75 + 0.55 * u_active), innerRim * 0.85);

    // Glass Fresnel reflection & rain sheen when GI / higher quality enabled
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float fres = pow(1.0 - max(dot(N, V), 0.0), 3.5);
    if (u_rayTracing != 0 && u_quality >= 2) {
        vec3 sheenCol = (u_style == 0) ? vec3(0.45, 0.78, 0.95)
                      : (u_style == 1) ? vec3(1.0, 0.92, 0.82)
                                       : vec3(1.0, 0.48, 0.18);
        col += sheenCol * fres * 0.22;
    }
    if (u_style == 0 && u_rainStrength > 0.01 && u_quality >= 1) {
        float specBand = smoothstep(0.65, 0.98, sin(p.x * 4.5 + p.y * 3.0 + u_time * 0.4) * 0.5 + 0.5);
        col += vec3(0.55, 0.82, 1.0) * (0.06 * specBand + 0.18 * u_lightning) * u_rainStrength;
    }

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.85), vec3(0.0)) * 0.42);
    }

    finalColor = vec4(col, clamp(edgeAlpha * u_alpha, 0.0, 1.0));
}
