#version 330
// GPU-skinned variant of lit.vs for the 54-bone combat personifications
// (CLAUDE.md 14.2). raylib 6 uploads `boneMatrices` automatically.
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexBoneIndices;
in vec4 vertexBoneWeights;

#define MAX_BONE_NUM 128
uniform mat4 boneMatrices[MAX_BONE_NUM];
uniform mat4 mvp;
uniform mat4 matModel;
uniform mat4 matNormal;
uniform mat4 u_lightVP;

out vec3 fragPosition;
out vec2 fragTexCoord;
out vec3 fragNormal;
out vec4 fragColor;
out vec4 fragPosLightSpace;
out vec3 fragLocalPos;     // bind-pose model space: cracks and emblem stay glued to the body

void main() {
    ivec4 id = ivec4(vertexBoneIndices);
    vec4 w = vertexBoneWeights;
    vec4 pos = vec4(vertexPosition, 1.0);
    vec4 nrm = vec4(vertexNormal, 0.0);
    vec4 sp = pos;
    vec4 sn = nrm;
    if (w.x + w.y + w.z + w.w > 0.001) {
        sp = w.x * (boneMatrices[id.x] * pos) + w.y * (boneMatrices[id.y] * pos)
           + w.z * (boneMatrices[id.z] * pos) + w.w * (boneMatrices[id.w] * pos);
        sn = w.x * (boneMatrices[id.x] * nrm) + w.y * (boneMatrices[id.y] * nrm)
           + w.z * (boneMatrices[id.z] * nrm) + w.w * (boneMatrices[id.w] * nrm);
    }
    vec4 world = matModel * sp;
    fragPosition = world.xyz;
    fragLocalPos = vertexPosition;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = normalize(vec3(matNormal * vec4(sn.xyz, 0.0)));
    fragPosLightSpace = u_lightVP * world;
    gl_Position = mvp * sp;
}
