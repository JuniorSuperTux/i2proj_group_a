"""SETTINGS scene: tabs on the left, options on the right (frameless)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pyray as rl

from .. import config
from ..core.quality import PRESETS, QUALITY_ORDER, get_quality_preset
from ..core.tween import damp
from ..ui.widgets import (C, Selector, TextButton, _ui_sfx, glow_line, glow_text, measure, page_columns, text,
                          ui_scale, wrap_text)
from .backdrop import BackdropScene

ENV_ORDER = ["sea", "sky", "lava", "last"]
ENV_LABELS = {"sea": "SEA", "sky": "SKY", "lava": "LAVA", "last": "FOLLOW LAST BATTLE"}


@dataclass
class Row:
    label: str
    hint: str | Callable[[], str]
    selector: Selector
    value: Callable[[], tuple[str, tuple]]   # -> (display text, colour)
    hover: float = 0.0
    rect: rl.Rectangle = None
    enabled: Callable[[], bool] | None = None   # None = always enabled

    def hint_str(self) -> str:
        return self.hint() if callable(self.hint) else self.hint


class SettingsScene(BackdropScene):
    TABS = ("GRAPHICS", "DISPLAY", "AUDIO", "DEFAULTS")

    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.42
        self.tab = 0
        self.tab_hover = [0.0] * len(self.TABS)
        self.tab_hot = [False] * len(self.TABS)
        self.tab_rects = [rl.Rectangle(0, 0, 0, 0) for _ in self.TABS]
        self.scroll = [0.0] * len(self.TABS)
        self.scroll_goal = [0.0] * len(self.TABS)
        self._sb_dragging = False
        self._sb_drag_offset = 0.0
        self._sb_hover = 0.0
        self.hint_text = ""
        self.hint_alpha = 0.0
        self.back_btn = TextButton("BACK", self.back, size=44)
        self.rows: list[list[Row]] = [
            [
                self._row("GRAPHICS QUALITY", [PRESETS[k].label for k in QUALITY_ORDER], self._step_quality,
                          self._quality_value, self._quality_hint),
                self._row("GLOBAL ILLUMINATION", ["ON", "OFF"], lambda d: self._toggle_rt(),
                          self._rt_value,
                          "Screen-space ray-marched global illumination: reflections, contact shadows and ambient "
                          "occlusion on the board and pieces (F4)."),
                self._row("RAY TRACING QUALITY", ["HALF", "FULL"], lambda d: self._toggle_rt_quality(),
                          self._rt_quality_value,
                          "HALF traces reflections, occlusion and contact shadows at half resolution (faster, slightly "
                          "softer reflections). FULL traces at native resolution (sharpest, heavier on the GPU). "
                          "Requires Global Illumination to be ON.",
                          enabled=lambda: self.app.ray_tracing),
                self._row("HDR LIGHTING", ["ON", "OFF"], lambda d: self._toggle_hdr(),
                          self._hdr_value, self._hdr_hint),
                self._row("ANTI-ALIASING (FXAA)", ["ON", "OFF"], lambda d: self._toggle_fxaa(),
                          self._fxaa_value, "Fast approximate anti-aliasing smooths jagged edges (F2)."),
            ],
            [
                self._row("WINDOW MODE", ["FULLSCREEN", "WINDOWED"], lambda d: self._toggle_full(),
                          self._display_value, "Switch between borderless fullscreen and windowed display (F11)."),
                self._row("FPS COUNTER", ["ON", "OFF"], lambda d: self._toggle_fps(),
                          self._fps_value, "Show a real-time framerate & quality tier counter in the corner (F3)."),
            ],
            self._audio_rows(),
            [
                self._row("DEFAULT BATTLEFIELD", list(ENV_LABELS.values()), self._step_env, self._env_value,
                          "Battlefield used when creating a lobby and for the menu backdrop at startup. FOLLOW LAST "
                          "BATTLE reuses the battlefield of your previous match."),
                self._row("DEFAULT RULESET", ["UNRESTRICTED (CHAOS)", "STANDARD (XIANGQI)"],
                          lambda d: self._toggle_movement(), self._ruleset_value,
                          "Ruleset used when creating a lobby: Unrestricted (CHAOS) frees the General, Advisor & "
                          "Elephant and promotes Soldiers to Dragon; Standard follows classic Xiangqi rules."),
                self._row("DEFAULT SIDE", ["RED", "BLACK"], lambda d: self._toggle_side(), self._side_value,
                          "Side you take when creating a lobby: Red moves first, Black moves second."),
                self._row("DEFAULT PIECE STYLE", ["CHINESE TEXT", "ICONS"], lambda d: self._toggle_piece_style(),
                          self._piece_style_value,
                          "Piece face style used when creating a lobby and on the menu backdrop: Chinese Text shows "
                          "traditional engraved characters; Icons shows minimalist emblem graphics for each piece."),
            ],
        ]

    def _audio_rows(self):
        from .. import volume
        from ..ui.slider import Slider

        def pct(v):
            return f"{round(v * 100)}%"

        def done_sample():
            volume.save()
            _ui_sfx("ui_click")                 # sample sound so you hear the new level

        global_sl = Slider(lambda: volume.state.master, volume.set_master, done_sample)
        music_sl = Slider(lambda: volume.state.music, volume.set_music, done_sample)
        effects_sl = Slider(lambda: volume.state.sfx, volume.set_sfx, done_sample)
        return [
            Row("GLOBAL VOLUME", "Master loudness scaling both background music and all sound effects. Saved automatically.",
                global_sl, lambda: (pct(volume.state.master), config.RED_ACCENT)),
            Row("MUSIC VOLUME", "Menu and battle background music loudness. Saved automatically.",
                music_sl, lambda: (pct(volume.state.music), config.CYAN_ACCENT)),
            Row("EFFECTS VOLUME", "Loudness of all sound effects: hits, clashes, footsteps, menu clicks.",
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
        if not self.app.ray_tracing:     # greyed out; still shows the stored choice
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
            extra = "SDR screen detected: OFF uses SDR mode; ON uses 16-bit internal HDR."
        return f"16-bit HDR lighting, bloom & ACES tone-mapping (F5). {extra}"

    def _fxaa_value(self):
        on = self.app.fxaa
        return ("ON" if on else "OFF"), (config.CYAN_ACCENT if on else config.TEXT_DIM)

    def _fps_value(self):
        on = self.app.show_fps
        return ("ON" if on else "OFF"), (config.CYAN_ACCENT if on else config.TEXT_DIM)

    def _display_value(self):
        full = rl.is_window_state(rl.FLAG_BORDERLESS_WINDOWED_MODE)
        return ("FULLSCREEN" if full else "WINDOWED"), config.CYAN_ACCENT

    def _env_value(self):
        key = self.app.default_env_value()
        accents = {"sea": config.CYAN_ACCENT, "sky": (190, 225, 255, 255), "lava": (255, 110, 30, 255),
                   "last": config.GOLD}
        return ENV_LABELS[key], accents[key]

    def _ruleset_value(self):
        if self.app.unrestricted_movement:
            return "UNRESTRICTED (CHAOS)", config.CYAN_ACCENT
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
        if self.app.ray_tracing:         # disabled while global illumination is off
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
        rl.toggle_borderless_windowed()

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        _ui_sfx("menu_boom")
        self.back()
        return True

    # -- layout -------------------------------------------------------------
    def _metrics(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        left, right, _lw, rw = page_columns(w, sc)
        edge = right + rw
        top = h * 0.22
        ox = left + 320 * sc
        row_step = 94 * sc
        view_bot = h * 0.72
        view_h = max(140.0 * sc, view_bot - top)
        ow = max(200.0, edge - ox - 26 * sc)
        content_h = len(self.rows[self.tab]) * row_step
        max_scroll = max(0.0, content_h - view_h)
        return w, h, sc, left, edge, top, ox, ow, row_step, view_h, content_h, max_scroll

    def _scrollbar_rects(self, ox, ow, top, view_h, content_h, max_scroll, sc):
        track_w = max(5.0, 6.0 * sc)
        track_x = ox + ow + 16 * sc
        track = rl.Rectangle(track_x, top, track_w, view_h)
        if max_scroll <= 1.0:
            return track, None
        thumb_h = max(36.0 * sc, view_h * (view_h / max(content_h, 1.0)))
        u = max(0.0, min(1.0, self.scroll[self.tab] / max_scroll))
        thumb_y = top + (view_h - thumb_h) * u
        thumb = rl.Rectangle(track_x - 1.0, thumb_y, track_w + 2.0, thumb_h)
        return track, thumb

    def _layout_rows(self) -> None:
        w, h, sc, left, edge, top, ox, ow, row_step, view_h, _ch, max_scroll = self._metrics()
        self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab]))
        self.scroll[self.tab] = max(0.0, min(max_scroll, self.scroll[self.tab]))
        sy = self.scroll[self.tab]
        f = self.app.font
        for i, row in enumerate(self.rows[self.tab]):
            y = top + i * row_step - sy
            text_val, col = row.value()
            row.selector.value = text_val
            row.selector.color = col
            row.selector.disabled = row.enabled is not None and not row.enabled()
            row.selector.layout(f, ox, y + 26 * sc, ow, 22 * sc, "left")
            row.rect = rl.Rectangle(ox - 10, y - 8, ow + 20, 78 * sc)
        self.back_btn.layout(w / 2, h * 0.89)

    def update(self, dt: float) -> None:
        super().update(dt)
        w, h, sc, left, edge, top, ox, ow, row_step, view_h, content_h, max_scroll = self._metrics()
        self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab]))
        self.scroll[self.tab] = damp(self.scroll[self.tab], self.scroll_goal[self.tab], 16.0, dt)
        self._layout_rows()
        for i, name in enumerate(self.TABS):
            tw = measure(self.app.font, name, 22 * sc, 1.0).x
            self.tab_rects[i] = rl.Rectangle(left - 8, top + i * 64 * sc - 10, tw + 16, 22 * sc + 20)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        for i, r in enumerate(self.tab_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.tab_hot[i]:
                _ui_sfx("ui_hover")
            self.tab_hot[i] = hot
            self.tab_hover[i] = damp(self.tab_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                if self.tab != i:
                    _ui_sfx("ui_click")
                self.tab = i
                self._sb_dragging = False
                self._layout_rows()
                w, h, sc, left, edge, top, ox, ow, row_step, view_h, content_h, max_scroll = self._metrics()

        # -- mouse wheel & draggable scrollbar ------------------------------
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
        hint_row = None
        for row in self.rows[self.tab]:
            if (in_view or getattr(row.selector, "dragging", False)) and not self._sb_dragging:
                row.selector.update(dt, mouse, clicked)
                hot = row.selector.hovered or (in_view and rl.check_collision_point_rec(mouse, row.rect))
            else:
                row.selector.update(dt, rl.Vector2(-9999, -9999), False)
                hot = False
            row.hover = damp(row.hover, 1.0 if hot else 0.0, 12.0, dt)
            if hot:
                hint_row = row
        if hint_row is not None:
            self.hint_text = hint_row.hint_str()
        self.hint_alpha = damp(self.hint_alpha, 1.0 if hint_row is not None else 0.0, 12.0, dt)
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h, sc, left, edge, top, ox, ow, row_step, view_h, content_h, max_scroll = self._metrics()
        accent = config.RED_ACCENT
        glow_text(f, "SETTINGS", w / 2, h * 0.08, 36 * sc, C(config.TEXT), C(accent), spacing=4)
        text(f, "CONFIGURE YOUR GAME", w / 2, h * 0.08 + 50 * sc, 13 * sc, C(config.TEXT_DIM), spacing=2,
             align="center")

        # -- tabs (left column) ---------------------------------------------
        for i, name in enumerate(self.TABS):
            y = top + i * 64 * sc
            g = self.tab_hover[i]
            if i == self.tab:
                glow_text(f, name, left, y, 22 * sc, C(config.TEXT), C(accent), spacing=1, align="left")
                tw = measure(f, name, 22 * sc, 1.0).x
                glow_line(left + tw / 2, y + 22 * sc + 10, tw + 24 * sc, accent, config.CYAN_ACCENT, 1.0)
            else:
                col = C((config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * g * 0.6,
                         config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * g * 0.6,
                         config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * g * 0.6))
                text(f, name, left, y, 22 * sc, col, spacing=1)

        # -- options (right column, clipped inside scroll viewport) ----------
        self._layout_rows()
        sy = self.scroll[self.tab]
        sc_x = max(0, int(ox - 18))
        sc_y = max(0, int(top - 10))
        sc_w = max(1, int(ow + 36))
        sc_h = max(1, int(view_h + 16))
        rl.begin_scissor_mode(sc_x, sc_y, sc_w, sc_h)
        for i, row in enumerate(self.rows[self.tab]):
            y = top + i * row_step - sy
            if y + row_step < top - 16 or y > top + view_h + 16:
                continue
            lab_col = C((config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * row.hover * 0.5,
                         config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * row.hover * 0.5,
                         config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * row.hover * 0.5))
            text(f, row.label, ox, y, 13 * sc, lab_col, spacing=2)
            row.selector.draw(f)
        rl.end_scissor_mode()

        # -- frameless scrollbar when options exceed the viewport ------------
        track, thumb = self._scrollbar_rects(ox, ow, top, view_h, content_h, max_scroll, sc)
        if thumb is not None:
            rl.draw_rectangle_rounded(track, 1.0, 8, rl.Color(255, 255, 255, 28))
            h_mix = self._sb_hover
            tr = int(config.CYAN_ACCENT[0] * (1.0 - h_mix) + config.GOLD[0] * h_mix)
            tg = int(config.CYAN_ACCENT[1] * (1.0 - h_mix) + config.GOLD[1] * h_mix)
            tb = int(config.CYAN_ACCENT[2] * (1.0 - h_mix) + config.GOLD[2] * h_mix)
            ta = int(135 + 115 * h_mix)
            rl.draw_rectangle_rounded(thumb, 1.0, 8, rl.Color(tr, tg, tb, ta))
            if sy < max_scroll - 2.0 and self.hint_alpha < 0.15:
                text(f, "SCROLL FOR MORE", ox + ow, top + view_h + 12 * sc, 10 * sc,
                     C(config.TEXT_FAINT, 0.72), spacing=2, align="right")

        # -- hover description: pinned neatly below the scroll viewport ------
        if self.hint_alpha > 0.02 and self.hint_text:
            hs = 13 * sc
            lines = wrap_text(f, self.hint_text, hs, ow)
            hy = top + view_h + 18 * sc
            for j, ln in enumerate(lines[:3]):
                text(f, ln, ox, hy + j * hs * 1.55, hs, C(config.TEXT_DIM, self.hint_alpha), spacing=1)

        self.back_btn.layout(w / 2, h * 0.89)
        self.back_btn.draw(f)
