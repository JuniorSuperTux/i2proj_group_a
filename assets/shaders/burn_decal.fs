#version 330 core
// Persistent Ground Burn Decal Shader (Combat Physics Spec §6.1).
in vec3 fragPosition;
in vec2 fragTexCoord;

out vec4 finalColor;

uniform float u_time;
uniform float u_lifeTime; // seconds remaining (3.0 s total)
uniform sampler2D u_noiseTex;

void main() {
    vec2 uv = fragTexCoord - vec2(0.5);
    float dist = length(uv) * 2.0;
    if (dist > 1.0) discard;

    // Procedural flame noise displacement
    float noise = texture(u_noiseTex, fragTexCoord * 3.0 + vec2(0.0, u_time * 0.5)).r;
    float alphaFade = clamp(u_lifeTime / 3.0, 0.0, 1.0);

    float charRim = smoothstep(0.6, 0.9, dist + noise * 0.15);
    vec3 charColor = vec3(0.05, 0.02, 0.01); // scorched black ground

    float fireCore = smoothstep(0.0, 0.5, (1.0 - dist) * noise);
    vec3 fireColor = mix(vec3(1.0, 0.2, 0.0), vec3(1.0, 0.85, 0.1), fireCore * 2.0);

    vec3 finalRGB = mix(fireColor * 3.0, charColor, charRim);
    float finalAlpha = (1.0 - charRim) * alphaFade;

    finalColor = vec4(finalRGB, finalAlpha);
}
