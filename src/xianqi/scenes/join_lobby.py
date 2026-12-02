"""JOIN LOBBY: browse LAN lobbies discovered by broadcast, or connect by address."""

from __future__ import annotations

import pyray as rl

from .. import config
from ..core.tween import damp
from ..game import Side
from ..game.board import START_FEN
from ..net import ClientLink, ClientSession, LobbyBrowser
from ..net import protocol as P
from ..render.environment import Env
from ..ui.widgets import (C, TextButton, TextInput, _ui_sfx, ellipsize, fit_size, glow_line, glow_text, measure,
                          page_columns, text, ui_scale, wrap_text)
from .backdrop import BackdropScene


def _pack_meta(font, segs: list[str], pref_size: float, max_w: float) -> tuple[list[str], float]:
    """Fit lobby metadata segments onto 1 line if they fit cleanly, otherwise wrap by segment."""
    full_wide = "  ·  ".join(segs)
    sz = fit_size(font, full_wide, pref_size, max_w, 1.0)
    if measure(font, full_wide, sz, 1.0).x <= max_w:
        return [full_wide], sz
    full_compact = " · ".join(segs)
    sz = fit_size(font, full_compact, pref_size, max_w, 1.0)
    if measure(font, full_compact, sz, 1.0).x <= max_w:
        return [full_compact], sz
    lines: list[str] = []
    cur = ""
    for seg in segs:
        cand = seg if not cur else f"{cur} · {seg}"
        if cur and measure(font, cand, sz, 1.0).x > max_w:
            lines.append(ellipsize(font, cur, sz, max_w, 1.0))
            cur = seg
        else:
            cur = cand
    if cur:
        lines.append(ellipsize(font, cur, sz, max_w, 1.0))
    return lines, sz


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
        self.selected_lobby_id = ""
        self.hovered_lobby_id = ""
        self.target_label = ""
        self._prev_env = app.env
        self._prev_piece_style = app.default_piece_style
        self.t = 0.0
        self.name_input = TextInput("Your name", app.profile.name, max_len=20)
        self.addr_input = TextInput("Direct address (ip[:port])", app.profile.last_address, max_len=40,
                                    allowed="0123456789.:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-",
                                    placeholder=f"192.168.1.20:{config.GAME_PORT}")
        self.addr_input.on_submit = lambda v: self.connect_manual()
        self.back_btn = TextButton("BACK", self.back, size=44)

    def enter(self) -> None:
        self._prev_env = self.app.env
        self._prev_piece_style = self.app.default_piece_style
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
        if not self.handed_off and getattr(self, "_prev_env", None) is not None:
            if self.app.env is not self._prev_env:
                self.app.set_env(self._prev_env)
        if not self.handed_off:
            self.app.assets.set_piece_style(getattr(self, "_prev_piece_style", self.app.default_piece_style))

    def _set_status(self, s: str, color) -> None:
        self.status = s
        self.status_color = color

    def _commit_name(self) -> None:
        name = P.clean_name(self.name_input.value)
        self.name_input.value = name
        if name != self.app.profile.name:
            self.app.profile.name = name
            self.app.profile.save()

    def _is_current_lobby(self, lobby) -> bool:
        if self.session is None:
            return False
        if self.selected_lobby_id and lobby.lobby_id == self.selected_lobby_id:
            return True
        return self.session.address == lobby.address and self.session.port == lobby.port

    def leave_lobby(self, name: str = "") -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        self.selected_lobby_id = ""
        self.target_label = ""
        if getattr(self, "_prev_env", None) is not None and self.app.env is not self._prev_env:
            self.app.set_env(self._prev_env)
        self.app.assets.set_piece_style(getattr(self, "_prev_piece_style", self.app.default_piece_style))
        msg = f"Left {name}'s lobby" if name else "Left lobby"
        self._set_status(msg, config.TEXT_DIM)

    def connect(self, host: str, port: int, label: str, lobby_id: str = "") -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        self.selected_lobby_id = lobby_id
        self._commit_name()
        try:
            self.session = ClientSession(self.app.profile.name, host, port)
        except (OSError, IOError) as exc:
            self._set_status(f"Cannot connect: {exc}", config.RED_ACCENT)
            self.session = None
            self.selected_lobby_id = ""
            return
        self.target_label = label
        self._set_status(f"Connecting to {label}…", config.CYAN_ACCENT)

    def connect_manual(self) -> None:
        addr = parse_address(self.addr_input.value)
        if addr is None:
            self._set_status("Enter an address like 192.168.1.20 or 192.168.1.20:47800", config.RED_ACCENT)
            return
        _ui_sfx("menu_boom")
        self.app.profile.last_address = self.addr_input.value.strip()
        self.app.profile.save()
        self.connect(addr[0], addr[1], f"{addr[0]}:{addr[1]}")

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        typing = self.name_input.active or self.addr_input.active
        if not typing:
            _ui_sfx("menu_boom")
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
                          local_side=guest_side,
                          piece_style=P.clean_piece_style(start_msg.get("piece_style")))
        link.feed(rest)
        self.app.note_battle_env(link.env)
        self.handed_off = True
        from .game import GameScene

        _ui_sfx("menu_boom")
        self.app.go(GameScene(self.app, link))

    def _lobby_rows(self, font, left: float, top: float, lw: float, sc: float) -> list[tuple]:
        y = top + 34 * sc
        meta_off = max(20.0, 34.0 * sc)
        max_meta_w = max(80.0, lw - 12.0 * sc)
        out = []
        for lobby in self.lobbies[:6]:
            you_side = "RED" if getattr(lobby, "host_side", 0) == 1 else "BLACK"
            mode_str = "CHAOS" if lobby.unrestricted else "STANDARD"
            ps_str = "ICONS" if getattr(lobby, "piece_style", "text") == "icon" else "TEXT"
            segs = [f"{lobby.address}:{lobby.port}", lobby.env.upper(), mode_str, ps_str, f"YOU PLAY: {you_side}"]
            meta_lines, meta_sz = _pack_meta(font, segs, 11 * sc, max_meta_w)
            line_h = max(12.0, meta_sz * 1.45)
            row_h = max(74.0 * sc, meta_off + len(meta_lines) * line_h + 14.0 * sc)
            out.append((rl.Rectangle(left - 10, y - 6, lw + 20, row_h), lobby, meta_lines, meta_sz, meta_off, line_h))
            y += row_h + 10 * sc
        return out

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
                    host_env = ev.msg.get("env") or getattr(self.session, "env", "")
                    if host_env:
                        target_env = Env.parse(host_env, self.app.env)
                        if self.app.env is not target_env:
                            self.app.set_env(target_env)
                    host_ps = ev.msg.get("piece_style") or getattr(self.session, "piece_style", "")
                    if host_ps:
                        self.app.assets.set_piece_style(host_ps)
                    self._set_status(f"Joined {ev.msg.get('name')}'s lobby as {s_label} — waiting for host to begin…",
                                     s_col)
                elif ev.kind == "disconnect":
                    self._set_status(f"Disconnected: {ev.msg.get('reason', 'unknown')}", config.RED_ACCENT)
                    self.session.close()
                    self.session = None
                    self.selected_lobby_id = ""
                    if getattr(self, "_prev_env", None) is not None and self.app.env is not self._prev_env:
                        self.app.set_env(self._prev_env)
                    self.app.assets.set_piece_style(getattr(self, "_prev_piece_style", self.app.default_piece_style))
                    break
                elif ev.kind == "message" and ev.msg.get("t") == P.T.START:
                    self._start_game(ev.msg, events[i + 1:])
                    return
            # Also sync from LAN discovery beacon if the joined lobby updates its battlefield
            if self.session is not None and self.session.state == "joined":
                for lob in self.lobbies:
                    if self._is_current_lobby(lob):
                        if getattr(lob, "env", ""):
                            target_env = Env.parse(lob.env, self.app.env)
                            if self.app.env is not target_env:
                                self.app.set_env(target_env)
                        if getattr(lob, "piece_style", ""):
                            self.app.assets.set_piece_style(lob.piece_style)
                        break
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        left, _right, lw, _rw = page_columns(w, sc)
        top = h * 0.23
        rows = self._lobby_rows(self.app.font, left, top, lw, sc)
        self.row_rects = [(r, lob) for r, lob, *_ in rows]
        self.back_btn.layout(w / 2, h * 0.88)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        self.name_input.update(dt, mouse, clicked)
        self.addr_input.update(dt, mouse, clicked)
        if clicked and not self.name_input.active:
            self._commit_name()
        hov_id = ""
        for rect, lobby in self.row_rects:
            is_cur = self._is_current_lobby(lobby)
            clickable = lobby.joinable or is_cur
            hov = rl.check_collision_point_rec(mouse, rect) and clickable
            self.row_glow[lobby.lobby_id] = damp(self.row_glow.get(lobby.lobby_id, 0.0), 1.0 if hov else 0.0, 12, dt)
            if hov:
                hov_id = lobby.lobby_id
                if clicked:
                    _ui_sfx("ui_click")
                    if is_cur:
                        self.leave_lobby(lobby.name)
                    else:
                        self.connect(lobby.address, lobby.port, f"{lobby.name} ({lobby.address})",
                                     lobby_id=lobby.lobby_id)
        if hov_id and hov_id != self.hovered_lobby_id:
            _ui_sfx("ui_hover")
        self.hovered_lobby_id = hov_id
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        top = h * 0.23
        mouse, _ = self.mouse()

        # Side indication for the joiner
        if self.session is not None and self.session.state == "joined":
            is_red = getattr(self.session, "side", 1) == 0
            side_text = "YOU COMMAND RED  ·  FIRST MOVE" if is_red else "YOU COMMAND BLACK  ·  SECOND MOVE"
            accent = config.RED_ACCENT if is_red else config.CYAN_ACCENT
        else:
            hov_lobby = None
            for rect, lobby in self.row_rects:
                if rl.check_collision_point_rec(mouse, rect) and (lobby.joinable or self._is_current_lobby(lobby)):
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
        span = max(120.0, (right + rw) - left)
        sub_sp = 2.0 if measure(f, side_text, 8.0, 2.0).x <= span else 1.0
        sub_sz = fit_size(f, side_text, 13 * sc, span, sub_sp)
        text(f, side_text, w / 2, h * 0.08 + 50 * sc, sub_sz, C(accent), spacing=sub_sp, align="center")

        # -- left column: lobby list ------------------------------------------
        hdr = "LOBBIES ON YOUR NETWORK"
        hdr_sp = 2.0 if measure(f, hdr, 8.0, 2.0).x <= lw else 1.0
        hdr_sz = fit_size(f, hdr, 13 * sc, lw, hdr_sp)
        text(f, hdr, left, top, hdr_sz, C(config.TEXT_DIM), spacing=hdr_sp)
        rows = self._lobby_rows(f, left, top, lw, sc)
        self.row_rects = [(r, lob) for r, lob, *_ in rows]
        y = top + 34 * sc
        if not self.lobbies:
            dots = "." * (int(self.t * 2) % 4)
            empty_msg = f"No lobbies found yet{dots}"
            text(f, empty_msg, left, y + 10 * sc, fit_size(f, empty_msg, 18 * sc, lw, 1.0), C(config.TEXT_FAINT))
            for j, ln in enumerate(wrap_text(f, "Ask your opponent to press START LOBBY on the same network.",
                                             12 * sc, lw)):
                text(f, ln, left, y + 46 * sc + j * 18 * sc, 12 * sc, C(config.TEXT_FAINT), spacing=1)
        for rect, lobby, meta_lines, meta_sz, meta_off, line_h in rows:
            row_h = rect.height
            g = self.row_glow.get(lobby.lobby_id, 0.0)
            is_cur = self._is_current_lobby(lobby)
            hov = rl.check_collision_point_rec(mouse, rect) and (lobby.joinable or is_cur)
            you_is_red = getattr(lobby, "host_side", 0) == 1
            side_col = config.RED_ACCENT if you_is_red else config.CYAN_ACCENT

            if is_cur:
                if hov:
                    state_txt, state_col = "CLICK TO LEAVE", config.RED_ACCENT
                elif self.session is not None and self.session.state == "joined":
                    state_txt, state_col = "JOINED", side_col
                else:
                    state_txt, state_col = "CONNECTING...", config.CYAN_ACCENT
            else:
                state_txt = {"open": "OPEN · 1/2", "full": "FULL · 2/2", "in_game": "IN BATTLE"}.get(
                    lobby.state, lobby.state.upper())
                if lobby.version != P.PROTOCOL_VERSION:
                    state_txt = f"INCOMPATIBLE v{lobby.version}"
                state_col = config.CYAN_ACCENT if lobby.joinable else config.TEXT_FAINT

            state_sz = fit_size(f, state_txt, 12 * sc, lw * 0.45, 1.0)
            state_w = measure(f, state_txt, state_sz, 1.0).x
            max_shift = 8 * sc
            name_max_w = max(40.0, lw - state_w - 18 * sc - max_shift)
            name_str = lobby.name.upper()
            name_sz = fit_size(f, name_str, (20 + 2 * g) * sc, name_max_w, 1.0)
            if measure(f, name_str, name_sz, 1.0).x > name_max_w:
                name_str = ellipsize(f, name_str, name_sz, name_max_w, 1.0)
            shift = 8 * g * sc
            if is_cur:
                glow_text(f, name_str, left + shift, y + 2 * sc, name_sz, C(config.TEXT), C(side_col),
                          spacing=1, align="left")
            else:
                name_col = C(config.TEXT) if lobby.joinable else C(config.TEXT_FAINT)
                text(f, name_str, left + shift, y + 2 * sc, name_sz, name_col, spacing=1)

            text(f, state_txt, left + lw, y + 5 * sc, state_sz, C(state_col), spacing=1, align="right")

            for mi, mline in enumerate(meta_lines):
                text(f, mline, left + shift, y + meta_off + mi * line_h, meta_sz, C(config.TEXT_DIM), spacing=1)

            if is_cur:
                glow_line(left + lw / 2, y + row_h - 8 * sc, lw, side_col, config.GOLD, 0.85)
            elif lobby.joinable:
                glow_line(left + lw / 2, y + row_h - 8 * sc, lw * (0.25 + 0.75 * g), config.CYAN_ACCENT,
                          config.RED_ACCENT, 0.18 + 0.82 * g)
            else:
                glow_line(left + lw / 2, y + row_h - 8 * sc, lw * 0.25, config.TEXT_FAINT, config.TEXT_FAINT, 0.12)
            y += row_h + 10 * sc

        # -- right column: identity, direct address, connection status --------
        self.name_input.draw(f, right, top, rw, label_size=13 * sc, value_size=18 * sc)
        self.addr_input.draw(f, right, top + 108 * sc, rw, label_size=13 * sc, value_size=16 * sc)
        text(f, "PRESS ENTER TO CONNECT", right, top + 178 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=1)

        sy = top + 240 * sc
        text(f, "STATUS", right, sy, 13 * sc, C(config.TEXT_DIM), spacing=2)
        if self.session is not None and self.session.state == "joined":
            is_red = getattr(self.session, "side", 1) == 0
            s_label = "RED" if is_red else "BLACK"
            s_col = config.RED_ACCENT if is_red else config.CYAN_ACCENT
            host_up = (self.session.host_name or "HOST").upper()
            headline = wrap_text(f, f"JOINED {host_up}", 18 * sc, rw, 2.0)
            cy = sy + 28 * sc
            for ln in headline:
                glow_text(f, ln, right, cy, 18 * sc, C(config.TEXT), C(s_col), spacing=2, align="left")
                cy += 28 * sc
            for ln in wrap_text(f, f"COMMANDING {s_label}  ·  WAITING FOR HOST", 12 * sc, rw):
                text(f, ln, right, cy + 4 * sc, 12 * sc, C(s_col), spacing=1)
                cy += 20 * sc
            for ln in wrap_text(f, "Click the joined lobby again to leave.", 11 * sc, rw):
                text(f, ln, right, cy + 12 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=1)
                cy += 18 * sc
        elif self.status:
            st_sz = 15 * sc if (self.session is not None) else 13 * sc
            for j, ln in enumerate(wrap_text(f, self.status, st_sz, rw)):
                text(f, ln, right, sy + 28 * sc + j * (st_sz * 1.6), st_sz, C(self.status_color), spacing=1)

        self.back_btn.layout(w / 2, h * 0.88)
        self.back_btn.draw(f)
