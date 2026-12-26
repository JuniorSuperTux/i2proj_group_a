"""Main menu: the board is the menu.

Every option is a big Xianqi piece on the floating board (render/menu_board.py). Hovering lifts
the piece and makes it glow; choosing it slams it down with a shockwave, the camera dives into it
and the view shatters into wooden shards with the next screen behind them (render/shatter.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import pyray as rl
from raylib import rl as _C

from .. import __version__, config
from ..core.tween import damp
from ..game.pieces import Side
from ..render.environment import Env
from ..render.gl import color_f
from ..render.menu_board import MenuBoard, MenuCamera, MenuPiece
from ..ui.music_hud import draw_main_menu_bgm_indicator, get_music_art_cache
from ..ui.title import draw_title
from ..ui.widgets import (
    get_button_font,
    get_display_font,
    INLAY_BRASS,
    ButtonColumn,
    C,
    TextButton,
    TogglePill,
    _ui_sfx,
    bold_glow_text,
    draw_aero_panel,
    draw_tooltip_for,
    fit_size,
    glow_line,
    glow_text,
    measure,
    submenu_frame_layout,
    text,
    ui_scale,
)
from .backdrop import BackdropScene


@dataclass
class MenuNode:
    key: str
    label: str
    accent: tuple
    action: Callable[[], None]
    piece: MenuPiece
    label_size: float = 22.0
    hover: float = 0.0
    hovered: bool = False
    cx: float = 0.0        # label centre, top (screen px)
    cy: float = 0.0


# key: wood, x, z, radius, accent (emblem, rim and glow). Near row = play, far row = everything else.
SPOTS = {
    "start": (Side.RED, 1.80, -2.35, 1.36, config.RED_ACCENT),
    "join": (Side.BLACK, 6.20, -2.35, 1.36, config.CYAN_ACCENT),
    "fighters": (Side.RED, 0.45, -8.05, 0.92, config.GOLD),
    "rules": (Side.BLACK, 2.82, -8.05, 0.92, (105, 232, 255)),
    "settings": (Side.RED, 5.18, -8.05, 0.92, (224, 206, 172)),
    "quit": (Side.BLACK, 7.55, -8.05, 0.92, (255, 102, 86)),
}
LABEL_SIZE = {"start": 34.0, "join": 34.0, "settings": 26.0, "fighters": 21.0, "rules": 21.0, "quit": 20.0}


def build_board(env, drop_in: bool = False) -> MenuBoard:
    return MenuBoard([MenuPiece(key, side, x, z, r, color_f(accent))
                      for key, (side, x, z, r, accent) in SPOTS.items()], env, drop_in)


class MainMenuScene(BackdropScene):
    # Option 4 (Punch-Zoom Iris Crack) — unhurried, buttery-smooth continuous forward glide:
    # Piece slams (0.26s), camera glides steadily inward (0.14 -> 0.90s), wood-only cracks spread
    # across the bright board (0.26 -> 0.66s) while only the ocean/background dims, and at 0.66s
    # the board breaks open as the camera & full-brightness submenu UI continue zooming forward.
    DIVE = (0.06, 0.86)        # s after click: smooth accelerating dive already in motion before cracks begin
    CRACK = (0.22, 0.60)       # s after click: board-only cracks spread while gliding continuously forward
    BREAK_AT = 0.60            # s after click: velocity-matched shatter into materializing submenu
    QUIT_HOLD = 0.62           # s: QUIT only breaks its own piece, then asks
    LIC_DUR = 0.48             # s: LICENSES title slide + backdrop dim + board/pieces fade out
    BOARD_FADE_IN_DUR = 0.34   # s: smooth board alpha fade-in when returning from any submenu
    TARGET_DIM = {             # match each destination menu's backdrop dim right from the click
        "start": 0.40,
        "join": 0.40,
        "fighters": 0.52,
        "rules": 0.56,
        "settings": 0.48,
        "quit": 0.42,
    }

    def __init__(self, app, intro: bool = False) -> None:
        super().__init__(app)
        self.intro = intro
        self.first_boot = bool(getattr(app, "first_boot_setup", False))
        self.bg_fade = 1.0 if not intro else 0.0
        self.ui_fade = 0.0 if (intro or self.first_boot) else 1.0
        self.fb_fade = 1.0 if (self.first_boot and not intro) else 0.0
        if intro:
            self.dim = 1.0
            BackdropScene.shared_dim = 1.0
        elif self.first_boot:
            self.dim = 0.34
            BackdropScene.shared_dim = 0.34

        if self.first_boot:
            from .settings import build_graphics_rows
            self.fb_rows = build_graphics_rows(app)
        else:
            self.fb_rows = []
        self.fb_confirm_btn = TextButton(
            "CONTINUE", self._confirm_first_boot, size=26, accent=config.CYAN_ACCENT, width=210,
        )

        self.board = build_board(app.env, drop_in=intro)
        self.cam = MenuCamera()
        self.cam.aspect = rl.get_screen_width() / max(1, rl.get_screen_height())
        self.cam.pull = 0.0 if intro else 1.0          # coming back: rise off the board
        self.cam.update(0.0)
        actions = {"start": ("HOST LOBBY", self.start_lobby), "join": ("JOIN LOBBY", self.join_lobby),
                   "fighters": ("FIGHTERS", self.fighters), "rules": ("RULES", self.rules),
                   "settings": ("SETTINGS", self.settings), "quit": ("QUIT", self.ask_quit)}
        self.nodes: list[MenuNode] = [
            MenuNode(p.key, actions[p.key][0], SPOTS[p.key][4], actions[p.key][1], p, label_size=LABEL_SIZE[p.key])
            for p in self.board.pieces
        ]
        self.focus_idx = -1

        # Click animation state
        self._launching: MenuNode | None = None
        self._launch_t = 0.0
        self._launch_fired = False
        self._lic_launching = False
        self._lic_t = 0.0
        self._lic_fired = False
        self._board_fade_in = False
        self._board_fade_t = 0.0
        self.shatter_side = Side.RED
        self.shatter_accent: tuple = (255, 176, 84)

        self.confirm_quit = False
        self.quit_fade = 0.0
        self.quit_column = ButtonColumn([
            TextButton("QUIT", self._confirm_quit, size=30, accent=config.RED_ACCENT, width=220),
            TextButton("STAY", self._cancel_quit, size=30, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT, width=220),
        ], spacing=62)
        self.env_hover = 0.0
        self.xmas_btn = TogglePill("CHRISTMAS", lambda: self.app.set_christmas(not self.app.christmas))
        self.lic_hover = 0.0
        self.lic_hot = False
        self._music_art = get_music_art_cache(app)
        self._bgm_last_key: str | None = None
        self._bgm_content_fade: float = 1.0
        self._bgm_scroll_t: float = 0.0
        self.t = 0.0

    def enter(self) -> None:
        super().enter()
        self._bgm_scroll_t = 0.0
        self._launching = None
        self._launch_t = 0.0
        self._launch_fired = False
        self._lic_launching = False
        self._lic_t = 0.0
        self._lic_fired = False
        # Returning from any submenu (including LICENSES): retain the exact camera pull-back
        # animation while smoothly fading the board in from alpha 0 -> 1 (zero pop!).
        if not self.intro and not self.first_boot:
            self.board.alpha = 0.0
            self._board_fade_in = True
            self._board_fade_t = 0.0
        else:
            self.board.alpha = 1.0
            self._board_fade_in = False
            self._board_fade_t = 0.0
        # Capture the exact submenu camera pose on the actual swap frame (zero jump or flicker on BACK)
        if not self.intro and BackdropScene.camera is not None:
            src_cam = BackdropScene.camera.cam
            self.cam.pull = 0.0
            self.cam.pull_from = None
            self.cam.update(0.0)
            seated_pos = self.cam.position
            dx = float(src_cam.position.x) - seated_pos[0]
            dy = float(src_cam.position.y) - seated_pos[1]
            dz = float(src_cam.position.z) - seated_pos[2]
            if math.sqrt(dx * dx + dy * dy + dz * dz) > 0.35:
                self.cam.start_pull_from(src_cam)
                self.cam.update(0.0)
        if getattr(self.app, "shatter", None) is not None:
            self.app.shatter.t = -1.0
        BackdropScene.retained_pose = None

    def exit(self) -> None:
        self.board.unload()

    def _open(self, scene) -> None:
        """Next screen: through the shattered piece, or a plain fade when nothing was slammed."""
        if self._launching is None:
            self.app.go(scene)
            return
        self.shatter_side = self._launching.piece.side
        self.shatter_accent = self._launching.accent
        self.app.go(scene, transition="shatter")

    def start_lobby(self) -> None:
        from .host_lobby import HostLobbyScene

        self._open(HostLobbyScene(self.app))

    def join_lobby(self) -> None:
        from .join_lobby import JoinLobbyScene

        self._open(JoinLobbyScene(self.app))

    def fighters(self) -> None:
        from .fighters import FightersScene

        self._open(FightersScene(self.app))

    def rules(self) -> None:
        from .rules import RulesScene

        self._open(RulesScene(self.app))

    def settings(self) -> None:
        from .settings import SettingsScene

        self._open(SettingsScene(self.app))

    def licenses(self) -> None:
        from .licenses import LicensesScene

        self.app.go(LicensesScene(self.app), transition="ui_in")

    def _trigger_licenses(self) -> None:
        if self._launching is not None or self._lic_launching:
            return
        self._lic_launching = True
        self._lic_t = 0.0
        self._lic_fired = False

    def ask_quit(self) -> None:
        was_launching = self._launching is not None
        self._launching = None
        self._launch_t = 0.0
        self._launch_fired = False
        self.confirm_quit = True
        if was_launching:
            # The labels already vanished during the click animation: go straight into fading in QUIT dialog (no flash)
            self.quit_fade = max(self.quit_fade, 0.5)
        self.dim = 0.42
        self.quit_column.focus = 1

    def _cancel_quit(self) -> None:
        self.confirm_quit = False
        self.dim = 0.0
        for p in self.board.pieces:
            if p.broken:
                self.board.reform(p)

    def _confirm_quit(self) -> None:
        self.app.quit_requested = True

    def quit(self) -> None:
        self.ask_quit()

    def _trigger_node(self, node: MenuNode) -> None:
        if self._launching is not None:
            return
        self._launching = node
        self._launch_t = 0.0
        self._launch_fired = False
        p = node.piece
        self.board.slam(p)                 # the boom plays when it lands
        self.cam.goal, self.cam.goal_r = (p.x, p.height, p.z), p.r
        if node.key != "quit":
            self.app.get_shatter().prepare()

    def _confirm_first_boot(self) -> None:
        if not self.first_boot:
            return
        if hasattr(self.app, "complete_first_boot_setup"):
            self.app.complete_first_boot_setup()
        else:
            self.app.first_boot_setup = False
            self.app.profile.save()
        self.first_boot = False
        self.dim = 0.0
        for row in self.fb_rows:
            row.help_badge.hovered = False
            row.help_badge.hover = 0.0

    def _fb_panel_rect(self, w: float, h: float, sc: float) -> rl.Rectangle:
        # Match SettingsScene's right stage width while remaining a single centered pane.
        _side, stage, _pad, _gap = submenu_frame_layout(w, h, sc, floating=True)
        pw = min(w - 48.0, stage.width)
        # Keep the dialog strictly below the top-left XIANQI: CHAOS title + 楚河 · 漢界 anchor
        min_top = 182.0 * sc
        bot_pad = 22.0 * sc
        avail_h = max(320.0, h - min_top - bot_pad)
        desired_h = 84.0 * sc + len(self.fb_rows) * 104.0 * sc + 76.0 * sc
        ph = min(avail_h, desired_h)
        px = (w - pw) * 0.5
        py = min_top + max(0.0, (avail_h - ph) * 0.42)
        return rl.Rectangle(px, py, pw, ph)

    def _fb_metrics(self, w: float, h: float, sc: float):
        panel = self._fb_panel_rect(w, h, sc)
        pad_x = max(20.0, 32.0 * sc)
        ox = panel.x + pad_x
        ow = max(140.0, panel.width - pad_x * 2.0)
        top = panel.y + 84.0 * sc
        avail_h = max(160.0, panel.height - 160.0 * sc)
        row_step = min(104.0 * sc, avail_h / max(1, len(self.fb_rows)))
        sel_y_off = min(28.0 * sc, max(18.0 * sc, row_step - 48.0 * sc))
        return panel, ox, ow, top, row_step, sel_y_off

    def handle_escape(self) -> bool:
        if self.intro:
            self.bg_fade = 1.0
            if self.first_boot:
                self.fb_fade = 1.0
                self.ui_fade = 0.0
                self.dim = 0.34
            else:
                self.ui_fade = 1.0
                self.dim = 0.0
            self.intro = False
            return True
        if self.first_boot or self.fb_fade > 0.05:
            return True
        if self._launching is not None or self._lic_launching:
            return True
        if self.confirm_quit:
            _ui_sfx("menu_boom")
            self._cancel_quit()
            return True
        _ui_sfx("menu_boom")
        self.ask_quit()
        return True

    # -- the board replaces the floating pieces ----------------------------------------
    def _update_world(self, dt: float) -> None:
        w, h = max(1, rl.get_screen_width()), max(1, rl.get_screen_height())
        m = rl.get_mouse_position()
        cam = self.cam
        cam.aspect = w / h
        busy = self._launching is not None or self._lic_launching or self.confirm_quit or self.first_boot
        dt_s = min(dt, 0.05)
        cam.pull = damp(cam.pull, 0.0, 3.8, dt_s)
        cam.update(dt_s, 0.0 if busy else max(-1.0, min(1.0, m.x / w * 2.0 - 1.0)),
                   0.0 if busy else max(-1.0, min(1.0, m.y / h * 2.0 - 1.0)))
        if self.board.debris.env is not self.app.env:
            self.board.debris.env = self.app.env
        for node in self.nodes:
            node.piece.want = node.hover if not busy else 0.0
        if self.board.update(dt_s):
            _ui_sfx("menu_boom")
            quitting = self._launching is not None and self._launching.key == "quit"
            cam.shake = 0.14 if quitting else 0.045
            if quitting:
                self.board.shatter(self._launching.piece)

    def backdrop_zoom(self) -> float:
        diving = self._launching is not None and self._launching.key != "quit"
        return 1.0 if diving or self._lic_launching else 0.0

    def layers(self) -> list:
        return [self.board]

    def calm_rects(self) -> list:
        return self.app.assets.board_calm_rects()

    def bg_only_dim(self) -> bool:
        # Dim ONLY the ocean/sky/lava background both when diving/fading into a submenu AND when
        # smoothly undimming on BACK pull-out, keeping the wooden board crisp and bright (modals dim all).
        if self.intro or self.first_boot or self.confirm_quit or self.quit_fade > 0.02 or self.fb_fade > 0.02:
            return False
        return ((self._launching is not None and self._launching.key != "quit")
                or self._lic_launching
                or self.cam.pull > 0.005
                or BackdropScene.shared_dim > 0.005)

    def draw_board_only(self) -> None:
        """Render ONLY the visible above-water wooden board & pieces onto transparent alpha for
        board-only cracks and shattering. Honors active quality, RT, and HDR graphics settings."""
        from ..render.world import draw_water

        a = self.app.assets
        light = a.light
        view_pos = self.cam.position
        a.camera = self.cam.cam
        tier = int(getattr(a, "quality_tier", 2))
        surf_prog = a.surface_prog[a.env]
        for prog in (a.wood, surf_prog):
            light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
            prog.set_int("u_quality", tier)
        a.wood.set_int("u_hdrMode", 1 if getattr(a, "hdr_mode", False) else 0)
        a.wood.set_int("u_rayTracing", 1 if getattr(a, "ray_tracing", False) else 0)
        a.wood.set_float("u_alpha", 1.0)
        rl.begin_mode_3d(self.cam.cam)
        light.bind()
        # Write water surface depth only (color/alpha untouched) so submerged board edges stay clipped
        rl.rl_draw_render_batch_active()
        rl.rl_color_mask(False, False, False, False)
        draw_water(a, self.app.time)
        rl.rl_draw_render_batch_active()
        rl.rl_color_mask(True, True, True, True)
        self.board.draw_opaque(a)
        rl.end_mode_3d()

    def _layout_nodes(self, w: float, h: float, sc: float) -> None:
        for node in self.nodes:
            p = node.piece
            s = rl.get_world_to_screen(rl.Vector3(p.x, 0.05, p.z + p.r + 0.16), self.cam.cam)
            node.cx, node.cy = s.x, s.y

    def _piece_under(self, mouse) -> MenuNode | None:
        """The nearest piece whose body, resting or lifted, is under the cursor."""
        best, best_d = None, 1.0
        for node in self.nodes:
            p = node.piece
            if p.broken or p.wait > 0.0:
                continue
            for y in (p.height * 0.6, p.lift + p.height):
                hit = self.cam.ray_plane(mouse, y)
                if hit is None:
                    continue
                dx, dz = (hit[0] - p.x) / p.r, (hit[1] - p.z) / p.r
                d = math.hypot(dx, dz) / 1.06
                if d < best_d:
                    best, best_d = node, d
                    p.lean = (max(-1.0, min(1.0, dx)), max(-1.0, min(1.0, dz)))
        return best

    def _licenses_rect(self, w: float, sc: float) -> rl.Rectangle:
        bw = max(124.0, 152.0 * sc)
        bh = max(32.0, 38.0 * sc)
        pad = max(18.0, 32.0 * sc)
        return rl.Rectangle(w - pad - bw, max(20.0, 34.0 * sc), bw, bh)

    def _quit_panel_rect(self, w: float, h: float, sc: float) -> rl.Rectangle:
        pw = min(w - 36.0, 480.0 * sc)
        ph = 310.0 * sc
        return rl.Rectangle(w * 0.5 - pw * 0.5, (h - ph) * 0.5, pw, ph)

    def update(self, dt: float) -> None:
        # Advance launch dive & background dim BEFORE updating the 3D camera so there is zero 1-frame lag!
        if self._launching is not None:
            dt_s = min(dt, 0.05)
            self._launch_t += dt_s
            quitting = self._launching.key == "quit"
            dur = self.QUIT_HOLD if quitting else self.BREAK_AT
            dim_u = max(0.0, min(1.0, self._launch_t / max(1e-4, dur)))
            dim_s = dim_u * dim_u * (3.0 - 2.0 * dim_u)
            target_dim = self.TARGET_DIM.get(self._launching.key, 0.42)
            self.dim = target_dim * dim_s
            BackdropScene.shared_dim = self.dim
            if not quitting:
                a, b = self.DIVE
                self.cam.dive = max(0.0, min(1.0, (self._launch_t - a) / (b - a)))
        elif self._lic_launching:
            dt_s = min(dt, 0.05)
            self._lic_t += dt_s
            u = max(0.0, min(1.0, self._lic_t / self.LIC_DUR))
            s = u * u * (3.0 - 2.0 * u)
            self.dim = 0.50 * s
            BackdropScene.shared_dim = self.dim
            fu = max(0.0, min(1.0, (self._lic_t - 0.06) / (self.LIC_DUR - 0.08)))
            self.board.alpha = 1.0 - fu * fu * (3.0 - 2.0 * fu)
        elif self._board_fade_in:
            self._board_fade_t += min(dt, 0.05)
            u = max(0.0, min(1.0, self._board_fade_t / self.BOARD_FADE_IN_DUR))
            self.board.alpha = u * u * (3.0 - 2.0 * u)
            if u >= 1.0:
                self.board.alpha = 1.0
                self._board_fade_in = False
        super().update(dt)
        self.t += dt
        from ..music import bgm
        bgm_meta = bgm.current_metadata()
        cur_bgm_key = bgm_meta.key if bgm_meta is not None else None
        if cur_bgm_key != self._bgm_last_key:
            if self._bgm_last_key is not None and cur_bgm_key is not None:
                self._bgm_content_fade = 0.0
            self._bgm_last_key = cur_bgm_key
            self._bgm_scroll_t = 0.0
        else:
            if self._bgm_content_fade < 1.0:
                self._bgm_content_fade = min(1.0, self._bgm_content_fade + min(dt, 0.05) / 0.32)
            if self.ui_fade >= 0.99 and self._bgm_content_fade >= 0.99:
                self._bgm_scroll_t += min(dt, 0.05)
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        self._layout_nodes(w, h, sc)
        qpanel = self._quit_panel_rect(w, h, sc)
        self.quit_column.layout(w * 0.5, qpanel.y + 166.0 * sc)

        if self._launching is not None:
            quitting = self._launching.key == "quit"
            dur = self.QUIT_HOLD if quitting else self.BREAK_AT
            if self._launch_t >= dur and not self._launch_fired:
                self._launch_fired = True
                self._launching.action()
            return
        if self._lic_launching:
            if self._lic_t >= self.LIC_DUR and not self._lic_fired:
                self._lic_fired = True
                self.licenses()
            return

        if self.intro:
            mouse, clicked = self.mouse()
            if clicked or rl.is_key_pressed(rl.KEY_SPACE) or rl.is_key_pressed(rl.KEY_ENTER):
                self.bg_fade = 1.0
                if self.first_boot:
                    self.fb_fade = 1.0
                    self.ui_fade = 0.0
                    self.dim = 0.34
                else:
                    self.ui_fade = 1.0
                    self.dim = 0.0
                self.intro = False
            elif self.bg_fade < 1.0:
                self.bg_fade = min(1.0, self.bg_fade + dt / 0.55)
                self.dim = max(0.34 if self.first_boot else 0.0, 1.0 - self.bg_fade)
                return
            elif self.first_boot:
                self.fb_fade = min(1.0, self.fb_fade + dt / 0.36)
                self.dim = 0.34
                if self.fb_fade < 0.999:
                    return
                self.intro = False
            elif self.ui_fade < 1.0:
                self.ui_fade = min(1.0, self.ui_fade + dt / 0.38)
                self.dim = 0.0
                if self.ui_fade < 0.6:
                    return
            else:
                self.dim = 0.0
                self.intro = False

        # First-boot Graphics Setup dialog (replaces main menu buttons until confirmed)
        if self.first_boot or self.fb_fade > 0.001:
            if self.first_boot:
                self.fb_fade = min(1.0, self.fb_fade + dt / 0.32)
                self.ui_fade = 0.0
                self.dim = 0.34
            else:
                self.fb_fade = max(0.0, self.fb_fade - dt / 0.24)
                if self.fb_fade <= 0.15:
                    self.ui_fade = min(1.0, self.ui_fade + dt / 0.34)
                self.dim = 0.34 * self.fb_fade

            if self.fb_rows:
                panel, ox, ow, top, row_step, sel_y_off = self._fb_metrics(w, h, sc)
                f = self.app.font
                for i, row in enumerate(self.fb_rows):
                    ry = top + i * row_step
                    val_txt, col = row.value()
                    row.selector.value = val_txt
                    row.selector.color = col
                    row.selector.disabled = row.enabled is not None and not row.enabled()
                    row.selector.layout(f, ox, ry + sel_y_off, ow, 22.0 * sc, "left")
                    row.rect = rl.Rectangle(ox - 8.0, ry - 6.0, ow + 16.0, min(86.0 * sc, row_step - 6.0 * sc))
                self.fb_confirm_btn.layout(panel.x + panel.width * 0.5, panel.y + panel.height - 38.0 * sc)

                if self.first_boot and self.fb_fade >= 0.75 and not self.app.scenes.transitioning:
                    mouse, clicked = self.mouse()
                    for row in self.fb_rows:
                        row.selector.update(dt, mouse, clicked)
                        row.help_badge.update(dt, mouse)
                        hot = (row.selector.hovered or row.help_badge.hovered
                               or rl.check_collision_point_rec(mouse, row.rect))
                        row.hover = damp(row.hover, 1.0 if hot else 0.0, 12.0, dt)
                    self.fb_confirm_btn.update(self.app.font, dt, mouse, clicked)
                    if rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER):
                        _ui_sfx("menu_boom")
                        self._confirm_first_boot()
            if self.first_boot or self.fb_fade > 0.05:
                return
        elif self.ui_fade < 1.0:
            self.ui_fade = min(1.0, self.ui_fade + dt / 0.34)

        fade_step = dt / 0.30
        if self.confirm_quit:
            self.quit_fade = min(1.0, self.quit_fade + fade_step)
            self.dim = 0.42
        else:
            self.quit_fade = max(0.0, self.quit_fade - fade_step)
            self.dim = 0.0

        if self.app.scenes.transitioning:
            return

        mouse, clicked = self.mouse()
        if self.quit_fade > 0.5:
            if self.quit_fade >= 0.85:
                self.quit_column.update(self.app.font, dt, mouse, clicked)
            return

        if self.quit_fade > 0.15:
            return

        # Keyboard: left/right step through the pieces, up/down change row
        step = 0
        if rl.is_key_pressed(rl.KEY_TAB) or rl.is_key_pressed(rl.KEY_RIGHT):
            step = 1
        elif rl.is_key_pressed(rl.KEY_LEFT):
            step = -1
        elif rl.is_key_pressed(rl.KEY_UP) or rl.is_key_pressed(rl.KEY_DOWN):
            if self.focus_idx < 0:
                step = 1
            else:
                here = self.nodes[self.focus_idx].piece
                others = [i for i, n in enumerate(self.nodes) if n.piece.z != here.z]
                self.focus_idx = min(others, key=lambda i: abs(self.nodes[i].piece.x - here.x))
                _ui_sfx("ui_hover")
        if step:
            self.focus_idx = (self.focus_idx + step) % len(self.nodes) if self.focus_idx >= 0 or step > 0 else len(self.nodes) - 1
            _ui_sfx("ui_hover")

        under = self._piece_under(mouse)
        for i, node in enumerate(self.nodes):
            lw = max(110.0, node.label_size * 7.0) * sc
            label = rl.Rectangle(node.cx - lw * 0.5, node.cy, lw, (node.label_size + 12.0) * sc)
            was = node.hovered
            node.hovered = node is under or (under is None and rl.check_collision_point_rec(mouse, label))
            if node is not under:
                node.piece.lean = (0.0, 0.0)
            if node.hovered and not was:
                _ui_sfx("ui_hover")
                self.focus_idx = i
            active = node.hovered or (self.focus_idx == i and under is None)
            node.hover = damp(node.hover, 1.0 if active else 0.0, 14.0, dt)
            if node.hovered and clicked:
                self._trigger_node(node)
                return

        if self.focus_idx >= 0 and (rl.is_key_pressed(rl.KEY_ENTER) or rl.is_key_pressed(rl.KEY_KP_ENTER)):
            self._trigger_node(self.nodes[self.focus_idx])
            return

        # Top-right LICENSES pill button
        lic_rect = self._licenses_rect(w, sc)
        lic_hot = rl.check_collision_point_rec(mouse, lic_rect)
        if lic_hot and not self.lic_hot:
            _ui_sfx("ui_hover")
        self.lic_hot = lic_hot
        self.lic_hover = damp(self.lic_hover, 1.0 if lic_hot else 0.0, 14.0, dt)
        if clicked and lic_hot:
            _ui_sfx("ui_click")
            self._trigger_licenses()
            return

        # Bottom-center world switcher pill
        env_rect = rl.Rectangle(w * 0.5 - 105 * sc, h - 54 * sc, 210 * sc, 36 * sc)
        env_hot = rl.check_collision_point_rec(mouse, env_rect)
        self.env_hover = damp(self.env_hover, 1.0 if env_hot else 0.0, 14.0, dt)
        if rl.is_key_pressed(rl.KEY_B) or (clicked and env_hot):
            _ui_sfx("ui_click")
            self.app.set_env(self.app.env.next())
        self._layout_xmas(w, h, sc)
        self.xmas_btn.update(dt, mouse, clicked)

    def _layout_xmas(self, w: float, h: float, sc: float) -> None:
        """CHRISTMAS switch beside the world pill; it only applies to SKY."""
        self.xmas_btn.visible = self.app.env is Env.SKY
        self.xmas_btn.on = self.app.christmas
        self.xmas_btn.layout(self.app.font, w * 0.5 + 291 * sc, h - 48.5 * sc, sc)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()

        if self.quit_fade <= 0.5:
            menu_alpha = max(0.0, 1.0 - self.quit_fade * 2.0) * self.ui_fade
            quit_alpha = 0.0
        else:
            menu_alpha = 0.0
            quit_alpha = min(1.0, (self.quit_fade - 0.5) * 2.0)

        # Subtle top-left soft vignette so the title always reads crisply over Sky/Sea/Lava
        launch_t = self._launch_t if self._launching is not None else (self._lic_t if self._lic_launching else 0.0)
        diving = self._launching is not None and self._launching.key != "quit"
        banner_out = diving or self._lic_launching
        away = max(0.0, min(1.0, (launch_t - (0.04 if self._lic_launching else 0.14)) / 0.28)) if banner_out else 0.0
        away = away * away                                  # the title slides off identically on piece & LICENSES clicks
        rl.draw_rectangle_gradient_v(0, 0, int(w), int(h * 0.34), rl.Color(3, 3, 5, int(140 * (1.0 - away))),
                                     rl.Color(3, 3, 5, 0))

        # Top-Left Title Anchor (REALLY BIG chunky retro title — exact match with BootScene)
        tx = 42 * sc
        ty = 42 * sc - away * 260.0 * sc
        title_h = draw_title(self.app.assets, self.app.fonts.title, tx, ty, self.app.time, size=92.0, align="left")
        line_w = min(560 * sc, max(180.0, w - tx * 2))
        glow_line(tx + line_w * 0.5, ty + title_h + 10 * sc, line_w, config.RED_ACCENT, config.CYAN_ACCENT, 0.82)
        text(f, "楚河 · 漢界", tx + 4 * sc, ty + title_h + 22 * sc, 13 * sc, C(INLAY_BRASS, 0.84), spacing=2.0)

        if menu_alpha > 0.001:
            launch_u = min(1.0, launch_t / 0.22)
            if self._launching is None and not self._lic_launching and self.quit_fade > 0.0:
                launch_u = 0.0
            btn_f = get_button_font()
            seated = max(0.0, 1.0 - self.cam.pull * 4.0)           # labels wait for the camera to settle
            for node in self.nodes:
                p = node.piece
                if p.broken or p.wait > 0.0:
                    continue
                landed = max(0.0, 1.0 - p.y * 0.8)
                a = menu_alpha * seated * landed * self.board.alpha * (1.0 - launch_u)
                if a <= 0.01:
                    continue
                flare = node.hover
                lsz = float(max(10, round(node.label_size * sc * (0.96 + 0.08 * flare))))
                lsp = float(max(2, round(2.5 * sc)))
                lx, ly = float(round(node.cx)), float(round(node.cy))
                if flare > 0.05:
                    glow_text(btn_f, node.label, lx, ly, lsz, C((255, 248, 232), a), C(node.accent, a),
                              spacing=lsp, align="center", strength=0.7 * flare * a)
                else:
                    text(btn_f, node.label, lx, ly, lsz, C(config.TEXT, a), spacing=lsp, align="center")
                lw = measure(btn_f, node.label, lsz, lsp).x
                glow_line(lx, float(round(ly + lsz + 5.0 * sc)), (lw + 20.0 * sc) * (0.30 + 0.70 * flare),
                          node.accent, INLAY_BRASS, (0.28 + 0.72 * flare) * a)

            c0, c1 = self.CRACK
            crack = (launch_t - c0) / max(1e-4, c1 - c0)
            if diving and crack > 0.0:
                pt = rl.get_world_to_screen(rl.Vector3(*self.cam.goal), self.cam.cam)
                half_h = max(1.0, h * 0.5)
                origin = ((pt.x - w * 0.5) / half_h, (h * 0.5 - pt.y) / half_h)
                self.app.get_shatter().draw_cracks_masked(
                    self, min(1.0, crack), origin=origin, accent=self._launching.accent
                )

            # Minimal bottom bar (version | world pill | player name) + top-right LICENSES pill
            bar_a = menu_alpha * (1.0 - launch_u)
            if bar_a > 0.01:
                lic_r = self._licenses_rect(w, sc)
                draw_aero_panel(
                    lic_r,
                    alpha=bar_a * 0.90,
                    accent=config.GOLD if self.lic_hover > 0.1 else INLAY_BRASS,
                    tint="aqua" if self.lic_hover > 0.15 else "wood",
                    radius_px=8.0 * sc,
                    glow=0.22 + 0.65 * self.lic_hover,
                )
                # Mini carved scroll emblem on left of LICENSES label
                ix = lic_r.x + 15.0 * sc
                iy = lic_r.y + lic_r.height * 0.5
                iw, ih = 11.0 * sc, 13.0 * sc
                ic = C(config.GOLD if self.lic_hover > 0.15 else INLAY_BRASS, bar_a * 0.95)
                _C.DrawRectangleLinesEx((ix - iw * 0.5, iy - ih * 0.5, iw, ih), max(1.1, 1.3 * sc), ic)
                _C.DrawLineEx((ix - iw * 0.28, iy - ih * 0.16), (ix + iw * 0.28, iy - ih * 0.16), 1.0, ic)
                _C.DrawLineEx((ix - iw * 0.28, iy + ih * 0.14), (ix + iw * 0.22, iy + ih * 0.14), 1.0, ic)
                l_fs = fit_size(f, "LICENSES", 12.0 * sc, lic_r.width - 34.0 * sc, 1.0)
                l_m = measure(f, "LICENSES", l_fs, 1.0)
                text(f, "LICENSES", lic_r.x + 27.0 * sc + (lic_r.width - 32.0 * sc) * 0.5,
                     lic_r.y + (lic_r.height - l_m.y) * 0.5, l_fs,
                     C(config.GOLD if self.lic_hover > 0.15 else config.TEXT, bar_a),
                     spacing=1.0, shadow=False, align="center")

                # Top-right BGM indicator directly below LICENSES (follows identical bar_a fade animations)
                from ..music import bgm
                draw_main_menu_bgm_indicator(
                    f,
                    bgm.current_metadata(),
                    self._music_art,
                    w,
                    sc,
                    self.t,
                    lic_r,
                    alpha=bar_a,
                    content_alpha=self._bgm_content_fade,
                    scroll_t=self._bgm_scroll_t,
                )

                text(f, f"v{__version__}", 32 * sc, h - 34 * sc, 12 * sc, C(config.TEXT_FAINT, bar_a), spacing=1)
                pill = rl.Rectangle(w * 0.5 - 105 * sc, h - 54 * sc, 210 * sc, 36 * sc)
                draw_aero_panel(pill, alpha=bar_a * 0.9, accent=config.CYAN_ACCENT, tint="aqua",
                                roundness=0.5, glow=self.env_hover * 0.8)
                env_txt = self.app.env.title
                em = measure(f, env_txt, 14 * sc, 1.0)
                text(f, env_txt, w * 0.5, pill.y + (pill.height - em.y) * 0.5, 14 * sc,
                     C(config.TEXT, bar_a), spacing=1.0, shadow=False, align="center")
                self._layout_xmas(w, h, sc)
                self.xmas_btn.draw(f, bar_a)
                text(f, self.app.profile.name.upper(), w - 32 * sc, h - 36 * sc, 13 * sc,
                     C(INLAY_BRASS, bar_a * 0.92), spacing=1.0, align="right")

        # First-Boot Graphics Setup dialog (shown instead of menu buttons when config doesn't exist yet)
        if self.fb_fade > 0.005 and self.fb_rows:
            fa = self.fb_fade
            panel, ox, ow, top, row_step, sel_y_off = self._fb_metrics(w, h, sc)

            df = get_display_font()
            draw_aero_panel(panel, alpha=0.88 * fa, accent=INLAY_BRASS, tint="wood",
                            radius_px=12.0 * sc, corners=True)
            gs_sz = fit_size(df, "GRAPHICS SETUP", 30.0 * sc, ow, 2.0)
            title_w, _ = bold_glow_text(
                df, "GRAPHICS SETUP", ox, panel.y + 16.0 * sc, gs_sz,
                C(config.TEXT, fa), C(config.GOLD, fa), spacing=2.0, align="left", strength=0.45 * fa,
            )
            hdr_st = getattr(getattr(self.app, "hdr_ctrl", None), "status", None)
            sub_txt = "FIRST BOOT · MAX QUALITY" + (" · HDR DETECTED" if (hdr_st and hdr_st.supported) else "")
            hint_max_w = ow - title_w - 28.0 * sc
            if hint_max_w > 120.0 * sc:
                sub_sz = fit_size(f, sub_txt, 13.5 * sc, hint_max_w, 0.9)
                text(f, sub_txt, ox + ow, panel.y + 28.0 * sc, sub_sz, C(INLAY_BRASS, 0.90 * fa),
                     spacing=0.9, align="right")
            glow_line(ox + ow * 0.5, panel.y + 64.0 * sc, ow, config.RED_ACCENT, config.CYAN_ACCENT, 0.55 * fa)

            for i, row in enumerate(self.fb_rows):
                ry = top + i * row_step
                val_txt, col = row.value()
                row.selector.value = val_txt
                row.selector.color = col
                row.selector.disabled = row.enabled is not None and not row.enabled()
                row.selector.layout(f, ox, ry + sel_y_off, ow, 22.0 * sc, "left")
                lab_col = C((
                    config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * row.hover * 0.5,
                    config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * row.hover * 0.5,
                    config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * row.hover * 0.5,
                ), fa)
                lw_t, lh_t = text(f, row.label, ox, ry, 16.0 * sc, lab_col, spacing=1.4)
                row.help_badge.layout(ox + lw_t + 18.0 * sc, ry + lh_t * 0.48, sc)
                row.help_badge.draw(alpha=fa)
                row.selector.draw(f, alpha=fa)

            self.fb_confirm_btn.layout(panel.x + panel.width * 0.5, panel.y + panel.height - 38.0 * sc)
            self.fb_confirm_btn.draw(f, alpha=fa)
            if fa > 0.7:
                for row in self.fb_rows:
                    draw_tooltip_for(row.help_badge, sc)

        # Quit confirmation dialog (all internal elements anchored to panel.y so buttons never overflow)
        if quit_alpha > 0.001:
            panel = self._quit_panel_rect(w, h, sc)
            self.quit_column.layout(w * 0.5, panel.y + 166.0 * sc)
            draw_aero_panel(panel, alpha=quit_alpha * 0.95, accent=config.RED_ACCENT, tint="wood",
                            radius_px=12.0 * sc, glow=0.35 * quit_alpha, corners=True)
            df = get_display_font()
            q_sz = fit_size(df, "QUIT GAME?", 35.0 * sc, panel.width - 48.0 * sc, 3.0)
            bold_glow_text(df, "QUIT GAME?", w * 0.5, panel.y + 34.0 * sc, q_sz,
                           C(config.TEXT, quit_alpha), C(config.RED_ACCENT, quit_alpha), spacing=3.0)
            glow_line(w * 0.5, panel.y + 106.0 * sc, min(320 * sc, panel.width - 48 * sc),
                      config.RED_ACCENT, config.CYAN_ACCENT, 0.7 * quit_alpha)
            self.quit_column.draw(self.app.font, alpha=quit_alpha)
