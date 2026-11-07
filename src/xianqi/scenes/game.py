"""Board phase: the 3D dual-plateau board, HUD and match flow for local and LAN play."""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl

from .. import config
from ..core.scene import Scene
from ..game import Kind, Move, MoveRecord, Side, Status
from ..net.link import MatchLink
from ..render import layout
from ..render.board_view import BoardView
from ..render.world import OrbitCamera, render_world, shadow_pass
from ..ui.widgets import C, TextButton, Toasts, glow_line, glow_text, text, ui_scale

RED_F = (1.0, 0.16, 0.29)
CYAN_F = (0.0, 0.9, 1.0)
GOLD_F = (1.0, 0.78, 0.36)


def side_color(side: Side):
    return config.RED_ACCENT if side is Side.RED else config.CYAN_ACCENT


class GameScene(Scene):
    def __init__(self, app, link: MatchLink) -> None:
        super().__init__(app)
        self.link = link
        self.view = BoardView()
        self.toasts = Toasts()
        self.selected: Optional[tuple] = None
        self.targets: list = []
        self.hover: Optional[tuple] = None
        self.peer_hover = None
        self.peer_selected = None
        self.overlay: Optional[str] = None     # None | "menu" | "over" | "peer_left"
        self.over_timer = 0.0
        self.notice = ""
        self.notice_t = 0.0
        self.rmb_drag = False
        self.auto_flip = not link.online      # hot-seat: camera follows the side to move

        local = link.local_sides
        self.view_side = Side.BLACK if local == frozenset({Side.BLACK}) else Side.RED
        self.camera = OrbitCamera(yaw=self._yaw_for(self.view_side), pitch=1.30, dist=24.0, fovy=40.0)
        self.camera.set_goal(pitch=1.0, dist=17.0)
        if link.online:
            mine = link.local_sides and next(iter(link.local_sides))
            self.view.markers.local_color = RED_F if mine is Side.RED else CYAN_F
            self.view.markers.peer_color = CYAN_F if mine is Side.RED else RED_F
        else:
            self.view.markers.local_color = GOLD_F

        self.resign_btn = TextButton("RESIGN", self.ask_resign, size=22)
        self.menu_btn = TextButton("MENU", self.open_menu, size=22, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT)
        self.overlay_btns: list[TextButton] = []

    # -- lifecycle ------------------------------------------------------------
    def enter(self) -> None:
        self.view.sync(self.link.match.board)
        self.toasts.push("BATTLE BEGINS", f"{self.link.names[Side.RED].upper()}  vs  {self.link.names[Side.BLACK].upper()}",
                         config.GOLD, 2.6)

    def exit(self) -> None:
        self.link.close()

    @staticmethod
    def _yaw_for(side: Side) -> float:
        return 0.0 if side is Side.RED else math.pi

    # -- helpers ------------------------------------------------------------
    @property
    def match(self):
        return self.link.match

    def _local_label(self, side: Side) -> str:
        if not self.link.online:
            return side.label
        return "YOU" if side in self.link.local_sides else "OPPONENT"

    def _clear_selection(self) -> None:
        self.selected = None
        self.targets = []

    def _say(self, s: str) -> None:
        self.notice, self.notice_t = s, 3.5

    def _select(self, sq) -> None:
        piece = self.match.board.get(*sq)
        if piece is None or not self.link.can_move(piece.side):
            self._clear_selection()
            return
        self.selected = sq
        self.targets = self.match.targets(*sq)

    # -- actions ------------------------------------------------------------
    def open_menu(self) -> None:
        if self.overlay is None:
            self.overlay = "menu"
            self._build_overlay()

    def ask_resign(self) -> None:
        if self.overlay is None and not self.match.over:
            self.overlay = "resign"
            self._build_overlay()

    def _do_resign(self) -> None:
        side = self.match.turn if not self.link.online else next(iter(self.link.local_sides))
        self.link.resign(side)
        self.overlay = None

    def _rematch(self) -> None:
        self.link.request_rematch()
        self._build_overlay()

    def _leave(self) -> None:
        self.app.go_menu()

    def _close_overlay(self) -> None:
        self.overlay = None

    def _build_overlay(self) -> None:
        o = self.overlay
        if o == "menu":
            leave_label = "FORFEIT & LEAVE" if self.link.online and not self.match.over else "LEAVE MATCH"
            self.overlay_btns = [TextButton("RESUME", self._close_overlay, size=32),
                                 TextButton(leave_label, self._leave, size=28, accent=config.CYAN_ACCENT)]
        elif o == "resign":
            self.overlay_btns = [TextButton("YES, RESIGN", self._do_resign, size=32),
                                 TextButton("KEEP FIGHTING", self._close_overlay, size=28, accent=config.CYAN_ACCENT)]
        elif o == "over":
            if not self.link.online:
                label, enabled = "REMATCH", True
            elif not self.link.peer_connected:
                label, enabled = "OPPONENT LEFT", False
            elif self.link.rematch_offered_by_peer:
                label, enabled = "ACCEPT REMATCH", True
            elif self.link.rematch_requested:
                label, enabled = "REMATCH REQUESTED…", False
            else:
                label, enabled = "REQUEST REMATCH", True
            self.overlay_btns = [TextButton(label, self._rematch, size=32, enabled=enabled),
                                 TextButton("MAIN MENU", self._leave, size=28, accent=config.CYAN_ACCENT)]
        elif o == "peer_left":
            self.overlay_btns = [TextButton("MAIN MENU", self._leave, size=32)]
        else:
            self.overlay_btns = []

    # -- link events ------------------------------------------------------------
    def _on_link_events(self) -> None:
        for ev in self.link.poll():
            k = ev.kind
            if k == "move":
                self.view.play(ev.record)
                self._clear_selection() if self.selected and self.match.board.get(*self.selected) is None else None
                if self.selected:
                    self._select(self.selected)
            elif k in ("resync", "new_game"):
                self.view.sync(self.match.board)
                self._clear_selection()
                self.over_timer = 0.0
                if k == "new_game":
                    self.overlay = None
                    self.toasts.push("NEW BATTLE", "the board is reset", config.GOLD)
                    if self.auto_flip:
                        self._face(Side.RED)
            elif k == "hover":
                self.peer_selected = ev.data.get("sel")
                self.peer_hover = ev.data.get("cur")
            elif k == "peer_left":
                self.peer_hover = self.peer_selected = None
                if self.match.over:
                    self._build_overlay()
                else:
                    self.overlay = "peer_left"
                    self._build_overlay()
                self._say(ev.data.get("reason", "opponent left"))
            elif k == "rematch_offer":
                self.toasts.push("REMATCH?", f"{self.link.names[next(iter(self.link.local_sides)).opponent]} wants another battle",
                                 config.CYAN_ACCENT)
                if self.overlay == "over":
                    self._build_overlay()
            elif k == "resigned":
                side = ev.data["side"]
                self.toasts.push(f"{side.label} RESIGNS", "", side_color(side))
            elif k == "notice":
                self._say(ev.data.get("text", ""))

    def _on_view_events(self, events) -> None:
        for kind, rec in events:
            if kind == "impact":
                self.camera.add_shake(0.18 if not rec.flying_general else 0.35)
                if rec.flying_general:
                    self.toasts.push("FLYING GENERAL DUEL", rec.arena.title if rec.arena else "", config.RED_ACCENT)
                elif rec.arena is not None and rec.captured is not None:
                    self.toasts.push(f"{rec.piece.glyph}  ×  {rec.captured.glyph}", rec.arena.title,
                                     side_color(rec.piece.side), 1.8)
            elif kind == "promoted":
                self.toasts.push("PROMOTED TO QUEEN", "王 / 后  ·  Ignited Valkyrie", config.GOLD)
            elif kind == "landed":
                if rec.gives_check and not self.match.over:
                    self.toasts.push("CHECK", f"{rec.piece.side.opponent.label} GENERAL THREATENED", config.RED_ACCENT, 1.6)
                if self.auto_flip and not self.match.over and rec.ply == self.match.ply - 1:
                    self._face(self.match.turn)

    def _face(self, side: Side) -> None:
        self.view_side = side
        self.camera.set_goal(yaw=self._yaw_for(side))

    # -- update -----------------------------------------------------------------
    def update(self, dt: float) -> None:
        self._on_link_events()
        self._on_view_events(self.view.update(dt))
        self.camera.update(dt)
        self.toasts.update(dt)
        self.notice_t = max(0.0, self.notice_t - dt)

        if self.match.over and self.overlay in (None, "menu", "resign") and not self.view.busy:
            self.over_timer += dt
            if self.over_timer > 0.9:
                self.overlay = "over"
                self._build_overlay()
                self._clear_selection()

        mouse = rl.get_mouse_position()
        clicked = rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
        font = self.app.font
        if self.app.scenes.transitioning:
            return

        if self.overlay is not None:
            w, h = rl.get_screen_width(), rl.get_screen_height()
            sc = ui_scale()
            for i, b in enumerate(self.overlay_btns):
                b.layout(w / 2, h * 0.58 + i * 70 * sc)
                b.update(font, dt, mouse, clicked)
            if rl.is_key_pressed(rl.KEY_ESCAPE) and self.overlay in ("menu", "resign"):
                self.overlay = None
            self.hover = None
        else:
            w, h = rl.get_screen_width(), rl.get_screen_height()
            sc = ui_scale()
            self.resign_btn.enabled = not self.match.over
            self.resign_btn.layout(w - 230 * sc, h - 48 * sc)
            self.menu_btn.layout(w - 90 * sc, h - 48 * sc)
            ui_hit = self.resign_btn.update(font, dt, mouse, clicked) or self.menu_btn.update(font, dt, mouse, clicked)
            over_ui = self.resign_btn.hovered or self.menu_btn.hovered
            self.hover = None if over_ui else self.view.pick(self.camera, mouse)
            if clicked and not ui_hit and not over_ui:
                self._click(self.hover)
            if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_RIGHT):
                self._clear_selection() if not self.rmb_drag else None
            if rl.is_mouse_button_down(rl.MOUSE_BUTTON_RIGHT):
                d = rl.get_mouse_delta()
                if abs(d.x) + abs(d.y) > 0:
                    self.camera.orbit(-d.x * 0.006, d.y * 0.004)
            wheel = rl.get_mouse_wheel_move()
            if wheel:
                self.camera.zoom(wheel)
            if rl.is_key_pressed(rl.KEY_V):
                self.auto_flip = False
                self._face(self.view_side.opponent)
            if rl.is_key_pressed(rl.KEY_R):
                self.camera.set_goal(yaw=self._yaw_for(self.view_side), pitch=1.0, dist=17.0)
            if rl.is_key_pressed(rl.KEY_ESCAPE):
                if self.selected:
                    self._clear_selection()
                else:
                    self.open_menu()
        self._update_markers()
        self.link.send_hover(self.selected, self.hover)

    def _click(self, sq) -> None:
        if sq is None:
            self._clear_selection()
            return
        if self.selected and sq in self.targets:
            move = Move(self.selected[0], self.selected[1], sq[0], sq[1])
            self._clear_selection()
            if self.link.submit_move(move) is None:
                self._say("That move is not allowed")
            return
        piece = self.match.board.get(*sq)
        if piece is not None and self.link.can_move(piece.side):
            if self.selected == sq:
                self._clear_selection()
            else:
                self._select(sq)
        else:
            self._clear_selection()
            if piece is not None and not self.match.over:
                if self.link.online and piece.side not in self.link.local_sides:
                    self._say("That piece belongs to your opponent")
                elif piece.side is not self.match.turn:
                    self._say(f"It is {self.match.turn.label}'s turn")

    def _update_markers(self) -> None:
        mk = self.view.markers
        board = self.match.board
        mk.hover = self.hover
        mk.selected = self.selected
        mk.moves = [t for t in self.targets if board.get(*t) is None]
        mk.captures = [t for t in self.targets if board.get(*t) is not None]
        last = self.match.history[-1] if self.match.history else None
        mk.last_move = (last.move.src, last.move.dst) if last else None
        turn = self.match.turn
        mk.check = None
        mk.duel_target = None
        if not self.match.over and not self.view.busy:
            if self.match.in_check(turn):
                mk.check = board.find_general(turn)
            if self.link.can_move(turn):
                mk.duel_target = self.match.duel_target(turn)
        mk.peer_hover = self.peer_hover
        mk.peer_selected = self.peer_selected

    # -- drawing ----------------------------------------------------------------
    def prepare_world(self) -> None:
        self.app.assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        shadow_pass(self.app.assets, [self.view])

    def draw_world(self) -> None:
        render_world(self.app.assets, self.camera, self.app.time, [self.view])

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        m = self.match
        rl.draw_rectangle_gradient_v(0, 0, w, int(150 * sc), rl.Color(3, 3, 5, 150), rl.Color(3, 3, 5, 0))

        # Players (top-left)
        y = 22 * sc
        for side in (Side.RED, Side.BLACK):
            active = m.turn is side and not m.over
            col = side_color(side)
            glyph = "帥" if side is Side.RED else "將"
            if active:
                glow_text(f, glyph, 40 * sc, y - 4 * sc, 34 * sc, C(col), C(col), align="center", strength=0.8)
            else:
                text(f, glyph, 40 * sc, y - 4 * sc, 34 * sc, C(col, 0.45), align="center")
            name = self.link.names.get(side, side.label)
            tag = f"  ({self._local_label(side).lower()})" if self.link.online else ""
            text(f, f"{name.upper()}{tag}", 70 * sc, y, 22 * sc, C(config.TEXT) if active else C(config.TEXT_DIM), spacing=2)
            y += 46 * sc

        # Turn banner (top-centre)
        if not m.over:
            if self.link.online:
                mine = m.turn in self.link.local_sides
                banner = "YOUR MOVE" if mine else "OPPONENT'S MOVE"
            else:
                banner = f"{m.turn.label} TO MOVE"
            glow_text(f, banner, w / 2, 20 * sc, 34 * sc, C(config.TEXT), C(side_color(m.turn)), spacing=6, strength=0.7)
            sub = f"MOVE {m.ply // 2 + 1}"
            if m.in_check(m.turn):
                sub += "   ·   CHECK"
            text(f, sub, w / 2, 64 * sc, 15 * sc, C(config.TEXT_DIM), spacing=4, align="center")

        # Connection (top-right)
        status = self.link.status_text
        text(f, status, w - 24 * sc, 24 * sc, 16 * sc,
             C(config.CYAN_ACCENT) if self.link.peer_connected else C(config.RED_ACCENT), spacing=3, align="right")

        # Move log (right)
        text(f, "BATTLE LOG", w - 24 * sc, 70 * sc, 14 * sc, C(config.TEXT_FAINT), spacing=4, align="right")
        hist = m.history[-16:]
        base = len(m.history) - len(hist)
        ly = 96 * sc
        for i, rec in enumerate(hist):
            n = base + i
            prefix = f"{n // 2 + 1}." if n % 2 == 0 else "   "
            fade = 0.45 + 0.55 * (i + 1) / len(hist)
            text(f, f"{prefix} {rec.notation}", w - 24 * sc, ly, 17 * sc, C(side_color(rec.piece.side), fade),
                 align="right", shadow=False)
            ly += 22 * sc

        # Captured pieces (bottom-left): what each side has taken
        by = h - 90 * sc
        for side in (Side.RED, Side.BLACK):
            taken = [r.captured for r in m.history if r.captured is not None and r.piece.side is side]
            text(f, f"{side.label} TOOK", 24 * sc, by, 13 * sc, C(config.TEXT_FAINT), spacing=3)
            gx = 150 * sc
            for p in taken[-14:]:
                text(f, p.glyph, gx, by - 6 * sc, 24 * sc, C(side_color(p.side), 0.9))
                gx += 26 * sc
            by += 34 * sc

        # Controls hint + notice (bottom-centre)
        if self.notice_t > 0:
            text(f, self.notice, w / 2, h - 96 * sc, 20 * sc, C(config.GOLD, min(1.0, self.notice_t)), align="center")
        text(f, "LMB select / move   ·   RMB drag orbit   ·   WHEEL zoom   ·   V flip   ·   R reset   ·   ESC menu",
             w / 2, h - 34 * sc, 13 * sc, C(config.TEXT_FAINT), spacing=2, align="center")

        if self.overlay is None:
            self.resign_btn.draw(f)
            self.menu_btn.draw(f)

        self.toasts.draw(f, w / 2, h * 0.36)

        if self.overlay is not None:
            self._draw_overlay(f, w, h, sc)

    def _draw_overlay(self, f, w, h, sc) -> None:
        rl.draw_rectangle(0, 0, w, h, rl.Color(3, 3, 5, 170))
        m = self.match
        if self.overlay == "over":
            winner = m.winner()
            if winner is None:
                title, col = "DRAW", config.GOLD
            elif self.link.online:
                title = "VICTORY" if winner in self.link.local_sides else "DEFEAT"
                col = side_color(winner)
            else:
                title, col = f"{winner.label} VICTORY", side_color(winner)
            glow_text(f, title, w / 2, h * 0.30, 96 * sc, C(config.TEXT), C(col), spacing=10)
            sub = m.end_reason.upper()
            if winner is not None:
                sub = f"{self.link.names.get(winner, winner.label).upper()} WINS   ·   {sub}"
            text(f, sub, w / 2, h * 0.30 + 120 * sc, 20 * sc, C(config.TEXT_DIM), spacing=4, align="center")
            text(f, f"{m.ply} MOVES PLAYED", w / 2, h * 0.30 + 152 * sc, 15 * sc, C(config.TEXT_FAINT), spacing=4,
                 align="center")
        elif self.overlay == "peer_left":
            glow_text(f, "OPPONENT DISCONNECTED", w / 2, h * 0.34, 60 * sc, C(config.TEXT), C(config.RED_ACCENT), spacing=6)
            text(f, self.link.peer_left_reason if hasattr(self.link, "peer_left_reason") else "", w / 2,
                 h * 0.34 + 84 * sc, 20 * sc, C(config.TEXT_DIM), align="center")
        elif self.overlay == "resign":
            glow_text(f, "RESIGN THE BATTLE?", w / 2, h * 0.36, 60 * sc, C(config.TEXT), C(config.RED_ACCENT), spacing=6)
        else:
            glow_text(f, "PAUSED", w / 2, h * 0.36, 72 * sc, C(config.TEXT), C(config.CYAN_ACCENT), spacing=10)
            if self.link.online:
                text(f, "The match continues while this menu is open.", w / 2, h * 0.36 + 92 * sc, 18 * sc,
                     C(config.TEXT_DIM), align="center")
        glow_line(w / 2, h * 0.52, 420 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.6)
        for b in self.overlay_btns:
            b.draw(f)
