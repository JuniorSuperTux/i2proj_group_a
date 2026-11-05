"""
LAN Discovery module for XIANQI: CHAOS.
Host broadcasts discovery beacons over UDP port 9999 every 1.0s.
Clients listen and list available LAN lobbies with IP, port, ping, and name.
Supports SO_REUSEPORT and loopback routing for seamless local machine testing.
"""

import socket
import json
import time
from typing import Dict, Optional, Tuple
from src.config import DISCOVERY_BROADCAST_PORT, DISCOVERY_INTERVAL_SEC


def get_local_ip() -> str:
    """Discovers machine's primary local LAN IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class LanBeaconBroadcaster:
    """Runs on host to broadcast lobby availability to local LAN and loopback."""

    def __init__(self, lobby_name: str, host_port: int, broadcast_port: int = DISCOVERY_BROADCAST_PORT):
        self.lobby_name = lobby_name
        self.host_port = host_port
        self.broadcast_port = broadcast_port
        self.local_ip = get_local_ip()
        self.last_broadcast_time = 0.0
        self.socket: Optional[socket.socket] = None
        self._init_socket()

    def _init_socket(self):
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.socket.setblocking(False)
        except Exception as e:
            print(f"[LanBeaconBroadcaster] Failed to init socket: {e}")
            self.socket = None

    def update(self, player_count: int = 1) -> None:
        """Call in engine tick. Broadcasts every 1.0s."""
        now = time.time()
        if now - self.last_broadcast_time < DISCOVERY_INTERVAL_SEC:
            return
        if not self.socket:
            return

        payload = json.dumps({
            "game": "XIANQI_CHAOS",
            "lobby_name": self.lobby_name,
            "host_ip": self.local_ip,
            "port": self.host_port,
            "players": player_count,
            "timestamp": now
        }).encode("utf-8")

        # Send to general broadcast
        try:
            self.socket.sendto(payload, ("<broadcast>", self.broadcast_port))
        except Exception:
            pass

        # Also send to loopback for single-machine multi-instance testing
        try:
            self.socket.sendto(payload, ("127.0.0.1", self.broadcast_port))
        except Exception:
            pass

        self.last_broadcast_time = now

    def close(self):
        if self.socket:
            try:
                self.socket.close()
            except Exception:
                pass
            self.socket = None


class LanDiscoveryListener:
    """Runs on client to discover local LAN lobbies."""

    def __init__(self, listen_port: int = DISCOVERY_BROADCAST_PORT):
        self.listen_port = listen_port
        self.discovered_lobbies: Dict[str, dict] = {}
        self.socket: Optional[socket.socket] = None
        self._init_socket()

    def _init_socket(self):
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # Enable SO_REUSEPORT on Linux/BSD to allow host and client or multiple clients on one machine
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except Exception:
                    pass
            self.socket.bind(("", self.listen_port))
            self.socket.setblocking(False)
        except Exception as e:
            print(f"[LanDiscoveryListener] Failed to bind port {self.listen_port}: {e}")
            self.socket = None

    def poll(self) -> Dict[str, dict]:
        """Poll incoming broadcast datagrams and update active lobbies."""
        if not self.socket:
            return self.discovered_lobbies

        now = time.time()
        while True:
            try:
                data, addr = self.socket.recvfrom(2048)
                payload = json.loads(data.decode("utf-8"))
                if payload.get("game") == "XIANQI_CHAOS":
                    # Use provided host_ip or socket sender ip
                    host_ip = payload.get("host_ip") or addr[0]
                    port = payload.get("port", 8888)
                    key = f"{host_ip}:{port}"
                    ping_approx = max(1, int((now - payload.get("timestamp", now)) * 1000))
                    self.discovered_lobbies[key] = {
                        "ip": host_ip,
                        "port": port,
                        "name": payload.get("lobby_name", "Battle Lobby"),
                        "players": payload.get("players", 1),
                        "last_seen": now,
                        "ping": ping_approx
                    }
            except (BlockingIOError, socket.error):
                break
            except Exception:
                break

        # Prune lobbies not seen in the last 3.5 seconds
        stale_keys = [k for k, v in self.discovered_lobbies.items() if now - v["last_seen"] > 3.5]
        for k in stale_keys:
            del self.discovered_lobbies[k]

        return self.discovered_lobbies

    def close(self):
        if self.socket:
            try:
                self.socket.close()
            except Exception:
                pass
            self.socket = None
