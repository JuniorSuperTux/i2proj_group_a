#version 330
// Ray-Marched 3D Volumetric Pyroclastic Fireball & Mushroom Cloud Shader (Tier 2 VFX).
// Marches rays through an SDF mushroom cap + rising stem + base fireball displaced by
// 3D turbulent FBM, mapping density/temperature to a blackbody emission ramp.
in vec2 fragTexCoord;
in vec4 fragColor;

out vec4 finalColor;

uniform float u_time;
uniform float u_progress;   // 0..1 expansion phase
uniform float u_fade;       // 1..0 lifetime fade

float hash3(vec3 p) {
    return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453);
}

float noise3d(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = mix(mix(hash3(i), hash3(i + vec3(1, 0, 0)), f.x),
                  mix(hash3(i + vec3(0, 1, 0)), hash3(i + vec3(1, 1, 0)), f.x), f.y);
    float b = mix(mix(hash3(i + vec3(0, 0, 1)), hash3(i + vec3(1, 0, 1)), f.x),
                  mix(hash3(i + vec3(0, 1, 1)), hash3(i + vec3(1, 1, 1)), f.x), f.y);
    return mix(a, b, f.z);
}

float fbm3(vec3 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 3; ++i) {
        v += a * noise3d(p);
        p = p * 2.05 + vec3(1.7, -2.3, 1.1);
        a *= 0.5;
    }
    return v;
}

// Signed distance to a mushroom cloud + fireball in local normalized space [-1, 1]^3
float sdPyroVolume(vec3 p, float prog, out float heatOut) {
    // 1. Base fireball
    vec3 pBase = p - vec3(0.0, -0.42, 0.0);
    float rBase = 0.30 + 0.16 * prog;
    float dBase = length(pBase) - rBase;

    // 2. Rising stem column
    float topY = -0.25 + 0.68 * prog;
    float clampedY = clamp(p.y, -0.45, topY);
    float stemR = mix(0.18, 0.12, (clampedY + 0.45) / max(topY + 0.45, 0.01)) * (0.5 + 0.5 * prog);
    float dStem = length(p - vec3(0.0, clampedY, 0.0)) - stemR;

    // 3. Expanding mushroom cap dome + toroidal rim
    vec3 pCap = (p - vec3(0.0, topY, 0.0)) / vec3(1.25, 0.72, 1.25);
    float rCap = 0.24 + 0.32 * prog;
    float dCap = (length(pCap) - rCap) * 0.85;

    // Smooth union of base, stem and cap
    float h1 = clamp(0.5 + 0.5 * (dStem - dBase) / 0.18, 0.0, 1.0);
    float d = mix(dStem, dBase, h1) - 0.18 * h1 * (1.0 - h1);
    float h2 = clamp(0.5 + 0.5 * (dCap - d) / 0.20, 0.0, 1.0);
    d = mix(dCap, d, h2) - 0.20 * h2 * (1.0 - h2);

    // Rising turbulent advection
    float turb = fbm3(p * 3.8 - vec3(0.0, u_time * 2.4, 0.0));
    heatOut = clamp(1.0 - (d + 0.28) * 2.4 + (turb - 0.5) * 0.75, 0.0, 1.0);
    return d - (turb - 0.42) * 0.26;
}

vec3 blackbody(float temp) {
    vec3 c = mix(vec3(0.14, 0.05, 0.03), vec3(0.95, 0.22, 0.03), smoothstep(0.0, 0.45, temp));
    c = mix(c, vec3(1.0, 0.68, 0.16), smoothstep(0.40, 0.78, temp));
    c = mix(c, vec3(1.0, 0.96, 0.82), smoothstep(0.75, 1.0, temp));
    return c;
}

void main() {
    vec2 uv = (fragTexCoord - 0.5) * 2.0;
    if (dot(uv, uv) > 1.0) discard;

    vec3 ro = vec3(uv.x, -uv.y, -1.35);
    vec3 rd = normalize(vec3(uv.x * 0.18, -uv.y * 0.18, 1.0));

    float t = 0.25;
    const int STEPS = 14;
    float stepSize = 0.14;
    vec3 col = vec3(0.0);
    float transmittance = 1.0;

    for (int i = 0; i < STEPS; ++i) {
        vec3 p = ro + rd * t;
        float heat = 0.0;
        float sd = sdPyroVolume(p, u_progress, heat);
        if (sd < 0.04) {
            float dens = clamp((-sd + 0.04) * 5.5, 0.0, 1.0);
            float temp = heat * (0.45 + 0.55 * u_fade);
            vec3 emit = blackbody(temp) * (1.2 + 2.8 * pow(temp, 2.0));
            float a = 1.0 - exp(-dens * 0.85);
            col += transmittance * emit * a;
            transmittance *= (1.0 - a * 0.88);
            if (transmittance < 0.03) break;
        }
        t += max(0.06, sd * 0.55 + 0.05);
        if (t > 2.6) break;
    }

    float alpha = (1.0 - transmittance) * u_fade;
    if (alpha < 0.01) discard;
    finalColor = vec4(col * u_fade, alpha);
}
