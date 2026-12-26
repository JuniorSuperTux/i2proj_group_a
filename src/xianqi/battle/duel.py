"""Arena duel simulation and its three drivers.

    DuelSim        both fighters + the round state + the combat engine
    LocalDriver    developer sandbox: you vs the sparring AI, fully local
    HostDriver     network host: authoritative simulation of both fighters;
                   remote fighter driven by the guest's DUEL_IN inputs +
                   terrain/kinematic-validated guest-owned movement; DUEL_SNAP
                   at 60 Hz (unreliable), clash / hit / shell / entity events
                   (reliable), exact-RTT + interp-delay lag-compensated hits
    ClientDriver   network guest: predicts its own fighter with guest-owned
                   movement, immediate press flush, clean epoch-based shove
                   handover, and an adaptive jitter-buffered Hermite snapshot
                   interpolator for the remote fighter

Guest-owned movement: every DUEL_IN carries the guest's predicted position and
velocity. While nothing host-side has pushed the guest's fighter (knockbacks,
pulls, pins, clashes, forced states), the host validates the report against
arena bounds, terrain, and a speed/RTT kinematic budget, adopts it BEFORE the
combat engine runs (so hitboxes, pickups, and rig transforms agree), and gently
smooths host-side micro-jitter. Any distinct host-side shove (or validation
rejection) bumps an authority epoch and forces an immediate snapshot; the guest
snaps once, clears stale prediction history, and the host simulates from inputs
until the guest acks the epoch and AUTH_HOLD of calm has passed.

Disconnects: when the peer goes silent the duel freezes and both sides keep
sending lightweight keepalives once the transport reconnects (no >STALE_SEC
deadlock); on reconnect the host bumps epoch and re-syncs active entities and
floor marks; after 10 s of silence the silent side loses the duel or game.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from ..combat.engine import CameraShake, CombatEngine
from ..combat.fighter import ARENA_HALF, G, INPUT_BUFFER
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

SNAP_HZ = 60.0                # 60 Hz host snapshots (~35 KB/s)
INTRO_HOLD = 1.6                 # s the fighters' intros get before the 2-1-START count begins
INTRO_CLIP_AT = 1.25             # s into the countdown: the intro clips start moving
COUNTDOWN_SEC = 2.8 + INTRO_HOLD
KO_SLOWMO_SEC = 0.85          # cinematic slow-mo finisher before verdict overlay fades in
RESULT_SEC = 1.8
STALE_SEC = 0.75              # no packets for this long -> freeze + "waiting"
DISCONNECT_LOSE_SEC = 10.0    # silent this long -> the silent side loses
RECONCILE_EPS = 0.05          # m: ignore sub-5cm reconciliation noise
RECONCILE_RATE = 14.0         # /s: own-fighter error bleeds off frame-rate independently
RECONCILE_SNAP = 1.5          # m: errors this large are applied at once
PUPPET_RATE = 28.0            # /s: remote fighter tracks its interpolated snapshot tightly
PRESS_HOLD = 0.35             # s a guest attack press is retried on the host before it lapses
HEAVY_HOLD = 0.25             # s a guest ultimate press is retried before it lapses
INPUT_SEND_DT = 1.0 / 60.0    # steady guest input send rate (60 Hz)
URGENT_SEND_MIN_DT = 0.004    # s minimum spacing when flushing discrete button presses immediately
SILENT_KEEPALIVE_DT = 0.10    # s between host keepalive snapshots while waiting on an open link
FORCED_STATES = {State.RECOIL, State.DEATH, State.STUN}
TRUST_BASE_ERR = 2.5          # m: base tolerance before speed * latency allowance
TRUST_MAX_CAP = 6.5           # m: hard upper cap on kinematic trust tolerance
HOST_VIS_SMOOTH_CAP = 0.25    # m: max host-side visual offset folded into step_visual for micro-jitter
SHOVE_DV_IMPULSE = 2.5        # m/s velocity kick that counts as a distinct shove impulse
SHOVE_DP_IMPULSE = 0.4        # m position shift that counts as a distinct shove impulse
AUTH_HOLD = 0.3               # s of no host-side shoves before the guest's movement is trusted again
INTERP_MIN_SEC = 0.018        # s minimum remote-fighter interpolation delay (~1.1 ticks on LAN)
INTERP_MAX_SEC = 0.095        # s maximum adaptive jitter buffer delay
MAX_EXTRAP_SEC = 0.12         # s cap on gravity-aware extrapolation if snapshots stall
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
    bgm_track: str = ""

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
            rig.use_showcase_clips()                  # signature intro + idle, as on the Fighters page
            pos, yaw = SPAWN[side]
            floor = self.terrain.surface_y(pos[0], pos[2])   # stand on the ground: at y = 0 the knees stay bent
            f = Fighter(rig, kind, position=(pos[0], pos[1] + floor, pos[2]), yaw=yaw)
            f.terrain, f.ground = self.terrain, floor
            f.enter(State.IDLE)
            f._sync_rig(0.0)
            self.fighters[side] = f
        self.engine = CombatEngine(self.state, self.fighters, vfx, self.shake, sound, authoritative=authoritative,
                                   terrain=self.terrain, env=self.setup.env)
        self.engine.listener = self.fighters[setup.local_side]   # (30) sounds are heard from the local fighter
        self.vfx = vfx
        self.shoved = False
        self.shove_impulse = False

    @property
    def local(self) -> Fighter:
        return self.fighters[self.setup.local_side]

    @property
    def remote(self) -> Fighter:
        return self.fighters[self.setup.local_side.opponent]

    def unload(self) -> None:
        for f in self.fighters.values():
            f.rig.unload()

    def step(self, dt: float, intents: dict[Side, Intent], watch: Optional[Side] = None,
             pre_engine=None) -> list[Pickup]:
        """Authoritative step: both fighters, optional pre-engine hook (guest movement
        adoption), engine, round timer, pickups.

        With `watch`:
          - `self.shoved` is True when the engine touched that fighter (knockback,
            pull, pin, stun, clash hitstop, air suspend, death).
          - `self.shove_impulse` is True when that shove is a distinct impulse or
            state override (not just a gentle continuous per-frame pull), meaning
            the host must bump the authority epoch even inside AUTH_HOLD."""
        for side, f in self.fighters.items():
            f.update(dt, intents.get(side, Intent()), self.fighters[side.opponent])
        if pre_engine is not None:
            pre_engine()
        w = self.fighters[watch] if watch is not None else None
        before = (
            (w.position, w.velocity, w.state, w.knock_t, w.suspend_t, w.stun_t,
             w.pending_recoil is not None)
            if w is not None else None
        )
        self.engine.update(dt)
        if w is not None and before is not None:
            after = (w.position, w.velocity, w.state, w.knock_t, w.suspend_t, w.stun_t,
                     w.pending_recoil is not None)
            self.shoved = after != before
            self.shove_impulse = self.shoved and (
                w.state != before[2]
                or w.knock_t > before[3] + 1e-4
                or w.suspend_t > before[4] + 1e-4
                or w.stun_t > before[5] + 1e-4
                or (after[6] and not before[6])
                or length(sub(w.velocity, before[1])) >= SHOVE_DV_IMPULSE
                or length(sub(w.position, before[0])) >= SHOVE_DP_IMPULSE
            )
        else:
            self.shoved = False
            self.shove_impulse = False
        for side, f in self.fighters.items():       # the 5 s ult lock counts from the end of the ult
            if f.ult_left > 0.0:
                self.state.ults[side].lock = data.ULT_LOCK_SEC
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
                "ul": [round(st.ults[s].lock, 2) for s in (Side.RED, Side.BLACK)],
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
            ul = snap.get("ul")
            if isinstance(ul, list) and len(ul) == 2:
                st.ults[s].lock = P.finite(ul[i], st.ults[s].lock, 0, 60)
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
    held: bool = False
    counters: list = field(default_factory=lambda: [0, 0, 0, 0, 0])
    consumed: list = field(default_factory=lambda: [0, 0, 0, 0, 0])
    pos: Optional[tuple] = None          # guest-predicted position / velocity for seq
    vel: Optional[tuple] = None
    epoch: int = -1                      # authority epoch the guest had applied when it sent seq
    fresh_pos: bool = False              # a new position arrived since the host last used one
    snap_ack: int = -1                   # last host snapshot tick echoed by the guest (for RTT)
    fresh_ack: bool = False
    interp_delay: float = 0.0            # guest's current remote-puppet interpolation delay (s)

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
        self.held = bool(msg.get("h"))
        a = msg.get("a")
        if isinstance(a, list) and len(a) == 3:
            self.aim = (P.finite(a[0], 0, -60, 60), P.finite(a[1], 0, -5, 60), P.finite(a[2], 0, -60, 60))
        c = msg.get("c")
        if isinstance(c, list) and len(c) == 5 and all(isinstance(v, int) for v in c):
            self.counters = [max(a, b) for a, b in zip(self.counters, c)]
        e = msg.get("e")
        if isinstance(e, int):
            self.epoch = e
        p, v = msg.get("p"), msg.get("v")
        if (isinstance(p, list) and len(p) == 3 and isinstance(v, list) and len(v) == 3
                and isinstance(e, int) and all(isinstance(n, (int, float)) for n in p + v)):
            self.pos = (P.finite(p[0], 0, -ARENA_HALF, ARENA_HALF),
                        P.finite(p[1], 0, -5, 60),
                        P.finite(p[2], 0, -ARENA_HALF, ARENA_HALF))
            self.vel = tuple(P.finite(n, 0, -60, 60) for n in v)
            self.fresh_pos = True
        sk = msg.get("sk")
        if isinstance(sk, int) and sk > self.snap_ack:
            self.snap_ack = sk
            self.fresh_ack = True
        dl = msg.get("dl")
        if isinstance(dl, (int, float)):
            self.interp_delay = P.finite(dl, self.interp_delay, 0.0, 0.2)
        return True

    def take_intent(self) -> Intent:
        fresh = [n - u for n, u in zip(self.counters, self.consumed)]
        self.consumed = list(self.counters)
        return Intent(move=self.move, light=fresh[0] > 0, special=fresh[1] > 0, heavy=fresh[2] > 0,
                      jump=fresh[3] > 0, dash=fresh[4] > 0, face_yaw=self.yaw, aim=self.aim,
                      light_held=self.held)


class SnapshotBuffer:
    """Adaptive jitter-buffered Hermite interpolator for the remote fighter on the guest.

    Smooths 60 Hz host snapshots onto any display rate (60 / 120 / 144 Hz) and absorbs
    UDP arrival jitter without stutter. If packets stall briefly, falls back to bounded,
    gravity-aware, terrain-clamped extrapolation instead of flying linearly through walls."""

    def __init__(self) -> None:
        self._buf: deque[tuple[float, dict]] = deque(maxlen=32)
        self._render_t: Optional[float] = None
        self._last_ts: Optional[float] = None
        self._last_recv: Optional[float] = None
        self._fallback_ts: float = 0.0
        self.jitter: float = 0.0
        self.delay: float = INTERP_MIN_SEC

    def reset(self) -> None:
        self._buf.clear()
        self._render_t = None
        self._last_ts = None
        self._last_recv = None

    def next_fallback_ts(self) -> float:
        self._fallback_ts += 1.0 / SNAP_HZ
        return self._fallback_ts

    def push(self, host_ts: float, sample: dict, now: float) -> None:
        if self._last_ts is not None and host_ts <= self._last_ts:
            return
        if self._last_ts is not None and self._last_recv is not None:
            dt_host = host_ts - self._last_ts
            dt_local = now - self._last_recv
            if 0.0 < dt_host < 0.5 and 0.0 <= dt_local < 0.5:
                transit_diff = abs(dt_local - dt_host)
                self.jitter += (transit_diff - self.jitter) * 0.125
                self.delay = max(INTERP_MIN_SEC, min(INTERP_MAX_SEC, (1.0 / SNAP_HZ) * 1.1 + 2.5 * self.jitter))
        self._last_ts = host_ts
        self._last_recv = now
        self._buf.append((host_ts, sample))
        if self._render_t is None:
            self._render_t = host_ts - self.delay

    def sample(self, dt: float, terrain=None) -> Optional[dict]:
        if not self._buf:
            return None
        latest_ts, latest = self._buf[-1]
        if self._render_t is None:
            self._render_t = latest_ts - self.delay
        self._render_t += dt
        want = latest_ts - self.delay
        err = want - self._render_t
        if err > 0.18 or (err < -0.18 and self._render_t <= latest_ts):
            # Render clock fell far behind (or host clock jumped backward on reset): snap.
            self._render_t = want
        elif self._render_t <= latest_ts:
            # Smoothly track latest_ts - delay while inside the buffered window.
            self._render_t += err * min(1.0, dt * 6.0)
        else:
            # Buffer ran dry: allow bounded extrapolation up to MAX_EXTRAP_SEC past latest_ts.
            self._render_t = min(self._render_t, latest_ts + MAX_EXTRAP_SEC)

        t = self._render_t
        # Drop snapshots older than the bracket we need.
        while len(self._buf) >= 3 and self._buf[1][0] <= t:
            self._buf.popleft()

        if len(self._buf) == 1 or t <= self._buf[0][0]:
            if t > latest_ts:
                return self._extrapolate(latest, t - latest_ts, terrain)
            return dict(self._buf[0][1])

        # Find bracketing snapshots [s0, s1] around render time t.
        for i in range(len(self._buf) - 1):
            t0, d0 = self._buf[i]
            t1, d1 = self._buf[i + 1]
            if t0 <= t <= t1:
                return self._interpolate(t0, d0, t1, d1, t, terrain)

        # Render clock ran past the newest snapshot: short gravity-aware extrapolation.
        return self._extrapolate(latest, t - latest_ts, terrain)

    @staticmethod
    def _lerp_angle(a: float, b: float, u: float) -> float:
        d = (b - a + math.pi) % (2.0 * math.pi) - math.pi
        return a + d * u

    @classmethod
    def _interpolate(cls, t0: float, d0: dict, t1: float, d1: dict, t: float, terrain) -> dict:
        span = max(1e-5, t1 - t0)
        u = max(0.0, min(1.0, (t - t0) / span))
        p0, p1 = d0["pos"], d1["pos"]
        v0, v1 = d0["vel"], d1["vel"]
        dist = length(sub(p1, p0))
        if dist > 4.0:
            pos = p1
            vel = v1
        else:
            no_hermite = (
                dist > 2.0 or span > 0.15
                or d0["state"] in (State.DEATH, State.STUN, State.CLIMB)
                or d1["state"] in (State.DEATH, State.STUN, State.CLIMB)
                or (v0[0] * v1[0] + v0[1] * v1[1] + v0[2] * v1[2]) < -0.5
            )
            if no_hermite:
                pos = tuple(p0[i] + (p1[i] - p0[i]) * u for i in range(3))
            else:
                u2 = u * u
                u3 = u2 * u
                h00 = 2.0 * u3 - 3.0 * u2 + 1.0
                h10 = u3 - 2.0 * u2 + u
                h01 = -2.0 * u3 + 3.0 * u2
                h11 = u3 - u2
                pos = tuple(
                    h00 * p0[i] + h10 * span * v0[i] + h01 * p1[i] + h11 * span * v1[i]
                    for i in range(3)
                )
            x = max(-ARENA_HALF, min(ARENA_HALF, pos[0]))
            z = max(-ARENA_HALF, min(ARENA_HALF, pos[2]))
            floor_y = terrain.ground_y(x, z, max(p0[1], p1[1])) if terrain is not None else 0.0
            y = max(floor_y, pos[1])
            pos = (x, y, z)
            vel = tuple(v0[i] + (v1[i] - v0[i]) * u for i in range(3))

        out = dict(d1)
        out["pos"] = pos
        out["vel"] = vel
        out["yaw"] = cls._lerp_angle(d0["yaw"], d1["yaw"], u)
        if d0.get("aim") is not None and d1.get("aim") is not None:
            a0, a1 = d0["aim"], d1["aim"]
            out["aim"] = tuple(a0[i] + (a1[i] - a0[i]) * u for i in range(3))
        if d0["state"] == d1["state"] and d1["state_time"] >= d0["state_time"]:
            out["state_time"] = d0["state_time"] + (d1["state_time"] - d0["state_time"]) * u
            if d1["clip_time"] >= d0["clip_time"]:
                out["clip_time"] = d0["clip_time"] + (d1["clip_time"] - d0["clip_time"]) * u
        return out

    @staticmethod
    def _extrapolate(d: dict, extra: float, terrain) -> dict:
        out = dict(d)
        ex = max(0.0, min(MAX_EXTRAP_SEC, extra))
        if ex <= 1e-5 or d["hitstop"] > 0.0 or d["state"] in (State.DEATH, State.STUN, State.CLIMB, State.ULT_TARGET):
            return out
        p, v = d["pos"], d["vel"]
        # Gentle velocity decay as extrapolation approaches its cap prevents wall overshoot.
        damp_ex = ex * (1.0 - 0.25 * (ex / MAX_EXTRAP_SEC))
        x = max(-ARENA_HALF, min(ARENA_HALF, p[0] + v[0] * damp_ex))
        z = max(-ARENA_HALF, min(ARENA_HALF, p[2] + v[2] * damp_ex))
        g_y = terrain.ground_y(x, z, p[1]) if terrain is not None else 0.0
        airborne = p[1] > g_y + 0.05 or v[1] > 0.1
        if airborne and d.get("suspend_t", 0.0) <= 0.0:
            y = p[1] + v[1] * ex - 0.5 * G * ex * ex
            vy = v[1] - G * ex
            if y <= g_y:
                y, vy = g_y, 0.0
        else:
            y = max(g_y, p[1])
            vy = 0.0 if y <= g_y + 1e-3 else v[1]
        out["pos"] = (x, y, z)
        out["vel"] = (v[0], vy, v[2])
        out["state_time"] = d["state_time"] + ex
        return out


def _pickup_toast(kind) -> tuple:
    return ("+35 HP", "heal pill") if kind != "boost" else ("BOOST", "damage & defense up 7 s")


def gate(state: BattleState, side: Side, f: Fighter, it: Intent) -> tuple[Intent, dict]:
    """Apply cooldowns / ult cost for `side` (authoritative). Returns (intent, accepted flags).

    A press the fighter could not act on right now (mid-attack, stunned) is refused
    without spending the cooldown. Sword-kit ult halves the cooldowns it starts, and
    a special resets the basic cooldown (CLAUDE.md 17.2 / 17.4)."""
    basic, special, dash = state.side_abilities[side]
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
            if it.light:
                basic.remaining = min(basic.remaining, data.COOLDOWN_BASIC / f.kit.atk_speed)
            if it.light and f.blades_left > 0 and f.ult_left > 0.0:
                basic.remaining = min(basic.remaining, 0.22)        # Advisor blades: quick throws (23)
        acc["BASIC"] = it.light
    pressed = it.special
    if it.special or f.buf_special > 0.0:
        it.special = (f.free() or f.dash_cancel() or f.special_cancel()) and special.try_trigger()
        f.buf_special = 0.0 if it.special else (INPUT_BUFFER if pressed else f.buf_special)
        if it.special:
            if f.piece in data.SPECIAL_CD_OVERRIDE:
                special.remaining = min(special.remaining, data.SPECIAL_CD_OVERRIDE[f.piece])
            basic.remaining = 0.0                                   # special resets basic
        acc["SPECIAL"] = it.special
    if it.heavy:
        it.heavy = (f.state not in (State.DEATH, State.STUN, State.ULT_TARGET, State.ULT_CAST)
                    and f.ult_left <= 0.0 and state.ults[side].try_fire())
        acc["ULT"] = it.heavy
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
        """Cinematic K.O. slow-mo finisher: drops to 0.16x for ~1.05 s on the final blow,
        then eases gracefully to 0 so the gel shatter and sparks breathe in slow motion."""
        if self.phase not in ("result", "done"):
            return 1.0
        if self.phase_t < KO_SLOWMO_SEC:
            # Brief 60 ms impact freeze right at K.O., then silky 0.16x slow motion
            if self.phase_t < 0.06:
                return 0.03
            return 0.16
        u = min(1.0, (self.phase_t - KO_SLOWMO_SEC) / 1.15)
        return 0.16 * (1.0 - u * u * (3.0 - 2.0 * u))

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
        self.sim_time = 0.0               # monotonic host duel clock sent in DUEL_SNAP ("ts")
        self._snap_acc = 0.0
        self._hold_light = 0.0
        self._hold_special = 0.0
        self._hold_heavy = 0.0
        self._last_rx = time.monotonic()
        self._silent_since: Optional[float] = None
        self._silent_snap_at = 0.0
        self.phase = "connecting"
        self.epoch = 0                    # bumped whenever the host shoves / overrides the guest's fighter
        self._calm = AUTH_HOLD            # s since the last shove
        self.trusting = False             # the guest's own movement is being adopted
        self._force_snap = False
        self._last_adopted_pos: Optional[tuple] = None
        self._last_adopted_t: float = 0.0
        self._snap_sent_at: dict[int, float] = {}   # tick -> monotonic send time for exact RTT
        self.rtt_s: float = 0.0           # EWMA application-level RTT (s)

    @property
    def rtt_ms(self) -> int:
        if self.rtt_s > 0.0:
            return int(round(self.rtt_s * 1000.0))
        return self.link.ping_ms

    def _send(self, msg: dict, reliable: bool) -> None:
        msg["id"] = self.duel_id
        self.link.duel_send(msg, reliable)

    def _inbox(self) -> None:
        now = time.monotonic()
        for msg in self.link.take_duel_messages():
            t = msg["t"]
            self._last_rx = now
            if t == P.T.DUEL_READY and self.phase == "connecting":
                self._send(P.duel_simple(P.T.DUEL_GO, self.duel_id), True)
                self._set_phase("countdown")
            elif t == P.T.DUEL_IN:
                if self.remote_in.feed(msg) and self.remote_in.fresh_ack:
                    self.remote_in.fresh_ack = False
                    sent_at = self._snap_sent_at.get(self.remote_in.snap_ack)
                    if sent_at is not None:
                        sample = now - sent_at
                        if 0.0 <= sample < 1.0:
                            self.rtt_s = sample if self.rtt_s <= 0.0 else (self.rtt_s * 0.8 + sample * 0.2)

    def _handle_reconnect(self) -> None:
        if not getattr(self.link, "duel_reconnected", False):
            return
        self.link.duel_reconnected = False
        self._last_rx = time.monotonic()
        self._silent_since = None
        self.waiting = None
        self.epoch += 1
        self._calm = 0.0
        self.trusting = False
        self._last_adopted_pos = None
        self._send({"t": P.T.DUEL_EV, **self.sim.engine.export_net_state()}, True)
        self._maybe_snapshot(0.0, force=True)
        self.link.flush()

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
        self._handle_reconnect()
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
            # If the transport link is open (e.g. guest just reconnected after >STALE_SEC),
            # keep sending keepalive snapshots so both sides unfreeze cleanly without deadlocking.
            now = time.monotonic()
            if self.link.board_channel_open and now - self._silent_snap_at >= SILENT_KEEPALIVE_DT:
                self._silent_snap_at = now
                self._maybe_snapshot(0.0, force=True)
                self.link.flush()
            if self.waiting >= DISCONNECT_LOSE_SEC:
                self._disconnect_verdict()
            return
        self.sim_time += dt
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
        # Never carry a stale held basic press into Cannon nuke targeting or Chariot missile detonate.
        if sim.remote.state in (State.ULT_TARGET, State.MISSILE):
            self._hold_light = 0.0
        # The guest's presses reach us a little late: one that lands just before our copy
        # of their fighter can chain is held and retried instead of dropped.
        if remote.light:
            self._hold_light = PRESS_HOLD
        elif self._hold_light > 0.0:
            remote.light = True
        if remote.special:
            self._hold_special = PRESS_HOLD
        elif self._hold_special > 0.0:
            remote.special = True
        if remote.heavy:
            self._hold_heavy = HEAVY_HOLD
        elif self._hold_heavy > 0.0:
            remote.heavy = True
        remote, acc = gate(sim.state, rs, sim.remote, remote)
        if acc.get("BASIC"):
            self._hold_light = 0.0
        if acc.get("SPECIAL"):
            self._hold_special = 0.0
        if acc.get("ULT"):
            self._hold_heavy = 0.0
        self._hold_light = max(0.0, self._hold_light - dt)
        self._hold_special = max(0.0, self._hold_special - dt)
        self._hold_heavy = max(0.0, self._hold_heavy - dt)
        rtt = self.rtt_s if self.rtt_s > 0.0 else max(0.0, self.link.ping_ms) / 1000.0
        sim.engine.lag_comp[id(sim.remote)] = rtt + self.remote_in.interp_delay
        self._force_snap = False
        # Adopt guest-owned movement AFTER fighter update and BEFORE engine.update / pickups
        # so weapon OBBs, hurt spheres, pickups, and rendered rig matrices all see the true position.
        sim.step(dt, {ls: local, rs: remote}, watch=rs,
                 pre_engine=lambda: self._adopt_guest_movement(dt))
        self._on_post_step()
        self._drain_feedback()
        for ev in sim.engine.net_events:
            self._send({"t": P.T.DUEL_EV, **ev}, True)
        sim.engine.net_events.clear()
        self._maybe_snapshot(dt, force=sim.state.finished or self._force_snap)
        if sim.state.finished:
            self._result_from_state()
            self.link.finish_duel(self.verdict == "attacker", self.verdict_reason)
            self._set_phase("result")
        self.link.flush()                                # snapshot + events leave this frame (21.2)

    @staticmethod
    def _max_guest_speed(f: Fighter) -> float:
        if f.state == State.DASH:
            return 34.0
        if f.state == State.MISSILE:
            return max(34.0, data.MISSILE_SPEED + 4.0)
        if f.state == State.PLUNGE:
            return 24.0
        if f.state in (State.AIRBORNE, State.AIR_ATTACK):
            return 18.0
        return 12.0

    def _validate_guest_pos(self, pos: tuple, f: Fighter) -> tuple:
        x = max(-ARENA_HALF, min(ARENA_HALF, pos[0]))
        y = pos[1]
        z = max(-ARENA_HALF, min(ARENA_HALF, pos[2]))
        terrain = self.sim.terrain
        if terrain is not None:
            x, z, _ = terrain.resolve(x, y, z)
            x = max(-ARENA_HALF, min(ARENA_HALF, x))
            z = max(-ARENA_HALF, min(ARENA_HALF, z))
            if f.state == State.CLIMB:
                y = max(terrain.surface_y(x, z), y)
            else:
                g_y = terrain.ground_y(x, z, max(y, f.position[1]))
                y = max(g_y, y)
        else:
            y = max(0.0, y)
        return (x, y, z)

    def _adopt_guest_movement(self, dt: float) -> None:
        """Validate and adopt guest-owned movement before the combat engine runs."""
        sim, ri = self.sim, self.remote_in
        f = sim.remote
        if f.state in FORCED_STATES or f.knock_t > 0.0 or f.pending_recoil is not None:
            if self._calm >= AUTH_HOLD:
                self.epoch += 1               # the guest must re-sync before it is trusted again
                self._force_snap = True
            self._calm = 0.0
            self.trusting = False
            self._last_adopted_pos = None
            return
        self._calm += dt
        if self._calm < AUTH_HOLD or ri.pos is None or ri.epoch != self.epoch:
            self.trusting = False
            return
        if ri.fresh_pos:
            ri.fresh_pos = False
            cand = self._validate_guest_pos(ri.pos, f)
            max_spd = self._max_guest_speed(f)
            rtt = self.rtt_s if self.rtt_s > 0.0 else max(0.0, self.link.ping_ms) / 1000.0
            err_budget = min(TRUST_MAX_CAP, TRUST_BASE_ERR + max_spd * (0.5 * rtt + 0.06))
            now = time.monotonic()
            bad = length(sub(cand, f.position)) > err_budget
            if not bad and self._last_adopted_pos is not None:
                elapsed = max(dt, min(0.5, now - self._last_adopted_t))
                step_budget = min(TRUST_MAX_CAP, TRUST_BASE_ERR + max_spd * (elapsed + 0.06))
                if length(sub(cand, self._last_adopted_pos)) > step_budget:
                    bad = True
            if bad:
                # Too far off (severe desync or invalid teleport): bump epoch so the guest
                # cleanly snaps back once instead of fighting in a rubberband loop.
                self.epoch += 1
                self._calm = 0.0
                self.trusting = False
                self._last_adopted_pos = None
                self._force_snap = True
                return
            old_pos = f.position
            delta = sub(old_pos, cand)
            dlen = length(delta)
            if 1e-3 < dlen < 1.5 and f.state != State.CLIMB:
                # Fold tiny inter-packet micro-jitter into step_visual so the guest glides
                # smoothly on the host's screen (even at 144 Hz) while hitboxes stay exact.
                cap = HOST_VIS_SMOOTH_CAP
                f.step_visual_x = max(-0.35, min(0.35, f.step_visual_x + max(-cap, min(cap, delta[0]))))
                f.step_visual_y = max(-0.35, min(0.35, f.step_visual_y + max(-cap, min(cap, delta[1]))))
                f.step_visual_z = max(-0.35, min(0.35, f.step_visual_z + max(-cap, min(cap, delta[2]))))
            f.position, f.velocity = cand, ri.vel
            if sim.terrain is not None:
                f.ground = sim.terrain.ground_y(cand[0], cand[2], cand[1])
            else:
                f.ground = 0.0
            f._sync_rig(0.0)
            self._last_adopted_pos = cand
            self._last_adopted_t = now
        self.trusting = True

    def _on_post_step(self) -> None:
        """React to host-side shoves applied by CombatEngine this step."""
        sim = self.sim
        if sim.shoved:
            if sim.shove_impulse or self._calm >= AUTH_HOLD:
                self.epoch += 1
            self._calm = 0.0
            self.trusting = False
            self._last_adopted_pos = None
            if sim.shove_impulse:
                self._force_snap = True

    def _maybe_snapshot(self, dt: float, force: bool = False) -> None:
        self._snap_acc += dt
        step = 1.0 / SNAP_HZ
        if self._snap_acc >= step or force:
            self._snap_acc = 0.0 if force else min(self._snap_acc - step, step)
            self.tick += 1
            self._snap_sent_at[self.tick] = time.monotonic()
            if len(self._snap_sent_at) > 120:
                oldest = self.tick - 120
                for k in [k for k in self._snap_sent_at if k <= oldest]:
                    del self._snap_sent_at[k]
            snap = self.sim.snapshot(self.tick, self.remote_in.seq)
            snap["ts"] = round(self.sim_time, 4)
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
        self._sent_at: dict[int, float] = {}           # seq -> monotonic send time (for RTT)
        self._correction = (0.0, 0.0, 0.0)
        self._interp = SnapshotBuffer()
        self._last_tick = -1
        self._last_rx = time.monotonic()
        self._silent_since: Optional[float] = None
        self._was_silent = False
        self._ready_sent_at = 0.0
        self._in_acc = INPUT_SEND_DT                   # send on the first frame
        self._last_send_t = 0.0
        self._prev_move_active = False
        self._prev_held = False
        self._hb_at = 0.0
        self.epoch = 0                                 # last host authority epoch applied
        self._epoch_seq = 0                            # seq at the last epoch snap
        self.rtt_s: float = 0.0
        self.stats = {"snaps": 0, "trusted": 0, "syncs": 0, "corrected": 0, "corr_m": 0.0}
        self._send_ready()

    @property
    def rtt_ms(self) -> int:
        if self.rtt_s > 0.0:
            return int(round(self.rtt_s * 1000.0))
        return self.link.ping_ms

    @property
    def jitter_ms(self) -> float:
        return round(self._interp.jitter * 1000.0, 1)

    def _send(self, msg: dict, reliable: bool) -> None:
        msg["id"] = self.duel_id
        self.link.duel_send(msg, reliable)

    def _send_ready(self) -> None:
        self._ready_sent_at = time.monotonic()
        self._send(P.duel_simple(P.T.DUEL_READY, self.duel_id), True)
        self.link.flush()

    def _inbox(self) -> list[dict]:
        snaps: list[dict] = []
        now = time.monotonic()
        for msg in self.link.take_duel_messages():
            t = msg["t"]
            self._last_rx = now
            if t == P.T.DUEL_GO and self.phase == "connecting":
                self._set_phase("countdown")
            elif t == P.T.DUEL_SNAP:
                k = msg.get("k")
                if isinstance(k, int) and k > self._last_tick:
                    self._last_tick = k
                    snaps.append(msg)
                    if self.phase == "connecting":
                        self._set_phase("fight")        # resumed mid-duel after a reconnect
            elif t == P.T.DUEL_EV:
                self._on_event(msg)
            elif t == P.T.DUEL_END:
                self.verdict = "attacker" if msg.get("winner") == "attacker" else "defender"
                self.verdict_reason = str(msg.get("reason", ""))[:40].replace("disconnect", "opponent disconnected")
                self._set_phase("result")
        return snaps

    def _on_event(self, ev: dict) -> None:
        e = ev.get("e")
        p = ev.get("p")
        point = tuple(P.finite(v) for v in p) if isinstance(p, list) and len(p) == 3 else None
        if e == "clash" and point:
            w_side = ev.get("w", -1)
            self.sim.engine.on_clash(point, winner_side=w_side if w_side in (-1, 0, 1) else -1)
            for f in self.sim.fighters.values():
                f.hit_flash = max(f.hit_flash, 0.75)
        elif e == "hit" and point and ev.get("s") in (0, 1):
            eng = self.sim.engine
            mine = Side(ev["s"]) != self.sim.setup.local_side
            dmg_val = float(ev.get("d", 0.0))
            crit = bool(ev.get("cr", False))
            if mine and eng._clock - eng.predicted_hit_at < 0.45:
                eng.predicted_hit_at = -9.0              # (30) already shown when our blade connected
                if dmg_val > 0.0:
                    eng.record_damage_number(point, dmg_val, bool(ev.get("h")), crit=crit, side=ev["s"])
            else:
                eng.on_hit(self.sim.fighters[Side(ev["s"])], point, bool(ev.get("h")),
                           amount=dmg_val, crit=crit)
            if mine:
                self.sim.local.landed = True             # (28) our hit landed (shells, zones): special may cancel
        elif e == "orb" and ev.get("s") in (0, 1):
            kind = ev.get("k") if ev.get("k") in PICKUP_RGB else "heal"
            self.sim.vfx.pickup(self.sim.fighters[Side(ev["s"])].position, PICKUP_RGB[kind])
            if ev.get("s") == int(self.sim.setup.local_side):
                self.toasts.append(_pickup_toast(kind))
        elif e in ("ent", "mark", "ent_sync", "shell"):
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
        snaps = self._inbox()
        self.phase_t += dt
        sim = self.sim
        if snaps:
            # Feed intermediate remote snapshots into the interpolator so bursty delivery stays smooth.
            now = time.monotonic()
            for s in snaps[:-1]:
                self._push_remote_only(s, now)
            self._apply_snapshot(snaps[-1])
        if self.phase in ("result", "done"):
            self._puppets(dt * self.slow)
            sim.engine.update(dt * self.slow)
            return
        if self.phase != "fight":
            self._heartbeat()                            # inputs double as the liveness signal
        if self.phase == "connecting":
            sim.idle_visuals(dt)
            if time.monotonic() - self._ready_sent_at > 1.0:
                self._send_ready()                       # keep knocking (reliable, but cheap)
            if self._peer_silent() and self.waiting >= DISCONNECT_LOSE_SEC:
                self._host_lost()
            return
        if self._peer_silent():
            self._was_silent = True
            self.waiting_text = "RECONNECTING TO HOST" if self.link.duel_peer_lost_at else "HOST CONNECTION LOST"
            sim.idle_visuals(0.0)
            # Keep sending heartbeats even during "fight" so that once ENet reconnects after
            # >STALE_SEC, the host immediately receives traffic and unfreezes (no deadlock).
            self._heartbeat()
            if self.waiting >= DISCONNECT_LOSE_SEC:
                self._host_lost()
            return
        if self._was_silent:
            self._was_silent = False
            self._interp.reset()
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
        mx, mz = local.move
        moving = (mx * mx + mz * mz) > 0.01
        held = bool(local.light_held)
        urgent = bool(
            local.light or local.special or local.heavy or local.jump or local.dash
            or held != self._prev_held or moving != self._prev_move_active
        )
        self._prev_move_active = moving
        self._prev_held = held
        now = time.monotonic()
        due = self._in_acc >= INPUT_SEND_DT
        if due or (urgent and now - self._last_send_t >= URGENT_SEND_MIN_DT):
            self._in_acc = min(self._in_acc - INPUT_SEND_DT, INPUT_SEND_DT) if due else 0.0
            self._last_send_t = now
            self.seq += 1
            self._hist.append((self.seq, sim.local.position))
            self._sent_at[self.seq] = now
            if len(self._sent_at) > 120:
                oldest = self.seq - 120
                for q in [q for q in self._sent_at if q <= oldest]:
                    del self._sent_at[q]
            me = sim.local
            self._send({"t": P.T.DUEL_IN, "q": self.seq, "m": [round(mx, 3), round(mz, 3)],
                        "y": round(local.face_yaw, 4) if local.face_yaw is not None else None,
                        "c": self.counters.as_list(), "h": held,
                        "a": [round(v, 2) for v in local.aim] if local.aim is not None else None,
                        "p": [round(v, 4) for v in me.position], "v": [round(v, 3) for v in me.velocity],
                        "e": self.epoch, "sk": self._last_tick, "dl": round(self._interp.delay, 3)}, False)
        self.link.flush()                                # the input leaves now, not next frame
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
                    "c": self.counters.as_list(), "e": self.epoch,
                    "sk": self._last_tick}, False)
        self.link.flush()

    def _puppets(self, dt: float) -> None:
        """Remote fighter follows the jitter-buffered Hermite-interpolated snapshot stream."""
        sim = self.sim
        t = self._interp.sample(dt, terrain=sim.terrain)
        puppet_step(sim.remote, dt, t, sim.local, 1.0 - math.exp(-PUPPET_RATE * dt))
        if self.phase in ("result", "done"):
            puppet_step(sim.local, dt, None, sim.remote)

    def _snap_ts(self, snap: dict) -> float:
        ts = snap.get("ts")
        if isinstance(ts, (int, float)):
            return P.finite(ts, 0.0, 0.0, 1e6)
        el = snap.get("el")
        if isinstance(el, (int, float)) and el > 0.0:
            return P.finite(el, 0.0, 0.0, 1e6)
        return self._interp.next_fallback_ts()

    def _push_remote_only(self, snap: dict, now: float) -> None:
        f = snap.get("f")
        if not (isinstance(f, list) and len(f) == 2):
            return
        sides = (Side.RED, Side.BLACK)
        theirs = unpack_fighter(f[sides.index(self.sim.setup.local_side.opponent)])
        if theirs is not None:
            self._interp.push(self._snap_ts(snap), theirs, now)

    def _apply_snapshot(self, snap: dict) -> None:
        sim = self.sim
        now = time.monotonic()
        sim.apply_round(snap)
        ack = snap.get("a")
        if isinstance(ack, int):
            sent_at = self._sent_at.get(ack)
            if sent_at is not None:
                sample = now - sent_at
                if 0.0 <= sample < 1.0:
                    self.rtt_s = sample if self.rtt_s <= 0.0 else (self.rtt_s * 0.8 + sample * 0.2)
        f = snap.get("f")
        if not (isinstance(f, list) and len(f) == 2):
            return
        sides = (Side.RED, Side.BLACK)
        ls = sim.setup.local_side
        mine = unpack_fighter(f[sides.index(ls)])
        theirs = unpack_fighter(f[sides.index(ls.opponent)])
        if theirs is not None:
            self._interp.push(self._snap_ts(snap), theirs, now)
        if mine is None:
            return
        me = sim.local
        ep = snap.get("ep")
        trusted = bool(snap.get("own"))
        self.stats["snaps"] += 1
        self.stats["trusted"] += trusted
        snapped_epoch = False
        if isinstance(ep, int) and ep > self.epoch:
            # The host shoved / overrode us (knockback, pull, pin, stun, clash, reconnect):
            # snap to its authoritative position, velocity, and statuses, and clear stale
            # pre-shove prediction history so subsequent snapshots don't generate bogus diffs.
            self.epoch = ep
            self._epoch_seq = self.seq
            trusted = False
            snapped_epoch = True
            self.stats["syncs"] += 1
            if mine["state"] != me.state or mine["state"] in FORCED_STATES:
                apply_state(me, mine, force=mine["state"] in FORCED_STATES)
            me.position, me.velocity = mine["pos"], mine["vel"]
            if sim.terrain is not None:
                me.ground = sim.terrain.ground_y(me.position[0], me.position[2], me.position[1])
            else:
                me.ground = 0.0
            me.air_jumps = mine.get("air_jumps", me.air_jumps)
            me.air_dash = mine.get("air_dash", me.air_dash)
            self._hist.clear()
            self._correction = (0.0, 0.0, 0.0)
        # Authoritative interrupts (hit recoil, launches, death) always win; any other
        # disagreement that outlives the round trip is a misprediction.
        launched = mine["vel"][1] > 8.0 and not me.airborne
        if not snapped_epoch and mine["state"] != me.state and (
                mine["state"] in FORCED_STATES or launched or me.state_time > 0.3):
            apply_state(me, mine)
            if not trusted:
                shift = sub(mine["pos"], me.position)
                me.position, me.velocity = mine["pos"], mine["vel"]
                self._shift_history(shift)
                self._correction = (0.0, 0.0, 0.0)
        # Always synchronize authoritative statuses & locks onto the local fighter.
        me.hitstop = max(me.hitstop, mine["hitstop"])
        me.stun = max(me.stun, mine["stun"]) if not trusted else mine["stun"]
        me.ult_left = mine.get("ult", me.ult_left)
        me.stun_t = mine.get("stun_t", 0.0)
        me.burn_t = mine.get("burn_t", 0.0)
        me.buff_t = mine.get("buff_t", 0.0)
        me.slow_t = mine.get("slow", 0.0)
        me.suspend_t = mine.get("suspend_t", 0.0)
        me.knock_t = max(me.knock_t, mine.get("knock_t", 0.0)) if not trusted else mine.get("knock_t", 0.0)
        me.blades_left = mine.get("blades", me.blades_left)
        me.hit_flash = max(me.hit_flash, mine["flash"])
        if trusted or snapped_epoch:
            # Either the host is following our own movement, or we just snapped to a new epoch.
            self._correction = (0.0, 0.0, 0.0)
            return
        # Positional reconciliation against the prediction made for the acked input
        # (only for inputs sent AFTER the last epoch snap, so pre-shove entries never interfere).
        if isinstance(ack, int) and ack > self._epoch_seq:
            predicted = next((p for q, p in self._hist if q == ack), None)
            if predicted is not None:
                err = sub(mine["pos"], predicted)
                if length(err) > RECONCILE_SNAP:
                    self._apply_step(err)
                    self._correction = (0.0, 0.0, 0.0)
                elif length(err) > RECONCILE_EPS:
                    self._correction = err
                else:
                    self._correction = (0.0, 0.0, 0.0)
        elif mine["state"] in FORCED_STATES or mine.get("knock_t", 0.0) > 0.0:
            # During the first RTT after an epoch snap before ack catches up, only correct
            # teleport-scale divergence (avoid pulling the guest backward by 1 RTT of knockback).
            err = sub(mine["pos"], me.position)
            if length(err) > RECONCILE_SNAP:
                me.position, me.velocity = mine["pos"], mine["vel"]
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
