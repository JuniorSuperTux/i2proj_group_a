"""Match links: the single interface the game scene uses to act on the board.

  LocalLink  — both sides on this machine. Development/test harness only; the
               game itself is multiplayer-only (CLAUDE.md 11.1). Captures resolve
               instantly (no arena duel).
  HostLink   — this machine is the authority, on the side the host chose;
               validates the guest's moves.
  ClientLink — this machine plays the other side; predicts its own non-capture moves
               optimistically and rolls back if the host rejects them or the
               state hash diverges.

The scene never mutates `link.match` directly: it calls `submit_move()` /
`submit_drown()` (cast into the sea) / `resign()` and consumes `poll()` events
to drive animation and HUD.

Arena duels (CLAUDE.md Section 15): every capture becomes a duel. The host
validates the capture, announces DUEL_START and emits a "duel_start" event on
both machines; the scenes run the duel while `pump()` keeps the network alive
and routes duel traffic into `duel_inbox`. The host commits the result with
`finish_duel()` as an ordinary MOVE (code suffix 'L' = the attacker lost).
"""

from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .. import config
from ..game import IllegalMove, Match, Move, MoveRecord, Side
from ..game.board import START_FEN
from ..game.match import DUEL_LOST_SUFFIX
from ..render.environment import Env
from . import protocol as P
from .discovery import LobbyBeacon
from .session import ClientSession, HostSession

log = logging.getLogger("xianqi.link")

# Mid-duel disconnects (CLAUDE.md 15.4)
RECONNECT_INTERVAL_SEC = 1.0   # client re-dial period while reconnecting
CHAT_RATE_WINDOW_SEC = 4.0     # rolling window for chat spam guard
CHAT_RATE_MAX_MSGS = 6         # max messages per side within window


class _PendingDuel:
    """Marker returned by submit_*() when a capture went to an arena duel."""

    def __bool__(self) -> bool:
        return True

    def __repr__(self) -> str:
        return "PENDING_DUEL"


PENDING_DUEL = _PendingDuel()


@dataclass
class LinkEvent:
    kind: str
    # kinds: move(record) | resync | hover(sel, cur) | peer_left(reason)
    #        rematch_offer | new_game | resigned(side) | notice(text)
    #        duel_start(duel)
    record: Optional[MoveRecord] = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class DuelInfo:
    """Everything both machines need to stage the same duel."""
    duel_id: int
    code: str                 # the capture move 'fxfytxty'
    ply: int
    seed: int
    env: str
    attacker_side: Side
    move: Move
    bgm_track: str = ""       # host-selected battle BGM key synced across peers

    @property
    def board_xy(self) -> tuple[int, int]:
        return self.move.tx, self.move.ty


class MatchLink:
    online = False

    def __init__(self, local_sides: set[Side], names: dict[Side, str], start_fen: str = START_FEN,
                 unrestricted: bool = True, piece_style: str = "text", timer_minutes: int = 0,
                 christmas: bool = False) -> None:
        self.unrestricted = bool(unrestricted)
        self.piece_style = P.clean_piece_style(piece_style)
        self.timer_minutes = P.clean_timer_minutes(timer_minutes)
        self.christmas = bool(christmas)        # SKY dressed for Christmas (host choice, looks only)
        self.clock_remaining: dict[Side, float] = self._fresh_clock()
        self._clock_sync_t: float = 0.0
        self.match = Match(start_fen=start_fen, unrestricted=self.unrestricted)
        self.local_sides = frozenset(local_sides)
        self.names = dict(names)
        self._events: list[LinkEvent] = []
        self.rematch_offered_by_peer = False
        self.rematch_requested = False
        self.duel: Optional[DuelInfo] = None
        self.duel_inbox: list[dict] = []
        self.awaiting_duel = False
        self._chat_send_times: list[float] = []
        self._chat_recv_times: list[float] = []

    def _allow_chat_slot(self, bucket: list[float], now: Optional[float] = None) -> bool:
        t = time.monotonic() if now is None else now
        cutoff = t - CHAT_RATE_WINDOW_SEC
        bucket[:] = [ts for ts in bucket if ts > cutoff]
        if len(bucket) >= CHAT_RATE_MAX_MSGS:
            return False
        bucket.append(t)
        return True

    def _fresh_clock(self) -> dict[Side, float]:
        secs = float(self.timer_minutes * 60)
        return {Side.RED: secs, Side.BLACK: secs}

    @property
    def clock_enabled(self) -> bool:
        return self.timer_minutes > 0

    def _clock_pair(self) -> Optional[tuple[float, float]]:
        if not self.clock_enabled:
            return None
        return (self.clock_remaining[Side.RED], self.clock_remaining[Side.BLACK])

    def _apply_clock_pair(self, pair) -> None:
        if not self.clock_enabled or not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return
        max_s = float(self.timer_minutes * 60)
        self.clock_remaining[Side.RED] = P.finite(pair[0], self.clock_remaining[Side.RED], 0.0, max_s)
        self.clock_remaining[Side.BLACK] = P.finite(pair[1], self.clock_remaining[Side.BLACK], 0.0, max_s)

    def tick_clock(self, dt: float, board_active: bool) -> Optional[Side]:
        """Advance the active side's chess clock when the board is live and idle of animations."""
        if not self.clock_enabled or self.match.over or not board_active or dt <= 0.0:
            return None
        side = self.match.turn
        if self.is_authority:
            self.clock_remaining[side] = max(0.0, self.clock_remaining[side] - dt)
            if self.clock_remaining[side] <= 0.0:
                self.match.forfeit(side, f"{side.label} ran out of time")
                self._on_authoritative_timeout(side)
                self._emit("timeout", side=side)
                return side
            self._on_authoritative_clock_tick(dt, side)
        else:
            # Smooth local countdown between host syncs; host authority decides exact 0.0 flag.
            self.clock_remaining[side] = max(0.05, self.clock_remaining[side] - dt)
        return None

    def _on_authoritative_timeout(self, loser: Side) -> None:
        pass

    def _on_authoritative_clock_tick(self, dt: float, active_side: Side) -> None:
        pass

    # -- queries ----------------------------------------------------------
    def can_move(self, side: Side) -> bool:
        return (not self.match.over and side in self.local_sides and self.match.turn is side
                and self.duel is None and not self.awaiting_duel)

    @property
    def ping_ms(self) -> int:
        return -1

    @property
    def peer_connected(self) -> bool:
        return True

    @property
    def status_text(self) -> str:
        return "OFFLINE TEST"

    @property
    def is_authority(self) -> bool:
        return True

    # -- actions ------------------------------------------------------------
    def submit_move(self, move: Move):
        return self.submit_action(move.encode())

    def submit_drown(self, sq, drop=None):
        """Cast own piece at `sq` into the sea; `drop` is an optional world (x, z) hint for the animation."""
        return self.submit_action(f"D{sq[0]}{sq[1]}", drop)

    def submit_action(self, code: str, drop=None):
        raise NotImplementedError

    def resign(self, side: Side) -> None:
        raise NotImplementedError

    def request_rematch(self) -> None:
        raise NotImplementedError

    def send_hover(self, sel, cur) -> None:
        pass

    def send_chat(self, text: str) -> Optional[str]:
        """Send a board chat message; returns the sanitized text if sent, or None."""
        return None

    def pump(self) -> None:
        """Service the network without draining board events (used while a duel runs)."""

    def poll(self) -> list[LinkEvent]:
        self.pump()
        ev, self._events = self._events, []
        return ev

    def close(self) -> None:
        pass

    # -- duel transport (no-ops offline) --------------------------------------
    def duel_send(self, msg: dict, reliable: bool = True) -> None:
        pass

    def flush(self) -> None:
        """Push queued packets onto the wire now instead of at the next pump (21.2)."""

    def take_duel_messages(self) -> list[dict]:
        msgs, self.duel_inbox = self.duel_inbox, []
        return msgs

    @property
    def board_channel_open(self) -> bool:
        return True

    # -- helpers ------------------------------------------------------------
    def _emit(self, kind: str, record: Optional[MoveRecord] = None, **data) -> None:
        self._events.append(LinkEvent(kind, record, data))

    def _apply_local(self, code: str, drop=None) -> Optional[MoveRecord]:
        try:
            rec = self.match.apply_code(code)
        except (IllegalMove, ValueError):
            return None
        self._emit("move", rec, drop=drop)
        return rec

    def _reset(self, start_fen: str, moves: list[str]) -> bool:
        try:
            self.match = Match.replay(moves, start_fen=start_fen, unrestricted=self.unrestricted)
        except (IllegalMove, ValueError) as exc:
            log.error("replay failed: %s", exc)
            return False
        return True

    def _capture_move(self, code: str) -> Optional[Move]:
        """The decoded move if `code` is a legal capture (=> arena duel), else None."""
        if not isinstance(code, str) or len(code) != 4 or not code.isdigit():
            return None
        try:
            mv = Move.decode(code)
        except (ValueError, IndexError):
            return None
        return mv if self.match.is_capture(mv) else None


class LocalLink(MatchLink):
    def __init__(self, names: Optional[dict[Side, str]] = None, env: str = "sea",
                 unrestricted: bool = True, piece_style: str = "text", timer_minutes: int = 0,
                 christmas: bool = False) -> None:
        super().__init__({Side.RED, Side.BLACK}, names or {Side.RED: "Red", Side.BLACK: "Black"},
                         unrestricted=unrestricted, piece_style=piece_style, timer_minutes=timer_minutes, christmas=christmas)
        self.env = Env.parse(env)

    def submit_action(self, code: str, drop=None) -> Optional[MoveRecord]:
        return self._apply_local(code, drop)

    def resign(self, side: Side) -> None:
        self.match.resign(side)
        self._emit("resigned", side=side)

    def request_rematch(self) -> None:
        self.match = Match(unrestricted=self.unrestricted)
        self.clock_remaining = self._fresh_clock()
        self._emit("new_game")

    def send_chat(self, text: str) -> Optional[str]:
        cleaned = P.clean_chat(text)
        if not cleaned or not self._allow_chat_slot(self._chat_send_times):
            return None
        side = self.match.turn
        self._emit("chat", side=side, sender=self.names.get(side, side.label), text=cleaned, local=True)
        return cleaned


class _NetLink(MatchLink):
    online = True

    def __init__(self, session, local_side: Side, names: dict[Side, str], start_fen: str, moves: list[str],
                 unrestricted: bool = True, piece_style: str = "text", timer_minutes: int = 0,
                 christmas: bool = False) -> None:
        super().__init__({local_side}, names, start_fen=start_fen, unrestricted=unrestricted,
                         piece_style=piece_style, timer_minutes=timer_minutes, christmas=christmas)
        self.session = session
        self.local_side = local_side
        self.peer_left_reason = ""
        if moves or start_fen != START_FEN:
            self._reset(start_fen, moves)
        self._last_hover: Any = None
        self._next_hover = 0.0
        self.token = ""
        self.duel_peer_lost_at: Optional[float] = None   # monotonic time the peer dropped mid-duel
        self.duel_reconnected = False                     # set when the guest resumes mid-duel (consumed by driver)

    @property
    def ping_ms(self) -> int:
        return self.session.ping_ms

    @property
    def peer_connected(self) -> bool:
        return not self.peer_left_reason

    @property
    def board_channel_open(self) -> bool:
        return self.session.connected and not self.peer_left_reason

    @property
    def status_text(self) -> str:
        if self.peer_left_reason:
            return "DISCONNECTED"
        if self.duel_peer_lost_at is not None:
            return "RECONNECTING"
        ping = self.ping_ms
        return f"LAN · {ping} ms" if ping >= 0 else "LAN"

    def send_hover(self, sel, cur) -> None:
        payload = (tuple(sel) if sel else None, tuple(cur) if cur else None)
        now = time.monotonic()
        if payload == self._last_hover or now < self._next_hover:
            return
        self._last_hover = payload
        self._next_hover = now + 1.0 / config.HOVER_SEND_HZ
        self.session.send(P.hover(*payload), reliable=False)

    def resign(self, side: Side) -> None:
        if self.match.over or side is not self.local_side:
            return
        self.match.resign(side)
        self.session.send(P.resign(int(side)))
        self._emit("resigned", side=side)

    def send_chat(self, text: str) -> Optional[str]:
        if not self.board_channel_open:
            return None
        cleaned = P.clean_chat(text)
        if not cleaned or not self._allow_chat_slot(self._chat_send_times):
            return None
        if not self.session.send(P.chat(cleaned), reliable=True):
            return None
        self.session.flush()
        sender = self.names.get(self.local_side, self.local_side.label)
        self._emit("chat", side=self.local_side, sender=sender, text=cleaned, local=True)
        return cleaned

    def duel_send(self, msg: dict, reliable: bool = True) -> None:
        self.session.send(msg, reliable=reliable)

    def flush(self) -> None:
        self.session.flush()

    def _handle_common(self, msg: dict) -> bool:
        t = msg["t"]
        if t == P.T.HOVER:
            self._emit("hover", sel=P.square_or_none(msg.get("sel")), cur=P.square_or_none(msg.get("cur")))
        elif t == P.T.RESIGN:
            peer_side = self.local_side.opponent
            if not self.match.over:
                self.match.resign(peer_side)
                self._emit("resigned", side=peer_side)
        elif t == P.T.CHAT:
            cleaned = P.clean_chat(msg.get("text"))
            if cleaned and self._allow_chat_slot(self._chat_recv_times):
                peer_side = self.local_side.opponent
                sender = self.names.get(peer_side, peer_side.label)
                self._emit("chat", side=peer_side, sender=sender, text=cleaned, local=False)
        elif t in (P.T.DUEL_READY, P.T.DUEL_GO, P.T.DUEL_IN, P.T.DUEL_SNAP, P.T.DUEL_EV, P.T.DUEL_END):
            if self.duel is not None and msg.get("id") == self.duel.duel_id:
                self.duel_inbox.append(msg)
        else:
            return False
        return True

    def _peer_left(self, reason: str) -> None:
        if not self.peer_left_reason:
            self.peer_left_reason = reason or "opponent left"
            self._emit("peer_left", reason=self.peer_left_reason)

    def forfeit_disconnected(self, side: Side, reason: str) -> None:
        """`side` dropped mid-duel and never came back: it loses the game (15.4)."""
        self.duel = None
        self.duel_peer_lost_at = None
        self.match.forfeit(side, reason)
        self._peer_left(reason)

    def close(self) -> None:
        self.session.close()


class HostLink(_NetLink):
    """Authoritative side. Owns the session and (optionally) the LAN beacon."""

    def __init__(self, session: HostSession, beacon: Optional[LobbyBeacon], names: dict[Side, str],
                 env: str = "sea", unrestricted: bool = True, host_side: Side = Side.RED,
                 piece_style: str = "text", timer_minutes: int = 0,
                 christmas: bool = False) -> None:
        super().__init__(session, host_side, names, START_FEN, [], unrestricted=unrestricted,
                         piece_style=piece_style, timer_minutes=timer_minutes, christmas=christmas)
        self.env = Env.parse(env)
        self.beacon = beacon
        self.token = secrets.token_hex(8)
        if hasattr(session, "resume_token"):
            session.resume_token = self.token
        self._duel_counter = 0
        if beacon is not None:
            beacon.players = 2
            beacon.state = "in_game"
            beacon.timer_minutes = self.timer_minutes
        guest_side = host_side.opponent
        session.send(P.start(self.match.start_fen, [], self.env.value, self.token,
                             unrestricted=self.unrestricted, guest_side=guest_side.value,
                             piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                             christmas=self.christmas))
        session.flush()

    def _on_authoritative_timeout(self, loser: Side) -> None:
        self.session.send(P.timeout(loser.value, self.clock_remaining[Side.RED], self.clock_remaining[Side.BLACK]))
        self.session.flush()

    def _on_authoritative_clock_tick(self, dt: float, active_side: Side) -> None:
        self._clock_sync_t += dt
        if self._clock_sync_t >= 0.65:
            self._clock_sync_t = 0.0
            self.session.send(
                P.clock_sync(self.clock_remaining[Side.RED], self.clock_remaining[Side.BLACK], active_side.value),
                reliable=False,
            )

    @property
    def is_authority(self) -> bool:
        return True

    def submit_action(self, code: str, drop=None):
        if not self.can_move(self.local_side):
            return None
        if self._capture_move(code) is not None:
            return self._begin_duel(code)
        rec = self._apply_local(code, drop)
        if rec is not None:
            self.session.send(P.move(rec.code, rec.ply, self.match.state_hash(), clock=self._clock_pair()))
            self.session.flush()
        return rec

    # -- duels --------------------------------------------------------------------
    def _begin_duel(self, code: str):
        from ..game.pieces import Kind
        from ..music import bgm

        mv = Move.decode(code)
        attacker = self.match.board.get(mv.fx, mv.fy)
        defender = self.match.board.get(mv.tx, mv.ty)
        is_boss = Kind.GENERAL in (
            attacker.kind if attacker is not None else None,
            defender.kind if defender is not None else None,
        )
        bgm_track = bgm.pick_track("combat", env=self.env.value, boss=is_boss)
        self._duel_counter += 1
        self.duel = DuelInfo(self._duel_counter, code, self.match.ply, secrets.randbelow(2 ** 31), self.env.value,
                             attacker.side, mv, bgm_track=bgm_track)
        self.duel_inbox.clear()
        self.session.send(P.duel_start(self.duel.duel_id, code, self.duel.ply, self.duel.seed, self.duel.env,
                                       bgm=self.duel.bgm_track))
        self.session.flush()
        self._emit("duel_start", duel=self.duel)
        return PENDING_DUEL

    def finish_duel(self, attacker_won: bool, reason: str) -> Optional[MoveRecord]:
        """Commit the duel result as the capture move (host only)."""
        d = self.duel
        if d is None:
            return None
        self.duel = None
        self.duel_peer_lost_at = None
        code = d.code + ("" if attacker_won else DUEL_LOST_SUFFIX)
        try:
            rec = self.match.apply_code(code)
        except (IllegalMove, ValueError) as exc:   # pragma: no cover - board can't change mid-duel
            log.error("duel result %s rejected: %s", code, exc)
            return None
        self.session.send(P.duel_end(d.duel_id, "attacker" if attacker_won else "defender", reason))
        self.session.send(P.move(rec.code, rec.ply, self.match.state_hash(), clock=self._clock_pair()))
        self.session.flush()
        self._emit("move", rec)
        return rec

    def request_rematch(self) -> None:
        if self.rematch_offered_by_peer:
            self._start_new_game()
        else:
            self.rematch_requested = True
            self.session.send(P.simple(P.T.REMATCH_REQ))

    def _start_new_game(self) -> None:
        self.match = Match(unrestricted=self.unrestricted)
        self.clock_remaining = self._fresh_clock()
        self._clock_sync_t = 0.0
        self.duel = None
        self.duel_inbox.clear()
        self.duel_peer_lost_at = None
        self.rematch_offered_by_peer = self.rematch_requested = False
        guest_side = self.local_side.opponent
        self.session.send(P.start(self.match.start_fen, [], self.env.value, self.token,
                                  unrestricted=self.unrestricted, guest_side=guest_side.value,
                                  piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                             christmas=self.christmas))
        self.session.flush()
        self._emit("new_game")

    def _sync_payload(self) -> tuple[str, list[str]]:
        return self.match.start_fen, self.match.move_strings()

    def pump(self) -> None:
        if self.beacon is not None:
            self.beacon.update()
        for ev in self.session.poll():
            if ev.kind == "disconnect":
                if self.duel is not None and not self.match.over:
                    # Mid-duel: hold the duel and wait for the guest to resume (15.4).
                    if self.duel_peer_lost_at is None:
                        self.duel_peer_lost_at = time.monotonic()
                        self._emit("notice", text="Opponent connection lost - waiting for reconnect")
                else:
                    self._peer_left(f"{ev.msg.get('name') or 'opponent'} disconnected")
            elif ev.kind == "connect":
                self._on_reconnect(ev.msg)
            elif ev.kind == "message":
                self._handle(ev.msg)

    def _on_reconnect(self, msg: dict) -> None:
        resume = msg.get("resume", "")
        valid_token = bool(resume) and secrets.compare_digest(str(resume), self.token)
        if valid_token and (self.duel_peer_lost_at is not None or self.duel is not None):
            self.duel_peer_lost_at = None
            self.duel_reconnected = True
            self.session.send(P.sync(*self._sync_payload(), clock=self._clock_pair()))
            if self.duel is not None:
                d = self.duel
                self.session.send(P.duel_start(d.duel_id, d.code, d.ply, d.seed, d.env, bgm=d.bgm_track))
            self.session.flush()
            self._emit("notice", text="Opponent reconnected")
        elif self.peer_left_reason or self.duel_peer_lost_at is not None or not resume:
            # Not our guest (or no resume token): this match is not open to newcomers.
            self.session.kick()

    def _handle(self, msg: dict) -> None:
        t = msg["t"]
        if self._handle_common(msg):
            return
        if t == P.T.MOVE_REQ:
            reason = ""
            code = msg.get("mv")
            if not isinstance(code, str) or len(code) > 8 or code.endswith(DUEL_LOST_SUFFIX):
                reason = "malformed move"
            if not reason and msg.get("ply") != self.match.ply:
                reason = "out of turn"
            if not reason and self.match.turn is not self.local_side.opponent:
                reason = "not your turn"
            if not reason and self.duel is not None:
                reason = "a duel is in progress"
            if not reason and self._capture_move(code) is not None:
                self._begin_duel(code)
                return
            rec = None
            if not reason:
                try:
                    rec = self.match.apply_code(code)
                except (IllegalMove, ValueError) as exc:
                    reason = str(exc)
            if rec is None:
                self.session.send(P.move_reject(reason, *self._sync_payload(), clock=self._clock_pair()))
                return
            self._emit("move", rec)
            self.session.send(P.move(rec.code, rec.ply, self.match.state_hash(), clock=self._clock_pair()))
            self.session.flush()
        elif t == P.T.SYNC_REQ:
            self.session.send(P.sync(*self._sync_payload(), clock=self._clock_pair()))
        elif t == P.T.REMATCH_REQ:
            if self.rematch_requested:
                self._start_new_game()
            else:
                self.rematch_offered_by_peer = True
                self._emit("rematch_offer")
        elif t == P.T.REMATCH_ACCEPT:
            if self.rematch_requested:
                self._start_new_game()

    def close(self) -> None:
        if hasattr(self.session, "resume_token"):
            self.session.resume_token = ""
        if self.beacon is not None:
            self.beacon.close()
            self.beacon = None
        super().close()


class ClientLink(_NetLink):
    """Guest side. Applies its own non-capture moves immediately (prediction) and reconciles."""

    def __init__(self, session: ClientSession, names: dict[Side, str], start_fen: str, moves: list[str],
                 env: str = "sea", token: str = "", unrestricted: bool = True,
                 local_side: Side = Side.BLACK, piece_style: str = "text", timer_minutes: int = 0,
                 christmas: bool = False) -> None:
        super().__init__(session, local_side, names, start_fen, moves, unrestricted=unrestricted,
                         piece_style=piece_style, timer_minutes=timer_minutes, christmas=christmas)
        self.env = Env.parse(env)
        self.token = token
        self._pending: dict[int, str] = {}  # ply -> move string awaiting host ack
        self._address = (getattr(session, "address", ""), getattr(session, "port", 0))
        self._next_dial = 0.0

    @property
    def is_authority(self) -> bool:
        return False

    def submit_action(self, code: str, drop=None):
        if not self.can_move(self.local_side):
            return None
        ply = self.match.ply
        if self._capture_move(code) is not None:
            # Captures are never predicted: the host answers with DUEL_START.
            self.awaiting_duel = True
            self.session.send(P.move_req(code, ply))
            self.session.flush()
            return PENDING_DUEL
        rec = self._apply_local(code, drop)
        if rec is not None:
            self._pending[ply] = rec.code
            self.session.send(P.move_req(rec.code, ply))
            self.session.flush()
        return rec

    def request_rematch(self) -> None:
        if self.rematch_offered_by_peer:
            self.session.send(P.simple(P.T.REMATCH_ACCEPT))
        else:
            self.rematch_requested = True
            self.session.send(P.simple(P.T.REMATCH_REQ))

    def pump(self) -> None:
        self.feed(self.session.poll())
        self._redial()

    def feed(self, net_events) -> None:
        """Process transport events (also used by the lobby to hand over the
        events that arrived in the same batch as START)."""
        for ev in net_events:
            if ev.kind == "disconnect":
                if self.duel is not None and not self.match.over and self.token:
                    if self.duel_peer_lost_at is None:
                        self.duel_peer_lost_at = time.monotonic()
                        self._next_dial = 0.0
                else:
                    self._peer_left(ev.msg.get("reason") or "host left")
            elif ev.kind == "connect":
                if self.duel_peer_lost_at is not None:
                    self.duel_peer_lost_at = None
                    self._emit("notice", text="Reconnected to host")
            elif ev.kind == "message":
                self._handle(ev.msg)

    def _redial(self) -> None:
        """Mid-duel reconnect: re-dial the host with the resume token (15.4)."""
        if self.duel_peer_lost_at is None or self.session.connected:
            return
        if getattr(self.session, "state", "failed") in ("connecting", "handshaking"):
            return
        now = time.monotonic()
        if now < self._next_dial:
            return
        self._next_dial = now + RECONNECT_INTERVAL_SEC
        host, port = self._address
        if not host:
            return
        try:
            old = self.session
            self.session = ClientSession(old.name, host, port, resume=self.token)
            old.close()
        except (IOError, OSError, MemoryError) as exc:  # pragma: no cover
            log.warning("redial failed: %s", exc)

    def _resync(self, start_fen: str, moves: list[str], why: str) -> None:
        self._pending.clear()
        if self._reset(start_fen, moves):
            self._emit("resync")
            if why:
                self._emit("notice", text=why)
        else:
            self.session.send(P.simple(P.T.SYNC_REQ))

    def _handle(self, msg: dict) -> None:
        t = msg["t"]
        if t == P.T.DUEL_START:
            self._on_duel_start(msg)
            return
        if self._handle_common(msg):
            return
        if t == P.T.MOVE:
            if "clock" in msg:
                self._apply_clock_pair(msg.get("clock"))
            ply = msg.get("ply")
            mv = msg.get("mv")
            if not isinstance(ply, int):
                return
            if ply in self._pending:
                predicted = self._pending.pop(ply)
                if predicted != mv:
                    self.session.send(P.simple(P.T.SYNC_REQ))
                    return
            elif ply == self.match.ply:
                try:
                    rec = self.match.apply_code(mv)
                except (IllegalMove, ValueError):
                    self.session.send(P.simple(P.T.SYNC_REQ))
                    return
                if self.duel is not None and self.duel.ply == ply:
                    self.duel = None
                self.awaiting_duel = False
                self._emit("move", rec)
            else:
                self.session.send(P.simple(P.T.SYNC_REQ))
                return
            # After the host's ply is reflected locally, compare state hashes.
            if ply == self.match.ply - 1 and not self._pending and msg.get("hash") != self.match.state_hash():
                log.warning("state hash mismatch at ply %s; requesting sync", ply)
                self.session.send(P.simple(P.T.SYNC_REQ))
        elif t == P.T.CLOCK:
            self._apply_clock_pair((msg.get("r"), msg.get("b")))
        elif t == P.T.TIMEOUT:
            self._apply_clock_pair((msg.get("r"), msg.get("b")))
            try:
                loser = Side(int(msg.get("loser", 0)))
            except (ValueError, TypeError):
                return
            self.clock_remaining[loser] = 0.0
            if not self.match.over:
                self.match.forfeit(loser, f"{loser.label} ran out of time")
                self._emit("timeout", side=loser)
        elif t == P.T.MOVE_REJECT:
            self.awaiting_duel = False
            if "clock" in msg:
                self._apply_clock_pair(msg.get("clock"))
            self._resync(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])),
                         f"Move rejected: {str(msg.get('reason', ''))[:60]}")
        elif t == P.T.SYNC:
            if "clock" in msg:
                self._apply_clock_pair(msg.get("clock"))
            self._resync(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])), "")
        elif t == P.T.START:
            self._pending.clear()
            self.duel = None
            self.duel_inbox.clear()
            self.duel_peer_lost_at = None
            self.awaiting_duel = False
            self.rematch_offered_by_peer = self.rematch_requested = False
            if isinstance(msg.get("token"), str):
                self.token = msg["token"]
            if "unrestricted" in msg:
                self.unrestricted = bool(msg["unrestricted"])
            if "side" in msg:
                try:
                    self.local_side = Side(int(msg["side"]))
                    self.local_sides = frozenset({self.local_side})
                except (ValueError, TypeError):
                    pass
            if "piece_style" in msg:
                self.piece_style = P.clean_piece_style(msg["piece_style"])
            if "timer_minutes" in msg:
                self.timer_minutes = P.clean_timer_minutes(msg["timer_minutes"])
            self.christmas = msg.get("christmas") is True
            self.clock_remaining = self._fresh_clock()
            self._reset(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])))
            self._emit("new_game")
        elif t == P.T.REMATCH_REQ:
            self.rematch_offered_by_peer = True
            self._emit("rematch_offer")

    def _on_duel_start(self, msg: dict) -> None:
        duel_id, code, ply, seed = msg.get("id"), msg.get("mv"), msg.get("ply"), msg.get("seed")
        if not (isinstance(duel_id, int) and isinstance(code, str) and isinstance(ply, int) and isinstance(seed, int)):
            return
        if self.duel is not None and self.duel.duel_id == duel_id:
            return                              # re-sent after a reconnect: duel already running
        if ply != self.match.ply or self._capture_move(code) is None:
            self.session.send(P.simple(P.T.SYNC_REQ))
            return
        mv = Move.decode(code)
        attacker = self.match.board.get(mv.fx, mv.fy)
        self.awaiting_duel = False
        self.duel = DuelInfo(duel_id, code, ply, seed, P.clean_env(msg.get("env")), attacker.side, mv,
                             bgm_track=P.clean_bgm(msg.get("bgm")))
        self.duel_inbox.clear()
        self._emit("duel_start", duel=self.duel)
