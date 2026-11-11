"""RULES & TUTORIAL: paged guide with live rules-engine move diagrams."""

from __future__ import annotations

import pyray as rl

from .. import config
from ..game import Board, Kind, Piece, Side, rules
from ..game.kits import KITS, MOVE_RULES
from ..game.pieces import GLYPHS, NAMES
from ..ui.miniboard import board_height, draw_mini_board
from ..ui.widgets import C, TextButton, button_scale, glow_text, measure, text, ui_scale
from .backdrop import BackdropScene

EMPTY = "9/9/9/9/9/9/9/9/9/9 r"


def _board(*pieces) -> Board:
    b = Board.from_fen(EMPTY)
    for x, y, ch in pieces:
        b.set(x, y, Piece.from_fen(ch))
    return b


def _demo(kind: Kind):
    """(board, focus square) demonstrating a piece's movement incl. blockers."""
    if kind is Kind.GENERAL:
        b = _board((4, 4, "K"), (4, 9, "k"), (2, 7, "p"))
        return b, (4, 4)
    if kind is Kind.ADVISOR:
        return _board((2, 5, "A"), (3, 6, "p")), (2, 5)
    if kind is Kind.ELEPHANT:
        return _board((4, 4, "B"), (5, 3, "P"), (2, 6, "n")), (4, 4)
    if kind is Kind.HORSE:
        return _board((4, 5, "N"), (4, 6, "P"), (2, 6, "c")), (4, 5)
    if kind is Kind.CHARIOT:
        return _board((1, 3, "R"), (1, 7, "n"), (5, 3, "P")), (1, 3)
    if kind is Kind.CANNON:
        return _board((1, 2, "C"), (1, 6, "P"), (1, 9, "r"), (4, 2, "p"), (7, 2, "n")), (1, 2)
    if kind is Kind.SOLDIER:
        return _board((2, 3, "P"), (6, 6, "P"), (7, 6, "p")), (6, 6)
    return _board((4, 5, "Q"), (6, 7, "p"), (4, 8, "P")), (4, 5)


def _intro_page():
    return ("THE BATTLEFIELD", "Two floating plateaus · one dark river", [
        "XIANQI: CHAOS is Chinese Chess fought on two wooden plateaus adrift on a black river. "
        "Red (帥) moves first and holds the near plateau; Black (將) holds the far one.",
        "The board is 9 files by 10 ranks. Pieces stand on the intersections. The river 楚河 · 漢界 "
        "separates the territories between ranks 4 and 5.",
        "This is a two-player LAN game: one player hosts with START LOBBY, the other joins with JOIN LOBBY. "
        "WIN by capturing the enemy General. Generals are unbounded in CHAOS, so there is no palace to hide in "
        "- a General left exposed can simply be taken. Facing Generals are legal, but deadly.",
        "CONTROLS: click a piece to select it, then click a glowing marker to move - or drag the piece and "
        "release it; it takes the legal move nearest to where you let go. Right-drag orbits the camera, the wheel "
        "zooms, V flips the view, R resets it, Esc opens the match menu.",
    ], None)


def _sea_page():
    return ("OVERBOARD", "Precise drops · cast off the board · battlefields", [
        "DRAG & DROP: hold a piece and drag it. A spinning reticle shows exactly where it will land. Let go "
        "close to a legal move and it moves; let go anywhere else on the board - or back on its own square - and "
        "it simply returns. No turn is spent.",
        "Release a dragged piece OUTSIDE the chessboard - or, with a piece selected, click outside it - and that "
        "piece is cast overboard. It is gone for good and it costs your turn. The General too: lose it and you "
        "lose the battle. The river between the plateaus counts as part of the board.",
        "BATTLEFIELDS: the host picks SEA, SKY or LAVA in START LOBBY. Overboard pieces splash and sink in the "
        "sea, plunge through a burst of clouds in the sky, or flare red-hot, spark and smoke in the lava.",
        "Splinters of defeated pieces that land on the plateaus stay there for the whole round.",
    ], None)


def _piece_page(kind: Kind):
    kit = KITS[kind]
    red, black = GLYPHS[kind]
    body = [MOVE_RULES[kind],
            f"AVATAR · {kit.avatar.upper()}  —  {kit.weapon}: {kit.weapon_desc}",
            f"HP {kit.hp}   ·   BLOCK {kit.block}   ·   AIR HOVER {kit.hover:.1f}s   ·   ULT {kit.ult_cost} PTS",
            f"{kit.launch}",
            f"GROUND: {kit.ground_attack}   ·   AIR: {kit.air_attack} ({kit.air_damage}) — {kit.air_effect}"]
    return (f"{NAMES[kind].upper()}   {red} / {black}", "Movement · combat kit", body, kind)


def _duel_page():
    b = _board((4, 1, "K"), (4, 8, "k"))
    return ("FLYING GENERAL DUEL", "Section 8.2 · targeted duel hint", [
        "When the two Generals face each other on one file with nothing in between, the duel does NOT trigger "
        "on its own.",
        "Instead the enemy General is encircled by a pulsing red target ring. The side to move may then fly its "
        "General straight down the open column to capture - an instant arena duel.",
        "Block the file with any piece to deny the duel, or open it deliberately to threaten one.",
    ], ("duel", b))


def _arena_page():
    return ("BATTLE ARENAS", "Every capture is a battle - the square decides where", [
        "IMPERIAL PALACE ARENA (gold) - the two Nine-Palaces, files d-f, ranks 0-2 and 7-9. Throne hall with "
        "destructible pillars and wall-pin damage.",
        "RIVERSIDE ARENA (cyan) - ranks 3-6 beside the river. Shallow water slows movement 15% and lengthens "
        "knockback slides.",
        "BATTLE-SCARRED LAND ARENA (umber) - all other squares. A wide-open 32 m fortress plateau where heavy "
        "slams crack the earth.",
        "The arena for each capture is announced on the board as the pieces clash.",
    ], ("arenas", None))


def _lan_page():
    return ("LAN MULTIPLAYER", "Host · discover · battle", [
        "START LOBBY opens a lobby on your machine (you play Red) and broadcasts it to your local network.",
        "JOIN LOBBY lists every lobby found on the LAN - click one to join as Black. If broadcasts are blocked, "
        f"type the host's address (shown in their lobby) into Direct address. Game port {config.GAME_PORT}/UDP, "
        f"discovery {config.DISCOVERY_PORT}/UDP.",
        "The host is the authority: every move is validated by the host's rules engine. Your moves appear "
        "instantly and are rolled back only if the host rejects them. You can see your opponent's cursor "
        "and selection live on the board.",
        "After a match either player may request a rematch; the other accepts to reset the board.",
    ], None)


PAGES = [_intro_page()] + [_piece_page(k) for k in (Kind.GENERAL, Kind.ADVISOR, Kind.ELEPHANT, Kind.HORSE,
                                                      Kind.CHARIOT, Kind.CANNON, Kind.SOLDIER, Kind.QUEEN)] \
        + [_sea_page(), _duel_page(), _arena_page(), _lan_page()]


def _wrap(font, para: str, size: float, width: float) -> list[str]:
    """Greedy word wrap by measured width (CJK runs are drawn larger than Latin)."""
    out, cur = [], ""
    for word in para.split(" "):
        trial = word if not cur else cur + " " + word
        if cur and measure(font, trial, size, 1.0).x > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        out.append(cur)
    return out


class RulesScene(BackdropScene):
    def __init__(self, app, page: int = 0) -> None:
        super().__init__(app)
        self.dim = 0.55
        self.page = page
        self.prev_btn = TextButton("‹ PREV", lambda: self.turn(-1), size=26)
        self.next_btn = TextButton("NEXT ›", lambda: self.turn(1), size=26)
        self.back_btn = TextButton("BACK", self.back, size=26)
        self.fade = 1.0
        self.scroll = 0.0              # body scroll offset in px (21.3)
        self._scroll_max = 0.0
        self._bar = None               # (track rect, thumb rect) for dragging
        self._drag = None              # mouse y offset inside the thumb while dragging

    def turn(self, d: int) -> None:
        self.page = (self.page + d) % len(PAGES)
        self.fade = 0.0
        self.scroll = 0.0

    def back(self) -> None:
        self.app.go_menu()

    def update(self, dt: float) -> None:
        super().update(dt)
        self.fade = min(1.0, self.fade + dt * 4.0)
        w, h = rl.get_screen_width(), rl.get_screen_height()
        bsc = button_scale()
        by = h * 0.92
        btn_spacing = min(220.0 * bsc, w * 0.32)
        self.prev_btn.layout(w / 2 - btn_spacing, by)
        self.next_btn.layout(w / 2, by)
        self.back_btn.layout(w / 2 + btn_spacing, by)
        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()
        for b in (self.prev_btn, self.next_btn, self.back_btn):
            b.update(self.app.font, dt, mouse, clicked)
        if rl.is_key_pressed(rl.KEY_RIGHT):
            self.turn(1)
        if rl.is_key_pressed(rl.KEY_LEFT):
            self.turn(-1)
        if rl.is_key_pressed(rl.KEY_ESCAPE):
            self.back()
        # Scroll long descriptions: wheel, arrow keys, or drag the scrollbar thumb.
        step = 40 * ui_scale()
        self.scroll -= rl.get_mouse_wheel_move() * step * 1.5
        if rl.is_key_down(rl.KEY_DOWN):
            self.scroll += step * dt * 12
        if rl.is_key_down(rl.KEY_UP):
            self.scroll -= step * dt * 12
        if self._bar is not None:
            track, thumb = self._bar
            if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT):
                if rl.check_collision_point_rec(mouse, thumb):
                    self._drag = mouse.y - thumb.y
                elif rl.check_collision_point_rec(mouse, rl.Rectangle(track.x - 8, track.y, track.width + 16, track.height)):
                    self._drag = thumb.height / 2
            if self._drag is not None and rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
                span = max(1.0, track.height - thumb.height)
                self.scroll = (mouse.y - self._drag - track.y) / span * self._scroll_max
        if not rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
            self._drag = None
        self.scroll = max(0.0, min(self._scroll_max, self.scroll))

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        title, sub, body, diagram = PAGES[self.page]
        a = self.fade
        text(f, "RULES & TUTORIAL", w / 2, h * 0.035, 16 * sc, C(config.TEXT_DIM), spacing=2, align="center")
        has_diagram = diagram is not None
        left = w * 0.08 if has_diagram else w / 2 - 430 * sc
        width = (w * 0.50) if has_diagram else 860 * sc
        glow_text(f, title, left, h * 0.08, 32 * sc, C(config.TEXT, a), C(config.RED_ACCENT), spacing=2, align="left",
                  strength=a)
        text(f, sub.upper(), left, h * 0.08 + 46 * sc, 16 * sc, C(config.CYAN_ACCENT, a), spacing=2)

        # Body: larger text (21.3), wrapped by measured width, scrolled inside a clip
        # rectangle with a scrollbar when it doesn't fit.
        top = h * 0.08 + 84 * sc
        bottom = h * 0.83
        size = 16 * sc
        lh = size * 1.6
        bar_w = 6 * sc
        lines = []
        for para in body:
            lines += [(ln, False) for ln in _wrap(f, para, size, width - bar_w * 4)]
            lines.append(("", True))
        total = sum(size * 0.7 if gap else lh for _, gap in lines)
        view = bottom - top
        self._scroll_max = max(0.0, total - view)
        self.scroll = max(0.0, min(self._scroll_max, self.scroll))
        rl.begin_scissor_mode(int(left - 12 * sc), int(top - 4 * sc), int(width + 24 * sc), int(view + 8 * sc))
        y = top - self.scroll
        for ln, gap in lines:
            if gap:
                y += size * 0.7
                continue
            if top - lh < y < bottom + lh:
                text(f, ln, left, y, size, C(config.TEXT, a))
            y += lh
        rl.end_scissor_mode()
        if self._scroll_max > 0.5:
            track = rl.Rectangle(left + width - bar_w, top, bar_w, view)
            th = max(36 * sc, view * view / total)
            ty = top + (view - th) * (self.scroll / self._scroll_max)
            thumb = rl.Rectangle(track.x - 2 * sc, ty, bar_w + 4 * sc, th)
            self._bar = (track, thumb)
            rl.draw_rectangle_rounded(track, 1.0, 6, C(config.TEXT_FAINT, 0.35 * a))
            hot = self._drag is not None or rl.check_collision_point_rec(rl.get_mouse_position(), thumb)
            rl.draw_rectangle_rounded(thumb, 1.0, 6, C(config.GOLD if hot else config.TEXT_DIM, 0.9 * a))
            if self.scroll < self._scroll_max - 1:      # more below: soft hint
                text(f, "SCROLL ↓", left + width - bar_w, bottom + 6 * sc, 10 * sc, C(config.TEXT_DIM, 0.7 * a),
                     align="right")
        else:
            self._bar = None

        if has_diagram:
            bw = min(w * 0.30, (h * 0.72) / board_height(1.0))
            rect = rl.Rectangle(w * 0.64, h * 0.12, bw, board_height(bw))
            if isinstance(diagram, Kind):
                board, focus = _demo(diagram)
                targets = rules.piece_targets(board, *focus)
                moves = [t for t in targets if board.get(*t) is None]
                caps = [t for t in targets if board.get(*t) is not None]
                draw_mini_board(f, rect, board, moves, caps, focus=focus, alpha=a)
            elif diagram[0] == "duel":
                board = diagram[1]
                moves = [t for t in rules.piece_targets(board, 4, 1) if board.get(*t) is None]
                draw_mini_board(f, rect, board, moves, [(4, 8)], focus=(4, 1), alpha=a)
                p1 = rl.Vector2(rect.x + rect.width / 2, rect.y + rect.height * 0.2)
                rl.draw_line_ex(p1, rl.Vector2(p1.x, rect.y + rect.height * 0.85), 3, C(config.RED_ACCENT, 0.5 * a))
            else:
                draw_mini_board(f, rect, None, arena_map=True, alpha=a)

        text(f, f"{self.page + 1} / {len(PAGES)}", w / 2, h * 0.865, 14 * sc, C(config.TEXT_DIM), spacing=2,
             align="center")
        bsc = button_scale()
        by = h * 0.92
        btn_spacing = min(220.0 * bsc, w * 0.32)
        self.prev_btn.layout(w / 2 - btn_spacing, by)
        self.next_btn.layout(w / 2, by)
        self.back_btn.layout(w / 2 + btn_spacing, by)
        for b in (self.prev_btn, self.next_btn, self.back_btn):
            b.draw(f)
