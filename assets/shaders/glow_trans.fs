#version 330
// Bioluminescent & Celestial Glowing Translucent Shader.
// Used for floating Sea Palace jellyfish (bells & tentacles), the Sky Palace Orrery Sun,
// and glowing planetary rings so translucent light sources pulse and bloom in SDR & HDR.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform vec3 u_viewPos;
uniform vec3 u_emissiveFactor;
uniform float u_time;
uniform float u_pulseSpeed;
uniform float u_rimPower;
uniform int u_hdrMode;

void main() {
    vec3 N = normalize(fragNormal);
    if (!gl_FrontFacing) N = -N;
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, max(u_rimPower, 1.2));

    // Gentle organic bioluminescent / solar breathing wave along height
    float phase = fragPosition.x * 0.27 + fragPosition.z * 0.23 - fragPosition.y * 0.65;
    float pulse = 0.86 + 0.14 * sin(u_time * max(u_pulseSpeed, 0.5) + phase);

    vec3 baseCol = colDiffuse.rgb;
    vec3 emCol = (dot(u_emissiveFactor, u_emissiveFactor) > 1e-4) ? u_emissiveFactor : baseCol * 1.6;

    // Bright luminous core + intense glowing Fresnel rim edge
    vec3 core = mix(baseCol, vec3(1.0), 0.25) * emCol * (0.85 + 0.45 * NdotV);
    vec3 rim = (emCol + vec3(0.25)) * fresnel * 1.95;
    vec3 color = (core + rim) * pulse;

    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.34);
    }

    float alpha = clamp(colDiffuse.a * (0.72 + 0.78 * fresnel), 0.14, 0.94);
    finalColor = vec4(color, alpha);
}
