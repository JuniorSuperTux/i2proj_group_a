"""Global configuration & spec constants (CLAUDE.md Sections 1-2)."""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSET_DIR = os.path.join(ROOT_DIR, "assets")
SHADER_DIR = os.path.join(ASSET_DIR, "shaders")
FONT_DIR = os.path.join(ASSET_DIR, "fonts")
PROFILE_PATH = os.path.join(os.path.expanduser("~"), ".xianqi_chaos.json")

# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------
TITLE = "XIANQI: CHAOS"
WINDOW_W = 1600
WINDOW_H = 900
TARGET_FPS = 60          # legacy; frame pacing uses MAX_FPS (20.12)
MAX_FPS = 144
MSAA_4X = True
FXAA_DEFAULT = False   # toggle in-game with F2 (renders 3D via an offscreen pass)

# ---------------------------------------------------------------------------
# Palette (RGBA tuples)
# ---------------------------------------------------------------------------
VOID_BG = (3, 3, 5, 255)               # #030305
RED_ACCENT = (255, 42, 75, 255)        # #FF2A4B
CYAN_ACCENT = (0, 229, 255, 255)       # #00E5FF
GOLD = (255, 196, 92, 255)
TEXT = (246, 241, 230, 255)
TEXT_DIM = (200, 194, 184, 255)       # brighter for contrast on the void (21.3)
TEXT_FAINT = (146, 142, 154, 255)

SUN_LIGHT = (255, 242, 220)            # warm spotlight
AQUA_BOUNCE = (10, 40, 60)             # cool river reflection

# ---------------------------------------------------------------------------
# 3D board layout (world units; 1 unit = 1 grid step)
# ---------------------------------------------------------------------------
RIVER_GAP = 2.0          # world distance between rows 4 and 5 ("2-row gap")
PLATEAU_MARGIN = 0.75    # wood beyond the outer grid lines
PLATEAU_THICKNESS = 0.55
PLATEAU_BEVEL = 0.06
# (34) False = every duel uses the original floating wooden test arena (CLAUDE.md 13.5) with its
# flat floor and square walls / pillars; True = the per-battlefield 3D arena models
# (assets/models/arena_<area>_<env>.glb) and their sculpted terrain.
CUSTOM_ARENAS = True
WATER_LEVEL = -0.20

PIECE_RADIUS = 0.42
PIECE_HEIGHT = 0.24
PIECE_BEVEL = 0.08       # Section 1.3: rounded edge bevel R = 0.08
PIECE_SEGMENTS = 64      # Section 1.3: N >= 64 circumferential segments

SPOT_HEIGHT = 14.0
SPOT_INNER_DEG = 25.0
SPOT_OUTER_DEG = 42.0
SHADOW_MAP_SIZE = 2048

# ---------------------------------------------------------------------------
# Networking
# ---------------------------------------------------------------------------
GAME_PORT = 47800             # ENet game port (falls back to +1..+9)
DISCOVERY_PORT = 47777        # UDP broadcast beacons for LAN discovery
BEACON_INTERVAL = 1.0         # seconds between host beacons
LOBBY_EXPIRY = 3.5            # seconds before a silent lobby disappears
CONNECT_TIMEOUT = 6.0
HOVER_SEND_HZ = 12.0
