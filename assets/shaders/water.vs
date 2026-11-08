#version 330
// Sea surface displacement (CLAUDE.md 11.4): 8 Gerstner waves with distinct
// directions / wavelengths / phases, amplitude modulated by low-frequency
// noise so the choppiness drifts across the surface instead of repeating.
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;

uniform mat4 mvp;
uniform mat4 matModel;
uniform mat4 u_lightVP;
uniform float u_time;
uniform float u_waveScale;   // per-battlefield amplitude (CLAUDE.md 12.1)
uniform float u_waveSpeed;   // per-battlefield phase speed
// Calm zones (CLAUDE.md 15.2): world-space rects (x0, x1, z0, z1) of the wooden
// plateaus / arena slab. Waves fade out under and around them so crests never
// rise through the wood (the sea sits only 0.2 below the plateau tops).
uniform vec4 u_calmRect[3];
uniform int u_calmCount;
uniform float u_calmMargin;  // metres over which waves ramp back up outside a rect

out vec3 fragPosition;
out vec2 fragTexCoord;
out vec3 fragNormal;
out vec4 fragPosLightSpace;
out float fragWave;     // normalised crest height (-1..1+)
out float fragChop;     // local choppiness factor

const float TAU = 6.28318530718;

// (direction angle rad, wavelength, amplitude, speed scale)
const vec4 W[8] = vec4[8](
    vec4( 0.30, 9.5, 0.070, 0.80),
    vec4( 1.95, 6.1, 0.050, 0.95),
    vec4(-0.85, 4.3, 0.038, 1.05),
    vec4( 2.75, 3.1, 0.026, 1.10),
    vec4(-2.20, 2.2, 0.018, 1.00),
    vec4( 0.95, 1.6, 0.012, 1.25),
    vec4(-1.45, 1.2, 0.009, 1.15),
    vec4( 2.25, 0.9, 0.006, 1.35)
);
const float PHASE[8] = float[8](0.0, 1.7, 4.1, 2.6, 5.3, 0.9, 3.7, 2.2);

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}

float calmFactor(vec2 xz) {
    float f = 1.0;
    for (int i = 0; i < 3; i++) {
        if (i >= u_calmCount) break;
        vec4 r = u_calmRect[i];
        vec2 d = max(vec2(r.x - xz.x, r.z - xz.y), vec2(xz.x - r.y, xz.y - r.w));
        float outside = length(max(d, 0.0));          // 0 inside the rect
        f = min(f, smoothstep(0.0, u_calmMargin, outside));
    }
    return f;
}

void main() {
    vec3 p = vertexPosition;
    vec2 xz = p.xz;
    float t = u_time;
    float calm = u_calmCount > 0 ? calmFactor((matModel * vec4(p, 1.0)).xz) : 1.0;

    float chop = 0.45 + 1.1 * noise(xz * 0.07 + vec2(t * 0.021, -t * 0.013))
                      * (0.6 + 0.4 * noise(xz * 0.19 - vec2(t * 0.03, t * 0.017)));

    vec3 disp = vec3(0.0);
    vec3 n = vec3(0.0, 1.0, 0.0);
    const float Q = 0.45;
    for (int i = 0; i < 8; i++) {
        vec2 D = vec2(cos(W[i].x), sin(W[i].x));
        float k = TAU / W[i].y;
        float c = sqrt(9.8 / k) * 0.32 * W[i].w * u_waveSpeed;
        float A = W[i].z * chop * u_waveScale * calm;
        float f = k * (dot(D, xz) - c * t) + PHASE[i];
        float cf = cos(f), sf = sin(f);
        disp.x += Q * A * D.x * cf;
        disp.z += Q * A * D.y * cf;
        disp.y += A * sf;
        n.x -= D.x * k * A * cf;
        n.z -= D.y * k * A * cf;
        n.y -= Q * k * A * sf;
    }
    p += disp;

    vec4 world = matModel * vec4(p, 1.0);
    fragPosition = world.xyz;
    fragTexCoord = vertexTexCoord;
    fragNormal = normalize(n);
    fragPosLightSpace = u_lightVP * world;
    fragWave = disp.y / ((0.11 * chop + 0.02) * max(u_waveScale * max(calm, 0.25), 0.05));
    fragChop = chop;
    gl_Position = mvp * vec4(p, 1.0);
}
