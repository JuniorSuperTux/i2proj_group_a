#version 330
// Combat Arena Barrier Digital-Square Ground-Up Construction Shader (Style A: Staggered Voxel Cascade).
// Grows the translucent arena encasement upward from the floor in staggered digital square columns
// with vivid glowing square assembly artifacts before settling into a clean translucent energy barrier.
in vec3 fragPosition;
in vec3 fragNormal;
in vec2 fragTexCoord;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform vec4 colDiffuse;
uniform vec3 u_viewPos;
uniform vec3 u_color;
uniform float u_time;
uniform float u_buildProgress;  // 0.0 = hidden, 0.0..1.0 = rising from ground, 1.0 = complete
uniform float u_yMin;
uniform float u_yMax;
uniform int u_quality;
uniform int u_hdrMode;

float barrierHash2(vec2 p) {
    vec2 q = fract(p * vec2(127.1, 311.7));
    q += dot(q, q + 34.23);
    return fract(q.x * q.y);
}

void main() {
    if (u_buildProgress <= 0.001) discard;

    vec3 N = normalize(fragNormal);
    if (!gl_FrontFacing) N = -N;
    vec3 V = normalize(u_viewPos - fragPosition);
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.2);

    float spanY = max(0.25, u_yMax - u_yMin);
    float hMeters = max(0.0, fragPosition.y - u_yMin);
    float hNorm = clamp(hMeters / spanY, 0.0, 1.0);

    // Continuous world-space perimeter coordinate along whichever wall axis this fragment sits on
    float perim = (abs(N.z) > abs(N.x))
        ? (fragPosition.x + (fragPosition.z >= 0.0 ? 64.0 : 0.0))
        : (fragPosition.z + (fragPosition.x >= 0.0 ? 128.0 : 192.0));

    // Crisp square tiles (~0.42 m on HIGH/ULTRA, ~0.52 m on LOW/MED)
    float cellSize = (u_quality >= 2) ? 0.42 : 0.52;
    vec2 gridPos = vec2(perim, hMeters) / cellSize;
    vec2 cellId = floor(gridPos);
    vec2 cellUv = fract(gridPos);

    // Style A: Staggered Voxel Cascade — each vertical column rises at a slightly staggered phase
    float build = clamp(u_buildProgress, 0.0, 1.0);
    float colDelay = barrierHash2(vec2(cellId.x, 1.37)) * 0.28;
    float colU = clamp((build - colDelay) / 0.72, 0.0, 1.0);
    float colHeight = colU * colU * (3.0 - 2.0 * colU);

    // Per-square organic stagger jitter so discrete squares snap in cleanly along the rising edge
    float cellRand = barrierHash2(cellId + vec2(3.1, 7.7));
    float cellJitter = (cellRand - 0.5) * 0.22;
    float localFrontier = colHeight - (hNorm + cellJitter);

    // Quantized flickering digital artifact squares materializing just ahead of the frontier
    float constructing = 1.0 - smoothstep(0.90, 1.0, build);
    float tick = floor(u_time * 12.0);
    float spawnFlicker = step(0.48, barrierHash2(cellId + vec2(tick * 1.7, 9.1)));
    float preSquare = step(-0.14, localFrontier) * (1.0 - step(0.0, localFrontier)) * spawnFlicker * constructing;

    float solidMask = (build >= 0.999) ? 1.0 : smoothstep(-0.025, 0.02, localFrontier);
    float activeMask = max(solidMask, preSquare);
    if (activeMask < 0.01) discard;

    // Prominent glowing digital-square construction frontier right behind the leading edge
    float frontierBand = max(
        (1.0 - smoothstep(0.0, 0.34, max(0.0, localFrontier))) * constructing * solidMask,
        preSquare
    );
    float flicker = 0.76 + 0.24 * sin(u_time * 22.0 + cellId.x * 2.9 + cellId.y * 5.7);

    // Crisp square tile edges + clear dark pixel seams between assembling squares
    vec2 dEdge = min(cellUv, 1.0 - cellUv);
    float minEdge = min(dEdge.x, dEdge.y);
    float seamGap = smoothstep(0.055, 0.095, minEdge);
    float tileFill = mix(1.0, seamGap, frontierBand * 0.92);
    if (tileFill < 0.08 && frontierBand > 0.35) discard;

    // Crisp inner luminous square frame on every assembling tile
    float borderLine = 1.0 - smoothstep(0.085, 0.165, minEdge);
    float settledGrid = (1.0 - smoothstep(0.03, 0.075, minEdge)) * (0.62 * constructing);

    vec3 baseCol = (dot(u_color, u_color) > 1e-4) ? u_color : colDiffuse.rgb;
    vec3 hotCol = mix(baseCol, vec3(1.0, 0.99, 0.96), 0.82);

    // Steady translucent glass barrier appearance once constructed
    float shimmer = 1.0;
    if (u_quality >= 1) {
        float wave = sin(perim * 0.65 - u_time * 1.8 + hNorm * 4.0) * 0.5 + 0.5;
        shimmer = 0.88 + 0.12 * wave;
    }

    vec3 glassRgb = baseCol * (0.95 + 0.90 * fresnel) * shimmer;
    vec3 frontierRgb = mix(baseCol * 2.1, hotCol * 3.1, borderLine) * flicker;
    vec3 gridRgb = mix(baseCol * 1.75, hotCol * 1.85, 0.35);

    vec3 color = mix(glassRgb, frontierRgb, clamp(frontierBand * 0.95, 0.0, 1.0));
    color += gridRgb * settledGrid * (u_quality >= 1 ? 1.0 : 0.55);
    // Crisp ground emitter surge line while constructing
    float groundGlow = exp(-hNorm * 7.0) * constructing * 0.95;
    color += hotCol * groundGlow;

    if (u_hdrMode == 0) {
        color = color / (vec3(1.0) + color * 0.28);
    }

    float baseAlpha = max(colDiffuse.a, 0.13) * (0.78 + 0.85 * fresnel);
    float frontierAlpha = clamp(0.46 + 0.48 * borderLine, 0.38, 0.94);
    float alpha = mix(baseAlpha, frontierAlpha, frontierBand);
    alpha = max(alpha, settledGrid * 0.55 + groundGlow * 0.45);
    alpha *= activeMask * tileFill * (gl_FrontFacing ? 1.0 : 0.82);
    alpha = clamp(alpha, 0.0, 0.94);

    if (alpha < 0.004) discard;
    finalColor = vec4(color, alpha);
}
