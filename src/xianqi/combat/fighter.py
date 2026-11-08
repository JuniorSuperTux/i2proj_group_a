"""
Fighter: animation state machine (CLAUDE.md 14.4) + air / launch physics
(Section 6) on top of a CharacterRig.

    IDLE / RUN ──attack──► LIGHT_1 ──(buffered)──► LIGHT_2
         │                    │
         │                    └─special──► LAUNCH (self + target airborne) ──► AIR_ATTACK
         ├─jump──► AIRBORNE ──attack──► AIR_ATTACK (hover, g_air = 2.45)
         ├─ult───► HEAVY
         ├─block─► BLOCK
         └─(clash)► RECOIL (hit-stop 0.08 s + 0.15 s stun)          DEATH (shatter)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TYPE_CHECKING

from ..battle import data
from ..game.pieces import Kind
from .mathx import add, length, mul, norm, sub

if TYPE_CHECKING:  # pragma: no cover
    from ..render.characters import CharacterRig

# Gravity (CLAUDE.md 16.2 overrides Section 6): much snappier than Earth g so jumps
# and launches come back down quickly. The hover phase keeps the spec's 25 % ratio.
G = 24.0
G_AIR = G * 0.25             # 25% gravity during hover
HOVER_MAX_FALL = 3.0         # m/s: hover never falls faster than this
FLOAT_A, FLOAT_W = 0.15, 4.5  # Y_float = A sin(ωt)
ENEMY_LAUNCH_VY = 14.0
SELF_LAUNCH_VY = 12.0
JUMP_VY = 11.5               # ~2.75 m apex at G = 24
HORSE_AIR_JUMP_VY = 9.0
RUN_SPEED = 5.2
ATTACK_MOVE_FACTOR = 0.55    # ground speed while attacking (16.3)
AIR_SPEED = 4.6              # air-control top speed
AIR_CONTROL = 5.0            # 1/s: how fast air velocity follows the stick
GROUND_CONTROL = 12.0
ARENA_HALF = 15.4


class State(Enum):
    IDLE = auto()
    RUN = auto()
    LIGHT_1 = auto()
    LIGHT_2 = auto()
    HEAVY = auto()
    LAUNCH = auto()
    AIRBORNE = auto()
    AIR_ATTACK = auto()
    BLOCK = auto()
    RECOIL = auto()
    DEATH = auto()


CLIP = {
    State.IDLE: "Anim_Idle", State.RUN: "Anim_Run", State.LIGHT_1: "Anim_Attack_Light_01",
    State.LIGHT_2: "Anim_Attack_Light_02", State.HEAVY: "Anim_Attack_Heavy",
    State.LAUNCH: "Anim_Special_Launch", State.AIRBORNE: "Anim_Air_Idle",
    State.AIR_ATTACK: "Anim_Air_Hover_Attack", State.BLOCK: "Anim_Block_Hold",
    State.RECOIL: "Anim_HitStop_Recoil", State.DEATH: "Anim_Shatter_Death",
}
ATTACK_STATES = {State.LIGHT_1, State.LIGHT_2, State.HEAVY, State.LAUNCH, State.AIR_ATTACK}


@dataclass(frozen=True)
class AttackSpec:
    windows: tuple            # ((frame_start, frame_end), ...) active hit frames
    damage: float
    launch_target: float = 0.0   # +Y impulse applied to target on hit
    self_vy: float = 0.0         # +Y impulse applied to self at first active frame
    self_forward: float = 0.0    # forward impulse at first active frame
    combo_from: int = 10         # frame after which the next light attack may chain


# Frame windows match the authored key poses in tools/blender/xq_anims.py.
ATTACKS = {
    "dual": {
        State.LIGHT_1: AttackSpec(((7, 15),), 10, combo_from=11),
        State.LIGHT_2: AttackSpec(((8, 17),), 12, combo_from=14),
        State.HEAVY: AttackSpec(((18, 28),), 26),
        State.LAUNCH: AttackSpec(((14, 22),), 14, launch_target=ENEMY_LAUNCH_VY, self_vy=SELF_LAUNCH_VY),
        State.AIR_ATTACK: AttackSpec(((3, 11), (23, 31)), 9),
    },
    "polearm": {
        State.LIGHT_1: AttackSpec(((8, 17),), 12, combo_from=12),
        State.LIGHT_2: AttackSpec(((9, 18),), 14, self_forward=3.0, combo_from=14),
        State.HEAVY: AttackSpec(((20, 30),), 30),
        State.LAUNCH: AttackSpec(((14, 22),), 15, launch_target=ENEMY_LAUNCH_VY, self_vy=SELF_LAUNCH_VY),
        State.AIR_ATTACK: AttackSpec(((5, 13), (25, 33)), 10),
    },
}


@dataclass
class Intent:
    move: tuple = (0.0, 0.0)   # desired planar direction (world x, z)
    light: bool = False         # LMB basic attack
    special: bool = False       # E special
    heavy: bool = False         # Q ultimate (heavy slam)
    block: bool = False         # RMB (reserved, CLAUDE.md 15.5)
    dash: bool = False          # SHIFT (reserved)
    jump: bool = False          # SPACE
    face_yaw: float | None = None   # mouse-aimed facing; None = auto-face the opponent (AI)
    aim: tuple | None = None        # world point under the crosshair (projectiles fly there)


# RMB block and SHIFT dash are bound and transmitted but not implemented yet
# (CLAUDE.md 15.5); flip this once their mechanics are designed.
BLOCK_DASH_ENABLED = False

# Fighter state <-> wire index (DUEL_SNAP)
STATE_LIST = list(State)


@dataclass
class Fighter:
    rig: "CharacterRig"
    piece: Kind
    position: tuple = (0.0, 0.0, 0.0)
    yaw: float = 0.0
    velocity: tuple = (0.0, 0.0, 0.0)
    state: State = State.IDLE
    state_time: float = 0.0
    hover_left: float = 0.0
    hitstop: float = 0.0
    stun: float = 0.0
    hit_flash: float = 0.0
    hit_targets: set = field(default_factory=set)
    buffered_light: bool = False
    self_impulse_done: bool = False
    events: list = field(default_factory=list)   # ("active_start", state) etc. for VFX
    air_jumps: int = 0
    windows_seen: set = field(default_factory=set)
    pending_recoil: tuple | None = None   # applied when the clash hit-stop ends
    aim_point: tuple | None = None        # last crosshair target (None = AI: aim at the opponent)

    @property
    def stats(self):
        return data.stats(self.piece)

    @property
    def family(self) -> str:
        return self.rig.family

    @property
    def airborne(self) -> bool:
        return self.position[1] > 0.001 or self.velocity[1] > 0.0

    @property
    def frame(self) -> float:
        return self.rig.clip_frame()

    def attack_spec(self) -> AttackSpec | None:
        return ATTACKS[self.family].get(self.state)

    def active_window(self) -> bool:
        spec = self.attack_spec()
        if spec is None or self.hitstop > 0:
            return False
        f = self.frame
        return any(a <= f <= b for a, b in spec.windows)

    # ── State control ───────────────────────────────────────────────────────
    def enter(self, st: State, restart: bool = True) -> None:
        if st == self.state and not restart:
            return
        self.state = st
        self.state_time = 0.0
        self.hit_targets.clear()
        self.windows_seen.clear()
        self.buffered_light = False
        self.self_impulse_done = False
        self.rig.play(CLIP[st], restart=True, speed=1.0)
        self.events.append(("enter", st))

    def can_act(self) -> bool:
        return self.state not in (State.DEATH,) and self.stun <= 0 and self.hitstop <= 0

    # ── Impulses ────────────────────────────────────────────────────────────
    def launch(self, vy: float, push=(0.0, 0.0, 0.0)) -> None:
        """Enemy juggle launch: J = (vx, +vy, vz)."""
        self.velocity = (push[0], vy, push[2])
        self.position = (self.position[0], max(self.position[1], 0.02), self.position[2])
        self.hover_left = self.stats.hover_time
        if self.state not in (State.DEATH,):
            self.enter(State.AIRBORNE)

    def self_launch(self, vy: float) -> None:
        """Self recoil launch: J = (-vx·0.5, +vy, -vz·0.5)."""
        vx, _, vz = self.velocity
        self.velocity = (-vx * 0.5, vy, -vz * 0.5)
        self.position = (self.position[0], max(self.position[1], 0.02), self.position[2])
        self.hover_left = self.stats.hover_time

    def jump(self, vy: float) -> None:
        """Plain jump: full gravity, no hover float (hover belongs to launches, 16.2)."""
        self.velocity = (self.velocity[0], vy, self.velocity[2])
        self.position = (self.position[0], max(self.position[1], 0.02), self.position[2])
        self.hover_left = 0.0

    def recoil(self, attack_dir, speed: float = 3.5, up: float = 1.0) -> None:
        """Clash knockback: v = -d_attack · 3.5 + n_up · 1.0, then 0.15 s stun."""
        d = norm((attack_dir[0], 0.0, attack_dir[2]))
        self.velocity = (-d[0] * speed, up, -d[2] * speed)
        self.stun = 0.15
        if self.state != State.DEATH:
            self.enter(State.RECOIL)

    def die(self) -> None:
        if self.state != State.DEATH:
            self.enter(State.DEATH)

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float, intent: Intent, opponent: "Fighter | None") -> None:
        self.events.clear()
        self.hit_flash = max(0.0, self.hit_flash - dt * 5.0)
        frozen = self.hitstop > 0.0
        self.rig.frozen = frozen
        if frozen:
            self.hitstop = max(0.0, self.hitstop - dt)
            if self.hitstop <= 0.0 and self.pending_recoil is not None:
                self.recoil(self.pending_recoil)
                self.pending_recoil = None
            self._sync_rig(0.0)
            return
        self.stun = max(0.0, self.stun - dt)
        self.state_time += dt

        if intent.aim is not None:
            self.aim_point = intent.aim
        if intent.face_yaw is not None and self.state != State.DEATH:
            self.yaw = intent.face_yaw                     # mouse controls facing (15.5)
        elif opponent is not None and self.state not in (State.DEATH,):
            to = sub(opponent.position, self.position)
            if abs(to[0]) + abs(to[2]) > 1e-3:
                target_yaw = math.atan2(to[0], to[2])
                dyaw = (target_yaw - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * (14.0 if self.state not in ATTACK_STATES else 4.0))

        self._think(intent)
        self._physics(dt, intent)
        self._sync_rig(dt)

    def _think(self, it: Intent) -> None:
        st = self.state
        if st == State.DEATH:
            return
        ready = self.can_act()
        grounded = not self.airborne

        if st in (State.LIGHT_1, State.LIGHT_2, State.HEAVY, State.LAUNCH):
            spec = self.attack_spec()
            if it.light and st == State.LIGHT_1:
                self.buffered_light = True
            if st == State.LIGHT_1 and self.buffered_light and self.frame >= spec.combo_from:
                self.enter(State.LIGHT_2)
                return
            if self.active_window() and not self.self_impulse_done:
                self.self_impulse_done = True
                self.events.append(("active_start", st))
                if spec.self_vy:
                    self.self_launch(spec.self_vy)
                if spec.self_forward:
                    f = self.rig.forward()
                    self.velocity = add(self.velocity, mul(f, spec.self_forward))
            if self.rig.clip_done():
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.AIR_ATTACK:
            # One flurry per press (16.1): play the clip once, then back to the air pose.
            f = self.frame
            for i, (a, b) in enumerate(self.attack_spec().windows):
                if a <= f <= b and i not in self.windows_seen:
                    self.windows_seen.add(i)
                    self.hit_targets.clear()          # each flurry window may hit again
                    self.events.append(("active_start", st))
                    self.hover_left += self.stats.hover_ext * 0.5
            if not self.airborne:
                self.enter(State.IDLE)
            elif self.state_time >= self.rig.clip_length():
                self.enter(State.AIRBORNE)
            return
        if st == State.RECOIL:
            if self.stun <= 0 and self.state_time > 0.2:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if not ready:
            return

        if not grounded:
            if it.light or it.special:
                self.enter(State.AIR_ATTACK)
            elif it.jump and self.piece == Kind.HORSE and self.air_jumps < 3:
                self.air_jumps += 1           # Horse: Triple Air Jump
                self.jump(HORSE_AIR_JUMP_VY)
            elif st != State.AIRBORNE:
                self.enter(State.AIRBORNE)
            return

        self.air_jumps = 0
        if it.block and BLOCK_DASH_ENABLED:
            if st != State.BLOCK:
                self.enter(State.BLOCK)
            return
        if it.heavy:
            self.enter(State.HEAVY)
        elif it.special:
            self.enter(State.LAUNCH)
        elif it.light:
            self.enter(State.LIGHT_1)
        elif it.jump:
            self.jump(JUMP_VY)
            self.enter(State.AIRBORNE)
        elif length((it.move[0], 0, it.move[1])) > 0.1:
            if st != State.RUN:
                self.enter(State.RUN)
        elif st != State.IDLE:
            self.enter(State.IDLE)

    def _physics(self, dt: float, it: Intent) -> None:
        x, y, z = self.position
        vx, vy, vz = self.velocity
        # Movement control (16.3): full speed running, reduced speed while attacking,
        # steerable in the air. Recoil / block / death take control away.
        moving = length((it.move[0], 0.0, it.move[1])) > 0.1
        m = norm((it.move[0], 0.0, it.move[1])) if moving else (0.0, 0.0, 0.0)
        controllable = self.state not in (State.RECOIL, State.DEATH, State.BLOCK) and self.stun <= 0.0
        if self.state == State.RUN:
            vx, vz = m[0] * RUN_SPEED, m[2] * RUN_SPEED
        elif self.airborne:
            if moving and controllable:
                k = min(1.0, dt * AIR_CONTROL)
                vx += (m[0] * AIR_SPEED - vx) * k
                vz += (m[2] * AIR_SPEED - vz) * k
            else:
                decay = math.exp(-dt * 1.2)      # horizontal inertia decay in the air
                vx, vz = vx * decay, vz * decay
        elif moving and controllable:
            speed = RUN_SPEED * (ATTACK_MOVE_FACTOR if self.state in ATTACK_STATES else 1.0)
            k = min(1.0, dt * GROUND_CONTROL)
            vx += (m[0] * speed - vx) * k
            vz += (m[2] * speed - vz) * k
        else:
            decay = math.exp(-dt * 8.0)
            vx, vz = vx * decay, vz * decay

        if self.airborne:
            hovering = self.hover_left > 0.0 and vy < 2.0
            g = G_AIR if hovering else G
            if self.state == State.AIR_ATTACK and self.piece == Kind.ADVISOR:
                g = 0.0 if vy <= 0 else g    # Feather Float: crossbow pauses gravity
            vy -= g * dt
            if hovering:
                self.hover_left -= dt
                vy = max(vy, -HOVER_MAX_FALL)
        x, y, z = x + vx * dt, y + vy * dt, z + vz * dt
        if y <= 0.0:
            y, vy = 0.0, 0.0
            self.hover_left = 0.0
        x = max(-ARENA_HALF, min(ARENA_HALF, x))
        z = max(-ARENA_HALF, min(ARENA_HALF, z))
        self.position = (x, y, z)
        self.velocity = (vx, vy, vz)

    def _sync_rig(self, dt: float) -> None:
        y = self.position[1]
        if self.airborne and self.hover_left > 0.0:
            y += FLOAT_A * math.sin(FLOAT_W * self.state_time)   # anti-gravity bob
        self.rig.set_transform((self.position[0], y, self.position[2]), self.yaw)
        self.rig.hit_flash = self.hit_flash
        self.rig.update_pose(dt)
        self.rig.update_attachments(dt)


# ---------------------------------------------------------------------------
# Network helpers (CLAUDE.md 15.3)
# ---------------------------------------------------------------------------
def pack_fighter(f: Fighter) -> list:
    """Compact authoritative snapshot of one fighter for DUEL_SNAP."""
    x, y, z = f.position
    vx, vy, vz = f.velocity
    r = lambda v: round(v, 3)
    aim = f.aim_point or (0.0, -99.0, 0.0)
    return [r(x), r(y), r(z), r(vx), r(vy), r(vz), r(f.yaw), STATE_LIST.index(f.state), r(f.state_time),
            r(f.rig.clip_time), r(f.hover_left), r(f.hitstop), r(f.stun), r(f.hit_flash),
            r(aim[0]), r(aim[1]), r(aim[2])]


def unpack_fighter(v) -> dict | None:
    from ..net.protocol import finite
    if not isinstance(v, list) or len(v) < 14:
        return None
    si = int(finite(v[7], 0, 0, len(STATE_LIST) - 1))
    return dict(pos=(finite(v[0], 0, -40, 40), finite(v[1], 0, -5, 60), finite(v[2], 0, -40, 40)),
                vel=(finite(v[3], 0, -60, 60), finite(v[4], 0, -60, 60), finite(v[5], 0, -60, 60)),
                yaw=finite(v[6], 0, -1e3, 1e3), state=STATE_LIST[si], state_time=finite(v[8], 0, 0, 1e4),
                clip_time=finite(v[9], 0, 0, 1e4), hover=finite(v[10], 0, 0, 30), hitstop=finite(v[11], 0, 0, 2),
                stun=finite(v[12], 0, 0, 5), flash=finite(v[13], 0, 0, 1),
                aim=unpack_aim(v[14:17]) if len(v) >= 17 else None)


def unpack_aim(v) -> tuple | None:
    from ..net.protocol import finite
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    y = finite(v[1], -99.0, -99.0, 100.0)
    if y <= -98.0:
        return None                     # "no aim" sentinel
    return (finite(v[0], 0, -60, 60), y, finite(v[2], 0, -60, 60))


def apply_state(f: Fighter, s: dict) -> None:
    """Force a fighter onto an authoritative state (state machine + clip clock)."""
    if f.state != s["state"]:
        f.enter(s["state"])
    f.state_time = s["state_time"]
    f.rig.clip_time = s["clip_time"]
    f.hover_left = s["hover"]
    f.hitstop = s["hitstop"]
    f.stun = s["stun"]


def puppet_step(f: Fighter, dt: float, target: dict | None, opponent: "Fighter | None") -> None:
    """Remote fighter on the client: follow the host's snapshots smoothly and derive
    the animation events the local VFX hooks need (active-frame starts)."""
    f.events.clear()
    was_active = f.active_window()
    if target is not None:
        if f.state != target["state"]:
            apply_state(f, target)
        alpha = 0.35
        f.position = tuple(f.position[i] + (target["pos"][i] - f.position[i]) * alpha for i in range(3))
        f.velocity = target["vel"]
        dyaw = (target["yaw"] - f.yaw + math.pi) % (2 * math.pi) - math.pi
        f.yaw += dyaw * alpha
        f.hitstop, f.stun = target["hitstop"], target["stun"]
        f.hit_flash = max(f.hit_flash, target["flash"])
        f.hover_left = target["hover"]
        if target.get("aim") is not None:
            f.aim_point = target["aim"]
    frozen = f.hitstop > 0.0
    f.rig.frozen = frozen
    if not frozen:
        f.state_time += dt
        if target is None:                       # no fresh snapshot: coast on velocity
            f.position = add(f.position, mul(f.velocity, dt))
        if f.position[1] < 0.0:
            f.position = (f.position[0], 0.0, f.position[2])
    f.hit_flash = max(0.0, f.hit_flash - dt * 5.0)
    if f.active_window() and not was_active:
        f.events.append(("active_start", f.state))
    f._sync_rig(0.0 if frozen else dt)
