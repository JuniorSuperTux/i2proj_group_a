#version 330
// Real-Life Optical Raindrop Streak Fragment Shader.
// Renders delicate, fine, translucent motion-blurred raindrops (and crisp falling droplet beads
// when panning the camera upward into the storm sky). Never glows like neon strips.

in vec2 fragUV;
in float fragAlpha;
in vec3 fragLight;
in float fragPhase;
in float fragHeadOn;

out vec4 finalColor;

uniform float u_time;

void main() {
    if (fragAlpha < 0.002) discard;

    float dx = (fragUV.x - 0.5) * 2.0;
    float radial = exp(-dx * dx * 4.2);

    // Side-on falling streak: crisp tapered motion trail + glistening leading refractive bead
    float tail = smoothstep(0.0, 0.52, fragUV.y) * (1.0 - smoothstep(0.84, 1.0, fragUV.y));
    float headBead = exp(-pow((fragUV.y - 0.86) / 0.11, 2.0)) * 0.80;
    float osc = 0.84 + 0.16 * sin(fragUV.y * 14.0 + fragPhase * 6.28318 + u_time * 12.0);
    float streakProfile = radial * (tail * osc * 0.84 + headBead);

    // Straight-overhead falling droplet bead (when looking directly up into pouring rain!)
    vec2 centered = (fragUV - vec2(0.5)) * 2.0;
    float beadProfile = exp(-dot(centered, centered) * 3.4);

    float profile = mix(streakProfile, beadProfile, fragHeadOn);
    float a = profile * fragAlpha;
    if (a < 0.003) discard;

    vec3 col = fragLight * (0.96 + 0.28 * headBead * radial);
    finalColor = vec4(col, clamp(a, 0.0, 0.82));
}
