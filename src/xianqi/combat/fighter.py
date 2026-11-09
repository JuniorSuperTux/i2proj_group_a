"""
Fighter: animation state machine + movement physics for the arena duel
(CLAUDE.md 14.4, 16, 17, 19).

    IDLE / RUN ──basic──► ATTACK (combo step 1..4, cycles while you keep pressing)
         │                 └ cannon: one shot · crossbow: AIM (hold) ─release─► SHOOT
         ├─special─► SPECIAL / PLUNGE (horse) / WHIRL (general) / HELI (advisor, after the upswing)
         ├─ult─────► ULT_CAST (cast clip) / ULT_TARGET (cannon nuke) / timed buff (queen, elephant)
         ├─jump────► AIRBORNE (+1 double jump) ──basic──► AIR_ATTACK
         ├─dash────► DASH        (half damage taken, forced movement ignored)
         ├─wall────► CLIMB       (weapon dissolves away, comes back on top / on leaving)
         └─hit─────► STUN (pose frozen, no input) · RECOIL (clash) · DEATH

Kit behaviour that touches the world (shells, zones, structures...) is raised as
events ("active", "release", "plunge", ...) and resolved by combat/engine.py.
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

G = 24.0                     # gravity (16.2)
G_AIR = G * 0.25             # hover gravity
HOVER_MAX_FALL = 3.0
FLOAT_A, FLOAT_W = 0.15, 4.5
JUMP_VY = 11.5
JUMP_BUFFER = 0.2
RUN_SPEED = 4.2             # slower everywhere (20.8)
ATTACK_MOVE_FACTOR = 0.55
AIM_MOVE_FACTOR = 0.5
AIR_SPEED = 3.8
AIR_CONTROL = 5.0
GROUND_CONTROL = 12.0
ARENA_HALF = 15.4
CLIMB_UP = 3.2               # m/s up/down a wall
CLIMB_SIDE = 2.2
PLUNGE_SEC, PLUNGE_SPEED = 0.6, 18.0
WHIRL_SEC = 1.1              # two full turns
HELI_SEC, HELI_SPIN = 1.3, 16.0
CHARGE_MAX = 1.2             # bow full charge (s)
CHARGE_MAX_FLYING = 0.5      # elephant ult: quick shots (20.4)
ULT_TARGET_SEC = 5.0         # cannon nuke targeting window (20.5)
FLIGHT_MAX_Y = 9.0
FLIGHT_ALT = 4.0             # elephant ult lifts straight to this height above the ground
DASH_SHAPE = 0.7628          # integral of sqrt(sin(pi u)) on [0, 1]: smooth dash speed curve (20.7)
CLIMB_COOLDOWN = 0.4
KNOCK_NO_CONTROL = 0.35      # s without air control after a knockback


class State(Enum):
    IDLE = auto()
    RUN = auto()
    ATTACK = auto()
    AIR_ATTACK = auto()
    SPECIAL = auto()
    ULT_CAST = auto()
    ULT_TARGET = auto()
    AIM = auto()
    SHOOT = auto()
    AIRBORNE = auto()
    DASH = auto()
    CLIMB = auto()
    PLUNGE = auto()
    HELI = auto()
    WHIRL = auto()
    STUN = auto()
    BLOCK = auto()
    RECOIL = auto()
    DEATH = auto()


BASE_CLIP = {
    State.IDLE: "Anim_Idle", State.RUN: "Anim_Run", State.AIRBORNE: "Anim_Air_Idle", State.DASH: "Anim_Dash",
    State.CLIMB: "Anim_Climb", State.ULT_CAST: "Anim_Ult_Cast", State.ULT_TARGET: "Anim_Idle",
    State.AIM: "Anim_Aim_Hold", State.SHOOT: "Anim_Bow_Shoot", State.PLUNGE: "Anim_Special_Plunge",
    State.HELI: "Anim_Heli_Spin", State.WHIRL: "Anim_Chain_Whirl", State.BLOCK: "Anim_Block_Hold",
    State.RECOIL: "Anim_HitStop_Recoil", State.DEATH: "Anim_Shatter_Death",
}
SPECIAL_CLIP = {"pawn": "Anim_Special_Dual", "kanabo": "Anim_Special_Upswing", "guandao": "Anim_Special_Plant",
                "crossbow": "Anim_Ult_Cast", "cannon": "Anim_Cannon_Fire", "queen": "Anim_Combo_1"}
# Active frames per clip (authored in tools/blender/xq_anims.py). For cast / shot
# clips the window marks the frame the effect is released.
WINDOWS = {
    "Anim_Combo_1": ((10, 20),), "Anim_Combo_2": ((10, 20),), "Anim_Combo_3": ((10, 20),),
    "Anim_Combo_4": ((13, 27),), "Anim_Air_Swing": ((8, 16),),
    "Anim_Special_Dual": ((12, 20), (32, 40)), "Anim_Special_Upswing": ((12, 22),),
    "Anim_Special_Plant": ((20, 23),), "Anim_Cannon_Fire": ((10, 12),), "Anim_Bow_Shoot": ((0, 2),),
    "Anim_Ult_Cast": ((10, 12),),
}
CHAIN_WINDOWS = {"Anim_Combo_1": ((11, 19),), "Anim_Combo_2": ((11, 19),), "Anim_Combo_3": ((15, 23),),
                 "Anim_Air_Swing": ((5, 14),), "Anim_Ult_Cast": ((10, 12),)}
POLE_THRUST = ((11, 19),)
ATTACK_STATES = {State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.ULT_CAST, State.SHOOT}
FREE_STATES = {State.IDLE, State.RUN, State.AIRBORNE}
NO_INPUT = {State.STUN, State.DEATH, State.RECOIL, State.ULT_CAST}
SPECIAL_SLASH_SPEED = 0.8


@dataclass
class Intent:
    move: tuple = (0.0, 0.0)   # desired planar direction (world x, z)
    light: bool = False         # LMB pressed this frame
    light_held: bool = False    # LMB held (crossbow charge)
    special: bool = False       # E
    heavy: bool = False         # Q ultimate
    block: bool = False         # RMB (reserved)
    dash: bool = False          # SHIFT
    jump: bool = False          # SPACE
    face_yaw: float | None = None
    aim: tuple | None = None    # world point under the crosshair


BLOCK_ENABLED = False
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
    stun: float = 0.0              # short clash-recoil stun
    hit_flash: float = 0.0
    hit_targets: set = field(default_factory=set)
    buffered_light: bool = False
    events: list = field(default_factory=list)
    air_jumps: int = 0
    windows_seen: set = field(default_factory=set)
    pending_recoil: tuple | None = None
    aim_point: tuple | None = None
    ult_left: float = 0.0
    dash_left: float = 0.0
    dash_dir: tuple = (0.0, 0.0, 1.0)
    jump_buffer: float = 0.0
    terrain: object = None
    ground: float = 0.0
    # Revision 8: combos, statuses, kit states
    combo_step: int = -1
    combo_timer: float = 0.0
    stun_t: float = 0.0
    burn_t: float = 0.0
    burn_dps: float = 0.0
    burn_owner: int = 0
    buff_t: float = 0.0
    knock_t: float = 0.0
    charge: float = 0.0
    shot_charge: float = 0.0
    timer: float = 0.0             # PLUNGE / WHIRL / HELI / ULT_TARGET countdown
    climb_n: tuple = (0.0, 0.0, 1.0)
    climb_box: object = None
    climb_cd: float = 0.0
    plunge_dir: tuple = (0.0, 0.0, 1.0)
    suspend_t: float = 0.0          # held in the air (advisor upswing target, 20.2)
    view_yaw: float | None = None   # camera yaw: climbing controls are camera-relative (20.6)
    climb_sign: float = 1.0
    fly_extra: float = 0.0

    # -- identity -------------------------------------------------------------------
    @property
    def stats(self):
        return data.stats(self.piece)

    @property
    def kit(self) -> data.DuelKit:
        return data.kit(self.piece)

    @property
    def family(self) -> str:
        return self.rig.family

    @property
    def airborne(self) -> bool:
        return self.position[1] > self.ground + 0.001 or self.velocity[1] > 0.0

    @property
    def frame(self) -> float:
        return self.rig.clip_frame()

    @property
    def dashing(self) -> bool:
        return self.state == State.DASH

    @property
    def flying(self) -> bool:
        return self.kit.kit == "crossbow" and self.ult_left > 0.0

    @property
    def invulnerable(self) -> bool:
        return self.state == State.ULT_TARGET           # cannon nuke targeting (19.5)

    @property
    def stunned(self) -> bool:
        return self.state == State.STUN

    def free(self) -> bool:
        return self.state in FREE_STATES and self.can_act()

    def can_buffer(self) -> bool:
        """A basic press near the end of a combo swing queues the next step."""
        w = self.windows()
        return self.state == State.ATTACK and bool(w) and self.frame >= w[-1][1] - 2

    def can_dash(self) -> bool:
        return self.state not in (State.DEATH, State.RECOIL, State.DASH, State.STUN, State.ULT_TARGET,
                                  State.ULT_CAST) and self.stun <= 0 and self.hitstop <= 0

    def can_act(self) -> bool:
        return self.state not in NO_INPUT and self.stun <= 0 and self.hitstop <= 0

    # -- clips & windows ------------------------------------------------------------------
    def clip_for(self, st: State) -> str:
        k = self.kit.kit
        if st == State.ATTACK:
            if k == "cannon":
                return "Anim_Cannon_Fire"
            return f"Anim_Combo_{self.combo_step + 1}"
        if st == State.AIR_ATTACK:
            return "Anim_Cannon_Fire" if k == "cannon" else "Anim_Air_Swing"
        if st == State.SPECIAL:
            return SPECIAL_CLIP.get(k, "Anim_Combo_1")
        return BASE_CLIP[st]

    def windows(self) -> tuple:
        clip = self.rig.clip
        if self.kit.kit == "chains":
            return CHAIN_WINDOWS.get(clip, ())
        if self.family == "polearm" and clip == "Anim_Combo_3":
            return POLE_THRUST
        return WINDOWS.get(clip, ())

    def active_window(self) -> bool:
        if self.state not in ATTACK_STATES or self.hitstop > 0:
            return False
        f = self.frame
        return any(a <= f <= b for a, b in self.windows())

    def melee(self) -> bool:
        """Does the current attack hit with the weapon itself?"""
        k = self.kit.kit
        if k in ("cannon", "crossbow"):
            return False
        if self.state == State.SPECIAL:
            return k in ("pawn", "kanabo")
        return self.state in (State.ATTACK, State.AIR_ATTACK)

    def is_finisher(self) -> bool:
        return self.state == State.ATTACK and self.combo_step == len(self.kit.combo) - 1

    def hit_scale(self) -> float:
        if self.state == State.SPECIAL:
            return data.SPECIAL_HIT_SCALE
        return 1.25 if self.is_finisher() else 1.0

    def hit_damage(self) -> float:
        k = self.kit
        base = k.damage
        if k.kit == "queen" and self.ult_left > 0.0:
            base = data.QUEEN_ULT_DAMAGE
        if self.state == State.ATTACK:
            mult = k.combo
            return base * mult[max(0, min(self.combo_step, len(mult) - 1))]
        if self.state == State.SPECIAL:
            return base * 1.3
        return base

    # -- state control ---------------------------------------------------------------------
    def enter(self, st: State, restart: bool = True) -> None:
        if st == self.state and not restart:
            return
        leaving_attack = self.state == State.ATTACK and st != State.ATTACK
        self.state = st
        self.state_time = 0.0
        self.hit_targets.clear()
        self.windows_seen.clear()
        if leaving_attack:
            self.combo_timer = data.COMBO_RESET_SEC
        if st == State.STUN:                         # freeze the current pose (19.3)
            self.events.append(("enter", st, None))
            return
        speed = SPECIAL_SLASH_SPEED if (st == State.SPECIAL and self.kit.kit == "queen") else 1.0
        self.rig.play(self.clip_for(st), restart=True, speed=speed)
        self.events.append(("enter", st, None))

    # -- impulses & statuses (called by the engine) --------------------------------------------
    def knock(self, vel, controls: bool = True) -> bool:
        """Knockback / launch. A dashing fighter ignores forced movement (19.3)."""
        if self.state == State.DEATH or (controls and self.dashing) or self.invulnerable:
            return False
        self.velocity = vel
        self.position = (self.position[0], max(self.position[1], self.ground + 0.02), self.position[2])
        self.knock_t = KNOCK_NO_CONTROL
        if self.state in (State.CLIMB, State.IDLE, State.RUN, State.ATTACK, State.AIM):
            self.enter(State.AIRBORNE)
        return True

    def apply_stun(self, t: float) -> None:
        if self.state == State.DEATH or self.invulnerable:
            return
        self.stun_t = max(self.stun_t, t)
        if self.state != State.STUN:
            self.enter(State.STUN)

    def apply_burn(self, dps: float, t: float, owner: int = 0) -> None:
        self.burn_dps = max(self.burn_dps if self.burn_t > 0 else 0.0, dps)
        self.burn_t = max(self.burn_t, t)
        self.burn_owner = owner

    def recoil(self, attack_dir, speed: float = 3.5, up: float = 1.0) -> None:
        d = norm((attack_dir[0], 0.0, attack_dir[2]))
        self.velocity = (-d[0] * speed, up, -d[2] * speed)
        self.stun = 0.15
        if self.state not in (State.DEATH, State.STUN):
            self.enter(State.RECOIL)

    def die(self) -> None:
        if self.state != State.DEATH:
            self.enter(State.DEATH)
            self.ult_left = 0.0

    def start_dash(self, move) -> None:
        d = norm((move[0], 0.0, move[1])) if length((move[0], 0.0, move[1])) > 0.1 else self.rig.forward()
        self.dash_dir = d
        self.dash_left = data.DASH_TIME
        self.enter(State.DASH)
        self.events.append(("dash", State.DASH, None))

    def jump(self, vy: float) -> None:
        self.velocity = (self.velocity[0], vy, self.velocity[2])
        self.position = (self.position[0], max(self.position[1], self.ground + 0.02), self.position[2])
        self.hover_left = 0.0

    def activate_ult(self) -> None:
        k = self.kit.kit
        self.ult_left = self.kit.ult_time
        self.events.append(("ult", self.state, None))
        if k == "cannon":
            self.timer = ULT_TARGET_SEC
            self.enter(State.ULT_TARGET)
        elif k == "crossbow":                         # take off straight away (20.4)
            self.fly_extra = 0.0
            self.velocity = (self.velocity[0], 9.0, self.velocity[2])
            self.position = (self.position[0], max(self.position[1], self.ground + 0.05), self.position[2])
            if self.state in (State.IDLE, State.RUN):
                self.enter(State.AIRBORNE)
        elif k in ("chains", "guandao", "pawn", "kanabo", "spear"):
            self.enter(State.ULT_CAST)
        # queen (flaming blades) and crossbow (flight + split bolts) are pure buffs

    # -- per frame -------------------------------------------------------------------------------
    def update(self, dt: float, intent: Intent, opponent: "Fighter | None") -> None:
        self.events.clear()
        self.jump_buffer = JUMP_BUFFER if intent.jump else max(0.0, self.jump_buffer - dt)
        self.hit_flash = max(0.0, self.hit_flash - dt * 5.0)
        self.buff_t = max(0.0, self.buff_t - dt)
        self.burn_t = max(0.0, self.burn_t - dt)
        self.knock_t = max(0.0, self.knock_t - dt)
        self.climb_cd = max(0.0, self.climb_cd - dt)
        self.suspend_t = max(0.0, self.suspend_t - dt)
        if self.ult_left > 0.0 and self.state != State.ULT_TARGET:
            self.ult_left = max(0.0, self.ult_left - dt)
        if self.combo_timer > 0.0 and self.state != State.ATTACK:
            self.combo_timer = max(0.0, self.combo_timer - dt)
            if self.combo_timer <= 0.0:
                self.combo_step = -1                  # paused too long: the chain restarts (19.4)
        frozen = self.hitstop > 0.0
        self.rig.frozen = frozen or self.state == State.STUN
        if frozen:
            if intent.light and self.can_buffer():
                self.buffered_light = True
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
        self.view_yaw = intent.face_yaw
        self._face(dt, intent, opponent)
        self._think(dt, intent)
        self._physics(dt, intent)
        self._sync_rig(dt)

    def _face(self, dt: float, intent: Intent, opponent) -> None:
        st = self.state
        if st in (State.DEATH, State.STUN):
            return
        if st == State.WHIRL:
            self.yaw += dt * (4.0 * math.pi / WHIRL_SEC)
            return
        if st == State.HELI:
            self.yaw += dt * HELI_SPIN
            return
        if st == State.CLIMB:
            self.yaw = math.atan2(-self.climb_n[0], -self.climb_n[2])
            return
        if st == State.PLUNGE:
            return
        if intent.face_yaw is not None:
            self.yaw = intent.face_yaw
        elif opponent is not None:
            to = sub(opponent.position, self.position)
            if abs(to[0]) + abs(to[2]) > 1e-3:
                target = math.atan2(to[0], to[2])
                dyaw = (target - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * (14.0 if st not in ATTACK_STATES else 4.0))

    def _event_windows(self) -> None:
        f = self.frame
        for i, (a, b) in enumerate(self.windows()):
            if a <= f <= b and i not in self.windows_seen:
                self.windows_seen.add(i)
                self.hit_targets.clear()
                self.events.append(("active", self.state, i))

    def _think(self, dt: float, it: Intent) -> None:
        st = self.state
        k = self.kit.kit
        if st == State.DEATH:
            return
        if st == State.STUN:
            self.stun_t -= dt
            if self.stun_t <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if it.heavy and self.ult_left <= 0.0 and st != State.ULT_TARGET:
            self.activate_ult()
            return
        if it.dash and self.can_dash():
            self.start_dash(it.move)
            return
        if st == State.DASH:
            if self.dash_left <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.ULT_TARGET:
            self.timer -= dt
            if it.light or self.timer <= 0.0:
                self.events.append(("release", st, self.aim_point))     # drop the bomb (19.5)
                self.ult_left = 0.0
                self.enter(State.IDLE)
            return
        if st == State.CLIMB:
            self._climb(dt, it)
            return
        if st == State.AIM:
            cmax = CHARGE_MAX_FLYING if self.flying else CHARGE_MAX
            self.charge = min(cmax, self.charge + dt)
            # walk slowly while drawing: swap between the standing and walking aim loops
            walking = length((it.move[0], 0.0, it.move[1])) > 0.1 and not self.airborne
            want = "Anim_Aim_Walk" if walking else "Anim_Aim_Hold"
            if self.rig.clip != want and want in self.rig.assets.clips[self.family]:
                t = self.rig.clip_time
                self.rig.play(want, restart=False)
                self.rig.clip_time = t
            if self.flying and it.jump:
                self.fly_extra = min(FLIGHT_MAX_Y - FLIGHT_ALT, self.fly_extra + 1.5)
            if not it.light_held:
                self.shot_charge = self.charge / cmax
                self.charge = 0.0
                self.enter(State.SHOOT)
            return
        if st == State.PLUNGE:
            self.timer -= dt
            if self.timer <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.WHIRL:
            self.timer -= dt
            if self.state_time >= WHIRL_SEC * 0.5 and 1 not in self.windows_seen:
                self.windows_seen.add(1)
                self.hit_targets.clear()                   # the second rotation may hit again
            if self.timer <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.HELI:
            self.timer -= dt
            if self.timer <= 0.0:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st in ATTACK_STATES:
            if it.light and self.can_buffer():
                self.buffered_light = True
            self._event_windows()
            if st == State.SPECIAL and k == "kanabo" and self.frame >= 22:
                self.jump(13.0)                              # rise after the launched target (19.5)
                self.timer = HELI_SEC
                self.enter(State.HELI)
                return
            if self.rig.clip_done() or (st == State.AIR_ATTACK and not self.airborne and self.state_time > 0.1):
                if st == State.ATTACK and self.buffered_light and k not in ("cannon", "crossbow"):
                    self.buffered_light = False
                    self._start_basic()
                    return
                self.buffered_light = False
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.RECOIL:
            if self.stun <= 0 and self.state_time > 0.2:
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if not self.can_act():
            return

        grounded = not self.airborne
        moving = length((it.move[0], 0.0, it.move[1])) > 0.1
        if moving and self.terrain is not None and not self.flying and self.climb_cd <= 0.0:
            m = norm((it.move[0], 0.0, it.move[1]))
            hit = self.terrain.wall_ahead(self.position[0], self.position[1], self.position[2], m[0], m[2])
            if hit is not None and dot2(m, hit[1]) < -0.6 and (not grounded or self.state_time > 0.15):
                self.climb_box, self.climb_n = hit
                self.velocity = (0.0, 0.0, 0.0)
                self.enter(State.CLIMB)
                self.events.append(("climb", State.CLIMB, True))
                return
        if it.special:
            self._start_special()
            return
        if it.light:
            if k == "crossbow":
                self.charge = 0.0
                self.enter(State.AIM)
            elif grounded:
                self._start_basic()
            else:
                self.enter(State.AIR_ATTACK)
            return
        if it.jump or (grounded and self.jump_buffer > 0.0):
            if grounded:
                self.jump_buffer = 0.0
                self.air_jumps = 0
                self.jump(JUMP_VY)
                self.enter(State.AIRBORNE)
                return
            if self.flying:
                self.fly_extra = min(FLIGHT_MAX_Y - FLIGHT_ALT, self.fly_extra + 1.5)   # SPACE climbs higher
                return
            if self.air_jumps < 1 and it.jump:             # double jump for every piece (19.1)
                self.air_jumps += 1
                self.jump(data.DOUBLE_JUMP_VY)
                self.events.append(("double_jump", st, None))
                self.enter(State.AIRBORNE)
                return
        if not grounded:
            if st != State.AIRBORNE:
                self.enter(State.AIRBORNE)
            return
        self.air_jumps = 0
        if it.block and BLOCK_ENABLED:
            if st != State.BLOCK:
                self.enter(State.BLOCK)
            return
        if moving:
            if st != State.RUN:
                self.enter(State.RUN)
        elif st != State.IDLE:
            self.enter(State.IDLE)

    def _start_basic(self) -> None:
        n = len(self.kit.combo)
        self.combo_step = (self.combo_step + 1) % n if (self.combo_timer > 0.0 or self.state == State.ATTACK) else 0
        self.combo_timer = 0.0
        self.enter(State.ATTACK)

    def _start_special(self) -> None:
        k = self.kit.kit
        if k == "spear":
            self.plunge_dir = self.rig.forward()
            self.timer = PLUNGE_SEC
            self.enter(State.PLUNGE)
            self.events.append(("plunge", State.PLUNGE, None))
        elif k == "chains":
            self.timer = WHIRL_SEC
            self.enter(State.WHIRL)
            self.events.append(("whirl", State.WHIRL, None))
        else:
            self.enter(State.SPECIAL)

    def _climb(self, dt: float, it: Intent) -> None:
        """Climb (19.2, 20.6): the fighter sticks to the climbed box. Its normal is the
        direction from the closest point on the box, so sideways movement wraps
        around vertical edges (two hands on two faces at the corner)."""
        from ..battle.terrain import FIGHTER_RADIUS
        b = self.climb_box
        n = self.climb_n
        m = (it.move[0], 0.0, it.move[1])
        side = (-n[2], 0.0, n[0])
        if self.view_yaw is not None:
            # W / S = up / down, A / D = along the wall to the screen's left / right, whatever
            # face you are on: wrapping round a corner keeps the same keys working.
            cf = (math.sin(self.view_yaw), 0.0, math.cos(self.view_yaw))
            cr = (-math.cos(self.view_yaw), 0.0, math.sin(self.view_yaw))
            into = m[0] * cf[0] + m[2] * cf[2]
            strafe = m[0] * cr[0] + m[2] * cr[2]
            align = side[0] * cr[0] + side[2] * cr[2]
            if abs(align) > 0.3:                          # face seen side-on: keep the last direction
                self.climb_sign = 1.0 if align >= 0.0 else -1.0
            lat = strafe * self.climb_sign
        else:
            into = -(m[0] * n[0] + m[2] * n[2])             # AI: pushing toward the wall = up
            lat = m[0] * side[0] + m[2] * side[2]
        if it.jump or b is None:                              # kick off the wall
            self.velocity = (n[0] * 5.5, 9.0, n[2] * 5.5)
            self._leave_climb(State.AIRBORNE)
            return
        x, y, z = self.position
        y += into * CLIMB_UP * dt
        x += side[0] * lat * CLIMB_SIDE * dt
        z += side[2] * lat * CLIMB_SIDE * dt
        cx, cz = min(max(x, b.x0), b.x1), min(max(z, b.z0), b.z1)
        nx, nz = x - cx, z - cz
        L = math.hypot(nx, nz)
        if L < 1e-5:
            nx, nz, L = n[0], n[2], 1.0
        n = (nx / L, 0.0, nz / L)
        x, z = cx + n[0] * FIGHTER_RADIUS, cz + n[2] * FIGHTER_RADIUS
        if y >= b.top - 0.45 and into > 0.0:                  # over the edge: step onto the top
            inset = min(0.45, 0.5 * min(b.x1 - b.x0, b.z1 - b.z0) - 0.05)
            self.position = (cx - n[0] * inset, b.top, cz - n[2] * inset)
            self.ground = b.top
            self.velocity = (0.0, 0.0, 0.0)
            self._leave_climb(State.IDLE)
            return
        if y <= 0.0 and into < 0.0:                           # climbed back down to the floor
            self.position = (x, 0.0, z)
            self._leave_climb(State.IDLE)
            return
        self.climb_n = n
        self.position = (x, max(0.0, min(y, b.top - 0.45)), z)
        self.velocity = (0.0, 0.0, 0.0)
        self.rig.speed = 1.0 if abs(into) + abs(lat) > 0.1 else 0.0     # the climb loop pauses when still

    def _leave_climb(self, st: State) -> None:
        self.rig.speed = 1.0
        self.climb_cd = CLIMB_COOLDOWN
        self.climb_box = None
        self.enter(st)
        self.events.append(("climb", State.CLIMB, False))

    def _physics(self, dt: float, it: Intent) -> None:
        x, y, z = self.position
        vx, vy, vz = self.velocity
        st = self.state
        if st == State.CLIMB:
            return
        if st == State.STUN:                                 # frozen in place; only gravity / knockback
            vx, vz = vx * math.exp(-dt * 6.0), vz * math.exp(-dt * 6.0)
        elif st == State.DASH:
            # Smooth burst (20.7): speed eases in and out (sqrt(sin) curve), same distance.
            u = 1.0 - max(0.0, self.dash_left) / data.DASH_TIME
            peak = data.DASH_DISTANCE * self.kit.dash / (data.DASH_TIME * DASH_SHAPE)
            speed = peak * math.sqrt(max(0.0, math.sin(math.pi * min(1.0, u))))
            vx, vy, vz = self.dash_dir[0] * speed, 0.0, self.dash_dir[2] * speed
            self.dash_left -= dt
        elif st == State.PLUNGE:
            vx, vz = self.plunge_dir[0] * PLUNGE_SPEED, self.plunge_dir[2] * PLUNGE_SPEED
        elif st == State.ULT_TARGET:
            vx = vz = 0.0
        else:
            moving = length((it.move[0], 0.0, it.move[1])) > 0.1
            m = norm((it.move[0], 0.0, it.move[1])) if moving else (0.0, 0.0, 0.0)
            controllable = st not in (State.RECOIL, State.DEATH, State.BLOCK) and self.stun <= 0.0 \
                and self.knock_t <= 0.0
            run = RUN_SPEED * self.kit.move * (data.BOOST_SPEED if self.buff_t > 0 else 1.0)
            if st == State.WHIRL:
                run *= 0.35
            if st == State.RUN:
                vx, vz = m[0] * run, m[2] * run
            elif self.airborne:
                if moving and controllable:
                    k = min(1.0, dt * AIR_CONTROL)
                    air = AIR_SPEED * self.kit.move
                    vx += (m[0] * air - vx) * k
                    vz += (m[2] * air - vz) * k
                else:
                    decay = math.exp(-dt * 1.2)
                    vx, vz = vx * decay, vz * decay
            elif moving and controllable:
                f = ATTACK_MOVE_FACTOR if st in ATTACK_STATES else (AIM_MOVE_FACTOR if st == State.AIM else 1.0)
                k = min(1.0, dt * GROUND_CONTROL)
                vx += (m[0] * run * f - vx) * k
                vz += (m[2] * run * f - vz) * k
            else:
                decay = math.exp(-dt * 8.0)
                vx, vz = vx * decay, vz * decay

        if st not in (State.DASH, State.ULT_TARGET):
            if self.flying:
                # Elephant ult (20.4): hovers at FLIGHT_ALT (+ SPACE climbs) without pressing anything.
                want = self.ground + FLIGHT_ALT + self.fly_extra
                vy += ((want - y) * 6.0 - vy * 3.5) * dt
                if y > FLIGHT_MAX_Y:
                    vy = min(vy, 0.0)
            elif self.suspend_t > 0.0 or (st == State.HELI and vy <= 0.0):
                vy = max(vy - G * dt, 0.0) if vy > 0.0 else 0.0     # rise to the apex, then hang (20.2)
            elif self.airborne or vy > 0.0:
                hovering = self.hover_left > 0.0 and vy < 2.0     # HELI rises at full gravity, then hangs
                g = G_AIR if hovering else G
                vy -= g * dt
                if hovering:
                    self.hover_left -= dt
                    vy = max(vy, -HOVER_MAX_FALL)
        x, y, z = x + vx * dt, y + vy * dt, z + vz * dt
        x = max(-ARENA_HALF, min(ARENA_HALF, x))
        z = max(-ARENA_HALF, min(ARENA_HALF, z))
        if self.terrain is not None:
            x, z, _n = self.terrain.resolve(x, y, z)
            self.ground = self.terrain.ground_y(x, z, max(y, self.position[1]))
        else:
            self.ground = 0.0
        if y <= self.ground:
            y, vy = self.ground, 0.0
            self.hover_left = 0.0
        self.position = (x, y, z)
        self.velocity = (vx, vy, vz)

    def _sync_rig(self, dt: float) -> None:
        y = self.position[1]
        if self.airborne and self.hover_left > 0.0:
            y += FLOAT_A * math.sin(FLOAT_W * self.state_time)
        x, z = self.position[0], self.position[2]
        if self.state == State.STUN:                         # stunned pieces shake (19.3)
            t = self.state_time * 60.0
            x += 0.035 * math.sin(t * 1.7)
            z += 0.035 * math.cos(t * 2.3)
        self.rig.set_transform((x, y, z), self.yaw)
        self.rig.hit_flash = self.hit_flash
        self.rig.weapon_target = 0.0 if self.state == State.CLIMB else 1.0
        self.rig.special_pose = self.state == State.SPECIAL
        self.rig.bow_drawn = self.state == State.AIM
        self.rig.chain_mode = "whirl" if self.state == State.WHIRL else (
            "swing" if self.state in (State.ATTACK, State.AIR_ATTACK, State.ULT_CAST) else "idle")
        self.rig.update_pose(dt)
        self.rig.update_attachments(dt)


def dot2(a, b) -> float:
    return a[0] * b[0] + a[2] * b[2]


# ---------------------------------------------------------------------------
# Network helpers (CLAUDE.md 15.3, 19.8)
# ---------------------------------------------------------------------------
def pack_fighter(f: Fighter) -> list:
    x, y, z = f.position
    vx, vy, vz = f.velocity
    r = lambda v: round(v, 3)
    aim = f.aim_point or (0.0, -99.0, 0.0)
    return [r(x), r(y), r(z), r(vx), r(vy), r(vz), r(f.yaw), STATE_LIST.index(f.state), r(f.state_time),
            r(f.rig.clip_time), r(f.hover_left), r(f.hitstop), r(f.stun), r(f.hit_flash),
            r(aim[0]), r(aim[1]), r(aim[2]), r(f.ult_left),
            r(f.stun_t), r(f.burn_t), r(f.buff_t), r(f.charge), f.combo_step, r(f.timer)]


def unpack_fighter(v) -> dict | None:
    from ..net.protocol import finite
    if not isinstance(v, list) or len(v) < 14:
        return None
    si = int(finite(v[7], 0, 0, len(STATE_LIST) - 1))
    g = lambda i, d=0.0, lo=0.0, hi=30.0: finite(v[i], d, lo, hi) if len(v) > i else d
    return dict(pos=(finite(v[0], 0, -40, 40), finite(v[1], 0, -5, 60), finite(v[2], 0, -40, 40)),
                vel=(finite(v[3], 0, -60, 60), finite(v[4], 0, -60, 60), finite(v[5], 0, -60, 60)),
                yaw=finite(v[6], 0, -1e3, 1e3), state=STATE_LIST[si], state_time=finite(v[8], 0, 0, 1e4),
                clip_time=finite(v[9], 0, 0, 1e4), hover=finite(v[10], 0, 0, 30), hitstop=finite(v[11], 0, 0, 2),
                stun=finite(v[12], 0, 0, 5), flash=finite(v[13], 0, 0, 1),
                aim=unpack_aim(v[14:17]) if len(v) >= 17 else None, ult=g(17),
                stun_t=g(18), burn_t=g(19), buff_t=g(20), charge=g(21, 0.0, 0.0, 5.0),
                combo=int(g(22, -1.0, -1.0, 8.0)), timer=g(23))


def unpack_aim(v) -> tuple | None:
    from ..net.protocol import finite
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    y = finite(v[1], -99.0, -99.0, 100.0)
    if y <= -98.0:
        return None
    return (finite(v[0], 0, -60, 60), y, finite(v[2], 0, -60, 60))


def apply_state(f: Fighter, s: dict) -> None:
    """Force a fighter onto an authoritative state (state machine + clip clock)."""
    if f.state != s["state"]:
        f.combo_step = s.get("combo", f.combo_step)
        f.enter(s["state"])
    f.state_time = s["state_time"]
    f.rig.clip_time = s["clip_time"]
    f.hover_left = s["hover"]
    f.hitstop = s["hitstop"]
    f.stun = s["stun"]
    _statuses(f, s)


def _statuses(f: Fighter, s: dict) -> None:
    f.ult_left = s.get("ult", f.ult_left)
    f.stun_t = s.get("stun_t", f.stun_t)
    f.burn_t = s.get("burn_t", f.burn_t)
    f.buff_t = s.get("buff_t", f.buff_t)
    f.charge = s.get("charge", f.charge)
    f.timer = s.get("timer", f.timer)


def puppet_step(f: Fighter, dt: float, target: dict | None, opponent: "Fighter | None",
                alpha: float = 0.35) -> None:
    """Remote fighter on the client: follow the host's snapshots smoothly and derive
    the animation events the local VFX hooks need."""
    f.events.clear()
    if target is not None:
        if f.state != target["state"]:
            apply_state(f, target)
        f.position = tuple(f.position[i] + (target["pos"][i] - f.position[i]) * alpha for i in range(3))
        f.velocity = target["vel"]
        dyaw = (target["yaw"] - f.yaw + math.pi) % (2 * math.pi) - math.pi
        f.yaw += dyaw * alpha
        f.hitstop, f.stun = target["hitstop"], target["stun"]
        f.hit_flash = max(f.hit_flash, target["flash"])
        f.hover_left = target["hover"]
        _statuses(f, target)
        if target.get("aim") is not None:
            f.aim_point = target["aim"]
    frozen = f.hitstop > 0.0 or f.state == State.STUN
    f.rig.frozen = frozen
    if not frozen:
        f.state_time += dt
        if target is None:
            f.position = add(f.position, mul(f.velocity, dt))
        if f.position[1] < 0.0:
            f.position = (f.position[0], 0.0, f.position[2])
    f.hit_flash = max(0.0, f.hit_flash - dt * 5.0)
    if f.state in ATTACK_STATES:
        f._event_windows()
    f._sync_rig(0.0 if frozen else dt)
