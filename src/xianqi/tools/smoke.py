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
    from ..scenes.fighters import FightersScene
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
            from ..battle.duel import INTRO_HOLD
            state["battle"].driver.phase_t = INTRO_HOLD     # the tour skips the intros
        return f

    def act(**kw):
        def f():
            from ..combat.fighter import Intent

            state["battle"].scripted_intent = Intent(**kw)
        return f

    def B():
        return state["battle"]

    def Intent_(**kw):
        from ..combat.fighter import Intent
        return Intent(**kw)

    def climb_setup():
        from ..combat.fighter import State
        sc = B()
        me = sc.sim.local
        me.position, me.velocity = (0.0, 0.0, 9.8), (0.0, 0.0, 0.0)        # facing the front wall (z = 11.1)
        me.enter(State.IDLE)
        sc.camera.yaw = 0.0
        sc.camera.pitch = 0.15
        sc.sim.remote.position = (6.0, 0.0, 0.0)

    def pickups_setup():
        sc = B()
        st = sc.sim.state
        me = sc.sim.local
        me.position, me.velocity = (0.0, 0.0, 3.0), (0.0, 0.0, 0.0)
        from ..battle.state import Pickup
        st.pickups = [Pickup(-0.6, 4.4, "heal", st.elapsed), Pickup(0.9, 5.6, "boost", st.elapsed)]
        sc.camera.yaw = 0.0
        sc.camera.pitch = 0.35

    timeline = [
        (2.5, shot("01_menu.png")),
        (2.6, go(lambda: FightersScene(app, initial_idx=5))),
        (3.4, shot("02_fighters_cannon.png")),
        (3.5, go(lambda: RulesScene(app, page=0))),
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
        # Arena duel sandbox, third person (CLAUDE.md 13-19). Each duel opens with a 3 s countdown.
        (27.2, sandbox("general:queen", "sea")),
        (28.4, shot("15_battle_countdown.png")),
        (30.6, shot("16_battle_third_person.png")),
        (30.7, lambda: state["battle"].clash_test()),
        (30.83, shot("17_battle_clash.png")),
        (31.9, act(special=True)),                     # General: burning chain whirl (19.5)
        (32.35, shot("18_general_whirl.png")),
        (32.6, lambda: B().sim.state.ult.add(100)),
        (32.7, act(heavy=True)),                       # General: meteor shower
        (33.7, shot("19_meteor_warning.png")),
        (34.6, shot("20_meteor_impact.png")),
        (34.8, sandbox("chariot:soldier", "lava")),
        (38.0, lambda: B().sim.state.ult.add(100)),
        (38.1, act(heavy=True)),                       # Chariot: war chariots down 8 lanes
        (38.8, shot("21_chariot_lanes.png")),
        (40.0, shot("22_war_chariots.png")),
        (40.2, sandbox("cannon:horse", "sky")),
        (43.4, lambda: B().sim.state.ult.add(100)),
        (43.5, act(heavy=True, aim=(2.2, 0.0, 0.0))),  # Cannon: nuke targeting (seen by both players)
        (43.9, shot("23_nuke_target.png")),
        (44.0, act(light=True, aim=(2.2, 0.0, 0.0))),
        (44.6, shot("24_nuke_falling.png")),
        (45.35, shot("25_nuke_blast.png")),
        (46.4, sandbox("soldier:advisor", "sea")),
        (49.7, act(special=True)),                     # Pawn: second sword + bouncing bubble
        (50.1, shot("26_pawn_dual.png")),
        (51.0, shot("27_pawn_bubble.png")),
        (51.1, lambda: B().sim.state.ult.add(100)),
        (51.2, act(heavy=True)),                       # Pawn: pull / push force field
        (52.4, shot("28_force_field.png")),
        (52.6, sandbox("advisor:horse", "lava")),
        (55.9, act(special=True)),                     # Advisor: upswing launch + helicopter
        (56.5, shot("29_advisor_heli.png")),
        (57.0, lambda: B().sim.state.ult.add(100)),
        (57.1, act(heavy=True)),                       # Advisor: spike wave
        (57.9, shot("30_spike_wave.png")),
        (58.2, sandbox("horse:elephant", "sky")),
        (61.5, lambda: B().sim.state.ult.add(100)),
        (61.6, act(heavy=True)),                       # Horse: boomerang spears
        (62.3, shot("31_horse_spears.png")),
        (63.2, act(dash=True, move=(0.0, -1.0))),      # dash after-images
        (63.29, shot("32_dash_afterimage.png")),
        (63.5, sandbox("elephant:chariot", "sea")),
        (66.8, lambda: setattr(B(), "scripted_hold", [Intent_(light_held=True), 0.9])),
        (66.85, act(light=True, light_held=True)),     # Elephant: charging the crossbow
        (67.5, shot("33_crossbow_charge.png")),
        (68.25, act(special=True)),                    # Elephant: push + watchtower
        (68.45, lambda: setattr(B().camera, "zoom", 7.0)),
        (69.0, shot("34_watchtower.png")),
        (69.1, sandbox("queen:soldier", "sea")),
        (72.3, lambda: climb_setup()),
        (72.35, lambda: setattr(B(), "scripted_hold", [Intent_(move=(0.0, 1.0)), 1.6])),
        (73.3, shot("35_climb_weapon_dissolved.png")),
        (74.2, lambda: pickups_setup()),
        (74.9, shot("36_pickups.png")),
        (75.0, lambda: setattr(B(), "scripted_hold", [Intent_(move=(0.0, 1.0)), 0.9])),
        (75.7, shot("37_pickup_glow.png")),
        (75.9, lambda: B().sim.state.player.apply_damage(B().sim.state.player.max_hp * 0.55)),
        (76.6, shot("38_battle_hurt_blood.png")),
        (76.7, lambda: B().sim.state.player.apply_damage(B().sim.state.player.max_hp * 0.35)),
        (77.4, shot("39_battle_low_hp_blood.png")),
        (77.5, lambda: B().sim.state.enemy.apply_damage(9999)),
        (78.9, shot("40_battle_shatter_victory.png")),
        (79.1, lambda: setattr(app, "quit_requested", True)),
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
