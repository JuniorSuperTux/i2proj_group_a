"""ENet transport sessions (non-blocking; pumped once per frame).

HostSession  — binds the game port, accepts exactly one opponent, politely
               rejects anyone else ("lobby full"). After the opponent drops it
               accepts a new connection, which the match link may resume with a
               token (CLAUDE.md 15.4).
ClientSession — connects to a host address with a timeout; optionally resumes.

Both expose `poll() -> list[NetEvent]` and `send(msg, reliable=True)`.
"""

from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Optional

import enet

from .. import config
from . import protocol as P

log = logging.getLogger("xianqi.net")

PENDING_HANDSHAKE_TIMEOUT = 3.0   # s a secondary peer has to present a valid resume token
FAST_PING_INTERVAL = 0.20         # s between pings while converging off ENet's 500 ms default
STEADY_PING_INTERVAL = 0.50       # s between keepalive pings once RTT has converged


@dataclass
class NetEvent:
    kind: str                     # "connect" | "disconnect" | "message"
    msg: dict = field(default_factory=dict)
    address: str = ""


def _peer_addr(peer) -> str:
    try:
        return str(peer.address)
    except Exception:  # pragma: no cover - defensive
        return "?"


class _Endpoint:
    def __init__(self) -> None:
        self.host: Optional[enet.Host] = None
        self.peer: Optional[enet.Peer] = None
        self.closed = False
        self._connect_at = 0.0
        self._ping_at = 0.0

    @property
    def connected(self) -> bool:
        return self.peer is not None and self.peer.state == enet.PEER_STATE_CONNECTED

    @property
    def ping_ms(self) -> int:
        if not self.connected:
            return -1
        try:
            return int(self.peer.roundTripTime)
        except Exception:
            return -1

    def _maybe_ping(self) -> None:
        if not self.connected:
            return
        now = time.monotonic()
        rtt = self.ping_ms
        # ENet initializes roundTripTime to 500 ms until the first pong arrives: ping faster
        # during the first 2 seconds so HUD ping and lag compensation converge immediately.
        interval = FAST_PING_INTERVAL if (rtt == 500 or now - self._connect_at < 2.0) else STEADY_PING_INTERVAL
        if now - self._ping_at >= interval:
            self._ping_at = now
            try:
                self.peer.ping()
            except Exception:
                pass

    def send(self, msg: dict, reliable: bool = True) -> bool:
        if not self.connected:
            return False
        data = P.encode(msg)
        if reliable:
            pkt = enet.Packet(data, enet.PACKET_FLAG_RELIABLE)
            ch = P.CH_RELIABLE
        else:
            pkt = enet.Packet(data, enet.PACKET_FLAG_UNSEQUENCED)
            ch = P.CH_UNRELIABLE
        return self.peer.send(ch, pkt) == 0

    def _service(self) -> list:
        if self.host is None:
            return []
        self._maybe_ping()
        events = []
        # Drain every pending event without blocking the render loop.
        for _ in range(256):
            ev = self.host.service(0)
            if ev.type == enet.EVENT_TYPE_NONE:
                break
            events.append(ev)
        return events

    def flush(self) -> None:
        if self.host is not None:
            self.host.flush()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.peer is not None and self.peer.state == enet.PEER_STATE_CONNECTED:
            try:
                self.send(P.simple(P.T.BYE))
                self.flush()
                self.peer.disconnect()
                # Give ENet a moment to deliver the BYE + disconnect.
                deadline = time.monotonic() + 0.15
                while time.monotonic() < deadline and self.host is not None:
                    if self.host.service(10).type == enet.EVENT_TYPE_DISCONNECT:
                        break
            except Exception:  # pragma: no cover
                pass
        self.peer = None
        self.host = None


class HostSession(_Endpoint):
    def __init__(self, name: str, port: int = config.GAME_PORT, port_tries: int = 10) -> None:
        super().__init__()
        self.name = P.clean_name(name)
        self.port = 0
        self.guest_name = ""
        self.host_side = 0  # 0 = Red, 1 = Black
        self.env = "sea"    # current battlefield selected by host
        self.piece_style = "text"  # "text" | "icon"
        self.timer_minutes = 0     # 0 = disabled; else 3/5/10/15/20
        self.christmas = False     # SKY dressed for Christmas
        self.resume_token = ""  # set by HostLink once a match starts: allows token-authenticated reconnect
        self._peer_index = -1
        self._pending: dict[int, tuple[enet.Peer, float]] = {}  # incomingPeerID -> (peer, connected_at)
        last_err: Optional[Exception] = None
        for p in range(port, port + port_tries):
            try:
                self.host = enet.Host(enet.Address(b"0.0.0.0", p), 4, P.CHANNELS, 0, 0)
                self.port = p
                break
            except (IOError, OSError, MemoryError) as exc:
                last_err = exc
        if self.host is None:
            raise OSError(f"could not bind any game port {port}-{port + port_tries - 1}: {last_err}")
        log.info("hosting on UDP %d", self.port)

    @property
    def has_guest(self) -> bool:
        return self.connected and bool(self.guest_name)

    def _reject_peer(self, peer: enet.Peer, reason: str) -> None:
        try:
            peer.send(P.CH_RELIABLE, enet.Packet(P.encode(P.reject(reason)), enet.PACKET_FLAG_RELIABLE))
            self.flush()
            peer.disconnect_later()
        except Exception:
            pass

    def _expire_pending(self, now: float) -> None:
        for pid, (peer, t0) in list(self._pending.items()):
            if now - t0 > PENDING_HANDSHAKE_TIMEOUT:
                self._pending.pop(pid, None)
                self._reject_peer(peer, "lobby full")

    def poll(self) -> list[NetEvent]:
        out: list[NetEvent] = []
        now = time.monotonic()
        self._expire_pending(now)
        for ev in self._service():
            pid = ev.peer.incomingPeerID
            if ev.type == enet.EVENT_TYPE_CONNECT:
                if self.peer is not None and self.peer.state == enet.PEER_STATE_CONNECTED:
                    if self.resume_token:
                        # A match is live: let the incoming peer present HELLO{resume} in case the
                        # guest re-dialed before ENet timed out its stale dead socket.
                        self._pending[pid] = (ev.peer, now)
                        continue
                    # Lobby is full: tell them and drop.
                    self._reject_peer(ev.peer, "lobby full")
                    continue
                self.peer = ev.peer
                self._peer_index = pid
                self._connect_at = now
                self.guest_name = ""
            elif ev.type == enet.EVENT_TYPE_DISCONNECT:
                if pid in self._pending:
                    self._pending.pop(pid, None)
                    continue
                if self.peer is not None and pid == self._peer_index:
                    self.peer = None
                    name, self.guest_name = self.guest_name, ""
                    out.append(NetEvent("disconnect", {"name": name}, _peer_addr(ev.peer)))
            elif ev.type == enet.EVENT_TYPE_RECEIVE:
                if pid in self._pending:
                    try:
                        msg = P.decode(ev.packet.data)
                    except P.ProtocolError as exc:
                        log.warning("dropping bad packet from pending peer: %s", exc)
                        continue
                    if msg["t"] != P.T.HELLO:
                        continue
                    self._pending.pop(pid, None)
                    if msg.get("ver") != P.PROTOCOL_VERSION:
                        self._reject_peer(ev.peer, f"version mismatch (host v{P.PROTOCOL_VERSION})")
                        continue
                    resume = msg.get("resume") if isinstance(msg.get("resume"), str) else ""
                    if self.resume_token and resume and secrets.compare_digest(resume, self.resume_token):
                        # Valid resume token: replace the stale peer seamlessly.
                        old = self.peer
                        if old is not None and old.incomingPeerID != pid:
                            try:
                                old.reset()
                            except Exception:
                                pass
                        self.peer = ev.peer
                        self._peer_index = pid
                        self._connect_at = now
                        self.guest_name = P.clean_name(msg.get("name"))
                        guest_side = 1 - int(self.host_side)
                        self.send(P.welcome(guest_side, self.name, resumed=True, env=self.env,
                                            piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                                            christmas=self.christmas))
                        self.flush()
                        out.append(NetEvent("connect", {"name": self.guest_name, "resume": resume,
                                                        "side": guest_side, "replaced": True}, _peer_addr(ev.peer)))
                    else:
                        self._reject_peer(ev.peer, "lobby full")
                    continue
                if self.peer is None or pid != self._peer_index:
                    continue
                try:
                    msg = P.decode(ev.packet.data)
                except P.ProtocolError as exc:
                    log.warning("dropping bad packet: %s", exc)
                    continue
                if msg["t"] == P.T.HELLO:
                    if msg.get("ver") != P.PROTOCOL_VERSION:
                        self._reject_peer(ev.peer, f"version mismatch (host v{P.PROTOCOL_VERSION})")
                        self.peer = None
                        continue
                    resume = msg.get("resume") if isinstance(msg.get("resume"), str) else ""
                    if self.resume_token and not (resume and secrets.compare_digest(resume, self.resume_token)):
                        self._reject_peer(ev.peer, "lobby full")
                        self.peer = None
                        continue
                    self.guest_name = P.clean_name(msg.get("name"))
                    guest_side = 1 - int(self.host_side)
                    self.send(P.welcome(guest_side, self.name, resumed=bool(resume), env=self.env,
                                        piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                                            christmas=self.christmas))
                    self.flush()
                    out.append(NetEvent("connect", {"name": self.guest_name, "resume": resume, "side": guest_side}, _peer_addr(ev.peer)))
                    continue
                if msg["t"] == P.T.BYE:
                    # Graceful leave: report now rather than waiting for ENet's timeout.
                    name, self.guest_name = self.guest_name, ""
                    self.peer.disconnect_later()
                    self.peer = None
                    out.append(NetEvent("disconnect", {"name": name}, _peer_addr(ev.peer)))
                    continue
                if not self.guest_name:
                    continue  # ignore traffic before handshake
                out.append(NetEvent("message", msg, _peer_addr(ev.peer)))
        return out

    def kick(self) -> None:
        if self.peer is not None:
            self.peer.disconnect_later()
            self.peer = None
            self.guest_name = ""


class ClientSession(_Endpoint):
    """States: connecting -> handshaking -> joined | failed."""

    def __init__(self, name: str, address: str, port: int, resume: str = "") -> None:
        super().__init__()
        self.name = P.clean_name(name)
        self.resume = resume
        self.address = address
        self.port = port
        self.state = "connecting"
        self.error = ""
        self.host_name = ""
        self.side = 1
        self.env = ""
        self.piece_style = ""
        self.timer_minutes = 0
        self.christmas = False
        self._t0 = time.monotonic()
        self.host = enet.Host(None, 1, P.CHANNELS, 0, 0)
        self.peer = self.host.connect(enet.Address(address.encode(), port), P.CHANNELS, 0)

    def _fail(self, why: str) -> None:
        self.state = "failed"
        self.error = why
        if self.peer is not None:
            try:
                self.peer.reset()
            except Exception:
                pass
        self.peer = None

    def poll(self) -> list[NetEvent]:
        out: list[NetEvent] = []
        if self.state in ("connecting", "handshaking") and time.monotonic() - self._t0 > config.CONNECT_TIMEOUT:
            self._fail("connection timed out")
            out.append(NetEvent("disconnect", {"reason": self.error}))
            return out
        for ev in self._service():
            if ev.type == enet.EVENT_TYPE_CONNECT:
                self.state = "handshaking"
                self._connect_at = time.monotonic()
                self.send(P.hello(self.name, self.resume))
                self.flush()
            elif ev.type == enet.EVENT_TYPE_DISCONNECT:
                reason = self.error or ("connection refused" if self.state == "connecting" else "host left")
                self.state = "failed"
                self.error = reason
                self.peer = None
                out.append(NetEvent("disconnect", {"reason": reason}))
            elif ev.type == enet.EVENT_TYPE_RECEIVE:
                try:
                    msg = P.decode(ev.packet.data)
                except P.ProtocolError as exc:
                    log.warning("dropping bad packet: %s", exc)
                    continue
                t = msg["t"]
                if t == P.T.WELCOME:
                    self.state = "joined"
                    self.host_name = P.clean_name(msg.get("host_name"))
                    try:
                        side = int(msg.get("side", 1))
                        self.side = side if side in (0, 1) else 1
                    except (ValueError, TypeError):
                        self.side = 1
                    if "env" in msg:
                        self.env = P.clean_env(msg.get("env"))
                    if "piece_style" in msg:
                        self.piece_style = P.clean_piece_style(msg.get("piece_style"))
                    if "timer_minutes" in msg:
                        self.timer_minutes = P.clean_timer_minutes(msg.get("timer_minutes"))
                    self.christmas = msg.get("christmas") is True
                    ev_data = {"name": self.host_name, "resumed": bool(msg.get("resumed")), "side": self.side}
                    if self.env:
                        ev_data["env"] = self.env
                    if self.piece_style:
                        ev_data["piece_style"] = self.piece_style
                    if "timer_minutes" in msg:
                        ev_data["timer_minutes"] = self.timer_minutes
                    ev_data["christmas"] = self.christmas
                    out.append(NetEvent("connect", ev_data))
                elif t == P.T.REJECT:
                    self.error = str(msg.get("reason", "rejected"))[:80]
                elif t == P.T.BYE:
                    self.error = "host left"
                    self.state = "failed"
                    self.peer.disconnect_later()
                    self.peer = None
                    out.append(NetEvent("disconnect", {"reason": self.error}))
                else:
                    out.append(NetEvent("message", msg))
        return out
