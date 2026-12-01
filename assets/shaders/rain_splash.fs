#version 330
// Real-Life Hard-Surface Raindrop Impact Splash Spray Fragment Shader.
// Renders crisp tiny upward water splatters: an instantaneous V-shaped impact crown at ground hit
// + 5 randomized ballistic micro-droplets arcing up and outward under gravity + delicate base mist.

in vec2 fragUV;
in float fragAge;
in float fragAlpha;
in vec3 fragLight;
in float fragSeed;

out vec4 finalColor;

void main() {
    if (fragAlpha < 0.003 || fragAge >= 1.0) discard;

    vec2 p = vec2((fragUV.x - 0.5) * 2.0, fragUV.y);  // x in [-1,1], y in [0,1]

    // 1. Crisp early upward V-spray crown right at stone/ground impact (first ~45% of burst)
    float early = 1.0 - smoothstep(0.18, 0.55, fragAge);
    float coneX = abs(p.x) - (0.06 + p.y * (0.48 + 0.42 * fragAge));
    float vSpray = exp(-(coneX * coneX) / 0.009) * smoothstep(0.0, 0.10, p.y) * (1.0 - smoothstep(0.32, 0.62, p.y)) * early;

    // 2. Fine central upward rebound needle (Worthington micro-jet)
    float jetH = 0.46 * sin(min(fragAge * 1.45, 1.0) * 3.14159265);
    float jet = exp(-pow(p.x / 0.075, 2.0)) * smoothstep(0.0, 0.06, p.y) * (1.0 - smoothstep(jetH * 0.65, jetH + 0.12, p.y))
              * (1.0 - smoothstep(0.28, 0.72, fragAge));

    // 3. Five crisp randomized ballistic micro-droplets arcing upward & outward under gravity
    float beads = 0.0;
    float gravArc = 4.0 * fragAge * (1.0 - fragAge);  // true parabolic height curve 0 -> 1 -> 0
    for (int i = -2; i <= 2; ++i) {
        float fi = float(i);
        float h1 = fract(sin(fragSeed * 91.7 + fi * 19.3) * 43758.5453);
        float h2 = fract(sin(fragSeed * 53.1 + fi * 37.9) * 43758.5453);
        float dirX = fi * 0.34 + (h1 - 0.5) * 0.22;
        float bx = dirX * (0.16 + 0.86 * pow(fragAge, 0.82));
        float peakY = mix(0.46, 0.88, h2) * (1.0 - abs(fi) * 0.11);
        float by = 0.07 + peakY * gravArc;
        // Slightly stretch each flying droplet along its tangent motion vector
        float d = length((p - vec2(bx, by)) * vec2(1.15, 0.92));
        float rDrop = mix(0.052, 0.088, h1) * (1.0 - 0.30 * fragAge);
        beads += smoothstep(rDrop, rDrop * 0.18, d);
    }

    // 4. Tiny glistening impact mist kiss right at the contact point
    float mist = exp(-dot(vec2(p.x * 1.35, (p.y - 0.08) * 3.0), vec2(p.x * 1.35, (p.y - 0.08) * 3.0)) * 2.6) * 0.24 * early;

    float mask = clamp(vSpray * 0.65 + jet * 0.58 + beads * 0.95 + mist, 0.0, 1.0);
    // Keep edges cleanly zeroed so quad borders are 100% invisible
    float quadEdge = (1.0 - smoothstep(0.80, 1.0, abs(p.x))) * smoothstep(0.0, 0.04, p.y) * (1.0 - smoothstep(0.86, 1.0, p.y));
    float a = mask * quadEdge * fragAlpha;
    if (a < 0.004) discard;

    finalColor = vec4(fragLight * (1.0 + 0.55 * beads), clamp(a, 0.0, 0.80));
}
