"""Real-time 3D skill showcase lanes for the Rules & Tutorial scene.

Each piece showcase page splits vertically into 3 side-by-side panels (x | y | z):
  - Panel 1 (x): Normal Attack [LMB]
  - Panel 2 (y): Special Skill [E]
  - Panel 3 (z): Ultimate Skill [Q]

Each panel runs an independent 3D combat simulation (`Fighter`, `CombatEngine`,
`SkillRenderer`, `VFXSystem`) on a small flat bevelled wooden slab against an
immortal enemy dummy that takes real damage, knockback, stun, and burn, waits a
few seconds after each attacking round, and then resets and repeats.
"""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl

from .. import config
from ..battle import data
from ..battle.state import BattleState
from ..battle.terrain import Terrain
from ..combat.engine import CameraShake, CombatEngine
from ..combat.fighter import Fighter, Intent, State
from ..combat.mathx import norm, sub
from ..game.pieces import Kind, Side
from ..render import layout
from ..render.assets import INLAY_GOLD, SHADOW_SLOT, _blend_separate, build_box
from ..render.characters import TEAM_RGB, CharacterRig, CombatAssets, FlashLight
from ..render.combat_vfx import VFXSystem
from ..render.gl import MeshData, ShaderProgram, render_to_texture
from ..render.skill_fx import SkillRenderer
from ..render.world import draw_void, shadow_pass

SLAB_HX = 6.8
SLAB_HZ = 4.0
SLAB_THICK = 0.55
SLAB_PPU = 48.0
WAIT_AFTER_ROUND = 2.2
READY_PAUSE = 0.40


# -----------------------------------------------------------------------------
# Concise Per-Piece Skill Metadata & Showcase Configuration
# -----------------------------------------------------------------------------

SHOWCASE_META: dict[Kind, dict] = {
    Kind.GENERAL: {
        "spawn_x": {"basic": 1.35, "special": 1.65, "ult": 2.20},
        "act_dur": {"basic": 2.40, "special": 1.80, "ult": 3.20},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Dragon Spear Combo",
                "metrics": "20 / 23 / 4x10 DMG  |  3.5m FLURRY",
                "desc": "Two wide polearm sweeps into a 4-stab Dragon Flurry; only direct stabs hit.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "200-Deg Flaming Sweep",
                "metrics": "80 DMG + BURN  |  7.0m ARC  |  6s CD",
                "desc": "Massive 200-deg fiery arc that knocks foes back and burns for 8 DPS (3s).",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Warlord Meteor Rain",
                "metrics": "12 DMG/METEOR  |  5.0s BUFF  |  100 PTS",
                "desc": "Calls down aimed fiery meteors every 0.22s that scorch the ground.",
            },
        ],
    },
    Kind.ADVISOR: {
        "spawn_x": {"basic": 1.05, "special": 1.15, "ult": 2.50},
        "act_dur": {"basic": 2.00, "special": 1.80, "ult": 2.80},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Swift Razor Combo",
                "metrics": "18 / 21 / 36 DMG  |  0.24s CD  |  1.2x SPEED",
                "desc": "High-speed 3-step jian slash chain with cyan razor arcs.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Triple Spiral Slash",
                "metrics": "3x 27 DMG  |  2.5m ARC  |  6s CD",
                "desc": "Three rapid 160-deg spiral cuts that knock the enemy back on the finisher.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Six Phantom Blades",
                "metrics": "6x 34 DMG  |  24 m/s BLADES  |  100 PTS",
                "desc": "Six blades float in front; each LMB flicks one, trailing team smoke.",
            },
        ],
    },
    Kind.ELEPHANT: {
        "spawn_x": {"basic": 2.40, "special": 1.35, "ult": 2.30},
        "act_dur": {"basic": 2.25, "special": 2.60, "ult": 3.20},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Triple Volley Bow",
                "metrics": "12 / 14 / 3x11 DMG  |  HOLD: 48 DMG",
                "desc": "Click LMB for a 3-shot combo ending in a 3-arrow triangle volley, or hold LMB to aim and charge.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Snare Net",
                "metrics": "1.5s HOLD + 1.5s SLOW  |  1.4m NET  |  6s CD",
                "desc": "Throws a weighted net; whoever it catches is held still, then slowed.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Hunter's Focus",
                "metrics": "2x DMG  |  0.3s FULL DRAW  |  6.0s",
                "desc": "Near-instant full draws; double-damage arrows with team-coloured trails.",
            },
        ],
    },
    Kind.HORSE: {
        "spawn_x": {"basic": 1.35, "special": 2.20, "ult": 2.40},
        "act_dur": {"basic": 2.30, "special": 1.80, "ult": 3.00},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Gale Spear Combo",
                "metrics": "18 / 21 / 4x9 DMG  |  3.5m FLURRY",
                "desc": "Two agile spear sweeps into a 4-stab flurry; only direct stabs hit.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Riptide Corkscrew",
                "metrics": "32 DMG + LAUNCH  |  24 m/s  |  6s CD",
                "desc": "Drills forward in a spinning vortex; crashes to a stop against walls.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Phantom Stride",
                "metrics": "DASH CD x0.25 + 35% SPD  |  7.5s",
                "desc": "Vanishes into smoke on every dash and slashes everything along the dash path.",
            },
        ],
    },
    Kind.CHARIOT: {
        "spawn_x": {"basic": 1.40, "special": 2.30, "ult": 2.50},
        "act_dur": {"basic": 2.40, "special": 1.90, "ult": 2.80},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Dragon Guan Dao",
                "metrics": "22 / 25 / 4x11 DMG  |  3.5m FLURRY",
                "desc": "Heavy guan dao cleaves into a 4-stab flurry; only direct stabs hit.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Phantom War Chariot",
                "metrics": "55 DMG + LAUNCH  |  QUICK CHARGE  |  6s CD",
                "desc": "Mist gathers briefly, then a war chariot charges at the crosshair; it shatters on walls.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Siege Missile",
                "metrics": "75 DMG + BURN  |  4.5m BLAST  |  ANY KEY AFTER 2s",
                "desc": "Turns into a steerable rocket in team smoke; explodes on impact, on any key, or at the end.",
            },
        ],
    },
    Kind.CANNON: {
        "spawn_x": {"basic": 2.50, "special": 2.50, "ult": 2.50},
        "act_dur": {"basic": 2.40, "special": 1.90, "ult": 3.10},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Siege Mortar Shell",
                "metrics": "50 INNER / 25 OUTER DMG  |  3.5m AOE",
                "desc": "Fires an explosive siege rocket that blasts targets on impact.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Heavy Siege Shell",
                "metrics": "75 / 38 DMG  |  7.0m 2x BLAST  |  6s CD",
                "desc": "Supercharged incendiary shell with double blast radius, scorch crater, and heavy knockback.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Tactical Dragon Nuke",
                "metrics": "80 DMG + 12 DPS BURN  |  6.5m BLAST  |  1.2s DROP",
                "desc": "Guided aerial strike dropping an atomic warhead that leaves a burning zone.",
            },
        ],
    },
    Kind.SOLDIER: {
        "spawn_x": {"basic": 1.05, "special": 1.15, "ult": 2.40},
        "act_dur": {"basic": 2.10, "special": 1.85, "ult": 2.20},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Infantry Sabre Combo",
                "metrics": "12 / 14 / 24 DMG  |  0.35s CD",
                "desc": "Balanced 3-step curved dao sabre combo with steady forward footwork.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Spiral Cloud Slashes",
                "metrics": "3x 18 DMG  |  2.5m ARC  |  6s CD",
                "desc": "Three wide 160-deg sweeping slashes that knock the target back on hit 3.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Vortex Gale Cleave",
                "metrics": "36 ARC + 18 WAVE DMG  |  6m PULL -> PUSH",
                "desc": "Gravity vortex pulls foes into a 5m gale cleave, then blasts them outward.",
            },
        ],
    },
    Kind.QUEEN: {
        "spawn_x": {"basic": 1.85, "special": 1.65, "ult": 2.15},
        "act_dur": {"basic": 2.50, "special": 2.10, "ult": 3.10},
        "skills": [
            {
                "key": "basic",
                "badge": "[LMB] NORMAL ATTACK",
                "title": "Whip-Sword Lash",
                "metrics": "20 / 23 / 40 DMG  |  5.75m LASH",
                "desc": "Segmented golden blade extends 5.75m for two wide lashes and an overhead slam.",
            },
            {
                "key": "special",
                "badge": "[E] SPECIAL SKILL",
                "title": "Rising Dragon Spin",
                "metrics": "60 SPIN + 30 WAVE DMG  |  5.0m ARC  |  6s CD",
                "desc": "Leaps into a slanted aerial spin slash (200-deg arc) and releases a wind wave.",
            },
            {
                "key": "ult",
                "badge": "[Q] ULTIMATE SKILL",
                "title": "Dragon Flame Breath",
                "metrics": "30 DPS + 6 DPS BURN  |  6.5m CONE",
                "desc": "Exhales a continuous 6.5m cone of scorching dragon fire for 6.5s.",
            },
        ],
    },
}


# -----------------------------------------------------------------------------
# Small Flat Wooden Ground Slab
# -----------------------------------------------------------------------------

class FlatShowcaseSlab:
    """Small bevelled wooden ground slab (rosewood left half, ebony right half)."""

    def __init__(self, assets) -> None:
        self.assets = assets
        rect = (-SLAB_HX, SLAB_HX, -SLAB_HZ, SLAB_HZ)
        self.meshes = []
        for (x0, x1), side in (((-SLAB_HX, 0.0), Side.RED), ((0.0, SLAB_HX), Side.BLACK)):
            d = MeshData()
            build_box(d, x0, x1, -SLAB_HZ, SLAB_HZ, -SLAB_THICK, 0.0, config.PLATEAU_BEVEL, uv_rect=rect)
            self.meshes.append((d.upload(), side))
        self.inlay = self._make_inlay()
        self.materials = {}
        for _mesh, side in self.meshes:
            wood = "plateau_red" if side is Side.RED else "plateau_black"
            m = rl.load_material_default()
            m.shader = assets.wood.shader
            m.maps[rl.MATERIAL_MAP_ALBEDO].texture = assets.wood_tex[wood]
            m.maps[rl.MATERIAL_MAP_METALNESS].texture = self.inlay
            m.maps[rl.MATERIAL_MAP_NORMAL].texture = assets.wood_nrm[wood]
            self.materials[side] = m

    def _make_inlay(self):
        w_px = int(SLAB_HX * 2 * SLAB_PPU)
        h_px = int(SLAB_HZ * 2 * SLAB_PPU)
        gold = rl.Color(*INLAY_GOLD, 220)

        def draw(w, h):
            _blend_separate()
            pad = int(0.45 * SLAB_PPU)
            rl.draw_rectangle_lines_ex(
                rl.Rectangle(pad, pad, w - 2 * pad, h - 2 * pad),
                max(2.0, 0.05 * SLAB_PPU),
                gold,
            )
            rl.draw_line_ex(
                rl.Vector2(w * 0.5, pad),
                rl.Vector2(w * 0.5, h - pad),
                max(1.5, 0.04 * SLAB_PPU),
                gold,
            )
            rl.draw_ring(
                rl.Vector2(w * 0.5, h * 0.5),
                2.2 * SLAB_PPU,
                2.2 * SLAB_PPU + max(2.0, 0.05 * SLAB_PPU),
                0,
                360,
                96,
                gold,
            )
            rl.end_blend_mode()

        tex = render_to_texture(w_px, h_px, draw)
        rl.set_texture_wrap(tex, rl.TEXTURE_WRAP_CLAMP)
        return tex

    def draw_depth(self, assets) -> None:
        for mesh, _side in self.meshes:
            mesh.draw(assets.depth_mat, rl.matrix_identity())

    def draw_opaque(self, assets, uniform_side: Optional[Side] = None) -> None:
        assets.wood.set_vec("u_uvScale", (2.0, 1.4))
        for mesh, side in self.meshes:
            mat = self.materials[uniform_side if uniform_side is not None else side]
            mesh.draw(mat, rl.matrix_identity())
        assets.wood.set_vec("u_uvScale", (1.0, 1.0))

    def unload(self) -> None:
        for mesh, _side in self.meshes:
            mesh.unload()
        rl.unload_texture(self.inlay)


def get_showcase_slab(assets) -> FlatShowcaseSlab:
    slab = getattr(assets, "_showcase_slab", None)
    if slab is None:
        slab = FlatShowcaseSlab(assets)
        if hasattr(assets, "_arena_bundles"):
            assets._showcase_slab = slab
    return slab


# -----------------------------------------------------------------------------
# Single Skill Showcase Lane (Normal / Special / Ult)
# -----------------------------------------------------------------------------

class ShowcaseLane:
    """Runs an isolated 3D combat simulation for one skill mode against a resilient dummy."""

    def __init__(self, kind: Kind, mode: str, skill_info: dict, ca: CombatAssets, slab: FlatShowcaseSlab) -> None:
        self.kind = kind
        self.mode = mode  # "basic" | "special" | "ult"
        self.info = skill_info
        self.ca = ca
        self.slab = slab

        self.spawn_x = SHOWCASE_META[kind]["spawn_x"][mode]
        self.act_dur = SHOWCASE_META[kind]["act_dur"][mode]

        self.vfx = VFXSystem(ca)
        self.skill_fx = SkillRenderer(ca, self.vfx)
        self.shake = CameraShake()
        self.flash = FlashLight()
        self.terrain = Terrain(boxes=[])
        self.dummy_max_hp = 200.0

        rig_black = CharacterRig(ca, Kind.SOLDIER, Side.BLACK, data.PIECE_KEY[Kind.SOLDIER])
        self.dummy = Fighter(rig_black, Kind.SOLDIER, position=(self.spawn_x, 0.0, 0.0), yaw=-math.pi / 2)
        self.dummy.terrain = self.terrain

        self._attackers: dict[Kind, Fighter] = {}
        self.state: BattleState
        self.attacker: Fighter
        self.fighters: dict[Side, Fighter] = {}
        self.engine: CombatEngine

        self.phase = "ready"   # "ready" | "act" | "wait"
        self.phase_t = 0.0
        self.step_idx = 0
        self.sub_t = 0.0
        self.prev_dummy_hp = self.dummy_max_hp
        self.trail_hp_ratio = 1.0
        self.dmg_pops: list[list] = []  # [x, y, z, amount, alpha, dy]

        self.rt: Optional[rl.RenderTexture2D] = None
        self.rt_size = (0, 0)
        self.cam = rl.Camera3D()
        self.cam.position = rl.Vector3(0.0, 3.2, 7.5)
        self.cam.target = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.up = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.fovy = 36.0
        self.cam.projection = rl.CAMERA_PERSPECTIVE

        self.set_kind(kind, skill_info)

    def set_kind(self, kind: Kind, skill_info: dict) -> None:
        self.kind = kind
        self.info = skill_info
        self.spawn_x = SHOWCASE_META[kind]["spawn_x"][self.mode]
        self.act_dur = SHOWCASE_META[kind]["act_dur"][self.mode]

        self.state = BattleState.create(
            kind,
            Kind.SOLDIER,
            attacker_side=Side.RED,
            local_side=Side.RED,
            board_xy=(4, 4),
            seed=101,
        )
        self.state.terrain = self.terrain
        self.state.fighters[Side.BLACK].hp = self.dummy_max_hp

        if kind not in self._attackers:
            rig_red = CharacterRig(self.ca, kind, Side.RED, data.PIECE_KEY[kind])
            f_red = Fighter(rig_red, kind, position=(-self.spawn_x, 0.0, 0.0), yaw=math.pi / 2)
            f_red.terrain = self.terrain
            self._attackers[kind] = f_red
        self.attacker = self._attackers[kind]
        self.fighters = {Side.RED: self.attacker, Side.BLACK: self.dummy}
        self.engine = CombatEngine(
            self.state,
            self.fighters,
            self.vfx,
            self.shake,
            sound=None,
            authoritative=True,
            terrain=self.terrain,
        )
        self.reset_round()

    def reset_round(self) -> None:
        self.phase = "ready"
        self.phase_t = 0.0
        self.step_idx = 0
        self.sub_t = 0.0

        self.terrain.boxes.clear()
        self.terrain.version += 1
        self.vfx.clear()
        self.engine.entities.clear()
        self.engine.marks.clear()
        self.engine._waves.clear()
        self.engine._timers.clear()
        self.engine._once.clear()
        self.engine._chain_burns.clear()

        for side, f in ((Side.RED, self.attacker), (Side.BLACK, self.dummy)):
            sx = -self.spawn_x if side is Side.RED else self.spawn_x
            yaw = math.pi / 2 if side is Side.RED else -math.pi / 2
            f.position = (sx, 0.0, 0.0)
            f.velocity = (0.0, 0.0, 0.0)
            f.yaw = yaw
            f.ground = 0.0
            f.air_jumps = 0
            f.combo_step = -1
            f.combo_timer = 0.0
            f.dash_left = 0.0
            f.ult_left = 0.0
            f.blades_left = 0
            f.ext_hold = 0.0
            f.charge = 0.0
            f.shot_charge = 0.0
            f.bow_pending = False
            f.bow_press_t = 0.0
            f.bow_full_t = 0.0
            f.aimed_shot = False
            f.buffered_light = False
            f.timer = 0.0
            f.stun = 0.0
            f.stun_t = 0.0
            f.burn_t = 0.0
            f.burn_dps = 0.0
            f.buff_t = 0.0
            f.knock_t = 0.0
            f.suspend_t = 0.0
            f.hitstop = 0.0
            f.hit_flash = 0.0
            f.events.clear()
            f.windows_seen.clear()
            f.hit_targets.clear()
            f.rig.shatter = 0.0
            f.rig.visible = True
            f.rig.hit_flash = 0.0
            f.enter(State.IDLE)
            f._sync_rig(0.0)

        self.state.fighters[Side.RED].hp = float(self.state.fighters[Side.RED].max_hp)
        self.state.fighters[Side.BLACK].hp = self.dummy_max_hp
        self.state.ults[Side.RED].points = float(self.state.ults[Side.RED].cost)
        self.state.ults[Side.RED].active = 0.0
        self.prev_dummy_hp = self.dummy_max_hp
        self.trail_hp_ratio = 1.0
        self.dmg_pops.clear()

    def _script_intent(self, dt: float) -> Intent:
        me = self.attacker
        foe = self.dummy
        to = sub(foe.position, me.position)
        dist = math.hypot(to[0], to[2])
        d = norm((to[0], 0.0, to[2])) if dist > 1e-4 else (1.0, 0.0, 0.0)
        face_yaw = math.atan2(d[0], d[2])
        aim_pt = (foe.position[0], foe.position[1] + 0.9 * foe.rig.scale, foe.position[2])

        it = Intent(face_yaw=face_yaw, aim=aim_pt)
        if self.phase != "act":
            return it

        t = self.phase_t

        # 1. NORMAL ATTACK [LMB]
        if self.mode == "basic":
            if self.kind is Kind.ELEPHANT:
                # 3-shot normal bow combo: quick snap shot -> follow-up -> 3-arrow triangle volley
                if self.step_idx == 0 and t >= 0.05:
                    it.light = True
                    self.step_idx = 1
                elif self.step_idx == 1 and me.combo_step == 0 and me.can_buffer():
                    it.light = True
                    self.step_idx = 2
                elif self.step_idx == 2 and me.combo_step == 1 and me.can_buffer():
                    it.light = True
                    self.step_idx = 3
                return it
            if self.kind is Kind.CANNON:
                # Mortar shell shots
                if self.step_idx == 0 and t >= 0.05:
                    it.light = True
                    self.step_idx = 1
                elif self.step_idx == 1 and t >= 1.15:
                    it.light = True
                    self.step_idx = 2
                return it
            if self.kind is Kind.QUEEN:
                reach = 2.6
            elif me.family == "polearm":
                reach = 1.85
            else:
                reach = 1.35
            if dist > reach and me.state == State.IDLE:
                it.move = (d[0], d[2])
            # Pulse LMB to chain full 3-step combo
            self.sub_t -= dt
            if self.sub_t <= 0.0 and t < self.act_dur - 0.35:
                it.light = True
                self.sub_t = 0.22
            return it

        # 2. SPECIAL SKILL [E]
        if self.mode == "special":
            if self.step_idx == 0 and t >= 0.05:
                it.special = True
                self.step_idx = 1
                return it
            # Elephant Watchtower follow-up: shoot down from the raised watchtower
            if self.kind is Kind.ELEPHANT and self.step_idx == 1:
                if 0.55 <= t < 1.35:
                    it.light_held = True
            return it

        # 3. ULTIMATE SKILL [Q]
        if self.mode == "ult":
            if self.step_idx == 0 and t >= 0.05:
                it.heavy = True
                self.step_idx = 1
                return it

            if self.kind is Kind.CANNON:
                # Tactical Nuke: aim at dummy in ULT_TARGET and drop at t >= 0.70s
                it.aim = (foe.position[0], 0.0, foe.position[2])
                if me.state == State.ULT_TARGET and t >= 0.70:
                    it.light = True
                return it

            if self.kind is Kind.ADVISOR:
                # Six Phantom Blades: fire each orbiting kunai with LMB
                self.sub_t -= dt
                if me.blades_left > 0 and self.sub_t <= 0.0 and t >= 0.35:
                    it.light = True
                    self.sub_t = 0.28
                return it

            if self.kind is Kind.ELEPHANT:
                # Hunter's Focus: quick full draws, double-damage team-trail arrows
                if 0.45 <= t < 0.85 or 1.25 <= t < 1.65 or 2.05 <= t < 2.45:
                    it.light_held = True
                return it

            if self.kind is Kind.HORSE:
                # Phantom Stride: weave around the dummy with rapid smoke dashes
                side = (-d[2], 0.0, d[0])
                s = 1.0 if int(t / 0.6) % 2 == 0 else -1.0
                it.move = (side[0] * s + d[0] * 0.3, side[2] * s + d[2] * 0.3)
                self.sub_t -= dt
                if self.sub_t <= 0.0 and t >= 0.35 and t < self.act_dur - 0.3:
                    it.dash = True
                    self.sub_t = 0.4
                return it

            if self.kind is Kind.QUEEN:
                # Dragon Flame Breath: keep cone aimed directly at opponent within 6.5m
                if dist > 3.2:
                    it.move = (d[0], d[2])
                return it

            if self.kind is Kind.GENERAL:
                # Meteor Rain: meteors rain down automatically every 0.22s; weave a slash if close
                if dist > 2.2:
                    it.move = (d[0] * 0.5, d[2] * 0.5)
                return it

        return it

    def update(self, dt: float) -> None:
        dt = min(dt, 1.0 / 20.0)
        self.phase_t += dt

        if self.phase == "ready":
            if self.phase_t >= READY_PAUSE:
                self.phase = "act"
                self.phase_t = 0.0
                self.step_idx = 0
                self.sub_t = 0.0
        elif self.phase == "act":
            if self.phase_t >= self.act_dur and self.attacker.state == State.IDLE and not self.engine.entities:
                self.phase = "wait"
                self.phase_t = 0.0
            elif self.phase_t >= self.act_dur + 0.9:
                self.phase = "wait"
                self.phase_t = 0.0
        elif self.phase == "wait":
            if self.phase_t >= WAIT_AFTER_ROUND:
                self.reset_round()
                return

        it_red = self._script_intent(dt)
        to_red = sub(self.attacker.position, self.dummy.position)
        yaw_black = math.atan2(to_red[0], to_red[2]) if math.hypot(to_red[0], to_red[2]) > 1e-4 else -math.pi / 2
        it_black = Intent(face_yaw=yaw_black)

        # Keep ultimate gauge ready when needed
        self.state.ults[Side.RED].points = float(self.state.ults[Side.RED].cost)

        self.attacker.update(dt, it_red, self.dummy)
        self.dummy.update(dt, it_black, self.attacker)
        self.engine.update(dt)

        # Clamp both fighters within the small flat ground slab and keep dummy immortal
        for f in (self.attacker, self.dummy):
            cx = max(-(SLAB_HX - 0.75), min(SLAB_HX - 0.75, f.position[0]))
            cz = max(-(SLAB_HZ - 0.75), min(SLAB_HZ - 0.75, f.position[2]))
            f.position = (cx, f.position[1], cz)
            f.rig.position = f.position

        dummy_status = self.state.fighters[Side.BLACK]
        if dummy_status.hp < self.prev_dummy_hp - 0.4:
            dmg = int(round(self.prev_dummy_hp - dummy_status.hp))
            if dmg > 0:
                px, py, pz = self.dummy.position
                self.dmg_pops.append([px, py + 1.55 * self.dummy.rig.scale, pz, dmg, 1.0, 0.0])
        # Never let the dummy die; clamp at >= 1 HP
        if dummy_status.hp < 1.0:
            dummy_status.hp = 1.0
        if self.dummy.state == State.DEATH:
            self.dummy.rig.shatter = 0.0
            self.dummy.rig.visible = True
            self.dummy.enter(State.IDLE)
        self.prev_dummy_hp = dummy_status.hp

        hp_ratio = self.dummy_hp_ratio
        if self.trail_hp_ratio > hp_ratio:
            self.trail_hp_ratio = max(hp_ratio, self.trail_hp_ratio - dt * 0.45)
        else:
            self.trail_hp_ratio = hp_ratio

        for pop in self.dmg_pops:
            pop[5] += dt * 28.0
            pop[4] = max(0.0, pop[4] - dt * 0.95)
        self.dmg_pops = [p for p in self.dmg_pops if p[4] > 0.02]

        self.skill_fx.update(dt, self.engine)
        self.vfx.set_bow_sigils((self.attacker, self.dummy))
        self.vfx.update(dt)
        fl = self.vfx.active_light()
        if fl:
            self.flash.pos, self.flash.color, self.flash.intensity = fl
        else:
            self.flash.intensity = 0.0

    @property
    def dummy_hp_ratio(self) -> float:
        return max(0.05, min(1.0, self.state.fighters[Side.BLACK].hp / self.dummy_max_hp))

    def _update_camera(self, w: int, h: int) -> None:
        aspect = max(0.30, w / max(1.0, float(h)))
        ax, ay, az = self.attacker.position
        bx, by, bz = self.dummy.position
        mid_x = max(-3.8, min(3.8, (ax + bx) * 0.5))
        mid_y = max(0.90, min(2.6, (ay + by) * 0.48 + 0.92))
        span_x = max(4.2, abs(bx - ax) + 3.4)
        if self.terrain.boxes:
            span_x = max(span_x, abs(bx - ax) + 4.2)
            mid_y = max(mid_y, 1.65)
        if self.mode == "ult" and self.kind in (Kind.CANNON, Kind.ELEPHANT, Kind.GENERAL, Kind.CHARIOT):
            span_x = max(span_x, 6.4)

        # Ensure horizontal FOV fits span_x comfortably inside vertical split panels
        fovy_rad = math.radians(self.cam.fovy)
        fovx_half = math.atan(math.tan(fovy_rad * 0.5) * aspect)
        dist = (span_x * 0.54) / max(0.18, math.tan(fovx_half))
        dist = max(5.8, min(13.2, dist))

        self.cam.target = rl.Vector3(mid_x, mid_y, 0.0)
        self.cam.position = rl.Vector3(mid_x, mid_y + dist * 0.34, dist)

    def ensure_rt(self, w: int, h: int, ss: float = 2.0) -> rl.RenderTexture2D:
        rw = max(64, min(1600, int(round(max(64, int(w)) * ss))))
        rh = max(64, min(1600, int(round(max(64, int(h)) * ss))))
        if self.rt is None or self.rt_size != (rw, rh):
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(rw, rh)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self.rt.texture, rl.TEXTURE_WRAP_CLAMP)
            self.rt_size = (rw, rh)
        return self.rt

    def _layers(self):
        rigs = [self.attacker.rig, self.dummy.rig]
        skill_fx, engine, terrain = self.skill_fx, self.engine, self.terrain

        class _RigsLayer:
            def draw_depth(self_, assets):
                for r in rigs:
                    r.draw_depth()
                skill_fx.draw_depth(engine, terrain, assets.depth_mat)

        return [self.slab, _RigsLayer()]

    def render_3d(self, assets, t: float, w: int, h: int) -> None:
        self._update_camera(w, h)
        assets.light.set_center(0.0, 0.0, 18.0)
        shadow_pass(assets, self._layers())

        ss = 2.0 if getattr(assets, "quality_tier", 2) >= 2 else 1.5
        rt = self.ensure_rt(w, h, ss=ss)
        rl.begin_texture_mode(rt)
        rl.clear_background(rl.Color(*config.VOID_BG))
        draw_void(assets, t)

        cpos = self.cam.position
        view_pos = (cpos.x, cpos.y, cpos.z)
        assets.camera = self.cam
        for prog in (assets.wood, assets.water, assets.sky_clouds, assets.lava):
            assets.light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)

        boxes = [
            ((b.x0, 0.0, b.z0, 0.0), (b.x1, b.top, b.z1, 1.0 if (b.x0 + b.x1) < 0 else -1.0))
            for b in self.terrain.boxes[:8]
        ]
        fighter_list = [self.attacker, self.dummy]
        gel_by_id = {}
        gels = []
        for f in fighter_list:
            if not f.rig.visible or f.kit.kit == "queen":
                continue
            px, py, pz = f.rig.position
            h_top = py + 1.68 * f.rig.scale
            g_entry = ((px, py + 0.12, pz), (px, h_top, pz), TEAM_RGB[f.rig.side])
            gel_by_id[id(f)] = g_entry
            gels.append(g_entry)

        assets.set_sdf_scene(boxes=boxes, flash=self.flash, gels=gels)
        self.ca.apply_frame(view_pos, t, self.flash, gels=gels)

        rl.begin_mode_3d(self.cam)
        assets.capture_camera(view_pos)
        assets.light.bind()
        from ..render.characters import bind_armor_env
        bind_armor_env(assets, None, self.ca)       # no arena sky here: graded gradient only
        self.slab.draw_opaque(assets)
        self.skill_fx.draw_opaque(self.engine, self.terrain)
        for f in fighter_list:
            opp = self.dummy if f is self.attacker else self.attacker
            f.rig.draw(opp_gel=gel_by_id.get(id(opp)))

        rl.rl_disable_depth_mask()
        self.skill_fx.draw_transparent(self.engine, self.state, fighter_list, t)
        self.vfx.draw_ghosts()
        self.vfx.draw_world(self.cam)
        rl.rl_enable_depth_mask()
        rl.end_blend_mode()
        rl.end_mode_3d()
        rl.end_texture_mode()

    def unload(self) -> None:
        if self.rt is not None:
            rl.unload_render_texture(self.rt)
            self.rt = None
            self.rt_size = (0, 0)
        for f in self._attackers.values():
            f.rig.unload()
        self._attackers.clear()
        self.dummy.rig.unload()
        self.vfx.unload()
        self.skill_fx.unload()


# -----------------------------------------------------------------------------
# Manager for the 3 Vertical Split Showcase Lanes (x | y | z)
# -----------------------------------------------------------------------------

class ShowcaseManager:
    """Manages the 3 side-by-side 3D skill showcase lanes for the active piece."""

    def __init__(self) -> None:
        self.current_kind: Optional[Kind] = None
        self.slab: Optional[FlatShowcaseSlab] = None
        self._owns_slab: bool = False
        self.lanes: list[ShowcaseLane] = []

    def ensure_kind(self, kind: Kind, assets, ca: CombatAssets) -> None:
        if self.slab is None:
            self.slab = get_showcase_slab(assets)
            self._owns_slab = not hasattr(assets, "_arena_bundles")
        if self.current_kind == kind and len(self.lanes) == 3:
            return
        self.current_kind = kind
        meta = SHOWCASE_META[kind]["skills"]
        if len(self.lanes) == 3:
            for lane, s_info in zip(self.lanes, meta):
                lane.set_kind(kind, s_info)
        else:
            self._unload_lanes()
            self.current_kind = kind
            for s_info in meta:
                lane = ShowcaseLane(kind, s_info["key"], s_info, ca, self.slab)
                self.lanes.append(lane)

    def update(self, dt: float) -> None:
        for lane in self.lanes:
            lane.update(dt)

    def update_lane(self, dt: float, idx: int) -> None:
        if 0 <= idx < len(self.lanes):
            self.lanes[idx].update(dt)

    def reset_lane(self, idx: int) -> None:
        if 0 <= idx < len(self.lanes):
            self.lanes[idx].reset_round()

    def render_3d(self, assets, t: float, pw: int, vh: int) -> None:
        if not self.lanes:
            return
        for lane in self.lanes:
            lane.render_3d(assets, t, pw, vh)
        # Restore spotlight center & SDF scene for the menu backdrop
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        assets.set_calm_rects([])
        assets.set_sdf_scene()

    def render_lane_3d(self, assets, t: float, idx: int, pw: int, vh: int) -> None:
        if not (0 <= idx < len(self.lanes)):
            return
        self.lanes[idx].render_3d(assets, t, pw, vh)
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        assets.set_calm_rects([])
        assets.set_sdf_scene()

    def _unload_lanes(self) -> None:
        for lane in self.lanes:
            lane.unload()
        self.lanes.clear()
        self.current_kind = None

    def unload(self) -> None:
        self._unload_lanes()
        if self.slab is not None:
            if getattr(self, "_owns_slab", False):
                self.slab.unload()
            self.slab = None
            self._owns_slab = False


# -----------------------------------------------------------------------------
# Character Profile 3D Stage (Page 1: Genshin-Style Transparent Backdrop Stage)
# -----------------------------------------------------------------------------

class TransparentShowcaseGround:
    """Feathered shadow-catcher & luminous filigree ring fading seamlessly to alpha 0."""

    def __init__(self) -> None:
        d = MeshData()
        hs = 3.0
        d.face(
            ((-hs, 0.0, -hs), (-hs, 0.0, hs), (hs, 0.0, hs), (hs, 0.0, -hs)),
            (0.0, 1.0, 0.0),
            ((0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)),
        )
        self.mesh = d.upload()
        self.prog = ShaderProgram("lit.vs", "showcase_ground.fs")
        self.prog.set_int("u_shadowMap", SHADOW_SLOT)
        self.mat = rl.load_material_default()
        self.mat.shader = self.prog.shader

    def draw(self, assets, team_col, t: float) -> None:
        self.prog.set_mat("u_lightVP", assets.light.light_vp)
        self.prog.set_vec("u_teamColor", team_col)
        self.prog.set_float("u_time", t)
        rl.rl_disable_depth_mask()
        self.mesh.draw(self.mat, rl.matrix_identity())
        rl.rl_enable_depth_mask()

    def unload(self) -> None:
        self.mesh.unload()
        self.prog.unload()


class CharacterProfileShowcase:
    """Seamless Genshin-style 3D stage playing each fighter's Anim_Intro -> Anim_Idle."""

    def __init__(self) -> None:
        self.current_kind: Optional[Kind] = None
        self.side: Side = Side.RED
        self.ground: Optional[TransparentShowcaseGround] = None
        self._rigs: dict[tuple[Kind, Side], CharacterRig] = {}
        self.rig: Optional[CharacterRig] = None
        self.flash = FlashLight()
        self.phase = "intro"          # "intro" | "idle"
        self.orbit_yaw = 0.22         # heroic 3/4 front angle
        self.sway_t = 0.0
        self.user_orbited = False
        self.rt: Optional[rl.RenderTexture2D] = None
        self.rt_size = (0, 0)
        self.cam = rl.Camera3D()
        self.cam.position = rl.Vector3(1.1, 1.65, 5.0)
        self.cam.target = rl.Vector3(0.0, 1.08, 0.0)
        self.cam.up = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.fovy = 36.0
        self.cam.projection = rl.CAMERA_PERSPECTIVE

    def warm_kind(self, kind: Kind, ca: CombatAssets, side: Optional[Side] = None) -> None:
        """Pre-create a fighter rig without changing the currently displayed fighter."""
        want_side = self.side if side is None else side
        key = (kind, want_side)
        if key not in self._rigs:
            rig = CharacterRig(ca, kind, want_side, data.PIECE_KEY[kind], stretch_weapons=False)
            rig.use_showcase_clips()
            rig.set_transform((0.0, 0.0, 0.0), 0.0)
            self._rigs[key] = rig

    def ensure_kind(self, kind: Kind, assets, ca: CombatAssets,
                    side: Optional[Side] = None, replay: bool = False) -> None:
        if self.ground is None:
            self.ground = TransparentShowcaseGround()
        want_side = self.side if side is None else side
        changed = (self.current_kind != kind) or (self.side != want_side) or (self.rig is None)
        self.current_kind = kind
        self.side = want_side
        key = (kind, want_side)
        if key not in self._rigs:
            rig = CharacterRig(ca, kind, want_side, data.PIECE_KEY[kind], stretch_weapons=False)
            rig.use_showcase_clips()
            rig.set_transform((0.0, 0.0, 0.0), 0.0)
            self._rigs[key] = rig
        self.rig = self._rigs[key]
        if changed or replay:
            self.replay_intro()

    def replay_intro(self) -> None:
        if self.rig is None:
            return
        rig = self.rig
        rig.set_transform((0.0, 0.0, 0.0), 0.0)
        rig.shatter = 0.0
        rig.visible = True
        rig.hit_flash = 0.0
        rig.weapon_target = 1.0
        rig.weapon_alpha = 1.0
        rig.special_pose = False
        rig.extend = 0.0
        rig.ext_droop = 0.0
        rig.roll = 0.0
        rig.leg_w = 0.0
        rig.prev_clip = None
        rig.fade = 1.0
        rig.pose_hold_t = 0.0
        rig._sec_init = False
        if "Anim_Intro" in rig._custom_clips:
            rig.clip = "Anim_Intro"
            rig.clip_time = 0.0
            rig.speed = 1.0
            self.phase = "intro"
        else:
            rig.clip = "Anim_Idle"
            rig.clip_time = 0.0
            rig.speed = 1.0
            self.phase = "idle"
        self.sway_t = 0.0
        rig.update_pose(0.0)
        rig.update_attachments(0.0)

    def drag_orbit(self, dx_px: float) -> None:
        self.orbit_yaw -= dx_px * 0.011
        self.user_orbited = True

    def reset_orbit(self) -> None:
        self.orbit_yaw = 0.22
        self.user_orbited = False
        self.sway_t = 0.0

    def update(self, dt: float) -> None:
        if self.rig is None:
            return
        dt = min(dt, 1.0 / 20.0)
        self.sway_t += dt
        rig = self.rig
        rig.set_transform((0.0, 0.0, 0.0), 0.0)
        rig.update_pose(dt)
        rig.update_attachments(dt)
        if self.phase == "intro" and "Anim_Intro" in rig._custom_clips:
            intro_len = rig.clip_length("Anim_Intro")
            if rig.clip_time >= max(0.0, intro_len - 0.04) or rig.clip_done():
                rig.play("Anim_Idle", restart=True, speed=1.0)
                rig.fade_sec = 0.14
                self.phase = "idle"

    def _update_camera(self, w: int, h: int) -> None:
        aspect = max(0.32, w / max(1.0, float(h)))
        fovy_half = math.tan(math.radians(self.cam.fovy * 0.5))
        dist_v = (3.15 * 0.5) / fovy_half
        dist_h = (2.35 * 0.5) / max(0.14, fovy_half * aspect)
        dist = max(4.55, min(8.4, max(dist_v, dist_h)))

        sway = 0.0 if self.user_orbited else 0.14 * math.sin(self.sway_t * 0.52)
        yaw = self.orbit_yaw + sway
        target_y = 1.08
        cam_y = 1.52 + (dist - 4.55) * 0.18
        self.cam.target = rl.Vector3(0.0, target_y, 0.0)
        self.cam.position = rl.Vector3(math.sin(yaw) * dist, cam_y, math.cos(yaw) * dist)

    def ensure_rt(self, w: int, h: int, ss: float = 2.0) -> rl.RenderTexture2D:
        rw = max(128, min(2048, int(round(max(64, int(w)) * ss))))
        rh = max(128, min(2048, int(round(max(64, int(h)) * ss))))
        if self.rt is None or self.rt_size != (rw, rh):
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(rw, rh)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self.rt.texture, rl.TEXTURE_WRAP_CLAMP)
            self.rt_size = (rw, rh)
        return self.rt

    def _setup_overhead_light(self, assets, team_col) -> None:
        """Crisp studio overhead key spotlight + soft cool/warm rim light for Genshin-style pop."""
        light = assets.light
        light.is_directional = False
        light.color = (1.16, 1.09, 0.98)
        light.sky_ambient = (0.24, 0.27, 0.35)
        light.bounce = (0.20, 0.28, 0.36)
        light.rim_color = (0.55 + 0.35 * team_col[0], 0.72 + 0.20 * team_col[1], 0.90 + 0.10 * team_col[2])
        light.rim_strength = 0.62
        light.sun_intensity = 1.15
        # True overhead studio spotlight slightly forward-top so armor glints and cast shadow
        # pools compactly right beneath the fighter inside the filigree ring
        lpos = (0.30, 9.6, 0.78)
        ltgt = (0.0, 0.55, 0.0)
        dx, dy, dz = ltgt[0] - lpos[0], ltgt[1] - lpos[1], ltgt[2] - lpos[2]
        inv_l = 1.0 / max(1e-5, math.sqrt(dx * dx + dy * dy + dz * dz))
        light.pos = lpos
        light.dir = (dx * inv_l, dy * inv_l, dz * inv_l)
        light.sun_dir = (-light.dir[0], -light.dir[1], -light.dir[2])
        light.view = rl.matrix_look_at(rl.Vector3(*lpos), rl.Vector3(*ltgt), rl.Vector3(0.0, 0.0, -1.0))
        light.proj = rl.matrix_perspective(math.radians(46.0), 1.0, 2.0, 18.0)
        light.light_vp = rl.matrix_multiply(light.view, light.proj)

    def render_3d(self, assets, ca: CombatAssets, t: float, w: int, h: int) -> None:
        if self.rig is None or self.ground is None:
            return
        self._update_camera(w, h)
        rig = self.rig
        team_col = TEAM_RGB[rig.side]

        class _SoloLayer:
            def draw_depth(self_, _assets):
                rig.draw_depth()

        self._setup_overhead_light(assets, team_col)
        shadow_pass(assets, [_SoloLayer()])

        ss = 2.0 if getattr(assets, "quality_tier", 2) >= 1 else 1.5
        rt = self.ensure_rt(w, h, ss=ss)
        rl.begin_texture_mode(rt)
        rl.clear_background(rl.BLANK)

        cpos = self.cam.position
        view_pos = (cpos.x, cpos.y, cpos.z)
        assets.camera = self.cam

        # Subtle overhead-front warm key fill + team rim
        self.flash.pos = (0.9, 3.6, 2.4)
        self.flash.color = (1.0, 0.94, 0.84)
        self.flash.intensity = 0.65

        gels = []
        if rig.visible and rig.kind is not Kind.QUEEN:
            px, py, pz = rig.position
            gels.append(((px, py + 0.12, pz), (px, py + 1.68 * rig.scale, pz), team_col))

        assets.set_sdf_scene(boxes=[], flash=self.flash, gels=gels)
        ca.apply_frame(view_pos, t, self.flash, gels=gels)

        rl.begin_mode_3d(self.cam)
        assets.capture_camera(view_pos)
        assets.light.bind()
        from ..render.characters import bind_armor_env
        bind_armor_env(assets, None, ca)

        # Premultiplied-ready separate alpha blend so shadows, glow rings, and gel body
        # composite cleanly onto the living backdrop with zero dark halo!
        _blend_separate()
        self.ground.draw(assets, team_col, t)
        rig.draw(opp_gel=None)
        rl.end_blend_mode()
        rl.end_mode_3d()
        rl.end_texture_mode()

        # Restore backdrop spotlight & scene uniforms
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        assets.set_calm_rects([])
        assets.set_sdf_scene()

    def unload(self) -> None:
        if self.rt is not None:
            rl.unload_render_texture(self.rt)
            self.rt = None
            self.rt_size = (0, 0)
        for rig in self._rigs.values():
            rig.unload()
        self._rigs.clear()
        self.rig = None
        self.current_kind = None
        if self.ground is not None:
            self.ground.unload()
            self.ground = None
