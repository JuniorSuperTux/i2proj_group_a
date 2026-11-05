"""
PyENet Network Manager for XIANQI: CHAOS.
Handles Host-Authoritative server or connected client, channel routing, and packet queues.
"""

import enet
from typing import Optional, Callable, Dict, List, Tuple
from src.config import NET_CHANNEL_RELIABLE, NET_CHANNEL_UNRELIABLE, DEFAULT_NET_PORT
from src.network.protocol import (
    FrameSyncPacket, ActionEventPacket, BoardEventPacket,
    HEADER_FRAME_SYNC, HEADER_ACTION_EVENT, HEADER_BOARD_MOVE
)


class NetworkManager:
    """Manages low-latency UDP communication using ENet."""

    def __init__(self, is_host: bool = False, host_ip: str = "127.0.0.1", port: int = DEFAULT_NET_PORT):
        self.is_host = is_host
        self.host_ip = host_ip
        self.port = port
        self.host: Optional[enet.Host] = None
        self.peer: Optional[enet.Peer] = None
        self.connected_peers: List[enet.Peer] = []
        self.is_connected: bool = False

        # Incoming packet buffers
        self.incoming_frame_syncs: List[FrameSyncPacket] = []
        self.incoming_action_events: List[ActionEventPacket] = []
        self.incoming_board_events: List[BoardEventPacket] = []

        self._start()

    def _start(self):
        if self.is_host:
            address = enet.Address(b"0.0.0.0", self.port)
            # Up to 4 peers (2 players + observers), 2 channels (0: reliable, 1: unreliable)
            self.host = enet.Host(address, 4, 2, 0, 0)
            print(f"[NetworkManager] ENet Host listening on port {self.port}")
        else:
            # Client: pass None for address
            self.host = enet.Host(None, 1, 2, 0, 0)
            target_addr = enet.Address(self.host_ip.encode("utf-8"), self.port)
            self.peer = self.host.connect(target_addr, 2)
            print(f"[NetworkManager] ENet Client connecting to {self.host_ip}:{self.port}...")

    def update(self) -> None:
        """Service network events non-blocking."""
        if not self.host:
            return

        while True:
            event = self.host.service(0)
            if event.type == enet.EVENT_TYPE_NONE:
                break
            elif event.type == enet.EVENT_TYPE_CONNECT:
                self.is_connected = True
                if self.is_host:
                    self.connected_peers.append(event.peer)
                    print(f"[NetworkManager] Host: Client connected from {event.peer.address}")
                else:
                    print(f"[NetworkManager] Client: Successfully connected to host")
            elif event.type == enet.EVENT_TYPE_DISCONNECT:
                if self.is_host:
                    if event.peer in self.connected_peers:
                        self.connected_peers.remove(event.peer)
                    print(f"[NetworkManager] Host: Client disconnected {event.peer.address}")
                else:
                    self.is_connected = False
                    print(f"[NetworkManager] Client: Disconnected from host")
            elif event.type == enet.EVENT_TYPE_RECEIVE:
                self._handle_packet(event.channelID, event.packet.data)

    def _handle_packet(self, channel_id: int, data: bytes) -> None:
        if len(data) < 4:
            return
        # Inspect first 4 bytes header (big endian uint)
        import struct
        header = struct.unpack("!I", data[:4])[0]
        if header == HEADER_FRAME_SYNC:
            try:
                pkt = FrameSyncPacket.unpack(data)
                self.incoming_frame_syncs.append(pkt)
            except Exception as e:
                print(f"[NetworkManager] Error unpacking FrameSync: {e}")
        elif header == HEADER_ACTION_EVENT:
            try:
                pkt = ActionEventPacket.unpack(data)
                self.incoming_action_events.append(pkt)
            except Exception as e:
                print(f"[NetworkManager] Error unpacking ActionEvent: {e}")
        elif header == HEADER_BOARD_MOVE:
            try:
                pkt = BoardEventPacket.unpack(data)
                self.incoming_board_events.append(pkt)
            except Exception as e:
                print(f"[NetworkManager] Error unpacking BoardEvent: {e}")

    def send_frame_sync(self, pkt: FrameSyncPacket) -> None:
        """Send 32-byte frame sync on Unreliable Channel 1."""
        data = pkt.pack()
        packet = enet.Packet(data, enet.PACKET_FLAG_UNRELIABLE_FRAGMENT)
        self._broadcast(NET_CHANNEL_UNRELIABLE, packet)

    def send_action_event(self, pkt: ActionEventPacket) -> None:
        """Send 16-byte action event on Reliable Channel 0."""
        data = pkt.pack()
        packet = enet.Packet(data, enet.PACKET_FLAG_RELIABLE)
        self._broadcast(NET_CHANNEL_RELIABLE, packet)

    def send_board_event(self, pkt: BoardEventPacket) -> None:
        """Send board phase event on Reliable Channel 0."""
        data = pkt.pack()
        packet = enet.Packet(data, enet.PACKET_FLAG_RELIABLE)
        self._broadcast(NET_CHANNEL_RELIABLE, packet)

    def _broadcast(self, channel: int, packet: enet.Packet) -> None:
        if self.is_host:
            for p in self.connected_peers:
                p.send(channel, packet)
        elif self.peer and self.is_connected:
            self.peer.send(channel, packet)

    def close(self):
        if self.host:
            if self.peer and self.is_connected:
                self.peer.disconnect_now()
            self.host = None
            self.is_connected = False
