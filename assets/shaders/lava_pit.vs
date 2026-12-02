#version 330
// Boiling Molten Lava Pit Vertex Shader.
// Displaces walkable lava pit & crater surfaces with slow viscous convective heave
// and localized boiling swells while keeping displacements safely below bridges.
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;

uniform mat4 mvp;
uniform mat4 matModel;
uniform mat4 matNormal;
uniform mat4 u_lightVP;
uniform float u_time;

out vec3 fragPosition;
out vec2 fragTexCoord;
out vec3 fragNormal;
out vec4 fragColor;
out vec4 fragPosLightSpace;

float lavaHeave(vec2 xz, float t) {
    float w1 = sin(xz.x * 0.95 - t * 1.45 + cos(xz.y * 0.78 + t * 0.9)) * 0.024;
    float w2 = cos(xz.y * 1.35 + t * 1.85 - sin(xz.x * 1.15 - t * 1.2)) * 0.018;
    float w3 = sin((xz.x + xz.y) * 1.85 - t * 2.6) * 0.010;
    return w1 + w2 + w3;
}

void main() {
    vec4 world = matModel * vec4(vertexPosition, 1.0);
    float dy = lavaHeave(world.xz, u_time);

    // Analytical slope normal from finite difference so specular & rim lighting follow the boiling swells
    float eps = 0.08;
    float hx = lavaHeave(world.xz + vec2(eps, 0.0), u_time);
    float hz = lavaHeave(world.xz + vec2(0.0, eps), u_time);
    vec3 waveN = normalize(vec3((dy - hx) / eps, 1.0, (dy - hz) / eps));

    vec3 displacedLocal = vertexPosition + vec3(0.0, dy, 0.0);
    vec4 worldDisp = matModel * vec4(displacedLocal, 1.0);

    fragPosition = worldDisp.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vec4(1.0);
    fragNormal = normalize(mix(normalize(vec3(matNormal * vec4(vertexNormal, 0.0))), waveN, 0.72));
    fragPosLightSpace = u_lightVP * worldDisp;
    gl_Position = mvp * vec4(displacedLocal, 1.0);
}
