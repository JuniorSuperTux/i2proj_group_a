"""HOST LOBBY (Layout A: Balanced Two-Column Frameless Ledger).

Fixed-width wood-glass selectors, zero inline blurbs, and circular (?) hover
tooltips for every option.
"""

from __future__ import annotations

import logging

import pyray as rl

from .. import config
from ..game import Side
from ..net import HostLink, HostSession, LobbyBeacon, local_ipv4_addresses
from ..net import protocol as P
from ..render.environment import Env
from ..render.environment import spec as env_spec
from ..ui.widgets import (
    get_button_font,
    C,
    HelpBadge,
    Selector,
    TextButton,
    TextInput,
    TogglePill,
    _ui_sfx,
    draw_aero_panel,
    draw_lobby_title_bar,
    draw_tooltip_for,
    fit_size,
    glow_line,
    glow_text,
    measure,
    page_columns,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene

ENV_ACCENT = {Env.SEA: config.CYAN_ACCENT, Env.SKY: (190, 225, 255, 255), Env.LAVA: (255, 118, 42, 255)}

log = logging.getLogger("xianqi.lobby")


class HostLobbyScene(BackdropScene):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.40
        self.session: HostSession | None = None
        self.beacon: LobbyBeacon | None = None
        self.error = ""
        self.handed_off = False
        self.ips = local_ipv4_addresses()
        self.name_input = TextInput(
            "Lobby Name",
            app.profile.name,
            max_len=20,
            help_text="Displayed to challengers browsing LAN lobbies and on the in-match scoreboard.",
        )
        self.name_input.on_submit = self._rename
        self.addr_help = HelpBadge(
            f"Share this IP:Port with remote friends using Direct Address if LAN auto-discovery is blocked "
            f"(Game UDP {config.GAME_PORT}, Discovery UDP {config.DISCOVERY_PORT})."
        )
        self.begin_btn = TextButton("BEGIN MATCH", self.begin, size=34, accent=config.RED_ACCENT, enabled=False, width=260)
        self.back_btn = TextButton("BACK", self.back, size=32, accent=config.CYAN_ACCENT, width=180)

        app.reset_env_to_default()
        app.reset_piece_style_to_default()
        self.unrestricted = app.unrestricted_movement
        self.side = app.default_side
        self.piece_style = app.default_piece_style
        self.timer_minutes = 0

        self.env_sel = Selector(self._cycle_env, [e.title for e in Env])
        self.xmas_btn = TogglePill("CHRISTMAS", self._toggle_christmas)
        self.rules_sel = Selector(lambda d: self._toggle_rules(), ["CHAOS (UNRESTRICTED)", "STANDARD (XIANGQI)"])
        self.side_sel = Selector(lambda d: self._toggle_side(), ["RED", "BLACK"])
        self.piece_sel = Selector(lambda d: self._toggle_piece_style(), ["CHINESE TEXT", "ICONS"])
        self.timer_sel = Selector(self._cycle_timer, [P.format_timer_label(m) for m in P.TIMER_OPTIONS])

        self.picker_helps = [
            HelpBadge(lambda: f"Sets the world beneath the board and transforms all 3D combat arenas. "
                              f"{self.app.env.title}: {env_spec(self.app.env).blurb}."),
            HelpBadge("CHAOS frees General, Advisor, and Elephant across the board and promotes Soldiers to Dragon. "
                      "STANDARD follows traditional Xiangqi palace and river limits."),
            HelpBadge("Choose your faction. Red commands the near plateau and always moves first; Black moves second."),
            HelpBadge("Switch between traditional engraved Chinese characters and carved emblem icons on pieces and HUD."),
            HelpBadge("Chess clock per player (Disabled or 3/5/10/15/20 min). Counts down only on the active player's turn on the board—paused during animations and 3D arena duels."),
        ]
        self.t = 0.0

    def _push_welcome_if_connected(self) -> None:
        if self.session is not None and self.session.peer is not None and self.session.guest_name:
            self.session.send(P.welcome(self.side.opponent.value, self.session.name, env=self.app.env.value,
                                        piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                                        christmas=self.app.christmas))
            self.session.flush()

    def _toggle_christmas(self) -> None:
        self.app.set_christmas(not self.app.christmas)
        if self.session is not None:
            self.session.christmas = self.app.christmas
            self._push_welcome_if_connected()
        if self.beacon is not None:
            self.beacon.christmas = self.app.christmas
            self.beacon.update(force=True)

    def _toggle_side(self) -> None:
        self.side = self.side.opponent
        if self.session is not None:
            self.session.host_side = self.side.value
            self._push_welcome_if_connected()
        if self.beacon is not None:
            self.beacon.host_side = self.side.value
            self.beacon.update(force=True)

    def _toggle_rules(self) -> None:
        self.unrestricted = not self.unrestricted
        if self.beacon is not None:
            self.beacon.unrestricted = self.unrestricted
            self.beacon.update(force=True)

    def _toggle_piece_style(self) -> None:
        self.piece_style = "text" if self.piece_style == "icon" else "icon"
        self.app.assets.set_piece_style(self.piece_style)
        if self.session is not None:
            self.session.piece_style = self.piece_style
            self._push_welcome_if_connected()
        if self.beacon is not None:
            self.beacon.piece_style = self.piece_style
            self.beacon.update(force=True)

    def _cycle_timer(self, step: int) -> None:
        opts = P.TIMER_OPTIONS
        idx = opts.index(self.timer_minutes) if self.timer_minutes in opts else 0
        self.timer_minutes = opts[(idx + step) % len(opts)]
        if self.session is not None:
            self.session.timer_minutes = self.timer_minutes
            self._push_welcome_if_connected()
        if self.beacon is not None:
            self.beacon.timer_minutes = self.timer_minutes
            self.beacon.update(force=True)

    def enter(self) -> None:
        self.app.assets.set_piece_style(self.piece_style)
        try:
            self.session = HostSession(self.app.profile.name)
            self.session.host_side = self.side.value
            self.session.env = self.app.env.value
            self.session.piece_style = self.piece_style
            self.session.timer_minutes = self.timer_minutes
            self.session.christmas = self.app.christmas
            self.beacon = LobbyBeacon(self.app.profile.name, self.session.port,
                                      unrestricted=self.unrestricted, host_side=self.side.value,
                                      piece_style=self.piece_style, timer_minutes=self.timer_minutes)
            self.beacon.env = self.app.env.value
            self.beacon.christmas = self.app.christmas
            self.beacon.update(force=True)
        except OSError as exc:
            self.error = f"Could not open lobby: {exc}"
            log.error(self.error)

    def exit(self) -> None:
        if self.handed_off:
            return
        self.app.reset_piece_style_to_default()
        if self.beacon is not None:
            self.beacon.close()
        if self.session is not None:
            self.session.close()

    def _rename(self, value: str) -> None:
        from ..net.protocol import clean_name

        name = clean_name(value)
        self.name_input.value = name
        self.app.profile.name = name
        self.app.profile.save()
        if self.session is not None:
            self.session.name = name
        if self.beacon is not None:
            self.beacon.name = name
            self.beacon.update(force=True)

    def _cycle_env(self, step: int) -> None:
        env = self.app.env.next(step)
        self.app.set_env(env)
        if self.session is not None:
            self.session.env = env.value
            self._push_welcome_if_connected()
        if self.beacon is not None:
            self.beacon.env = env.value
            self.beacon.update(force=True)

    def begin(self) -> None:
        if self.session is None or not self.session.has_guest:
            return
        if self.name_input.value != self.app.profile.name:
            self._rename(self.name_input.value)
        names = {self.side: self.session.name, self.side.opponent: self.session.guest_name}
        self.app.note_battle_env(self.app.env)
        link = HostLink(self.session, self.beacon, names, self.app.env.value,
                        unrestricted=self.unrestricted, host_side=self.side,
                        piece_style=self.piece_style, timer_minutes=self.timer_minutes,
                        christmas=self.app.christmas)
        self.handed_off = True
        from .game import GameScene

        self.app.go(GameScene(self.app, link))

    def back(self) -> None:
        self.app.go_menu()

    def is_capturing_input(self) -> bool:
        return bool(self.name_input.active)

    def handle_escape(self) -> bool:
        if self.name_input.active:
            self.name_input.active = False
            return True
        _ui_sfx("menu_boom")
        self.back()
        return True

    def _title_bar_rect(self, w: float, h: float, sc: float, left: float, right: float, rw: float) -> rl.Rectangle:
        bar_w = (right + rw) - left
        bar_h = max(58.0, 70.0 * sc)
        bar_y = max(14.0 * sc, h * 0.055)
        return rl.Rectangle(left, bar_y, bar_w, bar_h)

    def _layout_pickers(self, left: float, right: float, rw: float) -> None:
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        f = self.app.font
        bar = self._title_bar_rect(w, h, sc, left, right, rw)
        top = max(bar.y + bar.height + 24.0 * sc, h * 0.21)
        self.env_sel.value = self.app.env.title
        self.env_sel.color = ENV_ACCENT[self.app.env]
        self.rules_sel.value = "CHAOS (UNRESTRICTED)" if self.unrestricted else "STANDARD (XIANGQI)"
        self.rules_sel.color = config.CYAN_ACCENT if self.unrestricted else config.GOLD
        self.side_sel.value = "RED" if self.side is Side.RED else "BLACK"
        self.side_sel.color = config.RED_ACCENT if self.side is Side.RED else config.CYAN_ACCENT
        is_icon = self.piece_style == "icon"
        self.piece_sel.value = "ICONS" if is_icon else "CHINESE TEXT"
        self.piece_sel.color = config.CYAN_ACCENT if is_icon else config.GOLD
        self.timer_sel.value = P.format_timer_label(self.timer_minutes)
        self.timer_sel.color = config.GOLD if self.timer_minutes > 0 else config.TEXT_DIM
        self.xmas_btn.visible = self.app.env is Env.SKY
        self.xmas_btn.on = self.app.christmas
        self.xmas_btn.layout(f, right + rw, top - 5.0 * sc, sc)
        step = 82 * sc
        for i, sel in enumerate((self.env_sel, self.rules_sel, self.side_sel, self.piece_sel, self.timer_sel)):
            sel.layout(f, right, top + i * step + 24 * sc, rw, 21 * sc, "left")

    def update(self, dt: float) -> None:
        super().update(dt)
        self.t += dt
        if self.session is not None and not self.handed_off:
            self.session.poll()
            if self.beacon is not None:
                self.beacon.players = 2 if self.session.has_guest else 1
                self.beacon.state = "full" if self.session.has_guest else "open"
                self.beacon.unrestricted = self.unrestricted
                self.beacon.host_side = self.side.value
                self.beacon.piece_style = self.piece_style
                self.beacon.timer_minutes = self.timer_minutes
                self.beacon.update()
        self.begin_btn.enabled = self.session is not None and self.session.has_guest
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        self._layout_pickers(left, right, rw)
        btn_f = get_button_font()
        gap = 24.0 * sc
        bw_est = max(self.begin_btn.fixed_width * sc, measure(btn_f, "BEGIN MATCH", self.begin_btn.size * sc, 3.0).x + 52.0 * sc)
        kw_est = max(self.back_btn.fixed_width * sc, measure(btn_f, "BACK", self.back_btn.size * sc, 3.0).x + 52.0 * sc)
        tot_w = bw_est + gap + kw_est
        b_cx = (w - tot_w) * 0.5 + bw_est * 0.5
        k_cx = b_cx + bw_est * 0.5 + gap + kw_est * 0.5
        self.begin_btn.layout(b_cx, h * 0.86)
        self.back_btn.layout(k_cx, h * 0.86)

        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        if not self.name_input.active and self.name_input.value != self.app.profile.name and clicked:
            self._rename(self.name_input.value)
        self.addr_help.update(dt, mouse)
        for hb in self.picker_helps:
            hb.update(dt, mouse)
        self.begin_btn.update(self.app.font, dt, mouse, clicked)
        self.back_btn.update(self.app.font, dt, mouse, clicked)
        for sel in (self.env_sel, self.rules_sel, self.side_sel, self.piece_sel, self.timer_sel):
            sel.update(dt, mouse, clicked)
        self.xmas_btn.update(dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_M) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_rules()
        elif rl.is_key_pressed(rl.KEY_S) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_side()
        elif rl.is_key_pressed(rl.KEY_P) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_piece_style()
        elif rl.is_key_pressed(rl.KEY_T) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._cycle_timer(1)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        accent = config.RED_ACCENT if self.side is Side.RED else config.CYAN_ACCENT

        bar = self._title_bar_rect(w, h, sc, left, right, rw)
        draw_lobby_title_bar(bar, "HOST LOBBY", f, accent, sc)

        top = max(bar.y + bar.height + 24.0 * sc, h * 0.21)
        # -- Left column: Lobby Name & Network / Challenger Panel -----------
        self.name_input.draw(f, left, top, lw)

        card_y = top + 98 * sc
        pad = 22 * sc
        pad_top = 18 * sc
        pad_bot = 18 * sc
        inner_w = max(80.0, lw - pad * 2)
        err_lines: list[str] = []
        shown_ips = self.ips[:3]
        if self.error:
            err_lines = wrap_text(f, self.error, 13 * sc, inner_w)
            card_h = pad_top + max(1, len(err_lines)) * 22 * sc + pad_bot
            div_y = 0.0
            y2 = 0.0
        elif self.session is not None:
            ip_row_h = 24.0 * sc
            div_y = card_y + pad_top + 28.0 * sc + len(shown_ips) * ip_row_h + 10.0 * sc
            y2 = div_y + 16.0 * sc
            card_h = (y2 + 42.0 * sc + pad_bot) - card_y
        else:
            card_h = pad_top + 48.0 * sc + pad_bot
            div_y = 0.0
            y2 = 0.0

        card = rl.Rectangle(left, card_y, lw, card_h)
        draw_aero_panel(card, alpha=0.88, accent=accent, tint="wood", radius_px=12.0 * sc, corners=True)

        cy = card_y + pad_top
        if self.error:
            for j, ln in enumerate(err_lines):
                text(f, ln, left + pad, cy + j * 22 * sc, 13 * sc, C(config.RED_ACCENT))
        elif self.session is not None:
            lw_lbl, lh_lbl = text(f, "LOBBY ADDRESS", left + pad, cy, 13 * sc, C(config.TEXT_DIM), spacing=1.5)
            self.addr_help.layout(left + pad + lw_lbl + 18 * sc, cy + lh_lbl * 0.48, sc)
            self.addr_help.draw()

            ay = cy + 28.0 * sc
            for ip in shown_ips:
                ip_str = f"{ip}:{self.session.port}"
                ip_sz = fit_size(f, ip_str, 17 * sc, inner_w, 1.0)
                text(f, ip_str, left + pad, ay, ip_sz, C(config.CYAN_ACCENT), spacing=1.0)
                ay += 24.0 * sc

            glow_line(left + lw * 0.5, div_y, lw - pad * 2, config.RED_ACCENT, config.CYAN_ACCENT, 0.45)

            if self.session.has_guest:
                g_side = self.side.opponent
                g_col = config.RED_ACCENT if g_side is Side.RED else config.CYAN_ACCENT
                rl.draw_circle_v(rl.Vector2(left + pad + 6 * sc, y2 + 9 * sc), 5.5 * sc, C((70, 235, 165)))
                g_str = f"{self.session.guest_name.upper()} JOINED"
                g_sz = fit_size(f, g_str, 16 * sc, max(60.0, inner_w - 22 * sc), 1.5)
                glow_text(f, g_str, left + pad + 20 * sc, y2,
                          g_sz, C(config.TEXT), C(g_col), spacing=1.5, align="left", strength=0.65)
                text(f, f"COMMANDING {g_side.label.upper()}", left + pad + 20 * sc, y2 + 26 * sc,
                     12 * sc, C(config.TEXT_DIM), spacing=1.0)
            else:
                dots = "." * (int(self.t * 2) % 4)
                w_str = f"WAITING FOR CHALLENGER{dots}"
                w_sz = fit_size(f, w_str, 14 * sc, inner_w, 1.0)
                text(f, w_str, left + pad, y2, w_sz, C(config.TEXT), spacing=1.0)
                b_str = f"LAN BROADCAST · UDP {self.session.port}"
                b_sz = fit_size(f, b_str, 11 * sc, inner_w, 1.0)
                text(f, b_str, left + pad, y2 + 26 * sc,
                     b_sz, C(config.TEXT_DIM), spacing=1.0)

        # -- Right column: Uniform Fixed-Width Pickers + (?) Tooltips -------
        step = 82 * sc
        labels = ("BATTLEFIELD", "RULESET", "YOUR SIDE", "PIECE STYLE", "MATCH TIMER")
        sels = (self.env_sel, self.rules_sel, self.side_sel, self.piece_sel, self.timer_sel)
        for i, (label, sel, hb) in enumerate(zip(labels, sels, self.picker_helps)):
            by = top + i * step
            lw_t, lh_t = text(f, label, right, by, 13 * sc, C(config.TEXT_DIM), spacing=1.5)
            hb.layout(right + lw_t + 18 * sc, by + lh_t * 0.48, sc)
            hb.draw()
            sel.draw(f)
        self.xmas_btn.draw(f)

        self.begin_btn.draw(f)
        self.back_btn.draw(f)

        # Draw any hovered (?) tooltip LAST so it floats cleanly above every widget
        if self.name_input.help_badge is not None:
            draw_tooltip_for(self.name_input.help_badge, sc)
        draw_tooltip_for(self.addr_help, sc)
        for hb in self.picker_helps:
            draw_tooltip_for(hb, sc)
