"""Automated screen tour used for visual smoke testing (`main.py --smoke DIR`).

Visits every screen, plays a few board moves (including a capture so the
shatter debris and arena toast fire) and saves a screenshot of each step.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("xianqi.smoke")


def install(app, out_dir: str) -> None:
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    from ..game import Move, Side
    from ..net.link import LocalLink
    from ..scenes.game import GameScene
    from ..scenes.host_lobby import HostLobbyScene
    from ..scenes.join_lobby import JoinLobbyScene
    from ..scenes.rules import RulesScene

    state = {"t": 0.0, "i": 0, "game": None}

    def start_game():
        g = GameScene(app, LocalLink({Side.RED: "Red", Side.BLACK: "Black"}))
        state["game"] = g
        app.go(g, instant=True)

    def move(s):
        def f():
            g = state["game"]
            g.link.submit_move(Move.decode(s))
        return f

    def select(sq):
        def f():
            state["game"]._select(sq)
            state["game"].hover = sq
        return f

    def shot(name):
        def f():
            app.screenshot_request = os.path.join(out_dir, name)
            log.info("screenshot %s", name)
        return f

    def go(scene_factory):
        return lambda: app.go(scene_factory(), instant=True)

    timeline = [
        (2.5, shot("01_menu.png")),
        (2.6, go(lambda: RulesScene(app, page=6))),
        (3.4, shot("02_rules_cannon.png")),
        (3.5, go(lambda: RulesScene(app, page=10))),
        (4.2, shot("03_rules_arenas.png")),
        (4.3, go(lambda: HostLobbyScene(app))),
        (5.3, shot("04_host_lobby.png")),
        (5.4, go(lambda: JoinLobbyScene(app))),
        (7.2, shot("05_join_lobby.png")),
        (7.3, start_game),
        (9.8, select((1, 2))),
        (10.4, shot("06_board_select.png")),
        (10.5, move("1219")),
        (11.1, shot("07_capture_debris.png")),
        (12.5, move("0919")),
        (13.6, move("7276")),
        (15.0, shot("08_board_after.png")),
        (15.2, lambda: setattr(state["game"].camera, "goal_pitch", 0.55)),
        (16.4, shot("09_board_low_angle.png")),
        (16.6, lambda: app.__setattr__("fxaa", True)),
        (17.4, shot("10_board_fxaa.png")),
        (17.6, lambda: setattr(app, "quit_requested", True)),
    ]

    def hook(app_, dt):
        state["t"] += dt
        while state["i"] < len(timeline) and state["t"] >= timeline[state["i"]][0]:
            try:
                timeline[state["i"]][1]()
            except Exception:
                log.exception("smoke step %d failed", state["i"])
            state["i"] += 1

    app.frame_hooks.append(hook)
