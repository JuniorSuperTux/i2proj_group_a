#version 330
// Interactive Arena Water Shader (Event-Driven Radial Wave Packets).
// Remains completely calm when no waves are active; perturbs normals and adds
// crest foam only from discrete interaction impulses (steps, landings, impacts).
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

const int MAX_WAVES = 24;

uniform float u_time;
uniform vec3 u_viewPos;
uniform vec3 u_spotlightPos;
uniform vec3 u_lightColor;
uniform int u_isDirectional;
uniform vec3 u_sunDir;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform sampler2D u_shadowMap;
uniform int u_rayTracing;
uniform int u_quality;
uniform int u_hdrMode;

uniform vec3 u_waterColor;
uniform float u_waterAlpha;
uniform vec2 u_fadeRange;

uniform vec4 u_emitPos[32];
uniform vec4 u_emitCol[32];
uniform int u_emitCount;

uniform int u_waveCount;
uniform vec4 u_waveA[MAX_WAVES];   // (x, z, start_time, amplitude)
uniform vec4 u_waveB[MAX_WAVES];   // (speed, freq, duration, wake_width)
uniform float u_rainStrength;
uniform float u_rainTime;
uniform float u_lightning;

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
    float s = 0.0;
    for (int x = -1; x <= 1; ++x)
        for (int y = -1; y <= 1; ++y)
            s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
    return s / 9.0;
}

vec3 _rainHash32(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yxz + 33.33);
    return fract((p3.xxy + p3.yzz) * p3.zyx);
}

vec3 _arenaRainRippleLayer(vec2 p, float t, float rate, float seedOff) {
    vec2 ps = p - 0.5;
    vec2 i0 = floor(ps);
    vec2 grad = vec2(0.0);
    float energy = 0.0;
    for (int oy = 0; oy <= 1; ++oy) {
        for (int ox = 0; ox <= 1; ++ox) {
            vec2 cell = i0 + vec2(float(ox), float(oy));
            vec3 h = _rainHash32(cell + vec2(seedOff, seedOff * 1.63));
            float cyc = fract(t * rate * (0.75 + 0.50 * h.z) + h.z);
            float duty = 0.66;
            if (cyc >= duty) continue;
            float u = cyc / duty;
            float cycId = floor(t * rate * (0.75 + 0.50 * h.z) + h.z);
            vec3 hc = _rainHash32(cell + vec2(cycId * 15.7, cycId * 8.9 + seedOff));
            vec2 center = cell + 0.5 + (hc.xy - 0.5) * 0.54;
            vec2 d = p - center;
            float dist = length(d);
            if (dist > 0.48) continue;
            float R = pow(u, 0.78) * 0.43;
            float df = dist - R;
            float ringW = 0.046 + 0.044 * u;
            float env = exp(-(df * df) / (ringW * ringW));
            float life = smoothstep(0.0, 0.045, u) * pow(1.0 - u, 1.65) * (1.0 - smoothstep(0.36, 0.47, dist));
            float amp = env * life;
            if (amp < 0.002) continue;
            float ph = df * 54.0;
            float c = cos(ph), s = sin(ph);
            vec2 dir = (dist > 1e-4) ? (d / dist) : vec2(0.0);
            grad += dir * amp * (c * 1.25 - (df / max(ringW, 0.01)) * s * 0.55);
            energy += amp * (0.55 + 0.45 * abs(c));
        }
    }
    return vec3(grad, energy);
}

void main() {
    vec2 xz = fragPosition.xz;
    vec3 Ng = normalize(fragNormal);
    float upMask = clamp(Ng.y, 0.0, 1.0);

    vec2 grad = vec2(0.0);
    float waveH = 0.0;
    float crestEnergy = 0.0;

    int count = clamp(u_waveCount, 0, MAX_WAVES);
    for (int i = 0; i < count; ++i) {
        vec4 wa = u_waveA[i];
        vec4 wb = u_waveB[i];
        float age = u_time - wa.z;
        float dur = wb.z;
        if (age < 0.0 || age >= dur) continue;

        vec2 d = xz - wa.xy;
        float r = length(d);
        float speed = wb.x;
        float freq = wb.y;
        float wakeW = wb.w + 0.28 * age;
        float front = speed * age;
        float df = r - front;

        if (df > wakeW * 2.4 || df < -wakeW * 3.0) continue;

        float env = exp(-(df * df) / (wakeW * wakeW)) * smoothstep(wakeW * 2.4, -0.04, df);
        float timeFade = (1.0 - smoothstep(0.30 * dur, dur, age)) * smoothstep(0.0, 0.035, age);
        float distFade = 1.0 / (1.0 + r * 0.30);
        float amp = wa.w * env * timeFade * distFade;
        if (amp < 1e-4) continue;

        float ph = freq * df;
        float s = sin(ph);
        float c = cos(ph);
        waveH += amp * s;

        // Analytical radial derivative dh/dr for smooth wave normals.
        float dhdr = amp * (freq * c - (2.0 * df / (wakeW * wakeW)) * s);
        vec2 dir = (r > 1e-4) ? (d / r) : vec2(0.0);
        grad += dir * dhdr;

        crestEnergy += amp * (0.55 + 0.45 * s);
    }

    float rainRingEnergy = 0.0;
    if (u_rainStrength > 0.005 && upMask > 0.5) {
        float camDist = length(u_viewPos - fragPosition);
        float ripFade = 1.0 - smoothstep(22.0, 46.0, camDist);
        if (ripFade > 0.01) {
            const vec4 ARIP_ROT[3] = vec4[3](
                vec4( 0.8660,  0.5000, 0.72, 0.95),
                vec4(-0.3420,  0.9397, 1.24, 1.28),
                vec4( 0.6428, -0.7660, 1.92, 1.55)
            );
            const vec2 ARIP_META[3] = vec2[3](
                vec2( 7.1, 1.00),
                vec2(31.4, 0.80),
                vec2(67.8, 0.55)
            );
            vec2 rg = vec2(0.0);
            float re = 0.0;
            int nLayers = clamp(u_quality + 1, 1, 3);
            for (int l = 0; l < nLayers; ++l) {
                vec4 rp = ARIP_ROT[l];
                vec2 rm = ARIP_META[l];
                vec2 rotXZ = vec2(rp.x * xz.x + rp.y * xz.y, -rp.y * xz.x + rp.x * xz.y);
                vec3 layer = _arenaRainRippleLayer(rotXZ * rp.z, u_rainTime, rp.w, rm.x);
                vec2 invG = vec2(rp.x * layer.x - rp.y * layer.y, rp.y * layer.x + rp.x * layer.y);
                rg += invG * rm.y;
                re += layer.z * rm.y;
            }
            grad += rg * (0.48 * u_rainStrength * ripFade);
            rainRingEnergy = re * u_rainStrength * ripFade;
        }
    }

    vec3 N = normalize(Ng + vec3(-grad.x, 0.0, -grad.y) * upMask);
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = 0.04 + 0.96 * pow(1.0 - NdotV, 4.5);

    vec3 deepCol = u_waterColor * 0.42;
    vec3 shallowCol = u_waterColor;
    vec3 skyLow = (u_isDirectional != 0) ? (u_rimColor * 0.72) : vec3(0.12, 0.26, 0.38);
    vec3 skyHigh = (u_isDirectional != 0) ? (u_skyAmbient * 1.85) : vec3(0.42, 0.68, 0.86);

    float crest = clamp(waveH * 4.5 + 0.5, 0.0, 1.0);
    vec3 body = mix(deepCol, shallowCol, clamp(0.45 + 0.55 * crest, 0.0, 1.0));

    vec3 R = reflect(-V, N);
    vec3 sky = mix(skyLow, skyHigh, clamp(R.y * 1.4, 0.0, 1.0));
    if (u_lightning > 0.005) {
        sky += vec3(0.85, 1.25, 1.95) * u_lightning * (0.65 + 0.75 * fresnel);
    }
    vec3 waterCol = mix(body, sky, clamp(fresnel * 0.82, 0.0, 0.85));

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
            waterCol += ec * (rHit * (0.65 + 0.75 * fresnel) + attW * attW * 0.16);
        }
    }

    vec3 L = (u_isDirectional != 0) ? normalize(u_sunDir) : normalize(vec3(0.3, 1.0, 0.4));
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 140.0);
    vec3 Ls = (u_isDirectional != 0) ? L : normalize(u_spotlightPos - fragPosition);
    float glint = pow(max(dot(N, normalize(Ls + V)), 0.0), 260.0);

    float shadow = shadowAt(fragPosLightSpace);
    vec3 lit = waterCol * (1.0 - 0.45 * shadow)
             + u_lightColor * spec * 0.85 * (1.0 - shadow * 0.6)
             + u_lightColor * glint * 1.95 * (1.0 - shadow);

    float slope = length(grad);
    float foam = smoothstep(0.10, 0.42, crestEnergy * 3.2 + slope * 0.18) * upMask;
    lit = mix(lit, vec3(0.82, 0.94, 0.98), clamp(foam * 0.65, 0.0, 0.65));
    if (rainRingEnergy > 0.01) {
        float dirLit = clamp(dot(N.xz, normalize(L.xz + V.xz * 0.35 + vec2(1e-5))) * 1.9, 0.0, 1.0);
        lit += (u_lightColor * 0.38 + u_rimColor * 0.24) * (rainRingEnergy * dirLit) * (0.30 + 0.70 * fresnel) * (1.0 - 0.5 * shadow);
    }

    if (u_hdrMode == 0) {
        lit = lit / (vec3(1.0) + max(lit - vec3(0.80), vec3(0.0)) * 0.45);
    }

    float distEdge = length(xz);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, distEdge);
    float alpha = clamp(u_waterAlpha + fresnel * 0.22 + foam * 0.30, 0.0, 0.95) * fade;
    if (alpha < 0.01) discard;
    finalColor = vec4(lit, alpha);
}
