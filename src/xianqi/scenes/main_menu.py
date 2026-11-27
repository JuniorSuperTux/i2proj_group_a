"""Main menu (CLAUDE.md Section 2.1): frameless title + glowing text triggers."""

from __future__ import annotations

import pyray as rl

from .. import __version__, config
from ..ui.title import draw_title
from ..ui.widgets import ButtonColumn, C, TextButton, glow_line, glow_text, text, ui_scale
from .backdrop import BackdropScene


def _boom(fn):
    def run(*a, **k):
        from ..combat.audio import sfx
        sfx("menu_boom")
        return fn(*a, **k)
    return run


class MainMenuScene(BackdropScene):
    def __init__(self, app, intro: bool = False) -> None:
        super().__init__(app)
        self.intro = intro
        self.bg_fade = 1.0 if not intro else 0.0
        self.ui_fade = 1.0 if not intro else 0.0
        if intro:
            self.dim = 1.0
            BackdropScene.shared_dim = 1.0
        self.column = ButtonColumn([
            TextButton("START LOBBY", self.start_lobby, hint="Host a LAN match on your network"),
            TextButton("JOIN LOBBY", self.join_lobby, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT,
                       hint="Find a lobby on your network"),
            TextButton("RULES & TUTORIAL", _boom(self.rules), size=30, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT),
            TextButton("SETTINGS", self.settings, size=28, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT,
                       hint="Graphics, Battlefield, Default Rules & Side"),
            TextButton("QUIT", self.ask_quit, size=24),
        ], spacing=56)
        self.confirm_quit = False
        self.quit_fade = 0.0
        self.quit_column = ButtonColumn([
            TextButton("CONFIRM QUIT", self._confirm_quit, size=32, accent=config.RED_ACCENT,
                       hint="Exit Xianqi Chaos to desktop"),
            TextButton("STAY", self._cancel_quit, size=32, accent=config.CYAN_ACCENT, accent2=config.RED_ACCENT,
                       hint="Return to the main menu"),
        ], spacing=60)
        self.t = 0.0

    def start_lobby(self) -> None:
        from ..combat.audio import sfx
        from .host_lobby import HostLobbyScene

        sfx("menu_boom")
        self.app.go(HostLobbyScene(self.app))

    def join_lobby(self) -> None:
        from ..combat.audio import sfx
        from .join_lobby import JoinLobbyScene

        sfx("menu_boom")
        self.app.go(JoinLobbyScene(self.app))

    def rules(self) -> None:
        from .rules import RulesScene

        self.app.go(RulesScene(self.app))

    def settings(self) -> None:
        from ..combat.audio import sfx
        from .settings import SettingsScene

        sfx("menu_boom")
        self.app.go(SettingsScene(self.app))

    def ask_quit(self) -> None:
        self.confirm_quit = True
        self.dim = 0.35
        self.quit_column.focus = 1

    def _cancel_quit(self) -> None:
        self.confirm_quit = False
        self.dim = 0.0

    def _confirm_quit(self) -> None:
        self.app.quit_requested = True

    def quit(self) -> None:
        self.ask_quit()

    def handle_escape(self) -> bool:
        if self.intro:
            self.bg_fade = 1.0
            self.ui_fade = 1.0
            self.dim = 0.0
            self.intro = False
            return True
        if self.confirm_quit:
            self._confirm_quit()
            return True
        self.ask_quit()
        return True

    def update(self, dt: float) -> None:
        super().update(dt)
        self.t += dt
        w, h = rl.get_screen_width(), rl.get_screen_height()
        self.column.layout(w / 2, h * 0.44)
        self.quit_column.layout(w / 2, h * 0.53)

        if self.intro:
            mouse, clicked = self.mouse()
            if clicked or rl.is_key_pressed(rl.KEY_SPACE) or rl.is_key_pressed(rl.KEY_ENTER):
                self.bg_fade = 1.0
                self.ui_fade = 1.0
                self.dim = 0.0
                self.intro = False
            elif self.bg_fade < 1.0:
                self.bg_fade = min(1.0, self.bg_fade + dt / 0.55)
                self.dim = max(0.0, 1.0 - self.bg_fade)
                return
            elif self.ui_fade < 1.0:
                self.ui_fade = min(1.0, self.ui_fade + dt / 0.38)
                self.dim = 0.0
                if self.ui_fade < 0.6:
                    return
            else:
                self.dim = 0.0
                self.intro = False

        # Two-phase fade animation: 0.16s fade out, 0.16s fade in (matching UI_FADE)
        fade_step = dt / 0.32
        if self.confirm_quit:
            self.quit_fade = min(1.0, self.quit_fade + fade_step)
            self.dim = 0.35
        else:
            self.quit_fade = max(0.0, self.quit_fade - fade_step)
            self.dim = 0.0

        if self.app.scenes.transitioning:
            return

        mouse, clicked = self.mouse()
        if self.quit_fade > 0.5:
            if self.quit_fade >= 0.85:
                self.quit_column.update(self.app.font, dt, mouse, clicked)
        else:
            if self.quit_fade <= 0.15:
                self.column.update(self.app.font, dt, mouse, clicked)
                sc = ui_scale()
                env_rect = rl.Rectangle(w / 2 - 160 * sc, h - 44 * sc, 320 * sc, 34 * sc)
                if rl.is_key_pressed(rl.KEY_B) or (clicked and rl.check_collision_point_rec(mouse, env_rect)):
                    self.app.set_env(self.app.env.next())   # also the default battlefield when hosting

    def draw_ui(self) -> None:
        f = self.app.font
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()

        # Soft dark vignette band behind the title for legibility (no frame)
        rl.draw_rectangle_gradient_v(0, 0, w, int(h * 0.42), rl.Color(3, 3, 5, 170), rl.Color(3, 3, 5, 0))
        title_h = draw_title(self.app.assets, self.app.fonts.title, w / 2, h * 0.22, self.app.time)
        sub_y = h * 0.22 + title_h * 0.52 + 14 * sc
        text(self.app.font, "楚河 · 漢界   —   A CHINESE CHESS WAR ON THE DARK WATER", w / 2, sub_y,
             12 * sc, C(config.TEXT_DIM), spacing=2, align="center")

        # Two-phase alpha calculation matching UI_FADE
        if self.quit_fade <= 0.5:
            menu_alpha = max(0.0, 1.0 - self.quit_fade * 2.0) * self.ui_fade
            quit_alpha = 0.0
        else:
            menu_alpha = 0.0
            quit_alpha = min(1.0, (self.quit_fade - 0.5) * 2.0)

        # Main menu elements
        if menu_alpha > 0.001:
            self.column.draw(self.app.font, alpha=menu_alpha)
            foot = 10 * sc
            rt_tag = "ON" if self.app.ray_tracing else "OFF"
            hdr_tag = "ON" if getattr(self.app, "hdr", False) else "OFF"
            binds = [f"F4  GLOBAL ILLUMINATION ({rt_tag})", f"F5  HDR ({hdr_tag})", "F2  FXAA", "F3  FPS", "F11  FULLSCREEN"]
            line_h = 16 * sc
            base_y = h - 28 * sc
            for i, ln in enumerate(reversed(binds)):
                text(self.app.font, ln, 24 * sc, base_y - line_h * (i + 1) - 4 * sc, foot, C(config.TEXT_FAINT, menu_alpha), spacing=1)
            text(self.app.font, f"v{__version__}", 24 * sc, base_y, foot, C(config.TEXT_FAINT, menu_alpha), spacing=1)
            env_label = f"BACKDROP < {self.app.env.title} > (B)"
            text(self.app.font, env_label, w / 2, h - 28 * sc, foot, C(config.TEXT_DIM, menu_alpha), spacing=1, align="center")
            text(self.app.font, f"PLAYING AS {self.app.profile.name.upper()}", w - 24 * sc, h - 28 * sc, foot,
                 C(config.TEXT_DIM, menu_alpha), spacing=1, align="right")

        # Quit confirmation dialog elements
        if quit_alpha > 0.001:
            glow_text(self.app.font, "QUIT GAME?", w / 2, h * 0.39, 44 * sc,
                      C(config.TEXT, quit_alpha), C(config.RED_ACCENT, quit_alpha), spacing=5)
            text(self.app.font, "ARE YOU SURE YOU WANT TO EXIT?   ·   PRESS ESC AGAIN TO QUIT",
                 w / 2, h * 0.39 + 54 * sc, 12 * sc, C(config.TEXT_DIM, quit_alpha), spacing=2, align="center")
            glow_line(w / 2, h * 0.48, 380 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.7 * quit_alpha)
            self.quit_column.draw(self.app.font, alpha=quit_alpha)
