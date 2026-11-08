#version 330 core
// Dynamic Low-HP Screen Vignette (CLAUDE.md §11.4).
// Drawn as a full-screen alpha-blended rectangle on top of the 3D arena.
// u_intensity: 0.0 = off (HP >= 30%), 1.0 = near death.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;
uniform float u_intensity;

float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
               mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 4; ++i) {
        v += a * noise(p);
        p *= 2.03;
        a *= 0.5;
    }
    return v;
}

void main() {
    if (u_intensity <= 0.001) discard;

    vec2 uv = gl_FragCoord.xy / u_resolution.xy;
    // Elliptical distance: 0 at centre, ~0.71 at edge midpoints, 1.0 at corners.
    vec2 c = uv - 0.5;
    float d = length(c) * 1.41421;
    vec2 nc = c * vec2(u_resolution.x / u_resolution.y, 1.0);

    // Organic "stain" edge: slowly creeping noise distorts the vignette radius.
    float stain = fbm(nc * 3.5 + vec2(u_time * 0.05, -u_time * 0.03));
    float reach = mix(1.0, 0.72, u_intensity);          // stain creeps inward as HP drops
    float dark = smoothstep(reach - 0.30, reach + 0.18, d + (stain - 0.5) * 0.30);

    // Heartbeat pulse: faster and stronger near death.
    float rate = mix(3.0, 7.5, u_intensity);
    float beat = pow(0.5 + 0.5 * sin(u_time * rate), 3.0);
    float redBand = smoothstep(reach - 0.38, reach + 0.05, d) * (0.35 + 0.65 * beat);

    vec3 stainColor = vec3(0.02, 0.0, 0.005);
    vec3 bloodColor = vec3(0.85, 0.03, 0.08);

    float darkA = dark * 0.88 * u_intensity;
    float redA = redBand * 0.55 * u_intensity;
    float alpha = clamp(darkA + redA * (1.0 - darkA * 0.6), 0.0, 0.95);
    vec3 color = mix(stainColor, bloodColor, clamp(redA / (darkA + redA + 1e-4), 0.0, 1.0));

    finalColor = vec4(color, alpha);
}
