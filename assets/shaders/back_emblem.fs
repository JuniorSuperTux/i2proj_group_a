#version 330
// Floating Back Emblem Shader: glowing double-ringed piece Kanji floating behind each fighter's back,
// assembling from swirling sand grains as the overhead emblem dissolves, with clean two-pass
// back-view overlay (no outfit clipping) and kinetic lock-in flash.
in vec3 fragPosition;
in vec2 fragTexCoord;
in vec3 fragNormal;

out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_seed;
uniform float u_alpha;
uniform float u_form;          // 0 = unformed, 0..1 = coalescing from particle sand, 1 = solid emblem
uniform float u_occludedPass;  // 1 = back-of-fighter view (depth test off), 0 = front-of-fighter view (depth test on)
uniform float u_flash;         // 0..1 lock-in flash pulse as overhead text finishes turning into emblem
uniform vec3 u_coreColor;
uniform vec3 u_glowColor;
uniform vec3 u_accentColor;
uniform int u_quality;
uniform int u_hdrMode;

float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
}

float sampleEmblem(vec2 uv) {
    if (uv.x < 0.01 || uv.x > 0.99 || uv.y < 0.01 || uv.y > 0.99) return 0.0;
    return texture(texture0, uv).a;
}

void main() {
    if (u_alpha <= 0.004 || u_form <= 0.004) discard;

    // Pass 1 (u_occludedPass > 0.5) renders ONLY when viewing the fighter's back (gl_FrontFacing),
    // with depth test disabled so capes/shields/packs never slice across the emblem.
    // Pass 2 (u_occludedPass <= 0.5) renders ONLY when viewing from the front (!gl_FrontFacing),
    // with normal depth testing so the fighter's torso naturally occludes it.
    if (u_occludedPass > 0.5) {
        if (!gl_FrontFacing) discard;
    } else {
        if (gl_FrontFacing) discard;
    }

    // Keep the piece Kanji reading left-to-right from both behind the back and oblique front views.
    vec2 uv = vec2(gl_FrontFacing ? fragTexCoord.x : (1.0 - fragTexCoord.x), fragTexCoord.y);
    vec2 d = uv - vec2(0.5);
    float r = length(d);
    float circleMask = 1.0 - smoothstep(0.46, 0.498, r);
    if (circleMask <= 0.001) discard;

    float t = u_time + u_seed * 4.3;
    float angle = atan(d.y, d.x);

    vec2 sampleUv = uv;
    float formMask = 1.0;
    float sandSpark = 0.0;
    float swirlDust = 0.0;
    float lockFlash = 0.0;

    if (u_form < 0.999) {
        float grain = hash(floor(uv * 115.0));
        float spiral = fract(angle / 6.2831853 + r * 1.45);
        float arrival = grain * 0.45 + spiral * 0.35 + clamp(1.0 - r * 2.0, 0.0, 1.0) * 0.20;
        float localForm = clamp((u_form * 1.32 - arrival) / 0.26, 0.0, 1.0);

        float whip = (1.0 - u_form);
        float swirlAng = whip * whip * 4.2;
        float ca = cos(swirlAng), sa = sin(swirlAng);
        mat2 rot = mat2(ca, -sa, sa, ca);
        vec2 swirlD = rot * d * (1.0 + whip * whip * 0.55);
        sampleUv = vec2(0.5) + mix(swirlD, d, localForm * localForm);

        formMask = smoothstep(0.06, 0.90, localForm);
        sandSpark = smoothstep(0.0, 0.25, localForm) * (1.0 - smoothstep(0.65, 1.0, localForm));

        // Swirling golden/cyan sand dust specks gathering inward across the disc while forming.
        float dustCell = hash(floor((rot * d + 0.5) * 84.0 + vec2(t * 3.0, -t * 2.2)));
        swirlDust = smoothstep(0.495, 0.18, r) * step(0.945, dustCell) * sin(u_form * 3.14159);
        float df = (u_form - 0.84) / 0.12;
        lockFlash = exp(-df * df) * 0.85;
    }

    float core = sampleEmblem(sampleUv);

    float auraInner = 0.0;
    float auraOuter = 0.0;
    int auraStep = (u_quality >= 2) ? 1 : 2;
    float auraNorm = (u_quality >= 2) ? 0.125 : 0.25;
    for (int i = 0; i < 8; i += auraStep) {
        float ang = float(i) * 0.78539816 + t * 0.28;
        vec2 dir = vec2(cos(ang), sin(ang));
        auraInner += sampleEmblem(sampleUv + dir * 0.015);
        auraOuter += sampleEmblem(sampleUv + dir * 0.036);
    }
    auraInner *= auraNorm;
    auraOuter *= auraNorm;

    // Subtle rotating dashed outer halo ring just outside the emblem's concentric rings.
    float dashes = 0.40 + 0.60 * max(0.0, sin(angle * 12.0 - t * 1.6));
    float outerBand = smoothstep(0.418, 0.426, r) - smoothstep(0.440, 0.448, r);
    float runeRing = outerBand * dashes;

    // Lock-in flash: expanding shockwave ring + incandescent core starburst when overhead text locks in.
    float flash = clamp(u_flash, 0.0, 1.0);
    float flashProg = 1.0 - flash;
    float shockR = mix(0.12, 0.485, 1.0 - flash * flash);
    float shockW = mix(0.055, 0.018, flashProg);
    float shockRing = exp(-pow((r - shockR) / max(shockW, 0.008), 2.0)) * flash * 1.35;
    float starRays = 0.65 + 0.35 * pow(max(0.0, cos(angle * 4.0 + t * 2.5)), 4.0);
    float coreStar = exp(-r * 6.2) * (flash * flash) * starRays * 1.65;
    float totalFlash = lockFlash + flash * 1.65;

    float shimmer = 0.90 + 0.12 * sin(uv.y * 14.0 + t * 3.4);
    float pulse = 0.90 + 0.10 * sin(t * 2.8);

    float bodyMask = smoothstep(0.16, 0.84, core);
    vec3 bodyCol = mix(u_glowColor, u_coreColor, smoothstep(0.34, 0.95, core)) * (1.35 * shimmer);
    vec3 haloCol = u_glowColor * auraInner * 0.92 + u_accentColor * (auraOuter * 0.70 + runeRing * 1.10);
    vec3 sandCol = mix(u_accentColor, u_coreColor, 0.65) * 1.85;
    vec3 flashCol = mix(u_accentColor, vec3(1.0, 0.98, 0.94), 0.72) * (shockRing + coreStar);

    vec3 rgb = ((bodyCol * bodyMask + haloCol * (1.0 - bodyMask * 0.30)) * formMask * (1.0 + totalFlash * 0.85)
             + sandCol * (sandSpark * (core * 1.25 + auraInner * 0.75) + swirlDust * 1.40)
             + flashCol) * pulse;
    float sideScale = gl_FrontFacing ? 1.0 : 0.62;
    float baseAlpha = clamp(core * 0.96 + auraInner * 0.56 + auraOuter * 0.28 + runeRing * 0.65, 0.0, 1.0) * formMask;
    float outAlpha = clamp(baseAlpha + sandSpark * (core * 0.85 + auraInner * 0.55) + swirlDust * 0.90
                         + (shockRing + coreStar) * 0.85, 0.0, 1.0)
                   * circleMask * sideScale * u_alpha;

    if (u_hdrMode == 0) {
        rgb = rgb / (vec3(1.0) + max(rgb - vec3(0.80), vec3(0.0)) * 0.42);
    }
    if (outAlpha < 0.005) discard;
    finalColor = vec4(rgb, outAlpha);
}
