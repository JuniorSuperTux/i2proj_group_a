"""Persistent player profile (name, graphics, keybinds, last address) in the XDG/OS config dir."""

from __future__ import annotations

import getpass
import json
import logging
import os
from dataclasses import asdict, dataclass, field
from typing import Optional

from .. import config
from .inputs import ACTIONS_BY_ID, MOUSE_SPEED_DEFAULT, VALID_CODES, clamp_mouse_speed

log = logging.getLogger("xianqi.profile")


def _default_name() -> str:
    try:
        n = getpass.getuser()
    except Exception:
        n = ""
    return (n or "Player")[:20]


DEFAULTS_REV = 1    # 1: SKY with Christmas became the default look


@dataclass
class Profile:
    name: str = ""
    last_address: str = ""
    fxaa: bool = config.FXAA_DEFAULT
    ray_tracing: bool = True   # global illumination on/off
    rt_half_res: bool = True   # True = half-res RT (fast), False = full-res RT (only used while ray_tracing is on)
    hdr: bool = False          # 16-bit float HDR rendering + OS HDR toggle (False = SDR-calibrated mode)
    quality: str = "high"      # "low" | "medium" | "high" | "ultra" (graphics quality preset)
    env: str = "sky"          # current battlefield / menu backdrop (CLAUDE.md 12.1)
    default_env: str = "sky"  # "sea" | "sky" | "lava" | "last" (follow the last battle's battlefield)
    last_env: str = "sky"     # battlefield of the most recent match
    christmas: bool = True     # SKY battlefield dressed for Christmas
    defaults_rev: int = DEFAULTS_REV   # which set of defaults this profile has already received
    unrestricted_movement: bool = True
    default_side: str = "red"  # "red" | "black"
    default_piece_style: str = "text"  # "text" (Chinese characters) | "icon" (minimalist icons)
    mouse_speed: int = MOUSE_SPEED_DEFAULT
    keybinds: dict[str, Optional[str]] = field(default_factory=dict)

    @staticmethod
    def exists(path: Optional[str] = None) -> bool:
        target = config.PROFILE_PATH if path is None else path
        if os.path.isfile(target):
            return True
        if target == config.PROFILE_PATH and os.path.isfile(config.LEGACY_PROFILE_PATH):
            return True
        return False

    def apply_highest_graphics(self, *, hdr_supported: bool = False) -> None:
        """Apply the highest graphics configuration (first-boot defaults)."""
        self.quality = "ultra"
        self.ray_tracing = True
        self.rt_half_res = False
        self.fxaa = True
        self.hdr = bool(hdr_supported)

    @staticmethod
    def load(path: Optional[str] = None) -> "Profile":
        target = config.PROFILE_PATH if path is None else path
        if target == config.PROFILE_PATH:
            config.migrate_legacy_file(config.LEGACY_PROFILE_PATH, target)
        p = Profile(name=_default_name())
        data = None
        try:
            with open(target, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            for k in ("name", "last_address", "env", "default_env", "last_env"):
                if isinstance(data.get(k), str):
                    setattr(p, k, data[k][:64])
            if isinstance(data.get("fxaa"), bool):
                p.fxaa = data["fxaa"]
            if isinstance(data.get("ray_tracing"), bool):
                p.ray_tracing = data["ray_tracing"]
            if isinstance(data.get("rt_half_res"), bool):
                p.rt_half_res = data["rt_half_res"]
            if isinstance(data.get("hdr"), bool):
                p.hdr = data["hdr"]
            if isinstance(data.get("quality"), str) and data["quality"].lower() in ("low", "medium", "high", "ultra"):
                p.quality = data["quality"].lower()
            if isinstance(data.get("christmas"), bool):
                p.christmas = data["christmas"]
            if isinstance(data.get("unrestricted_movement"), bool):
                p.unrestricted_movement = data["unrestricted_movement"]
            side_val = data.get("default_side") or data.get("preferred_side")
            if isinstance(side_val, str) and side_val in ("red", "black"):
                p.default_side = side_val
            ps_val = data.get("default_piece_style")
            if isinstance(ps_val, str) and ps_val.lower() in ("text", "icon"):
                p.default_piece_style = ps_val.lower()
            ms_val = data.get("mouse_speed")
            if isinstance(ms_val, (int, float)) and not isinstance(ms_val, bool):
                p.mouse_speed = clamp_mouse_speed(ms_val)
            kb_val = data.get("keybinds")
            if isinstance(kb_val, dict):
                cleaned: dict[str, Optional[str]] = {}
                for aid, code in kb_val.items():
                    if aid in ACTIONS_BY_ID and (code is None or (isinstance(code, str) and code in VALID_CODES)):
                        cleaned[aid] = code
                p.keybinds = cleaned
        except (OSError, ValueError):
            pass
        rev = data.get("defaults_rev") if isinstance(data, dict) else None
        if isinstance(data, dict) and data and not (isinstance(rev, int) and rev >= 1):
            # Saved while SEA was the default: move it to the new look once. Later choices stick.
            if p.default_env == "sea":
                p.default_env = "sky"
            p.christmas = True
        if p.default_env not in ("sea", "sky", "lava", "last"):
            p.default_env = "sky"
        if p.last_env not in ("sea", "sky", "lava"):
            p.last_env = "sky"
        # Startup battlefield (and menu backdrop) comes from the default setting.
        p.env = p.last_env if p.default_env == "last" else p.default_env
        p.name = p.name.strip()[:20] or _default_name()
        return p

    def save(self, path: Optional[str] = None) -> None:
        target = config.PROFILE_PATH if path is None else path
        try:
            parent = os.path.dirname(os.path.abspath(target))
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = target + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(asdict(self), fh, ensure_ascii=False, indent=2)
            os.replace(tmp, target)
        except OSError as exc:
            log.warning("could not save profile: %s", exc)
