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
import time
from dataclasses import dataclass, field
from typing import Optional

import enet

from .. import config
from . import protocol as P

log = logging.getLogger("xianqi.net")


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
        self._peer_index = -1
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

    def poll(self) -> list[NetEvent]:
        out: list[NetEvent] = []
        for ev in self._service():
            if ev.type == enet.EVENT_TYPE_CONNECT:
                if self.peer is not None and self.peer.state == enet.PEER_STATE_CONNECTED:
                    # Lobby is full: tell them and drop.
                    ev.peer.send(P.CH_RELIABLE, enet.Packet(P.encode(P.reject("lobby full")), enet.PACKET_FLAG_RELIABLE))
                    ev.peer.disconnect_later()
                    continue
                self.peer = ev.peer
                self._peer_index = ev.peer.incomingPeerID
                self.guest_name = ""
            elif ev.type == enet.EVENT_TYPE_DISCONNECT:
                if self.peer is not None and ev.peer.incomingPeerID == self._peer_index:
                    self.peer = None
                    name, self.guest_name = self.guest_name, ""
                    out.append(NetEvent("disconnect", {"name": name}, _peer_addr(ev.peer)))
            elif ev.type == enet.EVENT_TYPE_RECEIVE:
                if self.peer is None or ev.peer.incomingPeerID != self._peer_index:
                    continue
                try:
                    msg = P.decode(ev.packet.data)
                except P.ProtocolError as exc:
                    log.warning("dropping bad packet: %s", exc)
                    continue
                if msg["t"] == P.T.HELLO:
                    if msg.get("ver") != P.PROTOCOL_VERSION:
                        self.send(P.reject(f"version mismatch (host v{P.PROTOCOL_VERSION})"))
                        self.peer.disconnect_later()
                        self.peer = None
                        continue
                    self.guest_name = P.clean_name(msg.get("name"))
                    resume = msg.get("resume") if isinstance(msg.get("resume"), str) else ""
                    guest_side = 1 - int(self.host_side)
                    self.send(P.welcome(guest_side, self.name, resumed=bool(resume)))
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
        self._t0 = time.monotonic()
        self.host = enet.Host(None, 1, P.CHANNELS, 0, 0)
        self.peer = self.host.connect(enet.Address(address.encode(), port), P.CHANNELS, 0)

    @property
    def connected(self) -> bool:  # type: ignore[override]
        return self.peer is not None and self.peer.state == enet.PEER_STATE_CONNECTED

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
                self.send(P.hello(self.name, self.resume))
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
                    self.side = int(msg.get("side", 1))
                    out.append(NetEvent("connect", {"name": self.host_name, "resumed": bool(msg.get("resumed")), "side": self.side}))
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
