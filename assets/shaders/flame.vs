#version 330
// Real-time Volumetric 3D Fire Vertex Shader for arena braziers, censers & war-pyres.
// Keeps the base locked inside the coal bed (tip = 0) while upper flame tongues twist,
// billow, and taper organically under multi-frequency turbulent updrafts.
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;

uniform mat4 mvp;
uniform mat4 matModel;
uniform float u_time;

out vec3 fragPosition;
out vec3 fragNormal;
out vec2 fragTexCoord;
out float fragTip;
out float fragSeed;

void main() {
    vec4 world = matModel * vec4(vertexPosition, 1.0);
    // vertexTexCoord.y stores normalized flame height (0 at coal base -> 1 at flame tip)
    float tip = clamp(vertexTexCoord.y, 0.0, 1.0);
    float swayMask = tip * tip;
    // Unique stable seed per brazier / pyre based on horizontal cell
    float seed = floor(world.x * 0.45 + 0.5) * 1.73 + floor(world.z * 0.45 + 0.5) * 2.91;
    float t = u_time;

    // Helical upward-advecting turbulence: lower flames billow, upper tips whip and taper
    float phase1 = t * 5.8 + seed - tip * 4.4;
    float phase2 = t * 10.6 - seed * 1.37 - tip * 7.8;
    float phase3 = t * 15.2 + seed * 2.41 - tip * 11.2;

    float wx = sin(phase1) * 0.10 + sin(phase2) * 0.048 + cos(phase3) * 0.022;
    float wz = cos(phase1 * 0.93 + 0.7) * 0.095 + cos(phase2 * 1.07 - 0.5) * 0.045 + sin(phase3) * 0.020;
    // Buoyant vertical stretch & gust surging
    float wy = (sin(t * 7.4 + seed * 2.1 - tip * 2.4) * 0.14
              + sin(t * 13.8 - seed * 0.8) * 0.055) * tip;

    // Subtle radial breathing/pinching so the fire column pulses like real combustion
    vec3 nrm = normalize(vertexNormal);
    float breath = sin(t * 9.2 + seed * 1.5 - tip * 6.0) * 0.035 * sin(tip * 3.14159);

    vec3 disp = vec3(wx * swayMask, wy, wz * swayMask) + nrm * breath;
    vec3 displacedLocal = vertexPosition + disp;
    vec4 worldDisp = matModel * vec4(displacedLocal, 1.0);

    fragPosition = worldDisp.xyz;
    fragNormal = normalize(mat3(matModel) * vertexNormal);
    fragTexCoord = vertexTexCoord;
    fragTip = tip;
    fragSeed = seed;
    gl_Position = mvp * vec4(displacedLocal, 1.0);
}
