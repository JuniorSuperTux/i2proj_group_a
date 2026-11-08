"""Arena combat sandbox scene (CLAUDE.md Sections 13-14).

A developer harness for the 3D arena duel: two rigged fighters on the general
test arena, the clash engine, VFX and the battle HUD. It is not reachable from
the menus (the game is multiplayer-only, Section 11.1); launch it with
`python main.py --battle-sandbox general:queen`.

Controls
    WASD move · SPACE jump · LMB light combo (BASIC) · RMB launcher (SPECIAL)
    SHIFT hold = block, SHIFT while moving = dash (BLOCK / DASH)
    R ultimate heavy slam (needs a full gauge)
Debug
    1/2 damage player/enemy · 3/4 heal · U +25 ult · O orb · T -30 s · B sparring AI
    E enemy light attack · C synced clash test · G hitboxes · F1 help · ENTER rematch
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl
from raylib import rl as C

from .. import config
from ..combat.audio import ClashSound
from ..combat.engine import CameraShake, CombatEngine
from ..combat.fighter import ATTACK_STATES, Fighter, Intent, State
from ..combat.mathx import add, length, mul, norm, sub
from ..core.scene import Scene
from ..game.pieces import Kind, Side
from ..render import layout
from ..render.characters import CharacterRig, CombatAssets, FlashLight
from ..render.combat_vfx import VFXSystem
from ..render.environment import Env
from ..render.world import OrbitCamera, draw_void, draw_water, shadow_pass
from ..ui.widgets import C as UIC
from ..ui.widgets import text, ui_scale
from . import data
from .arena_view import SPAWN_OFFSET, SPOT_HEIGHT, ArenaView
from .hud import BattleHUD
from .state import BattleState

DEBUG_DAMAGE = 15.0
DEBUG_ULT_POINTS = 25.0
DASH_SPEED = 9.0
ORB_PICKUP_RADIUS = 0.9
WATER_FADE = (30.0, 46.0)


@dataclass
class BattleConfig:
    player_kind: Kind = Kind.SOLDIER
    enemy_kind: Kind = Kind.ADVISOR
    player_side: Side = Side.RED
    player_is_attacker: bool = True
    board_xy: tuple[int, int] = (4, 4)
    env: Env | None = None          # None = the player's preferred battlefield
    seed: int | None = None
    sparring_ai: bool = True

    @staticmethod
    def parse(spec: str | None) -> "BattleConfig":
        """'general:queen' -> config (piece names as in tools/blender)."""
        cfg = BattleConfig()
        if spec:
            a, _, b = spec.lower().partition(":")
            cfg.player_kind = data.KIND_BY_KEY.get(a, cfg.player_kind)
            cfg.enemy_kind = data.KIND_BY_KEY.get(b, cfg.enemy_kind)
        return cfg

    def build_state(self) -> BattleState:
        return BattleState.create(self.player_kind, self.enemy_kind, player_side=self.player_side,
                                  player_is_attacker=self.player_is_attacker, board_xy=self.board_xy,
                                  seed=self.seed)


class SparringAI:
    """Minimal test opponent: closes to weapon reach, attacks on a timer, sometimes blocks."""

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
        reach = 0.95 if me.piece == Kind.ADVISOR else (1.5 if me.family == "polearm" else 1.2)
        if dist > reach:
            d = norm((to[0], 0.0, to[2]))
            it.move = (d[0], d[2])
        elif self.cooldown <= 0.0:
            self.cooldown = self.rng.uniform(1.0, 2.2)
            r = self.rng.random()
            it.light, it.special, it.heavy = r < 0.6, 0.6 <= r < 0.8, r >= 0.8
        return it


class BattleSandboxScene(Scene):
    def __init__(self, app, config_: BattleConfig | None = None) -> None:
        super().__init__(app)
        self.config = config_ or BattleConfig()
        self.player: Fighter | None = None
        self.enemy: Fighter | None = None
        self.show_help = True
        self.show_hitboxes = False
        self.ai_enabled = self.config.sparring_ai
        self.rng = random.Random(self.config.seed)
        self.ai = SparringAI(self.rng)
        self.flash = FlashLight()
        self.scripted_intent: Intent | None = None      # smoke tour / tests drive the player
        self._rt = None
        self._rt_size = (0, 0)
        self._use_rt = False
        self._clashes_seen = 0
        self._own_audio = False

    # -- lifecycle -----------------------------------------------------------------
    def enter(self) -> None:
        a = self.app.assets
        self.env = self.config.env or self.app.env
        self._prev_env = a.env
        a.set_env(self.env)
        a.light.set_center(0.0, 0.0, SPOT_HEIGHT)
        if not rl.is_audio_device_ready():
            rl.init_audio_device()
            self._own_audio = True
        self.combat = CombatAssets(a)
        self.vfx = VFXSystem()
        self.sound = ClashSound()
        self.shake = CameraShake()
        self.camera = OrbitCamera(target=(0.0, 1.05, 0.0), yaw=0.0, pitch=0.36, dist=8.5, fovy=40.0)
        self._start_round()
        self.hud = BattleHUD(self.app.fonts, self.state)

    def exit(self) -> None:
        a = self.app.assets
        for f in (self.player, self.enemy):
            if f is not None:
                f.rig.unload()
        self.arena.unload()
        self.hud.unload()
        self.vfx.unload()
        self.sound.unload()
        self.combat.unload()
        if self._rt is not None:
            rl.unload_render_texture(self._rt)
        a.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        a.set_env(self._prev_env)
        if self._own_audio:
            rl.close_audio_device()

    def _start_round(self) -> None:
        self.state = self.config.build_state()
        self.state.ult.points = self.state.ult.cost        # start charged for testing
        for f in (self.player, self.enemy):
            if f is not None:
                f.rig.unload()
        if getattr(self, "arena", None) is not None:
            self.arena.unload()
        sp, se = self.state.player, self.state.enemy
        self.arena = ArenaView(self.app.assets, self.app.fonts, self.state.arena.title, sp.side,
                               (sp.stats.glyph(sp.side), se.stats.glyph(se.side)))
        self.vfx.clear()
        p_rig = CharacterRig(self.combat, sp.kind, sp.side, data.PIECE_KEY[sp.kind])
        e_rig = CharacterRig(self.combat, se.kind, se.side, data.PIECE_KEY[se.kind])
        self.player = Fighter(p_rig, sp.kind, position=(-SPAWN_OFFSET, 0.0, 0.0), yaw=math.pi / 2)
        self.enemy = Fighter(e_rig, se.kind, position=(SPAWN_OFFSET, 0.0, 0.0), yaw=-math.pi / 2)
        for f in (self.player, self.enemy):
            f.enter(State.IDLE)
            f._sync_rig(0.0)
        self.engine = CombatEngine(self.state, self.player, self.enemy, self.vfx, self.shake, self.sound)
        self._clashes_seen = 0

    def restart(self) -> None:
        self._start_round()
        self.hud.reset(self.state)

    # -- update --------------------------------------------------------------------
    def update(self, dt: float) -> None:
        dt = min(dt, 1.0 / 20.0)
        st = self.state
        if rl.is_key_pressed(rl.KEY_ESCAPE):
            self.app.go_menu()
            return
        if rl.is_key_pressed(rl.KEY_F1):
            self.show_help = not self.show_help
        if rl.is_key_pressed(rl.KEY_G):
            self.show_hitboxes = not self.show_hitboxes

        p_int, e_int = Intent(), Intent()
        if st.finished:
            if rl.is_key_pressed(rl.KEY_ENTER):
                self.restart()
                return
        else:
            p_int = self.scripted_intent or self._player_intent()
            self.scripted_intent = None
            self._debug_keys(e_int)
            if self.ai_enabled and not (e_int.light or e_int.special):
                e_int = self.ai.intent(self.enemy, self.player, dt)
            for _orb in st.update(dt):
                self.hud.toast("JADE ORB", "a healing orb manifests on the arena", config.GOLD)
            self._collect_orbs()

        self.player.update(dt, p_int, self.enemy)
        self.enemy.update(dt, e_int, self.player)
        self.engine.update(dt)
        self.vfx.update(dt)
        if self.engine.clash_count != self._clashes_seen:
            self._clashes_seen = self.engine.clash_count
            self.hud.toast("CLASH", "", config.GOLD, life=1.2)
        fl = self.vfx.active_light()
        self.flash.pos, self.flash.color, self.flash.intensity = fl if fl else (self.flash.pos, self.flash.color, 0.0)
        self._follow_camera(dt)
        self.hud.update(self.state, dt)

    def _follow_camera(self, dt: float) -> None:
        a, b = self.player.position, self.enemy.position
        cam = self.camera
        cam.target[0] = (a[0] + b[0]) * 0.5
        cam.target[2] = (a[2] + b[2]) * 0.5
        cam.target[1] = 1.05 + max(a[1], b[1]) * 0.5
        ax, az = b[0] - a[0], b[2] - a[2]
        L = math.hypot(ax, az) or 1.0
        px, pz = -az / L, ax / L
        if pz < 0:
            px, pz = -px, -pz
        sep = math.hypot(ax, az)
        cam.set_goal(yaw=math.atan2(px, pz), pitch=0.36, dist=7.0 + sep * 0.75)
        cam.update(dt)
        s = self.shake.update(dt)                          # p = n_random * A * e^(-k t)
        p, t = cam.cam.position, cam.cam.target
        cam.cam.position = rl.Vector3(p.x + s[0], p.y + s[1], p.z + s[2])
        cam.cam.target = rl.Vector3(t.x + s[0], t.y + s[1], t.z + s[2])

    def _player_intent(self) -> Intent:
        it = Intent()
        mx = (1 if rl.is_key_down(rl.KEY_D) else 0) - (1 if rl.is_key_down(rl.KEY_A) else 0)
        mz = (1 if rl.is_key_down(rl.KEY_S) else 0) - (1 if rl.is_key_down(rl.KEY_W) else 0)
        c = self.camera.cam
        fwd = norm((c.target.x - c.position.x, 0.0, c.target.z - c.position.z))
        right = (-fwd[2], 0.0, fwd[0])
        move = add(mul(right, mx), mul(fwd, -mz))
        it.move = (move[0], move[2])
        it.jump = rl.is_key_pressed(rl.KEY_SPACE)
        basic, special, block = self.state.abilities
        f = self.player
        if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT):
            ok = f.state == State.LIGHT_1 or f.airborne or basic.try_trigger()
            self.hud.notify_pressed(basic.label, ok)
            it.light = ok
        if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_RIGHT):
            ok = special.try_trigger()
            self.hud.notify_pressed(special.label, ok)
            it.special = ok
        shift_pressed = rl.is_key_pressed(rl.KEY_LEFT_SHIFT) or rl.is_key_pressed(rl.KEY_RIGHT_SHIFT)
        shift_down = rl.is_key_down(rl.KEY_LEFT_SHIFT) or rl.is_key_down(rl.KEY_RIGHT_SHIFT)
        moving = length((it.move[0], 0, it.move[1])) > 0.1
        if shift_pressed and moving:
            ok = block.try_trigger()
            self.hud.notify_pressed(block.label, ok)
            if ok:
                d = norm((it.move[0], 0.0, it.move[1]))
                f.velocity = (d[0] * DASH_SPEED, f.velocity[1], d[2] * DASH_SPEED)
        elif shift_down and not moving:
            it.block = True
        if rl.is_key_pressed(rl.KEY_R):
            ok = self.state.ult.try_fire()
            self.hud.notify_pressed("ULT", ok)
            it.heavy = ok
        return it

    def _debug_keys(self, e_int: Intent) -> None:
        st = self.state
        if rl.is_key_pressed(rl.KEY_ONE):
            st.player.apply_damage(DEBUG_DAMAGE)
        if rl.is_key_pressed(rl.KEY_TWO):
            st.enemy.apply_damage(DEBUG_DAMAGE)
        if rl.is_key_pressed(rl.KEY_THREE):
            st.player.heal(DEBUG_DAMAGE)
        if rl.is_key_pressed(rl.KEY_FOUR):
            st.enemy.heal(DEBUG_DAMAGE)
        if rl.is_key_pressed(rl.KEY_U):
            st.ult.add(DEBUG_ULT_POINTS)
        if rl.is_key_pressed(rl.KEY_O) and st.spawn_orb() is not None:
            self.hud.toast("JADE ORB", "a healing orb manifests on the arena", config.GOLD)
        if rl.is_key_pressed(rl.KEY_T):
            st.skip_time(30.0)
        if rl.is_key_pressed(rl.KEY_B):
            self.ai_enabled = not self.ai_enabled
            self.hud.toast("SPARRING AI " + ("ON" if self.ai_enabled else "OFF"), "", config.CYAN_ACCENT, life=1.2)
        if rl.is_key_pressed(rl.KEY_E):
            e_int.light = True
        if rl.is_key_pressed(rl.KEY_C):
            self.clash_test()

    def clash_test(self) -> None:
        """Both fighters 1.5 m apart, starting the same light attack on the same frame."""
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
                        self.hud.toast("+35 HP", "jade orb", config.GOLD, life=1.5)
                    break

    # -- rendering -----------------------------------------------------------------
    def _layers(self):
        fighters = [f.rig for f in (self.player, self.enemy)]

        class _Rigs:
            def draw_depth(self_, assets):
                for r in fighters:
                    r.draw_depth()

        return [self.arena, _Rigs()]

    def prepare_world(self) -> None:
        shadow_pass(self.app.assets, self._layers())
        # Gale refraction (Horse) samples the finished scene: render it offscreen first.
        self._use_rt = self.vfx.has_gale()
        if self._use_rt:
            rt = self._ensure_rt()
            rl.begin_texture_mode(rt)
            rl.clear_background(rl.Color(*config.VOID_BG))
            self._render()
            rl.end_texture_mode()

    def draw_world(self) -> None:
        if self._use_rt:
            rt = self._rt
            w, h = rt.texture.width, rt.texture.height
            rl.draw_texture_rec(rt.texture, rl.Rectangle(0, 0, w, -h), rl.Vector2(0, 0), rl.WHITE)
            self.vfx.draw_gale(rt.texture, self.camera.cam, w, h)
        else:
            self._render()

    def _ensure_rt(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._rt is None or self._rt_size != (w, h):
            if self._rt is not None:
                rl.unload_render_texture(self._rt)
            self._rt = rl.load_render_texture(w, h)
            self._rt_size = (w, h)
        return self._rt

    def _render(self) -> None:
        """Void -> arena -> fighters -> battlefield surface -> VFX (mirrors render.world.render_world)."""
        a = self.app.assets
        t = self.app.time
        light = a.light
        draw_void(a, t)
        p = self.camera.cam.position
        view_pos = (p.x, p.y, p.z)
        a.camera = self.camera.cam
        for prog in (a.wood, a.water, a.sky_clouds, a.lava):
            light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
        self.combat.apply_frame(view_pos, t, self.flash)

        rl.begin_mode_3d(self.camera.cam)
        light.bind()
        self.arena.draw_opaque(a)
        for f in (self.player, self.enemy):
            f.rig.draw()
        draw_water(a, t, fade_center=(0.0, 0.0), fade=WATER_FADE)
        rl.rl_disable_depth_mask()
        self.arena.draw_transparent(a, self.state)
        self.vfx.draw_ghosts()
        self.vfx.draw_world(self.camera.cam)
        if self.show_hitboxes:
            self._draw_hitboxes()
        rl.rl_enable_depth_mask()
        rl.end_blend_mode()
        rl.end_mode_3d()

    def _draw_hitboxes(self) -> None:
        for f in (self.player, self.enemy):
            col = (255, 60, 60, 255) if f.active_window() else (80, 255, 120, 200)
            for _part, o in f.rig.weapon_obbs():
                c = o.corners()
                for i in range(8):
                    for j in (1, 2, 4):
                        if i ^ j > i:
                            C.DrawLine3D(c[i], c[i ^ j], col)
            for c, r in f.rig.hurt_spheres():
                C.DrawSphereWires(c, r, 6, 8, (255, 255, 0, 90))

    def draw_ui(self) -> None:
        self.hud.draw(self.state, self.app.time)
        if self.show_help and not self.state.finished:
            w, h = rl.get_screen_width(), rl.get_screen_height()
            sc = ui_scale()
            lines = ("WASD move   ·   SPACE jump   ·   LMB light   ·   RMB launch   ·   SHIFT block / dash   ·   R ultimate   ·   ESC menu",
                     "1 2 damage   ·   3 4 heal   ·   U ult   ·   O orb   ·   T -30s   ·   B sparring AI   ·   E enemy attack   ·   C clash test   ·   G hitboxes   ·   F1 hide")
            for i, line in enumerate(lines):
                text(self.app.font, line, w / 2, h - (52 - i * 20) * sc, 13 * sc, UIC(config.TEXT_FAINT), spacing=2,
                     align="center")
