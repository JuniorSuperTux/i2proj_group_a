"""Arena duel simulation and its three drivers (CLAUDE.md Section 15).

    DuelSim        both fighters + the round state + the combat engine
    LocalDriver    developer sandbox: you vs the sparring AI, fully local
    HostDriver     network host (Red): authoritative 60 Hz simulation of both
                   fighters; remote fighter driven by the guest's DUEL_IN inputs;
                   DUEL_SNAP at 30 Hz (unreliable), clash / hit events (reliable),
                   200 ms lag-compensated hits, the verdict via link.finish_duel()
    ClientDriver   network guest (Black): predicts its own fighter from local
                   input and reconciles toward the host (delta > 0.05 -> lerp,
                   alpha = 1 - exp(-14 dt), history-shifted); the host's fighter is a smoothed puppet

Guest-owned movement: every DUEL_IN also carries the guest's predicted position and
velocity. While nothing host-side has pushed the guest's fighter (knockbacks, pulls,
forced states), the host adopts that position, so both machines agree by construction
and the guest never gets corrected mid-run or mid-jump. Any host-side shove bumps an
authority epoch; the guest snaps to the host and the host goes back to simulating the
guest from inputs until the guest's packets carry the new epoch and AUTH_HOLD of calm
has passed.

Disconnects (15.4): when the peer goes silent the duel freezes; the guest
re-dials with its resume token; after 10 s the silent side loses the duel if
the board channel is still open, otherwise it loses the game.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from ..combat.engine import CameraShake, CombatEngine
from ..combat.fighter import INPUT_BUFFER
from ..combat.fighter import (Fighter, Intent, State, apply_state, pack_fighter, puppet_step,
                              unpack_fighter)
from ..combat.mathx import add, length, sub
from ..game.pieces import Kind, Side
from ..net import protocol as P
from ..render.characters import CharacterRig
from . import data
from .arena_view import SPAWN_OFFSET
from .state import BattleResult, BattleState, Pickup
from .terrain import Terrain

SIM_HZ = 60.0
SNAP_HZ = 60.0                # LAN: twice the old rate, ~40 KB/s (21.2)
COUNTDOWN_SEC = 2.8
RESULT_SEC = 1.8
STALE_SEC = 0.75              # no packets for this long -> freeze + "waiting"
DISCONNECT_LOSE_SEC = 10.0    # silent this long -> the silent side loses (15.4)
RECONCILE_EPS = 0.05          # SPECS 3.3
RECONCILE_RATE = 14.0         # /s: own-fighter error bleeds off frame-rate independently (21.2)
RECONCILE_SNAP = 1.5          # m: errors this large are applied at once (teleport-size mispredictions)
PUPPET_RATE = 22.0            # /s: remote fighter follows its extrapolated snapshot
ORB_PICKUP_RADIUS = 0.9
PRESS_HOLD = 0.35             # s a guest attack press is retried on the host before it lapses (22)
INPUT_SEND_DT = 1.0 / 60.0    # guest input packets: 60 /s whatever the frame rate (20.12)
FORCED_STATES = {State.RECOIL, State.DEATH, State.STUN}
TRUST_MAX_ERR = 2.0           # m: a guest-reported position further than this from the host sim is refused
AUTH_HOLD = 0.3               # s of no host-side shoves before the guest's movement is trusted again
PICKUP_RADIUS = 1.0
PICKUP_KINDS = ("heal", "boost")
PICKUP_RGB = {"heal": (60, 255, 120), "boost": (60, 150, 255)}


@dataclass
class DuelSetup:
    attacker_kind: Kind
    defender_kind: Kind
    attacker_side: Side
    local_side: Side
    board_xy: tuple[int, int] = (4, 4)
    seed: int = 0
    env: str = "sea"

    def kind_of(self, side: Side) -> Kind:
        return self.attacker_kind if side is self.attacker_side else self.defender_kind


SPAWN = {Side.RED: ((-SPAWN_OFFSET, 0.0, 0.0), math.pi / 2), Side.BLACK: ((SPAWN_OFFSET, 0.0, 0.0), -math.pi / 2)}


class DuelSim:
    def __init__(self, combat_assets, vfx, sound, setup: DuelSetup, authoritative: bool) -> None:
        self.setup = setup
        self.state = BattleState.create(setup.attacker_kind, setup.defender_kind, attacker_side=setup.attacker_side,
                                        local_side=setup.local_side, board_xy=setup.board_xy, seed=setup.seed)
        self.shake = CameraShake()
        self.terrain = Terrain.for_arena(self.state.arena, self.setup.env)
        self.state.terrain = self.terrain
        self.fighters: dict[Side, Fighter] = {}
        for side in (Side.RED, Side.BLACK):
            kind = setup.kind_of(side)
            rig = CharacterRig(combat_assets, kind, side, data.PIECE_KEY[kind])
            pos, yaw = SPAWN[side]
            f = Fighter(rig, kind, position=pos, yaw=yaw)
            f.terrain = self.terrain
            f.enter(State.IDLE)
            f._sync_rig(0.0)
            self.fighters[side] = f
        self.engine = CombatEngine(self.state, self.fighters, vfx, self.shake, sound, authoritative=authoritative,
                                   terrain=self.terrain)
        self.engine.listener = self.fighters[setup.local_side]   # (30) sounds are heard from the local fighter
        self.vfx = vfx

    @property
    def local(self) -> Fighter:
        return self.fighters[self.setup.local_side]

    @property
    def remote(self) -> Fighter:
        return self.fighters[self.setup.local_side.opponent]

    def unload(self) -> None:
        for f in self.fighters.values():
            f.rig.unload()

    def step(self, dt: float, intents: dict[Side, Intent], watch: Optional[Side] = None) -> list[Pickup]:
        """Authoritative step: both fighters, engine, round timer, pickups.

        With `watch`, `self.shoved` tells whether the engine (hits, knockbacks, pulls,
        pins, forced states) moved that fighter this step, i.e. anything its own
        input-driven update did not do."""
        for side, f in self.fighters.items():
            f.update(dt, intents.get(side, Intent()), self.fighters[side.opponent])
        w = self.fighters[watch] if watch is not None else None
        before = (w.position, w.velocity, w.state, w.knock_t) if w is not None else None
        self.engine.update(dt)
        self.shoved = w is not None and (w.position, w.velocity, w.state, w.knock_t) != before
        spawned = self.state.update(dt)
        self._collect_pickups()
        return spawned

    def _collect_pickups(self) -> None:
        """Heal pill: +35 HP. Soda can: damage x1.3 / damage taken x0.7 for 7 s (19.6)."""
        for pk in list(self.state.pickups):
            base_y = self.terrain.floor_y(pk.x, pk.z) if self.terrain is not None else 0.0
            for side, f in self.fighters.items():
                status = self.state.fighters[side]
                near = math.hypot(f.position[0] - pk.x, f.position[2] - pk.z) < PICKUP_RADIUS
                if near and -0.8 <= f.position[1] - base_y < 2.5 and status.alive:
                    self.state.pickups.remove(pk)
                    if pk.kind == "heal":
                        status.heal(data.PILL_HEAL)
                    else:
                        f.buff_t = data.BOOST_SEC
                    self.vfx.pickup(f.position, PICKUP_RGB[pk.kind])
                    self.engine.net_events.append({"e": "orb", "s": int(side), "k": pk.kind})
                    break

    def idle_visuals(self, dt: float) -> None:
        """Keep idle animation / chains alive while frozen (countdown, waiting)."""
        for f in self.fighters.values():
            f.rig.update_pose(dt)
            f.rig.update_attachments(dt)

    # -- snapshots --------------------------------------------------------------------
    def snapshot(self, tick: int, ack: int) -> dict:
        st = self.state
        return {"t": P.T.DUEL_SNAP, "k": tick, "a": ack, "tr": round(st.time_remaining, 3),
                "el": round(st.elapsed, 3),
                "f": [pack_fighter(self.fighters[s]) for s in (Side.RED, Side.BLACK)],
                "hp": [round(st.fighters[s].hp, 2) for s in (Side.RED, Side.BLACK)],
                "u": [round(st.ults[s].points, 1) for s in (Side.RED, Side.BLACK)],
                "o": [[round(o.x, 2), round(o.z, 2), round(o.spawned_at, 2), PICKUP_KINDS.index(o.kind)]
                      for o in st.pickups]}

    def apply_round(self, snap: dict) -> None:
        st = self.state
        st.time_remaining = P.finite(snap.get("tr"), st.time_remaining, 0, 1e4)
        st.elapsed = P.finite(snap.get("el"), st.elapsed, 0, 1e5)
        for i, s in enumerate((Side.RED, Side.BLACK)):
            hp = snap.get("hp")
            if isinstance(hp, list) and len(hp) == 2:
                st.fighters[s].hp = P.finite(hp[i], st.fighters[s].hp, 0, 1e4)
            u = snap.get("u")
            if isinstance(u, list) and len(u) == 2:
                st.ults[s].points = P.finite(u[i], st.ults[s].points, 0, 1e4)
        orbs = snap.get("o")
        if isinstance(orbs, list):
            st.pickups = [Pickup(P.finite(o[0]), P.finite(o[1]), PICKUP_KINDS[int(P.finite(o[3], 0, 0, 1))],
                                 P.finite(o[2])) for o in orbs[:8] if isinstance(o, list) and len(o) == 4]


# ---------------------------------------------------------------------------
# Input bookkeeping
# ---------------------------------------------------------------------------
@dataclass
class PressCounters:
    """Monotonic per-button press counters: lossy unreliable packets cannot drop a press."""
    light: int = 0
    special: int = 0
    heavy: int = 0
    jump: int = 0
    dash: int = 0

    def as_list(self) -> list[int]:
        return [self.light, self.special, self.heavy, self.jump, self.dash]

    def bump(self, it: Intent) -> None:
        self.light += it.light
        self.special += it.special
        self.heavy += it.heavy
        self.jump += it.jump
        self.dash += it.dash


@dataclass
class RemoteInput:
    seq: int = -1
    move: tuple = (0.0, 0.0)
    yaw: Optional[float] = None
    aim: Optional[tuple] = None
    block: bool = False
    held: bool = False
    counters: list = field(default_factory=lambda: [0, 0, 0, 0, 0])
    consumed: list = field(default_factory=lambda: [0, 0, 0, 0, 0])
    pos: Optional[tuple] = None          # guest-predicted position / velocity for seq
    vel: Optional[tuple] = None
    epoch: int = -1                      # authority epoch the guest had applied when it sent seq
    fresh_pos: bool = False              # a new position arrived since the host last used one

    def feed(self, msg: dict) -> bool:
        q = msg.get("q")
        if not isinstance(q, int) or q <= self.seq:
            return False                     # stale / reordered unsequenced packet
        self.seq = q
        m = msg.get("m")
        if isinstance(m, list) and len(m) == 2:
            mx, mz = P.finite(m[0], 0, -1, 1), P.finite(m[1], 0, -1, 1)
            self.move = (mx, mz)
        y = msg.get("y")
        self.yaw = P.finite(y, 0.0, -1e3, 1e3) if isinstance(y, (int, float)) else None
        self.block = bool(msg.get("b"))
        self.held = bool(msg.get("h"))
        a = msg.get("a")
        if isinstance(a, list) and len(a) == 3:
            self.aim = (P.finite(a[0], 0, -60, 60), P.finite(a[1], 0, -5, 60), P.finite(a[2], 0, -60, 60))
        c = msg.get("c")
        if isinstance(c, list) and len(c) == 5 and all(isinstance(v, int) for v in c):
            self.counters = [max(a, b) for a, b in zip(self.counters, c)]
        p, v, e = msg.get("p"), msg.get("v"), msg.get("e")
        if (isinstance(p, list) and len(p) == 3 and isinstance(v, list) and len(v) == 3
                and isinstance(e, int) and all(isinstance(n, (int, float)) for n in p + v)):
            self.pos = (P.finite(p[0], 0, -40, 40), P.finite(p[1], 0, -5, 60), P.finite(p[2], 0, -40, 40))
            self.vel = tuple(P.finite(n, 0, -60, 60) for n in v)
            self.epoch = e
            self.fresh_pos = True
        else:
            self.pos = self.vel = None
        return True

    def take_intent(self) -> Intent:
        fresh = [n - u for n, u in zip(self.counters, self.consumed)]
        self.consumed = list(self.counters)
        return Intent(move=self.move, light=fresh[0] > 0, special=fresh[1] > 0, heavy=fresh[2] > 0,
                      jump=fresh[3] > 0, dash=fresh[4] > 0, block=self.block, face_yaw=self.yaw, aim=self.aim,
                      light_held=self.held)


def _pickup_toast(kind) -> tuple:
    return ("+35 HP", "heal pill") if kind != "boost" else ("BOOST", "damage & defense up 7 s")


def gate(state: BattleState, side: Side, f: Fighter, it: Intent) -> tuple[Intent, dict]:
    """Apply cooldowns / ult cost for `side` (authoritative). Returns (intent, accepted flags).

    A press the fighter could not act on right now (mid-attack, stunned) is refused
    without spending the cooldown. Sword-kit ult halves the cooldowns it starts, and
    a special resets the basic cooldown (CLAUDE.md 17.2 / 17.4)."""
    basic, special, _block, dash = state.side_abilities[side]
    acc = {}
    if f.state == State.MISSILE:                                    # any button = detonate (25), no cooldowns
        it.light = bool(it.light or it.special or it.heavy or it.jump or it.dash)
        it.special = it.heavy = it.dash = False
        return it, acc
    # (30) Input buffer: a press the fighter can't act on yet is kept for INPUT_BUFFER s and
    # fires the first frame it can (cooldown permitting) instead of being dropped.
    pressed = it.light
    if it.light or f.buf_light > 0.0:
        if f.state == State.ULT_TARGET:
            it.light = pressed                                      # drop the nuke (19.5)
            f.buf_light = 0.0
        else:
            # Free, or late in a combo swing (queues the next step, 19.4).
            it.light = (f.free() or f.can_buffer() or f.dash_cancel()) and basic.try_trigger()
            f.buf_light = 0.0 if it.light else (INPUT_BUFFER if pressed else f.buf_light)
            if it.light and f.flying:
                basic.remaining *= 0.35                             # elephant ult: rapid split shots (20.4)
            if it.light and f.piece in data.BASIC_CD_OVERRIDE:
                basic.remaining = min(basic.remaining, data.BASIC_CD_OVERRIDE[f.piece])   # Advisor: snappier (22)
            if it.light and f.blades_left > 0 and f.ult_left > 0.0:
                basic.remaining = min(basic.remaining, 0.22)        # Advisor blades: quick throws (23)
        acc["BASIC"] = it.light
    pressed = it.special
    if it.special or f.buf_special > 0.0:
        it.special = (f.free() or f.dash_cancel() or f.special_cancel()) and special.try_trigger()
        f.buf_special = 0.0 if it.special else (INPUT_BUFFER if pressed else f.buf_special)
        if it.special:
            basic.remaining = 0.0                                   # special resets basic
        acc["SPECIAL"] = it.special
    if it.heavy:
        it.heavy = (f.state not in (State.DEATH, State.STUN, State.ULT_TARGET, State.ULT_CAST)
                    and f.ult_left <= 0.0 and state.ults[side].try_fire())
        acc["ULT"] = it.heavy
    if it.block:
        acc["BLOCK"] = False          # reserved (15.5)
    pressed = it.dash
    if it.dash or f.buf_dash > 0.0:
        if f.airborne:
            # (28) exactly one dash per airtime: free of the cooldown, but it starts it
            it.dash = f.can_dash() and f.air_dash
            if it.dash:
                dash.try_trigger()
        else:
            it.dash = f.can_dash() and dash.try_trigger()
        f.buf_dash = 0.0 if it.dash else (INPUT_BUFFER if pressed else f.buf_dash)
        if it.dash and f.horse_buff:
            dash.remaining *= data.HORSE_BUFF_CD                    # Horse ult: dash cooldown x0.25 (24)
        acc["DASH"] = it.dash
    return it, acc


# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------
class DuelDriver:
    """Phases: connecting -> countdown -> fight -> result -> done."""

    networked = False

    def __init__(self, sim: DuelSim) -> None:
        self.sim = sim
        self.phase = "countdown"
        self.phase_t = 0.0
        self.waiting: Optional[float] = None     # seconds the peer has been silent (overlay)
        self.waiting_text = ""
        self.verdict: Optional[str] = None       # "attacker" | "defender"
        self.verdict_reason = ""
        self.forfeited = False                    # game ended by disconnect
        self.toasts: list[tuple] = []             # (title, sub) for the HUD
        self.accepted: dict = {}                  # local press feedback for the HUD

    def _set_phase(self, phase: str) -> None:
        self.phase, self.phase_t = phase, 0.0

    @property
    def slow(self) -> float:
        """After the verdict the fighters ease to a stop (20.10): 1 -> 0 over 1.4 s."""
        if self.phase not in ("result", "done"):
            return 1.0
        u = min(1.0, self.phase_t / 1.4)
        return 1.0 - u * u * (3.0 - 2.0 * u)

    @property
    def countdown(self) -> float:
        return max(0.0, COUNTDOWN_SEC - self.phase_t) if self.phase == "countdown" else 0.0

    def update(self, dt: float, local: Intent) -> None:
        raise NotImplementedError

    def _drain_feedback(self) -> None:
        for ev in self.sim.engine.net_events:
            if ev.get("e") == "orb" and ev.get("s") == int(self.sim.setup.local_side):
                self.toasts.append(_pickup_toast(ev.get("k")))

    def _result_from_state(self) -> None:
        st = self.sim.state
        if st.result is BattleResult.ATTACKER_WINS:
            self.verdict, self.verdict_reason = "attacker", "the attacker eliminated the defender"
        elif st.result is BattleResult.DEFENDER_WINS:
            self.verdict, self.verdict_reason = "defender", "the defender eliminated the attacker"
        elif st.result is BattleResult.ATTACKER_TIMEOUT:
            self.verdict, self.verdict_reason = "attacker", "time up - the attacker takes the square"


class LocalDriver(DuelDriver):
    """Sandbox: authoritative local sim, the opponent is the sparring AI."""

    def __init__(self, sim: DuelSim, ai=None) -> None:
        super().__init__(sim)
        self.ai = ai
        self.ai_enabled = ai is not None

    def update(self, dt: float, local: Intent) -> None:
        self.phase_t += dt
        sim = self.sim
        if self.phase == "countdown":
            sim.idle_visuals(dt)
            if self.phase_t >= COUNTDOWN_SEC:
                self._set_phase("fight")
            return
        if self.phase == "fight":
            local, self.accepted = gate(sim.state, sim.setup.local_side, sim.local, local)
            remote = Intent()
            if self.ai_enabled and self.ai is not None:
                remote = self.ai.intent(sim.remote, sim.local, dt)
                remote, _ = gate(sim.state, sim.setup.local_side.opponent, sim.remote, remote)
            sim.step(dt, {sim.setup.local_side: local, sim.setup.local_side.opponent: remote})
            self._drain_feedback()
            sim.engine.net_events.clear()
            if sim.state.finished:
                self._result_from_state()
                self._set_phase("result")
            return
        # result: keep animating (death shatter, idle), easing to a stop
        sim.step(dt * self.slow, {})


class HostDriver(DuelDriver):
    networked = True

    def __init__(self, sim: DuelSim, link) -> None:
        super().__init__(sim)
        self.link = link
        self.duel_id = link.duel.duel_id
        self.remote_in = RemoteInput()
        self.tick = 0
        self._snap_acc = 0.0
        self._hold_light = 0.0
        self._hold_special = 0.0
        self._last_rx = time.monotonic()
        self._silent_since: Optional[float] = None
        self.phase = "connecting"
        self._last_ready_kick = time.monotonic()
        self.epoch = 0                    # bumped whenever the host shoves the guest's fighter
        self._calm = AUTH_HOLD            # s since the last shove
        self.trusting = False             # the guest's own movement is being adopted

    def _send(self, msg: dict, reliable: bool) -> None:
        msg["id"] = self.duel_id
        self.link.duel_send(msg, reliable)

    def _inbox(self) -> None:
        for msg in self.link.take_duel_messages():
            t = msg["t"]
            self._last_rx = time.monotonic()
            if t == P.T.DUEL_READY and self.phase == "connecting":
                self._send(P.duel_simple(P.T.DUEL_GO, self.duel_id), True)
                self._set_phase("countdown")
            elif t == P.T.DUEL_IN:
                self.remote_in.feed(msg)

    def _peer_silent(self) -> bool:
        now = time.monotonic()
        silent = self.link.duel_peer_lost_at is not None or now - self._last_rx > STALE_SEC
        if silent:
            if self._silent_since is None:
                self._silent_since = self.link.duel_peer_lost_at or (self._last_rx + STALE_SEC)
            self.waiting = now - self._silent_since
        else:
            self._silent_since = None
            self.waiting = None
        return silent

    def update(self, dt: float, local: Intent) -> None:
        self.link.pump()
        self._inbox()
        self.phase_t += dt
        sim = self.sim
        if self.phase in ("result", "done"):
            sim.step(dt * self.slow, {})
            return
        if self.phase == "connecting":
            sim.idle_visuals(dt)
            # Waiting for DUEL_READY counts as silence too (the guest may never arrive).
            if self._peer_silent() and self.waiting >= DISCONNECT_LOSE_SEC:
                self._disconnect_verdict()
            return
        if self._peer_silent():
            self.waiting_text = "OPPONENT CONNECTION LOST"
            sim.idle_visuals(0.0)
            if self.waiting >= DISCONNECT_LOSE_SEC:
                self._disconnect_verdict()
            return
        if self.phase == "countdown":
            sim.idle_visuals(dt)
            if self.phase_t >= COUNTDOWN_SEC:
                self._set_phase("fight")
            self._maybe_snapshot(dt)
            self.link.flush()
            return
        # fight
        ls, rs = sim.setup.local_side, sim.setup.local_side.opponent
        local, self.accepted = gate(sim.state, ls, sim.local, local)
        remote = self.remote_in.take_intent()
        # The guest's presses reach us a little late: one that lands just before our copy
        # of their fighter can chain is held and retried instead of dropped (22).
        if remote.light:
            self._hold_light = PRESS_HOLD
        elif self._hold_light > 0.0:
            remote.light = True
        if remote.special:
            self._hold_special = PRESS_HOLD
        elif self._hold_special > 0.0:
            remote.special = True
        remote, acc = gate(sim.state, rs, sim.remote, remote)
        if acc.get("BASIC"):
            self._hold_light = 0.0
        if acc.get("SPECIAL"):
            self._hold_special = 0.0
        self._hold_light = max(0.0, self._hold_light - dt)
        self._hold_special = max(0.0, self._hold_special - dt)
        sim.engine.lag_comp[id(sim.remote)] = max(0.0, self.link.ping_ms) / 1000.0
        sim.step(dt, {ls: local, rs: remote}, watch=rs)
        self._adopt_guest_movement(dt)
        self._drain_feedback()
        for ev in sim.engine.net_events:
            self._send({"t": P.T.DUEL_EV, **ev}, True)
        sim.engine.net_events.clear()
        self._maybe_snapshot(dt, force=sim.state.finished)
        if sim.state.finished:
            self._result_from_state()
            self.link.finish_duel(self.verdict == "attacker", self.verdict_reason)
            self._set_phase("result")
        self.link.flush()                                # snapshot + events leave this frame (21.2)

    def _adopt_guest_movement(self, dt: float) -> None:
        """Guest-owned movement (see the module doc)."""
        sim, ri = self.sim, self.remote_in
        f = sim.remote
        if sim.shoved or f.state in FORCED_STATES or f.knock_t > 0.0:
            if self._calm >= AUTH_HOLD:
                self.epoch += 1               # the guest must re-sync before it is trusted again
            self._calm = 0.0
            self.trusting = False
            return
        self._calm += dt
        if self._calm < AUTH_HOLD or ri.pos is None or ri.epoch != self.epoch:
            self.trusting = False
            return
        if ri.fresh_pos:
            ri.fresh_pos = False
            if length(sub(ri.pos, f.position)) > TRUST_MAX_ERR:
                self.trusting = False         # too far off: let the guest reconcile to us first
                return
            f.position, f.velocity = ri.pos, ri.vel
        self.trusting = True

    def _maybe_snapshot(self, dt: float, force: bool = False) -> None:
        self._snap_acc += dt
        if self._snap_acc >= 1.0 / SNAP_HZ or force:
            self._snap_acc = 0.0
            self.tick += 1
            snap = self.sim.snapshot(self.tick, self.remote_in.seq)
            snap["ep"], snap["own"] = self.epoch, int(self.trusting)
            self._send(snap, False)

    def _disconnect_verdict(self) -> None:
        """The guest stayed silent for 10 s: it loses (15.4)."""
        guest = self.sim.setup.local_side.opponent
        attacker_won = guest is not self.sim.setup.attacker_side
        if self.link.board_channel_open:
            self.verdict = "attacker" if attacker_won else "defender"
            self.verdict_reason = "opponent disconnected"
            self.link.finish_duel(attacker_won, "disconnect")
        else:
            self.verdict = "attacker" if attacker_won else "defender"
            self.verdict_reason = "opponent disconnected - battle won"
            self.forfeited = True
            self.link.forfeit_disconnected(guest, f"{guest.label} disconnected during a duel")
        self.waiting = None
        self._set_phase("result")


class ClientDriver(DuelDriver):
    networked = True

    def __init__(self, sim: DuelSim, link) -> None:
        super().__init__(sim)
        self.link = link
        self.duel_id = link.duel.duel_id
        self.phase = "connecting"
        self.seq = 0
        self.counters = PressCounters()
        self._hist: deque = deque(maxlen=120)          # (seq, predicted position)
        self._correction = (0.0, 0.0, 0.0)
        self._remote_target: Optional[dict] = None
        self._last_tick = -1
        self._last_rx = time.monotonic()
        self._silent_since: Optional[float] = None
        self._ready_sent_at = 0.0
        self._in_acc = INPUT_SEND_DT                      # send on the first frame
        self._hb_at = 0.0
        self.epoch = 0                                   # last host authority epoch applied
        self.stats = {"snaps": 0, "trusted": 0, "syncs": 0, "corrected": 0, "corr_m": 0.0}
        self._send_ready()

    def _send(self, msg: dict, reliable: bool) -> None:
        msg["id"] = self.duel_id
        self.link.duel_send(msg, reliable)

    def _send_ready(self) -> None:
        self._ready_sent_at = time.monotonic()
        self._send(P.duel_simple(P.T.DUEL_READY, self.duel_id), True)

    def _inbox(self) -> Optional[dict]:
        latest = None
        for msg in self.link.take_duel_messages():
            t = msg["t"]
            self._last_rx = time.monotonic()
            if t == P.T.DUEL_GO and self.phase == "connecting":
                self._set_phase("countdown")
            elif t == P.T.DUEL_SNAP:
                k = msg.get("k")
                if isinstance(k, int) and k > self._last_tick:
                    self._last_tick = k
                    latest = msg
                    if self.phase == "connecting":
                        self._set_phase("fight")        # resumed mid-duel after a reconnect
            elif t == P.T.DUEL_EV:
                self._on_event(msg)
            elif t == P.T.DUEL_END:
                self.verdict = "attacker" if msg.get("winner") == "attacker" else "defender"
                self.verdict_reason = str(msg.get("reason", ""))[:40].replace("disconnect", "opponent disconnected")
                self._set_phase("result")
        return latest

    def _on_event(self, ev: dict) -> None:
        e = ev.get("e")
        p = ev.get("p")
        point = tuple(P.finite(v) for v in p) if isinstance(p, list) and len(p) == 3 else None
        if e == "clash" and point:
            self.sim.engine.on_clash(point)
            for f in self.sim.fighters.values():
                f.hit_flash = max(f.hit_flash, 0.6)
        elif e == "hit" and point and ev.get("s") in (0, 1):
            eng = self.sim.engine
            mine = Side(ev["s"]) != self.sim.setup.local_side
            if mine and eng._clock - eng.predicted_hit_at < 0.45:
                eng.predicted_hit_at = -9.0              # (30) already shown when our blade connected
            else:
                eng.on_hit(self.sim.fighters[Side(ev["s"])], point, bool(ev.get("b")), bool(ev.get("h")))
            if mine:
                self.sim.local.landed = True             # (28) our hit landed (shells, zones): special may cancel
        elif e == "orb" and ev.get("s") in (0, 1):
            kind = ev.get("k") if ev.get("k") in PICKUP_RGB else "heal"
            self.sim.vfx.pickup(self.sim.fighters[Side(ev["s"])].position, PICKUP_RGB[kind])
            if ev.get("s") == int(self.sim.setup.local_side):
                self.toasts.append(_pickup_toast(kind))
        elif e in ("ent", "mark"):
            self.sim.engine.on_net_event(ev)

    def _peer_silent(self) -> bool:
        now = time.monotonic()
        silent = self.link.duel_peer_lost_at is not None or now - self._last_rx > STALE_SEC
        if silent:
            if self._silent_since is None:
                self._silent_since = self.link.duel_peer_lost_at or (self._last_rx + STALE_SEC)
            self.waiting = now - self._silent_since
        else:
            self._silent_since = None
            self.waiting = None
        return silent

    def update(self, dt: float, local: Intent) -> None:
        self.link.pump()
        snap = self._inbox()
        self.phase_t += dt
        sim = self.sim
        if snap is not None:
            self._apply_snapshot(snap)
        if self.phase in ("result", "done"):
            self._puppets(dt * self.slow)
            sim.engine.update(dt * self.slow)
            return
        if self.phase != "fight":
            self._heartbeat()                            # inputs double as the liveness signal (15.4)
        if self.phase == "connecting":
            sim.idle_visuals(dt)
            if time.monotonic() - self._ready_sent_at > 1.0:
                self._send_ready()                       # keep knocking (reliable, but cheap)
            if self._peer_silent() and self.waiting >= DISCONNECT_LOSE_SEC:
                self._host_lost()
            return
        if self._peer_silent():
            self.waiting_text = "RECONNECTING TO HOST" if self.link.duel_peer_lost_at else "HOST CONNECTION LOST"
            sim.idle_visuals(0.0)
            if self.waiting >= DISCONNECT_LOSE_SEC:
                self._host_lost()
            return
        if self.phase == "countdown":
            sim.idle_visuals(dt)
            if self.phase_t >= COUNTDOWN_SEC:
                self._set_phase("fight")
            return
        # fight: predict the local fighter, puppet the remote one, stream inputs.
        ls = sim.setup.local_side
        local, self.accepted = gate(sim.state, ls, sim.local, local)
        sim.local.update(dt, local, sim.remote)
        self._apply_correction(dt)
        self.counters.bump(local)                        # presses are counted every frame...
        self._in_acc += dt
        if self._in_acc >= INPUT_SEND_DT:                # ...but sent at most 60 times a second (20.12)
            self._in_acc = min(self._in_acc - INPUT_SEND_DT, INPUT_SEND_DT)
            self.seq += 1
            self._hist.append((self.seq, sim.local.position))
            mx, mz = local.move
            me = sim.local
            self._send({"t": P.T.DUEL_IN, "q": self.seq, "m": [round(mx, 3), round(mz, 3)],
                        "y": round(local.face_yaw, 4) if local.face_yaw is not None else None,
                        "c": self.counters.as_list(), "b": bool(local.block), "h": bool(local.light_held),
                        "a": [round(v, 2) for v in local.aim] if local.aim is not None else None,
                        "p": [round(v, 4) for v in me.position], "v": [round(v, 3) for v in me.velocity],
                        "e": self.epoch}, False)
        self.link.flush()                                # the input leaves now, not next frame (21.2)
        self._puppets(dt)
        for side in sim.state.side_abilities:
            for slot in sim.state.side_abilities[side]:
                slot.update(dt)
        sim.engine.update(dt)
        self._drain_feedback()
        sim.engine.net_events.clear()

    def _heartbeat(self) -> None:
        now = time.monotonic()
        if now - self._hb_at < INPUT_SEND_DT:
            return
        self._hb_at = now
        self.seq += 1
        self._send({"t": P.T.DUEL_IN, "q": self.seq, "m": [0.0, 0.0], "y": None,
                    "c": self.counters.as_list(), "b": False}, False)
        self.link.flush()

    def _puppets(self, dt: float) -> None:
        """Remote fighter follows the latest snapshot, extrapolated by its velocity."""
        sim = self.sim
        t = self._remote_target
        if t is not None and t["hitstop"] <= 0.0:
            p, v = t["pos"], t["vel"]
            t["pos"] = (p[0] + v[0] * dt, max(0.0, p[1] + v[1] * dt), p[2] + v[2] * dt)
            t["state_time"] += dt                         # keep the snapshot clock running (25)
        puppet_step(sim.remote, dt, t, sim.local, 1.0 - math.exp(-PUPPET_RATE * dt))
        if self.phase in ("result", "done"):
            puppet_step(sim.local, dt, None, sim.remote)

    def _apply_snapshot(self, snap: dict) -> None:
        sim = self.sim
        sim.apply_round(snap)
        f = snap.get("f")
        if not (isinstance(f, list) and len(f) == 2):
            return
        sides = (Side.RED, Side.BLACK)
        ls = sim.setup.local_side
        mine = unpack_fighter(f[sides.index(ls)])
        theirs = unpack_fighter(f[sides.index(ls.opponent)])
        if theirs is not None:
            self._remote_target = theirs
        if mine is None:
            return
        me = sim.local
        ep = snap.get("ep")
        trusted = bool(snap.get("own"))
        self.stats["snaps"] += 1
        self.stats["trusted"] += trusted
        if isinstance(ep, int) and ep > self.epoch:
            # The host shoved us (knockback, pull, pin...): take its position and velocity
            # and tell it so; it keeps simulating us until our packets carry this epoch.
            self.epoch = ep
            trusted = False
            self.stats["syncs"] += 1
            if mine["state"] != me.state:
                apply_state(me, mine)
            shift = sub(mine["pos"], me.position)
            me.position, me.velocity = mine["pos"], mine["vel"]
            self._shift_history(shift)
            self._correction = (0.0, 0.0, 0.0)
        # Authoritative interrupts (hit recoil, launches, death) always win; any other
        # disagreement that outlives the round trip is a misprediction.
        launched = mine["vel"][1] > 8.0 and not me.airborne
        if mine["state"] != me.state and (mine["state"] in FORCED_STATES or launched or me.state_time > 0.3):
            apply_state(me, mine)
            if not trusted:
                shift = sub(mine["pos"], me.position)
                me.position, me.velocity = mine["pos"], mine["vel"]
                self._shift_history(shift)
                self._correction = (0.0, 0.0, 0.0)
        me.hitstop = max(me.hitstop, mine["hitstop"])
        me.ult_left = mine.get("ult", me.ult_left)
        me.stun_t, me.burn_t, me.buff_t = mine.get("stun_t", 0.0), mine.get("burn_t", 0.0), mine.get("buff_t", 0.0)
        me.hit_flash = max(me.hit_flash, mine["flash"])
        if trusted:
            # The host is following our own movement: nothing to correct (the snapshot
            # may still be a frame of host extrapolation ahead or behind our history).
            self._correction = (0.0, 0.0, 0.0)
            return
        # Positional reconciliation against the prediction made for the acked input.
        ack = snap.get("a")
        predicted = next((p for q, p in self._hist if q == ack), None) if isinstance(ack, int) else None
        if predicted is not None:
            # History entries are shifted by every correction already applied, so this
            # is only the NEW error: no double-correcting, no rubber-band oscillation.
            err = sub(mine["pos"], predicted)
            if length(err) > RECONCILE_SNAP:
                self._apply_step(err)
                self._correction = (0.0, 0.0, 0.0)
            elif length(err) > RECONCILE_EPS:
                self._correction = err
            else:
                self._correction = (0.0, 0.0, 0.0)

    def _shift_history(self, d) -> None:
        if length(d) < 1e-9:
            return
        self._hist = deque(((q, add(p, d)) for q, p in self._hist), maxlen=self._hist.maxlen)

    def _apply_step(self, step) -> None:
        me = self.sim.local
        me.position = add(me.position, step)
        self._shift_history(step)

    def _apply_correction(self, dt: float) -> None:
        c = self._correction
        if length(c) < 1e-4:
            return
        k = 1.0 - math.exp(-RECONCILE_RATE * dt)
        step = tuple(v * k for v in c)
        self.stats["corrected"] += 1
        self.stats["corr_m"] += length(step)
        self._apply_step(step)
        self._correction = tuple(c[i] - step[i] for i in range(3))

    def _host_lost(self) -> None:
        """The host stayed silent for 10 s (15.4)."""
        if self.link.board_channel_open:
            # The board channel still works: the host is alive and owns the verdict.
            self.waiting_text = "WAITING FOR THE HOST VERDICT"
            return
        host = self.sim.setup.local_side.opponent
        attacker_won = host is not self.sim.setup.attacker_side
        self.verdict = "attacker" if attacker_won else "defender"
        self.verdict_reason = "the host disconnected - battle won"
        self.forfeited = True
        self.link.forfeit_disconnected(host, f"{host.label} disconnected during a duel")
        self.waiting = None
        self._set_phase("result")
