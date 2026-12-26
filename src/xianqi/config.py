"""Global configuration & spec constants (CLAUDE.md Sections 1-2)."""

from __future__ import annotations

import ntpath
import os
import posixpath
import shutil
import sys
from typing import Mapping

# ---------------------------------------------------------------------------
# Paths (XDG Base Directory on Linux/POSIX, %APPDATA% on Windows,
# Application Support on macOS)
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    ROOT_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSET_DIR = os.path.join(ROOT_DIR, "assets")
SHADER_DIR = os.path.join(ASSET_DIR, "shaders")
FONT_DIR = os.path.join(ASSET_DIR, "fonts")


def raylib_path(path: str) -> bytes:
    """Encode a filesystem path for raylib's C `fopen()` / `Load*()` APIs.

    On Windows without a UTF-8 active codepage, C `fopen()` decodes `const char*`
    using the system ANSI codepage (e.g. CP950/Big5 on Traditional Chinese Windows)
    rather than UTF-8, so UTF-8 bytes for non-ASCII folders fail with ENOENT.
    """
    if sys.platform != "win32":
        return os.fsencode(path)
    if path.isascii():
        return path.encode("ascii")
    try:
        rel = os.path.relpath(path)
        if rel.isascii() and not rel.startswith(".."):
            return rel.encode("ascii")
    except ValueError:
        pass
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
        if 0 < n < len(buf) and buf.value.isascii():
            return buf.value.encode("ascii")
    except Exception:
        pass
    try:
        mb = path.encode("mbcs")
        if mb.decode("mbcs") == path:
            return mb
    except (UnicodeError, LookupError):
        pass
    return path.encode("utf-8")

APP_CONFIG_DIR_UNIX = "xianqi_chaos"
APP_CONFIG_DIR_NATIVE = "XianqiChaos"


def get_config_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: str | None = None,
) -> str:
    """Return the platform-appropriate per-user config directory.

    - Linux / POSIX: ``$XDG_CONFIG_HOME/xianqi_chaos`` when ``XDG_CONFIG_HOME`` is
      set to an absolute path (per XDG Base Directory spec), otherwise
      ``~/.config/xianqi_chaos``.
    - Windows: ``%APPDATA%\\XianqiChaos`` (falling back to ``%LOCALAPPDATA%`` or
      ``~\\AppData\\Roaming\\XianqiChaos``).
    - macOS: ``$XDG_CONFIG_HOME/xianqi_chaos`` if explicitly set to an absolute
      path, otherwise ``~/Library/Application Support/XianqiChaos``.
    """
    plat = sys.platform if platform is None else platform
    environ = os.environ if env is None else env
    user_home = os.path.expanduser("~") if home is None else home

    if plat == "win32":
        appdata = (environ.get("APPDATA") or "").strip()
        if appdata:
            return ntpath.join(appdata, APP_CONFIG_DIR_NATIVE)
        local_appdata = (environ.get("LOCALAPPDATA") or "").strip()
        if local_appdata:
            return ntpath.join(local_appdata, APP_CONFIG_DIR_NATIVE)
        return ntpath.join(user_home, "AppData", "Roaming", APP_CONFIG_DIR_NATIVE)

    xdg = (environ.get("XDG_CONFIG_HOME") or "").strip()
    if xdg and posixpath.isabs(xdg):
        return posixpath.join(xdg, APP_CONFIG_DIR_UNIX)

    if plat == "darwin":
        return posixpath.join(user_home, "Library", "Application Support", APP_CONFIG_DIR_NATIVE)

    return posixpath.join(user_home, ".config", APP_CONFIG_DIR_UNIX)


def migrate_legacy_file(legacy_path: str, target_path: str) -> bool:
    """Atomically migrate a legacy ``$HOME`` dot-config file to ``target_path``.

    Does nothing if ``target_path`` already exists or ``legacy_path`` is missing.
    Returns ``True`` if a migration took place.
    """
    if not legacy_path or not target_path:
        return False
    if os.path.abspath(legacy_path) == os.path.abspath(target_path):
        return False
    if os.path.isfile(target_path) or not os.path.isfile(legacy_path):
        return False
    tmp_path = target_path + ".migrate.tmp"
    try:
        parent = os.path.dirname(os.path.abspath(target_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copy2(legacy_path, tmp_path)
        os.replace(tmp_path, target_path)
    except OSError:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False
    try:
        os.remove(legacy_path)
    except OSError:
        pass
    return True


CONFIG_DIR = get_config_dir()
PROFILE_PATH = os.path.join(CONFIG_DIR, "profile.json")
AUDIO_CONFIG_PATH = os.path.join(CONFIG_DIR, "audio.json")
LEGACY_PROFILE_PATH = os.path.join(os.path.expanduser("~"), ".xianqi_chaos.json")
LEGACY_AUDIO_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".xianqi_audio.json")

# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------
TITLE = "XIANQI: CHAOS"
WINDOW_W = 1600
WINDOW_H = 900
MAX_FPS = 144
MSAA_4X = True
FXAA_DEFAULT = True    # toggle in-game with F2 (matches default HIGH quality preset)

# ---------------------------------------------------------------------------
# Palette (RGBA tuples)
# ---------------------------------------------------------------------------
VOID_BG = (3, 3, 5, 255)               # #030305
# Red team text / UI accent: the warm orange of the Red pieces' glyphs (was crimson #FF2A4B).
# The Black team keeps CYAN_ACCENT, the same blue as the pieces' neon.
RED_ACCENT = (255, 158, 56, 255)       # #FF9E38
CYAN_ACCENT = (0, 229, 255, 255)       # #00E5FF
GOLD = (232, 204, 146, 255)          # champagne
TEXT = (247, 242, 231, 255)          # ivory
TEXT_DIM = (208, 201, 188, 255)       # brighter for contrast on the void (21.3)
TEXT_FAINT = (160, 154, 146, 255)

SUN_LIGHT = (255, 242, 220)            # warm spotlight
AQUA_BOUNCE = (10, 40, 60)             # cool river reflection

# ---------------------------------------------------------------------------
# 3D board layout (world units; 1 unit = 1 grid step)
# ---------------------------------------------------------------------------
RIVER_GAP = 2.0          # world distance between rows 4 and 5 ("2-row gap")
PLATEAU_MARGIN = 0.75    # wood beyond the outer grid lines
PLATEAU_THICKNESS = 0.55
PLATEAU_BEVEL = 0.06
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
