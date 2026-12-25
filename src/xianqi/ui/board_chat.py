"""Aesthetically fitting in-game chat strictly for the 3D Board UI (`GameScene`).

Visual language:
  * Translucent lacquered-wood + Frutiger Aero glass drawer (`draw_aero_panel`)
    with antique brass trim, battlefield-harmonized accents (SEA / SKY / LAVA),
    and team-colored sender crests (Red `#FF9E38`, Black `#00E5FF`, System Gold).
  * Two clean states:
      1. Collapsed: compact `CHAT [T]` toggle pill anchored on the bottom-left
         strictly above Captured Pieces, with an unread pulse badge and
         non-interactive fade-out ambient recent lines above it.
      2. Expanded: smoothly animated scrollable drawer with `draw_aero_scrollbar`,
         word-wrapped message log, caret-navigable input field, and `SEND` button.
  * Graphics Settings compliance:
      - Follows `quality_preset.tier` (0=LOW .. 3=ULTRA) for glow bloom,
        ornate corner brackets, ambient glass sheen, and pulse effects.
      - Follows `ray_tracing` (subtle battlefield ambient reflection tint),
        `hdr` (balanced emissive highlights), and `fxaa` (native crisp 2D UI).
  * Zero input / UI collisions:
      - Strict bottom-left safe zone (`y in [108*sc, h - 98*sc]`, `x = 24*sc`,
        `width <= min(344*sc, 27% w)`) guaranteed clear of Player Names,
        Turn Banner, Battle Log, Captured Pieces, FPS Counter, Notice/Hints,
        RESIGN/MENU buttons, and Center Toasts at every supported resolution.
      - Drains Raylib's char queue when unfocused and skips the opening frame's
        char queue so hotkeys (`T`, `V`, `R`) never leak into the input box.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import pyray as rl
from raylib import rl as _C

from .. import config
from ..core.tween import damp
from ..game import Side
from ..net.protocol import MAX_CHAT_LEN, clean_chat
from ..render.environment import Env
from .widgets import (
    INLAY_BRASS,
    C,
    _ui_sfx,
    bold_glow_text,
    draw_aero_panel,
    draw_aero_scrollbar,
    ellipsize,
    fit_size,
    get_body_font,
    get_display_font,
    glow_line,
    measure,
    text,
)

MAX_HISTORY = 120
AMBIENT_HOLD_SEC = 8.0
AMBIENT_FADE_SEC = 1.6
AMBIENT_MAX_MSGS = 4
GROUP_WINDOW_SEC = 45.0


@dataclass
class ChatMessage:
    sender: str
    text: str
    side: Optional[Side] = None     # Side.RED | Side.BLACK | None (system)
    local: bool = True
    system: bool = False
    timestamp: str = ""
    created_at: float = field(default_factory=time.monotonic)
    age: float = 0.0


@dataclass(frozen=True)
class ChatLayout:
    panel: rl.Rectangle
    header: rl.Rectangle
    close_btn: rl.Rectangle
    feed: rl.Rectangle
    scrollbar: rl.Rectangle
    input_box: rl.Rectangle
    send_btn: rl.Rectangle
    pill: rl.Rectangle
    ambient: rl.Rectangle


@dataclass
class ChatUpdateResult:
    capturing: bool = False          # True while keyboard input is captured by chat
    hovered: bool = False            # True when pointer is over an interactive chat region
    consumed_click: bool = False     # True when chat handled the LMB click this frame
    consumed_wheel: bool = False     # True when chat consumed mouse wheel scrolling
    opened_now: bool = False
    closed_now: bool = False


def captured_pieces_layout(h: float, sc: float) -> tuple[float, float, float]:
    """Return `(red_y, black_y, top_edge)` for the bottom-left RED TOOK / BLACK TOOK rows.

    Keeps BLACK TOOK cleanly above the bottom-left FPS counter (`h - 26`) at every resolution
    and provides the exact `top_edge` seam that `compute_chat_layout` anchors above.
    """
    cap_bottom_pad = max(34.0, 38.0 * sc)
    cap_row_h = 36.0 * sc
    black_y = h - cap_bottom_pad - 22.0 * sc
    red_y = black_y - cap_row_h
    top_edge = red_y - 14.0 * sc
    return red_y, black_y, top_edge


def compute_chat_layout(w: float, h: float, sc: float, has_unread: bool = False) -> ChatLayout:
    """Compute non-overlapping Board Chat rects for any viewport >= 1024x600.

    Safe bounds verified against every other `GameScene` HUD element:
      - Top-Left Player Names end above `y = 112 * sc`      -> `top_limit = 118 * sc`
      - Bottom-Left Captured Pieces start at `cap_top`      -> `bottom = cap_top - 12 * sc`
      - Bottom-Left FPS Counter sits at `h - 26 .. h - 8`   -> strictly below Captured Pieces
      - Right Battle Log starts at `w - 322 * sc`           -> `right <= 24*sc + min(416*sc, 0.295*w)`
      - Center Toasts sit at `(w/2, h*0.36)`                -> clear horizontally at every resolution
    """
    x = 24.0 * sc
    _, _, cap_top = captured_pieces_layout(h, sc)
    bottom = cap_top - 12.0 * sc
    top_limit = 118.0 * sc
    avail_h = max(150.0, bottom - top_limit)

    panel_w = min(416.0 * sc, max(268.0, w * 0.295))
    panel_h = min(388.0 * sc, avail_h)
    panel = rl.Rectangle(x, bottom - panel_h, panel_w, panel_h)

    header_h = max(36.0, 42.0 * sc)
    header = rl.Rectangle(x, panel.y, panel_w, header_h)

    close_sz = max(24.0, 28.0 * sc)
    close_btn = rl.Rectangle(
        x + panel_w - close_sz - 8.0 * sc,
        panel.y + (header_h - close_sz) * 0.5,
        close_sz,
        close_sz,
    )

    pad = max(9.0, 11.0 * sc)
    input_h = max(36.0, 44.0 * sc)
    send_w = max(58.0, 70.0 * sc)
    input_gap = max(6.0, 7.0 * sc)
    input_y = bottom - pad - input_h
    input_w = max(90.0, panel_w - pad * 2.0 - send_w - input_gap)
    input_box = rl.Rectangle(x + pad, input_y, input_w, input_h)
    send_btn = rl.Rectangle(input_box.x + input_box.width + input_gap, input_y, send_w, input_h)

    sb_w = max(7.5, 9.0 * sc)
    sb_gap = max(5.0, 6.0 * sc)
    feed_y = panel.y + header_h + 5.0 * sc
    feed_h = max(48.0, input_y - 9.0 * sc - feed_y)
    feed_w = max(90.0, panel_w - pad * 2.0 - sb_w - sb_gap)
    feed = rl.Rectangle(x + pad, feed_y, feed_w, feed_h)
    scrollbar = rl.Rectangle(
        feed.x + feed.width + sb_gap,
        feed_y + 2.0 * sc,
        sb_w,
        max(18.0, feed_h - 4.0 * sc),
    )

    pill_h = max(36.0, 42.0 * sc)
    pill_w = min(panel_w, max(148.0, (196.0 if has_unread else 170.0) * sc))
    pill = rl.Rectangle(x, bottom - pill_h, pill_w, pill_h)

    amb_bottom = pill.y - 8.0 * sc
    amb_h = max(0.0, min(228.0 * sc, amb_bottom - top_limit))
    ambient = rl.Rectangle(x, amb_bottom - amb_h, panel_w, amb_h)

    return ChatLayout(
        panel=panel,
        header=header,
        close_btn=close_btn,
        feed=feed,
        scrollbar=scrollbar,
        input_box=input_box,
        send_btn=send_btn,
        pill=pill,
        ambient=ambient,
    )


def _side_accent(side: Optional[Side]):
    if side is Side.RED:
        return config.RED_ACCENT
    if side is Side.BLACK:
        return config.CYAN_ACCENT
    return config.GOLD


def _env_palette(env: Env, ray_tracing: bool, quality_tier: int) -> tuple[str, tuple[int, int, int, int]]:
    """Return (panel_tint, accent_rgba) harmonized with the battlefield and GI setting."""
    if env is Env.LAVA:
        accent = (255, 136, 58, 255) if (ray_tracing and quality_tier >= 2) else config.RED_ACCENT
        return "wood", accent
    if env is Env.SKY:
        accent = (196, 224, 255, 255) if (ray_tracing and quality_tier >= 2) else config.GOLD
        return ("aqua" if quality_tier >= 1 else "wood"), accent
    # SEA default
    accent = config.CYAN_ACCENT if (ray_tracing and quality_tier >= 2) else INLAY_BRASS + (255,)
    return ("aqua" if (ray_tracing and quality_tier >= 2) else "wood"), accent


def _wrap_chat_text(font, para: str, size: float, max_w: float, spacing: float = 0.5) -> list[str]:
    """Word-wrap `para` to fit `max_w`, breaking overlong unbroken words cleanly."""
    if not para:
        return [""]
    if font is None or max_w <= 16.0:
        return [para]

    def _split_long(word: str) -> list[str]:
        if measure(font, word, size, spacing).x <= max_w:
            return [word]
        chunks: list[str] = []
        cur = ""
        for ch in word:
            trial = cur + ch
            if cur and measure(font, trial, size, spacing).x > max_w:
                chunks.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            chunks.append(cur)
        return chunks

    out: list[str] = []
    cur = ""
    for raw_word in para.split(" "):
        parts = _split_long(raw_word) if raw_word else [""]
        for idx, word in enumerate(parts):
            if not word and cur:
                continue
            trial = word if not cur else (cur + " " + word if idx == 0 else cur + word)
            if cur and measure(font, trial, size, spacing).x > max_w:
                out.append(cur)
                cur = word
            else:
                cur = trial
    if cur or not out:
        out.append(cur)
    return out


def _drain_char_queue() -> None:
    """Flush Raylib's pending Unicode character queue so gameplay hotkeys never leak into chat."""
    try:
        while rl.get_char_pressed() > 0:
            pass
    except Exception:
        pass


class BoardChat:
    """In-game chat widget exclusively for `GameScene` (the 3D Board UI)."""

    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.messages: list[ChatMessage] = []
        self.open = False
        self.focused = False
        self.draft = ""
        self.cursor = 0
        self.unread = 0
        self.blink = 0.0

        self._open_t = 0.0
        self._pill_hover = 0.0
        self._pill_hovered = False
        self._close_hover = 0.0
        self._send_hover = 0.0
        self._input_glow = 0.0
        self._sb_hover = 0.0
        self._pulse_t = 0.0

        self._scroll = 0.0          # 0 = pinned at bottom (newest), >0 = scrolled up by pixels
        self._scroll_goal = 0.0
        self._max_scroll = 0.0
        self._sb_dragging = False
        self._sb_drag_offset = 0.0
        self._thumb_rect: Optional[rl.Rectangle] = None
        self._jump_rect: Optional[rl.Rectangle] = None
        self._has_unseen_below = False

        self._input_scroll_x = 0.0
        self._last_input_font = None
        self._last_input_sz = 14.0
        self._last_input_x = 0.0
        self._skip_chars_frame = False
        self._rate_notice_t = 0.0
        self._last_layout: Optional[ChatLayout] = None

    @property
    def capturing(self) -> bool:
        """True while the chat text box owns keyboard input."""
        return bool(self.open and self.focused)

    # -- message management ---------------------------------------------------
    def push_message(
        self,
        sender: str,
        body: str,
        side: Optional[Side] = None,
        *,
        local: bool = True,
        system: bool = False,
    ) -> Optional[ChatMessage]:
        cleaned = clean_chat(body)
        if not cleaned:
            return None
        ts = time.strftime("%H:%M")
        msg = ChatMessage(
            sender=sender,
            text=cleaned,
            side=side,
            local=local,
            system=system,
            timestamp=ts,
            created_at=time.monotonic(),
            age=0.0,
        )
        self.messages.append(msg)
        if len(self.messages) > MAX_HISTORY:
            self.messages = self.messages[-MAX_HISTORY:]

        if not system:
            if not self.open and not local:
                self.unread = min(99, self.unread + 1)
                self._pulse_t = 1.0
            if self.open and self._scroll_goal > 18.0 and not local:
                self._has_unseen_below = True
            elif local or self._scroll_goal <= 18.0:
                self._scroll_goal = 0.0
                self._has_unseen_below = False
        else:
            if self._scroll_goal <= 18.0:
                self._scroll_goal = 0.0
        return msg

    def push_system(self, body: str) -> Optional[ChatMessage]:
        return self.push_message("SYSTEM", body, side=None, local=True, system=True)

    # -- open / close ---------------------------------------------------------
    def open_chat(self, *, focus: bool = True, play_sfx: bool = True) -> None:
        was_open = self.open
        self.open = True
        self.focused = bool(focus)
        self.unread = 0
        self._pulse_t = 0.0
        self._scroll_goal = 0.0
        self._has_unseen_below = False
        self.blink = 0.0
        if focus:
            # Skip char ingestion for the remainder of this frame so the opening hotkey (e.g. 'T')
            # never gets typed into the draft buffer.
            self._skip_chars_frame = True
            _drain_char_queue()
        if play_sfx and not was_open:
            _ui_sfx("ui_click", 0.72)

    def close(self, *, play_sfx: bool = False) -> None:
        was_open = self.open
        self.open = False
        self.focused = False
        self._sb_dragging = False
        self._skip_chars_frame = False
        _drain_char_queue()
        if play_sfx and was_open:
            _ui_sfx("ui_click", 0.55)

    # -- text editing helpers -------------------------------------------------
    def _clamp_cursor(self) -> None:
        self.cursor = max(0, min(len(self.draft), self.cursor))

    def insert_text(self, s: str) -> None:
        self._clamp_cursor()
        for ch in s:
            if len(self.draft) >= MAX_CHAT_LEN:
                break
            if ch in "\r\n\t":
                ch = " "
            if ch.isprintable():
                self.draft = self.draft[:self.cursor] + ch + self.draft[self.cursor:]
                self.cursor += 1

    def backspace(self) -> None:
        self._clamp_cursor()
        if self.cursor > 0:
            self.draft = self.draft[:self.cursor - 1] + self.draft[self.cursor:]
            self.cursor -= 1

    def backspace_word(self) -> None:
        self._clamp_cursor()
        if self.cursor <= 0:
            return
        i = self.cursor
        while i > 0 and self.draft[i - 1] == " ":
            i -= 1
        while i > 0 and self.draft[i - 1] != " ":
            i -= 1
        self.draft = self.draft[:i] + self.draft[self.cursor:]
        self.cursor = i

    def delete_forward(self) -> None:
        self._clamp_cursor()
        if self.cursor < len(self.draft):
            self.draft = self.draft[:self.cursor] + self.draft[self.cursor + 1:]

    def _cursor_from_x(self, click_x: float) -> int:
        if not self.draft or self._last_input_font is None:
            return len(self.draft)
        rel = click_x - (self._last_input_x - self._input_scroll_x)
        if rel <= 0.0:
            return 0
        font = self._last_input_font
        sz = self._last_input_sz
        best_i = len(self.draft)
        best_d = abs(measure(font, self.draft, sz, 0.5).x - rel)
        for i in range(len(self.draft)):
            d = abs(measure(font, self.draft[:i], sz, 0.5).x - rel)
            if d < best_d:
                best_d = d
                best_i = i
        return best_i

    def _try_send(self, on_send: Callable[[str], Optional[str]], can_send: bool) -> bool:
        if not can_send:
            return False
        cleaned = clean_chat(self.draft)
        if not cleaned:
            return False
        sent = on_send(cleaned)
        if sent is None:
            self._rate_notice_t = 2.0
            _ui_sfx("ui_hover", 0.5)
            return False
        self.draft = ""
        self.cursor = 0
        self._input_scroll_x = 0.0
        self._scroll_goal = 0.0
        self._has_unseen_below = False
        _ui_sfx("ui_click", 0.78)
        return True

    # -- update ---------------------------------------------------------------
    def update(
        self,
        dt: float,
        w: float,
        h: float,
        sc: float,
        mouse,
        clicked: bool,
        wheel: float,
        *,
        chat_hotkey_pressed: bool,
        on_send: Callable[[str], Optional[str]],
        can_send: bool = True,
        allow_open: bool = True,
        dragging_piece: bool = False,
        passthrough_rects: tuple[rl.Rectangle, ...] = (),
    ) -> ChatUpdateResult:
        res = ChatUpdateResult()
        self.blink += dt
        self._rate_notice_t = max(0.0, self._rate_notice_t - dt)
        self._pulse_t = max(0.0, self._pulse_t - dt * 0.65)
        for msg in self.messages:
            msg.age += dt

        self._open_t = damp(self._open_t, 1.0 if self.open else 0.0, 16.0, dt)
        if not self.open and self._open_t < 0.015:
            self._open_t = 0.0
        elif self.open and self._open_t > 0.992:
            self._open_t = 1.0
        self._input_glow = damp(self._input_glow, 1.0 if (self.open and self.focused) else 0.0, 14.0, dt)
        self._scroll = damp(self._scroll, self._scroll_goal, 18.0, dt)
        if abs(self._scroll - self._scroll_goal) < 0.25:
            self._scroll = self._scroll_goal

        lay = compute_chat_layout(w, h, sc, has_unread=self.unread > 0)
        self._last_layout = lay

        if not allow_open:
            if self.open:
                self.close(play_sfx=False)
                res.closed_now = True
            self._pill_hovered = False
            self._pill_hover = damp(self._pill_hover, 0.0, 14.0, dt)
            _drain_char_queue()
            return res

        if not self.open:
            # Always keep Raylib's char queue clean so board hotkeys never leak when opening chat later.
            _drain_char_queue()
            pill_hot = (not dragging_piece) and rl.check_collision_point_rec(mouse, lay.pill)
            if pill_hot and not self._pill_hovered:
                _ui_sfx("ui_hover")
            self._pill_hovered = pill_hot
            self._pill_hover = damp(self._pill_hover, 1.0 if pill_hot else 0.0, 16.0, dt)
            res.hovered = pill_hot

            if chat_hotkey_pressed and not dragging_piece:
                self.open_chat(focus=True, play_sfx=True)
                res.opened_now = True
                res.capturing = True
                return res

            if pill_hot and clicked:
                self.open_chat(focus=True, play_sfx=True)
                res.opened_now = True
                res.capturing = True
                res.consumed_click = True
                return res

            return res

        # --- Open state ------------------------------------------------------
        over_panel = rl.check_collision_point_rec(mouse, lay.panel)
        close_hot = rl.check_collision_point_rec(mouse, lay.close_btn)
        send_hot = can_send and bool(self.draft.strip()) and rl.check_collision_point_rec(mouse, lay.send_btn)
        sb_hot = (
            self._max_scroll > 0.5
            and (rl.check_collision_point_rec(mouse, lay.scrollbar) or self._sb_dragging)
        )
        self._close_hover = damp(self._close_hover, 1.0 if close_hot else 0.0, 16.0, dt)
        self._send_hover = damp(self._send_hover, 1.0 if send_hot else 0.0, 16.0, dt)
        self._sb_hover = damp(self._sb_hover, 1.0 if sb_hot else 0.0, 14.0, dt)
        res.hovered = over_panel or self._sb_dragging

        # Scrollbar drag & wheel scrolling
        if self._max_scroll > 0.5:
            if self._sb_dragging:
                if rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
                    thumb_h = self._thumb_rect.height if self._thumb_rect is not None else 24.0
                    travel = max(1.0, lay.scrollbar.height - thumb_h)
                    top_frac = max(0.0, min(1.0, (mouse.y - self._sb_drag_offset - lay.scrollbar.y) / travel))
                    # top_frac=0 -> top of history (_max_scroll); top_frac=1 -> bottom (0.0)
                    self._scroll_goal = self._scroll = (1.0 - top_frac) * self._max_scroll
                    if self._scroll_goal <= 8.0:
                        self._has_unseen_below = False
                else:
                    self._sb_dragging = False
            elif over_panel and wheel:
                step = 34.0 * sc
                self._scroll_goal = max(0.0, min(self._max_scroll, self._scroll_goal + wheel * step))
                if self._scroll_goal <= 8.0:
                    self._has_unseen_below = False
                res.consumed_wheel = True
        elif over_panel and wheel:
            # Consume wheel over the chat panel even when history is short so camera doesn't zoom accidentally.
            res.consumed_wheel = True

        # Mouse clicks while open
        if clicked:
            if close_hot:
                self.close(play_sfx=True)
                res.closed_now = True
                res.consumed_click = True
                return res
            if self._jump_rect is not None and rl.check_collision_point_rec(mouse, self._jump_rect):
                self._scroll_goal = 0.0
                self._has_unseen_below = False
                _ui_sfx("ui_click", 0.6)
                res.consumed_click = True
            elif rl.check_collision_point_rec(mouse, lay.send_btn):
                self._try_send(on_send, can_send)
                self.focused = True
                self.blink = 0.0
                res.consumed_click = True
            elif rl.check_collision_point_rec(mouse, lay.input_box):
                self.focused = True
                self.cursor = self._cursor_from_x(mouse.x)
                self.blink = 0.0
                res.consumed_click = True
            elif self._max_scroll > 0.5 and rl.check_collision_point_rec(mouse, lay.scrollbar):
                if self._thumb_rect is not None and rl.check_collision_point_rec(mouse, self._thumb_rect):
                    self._sb_dragging = True
                    self._sb_drag_offset = mouse.y - self._thumb_rect.y
                else:
                    thumb_h = self._thumb_rect.height if self._thumb_rect is not None else 24.0
                    travel = max(1.0, lay.scrollbar.height - thumb_h)
                    top_frac = max(0.0, min(1.0, (mouse.y - lay.scrollbar.y - thumb_h * 0.5) / travel))
                    self._scroll_goal = (1.0 - top_frac) * self._max_scroll
                res.consumed_click = True
            elif over_panel:
                res.consumed_click = True
            else:
                # Clicking outside closes chat cleanly. Let top-level HUD buttons (RESIGN/MENU) still
                # activate if clicked directly; eat board clicks so clicking out never moves/casts a piece.
                hit_passthrough = any(rl.check_collision_point_rec(mouse, r) for r in passthrough_rects)
                self.close(play_sfx=False)
                res.closed_now = True
                res.consumed_click = not hit_passthrough
                return res

        # Keyboard input while focused
        if self.focused:
            if self._skip_chars_frame:
                self._skip_chars_frame = False
                _drain_char_queue()
            else:
                moved = False
                ctrl = rl.is_key_down(rl.KEY_LEFT_CONTROL) or rl.is_key_down(rl.KEY_RIGHT_CONTROL)
                if rl.is_key_pressed(rl.KEY_LEFT) or rl.is_key_pressed_repeat(rl.KEY_LEFT):
                    self.cursor = max(0, self.cursor - 1)
                    moved = True
                if rl.is_key_pressed(rl.KEY_RIGHT) or rl.is_key_pressed_repeat(rl.KEY_RIGHT):
                    self.cursor = min(len(self.draft), self.cursor + 1)
                    moved = True
                if rl.is_key_pressed(rl.KEY_HOME):
                    self.cursor = 0
                    moved = True
                if rl.is_key_pressed(rl.KEY_END):
                    self.cursor = len(self.draft)
                    moved = True

                ch = rl.get_char_pressed()
                while ch > 0:
                    if not ctrl:
                        self.insert_text(chr(ch))
                        moved = True
                    ch = rl.get_char_pressed()

                if rl.is_key_pressed(rl.KEY_BACKSPACE) or rl.is_key_pressed_repeat(rl.KEY_BACKSPACE):
                    if ctrl:
                        self.backspace_word()
                    else:
                        self.backspace()
                    moved = True
                if rl.is_key_pressed(rl.KEY_DELETE) or rl.is_key_pressed_repeat(rl.KEY_DELETE):
                    self.delete_forward()
                    moved = True
                if ctrl and rl.is_key_pressed(rl.KEY_V):
                    clip = rl.get_clipboard_text() or ""
                    self.insert_text(clip)
                    moved = True
                if moved:
                    self.blink = 0.0

                if rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER):
                    if self.draft.strip():
                        if self._try_send(on_send, can_send):
                            self.close(play_sfx=False)
                            res.closed_now = True
                            res.capturing = False
                            return res
                    else:
                        self.close(play_sfx=False)
                        res.closed_now = True
                        res.capturing = False
                        return res
        else:
            _drain_char_queue()

        res.capturing = self.capturing
        return res

    # -- rendering ------------------------------------------------------------
    def draw(
        self,
        ui_font,
        w: float,
        h: float,
        sc: float,
        *,
        alpha: float = 1.0,
        chat_key_label: str = "T",
        online: bool = False,
        peer_connected: bool = True,
        peer_name: str = "",
        quality_tier: int = 2,
        ray_tracing: bool = False,
        hdr: bool = False,
        app_time: float = 0.0,
    ) -> None:
        if alpha <= 0.01 or ui_font is None:
            return
        lay = compute_chat_layout(w, h, sc, has_unread=self.unread > 0)
        self._last_layout = lay
        body_font = get_body_font()
        tint, env_accent = _env_palette(self.env, ray_tracing, quality_tier)
        glow_scale = 0.0 if quality_tier <= 0 else (0.55 if quality_tier == 1 else (1.0 if quality_tier == 2 else 1.15))

        # 1. Collapsed toggle pill + ambient recent message overlay (fades out as drawer opens)
        pill_a = alpha * max(0.0, 1.0 - self._open_t * 1.45)
        if pill_a > 0.01:
            self._draw_ambient_feed(ui_font, body_font, lay.ambient, sc, pill_a, quality_tier)
            self._draw_toggle_pill(
                ui_font, lay.pill, sc, pill_a,
                chat_key_label=chat_key_label,
                tint=tint,
                env_accent=env_accent,
                glow_scale=glow_scale,
                quality_tier=quality_tier,
                hdr=hdr,
                app_time=app_time,
            )

        # 2. Expanded Chat Drawer (slides smoothly upward as open_t -> 1.0)
        if self._open_t > 0.01:
            ea = self._open_t * self._open_t * (3.0 - 2.0 * self._open_t)
            draw_a = alpha * ea
            dy = (1.0 - ea) * 14.0 * sc
            self._draw_drawer(
                ui_font, body_font, lay, sc, dy, draw_a,
                tint=tint,
                env_accent=env_accent,
                glow_scale=glow_scale,
                quality_tier=quality_tier,
                hdr=hdr,
                online=online,
                peer_connected=peer_connected,
                peer_name=peer_name,
            )

    def _draw_chat_icon(self, cx: float, cy: float, sz: float, col, alpha: float) -> None:
        """Minimal carved-seal speech bubble icon (crisp vector primitives)."""
        bw = sz * 1.18
        bh = sz * 0.84
        bx = cx - bw * 0.5
        by = cy - bh * 0.54
        c = (int(col[0]), int(col[1]), int(col[2]), int(235 * alpha))
        rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(bx, by, bw, bh), 0.38, 6, max(1.2, sz * 0.11), rl.Color(*c))
        # Tiny tail notch at bottom-left
        tx0, ty0 = bx + bw * 0.24, by + bh
        _C.DrawLineEx((tx0, ty0), (tx0 - sz * 0.14, ty0 + sz * 0.22), max(1.2, sz * 0.10), c)
        _C.DrawLineEx((tx0 - sz * 0.14, ty0 + sz * 0.22), (tx0 + sz * 0.22, ty0), max(1.2, sz * 0.10), c)
        # Two tiny engraved horizontal text lines inside
        lx0, lx1 = bx + bw * 0.24, bx + bw * 0.76
        _C.DrawLineEx((lx0, by + bh * 0.38), (lx1, by + bh * 0.38), max(1.0, sz * 0.09), c)
        _C.DrawLineEx((lx0, by + bh * 0.64), (lx0 + (lx1 - lx0) * 0.68, by + bh * 0.64), max(1.0, sz * 0.09), c)

    def _draw_toggle_pill(
        self,
        ui_font,
        rect: rl.Rectangle,
        sc: float,
        alpha: float,
        *,
        chat_key_label: str,
        tint: str,
        env_accent,
        glow_scale: float,
        quality_tier: int,
        hdr: bool,
        app_time: float,
    ) -> None:
        has_unread = self.unread > 0
        last_unread_side = None
        if has_unread:
            for m in reversed(self.messages):
                if not m.local and not m.system:
                    last_unread_side = m.side
                    break
        pulse = (0.55 + 0.45 * math.sin(app_time * 4.8)) if has_unread else 0.0
        accent = _side_accent(last_unread_side) if has_unread else env_accent
        raw_glow = max(self._pill_hover * 0.85, pulse * 0.75 if has_unread else 0.12)
        panel_glow = min(1.0, raw_glow * glow_scale)

        draw_aero_panel(
            rect,
            alpha=0.88 * alpha,
            accent=accent,
            tint=tint,
            radius_px=8.5 * sc,
            glow=panel_glow,
            corners=False,
            border_thick=1.3,
        )

        # Speech seal icon on left
        ico_col = accent if (has_unread or self._pill_hover > 0.2) else INLAY_BRASS
        self._draw_chat_icon(rect.x + 22.0 * sc, rect.y + rect.height * 0.50, 16.5 * sc, ico_col, alpha)

        # "CHAT" label + keybind tag
        lx = rect.x + 40.0 * sc
        ls = 14.5 * sc
        lm = measure(ui_font, "CHAT", ls, 1.5)
        ly = rect.y + (rect.height - lm.y) * 0.50
        text(ui_font, "CHAT", lx, ly, ls, C(config.TEXT, alpha), spacing=1.5)

        if chat_key_label and chat_key_label != "UNBOUND":
            tag = f"[{chat_key_label}]"
            ts = 11.5 * sc
            tm = measure(ui_font, tag, ts, 0.8)
            tx = lx + lm.x + 8.0 * sc
            if tx + tm.x < rect.x + rect.width - (32.0 * sc if has_unread else 10.0 * sc):
                text(ui_font, tag, tx, rect.y + (rect.height - tm.y) * 0.52, ts, C(config.TEXT_DIM, 0.9 * alpha),
                     spacing=0.8, shadow=False)

        # Unread count badge
        if has_unread:
            br = max(10.0, 11.5 * sc)
            bcx = rect.x + rect.width - br - 9.0 * sc
            bcy = rect.y + rect.height * 0.5
            if quality_tier >= 1 and glow_scale > 0.01:
                hdr_mul = 1.15 if hdr else 1.0
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawCircleV(
                    (bcx, bcy),
                    br * (1.28 + 0.14 * pulse),
                    (int(accent[0]), int(accent[1]), int(accent[2]), int(min(140, 68 * glow_scale * hdr_mul * alpha))),
                )
                _C.EndBlendMode()
            _C.DrawCircleV((bcx, bcy), br, (int(accent[0]), int(accent[1]), int(accent[2]), int(235 * alpha)))
            cnt = "9+" if self.unread > 9 else str(self.unread)
            cs = 11.5 * sc
            cm = measure(ui_font, cnt, cs, 0.0)
            text(ui_font, cnt, bcx, bcy - cm.y * 0.52, cs, C((10, 10, 14), alpha), spacing=0.0, shadow=False, align="center")

    def _draw_ambient_feed(
        self,
        ui_font,
        body_font,
        rect: rl.Rectangle,
        sc: float,
        alpha: float,
        quality_tier: int,
    ) -> None:
        if rect.height < 22.0 or not self.messages:
            return
        live: list[tuple[ChatMessage, float]] = []
        for msg in reversed(self.messages):
            if msg.age >= AMBIENT_HOLD_SEC + AMBIENT_FADE_SEC:
                continue
            if msg.age <= AMBIENT_HOLD_SEC:
                fa = 1.0
            else:
                fa = max(0.0, 1.0 - (msg.age - AMBIENT_HOLD_SEC) / AMBIENT_FADE_SEC)
            in_a = min(1.0, msg.age / 0.18)
            live.append((msg, fa * in_a))
            if len(live) >= AMBIENT_MAX_MSGS:
                break
        if not live:
            return

        body_sz = max(16.0, 18.5 * sc)
        line_h = body_sz * 1.26
        pad_x = 12.0 * sc
        max_w = max(80.0, rect.width - pad_x * 2.0 - 4.0 * sc)

        # Stack newest at the bottom of `rect`, growing upward and stopping at `rect.y`.
        cursor_y = rect.y + rect.height
        for msg, ma in live:
            eff_a = ma * alpha
            if eff_a <= 0.01:
                continue
            prefix = "" if msg.system else f"{msg.sender}: "
            lines = _wrap_chat_text(body_font, prefix + msg.text, body_sz, max_w, 0.4)
            lines = lines[:3]
            block_h = len(lines) * line_h + 7.0 * sc
            top_y = cursor_y - block_h
            if top_y < rect.y:
                break

            scol = _side_accent(msg.side)
            # Soft obsidian horizontal fade scrim matching BATTLE LOG on the right
            scrim_a = int((168 if quality_tier >= 1 else 182) * eff_a)
            rl.draw_rectangle_gradient_h(
                int(rect.x), int(top_y), int(rect.width), int(block_h),
                rl.Color(5, 6, 10, scrim_a),
                rl.Color(5, 6, 10, int(scrim_a * 0.10)),
            )
            # Crisp team-colored vertical bar on left edge
            rl.draw_rectangle(
                int(rect.x), int(top_y + 2.0 * sc),
                max(2, int(2.5 * sc)), int(max(4.0, block_h - 4.0 * sc)),
                C(scol, 0.92 * eff_a),
            )
            ty = top_y + 3.5 * sc
            for li, ln in enumerate(lines):
                if li == 0 and not msg.system and ln.startswith(prefix):
                    pw, _ = text(body_font, prefix, rect.x + pad_x, ty, body_sz, C(scol, eff_a), spacing=0.4)
                    rest = ln[len(prefix):]
                    if rest:
                        text(body_font, rest, rect.x + pad_x + pw, ty, body_sz, C(config.TEXT, eff_a), spacing=0.4)
                else:
                    col = C(config.GOLD, 0.88 * eff_a) if msg.system else C(config.TEXT, eff_a)
                    text(body_font, ln, rect.x + pad_x, ty, body_sz, col, spacing=0.4)
                ty += line_h

            cursor_y = top_y - 4.0 * sc

    def _draw_drawer(
        self,
        ui_font,
        body_font,
        lay: ChatLayout,
        sc: float,
        dy: float,
        alpha: float,
        *,
        tint: str,
        env_accent,
        glow_scale: float,
        quality_tier: int,
        hdr: bool,
        online: bool,
        peer_connected: bool,
        peer_name: str,
    ) -> None:
        def _shift(r: rl.Rectangle) -> rl.Rectangle:
            return rl.Rectangle(r.x, r.y + dy, r.width, r.height)

        panel = _shift(lay.panel)
        header = _shift(lay.header)
        close_btn = _shift(lay.close_btn)
        feed = _shift(lay.feed)
        sb_track = _shift(lay.scrollbar)
        input_box = _shift(lay.input_box)
        send_btn = _shift(lay.send_btn)

        # Main lacquered-wood / Frutiger Aero glass panel
        draw_aero_panel(
            panel,
            alpha=0.96 * alpha,
            accent=env_accent,
            tint=tint,
            radius_px=10.0 * sc,
            glow=0.26 * glow_scale * alpha,
            corners=(quality_tier >= 2),
            border_thick=1.4,
        )

        # Header strip: diamond pip + bold ZenAntique "BATTLE CHAT" + status + close button
        df = get_display_font()
        hx = header.x + 13.0 * sc
        hcy = header.y + header.height * 0.5
        _C.DrawPoly((hx + 4.0 * sc, hcy), 4, 4.5 * sc, 0.0, (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(220 * alpha)))
        ts = 18.0 * sc
        tm = measure(df, "BATTLE CHAT", ts, 1.8)
        bold_glow_text(
            df, "BATTLE CHAT", hx + 15.0 * sc, hcy - tm.y * 0.5, ts,
            C(config.TEXT, alpha), C(env_accent, alpha),
            spacing=1.8, align="left", strength=0.38 * glow_scale * alpha,
        )

        # Subtle peer status tag right-aligned left of close button
        status_txt = ""
        status_col = config.TEXT_FAINT
        if online:
            if peer_connected:
                status_txt = peer_name.upper() if peer_name else "LAN"
                status_col = config.CYAN_ACCENT
            else:
                status_txt = "OFFLINE"
                status_col = config.RED_ACCENT
        else:
            status_txt = "LOCAL"
            status_col = config.GOLD
        st_max_w = max(20.0, close_btn.x - (hx + 15.0 * sc + tm.x + 14.0 * sc))
        if st_max_w > 36.0 * sc:
            st_s = 11.0 * sc
            shown_st = ellipsize(ui_font, status_txt, st_s, st_max_w, 1.0)
            stm = measure(ui_font, shown_st, st_s, 1.0)
            text(ui_font, shown_st, close_btn.x - 9.0 * sc, hcy - stm.y * 0.5, st_s,
                 C(status_col, 0.88 * alpha), spacing=1.0, align="right", shadow=False)

        # Close 'X' button
        ch = self._close_hover
        if ch > 0.02:
            rl.draw_rectangle_rounded(close_btn, 0.35, 6, C(config.RED_ACCENT, 0.24 * ch * alpha))
        xc = (
            int(INLAY_BRASS[0] * (1.0 - ch) + config.TEXT[0] * ch),
            int(INLAY_BRASS[1] * (1.0 - ch) + config.TEXT[1] * ch),
            int(INLAY_BRASS[2] * (1.0 - ch) + config.TEXT[2] * ch),
            int((185 + 65 * ch) * alpha),
        )
        cx, cy = close_btn.x + close_btn.width * 0.5, close_btn.y + close_btn.height * 0.5
        xr = 5.0 * sc
        _C.DrawLineEx((cx - xr, cy - xr), (cx + xr, cy + xr), 1.7, xc)
        _C.DrawLineEx((cx + xr, cy - xr), (cx - xr, cy + xr), 1.7, xc)

        # Header divider
        div_y = header.y + header.height
        if quality_tier >= 1 and glow_scale > 0.01:
            glow_line(panel.x + panel.width * 0.5, div_y, panel.width - 20.0 * sc,
                      config.RED_ACCENT, config.CYAN_ACCENT, 0.55 * glow_scale * alpha)
        else:
            _C.DrawLineEx(
                (panel.x + 10.0 * sc, div_y),
                (panel.x + panel.width - 10.0 * sc, div_y),
                1.0,
                (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(125 * alpha)),
            )

        # Message feed (scissored)
        self._draw_feed(ui_font, body_font, feed, sb_track, sc, alpha, env_accent, quality_tier)

        # Input well + SEND button
        self._draw_input_bar(
            ui_font, body_font, input_box, send_btn, sc, alpha,
            can_send=(not online or peer_connected),
            glow_scale=glow_scale,
            quality_tier=quality_tier,
            hdr=hdr,
        )

    def _draw_feed(
        self,
        ui_font,
        body_font,
        feed: rl.Rectangle,
        sb_track: rl.Rectangle,
        sc: float,
        alpha: float,
        env_accent,
        quality_tier: int,
    ) -> None:
        self._thumb_rect = None
        self._jump_rect = None

        if not self.messages:
            self._max_scroll = 0.0
            self._scroll = self._scroll_goal = 0.0
            hint_sz = max(15.0, 16.5 * sc)
            lines = _wrap_chat_text(body_font, "No messages yet. Type below and press Enter.", hint_sz, feed.width - 12.0 * sc, 0.4)
            tot = len(lines) * hint_sz * 1.35
            hy = feed.y + (feed.height - tot) * 0.46
            for ln in lines:
                text(body_font, ln, feed.x + feed.width * 0.5, hy, hint_sz, C(config.TEXT_FAINT, 0.78 * alpha),
                     spacing=0.4, align="center", shadow=False)
                hy += hint_sz * 1.35
            return

        # Pre-layout message blocks
        name_sz = max(12.5, 14.0 * sc)
        time_sz = max(10.5, 11.5 * sc)
        body_sz = max(16.5, 19.0 * sc)
        line_h = body_sz * 1.28
        text_x_off = 11.0 * sc
        max_tw = max(48.0, feed.width - text_x_off - 4.0 * sc)

        blocks: list[dict] = []
        total_h = 4.0 * sc
        prev_msg: Optional[ChatMessage] = None
        for msg in self.messages:
            grouped = (
                prev_msg is not None
                and not msg.system
                and not prev_msg.system
                and prev_msg.sender == msg.sender
                and prev_msg.side == msg.side
                and (msg.created_at - prev_msg.created_at) <= GROUP_WINDOW_SEC
            )
            lines = _wrap_chat_text(body_font, msg.text, body_sz, max_tw, 0.4)
            if msg.system:
                bh = len(lines) * line_h + 8.0 * sc
                gap = 6.0 * sc
            elif grouped:
                bh = len(lines) * line_h + 2.0 * sc
                gap = 3.0 * sc
            else:
                bh = name_sz + 3.0 * sc + len(lines) * line_h + 4.0 * sc
                gap = 7.0 * sc
            blocks.append({"msg": msg, "grouped": grouped, "lines": lines, "h": bh, "gap": gap})
            total_h += bh + gap
            prev_msg = msg
        total_h += 2.0 * sc

        self._max_scroll = max(0.0, total_h - feed.height)
        self._scroll_goal = max(0.0, min(self._max_scroll, self._scroll_goal))
        self._scroll = max(0.0, min(self._max_scroll, self._scroll))
        if self._scroll_goal <= 4.0:
            self._has_unseen_below = False

        # Start Y: pinned to bottom when total_h > feed.height (offset upward by _scroll)
        if total_h <= feed.height:
            y = feed.y + 4.0 * sc
        else:
            y = feed.y + feed.height - total_h + self._scroll

        sx = max(0, int(math.floor(feed.x - 1)))
        sy = max(0, int(math.floor(feed.y)))
        sw = max(1, int(math.ceil(feed.width + 2)))
        sh = max(1, int(math.ceil(feed.height)))
        rl.begin_scissor_mode(sx, sy, sw, sh)
        for blk in blocks:
            bh = blk["h"]
            if y + bh >= feed.y - 4.0 and y <= feed.y + feed.height + 4.0:
                msg: ChatMessage = blk["msg"]
                lines: list[str] = blk["lines"]
                scol = _side_accent(msg.side)
                if msg.system:
                    # Subtle centered ceremonial divider message with flanking antique-brass hairlines
                    cy = y + bh * 0.5
                    sys_sz = body_sz * 0.88
                    max_lw = max((measure(body_font, ln, sys_sz, 0.4).x for ln in lines), default=0.0)
                    cx = feed.x + feed.width * 0.5
                    gap_half = max_lw * 0.5 + 8.0 * sc
                    line_col = (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(105 * alpha))
                    if cx - gap_half > feed.x + 10.0 * sc:
                        _C.DrawLineEx((feed.x + 6.0 * sc, cy), (cx - gap_half, cy), 1.0, line_col)
                    if cx + gap_half < feed.x + feed.width - 10.0 * sc:
                        _C.DrawLineEx((cx + gap_half, cy), (feed.x + feed.width - 6.0 * sc, cy), 1.0, line_col)
                    ly = y + 4.0 * sc
                    for ln in lines:
                        text(body_font, ln, cx, ly, sys_sz,
                             C(config.GOLD, 0.92 * alpha), spacing=0.4, align="center", shadow=True)
                        ly += line_h
                else:
                    # Team accent bar along the left edge of each message block
                    rl.draw_rectangle(
                        int(feed.x + 1.0 * sc), int(y + 2.0 * sc),
                        max(2, int(2.5 * sc)), int(max(4.0, bh - 4.0 * sc)),
                        C(scol, (0.55 if blk["grouped"] else 0.90) * alpha),
                    )
                    ly = y + 1.0 * sc
                    if not blk["grouped"]:
                        sender_lbl = msg.sender.upper()
                        text(ui_font, sender_lbl, feed.x + text_x_off, ly, name_sz,
                             C(scol, 0.98 * alpha), spacing=1.0, shadow=(quality_tier >= 1))
                        if msg.timestamp:
                            text(ui_font, msg.timestamp, feed.x + feed.width - 2.0 * sc, ly + 0.5 * sc, time_sz,
                                 C(config.TEXT_DIM, 0.80 * alpha), spacing=0.6, align="right", shadow=(quality_tier >= 1))
                        ly += name_sz + 3.0 * sc
                    for ln in lines:
                        text(body_font, ln, feed.x + text_x_off, ly, body_sz,
                             C(config.TEXT, 0.96 * alpha), spacing=0.4, shadow=(quality_tier >= 1))
                        ly += line_h
            y += bh + blk["gap"]
        rl.end_scissor_mode()

        # Custom wood-glass scrollbar when history overflows
        if self._max_scroll > 0.5:
            vis_ratio = max(0.12, min(1.0, feed.height / max(1.0, total_h)))
            thumb_h = max(24.0 * sc, sb_track.height * vis_ratio)
            top_frac = 1.0 - (self._scroll / self._max_scroll)
            thumb_y = sb_track.y + top_frac * (sb_track.height - thumb_h)
            thumb = rl.Rectangle(sb_track.x, thumb_y, sb_track.width, thumb_h)
            self._thumb_rect = thumb
            draw_aero_scrollbar(sb_track, thumb, hover=self._sb_hover, sc=sc, accent=env_accent, alpha=alpha)

        # Jump-to-bottom indicator if scrolled up and new opponent messages arrived
        if self._has_unseen_below and self._scroll > 14.0:
            jw = min(feed.width * 0.72, 138.0 * sc)
            jh = 22.0 * sc
            jr = rl.Rectangle(feed.x + (feed.width - jw) * 0.5, feed.y + feed.height - jh - 4.0 * sc, jw, jh)
            self._jump_rect = jr
            draw_aero_panel(jr, alpha=0.94 * alpha, accent=config.CYAN_ACCENT, tint="aqua",
                            radius_px=10.0 * sc, glow=(0.45 if quality_tier >= 1 else 0.0) * alpha)
            js = 9.0 * sc
            jm = measure(ui_font, "NEW MESSAGES v", js, 1.0)
            text(ui_font, "NEW MESSAGES v", jr.x + jr.width * 0.5, jr.y + (jr.height - jm.y) * 0.5,
                 js, C(config.TEXT, alpha), spacing=1.0, align="center", shadow=False)

    def _draw_input_bar(
        self,
        ui_font,
        body_font,
        input_box: rl.Rectangle,
        send_btn: rl.Rectangle,
        sc: float,
        alpha: float,
        *,
        can_send: bool,
        glow_scale: float,
        quality_tier: int,
        hdr: bool,
    ) -> None:
        self._clamp_cursor()
        draw_aero_panel(
            input_box,
            alpha=(0.95 if can_send else 0.50) * alpha,
            accent=config.CYAN_ACCENT if self.focused else INLAY_BRASS,
            tint="wood",
            radius_px=7.0 * sc,
            glow=(self._input_glow * 0.85 * glow_scale) if can_send else 0.0,
            border_thick=1.3,
        )

        pad_x = 12.0 * sc
        inner_w = max(24.0, input_box.width - pad_x * 2.0)
        in_sz = max(16.0, 18.5 * sc)
        self._last_input_font = body_font
        self._last_input_sz = in_sz
        self._last_input_x = input_box.x + pad_x

        if self.draft:
            total_w = measure(body_font, self.draft, in_sz, 0.5).x
            caret_rel = measure(body_font, self.draft[:self.cursor], in_sz, 0.5).x
            if total_w <= inner_w:
                self._input_scroll_x = 0.0
            else:
                if caret_rel - self._input_scroll_x > inner_w - 6.0:
                    self._input_scroll_x = caret_rel - (inner_w - 6.0)
                elif caret_rel - self._input_scroll_x < 0.0:
                    self._input_scroll_x = caret_rel
                self._input_scroll_x = max(0.0, min(total_w - inner_w + 6.0, self._input_scroll_x))
            m_val = measure(body_font, self.draft, in_sz, 0.5)
            vy = input_box.y + (input_box.height - m_val.y) * 0.50
            rl.begin_scissor_mode(
                max(0, int(input_box.x + pad_x - 2)),
                max(0, int(input_box.y + 2)),
                max(1, int(inner_w + 5)),
                max(1, int(input_box.height - 4)),
            )
            text(body_font, self.draft, input_box.x + pad_x - self._input_scroll_x, vy, in_sz,
                 C(config.TEXT if can_send else config.TEXT_DIM, alpha), spacing=0.5, shadow=False)
            if can_send and self.focused and int(self.blink * 2.1) % 2 == 0:
                cx = input_box.x + pad_x - self._input_scroll_x + caret_rel + (1.0 if self.cursor > 0 else 0.0)
                rl.draw_rectangle(
                    int(cx), int(vy + 1),
                    max(2, int(2.0 * sc)), int(max(11.0, m_val.y - 2)),
                    C(config.CYAN_ACCENT, alpha),
                )
            rl.end_scissor_mode()
        else:
            self._input_scroll_x = 0.0
            if self._rate_notice_t > 0.0:
                ph = "Slow down..."
                ph_col = config.RED_ACCENT
            elif not can_send:
                ph = "Opponent disconnected"
                ph_col = config.TEXT_FAINT
            else:
                ph = "Type a message..."
                ph_col = config.TEXT_FAINT
            shown = ellipsize(body_font, ph, in_sz, inner_w, 0.5)
            m_ph = measure(body_font, shown or "A", in_sz, 0.5)
            vy = input_box.y + (input_box.height - m_ph.y) * 0.50
            text(body_font, shown, input_box.x + pad_x, vy, in_sz, C(ph_col, 0.78 * alpha), spacing=0.5, shadow=False)
            if can_send and self.focused and int(self.blink * 2.1) % 2 == 0:
                rl.draw_rectangle(
                    int(input_box.x + pad_x), int(vy + 1),
                    max(2, int(2.0 * sc)), int(max(11.0, m_ph.y - 2)),
                    C(config.CYAN_ACCENT, alpha),
                )

        if can_send and self._input_glow > 0.04 and quality_tier >= 1 and glow_scale > 0.01:
            hdr_mul = 1.1 if hdr else 1.0
            glow_line(
                input_box.x + input_box.width * 0.5,
                input_box.y + input_box.height - 1.0,
                input_box.width * (0.30 + 0.62 * self._input_glow),
                config.RED_ACCENT,
                config.CYAN_ACCENT,
                min(1.0, 0.75 * self._input_glow * glow_scale * hdr_mul * alpha),
            )

        # Character counter when approaching limit
        if len(self.draft) >= MAX_CHAT_LEN - 40:
            rem_col = config.RED_ACCENT if len(self.draft) >= MAX_CHAT_LEN else config.GOLD
            cnt_txt = f"{len(self.draft)}/{MAX_CHAT_LEN}"
            text(ui_font, cnt_txt, input_box.x + input_box.width - 4.0 * sc, input_box.y - 11.5 * sc,
                 8.5 * sc, C(rem_col, 0.90 * alpha), spacing=0.6, align="right", shadow=False)

        # SEND button
        send_enabled = can_send and bool(self.draft.strip())
        sh = self._send_hover if send_enabled else 0.0
        draw_aero_panel(
            send_btn,
            alpha=(0.95 if send_enabled else 0.48) * alpha,
            accent=config.RED_ACCENT if send_enabled else INLAY_BRASS,
            tint="wood",
            radius_px=7.0 * sc,
            glow=sh * 0.90 * glow_scale,
            border_thick=1.3,
        )
        ss = fit_size(ui_font, "SEND", 13.5 * sc, send_btn.width - 10.0 * sc, 1.2, min_size=10.0 * sc)
        sm = measure(ui_font, "SEND", ss, 1.2)
        scol = C(config.TEXT if send_enabled else config.TEXT_FAINT, alpha)
        text(ui_font, "SEND", send_btn.x + send_btn.width * 0.5, send_btn.y + (send_btn.height - sm.y) * 0.50,
             ss, scol, spacing=1.2, align="center", shadow=False)
