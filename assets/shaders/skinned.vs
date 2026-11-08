#version 330 core
// GPU-skinned vertex shader for the shared 54-bone characters.
// raylib 6 uploads `boneMatrices` (model-space skinning matrices) automatically when
// the shader exposes it and the mesh carries bone indices / weights.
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

out vec3 fragPosition;
out vec3 fragLocalPos;     // bind-pose object-space position (stable crack mapping)
out vec2 fragTexCoord;
out vec3 fragNormal;
out vec4 fragColor;

void main() {
    ivec4 id = ivec4(vertexBoneIndices);
    vec4 w = vertexBoneWeights;
    float total = w.x + w.y + w.z + w.w;
    vec4 pos = vec4(vertexPosition, 1.0);
    vec4 nrm = vec4(vertexNormal, 0.0);
    vec4 sp;
    vec4 sn;
    if (total < 0.001) {
        sp = pos;
        sn = nrm;
    } else {
        sp = w.x * (boneMatrices[id.x] * pos) + w.y * (boneMatrices[id.y] * pos)
           + w.z * (boneMatrices[id.z] * pos) + w.w * (boneMatrices[id.w] * pos);
        sn = w.x * (boneMatrices[id.x] * nrm) + w.y * (boneMatrices[id.y] * nrm)
           + w.z * (boneMatrices[id.z] * nrm) + w.w * (boneMatrices[id.w] * nrm);
    }
    fragLocalPos = vertexPosition;
    fragPosition = vec3(matModel * sp);
    fragNormal = normalize(vec3(matNormal * vec4(sn.xyz, 0.0)));
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    gl_Position = mvp * sp;
}
