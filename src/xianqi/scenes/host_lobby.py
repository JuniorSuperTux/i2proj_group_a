"""START LOBBY: host a LAN match as Red and announce it via UDP broadcast."""

from __future__ import annotations

import logging

import pyray as rl

from .. import config
from ..game import Side
from ..net import HostLink, HostSession, LobbyBeacon, local_ipv4_addresses
from ..ui.widgets import (ButtonColumn, C, Selector, TextButton, TextInput, _ui_sfx, glow_text, page_columns, text,
                          ui_scale, wrap_text)
from ..render.environment import Env
from ..render.environment import spec as env_spec
from .backdrop import BackdropScene

ENV_ACCENT = {Env.SEA: config.CYAN_ACCENT, Env.SKY: (190, 225, 255, 255), Env.LAVA: (255, 110, 30, 255)}

log = logging.getLogger("xianqi.lobby")


class HostLobbyScene(BackdropScene):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.35
        self.session: HostSession | None = None
        self.beacon: LobbyBeacon | None = None
        self.error = ""
        self.handed_off = False
        self.ips = local_ipv4_addresses()
        self.name_input = TextInput("Lobby / player name", app.profile.name, max_len=20)
        self.name_input.on_submit = self._rename
        self.begin_btn = TextButton("BEGIN MATCH", self.begin, size=44, enabled=False)
        self.back_btn = TextButton("BACK", self.back, size=38)
        app.reset_env_to_default()          # new lobbies start from the default battlefield
        app.reset_piece_style_to_default()  # and the default piece face style
        self.unrestricted = app.unrestricted_movement
        self.side = app.default_side
        self.piece_style = app.default_piece_style
        self.env_sel = Selector(self._cycle_env, [e.title for e in Env])
        self.rules_sel = Selector(lambda d: self._toggle_rules(), ["UNRESTRICTED (CHAOS)", "STANDARD (XIANGQI)"])
        self.side_sel = Selector(lambda d: self._toggle_side(), ["RED", "BLACK"])
        self.piece_sel = Selector(lambda d: self._toggle_piece_style(), ["CHINESE TEXT", "ICONS"])
        self.column = ButtonColumn([self.begin_btn, self.back_btn], spacing=64)
        self.t = 0.0
        self.log: list[str] = []

    def _toggle_side(self) -> None:
        from ..net import protocol as P

        self.side = self.side.opponent
        if self.session is not None:
            self.session.host_side = self.side.value
            if self.session.peer is not None and self.session.guest_name:
                self.session.send(P.welcome(self.side.opponent.value, self.session.name, env=self.app.env.value,
                                            piece_style=self.piece_style))
                self.session.flush()
        if self.beacon is not None:
            self.beacon.host_side = self.side.value
            self.beacon.update(force=True)

    def _toggle_rules(self) -> None:
        self.unrestricted = not self.unrestricted     # lobby-local: the default lives in Settings
        if self.beacon is not None:
            self.beacon.unrestricted = self.unrestricted
            self.beacon.update(force=True)

    def _toggle_piece_style(self) -> None:
        from ..net import protocol as P

        self.piece_style = "text" if self.piece_style == "icon" else "icon"
        self.app.assets.set_piece_style(self.piece_style)
        if self.session is not None:
            self.session.piece_style = self.piece_style
            if self.session.peer is not None and self.session.guest_name:
                self.session.send(P.welcome(self.side.opponent.value, self.session.name, env=self.app.env.value,
                                            piece_style=self.piece_style))
                self.session.flush()
        if self.beacon is not None:
            self.beacon.piece_style = self.piece_style
            self.beacon.update(force=True)

    def enter(self) -> None:
        self.app.assets.set_piece_style(self.piece_style)
        try:
            self.session = HostSession(self.app.profile.name)
            self.session.host_side = self.side.value
            self.session.env = self.app.env.value
            self.session.piece_style = self.piece_style
            self.beacon = LobbyBeacon(self.app.profile.name, self.session.port,
                                      unrestricted=self.unrestricted, host_side=self.side.value,
                                      piece_style=self.piece_style)
            self.beacon.env = self.app.env.value
            self.beacon.update(force=True)
            self.log.append(f"Lobby open on UDP port {self.session.port}")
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
        from ..net import protocol as P

        env = self.app.env.next(step)
        self.app.set_env(env)
        if self.session is not None:
            self.session.env = env.value
            if self.session.peer is not None and self.session.guest_name:
                self.session.send(P.welcome(self.side.opponent.value, self.session.name, env=env.value,
                                            piece_style=self.piece_style))
                self.session.flush()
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
                        piece_style=self.piece_style)
        self.handed_off = True
        from .game import GameScene

        self.app.go(GameScene(self.app, link))

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        if not self.name_input.active:
            _ui_sfx("menu_boom")
            self.back()
            return True
        return False

    def update(self, dt: float) -> None:
        super().update(dt)
        self.t += dt
        if self.session is not None and not self.handed_off:
            for ev in self.session.poll():
                if ev.kind == "connect":
                    self.log.append(f"{ev.msg.get('name')} joined from {ev.address.split(':')[0]}")
                elif ev.kind == "disconnect":
                    self.log.append(f"{ev.msg.get('name') or 'Challenger'} left")
            self.log = self.log[-5:]
            if self.beacon is not None:
                self.beacon.players = 2 if self.session.has_guest else 1
                self.beacon.state = "full" if self.session.has_guest else "open"
                self.beacon.unrestricted = self.unrestricted
                self.beacon.host_side = self.side.value
                self.beacon.piece_style = self.piece_style
                self.beacon.update()
        self.begin_btn.enabled = self.session is not None and self.session.has_guest
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        self._layout_pickers(left, right, lw, rw)
        self.column.layout(right + rw / 2, h * 0.77)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        if not self.name_input.active and self.name_input.value != self.app.profile.name and clicked:
            self._rename(self.name_input.value)
        self.column.update(self.app.font, dt, mouse, clicked)
        for sel in (self.env_sel, self.rules_sel, self.side_sel, self.piece_sel):
            sel.update(dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_M) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_rules()
        elif rl.is_key_pressed(rl.KEY_S) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_side()
        elif rl.is_key_pressed(rl.KEY_P) and not self.name_input.active:
            _ui_sfx("ui_click")
            self._toggle_piece_style()

    def _layout_pickers(self, left, right, lw, rw) -> None:
        h = rl.get_screen_height()
        sc = ui_scale()
        f = self.app.font
        top = h * 0.195
        self.env_sel.value = self.app.env.title
        self.env_sel.color = ENV_ACCENT[self.app.env]
        self.rules_sel.value = "UNRESTRICTED (CHAOS)" if self.unrestricted else "STANDARD (XIANGQI)"
        self.rules_sel.color = config.CYAN_ACCENT if self.unrestricted else config.GOLD
        self.side_sel.value = "RED" if self.side is Side.RED else "BLACK"
        self.side_sel.color = config.RED_ACCENT if self.side is Side.RED else config.CYAN_ACCENT
        is_icon = self.piece_style == "icon"
        self.piece_sel.value = "ICONS" if is_icon else "CHINESE TEXT"
        self.piece_sel.color = config.CYAN_ACCENT if is_icon else config.GOLD
        step = 100 * sc
        for i, sel in enumerate((self.env_sel, self.rules_sel, self.side_sel, self.piece_sel)):
            sel.layout(f, right, top + i * step + 22 * sc, rw, 20 * sc, "left")

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        accent = config.RED_ACCENT if self.side is Side.RED else config.CYAN_ACCENT
        glow_text(f, "START LOBBY", w / 2, h * 0.08, 36 * sc, C(config.TEXT), C(accent), spacing=4)
        text(f, "HOST A LAN MATCH ON YOUR NETWORK", w / 2, h * 0.08 + 50 * sc, 13 * sc, C(config.TEXT_DIM),
             spacing=2, align="center")

        top = h * 0.23
        # -- left column: lobby info ------------------------------------------
        self.name_input.draw(f, left, top, lw)
        y = top + 100 * sc
        if self.error:
            for j, ln in enumerate(wrap_text(f, self.error, 14 * sc, lw)):
                text(f, ln, left, y + j * 22 * sc, 14 * sc, C(config.RED_ACCENT))
        elif self.session is not None:
            text(f, "LOBBY ADDRESS", left, y, 12 * sc, C(config.TEXT_DIM), spacing=2)
            ay = y + 24 * sc
            for ip in self.ips:
                text(f, f"{ip}:{self.session.port}", left, ay, 18 * sc, C(config.CYAN_ACCENT), spacing=1)
                ay += 28 * sc
            y2 = ay + 24 * sc
            if self.session.has_guest:
                g_side = self.side.opponent
                g_col = config.RED_ACCENT if g_side is Side.RED else config.CYAN_ACCENT
                ent = wrap_text(f, f"{self.session.guest_name.upper()} HAS ENTERED", 20 * sc, lw, 2)
                for j, ln in enumerate(ent):
                    glow_text(f, ln, left, y2 + j * 30 * sc, 20 * sc, C(config.TEXT), C(g_col), spacing=2, align="left")
                y2 += len(ent) * 30 * sc + 10 * sc
                text(f, f"COMMANDING {g_side.label.upper()}", left, y2, 13 * sc, C(config.TEXT_DIM), spacing=1)
                text(f, "READY WHEN YOU ARE", left, y2 + 22 * sc, 13 * sc, C(config.TEXT_DIM), spacing=1)
            else:
                dots = "." * (int(self.t * 2) % 4)
                text(f, f"Waiting for a challenger{dots}", left, y2, 18 * sc, C(config.TEXT))
                text(f, f"Broadcasting on LAN{dots}", left, y2 + 34 * sc, 12 * sc, C(config.TEXT_FAINT), spacing=1)
                text(f, f"Discovery port: UDP {config.DISCOVERY_PORT}", left, y2 + 56 * sc, 12 * sc,
                     C(config.TEXT_FAINT), spacing=1)
                text(f, f"Game port: UDP {self.session.port}", left, y2 + 78 * sc, 12 * sc, C(config.TEXT_FAINT),
                     spacing=1)

        # -- right column: pickers ---------------------------------------------
        r_top = h * 0.195
        step = 100 * sc
        env = self.app.env
        blurbs = [
            env_spec(env).blurb,
            ("Free General, Advisor & Elephant · Soldiers promote to Dragon" if self.unrestricted
             else "Palace-bound General & Advisor · River-bound Elephant · No promotion"),
            ("You command Red and move first · Guest commands Black" if self.side is Side.RED
             else "Guest commands Red and moves first · You command Black"),
            ("Minimalist carved emblem icons on every wooden piece" if self.piece_style == "icon"
             else "Traditional engraved Chinese characters on every wooden piece"),
        ]
        for i, (label, sel) in enumerate((("BATTLEFIELD", self.env_sel), ("RULESET", self.rules_sel),
                                          ("YOUR SIDE", self.side_sel), ("PIECE STYLE", self.piece_sel))):
            by = r_top + i * step
            text(f, label, right, by, 13 * sc, C(config.TEXT_DIM), spacing=2)
            sel.draw(f)
            for j, ln in enumerate(wrap_text(f, blurbs[i], 11 * sc, rw)):
                text(f, ln, right, by + 56 * sc + j * 16 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=1)

        self.column.draw(self.app.font)
