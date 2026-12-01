#version 330
// Flowing Molten Lava Shader for walkable arena lava river pits (Riverside Lava),
// volcanic crater lava pools (Scarred Land Lava), and Imperial Palace magma channels.
// Features dual-phase directional/convective flow, 6-step parallax fissure depth,
// drifting fractured basalt crust, bubbling magma hotspots, and HDR emissive veins.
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
        p = rot * p * 2.05 + vec2(1.7, 5.3);
        a *= 0.5;
    }
    return v;
}

// Compute local 2D magma velocity field aligned to the arena's terrain geometry
vec2 magmaVelocity(vec2 xz, out float edgeCool) {
    edgeCool = 0.0;
    if (u_flowMode == 1) {
        // Scarred Land Lava: two volcanic crater pools centered at (-9.5, -9.0) and (9.5, 9.0)
        vec2 c0 = vec2(-9.5, -9.0);
        vec2 c1 = vec2( 9.5,  9.0);
        vec2 d0 = xz - c0;
        vec2 d1 = xz - c1;
        vec2 d = (dot(d0, d0) < dot(d1, d1)) ? d0 : d1;
        float dist = length(d);
        vec2 rad = d / max(dist, 0.08);
        vec2 tang = vec2(-rad.y, rad.x);
        edgeCool = smoothstep(1.35, 2.38, dist);
        // Upwelling outward push from hot center + slow volcanic vortex swirl
        return rad * 0.24 + tang * (0.28 * (1.0 - 0.35 * edgeCool));
    }
    if (u_flowMode == 2) {
        // Imperial Palace magma channels: steady slow flow along Z
        return vec2(0.04 * sin(xz.y * 0.4), 0.34);
    }
    // Riverside Lava: follow carved river curve z_center(x) = -1.8 * sin(x * 0.18)
    float dzdx = -1.8 * 0.18 * cos(xz.x * 0.18);
    vec2 tang = normalize(vec2(1.0, dzdx));
    float riverZ = -1.8 * sin(xz.x * 0.18);
    float bankDist = abs(xz.y - riverZ);
    edgeCool = smoothstep(1.45, 2.95, bankDist);
    // Faster molten core in mid-channel, slower viscous drag near the rocky banks
    float speed = mix(0.62, 0.26, edgeCool);
    return tang * speed;
}

// Evaluate molten fissure field & basalt crust height at world XZ with continuous advection
vec2 sampleLavaField(vec2 w, vec2 vel, float t) {
    // Domain-warped organic flow drift
    vec2 p1 = w - vel * t;
    vec2 p2 = w * 1.65 - vel * (t * 0.72) + vec2(3.7, -2.1);

    float warpA = fbm(p1 * 0.55 + vec2(t * 0.06, -t * 0.05));
    float warpB = fbm(p1 * 0.55 + vec2(-t * 0.05 + 4.1, t * 0.07 + 2.3));
    vec2 warp = (vec2(warpA, warpB) - 0.5) * 1.45;

    float nMain = fbm(p1 + warp);
    float nSub  = fbm(p2 - warp * 0.85);

    // Wide incandescent molten rivers + sharp branching magma fractures
    float ridge1 = 1.0 - smoothstep(0.0, 0.105, abs(nMain - 0.50));
    float ridge2 = 1.0 - smoothstep(0.0, 0.058, abs(nSub  - 0.48));
    float pool   = smoothstep(0.56, 0.78, nMain * 0.65 + nSub * 0.35);

    float molten = clamp(ridge1 * 0.92 + ridge2 * 0.55 + pool * 0.68, 0.0, 1.0);
    // Basalt crust stands proud (1.0) over sunken liquid fissures (0.0)
    float crustH = clamp(1.0 - molten * 1.05, 0.0, 1.0);
    return vec2(molten, crustH);
}

void main() {
    float t = u_time;
    vec2 xz = fragPosition.xz;
    float edgeCool = 0.0;
    vec2 vel = magmaVelocity(xz, edgeCool);

    vec3 V = normalize(u_viewPos - fragPosition);
    vec2 w0 = xz * 0.68;

    // 6-step parallax occlusion into sunken molten fissures beneath floating basalt crust
    vec2 parallaxDir = -V.xz / max(V.y, 0.30) * 0.065;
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

    // Convective bubbling magma blisters pulsing slowly inside hot pools
    vec2 bUv = (w - vel * t * 0.85) * 2.4;
    float bNoise = vnoise(bUv + vec2(sin(t * 0.8), cos(t * 0.7)) * 0.35);
    float bubble = smoothstep(0.72, 0.94, bNoise) * smoothstep(0.35, 0.85, molten)
                 * (0.55 + 0.45 * sin(t * 3.8 + bNoise * 18.0));

    // Cooling near rocky banks / crater rims thickens the basalt crust while keeping glowing veins
    float heat = clamp(molten * (1.08 - 0.36 * edgeCool) + bubble * 0.48, 0.0, 1.0);
    // Subtle thermal breathing wave
    heat *= 0.88 + 0.12 * sin(t * 2.2 + w.x * 1.9 + w.y * 1.7);

    // Perturbed basalt crust normal for crisp volcanic rock relief & warm molten rim-bounce
    float eps = 0.025;
    float hx = sampleLavaField(w + vec2(eps, 0.0), vel, t).y;
    float hz = sampleLavaField(w + vec2(0.0, eps), vel, t).y;
    vec3 N = normalize(vec3((crustH - hx) * 3.2, 1.0, (crustH - hz) * 3.2));

    // Dark porous volcanic basalt crust with faint cooling red-char edges
    float rockGrain = fbm(w * 3.8 - vel * t * 0.45);
    vec3 crustDark = vec3(0.038, 0.022, 0.020);
    vec3 crustMid  = vec3(0.115, 0.058, 0.046);
    vec3 crustCol  = mix(crustDark, crustMid, rockGrain);

    // Subtle specular glint on glassy cooled obsidian-basalt plates
    vec3 L = normalize(vec3(0.35, 0.88, -0.32));
    float diff = max(dot(N, L), 0.0);
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 42.0) * (1.0 - heat);
    float rimGlow = pow(1.0 - max(dot(N, V), 0.0), 2.6) * smoothstep(0.08, 0.55, heat);
    vec3 litCrust = crustCol * (0.45 + 0.75 * diff) + vec3(0.95, 0.42, 0.14) * (spec * 0.24 + rimGlow * 0.55);

    // Incandescent blackbody molten magma palette: deep blood-red -> blazing orange -> gold -> white-hot core
    vec3 mRed    = vec3(0.92, 0.11, 0.012);
    vec3 mOrange = vec3(2.25, 0.58, 0.055);
    vec3 mGold   = vec3(3.15, 1.82, 0.34);
    vec3 mWhite  = vec3(3.90, 3.25, 1.85);

    vec3 magma = mix(mRed, mOrange, smoothstep(0.10, 0.45, heat));
    magma = mix(magma, mGold,  smoothstep(0.45, 0.78, heat));
    magma = mix(magma, mWhite, smoothstep(0.78, 0.99, heat));
    magma += vec3(1.15, 0.75, 0.22) * bubble;

    // Blend fractured crust over flowing magma with crisp glowing fissure walls
    float moltenMask = smoothstep(0.12, 0.62, heat);
    vec3 col = mix(litCrust, magma, moltenMask);

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + col * 0.34);
    }
    finalColor = vec4(col, 1.0);
}
