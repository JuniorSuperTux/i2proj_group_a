#version 330
// Water droplet (CLAUDE.md 11.3): bright aqua body with Fresnel rim + glint.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
out vec4 finalColor;

uniform vec3 u_viewPos;
uniform vec3 u_spotlightPos;
uniform float u_alpha;
uniform vec3 u_tint;       // body colour (sea water / lava ember)
uniform float u_emissive;  // self-glow for embers (CLAUDE.md 12.2)

void main() {
    vec3 N = normalize(fragNormal);
    vec3 V = normalize(u_viewPos - fragPosition);
    vec3 L = normalize(u_spotlightPos - fragPosition);
    float fres = pow(1.0 - max(dot(N, V), 0.0), 2.5);
    float spec = pow(max(dot(N, normalize(L + V)), 0.0), 60.0);
    vec3 c = u_tint * u_emissive + u_tint * (0.55 + 0.45 * max(dot(N, L), 0.0)) + vec3(0.75, 0.92, 1.0) * fres * 0.8
           + vec3(1.0) * spec * 1.4;
    finalColor = vec4(c, u_alpha * (0.55 + 0.45 * fres));
}
