"""
Runtime character rig (Combat Physics Spec §1–§2).

Loads a piece's skinned glTF, plays the shared animation clips of its weapon
family (crossfaded with UpdateModelAnimationEx), attaches the rigid weapon parts to
their socket bones, and drives the Verlet secondary chains (tassels, capes, sashes…).

Socket math: D_bone = Bind⁻¹ · Pose (model space), so a part authored in the bind
frame is placed with  M_part = R(steps) · T(head + offset) · D_bone · M_world.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field

import pyray as pr
import raylib as rl
from raylib import ffi

from src.combat.mathx import (
    add, compose, invert, mul, rot_axis, rot_y, scale, sub, transform_to_matrix, translate,
    xform_dir, xform_point,
)
from src.combat.obb import OBB
from src.combat.verlet import VerletChain

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETS = os.path.join(_ROOT, "assets")
SHADERS = os.path.join(ASSETS, "shaders")
MANIFEST_PATH = os.path.join(ASSETS, "models", "manifest.json")

CROSSFADE_SEC = 0.12
TEAM_RGB = {"red": (1.0, 0.16, 0.29), "black": (0.0, 0.9, 1.0)}


def _p(path: str) -> bytes:
    return os.path.join(ASSETS, path).encode()


# ── Shaders with cached uniform locations ────────────────────────────────────
class ShaderBox:
    def __init__(self, vs: str, fs: str) -> None:
        self.shader = rl.LoadShader(os.path.join(SHADERS, vs).encode(), os.path.join(SHADERS, fs).encode())
        self._locs: dict[str, int] = {}
        self._f1 = ffi.new("float *")
        self._f3 = ffi.new("float[3]")

    def loc(self, name: str) -> int:
        if name not in self._locs:
            self._locs[name] = rl.GetShaderLocation(self.shader, name.encode())
        return self._locs[name]

    def f(self, name: str, v: float) -> None:
        loc = self.loc(name)
        if loc >= 0:
            self._f1[0] = v
            rl.SetShaderValue(self.shader, loc, self._f1, rl.SHADER_UNIFORM_FLOAT)

    def v3(self, name: str, v) -> None:
        loc = self.loc(name)
        if loc >= 0:
            self._f3[0], self._f3[1], self._f3[2] = v
            rl.SetShaderValue(self.shader, loc, self._f3, rl.SHADER_UNIFORM_VEC3)

    def unload(self) -> None:
        rl.UnloadShader(self.shader)


@dataclass
class SceneLighting:
    """Per-frame globals shared by all character / weapon shaders."""
    view_pos: tuple = (0.0, 3.0, 8.0)
    time: float = 0.0
    point_pos: tuple = (0.0, 0.0, 0.0)
    point_color: tuple = (1.0, 0.6, 0.2)
    point_intensity: float = 0.0


class CharacterAssets:
    """Shared, load-once data: manifest, animation clips, shaders. Create after InitWindow."""

    def __init__(self) -> None:
        with open(MANIFEST_PATH, encoding="utf-8") as f:
            self.manifest = json.load(f)
        self.clips: dict[str, dict[str, object]] = {}
        self._clip_arrays = []
        for family, table in self.manifest["clips"].items():
            self.clips[family] = {}
            for name, meta in table.items():
                cnt = ffi.new("int *")
                arr = rl.LoadModelAnimations(_p(meta["file"]), cnt)
                if cnt[0] > 0:
                    self._clip_arrays.append((arr, cnt[0]))
                    self.clips[family][name] = arr[0]
        self.gel = ShaderBox("skinned.vs", "gel_character.fs")
        self.armor = ShaderBox("skinned.vs", "metal_aniso.fs")
        self.metal = ShaderBox("base.vs", "metal_aniso.fs")
        self._weapon_models: dict[str, object] = {}

    def clip_meta(self, family: str, name: str) -> dict:
        return self.manifest["clips"][family][name]

    def weapon_model(self, file: str):
        if file not in self._weapon_models:
            self._weapon_models[file] = rl.LoadModel(_p(file))
        return self._weapon_models[file]

    def apply_lighting(self, L: SceneLighting) -> None:
        for box in (self.gel, self.armor, self.metal):
            box.v3("u_viewPos", L.view_pos)
            box.f("u_time", L.time)
            box.v3("u_pointPos", L.point_pos)
            box.v3("u_pointColor", L.point_color)
            box.f("u_pointIntensity", L.point_intensity)

    def unload(self) -> None:
        for arr, n in self._clip_arrays:
            rl.UnloadModelAnimations(arr, n)
        for m in self._weapon_models.values():
            rl.UnloadModel(m)
        for box in (self.gel, self.armor, self.metal):
            box.unload()


# ── Weapon parts & chains ───────────────────────────────────────────────────
@dataclass
class WeaponPart:
    key: str
    meta: dict
    model: object
    local: object                 # R(steps) · T(head + offset), bind frame
    bone_index: int
    matrix: object = None
    prev_tip: tuple | None = None
    tip: tuple = (0.0, 0.0, 0.0)
    base: tuple = (0.0, 0.0, 0.0)
    chains: list = field(default_factory=list)   # [(meta, VerletChain)]
    emissive: list = field(default_factory=list)  # per material index
    dropped: list | None = None    # [pos, vel, axis, angle, spin, base_rot] after death


    @property
    def obb_local(self) -> dict:
        return self.meta["obb"]


@dataclass
class BodyChain:
    meta: dict
    bone_index: int
    sim: VerletChain


class CharacterRig:
    def __init__(self, assets: CharacterAssets, piece: str, team: str) -> None:
        self.assets = assets
        self.piece = piece
        self.team = team
        info = assets.manifest["pieces"][piece]
        self.family = info["family"]
        self.scale = float(info["model_scale"])
        self.model = rl.LoadModel(_p(info["model"]))
        sk = self.model.skeleton
        self.bone_names = [ffi.string(sk.bones[i].name).decode() for i in range(sk.boneCount)]
        self.bone_index = {n: i for i, n in enumerate(self.bone_names)}
        self.bind_inv = [invert(transform_to_matrix(sk.bindPose[i])) for i in range(sk.boneCount)]
        self.rest = assets.manifest["bone_rest"]
        self._assign_materials()

        self.position = (0.0, 0.0, 0.0)
        self.yaw = 0.0
        self.world = compose(scale(self.scale), rot_y(0.0), translate(self.position))
        self._deltas: dict[int, object] = {}

        # Animation player state
        self.clip = "Anim_Idle"
        self.clip_time = 0.0
        self.prev_clip: str | None = None
        self.prev_time = 0.0
        self.fade = 1.0
        self.speed = 1.0
        self.frozen = False

        # Render params
        self.hp_ratio = 1.0
        self.hit_flash = 0.0
        self.shatter = 0.0
        self.visible = True

        self.weapons: list[WeaponPart] = []
        for key in info["weapons"]:
            meta = assets.manifest["weapons"][key]
            model = assets.weapon_model(meta["file"])
            head = self.rest[meta["attach_bone"]]["head"]
            steps = [rot_axis(ax, deg) for ax, deg in meta["rot_steps"]]
            local = compose(*(steps or [rl.MatrixIdentity()]), translate(add(tuple(head), tuple(meta["offset"]))))
            part = WeaponPart(key, meta, model, local, self.bone_index[meta["attach_bone"]])
            for i in range(model.materialCount):
                c = model.materials[i].maps[rl.MATERIAL_MAP_ALBEDO].color
                part.emissive.append(c.r > 240 and 60 < c.g < 120 and c.b < 40)
            self.weapons.append(part)
        self.body_chains: list[BodyChain] = []
        self._chains_ready = False
        self.update_pose(0.0)

    # ── Setup ───────────────────────────────────────────────────────────────
    def _assign_materials(self) -> None:
        for i in range(self.model.materialCount):
            mat = self.model.materials[i]
            c = mat.maps[rl.MATERIAL_MAP_ALBEDO].color
            is_gel = c.r > 200 and c.g > 200 and c.b > 200
            mat.shader = self.assets.gel.shader if is_gel else self.assets.armor.shader
        self._mesh_is_gel = []
        for m in range(self.model.meshCount):
            mi = self.model.meshMaterial[m]
            self._mesh_is_gel.append(self.model.materials[mi].shader.id == self.assets.gel.shader.id)

    # ── Animation ───────────────────────────────────────────────────────────
    def play(self, clip: str, restart: bool = True, speed: float = 1.0) -> None:
        if clip == self.clip and not restart:
            return
        self.prev_clip, self.prev_time = self.clip, self.clip_time
        self.clip = clip
        self.clip_time = 0.0
        self.speed = speed
        self.fade = 0.0

    def clip_length(self, clip: str | None = None) -> float:
        meta = self.assets.clip_meta(self.family, clip or self.clip)
        return (meta["frames"] - 1) / meta["fps"]

    def clip_frame(self) -> float:
        return self.clip_time * self.assets.manifest["fps"]

    def clip_done(self) -> bool:
        meta = self.assets.clip_meta(self.family, self.clip)
        return not meta["loop"] and self.clip_time >= self.clip_length()

    def _frame_of(self, clip: str, t: float) -> float:
        meta = self.assets.clip_meta(self.family, clip)
        n = meta["frames"] - 1
        f = t * meta["fps"]
        return (f % n) if meta["loop"] else min(f, float(n))

    def update_pose(self, dt: float) -> None:
        if not self.frozen:
            self.clip_time += dt * self.speed
            if self.prev_clip:
                self.prev_time += dt
            self.fade = min(1.0, self.fade + dt / CROSSFADE_SEC)
        clips = self.assets.clips[self.family]
        cur = clips[self.clip]
        if self.prev_clip and self.fade < 1.0:
            prev = clips[self.prev_clip]
            rl.UpdateModelAnimationEx(self.model, prev, self._frame_of(self.prev_clip, self.prev_time),
                                      cur, self._frame_of(self.clip, self.clip_time), self.fade)
        else:
            rl.UpdateModelAnimation(self.model, cur, self._frame_of(self.clip, self.clip_time))
        self._deltas.clear()

    # ── Transforms ──────────────────────────────────────────────────────────
    def set_transform(self, position, yaw: float) -> None:
        self.position = tuple(position)
        self.yaw = yaw
        self.world = compose(scale(self.scale), rot_y(yaw), translate(self.position))

    def bone_delta(self, idx: int):
        d = self._deltas.get(idx)
        if d is None:
            d = compose(self.bind_inv[idx], transform_to_matrix(self.model.currentPose[idx]))
            self._deltas[idx] = d
        return d

    def bone_world(self, name: str):
        """World position of a bone's head."""
        idx = self.bone_index[name]
        t = self.model.currentPose[idx].translation
        return xform_point(self.world, (t.x, t.y, t.z))

    def forward(self):
        return (math.sin(self.yaw), 0.0, math.cos(self.yaw))

    def drop_weapons(self) -> None:
        """Death: weapons detach and clatter onto the arena floor (rigid tumble)."""
        import random
        from src.combat.mathx import IDENTITY
        for part in self.weapons:
            if part.dropped is not None or part.matrix is None:
                continue
            pos = xform_point(part.matrix, (0.0, 0.0, 0.0))
            rot_only = compose(part.matrix, translate(mul(pos, -1.0)))
            vel = (random.uniform(-1.5, 1.5), random.uniform(1.0, 2.5), random.uniform(-1.5, 1.5))
            axis = (random.uniform(-1, 1), random.uniform(-0.2, 0.2), random.uniform(-1, 1))
            part.dropped = [pos, vel, axis, 0.0, random.uniform(6, 12), rot_only]

    def _update_dropped(self, part: WeaponPart, dt: float) -> None:
        from src.combat.mathx import norm as _norm
        pos, vel, axis, ang, spin, base = part.dropped
        vel = (vel[0] * (1 - dt), vel[1] - 9.81 * dt, vel[2] * (1 - dt))
        pos = add(pos, mul(vel, dt))
        if pos[1] < 0.05:
            pos = (pos[0], 0.05, pos[2])
            vel = (vel[0] * 0.4, abs(vel[1]) * 0.25 if abs(vel[1]) > 0.8 else 0.0, vel[2] * 0.4)
            spin *= 0.5
        ang += spin * dt
        a = _norm(axis)
        part.dropped = [pos, vel, axis, ang, spin, base]
        part.matrix = compose(base, rl.MatrixRotate(a, ang), translate(pos))

    def update_attachments(self, dt: float) -> None:
        for part in self.weapons:
            if part.dropped is not None:
                self._update_dropped(part, dt)
                continue
            part.matrix = compose(part.local, self.bone_delta(part.bone_index), self.world)
            part.prev_tip = part.tip
            part.tip = xform_point(part.matrix, part.meta["blade_tip"])
            part.base = xform_point(part.matrix, part.meta["blade_base"])
        if not self._chains_ready:
            self._init_chains()
        for part in self.weapons:
            for meta, sim in part.chains:
                rest = [xform_point(part.matrix, n) for n in meta["nodes"]]
                vel = sub(rest[0], sim.pos[0]) if dt > 0 else (0, 0, 0)
                sim.step(dt, rest, mul(vel, 1.0 / max(dt, 1e-4)))
        for ch in self.body_chains:
            m = compose(self.bone_delta(ch.bone_index), self.world)
            rest = [xform_point(m, n) for n in ch.meta["nodes"]]
            vel = sub(rest[0], ch.sim.pos[0])
            ch.sim.step(dt, rest, mul(vel, 1.0 / max(dt, 1e-4)))

    def _init_chains(self) -> None:
        for part in self.weapons:
            for meta in part.meta["chains"]:
                rest = [xform_point(part.matrix, n) for n in meta["nodes"]]
                part.chains.append((meta, VerletChain(rest, meta["behavior"])))
        info = self.assets.manifest["pieces"][self.piece]
        for meta in info["chains"]:
            idx = self.bone_index[meta["parent_bone"]]
            m = compose(self.bone_delta(idx), self.world)
            rest = [xform_point(m, n) for n in meta["nodes"]]
            self.body_chains.append(BodyChain(meta, idx, VerletChain(rest, meta["behavior"])))
        self._chains_ready = True

    def weapon_obbs(self) -> list[tuple[WeaponPart, OBB]]:
        out = []
        for part in self.weapons:
            if part.meta["attach_bone"].startswith("WeaponSocket"):
                o = part.obb_local
                out.append((part, OBB.from_local(part.matrix, o["center"], o["axis"], o["half_extents"], self.scale)))
        return out

    def hurt_spheres(self):
        """Body hurt volume: spheres along hips → chest → head."""
        r = 0.24 * self.scale
        hips, chest, head = self.bone_world("Hips"), self.bone_world("Chest"), self.bone_world("Head")
        mid = lambda a, b: mul(add(a, b), 0.5)
        return [(hips, r * 1.1), (mid(hips, chest), r * 1.1), (chest, r * 1.15), (add(head, (0, 0.08 * self.scale, 0)), r * 0.7)]

    # ── Drawing ─────────────────────────────────────────────────────────────
    def draw(self, light: SceneLighting, alpha_ghost: float = 0.0) -> None:
        if not self.visible:
            return
        a = self.assets
        team = TEAM_RGB[self.team]
        for box in (a.gel, a.armor):
            box.v3("u_teamColor", team)
            box.f("u_hpRatio", self.hp_ratio)
            box.f("u_hitFlash", self.hit_flash)
            box.f("u_shatter", self.shatter)
            box.f("u_metallic", 0.9)
            box.f("u_emissive", 0.0)
        self.model.transform = self.world
        rl.DrawModel(self.model, (0.0, 0.0, 0.0), 1.0, (255, 255, 255, 255))
        self.model.transform = rl.MatrixIdentity()
        self.draw_weapons()
        self.draw_chains()

    def draw_weapons(self) -> None:
        box = self.assets.metal
        box.f("u_hitFlash", self.hit_flash)
        for part in self.weapons:
            m = part.model
            for i in range(m.meshCount):
                mi = m.meshMaterial[i]
                mat = m.materials[mi]
                mat.shader = box.shader
                metal = mat.maps[rl.MATERIAL_MAP_METALNESS].value
                box.f("u_metallic", float(metal))
                emissive = mi < len(part.emissive) and part.emissive[mi]
                box.f("u_emissive", 2.5 if emissive else 0.0)
                box.v3("u_emissiveColor", (1.0, 0.45, 0.08))
                rl.DrawMesh(m.meshes[i], mat, part.matrix)

    def draw_chains(self) -> None:
        mats = self.assets.manifest["materials"]

        def col(name, a=255):
            c = mats.get(name, {"color": [0.8, 0.1, 0.1]})["color"]
            return (int(c[0] * 255), int(c[1] * 255), int(c[2] * 255), a)

        for part in self.weapons:
            for meta, sim in part.chains:
                _draw_chain(sim, meta, col(meta["color"]), part)
        for ch in self.body_chains:
            _draw_ribbon(ch.sim.pos, ch.meta["width"] * self.scale, col(ch.meta["color"]), self.forward())

    def unload(self) -> None:
        rl.UnloadModel(self.model)


# ── Chain rendering ──────────────────────────────────────────────────────────
def _draw_ribbon(nodes, width: float, color, facing) -> None:
    """Two-sided ribbon strip (capes, sashes, banners, sleeves)."""
    side = (facing[2], 0.0, -facing[0])
    half = mul(side, width * 0.5)
    rl.rlDisableBackfaceCulling()
    for i in range(len(nodes) - 1):
        a, b = nodes[i], nodes[i + 1]
        taper0 = 1.0 - 0.15 * i
        taper1 = 1.0 - 0.15 * (i + 1)
        a0, a1 = sub(a, mul(half, taper0)), add(a, mul(half, taper0))
        b0, b1 = sub(b, mul(half, taper1)), add(b, mul(half, taper1))
        rl.DrawTriangle3D(a0, b0, b1, color)
        rl.DrawTriangle3D(a0, b1, a1, color)
    rl.rlEnableBackfaceCulling()


def _draw_chain(sim: VerletChain, meta: dict, color, part: WeaponPart) -> None:
    b = meta["behavior"]
    pts = sim.pos
    if b in ("cloth_trail", "wind_sway"):
        fwd = xform_dir(part.matrix, (0.0, 0.0, 1.0))
        _draw_ribbon(pts, 0.07 if b == "cloth_trail" else 0.16, color, fwd)
        return
    if b == "flame":
        t = sim.time
        rl.BeginBlendMode(rl.BLEND_ADDITIVE)
        for i, p in enumerate(pts[1:], start=1):
            flick = 0.6 + 0.4 * math.sin(t * 23.0 + i * 1.7)
            rl.DrawSphere(p, 0.045 * flick, (255, 120, 20, 140))
            rl.DrawSphere(add(p, (0, 0.04, 0)), 0.028 * flick, (255, 220, 120, 160))
        rl.EndBlendMode()
        return
    for i in range(len(pts) - 1):
        if b == "ring_clatter":
            rl.DrawCircle3D(pts[i + 1], 0.028, (0.0, 1.0, 0.0), 90.0, color)
            rl.DrawSphere(pts[i + 1], 0.012, color)
        elif b == "hinge_chain":
            rl.DrawSphere(pts[i + 1], 0.012, color)
            rl.DrawLine3D(pts[i], pts[i + 1], color)
        else:
            rl.DrawCylinderEx(pts[i], pts[i + 1], 0.010, 0.008, 6, color)
    tip = pts[-1]
    if b == "spring_damper":
        rl.DrawSphere(tip, 0.035, color)                      # silk tassel tuft
    elif b == "pendulum":
        rl.DrawSphere(tip, 0.028, color)
    elif b == "fuse_wiggle":
        rl.BeginBlendMode(rl.BLEND_ADDITIVE)
        flick = 0.5 + 0.5 * math.sin(sim.time * 40.0)
        rl.DrawSphere(tip, 0.02 + 0.015 * flick, (255, 200, 80, 255))
        rl.DrawSphere(tip, 0.05, (255, 120, 20, 60))
        rl.EndBlendMode()
