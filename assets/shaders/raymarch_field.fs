#version 330
// Ray-Marched 3D Spherical Energy Field & Plasma Bubble Shader (Tier 2 VFX).
// Traces a ray through a spherical SDF shell with swirling interior plasma filaments
// and hexagonal/Voronoi energy lattice along the sphere surface.
in vec2 fragTexCoord;
in vec4 fragColor;

out vec4 finalColor;

uniform float u_time;
uniform vec3 u_fieldColor;
uniform float u_intensity;
uniform int u_mode;         // 0 = plasma bubble, 1 = force-field dome
uniform int u_quality;
uniform int u_hdrMode;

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

void main() {
    vec2 uv = (fragTexCoord - 0.5) * 2.15;
    float r2 = dot(uv, uv);
    if (r2 > 1.0) discard;

    // Analytic ray-sphere intersection + interior volumetric ray march
    float zFront = sqrt(max(0.0, 1.0 - r2));
    vec3 nFront = normalize(vec3(uv.x, -uv.y, zFront));
    vec3 V = vec3(0.0, 0.0, 1.0);
    float fresnel = pow(1.0 - max(dot(nFront, V), 0.0), 2.6);

    // 2..6-step interior ray march from front hemisphere (-zFront) to back (+zFront)
    vec3 accum = vec3(0.0);
    int steps = (u_quality >= 3) ? 6 : ((u_quality == 2) ? 4 : ((u_quality == 1) ? 3 : 2));
    for (int i = 0; i < 6; ++i) {
        if (i >= steps) break;
        float u = (float(i) + 0.5) / float(steps);
        float z = mix(-zFront, zFront, u);
        vec3 p = vec3(uv.x, -uv.y, z);
        float rad = length(p);
        float swirl = noise3d(p * 3.4 + vec3(u_time * 1.4, -u_time * 1.1, u_time * 0.9));
        float filament = smoothstep(0.46, 0.78, swirl) * (1.0 - rad * 0.55);
        accum += mix(u_fieldColor, vec3(1.0), 0.35) * filament * (1.0 / float(steps));
    }

    // Surface lattice / energy bands
    float bands = 0.5 + 0.5 * sin(nFront.y * (u_mode == 1 ? 18.0 : 10.0) - u_time * 5.5 + nFront.x * 4.0);
    float spec = pow(max(dot(nFront, normalize(vec3(-0.38, 0.62, 0.68))), 0.0), 42.0);
    vec3 rimCol = mix(u_fieldColor, vec3(1.0), 0.45 * fresnel) * (0.45 + 1.85 * fresnel + 0.35 * bands);
    vec3 col = (rimCol + accum * 1.35 + vec3(1.0) * spec * 0.85) * u_intensity;
    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.80), vec3(0.0)) * 0.42);
    }
    float alpha = clamp((0.18 + 0.68 * fresnel + 0.25 * length(accum)) * u_intensity, 0.0, 0.92);

    finalColor = vec4(col, alpha);
}
