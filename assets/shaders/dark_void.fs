#version 330
// Cosmic nebula void (CLAUDE.md 9.5, 19.10): layered fbm nebula clouds tinted by
// the battlefield glow, slow swirl, dust lanes, two star layers that twinkle,
// a bright core and a vignette. Drawn as a full-screen quad behind the world.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform vec2 u_resolution;
uniform vec3 u_glow;    // per-battlefield glow tint (12.1)
uniform vec3 u_base;
uniform int u_useNebulaTex;
uniform int u_quality;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    int oct = (u_quality >= 2) ? 4 : ((u_quality == 1) ? 3 : 2);
    float v = 0.0, a = 0.5;
    mat2 r = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 4; ++i) {
        if (i >= oct) break;
        v += a * noise(p); p = r * p * 2.03 + 11.7; a *= 0.5;
    }
    return v;
}
float stars(vec2 uv, float scale, float thresh) {
    vec2 g = uv * scale;
    vec2 id = floor(g), f = fract(g) - 0.5;
    float h = hash(id);
    if (h < thresh) return 0.0;
    vec2 off = vec2(hash(id + 3.1), hash(id + 7.7)) - 0.5;
    float d = length(f - off * 0.6);
    float tw = 0.6 + 0.4 * sin(u_time * (1.5 + 3.0 * h) + h * 40.0);
    return smoothstep(0.08, 0.0, d) * tw * (h - thresh) / (1.0 - thresh);
}

void main() {
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_resolution.xy) / u_resolution.y;
    float t = u_time * 0.015;

    vec3 color;
    float density;
    if (u_useNebulaTex != 0) {
        vec4 nebSample = texture(texture0, fragTexCoord);
        color = nebSample.rgb;
        density = nebSample.a;
    } else {
        // domain-warped nebula fallback
        vec2 q = vec2(fbm(uv * 1.6 + t), fbm(uv * 1.6 - t + 4.3));
        float n = fbm(uv * 2.2 + q * 1.8 + vec2(t * 2.0, -t));
        float n2 = fbm(uv * 3.7 - q * 1.2 + 8.0);
        float lanes = smoothstep(0.35, 0.75, fbm(uv * 5.0 + q * 3.0 + 2.0));     // dark dust lanes

        vec3 c1 = u_glow * 6.0 + vec3(0.05, 0.0, 0.08);                         // battlefield tint
        vec3 c2 = vec3(0.35, 0.10, 0.55) * 0.55;                                  // violet
        vec3 c3 = vec3(0.05, 0.25, 0.45) * 0.5;                                   // teal
        vec3 neb = mix(c2, c1, smoothstep(0.3, 0.8, n));
        neb = mix(neb, c3, smoothstep(0.55, 0.85, n2) * 0.6);
        density = smoothstep(0.38, 0.95, n) * (1.0 - 0.75 * lanes);
        color = u_base + neb * density * 0.75;
    }

    // glowing core and soft pulse
    float dist = length(uv - vec2(0.15, 0.08));
    color += u_glow * (0.6 / (dist * 3.0 + 0.6)) * (0.9 + 0.1 * sin(u_time * 0.8));

    // stars: dense faint layer + sparse bright layer (dimmed inside dense nebula)
    float s = stars(uv + t * 0.2, 90.0, 0.93) * 0.7 + stars(uv - t * 0.1, 28.0, 0.975) * 1.6;
    color += vec3(0.85, 0.9, 1.0) * s * (1.0 - density * 0.6);

    vec2 v_uv = fragTexCoord * (1.0 - fragTexCoord.yx);
    float vig = pow(max(v_uv.x * v_uv.y * 16.0, 0.0), 0.22);
    finalColor = vec4(color * vig, 1.0);
}
