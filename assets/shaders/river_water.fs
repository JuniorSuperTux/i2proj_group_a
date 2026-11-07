#version 330
// Sea / River Water Shader (CLAUDE.md Section 9.4, revised by 11.4):
// brighter palette, three non-aligned normal-map layers (no visible tiling),
// crest foam + subsurface glow, Fresnel sky reflection, spotlight glints,
// received shadows and a radial fade into the void.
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
uniform vec2 u_fadeCenter;
uniform vec2 u_fadeRange;      // (start, end) radius of the fade to void

mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }

float hash(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}

float shadowAt(vec4 ls) {
    vec3 p = ls.xyz / ls.w * 0.5 + 0.5;
    if (p.z > 1.0 || p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 0.0;
    vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
    float s = 0.0;
    for (int x = -2; x <= 2; ++x)
        for (int y = -2; y <= 2; ++y)
            s += (p.z - 0.002 > texture(u_shadowMap, p.xy + vec2(x, y) * texel * 1.5).r) ? 1.0 : 0.0;
    return s / 25.0;
}

vec3 sampleN(vec2 uv) { return texture(u_waterNormal, uv).rgb * 2.0 - 1.0; }

void main() {
    float t = u_time;
    vec2 w = fragPosition.xz;

    // Three detail layers at unrelated scales, rotations and flow directions.
    vec3 nA = sampleN(rot(0.35) * w * 0.115 + vec2(t * 0.021, t * 0.007));
    vec3 nB = sampleN(rot(2.10) * w * 0.205 - vec2(t * 0.014, -t * 0.019));
    vec3 nC = sampleN(rot(-1.30) * w * 0.047 + vec2(-t * 0.005, t * 0.010));
    float mixB = 0.5 + 0.5 * noise(w * 0.11 + t * 0.02);
    vec3 Nt = normalize(nA + nB * mixB + nC * 0.8);

    vec3 Ng = normalize(fragNormal);
    vec3 N = normalize(Ng + vec3(Nt.x, 0.0, Nt.y) * (0.22 + 0.12 * fragChop));

    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = 0.04 + 0.96 * pow(1.0 - NdotV, 5.0);

    vec3 deepWater = vec3(0.035, 0.17, 0.27);
    vec3 shallowWater = vec3(0.09, 0.40, 0.50);
    vec3 skyLow = vec3(0.16, 0.30, 0.42);
    vec3 skyHigh = vec3(0.42, 0.62, 0.78);

    float crest = clamp(fragWave * 0.5 + 0.5, 0.0, 1.0);
    vec3 body = mix(deepWater, shallowWater, 0.25 + 0.55 * crest);
    // Subsurface glow through thin crests.
    body += shallowWater * pow(crest, 3.0) * 0.55;

    vec3 R = reflect(-V, N);
    vec3 sky = mix(skyLow, skyHigh, clamp(R.y, 0.0, 1.0));
    vec3 waterColor = mix(body, sky, clamp(fresnel * 0.9, 0.0, 0.75));

    // Fixed key light highlight (spec) + warm spotlight glints.
    vec3 L = normalize(vec3(0.3, 1.0, 0.4));
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 160.0);
    vec3 Ls = normalize(u_spotlightPos - fragPosition);
    float glint = pow(max(dot(N, normalize(Ls + V)), 0.0), 320.0);
    float sparkle = step(0.985, noise(w * 9.0 + t * 1.3)) * glint * 6.0;

    float shadow = shadowAt(fragPosLightSpace);
    vec3 lit = waterColor * (1.0 - 0.45 * shadow)
             + vec3(0.85, 0.95, 1.0) * spec * 0.55
             + u_lightColor * (glint * 1.2 + sparkle) * (1.0 - shadow);

    // Thin, broken foam lace only on the sharpest crests of choppy patches.
    float lace = noise(rot(0.7) * w * 11.0 + vec2(t * 0.35, -t * 0.2)) * noise(w * 23.0 - t * 0.5);
    float foam = smoothstep(0.80, 1.05, crest) * smoothstep(0.18, 0.45, lace) * smoothstep(0.9, 1.4, fragChop);
    lit = mix(lit, vec3(0.78, 0.88, 0.93), clamp(foam, 0.0, 0.35));

    float d = length(w - u_fadeCenter);
    float fade = 1.0 - smoothstep(u_fadeRange.x, u_fadeRange.y, d);
    finalColor = vec4(lit, 0.93 * fade);
}
