"""Local LAN lobby discovery over UDP broadcast.

Hosts run a `LobbyBeacon` that announces the lobby once per second to the
broadcast address, every local /24 directed-broadcast address and loopback (so
two instances on one PC can find each other). Joiners run a `LobbyBrowser`
bound to the discovery port that collects beacons and expires silent ones.
"""

from __future__ import annotations

import json
import socket
import time
import uuid
from dataclasses import dataclass
from typing import Optional

from .. import config
from . import protocol as P


def local_ipv4_addresses() -> list[str]:
    ips: list[str] = []
    try:
        # Connecting a UDP socket sends nothing; it just picks the outbound interface.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return [ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254.")] or ["127.0.0.1"]


def broadcast_targets() -> list[str]:
    targets = ["255.255.255.255", "127.0.0.1"]
    for ip in local_ipv4_addresses():
        parts = ip.split(".")
        if len(parts) == 4 and ip != "127.0.0.1":
            directed = ".".join(parts[:3] + ["255"])
            if directed not in targets:
                targets.append(directed)
    return targets


@dataclass
class LobbyInfo:
    lobby_id: str
    name: str
    address: str
    port: int
    players: int
    state: str          # "open" | "full" | "in_game"
    version: int
    last_seen: float
    env: str = "sea"
    unrestricted: bool = True
    host_side: int = 0
    piece_style: str = "text"
    timer_minutes: int = 0
    christmas: bool = False

    @property
    def joinable(self) -> bool:
        return self.state == "open" and self.version == P.PROTOCOL_VERSION


class LobbyBeacon:
    def __init__(self, name: str, game_port: int, discovery_port: int = config.DISCOVERY_PORT,
                 unrestricted: bool = True, host_side: int = 0, piece_style: str = "text",
                 timer_minutes: int = 0) -> None:
        self.lobby_id = uuid.uuid4().hex[:10]
        self.name = P.clean_name(name)
        self.game_port = game_port
        self.discovery_port = discovery_port
        self.players = 1
        self.state = "open"
        self.env = "sea"
        self.unrestricted = bool(unrestricted)
        self.host_side = int(host_side)
        self.piece_style = P.clean_piece_style(piece_style)
        self.timer_minutes = P.clean_timer_minutes(timer_minutes)
        self.christmas = False      # SKY dressed for Christmas
        self._targets = broadcast_targets()
        self._next = 0.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.setblocking(False)

    def payload(self) -> bytes:
        return json.dumps(
            {
                "g": P.GAME_ID,
                "v": P.PROTOCOL_VERSION,
                "id": self.lobby_id,
                "name": self.name,
                "port": self.game_port,
                "players": self.players,
                "state": self.state,
                "env": self.env,
                "unrestricted": self.unrestricted,
                "host_side": self.host_side,
                "piece_style": self.piece_style,
                "timer_minutes": self.timer_minutes,
                "christmas": self.christmas,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")

    def update(self, now: Optional[float] = None, force: bool = False) -> None:
        now = time.monotonic() if now is None else now
        if not force and now < self._next:
            return
        self._next = now + config.BEACON_INTERVAL
        data = self.payload()
        for target in self._targets:
            try:
                self.sock.sendto(data, (target, self.discovery_port))
            except OSError:
                pass  # unreachable interface; ignore

    def close(self) -> None:
        # Announce closure so browsers drop us immediately.
        self.state = "closed"
        self.update(force=True)
        try:
            self.sock.close()
        except OSError:
            pass


class LobbyBrowser:
    def __init__(self, discovery_port: int = config.DISCOVERY_PORT) -> None:
        self.lobbies: dict[str, LobbyInfo] = {}
        self.error = ""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.sock.bind(("", discovery_port))
        except OSError as exc:
            self.error = f"discovery port {discovery_port} unavailable ({exc.strerror or exc})"
        self.sock.setblocking(False)

    def poll(self, now: Optional[float] = None) -> list[LobbyInfo]:
        now = time.monotonic() if now is None else now
        if not self.error:
            for _ in range(128):
                try:
                    data, (addr, _port) = self.sock.recvfrom(2048)
                except (BlockingIOError, InterruptedError):
                    break
                except OSError:
                    break  # e.g. WSAECONNRESET from an ICMP unreachable
                self._ingest(data, addr, now)
        for key in [k for k, v in self.lobbies.items() if now - v.last_seen > config.LOBBY_EXPIRY]:
            del self.lobbies[key]
        return sorted(self.lobbies.values(), key=lambda l: (not l.joinable, l.name.lower(), l.address))

    def _ingest(self, data: bytes, addr: str, now: float) -> None:
        try:
            msg = json.loads(data.decode("utf-8"))
            if not isinstance(msg, dict) or msg.get("g") != P.GAME_ID:
                return
            lobby_id = str(msg["id"])[:32]
            port = int(msg["port"])
            if not 0 < port < 65536:
                return
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            return
        # Beacons sent to both loopback and the LAN arrive twice; keep the LAN address.
        prev = self.lobbies.get(lobby_id)
        if prev is not None and addr.startswith("127.") and not prev.address.startswith("127."):
            addr = prev.address
        if msg.get("state") == "closed":
            self.lobbies.pop(lobby_id, None)
            return
        self.lobbies[lobby_id] = LobbyInfo(
            lobby_id=lobby_id,
            name=P.clean_name(msg.get("name")),
            address=addr,
            port=port,
            players=int(msg.get("players", 1)) if str(msg.get("players", 1)).isdigit() else 1,
            state=str(msg.get("state", "open"))[:16],
            version=int(msg.get("v", 0)) if str(msg.get("v", 0)).isdigit() else 0,
            last_seen=now,
            env=P.clean_env(msg.get("env")),
            unrestricted=bool(msg.get("unrestricted", True)),
            host_side=int(msg.get("host_side", 0)) if str(msg.get("host_side", 0)).isdigit() else 0,
            piece_style=P.clean_piece_style(msg.get("piece_style")),
            timer_minutes=P.clean_timer_minutes(msg.get("timer_minutes", 0)),
            christmas=msg.get("christmas") is True,
        )

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass
