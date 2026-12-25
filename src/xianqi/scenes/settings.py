"""SETTINGS scene: unified left sidebar rail + fixed-width wood-glass controls + (?) tooltips."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import pyray as rl

from .. import config
from ..core.inputs import (
    ACTIONS_BY_ID,
    BOARD_ACTIONS,
    COMBAT_ACTIONS,
    DEFAULT_INPUTS,
    MOUSE_SPEED_DEFAULT,
    MOUSE_SPEED_MAX,
    MOUSE_SPEED_MIN,
    SYSTEM_ACTIONS,
    ActionSpec,
    capture_next_input,
    display_label,
)
from ..core.quality import PRESETS, QUALITY_ORDER, get_quality_preset
from ..core.tween import damp
from ..ui.widgets import (
    get_display_font,
    INLAY_BRASS,
    C,
    HelpBadge,
    Selector,
    TextButton,
    _ui_sfx,
    bold_glow_text,
    draw_aero_panel,
    draw_aero_scrollbar,
    draw_tooltip_for,
    fit_size,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene

ENV_ORDER = ["sea", "sky", "lava", "last"]
ENV_LABELS = {"sea": "SEA", "sky": "SKY", "lava": "LAVA", "last": "FOLLOW LAST BATTLE"}


@dataclass
class Row:
    label: str
    hint: str | Callable[[], str]
    selector: Selector
    value: Callable[[], tuple[str, tuple]]
    help_badge: HelpBadge = field(init=False)
    hover: float = 0.0
    rect: rl.Rectangle = None
    enabled: Callable[[], bool] | None = None

    def __post_init__(self) -> None:
        self.help_badge = HelpBadge(self.hint)


def build_graphics_rows(app) -> list[Row]:
    """Build the 5 Graphics option rows shared by Settings -> Graphics and First-Boot Setup."""

    def _inputs():
        return getattr(app, "inputs", DEFAULT_INPUTS)

    def _quality_value():
        p = getattr(app, "quality_preset", None) or get_quality_preset(getattr(app, "quality", "high"))
        accents = {
            "low": config.CYAN_ACCENT,
            "medium": (140, 230, 180, 255),
            "high": config.GOLD,
            "ultra": config.RED_ACCENT,
        }
        return p.label, accents.get(p.key, config.GOLD)

    def _quality_hint() -> str:
        p = getattr(app, "quality_preset", None) or get_quality_preset(getattr(app, "quality", "high"))
        return f"Graphics preset ({p.label}): {p.summary}"

    def _rt_value():
        on = app.ray_tracing
        return ("ON" if on else "OFF"), (config.RED_ACCENT if on else config.TEXT_DIM)

    def _rt_quality_value():
        half = app.rt_half_res
        if not app.ray_tracing:
            return ("HALF" if half else "FULL"), config.TEXT_DIM
        return ("HALF" if half else "FULL"), (config.RED_ACCENT if not half else config.CYAN_ACCENT)

    def _hdr_value():
        on = getattr(app, "hdr", False)
        return ("ON" if on else "OFF"), (config.GOLD if on else config.TEXT_DIM)

    def _hdr_hint() -> str:
        ctrl = getattr(app, "hdr_ctrl", None)
        st = ctrl.status if ctrl is not None else None
        if st is not None and st.supported and st.can_toggle:
            extra = f"Syncs OS HDR ({st.note}) and restores on exit."
        elif st is not None and st.supported:
            extra = f"{st.note}."
        else:
            extra = "SDR display detected: ON uses internal 16-bit HDR tone-mapping."
        return f"16-bit HDR lighting, bloom, and ACES tone-mapping ({_inputs().label('sys_hdr')}). {extra}"

    def _fxaa_value():
        on = app.fxaa
        return ("ON" if on else "OFF"), (config.CYAN_ACCENT if on else config.TEXT_DIM)

    def _step_quality(d: int) -> None:
        cur = getattr(app, "quality", "high")
        i = QUALITY_ORDER.index(cur) if cur in QUALITY_ORDER else 2
        app.set_quality(QUALITY_ORDER[(i + d) % len(QUALITY_ORDER)], apply_defaults=True)

    def _toggle_rt(_d: int) -> None:
        app.set_ray_tracing(not app.ray_tracing)

    def _toggle_rt_quality(_d: int) -> None:
        if app.ray_tracing:
            app.set_rt_half_res(not app.rt_half_res)

    def _toggle_hdr(_d: int) -> None:
        app.set_hdr(not getattr(app, "hdr", False))

    def _toggle_fxaa(_d: int) -> None:
        app.set_fxaa(not app.fxaa)

    return [
        Row("GRAPHICS QUALITY", _quality_hint,
            Selector(_step_quality, [PRESETS[k].label for k in QUALITY_ORDER]), _quality_value),
        Row("GLOBAL ILLUMINATION",
            lambda: f"Screen-space ray-marched reflections, contact shadows, and ambient occlusion ({_inputs().label('sys_ray_tracing')}).",
            Selector(_toggle_rt, ["ON", "OFF"]), _rt_value),
        Row("RAY TRACING QUALITY",
            "HALF traces reflections and occlusion at half resolution (faster). FULL traces at native resolution (sharpest). Requires Global Illumination.",
            Selector(_toggle_rt_quality, ["HALF", "FULL"]), _rt_quality_value,
            enabled=lambda: app.ray_tracing),
        Row("HDR LIGHTING", _hdr_hint, Selector(_toggle_hdr, ["ON", "OFF"]), _hdr_value),
        Row("ANTI-ALIASING (FXAA)",
            lambda: f"Fast post-process edge smoothing ({_inputs().label('sys_fxaa')}).",
            Selector(_toggle_fxaa, ["ON", "OFF"]), _fxaa_value),
    ]


@dataclass
class KeybindRow:
    spec: ActionSpec
    help_badge: HelpBadge = field(init=False)
    hover: float = 0.0
    bind_hover: float = 0.0
    unset_hover: float = 0.0
    reset_hover: float = 0.0
    bind_hot: bool = False
    unset_hot: bool = False
    reset_hot: bool = False
    rect: rl.Rectangle = None
    bind_rect: rl.Rectangle = None
    unset_rect: rl.Rectangle = None
    reset_rect: rl.Rectangle = None

    def __post_init__(self) -> None:
        self.help_badge = HelpBadge(self.spec.hint)


class SettingsScene(BackdropScene):
    TABS = ("GRAPHICS", "DISPLAY", "AUDIO", "INPUT", "DEFAULTS")
    INPUT_TAB = 3

    def __init__(self, app, on_back: Callable[[], None] | None = None, embedded: bool = False) -> None:
        super().__init__(app)
        self._on_back = on_back
        self._embedded = bool(embedded)
        self.dim = 0.48
        self.tab = 0
        self.tab_hover = [0.0] * len(self.TABS)
        self.tab_hot = [False] * len(self.TABS)
        self.tab_rects = [rl.Rectangle(0, 0, 0, 0) for _ in self.TABS]
        self.scroll = [0.0] * len(self.TABS)
        self.scroll_goal = [0.0] * len(self.TABS)
        self._sb_dragging = False
        self._sb_drag_offset = 0.0
        self._sb_hover = 0.0
        self.back_btn = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=165)

        # Input tab state: mouse speed slider + reset, Board/Combat/Function keybind rows, capture & conflict modal
        from ..ui.slider import Slider

        self._mouse_slider = Slider(
            self._mouse_speed_norm,
            self._set_mouse_speed_norm,
            self._mouse_speed_done,
            allow_wheel=False,
        )
        self._mouse_help = HelpBadge(
            f"Adjusts mouse camera sensitivity from {MOUSE_SPEED_MIN} (slowest) to {MOUSE_SPEED_MAX} (fastest). "
            f"Default is {MOUSE_SPEED_DEFAULT} (1.0x). Applies to 3D combat aim and board camera orbit."
        )
        self._mouse_row_hover = 0.0
        self._mouse_row_rect = rl.Rectangle(0, 0, 0, 0)
        self._mouse_reset_rect = rl.Rectangle(0, 0, 0, 0)
        self._mouse_reset_hover = 0.0
        self._mouse_reset_hot = False
        self.board_key_rows: list[KeybindRow] = [KeybindRow(s) for s in BOARD_ACTIONS]
        self.combat_key_rows: list[KeybindRow] = [KeybindRow(s) for s in COMBAT_ACTIONS]
        self.system_key_rows: list[KeybindRow] = [KeybindRow(s) for s in SYSTEM_ACTIONS]
        self._listening_action: Optional[str] = None
        self._listen_skip_frame: bool = False
        self._conflict_modal: Optional[dict] = None
        self._conflict_ok_btn = TextButton("OK", self._dismiss_conflict, size=26, accent=config.GOLD, width=160)
        self._input_layout_cache: dict = {}

        self.rows: list[list[Row]] = [
            build_graphics_rows(self.app),
            [
                self._row("WINDOW MODE", ["FULLSCREEN", "WINDOWED"], lambda d: self._toggle_full(),
                          self._display_value,
                          lambda: f"Toggle borderless fullscreen or windowed mode ({self._inputs().label('sys_fullscreen')})."),
                self._row("FPS COUNTER", ["ON", "OFF"], lambda d: self._toggle_fps(),
                          self._fps_value,
                          lambda: f"Show framerate and quality tier in the corner ({self._inputs().label('sys_fps')})."),
            ],
            self._audio_rows(),
            [],  # INPUT tab renders Mouse Speed + Board, Combat, and Function Key rows
            [
                self._row("DEFAULT BATTLEFIELD", list(ENV_LABELS.values()), self._step_env, self._env_value,
                          "Starting battlefield for new lobbies and the main menu backdrop. FOLLOW LAST BATTLE reuses your previous match."),
                self._row("DEFAULT RULESET", ["CHAOS (UNRESTRICTED)", "STANDARD (XIANGQI)"],
                          lambda d: self._toggle_movement(), self._ruleset_value,
                          "Default ruleset when hosting: CHAOS frees General, Advisor & Elephant and promotes Soldiers to Dragon; STANDARD follows classic Xiangqi."),
                self._row("DEFAULT SIDE", ["RED", "BLACK"], lambda d: self._toggle_side(), self._side_value,
                          "Default faction when hosting: Red moves first, Black moves second."),
                self._row("DEFAULT PIECE STYLE", ["CHINESE TEXT", "ICONS"], lambda d: self._toggle_piece_style(),
                          self._piece_style_value,
                          "Default engravings on pieces and HUD: Chinese Characters or carved Emblem Icons."),
            ],
        ]

    def _audio_rows(self):
        from .. import volume
        from ..ui.slider import Slider

        def pct(v):
            return f"{round(v * 100)}%"

        def done_sample():
            volume.save()
            _ui_sfx("ui_click")

        global_sl = Slider(lambda: volume.state.master, volume.set_master, done_sample)
        music_sl = Slider(lambda: volume.state.music, volume.set_music, done_sample)
        effects_sl = Slider(lambda: volume.state.sfx, volume.set_sfx, done_sample)
        return [
            Row("GLOBAL VOLUME", "Master volume scaling both music and sound effects.",
                global_sl, lambda: (pct(volume.state.master), config.RED_ACCENT)),
            Row("MUSIC VOLUME", "Menu and battle background music volume.",
                music_sl, lambda: (pct(volume.state.music), config.CYAN_ACCENT)),
            Row("EFFECTS VOLUME", "Combat hits, clashes, footsteps, and interface sounds.",
                effects_sl, lambda: (pct(volume.state.sfx), config.GOLD)),
        ]

    def _row(self, label, options, step, value, hint, enabled=None) -> Row:
        return Row(label, hint, Selector(step, options), value, enabled=enabled)

    # -- value getters ------------------------------------------------------
    def _quality_value(self):
        p = getattr(self.app, "quality_preset", None) or get_quality_preset(getattr(self.app, "quality", "high"))
        accents = {
            "low": config.CYAN_ACCENT,
            "medium": (140, 230, 180, 255),
            "high": config.GOLD,
            "ultra": config.RED_ACCENT,
        }
        return p.label, accents.get(p.key, config.GOLD)

    def _quality_hint(self) -> str:
        p = getattr(self.app, "quality_preset", None) or get_quality_preset(getattr(self.app, "quality", "high"))
        return f"Graphics preset ({p.label}): {p.summary}"

    def _rt_value(self):
        on = self.app.ray_tracing
        return ("ON" if on else "OFF"), (config.RED_ACCENT if on else config.TEXT_DIM)

    def _rt_quality_value(self):
        half = self.app.rt_half_res
        if not self.app.ray_tracing:
            return ("HALF" if half else "FULL"), config.TEXT_DIM
        return ("HALF" if half else "FULL"), (config.RED_ACCENT if not half else config.CYAN_ACCENT)

    def _hdr_value(self):
        on = getattr(self.app, "hdr", False)
        return ("ON" if on else "OFF"), (config.GOLD if on else config.TEXT_DIM)

    def _hdr_hint(self) -> str:
        ctrl = getattr(self.app, "hdr_ctrl", None)
        st = ctrl.status if ctrl is not None else None
        if st is not None and st.supported and st.can_toggle:
            extra = f"Syncs OS HDR ({st.note}) and restores on exit."
        elif st is not None and st.supported:
            extra = f"{st.note}."
        else:
            extra = "SDR display detected: ON uses internal 16-bit HDR tone-mapping."
        return f"16-bit HDR lighting, bloom, and ACES tone-mapping ({self._inputs().label('sys_hdr')}). {extra}"

    def _fxaa_value(self):
        on = self.app.fxaa
        return ("ON" if on else "OFF"), (config.CYAN_ACCENT if on else config.TEXT_DIM)

    def _fps_value(self):
        on = self.app.show_fps
        return ("ON" if on else "OFF"), (config.CYAN_ACCENT if on else config.TEXT_DIM)

    def _display_value(self):
        full = self.app.is_fullscreen()
        return ("FULLSCREEN" if full else "WINDOWED"), config.CYAN_ACCENT

    def _env_value(self):
        key = self.app.default_env_value()
        accents = {"sea": config.CYAN_ACCENT, "sky": (190, 225, 255, 255), "lava": (255, 118, 42, 255),
                   "last": config.GOLD}
        return ENV_LABELS[key], accents[key]

    def _ruleset_value(self):
        if self.app.unrestricted_movement:
            return "CHAOS (UNRESTRICTED)", config.CYAN_ACCENT
        return "STANDARD (XIANGQI)", config.GOLD

    def _side_value(self):
        from ..game import Side

        red = self.app.default_side is Side.RED
        return ("RED" if red else "BLACK"), (config.RED_ACCENT if red else config.CYAN_ACCENT)

    def _piece_style_value(self):
        icon = self.app.default_piece_style == "icon"
        return ("ICONS" if icon else "CHINESE TEXT"), (config.CYAN_ACCENT if icon else config.GOLD)

    # -- actions ------------------------------------------------------------
    def _step_quality(self, d: int) -> None:
        cur = getattr(self.app, "quality", "high")
        i = QUALITY_ORDER.index(cur) if cur in QUALITY_ORDER else 2
        self.app.set_quality(QUALITY_ORDER[(i + d) % len(QUALITY_ORDER)], apply_defaults=True)

    def _toggle_rt(self) -> None:
        self.app.set_ray_tracing(not self.app.ray_tracing)

    def _toggle_rt_quality(self) -> None:
        if self.app.ray_tracing:
            self.app.set_rt_half_res(not self.app.rt_half_res)

    def _toggle_hdr(self) -> None:
        self.app.set_hdr(not getattr(self.app, "hdr", False))

    def _toggle_fxaa(self) -> None:
        self.app.set_fxaa(not self.app.fxaa)

    def _step_env(self, d: int) -> None:
        cur = self.app.default_env_value()
        i = ENV_ORDER.index(cur) if cur in ENV_ORDER else 0
        self.app.set_default_env(ENV_ORDER[(i + d) % len(ENV_ORDER)])

    def _toggle_movement(self) -> None:
        self.app.set_unrestricted_movement(not self.app.unrestricted_movement)

    def _toggle_side(self) -> None:
        from ..game import Side

        self.app.set_default_side(Side.BLACK if self.app.default_side is Side.RED else Side.RED)

    def _toggle_piece_style(self) -> None:
        self.app.set_default_piece_style("text" if self.app.default_piece_style == "icon" else "icon")

    def _toggle_fps(self) -> None:
        self.app.show_fps = not self.app.show_fps

    def _toggle_full(self) -> None:
        self.app.toggle_fullscreen()

    def _inputs(self):
        return getattr(self.app, "inputs", DEFAULT_INPUTS)

    def _mouse_speed_norm(self) -> float:
        sp = self._inputs().mouse_speed
        return (sp - MOUSE_SPEED_MIN) / float(MOUSE_SPEED_MAX - MOUSE_SPEED_MIN)

    def _set_mouse_speed_norm(self, u: float) -> None:
        val = int(round(MOUSE_SPEED_MIN + max(0.0, min(1.0, float(u))) * (MOUSE_SPEED_MAX - MOUSE_SPEED_MIN)))
        if hasattr(self.app, "set_mouse_speed"):
            self.app.set_mouse_speed(val, save=False)
        else:
            self._inputs().set_mouse_speed(val)

    def _mouse_speed_done(self) -> None:
        sp = self._inputs().mouse_speed
        if hasattr(self.app, "set_mouse_speed"):
            self.app.set_mouse_speed(sp, save=True)
        _ui_sfx("ui_click")

    def _reset_mouse_speed(self) -> None:
        if hasattr(self.app, "reset_mouse_speed"):
            self.app.reset_mouse_speed()
        else:
            self._inputs().reset_mouse_speed()
        _ui_sfx("ui_click")

    def _keybind_sections(self):
        return (
            ("BOARD CONTROLS", config.GOLD, self.board_key_rows),
            ("COMBAT CONTROLS", config.CYAN_ACCENT, self.combat_key_rows),
            ("FUNCTION KEYS", (255, 162, 98, 255), self.system_key_rows),
        )

    def _all_key_rows(self) -> list[KeybindRow]:
        return self.board_key_rows + self.combat_key_rows + self.system_key_rows

    def _dismiss_conflict(self) -> None:
        self._conflict_modal = None

    def _show_conflict(self, action_id: str, code: str, conflicts: list[ActionSpec]) -> None:
        target = ACTIONS_BY_ID[action_id]
        key_lbl = display_label(code)
        old_names = ", ".join(c.label for c in conflicts)
        self._conflict_modal = {
            "key_label": key_lbl,
            "old_names": old_names,
            "new_name": target.label,
            "category": target.category.upper(),
            "conflicts": list(conflicts),
        }

    def _apply_set_bind(self, action_id: str, code: str) -> list[ActionSpec]:
        if hasattr(self.app, "set_keybind"):
            conflicts = self.app.set_keybind(action_id, code)
        else:
            conflicts = self._inputs().set_bind(action_id, code)
        _ui_sfx("ui_click")
        if conflicts:
            self._show_conflict(action_id, code, conflicts)
        return conflicts

    def _apply_unset_bind(self, action_id: str) -> None:
        if hasattr(self.app, "unset_keybind"):
            self.app.unset_keybind(action_id)
        else:
            self._inputs().unset_bind(action_id)
        _ui_sfx("ui_click")

    def _apply_reset_bind(self, action_id: str) -> list[ActionSpec]:
        spec = ACTIONS_BY_ID.get(action_id)
        if spec is None:
            return []
        if hasattr(self.app, "reset_keybind"):
            conflicts = self.app.reset_keybind(action_id)
        else:
            conflicts = self._inputs().reset_bind(action_id)
        _ui_sfx("ui_click")
        if conflicts:
            self._show_conflict(action_id, spec.default, conflicts)
        return conflicts

    def is_capturing_input(self) -> bool:
        return self._listening_action is not None or self._conflict_modal is not None

    def back(self) -> None:
        if self._on_back is not None:
            self._on_back()
        else:
            self.app.go_menu()

    def mouse(self):
        if self._embedded:
            return rl.get_mouse_position(), rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
        return super().mouse()

    def handle_escape(self) -> bool:
        if self._conflict_modal is not None:
            _ui_sfx("ui_click")
            self._dismiss_conflict()
            return True
        if self._listening_action is not None:
            _ui_sfx("ui_click")
            self._listening_action = None
            return True
        _ui_sfx("menu_boom")
        self.back()
        return True

    # -- layout -------------------------------------------------------------
    def _input_content_height(self, sc: float) -> float:
        mouse_block = 98.0 * sc
        hdr_h = 46.0 * sc
        kb_step = 62.0 * sc
        sec_gap = 18.0 * sc
        sections = self._keybind_sections()
        total = mouse_block
        for idx, (_title, _acc, krows) in enumerate(sections):
            total += hdr_h + len(krows) * kb_step
            if idx < len(sections) - 1:
                total += sec_gap
        return total + 16.0 * sc

    def _metrics(self):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        # Full width on narrow/half-screen windows, cleanly capped on wide monitors
        pad = max(14.0, 20.0 * sc)
        frame_w = min(w - pad * 2.0, max(1220.0, 1220.0 * sc))
        frame_h = min(h - pad * 2.0, max(760.0, 760.0 * sc))
        fx = (w - frame_w) * 0.5
        fy = (h - frame_h) * 0.5
        side_w = max(168.0, min(265.0 * sc, frame_w * 0.25))
        side_rect = rl.Rectangle(fx, fy, side_w, frame_h)
        gap = max(12.0, 16.0 * sc)
        stage_x = side_rect.x + side_rect.width + gap
        stage_rect = rl.Rectangle(stage_x, fy, max(180.0, frame_w - side_w - gap), frame_h)

        ox = stage_rect.x + max(18.0, 32.0 * sc)
        ow = max(120.0, stage_rect.width - max(44.0, 72.0 * sc))
        top = stage_rect.y + 84.0 * sc
        row_step = 94.0 * sc
        view_h = max(160.0 * sc, stage_rect.height - 112.0 * sc)
        if self.tab == self.INPUT_TAB:
            content_h = self._input_content_height(sc)
        else:
            content_h = len(self.rows[self.tab]) * row_step
        max_scroll = max(0.0, content_h - view_h)
        return w, h, sc, side_rect, stage_rect, ox, ow, top, row_step, view_h, content_h, max_scroll

    def _scrollbar_rects(self, ox, ow, top, view_h, content_h, max_scroll, sc):
        track_w = max(8.0, 10.0 * sc)
        track_x = ox + ow + 18 * sc
        track = rl.Rectangle(track_x, top, track_w, view_h)
        if max_scroll <= 1.0:
            return track, None
        thumb_h = max(40.0 * sc, view_h * (view_h / max(content_h, 1.0)))
        u = max(0.0, min(1.0, self.scroll[self.tab] / max_scroll))
        thumb_y = top + (view_h - thumb_h) * u
        thumb = rl.Rectangle(track_x - 1.0, thumb_y, track_w + 2.0, thumb_h)
        return track, thumb

    def _layout_input_tab(self, ox: float, ow: float, top: float, sc: float, sy: float) -> None:
        f = self.app.font
        binds = self._inputs()
        y = top - sy

        # 1. Mouse Speed Slider + Reset button
        rst_w = max(82.0, min(104.0 * sc, ow * 0.20))
        sl_gap = 10.0 * sc
        sl_w = max(120.0, ow - rst_w - sl_gap)
        self._mouse_slider.value = f"{binds.mouse_speed}"
        self._mouse_slider.color = config.CYAN_ACCENT
        self._mouse_slider.disabled = False
        self._mouse_slider.layout(f, ox, y + 24.0 * sc, sl_w, 20.0 * sc, "left")
        self._mouse_reset_rect = rl.Rectangle(ox + sl_w + sl_gap, self._mouse_slider.y, rst_w, self._mouse_slider.h)
        self._mouse_row_rect = rl.Rectangle(ox - 8.0, y - 6.0, ow + 16.0, 78.0 * sc)
        if f is not None:
            ms_m = measure(f, "MOUSE SPEED", 13.0 * sc, 1.5)
            self._mouse_help.layout(ox + ms_m.x + 18.0 * sc, y + ms_m.y * 0.48, sc)
        mouse_y = y
        y += 98.0 * sc

        # 2. Board, Combat, and Function Keybind Categories
        hdr_h = 46.0 * sc
        kb_h = 54.0 * sc
        kb_step = 62.0 * sc
        bind_w = max(116.0, min(158.0 * sc, ow * 0.28))
        bind_h = 38.0 * sc
        act_w = max(58.0, min(72.0 * sc, ow * 0.13))
        act_h = 30.0 * sc
        act_gap = 7.0 * sc

        headers = []
        for title, accent, krows in self._keybind_sections():
            headers.append((title, accent, y))
            y += hdr_h
            for kr in krows:
                kr.rect = rl.Rectangle(ox - 6.0, y, ow + 12.0, kb_h)
                by = y + (kb_h - bind_h) * 0.5
                bx = ox + ow - bind_w
                kr.bind_rect = rl.Rectangle(bx, by, bind_w, bind_h)
                ay = y + (kb_h - act_h) * 0.5
                rx = bx - act_gap - act_w
                kr.reset_rect = rl.Rectangle(rx, ay, act_w, act_h)
                ux = rx - act_gap - act_w
                kr.unset_rect = rl.Rectangle(ux, ay, act_w, act_h)
                if f is not None:
                    max_lbl_w = max(80.0, kr.unset_rect.x - ox - 36.0 * sc)
                    lsz = fit_size(f, kr.spec.label, 12.5 * sc, max_lbl_w, 1.1)
                    lm = measure(f, kr.spec.label, lsz, 1.1)
                    ly = y + (kb_h - lm.y) * 0.5
                    kr.help_badge.layout(ox + 4.0 * sc + lm.x + 18.0 * sc, ly + lm.y * 0.48, sc)
                y += kb_step
            y += 18.0 * sc

        self._input_layout_cache = {"mouse_y": mouse_y, "headers": headers}

    def _layout_rows(self) -> None:
        w, h, sc, side, stage, ox, ow, top, row_step, view_h, _ch, max_scroll = self._metrics()
        self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab]))
        self.scroll[self.tab] = max(0.0, min(max_scroll, self.scroll[self.tab]))
        sy = self.scroll[self.tab]
        f = self.app.font
        if self.tab == self.INPUT_TAB:
            self._layout_input_tab(ox, ow, top, sc, sy)
        else:
            for i, row in enumerate(self.rows[self.tab]):
                y = top + i * row_step - sy
                text_val, col = row.value()
                row.selector.value = text_val
                row.selector.color = col
                row.selector.disabled = row.enabled is not None and not row.enabled()
                row.selector.layout(f, ox, y + 24 * sc, ow, 20 * sc, "left")
                row.rect = rl.Rectangle(ox - 8, y - 6, ow + 16, 76 * sc)
        self.back_btn.fixed_width = min(165.0, max(100.0, (side.width - 24.0) / max(0.5, sc)))
        self.back_btn.layout(side.x + side.width * 0.5, side.y + side.height - 38 * sc)

    def _conflict_card_rect(self, w: float, h: float, sc: float) -> rl.Rectangle:
        cw = min(w - 40.0, 560.0 * sc)
        ch = max(250.0 * sc, 275.0 * sc)
        return rl.Rectangle((w - cw) * 0.5, (h - ch) * 0.5, cw, ch)

    def _clear_all_tooltip_hovers(self) -> None:
        self._mouse_help.hovered = False
        self._mouse_help.hover = 0.0
        for kr in self._all_key_rows():
            kr.help_badge.hovered = False
            kr.help_badge.hover = 0.0
        for tab_rows in self.rows:
            for row in tab_rows:
                row.help_badge.hovered = False
                row.help_badge.hover = 0.0

    def update(self, dt: float) -> None:
        if not self._embedded:
            super().update(dt)
        w, h, sc, side, stage, ox, ow, top, row_step, view_h, content_h, max_scroll = self._metrics()
        self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab]))
        self.scroll[self.tab] = damp(self.scroll[self.tab], self.scroll_goal[self.tab], 16.0, dt)
        self._layout_rows()

        tab_y0 = side.y + 94 * sc
        tab_h = 46 * sc
        tab_gap = 10 * sc
        for i in range(len(self.TABS)):
            self.tab_rects[i] = rl.Rectangle(side.x + 14 * sc, tab_y0 + i * (tab_h + tab_gap),
                                             side.width - 28 * sc, tab_h)
        if not self._embedded and self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()

        # 1. Conflict warning modal intercepts all input until dismissed
        if self._conflict_modal is not None:
            card = self._conflict_card_rect(w, h, sc)
            self._conflict_ok_btn.layout(w * 0.5, card.y + card.height - 44.0 * sc)
            self._conflict_ok_btn.update(self.app.font, dt, mouse, clicked)
            if (rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER)
                    or rl.is_key_pressed(rl.KEY_SPACE)):
                _ui_sfx("ui_click")
                self._dismiss_conflict()
            elif clicked and not rl.check_collision_point_rec(mouse, card):
                _ui_sfx("ui_click")
                self._dismiss_conflict()
            return

        # 2. Keybind capture mode listens for the next pressed key or mouse button
        if self._listening_action is not None:
            if self._listen_skip_frame:
                self._listen_skip_frame = False
                return
            code = capture_next_input()
            if code is not None:
                aid = self._listening_action
                self._listening_action = None
                self._apply_set_bind(aid, code)
            return

        for i, r in enumerate(self.tab_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.tab_hot[i]:
                _ui_sfx("ui_hover")
            self.tab_hot[i] = hot
            self.tab_hover[i] = damp(self.tab_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                if self.tab != i:
                    _ui_sfx("ui_click")
                    self._clear_all_tooltip_hovers()
                self.tab = i
                self._sb_dragging = False
                self._layout_rows()
                w, h, sc, side, stage, ox, ow, top, row_step, view_h, content_h, max_scroll = self._metrics()

        view_rect = rl.Rectangle(ox - 16, top - 10, ow + 56 * sc, view_h + 20)
        track, thumb = self._scrollbar_rects(ox, ow, top, view_h, content_h, max_scroll, sc)
        if max_scroll > 1.0:
            wheel = rl.get_mouse_wheel_move()
            if wheel and rl.check_collision_point_rec(mouse, view_rect):
                self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab] - wheel * 64 * sc))
            hit_track = rl.Rectangle(track.x - 10, track.y, track.width + 20, track.height)
            sb_hot = rl.check_collision_point_rec(mouse, hit_track) or self._sb_dragging
            self._sb_hover = damp(self._sb_hover, 1.0 if sb_hot else 0.0, 14.0, dt)
            if clicked and thumb is not None and rl.check_collision_point_rec(mouse, hit_track):
                self._sb_dragging = True
                if rl.check_collision_point_rec(mouse, rl.Rectangle(thumb.x - 10, thumb.y, thumb.width + 20, thumb.height)):
                    self._sb_drag_offset = mouse.y - thumb.y
                else:
                    self._sb_drag_offset = thumb.height * 0.5
            if self._sb_dragging:
                if rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT) and thumb is not None:
                    span = max(1.0, view_h - thumb.height)
                    u = max(0.0, min(1.0, (mouse.y - self._sb_drag_offset - top) / span))
                    self.scroll_goal[self.tab] = u * max_scroll
                    self.scroll[self.tab] = self.scroll_goal[self.tab]
                else:
                    self._sb_dragging = False
        else:
            self._sb_dragging = False
            self._sb_hover = damp(self._sb_hover, 0.0, 14.0, dt)

        self._layout_rows()
        in_view = rl.check_collision_point_rec(mouse, rl.Rectangle(ox - 12, top - 6, ow + 24, view_h + 12))
        if self.tab == self.INPUT_TAB:
            self._update_input_tab(dt, mouse, clicked, in_view)
        else:
            for row in self.rows[self.tab]:
                if (in_view or getattr(row.selector, "dragging", False)) and not self._sb_dragging:
                    row.selector.update(dt, mouse, clicked)
                    row.help_badge.update(dt, mouse)
                    hot = row.selector.hovered or row.help_badge.hovered or (in_view and rl.check_collision_point_rec(mouse, row.rect))
                else:
                    row.selector.update(dt, rl.Vector2(-9999, -9999), False)
                    row.help_badge.update(dt, None)
                    hot = False
                row.hover = damp(row.hover, 1.0 if hot else 0.0, 12.0, dt)
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def _update_input_tab(self, dt: float, mouse, clicked: bool, in_view: bool) -> None:
        binds = self._inputs()
        off = rl.Vector2(-9999, -9999)
        can_hit = in_view and not self._sb_dragging
        _, _, _, _, _, _, _, top, _, view_h, _, _ = self._metrics()

        # Mouse Speed slider + reset button
        mouse_visible = (
            self._mouse_row_rect.y + self._mouse_row_rect.height > top
            and self._mouse_row_rect.y < top + view_h
        )
        if ((can_hit and mouse_visible) or self._mouse_slider.dragging) and not self._sb_dragging:
            self._mouse_slider.update(dt, mouse, clicked)
            self._mouse_help.update(dt, mouse if (can_hit and mouse_visible) else None)
            rst_hot = can_hit and mouse_visible and rl.check_collision_point_rec(mouse, self._mouse_reset_rect)
            if rst_hot and not self._mouse_reset_hot:
                _ui_sfx("ui_hover")
            self._mouse_reset_hot = rst_hot
            if rst_hot and clicked:
                self._reset_mouse_speed()
            row_hot = (
                self._mouse_slider.hovered
                or self._mouse_help.hovered
                or rst_hot
                or (can_hit and mouse_visible and rl.check_collision_point_rec(mouse, self._mouse_row_rect))
            )
        else:
            self._mouse_slider.update(dt, off, False)
            self._mouse_help.update(dt, None)
            self._mouse_reset_hot = False
            row_hot = False
        self._mouse_reset_hover = damp(self._mouse_reset_hover, 1.0 if self._mouse_reset_hot else 0.0, 14.0, dt)
        self._mouse_row_hover = damp(self._mouse_row_hover, 1.0 if row_hot else 0.0, 12.0, dt)

        # Board, Combat, and Function Keybind rows
        for kr in self._all_key_rows():
            code = binds.get(kr.spec.action_id)
            is_set = code is not None
            visible = kr.rect is not None and (kr.rect.y + kr.rect.height > top) and (kr.rect.y < top + view_h)
            if can_hit and visible and not self._mouse_slider.dragging:
                kr.help_badge.update(dt, mouse)
                in_row = rl.check_collision_point_rec(mouse, kr.rect)
                b_hot = rl.check_collision_point_rec(mouse, kr.bind_rect)
                r_hot = in_row and rl.check_collision_point_rec(mouse, kr.reset_rect)
                u_hot = in_row and is_set and rl.check_collision_point_rec(mouse, kr.unset_rect)
                if b_hot and not kr.bind_hot:
                    _ui_sfx("ui_hover")
                if r_hot and not kr.reset_hot:
                    _ui_sfx("ui_hover")
                if u_hot and not kr.unset_hot:
                    _ui_sfx("ui_hover")
                kr.bind_hot, kr.reset_hot, kr.unset_hot = b_hot, r_hot, u_hot
                row_h = in_row or kr.help_badge.hovered or b_hot or r_hot or u_hot
                if clicked:
                    if u_hot:
                        self._apply_unset_bind(kr.spec.action_id)
                    elif r_hot:
                        self._apply_reset_bind(kr.spec.action_id)
                    elif b_hot:
                        _ui_sfx("ui_click")
                        self._listening_action = kr.spec.action_id
                        self._listen_skip_frame = True
                        return
            else:
                kr.help_badge.update(dt, None)
                kr.bind_hot = kr.reset_hot = kr.unset_hot = False
                row_h = False
            kr.hover = damp(kr.hover, 1.0 if row_h else 0.0, 14.0, dt)
            kr.bind_hover = damp(kr.bind_hover, 1.0 if kr.bind_hot else 0.0, 14.0, dt)
            kr.reset_hover = damp(kr.reset_hover, 1.0 if kr.reset_hot else 0.0, 14.0, dt)
            kr.unset_hover = damp(kr.unset_hover, 1.0 if kr.unset_hot else 0.0, 14.0, dt)

    def _draw_input_tab(self, f, ox: float, ow: float, top: float, view_h: float, sc: float) -> None:
        binds = self._inputs()
        cache = self._input_layout_cache
        mouse_y = cache.get("mouse_y", top)

        # 1. Mouse Speed row
        if mouse_y + 92.0 * sc >= top - 16.0 and mouse_y <= top + view_h + 16.0:
            lab_col = C((
                config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * self._mouse_row_hover * 0.5,
                config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * self._mouse_row_hover * 0.5,
                config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * self._mouse_row_hover * 0.5,
            ))
            lw_t, lh_t = text(f, "MOUSE SPEED", ox, mouse_y, 13 * sc, lab_col, spacing=1.5)
            self._mouse_help.layout(ox + lw_t + 18 * sc, mouse_y + lh_t * 0.48, sc)
            self._mouse_help.draw()
            self._mouse_slider.draw(f)

            # Reset button beside Mouse Speed slider
            rr = self._mouse_reset_rect
            modified = binds.mouse_speed != MOUSE_SPEED_DEFAULT
            rh = self._mouse_reset_hover
            draw_aero_panel(
                rr,
                alpha=0.96 if (modified or rh > 0.05) else 0.68,
                accent=config.GOLD if (modified or rh > 0.05) else INLAY_BRASS,
                tint="aqua" if rh > 0.15 else "wood",
                radius_px=8.0 * sc,
                glow=0.65 * rh + (0.20 if modified else 0.0),
            )
            rsz = fit_size(f, "RESET", 12.5 * sc, rr.width - 12.0 * sc, 1.0)
            rm = measure(f, "RESET", rsz, 1.0)
            rcol = C(config.GOLD if (rh > 0.15 or modified) else config.TEXT_DIM)
            text(f, "RESET", rr.x + rr.width * 0.5, rr.y + (rr.height - rm.y) * 0.5,
                 rsz, rcol, spacing=1.0, shadow=False, align="center")

        # 2. Board, Combat, and Function Keybind Categories
        headers = cache.get("headers", ())
        sections = self._keybind_sections()
        for (title, accent, hy), (_st, _sa, krows) in zip(headers, sections):
            if hy + 46.0 * sc >= top - 16.0 and hy <= top + view_h + 16.0:
                rl.draw_rectangle_rounded(
                    rl.Rectangle(ox, hy + 8.0 * sc, 4.0 * sc, 20.0 * sc),
                    1.0, 3, C(accent),
                )
                text(f, title, ox + 14.0 * sc, hy + 10.0 * sc, 15.0 * sc, C(accent), spacing=1.6)
                glow_line(ox + ow * 0.5, hy + 36.0 * sc, ow, accent, INLAY_BRASS, 0.55)

            for kr in krows:
                if kr.rect is None:
                    continue
                ry = kr.rect.y
                if ry + kr.rect.height < top - 16.0 or ry > top + view_h + 16.0:
                    continue

                is_listening = self._listening_action == kr.spec.action_id
                code = binds.get(kr.spec.action_id)
                is_set = code is not None
                is_def = binds.is_default(kr.spec.action_id)
                row_g = 1.0 if is_listening else kr.hover

                # Subtle hover plate behind the row
                if row_g > 0.02:
                    draw_aero_panel(
                        kr.rect,
                        alpha=0.52 * row_g,
                        accent=config.GOLD if is_listening else accent,
                        tint="aqua" if is_listening else "wood",
                        radius_px=8.0 * sc,
                        glow=0.35 * row_g,
                    )

                # Action label + circular (?) help badge
                lab_col = C((
                    config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * row_g * 0.75,
                    config.TEXT_DIM[1] + (245 - config.TEXT_DIM[1]) * row_g * 0.75,
                    config.TEXT_DIM[2] + (235 - config.TEXT_DIM[2]) * row_g * 0.75,
                ))
                max_lbl_w = max(80.0, kr.unset_rect.x - ox - 36.0 * sc)
                lsz = fit_size(f, kr.spec.label, 12.5 * sc, max_lbl_w, 1.1)
                lm = measure(f, kr.spec.label, lsz, 1.1)
                ly = ry + (kr.rect.height - lm.y) * 0.5
                lw_t, lh_t = text(f, kr.spec.label, ox + 4.0 * sc, ly, lsz, lab_col, spacing=1.1)
                kr.help_badge.layout(ox + 4.0 * sc + lw_t + 18.0 * sc, ly + lh_t * 0.48, sc)
                kr.help_badge.draw()

                # Hover-revealed UNSET & RESET buttons (shown when hovered and not listening)
                if kr.hover > 0.04 and not is_listening:
                    ha = kr.hover
                    if is_set:
                        ur = kr.unset_rect
                        ug = kr.unset_hover
                        draw_aero_panel(
                            ur,
                            alpha=0.92 * ha,
                            accent=config.RED_ACCENT,
                            tint="aqua" if ug > 0.15 else "wood",
                            radius_px=7.0 * sc,
                            glow=0.70 * ug,
                        )
                        usz = fit_size(f, "UNSET", 10.0 * sc, ur.width - 8.0 * sc, 0.8)
                        um = measure(f, "UNSET", usz, 0.8)
                        text(f, "UNSET", ur.x + ur.width * 0.5, ur.y + (ur.height - um.y) * 0.5,
                             usz, C(config.RED_ACCENT if ug > 0.15 else config.TEXT, ha),
                             spacing=0.8, shadow=False, align="center")

                    rr = kr.reset_rect
                    rg = kr.reset_hover
                    draw_aero_panel(
                        rr,
                        alpha=(0.92 if (not is_def or rg > 0.1) else 0.70) * ha,
                        accent=config.GOLD,
                        tint="aqua" if rg > 0.15 else "wood",
                        radius_px=7.0 * sc,
                        glow=0.70 * rg + (0.18 if not is_def else 0.0),
                    )
                    rsz = fit_size(f, "RESET", 10.0 * sc, rr.width - 8.0 * sc, 0.8)
                    rm = measure(f, "RESET", rsz, 0.8)
                    text(f, "RESET", rr.x + rr.width * 0.5, rr.y + (rr.height - rm.y) * 0.5,
                         rsz, C(config.GOLD if (rg > 0.15 or not is_def) else config.TEXT_DIM, ha),
                         spacing=0.8, shadow=False, align="center")

                # Keybind pill button on the right
                br = kr.bind_rect
                if is_listening:
                    b_lbl = "PRESS KEY..."
                    b_accent = config.GOLD
                    b_col = config.GOLD
                    b_glow = 0.90
                    b_tint = "aqua"
                elif is_set:
                    b_lbl = display_label(code)
                    b_accent = accent
                    b_col = config.TEXT if kr.bind_hover > 0.15 else accent
                    b_glow = 0.25 + 0.55 * kr.bind_hover
                    b_tint = "aqua" if kr.bind_hover > 0.15 else "wood"
                else:
                    b_lbl = "UNBOUND"
                    b_accent = config.RED_ACCENT
                    b_col = (255, 118, 108, 255)
                    b_glow = 0.15 + 0.45 * kr.bind_hover
                    b_tint = "wood"

                draw_aero_panel(
                    br,
                    alpha=0.96,
                    accent=b_accent,
                    tint=b_tint,
                    radius_px=8.0 * sc,
                    glow=b_glow,
                )
                bsz = fit_size(f, b_lbl, 13.0 * sc, br.width - 16.0 * sc, 1.0)
                bm = measure(f, b_lbl, bsz, 1.0)
                text(f, b_lbl, br.x + br.width * 0.5, br.y + (br.height - bm.y) * 0.5,
                     bsz, C(b_col), spacing=1.0, shadow=False, align="center")

    def _draw_conflict_modal(self, f, w: float, h: float, sc: float) -> None:
        m = self._conflict_modal
        if m is None:
            return
        rl.draw_rectangle(0, 0, int(w), int(h), rl.Color(3, 4, 7, 175))
        card = self._conflict_card_rect(w, h, sc)
        draw_aero_panel(
            card,
            alpha=0.96,
            accent=config.RED_ACCENT,
            tint="wood",
            radius_px=12.0 * sc,
            glow=0.55,
            corners=True,
        )
        df = get_display_font()
        inner_w = max(160.0, card.width - 56.0 * sc)
        tsz = fit_size(df, "KEYBIND CONFLICT", 29.0 * sc, inner_w, 2.5)
        _, th = bold_glow_text(
            df, "KEYBIND CONFLICT", w * 0.5, card.y + 26.0 * sc, tsz,
            C(config.TEXT), C(config.RED_ACCENT), spacing=2.5,
        )
        line_y = card.y + 28.0 * sc + th + 14.0 * sc
        glow_line(w * 0.5, line_y, min(360.0 * sc, inner_w), config.RED_ACCENT, config.GOLD, 0.8)

        msg = (
            f"'{m['key_label']}' WAS ALREADY BOUND TO {m['old_names']}. "
            f"{m['old_names']} HAS BEEN UNSET AND '{m['key_label']}' IS NOW ASSIGNED TO {m['new_name']}."
        )
        mfs = 12.5 * sc
        lines = wrap_text(f, msg, mfs, inner_w, 1.0)
        if len(lines) > 4:
            mfs = 11.0 * sc
            lines = wrap_text(f, msg, mfs, inner_w, 0.9)
        my = line_y + 20.0 * sc
        for ln in lines[:4]:
            text(f, ln, w * 0.5, my, mfs, C(config.TEXT), spacing=1.0, align="center")
            my += mfs * 1.65

        self._conflict_ok_btn.layout(w * 0.5, card.y + card.height - 44.0 * sc)
        self._conflict_ok_btn.draw(f)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h, sc, side, stage, ox, ow, top, row_step, view_h, content_h, max_scroll = self._metrics()

        # Left sidebar rail (shared silhouette with Rules, Fighters & Licenses)
        df = get_display_font()
        draw_aero_panel(side, alpha=0.92, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc, corners=True)
        st_sz = fit_size(df, "SETTINGS", 29 * sc, side.width - 36 * sc, 2.0)
        bold_glow_text(df, "SETTINGS", side.x + 20 * sc, side.y + 18 * sc, st_sz,
                       C(config.TEXT), C(config.RED_ACCENT), spacing=2.0, align="left", strength=0.65)
        glow_line(side.x + side.width * 0.5, side.y + 66 * sc, side.width - 34 * sc,
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.7)

        for i, name in enumerate(self.TABS):
            r = self.tab_rects[i]
            active = i == self.tab
            g = 1.0 if active else self.tab_hover[i]
            if active or g > 0.03:
                draw_aero_panel(
                    r,
                    alpha=0.95 if active else 0.55 * g,
                    accent=config.GOLD if active else config.CYAN_ACCENT,
                    tint="aqua" if active else "wood",
                    radius_px=8.0 * sc,
                    glow=0.75 if active else 0.35 * g,
                )
            if active:
                rl.draw_rectangle_rounded(
                    rl.Rectangle(r.x + 3 * sc, r.y + 8 * sc, 3.5 * sc, r.height - 16 * sc),
                    1.0, 3, C(config.GOLD),
                )
            lsz = fit_size(f, name, 15 * sc, r.width - 26 * sc, 1.0)
            lm = measure(f, name, lsz, 1.0)
            col = C(config.GOLD) if active else C(config.TEXT if g > 0.2 else config.TEXT_DIM)
            text(f, name, r.x + 15 * sc, r.y + (r.height - lm.y) * 0.5, lsz, col, spacing=1.0)

        self.back_btn.draw(f)

        # Right options panel
        draw_aero_panel(stage, alpha=0.88, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
        bold_glow_text(df, self.TABS[self.tab], ox, stage.y + 18 * sc, 26 * sc,
                       C(config.TEXT), C(config.GOLD), spacing=2.0, align="left", strength=0.45)
        if self.tab == self.INPUT_TAB and self._listening_action is not None:
            hint_txt = "PRESS ANY KEY OR MOUSE BUTTON  ·  ESC TO CANCEL"
            hsz = fit_size(f, hint_txt, 11.0 * sc, max(120.0, ow - 140.0 * sc), 0.9)
            text(f, hint_txt, ox + ow, stage.y + 29 * sc, hsz, C(config.GOLD), spacing=0.9, align="right")
        glow_line(ox + ow * 0.5, stage.y + 60 * sc, ow, config.RED_ACCENT, config.CYAN_ACCENT, 0.55)

        self._layout_rows()
        sy = self.scroll[self.tab]
        sc_x = max(0, int(ox - 18))
        sc_y = max(0, int(top - 10))
        sc_w = max(1, int(ow + 36))
        sc_h = max(1, int(view_h + 16))
        rl.begin_scissor_mode(sc_x, sc_y, sc_w, sc_h)
        if self.tab == self.INPUT_TAB:
            self._draw_input_tab(f, ox, ow, top, view_h, sc)
        else:
            for i, row in enumerate(self.rows[self.tab]):
                y = top + i * row_step - sy
                if y + row_step < top - 16 or y > top + view_h + 16:
                    continue
                lab_col = C((config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * row.hover * 0.5,
                             config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * row.hover * 0.5,
                             config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * row.hover * 0.5))
                lw_t, lh_t = text(f, row.label, ox, y, 13 * sc, lab_col, spacing=1.5)
                row.help_badge.layout(ox + lw_t + 18 * sc, y + lh_t * 0.48, sc)
                row.help_badge.draw()
                row.selector.draw(f)
        rl.end_scissor_mode()

        # Scrollbar if needed
        track, thumb = self._scrollbar_rects(ox, ow, top, view_h, content_h, max_scroll, sc)
        draw_aero_scrollbar(track, thumb, hover=self._sb_hover, sc=sc)

        # Draw active (?) tooltip OUTSIDE scissor so it floats freely (skip while conflict modal is up)
        if self._conflict_modal is None:
            if self.tab == self.INPUT_TAB:
                draw_tooltip_for(self._mouse_help, sc)
                for kr in self._all_key_rows():
                    draw_tooltip_for(kr.help_badge, sc)
            else:
                for row in self.rows[self.tab]:
                    draw_tooltip_for(row.help_badge, sc)
        else:
            self._draw_conflict_modal(f, w, h, sc)
