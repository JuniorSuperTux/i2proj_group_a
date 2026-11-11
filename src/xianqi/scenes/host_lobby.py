"""START LOBBY: host a LAN match as Red and announce it via UDP broadcast."""

from __future__ import annotations

import logging

import pyray as rl

from .. import config
from ..game import Side
from ..net import HostLink, HostSession, LobbyBeacon, local_ipv4_addresses
from ..ui.widgets import ButtonColumn, C, TextButton, TextInput, button_scale, glow_text, text, ui_scale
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
        self.begin_btn = TextButton("BEGIN MATCH", self.begin, enabled=False)
        self.unrestricted = app.profile.unrestricted_movement
        self.side = app.default_side
        self.env_prev = TextButton("‹", lambda: self._cycle_env(-1), size=34)
        self.env_next = TextButton("›", lambda: self._cycle_env(1), size=34)
        self.rules_prev = TextButton("‹", self._toggle_rules, size=34)
        self.rules_next = TextButton("›", self._toggle_rules, size=34)
        self.rules_btn = TextButton("", self._toggle_rules, size=22, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT)
        self._refresh_rules_label()
        self.side_prev = TextButton("‹", self._toggle_side, size=34)
        self.side_next = TextButton("›", self._toggle_side, size=34)
        self.side_btn = TextButton("", self._toggle_side, size=22, accent=config.RED_ACCENT, accent2=config.CYAN_ACCENT)
        self._refresh_side_label()
        self.column = ButtonColumn([self.begin_btn, TextButton("BACK", self.back, size=28)], spacing=52)
        self.t = 0.0
        self.log: list[str] = []

    def _refresh_side_label(self) -> None:
        if self.side is Side.RED:
            self.side_btn.label = "RED  ·  MOVES FIRST"
            self.side_btn.accent = config.RED_ACCENT
            self.side_btn.accent2 = config.CYAN_ACCENT
        else:
            self.side_btn.label = "BLACK  ·  MOVES SECOND"
            self.side_btn.accent = config.CYAN_ACCENT
            self.side_btn.accent2 = config.RED_ACCENT

    def _toggle_side(self) -> None:
        from ..net import protocol as P

        self.side = self.side.opponent
        self._refresh_side_label()
        if self.session is not None:
            self.session.host_side = self.side.value
            if self.session.peer is not None and self.session.guest_name:
                self.session.send(P.welcome(self.side.opponent.value, self.session.name))
        if self.beacon is not None:
            self.beacon.host_side = self.side.value
            self.beacon.update(force=True)

    def _refresh_rules_label(self) -> None:
        if self.unrestricted:
            self.rules_btn.label = "UNRESTRICTED (CHAOS)"
            self.rules_btn.accent = config.CYAN_ACCENT
        else:
            self.rules_btn.label = "STANDARD (XIANGQI)"
            self.rules_btn.accent = config.GOLD

    def _toggle_rules(self) -> None:
        self.unrestricted = not self.unrestricted
        self.app.set_unrestricted_movement(self.unrestricted)
        self._refresh_rules_label()
        if self.beacon is not None:
            self.beacon.unrestricted = self.unrestricted
            self.beacon.update(force=True)

    def enter(self) -> None:
        try:
            self.session = HostSession(self.app.profile.name)
            self.session.host_side = self.side.value
            self.beacon = LobbyBeacon(self.app.profile.name, self.session.port,
                                      unrestricted=self.unrestricted, host_side=self.side.value)
            self.beacon.env = self.app.env.value
            self.beacon.update(force=True)
            self.log.append(f"Lobby open on UDP port {self.session.port}")
        except OSError as exc:
            self.error = f"Could not open lobby: {exc}"
            log.error(self.error)

    def exit(self) -> None:
        if self.handed_off:
            return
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
        if self.beacon is not None:
            self.beacon.env = env.value
            self.beacon.update(force=True)

    def begin(self) -> None:
        if self.session is None or not self.session.has_guest:
            return
        if self.name_input.value != self.app.profile.name:
            self._rename(self.name_input.value)
        names = {self.side: self.session.name, self.side.opponent: self.session.guest_name}
        link = HostLink(self.session, self.beacon, names, self.app.env.value,
                        unrestricted=self.unrestricted, host_side=self.side)
        self.handed_off = True
        from .game import GameScene

        self.app.go(GameScene(self.app, link))

    def back(self) -> None:
        self.app.go_menu()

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
                self.beacon.update()
        self.begin_btn.enabled = self.session is not None and self.session.has_guest
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        bsc = button_scale()
        self.column.layout(w / 2, h * 0.82)
        env_offset = max(160.0 * sc, 140.0 * bsc)
        self.env_prev.layout(w / 2 - env_offset, h * 0.49)
        self.env_next.layout(w / 2 + env_offset, h * 0.49)
        rules_offset = max(200.0 * sc, 175.0 * bsc)
        self.rules_prev.layout(w / 2 - rules_offset, h * 0.59)
        self.rules_next.layout(w / 2 + rules_offset, h * 0.59)
        self.rules_btn.layout(w / 2, h * 0.59)
        side_offset = max(200.0 * sc, 175.0 * bsc)
        self.side_prev.layout(w / 2 - side_offset, h * 0.69)
        self.side_next.layout(w / 2 + side_offset, h * 0.69)
        self.side_btn.layout(w / 2, h * 0.69)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        if not self.name_input.active and self.name_input.value != self.app.profile.name and clicked:
            self._rename(self.name_input.value)
        self.column.update(self.app.font, dt, mouse, clicked)
        self.env_prev.update(self.app.font, dt, mouse, clicked)
        self.env_next.update(self.app.font, dt, mouse, clicked)
        self.rules_prev.update(self.app.font, dt, mouse, clicked)
        self.rules_next.update(self.app.font, dt, mouse, clicked)
        self.rules_btn.update(self.app.font, dt, mouse, clicked)
        self.side_prev.update(self.app.font, dt, mouse, clicked)
        self.side_next.update(self.app.font, dt, mouse, clicked)
        self.side_btn.update(self.app.font, dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_ESCAPE) and not self.name_input.active:
            self.back()
        elif rl.is_key_pressed(rl.KEY_M) and not self.name_input.active:
            self._toggle_rules()
        elif rl.is_key_pressed(rl.KEY_S) and not self.name_input.active:
            self._toggle_side()

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        glow_text(f, "START LOBBY", w / 2, h * 0.07, 36 * sc, C(config.TEXT),
                  C(config.RED_ACCENT if self.side is Side.RED else config.CYAN_ACCENT), spacing=4)

        col_x = w / 2 - 260 * sc
        self.name_input.draw(f, col_x, h * 0.16, 520 * sc)

        y = h * 0.26
        if self.error:
            text(f, self.error, w / 2, y, 16 * sc, C(config.RED_ACCENT), align="center")
        elif self.session is not None:
            addrs = "   ·   ".join(f"{ip}:{self.session.port}" for ip in self.ips)
            text(f, "LOBBY ADDRESS", w / 2, y, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
            text(f, addrs, w / 2, y + 16 * sc, 13 * sc, C(config.CYAN_ACCENT), spacing=1, align="center")
            y2 = y + 54 * sc
            if self.session.has_guest:
                g_side = self.side.opponent
                g_col = config.RED_ACCENT if g_side is Side.RED else config.CYAN_ACCENT
                glow_text(f, f"{self.session.guest_name.upper()}  HAS ENTERED", w / 2, y2, 20 * sc, C(config.TEXT),
                          C(g_col), spacing=2)
                text(f, f"COMMANDING {g_side.label.upper()}   —   READY WHEN YOU ARE", w / 2, y2 + 24 * sc, 12 * sc, C(config.TEXT_DIM),
                     spacing=1, align="center")
            else:
                dots = "." * (int(self.t * 2) % 4)
                text(f, f"Waiting for a challenger{dots}", w / 2, y2, 15 * sc, C(config.TEXT), align="center")
                text(f, f"Broadcasting on LAN (UDP {config.DISCOVERY_PORT})", w / 2, y2 + 22 * sc, 11 * sc,
                     C(config.TEXT_FAINT), spacing=1, align="center")
            ly = h * 0.40
            for i, line in enumerate(self.log[-2:]):
                text(f, line, w / 2, ly + i * 15 * sc, 10 * sc, C(config.TEXT_FAINT), align="center")

        # Battlefield picker
        env = self.app.env
        text(f, "BATTLEFIELD", w / 2, h * 0.46, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        glow_text(f, env.title, w / 2, h * 0.49, 22 * sc, C(config.TEXT), C(ENV_ACCENT[env]), spacing=4)
        text(f, env_spec(env).blurb, w / 2, h * 0.49 + 22 * sc, 10 * sc, C(config.TEXT_FAINT), spacing=1, align="center")
        self.env_prev.draw(f)
        self.env_next.draw(f)

        # Piece movement rules picker
        text(f, "PIECE MOVEMENT", w / 2, h * 0.56, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        self.rules_btn.draw(f)
        self.rules_prev.draw(f)
        self.rules_next.draw(f)
        rules_blurb = (
            "General, Advisor & Elephant unbounded across board and river"
            if self.unrestricted
            else "General & Advisor confined to Palace · Elephant cannot cross River"
        )
        text(f, rules_blurb, w / 2, h * 0.59 + 22 * sc, 10 * sc, C(config.TEXT_FAINT), spacing=1, align="center")

        # Side picker
        text(f, "YOUR SIDE", w / 2, h * 0.66, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        self.side_btn.draw(f)
        self.side_prev.draw(f)
        self.side_next.draw(f)
        side_blurb = (
            "You command Red and move first · Guest commands Black"
            if self.side is Side.RED
            else "Guest commands Red and moves first · You command Black"
        )
        text(f, side_blurb, w / 2, h * 0.69 + 22 * sc, 10 * sc, C(config.TEXT_FAINT), spacing=1, align="center")

        self.column.draw(f)
