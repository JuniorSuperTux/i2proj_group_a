#version 330
// Ground effects for the duel kits (CLAUDE.md 19.7), drawn as floor quads.
//   u_mode 0  burning zone: licking flames in the caster's team colour
//   u_mode 1  scorch mark: charred, cracked blotch that stays for the round
//   u_mode 2  stain: translucent team-coloured splash (Pawn bubble)
//   u_mode 3  warning circle: pulsing rim, fill grows with u_fill (0..1)
//   u_mode 4  warning lane: hazard chevrons scrolling along the lane (x = along)
//   u_mode 5  gravity vortex: u_fill < 1.0 = inward spiral suction; u_fill >= 1.0 = outward push burst
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform float u_time;
uniform int u_mode;
uniform vec3 u_color;
uniform float u_life;     // 1 -> 0 fade
uniform float u_fill;
uniform float u_seed;
uniform int u_batchMarks;

float hash(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.54;
    for (int i = 0; i < 3; ++i) { v += a * noise(p); p *= 2.07; a *= 0.5; }
    return v * 1.058;
}

void main() {
    vec2 c = fragTexCoord - 0.5;
    float r = length(c) * 2.0;                         // 0 centre .. 1 rim
    if (u_mode != 4 && r > 1.05) discard;
    float ang = atan(c.y, c.x);
    vec3 baseCol = (u_batchMarks != 0) ? fragColor.rgb : u_color;
    float seed = (u_batchMarks != 0) ? (fragColor.a * 64.0) : u_seed;
    vec4 col = vec4(0.0);
    if (u_mode == 0) {
        // irregular, lobed burning patch (22): outline from seamless angular noise + dents
        vec2 dir = vec2(cos(ang), sin(ang));
        float edge = 0.5 + 0.45 * fbm(dir * 1.6 + vec2(seed * 3.1, seed * 1.7))
                   + 0.12 * noise(dir * 4.0 + vec2(u_time * 0.4, seed));
        float body = 1.0 - smoothstep(edge - 0.22, edge, r);
        if (body < 0.01) discard;
        float fl = fbm(c * 6.0 + vec2(seed, -u_time * 1.6));
        float lick = smoothstep(0.35, 0.9, fl + 0.25 * (1.0 - r));
        vec3 fire = mix(baseCol, vec3(1.0, 0.55, 0.15), 0.35);       // team colour, but reads as fire
        vec3 hot = mix(fire, vec3(1.0, 0.95, 0.8), lick * 0.55);
        col = vec4(hot * (1.4 + 1.6 * lick), body * (0.35 + 0.65 * lick) * u_life);
    } else if (u_mode == 1) {
        float edge = 0.7 + 0.3 * fbm(vec2(ang * 3.0 + seed * 7.0, seed));
        float blot = 1.0 - smoothstep(edge - 0.3, edge, r);
        if (blot < 0.01) discard;
        float crack = smoothstep(0.47, 0.5, abs(fbm(c * 9.0 + seed) - 0.5) * 2.0);
        vec3 ash = mix(vec3(0.03, 0.025, 0.02), vec3(0.10, 0.08, 0.06), fbm(c * 14.0));
        vec3 ember = baseCol * (1.0 - crack) * 0.35 * smoothstep(0.9, 0.2, r);
        col = vec4(ash + ember, blot * 0.82 * u_life);
    } else if (u_mode == 2) {
        float edge = 0.6 + 0.4 * fbm(vec2(ang * 2.5 + seed * 5.0, seed));
        float blot = 1.0 - smoothstep(edge - 0.12, edge, r);
        if (blot < 0.01) discard;
        float rim = smoothstep(edge - 0.25, edge - 0.05, r) * blot;
        col = vec4(baseCol * (0.6 + 0.8 * rim), blot * (0.22 + 0.4 * rim) * u_life);
    } else if (u_mode == 3) {
        float pulse = 0.5 + 0.5 * sin(u_time * 10.0);
        float rim = smoothstep(0.90, 0.95, r) - smoothstep(0.97, 1.0, r);
        float fill = (1.0 - smoothstep(u_fill - 0.02, u_fill, r)) * (1.0 - smoothstep(0.96, 1.0, r));
        float dash = step(0.0, sin(ang * 16.0 + u_time * 4.0));
        col = vec4(baseCol * 1.6, (rim * (0.6 + 0.4 * pulse) * (0.5 + 0.5 * dash) + fill * 0.28) * u_life);
    } else if (u_mode == 4) {
        float across = abs(fragTexCoord.y - 0.5) * 2.0;
        float chevron = step(0.5, fract(fragTexCoord.x * 18.0 - across * 0.6 - u_time * 2.5));
        float border = smoothstep(0.82, 0.9, across);
        float pulse = 0.6 + 0.4 * sin(u_time * 9.0);
        col = vec4(baseCol * 1.5, (chevron * 0.22 + border * 0.6 * pulse) * (1.0 - smoothstep(0.95, 1.0, across)) * u_life);
    } else {
        float edgeMask = 1.0 - smoothstep(0.92, 1.0, r);
        if (u_fill < 0.995) {
            // Pull-in gravity vortex: 6 curved spiral arms + collapsing suction rings.
            float speed = 6.0 + 6.0 * u_fill;
            float spiral = pow(max(0.0, sin(ang * 6.0 + r * 7.5 - u_time * speed)), 3.0);
            float suckRings = pow(max(0.0, sin(r * 18.0 + u_time * 10.0)), 4.0) * (1.0 - r * 0.4);
            float outerRim = smoothstep(0.84, 0.93, r) * (0.45 + 0.55 * u_fill);
            float innerCore = exp(-r * r * 14.0) * (0.35 + 0.65 * u_fill);
            float inten = (spiral * 0.45 * (0.3 + 0.7 * (1.0 - r)) + suckRings * 0.40 + outerRim * 0.80 + innerCore * 0.70);
            vec3 hot = mix(baseCol, vec3(1.0, 0.95, 0.85), clamp(innerCore + outerRim * 0.4, 0.0, 0.75));
            col = vec4(hot * (1.2 + 0.8 * u_fill), inten * edgeMask * u_life);
        } else {
            // Push-out blast: expanding shock ring + radial wind-burst rays (u_life goes 1 -> 0).
            float p = 1.0 - u_life;
            float shockR = 0.12 + 0.86 * p;
            float ring = exp(-pow((r - shockR) / 0.085, 2.0));
            float rays = pow(max(0.0, sin(ang * 14.0 + u_time * 2.0)), 4.0) * (1.0 - abs(r - shockR) * 1.8);
            rays = max(0.0, rays) * (1.0 - p);
            vec3 hot = mix(baseCol, vec3(1.0, 0.98, 0.9), ring * 0.7);
            float a = (ring * 1.15 + rays * 0.55) * edgeMask * (1.0 - p * 0.85);
            col = vec4(hot * 2.0, clamp(a, 0.0, 1.0));
        }
    }
    if (col.a < 0.01) discard;
    finalColor = col;
}
