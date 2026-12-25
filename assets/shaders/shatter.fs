#version 330
// Shattering transition: broken pieces of the last frame. The front of each shard shows the
// captured picture; its broken sides and back, and the loose splinters, are bare wood.
in vec3 fragNormal;
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;     // captured frame
uniform sampler2D u_wood;
uniform float u_bare;           // 1 = loose splinter, wood all round

void main() {
    vec3 N = normalize(fragNormal);
    float key = max(dot(N, normalize(vec3(-0.25, 0.55, 0.80))), 0.0);
    vec3 col;
    if (u_bare < 0.5 && fragTexCoord.x < 1.5) {
        // unchanged while it still faces the viewer, catching the light as it turns
        float turn = 1.0 - max(N.z, 0.0);
        col = texture(texture0, fragTexCoord).rgb * (1.0 - 0.65 * turn) + vec3(1.0, 0.86, 0.62) * pow(key, 18.0) * min(turn * 3.0, 1.0) * 0.22;
    } else {
        col = texture(u_wood, fragTexCoord).rgb * vec3(1.45, 1.25, 1.05) * (0.28 + 1.05 * key) + vec3(0.05, 0.025, 0.012);
    }
    finalColor = vec4(col, 1.0);
}
