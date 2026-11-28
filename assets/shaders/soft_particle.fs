#version 330
// Soft billboard particle with procedural wispy turbulence so smoke and fiery
// exhaust plumes form torn, luminous wisps instead of uniform circular balls.
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform int u_wispy;

void main() {
    vec2 p = fragTexCoord - vec2(0.5);
    float r = length(p) * 2.0;
    if (r >= 1.0) discard;

    if (u_wispy != 0) {
        // Dual-layer turbulent curl wisps break up the circular silhouette
        vec2 uv1 = fragTexCoord * 1.35 + vec2(u_time * 0.22, -u_time * 0.34);
        vec2 uv2 = fragTexCoord * 2.15 + vec2(-u_time * 0.28, u_time * 0.19);
        float n1 = texture(texture0, uv1).r;
        float n2 = texture(texture0, uv2).r;
        float n = n1 * 0.62 + n2 * 0.38;

        // Warped radial mask: torn wispy edges + soft glowing core
        float rWarp = r + (n - 0.5) * 0.62;
        float core = smoothstep(1.0, 0.05, rWarp);
        float wisp = smoothstep(0.24, 0.86, n) * smoothstep(1.02, 0.18, r);
        float a = mix(core * core, wisp * core, 0.55);

        // Hot incandescent brightening near the center of additive/emissive wisps
        vec3 col = fragColor.rgb * (0.85 + 0.55 * core * core);
        float outA = fragColor.a * a;
        if (outA < 0.01) discard;
        finalColor = vec4(col, outA);
        return;
    }

    float a = smoothstep(1.0, 0.0, r);
    a *= a;
    if (a * fragColor.a < 0.01) discard;
    finalColor = vec4(fragColor.rgb, fragColor.a * a);
}
