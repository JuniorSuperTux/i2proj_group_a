#version 330
// Board interaction markers: legal-move dots, capture rings, selection & hover.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec3 u_color;
uniform float u_time;
uniform int u_style;      // 0 dot, 1 capture ring, 2 selection halo, 3 last-move frame, 4 hover ring, 5 drag landing reticle
uniform float u_intensity;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float r = length(uv);
    float a = 0.0;
    float pulse = 0.5 + 0.5 * sin(u_time * 4.0);
    if (u_style == 0) {
        a = (smoothstep(0.13, 0.10, r) + exp(-r * 9.0) * 0.55 * (0.7 + 0.3 * pulse)) * smoothstep(0.50, 0.42, r);
    } else if (u_style == 1) {
        float ring = smoothstep(0.34, 0.38, r) * (1.0 - smoothstep(0.42, 0.46, r));
        float dashes = 0.6 + 0.4 * sin(atan(uv.y, uv.x) * 8.0 - u_time * 3.0);
        a = (ring * dashes + exp(-abs(r - 0.40) * 20.0) * 0.35 * pulse) * smoothstep(0.50, 0.44, r);
    } else if (u_style == 2) {
        // Pure circular selection glow: tapers smoothly to exact 0 before the quad border (never square!)
        float edgeMask = smoothstep(0.50, 0.40, r);
        float ring = exp(-abs(r - 0.34) * 18.0) * (0.78 + 0.22 * pulse);
        float halo = exp(-r * r * 14.0) * 0.38;
        a = (ring + halo) * edgeMask;
    } else if (u_style == 3) {
        vec2 q = abs(uv);
        float box = max(q.x, q.y);
        float frame = smoothstep(0.30, 0.40, box) * (1.0 - smoothstep(0.44, 0.48, box));
        float corners = step(0.22, min(q.x, q.y));
        a = frame * (0.25 + 0.75 * corners);
    } else if (u_style == 5) {
        // Drag landing reticle (CLAUDE.md 12.3): spinning brackets + pulsing core (fwidth-antialiased).
        float dr = max(fwidth(r), 1e-4);
        vec2 duv = max(fwidth(uv), vec2(1e-4));
        float ang = atan(uv.y, uv.x) + u_time * 2.5;
        float aaR = max(0.025, dr * 1.1);
        float ring = smoothstep(0.36 - aaR, 0.36 + aaR * 0.5, r) * (1.0 - smoothstep(0.42 - aaR * 0.5, 0.42 + aaR, r));
        float brackets = smoothstep(-0.08, 0.08, sin(ang * 4.0)) * ring;
        float core = (1.0 - smoothstep(0.0, 0.12 + 0.04 * pulse, r)) * 0.9;
        float cx = 1.0 - smoothstep(max(0.012, duv.x * 0.65) - duv.x * 0.5, max(0.012, duv.x * 0.65) + duv.x * 0.5, abs(uv.x));
        float cy = 1.0 - smoothstep(max(0.012, duv.y * 0.65) - duv.y * 0.5, max(0.012, duv.y * 0.65) + duv.y * 0.5, abs(uv.y));
        float crossMask = smoothstep(0.15, 0.17, r) * (1.0 - smoothstep(0.29, 0.31, r));
        float cross = clamp(cx + cy, 0.0, 1.0) * crossMask * 0.7;
        a = brackets + core + cross + exp(-r * 6.0) * 0.25;
    } else {
        a = smoothstep(0.40, 0.43, r) * (1.0 - smoothstep(0.46, 0.49, r)) * 0.9 + exp(-r * 5.0) * 0.08;
    }
    a = clamp(a, 0.0, 1.0);
    if (a < 0.01) discard;
    finalColor = vec4(u_color * u_intensity, a);
}
