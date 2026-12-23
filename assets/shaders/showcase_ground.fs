#version 330
// Transparent Genshin-style character showcase ground:
// Real overhead PCF contact shadow + soft overhead light pool + subtle filigree rune ring,
// smoothly feathered to alpha = 0.0 so the 3D fighter blends seamlessly into the menu backdrop.
in vec3 fragPosition;
in vec2 fragTexCoord;
in vec3 fragNormal;
in vec4 fragPosLightSpace;

out vec4 finalColor;

uniform sampler2D u_shadowMap;
uniform vec3 u_teamColor;
uniform float u_time;
uniform int u_quality;

void main() {
    float r = length(fragPosition.xz);
    float outerFade = 1.0 - smoothstep(1.25, 2.75, r);
    if (outerFade <= 0.001) discard;

    // Quality-scaled cast shadow from overhead spotlight (1-tap LOW, 4-tap MED, 9-tap HIGH/ULTRA)
    vec3 proj = fragPosLightSpace.xyz / max(fragPosLightSpace.w, 1e-5);
    proj = proj * 0.5 + 0.5;
    float shadow = 0.0;
    if (proj.x > 0.01 && proj.x < 0.99 && proj.y > 0.01 && proj.y < 0.99 && proj.z <= 1.0) {
        if (u_quality <= 0) {
            shadow = (proj.z - 0.0018 > texture(u_shadowMap, proj.xy).r) ? 1.0 : 0.0;
        } else {
            vec2 texel = 1.0 / vec2(textureSize(u_shadowMap, 0));
            if (u_quality == 1) {
                shadow += (proj.z - 0.0018 > texture(u_shadowMap, proj.xy + vec2(-0.9, -0.9) * texel).r) ? 1.0 : 0.0;
                shadow += (proj.z - 0.0018 > texture(u_shadowMap, proj.xy + vec2( 0.9, -0.9) * texel).r) ? 1.0 : 0.0;
                shadow += (proj.z - 0.0018 > texture(u_shadowMap, proj.xy + vec2(-0.9,  0.9) * texel).r) ? 1.0 : 0.0;
                shadow += (proj.z - 0.0018 > texture(u_shadowMap, proj.xy + vec2( 0.9,  0.9) * texel).r) ? 1.0 : 0.0;
                shadow *= 0.25;
            } else {
                for (int dx = -1; dx <= 1; dx++) {
                    for (int dy = -1; dy <= 1; dy++) {
                        float d = texture(u_shadowMap, proj.xy + vec2(dx, dy) * texel * 1.8).r;
                        shadow += (proj.z - 0.0018 > d) ? 1.0 : 0.0;
                    }
                }
                shadow /= 9.0;
            }
        }
    }

    // Soft grounding AO directly under feet + real overhead PCF cast shadow
    float contactAO = exp(-r * r * 2.5) * 0.16;
    float shAlpha = clamp((shadow * 0.56 + contactAO) * outerFade, 0.0, 0.72);

    // Overhead warm spotlight pool on the transparent floor (dimmed where shadowed)
    float litMask = 1.0 - shadow * 0.75;
    float pool = exp(-r * r * 0.68) * outerFade * litMask;
    vec3 warmPool = vec3(1.00, 0.91, 0.74) * (pool * 0.16);
    vec3 teamWhisper = u_teamColor * (exp(-r * r * 1.15) * outerFade * litMask * 0.08);

    // Subtle concentric golden filigree rings (fwidth-filtered so grazing angles never alias)
    float dr = max(fwidth(r), 1e-4);
    float ang = atan(fragPosition.z, fragPosition.x);
    float shimmer1 = 0.72 + 0.28 * sin(ang * 4.0 - u_time * 1.1);
    float shimmer2 = 0.60 + 0.40 * sin(ang * 8.0 + u_time * 0.7);
    float wIn = max(0.020, dr * 0.85);
    float wOut = max(0.015, dr * 0.85);
    float ringInner = exp(-pow((r - 1.04) / wIn, 2.0)) * clamp(0.020 / wIn, 0.35, 1.0) * shimmer1 * outerFade;
    float ringOuter = exp(-pow((r - 1.52) / wOut, 2.0)) * clamp(0.015 / wOut, 0.35, 1.0) * shimmer2 * outerFade * 0.40;
    vec3 goldCol = vec3(0.96, 0.80, 0.46);
    vec3 ringCol = mix(goldCol, mix(goldCol, u_teamColor, 0.35), 0.28) * (ringInner * 0.46 + ringOuter * 0.32);

    vec3 glowRGB = warmPool + teamWhisper + ringCol;
    float glowAlpha = clamp(max(max(glowRGB.r, glowRGB.g), glowRGB.b), 0.0, 0.60);

    // Straight-alpha output paired with GL_SRC_ALPHA / GL_ONE_MINUS_SRC_ALPHA + GL_ONE alpha blend:
    // premultiplied result in RT becomes: shadowRGB * shAlpha * (1 - glowAlpha) + glowRGB,
    // and RT alpha becomes: shAlpha + glowAlpha * (1 - shAlpha).
    float outA = clamp(shAlpha + glowAlpha * (1.0 - shAlpha), 0.0, 0.85);
    vec3 shadowRGB = vec3(0.01, 0.014, 0.024);
    vec3 premul = shadowRGB * shAlpha * (1.0 - glowAlpha) + glowRGB;
    vec3 outRGB = (outA > 1e-4) ? (premul / outA) : vec3(0.0);
    finalColor = vec4(outRGB, outA);
}
