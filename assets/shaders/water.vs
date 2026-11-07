#version 330
// Animated river/water surface displacement (Section 1.2 / 9.4).
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;

uniform mat4 mvp;
uniform mat4 matModel;
uniform mat4 u_lightVP;
uniform float u_time;

out vec3 fragPosition;
out vec2 fragTexCoord;
out vec3 fragNormal;
out vec4 fragPosLightSpace;

void main() {
    vec3 p = vertexPosition;
    float t = u_time;
    float a1 = p.x * 1.30 + t * 1.6;
    float a2 = p.z * 0.90 - t * 1.1 + p.x * 0.40;
    float a3 = (p.x + p.z) * 2.70 + t * 2.3;
    p.y += sin(a1) * 0.035 + sin(a2) * 0.025 + sin(a3) * 0.012;
    float dx = 1.30 * cos(a1) * 0.035 + 0.40 * cos(a2) * 0.025 + 2.70 * cos(a3) * 0.012;
    float dz = 0.90 * cos(a2) * 0.025 + 2.70 * cos(a3) * 0.012;

    vec4 world = matModel * vec4(p, 1.0);
    fragPosition = world.xyz;
    fragTexCoord = vertexTexCoord;
    fragNormal = normalize(vec3(-dx, 1.0, -dz));
    fragPosLightSpace = u_lightVP * world;
    gl_Position = mvp * vec4(p, 1.0);
}
