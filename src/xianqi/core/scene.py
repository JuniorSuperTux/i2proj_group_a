"""Scene base class and a fading scene manager."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import pyray as rl

if TYPE_CHECKING:  # pragma: no cover
    from .app import App


class Scene:
    """Lifecycle: enter() -> [update(dt); draw_world(); draw_ui()]* -> exit()."""

    def __init__(self, app: "App") -> None:
        self.app = app

    def enter(self) -> None:
        pass

    def exit(self) -> None:
        pass

    def update(self, dt: float) -> None:
        pass

    def prepare_world(self) -> None:
        """Offscreen passes (shadow maps) that must run outside any render target."""

    def draw_world(self) -> None:
        """3D content (may be routed through the FXAA post pass)."""

    def draw_ui(self) -> None:
        """2D overlay, always drawn crisp on the back buffer."""

    def handle_escape(self) -> bool:
        """Handle ESC key press. Return True if consumed."""
        return False

    def is_capturing_input(self) -> bool:
        """Return True while capturing a keybind, typing in text inputs, or showing a modal."""
        return False


class SceneManager:
    FADE = 0.28
    UI_FADE = 0.22
    MIST_IN = 1.15
    MIST_OUT = 1.25

    def __init__(self) -> None:
        self.current: Optional[Scene] = None
        self._next: Optional[Scene] = None
        self._fade = 0.0           # 0 = fully visible, 1 = covered / hidden
        self._dir = 0              # +1 fading/surging in, -1 fading/parting out
        self._ui_only = False      # when True, only UI fades; world/screen does not fade to black
        self._transition = "fade"  # "fade" | "mist"
        self._mist_env = None      # Env (or str) driving the elemental mist palette
        self._just_swapped = False # clamps the 1st post-swap dt so heavy exit()/enter() never jumps u_sweep

    def switch(self, scene: Scene, instant: bool = False, ui_only: bool = False,
               transition: str = "fade", mist_env=None) -> None:
        if instant or self.current is None:
            if self.current is not None:
                self.current.exit()
            self.current = scene
            scene.enter()
            self._fade, self._dir = (1.0, -1) if not instant else (0.0, 0)
            self._ui_only = ui_only if not instant else False
            self._transition = transition if not instant else "fade"
            self._mist_env = mist_env if not instant else None
            return
        if self._dir > 0:
            self._next = scene
            self._ui_only = ui_only
            self._transition = transition
            self._mist_env = mist_env
            return
        self._next = scene
        self._dir = 1
        self._ui_only = ui_only
        self._transition = transition
        self._mist_env = mist_env

    @property
    def transitioning(self) -> bool:
        return self._dir != 0

    @property
    def ui_alpha(self) -> float:
        if self._ui_only and self._dir != 0:
            return max(0.0, min(1.0, 1.0 - self._fade))
        return 1.0

    def update(self, dt: float) -> None:
        if self._ui_only:
            fade_time = self.UI_FADE
        elif self._transition == "mist":
            fade_time = self.MIST_IN if self._dir > 0 else self.MIST_OUT
        else:
            fade_time = self.FADE
        dt_step = min(dt, 1.0 / 30.0) if self._transition == "mist" else dt
        swapped_now = False
        if self._dir > 0:
            self._fade = min(1.0, self._fade + dt_step / fade_time)
            if self._fade >= 1.0 and self._next is not None:
                if self.current is not None:
                    self.current.exit()
                self.current, self._next = self._next, None
                self.current.enter()
                self._dir = -1
                self._just_swapped = True
                swapped_now = True
        elif self._dir < 0:
            if self._just_swapped:
                self._just_swapped = False
                dt_step = min(dt_step, 1.0 / 60.0)
                swapped_now = True
            self._fade = max(0.0, self._fade - dt_step / fade_time)
            if self._fade <= 0.0:
                self._dir = 0
                self._ui_only = False
                self._transition = "fade"
                self._mist_env = None
                self._just_swapped = False
        if self.current is not None:
            self.current.update(min(dt, 1.0 / 60.0) if swapped_now else dt)
        self._update_music(dt)

    def _update_music(self, dt: float) -> None:
        from ..music import bgm
        cur = self.current
        name = type(cur).__name__ if cur is not None else ""
        if name == "MainMenuScene":
            bgm.play("menu", ducked=bool(getattr(cur, "confirm_quit", False)))
        elif name in ("HostLobbyScene", "JoinLobbyScene", "RulesScene", "FightersScene", "SettingsScene", "LicensesScene"):
            bgm.play("menu", ducked=True)
        elif name == "DuelScene":
            driver = getattr(cur, "driver", None)
            if getattr(driver, "phase", None) == "connecting":
                # Hold battle BGM until DUEL_GO fires on both host & guest so playback starts in sync
                bgm.play(None)
            else:
                bgm.play(
                    "combat",
                    ducked=getattr(cur, "overlay", None) is not None,
                    env=getattr(cur, "env", None),
                    boss=bool(getattr(cur, "is_boss_battle", False)),
                    track=getattr(cur, "bgm_track", None),
                )
        else:
            bgm.play(None)
        bgm.update(dt)

    def draw_fade(self, assets=None, t: float = 0.0) -> None:
        if self._ui_only or self._fade <= 0.001:
            return
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._transition == "mist":
            env_val = self._mist_env.value if hasattr(self._mist_env, "value") else str(self._mist_env or "sea").lower()
            # Monotonic 0 -> 0.5 (full cover / instant swap) -> 1.0 (exited off opposite side)
            sweep = (0.5 * self._fade) if self._dir >= 0 else (1.0 - 0.5 * self._fade)
            if env_val == "lava":
                if assets is not None:
                    lt = getattr(assets, "_lava_transition", None)
                    if lt is None:
                        from ..render.lava_transition import LavaWoodTransition

                        lt = LavaWoodTransition(assets)
                        assets._lava_transition = lt
                    if lt.draw(sweep, t):
                        return
                fb_col = (42, 12, 6)
                rl.draw_rectangle(0, 0, w, h, rl.Color(*fb_col, int(255 * min(1.0, self._fade))))
                return
            if env_val == "sky":
                # Natural twilight sunlit cumulus clouds (cool lavender-slate belly, warm ivory crests)
                dark, mid, bright, accent, mode = (
                    (0.34, 0.34, 0.44), (0.78, 0.71, 0.68), (0.98, 0.93, 0.85), (1.00, 0.82, 0.52), 1.0,
                )
                fb_col = (210, 195, 180)
            else:
                # Authentic cool silver-white water vapor / sea mist (水氣 / 水霧)
                dark, mid, bright, accent, mode = (
                    (0.16, 0.24, 0.30), (0.50, 0.60, 0.66), (0.86, 0.92, 0.95), (0.74, 0.90, 0.96), 0.0,
                )
                fb_col = (128, 152, 168)
            sh = getattr(assets, "mist_transition", None) if assets is not None else None
            if sh is not None and sh.valid:
                from ..render.gl import draw_fullscreen_quad

                rw, rh = rl.get_render_width(), rl.get_render_height()
                sh.set_vec("u_resolution", (float(rw), float(rh)))
                sh.set_float("u_time", t)
                sh.set_float("u_sweep", sweep)
                sh.set_float("u_envMode", mode)
                sh.set_vec("u_mistDark", dark)
                sh.set_vec("u_mistMid", mid)
                sh.set_vec("u_mistBright", bright)
                sh.set_vec("u_accentGlow", accent)
                rl.begin_blend_mode(rl.BLEND_ALPHA)
                rl.begin_shader_mode(sh.shader)
                draw_fullscreen_quad(float(w), float(h))
                rl.end_shader_mode()
                rl.end_blend_mode()
                return
            rl.draw_rectangle(0, 0, w, h, rl.Color(*fb_col, int(255 * min(1.0, self._fade))))
            return
        rl.draw_rectangle(0, 0, w, h, rl.Color(3, 3, 5, int(255 * self._fade)))
