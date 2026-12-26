"""JOIN LOBBY (Layout A: Balanced Two-Column Frameless Ledger).

Auto-discovers LAN lobbies into clean wood-glass cards, with fixed-width inputs
and (?) hover tooltips instead of inline explanatory text.
"""

from __future__ import annotations

import pyray as rl

from .. import config
from ..core.tween import damp
from ..game import Side
from ..game.board import START_FEN
from ..net import ClientLink, ClientSession, LobbyBrowser
from ..net import protocol as P
from ..render import festive
from ..render.environment import Env
from ..ui.widgets import (
    INLAY_BRASS,
    C,
    HelpBadge,
    TextButton,
    TextInput,
    _ui_sfx,
    draw_aero_panel,
    draw_lobby_title_bar,
    draw_tooltip_for,
    ellipsize,
    fit_size,
    glow_text,
    measure,
    page_columns,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene


def _pack_meta(font, segs: list[str], pref_size: float, max_w: float) -> tuple[list[str], float]:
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
        self.dim = 0.40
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

        self.lan_help = HelpBadge("Lobbies hosted on the same local network appear here automatically.")
        self.name_input = TextInput(
            "Your Name",
            app.profile.name,
            max_len=20,
            help_text="Your name displayed to the host and during matches.",
        )
        self.addr_input = TextInput(
            "Direct Address",
            app.profile.last_address,
            max_len=40,
            allowed="0123456789.:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-",
            placeholder=f"192.168.1.20:{config.GAME_PORT}",
            help_text=f"Enter host IP[:port] (default {config.GAME_PORT}) to connect over VPN or remote networks, then press Enter.",
        )
        self.addr_input.on_submit = lambda v: self.connect_manual()
        self.connect_btn = TextButton("CONNECT", self.connect_manual, size=24, accent=config.CYAN_ACCENT,
                                      width=165, align="right")
        self.back_btn = TextButton("BACK", self.back, size=32, accent=config.CYAN_ACCENT, width=180)

    def enter(self) -> None:
        self._prev_env = self.app.env
        self._prev_piece_style = self.app.default_piece_style
        self.browser = LobbyBrowser()
        if self.browser.error:
            self._set_status(self.browser.error + " - direct address still works.", config.RED_ACCENT)
        else:
            self._set_status("Scanning LAN for lobbies...", config.TEXT_DIM)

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
            self.app.reset_christmas()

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
        self.app.reset_christmas()
        msg = f"Left {name}'s lobby." if name else "Left lobby."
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
        self._set_status(f"Connecting to {label}...", config.CYAN_ACCENT)

    def _direct_address_disabled(self) -> bool:
        """Disable direct IP entry + CONNECT once the user selects/joins a LAN lobby."""
        return bool(self.selected_lobby_id and self.session is not None)

    def connect_manual(self) -> None:
        if self._direct_address_disabled():
            return
        addr = parse_address(self.addr_input.value)
        if addr is None:
            self._set_status("Enter a valid address, e.g. 192.168.1.20:47800", config.RED_ACCENT)
            return
        _ui_sfx("menu_boom")
        self.app.profile.last_address = self.addr_input.value.strip()
        self.app.profile.save()
        self.connect(addr[0], addr[1], f"{addr[0]}:{addr[1]}")

    def back(self) -> None:
        self.app.go_menu()

    def is_capturing_input(self) -> bool:
        return bool(self.name_input.active or self.addr_input.active)

    def handle_escape(self) -> bool:
        if self.name_input.active or self.addr_input.active:
            self.name_input.active = False
            self.addr_input.active = False
            return True
        _ui_sfx("menu_boom")
        self.back()
        return True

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
                          piece_style=P.clean_piece_style(start_msg.get("piece_style")),
                          timer_minutes=P.clean_timer_minutes(start_msg.get("timer_minutes", 0)),
                          christmas=start_msg.get("christmas") is True)
        link.feed(rest)
        self.app.note_battle_env(link.env)
        self.handed_off = True
        from .game import GameScene

        _ui_sfx("menu_boom")
        self.app.go(GameScene(self.app, link))

    def _lobby_rows(self, font, left: float, top: float, lw: float, sc: float) -> list[tuple]:
        y = top + 34 * sc
        pad_x = 16.0 * sc
        inner_w = max(80.0, lw - pad_x * 2.0)
        pill_fs = max(9.5, 10.5 * sc)
        pill_h = max(20.0, 22.0 * sc)
        pill_pad_x = 9.0 * sc
        pill_gap_x = 7.0 * sc
        pill_gap_y = 6.0 * sc

        env_colors = {
            "sea": config.CYAN_ACCENT,
            "sky": (185, 224, 255, 255),
            "lava": (255, 118, 42, 255),
        }

        out = []
        for lobby in self.lobbies[:5]:
            you_is_red = getattr(lobby, "host_side", 0) == 1
            you_lbl = "YOU: RED" if you_is_red else "YOU: BLACK"
            you_col = config.RED_ACCENT if you_is_red else config.CYAN_ACCENT
            env_key = str(getattr(lobby, "env", "sea")).lower()
            env_col = env_colors.get(env_key, config.CYAN_ACCENT)
            mode_lbl = "CHAOS" if lobby.unrestricted else "STANDARD"
            mode_col = config.CYAN_ACCENT if lobby.unrestricted else config.GOLD
            ps_is_icon = getattr(lobby, "piece_style", "text") == "icon"
            ps_lbl = "ICONS" if ps_is_icon else "TEXT"
            ps_col = (150, 232, 255, 255) if ps_is_icon else INLAY_BRASS
            tm_min = P.clean_timer_minutes(getattr(lobby, "timer_minutes", 0))
            tm_lbl = f"TIMER {tm_min}M" if tm_min > 0 else "NO TIMER"
            tm_col = config.GOLD if tm_min > 0 else config.TEXT_DIM

            tags = [
                (env_key.upper(), env_col),
                *([("CHRISTMAS", (255, 120, 120, 255))]
                  if env_key == "sky" and getattr(lobby, "christmas", False) else []),
                (mode_lbl, mode_col),
                (ps_lbl, ps_col),
                (tm_lbl, tm_col),
                (you_lbl, you_col),
            ]
            # Flow tags cleanly across 1 or 2 rows so there is never text spaghetti or overflow
            pill_rows: list[list[tuple[str, tuple, float]]] = [[]]
            cur_x = 0.0
            for lbl, col in tags:
                tw = measure(font, lbl, pill_fs, 0.8).x + pill_pad_x * 2.0
                if pill_rows[-1] and cur_x + tw > inner_w:
                    pill_rows.append([])
                    cur_x = 0.0
                pill_rows[-1].append((lbl, col, tw))
                cur_x += tw + pill_gap_x

            pills_y_off = 44.0 * sc
            pills_total_h = len(pill_rows) * pill_h + max(0, len(pill_rows) - 1) * pill_gap_y
            addr_y_off = pills_y_off + pills_total_h + 9.0 * sc
            row_h = addr_y_off + 22.0 * sc
            out.append((
                rl.Rectangle(left, y, lw, row_h),
                lobby,
                pill_rows,
                pill_fs,
                pill_h,
                pill_gap_x,
                pill_gap_y,
                pills_y_off,
                addr_y_off,
            ))
            y += row_h + 12.0 * sc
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
                    festive.set_enabled(ev.msg.get("christmas") is True)
                    host_ps = ev.msg.get("piece_style") or getattr(self.session, "piece_style", "")
                    if host_ps:
                        self.app.assets.set_piece_style(host_ps)
                    self._set_status(f"Joined {ev.msg.get('name')}'s lobby as {s_label}. Waiting for host...", s_col)
                elif ev.kind == "disconnect":
                    self._set_status(f"Disconnected: {ev.msg.get('reason', 'unknown')}", config.RED_ACCENT)
                    self.session.close()
                    self.session = None
                    self.selected_lobby_id = ""
                    if getattr(self, "_prev_env", None) is not None and self.app.env is not self._prev_env:
                        self.app.set_env(self._prev_env)
                    self.app.assets.set_piece_style(getattr(self, "_prev_piece_style", self.app.default_piece_style))
                    self.app.reset_christmas()
                    break
                elif ev.kind == "message" and ev.msg.get("t") == P.T.START:
                    self._start_game(ev.msg, events[i + 1:])
                    return
            if self.session is not None and self.session.state == "joined":
                for lob in self.lobbies:
                    if self._is_current_lobby(lob):
                        if getattr(lob, "env", ""):
                            target_env = Env.parse(lob.env, self.app.env)
                            if self.app.env is not target_env:
                                self.app.set_env(target_env)
                        festive.set_enabled(bool(getattr(lob, "christmas", False)))
                        if getattr(lob, "piece_style", ""):
                            self.app.assets.set_piece_style(lob.piece_style)
                        self.session.timer_minutes = P.clean_timer_minutes(getattr(lob, "timer_minutes", 0))
                        break

        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        bar = self._title_bar_rect(w, h, sc, left, right, rw)
        top = max(bar.y + bar.height + 24.0 * sc, h * 0.21)
        rows = self._lobby_rows(self.app.font, left, top, lw, sc)
        self.row_rects = [(r, lob) for r, lob, *_ in rows]
        self.connect_btn.layout(right + rw, top + 208 * sc)
        self.back_btn.layout(w / 2, h * 0.87)

        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        direct_locked = self._direct_address_disabled()
        self.addr_input.disabled = direct_locked
        self.connect_btn.enabled = not direct_locked
        self.lan_help.update(dt, mouse)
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
        direct_locked = self._direct_address_disabled()
        self.addr_input.disabled = direct_locked
        self.connect_btn.enabled = not direct_locked
        self.connect_btn.update(self.app.font, dt, mouse, clicked)
        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def _title_bar_rect(self, w: float, h: float, sc: float, left: float, right: float, rw: float) -> rl.Rectangle:
        bar_w = (right + rw) - left
        bar_h = max(58.0, 70.0 * sc)
        bar_y = max(14.0 * sc, h * 0.055)
        return rl.Rectangle(left, bar_y, bar_w, bar_h)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        left, right, lw, rw = page_columns(w, sc)
        bar = self._title_bar_rect(w, h, sc, left, right, rw)
        top = max(bar.y + bar.height + 24.0 * sc, h * 0.21)
        mouse, _ = self.mouse()

        accent = config.CYAN_ACCENT
        if self.session is not None and self.session.state == "joined":
            accent = config.RED_ACCENT if getattr(self.session, "side", 1) == 0 else config.CYAN_ACCENT

        draw_lobby_title_bar(bar, "JOIN LOBBY", f, accent, sc)

        # -- Left column: LAN Lobby Cards -----------------------------------
        lw_h, lh_h = text(f, "LAN LOBBIES", left, top, 13 * sc, C(config.TEXT_DIM), spacing=1.5)
        self.lan_help.layout(left + lw_h + 18 * sc, top + lh_h * 0.48, sc)
        self.lan_help.draw()

        rows = self._lobby_rows(f, left, top, lw, sc)
        self.row_rects = [(r, lob) for r, lob, *_ in rows]
        if not self.lobbies:
            empty_card = rl.Rectangle(left, top + 34 * sc, lw, 118 * sc)
            draw_aero_panel(empty_card, alpha=0.78, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
            dots = "." * (int(self.t * 2) % 4)
            text(f, f"NO LOBBIES FOUND{dots}", left + 20 * sc, empty_card.y + 26 * sc, 15 * sc,
                 C(config.TEXT_DIM), spacing=1.0)
            for j, ln in enumerate(wrap_text(f, "Open Host Lobby on LAN or use Direct Address.", 11 * sc, lw - 40 * sc, 1.0)):
                text(f, ln, left + 20 * sc, empty_card.y + 58 * sc + j * 18 * sc, 11 * sc,
                     C(config.TEXT_FAINT), spacing=1.0)

        for rect, lobby, pill_rows, pill_fs, pill_h, pill_gap_x, pill_gap_y, pills_y_off, addr_y_off in rows:
            g = self.row_glow.get(lobby.lobby_id, 0.0)
            is_cur = self._is_current_lobby(lobby)
            hov = rl.check_collision_point_rec(mouse, rect) and (lobby.joinable or is_cur)
            you_is_red = getattr(lobby, "host_side", 0) == 1
            side_col = config.RED_ACCENT if you_is_red else config.CYAN_ACCENT

            draw_aero_panel(
                rect,
                alpha=0.94 if (is_cur or lobby.joinable) else 0.55,
                accent=side_col if is_cur else config.CYAN_ACCENT,
                tint="aqua" if is_cur else "wood",
                radius_px=12.0 * sc,
                glow=0.85 if is_cur else (0.65 * g if lobby.joinable else 0.0),
            )

            if is_cur:
                if hov:
                    state_txt, state_col = "LEAVE", config.RED_ACCENT
                elif self.session is not None and self.session.state == "joined":
                    state_txt, state_col = "JOINED", side_col
                else:
                    state_txt, state_col = "CONNECTING", config.CYAN_ACCENT
            else:
                state_txt = {"open": "OPEN 1/2", "full": "FULL 2/2", "in_game": "IN BATTLE"}.get(
                    lobby.state, lobby.state.upper())
                if lobby.version != P.PROTOCOL_VERSION:
                    state_txt = f"v{lobby.version}"
                state_col = config.CYAN_ACCENT if lobby.joinable else config.TEXT_FAINT

            pad_x = 16.0 * sc
            state_sz = max(9.5, 10.5 * sc)
            sm = measure(f, state_txt, state_sz, 0.8)
            badge_w = sm.x + 16.0 * sc
            badge_h = max(20.0, 22.0 * sc)
            badge_r = rl.Rectangle(rect.x + rect.width - pad_x - badge_w, rect.y + 12.0 * sc, badge_w, badge_h)
            rl.draw_rectangle_rounded(badge_r, 0.45, 6, C(state_col, 0.20))
            rl.draw_rectangle_rounded_lines_ex(badge_r, 0.45, 6, 1.0, C(state_col, 0.85))
            text(f, state_txt, badge_r.x + badge_r.width * 0.5, badge_r.y + (badge_r.height - sm.y) * 0.5,
                 state_sz, C(state_col), spacing=0.8, shadow=False, align="center")

            name_max_w = max(60.0, rect.width - badge_w - pad_x * 2.0 - 12.0 * sc)
            name_str = lobby.name.upper()
            name_sz = fit_size(f, name_str, 16.0 * sc, name_max_w, 1.0)
            if measure(f, name_str, name_sz, 1.0).x > name_max_w:
                name_str = ellipsize(f, name_str, name_sz, name_max_w, 1.0)
            text(f, name_str, rect.x + pad_x, rect.y + 14.0 * sc, name_sz,
                 C(config.TEXT if (is_cur or lobby.joinable) else config.TEXT_FAINT), spacing=1.0)

            # Row 2: Structured color-coded attribute badges (env | ruleset | pieces | your side)
            py = rect.y + pills_y_off
            for prow in pill_rows:
                px = rect.x + pad_x
                for lbl, pcol, pw in prow:
                    pr = rl.Rectangle(px, py, pw, pill_h)
                    rl.draw_rectangle_rounded(pr, 0.35, 6, C((10, 14, 20), 0.78))
                    rl.draw_rectangle_rounded(pr, 0.35, 6, C(pcol, 0.14))
                    rl.draw_rectangle_rounded_lines_ex(pr, 0.35, 6, 1.0, C(pcol, 0.58))
                    pm = measure(f, lbl, pill_fs, 0.8)
                    text(f, lbl, pr.x + pr.width * 0.5, pr.y + (pr.height - pm.y) * 0.5,
                         pill_fs, C(pcol, 0.96), spacing=0.8, shadow=False, align="center")
                    px += pw + pill_gap_x
                py += pill_h + pill_gap_y

            # Row 3: Clean host address footer
            addr_str = f"{lobby.address}:{lobby.port}"
            addr_sz = fit_size(f, addr_str, max(9.5, 10.5 * sc), rect.width - pad_x * 2.0, 0.8)
            text(f, addr_str, rect.x + pad_x, rect.y + addr_y_off, addr_sz,
                 C(config.TEXT_FAINT, 0.90), spacing=0.8, shadow=False)

        # -- Right column: Name, Direct Address, Status ---------------------
        self.name_input.draw(f, right, top, rw)
        self.addr_input.draw(f, right, top + 98 * sc, rw)
        self.connect_btn.layout(right + rw, top + 208 * sc)
        self.connect_btn.draw(f)

        sy = top + 254 * sc
        st_card = rl.Rectangle(right, sy, rw, 148 * sc)
        st_acc = accent if (self.session is not None and self.session.state == "joined") else INLAY_BRASS
        draw_aero_panel(st_card, alpha=0.86, accent=st_acc, tint="wood", radius_px=12.0 * sc)
        pad = 18 * sc
        text(f, "STATUS", right + pad, sy + 16 * sc, 11 * sc, C(config.TEXT_DIM), spacing=1.5)
        if self.session is not None and self.session.state == "joined":
            is_red = getattr(self.session, "side", 1) == 0
            s_label = "RED" if is_red else "BLACK"
            s_col = config.RED_ACCENT if is_red else config.CYAN_ACCENT
            host_up = (self.session.host_name or "HOST").upper()
            tm_min = P.clean_timer_minutes(getattr(self.session, "timer_minutes", 0))
            tm_txt = f"TIMER: {P.format_timer_label(tm_min)}"
            tm_col = config.GOLD if tm_min > 0 else config.TEXT_DIM
            glow_text(f, f"JOINED {host_up}", right + pad, sy + 40 * sc, 16 * sc,
                      C(config.TEXT), C(s_col), spacing=1.2, align="left", strength=0.6)
            text(f, f"COMMANDING {s_label}", right + pad, sy + 68 * sc, 12 * sc, C(s_col), spacing=1.0)
            text(f, tm_txt, right + pad, sy + 92 * sc, 11.5 * sc, C(tm_col), spacing=1.0)
            text(f, "WAITING FOR HOST...", right + pad, sy + 114 * sc, 11 * sc, C(config.TEXT_FAINT), spacing=1.0)
        elif self.status:
            cy = sy + 44 * sc
            for ln in wrap_text(f, self.status, 12 * sc, rw - pad * 2, 1.0):
                text(f, ln, right + pad, cy, 12 * sc, C(self.status_color), spacing=1.0)
                cy += 20 * sc

        self.back_btn.draw(f)

        # Hover tooltips on top
        draw_tooltip_for(self.lan_help, sc)
        if self.name_input.help_badge is not None:
            draw_tooltip_for(self.name_input.help_badge, sc)
        if self.addr_input.help_badge is not None:
            draw_tooltip_for(self.addr_input.help_badge, sc)
