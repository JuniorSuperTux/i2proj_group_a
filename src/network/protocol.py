"""
Binary network protocol and packet serialization layout for XIANQI: CHAOS.
Matches the exact C-struct layout from SPECS.md Section 3.2.
"""

import struct
from dataclasses import dataclass
from typing import Tuple

# Magic headers for packet identification
HEADER_FRAME_SYNC = 0x58514653   # "XQFS" in hex
HEADER_ACTION_EVENT = 0x58514145 # "XQAE" in hex
HEADER_BOARD_MOVE = 0x5851424D   # "XQBM" in hex

# Event IDs for Action Event Packets
EVENT_NONE = 0
EVENT_BASIC_ATTACK = 1
EVENT_SPECIAL_ATTACK = 2
EVENT_ULTIMATE = 3
EVENT_BLOCK_START = 4
EVENT_BLOCK_END = 5
EVENT_DAMAGE_TAKEN = 6
EVENT_JADE_COLLECTED = 7
EVENT_DEATH = 8

# Board Event IDs
BOARD_EVENT_MOVE = 1
BOARD_EVENT_CAPTURE_DUEL = 2
BOARD_EVENT_SHATTER = 3
BOARD_EVENT_QUEEN_PROMOTION = 4

# Format strings:
# Frame Sync: Header(4B uint), PosX, PosY, PosZ (3x 4B float), VelX, VelY, VelZ (3x 4B float), AirHoverTimer (4B float)
# Total size: 4 + 12 + 12 + 4 = 32 bytes
FMT_FRAME_SYNC = "!I fff fff f"
SIZE_FRAME_SYNC = struct.calcsize(FMT_FRAME_SYNC)
assert SIZE_FRAME_SYNC == 32, f"FrameSync struct size must be exactly 32 bytes, got {SIZE_FRAME_SYNC}"

# Action Event: Header(4B uint), EventID(2B ushort), SkillSlot(2B ushort), TargetID(4B uint), Value(4B float)
# Total size: 4 + 2 + 2 + 4 + 4 = 16 bytes
FMT_ACTION_EVENT = "!I H H I f"
SIZE_ACTION_EVENT = struct.calcsize(FMT_ACTION_EVENT)
assert SIZE_ACTION_EVENT == 16, f"ActionEvent struct size must be exactly 16 bytes, got {SIZE_ACTION_EVENT}"

# Board Move Packet: Header(4B uint), EventID(2B ushort), FromX(1B), FromY(1B), ToX(1B), ToY(1B), PieceID(2B), Value(4B)
# Total size: 4 + 2 + 4 + 2 + 4 = 16 bytes
FMT_BOARD_EVENT = "!I H BBBB H f"
SIZE_BOARD_EVENT = struct.calcsize(FMT_BOARD_EVENT)


@dataclass
class FrameSyncPacket:
    pos: Tuple[float, float, float]
    vel: Tuple[float, float, float]
    air_hover_timer: float
    header: int = HEADER_FRAME_SYNC

    def pack(self) -> bytes:
        return struct.pack(
            FMT_FRAME_SYNC,
            self.header,
            self.pos[0], self.pos[1], self.pos[2],
            self.vel[0], self.vel[1], self.vel[2],
            self.air_hover_timer
        )

    @classmethod
    def unpack(cls, data: bytes) -> "FrameSyncPacket":
        if len(data) < SIZE_FRAME_SYNC:
            raise ValueError(f"Packet too short for FrameSync: {len(data)} < {SIZE_FRAME_SYNC}")
        header, px, py, pz, vx, vy, vz, hover_timer = struct.unpack(FMT_FRAME_SYNC, data[:SIZE_FRAME_SYNC])
        return cls(pos=(px, py, pz), vel=(vx, vy, vz), air_hover_timer=hover_timer, header=header)


@dataclass
class ActionEventPacket:
    event_id: int
    skill_slot: int
    target_id: int
    value: float
    header: int = HEADER_ACTION_EVENT

    def pack(self) -> bytes:
        return struct.pack(
            FMT_ACTION_EVENT,
            self.header,
            self.event_id,
            self.skill_slot,
            self.target_id,
            self.value
        )

    @classmethod
    def unpack(cls, data: bytes) -> "ActionEventPacket":
        if len(data) < SIZE_ACTION_EVENT:
            raise ValueError(f"Packet too short for ActionEvent: {len(data)} < {SIZE_ACTION_EVENT}")
        header, event_id, skill_slot, target_id, value = struct.unpack(FMT_ACTION_EVENT, data[:SIZE_ACTION_EVENT])
        return cls(event_id=event_id, skill_slot=skill_slot, target_id=target_id, value=value, header=header)


@dataclass
class BoardEventPacket:
    event_id: int
    from_pos: Tuple[int, int]
    to_pos: Tuple[int, int]
    piece_id: int = 0
    value: float = 0.0
    header: int = HEADER_BOARD_MOVE

    def pack(self) -> bytes:
        return struct.pack(
            FMT_BOARD_EVENT,
            self.header,
            self.event_id,
            self.from_pos[0], self.from_pos[1],
            self.to_pos[0], self.to_pos[1],
            self.piece_id,
            self.value
        )

    @classmethod
    def unpack(cls, data: bytes) -> "BoardEventPacket":
        if len(data) < SIZE_BOARD_EVENT:
            raise ValueError(f"Packet too short for BoardEvent: {len(data)} < {SIZE_BOARD_EVENT}")
        header, event_id, fx, fy, tx, ty, piece_id, val = struct.unpack(FMT_BOARD_EVENT, data[:SIZE_BOARD_EVENT])
        return cls(event_id=event_id, from_pos=(fx, fy), to_pos=(tx, ty), piece_id=piece_id, value=val, header=header)
