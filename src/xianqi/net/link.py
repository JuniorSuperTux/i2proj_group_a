"""Match links: the single interface the game scene uses to act on the board.

  LocalLink  — both sides on this machine. Development/test harness only; the
               game itself is multiplayer-only (CLAUDE.md 11.1).
  HostLink   — this machine is Red and the authority; validates the guest's moves.
  ClientLink — this machine is Black; predicts its own moves optimistically and
               rolls back if the host rejects them or the state hash diverges.

The scene never mutates `link.match` directly: it calls `submit_move()` /
`submit_drown()` (cast into the sea) /
`resign()` and consumes `poll()` events to drive animation and HUD.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .. import config
from ..game import IllegalMove, Match, Move, MoveRecord, Side
from ..game.board import START_FEN
from . import protocol as P
from ..render.environment import Env
from .discovery import LobbyBeacon
from .session import ClientSession, HostSession

log = logging.getLogger("xianqi.link")


@dataclass
class LinkEvent:
    kind: str
    # kinds: move(record) | resync | hover(sel, cur) | peer_left(reason)
    #        rematch_offer | new_game | resigned(side) | notice(text)
    record: Optional[MoveRecord] = None
    data: dict[str, Any] = field(default_factory=dict)


class MatchLink:
    online = False

    def __init__(self, local_sides: set[Side], names: dict[Side, str], start_fen: str = START_FEN) -> None:
        self.match = Match(start_fen=start_fen)
        self.local_sides = frozenset(local_sides)
        self.names = dict(names)
        self._events: list[LinkEvent] = []
        self.rematch_offered_by_peer = False
        self.rematch_requested = False

    # -- queries ----------------------------------------------------------
    def can_move(self, side: Side) -> bool:
        return not self.match.over and side in self.local_sides and self.match.turn is side

    @property
    def ping_ms(self) -> int:
        return -1

    @property
    def peer_connected(self) -> bool:
        return True

    @property
    def status_text(self) -> str:
        return "OFFLINE TEST"

    # -- actions ------------------------------------------------------------
    def submit_move(self, move: Move) -> Optional[MoveRecord]:
        return self.submit_action(move.encode())

    def submit_drown(self, sq, drop=None) -> Optional[MoveRecord]:
        """Cast own piece at `sq` into the sea; `drop` is an optional world (x, z) hint for the animation."""
        return self.submit_action(f"D{sq[0]}{sq[1]}", drop)

    def submit_action(self, code: str, drop=None) -> Optional[MoveRecord]:
        raise NotImplementedError

    def resign(self, side: Side) -> None:
        raise NotImplementedError

    def request_rematch(self) -> None:
        raise NotImplementedError

    def send_hover(self, sel, cur) -> None:
        pass

    def poll(self) -> list[LinkEvent]:
        ev, self._events = self._events, []
        return ev

    def close(self) -> None:
        pass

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
            self.match = Match.replay(moves, start_fen=start_fen)
        except (IllegalMove, ValueError) as exc:
            log.error("replay failed: %s", exc)
            return False
        return True


class LocalLink(MatchLink):
    def __init__(self, names: Optional[dict[Side, str]] = None, env: str = "sea") -> None:
        super().__init__({Side.RED, Side.BLACK}, names or {Side.RED: "Red", Side.BLACK: "Black"})
        self.env = Env.parse(env)

    def submit_action(self, code: str, drop=None) -> Optional[MoveRecord]:
        return self._apply_local(code, drop)

    def resign(self, side: Side) -> None:
        self.match.resign(side)
        self._emit("resigned", side=side)

    def request_rematch(self) -> None:
        self.match = Match()
        self._emit("new_game")


class _NetLink(MatchLink):
    online = True

    def __init__(self, session, local_side: Side, names: dict[Side, str], start_fen: str, moves: list[str]) -> None:
        super().__init__({local_side}, names)
        self.session = session
        self.local_side = local_side
        self.peer_left_reason = ""
        if moves or start_fen != START_FEN:
            self._reset(start_fen, moves)
        self._last_hover: Any = None
        self._next_hover = 0.0

    @property
    def ping_ms(self) -> int:
        return self.session.ping_ms

    @property
    def peer_connected(self) -> bool:
        return not self.peer_left_reason

    @property
    def status_text(self) -> str:
        if self.peer_left_reason:
            return "DISCONNECTED"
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
            self._emit("notice", text=f"{self.names[self.local_side.opponent]}: {str(msg.get('text', ''))[:120]}")
        else:
            return False
        return True

    def _peer_left(self, reason: str) -> None:
        if not self.peer_left_reason:
            self.peer_left_reason = reason or "opponent left"
            self._emit("peer_left", reason=self.peer_left_reason)

    def close(self) -> None:
        self.session.close()


class HostLink(_NetLink):
    """Authoritative side. Owns the session and (optionally) the LAN beacon."""

    def __init__(self, session: HostSession, beacon: Optional[LobbyBeacon], names: dict[Side, str],
                 env: str = "sea") -> None:
        super().__init__(session, Side.RED, names, START_FEN, [])
        self.env = Env.parse(env)
        self.beacon = beacon
        if beacon is not None:
            beacon.players = 2
            beacon.state = "in_game"
        session.send(P.start(self.match.start_fen, [], self.env.value))

    def submit_action(self, code: str, drop=None) -> Optional[MoveRecord]:
        if not self.can_move(self.local_side):
            return None
        rec = self._apply_local(code, drop)
        if rec is not None:
            self.session.send(P.move(rec.code, rec.ply, self.match.state_hash()))
        return rec

    def request_rematch(self) -> None:
        if self.rematch_offered_by_peer:
            self._start_new_game()
        else:
            self.rematch_requested = True
            self.session.send(P.simple(P.T.REMATCH_REQ))

    def _start_new_game(self) -> None:
        self.match = Match()
        self.rematch_offered_by_peer = self.rematch_requested = False
        self.session.send(P.start(self.match.start_fen, [], self.env.value))
        self._emit("new_game")

    def _sync_payload(self) -> tuple[str, list[str]]:
        return self.match.start_fen, self.match.move_strings()

    def poll(self) -> list[LinkEvent]:
        if self.beacon is not None:
            self.beacon.update()
        for ev in self.session.poll():
            if ev.kind == "disconnect":
                self._peer_left(f"{ev.msg.get('name') or 'opponent'} disconnected")
            elif ev.kind == "message":
                self._handle(ev.msg)
        return super().poll()

    def _handle(self, msg: dict) -> None:
        t = msg["t"]
        if self._handle_common(msg):
            return
        if t == P.T.MOVE_REQ:
            reason = ""
            code = msg.get("mv")
            if not isinstance(code, str) or len(code) > 8:
                reason = "malformed move"
            if not reason and msg.get("ply") != self.match.ply:
                reason = "out of turn"
            if not reason and self.match.turn is not Side.BLACK:
                reason = "not your turn"
            rec = None
            if not reason:
                try:
                    rec = self.match.apply_code(code)
                except (IllegalMove, ValueError) as exc:
                    reason = str(exc)
            if rec is None:
                self.session.send(P.move_reject(reason, *self._sync_payload()))
                return
            self._emit("move", rec)
            self.session.send(P.move(rec.code, rec.ply, self.match.state_hash()))
        elif t == P.T.SYNC_REQ:
            self.session.send(P.sync(*self._sync_payload()))
        elif t == P.T.REMATCH_REQ:
            if self.rematch_requested:
                self._start_new_game()
            else:
                self.rematch_offered_by_peer = True
                self._emit("rematch_offer")
        elif t == P.T.REMATCH_ACCEPT:
            self._start_new_game()

    def close(self) -> None:
        if self.beacon is not None:
            self.beacon.close()
            self.beacon = None
        super().close()


class ClientLink(_NetLink):
    """Black side. Applies its own moves immediately (prediction) and reconciles."""

    def __init__(self, session: ClientSession, names: dict[Side, str], start_fen: str, moves: list[str],
                 env: str = "sea") -> None:
        super().__init__(session, Side.BLACK, names, start_fen, moves)
        self.env = Env.parse(env)
        self._pending: dict[int, str] = {}  # ply -> move string awaiting host ack

    def submit_action(self, code: str, drop=None) -> Optional[MoveRecord]:
        if not self.can_move(self.local_side):
            return None
        ply = self.match.ply
        rec = self._apply_local(code, drop)
        if rec is not None:
            self._pending[ply] = rec.code
            self.session.send(P.move_req(rec.code, ply))
        return rec

    def request_rematch(self) -> None:
        if self.rematch_offered_by_peer:
            self.session.send(P.simple(P.T.REMATCH_ACCEPT))
        else:
            self.rematch_requested = True
            self.session.send(P.simple(P.T.REMATCH_REQ))

    def poll(self) -> list[LinkEvent]:
        self.feed(self.session.poll())
        return super().poll()

    def feed(self, net_events) -> None:
        """Process transport events (also used by the lobby to hand over the
        events that arrived in the same batch as START)."""
        for ev in net_events:
            if ev.kind == "disconnect":
                self._peer_left(ev.msg.get("reason") or "host left")
            elif ev.kind == "message":
                self._handle(ev.msg)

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
        if self._handle_common(msg):
            return
        if t == P.T.MOVE:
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
                self._emit("move", rec)
            else:
                self.session.send(P.simple(P.T.SYNC_REQ))
                return
            # After the host's ply is reflected locally, compare state hashes.
            if ply == self.match.ply - 1 and not self._pending and msg.get("hash") != self.match.state_hash():
                log.warning("state hash mismatch at ply %s; requesting sync", ply)
                self.session.send(P.simple(P.T.SYNC_REQ))
        elif t == P.T.MOVE_REJECT:
            self._resync(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])),
                         f"Move rejected: {str(msg.get('reason', ''))[:60]}")
        elif t == P.T.SYNC:
            self._resync(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])), "")
        elif t == P.T.START:
            self._pending.clear()
            self.rematch_offered_by_peer = self.rematch_requested = False
            self._reset(str(msg.get("start_fen", START_FEN)), list(msg.get("moves", [])))
            self._emit("new_game")
        elif t == P.T.REMATCH_REQ:
            self.rematch_offered_by_peer = True
            self._emit("rematch_offer")
