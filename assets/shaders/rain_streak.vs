#version 330
// GPU-Driven Multi-Depth 3D Falling Rain Streak Vertex Shader.
// Wraps thousands of delicate photographic rain streaks seamlessly around u_boxCenter in 1 draw call,
// follows the full 3D camera view (including panning straight upward into the stormy sky!),
// enforces sub-pixel energy-conserving minimum width, and caps luminance below HDR bloom threshold
// so raindrops read as real translucent falling water — never glowing neon light strips.

in vec3 vertexPosition;   // normalized seed (sx, sy, sz) in [0, 1]^3
in vec3 vertexNormal;     // per-drop attributes: (speedScale, lengthScale, phase01)
in vec2 vertexTexCoord;   // quad corner (u, v) in {0, 1}^2  (v=0 tail top, v=1 leading head bottom)

uniform mat4 mvp;
uniform float u_time;
uniform vec3 u_camPos;
uniform vec2 u_resolution;
uniform float u_tanHalfFov;

uniform vec3 u_boxCenter;
uniform vec3 u_boxSize;
uniform vec3 u_windVel;       // fast real-life storm fall velocity (e.g. (2.4, -22.5, 1.3))
uniform float u_gustAmp;      // subtle horizontal wind gust amplitude
uniform float u_baseWidth;    // physical streak width in meters
uniform float u_baseLength;   // physical streak length in meters
uniform float u_opacity;
uniform float u_floorY;       // smooth fade-out below floor/water surface
uniform vec4 u_boardFade;     // (cx, cz, radius, minOpacityFactor) gentle readability veil over board center

// Scene lighting for physically lit raindrops (moonlight + sky + lightning + local lanterns/pearls)
uniform vec3 u_sunDir;
uniform vec3 u_sunColor;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform float u_lightning;
uniform vec4 u_lightPos[8];
uniform vec4 u_lightCol[8];
uniform int u_lightCount;

out vec2 fragUV;
out float fragAlpha;
out vec3 fragLight;
out float fragPhase;
out float fragHeadOn;

void main() {
    float speedScale = max(vertexNormal.x, 0.50);
    float lenScale = max(vertexNormal.y, 0.50);
    float phase = vertexNormal.z;

    // Subtle organic wind gust swaying smoothly across world space
    float gustX = sin(u_time * 0.68 + vertexPosition.z * 6.28318 + phase * 3.1) * u_gustAmp;
    float gustZ = cos(u_time * 0.54 + vertexPosition.x * 6.28318 + phase * 2.3) * (u_gustAmp * 0.72);
    vec3 vel = vec3(
        u_windVel.x * (0.86 + 0.28 * phase) + gustX,
        u_windVel.y * speedScale,
        u_windVel.z * (0.86 + 0.28 * phase) + gustZ
    );

    // Seamless 3D torus wrap around u_boxCenter (which tracks camera XY & vertical pitch!)
    vec3 boxMin = u_boxCenter - u_boxSize * 0.5;
    vec3 rawPos = vertexPosition * u_boxSize + vel * u_time;
    vec3 dropPos = mod(rawPos - boxMin, u_boxSize) + boxMin;

    // Soft volume boundary fades so drops enter/exit cleanly in all 3 axes (including overhead!)
    vec3 relBox = abs(dropPos - u_boxCenter) / max(u_boxSize * 0.5, vec3(0.01));
    float edgeFadeXZ = 1.0 - smoothstep(0.76, 1.0, max(relBox.x, relBox.z));
    float edgeFadeY  = 1.0 - smoothstep(0.82, 1.0, relBox.y);
    float floorFade  = smoothstep(u_floorY - 0.10, u_floorY + 0.35, dropPos.y);

    vec3 toCam = u_camPos - dropPos;
    float dist = length(toCam);
    vec3 viewDir = toCam / max(dist, 1e-4);

    // Allow close overhead raindrops when panning upward while avoiding lens-clipping pop-in
    float nearFade = smoothstep(0.95, 2.35, dist);
    float farFade  = 1.0 - smoothstep(22.0, 44.0, dist);

    // Velocity-aligned cylindrical billboard basis (robust even when looking straight up into rain!)
    vec3 fallDir = normalize(vel);
    vec3 rightDir = cross(viewDir, fallDir);
    float rLen = length(rightDir);
    if (rLen < 0.008) {
        rightDir = normalize(cross(viewDir, vec3(1.0, 0.0, 0.0)));
        if (length(rightDir) < 0.008) rightDir = vec3(0.0, 0.0, 1.0);
    } else {
        rightDir /= rLen;
    }
    // Tangent along streak projected onto camera plane for crisp overhead converging streaks
    vec3 streakAxis = normalize(cross(rightDir, viewDir));
    // Ensure streakAxis aligns with downward fallDir projection
    if (dot(streakAxis, fallDir) < 0.0) streakAxis = -streakAxis;

    float sinView = clamp(rLen, 0.0, 1.0);
    float headOn = 1.0 - smoothstep(0.06, 0.34, sinView);

    // Physical dimensions + energy-conserving minimum screen width (silky anti-aliased rain)
    float streakLen = u_baseLength * lenScale;
    float trueW = u_baseWidth * (0.80 + 0.44 * phase) * mix(1.0, 1.75, headOn);
    float pxWorld = (dist * 2.0 * max(u_tanHalfFov, 0.2)) / max(u_resolution.y, 1.0);
    float minW = pxWorld * 1.15;
    float drawW = max(trueW, minW);
    float aaGain = clamp(trueW / max(drawW, 1e-5), 0.30, 1.0);

    // True perspective foreshortening: side-on drops are crisp streaks, straight-overhead drops become falling beads!
    float projLen = max(streakLen * max(sinView, 0.12), drawW * mix(2.4, 3.0, headOn));

    float sideOff = (vertexTexCoord.x - 0.5) * drawW;
    float lenOff  = (vertexTexCoord.y - 0.5) * projLen;
    vec3 worldPos = dropPos + rightDir * sideOff + streakAxis * lenOff;

    // Optional gentle board-center readability attenuation
    float boardVis = 1.0;
    if (u_boardFade.z > 0.1) {
        float dBoard = length(dropPos.xz - u_boardFade.xy);
        float centerMask = 1.0 - smoothstep(u_boardFade.z * 0.45, u_boardFade.z * 1.15, dBoard);
        boardVis = mix(1.0, u_boardFade.w, centerMask);
    }

    // Balanced optical additive rain refraction (natural photographic "50%" visibility):
    // delicate translucent streaks in twilight, catching firelight/pearls, flashing bright in lightning!
    vec3 sunD = normalize(u_sunDir);
    float forwardScatter = pow(clamp(dot(-viewDir, sunD) * 0.5 + 0.5, 0.0, 1.0), 2.6);
    float moonRim = pow(clamp(dot(viewDir, -sunD), 0.0, 1.0), 4.5);
    vec3 baseCol = mix(u_skyAmbient * 1.30 + vec3(0.14, 0.22, 0.31), u_rimColor * 0.52, 0.34 + 0.40 * forwardScatter);
    baseCol += u_sunColor * (0.18 * forwardScatter + 0.30 * moonRim);
    // Lightning strikes flash falling raindrops brilliantly in electric silver-white!
    baseCol += vec3(0.95, 1.18, 1.55) * u_lightning * 1.15;

    // Local point lights (warm golden Sea board lanterns, cyan Sea Palace pearl orbs & active fire/explosions)
    for (int i = 0; i < 8; ++i) {
        if (i >= u_lightCount) break;
        vec3 lp = u_lightPos[i].xyz;
        float rad = max(u_lightPos[i].w, 1.0);
        vec3 toL = lp - dropPos;
        float d2 = dot(toL, toL);
        if (d2 >= rad * rad) continue;
        float dL = sqrt(d2);
        float att = clamp(1.0 - dL / rad, 0.0, 1.0);
        att = att * att;
        vec3 lCol = u_lightCol[i].rgb * min(u_lightCol[i].a, 2.0);
        baseCol += lCol * att * 0.48;
    }

    // Calm delicate silver-blue rain normally, dramatic bright electric flash during thunder
    float maxLum = 0.62 + 0.88 * u_lightning;
    baseCol = min(baseCol, vec3(maxLum));

    fragUV = vertexTexCoord;
    fragAlpha = u_opacity * edgeFadeXZ * edgeFadeY * floorFade * nearFade * farFade * aaGain * boardVis * mix(1.0, 1.38, headOn);
    fragLight = baseCol;
    fragPhase = phase;
    fragHeadOn = headOn;

    gl_Position = mvp * vec4(worldPos, 1.0);
}
