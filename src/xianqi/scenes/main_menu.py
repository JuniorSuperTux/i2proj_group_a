"""Main menu (Layout C: Orbital Tactical Clusters).

Top-left XIANQI: CHAOS display title with 6 scattered wooden-lacquer & translucent
Frutiger Aero emblem nodes over the floating 3D wooden discs. Clicking any node
fires a radial shockwave, emblem flare, and 3D disc blast impulse before switching scenes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import pyray as rl
from raylib import rl as _C

from .. import __version__, config
from ..core.tween import damp, ease_out_cubic
from ..ui.title import draw_title
from ..ui.widgets import (
    AERO_SHEEN,
    INLAY_BRASS,
    ButtonColumn,
    C,
    TextButton,
    _ui_sfx,
    draw_aero_panel,
    draw_tooltip_for,
    fit_size,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
)
from .backdrop import BackdropScene


@dataclass
class MenuNode:
    key: str
    label: str
    nx: float              # normalized screen x (0..1)
    ny: float              # normalized screen y (0..1)
    accent: tuple
    action: Callable[[], None]
    radius: float = 42.0   # base medallion radius @ 1600x900
    label_size: float = 22.0
    phase: float = 0.0
    hover: float = 0.0
    scale: float = 1.0
    hovered: bool = False
    cx: float = 0.0
    cy: float = 0.0


def _draw_node_emblem(key: str, cx: float, cy: float, r: float, col, alpha: float, spin: float = 0.0) -> None:
    """Crisp geometric martial-arts emblem drawn inside each floating medallion."""
    c = (int(col[0]), int(col[1]), int(col[2]), int(max(0.0, min(1.0, alpha)) * 255))
    c_soft = (int(col[0]), int(col[1]), int(col[2]), int(max(0.0, min(1.0, alpha * 0.45)) * 255))
    th = max(1.8, r * 0.075)
    k = r * 0.46

    if key == "start":
        # Crossed twin blades inside hexagonal seal
        _C.DrawPolyLinesEx((cx, cy), 6, k * 1.12, 30.0 + spin, max(1.2, th * 0.55), c_soft)
        _C.DrawLineEx((cx - k * 0.72, cy + k * 0.72), (cx + k * 0.72, cy - k * 0.72), th, c)
        _C.DrawLineEx((cx - k * 0.72, cy - k * 0.72), (cx + k * 0.72, cy + k * 0.72), th, c)
        _C.DrawPoly((cx, cy), 4, k * 0.30, 0.0, c)
    elif key == "join":
        # Signal beacon core + dual concentric arcs
        _C.DrawCircleV((cx, cy), k * 0.24, c)
        _C.DrawRing((cx, cy), k * 0.52, k * 0.52 + th * 0.85, -52 + spin, 52 + spin, 20, c)
        _C.DrawRing((cx, cy), k * 0.52, k * 0.52 + th * 0.85, 128 + spin, 232 + spin, 20, c)
        _C.DrawRing((cx, cy), k * 0.88, k * 0.88 + th * 0.7, -42 - spin * 0.5, 42 - spin * 0.5, 20, c_soft)
        _C.DrawRing((cx, cy), k * 0.88, k * 0.88 + th * 0.7, 138 - spin * 0.5, 222 - spin * 0.5, 20, c_soft)
    elif key == "fighters":
        # Imperial warlord crest / shield helm
        pts = [
            (cx, cy - k * 0.95),
            (cx + k * 0.68, cy - k * 0.32),
            (cx + k * 0.48, cy + k * 0.58),
            (cx, cy + k * 0.95),
            (cx - k * 0.48, cy + k * 0.58),
            (cx - k * 0.68, cy - k * 0.32),
        ]
        for i in range(len(pts)):
            _C.DrawLineEx(pts[i], pts[(i + 1) % len(pts)], th, c)
        _C.DrawLineEx((cx, cy - k * 0.90), (cx, cy + k * 0.25), th * 0.85, c)
        _C.DrawLineEx((cx - k * 0.52, cy - k * 0.08), (cx, cy + k * 0.20), th * 0.85, c)
        _C.DrawLineEx((cx + k * 0.52, cy - k * 0.08), (cx, cy + k * 0.20), th * 0.85, c)
    elif key == "rules":
        # Xiangqi board scroll with river divider & dual piece pips
        w0, h0 = k * 1.45, k * 1.62
        rx, ry = cx - w0 * 0.5, cy - h0 * 0.5
        _C.DrawRectangleLinesEx((rx, ry, w0, h0), th * 0.85, c)
        _C.DrawLineEx((rx, cy), (rx + w0, cy), th * 0.75, c_soft)
        _C.DrawLineEx((cx - w0 * 0.17, ry), (cx - w0 * 0.17, ry + h0), max(1.0, th * 0.45), c_soft)
        _C.DrawLineEx((cx + w0 * 0.17, ry), (cx + w0 * 0.17, ry + h0), max(1.0, th * 0.45), c_soft)
        _C.DrawCircleV((cx, cy - h0 * 0.24), k * 0.20, c)
        _C.DrawRing((cx, cy + h0 * 0.24), k * 0.14, k * 0.24, 0, 360, 20, c)
    elif key == "settings":
        # Mechanical brass orrery ring
        _C.DrawRing((cx, cy), k * 0.64, k * 0.64 + th * 0.8, 0, 360, 36, c)
        _C.DrawCircleV((cx, cy), k * 0.26, c_soft)
        _C.DrawRing((cx, cy), k * 0.22, k * 0.30, 0, 360, 24, c)
        for j in range(6):
            ang = math.radians(j * 60.0 + spin)
            ca, sa = math.cos(ang), math.sin(ang)
            _C.DrawLineEx((cx + ca * k * 0.68, cy + sa * k * 0.68),
                          (cx + ca * k * 1.02, cy + sa * k * 1.02), th * 0.9, c)
    else:
        # Carved wooden gate / exit arch
        _C.DrawLineEx((cx - k * 0.85, cy - k * 0.55), (cx + k * 0.85, cy - k * 0.55), th * 1.05, c)
        _C.DrawLineEx((cx - k * 0.66, cy - k * 0.24), (cx + k * 0.66, cy - k * 0.24), th * 0.75, c_soft)
        _C.DrawLineEx((cx - k * 0.46, cy - k * 0.55), (cx - k * 0.46, cy + k * 0.72), th, c)
        _C.DrawLineEx((cx + k * 0.46, cy - k * 0.55), (cx + k * 0.46, cy + k * 0.72), th, c)
        _C.DrawLineEx((cx - k * 0.18, cy + k * 0.12), (cx + k * 0.18, cy + k * 0.48), th * 0.75, c_soft)
        _C.DrawLineEx((cx + k * 0.18, cy + k * 0.12), (cx - k * 0.18, cy + k * 0.48), th * 0.75, c_soft)


class MainMenuScene(BackdropScene):
    CLICK_ANIM_DUR = 0.36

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

        # Size hierarchy: Title (biggest) > Host/Join Lobby > Settings > Rules/Fighters/Quit
        self.nodes: list[MenuNode] = [
            MenuNode("start", "HOST LOBBY", 0.56, 0.43, config.RED_ACCENT, self.start_lobby,
                     radius=58.0, label_size=34.0, phase=0.0),
            MenuNode("join", "JOIN LOBBY", 0.79, 0.48, config.CYAN_ACCENT, self.join_lobby,
                     radius=58.0, label_size=34.0, phase=1.4),
            MenuNode("settings", "SETTINGS", 0.66, 0.73, (224, 206, 172, 255), self.settings,
                     radius=47.0, label_size=26.0, phase=5.0),
            MenuNode("fighters", "FIGHTERS", 0.23, 0.55, config.GOLD, self.fighters,
                     radius=38.0, label_size=21.0, phase=2.6),
            MenuNode("rules", "RULES", 0.41, 0.67, (105, 232, 255, 255), self.rules,
                     radius=38.0, label_size=21.0, phase=3.8),
            MenuNode("quit", "QUIT", 0.17, 0.78, (255, 102, 86, 255), self.ask_quit,
                     radius=36.0, label_size=20.0, phase=6.1),
        ]
        self.edges = ((0, 1), (3, 4), (4, 2))
        self.focus_idx = -1

        # Click animation state
        self._launching: MenuNode | None = None
        self._launch_t = 0.0
        self._launch_fired = False
        self._shockwaves: list[list] = []  # [cx, cy, accent, age, life]

        self.confirm_quit = False
        self.quit_fade = 0.0
        self.quit_column = ButtonColumn([
            TextButton("QUIT", self._confirm_quit, size=30, accent=config.RED_ACCENT, width=220),
            TextButton("STAY", self._cancel_quit, size=30, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT, width=220),
        ], spacing=62)
        self.env_hover = 0.0
        self.lic_hover = 0.0
        self.lic_hot = False
        self.t = 0.0

    def enter(self) -> None:
        super().enter()
        self._launching = None
        self._launch_t = 0.0
        self._launch_fired = False

    def start_lobby(self) -> None:
        from .host_lobby import HostLobbyScene

        self.app.go(HostLobbyScene(self.app))

    def join_lobby(self) -> None:
        from .join_lobby import JoinLobbyScene

        self.app.go(JoinLobbyScene(self.app))

    def fighters(self) -> None:
        from .fighters import FightersScene

        self.app.go(FightersScene(self.app))

    def rules(self) -> None:
        from .rules import RulesScene

        self.app.go(RulesScene(self.app))

    def settings(self) -> None:
        from .settings import SettingsScene

        self.app.go(SettingsScene(self.app))

    def licenses(self) -> None:
        from .licenses import LicensesScene

        self.app.go(LicensesScene(self.app))

    def ask_quit(self) -> None:
        was_launching = self._launching is not None
        self._launching = None
        self._launch_t = 0.0
        self._launch_fired = False
        self.confirm_quit = True
        if was_launching:
            # Nodes already vanished during click animation: go straight into fading in QUIT dialog (no flash)
            self.quit_fade = max(self.quit_fade, 0.5)
        self.dim = 0.42
        self.quit_column.focus = 1

    def _cancel_quit(self) -> None:
        self.confirm_quit = False
        self.dim = 0.0

    def _confirm_quit(self) -> None:
        self.app.quit_requested = True

    def quit(self) -> None:
        self.ask_quit()

    def _trigger_node(self, node: MenuNode) -> None:
        if self._launching is not None:
            return
        _ui_sfx("menu_boom")
        self._launching = node
        self._launch_t = 0.0
        self._launch_fired = False
        self._shockwaves.append([node.cx, node.cy, node.accent, 0.0, 0.55])
        # Kick the floating 3D wooden discs outward from the clicked emblem!
        hit = self.cam.ray_plane(rl.Vector2(node.cx, node.cy), 2.0)
        self.app.menu_world.blast(hit, strength=6.8)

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
        pw = min(w - 48.0, 640.0 * sc)
        # Keep the dialog strictly below the top-left XIANQI: CHAOS title + 楚河 · 漢界 anchor
        min_top = 182.0 * sc
        bot_pad = 22.0 * sc
        avail_h = max(320.0, h - min_top - bot_pad)
        desired_h = 166.0 * sc + len(self.fb_rows) * 76.0 * sc
        ph = min(avail_h, desired_h)
        px = (w - pw) * 0.5
        py = min_top + max(0.0, (avail_h - ph) * 0.42)
        return rl.Rectangle(px, py, pw, ph)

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
        if self._launching is not None:
            return True
        if self.confirm_quit:
            _ui_sfx("menu_boom")
            self._cancel_quit()
            return True
        _ui_sfx("menu_boom")
        self.ask_quit()
        return True

    def _layout_nodes(self, w: float, h: float, sc: float) -> None:
        narrow = (w / max(1.0, h)) < 1.32
        narrow_pos = {
            "start": (0.29, 0.39),
            "join": (0.72, 0.43),
            "fighters": (0.21, 0.61),
            "rules": (0.48, 0.65),
            "settings": (0.77, 0.69),
            "quit": (0.24, 0.81),
        }
        for node in self.nodes:
            bob = math.sin(self.t * 1.45 + node.phase) * 5.0 * sc
            nx, ny = narrow_pos[node.key] if narrow else (node.nx, node.ny)
            node.cx = w * nx
            node.cy = h * ny + bob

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
        super().update(dt)
        self.t += dt
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        self._layout_nodes(w, h, sc)
        qpanel = self._quit_panel_rect(w, h, sc)
        self.quit_column.layout(w * 0.5, qpanel.y + 166.0 * sc)

        for sw in self._shockwaves:
            sw[3] += dt
        self._shockwaves = [sw for sw in self._shockwaves if sw[3] < sw[4]]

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
                panel = self._fb_panel_rect(w, h, sc)
                pad_x = max(20.0, 28.0 * sc)
                ox = panel.x + pad_x
                ow = max(140.0, panel.width - pad_x * 2.0)
                top = panel.y + 84.0 * sc
                avail_h = max(160.0, panel.height - 156.0 * sc)
                row_step = min(76.0 * sc, avail_h / max(1, len(self.fb_rows)))
                f = self.app.font
                for i, row in enumerate(self.fb_rows):
                    ry = top + i * row_step
                    val_txt, col = row.value()
                    row.selector.value = val_txt
                    row.selector.color = col
                    row.selector.disabled = row.enabled is not None and not row.enabled()
                    row.selector.layout(f, ox, ry + 19.0 * sc, ow, 16.0 * sc, "left")
                    row.rect = rl.Rectangle(ox - 6.0, ry - 4.0, ow + 12.0, row_step - 4.0 * sc)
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

        if self._launching is not None:
            self._launch_t = min(self.CLICK_ANIM_DUR, self._launch_t + dt)
            if self._launch_t >= self.CLICK_ANIM_DUR and not self._launch_fired:
                self._launch_fired = True
                self._launching.action()
            return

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

        # Keyboard navigation across scattered nodes
        if rl.is_key_pressed(rl.KEY_TAB) or rl.is_key_pressed(rl.KEY_RIGHT) or rl.is_key_pressed(rl.KEY_DOWN):
            self.focus_idx = (self.focus_idx + 1) % len(self.nodes)
            _ui_sfx("ui_hover")
        elif rl.is_key_pressed(rl.KEY_LEFT) or rl.is_key_pressed(rl.KEY_UP):
            self.focus_idx = (self.focus_idx - 1) % len(self.nodes)
            _ui_sfx("ui_hover")

        for i, node in enumerate(self.nodes):
            r = node.radius * sc
            hit_w = max(r * 2.5, 130 * sc)
            hit_h = r * 2.4 + 34 * sc
            rect = rl.Rectangle(node.cx - hit_w * 0.5, node.cy - r - 8 * sc, hit_w, hit_h)
            was = node.hovered
            node.hovered = rl.check_collision_point_rec(mouse, rect)
            if node.hovered and not was:
                _ui_sfx("ui_hover")
                self.focus_idx = i
            active = node.hovered or (self.focus_idx == i)
            node.hover = damp(node.hover, 1.0 if active else 0.0, 14.0, dt)
            if node.hover < 0.003:
                node.hover = 0.0
            elif node.hover > 0.997:
                node.hover = 1.0
            node.scale = damp(node.scale, 1.12 if active else 1.0, 14.0, dt)
            if abs(node.scale - (1.12 if active else 1.0)) < 0.001:
                node.scale = 1.12 if active else 1.0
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
            self.licenses()
            return

        # Bottom-center world switcher pill
        env_rect = rl.Rectangle(w * 0.5 - 105 * sc, h - 54 * sc, 210 * sc, 36 * sc)
        env_hot = rl.check_collision_point_rec(mouse, env_rect)
        self.env_hover = damp(self.env_hover, 1.0 if env_hot else 0.0, 14.0, dt)
        if rl.is_key_pressed(rl.KEY_B) or (clicked and env_hot):
            _ui_sfx("ui_click")
            self.app.set_env(self.app.env.next())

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
        rl.draw_rectangle_gradient_v(0, 0, int(w), int(h * 0.34), rl.Color(3, 3, 5, 140), rl.Color(3, 3, 5, 0))

        # Top-Left Title Anchor (REALLY BIG chunky retro title — exact match with BootScene)
        tx = 42 * sc
        ty = 42 * sc
        title_h = draw_title(self.app.assets, self.app.fonts.title, tx, ty, self.app.time, size=92.0, align="left")
        line_w = min(560 * sc, max(180.0, w - tx * 2))
        glow_line(tx + line_w * 0.5, ty + title_h + 10 * sc, line_w, config.RED_ACCENT, config.CYAN_ACCENT, 0.82)
        text(f, "楚河 · 漢界", tx + 4 * sc, ty + title_h + 22 * sc, 13 * sc, C(INLAY_BRASS, 0.84), spacing=2.0)

        if menu_alpha > 0.001:
            # Whisper-faint gold constellation threads between cluster pairs
            launch_u = min(1.0, self._launch_t / self.CLICK_ANIM_DUR) if self._launching is not None else 0.0
            edge_a = menu_alpha * (1.0 - launch_u)
            for a_i, b_i in self.edges:
                na, nb = self.nodes[a_i], self.nodes[b_i]
                boost = max(na.hover, nb.hover)
                _C.DrawLineEx(
                    (na.cx, na.cy),
                    (nb.cx, nb.cy),
                    max(1.0, 1.2 * sc),
                    (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int((32 + 62 * boost) * edge_a)),
                )

            # Scattered floating emblem-over-text nodes
            for node in self.nodes:
                if self._launching is not None:
                    if node is self._launching:
                        e = ease_out_cubic(launch_u)
                        n_alpha = menu_alpha * (1.0 - max(0.0, (launch_u - 0.55) / 0.45))
                        n_scale = node.scale + 0.30 * e
                        spin = e * 140.0
                        flare = 1.0
                    else:
                        n_alpha = menu_alpha * max(0.0, 1.0 - launch_u * 2.4)
                        n_scale = node.scale * (1.0 - 0.14 * launch_u)
                        spin = 0.0
                        flare = 0.0
                else:
                    n_alpha = menu_alpha
                    n_scale = node.scale
                    spin = node.hover * 28.0
                    flare = node.hover

                if n_alpha <= 0.01:
                    continue

                r = node.radius * sc * n_scale
                c = (node.cx, node.cy)
                acc = node.accent

                # Additive outer halo on hover / click flare
                if flare > 0.02:
                    _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                    _C.DrawCircleV(c, r + (14.0 + 10.0 * flare) * sc,
                                   (int(acc[0]), int(acc[1]), int(acc[2]), int(42 * flare * n_alpha)))
                    _C.EndBlendMode()

                # Translucent lacquered-wood + Frutiger Aero glass medallion disc
                _C.DrawCircleV((node.cx + 2 * sc, node.cy + 4 * sc), r, (3, 3, 5, int(130 * n_alpha)))
                _C.DrawCircleV(c, r, (18, 16, 18, int((176 + 34 * flare) * n_alpha)))
                # Frutiger Aero aqua-ivory top glass reflection crescent
                _C.DrawCircleSector((node.cx, node.cy - r * 0.15), r * 0.78, 195.0, 345.0, 28,
                                    (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int((44 + 34 * flare) * n_alpha)))
                # Outer brass inlay rim (glows to accent on hover)
                rim_r = int(INLAY_BRASS[0] * (1.0 - flare) + acc[0] * flare)
                rim_g = int(INLAY_BRASS[1] * (1.0 - flare) + acc[1] * flare)
                rim_b = int(INLAY_BRASS[2] * (1.0 - flare) + acc[2] * flare)
                _C.DrawRing(c, r - 2.2 * sc, r, 0.0, 360.0, 48, (rim_r, rim_g, rim_b, int((165 + 90 * flare) * n_alpha)))
                # Inner translucent hairline ring
                _C.DrawRing(c, r - 6.5 * sc, r - 5.3 * sc, spin, spin + 280.0, 36,
                            (AERO_SHEEN[0], AERO_SHEEN[1], AERO_SHEEN[2], int((75 + 85 * flare) * n_alpha)))

                _draw_node_emblem(node.key, node.cx, node.cy, r, acc, n_alpha * (0.85 + 0.15 * flare), spin=spin)

                # Retro default-font label directly beneath the medallion (matching tier hierarchy).
                # Snap position, size, and letter spacing to exact integer pixels so the POINT-filtered
                # 10 px bitmap font never shimmers/flickers while bobbing vertically.
                btn_f = rl.get_font_default()
                lsz = float(max(10, round(node.label_size * sc * (0.96 + 0.08 * flare))))
                lsp = float(max(2, round(2.5 * sc)))
                lx = float(round(node.cx))
                ly = float(round(node.cy + r + 10.0 * sc))
                lcol = C(config.TEXT, n_alpha) if flare < 0.05 else C((255, 248, 232), n_alpha)
                if flare > 0.05:
                    glow_text(btn_f, node.label, lx, ly, lsz, lcol, C(acc, n_alpha),
                              spacing=lsp, align="center", strength=0.7 * flare * n_alpha)
                else:
                    text(btn_f, node.label, lx, ly, lsz, lcol, spacing=lsp, align="center")
                lw = measure(btn_f, node.label, lsz, lsp).x
                glow_line(lx, float(round(ly + lsz + 5.0 * sc)), (lw + 20.0 * sc) * (0.30 + 0.70 * flare),
                          acc, INLAY_BRASS, (0.28 + 0.72 * flare) * n_alpha)

            # Click radial shockwave rings
            for sx, sy, scol, age, life in self._shockwaves:
                u = age / max(1e-4, life)
                e = ease_out_cubic(u)
                sa = (1.0 - u) * (1.0 - u)
                rr = (32.0 + 170.0 * e) * sc
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawRing((sx, sy), rr - 3.5 * sc, rr + 1.5 * sc, 0, 360, 64,
                            (int(scol[0]), int(scol[1]), int(scol[2]), int(230 * sa)))
                rr2 = (22.0 + 115.0 * e) * sc
                _C.DrawRing((sx, sy), rr2 - 2.0 * sc, rr2, 0, 360, 48,
                            (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(180 * sa)))
                _C.EndBlendMode()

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

                text(f, f"v{__version__}", 32 * sc, h - 34 * sc, 12 * sc, C(config.TEXT_FAINT, bar_a), spacing=1)
                pill = rl.Rectangle(w * 0.5 - 105 * sc, h - 54 * sc, 210 * sc, 36 * sc)
                draw_aero_panel(pill, alpha=bar_a * 0.9, accent=config.CYAN_ACCENT, tint="aqua",
                                roundness=0.5, glow=self.env_hover * 0.8)
                env_txt = self.app.env.title
                em = measure(f, env_txt, 14 * sc, 1.0)
                text(f, env_txt, w * 0.5, pill.y + (pill.height - em.y) * 0.5, 14 * sc,
                     C(config.TEXT, bar_a), spacing=1.0, shadow=False, align="center")
                text(f, self.app.profile.name.upper(), w - 32 * sc, h - 36 * sc, 13 * sc,
                     C(INLAY_BRASS, bar_a * 0.92), spacing=1.0, align="right")

        # First-Boot Graphics Setup dialog (shown instead of menu buttons when config doesn't exist yet)
        if self.fb_fade > 0.005 and self.fb_rows:
            fa = self.fb_fade
            panel = self._fb_panel_rect(w, h, sc)
            pad_x = max(20.0, 28.0 * sc)
            ox = panel.x + pad_x
            ow = max(140.0, panel.width - pad_x * 2.0)
            top = panel.y + 84.0 * sc
            avail_h = max(160.0, panel.height - 156.0 * sc)
            row_step = min(76.0 * sc, avail_h / max(1, len(self.fb_rows)))

            draw_aero_panel(panel, alpha=0.93 * fa, accent=INLAY_BRASS, tint="wood",
                            radius_px=12.0 * sc, glow=0.30 * fa, corners=True)
            glow_text(f, "GRAPHICS SETUP", ox, panel.y + 18.0 * sc, 19.0 * sc,
                      C(config.TEXT, fa), C(config.GOLD, fa), spacing=1.8, align="left", strength=0.55 * fa)
            hdr_st = getattr(getattr(self.app, "hdr_ctrl", None), "status", None)
            sub_txt = "FIRST BOOT · MAX QUALITY" + (" · HDR DETECTED" if (hdr_st and hdr_st.supported) else "")
            sub_sz = fit_size(f, sub_txt, 10.0 * sc, ow, 0.9)
            text(f, sub_txt, ox, panel.y + 44.0 * sc, sub_sz, C(INLAY_BRASS, 0.90 * fa), spacing=0.9)
            glow_line(ox + ow * 0.5, panel.y + 66.0 * sc, ow, config.RED_ACCENT, config.CYAN_ACCENT, 0.65 * fa)

            for i, row in enumerate(self.fb_rows):
                ry = top + i * row_step
                val_txt, col = row.value()
                row.selector.value = val_txt
                row.selector.color = col
                row.selector.disabled = row.enabled is not None and not row.enabled()
                row.selector.layout(f, ox, ry + 19.0 * sc, ow, 16.0 * sc, "left")
                lab_col = C((
                    config.TEXT_DIM[0] + (255 - config.TEXT_DIM[0]) * row.hover * 0.5,
                    config.TEXT_DIM[1] + (240 - config.TEXT_DIM[1]) * row.hover * 0.5,
                    config.TEXT_DIM[2] + (230 - config.TEXT_DIM[2]) * row.hover * 0.5,
                ), fa)
                lw_t, lh_t = text(f, row.label, ox, ry, 12.0 * sc, lab_col, spacing=1.3)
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
            glow_text(f, "QUIT GAME?", w * 0.5, panel.y + 38.0 * sc, 28 * sc,
                      C(config.TEXT, quit_alpha), C(config.RED_ACCENT, quit_alpha), spacing=3)
            glow_line(w * 0.5, panel.y + 106.0 * sc, min(320 * sc, panel.width - 48 * sc),
                      config.RED_ACCENT, config.CYAN_ACCENT, 0.7 * quit_alpha)
            self.quit_column.draw(self.app.font, alpha=quit_alpha)
