"""Configurable mouse speed and rebindable Board / Combat controls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pyray as rl

MOUSE_SPEED_MIN = 1
MOUSE_SPEED_DEFAULT = 50
MOUSE_SPEED_MAX = 100


def clamp_mouse_speed(speed: int | float) -> int:
    return max(MOUSE_SPEED_MIN, min(MOUSE_SPEED_MAX, int(round(speed))))


def mouse_speed_to_scale(speed: int | float) -> float:
    """Map [1..100] mouse speed to a sensitivity multiplier (50 -> 1.0x, 1 -> 0.10x, 100 -> 2.50x)."""
    s = clamp_mouse_speed(speed)
    if s <= MOUSE_SPEED_DEFAULT:
        return 0.10 + ((s - MOUSE_SPEED_MIN) / float(MOUSE_SPEED_DEFAULT - MOUSE_SPEED_MIN)) * 0.90
    return 1.00 + ((s - MOUSE_SPEED_DEFAULT) / float(MOUSE_SPEED_MAX - MOUSE_SPEED_DEFAULT)) * 1.50


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    category: str       # "board" | "combat"
    label: str
    default: str
    hint: str


BOARD_ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec(
        "board_select",
        "board",
        "SELECT / MOVE PIECE",
        "MOUSE_LEFT",
        "Click to select or move a piece, or hold and drag a piece across the board (drop overboard to cast in Chaos mode).",
    ),
    ActionSpec(
        "board_orbit",
        "board",
        "ORBIT CAMERA",
        "MOUSE_RIGHT",
        "Hold this key or mouse button and move the mouse to orbit the 3D board camera; press to cancel an active selection or drag.",
    ),
    ActionSpec(
        "board_flip",
        "board",
        "FLIP BOARD VIEW",
        "KEY_V",
        "Rotate the board camera 180 degrees to view the battlefield from the opposite side.",
    ),
    ActionSpec(
        "board_reset_cam",
        "board",
        "RESET CAMERA",
        "KEY_R",
        "Reset the board camera back to its default angle, height, and zoom distance.",
    ),
    ActionSpec(
        "board_chat",
        "board",
        "OPEN BOARD CHAT",
        "KEY_T",
        "Open the in-match board chat drawer to message your opponent during board play. Press ESC or click outside to close.",
    ),
)

COMBAT_ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec(
        "combat_forward",
        "combat",
        "MOVE FORWARD",
        "KEY_W",
        "Move your fighter forward in the direction the camera is facing.",
    ),
    ActionSpec(
        "combat_back",
        "combat",
        "MOVE BACKWARD",
        "KEY_S",
        "Move your fighter backward away from the camera facing direction.",
    ),
    ActionSpec(
        "combat_left",
        "combat",
        "STRAFE LEFT",
        "KEY_A",
        "Strafe your fighter to the left relative to the camera.",
    ),
    ActionSpec(
        "combat_right",
        "combat",
        "STRAFE RIGHT",
        "KEY_D",
        "Strafe your fighter to the right relative to the camera.",
    ),
    ActionSpec(
        "combat_jump",
        "combat",
        "JUMP / DOUBLE JUMP",
        "KEY_SPACE",
        "Jump upward; press again mid-air to double-jump or climb arena walls.",
    ),
    ActionSpec(
        "combat_basic",
        "combat",
        "BASIC ATTACK",
        "MOUSE_LEFT",
        "Perform your fighter's basic attack combo (Bow/Crossbow: hold to charge; Cannon Ultimate: drop strike).",
    ),
    ActionSpec(
        "combat_special",
        "combat",
        "SPECIAL SKILL",
        "KEY_E",
        "Activate your fighter's signature special combat ability.",
    ),
    ActionSpec(
        "combat_ultimate",
        "combat",
        "ULTIMATE SKILL",
        "KEY_Q",
        "Unleash your Ultimate ability once the golden Ultimate gauge reaches 100%.",
    ),
    ActionSpec(
        "combat_dash",
        "combat",
        "DASH / DODGE",
        "KEY_LEFT_SHIFT",
        "Perform a rapid combat dash with 50% damage reduction to close distance or evade strikes.",
    ),
    ActionSpec(
        "combat_lock",
        "combat",
        "TARGET LOCK-ON",
        "MOUSE_RIGHT",
        "Toggle soft camera lock-on to keep the opposing fighter framed in combat.",
    ),
    ActionSpec(
        "combat_lock_alt",
        "combat",
        "TARGET LOCK-ON (ALT)",
        "KEY_TAB",
        "Secondary keybind to toggle soft camera lock-on during 3D arena combat.",
    ),
)

SYSTEM_ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec(
        "sys_help",
        "system",
        "TOGGLE COMBAT HELP",
        "KEY_F1",
        "Show or hide the bottom combat controls hint bar during 3D arena duels.",
    ),
    ActionSpec(
        "sys_fxaa",
        "system",
        "TOGGLE ANTI-ALIASING (FXAA)",
        "KEY_F2",
        "Toggle fast post-process edge smoothing (FXAA) on or off at any time.",
    ),
    ActionSpec(
        "sys_fps",
        "system",
        "TOGGLE FPS COUNTER",
        "KEY_F3",
        "Show or hide the live framerate, quality tier, and render-mode counter in the corner.",
    ),
    ActionSpec(
        "sys_ray_tracing",
        "system",
        "TOGGLE GLOBAL ILLUMINATION",
        "KEY_F4",
        "Toggle screen-space ray-marched reflections, contact shadows, and ambient occlusion.",
    ),
    ActionSpec(
        "sys_hdr",
        "system",
        "TOGGLE HDR LIGHTING",
        "KEY_F5",
        "Toggle 16-bit HDR lighting, bloom, and ACES tone-mapping (and OS HDR where supported).",
    ),
    ActionSpec(
        "sys_fullscreen",
        "system",
        "TOGGLE FULLSCREEN",
        "KEY_F11",
        "Switch between fullscreen and windowed display modes at any time.",
    ),
)

ALL_ACTIONS: tuple[ActionSpec, ...] = BOARD_ACTIONS + COMBAT_ACTIONS + SYSTEM_ACTIONS
ACTIONS_BY_ID: dict[str, ActionSpec] = {a.action_id: a for a in ALL_ACTIONS}


def categories_conflict(cat_a: str, cat_b: str) -> bool:
    """Return True when two action categories can be active at the same time."""
    if cat_a == cat_b:
        return True
    return cat_a == "system" or cat_b == "system"

# Canonical mouse button codes -> (raylib int, short display label)
_MOUSE_CODES: dict[str, tuple[int, str]] = {
    "MOUSE_LEFT": (rl.MOUSE_BUTTON_LEFT, "LMB"),
    "MOUSE_RIGHT": (rl.MOUSE_BUTTON_RIGHT, "RMB"),
    "MOUSE_MIDDLE": (rl.MOUSE_BUTTON_MIDDLE, "MMB"),
    "MOUSE_SIDE": (rl.MOUSE_BUTTON_SIDE, "MB4"),
    "MOUSE_EXTRA": (rl.MOUSE_BUTTON_EXTRA, "MB5"),
}


def _build_key_table() -> dict[str, tuple[int, str]]:
    tbl: dict[str, tuple[int, str]] = {}
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        name = f"KEY_{ch}"
        if hasattr(rl, name):
            tbl[name] = (getattr(rl, name), ch)
    digits = (
        ("KEY_ZERO", "0"), ("KEY_ONE", "1"), ("KEY_TWO", "2"), ("KEY_THREE", "3"), ("KEY_FOUR", "4"),
        ("KEY_FIVE", "5"), ("KEY_SIX", "6"), ("KEY_SEVEN", "7"), ("KEY_EIGHT", "8"), ("KEY_NINE", "9"),
    )
    for name, lbl in digits:
        if hasattr(rl, name):
            tbl[name] = (getattr(rl, name), lbl)
    for n in range(1, 13):
        name = f"KEY_F{n}"
        if hasattr(rl, name):
            tbl[name] = (getattr(rl, name), f"F{n}")
    for n in range(10):
        name = f"KEY_KP_{n}"
        if hasattr(rl, name):
            tbl[name] = (getattr(rl, name), f"NUM {n}")
    specials = (
        ("KEY_SPACE", "SPACE"),
        ("KEY_TAB", "TAB"),
        ("KEY_ENTER", "ENTER"),
        ("KEY_KP_ENTER", "NUM ENT"),
        ("KEY_BACKSPACE", "BKSP"),
        ("KEY_INSERT", "INS"),
        ("KEY_DELETE", "DEL"),
        ("KEY_UP", "UP"),
        ("KEY_DOWN", "DOWN"),
        ("KEY_LEFT", "LEFT"),
        ("KEY_RIGHT", "RIGHT"),
        ("KEY_HOME", "HOME"),
        ("KEY_END", "END"),
        ("KEY_PAGE_UP", "PGUP"),
        ("KEY_PAGE_DOWN", "PGDN"),
        ("KEY_LEFT_SHIFT", "LSHIFT"),
        ("KEY_RIGHT_SHIFT", "RSHIFT"),
        ("KEY_LEFT_CONTROL", "LCTRL"),
        ("KEY_RIGHT_CONTROL", "RCTRL"),
        ("KEY_LEFT_ALT", "LALT"),
        ("KEY_RIGHT_ALT", "RALT"),
        ("KEY_CAPS_LOCK", "CAPS"),
        ("KEY_GRAVE", "`"),
        ("KEY_MINUS", "-"),
        ("KEY_EQUAL", "="),
        ("KEY_LEFT_BRACKET", "["),
        ("KEY_RIGHT_BRACKET", "]"),
        ("KEY_BACKSLASH", "\\"),
        ("KEY_SEMICOLON", ";"),
        ("KEY_APOSTROPHE", "'"),
        ("KEY_COMMA", ","),
        ("KEY_PERIOD", "."),
        ("KEY_SLASH", "/"),
    )
    for name, lbl in specials:
        if hasattr(rl, name):
            tbl[name] = (getattr(rl, name), lbl)
    return tbl


_KEY_CODES: dict[str, tuple[int, str]] = _build_key_table()
VALID_CODES: frozenset[str] = frozenset(_MOUSE_CODES) | frozenset(_KEY_CODES)


def is_valid_code(code: Optional[str]) -> bool:
    return code is None or (isinstance(code, str) and code in VALID_CODES)


def display_label(code: Optional[str]) -> str:
    if code is None:
        return "UNBOUND"
    if code in _MOUSE_CODES:
        return _MOUSE_CODES[code][1]
    if code in _KEY_CODES:
        return _KEY_CODES[code][1]
    return str(code)


def code_is_pressed(code: Optional[str]) -> bool:
    if code is None:
        return False
    m = _MOUSE_CODES.get(code)
    if m is not None:
        return bool(rl.is_mouse_button_pressed(m[0]))
    k = _KEY_CODES.get(code)
    if k is not None:
        return bool(rl.is_key_pressed(k[0]))
    return False


def code_is_down(code: Optional[str]) -> bool:
    if code is None:
        return False
    m = _MOUSE_CODES.get(code)
    if m is not None:
        return bool(rl.is_mouse_button_down(m[0]))
    k = _KEY_CODES.get(code)
    if k is not None:
        return bool(rl.is_key_down(k[0]))
    return False


def capture_next_input() -> Optional[str]:
    """Return the first newly-pressed mouse button or bindable keyboard key (excluding ESC)."""
    for code, (btn, _lbl) in _MOUSE_CODES.items():
        if rl.is_mouse_button_pressed(btn):
            return code
    for code, (key, _lbl) in _KEY_CODES.items():
        if rl.is_key_pressed(key):
            return code
    return None


class InputBindings:
    """Live mouse speed and Board/Combat keybind table."""

    def __init__(
        self,
        mouse_speed: int = MOUSE_SPEED_DEFAULT,
        overrides: Optional[dict[str, Optional[str]]] = None,
    ) -> None:
        self.mouse_speed: int = clamp_mouse_speed(mouse_speed)
        self.bindings: dict[str, Optional[str]] = {a.action_id: a.default for a in ALL_ACTIONS}
        if overrides:
            for aid, code in overrides.items():
                if aid not in ACTIONS_BY_ID:
                    continue
                if code is None or (isinstance(code, str) and code in VALID_CODES):
                    self.bindings[aid] = code

    @classmethod
    def from_profile(cls, profile) -> "InputBindings":
        speed = getattr(profile, "mouse_speed", MOUSE_SPEED_DEFAULT)
        raw = getattr(profile, "keybinds", None)
        return cls(mouse_speed=speed, overrides=raw if isinstance(raw, dict) else None)

    def to_profile_dict(self) -> dict[str, Optional[str]]:
        return dict(self.bindings)

    def mouse_sensitivity_scale(self) -> float:
        return mouse_speed_to_scale(self.mouse_speed)

    def set_mouse_speed(self, speed: int | float) -> int:
        self.mouse_speed = clamp_mouse_speed(speed)
        return self.mouse_speed

    def reset_mouse_speed(self) -> int:
        self.mouse_speed = MOUSE_SPEED_DEFAULT
        return self.mouse_speed

    def get(self, action_id: str) -> Optional[str]:
        return self.bindings.get(action_id)

    def label(self, action_id: str) -> str:
        return display_label(self.bindings.get(action_id))

    def is_default(self, action_id: str) -> bool:
        spec = ACTIONS_BY_ID.get(action_id)
        return spec is not None and self.bindings.get(action_id) == spec.default

    def set_bind(self, action_id: str, code: Optional[str]) -> list[ActionSpec]:
        """Assign `code` to `action_id`, unsetting any conflicting action in compatible categories.

        Board and Combat actions conflict within their own category or with global Function Keys;
        global Function Keys conflict with Board, Combat, and other Function Keys.
        Returns the list of ActionSpecs that were unset due to conflict.
        """
        spec = ACTIONS_BY_ID.get(action_id)
        if spec is None or not is_valid_code(code):
            return []
        conflicts: list[ActionSpec] = []
        if code is not None:
            for other in ALL_ACTIONS:
                if other.action_id != action_id and categories_conflict(other.category, spec.category):
                    if self.bindings.get(other.action_id) == code:
                        self.bindings[other.action_id] = None
                        conflicts.append(other)
        self.bindings[action_id] = code
        return conflicts

    def unset_bind(self, action_id: str) -> None:
        if action_id in ACTIONS_BY_ID:
            self.bindings[action_id] = None

    def reset_bind(self, action_id: str) -> list[ActionSpec]:
        spec = ACTIONS_BY_ID.get(action_id)
        if spec is None:
            return []
        return self.set_bind(action_id, spec.default)

    def is_pressed(self, action_id: str) -> bool:
        return code_is_pressed(self.bindings.get(action_id))

    def is_down(self, action_id: str) -> bool:
        return code_is_down(self.bindings.get(action_id))


DEFAULT_INPUTS = InputBindings()
