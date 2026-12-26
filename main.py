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

# Hybrid-GPU laptops route python.exe to the power-saving integrated GPU (e.g. an
# AMD Radeon 610M next to an RTX 5060), which made the game run at ~45 fps. This
# asks NVIDIA Optimus for the dedicated GPU; it must be set before raylib opens
# the OpenGL context. Harmless on desktops / single-GPU machines.
if sys.platform == "win32":
    os.environ.setdefault("SHIM_MCCOMPAT", "0x800000001")
elif sys.platform.startswith("linux") and not os.environ.get("XQ_NO_PRIME") and not os.environ.get("DRI_PRIME"):
    _nv_egl = "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"
    if os.path.exists(_nv_egl) and os.path.exists("/dev/nvidia0"):
        # Override power-saving desktop defaults (e.g. __NV_PRIME_RENDER_OFFLOAD=0 / mesa)
        # all together so EGL and GLX never disagree. Set XQ_NO_PRIME=1 to stay on the iGPU.
        os.environ["__NV_PRIME_RENDER_OFFLOAD"] = "1"
        os.environ["__GLX_VENDOR_LIBRARY_NAME"] = "nvidia"
        os.environ["__EGL_VENDOR_LIBRARY_FILENAMES"] = _nv_egl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="XIANQI: CHAOS")
    parser.add_argument("--rules", action="store_true", help="open the rules screen")
    parser.add_argument("--fighters", action="store_true", help="open the fighters screen")
    parser.add_argument("--host", action="store_true", help="open START LOBBY directly")
    parser.add_argument("--join", action="store_true", help="open JOIN LOBBY directly")
    parser.add_argument("--name", help="player name for this session")
    parser.add_argument("--size", default="1600x900", help="window size, e.g. 1920x1080")
    parser.add_argument("--smoke", metavar="DIR", help="run the automated screen tour and save screenshots")
    parser.add_argument("--battle-sandbox", nargs="?", const="soldier:advisor", metavar="YOU:ENEMY",
                        help="developer tool: 3D arena combat sandbox, e.g. general:queen")
    parser.add_argument("--battlefield", choices=["sea", "sky", "lava"], help="battlefield for --battle-sandbox")
    parser.add_argument("--arena", choices=["imperial_palace", "riverside", "scarred_land"],
                        help="arena for --battle-sandbox")
    parser.add_argument("--net-test", nargs=2, metavar=("ROLE", "DIR"),
                        help="developer tool: scripted two-process LAN duel test (ROLE = host | client)")
    parser.add_argument("--port", type=int, default=0, help="UDP port for --net-test")
    parser.add_argument("--bench", nargs="?", type=float, const=8.0, metavar="SECONDS",
                        help="developer tool: duel frame-time benchmark for every piece")
    parser.add_argument("--profile", metavar="FILE", help="with --bench: write cProfile stats to FILE")
    parser.add_argument("--check", action="store_true", help="load every library the game needs, then exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s: %(message)s")
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

    from xianqi import config as _cfg
    if sys.platform == "win32" and getattr(sys, "frozen", False) and len(sys.argv) <= 1:
        if os.path.isdir(_cfg.ASSET_DIR):
            try:
                os.chdir(_cfg.ROOT_DIR)
            except OSError:
                pass

    from xianqi.core.app import App

    if args.check:           # tools/package/build.py runs this on a finished build
        import enet  # noqa: F401
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
        from xianqi.battle import scene  # noqa: F401
        from xianqi.net import session  # noqa: F401

        return 0

    w, _, h = args.size.lower().partition("x")
    app = App(int(w), int(h))
    if args.name:
        from xianqi.net.protocol import clean_name

        app.profile.name = clean_name(args.name)

    if args.bench:
        from xianqi.tools.bench import run as run_bench

        try:
            run_bench(app, args.bench, args.profile)
        finally:
            app.shutdown()
        return 0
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
    elif args.fighters:
        from xianqi.scenes.fighters import FightersScene

        first = FightersScene(app)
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
        if args.arena:
            cfg.board_xy = {
                "imperial_palace": (4, 1),
                "riverside": (4, 4),
                "scarred_land": (1, 1),
            }[args.arena]
        first = DuelScene.sandbox(app, cfg)
    app.run(first)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
