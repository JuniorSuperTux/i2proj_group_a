#version 330
// Spotlight shadow-map depth pass for skinned characters (pairs with depth.fs).
in vec3 vertexPosition;
in vec4 vertexBoneIndices;
in vec4 vertexBoneWeights;

#define MAX_BONE_NUM 128
uniform mat4 boneMatrices[MAX_BONE_NUM];
uniform mat4 mvp;

void main() {
    ivec4 id = ivec4(vertexBoneIndices);
    vec4 w = vertexBoneWeights;
    vec4 pos = vec4(vertexPosition, 1.0);
    vec4 sp = pos;
    if (w.x + w.y + w.z + w.w > 0.001) {
        sp = w.x * (boneMatrices[id.x] * pos) + w.y * (boneMatrices[id.y] * pos)
           + w.z * (boneMatrices[id.z] * pos) + w.w * (boneMatrices[id.w] * pos);
    }
    gl_Position = mvp * sp;
}
