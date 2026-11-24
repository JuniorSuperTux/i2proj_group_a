#version 330
// Full-screen clip-space far-plane vertex shader for the 3D sky dome.
// Placing the sky at z = 0.999999 allows Hardware Early-Z to reject ~65% of screen
// pixels already covered by the opaque arena, colossal backdrop, and fighters!
in vec3 vertexPosition;
in vec2 vertexTexCoord;

out vec2 fragTexCoord;

void main() {
    fragTexCoord = vertexTexCoord;
    gl_Position = vec4(vertexTexCoord.x * 2.0 - 1.0, 1.0 - vertexTexCoord.y * 2.0, 0.999999, 1.0);
}
