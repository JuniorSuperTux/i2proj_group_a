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


class SceneManager:
    FADE = 0.28
    UI_FADE = 0.16

    def __init__(self) -> None:
        self.current: Optional[Scene] = None
        self._next: Optional[Scene] = None
        self._fade = 0.0       # 0 = fully visible, 1 = black / hidden
        self._dir = 0          # +1 fading out, -1 fading in
        self._ui_only = False  # when True, only UI fades; world/screen does not fade to black

    def switch(self, scene: Scene, instant: bool = False, ui_only: bool = False) -> None:
        if instant or self.current is None:
            if self.current is not None:
                self.current.exit()
            self.current = scene
            scene.enter()
            self._fade, self._dir = (1.0, -1) if not instant else (0.0, 0)
            self._ui_only = ui_only if not instant else False
            return
        if self._dir > 0:
            self._next = scene
            self._ui_only = ui_only
            return
        self._next = scene
        self._dir = 1
        self._ui_only = ui_only

    @property
    def transitioning(self) -> bool:
        return self._dir != 0

    @property
    def ui_alpha(self) -> float:
        if self._ui_only and self._dir != 0:
            return max(0.0, min(1.0, 1.0 - self._fade))
        return 1.0

    def update(self, dt: float) -> None:
        fade_time = self.UI_FADE if self._ui_only else self.FADE
        if self._dir > 0:
            self._fade = min(1.0, self._fade + dt / fade_time)
            if self._fade >= 1.0 and self._next is not None:
                if self.current is not None:
                    self.current.exit()
                self.current, self._next = self._next, None
                self.current.enter()
                self._dir = -1
        elif self._dir < 0:
            self._fade = max(0.0, self._fade - dt / fade_time)
            if self._fade <= 0.0:
                self._dir = 0
                self._ui_only = False
        if self.current is not None:
            self.current.update(dt)
        self._update_music(dt)

    def _update_music(self, dt: float) -> None:
        from ..music import bgm
        cur = self.current
        name = type(cur).__name__ if cur is not None else ""
        if name == "MainMenuScene":
            bgm.play("menu", ducked=bool(getattr(cur, "confirm_quit", False)))
        elif name in ("HostLobbyScene", "JoinLobbyScene", "RulesScene", "SettingsScene"):
            bgm.play("menu", ducked=True)
        elif name == "DuelScene":
            bgm.play("combat", ducked=getattr(cur, "overlay", None) is not None)
        else:
            bgm.play(None)
        bgm.update(dt)

    def draw_fade(self) -> None:
        if not self._ui_only and self._fade > 0.001:
            rl.draw_rectangle(0, 0, rl.get_screen_width(), rl.get_screen_height(),
                              rl.Color(3, 3, 5, int(255 * self._fade)))
