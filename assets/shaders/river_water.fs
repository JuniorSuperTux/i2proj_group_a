#version 330
// Sea / River Water Shader (CLAUDE.md Section 9.4):
// three non-aligned normal-map layers, crest foam + subsurface glow, subsurface bank caustics,
// ray-marched reflections of floating plateaus & pieces, PCSS shadows and radial void fade.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;
in float fragWave;
in float fragChop;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_viewPos;
uniform sampler2D u_waterNormal;
uniform sampler2D u_shadowMap;
uniform vec3 u_spotlightPos;
uniform vec3 u_lightColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform vec2 u_fadeCenter;
uniform vec2 u_fadeRange;      // (start, end) radius of the fade to void
uniform int u_rayTracing;
uniform int u_quality;
uniform int u_hdrMode;

uniform vec4 u_calmRect[3];
uniform int u_calmCount;

uniform vec4 u_discs[32];
uniform int u_discCount;
uniform vec4 u_emitPos[32];
uniform vec4 u_emitCol[32];
uniform int u_emitCount;
uniform float u_rainStrength;
uniform float u_lightning;

const vec2 POISSON[8] = vec2[8](
    vec2(-0.326, -0.406), vec2(-0.840,  0.074), vec2(-0.203,  0.621), vec2( 0.962, -0.195),
    vec2( 0.473, -0.480), vec2( 0.519,  0.767), vec2( 0.185, -0.893), vec2(-0.792, -0.598)
);

mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(0, 1)), u.y), mix(hash(i + vec2(1, 0)), hash(i + vec2(1, 1)), u.y), u.x);
}

float ign(vec2 p) {
    return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))));
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    if (u_quality <= 0) {
        return (p.z - 0.002 > texture(u_shadowMap, p.xy).r) ? 1.0 : 0.0;
    }
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    if (u_quality == 1) {
        float s = 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.75, -0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.75, -0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(-0.75,  0.75) * texel).r) ? 1.0 : 0.0;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2( 0.75,  0.75) * texel).r) ? 1.0 : 0.0;
        return s * 0.25;
    }
    if (u_rayTracing == 0) {
        float s = 0.0;
        for (int x = -1; x <= 1; ++x)
            for (int y = -1; y <= 1; ++y)
                s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
        return s / 9.0;
    }
    float ang = ign(gl_FragCoord.xy) * 6.2831853;
    mat2 R2 = rot(ang);
    int taps = (u_quality >= 3) ? 8 : 4;
    float s = 0.0;
    for (int i = 0; i < 8; ++i) {
        if (i >= taps) break;
        vec2 off = R2 * POISSON[(taps == 4) ? (i * 2) : i] * texel * 2.1;
        s += (p.z - 0.002 > texture(u_shadowMap, p.xy + off).r) ? 1.0 : 0.0;
    }
    return s / float(taps);
}

vec3 sampleN(vec2 uv) { return texture(u_waterNormal, uv).rgb * 2.0 - 1.0; }

float sdPlateau(vec3 p, vec4 r) {
    vec3 bmin = vec3(r.x, -0.55, r.z);
    vec3 bmax = vec3(r.y,  0.00, r.w);
    vec3 c = (bmin + bmax) * 0.5;
    vec3 e = (bmax - bmin) * 0.5;
    vec3 q = abs(p - c) - e;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0);
}

float sdPieceDisc(vec3 p, vec3 c, float r) {
    float h = r * (0.24 / 0.42);
    vec2 d = vec2(length(p.xz - c.xz) - r, abs(p.y - (c.y + h * 0.5)) - h * 0.5);
    return min(max(d.x, d.y), 0.0) + length(max(d, 0.0));
}

vec4 marchWaterReflection(vec3 origin, vec3 R) {
    if (u_rayTracing == 0) return vec4(0.0);
    float minCone = 1e5;
    int hitKind = 0;
    float hitT = 10.0;

    int calmN = clamp(u_calmCount, 0, 3);
    for (int i = 0; i < calmN; ++i) {
        vec4 r = u_calmRect[i];
        float ts = 0.12;
        for (int s = 0; s < 4; ++s) {
            vec3 ps = origin + R * ts;
            float d = sdPlateau(ps, r);
            float cone = max(0.0, d) / max(ts, 0.12);
            if (cone < minCone && ts < 8.5) {
                minCone = cone;
                hitKind = (i == 0) ? 1 : 2;
                hitT = ts;
            }
            if (d < 0.015) break;
            ts += clamp(d, 0.12, 1.4);
        }
    }

    int discN = clamp(u_discCount, 0, 32);
    for (int i = 0; i < discN; ++i) {
        vec4 dc = u_discs[i];
        float r = abs(dc.w);
        vec3 center = vec3(dc.x, dc.y + r * 0.28, dc.z);
        vec3 oc = center - origin;
        float tR = dot(oc, R);
        if (tR > 0.05 && tR < 9.0) {
            vec3 ps = origin + R * tR;
            float d = sdPieceDisc(ps, dc.xyz, r);
            float cone = max(0.0, d) / max(tR, 0.12);
            if (cone < minCone) {
                minCone = cone;
                hitKind = (dc.w >= 0.0) ? 1 : 2;
                hitT = tR;
            }
        }
    }

    if (minCone < 0.14 && hitKind > 0) {
        float w = (1.0 - smoothstep(0.0, 0.14, minCone)) * exp(-hitT * 0.18);
        vec3 col = (hitKind == 1)
                 ? (vec3(0.46, 0.20, 0.12) * u_lightColor + vec3(0.18, 0.12, 0.04))
                 : (vec3(0.18, 0.14, 0.11) * u_lightColor + vec3(0.04, 0.12, 0.16));
        return vec4(col, clamp(w, 0.0, 0.80));
    }
    return vec4(0.0);
}

float causticsPattern(vec2 uv, float t) {
    vec2 p1 = rot(0.4) * uv * 2.6 + vec2(t * 0.18, -t * 0.11);
    vec2 p2 = rot(-0.8) * uv * 3.1 - vec2(t * 0.14, t * 0.19);
    float c1 = abs(noise(p1) - 0.5);
    float c2 = abs(noise(p2) - 0.5);
    return pow(clamp(1.0 - min(c1, c2) * 5.5, 0.0, 1.0), 3.0);
}

vec3 _rainHash32(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yxz + 33.33);
    return fract((p3.xxy + p3.yzz) * p3.zyx);
}

vec3 _waterRippleLayer(vec2 p, float t, float rate, float seedOff) {
    vec2 ps = p - 0.5;
    vec2 i0 = floor(ps);
    vec2 grad = vec2(0.0);
    float ringEnergy = 0.0;
    for (int oy = 0; oy <= 1; ++oy) {
        for (int ox = 0; ox <= 1; ++ox) {
            vec2 cell = i0 + vec2(float(ox), float(oy));
            vec3 h = _rainHash32(cell + vec2(seedOff, seedOff * 1.61));
            float cyc = fract(t * rate * (0.76 + 0.48 * h.z) + h.z);
            float duty = 0.65;
            if (cyc >= duty) continue;
            float u = cyc / duty;
            float cycId = floor(t * rate * (0.76 + 0.48 * h.z) + h.z);
            vec3 hc = _rainHash32(cell + vec2(cycId * 17.3, cycId * 9.1 + seedOff));
            vec2 center = cell + 0.5 + (hc.xy - 0.5) * 0.54;
            vec2 d = p - center;
            float dist = length(d);
            if (dist > 0.48) continue;
            float R = pow(u, 0.80) * 0.43;
            float df = dist - R;
            float ringW = 0.048 + 0.046 * u;
            float env = exp(-(df * df) / (ringW * ringW));
            float life = smoothstep(0.0, 0.05, u) * pow(1.0 - u, 1.65) * (1.0 - smoothstep(0.36, 0.47, dist));
            float amp = env * life;
            if (amp < 0.002) continue;
            float ph = df * 52.0;
            float c = cos(ph), s = sin(ph);
            vec2 dir = (dist > 1e-4) ? (d / dist) : vec2(0.0);
            grad += dir * amp * (c * 1.2 - (df / max(ringW, 0.01)) * s * 0.5);
            ringEnergy += amp * (0.5 + 0.5 * abs(c));
        }
    }
    return vec3(grad, ringEnergy);
}

vec3 evalWaterRainRipples(vec2 w, float t) {
    const mat2 R1 = mat2( 0.8660, -0.5000,  0.5000,  0.8660);
    const mat2 R2 = mat2(-0.3420, -0.9397,  0.9397, -0.3420);
    vec3 l1 = _waterRippleLayer(R1 * w * 0.58, t, 0.90, 5.3);
    vec2 g = transpose(R1) * l1.xy * 1.0;
    float e = l1.z;
    if (u_quality >= 1) {
        vec3 l2 = _waterRippleLayer(R2 * w * 0.96, t, 1.22, 29.7);
        g += transpose(R2) * l2.xy * 0.78;
        e += l2.z * 0.8;
    }
    return vec3(g, clamp(e, 0.0, 1.6));
}

void main() {
    float t = u_time;
    vec2 w = fragPosition.xz;

    vec3 nA = sampleN(rot(0.35) * w * 0.115 + vec2(t * 0.021, t * 0.007));
    vec3 nB = sampleN(rot(2.10) * w * 0.205 - vec2(t * 0.014, -t * 0.019));
    vec3 nC = sampleN(rot(-1.30) * w * 0.047 + vec2(-t * 0.005, t * 0.010));
    float mixB = 0.5 + 0.5 * noise(w * 0.11 + t * 0.02);
    vec3 Nt = normalize(nA + nB * mixB + nC * 0.8);

    vec3 Ng = normalize(fragNormal);
    vec3 N = normalize(Ng + vec3(Nt.x, 0.0, Nt.y) * (0.22 + 0.12 * fragChop));
    float rainEnergy = 0.0;
    if (u_rainStrength > 0.005) {
        float camDistW = length(u_viewPos - fragPosition);
        float ripDistFade = 1.0 - smoothstep(22.0, 48.0, camDistW);
        if (ripDistFade > 0.01) {
            vec3 rRip = evalWaterRainRipples(w, t);
            N = normalize(N + vec3(-rRip.x, 0.0, -rRip.y) * (0.42 * u_rainStrength * ripDistFade));
            rainEnergy = rRip.z * u_rainStrength * ripDistFade;
        }
    }

    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = 0.04 + 0.96 * pow(1.0 - NdotV, 5.0);

    vec3 deepWater = vec3(0.032, 0.16, 0.26);
    vec3 shallowWater = vec3(0.085, 0.42, 0.52);
    vec3 skyLow = (u_isDirectional != 0) ? (u_rimColor * 0.55) : vec3(0.16, 0.30, 0.42);
    vec3 skyHigh = (u_isDirectional != 0) ? (u_skyAmbient * 1.65) : vec3(0.44, 0.65, 0.82);

    float bankDist = 1e5;
    if (u_rayTracing != 0) {
        for (int i = 0; i < 3; ++i) {
            if (i >= u_calmCount) break;
            vec4 r = u_calmRect[i];
            vec2 d = max(vec2(r.x - w.x, r.z - w.y), vec2(w.x - r.y, w.y - r.w));
            bankDist = min(bankDist, length(max(d, 0.0)));
        }
    }
    float shallowMask = (u_rayTracing != 0) ? (1.0 - smoothstep(0.0, 2.2, bankDist)) : 0.0;
    float bankAO = (u_rayTracing != 0) ? (0.60 + 0.40 * smoothstep(0.0, 0.45, bankDist)) : 1.0;

    float crest = clamp(fragWave * 0.5 + 0.5, 0.0, 1.0);
    vec3 body = mix(deepWater, shallowWater, clamp(0.25 + 0.55 * crest + 0.25 * shallowMask, 0.0, 1.0));
    body += shallowWater * pow(crest, 3.0) * 0.55;
    if (u_rayTracing != 0) {
        float caust = causticsPattern(w + Nt.xy * 0.22, t) * (0.35 + 0.65 * shallowMask);
        body += vec3(0.14, 0.55, 0.68) * caust * 0.38;
        body *= bankAO;
    }

    vec3 R = reflect(-V, N);
    vec3 sky = mix(skyLow, skyHigh, clamp(R.y, 0.0, 1.0));
    if (u_lightning > 0.005) {
        sky += vec3(0.38, 0.62, 1.05) * u_lightning * 0.70;
    }
    vec4 sceneRefl = marchWaterReflection(fragPosition, R);
    vec3 reflColor = mix(sky, sceneRefl.rgb, sceneRefl.a);
    vec3 waterColor = mix(body, reflColor, clamp(fresnel * 0.88 + sceneRefl.a * 0.22, 0.0, 0.80));
    if (u_rayTracing != 0 && u_emitCount > 0) {
        int emitN = clamp(u_emitCount, 0, 32);
        for (int i = 0; i < emitN; ++i) {
            vec3 epos = u_emitPos[i].xyz;
            vec3 toE = epos - fragPosition;
            float dist2 = dot(toE, toE);
            if (dist2 > 42.25) continue;
            float er = max(u_emitPos[i].w, 0.16);
            float tR = dot(toE, R);
            if (tR <= 0.0) continue;
            float dRay = length((fragPosition + R * tR) - epos);
            float rHit = exp(-dRay * dRay / (er * er * 3.4)) * exp(-tR * 0.16);
            float dist = sqrt(dist2);
            float attW = clamp(1.0 - dist / 6.5, 0.0, 1.0);
            vec3 ec = u_emitCol[i].rgb * u_emitCol[i].a;
            waterColor += ec * (rHit * (0.65 + 0.75 * fresnel) + attW * attW * 0.16);
        }
    }

    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(vec3(0.3, 1.0, 0.4));
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 140.0);
    vec3 Ls = (u_isDirectional != 0) ? L : normalize(u_spotlightPos - fragPosition);
    float glint = pow(max(dot(N, normalize(Ls + V)), 0.0), 280.0);
    float sparkle = step(0.985, noise(w * 9.0 + t * 1.3)) * glint * 6.0;

    float shadow = shadowAt(fragPosLightSpace);
    vec3 lit = waterColor * (1.0 - 0.45 * shadow)
             + u_lightColor * spec * (u_isDirectional != 0 ? 0.95 : 0.55)
             + u_lightColor * (glint * 1.45 + sparkle) * (1.0 - shadow);

    float lace = noise(rot(0.7) * w * 11.0 + vec2(t * 0.35, -t * 0.2)) * noise(w * 23.0 - t * 0.5);
    float foam = smoothstep(0.80, 1.05, crest) * smoothstep(0.18, 0.45, lace) * smoothstep(0.9, 1.4, fragChop);
    lit = mix(lit, vec3(0.78, 0.88, 0.93), clamp(foam, 0.0, 0.35));
    if (rainEnergy > 0.01) {
        // Directional silver-cyan moonlight crescent along the expanding raindrop ripple crests
        float dirLit = clamp(dot(N.xz, normalize(L.xz + V.xz * 0.35 + vec2(1e-5))) * 1.8, 0.0, 1.0);
        lit += (u_lightColor * 0.34 + u_rimColor * 0.22) * (rainEnergy * dirLit) * (0.28 + 0.72 * fresnel) * (1.0 - 0.5 * shadow);
    }

    if (u_hdrMode == 0) {
        lit = lit / (vec3(1.0) + max(lit - vec3(0.80), vec3(0.0)) * 0.45);
    }

    float d = length(w - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(lit, 0.93 * fade);
}
