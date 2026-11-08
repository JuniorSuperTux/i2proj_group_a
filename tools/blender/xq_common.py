"""
Shared helpers for the XIANQI: CHAOS Blender pipeline (Combat Physics Spec §1).

Coordinate convention (Blender side): Z up, characters face -Y, character LEFT = +X.
The glTF exporter converts to +Y up; the character then faces +Z in raylib.
"""

from __future__ import annotations

import math
import os

import bpy
from mathutils import Matrix, Quaternion, Vector

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSETS = os.path.join(REPO_ROOT, "assets")
CHAR_DIR = os.path.join(ASSETS, "models", "characters")
WEAPON_DIR = os.path.join(ASSETS, "models", "weapons")
ANIM_DIR = os.path.join(ASSETS, "anims")
BLEND_DIR = os.path.join(ASSETS, "blender")

SCENE_NAME = "XQ_Pipeline"
FPS = 60


def ensure_dirs() -> None:
    for d in (CHAR_DIR, WEAPON_DIR, ANIM_DIR, BLEND_DIR):
        os.makedirs(d, exist_ok=True)


def pipeline_scene() -> bpy.types.Scene:
    """Work in a dedicated scene so the user's own scene is never touched."""
    scn = bpy.data.scenes.get(SCENE_NAME) or bpy.data.scenes.new(SCENE_NAME)
    scn.render.fps = FPS
    scn.render.fps_base = 1.0
    win = bpy.context.window
    if win is not None and win.scene != scn:
        win.scene = scn
    return scn


def collection(name: str, clear: bool = False) -> bpy.types.Collection:
    scn = pipeline_scene()
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if col.name not in scn.collection.children:
        scn.collection.children.link(col)
    if clear:
        for obj in list(col.all_objects):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and getattr(data, "users", 1) == 0:
                if isinstance(data, bpy.types.Mesh):
                    bpy.data.meshes.remove(data)
                elif isinstance(data, bpy.types.Armature):
                    bpy.data.armatures.remove(data)
    return col


def link(obj: bpy.types.Object, col: bpy.types.Collection) -> bpy.types.Object:
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)
    return obj


def material(name: str, color, metallic: float = 0.0, roughness: float = 0.5,
             emission=None, emission_strength: float = 0.0) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*color[:3], 1.0)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission is not None:
            bsdf.inputs["Emission Color"].default_value = (*emission[:3], 1.0)
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    mat.diffuse_color = (*color[:3], 1.0)
    return mat


def b2r(v) -> list[float]:
    """Blender (x, y, z) Z-up → raylib/glTF (x, z, -y) Y-up."""
    return [round(v[0], 5), round(v[2], 5), round(-v[1], 5)]


def deselect_all() -> None:
    bpy.context.view_layer.update()
    for o in bpy.context.scene.objects:
        if o is not None:
            o.select_set(False)


def quat_from_axes(steps) -> Quaternion:
    """Compose [(axis, degrees), ...] rotations in ARMATURE axes, applied in order."""
    q = Quaternion()
    for axis, deg in steps:
        ax = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis]
        q = Quaternion(ax, math.radians(deg)) @ q
    return q
