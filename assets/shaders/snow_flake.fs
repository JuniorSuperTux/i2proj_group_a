#version 330
// Sunlit Mountain Snowflake Fragment Shader.
// Renders a natural mix of soft powdery snow tufts and delicate 6-fold hexagonal crystal flakes
// with gentle alpine ice-blue underside depth and sunlight glints. Follows u_quality and u_hdrMode.

in vec2 fragUV;
in float fragAlpha;
in vec3 fragLight;
in float fragPhase;
in float fragDetail;
in float fragSparkle;

out vec4 finalColor;

uniform int u_quality;   // 0=LOW, 1=MEDIUM, 2=HIGH, 3=ULTRA
uniform int u_hdrMode;   // 0=SDR, 1=HDR

void main() {
    if (fragAlpha < 0.003) discard;

    vec2 p = (fragUV - vec2(0.5)) * 2.0;
    float r2 = dot(p, p);
    if (r2 > 1.0) discard;
    float r = sqrt(r2);

    // Soft powdery snow tuft baseline (used directly on LOW and for distant bokeh flakes)
    float softCore = exp(-r2 * 3.5) * (1.0 - smoothstep(0.68, 1.0, r));
    float shape = softCore;

    if (u_quality > 0 && fragDetail > 0.02) {
        // Blend between soft cotton tufts and crisp 6-pointed crystalline snowflakes
        float isCrystal = smoothstep(0.40, 0.72, fract(fragPhase * 5.17));
        float ang = atan(p.y, p.x);
        float arm6 = 0.5 + 0.5 * cos(6.0 * ang);
        float crystalRadius = mix(0.56, 0.96, pow(arm6, 1.8));
        float crystalMask = 1.0 - smoothstep(crystalRadius - 0.16, crystalRadius + 0.08, r);
        float centerHex = exp(-r2 * 6.5);
        float crystalShape = max(centerHex, crystalMask * (0.76 + 0.24 * arm6));

        if (u_quality >= 2) {
            // Subtle secondary dendrite ring on HIGH / ULTRA for close-up snowflakes
            float branch = exp(-pow((r - 0.58) / 0.13, 2.0)) * pow(arm6, 2.5) * 0.42;
            crystalShape = clamp(crystalShape + branch, 0.0, 1.0);
        }

        // Slightly organic irregular soft tuft on non-crystal flakes
        float tuftEdge = 0.84 + 0.14 * cos(3.0 * ang + fragPhase * 12.56);
        float tuftShape = exp(-r2 * 2.9) * (1.0 - smoothstep(tuftEdge - 0.28, tuftEdge + 0.10, r));

        float detailed = mix(tuftShape, crystalShape, isCrystal);
        shape = mix(softCore, detailed, fragDetail);
    }

    float a = shape * fragAlpha;
    if (a < 0.004) discard;

    // Delicate alpine underside cool-blue depth so snowflakes remain legible even over bright clouds
    float shadeGrad = clamp(0.5 - p.y * 0.45, 0.0, 1.0);
    vec3 iceTint = mix(vec3(0.84, 0.91, 1.00), vec3(1.00, 0.99, 0.97), shadeGrad);
    vec3 col = fragLight * iceTint;

    // Subtle sunlit ice-crystal glint (MEDIUM+)
    if (u_quality > 0 && fragSparkle > 0.01) {
        float coreGlint = exp(-r2 * 9.0) * fragSparkle;
        col += vec3(1.0, 0.97, 0.90) * (coreGlint * (u_hdrMode != 0 ? 0.65 : 0.35));
    }

    if (u_hdrMode == 0) {
        // Smooth SDR shoulder keeps snow crisp luminous white without harsh clipping
        col = col / (vec3(1.0) + max(col - vec3(0.86), vec3(0.0)) * 0.55);
    } else {
        col = min(col, vec3(1.48));
    }

    finalColor = vec4(col, clamp(a, 0.0, 0.88));
}
