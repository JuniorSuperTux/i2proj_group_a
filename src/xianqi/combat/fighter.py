"""
Fighter: animation state machine (CLAUDE.md 14.4) + air / launch physics
(Section 6) on top of a CharacterRig.

Duel kits (CLAUDE.md 17):

    IDLE / RUN ──basic──► LIGHT_1 ──(sword: 2nd press)──► LIGHT_2
         │                    └─(general / queen: automatic)──► LIGHT_2 ──► LIGHT_3
         ├─special─► SPECIAL   (big slash / big shell / slash + wave)
         ├─jump────► AIRBORNE ──basic──► AIR_ATTACK (sword kit) / LIGHT_1 (others)
         ├─dash────► DASH      (any time you are not stunned; no invulnerability)
         ├─ult─────► timed buff, the fighter keeps acting
         ├─block───► BLOCK     (reserved)
         └─(clash)─► RECOIL (hit-stop 0.08 s + 0.15 s stun)          DEATH (shatter)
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
JUMP_VY = 11.5               # ~2.75 m apex at G = 24
JUMP_BUFFER = 0.2            # s: early SPACE presses are kept until landing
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
    LIGHT_3 = auto()          # third slice of the General / Queen combo
    SPECIAL = auto()
    AIRBORNE = auto()
    AIR_ATTACK = auto()
    DASH = auto()
    BLOCK = auto()
    RECOIL = auto()
    DEATH = auto()


# Every piece holds one weapon two-handed (CLAUDE.md 18): one wide forward swing
# per basic / special; the Cannon never swings, it aims and fires.
SWING_CLIP = "Anim_Attack_Swing"
CLIP = {
    State.IDLE: "Anim_Idle", State.RUN: "Anim_Run", State.LIGHT_1: SWING_CLIP,
    State.LIGHT_2: SWING_CLIP, State.LIGHT_3: SWING_CLIP,
    State.SPECIAL: SWING_CLIP, State.AIRBORNE: "Anim_Air_Idle",
    State.AIR_ATTACK: "Anim_Air_Swing", State.DASH: "Anim_Run", State.BLOCK: "Anim_Block_Hold",
    State.RECOIL: "Anim_HitStop_Recoil", State.DEATH: "Anim_Shatter_Death",
}
SHOT_CLIP = "Anim_Cannon_Fire"         # cannon basic / special: hold still, fire, recoil
ATTACK_STATES = {State.LIGHT_1, State.LIGHT_2, State.LIGHT_3, State.SPECIAL, State.AIR_ATTACK}
FREE_STATES = {State.IDLE, State.RUN, State.AIRBORNE}      # may start an attack
TRIPLE_SLICE_SPEED = 1.3       # General / Queen combo plays a little faster
SPECIAL_SLASH_SPEED = 0.8      # the big special slash is a heavier, slower swing


@dataclass(frozen=True)
class AttackSpec:
    windows: tuple            # ((frame_start, frame_end), ...) active hit frames
    self_forward: float = 0.0    # forward impulse at first active frame
    combo_from: int = 10         # frame after which the next slice may chain


# Frame windows match the authored key poses in tools/blender/xq_anims.py:
# the swing sweeps from the right (frame 10) across the front to the left (frame 20).
# General / Queen chain the next swing only once the previous one has finished
# its sweep (combo_from), so each of their 3 swings is complete (18.2).
_SWING = AttackSpec(((9, 20),), self_forward=2.0, combo_from=24)
ATTACKS = {
    "blade": {
        State.LIGHT_1: _SWING, State.LIGHT_2: _SWING, State.LIGHT_3: _SWING, State.SPECIAL: _SWING,
        State.AIR_ATTACK: AttackSpec(((6, 16),)),
    },
    "polearm": {
        State.LIGHT_1: _SWING, State.LIGHT_2: _SWING, State.LIGHT_3: _SWING, State.SPECIAL: _SWING,
        State.AIR_ATTACK: AttackSpec(((6, 16),)),
    },
    "cannon": {
        "shot": AttackSpec(((10, 12),)),            # the mortar fires on frame 10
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


# RMB block is bound and transmitted but not implemented yet (CLAUDE.md 15.5);
# flip this once its mechanics are designed. SHIFT dash is live (17.3).
BLOCK_ENABLED = False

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
    ult_left: float = 0.0                 # seconds of the ultimate buff remaining (17.4)
    dash_left: float = 0.0
    dash_dir: tuple = (0.0, 0.0, 1.0)
    jump_buffer: float = 0.0

    @property
    def stats(self):
        return data.stats(self.piece)

    @property
    def kit(self) -> data.DuelKit:
        return data.kit(self.piece)

    @property
    def invulnerable(self) -> bool:
        return self.kit.kit == "general" and self.ult_left > 0.0      # General ult (17.6)

    def free(self) -> bool:
        """May start an attack right now."""
        return self.state in FREE_STATES and self.can_act()

    def can_dash(self) -> bool:
        return self.state not in (State.DEATH, State.RECOIL, State.DASH) and self.stun <= 0 and self.hitstop <= 0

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
        fam = ATTACKS[self.family]
        if self.kit.ranged:
            return fam["shot"] if self.state in (State.LIGHT_1, State.SPECIAL) else None
        return fam.get(self.state)

    @property
    def shoots_special(self) -> bool:
        return self.kit.kit in ("cannon", "queen")

    def melee(self) -> bool:
        """Does the current attack hit with the weapon itself (vs a shell / wave)?"""
        if self.kit.ranged:
            return False
        return not (self.state == State.SPECIAL and self.shoots_special)

    def hit_scale(self) -> float:
        """Sword-kit and General specials swing a bigger slash (17.2)."""
        return data.SPECIAL_HIT_SCALE if self.state == State.SPECIAL else 1.0

    def hit_damage(self) -> float:
        k = self.kit
        if k.ranged:
            return 0.0
        dmg = data.QUEEN_ULT_DAMAGE if (k.kit == "queen" and self.ult_left > 0.0) else k.damage
        if self.state == State.SPECIAL and k.kit == "sword":
            dmg *= data.SPECIAL_DAMAGE_SCALE
        return dmg

    def clip_for(self, st: State) -> str:
        if self.kit.ranged and st in (State.LIGHT_1, State.SPECIAL, State.AIR_ATTACK):
            return SHOT_CLIP
        return CLIP[st]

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
        fast = self.kit.triple_slice and st in (State.LIGHT_1, State.LIGHT_2, State.LIGHT_3)
        speed = TRIPLE_SLICE_SPEED if fast else (SPECIAL_SLASH_SPEED if st == State.SPECIAL else 1.0)
        self.rig.play(self.clip_for(st), restart=True, speed=speed)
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
            self.ult_left = 0.0

    def start_dash(self, move) -> None:
        """Dash (17.3): a short burst along the move input (else facing); no i-frames."""
        d = norm((move[0], 0.0, move[1])) if length((move[0], 0.0, move[1])) > 0.1 else self.rig.forward()
        self.dash_dir = d
        self.dash_left = data.DASH_TIME
        self.enter(State.DASH)
        self.events.append(("dash", State.DASH))

    def activate_ult(self) -> None:
        self.ult_left = self.kit.ult_time
        self.events.append(("ult", self.state))

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float, intent: Intent, opponent: "Fighter | None") -> None:
        self.events.clear()
        # Jump buffer (18.1): a SPACE press shortly before landing fires on touchdown.
        self.jump_buffer = JUMP_BUFFER if intent.jump else max(0.0, self.jump_buffer - dt)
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
        if self.ult_left > 0.0:
            self.ult_left = max(0.0, self.ult_left - dt)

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
        k = self.kit

        # battle/duel.gate already checked cooldowns and the gauge for these presses.
        if it.heavy and self.ult_left <= 0.0:
            self.activate_ult()
        if it.dash and self.can_dash():
            self.start_dash(it.move)
            return
        if st == State.DASH:
            if self.dash_left <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return

        if st in (State.LIGHT_1, State.LIGHT_2, State.LIGHT_3, State.SPECIAL):
            spec = self.attack_spec()
            if k.triple_slice and st in (State.LIGHT_1, State.LIGHT_2) and self.frame >= spec.combo_from:
                self.enter(State.LIGHT_2 if st == State.LIGHT_1 else State.LIGHT_3)   # 3 full swings
                return
            if self.active_window() and not self.self_impulse_done:
                self.self_impulse_done = True
                self.events.append(("active_start", st))
                if spec.self_forward:
                    f = self.rig.forward()
                    self.velocity = add(self.velocity, mul(f, spec.self_forward))
            if self.rig.clip_done():
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.AIR_ATTACK:
            # One air swing per press (16.1, 18.2): play the clip once, then back to the air pose.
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
            if it.special:
                self.enter(State.SPECIAL)
            elif it.light:
                self.enter(State.AIR_ATTACK if k.kit == "sword" else State.LIGHT_1)
            elif st != State.AIRBORNE:
                self.enter(State.AIRBORNE)
            return

        if it.block and BLOCK_ENABLED:
            if st != State.BLOCK:
                self.enter(State.BLOCK)
            return
        if it.special:
            self.enter(State.SPECIAL)
        elif it.light:
            self.enter(State.LIGHT_1)
        elif it.jump or self.jump_buffer > 0.0:
            self.jump_buffer = 0.0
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
        run = RUN_SPEED * self.kit.move                    # per-piece move speed (17.2)
        if self.state == State.DASH:
            speed = data.DASH_DISTANCE * self.kit.dash / data.DASH_TIME
            vx, vy, vz = self.dash_dir[0] * speed, 0.0, self.dash_dir[2] * speed
            self.dash_left -= dt
            self.position = (max(-ARENA_HALF, min(ARENA_HALF, x + vx * dt)), y,
                             max(-ARENA_HALF, min(ARENA_HALF, z + vz * dt)))
            if self.dash_left <= 0.0:                      # don't keep the dash speed afterwards
                vx, vz = vx * 0.1, vz * 0.1
            self.velocity = (vx, vy, vz)
            return
        if self.state == State.RUN:
            vx, vz = m[0] * run, m[2] * run
        elif self.airborne:
            if moving and controllable:
                k = min(1.0, dt * AIR_CONTROL)
                air = AIR_SPEED * self.kit.move
                vx += (m[0] * air - vx) * k
                vz += (m[2] * air - vz) * k
            else:
                decay = math.exp(-dt * 1.2)      # horizontal inertia decay in the air
                vx, vz = vx * decay, vz * decay
        elif moving and controllable:
            speed = run * (ATTACK_MOVE_FACTOR if self.state in ATTACK_STATES else 1.0)
            k = min(1.0, dt * GROUND_CONTROL)
            vx += (m[0] * speed - vx) * k
            vz += (m[2] * speed - vz) * k
        else:
            decay = math.exp(-dt * 8.0)
            vx, vz = vx * decay, vz * decay

        if self.airborne:
            hovering = self.hover_left > 0.0 and vy < 2.0
            g = G_AIR if hovering else G            # same gravity for every piece (17.2)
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
            r(aim[0]), r(aim[1]), r(aim[2]), r(f.ult_left)]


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
                aim=unpack_aim(v[14:17]) if len(v) >= 17 else None,
                ult=finite(v[17], 0, 0, 30) if len(v) >= 18 else 0.0)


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
    f.ult_left = s.get("ult", f.ult_left)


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
        f.ult_left = target.get("ult", f.ult_left)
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
