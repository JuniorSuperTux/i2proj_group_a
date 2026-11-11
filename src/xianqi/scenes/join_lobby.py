"""JOIN LOBBY: browse LAN lobbies discovered by broadcast, or connect by address."""

from __future__ import annotations

import pyray as rl

from .. import config
from ..game import Side
from ..game.board import START_FEN
from ..net import ClientLink, ClientSession, LobbyBrowser
from ..net import protocol as P
from ..ui.widgets import C, TextButton, TextInput, glow_line, glow_text, text, ui_scale
from ..core.tween import damp
from .backdrop import BackdropScene


def parse_address(s: str) -> tuple[str, int] | None:
    s = s.strip()
    if not s:
        return None
    host, _, port = s.partition(":")
    try:
        p = int(port) if port else config.GAME_PORT
    except ValueError:
        return None
    if not (0 < p < 65536) or not host:
        return None
    return host, p


class JoinLobbyScene(BackdropScene):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.35
        self.browser: LobbyBrowser | None = None
        self.session: ClientSession | None = None
        self.handed_off = False
        self.status = ""
        self.status_color = config.TEXT_DIM
        self.lobbies = []
        self.row_rects = []
        self.row_glow: dict[str, float] = {}
        self.target_label = ""
        self.t = 0.0
        self.name_input = TextInput("Your name", app.profile.name, max_len=20)
        self.addr_input = TextInput("Direct address  (ip[:port])", app.profile.last_address, max_len=40,
                                    allowed="0123456789.:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-",
                                    placeholder=f"192.168.1.20:{config.GAME_PORT}")
        self.addr_input.on_submit = lambda v: self.connect_manual()
        self.connect_btn = TextButton("CONNECT", self.connect_manual, size=28, accent=config.CYAN_ACCENT,
                                      accent2=config.RED_ACCENT)
        self.back_btn = TextButton("BACK", self.back, size=28)

    def enter(self) -> None:
        self.browser = LobbyBrowser()
        if self.browser.error:
            self._set_status(self.browser.error + " — direct connect still works", config.RED_ACCENT)
        else:
            self._set_status("Scanning the LAN for lobbies…", config.TEXT_DIM)

    def exit(self) -> None:
        if self.browser is not None:
            self.browser.close()
        if self.session is not None and not self.handed_off:
            self.session.close()

    def _set_status(self, s: str, color) -> None:
        self.status = s
        self.status_color = color

    def _commit_name(self) -> None:
        name = P.clean_name(self.name_input.value)
        self.name_input.value = name
        if name != self.app.profile.name:
            self.app.profile.name = name
            self.app.profile.save()

    def connect(self, host: str, port: int, label: str) -> None:
        if self.session is not None:
            self.session.close()
        self._commit_name()
        try:
            self.session = ClientSession(self.app.profile.name, host, port)
        except (OSError, IOError) as exc:
            self._set_status(f"Cannot connect: {exc}", config.RED_ACCENT)
            self.session = None
            return
        self.target_label = label
        self._set_status(f"Connecting to {label}…", config.CYAN_ACCENT)

    def connect_manual(self) -> None:
        addr = parse_address(self.addr_input.value)
        if addr is None:
            self._set_status("Enter an address like 192.168.1.20 or 192.168.1.20:47800", config.RED_ACCENT)
            return
        self.app.profile.last_address = self.addr_input.value.strip()
        self.app.profile.save()
        self.connect(addr[0], addr[1], f"{addr[0]}:{addr[1]}")

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        typing = self.name_input.active or self.addr_input.active
        if not typing:
            self.back()
            return True
        return False

    def _start_game(self, start_msg: dict, rest) -> None:
        guest_side = Side(int(start_msg.get("side", getattr(self.session, "side", Side.BLACK.value))))
        host_side = guest_side.opponent
        names = {host_side: self.session.host_name or "Host", guest_side: self.app.profile.name}
        link = ClientLink(self.session, names, str(start_msg.get("start_fen", START_FEN)),
                          [m for m in start_msg.get("moves", []) if isinstance(m, str)],
                          P.clean_env(start_msg.get("env")),
                          token=start_msg.get("token") if isinstance(start_msg.get("token"), str) else "",
                          unrestricted=bool(start_msg.get("unrestricted", True)),
                          local_side=guest_side)
        link.feed(rest)
        self.app.note_battle_env(link.env)
        self.handed_off = True
        from .game import GameScene

        self.app.go(GameScene(self.app, link))

    def update(self, dt: float) -> None:
        super().update(dt)
        self.t += dt
        if self.browser is not None:
            self.lobbies = self.browser.poll()
        if self.session is not None and not self.handed_off:
            events = self.session.poll()
            for i, ev in enumerate(events):
                if ev.kind == "connect":
                    guest_side = getattr(self.session, "side", 1)
                    s_label = "RED" if guest_side == 0 else "BLACK"
                    s_col = config.RED_ACCENT if guest_side == 0 else config.CYAN_ACCENT
                    self._set_status(f"Joined {ev.msg.get('name')}'s lobby as {s_label} — waiting for host to begin…",
                                     s_col)
                elif ev.kind == "disconnect":
                    self._set_status(f"Disconnected: {ev.msg.get('reason', 'unknown')}", config.RED_ACCENT)
                    self.session.close()
                    self.session = None
                    break
                elif ev.kind == "message" and ev.msg.get("t") == P.T.START:
                    self._start_game(ev.msg, events[i + 1:])
                    return
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        col_gap = 40 * sc
        total_cols_w = (540 + 440) * sc + col_gap
        if w < total_cols_w + 40:
            margin = max(16.0, (w - total_cols_w) / 2)
            left = margin
            right = left + 540 * sc + col_gap
        else:
            left = w / 2 - 540 * sc
            right = w / 2 + 80 * sc
        top = h * 0.23
        self.connect_btn.layout(right + 220 * sc, top + 195 * sc)
        self.back_btn.layout(w / 2, h * 0.88)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        self.addr_input.update(dt, mouse, clicked)
        if clicked and not self.name_input.active:
            self._commit_name()
        for (rect, lobby) in self.row_rects:
            hov = rl.check_collision_point_rec(mouse, rect) and lobby.joinable
            self.row_glow[lobby.lobby_id] = damp(self.row_glow.get(lobby.lobby_id, 0.0), 1.0 if hov else 0.0, 12, dt)
            if hov and clicked:
                self.connect(lobby.address, lobby.port, f"{lobby.name} ({lobby.address})")
        self.connect_btn.update(self.app.font, dt, mouse, clicked)
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()

        # Side indication for the joiner
        if self.session is not None and getattr(self.session, "connected", False):
            is_red = getattr(self.session, "side", 1) == 0
            side_text = "YOU COMMAND RED  ·  FIRST MOVE" if is_red else "YOU COMMAND BLACK  ·  SECOND MOVE"
            accent = config.RED_ACCENT if is_red else config.CYAN_ACCENT
        else:
            mouse, _ = self.mouse()
            hov_lobby = None
            for rect, lobby in self.row_rects:
                if rl.check_collision_point_rec(mouse, rect) and lobby.joinable:
                    hov_lobby = lobby
                    break
            if hov_lobby is not None:
                is_red = getattr(hov_lobby, "host_side", 0) == 1
                side_text = f"LOBBY: {hov_lobby.name.upper()}  —  YOU COMMAND " + ("RED" if is_red else "BLACK")
                accent = config.RED_ACCENT if is_red else config.CYAN_ACCENT
            else:
                side_text = "CHOOSE A LOBBY TO COMMAND RED OR BLACK"
                accent = config.TEXT_DIM

        glow_text(f, "JOIN LOBBY", w / 2, h * 0.08, 36 * sc, C(config.TEXT), C(accent), spacing=4)
        text(f, side_text, w / 2, h * 0.08 + 50 * sc, 13 * sc, C(accent), spacing=2, align="center")

        col_gap = 40 * sc
        total_cols_w = (540 + 440) * sc + col_gap
        if w < total_cols_w + 40:
            margin = max(16.0, (w - total_cols_w) / 2)
            left = margin
            right = left + 540 * sc + col_gap
        else:
            left = w / 2 - 540 * sc
            right = w / 2 + 80 * sc
        top = h * 0.23

        # -- lobby list -----------------------------------------------------
        text(f, "LOBBIES ON YOUR NETWORK", left, top, 12 * sc, C(config.TEXT_DIM), spacing=2)
        y = top + 28 * sc
        self.row_rects = []
        if not self.lobbies:
            dots = "." * (int(self.t * 2) % 4)
            text(f, f"No lobbies found yet{dots}", left, y + 6 * sc, 14 * sc, C(config.TEXT_FAINT))
            text(f, "Ask your opponent to press START LOBBY on the same network.", left, y + 28 * sc, 10 * sc,
                 C(config.TEXT_FAINT))
        for lobby in self.lobbies[:7]:
            g = self.row_glow.get(lobby.lobby_id, 0.0)
            row_h = 54 * sc
            rect = rl.Rectangle(left - 10, y - 6, 540 * sc, row_h)
            self.row_rects.append((rect, lobby))
            name_col = C(config.TEXT) if lobby.joinable else C(config.TEXT_FAINT)
            text(f, lobby.name.upper(), left + 8 * g * sc, y, (15 + 2 * g) * sc, name_col, spacing=1)
            state = {"open": "OPEN · 1/2", "full": "FULL · 2/2", "in_game": "IN BATTLE"}.get(lobby.state, lobby.state.upper())
            if lobby.version != P.PROTOCOL_VERSION:
                state = f"INCOMPATIBLE v{lobby.version}"
            mode_str = "CHAOS" if lobby.unrestricted else "STANDARD"
            you_side = "RED" if getattr(lobby, "host_side", 0) == 1 else "BLACK"
            text(f, f"{lobby.address}:{lobby.port}  ·  {lobby.env.upper()}  ·  {mode_str}  ·  YOU PLAY: {you_side}",
                 left + 8 * g * sc, y + 26 * sc, 10 * sc, C(config.TEXT_DIM), spacing=1)
            text(f, state, left + 520 * sc, y + 6 * sc, 11 * sc,
                 C(config.CYAN_ACCENT) if lobby.joinable else C(config.TEXT_FAINT), spacing=1, align="right")
            glow_line(left + 260 * sc, y + row_h - 6 * sc, 520 * sc * (0.2 + 0.8 * g), config.CYAN_ACCENT,
                      config.RED_ACCENT, 0.15 + 0.85 * g)
            y += row_h + 6 * sc

        # -- right column: name + direct connect ------------------------------------
        self.name_input.draw(f, right, top, 440 * sc)
        self.addr_input.draw(f, right, top + 90 * sc, 440 * sc)
        self.connect_btn.layout(right + 220 * sc, top + 195 * sc)
        self.connect_btn.draw(f)

        text(f, self.status, w / 2, h * 0.80, 13 * sc, C(self.status_color), align="center")
        self.back_btn.layout(w / 2, h * 0.88)
        self.back_btn.draw(f)
