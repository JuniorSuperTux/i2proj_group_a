"""
BattleScene: BattleState + EmptyArena + 3D fighters + CombatEngine + VFX + BattleHUD.

Controls (local player)
    WASD move · SPACE jump · LMB light combo (BASIC) · RMB launcher (SPECIAL)
    SHIFT hold = block, SHIFT while moving = dash (BLOCK/DASH, 2 s cooldown)
    R ultimate heavy slam (needs a full ult gauge)

Debug keys (test harness)
    1 / 2   damage player / enemy by 15      3 / 4   heal player / enemy by 15
    U       +25 ult points                   O       spawn a Jade Orb now
    T       skip 30 s of round time          B       toggle sparring AI
    E       enemy light attack               C       synced clash test (both attack)
    G       show weapon OBB hitboxes         F1      toggle help
    ENTER   restart after the round ends     ESC     exit
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as pr
import raylib as rl

from src.battle.arena import SPAWN_OFFSET, EmptyArena
from src.battle.battle_hud import BattleHUD
from src.battle.battle_state import BattleState
from src.battle.combat_data import ALL_PIECE_GLYPHS, PieceType, Team
from src.characters.character import CharacterAssets, CharacterRig, SceneLighting
from src.combat.audio import ClashSound
from src.combat.engine import CameraShake, CombatEngine
from src.combat.fighter import ATTACK_STATES, Fighter, Intent, State
from src.combat.mathx import add, length, mul, norm, sub
from src.combat.vfx import VFXSystem
from src.ui.text import FontSet, draw_text

DEBUG_DAMAGE = 15.0
DEBUG_ULT_POINTS = 25.0
DASH_SPEED = 9.0
ORB_PICKUP_RADIUS = 0.9


@dataclass
class BattleConfig:
    player_piece: PieceType = PieceType.SOLDIER
    enemy_piece: PieceType = PieceType.ADVISOR
    player_team: Team = Team.RED
    player_is_attacker: bool = True
    board_xy: tuple[int, int] = (4, 4)
    seed: int | None = None
    sparring_ai: bool = True

    def build_state(self) -> BattleState:
        return BattleState.create(
            self.player_piece, self.enemy_piece,
            player_team=self.player_team,
            player_is_attacker=self.player_is_attacker,
            board_xy=self.board_xy, seed=self.seed,
        )


class SparringAI:
    """Minimal test opponent: closes distance, attacks on a timer, sometimes blocks."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.cooldown = 1.5
        self.block_time = 0.0

    def intent(self, me: Fighter, foe: Fighter, dt: float) -> Intent:
        it = Intent()
        if me.state == State.DEATH or foe.state == State.DEATH:
            return it
        to = sub(foe.position, me.position)
        dist = math.hypot(to[0], to[2])
        self.cooldown -= dt
        self.block_time -= dt
        if foe.state in ATTACK_STATES and dist < 2.4 and self.rng.random() < dt * 1.5:
            self.block_time = 0.6
        if self.block_time > 0 and not me.airborne:
            it.block = True
            return it
        if me.airborne:
            it.light = self.rng.random() < dt * 3.0
            return it
        reach = 0.95 if me.piece == PieceType.ADVISOR else (1.5 if me.family == "polearm" else 1.2)
        if dist > reach:
            d = norm((to[0], 0.0, to[2]))
            it.move = (d[0], d[2])
        elif self.cooldown <= 0.0:
            self.cooldown = self.rng.uniform(1.0, 2.2)
            r = self.rng.random()
            it.light, it.special, it.heavy = r < 0.6, 0.6 <= r < 0.8, r >= 0.8
        return it


class BattleScene:
    """Create after init_window() (and init_audio_device() for clash sounds)."""

    def __init__(self, config: BattleConfig, fonts: FontSet | None = None) -> None:
        self.config = config
        self._owns_fonts = fonts is None
        self.fonts = fonts or FontSet(cjk_glyphs=ALL_PIECE_GLYPHS)
        self.arena = EmptyArena()
        self.assets = CharacterAssets()
        self.vfx = VFXSystem()
        self.sound = ClashSound()
        self.shake = CameraShake()
        self.light = SceneLighting()
        self.time = 0.0
        self.show_help = True
        self.show_hitboxes = False
        self.ai_enabled = config.sparring_ai
        self.wants_exit = False
        self.rng = random.Random(config.seed)
        self.ai = SparringAI(self.rng)
        self._rt = None
        self._rt_size = (0, 0)
        self._clashes_seen = 0
        self.player: Fighter | None = None
        self.enemy: Fighter | None = None
        self._start_round()
        self.hud = BattleHUD(self.fonts, self.state)

    # ── Lifecycle ───────────────────────────────────────────────────────────
    def _start_round(self) -> None:
        self.state = self.config.build_state()
        self.state.ult.points = self.state.ult.cost      # start charged for testing
        for f in (self.player, self.enemy):
            if f is not None:
                f.rig.unload()
        self.vfx.clear()
        team = lambda t: "red" if t is Team.RED else "black"
        p_rig = CharacterRig(self.assets, self.state.player.piece.value, team(self.state.player.team))
        e_rig = CharacterRig(self.assets, self.state.enemy.piece.value, team(self.state.enemy.team))
        self.player = Fighter(p_rig, self.state.player.piece, position=(-SPAWN_OFFSET, 0.0, 0.0), yaw=math.pi / 2)
        self.enemy = Fighter(e_rig, self.state.enemy.piece, position=(SPAWN_OFFSET, 0.0, 0.0), yaw=-math.pi / 2)
        for f in (self.player, self.enemy):
            f.enter(State.IDLE)
            f._sync_rig(0.0)
        self.engine = CombatEngine(self.state, self.player, self.enemy, self.vfx, self.shake, self.sound)
        self._clashes_seen = 0

    def restart(self) -> None:
        self._start_round()
        self.hud.reset(self.state)

    def unload(self) -> None:
        for f in (self.player, self.enemy):
            if f is not None:
                f.rig.unload()
        self.hud.unload()
        self.arena.unload()
        self.vfx.unload()
        self.sound.unload()
        self.assets.unload()
        if self._rt is not None:
            rl.UnloadRenderTexture(self._rt)
        if self._owns_fonts:
            self.fonts.unload()

    # ── Update ──────────────────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        dt = min(dt, 1.0 / 20.0)
        self.time += dt
        st = self.state
        k = pr.KeyboardKey

        if pr.is_key_pressed(k.KEY_ESCAPE):
            self.wants_exit = True
        if pr.is_key_pressed(k.KEY_F1):
            self.show_help = not self.show_help
        if pr.is_key_pressed(k.KEY_G):
            self.show_hitboxes = not self.show_hitboxes

        p_int, e_int = Intent(), Intent()
        if st.finished:
            if pr.is_key_pressed(k.KEY_ENTER):
                self.restart()
                return
        else:
            p_int = self._player_intent()
            self._handle_debug_input(e_int)
            if self.ai_enabled and not (e_int.light or e_int.special):
                ai = self.ai.intent(self.enemy, self.player, dt)
                e_int = ai
            for orb in st.update(dt):
                self.hud.toast("JADE HEALING ORB MANIFESTED")
            self._collect_orbs()

        self.player.update(dt, p_int, self.enemy)
        self.enemy.update(dt, e_int, self.player)
        self.engine.update(dt)
        self.vfx.update(dt)
        if self.engine.clash_count != self._clashes_seen:
            self._clashes_seen = self.engine.clash_count
            self.hud.toast("WEAPON CLASH", 1.2)

        shake = self.shake.update(dt)
        self.arena.follow(self.player.position, self.enemy.position, dt, shake)
        self.hud.update(self.state, dt)

    def _player_intent(self) -> Intent:
        it = Intent()
        k = pr.KeyboardKey
        mx = (1 if pr.is_key_down(k.KEY_D) else 0) - (1 if pr.is_key_down(k.KEY_A) else 0)
        mz = (1 if pr.is_key_down(k.KEY_S) else 0) - (1 if pr.is_key_down(k.KEY_W) else 0)
        # Camera-relative movement: camera looks across the fighter axis.
        cam = self.arena.camera
        fwd = norm((cam.target.x - cam.position.x, 0.0, cam.target.z - cam.position.z))
        right = (-fwd[2], 0.0, fwd[0])
        move = add(mul(right, mx), mul(fwd, -mz))
        it.move = (move[0], move[2])
        it.jump = pr.is_key_pressed(k.KEY_SPACE)
        basic, special, block = self.state.abilities
        f = self.player
        if pr.is_mouse_button_pressed(pr.MouseButton.MOUSE_BUTTON_LEFT):
            chaining = f.state == State.LIGHT_1 or f.airborne
            ok = chaining or basic.try_trigger()
            self.hud.notify_pressed(basic.label, ok)
            it.light = ok
        if pr.is_mouse_button_pressed(pr.MouseButton.MOUSE_BUTTON_RIGHT):
            ok = special.try_trigger()
            self.hud.notify_pressed(special.label, ok)
            it.special = ok
        shift_pressed = pr.is_key_pressed(k.KEY_LEFT_SHIFT) or pr.is_key_pressed(k.KEY_RIGHT_SHIFT)
        shift_down = pr.is_key_down(k.KEY_LEFT_SHIFT) or pr.is_key_down(k.KEY_RIGHT_SHIFT)
        moving = length((it.move[0], 0, it.move[1])) > 0.1
        if shift_pressed and moving:
            ok = block.try_trigger()
            self.hud.notify_pressed(block.label, ok)
            if ok:
                d = norm((it.move[0], 0.0, it.move[1]))
                f.velocity = (d[0] * DASH_SPEED, f.velocity[1], d[2] * DASH_SPEED)
        elif shift_down and not moving:
            it.block = True
        if pr.is_key_pressed(k.KEY_R):
            ok = self.state.ult.try_fire()
            self.hud.notify_pressed("ULT", ok)
            it.heavy = ok
        if it.move != (0.0, 0.0) and f.state == State.RUN:
            pass
        return it

    def _handle_debug_input(self, e_int: Intent) -> None:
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
        if pr.is_key_pressed(k.KEY_B):
            self.ai_enabled = not self.ai_enabled
            self.hud.toast("SPARRING AI " + ("ON" if self.ai_enabled else "OFF"), 1.2)
        if pr.is_key_pressed(k.KEY_E):
            e_int.light = True
        if pr.is_key_pressed(k.KEY_C):
            self.clash_test()

    def clash_test(self) -> None:
        """Put both fighters face to face and start the same light attack on the same frame."""
        mid = mul(add(self.player.position, self.enemy.position), 0.5)
        self.player.position = (mid[0] - 0.75, 0.0, mid[2])
        self.enemy.position = (mid[0] + 0.75, 0.0, mid[2])
        self.player.yaw, self.enemy.yaw = math.pi / 2, -math.pi / 2
        for f in (self.player, self.enemy):
            f.velocity = (0.0, 0.0, 0.0)
            f.stun = f.hitstop = 0.0
            f.enter(State.LIGHT_1)

    def _collect_orbs(self) -> None:
        for orb in list(self.state.orbs):
            for f, status in ((self.player, self.state.player), (self.enemy, self.state.enemy)):
                if math.hypot(f.position[0] - orb.x, f.position[2] - orb.z) < ORB_PICKUP_RADIUS and status.alive:
                    self.state.collect_orb(orb, status)
                    if f is self.player:
                        self.hud.toast("+35 HP  JADE ORB", 1.5)
                    break

    # ── Draw ────────────────────────────────────────────────────────────────
    def _ensure_rt(self):
        w, h = pr.get_render_width(), pr.get_render_height()
        if self._rt is None or self._rt_size != (w, h):
            if self._rt is not None:
                rl.UnloadRenderTexture(self._rt)
            self._rt = rl.LoadRenderTexture(w, h)
            self._rt_size = (w, h)
        return self._rt

    def draw(self) -> None:
        use_rt = self.vfx.has_gale()          # gale refraction needs the scene as a texture
        if use_rt:
            rt = self._ensure_rt()
            rl.BeginTextureMode(rt)
        pr.clear_background((3, 3, 5, 255))
        self.arena.draw_backdrop(self.time)
        self._draw_world()
        if use_rt:
            rl.EndTextureMode()
            sw, sh = pr.get_screen_width(), pr.get_screen_height()
            src = (0.0, 0.0, float(rt.texture.width), -float(rt.texture.height))
            rl.DrawTexturePro(rt.texture, src, (0.0, 0.0, float(sw), float(sh)), (0.0, 0.0), 0.0, (255, 255, 255, 255))
            self.vfx.draw_gale(rt.texture, self.arena.camera, sw, sh)
        self.hud.draw(self.state, self.time)
        if self.show_help and not self.state.finished:
            self._draw_help()

    def _draw_world(self) -> None:
        cam = self.arena.camera
        L = self.light
        L.view_pos = (cam.position.x, cam.position.y, cam.position.z)
        L.time = self.time
        fl = self.vfx.active_light()
        if fl:
            L.point_pos, L.point_color, L.point_intensity = fl
        else:
            L.point_intensity = 0.0
        self.arena.draw_world(self.state, self.time, end_mode=False)
        for f in (self.player, self.enemy):
            if f.rig.shatter < 1.0:
                self.arena.draw_blob_shadow(f.position, 0.45 * f.rig.scale)
        self.assets.apply_lighting(L)
        for f in (self.player, self.enemy):
            f.rig.draw(L)
        self.vfx.draw_ghosts(L)
        self.vfx.draw_world(cam)
        if self.show_hitboxes:
            self._draw_hitboxes()
        pr.end_mode_3d()

    def _draw_hitboxes(self) -> None:
        for f in (self.player, self.enemy):
            active = f.active_window()
            col = (255, 60, 60, 255) if active else (80, 255, 120, 200)
            for _part, o in f.rig.weapon_obbs():
                c = o.corners()
                for i in range(8):
                    for j in (1, 2, 4):
                        if i ^ j > i:
                            rl.DrawLine3D(c[i], c[i ^ j], col)
            for c, r in f.rig.hurt_spheres():
                rl.DrawSphereWires(c, r, 6, 8, (255, 255, 0, 90))

    def _draw_help(self) -> None:
        sw, sh = pr.get_screen_width(), pr.get_screen_height()
        s = min(sw / 1280.0, sh / 720.0)
        lines = (
            "MOVE [WASD]  JUMP [SPACE]  LIGHT [LMB]  LAUNCH [RMB]  BLOCK/DASH [SHIFT]  ULT HEAVY [R]",
            "DEBUG  [1/2] DMG  [3/4] HEAL  [U] +ULT  [O] ORB  [T] -30s  [B] AI  [E] ENEMY ATK  [C] CLASH TEST  [G] HITBOXES  [F1] HIDE",
        )
        for i, line in enumerate(reversed(lines)):
            draw_text(self.fonts.latin, line, sw / 2, sh - 12 * s - i * 15 * s, 10.5 * s,
                      (120, 130, 150, 170), anchor="bc", spacing=1.6 * s)
