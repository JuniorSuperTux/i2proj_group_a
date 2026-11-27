#version 330 core
// Charged bow sigil & release shockwave shader:
//   u_mode == 0 (Charging):
//     1. Fade-in large luminous translucent aura ring
//     2. Ring contracts steadily smaller as u_charge climbs 0 -> 1
//     3. At full charge (u_charge >= 0.99), shines brightly and transforms into a crisp
//        6-petal radiant emblem sigil with softly tapered diagonal star-burst rays
//   u_mode == 1 (Release Explosion):
//     Large expanding translucent luminous shockwave dome + radiant burst flash on shot release.
//   u_mode == 2 (Full-Charge Completion Ring):
//     Wide expanding luminous shock ring that sweeps far outward and fades when hitting 100% charge.

in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform float u_time;
uniform float u_charge;     // 0..1 while charging; 0..1 normalized age for modes 1 & 2
uniform float u_fullTime;   // seconds since reaching 100% charge (0 while < 100%)
uniform vec3  u_color;      // primary luminous hue
uniform int   u_mode;       // 0 = charge ring/emblem, 1 = release explosion dome, 2 = full-charge expanding ring

void main() {
    vec2 p = (fragTexCoord - vec2(0.5)) * 2.0;   // -1..+1
    float r = length(p);
    if (r > 1.0) discard;
    float edgeMask = smoothstep(1.0, 0.72, r);   // soft outer falloff so beams never clip hard
    float rimEdge = smoothstep(1.0, 0.91, r);    // generous edge for wide expanding shock rings
    float ang = atan(p.y, p.x);

    vec3 coreWhite = vec3(1.0, 0.98, 0.82);
    vec3 rimCol = u_color;

    if (u_mode == 2) {
        // ── Full-Charge Completion Ring: fast mid-sized shock ring sweeping outward and fading ──
        float age = clamp(u_charge, 0.0, 1.0);
        float ease = 1.0 - pow(1.0 - age, 2.8);
        float fade = pow(1.0 - age, 1.55);
        float ringR = 0.20 + 0.74 * ease;
        float ringW = mix(0.024, 0.036, ease);
        float mainRing = exp(-pow((r - ringR) / ringW, 2.0));
        float outerHalo = exp(-pow((r - ringR) / (ringW * 3.0), 2.0)) * 0.42;
        float innerMist = (1.0 - smoothstep(ringR - 0.05, ringR + 0.03, r))
                        * pow(clamp(r / max(ringR, 0.08), 0.0, 1.0), 3.6) * 0.34;
        float alpha = (mainRing * 1.15 + outerHalo + innerMist) * fade * rimEdge;
        vec3 col = mix(rimCol, coreWhite, clamp(mainRing * 0.55 + (1.0 - age) * 0.25, 0.0, 0.88));
        col *= (1.15 + 0.35 * (1.0 - age));
        if (alpha < 0.008) discard;
        finalColor = vec4(col * alpha, clamp(alpha, 0.0, 1.0));
        return;
    }

    if (u_mode == 1) {
        // ── Release Explosion Dome & Wide Expanding Shockwave Ring ──
        float age = clamp(u_charge, 0.0, 1.0);
        float ease = 1.0 - pow(1.0 - age, 2.2);
        float fade = pow(1.0 - age, 1.25);

        float outerR = 0.16 + 0.79 * ease;
        // Translucent glowing bubble with bright Fresnel outer shell
        float inBubble = 1.0 - smoothstep(outerR - 0.05, outerR + 0.035, r);
        float fresnel = pow(clamp(r / max(outerR, 0.05), 0.0, 1.0), 3.2) * inBubble;
        float shellRim = exp(-pow((r - outerR) / 0.038, 2.0));

        // Inner expanding shockwave ring + crisp burst core
        float innerR = 0.08 + 0.58 * ease;
        float innerRing = exp(-pow((r - innerR) / 0.026, 2.0)) * (1.0 - age * 0.60);
        float coreBurst = exp(-r * r * (14.0 + 24.0 * age)) * pow(1.0 - age, 1.7);

        // Diagonal star-burst rays right on release
        float crossRays = pow(max(0.0, abs(cos(ang - 0.52))), 32.0)
                        + pow(max(0.0, abs(sin(ang - 0.52))), 32.0);
        crossRays *= exp(-r * 2.6) * edgeMask * pow(1.0 - age, 2.0);

        float alpha = (0.15 * inBubble + 0.52 * fresnel + 1.15 * shellRim + 0.65 * innerRing
                     + 1.05 * coreBurst + 0.80 * crossRays) * fade * rimEdge;
        vec3 col = mix(rimCol, coreWhite, clamp(coreBurst * 0.8 + 0.45 * shellRim + 0.65 * crossRays, 0.0, 1.0));
        col *= (1.15 + 0.50 * (1.0 - age));
        if (alpha < 0.008) discard;
        finalColor = vec4(col * alpha, clamp(alpha, 0.0, 1.0));
        return;
    }

    // ── Mode 0: Fade-In Shrinking Ring -> Crisp 6-Petal Radiant Emblem ──
    float chg = clamp(u_charge, 0.0, 1.0);
    float fadeIn = smoothstep(0.0, 0.16, chg);
    float full = smoothstep(0.96, 1.0, chg);
    float morph = full * smoothstep(0.0, 0.12, u_fullTime + 0.02);
    float shinePop = full * exp(-u_fullTime * 6.5);
    float pulse = 1.0 + 0.035 * sin(u_time * 12.0) * full;

    // 1) Ring radius: starts big (0.86), contracts steadily smaller down to 0.36, settles at 0.42 as emblem
    float ringR = mix(0.86, 0.36, pow(chg, 0.85));
    ringR = mix(ringR, 0.42 * pulse, morph);
    float ringW = mix(0.026, 0.030, chg) + 0.010 * shinePop;

    // Luminous contracting ring + soft translucent inner mist (fades down as emblem takes over so petals stay crisp!)
    float ringLine = exp(-pow((r - ringR) / ringW, 2.0)) * (1.0 - 0.35 * morph);
    float ringHalo = exp(-pow((r - ringR) / (ringW * 3.4), 2.0)) * (0.34 - 0.14 * morph);
    float innerFill = (1.0 - smoothstep(ringR * 0.82, ringR + 0.04, r)) * mix(0.10 + 0.14 * chg, 0.06, morph);
    float bubbleEdge = pow(clamp(r / max(ringR, 0.1), 0.0, 1.0), 4.5)
                     * (1.0 - smoothstep(ringR - 0.02, ringR + 0.04, r)) * (0.24 + 0.18 * chg) * (1.0 - 0.55 * morph);

    // Subtle secondary echo ring sweeping inward during charge
    float echoR = clamp(ringR + 0.15 * (1.0 - chg), 0.2, 0.94);
    float echoRing = exp(-pow((r - echoR) / 0.018, 2.0)) * 0.30 * (1.0 - morph);

    // Center spark dot (tight so it doesn't wash out the 6 petals)
    float coreSize = mix(0.038, 0.072, chg) + 0.025 * shinePop;
    float core = exp(-pow(r / coreSize, 2.0)) * (0.40 + 0.55 * chg + 0.45 * shinePop);

    // 2) Crisp 6-Petal Radiant Emblem Sigil at 100% (Image 2!)
    float rotAng = ang - u_time * 0.45;
    float u = r / max(ringR, 0.08);
    float inDisk = 1.0 - smoothstep(0.96, 1.06, u);
    // 6 crisp glowing spokes + outer emblem rim + petal inner scalloped ring
    float spokeWave = abs(sin(rotAng * 3.0));       // 0 on the 6 spokes, 1 inside the 6 petals
    float spokeWidth = mix(0.22, 0.095, clamp(u, 0.0, 1.0));
    float spokes = exp(-pow(spokeWave / max(spokeWidth, 0.045), 2.0)) * inDisk;
    // Soft translucent golden glow inside the 6 petal pockets (kept low so the 6 dark/gold pockets pop!)
    float petalGlow = smoothstep(0.24, 0.86, u) * smoothstep(0.22, 0.60, spokeWave) * inDisk * 0.22;
    float emblemRim = exp(-pow((r - ringR * 0.96) / 0.030, 2.0));
    float emblemInnerRing = exp(-pow((r - ringR * 0.26) / 0.024, 2.0)) * 0.70;
    float emblem = morph * (emblemRim * 1.10 + spokes * 0.92 + emblemInnerRing + petalGlow);

    // 3) Crisp diagonal 4-ray star-burst light beams (softly tapered before r=1.0!)
    float flareAng = ang - 0.52;
    float beam1 = pow(max(0.0, abs(cos(flareAng))), 56.0);
    float beam2 = pow(max(0.0, abs(sin(flareAng))), 56.0);
    float beamFalloff = exp(-r * (2.1 - 0.5 * shinePop)) * edgeMask;
    float starBeams = (morph * 0.78 + shinePop * 1.15) * (beam1 + beam2) * beamFalloff;

    float intensity = (ringLine * (0.85 + 0.35 * chg)
                     + ringHalo
                     + innerFill
                     + bubbleEdge
                     + echoRing
                     + core
                     + emblem
                     + starBeams) * fadeIn;

    // Keep golden/amber richness in the petals & rings; only white-hot at the exact spokes, rim, & core
    float whiteMix = clamp(core * 0.65 + ringLine * 0.35 + morph * (spokes * 0.48 + emblemRim * 0.45) + starBeams * 0.72 + shinePop * 0.30, 0.0, 0.88);
    vec3 col = mix(rimCol, coreWhite, whiteMix);
    col *= (1.02 + 0.20 * chg + 0.22 * morph + 0.42 * shinePop);

    float alpha = clamp(intensity, 0.0, 0.95);
    if (alpha < 0.008) discard;
    finalColor = vec4(col * alpha, alpha);
}
