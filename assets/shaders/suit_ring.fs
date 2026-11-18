#version 330
// 3D Suit Collar Ring Shader: borderless single-color spinning piece text around each fighter.
in vec3 fragPosition;
in vec2 fragTexCoord;
in vec3 fragNormal;

out vec4 finalColor;

uniform sampler2D texture0;
uniform float u_time;
uniform float u_scroll;
uniform float u_alpha;
uniform vec3 u_viewPos;
uniform vec3 u_teamColor;

void main() {
    if (u_alpha <= 0.004) discard;

    float v = fragTexCoord.y;
    vec2 uv = vec2(fract(fragTexCoord.x + u_scroll), v);

    float txt = texture(texture0, uv).a;
    float txtGlow = 0.25 * (
        texture(texture0, vec2(fract(uv.x + 0.0025), v)).a
      + texture(texture0, vec2(fract(uv.x - 0.0025), v)).a
      + texture(texture0, vec2(uv.x, clamp(v + 0.022, 0.0, 1.0))).a
      + texture(texture0, vec2(uv.x, clamp(v - 0.022, 0.0, 1.0))).a
    );

    float pulse = 0.92 + 0.08 * sin(u_time * 3.2);
    vec3 col = u_teamColor * (1.30 * txt + 0.55 * txtGlow) * pulse;

    float backScale = gl_FrontFacing ? 1.0 : 0.42;
    float alpha = clamp(txt * 0.96 + txtGlow * 0.35, 0.0, 1.0) * backScale * u_alpha;
    if (alpha < 0.005) discard;
    finalColor = vec4(col, alpha);
}
