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
uniform float u_lightningFlash;      // 0..1 optional distant storm sheet-lightning flash
uniform int u_hdrMode;             // 1 = 16-bit float HDR, 0 = SDR-safe soft-shoulder output
uniform int u_quality;             // 0=LOW, 1=MEDIUM, 2=HIGH, 3=ULTRA (original 20-octave clouds)

const float PI = 3.14159265359;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float noise2(vec2 p) {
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
        v += a * noise2(p);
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
        v += a * noise2(p);
        p = rot * p * 2.06 + vec2(7.3, 4.1);
        a *= 0.5;
    }
    return v;
}

float fbm2(vec2 p) {
    mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
    return 0.62 * noise2(p) + 0.38 * noise2(rot * p * 2.08 + vec2(5.1, 3.7));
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
            c2 = noise2(cUV * 3.10 - warp * 0.55 - drift * 1.1 + 9.4);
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
            // Distant storm cloud sheet-lightning bloom on the storm bank opposite the viewer
            float azStorm = atan(rd.z, rd.x);
            float bank = exp(-pow(sin(azStorm * 0.5 + 1.15), 2.0) * 6.0) * smoothstep(0.0, 0.16, elev) * (1.0 - smoothstep(0.30, 0.65, elev));
            cCol += vec3(0.58, 0.84, 1.35) * u_lightningFlash * bank * (0.45 + 1.35 * rimBand);
        }
        sky = mix(sky, cCol, cloudDens * 0.72);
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
