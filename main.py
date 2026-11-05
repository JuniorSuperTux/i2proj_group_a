#!/usr/bin/env python3
"""
XIANQI: CHAOS — Main Game Engine Entry Point.
Complies with technical architecture and UI specifications in SPECS.md.

Screen flow:
  FRONT_PAGE ──► START_LOBBY (Host) ──► BOARD_PHASE (Networked 2P)
             ──► JOIN_LOBBY (Client) ──► BOARD_PHASE (Networked 2P)
             ──► RULES & TUTORIAL
             ──► SOLO PRACTICE / DEBUG ──► BOARD_PHASE (Solo Local Debug)
"""

import sys
import os

# Allow `import src.*` from project root
sys.path.insert(0, os.path.dirname(__file__))

import pyray as pr

from src.config import (
    WINDOW_TITLE, DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT, TARGET_FPS,
)
from src.ui import ScreenState
from src.ui.font_loader     import load_game_font, draw_text_clean
from src.ui.void_background import VoidBackground
from src.ui.front_page      import FrontPage
from src.ui.lobby_pages     import StartLobbyPage, JoinLobbyPage
from src.ui.rules_page      import RulesPage
from src.ui.board_phase     import BoardPhase


def main() -> None:
    # ── 1. Window Initialization ──────────────────────────────────────────────
    pr.set_config_flags(pr.FLAG_WINDOW_RESIZABLE | pr.FLAG_MSAA_4X_HINT)
    pr.init_window(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT, WINDOW_TITLE)
    pr.set_target_fps(TARGET_FPS)
    pr.set_exit_key(0)   # Handle ESC in game state machine instead of hard exit

    # ── 2. High-Legibility Font Engine ────────────────────────────────────────
    # Loads system CJK font (e.g. NotoSansCJK-Bold.ttc) with bilinear filtering
    font: pr.Font | None = load_game_font(font_size=38)

    # ── 3. Shared Dark Cosmic Void Background ─────────────────────────────────
    sw, sh   = pr.get_screen_width(), pr.get_screen_height()
    void_bg  = VoidBackground(sw, sh)

    # ── 4. Screen State Machine Instances ─────────────────────────────────────
    front_page  = FrontPage(sw, sh, void_bg, font)
    start_lobby = StartLobbyPage(sw, sh, void_bg, font)
    join_lobby  = JoinLobbyPage(sw, sh, void_bg, font)
    rules_page  = RulesPage(sw, sh, void_bg, font)
    board_phase: BoardPhase | None = None

    state = ScreenState.FRONT_PAGE

    # ── 5. Main Game Engine Loop (60Hz Target) ────────────────────────────────
    while not pr.window_should_close():
        dt = pr.get_frame_time()

        # Handle window resizing
        cur_w, cur_h = pr.get_screen_width(), pr.get_screen_height()
        if cur_w != sw or cur_h != sh:
            sw, sh = cur_w, cur_h
            void_bg.resize(sw, sh)
            front_page.sw, front_page.sh   = sw, sh
            start_lobby.sw, start_lobby.sh = sw, sh
            join_lobby.sw, join_lobby.sh   = sw, sh
            rules_page.sw, rules_page.sh   = sw, sh

        # ── Update & Render Active Screen ─────────────────────────────────────
        pr.begin_drawing()
        next_state: ScreenState | None = None

        if state == ScreenState.FRONT_PAGE:
            front_page.update(dt)
            transition = front_page.draw()
            if transition == ScreenState.BOARD_PHASE:
                # Direct Solo Practice Debug Entry!
                board_phase = BoardPhase(net_manager=None, font=font)
                next_state = ScreenState.BOARD_PHASE
            elif transition == ScreenState.START_LOBBY:
                start_lobby.on_enter()
                next_state = ScreenState.START_LOBBY
            elif transition == ScreenState.JOIN_LOBBY:
                join_lobby.on_enter()
                next_state = ScreenState.JOIN_LOBBY
            elif transition is not None:
                next_state = transition

        elif state == ScreenState.START_LOBBY:
            start_lobby.update(dt)
            transition, net = start_lobby.draw()
            if transition == ScreenState.BOARD_PHASE:
                board_phase = BoardPhase(net_manager=net, font=font)
                next_state = ScreenState.BOARD_PHASE
            elif transition == ScreenState.FRONT_PAGE:
                next_state = ScreenState.FRONT_PAGE

        elif state == ScreenState.JOIN_LOBBY:
            # Poll network for auto-connection
            auto_conn = join_lobby.update(dt)
            if auto_conn:
                trans, net = auto_conn
                board_phase = BoardPhase(net_manager=net, font=font)
                next_state = ScreenState.BOARD_PHASE
            else:
                transition, net = join_lobby.draw()
                if transition == ScreenState.BOARD_PHASE:
                    board_phase = BoardPhase(net_manager=net, font=font)
                    next_state = ScreenState.BOARD_PHASE
                elif transition == ScreenState.FRONT_PAGE:
                    next_state = ScreenState.FRONT_PAGE

        elif state == ScreenState.RULES:
            rules_page.update(dt)
            transition = rules_page.draw()
            if transition is not None:
                next_state = transition

        elif state == ScreenState.BOARD_PHASE:
            if board_phase is None:
                board_phase = BoardPhase(net_manager=None, font=font)
            transition = board_phase.update(dt)
            board_phase.draw(sw, sh)
            if transition is not None:
                next_state = transition
                board_phase = None

        # Apply screen transition
        if next_state is not None:
            state = next_state

        # ── Performance Diagnostic Overlay ────────────────────────────────────
        fps = pr.get_fps()
        fps_text = f"FPS: {fps}  •  {sw}x{sh}"
        draw_text_clean(font, fps_text, 12, sh - 22, 12.0, pr.Color(90, 110, 140, 200), shadow=False)

        pr.end_drawing()

    # ── Cleanup ───────────────────────────────────────────────────────────────
    if font and font.texture.id != 0:
        pr.unload_font(font)
    pr.close_window()


if __name__ == "__main__":
    main()
