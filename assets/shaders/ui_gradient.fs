#version 330
// Emissive golden-red gradient fill for the XIANQI: CHAOS title (Section 2.1).
in vec2 fragTexCoord;
in vec4 fragColor;
out vec4 finalColor;

uniform sampler2D texture0;
uniform vec3 u_colTop;
uniform vec3 u_colBottom;
uniform vec4 u_rect;        // left, top, right, bottom in framebuffer pixels (top-left origin)
uniform float u_screenH;    // framebuffer height
uniform float u_time;

void main() {
    float a = texture(texture0, fragTexCoord).a * fragColor.a;
    float y = u_screenH - gl_FragCoord.y;
    float k = clamp((y - u_rect.y) / max(u_rect.w - u_rect.y, 1.0), 0.0, 1.0);
    vec3 c = mix(u_colTop, u_colBottom, smoothstep(0.0, 1.0, k));
    float x = (gl_FragCoord.x - u_rect.x) / max(u_rect.z - u_rect.x, 1.0);
    float sweepPos = fract(u_time * 0.12) * 1.8 - 0.4;
    float sweep = smoothstep(0.09, 0.0, abs(x - sweepPos - (k - 0.5) * 0.18));
    c += vec3(1.0, 0.92, 0.75) * sweep * 0.55;
    finalColor = vec4(c, a);
}
