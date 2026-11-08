#!/usr/bin/env python3
"""
Standalone launcher for the battle HUD + empty test arena.

    python battle_test.py
    python battle_test.py --player general --enemy chariot --defender --x 4 --y 8

Fighters, weapons, clash engine and VFX are live; see src/battle/battle_scene.py for keys.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pyray as pr
import raylib as rl

from src.battle.battle_scene import BattleConfig, BattleScene
from src.battle.combat_data import PieceType, Team


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    pieces = [p.value for p in PieceType]
    ap = argparse.ArgumentParser(description="XIANQI: CHAOS battle UI test harness")
    ap.add_argument("--player", choices=pieces, default="soldier")
    ap.add_argument("--enemy", choices=pieces, default="advisor")
    ap.add_argument("--team", choices=[t.value for t in Team], default="red")
    ap.add_argument("--defender", action="store_true", help="local player defends instead of attacking")
    ap.add_argument("--x", type=int, default=4, help="engagement board column 0-8")
    ap.add_argument("--y", type=int, default=4, help="engagement board row 0-9")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--no-ai", action="store_true", help="disable the sparring AI opponent")
    ap.add_argument("--frames", type=int, default=0, help="auto-exit after N frames (0 = run forever)")
    ap.add_argument("--screenshot", default="", help="save a screenshot on the last --frames frame")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    config = BattleConfig(
        player_piece=PieceType(args.player),
        enemy_piece=PieceType(args.enemy),
        player_team=Team(args.team),
        player_is_attacker=not args.defender,
        board_xy=(max(0, min(8, args.x)), max(0, min(9, args.y))),
        seed=args.seed,
        sparring_ai=not args.no_ai,
    )

    pr.set_config_flags(pr.ConfigFlags.FLAG_WINDOW_RESIZABLE | pr.ConfigFlags.FLAG_MSAA_4X_HINT)
    pr.init_window(1280, 720, "XIANQI: CHAOS - Battle Test")
    pr.set_target_fps(60)
    pr.set_exit_key(0)
    pr.init_audio_device()          # weapon-clash clang; scene degrades gracefully without it

    scene = BattleScene(config)
    frame = 0
    while not pr.window_should_close() and not scene.wants_exit:
        scene.update(pr.get_frame_time())
        pr.begin_drawing()
        scene.draw()
        frame += 1
        last = bool(args.frames) and frame >= args.frames
        if last and args.screenshot:
            rl.rlDrawRenderBatchActive()          # flush pending 2D batch before capture
            pr.take_screenshot(args.screenshot)   # saved under working dir
        pr.end_drawing()
        if last:
            break

    scene.unload()
    if pr.is_audio_device_ready():
        pr.close_audio_device()
    pr.close_window()


if __name__ == "__main__":
    main()
