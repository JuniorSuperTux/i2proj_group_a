"""
BattleScene: glues BattleState + EmptyArena + BattleHUD together.

Input handled here is limited to the HUD contract (ability keybinds trigger
cooldowns / ult) plus debug keys for exercising the UI. No character movement,
attacks or hit detection yet.

Debug keys (test harness):
    1 / 2   damage player / enemy by 15      3 / 4   heal player / enemy by 15
    U       +25 ult points                   O       spawn a Jade Orb now
    T       skip 30s of round time           F1      toggle debug help
    ENTER   restart after the round ends     ESC     exit
"""

from __future__ import annotations

from dataclasses import dataclass

import pyray as pr

from src.battle.arena import EmptyArena
from src.battle.battle_hud import BattleHUD
from src.battle.battle_state import BattleState
from src.battle.combat_data import ALL_PIECE_GLYPHS, PieceType, Team
from src.ui.text import FontSet, draw_text

DEBUG_DAMAGE = 15.0
DEBUG_ULT_POINTS = 25.0


@dataclass
class BattleConfig:
    player_piece: PieceType = PieceType.SOLDIER
    enemy_piece: PieceType = PieceType.ADVISOR
    player_team: Team = Team.RED
    player_is_attacker: bool = True
    board_xy: tuple[int, int] = (4, 4)
    seed: int | None = None

    def build_state(self) -> BattleState:
        return BattleState.create(
            self.player_piece, self.enemy_piece,
            player_team=self.player_team,
            player_is_attacker=self.player_is_attacker,
            board_xy=self.board_xy, seed=self.seed,
        )


class BattleScene:
    """Create after init_window(); call update() then draw() each frame."""

    def __init__(self, config: BattleConfig, fonts: FontSet | None = None) -> None:
        self.config = config
        self._owns_fonts = fonts is None
        self.fonts = fonts or FontSet(cjk_glyphs=ALL_PIECE_GLYPHS)
        self.state = config.build_state()
        self.state.ult.points = self.state.ult.cost   # start charged for UI testing
        self.arena = EmptyArena()
        self.hud = BattleHUD(self.fonts, self.state)
        self.time = 0.0
        self.show_help = True
        self.wants_exit = False

    def unload(self) -> None:
        self.hud.unload()
        self.arena.unload()
        if self._owns_fonts:
            self.fonts.unload()

    def restart(self) -> None:
        self.state = self.config.build_state()
        self.state.ult.points = self.state.ult.cost
        self.hud.reset(self.state)

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        self.time += dt
        st = self.state

        if pr.is_key_pressed(pr.KeyboardKey.KEY_ESCAPE):
            self.wants_exit = True
        if pr.is_key_pressed(pr.KeyboardKey.KEY_F1):
            self.show_help = not self.show_help

        if st.finished:
            if pr.is_key_pressed(pr.KeyboardKey.KEY_ENTER):
                self.restart()
        else:
            self._handle_ability_input()
            self._handle_debug_input()
            for _ in st.update(dt):
                self.hud.toast("JADE HEALING ORB MANIFESTED")

        self.arena.update_camera(self.time)
        self.hud.update(self.state, dt)

    def _handle_ability_input(self) -> None:
        basic, special, block = self.state.abilities
        presses = (
            (basic, pr.is_mouse_button_pressed(pr.MouseButton.MOUSE_BUTTON_LEFT)),
            (special, pr.is_mouse_button_pressed(pr.MouseButton.MOUSE_BUTTON_RIGHT)),
            (block, pr.is_key_pressed(pr.KeyboardKey.KEY_LEFT_SHIFT)
                    or pr.is_key_pressed(pr.KeyboardKey.KEY_RIGHT_SHIFT)),
        )
        for slot, pressed in presses:
            if pressed:
                self.hud.notify_pressed(slot.label, slot.try_trigger())
        if pr.is_key_pressed(pr.KeyboardKey.KEY_R):
            self.hud.notify_pressed("ULT", self.state.ult.try_fire())

    def _handle_debug_input(self) -> None:
        st = self.state
        k = pr.KeyboardKey
        if pr.is_key_pressed(k.KEY_ONE):
            st.player.apply_damage(DEBUG_DAMAGE)
        if pr.is_key_pressed(k.KEY_TWO):
            st.enemy.apply_damage(DEBUG_DAMAGE)
        if pr.is_key_pressed(k.KEY_THREE):
            st.player.heal(DEBUG_DAMAGE)
        if pr.is_key_pressed(k.KEY_FOUR):
            st.enemy.heal(DEBUG_DAMAGE)
        if pr.is_key_pressed(k.KEY_U):
            st.ult.add(DEBUG_ULT_POINTS)
        if pr.is_key_pressed(k.KEY_O):
            if st.spawn_orb() is not None:
                self.hud.toast("JADE HEALING ORB MANIFESTED")
        if pr.is_key_pressed(k.KEY_T):
            st.skip_time(30.0)

    # ── Draw ────────────────────────────────────────────────────────────────
    def draw(self) -> None:
        pr.clear_background((3, 3, 5, 255))
        self.arena.draw_backdrop(self.time)
        self.arena.draw_world(self.state, self.time)
        self.hud.draw(self.state, self.time)
        if self.show_help and not self.state.finished:
            self._draw_help()

    def _draw_help(self) -> None:
        sw, sh = pr.get_screen_width(), pr.get_screen_height()
        s = min(sw / 1280.0, sh / 720.0)
        lines = (
            "DEBUG  [1/2] DMG PLAYER/ENEMY   [3/4] HEAL   [U] +ULT   [O] ORB   [T] -30s   [F1] HIDE",
        )
        for i, line in enumerate(lines):
            draw_text(self.fonts.latin, line, sw / 2, sh - 14 * s - i * 16 * s, 11 * s,
                      (120, 130, 150, 170), anchor="bc", spacing=2 * s)
