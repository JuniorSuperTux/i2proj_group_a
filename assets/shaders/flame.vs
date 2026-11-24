#version 330
// Real-time Wavering 3D Fire Vertex Shader for arena braziers, censers & fire-pyres.
// Uses vertex texcoord.y (0 = anchored base in coals, 1 = upper flame tip) so the base
// stays locked inside the bowl while upper tongues sway, stretch, and lick organically.
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;

uniform mat4 mvp;
uniform mat4 matModel;
uniform float u_time;

out vec3 fragPosition;
out vec2 fragTexCoord;
out float fragTip;

void main() {
    vec4 world = matModel * vec4(vertexPosition, 1.0);
    // vertexTexCoord.y stores normalized flame height (0 at coal base -> 1 at flame tip)
    float tip = clamp(vertexTexCoord.y, 0.0, 1.0);
    float swayMask = tip * tip;
    // Unique phase per brazier based on its horizontal world location
    float seed = floor(world.x * 0.5) * 1.73 + floor(world.z * 0.5) * 2.91;
    float t = u_time;

    // Multi-frequency organic wind sway & flame curl
    float wx = sin(t * 6.2 + seed + tip * 3.8) * 0.11 + sin(t * 11.4 - seed * 1.4 + tip * 6.0) * 0.045;
    float wz = cos(t * 5.5 + seed * 1.3 + tip * 3.4) * 0.10 + cos(t * 10.1 + seed + tip * 5.5) * 0.042;
    // Vertical flame stretch / lick pulsing
    float wy = sin(t * 8.6 + seed * 2.1 + tip * 2.0) * 0.14 + sin(t * 14.3 - seed) * 0.05;

    world.x += wx * swayMask;
    world.z += wz * swayMask;
    world.y += wy * tip;

    fragPosition = world.xyz;
    fragTexCoord = vertexTexCoord;
    fragTip = tip;
    gl_Position = mvp * vec4(vertexPosition + vec3(wx * swayMask, wy * tip, wz * swayMask), 1.0);
}
