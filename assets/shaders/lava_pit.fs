#version 330
// Flowing & Bubbling Hot-Red Molten Lava Shader for walkable arena lava pits/craters.
// Matches lava.fs's burning-hot crimson/orange-gold palette while adding directional
// river/crater flow, 6-step parallax crust fissures, and prominent boiling surface bubbles
// with expanding concentric burst ripples.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform int u_flowMode;   // 0 = Riverside winding river flow, 1 = Crater convective swirl, 2 = Palace channel flow
uniform int u_hdrMode;

float hash21(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.5);
    return fract(p.x * p.y);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
        mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x),
        u.y
    );
}

float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 4; ++i) {
        v += a * vnoise(p);
        p = rot * p * 2.04 + vec2(1.7, 5.3);
        a *= 0.5;
    }
    return v;
}

// Compute local 2D magma velocity field aligned to the arena's terrain geometry
vec2 magmaVelocity(vec2 xz, out float edgeCool) {
    edgeCool = 0.0;
    if (u_flowMode == 1) {
        vec2 c0 = vec2(-9.5, -9.0);
        vec2 c1 = vec2( 9.5,  9.0);
        vec2 d0 = xz - c0;
        vec2 d1 = xz - c1;
        vec2 d = (dot(d0, d0) < dot(d1, d1)) ? d0 : d1;
        float dist = length(d);
        vec2 rad = d / max(dist, 0.08);
        vec2 tang = vec2(-rad.y, rad.x);
        edgeCool = smoothstep(1.30, 2.38, dist);
        return rad * 0.22 + tang * (0.24 * (1.0 - 0.35 * edgeCool));
    }
    if (u_flowMode == 2) {
        return vec2(0.03 * sin(xz.y * 0.4), 0.28);
    }
    float dzdx = -1.8 * 0.18 * cos(xz.x * 0.18);
    vec2 tang = normalize(vec2(1.0, dzdx));
    float riverZ = -1.8 * sin(xz.x * 0.18);
    float bankDist = abs(xz.y - riverZ);
    edgeCool = smoothstep(1.45, 2.95, bankDist);
    float speed = mix(0.48, 0.20, edgeCool);
    return tang * speed;
}

// Evaluate molten fissure field & basalt crust height (matching lava.fs fractured-crust feel)
vec2 sampleLavaField(vec2 w, vec2 vel, float t) {
    vec2 p1 = w - vel * t;
    vec2 p2 = w * 2.15 - vel * (t * 0.68) + vec2(3.7, -2.1);

    vec2 flowWarp = vec2(
        fbm(p1 * 0.62 + vec2(t * 0.05, -t * 0.04)),
        fbm(p1 * 0.62 + vec2(-t * 0.04 + 4.1, t * 0.06 + 2.3))
    );
    vec2 warped = p1 + (flowWarp - 0.5) * 1.9;

    float nMain = fbm(warped);
    float nSub  = fbm(p2 - (flowWarp - 0.5) * 1.1);

    float crack1 = 1.0 - smoothstep(0.0, 0.095, abs(nMain - 0.50));
    float crack2 = 1.0 - smoothstep(0.0, 0.050, abs(nSub  - 0.50));
    float hotPool = smoothstep(0.50, 0.74, nMain * 0.72 + nSub * 0.28);

    float molten = clamp(crack1 * 0.92 + crack2 * 0.54 + hotPool * 0.66, 0.0, 1.0);
    float crustH = clamp(1.0 - molten * 1.05, 0.0, 1.0);
    return vec2(molten, crustH);
}

// Prominent cellular boiling surface bubbles + concentric burst ripples that visibly deform
// the lava surface lighting, crust fracture, and incandescent heat.
// Returns vec4(normalOffset.x, normalOffset.y, domeHeat, popRippleHeat)
vec4 lavaBubbles(vec2 w, vec2 vel, float t, float moltenMask) {
    vec2 p = (w - vel * (t * 0.75)) * 1.32;
    vec2 ip = floor(p);
    vec2 fp = fract(p);

    vec2 nOff = vec2(0.0);
    float domeHeat = 0.0;
    float popRing = 0.0;

    for (int y = -1; y <= 1; ++y) {
        for (int x = -1; x <= 1; ++x) {
            vec2 g = vec2(float(x), float(y));
            vec2 id = ip + g;
            vec2 rnd = hash22(id);
            float rnd3 = hash21(id + vec2(19.3, 7.1));
            if (rnd3 < 0.30) continue;

            float rate = 0.36 + 0.30 * rnd.x;
            float phase = fract(t * rate + rnd.y * 6.3);
            vec2 center = g + 0.20 + 0.60 * rnd;
            vec2 rel = fp - center;
            float dist = length(rel);

            float maxR = 0.22 + 0.24 * rnd.y;
            if (phase < 0.64) {
                // Thick viscous blister dome swelling upward on the lava surface
                float u = phase / 0.64;
                float swell = sin(u * 1.570796);
                float rCur = maxR * (0.28 + 0.72 * swell);
                if (dist < rCur) {
                    float q = dist / max(rCur, 0.001);
                    float dome = sqrt(max(0.0, 1.0 - q * q));
                    float darkRim = smoothstep(0.55, 0.96, q);
                    // Pronounced 3D normal bulge across the swelling dome
                    nOff += (rel / max(rCur, 0.001)) * swell * 2.45;
                    // Glowing core stretches brighter right before bursting, framed by stretched rim
                    domeHeat = max(domeHeat, dome * (0.48 + 0.85 * u * u) * (1.0 - 0.55 * darkRim));
                }
            } else if (phase < 0.96) {
                // Violent pop: primary glowing shock-ring + trailing surface ripple + boiling crater splash
                float u = (phase - 0.64) / 0.32;
                float r1 = maxR * (0.65 + 0.85 * u);
                float r2 = maxR * (0.35 + 0.55 * u);
                float w1 = mix(0.075, 0.028, u);
                float w2 = mix(0.055, 0.022, u);
                float ring1 = exp(-pow((dist - r1) / max(w1, 0.01), 2.0)) * (1.0 - u);
                float ring2 = exp(-pow((dist - r2) / max(w2, 0.01), 2.0)) * (1.0 - u) * 0.65;
                float flashCore = exp(-pow(dist / max(maxR * 0.45, 0.05), 2.0)) * (1.0 - smoothstep(0.0, 0.35, u));
                float totalPop = ring1 * 1.55 + ring2 + flashCore * 1.35;
                popRing = max(popRing, totalPop);
                nOff += (rel / max(dist, 0.02)) * (ring1 - ring2 * 0.5) * 2.15;
            }
        }
    }
    float mask = smoothstep(0.14, 0.52, moltenMask);
    return vec4(nOff * mask, domeHeat * mask, popRing * mask);
}

void main() {
    float t = u_time;
    vec2 xz = fragPosition.xz;
    float edgeCool = 0.0;
    vec2 vel = magmaVelocity(xz, edgeCool);

    vec3 V = normalize(u_viewPos - fragPosition);
    vec2 w0 = xz * 0.62;

    // 6-step parallax occlusion into deep glowing red magma cracks beneath dark basalt crust
    vec2 parallaxDir = -V.xz / max(V.y, 0.30) * 0.075;
    vec2 w = w0;
    vec2 field = sampleLavaField(w, vel, t);
    float curLayer = 1.0;
    float stepLayer = 1.0 / 6.0;
    for (int i = 0; i < 6; ++i) {
        if (curLayer <= field.y) break;
        w += parallaxDir * stepLayer;
        curLayer -= stepLayer;
        field = sampleLavaField(w, vel, t);
    }

    float molten = field.x;
    float crustH = field.y;

    // Prominent surface-deforming lava bubbles & expanding pop ripples
    vec4 bub = lavaBubbles(w, vel, t, molten);

    // Sub-surface molten magma glow peeking from deeper parallax layer
    float subMagma = sampleLavaField(w0 + parallaxDir * 0.85, vel, t).x;

    float heat = clamp(molten * (1.06 - 0.30 * edgeCool) + subMagma * 0.22 + bub.z * 0.58 + bub.w * 0.85, 0.0, 1.0);
    heat *= 0.84 + 0.16 * sin(t * 2.1 + w.x * 1.6 + w.y * 1.4);

    // Perturbed basalt crust + vertex heave normal + bold boiling bubble dome/ripple normals
    float eps = 0.024;
    float hx = sampleLavaField(w + vec2(eps, 0.0), vel, t).y;
    float hz = sampleLavaField(w + vec2(0.0, eps), vel, t).y;
    vec3 baseN = normalize(fragNormal);
    vec3 N = normalize(baseN + vec3((crustH - hx) * 2.8 + bub.x * 1.85, 0.0, (crustH - hz) * 2.8 + bub.y * 1.85));

    // Dark rough volcanic basalt crust
    float rockGrain = fbm(w * 4.0 - vel * t * 0.4);
    vec3 crust = mix(vec3(0.042, 0.022, 0.022), vec3(0.155, 0.068, 0.052), rockGrain);
    vec3 L = normalize(vec3(0.35, 0.88, -0.32));
    float diff = max(dot(N, L), 0.0);
    // Glossy liquid-magma highlight on swelling domes + cooled basalt specular
    float domeSpec = pow(max(dot(N, normalize(L + V)), 0.0), 36.0);
    float spec = domeSpec * (0.25 + 0.85 * clamp(bub.z + bub.w * 0.5, 0.0, 1.0) + (1.0 - heat) * 0.65);
    float rimGlow = pow(1.0 - max(dot(N, V), 0.0), 2.3) * smoothstep(0.08, 0.52, heat);
    vec3 litCrust = crust * (0.38 + 0.85 * diff) + vec3(1.05, 0.28, 0.06) * (spec * 0.38 + rimGlow * 0.62);

    // Burning hot red-dominant lava.fs palette
    vec3 cDeepRed  = vec3(0.84, 0.055, 0.008);
    vec3 cHotRed   = vec3(1.62, 0.21,  0.020);
    vec3 cFieryOrg = vec3(2.25, 0.64,  0.068);
    vec3 cGoldCore = vec3(2.75, 1.48,  0.36);

    vec3 moltenCol = mix(cDeepRed, cHotRed, smoothstep(0.08, 0.42, heat));
    moltenCol = mix(moltenCol, cFieryOrg, smoothstep(0.44, 0.78, heat));
    moltenCol = mix(moltenCol, cGoldCore, smoothstep(0.80, 1.00, heat));
    // Vivid red-gold burst ripples and glowing pressurized bubble domes
    moltenCol += vec3(1.95, 0.62, 0.12) * bub.w + vec3(1.15, 0.24, 0.03) * bub.z + vec3(1.35, 0.72, 0.22) * domeSpec * bub.z * 0.55;

    float moltenMask = smoothstep(0.10, 0.58, heat);
    vec3 col = mix(litCrust, moltenCol, moltenMask);

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + col * 0.34);
    }
    finalColor = vec4(col, 1.0);
}
