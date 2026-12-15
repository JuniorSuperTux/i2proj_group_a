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
JUMP_BUFFER = 0.25           # SPACE pressed this long before it can act still jumps (27)
DASH_SLIDE = 1.4             # (28) holding a direction as a dash ends: leave at this x run speed...
SLIDE_SEC = 0.35             # ...easing back to the run over this long
COYOTE_TIME = 0.12           # a ground jump still works this long after stepping off an edge (27)
RUN_SPEED = 4.2             # slower everywhere (20.8)
ATTACK_MOVE_FACTOR = 0.55
AIM_MOVE_FACTOR = 0.5
AIR_SPEED = 3.8
AIR_CONTROL = 5.0
GROUND_CONTROL = 12.0
ARENA_HALF = 15.4
CLIMB_UP = 1.8 * 1.35        # m/s up/down a wall (26: +35%, constant)
CLIMB_UP_TOP = 1.8 * 0.80    # m/s on the last stretch below the top (26: -20%)
CLIMB_SIDE = 1.4
CLIMB_REF = 1.18 * 1.35      # m/s the climb clip covers at 1x (26: each reach climbs 35% more)
CLIMB_REF_TOP = 0.54 * 1.35  # m/s for the near-the-top loop (shorter, bent-arm reaches)
CLIMB_TOP_AT = 2.00          # m below the wall top: switch to the bent-arm loop (hands never above the edge)
WALK_REF, RUN_REF = 1.07, 6.0    # m/s the walk / mocap sprint cycles cover at 1x (no foot sliding)
WALK_TO_RUN = 0.42           # fraction of full speed where the walk becomes a run
BACKPEDAL_FACTOR = 0.6       # moving backwards tops out at this fraction of the run speed
RUN_ACCEL_TIME = 0.18        # s from standing to full speed (30: was 0.5 - read as input lag)
INPUT_BUFFER = 0.25          # (30) a press that can't act yet is kept this long and fires when it can
WINDUP_SPEED = 1.4           # (30) swings play this much faster until their first hit frame
RECOVER_CANCEL = 3           # (30) frames after the last hit window before a queued action may cut in
MAGNET_CONE = math.radians(30.0)   # (30) melee magnetism: target within this of the aim...
MAGNET_EXTRA = 0.9           # ...and within weapon reach + this many metres
MAGNET_SLIDE = 0.5           # step in at most this far during the wind-up
MAGNET_SPEED = 6.0           # m/s of that step
PLUNGE_SEC, PLUNGE_SPEED = 0.6, 18.0
WHIRL_SEC = 1.1              # two full turns
HELI_SEC, HELI_SPIN = 1.3, 16.0
CHARGE_MAX = 0.9             # bow full charge (s)
BOW_HOLD_THRESHOLD = 0.16    # LMB hold >= this enters zoomed AIM; shorter click quick-fires
BOW_COMBO_STEPS = 3          # 3-hit continuous hip-fire bow combo (3rd hit = 3-arrow triangle)
CHARGE_MAX_FLYING = 0.5      # elephant ult: quick shots (20.4)
ULT_TARGET_SEC = 5.0         # cannon nuke targeting window (20.5)
FLIGHT_MAX_Y = 9.0
FLIGHT_ALT = 4.0             # elephant ult lifts straight to this height above the ground
DASH_SHAPE = 0.7628          # integral of sqrt(sin(pi u)) on [0, 1]: smooth dash speed curve (20.7)
CLIMB_COOLDOWN = 0.4
SLOPE_SNAP_DOWN = 0.45       # max downhill drop per step that stays glued to slopes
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
    RECOIL = auto()
    DEATH = auto()
    MISSILE = auto()               # Chariot ult (24): flies as a steerable missile


BASE_CLIP = {
    State.IDLE: "Anim_Idle", State.RUN: "Anim_Run", State.AIRBORNE: "Anim_Air_Idle", State.DASH: "Anim_Dash",
    State.CLIMB: "Anim_Climb", State.ULT_CAST: "Anim_Ult_Cast", State.ULT_TARGET: "Anim_Idle",
    State.AIM: "Anim_Aim_Hold", State.SHOOT: "Anim_Bow_Shoot", State.PLUNGE: "Anim_Special_Plunge",
    State.HELI: "Anim_Heli_Spin", State.WHIRL: "Anim_Chain_Whirl",
    State.RECOIL: "Anim_HitStop_Recoil", State.DEATH: "Anim_Shatter_Death", State.MISSILE: "Anim_Special_Plunge",
}
SPECIAL_CLIP = {"pawn": "Anim_Special_Spiral", "spear": "Anim_Special_Plunge", "gspear": "Anim_Combo_4", "kanabo": "Anim_Special_Upswing", "guandao": "Anim_Ult_Cast",
                "crossbow": "Anim_Ult_Cast", "cannon": "Anim_Cannon_Fire", "queen": "Anim_Special_Spin"}
# Active frames per clip (authored in tools/blender/xq_anims.py). For cast / shot
# clips the window marks the frame the effect is released.
WINDOWS = {
    "Anim_Combo_1": ((10, 20),), "Anim_Combo_2": ((10, 20),), "Anim_Combo_3": ((10, 20),),
    "Anim_Combo_4": ((13, 27),), "Anim_Air_Swing": ((8, 16),),
    "Anim_Special_Dual": ((12, 20), (32, 40)), "Anim_Special_Upswing": ((12, 22),),
    "Anim_Special_Plant": ((20, 23),), "Anim_Cannon_Fire": ((10, 12),), "Anim_Bow_Shoot": ((0, 2),),
    "Anim_Bow_Combo_1": ((5, 7),), "Anim_Bow_Combo_2": ((6, 8),), "Anim_Bow_Combo_3": ((8, 10),),
    "Anim_Ult_Cast": ((10, 12),),
    "Anim_Special_Flurry": tuple((6 + 8 * i, 9 + 8 * i) for i in range(4)),     # spear combo 3rd: 4 stabs (24)
    "Anim_Special_Slam": ((14, 21),),                                            # Chariot special (23)
}
# Dragon / Queen csword family (22). Mirrors tools/blender/xq_motion.py CSWORD_WINDOWS.
CSWORD_WINDOWS = {"Anim_Combo_1": ((6, 13),), "Anim_Combo_2": ((6, 13),), "Anim_Combo_3": ((15, 21),),
                  "Anim_Air_Swing": ((5, 11),), "Anim_Special_Spin": ((36, 42),)}
SPIN_FRAMES = (8, 34)          # Dragon special: the body turns a full circle in these frames
CHAIN_WINDOWS = {"Anim_Combo_1": ((11, 19),), "Anim_Combo_2": ((11, 19),), "Anim_Combo_3": ((15, 23),),
                 "Anim_Air_Swing": ((5, 14),), "Anim_Ult_Cast": ((10, 12),)}
POLE_THRUST = ((11, 19),)
# One-handed sword family (Soldier, 22): faster, whole-body swings. Mirrors tools/blender/xq_motion.py.
SWORD_WINDOWS = {
    "Anim_Combo_1": ((5, 10),), "Anim_Combo_2": ((5, 10),), "Anim_Combo_3": ((8, 14),),
    "Anim_Air_Swing": ((5, 10),),
    "Anim_Special_Spiral": ((6, 11), (17, 22), (29, 36)),
    "Anim_Ult_Cast": ((22, 29),),
}
ATTACK_STATES = {State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.ULT_CAST, State.SHOOT}
FREE_STATES = {State.IDLE, State.RUN, State.AIRBORNE}
# (27) Cancelling a dash into these keeps the rest of the dash path (the move goes on sliding).
DASH_CARRY = {State.ATTACK, State.AIR_ATTACK, State.SHOOT, State.AIM, State.AIRBORNE}
# (27) A jump may cancel these once their last hit window is over (the recovery).
JUMP_CANCEL = {State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.SHOOT}
NO_INPUT = {State.STUN, State.DEATH, State.RECOIL, State.ULT_CAST}
SPECIAL_SLASH_SPEED = 0.8
AIM_TILT_MAX = 0.75            # rad: swings tilt with the aim at most this far (22)
SOFT_LOCK_RANGE = 4.2          # m: an enemy this close in front sets the swing plane instead of the crosshair
ATTACK_STEP = 1.2              # m/s forward step when a ground swing starts (kills leftover backpedal momentum)
TILT_FAMILIES = {"sword", "blade", "polearm", "chains"}
PAWN_SWING_SPEED = 0.75       # Soldier basic / air swings play 25% slower (22)


@dataclass
class Intent:
    move: tuple = (0.0, 0.0)   # desired planar direction (world x, z)
    light: bool = False         # LMB pressed this frame
    light_held: bool = False    # LMB held (crossbow charge)
    special: bool = False       # E
    heavy: bool = False         # Q ultimate
    dash: bool = False          # SHIFT
    jump: bool = False          # SPACE
    face_yaw: float | None = None
    aim: tuple | None = None    # world point under the crosshair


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
    landed: bool = False           # (28) the current basic connected: a special may cancel it
    buffered_special: bool = False
    air_dash: bool = True          # (28) one cooldown-free dash per airtime, back on landing
    move_in: bool = False          # (29) WASD held this frame
    buf_light: float = 0.0         # (30) input buffer (s left) for presses refused by duel.gate
    buf_special: float = 0.0
    buf_dash: float = 0.0
    swing_speed: float = 1.0       # (30) clip speed of the current attack after its wind-up
    magnet_yaw: float = 0.0        # (30) melee magnetism: extra facing toward the target...
    magnet_left: float = 0.0       # ...and the step-in still to cover
    magnet_dir: tuple = (0.0, 0.0, 1.0)
    slide_t: float = 0.0           # (28) easing out of a dash slide
    coyote: float = 0.0            # (27) time left to ground-jump after leaving the floor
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
    bow_full_t: float = 0.0         # seconds held at 100% full bow charge (drives emblem transform flash)
    bow_pending: bool = False       # LMB pressed on bow: waiting to distinguish quick click vs hold-to-aim
    bow_press_t: float = 0.0        # seconds LMB has been held toward BOW_HOLD_THRESHOLD
    aimed_shot: bool = False        # True when State.SHOOT came from a zoomed State.AIM hold (not quick click)
    timer: float = 0.0             # PLUNGE / WHIRL / HELI / ULT_TARGET countdown
    climb_n: tuple = (0.0, 0.0, 1.0)
    climb_box: object = None
    climb_cd: float = 0.0
    plunge_dir: tuple = (0.0, 0.0, 1.0)
    suspend_t: float = 0.0          # held in the air (advisor upswing target, 20.2)
    view_yaw: float | None = None   # camera yaw: climbing controls are camera-relative (20.6)
    climb_sign: float = 1.0
    fly_extra: float = 0.0
    opponent_ref: object = None     # for the swing soft lock (22)
    blades_left: int = 0            # Advisor ult blades (23)
    ext_hold: float = 0.0           # Dragon: blade rests extended (23)
    gallop: float = 0.0             # Horse mount: distance travelled (leg swing)
    slow_t: float = 0.0             # netted: movement slowed (24)
    missile_dir: tuple = (0.0, 0.0, 1.0)
    wall_push_t: float = 0.0        # intentional push duration into wall/cliff before climbing
    step_visual_x: float = 0.0      # smoothed visual offset across step-ups & ledge vaults
    step_visual_y: float = 0.0
    step_visual_z: float = 0.0
    attack_clock: float = 0.0       # monotonic local fighter clock for simultaneous parry timing
    attack_started_at: float = -9.0 # timestamp when the current offensive swing began
    counter_buff_t: float = 0.0     # post-parry counter-attack damage window (+25% dmg)
    parry_flash_t: float = 0.0      # brief incandescent steel blade flash right on parry/deflect
    telegraph_emitted: bool = False # whether the current heavy/special/ult windup emitted its glint

    @property
    def visual_position(self) -> tuple[float, float, float]:
        """Smoothed root position for the 3D rig and camera across step-ups and climb vaults."""
        return (
            self.position[0] + self.step_visual_x,
            self.position[1] + self.step_visual_y,
            self.position[2] + self.step_visual_z,
        )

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
        return self.position[1] > self.ground + 0.05 or self.velocity[1] > 0.1

    @property
    def frame(self) -> float:
        return self.rig.clip_frame()

    @property
    def dashing(self) -> bool:
        return self.state == State.DASH

    @property
    def flying(self) -> bool:
        return False                    # Elephant flight retired (24)

    @property
    def mounted(self) -> bool:
        return False                    # the war horse was retired (24)

    @property
    def horse_buff(self) -> bool:
        return self.kit.kit == "spear" and self.ult_left > 0.0 and self.state != State.DEATH

    @property
    def invulnerable(self) -> bool:
        if self.kit.kit == "spear" and self.state == State.DASH:
            return True                                 # Horse dashes are fully immune (24)
        return self.state == State.ULT_TARGET           # cannon nuke targeting (19.5)

    @property
    def stunned(self) -> bool:
        return self.state == State.STUN

    def free(self) -> bool:
        return self.state in FREE_STATES and self.can_act()

    def can_buffer(self) -> bool:
        """A basic press near the end of a combo swing (or hip-fire bow shot) queues the next step."""
        w = self.windows()
        if self.state == State.ATTACK:
            return bool(w) and self.frame >= w[-1][1] - 2
        if self.state == State.SHOOT and self.kit.kit == "crossbow" and not self.aimed_shot:
            return bool(w) and self.frame >= w[-1][1]
        return False

    def dash_cancel(self) -> bool:
        """(27) A dash can be cancelled into an attack, a special or a jump."""
        return self.state == State.DASH and self.can_act()

    def hit_cancel(self) -> bool:
        """(28) A basic that connected can be cancelled straight into the special."""
        return self.state in (State.ATTACK, State.AIR_ATTACK) and self.landed and self.stun <= 0

    def special_cancel(self) -> bool:
        """(30) A basic can be cancelled into the special once it connected, or in its recovery."""
        return self.hit_cancel() or (self.state in (State.ATTACK, State.AIR_ATTACK) and self.recovering()
                                     and self.stun <= 0)

    def _reach(self) -> float:
        if self.kit.kit == "chains":
            return 3.6
        best = 0.0
        for part in self.rig.weapons:
            if part.on_socket and part.dropped is None and part.matrix is not None and self.rig.part_visible(part):
                best = max(best, length(sub(part.tip, part.base)))
        return 0.75 * self.rig.scale + best

    def _aim_magnet(self) -> None:
        """(30) Melee magnetism: an opponent inside the weapon's reach and within 30 deg of
        the aim pulls the swing toward it (facing) and the fighter steps in up to 0.5 m."""
        self.magnet_yaw, self.magnet_left = 0.0, 0.0
        opp = self.opponent_ref
        if opp is None or opp.state == State.DEATH or self.kit.kit in ("cannon", "crossbow"):
            return
        to = (opp.position[0] - self.position[0], 0.0, opp.position[2] - self.position[2])
        d = math.hypot(to[0], to[2])
        reach = self._reach()
        if d < 0.05 or d > reach + MAGNET_EXTRA or abs(opp.position[1] - self.position[1]) > 2.0:
            return
        base = self.view_yaw if self.view_yaw is not None else self.yaw
        dy = (math.atan2(to[0], to[2]) - base + math.pi) % (2 * math.pi) - math.pi
        if abs(dy) > MAGNET_CONE:
            return
        self.magnet_yaw = dy
        self.magnet_dir = (to[0] / d, 0.0, to[2] / d)
        self.magnet_left = max(0.0, min(MAGNET_SLIDE, d - reach * 0.7))

    def magnet_offset(self) -> float:
        if self.magnet_yaw == 0.0:
            return 0.0
        w = self.windows()
        start = w[0][0] if w else 6.0
        return self.magnet_yaw * min(1.0, self.frame / max(1.0, start))

    def recovering(self) -> bool:
        """(27) Past the last hit window of the current move: free to jump out of it."""
        if self.state not in JUMP_CANCEL or not self.can_act():
            return False
        w = self.windows()
        if self.kit.kit == "cannon" and self.state in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
            return self.frame > 13                     # the shot is out
        if not w:
            return self.state_time > 0.25
        return self.frame > w[-1][1]

    def can_dash(self) -> bool:
        return self.state not in (State.DEATH, State.RECOIL, State.DASH, State.STUN, State.ULT_TARGET,
                                  State.ULT_CAST, State.MISSILE) and self.stun <= 0 and self.hitstop <= 0

    def can_act(self) -> bool:
        return self.state not in NO_INPUT and self.stun <= 0 and self.hitstop <= 0

    # -- clips & windows ------------------------------------------------------------------
    def clip_for(self, st: State) -> str:
        k = self.kit.kit
        if st == State.ATTACK:
            if k == "cannon":
                return "Anim_Cannon_Fire"
            if k in data.SPEAR_KITS and self.combo_step >= 2:
                return "Anim_Special_Flurry"              # left, right, then the Dragon Flurry (23)
            return f"Anim_Combo_{self.combo_step + 1}"
        if st == State.AIR_ATTACK:
            return "Anim_Cannon_Fire" if k == "cannon" else "Anim_Air_Swing"
        if st == State.SPECIAL:
            return SPECIAL_CLIP.get(k, "Anim_Combo_1")
        if st == State.SHOOT and k == "pawn":
            return "Anim_Throw"                          # Advisor blade throw (24)
        if st == State.SHOOT and k == "crossbow" and not self.aimed_shot:
            c = f"Anim_Bow_Combo_{max(0, self.combo_step) % BOW_COMBO_STEPS + 1}"
            return c if c in self.rig.assets.clips[self.family] else "Anim_Bow_Shoot"
        if st == State.AIRBORNE:                     # rising jump / falling (22)
            want = "Anim_Jump" if self.velocity[1] > 0.5 else "Anim_Fall"
            return want if want in self.rig.assets.clips[self.family] else "Anim_Air_Idle"
        if st == State.CLIMB:
            return "Anim_Climb_Enter" if "Anim_Climb_Enter" in self.rig.assets.clips[self.family] else "Anim_Climb"
        if st == State.AIM:
            clips = self.rig.assets.clips[self.family]
            if "Anim_Aim_Enter" in clips:
                return "Anim_Aim_Enter"
            if self.move_in and not self.airborne and "Anim_Aim_Walk" in clips:
                return "Anim_Aim_Walk"
            return "Anim_Aim_Hold"
        if st == State.RUN:
            return "Anim_Walk" if "Anim_Walk" in self.rig.assets.clips[self.family] else "Anim_Run"
        return BASE_CLIP[st]

    def windows(self) -> tuple:
        clip = self.rig.clip
        if self.kit.kit == "chains":
            return CHAIN_WINDOWS.get(clip, ())
        if self.family == "sword":
            return SWORD_WINDOWS.get(clip, ())
        if self.family == "csword":
            return CSWORD_WINDOWS.get(clip, ())
        if self.family == "polearm" and clip == "Anim_Combo_3":
            return POLE_THRUST
        return WINDOWS.get(clip, ())

    def active_window(self) -> bool:
        if self.state not in ATTACK_STATES or self.hitstop > 0:
            return False
        f = self.frame
        return any(a <= f <= b for a, b in self.windows())

    def is_parry_strike(self) -> bool:
        """True when executing a weapon/melee strike eligible for simultaneous Perfect Parry / Deflect."""
        if self.hitstop > 0.0 or self.state == State.DEATH:
            return False
        if self.kit.kit in ("cannon", "crossbow"):
            return False
        if self.state in (State.PLUNGE, State.WHIRL):
            return True
        if self.state not in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
            return False
        w = self.windows()
        if not w:
            return True
        f = self.frame
        return (w[0][0] - 5.0) <= f <= (w[-1][1] + 2.0)

    def parry_reach(self) -> float:
        """Approximate horizontal engagement reach (m) for simultaneous blade clash detection."""
        k = self.kit.kit
        base = 2.6
        if k == "queen":
            base = 4.2
        elif k == "chains":
            base = 3.6
        elif k in data.SPEAR_KITS:
            base = 3.2
        elif k == "pawn":
            base = 2.6
        return base * self.rig.scale * (1.18 if self.state == State.SPECIAL else 1.0)

    def telegraph_kind(self) -> str | None:
        """Return 'ult' or 'heavy' during wind-up of high-impact strikes (for attack glint cues)."""
        if self.state == State.ULT_CAST:
            return "ult"
        if self.state == State.SPECIAL:
            return "heavy"
        if self.state == State.ATTACK and self.is_finisher() and self.kit.kit not in ("cannon", "crossbow"):
            return "heavy"
        return None

    def melee(self) -> bool:
        """Does the current attack hit with the weapon itself?"""
        k = self.kit.kit
        if k in ("cannon", "crossbow", "queen"):        # Dragon: extended-blade zone hits (22)
            return False
        if k in data.SPEAR_KITS and self.state == State.ATTACK and self.combo_step >= 2:
            return False                                 # flurry stabs hit a cone (23)
        if self.state == State.SPECIAL:
            return k == "kanabo"                     # the Pawn's spiral slashes hit a zone (22)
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
        keep_climb_exit = (
            self.state in (State.IDLE, State.RUN)
            and st in (State.IDLE, State.RUN)
            and self.rig.clip == "Anim_Climb_Exit"
            and not self.rig.clip_done()
        )
        leaving_climb = (
            self.state == State.CLIMB
            and st in (State.IDLE, State.RUN)
            and "Anim_Climb_Exit" in self.rig.assets.clips[self.family]
        )
        leaving_attack = (
            (self.state == State.ATTACK and st != State.ATTACK)
            or (self.state == State.SHOOT and self.kit.kit == "crossbow" and not self.aimed_shot and st != State.SHOOT)
        )
        if self.dash_left > 0.0 and st != State.DASH and not (self.state in (State.DASH, *DASH_CARRY)
                                                             and st in DASH_CARRY):
            self.dash_left = 0.0                      # (27) anything else stops the carried dash
            vx, vy, vz = self.velocity
            hs = math.hypot(vx, vz)
            cap = RUN_SPEED * self.kit.move
            if hs > cap:
                self.velocity = (vx * cap / hs, vy, vz * cap / hs)
        self.state = st
        self.state_time = 0.0
        self.hit_targets.clear()
        self.windows_seen.clear()
        self.telegraph_emitted = False
        if st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.PLUNGE, State.WHIRL, State.ULT_CAST):
            self.attack_started_at = self.attack_clock
        if st not in (State.IDLE, State.RUN, State.AIRBORNE):
            self.bow_pending = False
            self.bow_press_t = 0.0
        if st != State.AIM:
            self.bow_full_t = 0.0
        if st in (State.ATTACK, State.AIR_ATTACK):
            self.landed = False
            self.buffered_special = False
        if leaving_attack:
            self.combo_timer = data.COMBO_RESET_SEC
        if st == State.STUN:                         # freeze the current pose (19.3)
            self.events.append(("enter", st, None))
            return
        if st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.ULT_CAST, State.ULT_TARGET,
                  State.AIM, State.SHOOT) and self.view_yaw is not None:
            self.yaw = self.view_yaw
            self.rig.yaw = self.view_yaw
        speed = 1.0
        if st == State.AIM and self.ult_left > 0.0 and self.kit.kit == "crossbow":
            speed = 1.4                                # snappy draw-in during quick-charge Ult
        elif st == State.SHOOT and self.kit.kit == "crossbow" and not self.aimed_shot:
            speed = 1.25                               # crisp hip-fire release on quick click
        if self.kit.kit == "queen" and st in (State.ATTACK, State.AIR_ATTACK):
            speed = data.DRAGON_SWING_SPEED            # heavy, deliberate whip-swings (22)
        if st == State.SPECIAL and self.kit.kit == "guandao":
            fw = self.rig.forward()                    # Chariot special: lunge into the slam (23)
            self.velocity = (fw[0] * data.CHARIOT_LUNGE, self.velocity[1], fw[2] * data.CHARIOT_LUNGE)
        if st == State.SPECIAL and self.kit.kit == "queen":
            # Dragon special: a small hop into the slanted spin (23)
            self.velocity = (self.velocity[0] * 0.3, data.DRAGON_SPECIAL_JUMP, self.velocity[2] * 0.3)
            self.position = (self.position[0], max(self.position[1], self.ground + 0.02), self.position[2])
        if self.kit.kit == "pawn":
            if st in (State.ATTACK, State.AIR_ATTACK):
                speed = data.PAWN_SWING_SPEED.get(self.piece, 0.75)
            elif st in (State.SPECIAL, State.ULT_CAST):
                speed = data.PAWN_SKILL_SPEED.get(self.piece, 1.0)
        if st in (State.ATTACK, State.SPECIAL) and self.family in TILT_FAMILIES and not self.airborne \
                and not (st == State.ATTACK and self.move_in):     # (29) walking: WASD keeps the legs
            fw = self.rig.forward()                 # step into the swing (22)
            self.velocity = (fw[0] * ATTACK_STEP, self.velocity[1], fw[2] * ATTACK_STEP)
        if not keep_climb_exit:
            clip = "Anim_Climb_Exit" if leaving_climb else self.clip_for(st)
            if st == State.CLIMB:
                self.rig.leg_w = 0.0
                self.rig.pitch_w = 0.0
            self.rig.play(clip, restart=True, speed=speed)
        self.swing_speed = speed
        if st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
            self._aim_magnet()
        else:
            self.magnet_yaw, self.magnet_left = 0.0, 0.0
        self.events.append(("enter", st, None))

    # -- impulses & statuses (called by the engine) --------------------------------------------
    def knock(self, vel, controls: bool = True) -> bool:
        """Knockback / launch. A dashing fighter ignores forced movement (19.3)."""
        if self.state == State.DEATH or (controls and self.dashing) or self.invulnerable:
            return False
        self.dash_left = 0.0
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
        if self.airborne:
            self.air_dash = False
        d = norm((move[0], 0.0, move[1])) if length((move[0], 0.0, move[1])) > 0.1 else self.rig.forward()
        self.dash_dir = d
        self.dash_left = data.DASH_TIME
        self.enter(State.DASH)
        self.events.append(("dash", State.DASH, None))

    def jump(self, vy: float) -> None:
        self.coyote = 0.0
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
        elif k == "guandao":                          # Chariot ult (24): become a missile
            d = self.rig.forward()
            if self.aim_point is not None:
                d = norm(sub(self.aim_point, add(self.position, (0.0, 1.0, 0.0))))
            self.missile_dir = norm((d[0], max(0.12, d[1]), d[2]))
            self.timer = data.MISSILE_MAX + data.MISSILE_MORPH
            self.position = (self.position[0], max(self.position[1], self.ground + 0.3), self.position[2])
            self.enter(State.MISSILE)
        elif k == "pawn" and self.piece == Kind.ADVISOR:
            self.blades_left = data.ADVISOR_BLADES      # six blades float in front (23)
        elif k in ("chains", "pawn", "kanabo"):
            self.enter(State.ULT_CAST)
        # buffs: queen (flame breath), crossbow (flight), gspear (meteor rain), spear (war horse)

    # -- per frame -------------------------------------------------------------------------------
    def update(self, dt: float, intent: Intent, opponent: "Fighter | None") -> None:
        self.events.clear()
        self.attack_clock += dt
        self.counter_buff_t = max(0.0, self.counter_buff_t - dt)
        self.parry_flash_t = max(0.0, self.parry_flash_t - dt * 2.4)
        self.jump_buffer = JUMP_BUFFER if intent.jump else max(0.0, self.jump_buffer - dt)
        self.buf_light = max(0.0, self.buf_light - dt)
        self.buf_special = max(0.0, self.buf_special - dt)
        self.buf_dash = max(0.0, self.buf_dash - dt)
        if not self.airborne:
            self.air_jumps = 0                        # (27) touching down always gives the jumps back
            self.air_dash = True                      # (28) ... and the free air dash
            self.coyote = COYOTE_TIME
        else:
            self.coyote = max(0.0, self.coyote - dt)
        self.hit_flash = max(0.0, self.hit_flash - dt * 5.0)
        self.buff_t = max(0.0, self.buff_t - dt)
        self.burn_t = max(0.0, self.burn_t - dt)
        self.knock_t = max(0.0, self.knock_t - dt)
        self.climb_cd = max(0.0, self.climb_cd - dt)
        self.suspend_t = max(0.0, self.suspend_t - dt)
        self.slow_t = max(0.0, self.slow_t - dt)
        self.slide_t = max(0.0, self.slide_t - dt)
        self.move_in = length((intent.move[0], 0.0, intent.move[1])) > 0.1
        if self.ult_left > 0.0 and self.state != State.ULT_TARGET:
            self.ult_left = max(0.0, self.ult_left - dt)
        if self.combo_timer > 0.0 and self.state not in (State.ATTACK, State.SHOOT):
            self.combo_timer = max(0.0, self.combo_timer - dt)
            if self.combo_timer <= 0.0:
                self.combo_step = -1                  # paused too long: the chain restarts (19.4)
        frozen = self.hitstop > 0.0
        self.rig.frozen = frozen or self.state == State.STUN
        if frozen:
            if intent.light and self.can_buffer():
                self.buffered_light = True
            if intent.special and self.hit_cancel():
                self.buffered_special = True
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
        self.opponent_ref = opponent
        self._think(dt, intent)
        self._face(dt, intent, opponent)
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
            target = math.atan2(-self.climb_n[0], -self.climb_n[2])
            if self.rig.clip == "Anim_Climb_Enter" and not self.rig.clip_done():
                dyaw = (target - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * 26.0)
            else:
                self.yaw = target
            return
        if st == State.MISSILE:
            self.yaw = math.atan2(self.missile_dir[0], self.missile_dir[2])
            return
        if st == State.PLUNGE:
            return
        # Turn back straight toward the camera facing when attacking or aiming/shooting bow
        if st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.ULT_CAST, State.ULT_TARGET,
                  State.AIM, State.SHOOT):
            if intent.face_yaw is not None:
                self.yaw = intent.face_yaw + self.magnet_offset()      # (30) melee magnetism
                self.rig.yaw = self.yaw
            elif opponent is not None:
                to = sub(opponent.position, self.position)
                if abs(to[0]) + abs(to[2]) > 1e-3:
                    target = math.atan2(to[0], to[2])
                    dyaw = (target - self.yaw + math.pi) % (2 * math.pi) - math.pi
                    self.yaw += dyaw * min(1.0, dt * 4.0)
            return
        if intent.face_yaw is not None:
            mx, mz = intent.move[0], intent.move[1]
            if math.hypot(mx, mz) > 0.1:
                cf = (math.sin(intent.face_yaw), 0.0, math.cos(intent.face_yaw))
                cr = (-math.cos(intent.face_yaw), 0.0, math.sin(intent.face_yaw))
                into = mx * cf[0] + mz * cf[2]
                strafe = mx * cr[0] + mz * cr[2]
                # Walk toward the side we are moving towards (pure backpedal keeps facing front)
                if abs(strafe) > 0.15 or into >= -0.1:
                    target = math.atan2(mx, mz)
                else:
                    target = intent.face_yaw
                dyaw = (target - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * 18.0)
            else:
                dyaw = (intent.face_yaw - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * 14.0)
        elif opponent is not None:
            to = sub(opponent.position, self.position)
            if abs(to[0]) + abs(to[2]) > 1e-3:
                target = math.atan2(to[0], to[2])
                dyaw = (target - self.yaw + math.pi) % (2 * math.pi) - math.pi
                self.yaw += dyaw * min(1.0, dt * (14.0 if st not in ATTACK_STATES else 4.0))

    def _event_windows(self) -> None:
        f = self.frame
        for i, (a, b) in enumerate(self.windows()):
            if a <= f <= b + 6.0 and i not in self.windows_seen:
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
        if st == State.MISSILE:
            self.timer -= dt
            if self.state_time >= data.MISSILE_MORPH and self.aim_point is not None:   # steer (24)
                want = norm(sub(self.aim_point, add(self.position, (0.0, 1.0, 0.0))))
                if length(want) > 0.5:
                    k2 = 1.0 - math.exp(-dt * data.MISSILE_TURN)     # the nose follows the crosshair (26)
                    self.missile_dir = norm(add(mul(self.missile_dir, 1.0 - k2), mul(want, k2)))
            if self.state_time >= data.MISSILE_ARM and (it.light or it.special or it.heavy or it.jump or it.dash):
                self._missile_boom(*self.position)                 # detonate on demand (25)
            return
        if it.heavy and self.ult_left <= 0.0 and st != State.ULT_TARGET:
            self.activate_ult()
            return
        if it.dash and self.can_dash():
            self.start_dash(it.move)
            return
        if st == State.DASH:
            if self.dash_left <= 0.0:
                self.events.append(("dash_end", st, None))
                if length((it.move[0], 0.0, it.move[1])) > 0.1 and self.can_act():
                    # (28) holding a direction: slide out of the dash into the run, keeping speed
                    m = norm((it.move[0], 0.0, it.move[1]))
                    top = (RUN_SPEED if not self.airborne else AIR_SPEED) * self.kit.move * DASH_SLIDE
                    self.velocity = (m[0] * top, self.velocity[1], m[2] * top)
                    self.slide_t = SLIDE_SEC
                    self.enter(State.AIRBORNE if self.airborne else State.RUN)
                else:
                    self.enter(State.AIRBORNE if self.airborne else State.IDLE)
                return
            if not (it.light or it.special or it.jump or self.bow_pending):
                return
            # (27) attack / special / jump out of the dash: handled by the free-state code below
        if st == State.ULT_TARGET:
            self.timer -= dt
            if it.light or self.timer <= 0.0:
                self.events.append(("release", st, self.aim_point))     # drop the bomb (19.5)
                self.ult_left = 0.0
                self.enter(State.AIRBORNE if self.airborne else State.IDLE)
            return
        if st == State.CLIMB:
            self._climb(dt, it)
            return
        if st == State.AIM:
            cmax = data.BOW_ULT_CHARGE if self.ult_left > 0.0 else CHARGE_MAX     # ult: instant full draw (24)
            self.charge = min(cmax, self.charge + dt)
            if self.charge >= cmax - 1e-4:
                self.bow_full_t += dt
            else:
                self.bow_full_t = 0.0
            # Let the raise-and-draw transition finish cleanly before handing off to hold/walk
            # (and never clobber an active crossfade from a non-aim clip by swapping on frame 2).
            aim_clips = ("Anim_Aim_Enter", "Anim_Aim_Hold", "Anim_Aim_Walk")
            entering = self.rig.clip == "Anim_Aim_Enter" and not self.rig.clip_done()
            fading_in = (getattr(self.rig, "fade", 1.0) < 0.99
                         and getattr(self.rig, "prev_clip", None) not in (None, *aim_clips))
            if not entering and not fading_in:
                walking = length((it.move[0], 0.0, it.move[1])) > 0.1 and not self.airborne
                want = "Anim_Aim_Walk" if walking else "Anim_Aim_Hold"
                if self.rig.clip != want and want in self.rig.assets.clips[self.family]:
                    if self.rig.clip == "Anim_Aim_Enter":
                        self.rig.play(want, restart=True, speed=1.0)
                    else:
                        t = self.rig.clip_time
                        self.rig.play(want, restart=False, speed=1.0)
                        self.rig.clip_time = t
            if self.flying and it.jump:
                self.fly_extra = min(FLIGHT_MAX_Y - FLIGHT_ALT, self.fly_extra + 1.5)
            if not it.light_held:
                self.shot_charge = self.charge / cmax
                self.charge = 0.0
                self.aimed_shot = True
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
            if (it.special or self.buffered_special) and self.special_cancel():
                self.buffered_special = False
                self.buffered_light = False
                self._start_special()                    # (28) basic -> special cancel
                return
            if (it.jump or (self.jump_buffer > 0.0 and not self.airborne)) and self.recovering() \
                    and self._try_jump(it.jump):
                self.buffered_light = False
                return
            self._event_windows()
            w = self.windows()
            if st in (State.ATTACK, State.AIR_ATTACK) and w and k not in ("cannon", "crossbow"):
                # (30) quick wind-up: the clip runs faster until the first hit frame
                self.rig.speed = self.swing_speed * (WINDUP_SPEED if self.frame < w[0][0] else 1.0)
            if (k == "queen" and st == State.ATTACK and self.combo_step == 2 and "leap" not in self.windows_seen
                    and self.frame >= data.DRAGON_LEAP_FRAME):
                self.windows_seen.add("leap")                  # combo 3: jump, then cleave from the air (25)
                fw = self.rig.forward()
                self.velocity = (fw[0] * data.DRAGON_LEAP_FWD, data.DRAGON_LEAP_VY, fw[2] * data.DRAGON_LEAP_FWD)
                self.position = (self.position[0], max(self.position[1], self.ground + 0.02), self.position[2])
            if st == State.SPECIAL and k == "guandao":
                self.rig.speed = data.CHARIOT_CHARGE_RATE if self.frame < 11 else 1.4   # quick charge (24)
            if st == State.SPECIAL and k == "kanabo" and self.frame >= 22:
                self.jump(13.0)                              # rise after the launched target (19.5)
                self.timer = HELI_SEC
                self.enter(State.HELI)
                return
            # Early combo chain cancel (all characters): if the player already buffered the next
            # attack, flow straight from follow-through into the next combo step BEFORE the clip
            # relaxes back toward neutral idle — eliminating abrupt snap-to-idle between swings/shots!
            chain_ready = bool(w) and self.frame >= w[-1][1] + 5
            if self.buffered_light and chain_ready:
                if st == State.ATTACK and k not in ("cannon", "crossbow"):
                    self.buffered_light = False
                    self._start_basic()
                    return
                if st == State.SHOOT and k == "crossbow" and not self.aimed_shot:
                    self.buffered_light = False
                    self._start_bow_combo()
                    return
            if self.rig.clip_done() or (st == State.AIR_ATTACK and not self.airborne and self.state_time > 0.1):
                if st == State.ATTACK and self.buffered_light and k not in ("cannon", "crossbow"):
                    self.buffered_light = False
                    self._start_basic()
                    return
                if st == State.SHOOT and self.buffered_light and k == "crossbow" and not self.aimed_shot:
                    self.buffered_light = False
                    self._start_bow_combo()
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
            if hit is not None and dot2(m, hit[1]) < -0.55:
                self.wall_push_t += dt
                if not grounded or self.wall_push_t >= 0.08:
                    self.climb_box, self.climb_n = hit
                    self.velocity = (0.0, 0.0, 0.0)
                    self.wall_push_t = 0.0
                    self.enter(State.CLIMB)
                    self.events.append(("climb", State.CLIMB, True))
                    return
            else:
                self.wall_push_t = 0.0
        else:
            self.wall_push_t = 0.0
        if it.special:
            self._start_special()
            return
        if it.light and self.blades_left > 0 and self.ult_left > 0.0:
            if self.view_yaw is not None:
                self.yaw = self.view_yaw
                self.rig.yaw = self.view_yaw
            self.blades_left -= 1                       # Advisor ult: throw a blade at the crosshair (23)
            self.events.append(("blade", st, self.aim_point))
            if self.blades_left <= 0:
                self.ult_left = 0.0
            self.enter(State.SHOOT)                     # left-hand throw (24)
            return
        if k == "crossbow":
            # Differentiate quick click vs hold:
            # - Click (press & release < BOW_HOLD_THRESHOLD): snap hip-fire shot, no aim zoom.
            # - Hold (>= BOW_HOLD_THRESHOLD): enter zoomed State.AIM to charge & aim.
            if self.bow_pending:
                if not it.light_held:
                    self.bow_pending = False
                    self.bow_press_t = 0.0
                    self._start_bow_combo()
                    return
                self.bow_press_t += dt
                if self.bow_press_t >= BOW_HOLD_THRESHOLD:
                    self.bow_pending = False
                    self.bow_press_t = 0.0
                    self.charge = 0.0
                    self.aimed_shot = True
                    self.enter(State.AIM)
                    return
            elif it.light:
                if not it.light_held:
                    # Single-frame tap / AI quick shot -> immediate hip-fire bow combo step
                    self.bow_press_t = 0.0
                    self._start_bow_combo()
                    return
                self.bow_pending = True
                self.bow_press_t = 0.0
            elif it.light_held and st != State.DASH:
                self.bow_press_t += dt
                if self.bow_press_t >= BOW_HOLD_THRESHOLD:
                    self.bow_press_t = 0.0
                    self.charge = 0.0
                    self.aimed_shot = True
                    self.enter(State.AIM)
                    return
            else:
                self.bow_press_t = 0.0
        elif it.light:
            if grounded:
                self._start_basic()
            else:
                self.enter(State.AIR_ATTACK)
            return
        can_ground_jump = grounded or (self.coyote > 0.0 and self.air_jumps == 0 and self.velocity[1] <= 0.0)
        if it.jump or (can_ground_jump and self.jump_buffer > 0.0):
            if self.flying:
                self.fly_extra = min(FLIGHT_MAX_Y - FLIGHT_ALT, self.fly_extra + 1.5)   # SPACE climbs higher
                return
            if self._try_jump(it.jump):
                return
        if st == State.DASH:
            return                                   # (27) nothing usable pressed: keep dashing
        if not grounded:
            if st != State.AIRBORNE:
                self.enter(State.AIRBORNE)
            return
        self.air_jumps = 0
        if moving:
            if st != State.RUN:
                self.enter(State.RUN)
        elif st != State.IDLE:
            self.enter(State.IDLE)

    def _try_jump(self, pressed: bool) -> bool:
        """Ground jump (also just after leaving a ledge: coyote time) or the double jump (27)."""
        if not self.airborne or (self.coyote > 0.0 and self.air_jumps == 0 and self.velocity[1] <= 0.0):
            self.jump_buffer = 0.0
            self.air_jumps = 0
            self.jump(JUMP_VY)
            self.enter(State.AIRBORNE)
            return True
        if pressed and self.air_jumps < (2 if self.mounted else 1):   # double (mounted: triple) jump
            self.air_jumps += 1
            self.jump_buffer = 0.0
            self.jump(data.DOUBLE_JUMP_VY)
            self.events.append(("double_jump", self.state, None))
            self.enter(State.AIRBORNE)
            return True
        return False

    def _start_bow_combo(self) -> None:
        """Advance Elephant's 3-hit continuous hip-fire bow combo (3rd hit = 3-arrow spread)."""
        if self.combo_timer > 0.0 or (self.state == State.SHOOT and not self.aimed_shot):
            self.combo_step = (self.combo_step + 1) % BOW_COMBO_STEPS
        else:
            self.combo_step = 0
        self.shot_charge = 0.0
        self.aimed_shot = False
        self.enter(State.SHOOT, restart=True)

    def _start_basic(self) -> None:
        n = len(self.kit.combo)
        self.combo_step = (self.combo_step + 1) % n if (self.combo_timer > 0.0 or self.state == State.ATTACK) else 0
        self.combo_timer = 0.0
        self.enter(State.ATTACK)

    def _start_special(self) -> None:
        if self.view_yaw is not None:
            self.yaw = self.view_yaw
            self.rig.yaw = self.view_yaw
        k = self.kit.kit
        if k == "chains":
            self.timer = WHIRL_SEC
            self.enter(State.WHIRL)
            self.events.append(("whirl", State.WHIRL, None))
        elif k == "spear":
            # Horse "riptide" (23): launches forward spinning around the spear.
            fw = self.rig.forward()
            if self.aim_point is not None:
                d = norm((self.aim_point[0] - self.position[0], 0.0, self.aim_point[2] - self.position[2]))
                if length(d) > 0.5:
                    fw = d
            self.plunge_dir = fw
            self.timer = data.RIPTIDE_SEC
            self.velocity = (self.velocity[0], data.RIPTIDE_UP, self.velocity[2])
            self.position = (self.position[0], max(self.position[1], self.ground + 0.02), self.position[2])
            self.enter(State.PLUNGE)
            self.events.append(("plunge", State.PLUNGE, None))
        else:
            self.enter(State.SPECIAL)

    def _climb(self, dt: float, it: Intent) -> None:
        """Climb (19.2, 20.6): supports both Box obstacles (wrapping around corners)
        and steep terrain cliffs (auto-vaulting onto walkable ridge crests)."""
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
        if it.jump or b is None:                              # kick off the wall / cliff
            self.velocity = (n[0] * 5.5, 9.0, n[2] * 5.5)
            self._leave_climb(State.AIRBORNE)
            return
        x, y, z = self.position
        top_zone = self.rig.clip == "Anim_Climb_Top"
        up = CLIMB_UP_TOP if top_zone else CLIMB_UP
        into = (1.0 if into > 0.1 else -1.0 if into < -0.1 else 0.0)     # constant speed, not analog (26)
        y += into * up * dt
        x = max(-ARENA_HALF, min(ARENA_HALF, x + side[0] * lat * CLIMB_SIDE * dt))
        z = max(-ARENA_HALF, min(ARENA_HALF, z + side[2] * lat * CLIMB_SIDE * dt))

        if b.kind == "cliff" and self.terrain is not None:
            nx, _ny, nz = self.terrain.surface_normal(x, z)
            hlen = math.hypot(nx, nz)
            if hlen > 1e-4:
                n = (nx / hlen, 0.0, nz / hlen)
            if into > 0.0:
                # Track sloped cliff faces horizontally as y climbs so we hug the slope up to the crest
                # without penetrating vertical walls ahead of our chest.
                step = min(0.12, up * dt * 1.4)
                for _ in range(4):
                    probe_x = max(-ARENA_HALF, min(ARENA_HALF, x - n[0] * 0.25))
                    probe_z = max(-ARENA_HALF, min(ARENA_HALF, z - n[2] * 0.25))
                    if self.terrain.surface_y(probe_x, probe_z) >= y - 0.10:
                        break
                    cand_x = max(-ARENA_HALF, min(ARENA_HALF, x - n[0] * step))
                    cand_z = max(-ARENA_HALF, min(ARENA_HALF, z - n[2] * step))
                    guard_x = max(-ARENA_HALF, min(ARENA_HALF, cand_x - n[0] * 0.15))
                    guard_z = max(-ARENA_HALF, min(ARENA_HALF, cand_z - n[2] * 0.15))
                    if self.terrain.surface_y(guard_x, guard_z) > y + 0.25:
                        break
                    x, z = cand_x, cand_z
                nx2, _ny2, nz2 = self.terrain.surface_normal(x, z)
                hlen2 = math.hypot(nx2, nz2)
                if hlen2 > 1e-4:
                    n = (nx2 / hlen2, 0.0, nz2 / hlen2)
            sy_here = self.terrain.surface_y(x, z)
            if sy_here > y + 0.08:
                push = min(0.50, (sy_here - y) * 1.2 + 0.04)
                x = max(-ARENA_HALF, min(ARENA_HALF, x + n[0] * push))
                z = max(-ARENA_HALF, min(ARENA_HALF, z + n[2] * push))
                sy_here = self.terrain.surface_y(x, z)
            if into > 0.0:
                for dist in (0.45, 0.75):
                    ahead_x = max(-ARENA_HALF, min(ARENA_HALF, x - n[0] * dist))
                    ahead_z = max(-ARENA_HALF, min(ARENA_HALF, z - n[2] * dist))
                    if self.terrain.is_walkable_slope(ahead_x, ahead_z):
                        crest_y = self.terrain.surface_y(ahead_x, ahead_z)
                        if y >= crest_y - 0.50:
                            old_pos = self.position
                            new_pos = (ahead_x, crest_y, ahead_z)
                            self._set_vault_visual(old_pos, new_pos)
                            self.position = new_pos
                            self.ground = crest_y
                            self.velocity = (0.0, 0.0, 0.0)
                            self._leave_climb(State.RUN if abs(lat) > 0.1 or into > 0.1 else State.IDLE)
                            return
            if into < 0.0 and self.terrain.is_walkable_slope(x, z) and y <= sy_here + 0.15:
                old_pos = self.position
                new_pos = (x, sy_here, z)
                self._set_vault_visual(old_pos, new_pos)
                self.position = new_pos
                self.ground = sy_here
                self._leave_climb(State.IDLE)
                return
            if abs(lat) > 0.1 and self.terrain.is_walkable_slope(x, z) and abs(y - sy_here) <= 0.45:
                old_pos = self.position
                new_pos = (x, sy_here, z)
                self._set_vault_visual(old_pos, new_pos)
                self.position = new_pos
                self.ground = sy_here
                self._leave_climb(State.RUN)
                return
            self.climb_n = n
            self.position = (x, max(sy_here, y), z)
            self.velocity = (0.0, 0.0, 0.0)
        else:
            cx, cz, nx, nz, _sd = b.closest_xz(x, z)
            if math.hypot(nx, nz) < 1e-5:
                nx, nz = n[0], n[2]
            n = (nx, 0.0, nz)
            x, z = cx + n[0] * FIGHTER_RADIUS, cz + n[2] * FIGHTER_RADIUS
            b_top = b.top_at(cx, cz)
            if y >= b_top - 0.45 and into > 0.0:                  # over the edge: step onto the top
                inset = min(0.45, max(0.05, b.min_half_extent() - 0.05))
                vx, vz = cx - n[0] * inset, cz - n[2] * inset
                if self.terrain is not None:
                    upper = self.terrain.wall_ahead(
                        x, b_top, z, -n[0], -n[2], reach=FIGHTER_RADIUS + inset + 0.15
                    )
                    if upper is not None and upper[0] is not b and upper[0].kind != "cliff":
                        ux, uz, unx, unz, usd = upper[0].closest_xz(cx, cz)
                        if usd < FIGHTER_RADIUS + 0.15:
                            new_pos = (ux + unx * FIGHTER_RADIUS, max(b_top, upper[0].base), uz + unz * FIGHTER_RADIUS)
                            self._set_vault_visual(self.position, new_pos)
                            self.climb_box = upper[0]
                            self.climb_n = (unx, 0.0, unz)
                            self.position = new_pos
                            self.velocity = (0.0, 0.0, 0.0)
                            return
                vy = max(b_top, self.terrain.ground_y(vx, vz, b_top)) if self.terrain is not None else b_top
                old_pos = self.position
                new_pos = (vx, vy, vz)
                self._set_vault_visual(old_pos, new_pos)
                self.position = new_pos
                self.ground = vy
                self.velocity = (0.0, 0.0, 0.0)
                self._leave_climb(State.IDLE)
                return
            floor_y = self.terrain.surface_y(x, z) if self.terrain is not None else 0.0
            min_y = max(floor_y, b.base)
            if y <= min_y and into < 0.0:                           # climbed back down to the floor/slope
                old_pos = self.position
                new_pos = (x, min_y, z)
                self._set_vault_visual(old_pos, new_pos)
                self.position = new_pos
                g_down = self.terrain.ground_y(x, z, min_y) if self.terrain is not None else min_y
                self.ground = g_down
                self._leave_climb(State.IDLE if min_y <= g_down + 0.05 else State.AIRBORNE)
                return
            self.climb_n = n
            self.position = (x, max(min_y, min(y, b_top - 0.45)), z)
            self.velocity = (0.0, 0.0, 0.0)

        if self.rig.clip == "Anim_Climb_Enter" and not self.rig.clip_done():
            self.rig.speed = 1.0
            return
        ref = CLIMB_REF_TOP if self.rig.clip == "Anim_Climb_Top" else CLIMB_REF
        if abs(into) > 0.1:                                    # loop rate follows the climb speed (22):
            rate = into * up / ref                             # backwards when climbing down
        else:
            rate = abs(lat) * CLIMB_SIDE / ref
        self.rig.speed = rate                                  # no easing: a steady pace (26)

    def _set_vault_visual(self, old_pos, new_pos) -> None:
        self.step_visual_x = max(-0.90, min(0.90, self.step_visual_x + (old_pos[0] - new_pos[0])))
        self.step_visual_y = max(-0.55, min(0.55, self.step_visual_y + (old_pos[1] - new_pos[1])))
        self.step_visual_z = max(-0.90, min(0.90, self.step_visual_z + (old_pos[2] - new_pos[2])))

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
        elif st != State.DASH and st in DASH_CARRY and self.dash_left > 0.0:
            # (27) a cancelled dash keeps sliding along its path (same speed curve)
            u = 1.0 - max(0.0, self.dash_left) / data.DASH_TIME
            peak = data.DASH_DISTANCE * self.kit.dash / (data.DASH_TIME * DASH_SHAPE)
            speed = peak * math.sqrt(max(0.0, math.sin(math.pi * min(1.0, u))))
            vx, vz = self.dash_dir[0] * speed, self.dash_dir[2] * speed
            self.dash_left -= dt
            if self.dash_left <= 0.0:
                cap = RUN_SPEED * self.kit.move               # the burst is over: leave at most a run
                if speed > cap:
                    vx, vz = vx * cap / speed, vz * cap / speed
        elif st == State.MISSILE and self.state_time < data.MISSILE_MORPH:
            vx, vy, vz = 0.0, 1.2, 0.0                       # rises slowly while it transforms (25)
        elif st == State.MISSILE:
            d = self.missile_dir
            vx, vy, vz = d[0] * data.MISSILE_SPEED, d[1] * data.MISSILE_SPEED, d[2] * data.MISSILE_SPEED
            if y > 18.0 and vy > 0.0:
                vy = 0.0                                     # flies level above 18 m (25)
        elif st == State.PLUNGE:
            vx, vz = self.plunge_dir[0] * data.RIPTIDE_SPEED, self.plunge_dir[2] * data.RIPTIDE_SPEED
        elif st == State.ULT_TARGET:
            vx = vz = 0.0
        else:
            moving = length((it.move[0], 0.0, it.move[1])) > 0.1
            m = norm((it.move[0], 0.0, it.move[1])) if moving else (0.0, 0.0, 0.0)
            controllable = st not in (State.RECOIL, State.DEATH) and self.stun <= 0.0 \
                and self.knock_t <= 0.0
            hs = math.hypot(vx, vz)
            if moving and controllable and hs > 0.05 and (vx * m[0] + vz * m[2]) / hs < -0.5:
                vx = vz = 0.0                     # reversing (A -> D, W -> S) cancels all momentum (25)
            run = RUN_SPEED * self.kit.move * (data.BOOST_SPEED if self.buff_t > 0 else 1.0)
            if self.horse_buff:
                run *= data.HORSE_BUFF_SPEED            # Horse ult (24)
            if self.slow_t > 0.0 and st != State.STUN:
                run *= data.SLOW_FACTOR                 # netted (24)
            if st == State.WHIRL:
                run *= 0.35
            # (29) basic attacks are an upper-body swing: on the ground WASD keeps full run control
            walk_swing = st == State.ATTACK and moving and controllable and not self.airborne
            if st == State.RUN or walk_swing:
                # Build up speed (22): a few walking steps, then a jog, then a full run.
                s = math.hypot(vx, vz)
                if moving:
                    if s > 0.3:
                        cd = (vx / s, 0.0, vz / s)
                        k = min(1.0, dt * 14.0)
                        d = norm((cd[0] + (m[0] - cd[0]) * k, 0.0, cd[2] + (m[2] - cd[2]) * k))
                        if length(d) < 0.5:
                            d = m
                    else:
                        d = m
                    fw = self.rig.forward()
                    cap = run * (BACKPEDAL_FACTOR if d[0] * fw[0] + d[2] * fw[2] < -0.35 else 1.0)
                    s = min(cap, s + run / RUN_ACCEL_TIME * dt) if s < cap else max(
                        cap, s - run * ((DASH_SLIDE - 1.0) / SLIDE_SEC if self.slide_t > 0.0 else 4.0) * dt)
                    vx, vz = d[0] * s, d[2] * s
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

        # Decay step_visual_* inside _sync_rig (after sampling visual_position) so climb vaults stay 100% continuous.
        was_grounded = not self.airborne
        prev_y = y
        if st not in (State.DASH, State.MISSILE, State.ULT_TARGET):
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
        # Sub-stepped swept integration prevents tunneling/clipping at any speed (dash, plunge, knockback)
        mag_x = mag_z = 0.0
        if self.magnet_left > 0.0 and st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
            step = min(self.magnet_left, MAGNET_SPEED * dt)            # (30) step in toward the target
            self.magnet_left -= step
            mag_x, mag_z = self.magnet_dir[0] * step, self.magnet_dir[2] * step
        dx, dz = vx * dt + mag_x, vz * dt + mag_z
        horiz = math.hypot(dx, dz)
        steps = max(1, min(12, int(math.ceil(horiz / 0.15))))
        sub_dt = dt / steps
        mag_sub_x, mag_sub_z = mag_x / steps, mag_z / steps
        edge = False
        _n = None
        for _ in range(steps):
            nx_pos = x + vx * sub_dt + mag_sub_x
            nz_pos = z + vz * sub_dt + mag_sub_z
            if abs(nx_pos) > ARENA_HALF or abs(nz_pos) > ARENA_HALF:
                edge = True
            x = max(-ARENA_HALF, min(ARENA_HALF, nx_pos))
            z = max(-ARENA_HALF, min(ARENA_HALF, nz_pos))
            y += vy * sub_dt
            if st == State.MISSILE:
                opp = self.opponent_ref
                near = opp is not None and opp.state != State.DEATH and math.dist(
                    (x, y + 1.0, z), (opp.position[0], opp.position[1] + 1.0, opp.position[2])) < 1.5
                wall = self.terrain is not None and self.terrain.blocks((x, y + 0.9, z))
                flying = self.state_time >= data.MISSILE_MORPH
                low = y <= self.ground + 0.02 and self.state_time > data.MISSILE_MORPH + 0.15
                if (flying and (near or wall or edge or low)) or self.timer <= 0.0:
                    self._missile_boom(x, y, z)                     # crash, or the time runs out (24, 25)
                    return
            if self.terrain is not None:
                x, z, n_sub = self.terrain.resolve(x, y, z)
                if n_sub is not None:
                    _n = n_sub
                    # Project planar velocity along obstacle/cliff tangent for smooth wall sliding
                    vn = vx * n_sub[0] + vz * n_sub[2]
                    if vn < 0.0:
                        vx -= vn * n_sub[0]
                        vz -= vn * n_sub[2]
                    if st == State.DASH:
                        dn = self.dash_dir[0] * n_sub[0] + self.dash_dir[2] * n_sub[2]
                        if dn < 0.0 and abs(dn) < 0.92:
                            tx = self.dash_dir[0] - dn * n_sub[0]
                            tz = self.dash_dir[2] - dn * n_sub[2]
                            tl = math.hypot(tx, tz)
                            if tl > 1e-4:
                                self.dash_dir = (tx / tl, 0.0, tz / tl)
                if self.terrain.is_walkable_slope(x, z):
                    sy = self.terrain.surface_y(x, z)
                    if y < sy:
                        y = sy
        if self.terrain is not None:
            self.ground = self.terrain.ground_y(x, z, max(y, prev_y))
        else:
            self.ground = 0.0
        if st == State.PLUNGE and self.kit.kit == "spear" and (_n is not None or edge):
            self.events.append(("riptide_wall", st, (x, y + 1.0, z)))                    # crash (24)
            d = self.plunge_dir
            self.position, self.velocity = (x, y, z), (-d[0] * 3.0, 3.0, -d[2] * 3.0)
            self.enter(State.AIRBORNE)
            return

        # Ground-hug / slope-snap & smooth step-up onto small objects (<= STEP_UP)
        from ..battle.terrain import STEP_UP
        if was_grounded and vy <= 0.0 and st not in (State.PLUNGE, State.HELI, State.MISSILE):
            if self.ground > y and self.ground - y <= STEP_UP:
                self.step_visual_y += (y - self.ground)
                y, vy = self.ground, 0.0
                self.hover_left = 0.0
            elif y > self.ground and y - self.ground <= SLOPE_SNAP_DOWN:
                y, vy = self.ground, 0.0
                self.hover_left = 0.0
        if y <= self.ground:
            y, vy = self.ground, 0.0
            self.hover_left = 0.0
        self.position = (x, y, z)
        self.velocity = (vx, vy, vz)

    def _missile_boom(self, x: float, y: float, z: float) -> None:
        self.events.append(("missile_boom", State.MISSILE, (x, max(y, self.ground) + 0.8, z)))
        self.position, self.velocity = (x, max(y, self.ground), z), (0.0, 2.0, 0.0)
        self.ult_left = 0.0
        self.enter(State.AIRBORNE)

    def _sync_rig(self, dt: float) -> None:
        x, y, z = self.visual_position
        decay = math.exp(-dt * 14.0)
        self.step_visual_x *= decay
        self.step_visual_y *= decay
        self.step_visual_z *= decay
        if self.airborne and self.hover_left > 0.0:
            y += FLOAT_A * math.sin(FLOAT_W * self.state_time)
        if self.state == State.STUN:                         # stunned pieces shake (19.3)
            t = self.state_time * 60.0
            x += 0.035 * math.sin(t * 1.7)
            z += 0.035 * math.cos(t * 2.3)
        self._body_spin()
        if self.mounted:
            y += data.MOUNT_SEAT * self.rig.scale
            self.gallop += math.hypot(self.velocity[0], self.velocity[2]) * dt
        self.rig.set_transform((x, y, z), self.yaw)
        self.rig.hit_flash = self.hit_flash
        cur_burn = float(getattr(self.rig, "burn_fx", 0.0))
        burn_target = 1.0 if self.burn_t > 0.0 else 0.0
        burn_rate = 14.0 if burn_target > cur_burn else 5.0
        self.rig.burn_fx = cur_burn + (burn_target - cur_burn) * min(1.0, dt * burn_rate)
        self.rig.weapon_target = 0.0 if self.state == State.CLIMB else 1.0
        # Horse ult: vanishes into smoke while dashing (24)
        self.rig.visible = not (self.horse_buff and self.state == State.DASH) and not (
            self.state == State.MISSILE and self.state_time >= data.MISSILE_MORPH * 0.6)   # now a rocket (25)
        self.rig.special_pose = self.state == State.SPECIAL
        cmax = data.BOW_ULT_CHARGE if self.ult_left > 0.0 else CHARGE_MAX
        self.rig.bow_drawn = self.state == State.AIM
        if self.state == State.AIM and self.rig.clip == "Anim_Aim_Enter":
            L = max(1e-3, self.rig.clip_length("Anim_Aim_Enter"))
            self.rig.bow_draw_t = max(0.0, min(1.0, self.rig.clip_time / L))
        else:
            self.rig.bow_draw_t = 1.0 if self.state == State.AIM else 0.0
        self.rig.bow_charge = min(1.0, self.charge / max(1e-3, cmax)) if self.state == State.AIM else 0.0
        self.rig.bow_full_t = self.bow_full_t if self.state == State.AIM else 0.0
        self.rig.bow_ult = self.ult_left > 0.0
        self.rig.bow_aim_target = self.aim_point if self.state in (State.AIM, State.SHOOT) else None
        combo_hip = self.state == State.SHOOT and self.kit.kit == "crossbow" and not self.aimed_shot
        w = self.windows() if combo_hip else ()
        self.rig.bow_combo_step = self.combo_step if combo_hip else -1
        self.rig.bow_combo_nocked = bool(combo_hip and w and self.frame < w[0][0])
        self._locomotion_clip()
        self._leg_layer(dt)
        self._aim_tilt(dt)
        if self.kit.kit == "queen":                   # extending gold blade (22, 23)
            self._dragon_blade(dt)
        self.rig.chain_mode = "whirl" if self.state == State.WHIRL else (
            "swing" if self.state in (State.ATTACK, State.AIR_ATTACK, State.ULT_CAST) else "idle")
        # Diegetic weapon-edge parry/counter glow (replaces text banners!)
        c_glow = min(0.72, self.counter_buff_t * 0.65) if self.counter_buff_t > 0.0 else 0.0
        self.rig.parry_glow = max(self.parry_flash_t * 1.25, c_glow)
        self.rig.parry_color = (1.0, 0.94, 0.72) if self.parry_flash_t > 0.25 else (0.76, 0.96, 1.0)
        ik_ok = (self.terrain is not None and not self.airborne
                 and self.state not in (State.CLIMB, State.DEATH, State.MISSILE, State.PLUNGE, State.HELI, State.DASH))
        self.rig.foot_ik_terrain = self.terrain if ik_ok else None
        self.rig.update_pose(dt)
        self.rig.update_attachments(dt)


    def _aim_tilt(self, dt: float) -> None:
        """Swings follow the look direction (22): while attacking, the upper body pitches
        toward the aim point; for the bow, the torso and bow pitch smoothly while aiming."""
        rig = self.rig
        if self.kit.kit == "crossbow" or self.family == "bow":
            aiming = self.state in (State.AIM, State.SHOOT) and self.aim_point is not None
            if self.aim_point is not None:
                chest_y = self.position[1] + 1.44 * rig.scale
                dx, dz = self.aim_point[0] - self.position[0], self.aim_point[2] - self.position[2]
                want = math.atan2(chest_y - self.aim_point[1], max(0.5, math.hypot(dx, dz)))
                want = max(-0.95, min(0.95, want))
                rig.aim_pitch += (want - rig.aim_pitch) * min(1.0, dt * 16.0)
            k = min(1.0, dt * (14.0 if aiming else 10.0))
            rig.pitch_w += ((1.0 if aiming else 0.0) - rig.pitch_w) * k
            return
        swinging = (self.state in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL, State.ULT_CAST)
                    and self.family in TILT_FAMILIES and self.aim_point is not None)
        target = self.aim_point
        opp = self.opponent_ref
        if opp is not None and opp.state != State.DEATH and self.family in TILT_FAMILIES:
            # Soft lock: an enemy within melee reach in front takes over the swing plane, so
            # a crosshair resting on the floor ahead never makes the blade miss them.
            rel = (opp.position[0] - self.position[0], opp.position[2] - self.position[2])
            d = math.hypot(*rel)
            fw = rig.forward()
            if d < SOFT_LOCK_RANGE * rig.scale and (d < 0.5 or (rel[0] * fw[0] + rel[1] * fw[2]) / d > 0.35):
                target = (opp.position[0], opp.position[1] + 1.1 * opp.rig.scale, opp.position[2])
        if target is not None and self.family in TILT_FAMILIES:     # tracked always: no lag at swing start
            chest_y = self.position[1] + 1.3 * rig.scale
            dx, dz = target[0] - self.position[0], target[2] - self.position[2]
            want = math.atan2(chest_y - target[1], max(0.5, math.hypot(dx, dz)))
            want = max(-AIM_TILT_MAX, min(AIM_TILT_MAX, want))
            rig.aim_pitch += (want - rig.aim_pitch) * min(1.0, dt * 14.0)
        k = min(1.0, dt * 10.0)
        rig.pitch_w += ((1.0 if swinging else 0.0) - rig.pitch_w) * k

    def _leg_layer(self, dt: float) -> None:
        """Attacking while moving on the ground (22): the legs walk / run / backpedal at the
        actual speed under the swinging upper body instead of sliding in the swing stance."""
        rig = self.rig
        s = math.hypot(self.velocity[0], self.velocity[2])
        if self.mounted:                               # rider's legs stay seated whatever the arms do
            rig.leg_clip, rig.leg_speed = "Anim_Air_Idle", 1.0
            rig.leg_w += (1.0 - rig.leg_w) * min(1.0, dt * 12.0)
            return
        aim_entering = self.state == State.AIM and rig.clip == "Anim_Aim_Enter" and not self.airborne and s > 0.35
        on = (((self.state in (State.ATTACK, State.SPECIAL, State.SHOOT) and not self.airborne and s > 1.6)
               or aim_entering)
              and "Anim_Walk" in rig.assets.clips[self.family])
        if on:
            fw = rig.forward()
            along = (self.velocity[0] * fw[0] + self.velocity[2] * fw[2]) / max(s, 1e-4)
            full = max(0.1, RUN_SPEED * self.kit.move)
            # Low, grounded steps (22): always the walk cycle (feet stay near the floor),
            # rate stretched to the attack-move speed; backwards = backpedal.
            rate = max(0.45, min(2.6, s / (WALK_REF * 1.5)))
            clip, speed = "Anim_Walk", (-rate if along < -0.35 else rate)
            if clip != rig.leg_clip:
                # keep the step phase when switching walk <-> run
                old = rig.clip_length(rig.leg_clip)
                ph = (rig.leg_time / old) % 1.0 if old > 0 else 0.0
                rig.leg_clip = clip
                rig.leg_time = ph * rig.clip_length(clip)
            rig.leg_speed = speed
        elif rig.leg_w <= 1e-3 and self.state in (State.RUN,):
            rig.leg_clip, rig.leg_time = rig.clip, rig.clip_time      # start in step with the run
        rig.leg_w += ((1.0 if on else 0.0) - rig.leg_w) * min(1.0, dt * 12.0)

    def _body_spin(self) -> None:
        """Whole-body rotations driven by the state (23): the Dragon's slanted spin and the
        Horse's riptide drill."""
        rig = self.rig
        if self.kit.kit == "queen" and self.state == State.SPECIAL:
            f0, f1 = SPIN_FRAMES
            u = max(0.0, min(1.0, (self.frame - f0) / (f1 - f0)))
            rig.roll = 2.0 * math.pi * u * u * (3.0 - 2.0 * u)
            rig.spin_axis = (0.38, 0.92, -0.10)          # a spin, tilted: momentum into the slash
        elif self.kit.kit == "spear" and self.state == State.PLUNGE:
            rig.roll = self.state_time * 34.0
            rig.spin_axis = (0.0, 0.0, 1.0)              # drill around the spear
        elif self.state == State.MISSILE:
            u = min(1.0, self.state_time / data.MISSILE_MORPH)
            rig.roll = 5.0 * math.pi * u * u              # spins up inside the smoke, then is the rocket (25)
            rig.spin_axis = (0.0, 1.0, 0.0)
        else:
            rig.roll = 0.0

    def _dragon_blade(self, dt: float) -> None:
        """Dragon blade (23): shoots out on the wind-up, then rests extended on the floor for
        a moment and reels in slowly - unless a new attack starts, which takes over at once."""
        rig = self.rig
        target = self._extend_target()
        winding = (self.state in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL) and 0.0 < target < 0.98
                   and self.windows() and self.frame < self.windows()[0][0])
        if target >= 0.98:
            self.ext_hold = data.DRAGON_HOLD
        elif winding:
            self.ext_hold = 0.0
        else:
            self.ext_hold = max(0.0, self.ext_hold - dt)
        want = max(target, 1.0 if self.ext_hold > 0.0 else 0.0)
        if want > rig.extend:
            rig.extend += (want - rig.extend) * min(1.0, dt * 30.0)
        else:
            rate = 14.0 if winding else data.DRAGON_RETRACT
            rig.extend = max(want, rig.extend - rate * dt)
        resting = self.ext_hold > 0.0 and target < 0.98 or (want < rig.extend and not winding)
        rig.ext_droop += ((1.0 if resting else 0.0) - rig.ext_droop) * min(1.0, dt * 6.0)

    def _extend_target(self) -> float:
        """Dragon blade extension over the swing (22): it visibly shoots out during the
        wind-up, holds through the hit, then reels back in plate by plate."""
        if self.state not in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
            return 0.0
        w = self.windows()
        if not w:
            return 0.0
        f = self.frame
        if self.state == State.SPECIAL:
            a, b = SPIN_FRAMES[0], w[-1][1]
        else:
            a, b = w[0][0], w[-1][1]
        sm = lambda e0, e1, x: max(0.0, min(1.0, (x - e0) / (e1 - e0))) ** 2 * (3.0 - 2.0 * max(0.0, min(1.0, (x - e0) / (e1 - e0))))
        return sm(a - 7.0, a + 1.0, f) * (1.0 - sm(b + 1.0, b + 15.0, f))

    def _climb_top(self):
        """Top of the wall being climbed (also works for a remote puppet: nearest box)."""
        x, z = self.position[0], self.position[2]
        if self.climb_box is not None:
            return self.climb_box.top_at(x, z)
        if self.terrain is None:
            return None
        tops = [b.top_at(x, z) for b in self.terrain.boxes if b.contains_xz(x, z, 0.6)]
        return max(tops) if tops else None

    def _locomotion_clip(self) -> None:
        """Walk -> run by actual speed with the gait phase kept, play rate matched to the
        ground speed so feet don't slide; jump switches to the fall at the apex (22)."""
        rig = self.rig
        clips = rig.assets.clips[self.family]
        if self.mounted and self.state in (State.IDLE, State.RUN, State.AIRBORNE, State.DASH):
            if rig.clip != "Anim_Air_Idle":
                rig.play("Anim_Air_Idle")              # seated on the horse (23)
            rig.speed = 1.0
            return
        if self.state == State.CLIMB:
            if rig.clip == "Anim_Climb_Enter" and not rig.clip_done():
                return
            if "Anim_Climb_Top" in clips:
                top = self._climb_top()
                if top is not None:
                    left = top - self.position[1]
                    near = rig.clip == "Anim_Climb_Top"
                    want = "Anim_Climb_Top" if left < CLIMB_TOP_AT * rig.scale + (0.05 if near else -0.05) else "Anim_Climb"
                    if rig.clip != want:
                        sp = rig.speed
                        rig.blend_loop(want) if rig.clip in ("Anim_Climb", "Anim_Climb_Top") else rig.play(want)
                        rig.speed = sp
                    return
            if rig.clip != "Anim_Climb":
                rig.play("Anim_Climb")
            return
        if self.state in (State.IDLE, State.RUN) and rig.clip == "Anim_Climb_Exit":
            if not rig.clip_done():
                return
            if self.state == State.IDLE:
                rig.play("Anim_Idle")
                return
        if self.state == State.RUN and "Anim_Walk" in clips:
            s = math.hypot(self.velocity[0], self.velocity[2])
            full = max(0.1, RUN_SPEED * self.kit.move)
            fw = rig.forward()
            along = (self.velocity[0] * fw[0] + self.velocity[2] * fw[2]) / max(s, 1e-4)
            if along < -0.35:
                # Moving backwards (22): backpedal = the walk cycle played in reverse.
                if rig.clip != "Anim_Walk":
                    rig.blend_loop("Anim_Walk")
                rig.speed = -max(0.45, min(2.4, s / (WALK_REF * 1.6)))
                return
            running = rig.clip == "Anim_Run"
            want = "Anim_Run" if s > full * (WALK_TO_RUN - (0.08 if running else 0.0)) else "Anim_Walk"
            if rig.clip != want:
                rig.blend_loop(want) if rig.clip in ("Anim_Walk", "Anim_Run") else rig.play(want)
            rig.speed = max(0.45, min(2.6, s / (RUN_REF if want == "Anim_Run" else WALK_REF)))
        elif self.state == State.AIRBORNE and rig.clip == "Anim_Jump" and self.velocity[1] < -0.5                 and "Anim_Fall" in clips:
            rig.play("Anim_Fall")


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
            r(f.stun_t), r(f.burn_t), r(f.buff_t), r(f.charge), f.combo_step, r(f.timer), f.blades_left,
            r(f.slow_t), r(f.missile_dir[0]), r(f.missile_dir[1]), r(f.missile_dir[2]),
            r(f.knock_t), r(f.suspend_t), int(f.air_jumps), int(bool(f.air_dash))]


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
                combo=int(g(22, -1.0, -1.0, 8.0)), timer=g(23), blades=int(g(24, 0.0, 0.0, 6.0)),
                slow=g(25), mdir=(g(26, 0.0, -1.0, 1.0), g(27, 0.0, -1.0, 1.0), g(28, 1.0, -1.0, 1.0)),
                knock_t=g(29, 0.0, 0.0, 5.0), suspend_t=g(30, 0.0, 0.0, 10.0),
                air_jumps=int(g(31, 0.0, 0.0, 4.0)), air_dash=bool(int(g(32, 1.0, 0.0, 1.0))))


def unpack_aim(v) -> tuple | None:
    from ..net.protocol import finite
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    y = finite(v[1], -99.0, -99.0, 100.0)
    if y <= -98.0:
        return None
    return (finite(v[0], 0, -60, 60), y, finite(v[2], 0, -60, 60))


def apply_state(f: Fighter, s: dict, force: bool = False) -> None:
    """Force a fighter onto an authoritative state (state machine + clip clock)."""
    if f.state != s["state"] or force:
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
    f.blades_left = s.get("blades", f.blades_left)
    f.slow_t = s.get("slow", f.slow_t)
    f.knock_t = s.get("knock_t", f.knock_t)
    f.suspend_t = s.get("suspend_t", f.suspend_t)
    if "mdir" in s and length(s["mdir"]) > 0.5:
        f.missile_dir = norm(s["mdir"])


def puppet_step(f: Fighter, dt: float, target: dict | None, opponent: "Fighter | None",
                alpha: float = 0.35) -> None:
    """Remote fighter on the client: follow the host's snapshots smoothly and derive
    the animation events the local VFX hooks need."""
    f.events.clear()
    f.opponent_ref = opponent
    if target is not None:
        # The same state started again (a chained combo swing goes ATTACK -> ATTACK with no
        # frame in between): replay it, or the old clip sits on its last frame (25).
        again = (f.state == target["state"] and f.state in ATTACK_STATES
                 and (target.get("combo", f.combo_step) != f.combo_step or target["state_time"] + 0.2 < f.state_time))
        if f.state != target["state"] or again:
            apply_state(f, target, force=again)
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
        if f.terrain is not None:
            f.ground = f.terrain.ground_y(f.position[0], f.position[2], f.position[1])
        else:
            f.ground = 0.0
        if f.position[1] < f.ground:
            f.position = (f.position[0], f.ground, f.position[2])
    elif f.terrain is not None:
        f.ground = f.terrain.ground_y(f.position[0], f.position[2], f.position[1])
    f.hit_flash = max(0.0, f.hit_flash - dt * 5.0)
    if f.state in ATTACK_STATES:
        f._event_windows()
    f._sync_rig(0.0 if frozen else dt)
