"""Board phase: the 3D dual-plateau board, HUD and match flow for local and LAN play."""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl
from raylib import rl as RL_C

from .. import config
from ..battle.backdrop_world import (
    AmbientMotes,
    draw_board_sanctuary_model,
    draw_cinematic_sky,
    draw_colossal_backdrop,
    draw_sea_board_light_rays,
    load_backdrop_bundle,
    load_board_backdrop_bundle,
    load_board_sanctuary_model,
)
from ..core.inputs import DEFAULT_INPUTS
from ..core.scene import Scene
from ..game import Kind, Move, Side
from ..game.arena import select_arena
from ..net.link import PENDING_DUEL, MatchLink
from ..render import layout
from ..render.assets import SNOW_SLOT
from ..combat.audio import sfx
from ..render import christmas, festive
from ..render.atmosphere import apply_lightning_mood, get_atmosphere, get_board_atmosphere, get_board_lights, lerp_atmosphere
from ..render.board_clock import BoardClockView, board_target_x, clock_anchor_xz
from ..render.board_snow import SNOW_BOUNDS
from ..render.board_view import BoardView
from ..render.environment import Env
from ..render.rain import draw_sea_board_rain, sea_lightning_state
from ..render.snow import draw_sky_board_snow
from ..render.rain_audio import env_ambience
from ..render.world import OrbitCamera, draw_void, draw_water, shadow_pass
from ..ui.board_chat import BoardChat, captured_pieces_layout
from ..ui.widgets import (
    get_display_font,
    C,
    TextButton,
    Toasts,
    _ui_sfx,
    bold_glow_text,
    draw_aero_panel,
    draw_piece_icon,
    draw_slanted_panel,
    fit_size,
    get_cjk_font,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
    wrap_text,
)

DRAG_THRESHOLD_PX = 6.0
SNAP_RADIUS = layout.SNAP_RADIUS   # CLAUDE.md 12.3
BOARD_CAM_TARGET_Y = -1.35
BOARD_CAM_PITCH = 1.05
BOARD_CAM_DIST = 17.3


def check_timer_warnings(timer_minutes: int, remaining_secs: float, warned: set[int]) -> Optional[int]:
    """Return newly crossed low-time warning threshold in minutes (5 or 1), or None.

    - The 5-minute warning applies ONLY when the match timer is > 5 minutes (10/15/20m).
    - The 1-minute warning applies to all timed matches (> 0m).
    """
    if timer_minutes <= 0 or remaining_secs <= 0.0:
        return None
    if remaining_secs <= 60.0:
        if 1 not in warned:
            warned.add(1)
            warned.add(5)
            return 1
        return None
    if timer_minutes > 5 and remaining_secs <= 300.0:
        if 5 not in warned:
            warned.add(5)
            return 5
    return None
CHECK_CAM_DIST = 15.6     # the single framing a check / Flying General alignment zooms to
CHECK_CAM_PITCH = 0.97
RED_F = (1.0, 0.16, 0.29)
CYAN_F = (0.0, 0.9, 1.0)
GOLD_F = (1.0, 0.78, 0.36)


def side_color(side: Side):
    return config.RED_ACCENT if side is Side.RED else config.CYAN_ACCENT


class GameScene(Scene):
    def __init__(self, app, link: MatchLink) -> None:
        super().__init__(app)
        self.link = link
        self.env = getattr(link, "env", Env.SEA)
        festive.set_enabled(getattr(link, "christmas", False))
        if festive.active(self.env):
            christmas.prewarm()
        self.view = BoardView(self.env)
        self._clock_view = BoardClockView(self.env)
        self.toasts = Toasts()
        self.chat = BoardChat(self.env)
        self.selected: Optional[tuple] = None
        self.targets: list = []
        self.hover: Optional[tuple] = None
        self.peer_hover = None
        self.peer_selected = None
        self.overlay: Optional[str] = None     # None | "menu" | "over" | "peer_left"
        self.over_timer = 0.0
        self.notice = ""
        self.notice_t = 0.0
        # Drag & drop (CLAUDE.md 11.2) / sea casts (11.3)
        self.press: Optional[dict] = None      # {"sq", "mouse", "was_selected"} while LMB is held on a piece
        self.dragging = False
        self.cursor_world: Optional[tuple] = None
        self.drag_point: Optional[tuple] = None   # world (x, z) under the dragged piece
        self.scripted_drag: Optional[tuple] = None  # (square, world xz): automated tour holds a drag
        self.oob = False

        local = link.local_sides
        self.view_side = Side.BLACK if local == frozenset({Side.BLACK}) else Side.RED
        self.camera = OrbitCamera(target=(self._board_center_x(), BOARD_CAM_TARGET_Y, layout.CENTER_Z),
                                  yaw=self._yaw_for(self.view_side), pitch=1.30, dist=23.0, fovy=40.0)
        self.camera.set_goal(pitch=BOARD_CAM_PITCH, dist=self._board_cam_dist())
        if link.online:
            mine = link.local_sides and next(iter(link.local_sides))
            self.view.markers.local_color = RED_F if mine is Side.RED else CYAN_F
            self.view.markers.peer_color = CYAN_F if mine is Side.RED else RED_F
        else:
            self.view.markers.local_color = GOLD_F

        self._suspended = False      # True while an arena duel runs on top of this scene (15.1)
        self._duel_intro: Optional[dict] = None
        self._round_intro: Optional[dict] = None
        self._saved_board_cam: Optional[dict] = None
        self._base_mood = get_board_atmosphere(self.env)
        self.mood = self._base_mood
        self._board_backdrop = None
        self._board_sanctuary = None
        self.motes = AmbientMotes(
            count=75, seed=77,
            center=(layout.CENTER_X, 0.0, layout.CENTER_Z),
            span=11.0, y_range=(0.18, 4.8),
        )
        self._had_duel_target = False
        self._timer_warnings_fired: dict[Side, set[int]] = {Side.RED: set(), Side.BLACK: set()}
        self.resign_btn = TextButton("RESIGN", self.ask_resign, size=20, width=124)
        self.menu_btn = TextButton("MENU", self.open_menu, size=20, accent=config.CYAN_ACCENT,
                                   accent2=config.RED_ACCENT, width=116)
        self.overlay_btns: list[TextButton] = []
        self._pause_t = 0.0
        self._pause_settings_open = False
        self._settings_t = 0.0
        self._settings_view = None
        self._resign_from_pause = False

    def _ensure_cinematic_assets(self) -> None:
        a = getattr(self.app, "assets", None)
        if a is None or not getattr(a, "ready", False):
            return
        if self._board_backdrop is None:
            self._board_backdrop = load_board_backdrop_bundle(a, self.env)
        if self._board_sanctuary is None:
            self._board_sanctuary = load_board_sanctuary_model(a, self.env)

    def _trigger_camera_drama(self, strength: float = 0.85) -> None:
        """Camera beat on Check or Flying General alignment: zoom to ONE fixed framing.

        Repeated checks never stack (each used to zoom a little further in); if the camera
        is already at the check framing, nothing happens - no zoom and no shake."""
        cam = self.camera
        if (abs(cam.goal_dist - CHECK_CAM_DIST) < 0.05 and abs(cam.goal_pitch - CHECK_CAM_PITCH) < 0.01):
            return
        cam.set_goal(dist=CHECK_CAM_DIST, pitch=CHECK_CAM_PITCH)
        cam.add_shake(0.08 * strength)

    def _board_center_x(self) -> float:
        return board_target_x(self.view_side, getattr(self.link, "clock_enabled", False))

    def _board_cam_dist(self) -> float:
        return BOARD_CAM_DIST

    def _check_local_timer_warnings(self) -> None:
        if not self._clock_running() or not hasattr(self.link, "clock_remaining"):
            return
        turn = self.match.turn
        if turn not in self.link.local_sides:
            return
        timer_min = int(getattr(self.link, "timer_minutes", 0))
        rem = float(self.link.clock_remaining.get(turn, 0.0))
        hit = check_timer_warnings(timer_min, rem, self._timer_warnings_fired[turn])
        if hit == 5:
            sfx("ult_ready", 0.72)
            self.toasts.push("5 MINUTES REMAINING", "keep an eye on your clock", config.GOLD, 3.0)
        elif hit == 1:
            sfx("telegraph_ult", 0.85)
            self.toasts.push("1 MINUTE REMAINING", "your time is running low!", config.RED_ACCENT, 3.2)

    def _clock_running(self) -> bool:
        """True only while a player is actively on the board to move with no animations running."""
        return (
            bool(getattr(self.link, "clock_enabled", False))
            and not self.match.over
            and self._round_intro is None
            and self._duel_intro is None
            and not self._suspended
            and getattr(self.link, "duel", None) is None
            and not getattr(self.link, "awaiting_duel", False)
            and not self.view.busy
            and not getattr(self.app.scenes, "transitioning", False)
            and self.overlay not in ("over", "peer_left")
        )

    def _start_round_intro(self) -> None:
        """Fast, fluid, cinematic sweeping crane reveal with velvet-smooth asymptotic landing."""
        end_yaw = self._yaw_for(self.view_side)
        start_yaw = end_yaw + 1.90   # ~109 deg sweeping reveal showcasing the backdrop
        start_pitch = 0.42           # low dramatic horizon glance that lifts naturally into play view
        start_dist = 27.5
        start_ty = 1.35
        start_fovy = 47.0
        end_tx = self._board_center_x()
        end_dist = self._board_cam_dist()
        self._round_intro = {
            "t": 0.0,
            "dur": 2.65,
            "start_yaw": start_yaw,
            "end_yaw": end_yaw,
            "start_pitch": start_pitch,
            "end_pitch": BOARD_CAM_PITCH,
            "start_dist": start_dist,
            "end_dist": end_dist,
            "start_tx": layout.CENTER_X,
            "end_tx": end_tx,
            "start_ty": start_ty,
            "end_ty": BOARD_CAM_TARGET_Y,
            "start_fovy": start_fovy,
            "end_fovy": 40.0,
        }
        self.camera.target = [layout.CENTER_X, start_ty, layout.CENTER_Z]
        self.camera.yaw = self.camera.goal_yaw = start_yaw
        self.camera.pitch = self.camera.goal_pitch = start_pitch
        self.camera.dist = self.camera.goal_dist = start_dist
        self.camera.fovy = start_fovy
        self.camera.update(0.0)

    def _cancel_round_intro(self) -> None:
        """Hand camera cleanly back to the player if they orbit/zoom/reset during the opening sweep."""
        if self._round_intro is None:
            return
        self._round_intro = None
        self.camera.target = [self._board_center_x(), BOARD_CAM_TARGET_Y, layout.CENTER_Z]
        self.camera.fovy = 40.0
        self.camera.goal_yaw = self.camera.yaw
        self.camera.goal_pitch = min(1.45, max(0.35, self.camera.pitch))
        self.camera.goal_dist = min(26.0, max(8.0, self.camera.dist))

    def _save_board_camera(self) -> None:
        """Remember the player's current board camera orientation so it restores accurately after combat."""
        if self._round_intro is not None:
            ri = self._round_intro
            self._saved_board_cam = {
                "yaw": ri["end_yaw"],
                "pitch": ri["end_pitch"],
                "dist": ri["end_dist"],
                "target": [ri.get("end_tx", self._board_center_x()), ri["end_ty"], layout.CENTER_Z],
                "fovy": ri["end_fovy"],
            }
            self._round_intro = None
        else:
            self._saved_board_cam = {
                "yaw": self.camera.goal_yaw,
                "pitch": self.camera.goal_pitch,
                "dist": self.camera.goal_dist,
                "target": list(self.camera.target),
                "fovy": 40.0,
            }

    # -- lifecycle ------------------------------------------------------------
    def enter(self) -> None:
        festive.set_enabled(getattr(self.link, "christmas", False))
        self._ensure_cinematic_assets()
        self.app.assets.set_piece_style(getattr(self.link, "piece_style", "text"))
        self.mood = self._base_mood
        self.app.cinematic_mood = self.mood
        self.app.cinematic_letterbox = 0.0
        if self._suspended:
            # Back from an arena duel: emerge gracefully into the player's exact pre-battle camera angle.
            self._suspended = False
            self._duel_intro = None
            self._round_intro = None
            self.view.duel_intro = None
            saved = self._saved_board_cam
            self._saved_board_cam = None
            if saved is not None:
                tgt = list(saved["target"])
                yaw = saved["yaw"]
                pitch = saved["pitch"]
                dist = saved["dist"]
                fovy = saved["fovy"]
            else:
                tgt = [self._board_center_x(), BOARD_CAM_TARGET_Y, layout.CENTER_Z]
                yaw = self._yaw_for(self.view_side)
                pitch = BOARD_CAM_PITCH
                dist = self._board_cam_dist()
                fovy = 40.0
            self.camera.fovy = fovy
            self.camera.target = tgt
            self.camera.yaw = self.camera.goal_yaw = yaw
            self.camera.goal_pitch = pitch
            self.camera.goal_dist = dist
            self.camera.pitch = max(0.35, pitch - 0.04)
            self.camera.dist = max(8.0, dist - 1.2)
            self.camera.update(0.0)
            rl.enable_cursor()                 # the board never captures the mouse (16.6)
            if self.link.match.over and self.overlay is None:
                self._build_overlay()
            return
        self.view.sync(self.link.match.board)
        self._start_round_intro()
        self.toasts.push("BATTLE BEGINS", f"{self.link.names[Side.RED].upper()}  vs  {self.link.names[Side.BLACK].upper()}",
                         config.GOLD, 2.6)

    def exit(self) -> None:
        if self._suspended:
            return            # the duel scene keeps the link alive and hands it back
        env_ambience.set_env(None, 0.0)
        self.view.debris.unload()
        self.app.cinematic_mood = None
        self.app.cinematic_letterbox = 0.0
        if getattr(self.app, "assets", None) is not None and getattr(self.app.assets, "ready", False):
            self.app.assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        self.app.assets.set_calm_rects([])
        self.app.reset_piece_style_to_default()
        self.app.reset_christmas()
        self.link.close()

    def _begin_duel_intro(self, duel) -> None:
        if self._duel_intro is not None:
            return
        self._save_board_camera()
        self._cancel_drag()
        self._clear_selection()
        self.chat.close(play_sfx=False)
        self.overlay = None
        self._pause_settings_open = False
        self._resign_from_pause = False
        self._pause_t = 0.0
        self._settings_t = 0.0
        att_sq = (duel.move.fx, duel.move.fy)
        def_sq = (duel.move.tx, duel.move.ty)
        local_side = getattr(self.link, "local_side", duel.attacker_side)
        local_sq = att_sq if duel.attacker_side is local_side else def_sq
        remote_sq = def_sq if local_sq == att_sq else att_sq
        local_vis = self.view.visual_at(local_sq)
        remote_vis = self.view.visual_at(remote_sq)
        if local_vis is None or remote_vis is None:
            self._start_duel(duel)
            return
        left_start = tuple(local_vis.pos)
        right_start = tuple(remote_vis.pos)
        mid = (0.5 * (left_start[0] + right_start[0]), 6.0, 0.5 * (left_start[2] + right_start[2]))
        cam_yaw = self.camera.yaw
        hf = layout.handoff_frame(mid, cam_yaw)
        p0 = self.camera.cam.position
        t0 = self.camera.cam.target
        self.view.duel_intro = {
            "sqs": (att_sq, def_sq),
            "left_sq": local_sq,
            "right_sq": remote_sq,
            "left_start": left_start,
            "right_start": right_start,
            "left_goal": hf["left_pos"],
            "right_goal": hf["right_pos"],
            "cam_yaw": cam_yaw,
            "right_xz": hf["right_xz"],
            "progress": 0.0,
        }
        target_arena = select_arena(duel.move.tx, duel.move.ty)
        target_mood = get_atmosphere(self.env, target_arena)
        self._duel_intro = {
            "duel": duel,
            "t": 0.0,
            "dur": 0.75,
            "preloaded": False,
            "target_arena": target_arena,
            "start_mood": self.mood,
            "target_mood": target_mood,
            "start_pos": (p0.x, p0.y, p0.z),
            "start_target": (t0.x, t0.y, t0.z),
            "start_fovy": float(self.camera.cam.fovy),
            "end_pos": hf["cam_pos"],
            "end_target": hf["cam_target"],
            "end_fovy": hf["fovy"],
        }
        sfx("piece_pick")

    def _start_duel(self, duel, instant: bool = False) -> None:
        """Every capture becomes a 3D arena duel (CLAUDE.md 15.1)."""
        from ..battle.scene import DuelScene

        if self._saved_board_cam is None:
            self._save_board_camera()
        self._cancel_drag()
        self._clear_selection()
        self.chat.close(play_sfx=False)
        self._suspended = True
        self.app.go(DuelScene.networked(self.app, self.link, duel, self), instant=instant)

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
        if sq != self.selected:
            sfx("piece_pick")                          # (31) the piece lifts off the board
        self.selected = sq
        self.targets = self.match.targets(*sq)

    # -- actions ------------------------------------------------------------
    def open_menu(self) -> None:
        if self.overlay is None:
            self._cancel_round_intro()
            self.chat.close(play_sfx=False)
            self.overlay = "menu"
            self._pause_settings_open = False
            self._resign_from_pause = False
            self._build_overlay()

    def _open_pause_settings(self) -> None:
        if self.overlay != "menu":
            return
        if self._settings_view is None:
            from .settings import SettingsScene

            self._settings_view = SettingsScene(
                self.app, on_back=self._close_pause_settings, embedded=True
            )
        self._pause_settings_open = True

    def _close_pause_settings(self) -> None:
        self._pause_settings_open = False

    def ask_resign(self) -> None:
        if self.overlay is None and not self.match.over:
            self.chat.close(play_sfx=False)
            self._resign_from_pause = False
            self.overlay = "resign"
            self._build_overlay()

    def _ask_resign_from_pause(self) -> None:
        if not self.match.over:
            self._pause_settings_open = False
            self._resign_from_pause = True
            self.overlay = "resign"
            self._build_overlay()

    def _do_resign(self) -> None:
        side = self.match.turn if not self.link.online else next(iter(self.link.local_sides))
        self.link.resign(side)
        self._pause_settings_open = False
        self._resign_from_pause = False
        self.overlay = None

    def _rematch(self) -> None:
        self.link.request_rematch()
        self._build_overlay()

    def _leave(self) -> None:
        self.app.go_menu()

    def _close_overlay(self) -> None:
        if self.overlay == "resign" and self._resign_from_pause:
            self._resign_from_pause = False
            self.overlay = "menu"
            self._build_overlay()
            return
        self._pause_settings_open = False
        self._resign_from_pause = False
        self.overlay = None

    def _pause_slate_u(self) -> float:
        u_p = max(0.0, min(1.0, self._pause_t))
        ease_p = u_p * u_p * (3.0 - 2.0 * u_p)
        u_s = max(0.0, min(1.0, self._settings_t))
        ease_s = u_s * u_s * (3.0 - 2.0 * u_s)
        return ease_p * (1.0 - ease_s)

    def _layout_pause_btns(self, w: float, h: float, sc: float) -> None:
        slate_u = self._pause_slate_u()
        slide_x = (1.0 - slate_u) * (-72.0 * sc)
        bx = 64.0 * sc + slide_x
        top = h * 0.36
        for i, b in enumerate(self.overlay_btns):
            b.layout(bx, top + i * 62.0 * sc)

    def _overlay_card_rect(self, w: float, h: float, sc: float) -> rl.Rectangle:
        n_btns = max(1, len(self.overlay_btns))
        card_w = min(float(w) - 36.0, 660.0 * sc)
        card_h = max(360.0 * sc, (230.0 + n_btns * 72.0) * sc)
        return rl.Rectangle(w * 0.5 - card_w * 0.5, (h - card_h) * 0.5, card_w, card_h)

    def _layout_overlay_btns(self, w: float, h: float, sc: float) -> rl.Rectangle:
        card = self._overlay_card_rect(w, h, sc)
        n_btns = max(1, len(self.overlay_btns))
        step = 68.0 * sc
        start_y = card.y + card.height - 46.0 * sc - (n_btns - 1) * step
        for i, b in enumerate(self.overlay_btns):
            b.layout(w * 0.5, start_y + i * step)
        return card

    def _build_overlay(self) -> None:
        o = self.overlay
        if o == "menu":
            leave_label = "FORFEIT & LEAVE" if self.link.online and not self.match.over else "LEAVE MATCH"
            btns = [
                TextButton("RESUME", self._close_overlay, size=32, accent=config.RED_ACCENT, width=290, align="left"),
                TextButton("SETTINGS", self._open_pause_settings, size=30, accent=config.GOLD, width=290, align="left"),
            ]
            if not self.match.over:
                btns.append(TextButton("RESIGN", self._ask_resign_from_pause, size=30,
                                       accent=config.CYAN_ACCENT, width=290, align="left"))
            btns.append(TextButton(leave_label, self._leave, size=30,
                                   accent=(255, 92, 92, 255), width=290, align="left"))
            self.overlay_btns = btns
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
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        if o == "menu":
            self._layout_pause_btns(w, h, sc)
        else:
            self._layout_overlay_btns(w, h, sc)

    def is_capturing_input(self) -> bool:
        if self.overlay is None and self.chat.capturing:
            return True
        return bool(
            self.overlay == "menu"
            and self._pause_settings_open
            and self._settings_view is not None
            and self._settings_view.is_capturing_input()
        )

    def handle_escape(self) -> bool:
        if self._duel_intro is not None:
            return True
        if self.overlay is None and self.chat.open:
            self.chat.close(play_sfx=True)
            return True
        if self.overlay == "menu":
            if self._pause_settings_open and self._settings_view is not None:
                return self._settings_view.handle_escape()
            _ui_sfx("menu_boom")
            self._close_overlay()
            return True
        if self.overlay == "resign":
            _ui_sfx("menu_boom")
            self._close_overlay()
            return True
        if self.overlay is None:
            if self.dragging:
                self._cancel_drag()
            if self.selected:
                self._clear_selection()
            _ui_sfx("menu_boom")
            self.open_menu()
            return True
        return False

    def _apply_pause_camera(self, w: float, h: float) -> None:
        """Smoothly rotate to a flat 2D-parallel overhead view when paused, and center it for Settings."""
        u_p = max(0.0, min(1.0, self._pause_t))
        if u_p <= 0.001:
            return
        ease_p = u_p * u_p * (3.0 - 2.0 * u_p)
        u_s = max(0.0, min(1.0, self._settings_t))
        ease_s = u_s * u_s * (3.0 - 2.0 * u_s)

        yaw_flat = self._yaw_for(self.view_side)
        fov_flat = 36.0
        tan_half = math.tan(math.radians(fov_flat * 0.5))
        aspect = max(0.5, float(w) / max(1.0, float(h)))

        board_half_x = (layout.BOUNDS[1] - layout.BOUNDS[0]) * 0.5
        board_half_z = (layout.BOUNDS[3] - layout.BOUNDS[2]) * 0.5
        dist_for_h = (board_half_z / 0.78) / tan_half
        avail_w_frac = 0.58 + (0.86 - 0.58) * ease_s
        dist_for_w = (board_half_x / (0.5 * avail_w_frac)) / max(1e-4, tan_half * aspect)
        flat_dist = max(dist_for_h, dist_for_w)

        half_h_span = flat_dist * tan_half * aspect
        pause_shift = 0.34 * half_h_span * (1.0 - ease_s)
        right_x = math.cos(yaw_flat)
        right_z = -math.sin(yaw_flat)

        t0_x, t0_y, t0_z = self.camera.target
        t1_x = layout.CENTER_X - right_x * pause_shift
        t1_y = 0.0
        t1_z = layout.CENTER_Z - right_z * pause_shift

        tx = t0_x + (t1_x - t0_x) * ease_p
        ty = t0_y + (t1_y - t0_y) * ease_p
        tz = t0_z + (t1_z - t0_z) * ease_p

        cur_yaw = self.camera.yaw
        d_yaw = (yaw_flat - cur_yaw + math.pi) % (2.0 * math.pi) - math.pi
        y = cur_yaw + d_yaw * ease_p
        p = self.camera.pitch + (math.pi * 0.5 - self.camera.pitch) * ease_p
        d = self.camera.dist + (flat_dist - self.camera.dist) * ease_p
        cp, sp = math.cos(p), math.sin(p)

        self.camera.cam.position = rl.Vector3(
            tx + d * cp * math.sin(y),
            ty + d * sp,
            tz + d * cp * math.cos(y),
        )
        self.camera.cam.target = rl.Vector3(tx, ty, tz)
        self.camera.cam.up = rl.Vector3(-sp * math.sin(y), cp, -sp * math.cos(y))
        self.camera.cam.fovy = self.camera.fovy + (fov_flat - self.camera.fovy) * ease_p

    # -- link events ------------------------------------------------------------
    def _on_link_events(self) -> None:
        duel = None
        for ev in self.link.poll():
            k = ev.kind
            if k == "move":
                self.view.play(ev.record, ev.data.get("drop"))
                self._clear_selection() if self.selected and self.match.board.get(*self.selected) is None else None
                if self.selected:
                    self._select(self.selected)
            elif k in ("resync", "new_game"):
                if k == "new_game":
                    self.view.new_round(self.match.board)   # residue lasts one round (12.4)
                else:
                    self.view.sync(self.match.board)
                self._clear_selection()
                self.over_timer = 0.0
                if k == "new_game":
                    self.overlay = None
                    self._pause_settings_open = False
                    self._resign_from_pause = False
                    self._timer_warnings_fired = {Side.RED: set(), Side.BLACK: set()}
                    self._start_round_intro()
                    self.chat.push_system("New battle started")
                    self.toasts.push("NEW BATTLE", "the board is reset", config.GOLD)
            elif k == "hover":
                self.peer_selected = ev.data.get("sel")
                self.peer_hover = ev.data.get("cur")
            elif k == "peer_left":
                self.peer_hover = self.peer_selected = None
                self.chat.close(play_sfx=False)
                self._pause_settings_open = False
                self._resign_from_pause = False
                if self.match.over:
                    self._build_overlay()
                else:
                    self.overlay = "peer_left"
                    self._build_overlay()
                self._say(ev.data.get("reason", "opponent left"))
            elif k == "chat":
                is_local = bool(ev.data.get("local", False))
                self.chat.push_message(
                    str(ev.data.get("sender", "")),
                    str(ev.data.get("text", "")),
                    side=ev.data.get("side"),
                    local=is_local,
                )
                if not is_local:
                    sfx("ui_click", 0.65, pitch=1.18)
            elif k == "rematch_offer":
                self.toasts.push("REMATCH?", f"{self.link.names[next(iter(self.link.local_sides)).opponent]} wants another battle",
                                 config.CYAN_ACCENT)
                if self.overlay == "over":
                    self._build_overlay()
            elif k == "resigned":
                side = ev.data["side"]
                self.toasts.push(f"{side.label} RESIGNS", "", side_color(side))
            elif k == "timeout":
                side = ev.data["side"]
                sfx("piece_break", 0.85)
                self.toasts.push(f"{side.label} OUT OF TIME",
                                 f"{side.opponent.label} WINS ON TIME",
                                 side_color(side.opponent), 2.6)
            elif k == "notice":
                self._say(ev.data.get("text", ""))
            elif k == "duel_start":
                duel = ev.data["duel"]
        if duel is not None and self._duel_intro is None:
            self._begin_duel_intro(duel)

    def _is_icon_mode(self) -> bool:
        return getattr(self.app.assets, "piece_style", "text") == "icon"

    def _ui_icon(self, kind: Kind):
        texs = getattr(self.app.assets, "ui_icon_tex", None)
        return texs.get(kind) if texs else None

    def _on_view_events(self, events) -> None:
        icon_mode = self._is_icon_mode()
        for kind, rec in events:
            if kind == "impact":
                sfx("piece_break")                     # (31) a piece shatters
                sfx("piece_crack", 0.8)
                self.camera.add_shake(0.18 if not rec.flying_general else 0.35)
                if rec.flying_general:
                    self.toasts.push("FLYING GENERAL VICTORY",
                                     f"{rec.piece.side.label} {rec.piece.name.upper()} CLAIMS THE THRONE",
                                     config.RED_ACCENT)
                elif rec.arena is not None and rec.captured is not None:
                    ico = self._ui_icon(rec.piece.kind) if icon_mode else None
                    title = "CLAIMS THE SQUARE" if ico is not None else f"{rec.piece.glyph}  CLAIMS THE SQUARE"
                    self.toasts.push(title,
                                     f"{rec.captured.side.label} {rec.captured.name.upper()} SHATTERED",
                                     side_color(rec.piece.side), 1.8, icon_tex=ico)
                elif rec.duel_lost:
                    ico = self._ui_icon(rec.piece.kind) if icon_mode else None
                    title = "REPELLED" if ico is not None else f"{rec.piece.glyph}  REPELLED"
                    self.toasts.push(title, "the defender holds its square",
                                     side_color(rec.piece.side.opponent), 1.8, icon_tex=ico)
            elif kind == "promoted":
                ico = self._ui_icon(Kind.QUEEN) if icon_mode else None
                sub = "the Soldier awakens" if ico is not None else "龍  ·  the Soldier awakens"
                self.toasts.push("PROMOTED TO DRAGON", sub, config.GOLD, icon_tex=ico)
            elif kind == "landed":
                sfx("piece_place")                     # (31) wood on wood
                if rec.gives_check and not self.match.over:
                    self._trigger_camera_drama(0.85)
                    self.toasts.push("CHECK", f"{rec.piece.side.opponent.label} GENERAL THREATENED", config.RED_ACCENT, 1.6)
            elif kind == "splash":
                if self.env is Env.SKY:
                    sfx("dash", 0.9, pitch=0.55)       # (31) a long whoosh down past the plateau
                self.camera.add_shake(0.10)
                ico = self._ui_icon(rec.piece.kind) if icon_mode else None
                if rec.piece.kind is Kind.GENERAL:
                    sub = (f"{rec.piece.side.label} {rec.piece.name.upper()} {self._fate}"
                           if ico is not None else f"{rec.piece.side.label} {rec.piece.glyph} {self._fate}")
                    self.toasts.push(f"GENERAL LOST TO THE {self._abyss}", sub,
                                     config.RED_ACCENT, 2.6, icon_tex=ico)
                else:
                    title = f"CAST INTO THE {self._abyss}" if ico is not None else f"{rec.piece.glyph}  CAST INTO THE {self._abyss}"
                    self.toasts.push(title, f"{rec.piece.side.label} {rec.piece.name.upper()} IS LOST",
                                     config.CYAN_ACCENT, 1.8, icon_tex=ico)

    def _face(self, side: Side) -> None:
        self.view_side = side
        self.camera.set_goal(yaw=self._yaw_for(side))

    # -- update -----------------------------------------------------------------
    def update(self, dt: float) -> None:
        q = getattr(self.app, "quality_preset", None)
        q_tier = q.tier if q is not None else 2
        mote_ratio = q.mote_ratio if q is not None else 1.0
        self.view.quality_tier = q_tier
        self.view.splash.quality_tier = q_tier
        if hasattr(self.link, "tick_clock"):
            self.link.tick_clock(dt, self._clock_running())
        self._check_local_timer_warnings()
        self._on_link_events()
        self._on_view_events(self.view.update(dt))
        if hasattr(self.link, "clock_remaining"):
            self._clock_view.update(
                dt,
                env=self.env,
                enabled=bool(getattr(self.link, "clock_enabled", False)),
                timer_minutes=int(getattr(self.link, "timer_minutes", 0)),
                red_secs=self.link.clock_remaining.get(Side.RED, 0.0),
                black_secs=self.link.clock_remaining.get(Side.BLACK, 0.0),
                active_side=self.match.turn,
                running=self._clock_running(),
                view_side=self.view_side,
            )
        if self._duel_intro is not None:
            intro = self._duel_intro
            intro["t"] += dt
            if not intro["preloaded"] and intro["t"] > 0.02:
                intro["preloaded"] = True
                if hasattr(self.app, "get_combat_assets"):
                    duel = intro["duel"]
                    att_p = self.match.board.get(duel.move.fx, duel.move.fy)
                    def_p = self.match.board.get(duel.move.tx, duel.move.ty)
                    if att_p is not None and def_p is not None:
                        self.app.get_combat_assets(preload=False).ensure_duel_ready((att_p.kind, def_p.kind))
                if getattr(self.app, "assets", None) is not None and getattr(self.app.assets, "ready", False):
                    load_backdrop_bundle(self.app.assets, intro["target_arena"], env=self.env)
            p = min(1.0, intro["t"] / intro["dur"])
            e = p * p * (3.0 - 2.0 * p)
            # Zero-pop atmosphere morph into exact target arena preset before Frame 0 of DuelScene
            self.mood = lerp_atmosphere(intro["start_mood"], intro["target_mood"], e)
            self.app.cinematic_mood = self.mood
            # Slide widescreen black cinematic letterbox bars in immediately when the capture happens!
            lb = min(1.0, intro["t"] / 0.28)
            self.app.cinematic_letterbox = lb * lb * (3.0 - 2.0 * lb)
            self.motes.update(dt, self.mood, ratio=mote_ratio)
            if self.view.duel_intro is not None:
                self.view.duel_intro["progress"] = p
            sp, ep = intro["start_pos"], intro["end_pos"]
            st, et = intro["start_target"], intro["end_target"]
            self.camera.cam.position = rl.Vector3(*(sp[i] + (ep[i] - sp[i]) * e for i in range(3)))
            self.camera.cam.target = rl.Vector3(*(st[i] + (et[i] - st[i]) * e for i in range(3)))
            self.camera.cam.fovy = intro["start_fovy"] + (intro["end_fovy"] - intro["start_fovy"]) * e
            if p >= 1.0:
                duel = intro["duel"]
                self._duel_intro = None
                self.view.duel_intro = None
                self._start_duel(duel, instant=True)
            return
        if self.env is Env.SEA:
            flash, l_seed, l_id = sea_lightning_state(self.app.time)
            if flash > 0.005:
                if getattr(self, "_last_strike_id", None) != l_id:
                    self._last_strike_id = l_id
                    cp, ct = self.camera.cam.position, self.camera.cam.target
                    cam_az = math.atan2(ct.z - cp.z, ct.x - cp.x)
                    self._strike_az = cam_az + (l_seed - 0.5) * 1.15
                self.mood = apply_lightning_mood(self._base_mood, flash, l_seed, getattr(self, "_strike_az", -1.5708))
            else:
                self.mood = self._base_mood
            env_ambience.set_env(Env.SEA, 0.40, lightning=flash, strike_id=l_id)
        elif self.env is Env.LAVA:
            self.mood = self._base_mood
            env_ambience.set_env(Env.LAVA, 0.28)
        else:
            self.mood = self._base_mood
            env_ambience.set_env(Env.SKY, 0.26)
        self.app.cinematic_mood = self.mood
        self.motes.update(dt, self.mood, ratio=mote_ratio)
        # Smooth pause camera + embedded settings transitions
        pause_goal = 1.0 if self.overlay == "menu" else 0.0
        self._pause_t += (pause_goal - self._pause_t) * min(1.0, dt * 8.0)
        if abs(self._pause_t - pause_goal) < 0.002:
            self._pause_t = pause_goal

        settings_goal = 1.0 if (self.overlay == "menu" and self._pause_settings_open) else 0.0
        self._settings_t += (settings_goal - self._settings_t) * min(1.0, dt * 9.0)
        if abs(self._settings_t - settings_goal) < 0.002:
            self._settings_t = settings_goal

        if self._round_intro is not None:
            ri = self._round_intro
            ri["t"] += dt
            p = min(1.0, ri["t"] / ri["dur"])
            # Quartic asymptotic landing: velocity, acceleration, and jerk all decay smoothly to 0
            # at p=1.0 so the transition from spinning to still is completely seamless.
            inv = 1.0 - p
            e_yaw = 1.0 - inv ** 4.0
            e_dist = 1.0 - inv ** 3.8
            e_lift = 1.0 - inv ** 3.6
            self.camera.yaw = self.camera.goal_yaw = ri["start_yaw"] + (ri["end_yaw"] - ri["start_yaw"]) * e_yaw
            self.camera.dist = self.camera.goal_dist = ri["start_dist"] + (ri["end_dist"] - ri["start_dist"]) * e_dist
            self.camera.pitch = self.camera.goal_pitch = ri["start_pitch"] + (ri["end_pitch"] - ri["start_pitch"]) * e_lift
            self.camera.target[0] = ri["start_tx"] + (ri["end_tx"] - ri["start_tx"]) * e_dist
            self.camera.target[1] = ri["start_ty"] + (ri["end_ty"] - ri["start_ty"]) * e_lift
            base_fov = ri["start_fovy"] + (ri["end_fovy"] - ri["start_fovy"]) * e_dist
            # sin^2 has exact 0.0 derivative at p=0 and p=1 (no abrupt zoom stop!)
            breath = math.sin(p * math.pi)
            self.camera.fovy = base_fov + 2.6 * (breath * breath)
            self.camera.update(0.0)
            if p >= 1.0:
                self.camera.fovy = ri["end_fovy"]
                self.camera.target[0] = ri["end_tx"]
                self._round_intro = None
        else:
            goal_tx = self._board_center_x()
            self.camera.target[0] += (goal_tx - self.camera.target[0]) * min(1.0, dt * 7.0)
            self.camera.update(dt)
        self._apply_pause_camera(float(rl.get_screen_width()), float(rl.get_screen_height()))
        self.toasts.update(dt)
        self.notice_t = max(0.0, self.notice_t - dt)

        if self.match.over and self.overlay in (None, "menu", "resign") and not self.view.busy:
            self.over_timer += dt
            if self.over_timer > 0.9:
                self.chat.close(play_sfx=False)
                self._pause_settings_open = False
                self._resign_from_pause = False
                self.overlay = "over"
                self._build_overlay()
                self._clear_selection()

        mouse = rl.get_mouse_position()
        clicked = rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
        font = self.app.font
        if self.app.scenes.transitioning:
            return

        if self.overlay == "menu":
            w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
            sc = ui_scale()
            self.chat.update(
                dt, w, h, sc, mouse, False, 0.0,
                chat_hotkey_pressed=False, on_send=self.link.send_chat, allow_open=False,
            )
            if self._pause_settings_open and self._settings_view is not None:
                self._settings_view.update(dt)
            else:
                self._layout_pause_btns(w, h, sc)
                if self._settings_t < 0.35:
                    for b in self.overlay_btns:
                        if b.update(font, dt, mouse, clicked):
                            break
            self.hover = None
        elif self.overlay is not None:
            w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
            sc = ui_scale()
            self.chat.update(
                dt, w, h, sc, mouse, False, 0.0,
                chat_hotkey_pressed=False, on_send=self.link.send_chat, allow_open=False,
            )
            self._layout_overlay_btns(w, h, sc)
            for b in self.overlay_btns:
                b.update(font, dt, mouse, clicked)
            self.hover = None
        else:
            inputs = getattr(self.app, "inputs", DEFAULT_INPUTS)
            w, h = rl.get_screen_width(), rl.get_screen_height()
            sc = ui_scale()
            wheel = rl.get_mouse_wheel_move()
            self.resign_btn.enabled = not self.match.over
            self.resign_btn.layout(w - 230 * sc, h - 48 * sc)
            self.menu_btn.layout(w - 90 * sc, h - 48 * sc)
            ui_hit = self.resign_btn.update(font, dt, mouse, clicked) or self.menu_btn.update(font, dt, mouse, clicked)
            chat_hotkey = (not self.chat.open) and (not self.dragging) and inputs.is_pressed("board_chat")
            chat_res = self.chat.update(
                dt, float(w), float(h), sc, mouse, clicked and not ui_hit, wheel,
                chat_hotkey_pressed=chat_hotkey,
                on_send=self.link.send_chat,
                can_send=self.link.board_channel_open,
                allow_open=(self.overlay is None and self._duel_intro is None),
                dragging_piece=self.dragging,
                passthrough_rects=(self.resign_btn.rect, self.menu_btn.rect),
            )
            if chat_res.opened_now:
                self._cancel_drag()
            chat_blocks_keys = chat_res.capturing or chat_res.opened_now or chat_res.closed_now
            over_ui = self.resign_btn.hovered or self.menu_btn.hovered or chat_res.hovered
            ui_hit = ui_hit or chat_res.consumed_click
            sel_pressed = (not chat_blocks_keys) and inputs.is_pressed("board_select")
            sel_down = (not chat_blocks_keys) and inputs.is_down("board_select")
            hit = None if (over_ui or chat_blocks_keys) else self.camera.ray_plane(mouse, layout.BOARD_TOP)
            self.cursor_world = hit
            self.oob = not over_ui and not chat_blocks_keys and (hit is None or not layout.in_bounds(*hit))
            self.hover = None if (over_ui or chat_blocks_keys) else self.view.pick(self.camera, mouse)
            if sel_pressed and not ui_hit and not over_ui:
                self._press(mouse, hit)
            if self.scripted_drag is not None:
                sq, pt = self.scripted_drag
                if self.press is None:
                    self._select(sq)
                    self.press = {"sq": sq, "mouse": (mouse.x, mouse.y), "was_selected": False}
                self.dragging = True
                self.view.drag = (sq, pt)
                self.drag_point = pt
                self.oob = not layout.in_bounds(*pt)
            elif self.press is not None:
                if sel_down:
                    pm = self.press["mouse"]
                    if not self.dragging and math.hypot(mouse.x - pm[0], mouse.y - pm[1]) > DRAG_THRESHOLD_PX:
                        self.dragging = True
                    if self.dragging:
                        follow = self.camera.ray_plane(mouse, 0.55)
                        if follow is not None:
                            self.view.drag = (self.press["sq"], follow)
                        self.drag_point = follow
                        self.oob = follow is None or not layout.in_bounds(*follow)
                        self.hover = None
                else:
                    self._release(self.drag_point if self.dragging else hit)
            if not chat_blocks_keys and not over_ui and inputs.is_pressed("board_orbit"):
                if self.dragging:
                    self._cancel_drag()
                self._clear_selection()
            if not chat_blocks_keys and not chat_res.hovered and inputs.is_down("board_orbit"):
                d = rl.get_mouse_delta()
                if abs(d.x) + abs(d.y) > 0:
                    self._cancel_round_intro()
                    sens = inputs.mouse_sensitivity_scale()
                    self.camera.orbit(-d.x * 0.006 * sens, d.y * 0.004 * sens)
            if wheel and not chat_res.consumed_wheel:
                self._cancel_round_intro()
                self.camera.zoom(wheel)
            if not chat_blocks_keys and inputs.is_pressed("board_flip"):
                self._cancel_round_intro()
                self._face(self.view_side.opponent)
            if not chat_blocks_keys and inputs.is_pressed("board_reset_cam"):
                self._cancel_round_intro()
                self.camera.target = [self._board_center_x(), BOARD_CAM_TARGET_Y, layout.CENTER_Z]
                self.camera.set_goal(yaw=self._yaw_for(self.view_side), pitch=BOARD_CAM_PITCH, dist=self._board_cam_dist())
        self._update_markers()
        self.link.send_hover(self.selected, self.hover)

    @property
    def _abyss(self) -> str:
        return {Env.SEA: "SEA", Env.SKY: "CLOUDS", Env.LAVA: "LAVA"}[self.env]

    @property
    def _fate(self) -> str:
        return {Env.SEA: "sinks beneath the waves", Env.SKY: "vanishes into the clouds",
                Env.LAVA: "is consumed by the lava"}[self.env]

    # -- board input: click-select, drag & drop, sea casts ------------------------------
    def _own_movable(self, sq) -> bool:
        piece = self.match.board.get(*sq) if sq else None
        return piece is not None and self.link.can_move(piece.side)

    def _snap(self, point, origin) -> tuple[Optional[tuple], bool]:
        return layout.snap_drop(point, self.targets, origin, SNAP_RADIUS)

    def _move_to(self, src, dst) -> None:
        self._clear_selection()
        res = self.link.submit_move(Move(src[0], src[1], dst[0], dst[1]))
        if res is None:
            self._say("That move is not allowed")
        elif res is PENDING_DUEL:
            self._say("Capture! Entering the arena ...")

    def _allows_overboard(self) -> bool:
        return bool(getattr(self.match, "unrestricted", True))

    def _cast(self, sq, hit) -> None:
        self._clear_selection()
        if not self._allows_overboard():
            return
        if self.link.submit_drown(sq, hit) is None:
            self._say("That piece cannot be cast now")

    def _cancel_drag(self) -> None:
        self.press = None
        self.dragging = False
        self.drag_point = None
        self.view.drag = None

    def _press(self, mouse, hit) -> None:
        sq = self.hover
        if self.selected and sq in self.targets:
            self._move_to(self.selected, sq)
            return
        if self.selected and (hit is None or not layout.in_bounds(*hit)):
            if self._allows_overboard():
                # Click-select: clicking outside the chessboard casts the piece into the sea (Chaos mode only).
                self._cast(self.selected, hit)
            else:
                self._clear_selection()
            return
        if sq is not None and self._own_movable(sq):
            was = self.selected == sq
            self._select(sq)
            self.press = {"sq": sq, "mouse": (mouse.x, mouse.y), "was_selected": was}
            return
        self._clear_selection()
        piece = self.match.board.get(*sq) if sq else None
        if piece is not None and not self.match.over:
            if self.link.online and piece.side not in self.link.local_sides:
                self._say("That piece belongs to your opponent")
            elif piece.side is not self.match.turn:
                self._say(f"It is {self.match.turn.label}'s turn")

    def _release(self, hit) -> None:
        press, dragged = self.press, self.dragging
        self._cancel_drag()
        if press is None:
            return
        sq = press["sq"]
        if not dragged:
            if press["was_selected"]:
                self._clear_selection()   # second click on the same piece toggles it off
            return
        if not self._own_movable(sq):
            self._clear_selection()
            return
        if hit is None or not layout.in_bounds(*hit):
            if self._allows_overboard():
                self._cast(sq, hit)        # dropped beyond the board: into the sea (Chaos mode only)
            else:
                self._clear_selection()
            return
        target, is_origin = self._snap(hit, sq)
        if target is None or is_origin:
            # Not close enough to a legal move (or dropped back home): piece returns.
            self._clear_selection()
            return
        self._move_to(sq, target)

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
            can_mv = self.link.can_move(turn)
            chk_key = (id(self.match), self.match.ply, turn, can_mv)
            if getattr(self, "_marker_check_key", None) != chk_key:
                self._marker_check_key = chk_key
                self._marker_check_val = board.find_general(turn) if self.match.in_check(turn) else None
                self._marker_duel_val = self.match.duel_target(turn) if can_mv else None
            mk.check = self._marker_check_val
            mk.duel_target = self._marker_duel_val
        has_duel_tgt = mk.duel_target is not None
        if has_duel_tgt and not self._had_duel_target:
            self._trigger_camera_drama(0.95)
        self._had_duel_target = has_duel_tgt
        mk.peer_hover = self.peer_hover
        mk.peer_selected = self.peer_selected
        mk.landing, mk.landing_return = None, False
        if self.dragging and self.press is not None and not self.oob:
            mk.landing, mk.landing_return = self._snap(self.drag_point, self.press["sq"])

    # -- drawing ----------------------------------------------------------------
    def prepare_world(self) -> None:
        a = self.app.assets
        if a.env is not self.env:
            a.set_env(self.env)
        self._ensure_cinematic_assets()
        self.app.cinematic_mood = self.mood
        calm = list(a.board_calm_rects())
        if self._clock_view.enabled and self.env in (Env.SEA, Env.LAVA):
            cx, cz = clock_anchor_xz(self.view_side)
            calm.append((cx - 1.75, cx + 1.75, cz - 1.75, cz + 1.75))
        a.set_calm_rects(calm)
        a.light.set_directional_sun(self.mood, layout.CENTER_X, layout.CENTER_Z, ortho_half=15.5)
        fade_alpha, _ = self.view._intro_state()
        layers = [self.view]
        if fade_alpha > 0.02 and self._board_sanctuary is not None:
            sanct = self._board_sanctuary
            xmas = self._christmas_decor()
            sanct_y = -(1.0 - fade_alpha) * 6.0

            class _SanctDepth:
                def draw_depth(self_, assets):
                    draw_board_sanctuary_model(assets, sanct, depth_only=True, y_offset=sanct_y,
                                               skip_lanterns=xmas is not None)
                    if xmas is not None:
                        christmas.draw_depth(assets, xmas["board"], y_offset=sanct_y)

            layers.append(_SanctDepth())
        if self._clock_view.enabled and fade_alpha > 0.02:
            clock_v = self._clock_view

            class _ClockDepth:
                def draw_depth(self_, assets):
                    clock_v.draw_depth(assets, fade=fade_alpha)

            layers.append(_ClockDepth())
        shadow_pass(a, layers)

    def _christmas_decor(self):
        """The board's Christmas decorations, or None when the toggle is off."""
        return christmas.board_decor(self.app.assets) if festive.active(self.env) else None

    def draw_world(self) -> None:
        a = self.app.assets
        t = self.app.time
        light = a.light
        mood = self.mood
        view_pos = self.camera.position
        a.camera = self.camera.cam

        # Update camera VP / invVP early for the 3D sky dome & sun screen-space flare
        rl.begin_mode_3d(self.camera.cam)
        a.capture_camera(view_pos)
        rl.end_mode_3d()

        has_cinematic_sky = (
            mood is not None
            and getattr(a, "cinematic_sky", None) is not None
            and a.cinematic_sky.valid
        )
        if not has_cinematic_sky:
            draw_void(a, t)

        fade_alpha, _ = self.view._intro_state()
        q = getattr(self.app, "quality_preset", None)
        q_tier = q.tier if q is not None else 2
        max_bl = q.max_arena_lights if q is not None else 8
        hdr_flag = 1 if getattr(a, "hdr_mode", False) else 0
        progs = [a.wood, a.water, a.sky_clouds, a.lava]
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            progs.append(a.arena_pbr)
        for prog in progs:
            light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
            prog.set_int("u_quality", q_tier)
            prog.set_int("u_hdrMode", hdr_flag)
        for prog in (a.water, a.sky_clouds, a.lava):
            prog.set_vec("u_fogColor", mood.fog_color)
            prog.set_vec("u_fogSunColor", mood.fog_sun_color)
        for prog in (a.marker, a.ring, a.decal):
            prog.set_float("u_time", t)
        a.droplet.set_vec("u_viewPos", view_pos)
        a.droplet.set_vec("u_spotlightPos", light.pos)

        # Configure wood shader for directional board lighting, caustic bounce & team territory rims
        caustic_col, caustic_str = {
            Env.SEA: ((0.18, 0.78, 0.96), 0.36),
            Env.LAVA: ((1.00, 0.38, 0.08), 0.52),
            Env.SKY: ((0.92, 0.84, 1.00), 0.24),
        }.get(self.env, ((0.2, 0.7, 0.9), 0.3))
        a.wood.set_float("u_time", t)
        a.wood.set_vec("u_causticColor", caustic_col)
        a.wood.set_float("u_causticStrength", caustic_str * fade_alpha)
        a.wood.set_float("u_boardRimStrength", fade_alpha)
        a.wood.set_float("u_boardFocusStrength", fade_alpha)
        sea_rain = fade_alpha if self.env is Env.SEA else 0.0
        sea_lightning = float(getattr(mood, "lightning_flash", 0.0)) if self.env is Env.SEA else 0.0
        a.wood.set_float("u_rainStrength", sea_rain)
        a.wood.set_float("u_lightning", sea_lightning)
        if self.env is Env.SKY and self.view.snow is not None and fade_alpha > 0.01:
            self.view.snow.bind(SNOW_SLOT)
            a.wood.set_float("u_snowStrength", fade_alpha)
            a.wood.set_vec("u_snowBounds", SNOW_BOUNDS)
        else:
            a.wood.set_float("u_snowStrength", 0.0)
        a.water.set_float("u_rainStrength", sea_rain)
        a.water.set_float("u_lightning", sea_lightning)

        # Configure arena_pbr for the sculpted sanctuary undercarriage + corner shrine lanterns (capped by quality)
        bl_pos, bl_col = get_board_lights(self.env, t, scale=fade_alpha)
        bl_pos, bl_col = bl_pos[:max_bl], bl_col[:max_bl]
        # Cast warm yellowish corner-lantern light pools ONLY on the Sea chessboard (keep Sky/Lava untouched)
        if self.env is Env.SEA and bl_pos:
            wood_bl_n = min(8, len(bl_pos))
            a.wood.set_int("u_boardLightCount", wood_bl_n)
            a.wood.set_float("u_boardLightBoost", 1.05)
            a.wood.set_vec4_array("u_boardLightPos", bl_pos[:wood_bl_n], 8)
            a.wood.set_vec4_array("u_boardLightCol", bl_col[:wood_bl_n], 8)
        else:
            a.wood.set_int("u_boardLightCount", 0)
            a.wood.set_float("u_boardLightBoost", 0.0)
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            a.arena_pbr.set_vec("u_fogColor", mood.fog_color)
            a.arena_pbr.set_vec("u_fogSunColor", mood.fog_sun_color)
            a.arena_pbr.set_vec("u_fogParams", (mood.fog_density, mood.fog_height_falloff, mood.fog_base_y, mood.fog_max_opacity))
            a.arena_pbr.set_float("u_time", t)
            a.arena_pbr.set_float("u_rainStrength", sea_rain)
            a.arena_pbr.set_float("u_snowStrength", fade_alpha * 0.85 if self.env is Env.SKY else 0.0)
            a.arena_pbr.set_float("u_lightning", sea_lightning)
            a.arena_pbr.set_int("u_casterCount", 0)
            a.arena_pbr.set_int("u_ptShadowCount", 0)
            a.arena_pbr.set_int("u_arenaLightCount", len(bl_pos))
            if bl_pos:
                a.arena_pbr.set_vec4_array("u_arenaLightPos", bl_pos, 14)
                a.arena_pbr.set_vec4_array("u_arenaLightCol", bl_col, 14)

        xmas = self._christmas_decor()
        xmas_sets = []
        if xmas is not None:
            # The end string nearest the viewer would hang across the pieces, so only the far one is drawn
            far = "end_black" if view_pos[2] > layout.CENTER_Z else "end_red"
            xmas_sets = [xmas["board"], xmas[far]]

        # Wide horizon water/cloud/lava range so surface wraps cleanly past mid-ring sea-stacks & ruins
        base_fade = (34.0, 56.0) if self.env is Env.SKY else (30.0, 54.0)
        if self._duel_intro is not None:
            water_fade = (0.0, 0.0) if fade_alpha <= 0.01 else (base_fade[0] * fade_alpha, max(0.01, base_fade[1] * fade_alpha))
        else:
            water_fade = base_fade

        if self._duel_intro is not None:
            p_intro = min(1.0, self._duel_intro["t"] / max(self._duel_intro["dur"], 1e-4))
            bp = max(0.0, min(1.0, (p_intro - 0.10) / 0.78))
            backdrop_fade = 1.0 - bp * bp * (3.0 - 2.0 * bp)
        else:
            backdrop_fade = 1.0

        self._clock_view.prepare_shaders(a, view_pos, t, q_tier, hdr_flag, sea_rain, sea_lightning)

        RL_C.rlSetClipPlanes(0.20, 1600.0)
        rl.begin_mode_3d(self.camera.cam)
        a.capture_camera(view_pos)
        light.bind()
        if self._board_backdrop is not None and backdrop_fade > 0.005:
            draw_colossal_backdrop(
                a, self._board_backdrop, mood, view_pos, t,
                center=(layout.CENTER_X, 0.0, layout.CENTER_Z),
                fade=backdrop_fade,
            )
        if fade_alpha > 0.02 and self._board_sanctuary is not None:
            sanct_y = -(1.0 - fade_alpha) * 6.0
            draw_board_sanctuary_model(
                a, self._board_sanctuary, depth_only=False, y_offset=sanct_y,
                core_emissive=((1.05, 0.84, 0.40) if self.env is Env.SEA else None),
                skip_lanterns=xmas is not None,
            )
            for dec in xmas_sets:
                christmas.draw_opaque(a, dec, t, y_offset=sanct_y, glow=fade_alpha)
        self.view.draw_opaque(a)
        if self._clock_view.enabled and fade_alpha > 0.02:
            self._clock_view.draw_opaque(a, fade=fade_alpha)
        if has_cinematic_sky:
            draw_cinematic_sky(a, mood, t, in_3d=True)
        if water_fade[1] > 0.005:
            draw_water(a, t, fade=water_fade)
        rl.rl_disable_depth_mask()
        self.view.draw_transparent(a)
        if self._clock_view.enabled and fade_alpha > 0.02:
            self._clock_view.draw_transparent(
                a, self.camera.cam, fade=fade_alpha,
                rain_str=sea_rain, lightning=sea_lightning,
                mote_ratio=(q.mote_ratio if q is not None else 1.0),
            )
        if bl_pos and fade_alpha > 0.05 and self.env is Env.SEA:
            # Soft yellowish volumetric light shafts beaming inward across the Sea chessboard corners
            draw_sea_board_light_rays(a, bl_pos, bl_col, t, fade=fade_alpha)
        for dec in xmas_sets:
            christmas.draw_halos(a, self.camera.cam, dec, t, fade=fade_alpha, y_offset=-(1.0 - fade_alpha) * 6.0)
            rl.rl_disable_depth_mask()
        if bl_pos and fade_alpha > 0.05 and xmas is None and getattr(a, "puff_tex", None) is not None:
            # Soft glowing halos on the 8 corner shrine lanterns
            is_sea = self.env is Env.SEA
            rl.rl_draw_render_batch_active()
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            for idx, ((lx, ly, lz, _rad), (r, g, b, inten)) in enumerate(zip(bl_pos, bl_col)):
                halo_a = int(min(200, (118 if is_sea else 128) * fade_alpha))
                halo_sz = (0.88 if is_sea else 0.82) + (0.09 if is_sea else 0.12) * min(inten, 2.5)
                rl.draw_billboard(
                    self.camera.cam, a.puff_tex, rl.Vector3(lx, ly, lz), halo_sz,
                    rl.Color(int(min(255, r * 255)), int(min(255, g * 255)), int(min(255, b * 255)), halo_a),
                )
                if is_sea:
                    # Warm yellow candle core on each Sea lantern
                    core_a = int(min(165, 102 * fade_alpha))
                    rl.draw_billboard(
                        self.camera.cam, a.puff_tex, rl.Vector3(lx, ly, lz), 0.40,
                        rl.Color(255, 234, 165, core_a),
                    )
            rl.end_blend_mode()
        self.motes.draw(
            self.camera.cam, a.puff_tex, mood,
            ratio=(q.mote_ratio if q is not None else 1.0),
        )
        if self.env is Env.SEA and fade_alpha > 0.02:
            draw_sea_board_rain(
                a, self.camera.cam, mood, t,
                lights_pos=bl_pos, lights_col=bl_col,
                fade=fade_alpha, quality_tier=q_tier,
                lightning=sea_lightning,
            )
        elif self.env is Env.SKY and fade_alpha > 0.02:
            draw_sky_board_snow(
                a, self.camera.cam, mood, t,
                lights_pos=bl_pos, lights_col=bl_col,
                fade=fade_alpha, quality_tier=q_tier,
                hdr_mode=bool(getattr(a, "hdr_mode", False)),
            )
        rl.rl_enable_depth_mask()
        rl.end_blend_mode()
        rl.end_mode_3d()
        RL_C.rlSetClipPlanes(0.05, 1000.0)
        # Keep board-only wood uniforms clean for other scenes
        a.wood.set_float("u_causticStrength", 0.0)
        a.wood.set_float("u_boardRimStrength", 0.0)
        a.wood.set_float("u_boardFocusStrength", 0.0)
        a.wood.set_float("u_rainStrength", 0.0)
        a.wood.set_float("u_snowStrength", 0.0)
        a.wood.set_float("u_lightning", 0.0)
        a.water.set_float("u_rainStrength", 0.0)
        a.water.set_float("u_lightning", 0.0)
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            a.arena_pbr.set_float("u_rainStrength", 0.0)
            a.arena_pbr.set_float("u_snowStrength", 0.0)
            a.arena_pbr.set_float("u_lightning", 0.0)
        a.wood.set_int("u_boardLightCount", 0)
        a.wood.set_float("u_boardLightBoost", 0.0)

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        ui_a = 1.0
        if self._duel_intro is not None:
            intro = self._duel_intro
            u = min(1.0, intro["t"] / 0.42)
            ui_a = 1.0 - u * u * (3.0 - 2.0 * u)
            # Reveal boss-battle style target arena title smoothly as the camera dives in
            ban_a = max(0.0, min(1.0, (intro["t"] - 0.22) / 0.36))
            if ban_a > 0.01:
                from ..battle.hud import draw_boss_arena_banner
                draw_boss_arena_banner(intro["target_arena"].title, float(w), float(h), sc,
                                       ban_a, drift=0.15 * ban_a)
            if ui_a <= 0.005:
                return
        m = self.match
        u_p = max(0.0, min(1.0, self._pause_t))
        pause_ease = u_p * u_p * (3.0 - 2.0 * u_p)
        hud_a = ui_a * (1.0 - pause_ease)

        if hud_a > 0.01:
            rl.draw_rectangle_gradient_v(0, 0, w, int(150 * sc), rl.Color(3, 3, 5, int(150 * hud_a)), rl.Color(3, 3, 5, 0))

            icon_mode = self._is_icon_mode()

            # Players (top-left)
            y = 18 * sc
            gen_ico = self._ui_icon(Kind.GENERAL) if icon_mode else None
            crest_w = 416 * sc
            crest_h = 72 * sc
            crest_left = w * 0.5 - crest_w * 0.5
            max_player_w = max(120.0, crest_left - 96 * sc)
            for side in (Side.RED, Side.BLACK):
                active = m.turn is side and not m.over
                col = side_color(side)
                if gen_ico is not None:
                    draw_piece_icon(gen_ico, 42 * sc, y + 12 * sc, 42 * sc, col,
                                    alpha=(hud_a if active else 0.45 * hud_a), glow=active)
                else:
                    glyph = "帥" if side is Side.RED else "將"
                    if active:
                        glow_text(f, glyph, 42 * sc, y - 2 * sc, 24 * sc, C(col, hud_a), C(col, hud_a), align="center",
                                  strength=0.8 * hud_a)
                    else:
                        text(f, glyph, 42 * sc, y - 2 * sc, 24 * sc, C(col, 0.45 * hud_a), align="center")
                name = self.link.names.get(side, side.label)
                tag = f" ({self._local_label(side).lower()})" if self.link.online else ""
                p_lbl = f"{name.upper()}{tag}"
                p_sz = fit_size(f, p_lbl, 17.5 * sc, max_player_w, 1.2, min_size=12.0 * sc)
                pm = measure(f, p_lbl, p_sz, 1.2)
                text(f, p_lbl, 80 * sc, y + 12 * sc - pm.y * 0.5, p_sz,
                     C(config.TEXT, hud_a) if active else C(config.TEXT_DIM, hud_a), spacing=1.2)
                y += 46 * sc

            # Turn banner crest (top-centre)
            if not m.over:
                if self.link.online:
                    mine = m.turn in self.link.local_sides
                    banner = "YOUR MOVE" if mine else "OPPONENT'S MOVE"
                else:
                    banner = f"{m.turn.label} TO MOVE"
                tcol = side_color(m.turn)
                crest = rl.Rectangle(crest_left, 10 * sc, crest_w, crest_h)
                draw_aero_panel(crest, alpha=0.86 * hud_a, accent=tcol, tint="aqua", roundness=0.26, glow=0.38 * hud_a)
                df = get_display_font()
                inner_crest_w = crest_w - 30 * sc
                ban_sp = 2.4
                ban_sz = fit_size(df, banner, 29 * sc, inner_crest_w, ban_sp, min_size=18 * sc)
                sub = f"MOVE {m.ply // 2 + 1}"
                if m.in_check(m.turn):
                    sub += " · CHECK"
                mode_tag = "CHAOS" if getattr(m, "unrestricted", True) else "STANDARD"
                sub += f" · {mode_tag}"
                sub_sp = 1.6
                sub_sz = fit_size(f, sub, 13 * sc, inner_crest_w, sub_sp, min_size=10 * sc)
                bm = measure(df, banner, ban_sz, ban_sp)
                sm = measure(f, sub, sub_sz, sub_sp)
                gap_y = 6 * sc
                stack_top = crest.y + (crest.height - (bm.y + gap_y + sm.y)) * 0.50
                bold_glow_text(df, banner, w / 2, stack_top, ban_sz, C(config.TEXT, hud_a), C(tcol, hud_a),
                               spacing=ban_sp, strength=0.68 * hud_a)
                text(f, sub, w / 2, stack_top + bm.y + gap_y, sub_sz, C(config.TEXT_DIM, hud_a),
                     spacing=sub_sp, align="center")

            # Connection (top-right)
            status = self.link.status_text
            text(f, status, w - 24 * sc, 18 * sc, 14.5 * sc,
                 C(config.CYAN_ACCENT, hud_a) if self.link.peer_connected else C(config.RED_ACCENT, hud_a),
                 spacing=2, align="right")

            # Move log (right)
            text(f, "BATTLE LOG", w - 24 * sc, 50 * sc, 15 * sc, C(config.TEXT_DIM, 0.86 * hud_a), spacing=2, align="right")
            # Fixed columns: move number | piece glyph/icon (matched visual height) | notation
            size = 15.5 * sc
            row_h = 34 * sc
            x_num = w - 322 * sc
            x_glyph = x_num + 62 * sc
            x_txt = x_glyph + 30 * sc
            cjk = get_cjk_font() or f
            ly = 78 * sc
            max_log_bottom = h - 94 * sc
            max_rows = max(4, min(16, int((max_log_bottom - ly) // row_h)))
            hist = m.history[-max_rows:]
            base = len(m.history) - len(hist)
            if hist:
                scrim_x = int(x_num - 18 * sc)
                scrim_w = int(w - scrim_x)
                rl.draw_rectangle_gradient_h(
                    scrim_x, int(ly - 6 * sc), scrim_w, int(len(hist) * row_h + 12 * sc),
                    rl.Color(3, 3, 5, 0), rl.Color(3, 3, 5, int(135 * hud_a)),
                )
            for i, rec in enumerate(hist):
                n = base + i
                fade = (0.56 + 0.44 * (i + 1) / len(hist)) * hud_a
                scol = side_color(rec.piece.side)
                col = C(scol, fade)
                cy = ly + row_h / 2
                if i == len(hist) - 1:
                    rl.draw_rectangle(int(x_num - 8 * sc), int(ly + 3 * sc), max(2, int(3.0 * sc)), int(row_h - 6 * sc),
                                      C(scol, 0.88 * hud_a))
                if n % 2 == 0:
                    text(f, f"{n // 2 + 1}.", x_num, cy - size / 2, size, C(config.TEXT_DIM, fade))
                ico = self._ui_icon(rec.piece.kind) if icon_mode else None
                if ico is not None:
                    draw_piece_icon(ico, x_glyph, cy, 32 * sc, scol, alpha=fade)
                else:
                    gs = 37 * sc                              # matched 1:1 with enlarged icon
                    gm = rl.measure_text_ex(cjk, rec.piece.glyph, gs, 0)
                    gp = rl.Vector2(x_glyph - gm.x / 2, cy - gm.y / 2)
                    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        rl.draw_text_ex(cjk, rec.piece.glyph, rl.Vector2(gp.x + ox, gp.y + oy), gs, 0, C((6, 5, 10), fade))
                    rl.draw_text_ex(cjk, rec.piece.glyph, gp, gs, 0, col)
                rest = rec.notation.split(" ", 1)[1] if " " in rec.notation else rec.notation
                text(f, rest.replace("↓", " v").replace("✗", "×"), x_txt, cy - size / 2, size, col)
                ly += row_h

            # Captured pieces (bottom-left): what each side has taken
            red_cap_y, black_cap_y, _ = captured_pieces_layout(float(h), sc)
            cap_lbl_sz = 13.5 * sc
            cap_step = 34 * sc
            max_cap_x = w * 0.5 - 180 * sc
            for side, by in ((Side.RED, red_cap_y), (Side.BLACK, black_cap_y)):
                taken = [r.captured for r in m.history if r.captured is not None and r.piece.side is side]
                lw, lh = text(f, f"{side.label} TOOK", 24 * sc, by, cap_lbl_sz,
                              C(config.TEXT_DIM, 0.85 * hud_a), spacing=1.2)
                gx = 24 * sc + lw + 18 * sc
                max_shown = max(3, min(10, int((max_cap_x - gx) // cap_step)))
                cy_cap = by + lh * 0.5
                for p in taken[-max_shown:]:
                    pcol = side_color(p.side)
                    ico = self._ui_icon(p.kind) if icon_mode else None
                    if ico is not None:
                        draw_piece_icon(ico, gx + 14 * sc, cy_cap, 35 * sc, pcol, alpha=0.94 * hud_a)
                    else:
                        gs_cap = 40 * sc
                        gm = rl.measure_text_ex(cjk, p.glyph, gs_cap, 0)
                        gp = rl.Vector2(gx + 14 * sc - gm.x / 2, cy_cap - gm.y / 2)
                        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                            rl.draw_text_ex(cjk, p.glyph, rl.Vector2(gp.x + ox, gp.y + oy), gs_cap, 0, C((6, 5, 10), 0.92 * hud_a))
                        rl.draw_text_ex(cjk, p.glyph, gp, gs_cap, 0, C(pcol, 0.94 * hud_a))
                    gx += cap_step

            # Controls hint + notice (bottom-centre)
            if self.notice_t > 0:
                text(f, self.notice, w / 2, h - 70 * sc, 14 * sc, C(config.GOLD, min(1.0, self.notice_t) * hud_a),
                     align="center")
            inputs = getattr(self.app, "inputs", DEFAULT_INPUTS)
            sel_lbl = inputs.label("board_select")
            orb_lbl = inputs.label("board_orbit")
            flip_lbl = inputs.label("board_flip")
            chat_lbl = inputs.label("board_chat")
            chat_part = f"  ·  {chat_lbl} chat" if chat_lbl != "UNBOUND" else ""
            hint_line = (
                f"{sel_lbl} move  ·  drop off = void  ·  {orb_lbl} orbit  ·  WHEEL zoom  ·  {flip_lbl} flip{chat_part}  ·  ESC menu"
                if self._allows_overboard()
                else f"{sel_lbl} move  ·  {orb_lbl} orbit  ·  WHEEL zoom  ·  {flip_lbl} flip{chat_part}  ·  ESC menu"
            )
            max_hint_w = float(w) - (max(570.0, 540.0 * sc) if getattr(self.app, "show_fps", False) else 80.0 * sc)
            hint_sz = fit_size(f, hint_line, 10 * sc, max(200.0, max_hint_w), 1.0, min_size=6.5 * sc)
            text(f, hint_line, w / 2, h - 22 * sc, hint_sz, C(config.TEXT_FAINT, hud_a), spacing=1, align="center")

            if self.overlay in (None, "menu"):
                q = getattr(self.app, "quality_preset", None)
                q_tier = q.tier if q is not None else 2
                peer_name = ""
                if self.link.online and self.link.local_sides:
                    peer_side = next(iter(self.link.local_sides)).opponent
                    peer_name = self.link.names.get(peer_side, peer_side.label)
                self.chat.draw(
                    f, float(w), float(h), sc,
                    alpha=hud_a,
                    chat_key_label=chat_lbl,
                    online=bool(self.link.online),
                    peer_connected=bool(self.link.peer_connected),
                    peer_name=peer_name,
                    quality_tier=q_tier,
                    ray_tracing=bool(getattr(self.app, "ray_tracing", False)),
                    hdr=bool(getattr(self.app, "hdr", False)),
                    app_time=float(getattr(self.app, "time", 0.0)),
                )

            if self.overlay is None:
                self.resign_btn.draw(f, alpha=hud_a)
                self.menu_btn.draw(f, alpha=hud_a)

            self.toasts.draw(f, w / 2, h * 0.36, alpha=hud_a)

            # Out-of-bounds feedback next to the cursor (Chaos mode only).
            if self._allows_overboard() and self.overlay is None and self.oob and (self.dragging or self.selected) and not m.over:
                mp = rl.get_mouse_position()
                piece = m.board.get(*(self.press["sq"] if self.dragging and self.press else self.selected))
                if piece is not None:
                    verb = "RELEASE" if self.dragging else "CLICK"
                    warn = " — INSTANT DEFEAT" if piece.kind is Kind.GENERAL else ""
                    pulse = 0.78 + 0.22 * math.sin(self.app.time * 8.0)
                    accent = config.RED_ACCENT if warn else config.CYAN_ACCENT
                    ico = self._ui_icon(piece.kind) if icon_mode else None
                    if ico is not None:
                        draw_piece_icon(ico, mp.x + 36 * sc, mp.y + 26 * sc, 30 * sc, accent, alpha=pulse * hud_a, glow=True)
                        text(f, f"{verb} TO CAST {piece.name.upper()} INTO THE {self._abyss}{warn}",
                             mp.x + 56 * sc, mp.y + 18 * sc, 15 * sc, C(accent, pulse * hud_a), spacing=1.5)
                    else:
                        text(f, f"{verb} TO CAST {piece.glyph} INTO THE {self._abyss}{warn}", mp.x + 22 * sc, mp.y + 18 * sc, 15 * sc,
                             C(accent, pulse * hud_a), spacing=1.5)

        if self._pause_t > 0.01 and self.overlay in (None, "menu"):
            self._draw_pause_overlay(f, float(w), float(h), sc)
        elif self.overlay is not None and self.overlay != "menu":
            self._draw_overlay(f, w, h, sc)

    def _draw_pause_overlay(self, f, w: float, h: float, sc: float) -> None:
        slate_u = self._pause_slate_u()
        if slate_u > 0.01:
            rl.draw_rectangle_gradient_h(
                0, 0, int(w * 0.56), int(h),
                rl.Color(3, 4, 7, int(170 * slate_u)), rl.Color(3, 4, 7, 0),
            )
            slide_x = (1.0 - slate_u) * (-72.0 * sc)
            slate_w = max(390.0 * sc, w * 0.39)
            slant = w * 0.075
            draw_slanted_panel(slide_x, 0.0, slate_w, h, slant, alpha=slate_u, accent=config.RED_ACCENT)

            lx = 58.0 * sc + slide_x
            hy = h * 0.14
            if self.link.online:
                rl.draw_circle_v(rl.Vector2(lx + 5 * sc, hy - 14 * sc), 4.5 * sc, C(config.CYAN_ACCENT, slate_u))
                text(f, "LIVE MATCH", lx + 16 * sc, hy - 20 * sc, 11 * sc, C(config.CYAN_ACCENT, slate_u), spacing=1.5)
            bold_glow_text(get_display_font(), "PAUSED", lx, hy, 46 * sc, C(config.TEXT, slate_u), C(config.RED_ACCENT, slate_u),
                           spacing=4.0, align="left", strength=0.68 * slate_u)
            mode_tag = "CHAOS" if self._allows_overboard() else "STANDARD"
            sub = f"{self.env.title} · {mode_tag}"
            text(f, sub, lx + 2 * sc, hy + 54 * sc, 13 * sc, C(config.GOLD, slate_u), spacing=1.0)
            glow_line(lx + 145 * sc, hy + 84 * sc, 290 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.8 * slate_u)

            self._layout_pause_btns(w, h, sc)
            for b in self.overlay_btns:
                b.draw(f, alpha=slate_u)

            if self.link.online:
                text(f, "MATCH CONTINUES WHILE PAUSED",
                     lx, h - 44 * sc, 10 * sc, C(config.TEXT_FAINT, slate_u), spacing=1.0)

        u_s = max(0.0, min(1.0, self._settings_t))
        if u_s > 0.01 and self._settings_view is not None:
            ease_s = u_s * u_s * (3.0 - 2.0 * u_s)
            rl.draw_rectangle(0, 0, int(w), int(h), rl.Color(3, 4, 7, int(105 * ease_s)))
            if ease_s < 0.995 and self.app.scenes.ui_alpha >= 0.999 and hasattr(self.app, "_ui_target"):
                ui_rt = self.app._ui_target()
                rl.begin_texture_mode(ui_rt)
                rl.clear_background(rl.Color(0, 0, 0, 0))
                self._settings_view.draw_ui()
                rl.end_texture_mode()
                rw, rh = float(ui_rt.texture.width), float(ui_rt.texture.height)
                dy = (1.0 - ease_s) * 18.0 * sc
                rl.draw_texture_pro(
                    ui_rt.texture,
                    rl.Rectangle(0.0, 0.0, rw, -rh),
                    rl.Rectangle(0.0, dy, w, h),
                    rl.Vector2(0.0, 0.0),
                    0.0,
                    rl.Color(255, 255, 255, int(255 * ease_s)),
                )
            else:
                self._settings_view.draw_ui()

    def _draw_overlay(self, f, w, h, sc) -> None:
        rl.draw_rectangle(0, 0, w, h, rl.Color(3, 4, 7, 175))
        m = self.match
        card = self._layout_overlay_btns(float(w), float(h), sc)
        inner_w = max(160.0, card.width - 64.0 * sc)
        n_btns = max(1, len(self.overlay_btns))
        div_y = card.y + card.height - 46.0 * sc - (n_btns - 1) * 68.0 * sc - 42.0 * sc
        if self.overlay == "over":
            winner = m.winner()
            if winner is None:
                title, col = "DRAW", config.GOLD
            elif self.link.online:
                title = "VICTORY" if winner in self.link.local_sides else "DEFEAT"
                col = side_color(winner)
            else:
                title, col = f"{winner.label} VICTORY", side_color(winner)
            draw_aero_panel(card, alpha=0.94, accent=col, tint="wood", roundness=0.08, glow=0.45, corners=True)
            df = get_display_font()
            t_sz = fit_size(df, title, 52 * sc, inner_w, 4.0)
            ty = card.y + 28 * sc
            _, th = bold_glow_text(df, title, w / 2, ty, t_sz, C(config.TEXT), C(col), spacing=4.0)
            sub = m.end_reason.upper()
            if winner is not None:
                sub = f"{self.link.names.get(winner, winner.label).upper()} WINS · {sub}"
            sub_fs = 13.0 * sc
            sub_lines = wrap_text(f, sub, sub_fs, inner_w, 1.2)
            if len(sub_lines) > 2:
                sub_fs = fit_size(f, sub_lines, 11.5 * sc, inner_w, 1.0, min_size=9.5)
                sub_lines = wrap_text(f, sub, sub_fs, inner_w, 1.0)
            sy = ty + th + 18 * sc
            for ln in sub_lines[:3]:
                text(f, ln, w / 2, sy, sub_fs, C(config.TEXT_DIM), spacing=1.2, align="center")
                sy += sub_fs * 1.60
            text(f, f"{m.ply} MOVES PLAYED", w / 2, min(sy + 4 * sc, div_y - 20 * sc), 11 * sc, C(config.TEXT_FAINT),
                 spacing=1.5, align="center")
        elif self.overlay == "peer_left":
            draw_aero_panel(card, alpha=0.94, accent=config.RED_ACCENT, tint="wood", roundness=0.08, corners=True)
            df = get_display_font()
            t_sz = fit_size(df, "OPPONENT LEFT", 40 * sc, inner_w, 3.0)
            ty = card.y + 38 * sc
            _, th = bold_glow_text(df, "OPPONENT LEFT", w / 2, ty, t_sz, C(config.TEXT), C(config.RED_ACCENT), spacing=3.0)
            reason = (self.link.peer_left_reason if hasattr(self.link, "peer_left_reason") else "").upper()
            sy = ty + th + 20 * sc
            for ln in wrap_text(f, reason, 13 * sc, inner_w, 1.2)[:3]:
                text(f, ln, w / 2, sy, 13 * sc, C(config.TEXT_DIM), spacing=1.2, align="center")
                sy += 21 * sc
        elif self.overlay == "resign":
            draw_aero_panel(card, alpha=0.94, accent=config.RED_ACCENT, tint="wood", roundness=0.08, corners=True)
            df = get_display_font()
            t_sz = fit_size(df, "RESIGN MATCH?", 42 * sc, inner_w, 3.0)
            bold_glow_text(df, "RESIGN MATCH?", w / 2, card.y + 56 * sc, t_sz, C(config.TEXT), C(config.RED_ACCENT), spacing=3.0)
        glow_line(w / 2, div_y, min(380 * sc, inner_w), config.RED_ACCENT, config.CYAN_ACCENT, 0.7)
        for b in self.overlay_btns:
            b.draw(f)
