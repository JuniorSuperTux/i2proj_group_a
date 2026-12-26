#version 330
// Cinematic 3D World-Space Sky Dome Shader.
// Reconstructs the true 3D view ray from u_invVP so clouds, horizon glow, stars,
// and sun/moon disc rotate accurately with the third-person camera and align
// seamlessly with shadows, water reflections, and volumetric fog in-scattering.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D u_skyTex;        // Optional 360 deg equirectangular sky panorama
uniform int u_hasSkyTex;
uniform mat4 u_invVP;
uniform vec3 u_viewPos;
uniform vec2 u_resolution;
uniform float u_time;

uniform vec3 u_sunDir;             // Normalized direction TOWARD sun/moon
uniform vec3 u_sunColor;
uniform vec3 u_skyZenith;
uniform vec3 u_skyMid;
uniform vec3 u_skyHorizon;
uniform vec3 u_cloudLit;
uniform vec3 u_cloudDark;
uniform float u_skyExposure;
uniform float u_starStrength;
uniform float u_aurora;            // Christmas night: aurora curtains and the guiding star (0 = off)
uniform float u_lightningFlash;      // 0..1 dramatic storm forked lightning & sheet flash
uniform float u_lightningSeed;       // per-strike seed selecting random bolt shape & forks
uniform float u_lightningAz;         // world azimuth (radians) where the active bolt strikes
uniform int u_hdrMode;             // 1 = 16-bit float HDR, 0 = SDR-safe soft-shoulder output
uniform int u_quality;             // 0=LOW, 1=MEDIUM, 2=HIGH, 3=ULTRA (original 20-octave clouds)

const float PI = 3.14159265359;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float vnoise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float fbm5(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 5; ++i) {
        v += a * vnoise2(p);
        p = rot * p * 2.04 + vec2(7.3, 4.1);
        a *= 0.5;
    }
    return v;
}

float fbm3(vec2 p) {
    float v = 0.0;
    float a = 0.52;
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    for (int i = 0; i < 3; ++i) {
        v += a * vnoise2(p);
        p = rot * p * 2.06 + vec2(7.3, 4.1);
        a *= 0.5;
    }
    return v;
}

float fbm2(vec2 p) {
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    return 0.62 * vnoise2(p) + 0.38 * vnoise2(rot * p * 2.08 + vec2(5.1, 3.7));
}

float starField(vec3 rd) {
    vec2 sph = vec2(atan(rd.z, rd.x), asin(clamp(rd.y, -1.0, 1.0)));
    vec2 g = sph * vec2(85.0, 85.0);
    vec2 id = floor(g);
    vec2 f = fract(g) - 0.5;
    float h = hash21(id);
    if (h < 0.965) return 0.0;
    vec2 jitter = (vec2(hash21(id + 13.7), hash21(id + 29.1)) - 0.5) * 0.55;
    float d = length(f - jitter);
    float tw = 0.55 + 0.45 * sin(u_time * (1.8 + 4.0 * h) + h * 60.0);
    float mask = smoothstep(0.08, 0.48, rd.y);
    return smoothstep(0.11, 0.0, d) * tw * mask * ((h - 0.965) / 0.035);
}

// Sharp piecewise-linear fractal jagged stepped-leader displacement for realistic forked lightning bolts
float _boltZig(float y, float seed, float jagScale) {
    float s1 = y * 11.0 + seed * 37.1;
    float i1 = floor(s1), f1 = fract(s1);
    float z1 = mix(hash21(vec2(i1, seed * 19.3)) - 0.5, hash21(vec2(i1 + 1.0, seed * 19.3)) - 0.5, f1);

    float s2 = y * 31.0 + seed * 83.7;
    float i2 = floor(s2), f2 = fract(s2);
    float z2 = mix(hash21(vec2(i2, seed * 53.7)) - 0.5, hash21(vec2(i2 + 1.0, seed * 53.7)) - 0.5, f2);

    float s3 = y * 82.0 + seed * 131.9;
    float i3 = floor(s3), f3 = fract(s3);
    float z3 = mix(hash21(vec2(i3, seed * 97.1)) - 0.5, hash21(vec2(i3 + 1.0, seed * 97.1)) - 0.5, f3);

    float s4 = y * 190.0 + seed * 211.3;
    float i4 = floor(s4), f4 = fract(s4);
    float z4 = mix(hash21(vec2(i4, seed * 149.1)) - 0.5, hash21(vec2(i4 + 1.0, seed * 149.1)) - 0.5, f4);

    return (z1 * 0.125 + z2 * 0.044 + z3 * 0.015 + z4 * 0.005) * jagScale;
}

float _wrapAngle(float a) {
    return mod(a + PI, 2.0 * PI) - PI;
}

// Returns vec2(boltCoreGlow, cloudBurstFlash) for a truly randomized jagged multi-forked storm bolt
vec2 evalForkedLightning(float az, float elev, float azBolt, float seed, float flash) {
    float cloudBase = 0.29 + 0.15 * fract(seed * 7.13);
    float jagScale = 0.85 + 0.65 * fract(seed * 23.17);
    float tilt = (fract(seed * 13.73) - 0.5) * 0.46;
    float dx = _wrapAngle(az - azBolt);
    float absDx = abs(dx);

    // 1. Focused storm-cloud burst right at the bolt's upper cloud origin (restrained so sky never clips white!)
    float dCloud = length(vec2(dx * 1.15, (elev - cloudBase) * 2.4));
    float cloudGlow = exp(-dCloud * 4.4) * 0.72 + exp(-dCloud * 1.65) * 0.22;
    // Ocean-horizon glimmer directly beneath the strike point
    float horizonGlimmer = exp(-absDx * 5.2) * exp(-abs(elev) * 20.0) * 0.55;

    // Early out outside bolt bounding cone
    if (absDx > 0.48 || elev < -0.02 || elev > cloudBase + 0.12) {
        return vec2(0.0, (cloudGlow + horizonGlimmer) * flash);
    }

    // Main jagged stepped-leader trunk from cloudBase down to horizon (elev ~ 0.0)
    float trunkMask = smoothstep(-0.01, 0.015, elev) * (1.0 - smoothstep(cloudBase - 0.035, cloudBase + 0.03, elev));
    float mainX = _boltZig(elev, seed, jagScale) + (cloudBase - elev) * tilt;
    float dMain = abs(dx - mainX);
    float thickness = mix(0.0020, 0.0036, smoothstep(0.0, cloudBase, elev));
    float core = exp(-dMain / thickness) * 10.5 * trunkMask;
    float halo = exp(-dMain / (thickness * 6.5)) * 1.65 * trunkMask;

    // Forked branch 1 (upper major split + sub-fork!)
    float ySplit1 = cloudBase * (0.64 + 0.18 * fract(seed * 3.91));
    float dir1 = (fract(seed * 11.3) > 0.5) ? 1.0 : -1.0;
    float mainAt1 = _boltZig(ySplit1, seed, jagScale) + (cloudBase - ySplit1) * tilt;
    float b1Len = ySplit1 - elev;
    float b1Slope = 0.45 + 0.35 * fract(seed * 17.9);
    if (b1Len > 0.0 && b1Len < ySplit1 * 0.82) {
        float b1X = mainAt1 + dir1 * b1Len * b1Slope + _boltZig(elev * 1.3, seed + 0.37, jagScale * 0.65);
        float dB1 = abs(dx - b1X);
        float b1Fade = smoothstep(0.0, 0.012, b1Len) * (1.0 - smoothstep(ySplit1 * 0.44, ySplit1 * 0.82, b1Len));
        core += exp(-dB1 / (thickness * 0.68)) * 6.2 * b1Fade;
        halo += exp(-dB1 / (thickness * 4.8)) * 0.85 * b1Fade;

        // Sub-fork off Branch 1 for authentic fractal tree look
        float ySub = ySplit1 * 0.62;
        float subLen = ySub - elev;
        if (subLen > 0.0 && subLen < ySub * 0.62) {
            float b1AtSub = mainAt1 + dir1 * (ySplit1 - ySub) * b1Slope + _boltZig(ySub * 1.3, seed + 0.37, jagScale * 0.65);
            float subX = b1AtSub - dir1 * subLen * 0.38 + _boltZig(elev * 1.9, seed + 0.89, jagScale * 0.42);
            float dSub = abs(dx - subX);
            float subFade = smoothstep(0.0, 0.010, subLen) * (1.0 - smoothstep(ySub * 0.30, ySub * 0.62, subLen));
            core += exp(-dSub / (thickness * 0.48)) * 3.6 * subFade;
            halo += exp(-dSub / (thickness * 3.6)) * 0.48 * subFade;
        }
    }

    // Forked branch 2 (mid-lower opposite split)
    float ySplit2 = cloudBase * (0.42 + 0.16 * fract(seed * 5.71));
    float dir2 = -dir1;
    float mainAt2 = _boltZig(ySplit2, seed, jagScale) + (cloudBase - ySplit2) * tilt;
    float b2Len = ySplit2 - elev;
    float b2Slope = 0.38 + 0.34 * fract(seed * 29.3);
    if (b2Len > 0.0 && b2Len < ySplit2 * 0.85) {
        float b2X = mainAt2 + dir2 * b2Len * b2Slope + _boltZig(elev * 1.45, seed + 0.71, jagScale * 0.55);
        float dB2 = abs(dx - b2X);
        float b2Fade = smoothstep(0.0, 0.012, b2Len) * (1.0 - smoothstep(ySplit2 * 0.42, ySplit2 * 0.85, b2Len));
        core += exp(-dB2 / (thickness * 0.62)) * 5.2 * b2Fade;
        halo += exp(-dB2 / (thickness * 4.4)) * 0.72 * b2Fade;
    }

    // Forked branch 3 (random high twin-crown prong on ~60% of strikes!)
    if (fract(seed * 41.7) > 0.38) {
        float ySplit3 = cloudBase * (0.80 + 0.12 * fract(seed * 19.1));
        float dir3 = -dir1;
        float mainAt3 = _boltZig(ySplit3, seed, jagScale) + (cloudBase - ySplit3) * tilt;
        float b3Len = ySplit3 - elev;
        if (b3Len > 0.0 && b3Len < ySplit3 * 0.56) {
            float b3X = mainAt3 + dir3 * b3Len * 0.62 + _boltZig(elev * 1.25, seed + 0.53, jagScale * 0.60);
            float dB3 = abs(dx - b3X);
            float b3Fade = smoothstep(0.0, 0.012, b3Len) * (1.0 - smoothstep(ySplit3 * 0.28, ySplit3 * 0.56, b3Len));
            core += exp(-dB3 / (thickness * 0.58)) * 4.4 * b3Fade;
            halo += exp(-dB3 / (thickness * 4.0)) * 0.62 * b3Fade;
        }
    }

    float boltPower = pow(clamp(flash, 0.0, 1.0), 1.25);
    return vec2((core + halo) * boltPower, (cloudGlow + horizonGlimmer) * flash);
}

void main() {
    vec2 uv = gl_FragCoord.xy / max(u_resolution, vec2(1.0));
    vec4 ndcFar = vec4(uv * 2.0 - 1.0, 1.0, 1.0);
    vec4 worldFar = u_invVP * ndcFar;
    vec3 rd = normalize(worldFar.xyz / max(abs(worldFar.w), 1e-5) - u_viewPos);

    vec3 sunD = normalize(u_sunDir);
    float mu = dot(rd, sunD);
    float elev = rd.y;

    // 1. Deep dramatic anime-film gradient (rich dark teal zenith -> moody twilight mid -> blazing narrow horizon)
    float hUp = clamp(elev, 0.0, 1.0);
    vec3 grad = mix(u_skyHorizon * 0.85, u_skyMid, smoothstep(0.0, 0.16, hUp));
    grad = mix(grad, u_skyZenith, smoothstep(0.14, 0.62, hUp));
    vec3 belowCol = mix(u_skyHorizon * 0.82, u_skyZenith * 0.40, smoothstep(0.0, -0.35, elev));
    vec3 sky = (elev >= 0.0) ? grad : belowCol;

    // 2. Blend real Poly Haven 360 equirectangular panorama clouds with rich theatrical contrast
    if (u_hasSkyTex != 0) {
        float sunAz = atan(sunD.z, sunD.x);
        float az = atan(rd.z, rd.x) - sunAz + 0.35;
        float u = fract(az / (2.0 * PI) + 0.5);
        float v = clamp(0.5 - asin(clamp(elev, -1.0, 1.0)) / PI, 0.002, 0.998);
        vec3 pano = texture(u_skyTex, vec2(u, v)).rgb;
        pano = pow(max(pano, vec3(0.0)), vec3(2.2));
        float panoLuma = dot(pano, vec3(0.299, 0.587, 0.114));
        // High-drama cloud contrast: deep slate-teal gaps vs fiery backlit cloud edges!
        vec3 gradedPano = mix(u_skyZenith * 0.75, u_skyMid * 1.15, smoothstep(0.04, 0.30, panoLuma));
        gradedPano = mix(gradedPano, u_cloudLit * 0.95, smoothstep(0.32, 0.85, panoLuma));
        vec3 blended = mix(gradedPano, pano * 0.85, 0.30);
        float upperMask = smoothstep(-0.02, 0.14, elev);
        sky = mix(sky, blended, upperMask * 0.82);
    }

    // Pre-evaluate forked lightning once per pixel when a storm bolt is active
    vec2 lg = vec2(0.0);
    if (u_lightningFlash > 0.005 && elev > -0.03) {
        lg = evalForkedLightning(atan(rd.z, rd.x), elev, u_lightningAz, u_lightningSeed, u_lightningFlash);
    }

    // 3. Dramatic painterly sunset storm clouds streaking across the upper sky
    if (elev > -0.02) {
        float projH = max(elev + 0.05, 0.06);
        vec2 cUV = rd.xz / projH * 0.72;
        vec2 drift = vec2(u_time * 0.007, -u_time * 0.004);
        float c1, c2;
        if (u_quality >= 3) {
            // ULTRA: original uncompromised 4x 5-octave domain-warped storm clouds
            vec2 warp = vec2(fbm5(cUV * 0.85 + drift), fbm5(cUV * 0.85 - drift + 5.2));
            c1 = fbm5(cUV * 1.45 + warp * 1.05 + drift * 1.6);
            c2 = fbm5(cUV * 3.10 - warp * 0.60 - drift * 1.1 + 9.4);
        } else if (u_quality <= 0) {
            // LOW: ultra-fast 2-octave sky wisps over the 360 panorama
            c1 = fbm2(cUV * 1.35 + drift * 1.4);
            c2 = c1;
        } else {
            // MEDIUM / HIGH: fast 5-octave-total warped clouds
            float w0 = fbm2(cUV * 0.85 + drift);
            vec2 warp = vec2(w0, 1.0 - w0 * 0.85);
            c1 = fbm3(cUV * 1.45 + warp * 0.95 + drift * 1.6);
            c2 = vnoise2(cUV * 3.10 - warp * 0.55 - drift * 1.1 + 9.4);
        }
        float cloudDens = smoothstep(0.36, 0.76, c1 * 0.68 + c2 * 0.38);
        float horizonFade = smoothstep(-0.01, 0.08, elev) * (1.0 - smoothstep(0.72, 0.98, elev) * 0.30);
        cloudDens *= horizonFade;

        // Dark moody cloud cores with fiery glowing undersides facing the low sun
        float sunForward = pow(clamp(mu * 0.5 + 0.5, 0.0, 1.0), 2.5);
        float rimBand = smoothstep(0.34, 0.58, c1) * (1.0 - smoothstep(0.56, 0.84, c1));
        vec3 cCol = mix(u_cloudDark, u_cloudLit * 0.95, clamp(0.18 + 0.55 * sunForward * rimBand + rimBand * 0.55, 0.0, 1.2));
        cCol += u_sunColor * rimBand * pow(max(mu, 0.0), 4.0) * 0.72;
        if (u_lightningFlash > 0.005) {
            // Storm clouds illuminated dramatically from within around the active forked lightning strike!
            cCol += vec3(0.85, 1.18, 1.95) * lg.y * (0.55 + 1.35 * rimBand);
            cCol += vec3(0.18, 0.28, 0.50) * u_lightningFlash;
        }
        sky = mix(sky, cCol, cloudDens * 0.72);
    }

    // 3b. Blazing Jagged Forked Lightning Bolt tearing down from the storm clouds toward the sea horizon!
    if (u_lightningFlash > 0.005 && elev > -0.03 && elev < 0.60) {
        // Blazing HDR white-hot plasma core + electric cyan-violet ionized sheath!
        vec3 boltCore = vec3(1.55, 1.72, 2.15) * lg.x;
        vec3 boltSheet = vec3(0.42, 0.74, 1.38) * lg.y * 0.54;
        sky += boltCore + boltSheet;
    }

    // 4. Focused Burning Horizon Slit + Tight Mie Glow + Crisp HDR Sun Disc (no upper-sky whiteout!)
    float horizonBand = exp(-abs(elev) * 18.0);
    float sunAzGlow = pow(clamp(mu * 0.5 + 0.5, 0.0, 1.0), 4.0);
    sky += u_skyHorizon * horizonBand * (0.28 + 0.95 * sunAzGlow);

    float mieWide = pow(max(mu, 0.0), 10.0) * 0.28;
    float mieTight = pow(max(mu, 0.0), 64.0) * 0.95;
    float sunDisc = smoothstep(0.9988, 0.9997, mu) * 5.2;
    float sunHalo = pow(max(mu, 0.0), 360.0) * 1.85;
    float aboveHoriz = smoothstep(-0.06, 0.03, elev);
    sky += u_sunColor * (mieWide + mieTight + (sunHalo + sunDisc) * aboveHoriz);

    // 5. Crisp zenith stars for twilight / sea / volcanic skies
    if (u_starStrength > 0.01 && elev > 0.08) {
        float st = starField(rd);
        sky += vec3(0.90, 0.95, 1.0) * st * u_starStrength * (1.0 - clamp(mieWide * 2.0, 0.0, 0.9));
    }

    // 6. Christmas Eve: slow aurora curtains and one bright guiding star
    if (u_aurora > 0.01 && elev > 0.02) {
        vec2 ap = rd.xz / (elev + 0.30);
        float warpA = fbm2(ap * 0.55 + vec2(u_time * 0.012, -u_time * 0.008));
        float n = fbm2(ap * 0.80 + vec2(warpA * 1.6, u_time * 0.016));
        float band = exp(-pow((n - 0.50) * 9.5, 2.0)) + 0.45 * exp(-pow((n - 0.66) * 13.0, 2.0));
        float rays = 0.55 + 0.45 * vnoise2(ap * 7.0 + vec2(warpA * 5.0, u_time * 0.10));
        float hMask = smoothstep(0.04, 0.20, elev) * (1.0 - smoothstep(0.60, 0.95, elev));
        vec3 aCol = mix(vec3(0.10, 0.95, 0.52), vec3(0.42, 0.30, 1.00), smoothstep(0.16, 0.58, elev + 0.18 * (warpA - 0.5)));
        sky += aCol * band * rays * hMask * 0.40 * u_aurora;

        vec3 starD = normalize(vec3(0.10, 0.44, -0.90));
        vec3 sx = normalize(cross(starD, vec3(0.0, 1.0, 0.0)));
        vec3 sy = cross(sx, starD);
        float md = dot(rd, starD);
        if (md > 0.90) {
            vec2 q = vec2(dot(rd, sx), dot(rd, sy));
            float r2 = length(q);
            float cross4 = exp(-abs(q.x) * 420.0) * exp(-abs(q.y) * 15.0) + exp(-abs(q.y) * 420.0) * exp(-abs(q.x) * 24.0);
            float tw = 0.90 + 0.10 * sin(u_time * 2.1);
            sky += vec3(1.0, 0.95, 0.80) * (exp(-r2 * 170.0) * 5.0 + cross4 * 1.7 + exp(-r2 * 26.0) * 0.20) * tw * u_aurora;
        }
    }

    // Focused luminous horizon mist bank at the base (leaves upper sky rich & dramatic!)
    float mistVeil = exp(-max(elev + 0.015, 0.0) * 24.0) * smoothstep(-0.32, 0.0, elev);
    sky = mix(sky, u_skyHorizon * (0.85 + 0.55 * sunAzGlow), mistVeil * 0.62);

    vec3 outSky = sky * u_skyExposure;
    if (u_hdrMode == 0) {
        // Soft-shoulder SDR compression so clouds & horizon stay detailed in 8-bit framebuffers
        outSky = outSky / (vec3(1.0) + outSky * 0.55);
    }
    finalColor = vec4(outSky, 1.0);
}
