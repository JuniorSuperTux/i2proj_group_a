"""
Entry point executed inside Blender (via the Blender MCP addon `execute_code`, or
headless: blender -b --python tools/blender/run_step.py -- all).

Set XQ_STEP before exec'ing this file, or pass it after `--` on the command line.
Steps: rig | bodies | anims | weapons | export | all
"""
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(globals().get("__file__", "") or os.path.join(os.environ.get("XQ_TOOLS", ""), "run_step.py")))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

_mods = {}
for _name in ("xq_common", "xq_rig", "xq_body", "xq_motion", "xq_smooth", "xq_anims", "xq_weapons", "xq_props", "xq_export"):
    _mods[_name] = importlib.reload(importlib.import_module(_name)) if _name in sys.modules         else importlib.import_module(_name)
xq_common, xq_rig, xq_body = _mods["xq_common"], _mods["xq_rig"], _mods["xq_body"]
xq_anims, xq_weapons, xq_export = _mods["xq_anims"], _mods["xq_weapons"], _mods["xq_export"]

step = globals().get("XQ_STEP") or (sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "all")
PIECES = list(xq_body.PIECE_MORPHS)

import bpy  # noqa: E402

if bpy.app.background:
    # Headless runs start from the factory file: its default Cube would otherwise be
    # swept into every glTF export.
    for _o in [o for o in bpy.data.objects if o.name in ("Cube", "Camera", "Light")]:
        bpy.data.objects.remove(_o, do_unlink=True)

xq_common.ensure_dirs()
xq_common.pipeline_scene()

if step in ("rig", "bodies", "all"):
    arm = xq_rig.build_armature()
    print("armature bones:", len(arm.data.bones))
if step in ("bodies", "all"):
    import bpy
    arm = bpy.data.objects[xq_rig.ARMATURE_NAME]
    only = globals().get("XQ_PIECES") or PIECES
    for p in only:
        body, armor = xq_body.build_character(p, arm)
        print(p, "body faces:", len(body.data.polygons), "armor faces:", len(armor.data.polygons) if armor else 0)
if step in ("anims", "all"):
    xq_anims.build_all()
if step == "weapons":
    xq_weapons.build_all()   # export_all() rebuilds the weapons itself
if step in ("export", "all"):
    xq_export.export_all()
