#version 330
// Shattering transition: board-only alpha-masked wood shards. Only opaque wooden board & piece
// pixels break into 3D shards; empty water/sky/lava pixels are discarded so the live backdrop
// underneath stays 100% animated and unbroken.
in vec3 fragNormal;
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;     // captured board-only RGBA frame (alpha = 1 on wood, 0 on backdrop)
uniform sampler2D u_wood;
uniform float u_bare;           // 1 = loose splinter, wood all round
uniform float u_alpha;          // smooth fade-out as shards sweep off-screen
uniform float u_dim;            // optional dim blend (0 = bright wood matching un-dimmed board)
uniform int u_quality;          // 0=LOW, 1=MED, 2=HIGH, 3=ULTRA
uniform int u_hdrMode;          // 0=SDR, 1=HDR

void main() {
    vec3 N = normalize(fragNormal);
    float key = max(dot(N, normalize(vec3(-0.25, 0.55, 0.80))), 0.0);
    float d = clamp(u_dim, 0.0, 0.85);
    vec3 col;
    float edgeAlpha = 1.0;
    if (u_bare < 0.5 && fragTexCoord.x < 1.5) {
        vec4 samp = texture(texture0, fragTexCoord);
        if (samp.a < 0.10) discard;
        edgeAlpha = smoothstep(0.10, 0.55, samp.a);
        // unchanged while facing viewer, softly catching warm light as it tumbles
        float turn = 1.0 - max(N.z, 0.0);
        float spec = (u_quality > 0) ? pow(key, 18.0) * min(turn * 3.0, 1.0) * (u_hdrMode > 0 ? 0.18 : 0.12) : 0.0;
        col = samp.rgb * (1.0 - 0.55 * turn) + vec3(1.0, 0.86, 0.62) * spec;
    } else if (u_bare < 0.5) {
        // Back face & extruded fracture walls carry screen UV shifted by +2.0 in X
        vec2 suv = vec2(fragTexCoord.x - 2.0, fragTexCoord.y);
        float mask = texture(texture0, suv).a;
        if (mask < 0.10) discard;
        edgeAlpha = smoothstep(0.10, 0.55, mask);
        col = texture(u_wood, suv * 3.5).rgb * vec3(1.22, 1.06, 0.92) * (0.28 + 0.88 * key)
            + vec3(0.032, 0.016, 0.009);
    } else {
        col = texture(u_wood, fragTexCoord).rgb * vec3(1.22, 1.06, 0.92) * (0.28 + 0.88 * key)
            + vec3(0.032, 0.016, 0.009);
    }
    if (d > 0.001) {
        col = mix(col, vec3(0.012, 0.012, 0.020), d);
    }
    if (u_hdrMode == 0) {
        col = col / (vec3(1.0) + max(col - vec3(0.85), vec3(0.0)) * 0.35);
    }
    finalColor = vec4(col, clamp(u_alpha * edgeAlpha, 0.0, 1.0));
}
