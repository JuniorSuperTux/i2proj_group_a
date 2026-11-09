"""
Mocap retarget data (CLAUDE.md 22): sample a clip from Quaternius' Universal
Animation Library (CC0) into a small JSON file our pipeline can drive the rig with.

The UAL rig matches ours closely (T-pose, Z up, character faces -Y, similar
proportions), so we transfer:
    * the pelvis offset from rest,
    * per-bone rotation deltas for the spine chain (relative to the parent, in
      armature axes), and the hands / feet (absolute, in armature axes),
    * joint positions for IK: ankles, knees, wrists, elbows.

Run once inside Blender (headless is fine):
    blender -b --python tools/blender/xq_mocap.py -- <UAL1_Standard.glb> <Action> <out.json>
The JSON is committed (tools/blender/mocap/); the source zip is not needed to bake.
"""

from __future__ import annotations

import json
import sys

import bpy

CHAIN = [("pelvis", "Hips"), ("spine_01", "Spine_01"), ("spine_02", "Spine_02"), ("spine_03", "Chest"),
         ("neck_01", "Neck"), ("Head", "Head")]
JOINTS = {"ankle_L": ("foot_l", "head"), "ankle_R": ("foot_r", "head"),
          "knee_L": ("calf_l", "head"), "knee_R": ("calf_r", "head"),
          "wrist_L": ("hand_l", "head"), "wrist_R": ("hand_r", "head"),
          "elbow_L": ("lowerarm_l", "head"), "elbow_R": ("lowerarm_r", "head"),
          "shoulder_L": ("upperarm_l", "head"), "shoulder_R": ("upperarm_r", "head")}
ENDS = {"hand_L": "hand_l", "hand_R": "hand_r", "foot_L": "foot_l", "foot_R": "foot_r"}


def extract(glb: str, action: str, out: str, fps_src: float = 30.0, fps_out: float = 60.0) -> None:
    scn = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    act = bpy.data.actions[action]
    arm.animation_data_create()
    arm.animation_data.action = act
    if getattr(act, "slots", None) and hasattr(arm.animation_data, "action_slot"):
        arm.animation_data.action_slot = act.slots[0]
    f0, f1 = act.frame_range
    n_src = f1 - f0
    n_out = max(2, round(n_src / fps_src * fps_out))
    mw = arm.matrix_world
    rest = {b.name: (mw @ b.matrix_local) for b in arm.data.bones}
    frames = []
    for i in range(n_out):
        t = f0 + n_src * i / n_out
        scn.frame_set(int(t), subframe=t - int(t))
        pose = {pb.name: mw @ pb.matrix for pb in arm.pose.bones}
        rec = {}
        prev = None
        for src, dst in CHAIN:
            d = pose[src].to_quaternion() @ rest[src].to_quaternion().inverted()
            rel = d if prev is None else prev.inverted() @ d
            prev = d
            rec[dst] = [rel.w, rel.x, rel.y, rel.z]
        rec["pelvis_off"] = list(pose["pelvis"].translation - rest["pelvis"].translation)
        for key, (bone, end) in JOINTS.items():
            rec[key] = list(pose[bone].translation)
        for key, bone in ENDS.items():
            d = pose[bone].to_quaternion() @ rest[bone].to_quaternion().inverted()
            rec["rot_" + key] = [d.w, d.x, d.y, d.z]
        frames.append(rec)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"source": f"Quaternius Universal Animation Library (CC0) / {action}",
                   "fps": fps_out, "frames": frames}, fh, indent=0)
    print("MOCAP", action, "samples", len(frames), "->", out)


if __name__ == "__main__" and "--" in sys.argv:
    a = sys.argv[sys.argv.index("--") + 1:]
    extract(a[0], a[1], a[2])
