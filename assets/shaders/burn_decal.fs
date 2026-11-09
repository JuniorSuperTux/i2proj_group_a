#version 330
// Persistent Ground Burn Decal Shader (CLAUDE.md 14.7, 22): an irregular, lobed patch of
// fire per decal (random rotation, stretch and outline from u_seed), not a perfect circle.
in vec2 fragTexCoord;

out vec4 finalColor;

uniform float u_time;
uniform float u_lifeTime; // seconds remaining (3.0 s total)
uniform float u_seed;     // 0..1 per decal
uniform sampler2D u_noiseTex;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float a = u_seed * 6.2831;
    vec2 p = mat2(cos(a), -sin(a), sin(a), cos(a)) * uv;
    p.x *= 1.0 + 0.9 * fract(u_seed * 7.31);                 // elongated, random direction
    float ang = atan(p.y, p.x);
    // outline radius wobbles with angle (lobes) and position (dents), always inside the quad
    float lobes = texture(u_noiseTex, vec2(cos(ang), sin(ang)) * 0.22 + vec2(u_seed * 3.7, u_seed * 1.9)).r;
    float dents = texture(u_noiseTex, uv * 1.4 + vec2(u_seed * 5.3, 0.31)).r;
    float rim = 0.42 + 0.58 * clamp(lobes * 0.75 + dents * 0.45 - 0.1, 0.0, 1.0);
    float dist = length(p) * 2.0 / rim;
    if (dist > 1.0) discard;

    float noise = texture(u_noiseTex, fragTexCoord * 3.0 + vec2(u_seed, u_time * 0.5)).r;
    float alphaFade = clamp(u_lifeTime / 3.0, 0.0, 1.0);

    float charRim = smoothstep(0.55, 0.95, dist + noise * 0.18);
    vec3 charColor = vec3(0.05, 0.02, 0.01);

    float fireCore = smoothstep(0.0, 0.5, (1.0 - dist) * noise);
    vec3 fireColor = mix(vec3(1.0, 0.2, 0.0), vec3(1.0, 0.85, 0.1), fireCore * 2.0);

    vec3 finalRGB = mix(fireColor * 3.0, charColor, charRim);
    float finalAlpha = (1.0 - charRim) * alphaFade * smoothstep(1.0, 0.85, dist);
    finalColor = vec4(finalRGB, finalAlpha);
}
