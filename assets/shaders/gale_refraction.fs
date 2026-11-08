#version 330 core
// Gale Wind Refraction Distortion Shader (Combat Physics Spec §6.3).
// Drawn as screen-space quads along the Horse's scimitar trajectory; fragTexCoord is
// the quad's own UV, u_screenUV* maps it onto the scene render texture.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform sampler2D u_screenBuffer;  // scene render texture
uniform sampler2D u_normalDistort; // flow normal map
uniform float u_time;
uniform float u_distortionStrength; // e.g. 0.035
uniform vec2 u_resolution;
uniform float u_fade;

void main() {
    vec2 screenUV = gl_FragCoord.xy / u_resolution;
    vec2 scrollUV = fragTexCoord + vec2(u_time * 1.5, u_time * 0.8);
    vec3 normal = texture(u_normalDistort, scrollUV).rgb * 2.0 - 1.0;

    // Soft circular mask so ripples blend into the scene.
    float mask = smoothstep(0.5, 0.15, length(fragTexCoord - 0.5)) * u_fade;
    vec2 distortedScreenUV = screenUV + normal.xy * u_distortionStrength * mask;
    vec4 sceneColor = texture(u_screenBuffer, distortedScreenUV);

    // Subtle silver/white wind shimmer at edges
    float edgeShimmer = pow(length(normal.xy), 2.0);
    vec3 shimmerColor = vec3(0.8, 0.95, 1.0) * edgeShimmer * 0.5 * mask;

    finalColor = vec4(sceneColor.rgb + shimmerColor, mask);
}
