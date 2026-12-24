#version 330
// GPU-Driven Multi-Depth 3D Sunlit Mountain Snowfall Vertex Shader.
// Wraps thousands of gently tumbling, wind-drifting snowflakes seamlessly around u_boxCenter
// in a single draw call per depth layer, tracks full 3D camera pitch (including straight up),
// and responds dynamically to Graphics Quality (u_quality), HDR mode, sunlight, and local lights.

in vec3 vertexPosition;   // normalized seed (sx, sy, sz) in [0, 1]^3
in vec3 vertexNormal;     // per-flake attributes: (speedScale, sizeScale, phase01)
in vec2 vertexTexCoord;   // quad corner (u, v) in {0, 1}^2

uniform mat4 mvp;
uniform float u_time;
uniform vec3 u_camPos;
uniform vec2 u_resolution;
uniform float u_tanHalfFov;

uniform vec3 u_boxCenter;
uniform vec3 u_boxSize;
uniform vec3 u_windVel;       // gentle high-altitude fall + breeze velocity (e.g. (1.55, -2.15, 0.72))
uniform float u_flutterAmp;   // bounded organic sinusoidal flutter amplitude in meters
uniform float u_baseSize;     // physical snowflake diameter in meters
uniform float u_opacity;
uniform float u_floorY;       // smooth fade-out below cloud floor / arena surface
uniform vec4 u_boardFade;     // (cx, cz, radius, minOpacityFactor) readability veil over board center
uniform int u_quality;        // 0=LOW, 1=MEDIUM, 2=HIGH, 3=ULTRA

// Scene lighting (sunlight + sky ambient + local lanterns / fire / explosions)
uniform vec3 u_sunDir;
uniform vec3 u_sunColor;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform vec4 u_lightPos[8];
uniform vec4 u_lightCol[8];
uniform int u_lightCount;

out vec2 fragUV;
out float fragAlpha;
out vec3 fragLight;
out float fragPhase;
out float fragDetail;
out float fragSparkle;

void main() {
    float speedScale = max(vertexNormal.x, 0.45);
    float sizeScale = max(vertexNormal.y, 0.45);
    float phase = vertexNormal.z;

    // Gentle per-flake drift velocity (smaller flakes fall slower and drift more with the breeze)
    float breezeMix = 0.78 + 0.44 * phase;
    vec3 driftVel = vec3(
        u_windVel.x * breezeMix,
        u_windVel.y * speedScale,
        u_windVel.z * breezeMix
    );

    // Seamless 3D toroidal wrap of linear drift around u_boxCenter
    vec3 boxMin = u_boxCenter - u_boxSize * 0.5;
    vec3 rawPos = vertexPosition * u_boxSize + driftVel * u_time;
    vec3 flakePos = mod(rawPos - boxMin, u_boxSize) + boxMin;

    // Bounded multi-harmonic flutter applied AFTER wrap -> perpetually smooth organic eddies
    float w1 = 0.85 + 0.65 * speedScale;
    float w2 = 0.72 + 0.55 * sizeScale;
    float p1 = phase * 6.283185 + vertexPosition.y * 9.42;
    float p2 = phase * 4.712389 + vertexPosition.x * 7.85;
    vec3 flutter = vec3(
        sin(u_time * w1 + p1) + 0.35 * sin(u_time * (w1 * 1.9) + p2),
        0.22 * sin(u_time * (w2 * 1.45) + p1 * 1.3),
        cos(u_time * w2 + p2) + 0.35 * cos(u_time * (w2 * 1.7) + p1)
    ) * u_flutterAmp;
    flakePos += flutter;

    // Soft 3D volume boundary fades so snowflakes enter & exit invisibly on all axes
    vec3 relBox = abs(flakePos - u_boxCenter) / max(u_boxSize * 0.5, vec3(0.01));
    float edgeFadeXZ = 1.0 - smoothstep(0.74, 1.0, max(relBox.x, relBox.z));
    float edgeFadeY  = 1.0 - smoothstep(0.78, 1.0, relBox.y);
    float floorFade  = smoothstep(u_floorY - 0.15, u_floorY + 0.55, flakePos.y);

    vec3 toCam = u_camPos - flakePos;
    float dist = length(toCam);
    vec3 viewDir = toCam / max(dist, 1e-4);

    // Smooth near-lens bokeh fade (avoids giant screen-blocking flakes) & far atmospheric fade
    float nearFade = smoothstep(0.85, 2.40, dist);
    float farFade  = 1.0 - smoothstep(24.0, 48.0, dist);

    // Camera-facing square billboard basis (robust even when looking straight up into the sky)
    vec3 refUp = (abs(viewDir.y) > 0.96) ? vec3(0.0, 0.0, 1.0) : vec3(0.0, 1.0, 0.0);
    vec3 rightDir = normalize(cross(refUp, viewDir));
    vec3 upDir = normalize(cross(viewDir, rightDir));

    // Physical flake size with subtle sub-pixel energy-conserving minimum screen diameter
    float trueSize = u_baseSize * sizeScale;
    float pxWorld = (dist * 2.0 * max(u_tanHalfFov, 0.2)) / max(u_resolution.y, 1.0);
    float minSize = pxWorld * 2.15;
    float drawSize = max(trueSize, minSize);
    float aaGain = clamp(trueSize / max(drawSize, 1e-5), 0.36, 1.0);

    // Gentle per-flake tumbling rotation
    float spinDir = (phase > 0.5) ? 1.0 : -1.0;
    float spin = u_time * (0.42 + 0.78 * fract(phase * 3.7)) * spinDir + phase * 6.283185;
    float cs = cos(spin);
    float sn = sin(spin);
    vec2 local = vertexTexCoord - vec2(0.5);
    vec2 rotLocal = vec2(local.x * cs - local.y * sn, local.x * sn + local.y * cs);
    vec3 worldPos = flakePos + (rightDir * rotLocal.x + upDir * rotLocal.y) * drawSize;

    // Gentle readability attenuation over the wooden chess board center
    float boardVis = 1.0;
    if (u_boardFade.z > 0.1) {
        float dBoard = length(flakePos.xz - u_boardFade.xy);
        float centerMask = 1.0 - smoothstep(u_boardFade.z * 0.45, u_boardFade.z * 1.20, dBoard);
        boardVis = mix(1.0, u_boardFade.w, centerMask);
    }

    // Sunlit high-altitude mountain snow illumination:
    // crisp ice-white core, cool alpine sky ambient, warm golden sunlit forward-scatter rim
    vec3 sunD = normalize(u_sunDir);
    float forwardScatter = pow(clamp(dot(-viewDir, sunD) * 0.5 + 0.5, 0.0, 1.0), 2.4);
    float sunRim = pow(clamp(dot(viewDir, -sunD), 0.0, 1.0), 4.0);
    vec3 snowCol = mix(vec3(0.84, 0.90, 0.98), vec3(1.0, 0.98, 0.94), 0.45 + 0.45 * forwardScatter);
    snowCol = snowCol * (0.72 + 0.28 * clamp(u_skyAmbient + vec3(0.42, 0.48, 0.56), vec3(0.0), vec3(1.25)));
    snowCol += u_sunColor * (0.18 * forwardScatter + 0.24 * sunRim);

    // Local point lights (shrine lamps, armillary glow, combat fire/explosions) scaled by quality tier
    int maxLights = (u_quality <= 0) ? 3 : ((u_quality == 1) ? 5 : 8);
    int nLights = min(u_lightCount, maxLights);
    for (int i = 0; i < 8; ++i) {
        if (i >= nLights) break;
        vec3 lp = u_lightPos[i].xyz;
        float rad = max(u_lightPos[i].w, 1.0);
        vec3 toL = lp - flakePos;
        float d2 = dot(toL, toL);
        if (d2 >= rad * rad) continue;
        float dL = sqrt(d2);
        float att = clamp(1.0 - dL / rad, 0.0, 1.0);
        att = att * att;
        vec3 lCol = u_lightCol[i].rgb * min(u_lightCol[i].a, 2.0);
        snowCol += lCol * att * 0.42;
    }

    // Crystalline detail factor: larger/closer flakes show 6-fold snow geometry; distant flakes soften to bokeh
    float screenPx = drawSize / max(pxWorld, 1e-4);
    float detail = smoothstep(3.5, 11.0, screenPx);

    // Subtle periodic sunlight ice-crystal glint as flakes tumble (MEDIUM+)
    float sparkle = 0.0;
    if (u_quality > 0) {
        float glintWave = max(sin(u_time * (2.6 + 1.4 * speedScale) + phase * 41.3), 0.0);
        sparkle = pow(glintWave, 10.0) * (0.45 + 0.55 * forwardScatter);
    }

    fragUV = vertexTexCoord;
    fragAlpha = u_opacity * edgeFadeXZ * edgeFadeY * floorFade * nearFade * farFade * aaGain * boardVis;
    fragLight = snowCol;
    fragPhase = phase;
    fragDetail = detail;
    fragSparkle = sparkle;

    gl_Position = mvp * vec4(worldPos, 1.0);
}
