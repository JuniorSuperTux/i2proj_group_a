#version 330
// Real-Life Surface Rain Impact Micro-Splash Crowns & Low Mist Spray Vertex Shader.
// Each quad is anchored on a real surface point (wood plateau, sea surface, or arena terrain height)
// and cycles smoothly through short 0.14s-0.20s impact crown bursts purely on the GPU.

in vec3 vertexPosition;   // anchor world position (x, y, z) on ground / board / water
in vec3 vertexNormal;     // per-splash attributes: (phase01, cycleRate, sizeScale)
in vec2 vertexTexCoord;   // quad corner (u, v) in {0, 1}^2  (v=0 base at ground, v=1 crown top)

uniform mat4 mvp;
uniform float u_time;
uniform vec3 u_camPos;
uniform float u_baseSize;
uniform float u_opacity;

uniform vec3 u_sunColor;
uniform vec3 u_skyAmbient;
uniform vec3 u_rimColor;
uniform float u_lightning;
uniform vec4 u_lightPos[8];
uniform vec4 u_lightCol[8];
uniform int u_lightCount;

out vec2 fragUV;
out float fragAge;
out float fragAlpha;
out vec3 fragLight;
out float fragSeed;

void main() {
    float phase = vertexNormal.x;
    float rate = max(vertexNormal.y, 0.35);
    float szScale = max(vertexNormal.z, 0.4);

    // Duty cycle: each anchor pops a crisp upward splash burst for ~22% of its cycle
    float cyc = fract(u_time * rate + phase);
    float duty = 0.22;
    float age = cyc / duty;   // 0..1 while active, >1 when sleeping

    if (age >= 1.0) {
        fragUV = vertexTexCoord;
        fragAge = 2.0;
        fragAlpha = 0.0;
        fragLight = vec3(0.0);
        fragSeed = phase;
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        return;
    }

    // Subtle per-cycle jitter so consecutive impacts at the same anchor never repeat identically
    float cycleId = floor(u_time * rate + phase);
    float jx = fract(sin(cycleId * 127.1 + phase * 311.7) * 43758.5453) - 0.5;
    float jz = fract(sin(cycleId * 269.5 + phase * 183.3) * 43758.5453) - 0.5;
    vec3 anchor = vertexPosition + vec3(jx * 0.16, 0.0, jz * 0.16);

    vec3 toCam = u_camPos - anchor;
    float dist = length(toCam);
    float distFade = smoothstep(0.6, 1.9, dist) * (1.0 - smoothstep(19.0, 36.0, dist));

    // Upright cylindrical billboard facing camera horizontally
    vec3 horizCam = vec3(toCam.x, 0.0, toCam.z);
    float hLen = length(horizCam);
    vec3 fwd = (hLen > 1e-4) ? (horizCam / hLen) : vec3(0.0, 0.0, 1.0);
    vec3 right = vec3(fwd.z, 0.0, -fwd.x);

    // Ballistic upward splash envelope: sprays outward and arcs cleanly up off hard stone/wood
    float expandW = (0.48 + 0.92 * sqrt(age)) * u_baseSize * szScale;
    float bounceH = sin(age * 3.14159265) * 0.94 + 0.14 * (1.0 - age);
    float drawH = expandW * 0.96 * bounceH;

    vec3 worldPos = anchor
                  + right * ((vertexTexCoord.x - 0.5) * expandW)
                  + vec3(0.0, vertexTexCoord.y * drawH, 0.0);

    // Crisp specular lighting from twilight sky, moonlight, lightning & local lanterns/pearls
    vec3 col = u_skyAmbient * 2.15 + u_rimColor * 0.52 + u_sunColor * 0.42 + vec3(0.14, 0.22, 0.30);
    col += vec3(0.95, 1.22, 1.65) * u_lightning * 1.10;
    for (int i = 0; i < 8; ++i) {
        if (i >= u_lightCount) break;
        vec3 lp = u_lightPos[i].xyz;
        float rad = max(u_lightPos[i].w, 1.0);
        vec3 toL = lp - anchor;
        float d2 = dot(toL, toL);
        if (d2 >= rad * rad) continue;
        float att = clamp(1.0 - sqrt(d2) / rad, 0.0, 1.0);
        col += u_lightCol[i].rgb * (u_lightCol[i].a * att * att * 0.85);
    }

    float lifeEnv = smoothstep(0.0, 0.10, age) * pow(1.0 - age, 1.15);

    fragUV = vertexTexCoord;
    fragAge = age;
    fragAlpha = u_opacity * lifeEnv * distFade;
    fragLight = col;
    fragSeed = fract(cycleId * 0.371 + phase);

    gl_Position = mvp * vec4(worldPos, 1.0);
}
