"""SETTINGS scene: unified left sidebar rail + fixed-width wood-glass controls + (?) tooltips."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pyray as rl

from .. import config
from ..core.quality import PRESETS, QUALITY_ORDER, get_quality_preset
from ..core.tween import damp
from ..ui.widgets import (
    INLAY_BRASS,
    C,
    HelpBadge,
    Selector,
    TextButton,
    _ui_sfx,
    draw_aero_panel,
    draw_aero_scrollbar,
    draw_tooltip_for,
    fit_size,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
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


class SettingsScene(BackdropScene):
    TABS = ("GRAPHICS", "DISPLAY", "AUDIO", "DEFAULTS")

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

        self.rows: list[list[Row]] = [
            [
                self._row("GRAPHICS QUALITY", [PRESETS[k].label for k in QUALITY_ORDER], self._step_quality,
                          self._quality_value, self._quality_hint),
                self._row("GLOBAL ILLUMINATION", ["ON", "OFF"], lambda d: self._toggle_rt(),
                          self._rt_value,
                          "Screen-space ray-marched reflections, contact shadows, and ambient occlusion (F4)."),
                self._row("RAY TRACING QUALITY", ["HALF", "FULL"], lambda d: self._toggle_rt_quality(),
                          self._rt_quality_value,
                          "HALF traces reflections and occlusion at half resolution (faster). FULL traces at native resolution (sharpest). Requires Global Illumination.",
                          enabled=lambda: self.app.ray_tracing),
                self._row("HDR LIGHTING", ["ON", "OFF"], lambda d: self._toggle_hdr(),
                          self._hdr_value, self._hdr_hint),
                self._row("ANTI-ALIASING (FXAA)", ["ON", "OFF"], lambda d: self._toggle_fxaa(),
                          self._fxaa_value, "Fast post-process edge smoothing (F2)."),
            ],
            [
                self._row("WINDOW MODE", ["FULLSCREEN", "WINDOWED"], lambda d: self._toggle_full(),
                          self._display_value, "Toggle borderless fullscreen or windowed mode (F11)."),
                self._row("FPS COUNTER", ["ON", "OFF"], lambda d: self._toggle_fps(),
                          self._fps_value, "Show framerate and quality tier in the corner (F3)."),
            ],
            self._audio_rows(),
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
            _ui_sfx("menu_boom")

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
        return f"16-bit HDR lighting, bloom, and ACES tone-mapping (F5). {extra}"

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
        _ui_sfx("menu_boom")
        self.back()
        return True

    # -- layout -------------------------------------------------------------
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

    def _layout_rows(self) -> None:
        w, h, sc, side, stage, ox, ow, top, row_step, view_h, _ch, max_scroll = self._metrics()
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
            row.selector.layout(f, ox, y + 24 * sc, ow, 20 * sc, "left")
            row.rect = rl.Rectangle(ox - 8, y - 6, ow + 16, 76 * sc)
        self.back_btn.fixed_width = min(165.0, max(100.0, (side.width - 24.0) / max(0.5, sc)))
        self.back_btn.layout(side.x + side.width * 0.5, side.y + side.height - 38 * sc)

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
        for i, r in enumerate(self.tab_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.tab_hot[i]:
                _ui_sfx("ui_hover")
            self.tab_hot[i] = hot
            self.tab_hover[i] = damp(self.tab_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                if self.tab != i:
                    _ui_sfx("menu_boom")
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
        for row in self.rows[self.tab]:
            if (in_view or getattr(row.selector, "dragging", False)) and not self._sb_dragging:
                row.selector.update(dt, mouse, clicked)
                row.help_badge.update(dt, mouse)
                hot = row.selector.hovered or row.help_badge.hovered or (in_view and rl.check_collision_point_rec(mouse, row.rect))
            else:
                row.selector.update(dt, rl.Vector2(-9999, -9999), False)
                row.help_badge.update(dt, rl.Vector2(-9999, -9999))
                hot = False
            row.hover = damp(row.hover, 1.0 if hot else 0.0, 12.0, dt)
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h, sc, side, stage, ox, ow, top, row_step, view_h, content_h, max_scroll = self._metrics()

        # Left sidebar rail (shared silhouette with Rules, Fighters & Licenses)
        draw_aero_panel(side, alpha=0.92, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc, corners=True)
        glow_text(f, "SETTINGS", side.x + 20 * sc, side.y + 24 * sc, 22 * sc,
                  C(config.TEXT), C(config.RED_ACCENT), spacing=1.5, align="left", strength=0.6)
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
        text(f, self.TABS[self.tab], ox, stage.y + 24 * sc, 20 * sc, C(config.TEXT), spacing=2.0)
        glow_line(ox + ow * 0.5, stage.y + 60 * sc, ow, config.RED_ACCENT, config.CYAN_ACCENT, 0.55)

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
            lw_t, lh_t = text(f, row.label, ox, y, 13 * sc, lab_col, spacing=1.5)
            row.help_badge.layout(ox + lw_t + 18 * sc, y + lh_t * 0.48, sc)
            row.help_badge.draw()
            row.selector.draw(f)
        rl.end_scissor_mode()

        # Scrollbar if needed
        track, thumb = self._scrollbar_rects(ox, ow, top, view_h, content_h, max_scroll, sc)
        draw_aero_scrollbar(track, thumb, hover=self._sb_hover, sc=sc)

        # Draw active (?) tooltip OUTSIDE scissor so it floats freely
        for row in self.rows[self.tab]:
            draw_tooltip_for(row.help_badge, sc)
