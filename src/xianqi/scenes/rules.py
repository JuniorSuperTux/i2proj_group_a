"""RULES & TUTORIAL: paged guide with live move diagrams and 3D skill showcases."""

from __future__ import annotations

from typing import Optional

import pyray as rl

from .. import config
from ..battle import data
from ..combat.fighter import State
from ..game import Board, Kind, Piece, rules
from ..game.kits import KITS
from ..game.pieces import GLYPHS, NAMES
from ..render.characters import CombatAssets
from ..ui.miniboard import board_height, draw_mini_board
from ..ui.skill_showcase import SHOWCASE_META, WAIT_AFTER_ROUND, ShowcaseManager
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


def _wrap(font, para: str, size: float, width: float) -> list[str]:
    """Greedy word wrap by measured width."""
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


# -----------------------------------------------------------------------------
# Static Content Pages (Intro, Sea, Duel, Arenas, LAN)
# -----------------------------------------------------------------------------

def _intro_page():
    return ("THE BATTLEFIELD", "Two floating plateaus - one dark river", [
        "XIANQI: CHAOS is Chinese Chess fought on two wooden plateaus adrift on a black river. "
        "Red (帥) moves first and holds the near plateau; Black (將) holds the far one.",
        "The board is 9 files by 10 ranks. Pieces stand on the intersections. The river 楚河 / 漢界 "
        "separates the territories between ranks 4 and 5.",
        "This is a two-player LAN game: one player hosts with START LOBBY, the other joins with JOIN LOBBY. "
        "WIN by capturing the enemy General. Generals are unbounded in CHAOS, so there is no palace to hide in "
        "- a General left exposed can simply be taken. Facing Generals are legal, but deadly.",
        "CONTROLS: click a piece to select it, then click a glowing marker to move - or drag the piece and "
        "release it; it takes the legal move nearest to where you let go. Right-drag orbits the camera, the wheel "
        "zooms, V flips the view, R resets it, Esc opens the match menu.",
    ], None)


def _sea_page():
    return ("OVERBOARD", "Precise drops - cast off the board - battlefields", [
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


def _duel_page():
    b = _board((4, 1, "K"), (4, 8, "k"))
    return ("FLYING GENERAL DUEL", "Section 8.2 - targeted duel hint", [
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
    return ("LAN MULTIPLAYER", "Host - discover - battle", [
        "START LOBBY opens a lobby on your machine (you play Red) and broadcasts it to your local network.",
        "JOIN LOBBY lists every lobby found on the LAN - click one to join as Black. If broadcasts are blocked, "
        f"type the host's address (shown in their lobby) into Direct address. Game port {config.GAME_PORT}/UDP, "
        f"discovery {config.DISCOVERY_PORT}/UDP.",
        "The host is the authority: every move is validated by the host's rules engine. Your moves appear "
        "instantly and are rolled back only if the host rejects them. You can see your opponent's cursor "
        "and selection live on the board.",
        "After a match either player may request a rematch; the other accepts to reset the board.",
    ], None)


# -----------------------------------------------------------------------------
# Complete Master Page List (Overview + 3D Skill Showcase for each piece)
# -----------------------------------------------------------------------------

PIECES_ORDER = [
    Kind.GENERAL,
    Kind.ADVISOR,
    Kind.ELEPHANT,
    Kind.HORSE,
    Kind.CHARIOT,
    Kind.CANNON,
    Kind.SOLDIER,
    Kind.QUEEN,
]

PAGES: list[tuple] = [("intro", _intro_page())]
for _k in PIECES_ORDER:
    PAGES.append(("piece_overview", _k))
    PAGES.append(("piece_showcase", _k))
PAGES.extend([
    ("sea", _sea_page()),
    ("duel", _duel_page()),
    ("arenas", _arena_page()),
    ("lan", _lan_page()),
])


# -----------------------------------------------------------------------------
# RulesScene Main Controller
# -----------------------------------------------------------------------------

class RulesScene(BackdropScene):
    def __init__(self, app, page: int = 0) -> None:
        super().__init__(app)
        self.dim = 0.58
        self.page = page % len(PAGES)
        self.prev_btn = TextButton("‹ PREV", lambda: self.turn(-1), size=26)
        self.next_btn = TextButton("NEXT ›", lambda: self.turn(1), size=26)
        self.back_btn = TextButton("BACK", self.back, size=26)
        self.fade = 1.0
        self.scroll = 0.0
        self._scroll_max = 0.0
        self._bar = None
        self._drag = None
        self.combat_assets: Optional[CombatAssets] = None
        self.showcase = ShowcaseManager()

    def get_combat_assets(self) -> CombatAssets:
        if self.combat_assets is None:
            self.combat_assets = CombatAssets(self.app.assets)
        return self.combat_assets

    def turn(self, d: int) -> None:
        self.page = (self.page + d) % len(PAGES)
        self.fade = 0.0
        self.scroll = 0.0
        self._sync_page()

    def _sync_page(self) -> None:
        p_type = PAGES[self.page][0]
        if p_type == "piece_showcase":
            kind = PAGES[self.page][1]
            ca = self.get_combat_assets()
            self.showcase.ensure_kind(kind, self.app.assets, ca)

    def enter(self) -> None:
        super().enter()
        self._sync_page()

    def exit(self) -> None:
        super().exit()
        self.showcase.unload()
        if self.combat_assets is not None:
            self.combat_assets.unload()
            self.combat_assets = None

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

        p_type = PAGES[self.page][0]
        if p_type == "piece_showcase":
            ca = self.get_combat_assets()
            kind = PAGES[self.page][1]
            self.showcase.ensure_kind(kind, self.app.assets, ca)
            self.showcase.update(dt)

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

        # Scroll long text on info pages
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

    def _showcase_panel_metrics(self) -> tuple[float, float, float, float, float, float]:
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        margin = max(14.0, w * 0.035)
        gap = max(8.0, 12.0 * sc)
        pw = (w - 2.0 * margin - 2.0 * gap) / 3.0
        py = h * 0.125
        p_bottom = h * 0.845
        ph = p_bottom - py
        head_h = 44.0 * sc
        foot_h = 78.0 * sc
        vh = max(120.0, ph - head_h - foot_h - 12.0 * sc)
        return margin, gap, pw, py, head_h, vh

    def prepare_world(self) -> None:
        super().prepare_world()
        p_type = PAGES[self.page][0]
        if p_type == "piece_showcase":
            kind = PAGES[self.page][1]
            ca = self.get_combat_assets()
            self.showcase.ensure_kind(kind, self.app.assets, ca)
            _margin, _gap, pw, _py, _head_h, vh = self._showcase_panel_metrics()
            self.showcase.render_3d(self.app.assets, self.app.time, int(pw), int(vh))

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        bsc = button_scale()
        a = self.fade

        page_entry = PAGES[self.page]
        p_type = page_entry[0]

        text(f, "RULES & TUTORIAL", w / 2, h * 0.032, 15 * sc, C(config.TEXT_DIM), spacing=2, align="center")

        if p_type in ("intro", "sea", "duel", "arenas", "lan"):
            self._draw_info_page(page_entry[1], a)
        elif p_type == "piece_overview":
            self._draw_piece_overview(page_entry[1], a)
        elif p_type == "piece_showcase":
            self._draw_piece_showcase(page_entry[1], a)

        # Footer page counter & navigation buttons
        text(f, f"{self.page + 1} / {len(PAGES)}", w / 2, h * 0.865, 14 * sc, C(config.TEXT_DIM), spacing=2,
             align="center")
        by = h * 0.92
        btn_spacing = min(220.0 * bsc, w * 0.32)
        self.prev_btn.layout(w / 2 - btn_spacing, by)
        self.next_btn.layout(w / 2, by)
        self.back_btn.layout(w / 2 + btn_spacing, by)
        for b in (self.prev_btn, self.next_btn, self.back_btn):
            b.draw(f)

    # -------------------------------------------------------------------------
    # 1. Standard Info Pages (Intro, Sea, Duel, Arenas, LAN)
    # -------------------------------------------------------------------------
    def _draw_info_page(self, data_tuple, a: float) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        title, sub, body, diagram = data_tuple
        has_diagram = diagram is not None
        left = w * 0.06 if has_diagram else max(w * 0.06, w / 2 - 430 * sc)
        width = (w * 0.52) if has_diagram else min(w * 0.88, 860 * sc)

        glow_text(f, title, left, h * 0.075, 28 * sc, C(config.TEXT, a), C(config.RED_ACCENT), spacing=2, align="left",
                  strength=a)
        text(f, sub.upper(), left, h * 0.075 + 42 * sc, 13 * sc, C(config.CYAN_ACCENT, a), spacing=2)

        top = h * 0.075 + 76 * sc
        bottom = h * 0.83
        size = 15 * sc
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
        else:
            self._bar = None

        if has_diagram:
            bw = min(w * 0.32, (h * 0.70) / board_height(1.0))
            rect = rl.Rectangle(w * 0.63, h * 0.12, bw, board_height(bw))
            if diagram[0] == "duel":
                board = diagram[1]
                moves = [t for t in rules.piece_targets(board, 4, 1) if board.get(*t) is None]
                draw_mini_board(f, rect, board, moves, [(4, 8)], focus=(4, 1), alpha=a)
                p1 = rl.Vector2(rect.x + rect.width / 2, rect.y + rect.height * 0.2)
                rl.draw_line_ex(p1, rl.Vector2(p1.x, rect.y + rect.height * 0.85), 3, C(config.RED_ACCENT, 0.5 * a))
            else:
                draw_mini_board(f, rect, None, arena_map=True, alpha=a)

    # -------------------------------------------------------------------------
    # 2. Piece Overview Page: Stats Bar Graph + Skills Table + Movement Board
    #    (Requirement 1: no text describing movement; Requirement 2: graph/table)
    # -------------------------------------------------------------------------
    def _draw_piece_overview(self, kind: Kind, a: float) -> None:
        self._bar = None
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        kit = KITS[kind]
        st = data.stats(kind)
        dkit = data.KIT[kind]
        red_g, black_g = GLYPHS[kind]

        margin = max(16.0, w * 0.04)
        avail_w = w - 2.0 * margin

        # Right-side mini board dimensions
        bw = min(avail_w * 0.34, (h * 0.64) / board_height(1.0))
        bh = board_height(bw)
        board_x = w - margin - bw
        board_y = h * 0.135

        # Left-side stats + table column width
        left = margin
        card_w = max(260.0, board_x - left - max(18.0, w * 0.025))

        # 1. Piece Title & Role Header
        header_y = h * 0.072
        title_str = f"{NAMES[kind].upper()}   {red_g} / {black_g}"
        glow_text(f, title_str, left, header_y, 26 * sc, C(config.TEXT, a), C(config.RED_ACCENT),
                  spacing=2, align="left", strength=a)
        sub_str = f"{kit.avatar.upper()}  |  {kit.weapon.upper()}"
        text(f, sub_str, left, header_y + 36 * sc, 11 * sc, C(config.CYAN_ACCENT, a), spacing=1.5)

        # 2. Concise Combat Stats Bar Graph (6 key stats in a 2x3 grid)
        stats_y = header_y + 60 * sc
        stats_h = 112 * sc
        stats_rect = rl.Rectangle(left, stats_y, card_w, stats_h)
        rl.draw_rectangle_rounded(stats_rect, 0.10, 6, C((14, 18, 28, int(215 * a))))
        rl.draw_rectangle_rounded_lines_ex(stats_rect, 0.10, 6, 1.2, C((38, 50, 74, int(225 * a))))

        block_num = int(kit.block.replace("%", "").split("/")[0].strip())
        dmg_label = f"{int(dkit.damage)} DMG" if kind is not Kind.ELEPHANT else "12-48 DMG"
        dmg_frac = (48.0 if kind is Kind.ELEPHANT else float(dkit.damage)) / 50.0
        spd_mps = 4.2 * dkit.move
        dash_m = 4.0 * dkit.dash

        stat_bars = [
            ("MAX HEALTH", f"{st.max_hp} HP", st.max_hp / 400.0, config.RED_ACCENT),
            ("BASE ATTACK", dmg_label, dmg_frac, config.GOLD),
            ("MOVE SPEED", f"{dkit.move:g}x ({spd_mps:.1f}m/s)", dkit.move / 2.0, config.CYAN_ACCENT),
            ("DASH RANGE", f"{dkit.dash:g}x ({dash_m:.1f}m)", dkit.dash / 2.0, (80, 220, 165, 255)),
            ("BLOCK SHIELD", kit.block, block_num / 100.0, (110, 175, 255, 255)),
            ("AIR HOVER", f"{kit.hover:.1f}s  |  ULT {st.ult_cost}", kit.hover / 3.0, (195, 120, 255, 255)),
        ]

        pad_x = 14 * sc
        col_gap = 18 * sc
        col_w = (card_w - 2 * pad_x - col_gap) / 2.0
        row_step = 33 * sc
        for i, (label, val_txt, frac, col) in enumerate(stat_bars):
            cx = left + pad_x + (i % 2) * (col_w + col_gap)
            cy = stats_y + 10 * sc + (i // 2) * row_step
            text(f, label, cx, cy, 8.5 * sc, C(config.TEXT_DIM, a), spacing=1)
            text(f, val_txt, cx + col_w, cy, 8.5 * sc, C(col, a), spacing=1, align="right")
            by_bar = int(cy + 14 * sc)
            bh_bar = max(3, int(5 * sc))
            rl.draw_rectangle(int(cx), by_bar, int(col_w), bh_bar, C((28, 34, 48, int(255 * a))))
            rl.draw_rectangle(int(cx), by_bar, int(col_w * max(0.06, min(1.0, frac))), bh_bar, C(col, 0.92 * a))

        # 3. Structured Skills & Combat Kit Table
        table_y = stats_y + stats_h + 12 * sc
        table_bottom = h * 0.805
        table_h = max(180 * sc, table_bottom - table_y)
        tbl_rect = rl.Rectangle(left, table_y, card_w, table_h)
        rl.draw_rectangle_rounded(tbl_rect, 0.08, 6, C((14, 18, 28, int(215 * a))))
        rl.draw_rectangle_rounded_lines_ex(tbl_rect, 0.08, 6, 1.2, C((38, 50, 74, int(225 * a))))

        # Table Header Bar
        th_h = 26 * sc
        badge_col_w = min(118 * sc, card_w * 0.25)
        col1_x = left + 12 * sc
        col2_x = left + badge_col_w + 16 * sc
        right_edge = left + card_w - 12 * sc
        desc_w = max(120.0, right_edge - col2_x)

        text(f, "SLOT", col1_x, table_y + 8 * sc, 9.0 * sc, C(config.CYAN_ACCENT, a), spacing=1)
        text(f, "SKILL & COMBAT BREAKDOWN", col2_x, table_y + 8 * sc, 9.0 * sc, C(config.CYAN_ACCENT, a), spacing=1)
        text(f, "METRICS", right_edge, table_y + 8 * sc, 9.0 * sc, C(config.CYAN_ACCENT, a), spacing=1, align="right")
        rl.draw_line(int(left), int(table_y + th_h), int(left + card_w), int(table_y + th_h),
                     C((42, 55, 80, int(235 * a))))

        meta_skills = SHOWCASE_META[kind]["skills"]
        rows = [
            ("LMB BASIC", config.CYAN_ACCENT, meta_skills[0]["title"], meta_skills[0]["metrics"], meta_skills[0]["desc"]),
            ("E SPECIAL", config.GOLD, meta_skills[1]["title"], meta_skills[1]["metrics"], meta_skills[1]["desc"]),
            ("Q ULTIMATE", config.RED_ACCENT, meta_skills[2]["title"], meta_skills[2]["metrics"], meta_skills[2]["desc"]),
            ("AIR / PASSIVE", (195, 120, 255), kit.air_attack, f"{kit.air_damage} DMG | +{kit.hover_ext:.1f}s HOVER",
             f"{kit.air_effect} {kit.launch}"),
        ]

        row_h = (table_h - th_h) / len(rows)
        for i, (slot_lbl, scol, s_title, s_metrics, s_desc) in enumerate(rows):
            ry = table_y + th_h + i * row_h
            # Slot pill on the left
            pill_h = min(22 * sc, row_h - 8 * sc)
            pill_rect = rl.Rectangle(col1_x, ry + 6 * sc, badge_col_w - 6 * sc, pill_h)
            rl.draw_rectangle_rounded(pill_rect, 0.25, 4, C((*scol[:3], int(38 * a))))
            rl.draw_rectangle_rounded_lines_ex(pill_rect, 0.25, 4, 1.0, C(scol, 0.75 * a))
            text(f, slot_lbl, pill_rect.x + pill_rect.width / 2, pill_rect.y + (pill_h - 8.5 * sc) / 2,
                 8.5 * sc, C(scol, a), spacing=1, align="center")

            # Top line of row: Skill Name (left) + Metrics (right)
            text(f, s_title.upper(), col2_x, ry + 6 * sc, 9.5 * sc, C(config.TEXT, a), spacing=1)
            text(f, s_metrics, right_edge, ry + 6 * sc, 8.5 * sc, C(scol, a), spacing=1, align="right")

            # Bottom line(s) of row: Wrapped concise description
            wrapped = _wrap(f, s_desc, 8.5 * sc, desc_w)
            for j, ln in enumerate(wrapped[:2]):
                text(f, ln, col2_x, ry + 21 * sc + j * 11.5 * sc, 8.5 * sc, C(config.TEXT_DIM, a), spacing=1)

            if i < len(rows) - 1:
                sep_y = int(ry + row_h)
                rl.draw_line(int(left + 10 * sc), sep_y, int(left + card_w - 10 * sc), sep_y,
                             C((28, 36, 54, int(190 * a))))

        # Hint bar below the table
        hint_y = table_y + table_h + 10 * sc
        text(f, "NEXT PAGE: 3-PANEL 3D SKILL SHOWCASE (LMB / E / Q VS DUMMY)",
             left + card_w / 2, hint_y, 9.5 * sc, C(config.CYAN_ACCENT, 0.9 * a), spacing=1, align="center")

        # 4. Right Side: Live Movement Board Graphic (Requirement 1: no prose movement text)
        rect = rl.Rectangle(board_x, board_y, bw, bh)
        b, focus = _demo(kind)
        targets = rules.piece_targets(b, *focus)
        moves = [t for t in targets if b.get(*t) is None]
        caps = [t for t in targets if b.get(*t) is not None]
        draw_mini_board(f, rect, b, moves, caps, focus=focus, alpha=a)

        # Geometric Legend under the board (drawn shapes instead of missing font glyphs)
        leg_y = rect.y + rect.height + 16 * sc
        dot_x = rect.x + rect.width * 0.18
        cy_dot = leg_y + 4.5 * sc
        rl.draw_circle_v(rl.Vector2(dot_x, cy_dot), 6.5 * sc, C(config.GOLD, 0.22 * a))
        rl.draw_circle_v(rl.Vector2(dot_x, cy_dot), 3.2 * sc, C(config.GOLD, 0.95 * a))
        text(f, "LEGAL MOVE", dot_x + 10 * sc, leg_y, 8.5 * sc, C(config.GOLD, a), spacing=1)

        ring_x = rect.x + rect.width * 0.58
        rl.draw_ring(rl.Vector2(ring_x, cy_dot), 4.2 * sc, 6.2 * sc, 0, 360, 24, C(config.RED_ACCENT, a))
        text(f, "CAPTURE", ring_x + 10 * sc, leg_y, 8.5 * sc, C(config.RED_ACCENT, a), spacing=1)

    # -------------------------------------------------------------------------
    # 3. Piece 3D Skill Showcase Page (Requirement 3: vertical 3-split x | y | z)
    # -------------------------------------------------------------------------
    def _draw_piece_showcase(self, kind: Kind, a: float) -> None:
        self._bar = None
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        red_g, black_g = GLYPHS[kind]

        # Page Header
        showcase_title = f"{NAMES[kind].upper()}   {red_g} / {black_g}   -   3D SKILL SHOWCASE"
        glow_text(f, showcase_title, w / 2, h * 0.058, 23 * sc, C(config.TEXT, a), C(config.CYAN_ACCENT),
                  spacing=2, align="center", strength=a)
        text(f, "LIVE ARENA SIMULATION  |  NORMAL [LMB]  /  SPECIAL [E]  /  ULTIMATE [Q]",
             w / 2, h * 0.058 + 28 * sc, 9.5 * sc, C(config.TEXT_DIM, a), spacing=1.5, align="center")

        lanes = self.showcase.lanes
        if len(lanes) < 3:
            return

        margin, gap, pw, py, head_h, vh = self._showcase_panel_metrics()
        accent_cols = [config.CYAN_ACCENT, config.GOLD, config.RED_ACCENT]

        for i, lane in enumerate(lanes):
            px = margin + i * (pw + gap)
            bcol = accent_cols[i]
            info = lane.info

            # 1. Header Card (Slot Badge, Skill Name, and Phase Pill)
            head_rect = rl.Rectangle(px, py, pw, head_h)
            rl.draw_rectangle_rounded(head_rect, 0.14, 4, C((16, 20, 32, int(230 * a))))
            rl.draw_rectangle_rounded_lines_ex(head_rect, 0.14, 4, 1.2, C(bcol, 0.75 * a))

            text(f, info["badge"], px + 10 * sc, py + 7 * sc, 8.5 * sc, C(bcol, a), spacing=1)
            if lane.phase == "wait":
                rem = max(0.0, WAIT_AFTER_ROUND - lane.phase_t)
                status_str = f"RESET {rem:.1f}S"
                status_col = config.TEXT_DIM
            else:
                status_str = "ACTIVE"
                status_col = bcol
            text(f, status_str, px + pw - 10 * sc, py + 7 * sc, 8.0 * sc, C(status_col, 0.9 * a),
                 spacing=1, align="right")
            text(f, info["title"].upper(), px + 10 * sc, py + 23 * sc, 10.5 * sc, C(config.TEXT, a), spacing=1)

            # 2. 3D Viewport Area (RenderTexture2D)
            vy = py + head_h + 5 * sc
            vp_rect = rl.Rectangle(px, vy, pw, vh)
            if lane.rt is not None:
                rw, rh = lane.rt_size
                rl.draw_texture_rec(
                    lane.rt.texture,
                    rl.Rectangle(0, 0, rw, -rh),
                    rl.Vector2(px, vy),
                    rl.Color(255, 255, 255, int(255 * a)),
                )

                rl.begin_scissor_mode(int(px), int(vy), int(pw), int(vh))

                # Top-right Enemy Dummy HUD Bar inside the viewport
                hud_w = min(pw - 20 * sc, 168 * sc)
                hud_x = px + pw - hud_w - 10 * sc
                hud_y = vy + 10 * sc
                text(f, "DUMMY", hud_x, hud_y, 7.5 * sc, C(config.CYAN_ACCENT, 0.9 * a), spacing=1)
                hp_val = int(round(lane.state.fighters[lane.dummy.rig.side].hp))
                text(f, f"{hp_val}/200 HP", hud_x + hud_w, hud_y, 7.5 * sc, C(config.TEXT, 0.9 * a),
                     spacing=1, align="right")

                bar_rect = rl.Rectangle(hud_x, hud_y + 11 * sc, hud_w, max(4.0, 6.0 * sc))
                rl.draw_rectangle_rec(bar_rect, C((24, 28, 40, int(220 * a))))
                if lane.trail_hp_ratio > lane.dummy_hp_ratio:
                    rl.draw_rectangle(
                        int(bar_rect.x),
                        int(bar_rect.y),
                        int(bar_rect.width * lane.trail_hp_ratio),
                        int(bar_rect.height),
                        C((255, 255, 255, int(180 * a))),
                    )
                rl.draw_rectangle(
                    int(bar_rect.x),
                    int(bar_rect.y),
                    int(bar_rect.width * lane.dummy_hp_ratio),
                    int(bar_rect.height),
                    C(config.CYAN_ACCENT, a),
                )
                rl.draw_rectangle_lines_ex(bar_rect, 1.0, C((60, 85, 115, int(200 * a))))

                # Active status pills on the dummy or attacker
                tags: list[tuple[str, tuple]] = []
                if lane.dummy.state == State.STUN or lane.dummy.stun_t > 0.05:
                    tags.append(("STUNNED", config.GOLD))
                if lane.dummy.burn_t > 0.05:
                    tags.append(("BURNING", (255, 110, 30)))
                if lane.dummy.airborne:
                    tags.append(("AIRBORNE", config.CYAN_ACCENT))
                if lane.attacker.flying:
                    tags.append(("SKY FLIGHT", config.GOLD))
                elif lane.attacker.mounted:
                    tags.append(("WARHORSE", config.GOLD))
                elif lane.attacker.blades_left > 0:
                    tags.append((f"BLADES x{lane.attacker.blades_left}", config.CYAN_ACCENT))
                elif lane.attacker.state == State.ULT_TARGET:
                    tags.append(("TARGETING NUKE", config.RED_ACCENT))

                for ti, (t_lbl, t_col) in enumerate(tags[:2]):
                    ty_tag = hud_y + 22 * sc + ti * 14 * sc
                    text(f, t_lbl, hud_x + hud_w, ty_tag, 7.5 * sc, C(t_col, a), spacing=1, align="right")

                # Floating Damage Numbers over the dummy in 3D screen space
                for pop in lane.dmg_pops:
                    wpos = rl.Vector3(pop[0], pop[1], pop[2])
                    spos = rl.get_world_to_screen_ex(wpos, lane.cam, rw, rh)
                    dx = px + spos.x
                    dy = vy + spos.y - pop[5] * sc
                    text(f, f"-{pop[3]}", dx, dy, 13 * sc, C(bcol, pop[4] * a), spacing=1, align="center")

                rl.end_scissor_mode()

            rl.draw_rectangle_rounded_lines_ex(vp_rect, 0.03, 4, 1.2, C(bcol, 0.55 * a))

            # 3. Footer Details Card (Metrics & Concise Description)
            fy = vy + vh + 6 * sc
            fh = 76 * sc
            foot_rect = rl.Rectangle(px, fy, pw, fh)
            rl.draw_rectangle_rounded(foot_rect, 0.12, 4, C((15, 19, 30, int(225 * a))))
            rl.draw_rectangle_rounded_lines_ex(foot_rect, 0.12, 4, 1.0, C((38, 50, 74, int(210 * a))))

            text(f, info["metrics"], px + 10 * sc, fy + 8 * sc, 8.0 * sc, C(bcol, a), spacing=1)
            rl.draw_line(
                int(px + 8 * sc),
                int(fy + 22 * sc),
                int(px + pw - 8 * sc),
                int(fy + 22 * sc),
                C((32, 42, 62, int(190 * a))),
            )

            desc_lines = _wrap(f, info["desc"], 8.5 * sc, pw - 20 * sc)
            for j, ln in enumerate(desc_lines[:3]):
                text(f, ln, px + 10 * sc, fy + 28 * sc + j * 13 * sc, 8.5 * sc, C(config.TEXT, 0.92 * a), spacing=1)
