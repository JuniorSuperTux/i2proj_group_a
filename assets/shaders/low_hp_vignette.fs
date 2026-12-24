#version 330
// Dynamic Low-HP Screen Post-Process (CLAUDE.md 13.2): below 30% HP the screen
// corners darken into an organic "dark stain" (tunnel vision), a red heartbeat
// pulses at the edges, and blood splatters with running drips bleed onto the
// lens from the borders - more and wetter as HP falls.
// Drawn as a full-screen alpha-blended quad over the finished 3D frame.
// u_intensity (19.9): ramps smoothly from 0 at full HP to 1 at death - no threshold.
// The blood is a thin translucent film (lens-like, refractive tint) that stays at
// the very edges, so it never sticks out into the view.
in vec2 fragTexCoord;
out vec4 finalColor;

uniform float u_time;
uniform vec2 u_resolution;
uniform float u_intensity;
uniform int u_quality;

float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
               mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    int oct = (u_quality > 0) ? 3 : 2;
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 3; ++i) {
        if (i >= oct) break;
        v += a * noise(p);
        p *= 2.03;
        a *= 0.5;
    }
    return v;
}

float fbm2(vec2 p) {
    return 0.5 * noise(p) + 0.25 * noise(p * 2.03);
}

// One blood splatter: a noisy blob, satellite droplets and a drip running down.
// Returns coverage 0..1; `wet` receives a highlight term for the glossy rim.
float splatter(vec2 p, vec2 centre, float radius, float seed, float grow, out float wet) {
    vec2 q = p - centre;
    float ang = atan(q.y, q.x);
    float edge = radius * grow * (0.75 + 0.45 * fbm2(vec2(ang * 1.7 + seed * 13.0, seed * 7.0)));
    float r = length(q);
    float blob = 1.0 - smoothstep(edge * 0.85, edge, r);
    // satellite droplets flung outward (quality-scaled)
    float drops = 0.0;
    int maxDrops = (u_quality >= 2) ? 5 : ((u_quality == 1) ? 3 : 2);
    for (int i = 0; i < 5; ++i) {
        if (i >= maxDrops) break;
        float a = seed * 31.0 + float(i) * 2.39;
        float dist = radius * grow * (1.25 + 0.9 * hash(vec2(seed, float(i))));
        vec2 dp = centre + vec2(cos(a), sin(a)) * dist;
        float dr = radius * 0.16 * (0.4 + hash(vec2(float(i), seed)));
        drops = max(drops, 1.0 - smoothstep(dr * 0.7, dr, length(p - dp)));
    }
    // a drip running down from the blob (screen y grows upward in gl_FragCoord)
    float runLen = radius * (1.2 + 2.2 * hash(vec2(seed, 3.1))) * grow;
    float dx = abs(q.x - radius * 0.25 * (hash(vec2(seed, 9.7)) - 0.5));
    float below = -q.y;
    float w = radius * 0.09 * (1.0 - clamp(below / max(runLen, 1e-4), 0.0, 1.0)) + radius * 0.02;
    float drip = (1.0 - smoothstep(w * 0.7, w, dx)) * step(0.0, below) * (1.0 - smoothstep(runLen * 0.9, runLen, below));
    float bead = 1.0 - smoothstep(radius * 0.07, radius * 0.1, length(vec2(dx, below - runLen)));
    float cov = max(max(blob, drops * grow), max(drip, bead * step(0.2, grow)));
    wet = (1.0 - smoothstep(0.0, edge * 0.35, abs(r - edge * 0.72))) * blob;
    return cov;
}

void main() {
    if (u_intensity <= 0.001) discard;

    vec2 uv = gl_FragCoord.xy / u_resolution.xy;
    // Elliptical distance: 0 at centre, ~0.71 at edge midpoints, 1.0 at corners.
    vec2 c = uv - 0.5;
    float d = length(c) * 1.41421;
    float reach = mix(1.15, 0.74, u_intensity);
    if (d < min(reach - 0.46, 0.45)) discard;

    float aspect = u_resolution.x / u_resolution.y;
    vec2 nc = c * vec2(aspect, 1.0);

    // Dark corner vision: organic stain edge creeping inward as HP drops.
    float dark = 0.0;
    if (d >= reach - 0.46) {
        float stain = fbm(nc * 3.5 + vec2(u_time * 0.05, -u_time * 0.03));
        dark = smoothstep(reach - 0.30, reach + 0.18, d + (stain - 0.5) * 0.30);
    }

    // Heartbeat pulse: faster and stronger near death.
    float rate = mix(3.0, 7.5, u_intensity);
    float beat = pow(0.5 + 0.5 * sin(u_time * rate), 3.0);
    float redBand = smoothstep(reach - 0.38, reach + 0.05, d) * (0.35 + 0.65 * beat);

    // Blood splatters around the borders: each appears at its own HP threshold,
    // grows in over ~0.3 intensity and never covers the centre of the view.
    float blood = 0.0;
    float gloss = 0.0;
    if (d > 0.45 && u_intensity > 0.10) {
        int maxSplatters = (u_quality >= 2) ? 8 : ((u_quality == 1) ? 5 : 3);
        for (int i = 0; i < 8; ++i) {
            if (i >= maxSplatters) break;
            float fi = float(i);
            float side = mod(fi, 4.0);
            float t = 0.15 + 0.85 * hash(vec2(fi, 4.2));
            vec2 centre;
            if (side < 1.0)      centre = vec2(-0.5 * aspect - 0.02, -0.45 + 0.9 * t);   // just past the left edge
            else if (side < 2.0) centre = vec2( 0.5 * aspect + 0.02, -0.45 + 0.9 * t);   // right edge
            else if (side < 3.0) centre = vec2((-0.45 + 0.9 * t) * aspect, 0.52);        // top edge
            else                 centre = vec2((-0.45 + 0.9 * t) * aspect, -0.52);       // bottom edge
            float threshold = 0.10 + 0.10 * fi;                 // splatters build up gradually as HP drains
            float grow = clamp((u_intensity - threshold) / 0.35, 0.0, 1.0);
            if (grow <= 0.0) continue;
            float radius = 0.05 + 0.05 * hash(vec2(fi, 1.3));
            vec2 q = nc - centre;
            float rg = radius * grow;
            float maxX = rg * 2.20 + radius * 0.25;
            float maxUp = rg * 2.20 + radius * 0.25;
            float maxDown = rg * 3.45 + radius * 0.12;
            if (abs(q.x) > maxX || q.y > maxUp || -q.y > maxDown) continue;
            float wet;
            float cov = splatter(nc, centre, radius, fi + 1.0, grow, wet);
            blood = max(blood, cov * (0.55 + 0.45 * grow));
            gloss = max(gloss, wet * grow);
        }
        blood *= smoothstep(0.45, 0.75, d);                 // stays at the borders, centre stays clear
    }

    vec3 stainColor = vec3(0.02, 0.0, 0.005);
    vec3 pulseColor = vec3(0.85, 0.03, 0.08);
    vec3 bloodColor = mix(vec3(0.22, 0.0, 0.01), vec3(0.45, 0.01, 0.03), 0.5 + 0.5 * beat);

    float darkA = dark * 0.80 * u_intensity * u_intensity;  // eases in: barely there when lightly hurt
    float redA = redBand * 0.45 * u_intensity * u_intensity;
    float alpha = clamp(darkA + redA * (1.0 - darkA * 0.6), 0.0, 0.95);
    vec3 color = mix(stainColor, pulseColor, clamp(redA / (darkA + redA + 1e-4), 0.0, 1.0));

    // Thin film: translucent dark red with a glossy rim and a little density noise.
    float film = (blood > 0.001) ? (0.55 + 0.45 * fbm2(nc * 22.0)) : 0.55;
    float bloodA = clamp(blood * 0.42 * film, 0.0, 0.42);
    color = mix(color, bloodColor + vec3(0.30, 0.10, 0.10) * gloss, bloodA / max(alpha + bloodA, 1e-4));
    alpha = clamp(alpha + bloodA * (1.0 - alpha) + gloss * 0.12, 0.0, 0.9);

    finalColor = vec4(color, alpha);
}
