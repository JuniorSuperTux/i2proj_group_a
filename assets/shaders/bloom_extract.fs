#version 330
// HDR Bloom Threshold Extraction + Screen-Space Crepuscular Sun Shafts (God Rays).
// Runs at half resolution on the HDR lit scene + depth buffer.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D texture0;        // HDR lit scene texture
uniform sampler2D u_depthTex;      // Hardware 24-bit depth buffer
uniform vec2 u_resolution;         // Full-res size
uniform float u_threshold;         // HDR bloom knee threshold
uniform vec2 u_sunScreenUV;        // Sun position projected into [0,1] screen UV
uniform float u_sunVisible;        // 0..1 visibility when sun is in front of camera
uniform vec3 u_sunColor;
uniform float u_godrayStrength;
uniform int u_hdrMode;
uniform int u_quality;             // 0=LOW (off), 1=MED (6), 2=HIGH (10), 3=ULTRA (18)

float luma(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

vec3 softThreshold(vec3 col, float thr) {
    float br = max(max(col.r, col.g), col.b);
    float knee = thr * 0.45 + 1e-4;
    float soft = clamp(br - thr + knee, 0.0, 2.0 * knee);
    soft = (soft * soft) / (4.0 * knee + 1e-4);
    float contrib = max(soft, br - thr) / max(br, 1e-4);
    return col * clamp(contrib, 0.0, 4.0);
}

void main() {
    vec2 px = 1.0 / max(u_resolution, vec2(1.0));
    // 4-tap Karis-style downsample to suppress firefly shimmering on specular edges
    vec3 c0 = texture(texture0, fragTexCoord + vec2(-0.5, -0.5) * px).rgb;
    vec3 c1 = texture(texture0, fragTexCoord + vec2( 0.5, -0.5) * px).rgb;
    vec3 c2 = texture(texture0, fragTexCoord + vec2(-0.5,  0.5) * px).rgb;
    vec3 c3 = texture(texture0, fragTexCoord + vec2( 0.5,  0.5) * px).rgb;

    float w0 = 1.0 / (1.0 + luma(c0));
    float w1 = 1.0 / (1.0 + luma(c1));
    float w2 = 1.0 / (1.0 + luma(c2));
    float w3 = 1.0 / (1.0 + luma(c3));
    vec3 avg = (c0 * w0 + c1 * w1 + c2 * w2 + c3 * w3) / max(w0 + w1 + w2 + w3, 1e-4);

    float effThr = (u_hdrMode != 0) ? u_threshold : (u_threshold * 0.62);
    vec3 bloom = softThreshold(avg, effThr);

    // Screen-space radial crepuscular sun shafts bleeding past silhouettes
    vec3 shafts = vec3(0.0);
    if (u_quality > 0 && u_sunVisible > 0.01 && u_godrayStrength > 0.005) {
        vec2 delta = (fragTexCoord - u_sunScreenUV);
        float distToSun = length(delta);
        if (distToSun < 1.25) {
            int nSamples = (u_quality >= 3) ? 18 : ((u_quality == 2) ? 10 : 6);
            float decayStep = (u_quality >= 3) ? 0.935 : ((u_quality == 2) ? 0.895 : 0.84);
            float jitter = (u_quality >= 3) ? 0.0 : fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
            vec2 stepUV = delta * (0.82 / float(nSamples));
            vec2 uv = fragTexCoord - stepUV * jitter;
            float decay = 1.0;
            float accum = 0.0;
            for (int i = 0; i < 18; ++i) {
                if (i >= nSamples) break;
                uv -= stepUV;
                if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) break;
                float d = texture(u_depthTex, uv).r;
                // Open sky or far atmospheric backdrop lets sunlight pour through
                float skyOpen = smoothstep(0.9965, 0.9994, d);
                if (skyOpen > 0.01) {
                    vec3 sc = texture(texture0, uv).rgb;
                    float sBr = clamp(luma(sc) * 0.45, 0.0, 2.5);
                    accum += skyOpen * sBr * decay;
                }
                decay *= decayStep;
            }
            float radialFalloff = exp(-distToSun * 1.9);
            shafts = u_sunColor * (accum / float(nSamples)) * radialFalloff * u_godrayStrength * u_sunVisible * 1.65;
        }
    }

    finalColor = vec4(min(bloom + shafts, vec3(8.0)), 1.0);
}
