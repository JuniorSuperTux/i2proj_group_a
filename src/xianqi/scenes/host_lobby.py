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
        self.env_prev = TextButton("‹", lambda: self._cycle_env(-1), size=34)
        self.env_next = TextButton("›", lambda: self._cycle_env(1), size=34)
        self.column = ButtonColumn([self.begin_btn, TextButton("BACK", self.back, size=28)], spacing=70)
        self.t = 0.0
        self.log: list[str] = []

    def enter(self) -> None:
        try:
            self.session = HostSession(self.app.profile.name)
            self.beacon = LobbyBeacon(self.app.profile.name, self.session.port)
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
        names = {Side.RED: self.session.name, Side.BLACK: self.session.guest_name}
        link = HostLink(self.session, self.beacon, names, self.app.env.value)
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
                self.beacon.update()
        self.begin_btn.enabled = self.session is not None and self.session.has_guest
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        bsc = button_scale()
        self.column.layout(w / 2, h * 0.77)
        env_offset = max(160.0 * sc, 140.0 * bsc)
        self.env_prev.layout(w / 2 - env_offset, h * 0.61)
        self.env_next.layout(w / 2 + env_offset, h * 0.61)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        if not self.name_input.active and self.name_input.value != self.app.profile.name and clicked:
            self._rename(self.name_input.value)
        self.column.update(self.app.font, dt, mouse, clicked)
        self.env_prev.update(self.app.font, dt, mouse, clicked)
        self.env_next.update(self.app.font, dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_ESCAPE) and not self.name_input.active:
            self.back()

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        glow_text(f, "START LOBBY", w / 2, h * 0.08, 36 * sc, C(config.TEXT), C(config.RED_ACCENT), spacing=4)
        text(f, "YOU COMMAND RED  ·  帥", w / 2, h * 0.08 + 50 * sc, 13 * sc, C(config.RED_ACCENT), spacing=2,
             align="center")

        col_x = w / 2 - 260 * sc
        self.name_input.draw(f, col_x, h * 0.20, 520 * sc)

        y = h * 0.34
        if self.error:
            text(f, self.error, w / 2, y, 16 * sc, C(config.RED_ACCENT), align="center")
        elif self.session is not None:
            addrs = "   ·   ".join(f"{ip}:{self.session.port}" for ip in self.ips)
            text(f, "LOBBY ADDRESS", w / 2, y, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
            text(f, addrs, w / 2, y + 18 * sc, 14 * sc, C(config.CYAN_ACCENT), spacing=1, align="center")
            y2 = y + 70 * sc
            if self.session.has_guest:
                glow_text(f, f"{self.session.guest_name.upper()}  HAS ENTERED", w / 2, y2, 20 * sc, C(config.TEXT),
                          C(config.CYAN_ACCENT), spacing=2)
                text(f, "BLACK  ·  將   —   ready when you are", w / 2, y2 + 30 * sc, 13 * sc, C(config.TEXT_DIM),
                     spacing=1, align="center")
            else:
                dots = "." * (int(self.t * 2) % 4)
                text(f, f"Waiting for a challenger{dots}", w / 2, y2, 16 * sc, C(config.TEXT), align="center")
                text(f, f"Broadcasting on LAN (UDP {config.DISCOVERY_PORT})", w / 2, y2 + 26 * sc, 11 * sc,
                     C(config.TEXT_FAINT), spacing=1, align="center")
            ly = h * 0.51
            for i, line in enumerate(self.log[-2:]):
                text(f, line, w / 2, ly + i * 16 * sc, 11 * sc, C(config.TEXT_FAINT), align="center")
        # Battlefield picker (CLAUDE.md 12.1)
        env = self.app.env
        text(f, "BATTLEFIELD", w / 2, h * 0.58, 11 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        glow_text(f, env.title, w / 2, h * 0.61, 24 * sc, C(config.TEXT), C(ENV_ACCENT[env]), spacing=4)
        text(f, env_spec(env).blurb, w / 2, h * 0.61 + 32 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=1, align="center")
        bsc = button_scale()
        env_offset = max(160.0 * sc, 140.0 * bsc)
        self.env_prev.layout(w / 2 - env_offset, h * 0.61)
        self.env_next.layout(w / 2 + env_offset, h * 0.61)
        self.env_prev.draw(f)
        self.env_next.draw(f)
        self.column.layout(w / 2, h * 0.77)
        self.column.draw(f)
