"""
Global configuration and aesthetic constants for XIANQI: CHAOS.
Compliant with technical specification in SPECS.md.
"""

from dataclasses import dataclass
from typing import Tuple

# -----------------------------------------------------------------------------
# Window & Engine Configuration
# -----------------------------------------------------------------------------
WINDOW_TITLE = "XIANQI: CHAOS"
DEFAULT_WINDOW_WIDTH = 1280
DEFAULT_WINDOW_HEIGHT = 720
TARGET_FPS = 60
FIXED_DELTA_TIME = 1.0 / 60.0

# -----------------------------------------------------------------------------
# Global Dark Aesthetic Standard (Section 1.2)
# -----------------------------------------------------------------------------
# Deep Obsidian clear color: #040406 (RGBA: 4, 4, 6, 255)
COLOR_OBSIDIAN = (4, 4, 6, 255)

# Translucent Midnight Glass container: #0A0A12 (RGBA: 10, 10, 18, 220)
COLOR_MIDNIGHT_GLASS = (10, 10, 18, 220)

# Neon Accent Colors
COLOR_CRIMSON_RED = (255, 42, 75, 255)      # Primary Red / Host team: #FF2A4B
COLOR_CYAN_BLUE = (0, 229, 255, 255)        # Primary Cyan / Client team: #00E5FF
COLOR_VIOLET = (157, 0, 255, 255)           # Energy Violet: #9D00FF
COLOR_TEXT_WHITE = (230, 235, 245, 255)     # Off-white readability text
COLOR_TEXT_MUTED = (120, 130, 150, 255)     # Subtle labels
COLOR_NEON_GREEN = (0, 255, 128, 255)       # Target destination rings / indicators
COLOR_JADE_GREEN = (32, 220, 130, 255)      # Jade healing orbs

# Team Color Normals for GLSL Shaders (vec3 float 0.0-1.0)
TEAM_RED_RGB = (1.0, 0.165, 0.294)
TEAM_CYAN_RGB = (0.0, 0.898, 1.0)

# -----------------------------------------------------------------------------
# Networking Engine Constants (Section 3)
# -----------------------------------------------------------------------------
DISCOVERY_BROADCAST_PORT = 9999
DISCOVERY_INTERVAL_SEC = 1.0
DEFAULT_NET_PORT = 8888
SERVER_SNAPSHOT_RATE_HZ = 30
SERVER_SNAPSHOT_INTERVAL_SEC = 1.0 / SERVER_SNAPSHOT_RATE_HZ
RECONCILIATION_POS_THRESHOLD = 0.05
RECONCILIATION_LERP_ALPHA = 0.35
LAG_COMPENSATION_BUFFER_MS = 200

# Channel IDs
NET_CHANNEL_RELIABLE = 0
NET_CHANNEL_UNRELIABLE = 1

# -----------------------------------------------------------------------------
# Board & Camera Constants (Section 4 & 5)
# -----------------------------------------------------------------------------
BOARD_COLS = 9
BOARD_ROWS = 10
BOARD_TILE_SIZE = 1.2
CAMERA_TARGET = (4.5, 0.0, 4.5)
CAMERA_POSITION = (4.5, 12.5, 15.0)  # Isometric perspective (Y=12.5, Z=10.5+offset)
CAMERA_FOV = 45.0

# Debris generation range
DEBRIS_CHUNKS_MIN = 14
DEBRIS_CHUNKS_MAX = 22

# -----------------------------------------------------------------------------
# Combat & Physics Constants (Section 6 & 7)
# -----------------------------------------------------------------------------
GRAVITY_GROUND = 9.81
GRAVITY_AIR_STALL = 1.47  # 15% of normal gravity
AIR_STALL_VECTOR = (0.0, 0.2, 0.0)
DEFENDER_WIN_TIMEOUT_SEC = 180.0
JADE_ORB_SPAWN_INTERVAL_SEC = 45.0
JADE_ORB_HEAL_AMOUNT = 35.0
MAX_ULTIMATE_ENERGY = 100.0
