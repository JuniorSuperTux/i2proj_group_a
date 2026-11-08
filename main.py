"""XIANQI: CHAOS — entry point.

    python main.py                 # launch the game
    python main.py --rules         # open Rules & Tutorial
    python main.py --smoke DIR     # headless-ish smoke run: visit every screen, save screenshots to DIR
    python main.py --battle-sandbox general:queen   # developer arena-combat sandbox (CLAUDE.md 13-14)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="XIANQI: CHAOS")
    parser.add_argument("--rules", action="store_true", help="open the rules & tutorial")
    parser.add_argument("--host", action="store_true", help="open START LOBBY directly")
    parser.add_argument("--join", action="store_true", help="open JOIN LOBBY directly")
    parser.add_argument("--name", help="player name for this session")
    parser.add_argument("--size", default="1600x900", help="window size, e.g. 1920x1080")
    parser.add_argument("--smoke", metavar="DIR", help="run the automated screen tour and save screenshots")
    parser.add_argument("--battle-sandbox", nargs="?", const="soldier:advisor", metavar="YOU:ENEMY",
                        help="developer tool: 3D arena combat sandbox, e.g. general:queen")
    parser.add_argument("--battlefield", choices=["sea", "sky", "lava"], help="battlefield for --battle-sandbox")
    parser.add_argument("--net-test", nargs=2, metavar=("ROLE", "DIR"),
                        help="developer tool: scripted two-process LAN duel test (ROLE = host | client)")
    parser.add_argument("--port", type=int, default=0, help="UDP port for --net-test")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s: %(message)s")
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

    from xianqi.core.app import App

    w, _, h = args.size.lower().partition("x")
    app = App(int(w), int(h))
    if args.name:
        from xianqi.net.protocol import clean_name

        app.profile.name = clean_name(args.name)

    if args.smoke:
        from xianqi.tools.smoke import install

        install(app, args.smoke)
    if args.net_test:
        from xianqi import config as cfg
        from xianqi.tools.net_duel_test import install as install_net

        install_net(app, args.net_test[0], args.net_test[1], args.port or cfg.GAME_PORT + 50)

    first = None
    if args.rules:
        from xianqi.scenes.rules import RulesScene

        first = RulesScene(app)
    elif args.host:
        from xianqi.scenes.host_lobby import HostLobbyScene

        first = HostLobbyScene(app)
    elif args.join:
        from xianqi.scenes.join_lobby import JoinLobbyScene

        first = JoinLobbyScene(app)
    elif args.battle_sandbox:
        from xianqi.battle.scene import BattleConfig, DuelScene
        from xianqi.render.environment import Env

        cfg = BattleConfig.parse(args.battle_sandbox)
        if args.battlefield:
            cfg.env = Env.parse(args.battlefield)
        first = DuelScene.sandbox(app, cfg)
    app.run(first)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
