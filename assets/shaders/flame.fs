#version 330
// Volumetric Real-time 3D Fire Fragment Shader.
// Multi-octave domain-warped turbulent FBM, view-dependent Fresnel volume softening,
// physical blackbody fire color ramp (blue-white fuel core -> white-gold -> amber ->
// crimson outer tongues), and rising detached sparks.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in float fragTip;
in float fragSeed;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform int u_hdrMode;
uniform int u_quality;

float hash21(vec2 p) {
    p = fract(p * vec2(127.1, 311.7));
    p += dot(p, p + 34.5);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(hash21(i), hash21(i + vec2(1.0, 0.0)), f.x),
        mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), f.x),
        f.y
    );
}

float fbm2(vec2 p) {
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    float v = 0.6667 * vnoise(p);
    p = rot * p * 2.04 + vec2(1.7, 3.1);
    v += 0.3333 * vnoise(p);
    return v;
}

float fbm3(vec2 p) {
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    float v = 0.5714 * vnoise(p);
    p = rot * p * 2.04 + vec2(1.7, 3.1);
    v += 0.2857 * vnoise(p);
    p = rot * p * 2.04 + vec2(1.7, 3.1);
    v += 0.1429 * vnoise(p);
    return v;
}

// Smooth physical blackbody fire ramp from dark ember soot -> crimson -> amber -> white-gold
vec3 fireBlackbody(float h) {
    vec3 cSoot    = vec3(0.22, 0.03, 0.005);
    vec3 cCrimson = vec3(1.45, 0.16, 0.018);
    vec3 cOrange  = vec3(2.55, 0.82, 0.09);
    vec3 cGold    = vec3(3.20, 2.05, 0.55);
    vec3 cWhite   = vec3(3.85, 3.55, 2.75);

    vec3 col = mix(cSoot, cCrimson, smoothstep(0.02, 0.22, h));
    col = mix(col, cOrange, smoothstep(0.20, 0.52, h));
    col = mix(col, cGold,   smoothstep(0.50, 0.78, h));
    col = mix(col, cWhite,  smoothstep(0.76, 0.98, h));
    return col;
}

void main() {
    float t = u_time;
    float tip = clamp(fragTip, 0.0, 1.0);

    // View-angle thickness: dense hot core facing camera, soft feathery silhouette at grazing edges
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    float ndotv = abs(dot(N, V));
    float volumeRim = pow(clamp(ndotv, 0.0, 1.0), 0.78);

    // Cylindrical seamless-feeling coordinates + world offset for multi-octave rising turbulence
    float angCoord = fragTexCoord.x * 6.2831853;
    vec2 baseUv = vec2(sin(angCoord) * 1.45 + cos(angCoord) * 1.45 + fragSeed * 0.7, tip * 3.1);

    // Domain warp: rising curl eddies twist the flame tongues organically (quality-scaled)
    float turb1;
    float turb2;
    if (u_quality <= 0) {
        turb1 = fbm2(baseUv * 1.9 + vec2(fragSeed, -t * 5.2));
        turb2 = vnoise(baseUv * 3.8 + vec2(t * 0.8, -t * 8.0));
    } else if (u_quality == 1) {
        vec2 warp = vec2(
            vnoise(baseUv * 1.35 + vec2(fragSeed, -t * 3.4)) - 0.5,
            vnoise(baseUv * 1.65 + vec2(-fragSeed * 0.6 + 4.2, -t * 4.7)) - 0.5
        );
        turb1 = fbm2(baseUv * 1.9 + warp * 1.15 + vec2(0.0, -t * 5.2));
        turb2 = vnoise(baseUv * 4.1 - warp * 0.85 + vec2(t * 0.9, -t * 8.4));
    } else {
        vec2 warp = vec2(
            fbm2(baseUv * 1.35 + vec2(fragSeed, -t * 3.4)) - 0.5,
            fbm2(baseUv * 1.65 + vec2(-fragSeed * 0.6 + 4.2, -t * 4.7)) - 0.5
        );
        turb1 = fbm3(baseUv * 1.9 + warp * 1.15 + vec2(0.0, -t * 5.2));
        turb2 = fbm2(baseUv * 4.1 - warp * 0.85 + vec2(t * 0.9, -t * 8.4));
    }
    float flameNoise = turb1 * 0.66 + turb2 * 0.34;

    // Shape density: solid anchored base -> ragged licking tongues -> feathery evaporating tips
    float baseAnchor = smoothstep(0.0, 0.12, tip);
    float tipFade = smoothstep(1.02, 0.22, tip - (flameNoise - 0.46) * 0.68);
    float tongueCarve = smoothstep(0.24, 0.72, flameNoise + (1.0 - tip) * 0.48);
    float density = tipFade * tongueCarve * (0.35 + 0.65 * volumeRim) * (0.45 + 0.55 * baseAnchor);

    // Occasional tiny incandescent sparks detaching upward near the tips
    vec2 sparkGrid = vec2(fragTexCoord.x * 16.0 + fragSeed, tip * 10.0 - t * 6.8);
    vec2 sId = floor(sparkGrid);
    vec2 sF = fract(sparkGrid) - 0.5;
    float sRnd = hash21(sId);
    float sparkDot = step(0.91, sRnd) * exp(-dot(sF, sF) * 28.0) * smoothstep(0.25, 0.85, tip) * (1.0 - smoothstep(0.88, 1.0, tip));

    float alpha = clamp(density * 1.25 + sparkDot * 0.95, 0.0, 0.96);
    if (alpha < 0.015) discard;

    // Temperature field: hotter near base & dense core, cooler at wispy upper tips and outer rim
    float coreHeat = (1.0 - tip * 0.88) * (0.58 + 0.42 * volumeRim);
    float heat = clamp(coreHeat + (flameNoise - 0.44) * 0.56, 0.0, 1.0);
    vec3 col = fireBlackbody(heat);

    // Subtle hot blue-violet combustion hint right at the fuel-bed base (real wood/oil/magma flame!)
    float blueBase = (1.0 - smoothstep(0.0, 0.16, tip)) * smoothstep(0.35, 0.85, volumeRim) * (0.5 + 0.5 * turb2);
    col = mix(col, vec3(0.55, 0.85, 2.35), blueBase * 0.26);

    // Crackling brightness pulse + hot detached ember sparks
    float flicker = 0.86 + 0.18 * sin(t * 14.5 + fragSeed * 3.7) + 0.10 * sin(t * 27.0 - fragSeed);
    col = col * flicker + vec3(3.6, 2.1, 0.55) * sparkDot * 1.8;

    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + col * 0.36);
    }

    finalColor = vec4(col, alpha);
}
