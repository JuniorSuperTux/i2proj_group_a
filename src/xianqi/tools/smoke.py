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

    def hold(sq, xz):
        def f():
            state["game"].scripted_drag = (sq, xz)
        return f

    def let_go():
        def f():
            g = state["game"]
            sq, pt = g.scripted_drag
            g.scripted_drag = None
            g._release(pt)
        return f

    def battlefield(env):
        def f():
            g = GameScene(app, LocalLink({Side.RED: "Red", Side.BLACK: "Black"}, env=env))
            state["game"] = g
            app.go(g, instant=True)
        return f

    def drown(sq, xz):
        return lambda: state["game"].link.submit_drown(sq, xz)

    def shot(name):
        def f():
            app.screenshot_request = os.path.join(out_dir, name)
            log.info("screenshot %s", name)
        return f

    def go(scene_factory):
        return lambda: app.go(scene_factory(), instant=True)

    def sandbox(spec, env):
        def f():
            from ..battle.scene import BattleConfig, DuelScene
            from ..render.environment import Env

            cfg = BattleConfig.parse(spec)
            cfg.env, cfg.seed, cfg.sparring_ai = Env.parse(env), 7, False
            state["battle"] = DuelScene.sandbox(app, cfg)
            app.go(state["battle"], instant=True)
            state["battle"].show_help = False
        return f

    def act(**kw):
        def f():
            from ..combat.fighter import Intent

            state["battle"].scripted_intent = Intent(**kw)
        return f

    timeline = [
        (2.5, shot("01_menu.png")),
        (2.6, go(lambda: RulesScene(app, page=6))),
        (3.4, shot("02_rules_cannon.png")),
        (3.5, go(lambda: RulesScene(app, page=11))),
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
        (13.6, hold((7, 2), (7.25, -2.85))),          # hovering near h3: landing reticle
        (14.2, shot("08_drag_landing_indicator.png")),
        (14.3, hold((7, 2), (7.05, -2.2))),           # back over the origin: return marker
        (14.8, shot("08b_drag_return_marker.png")),
        (14.9, let_go()),                             # dropped on origin -> no move
        (15.3, hold((7, 2), (7.6, -3.5))),            # between squares: no snap
        (15.7, let_go()),
        (16.0, hold((7, 2), (7.1, -5.9))),            # near h5 -> moves
        (16.4, let_go()),
        (17.6, drown((2, 6), (-3.2, -7.2))),
        (18.15, shot("09_sea_cast_splash.png")),
        (19.4, shot("10_residue_kept.png")),
        (19.6, battlefield("sky")),
        (21.5, drown((0, 3), (-3.0, -2.0))),
        (22.6, shot("11_sky_fall.png")),
        (23.3, shot("12_sky_cloud_burst.png")),
        (23.5, battlefield("lava")),
        (25.4, drown((8, 3), (11.0, -2.5))),
        (26.1, shot("13_lava_flare.png")),
        (27.0, shot("14_lava_smoke.png")),
        # Arena duel sandbox, third person (CLAUDE.md 13-15). Each duel opens with a 3 s countdown.
        (27.2, sandbox("general:queen", "sea")),
        (28.4, shot("15_battle_countdown.png")),
        (30.6, shot("16_battle_third_person.png")),
        (30.7, lambda: state["battle"].clash_test()),
        (30.83, shot("17_battle_clash.png")),
        (31.9, act(special=True)),                     # General: big slash + flying wave (17.6)
        (32.3, shot("18_battle_dragon_arc.png")),
        (32.6, sandbox("queen:horse", "lava")),
        (35.7, lambda: state["battle"].sim.state.ult.add(100)),
        (35.8, act(heavy=True)),                       # Queen ult: flaming triple slice (17.7)
        (35.9, act(move=(1.0, 0.0))),
        (36.0, act(light=True)),
        (36.55, shot("19_battle_lava_burns.png")),
        (36.7, sandbox("elephant:soldier", "sky")),
        (40.0, act(special=True)),
        (40.45, shot("20_battle_sky_shockwave.png")),
        (40.6, lambda: state["battle"].sim.state.player.apply_damage(state["battle"].sim.state.player.max_hp * 0.86)),
        (41.4, shot("21_battle_low_hp_blood.png")),
        (41.5, lambda: state["battle"].sim.state.enemy.apply_damage(9999)),
        (42.9, shot("22_battle_shatter_victory.png")),
        (43.1, lambda: setattr(app, "quit_requested", True)),
    ]

    def hook(app_, dt):
        if not app_.booted:
            state["boot"] = state.get("boot", 0.0) + dt
            if state["boot"] > 0.25 and not state.get("boot_shot"):
                state["boot_shot"] = True
                shot("00_boot.png")()
            return
        state["t"] += dt
        while state["i"] < len(timeline) and state["t"] >= timeline[state["i"]][0]:
            try:
                timeline[state["i"]][1]()
            except Exception:
                log.exception("smoke step %d failed", state["i"])
            state["i"] += 1

    app.frame_hooks.append(hook)
