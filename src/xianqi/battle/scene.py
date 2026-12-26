"""Arena duel scene (CLAUDE.md Sections 13-15).

One scene for both uses:

* **Networked duel** — every capture on the board becomes a duel. `GameScene`
  suspends itself and opens `DuelScene.networked(...)`; the host runs the
  authoritative simulation, the guest predicts its own fighter. When the
  verdict is in the scene shows it and returns to the (resumed) board scene,
  which then plays the capture or the attacker's shatter.
* **Developer sandbox** — `python main.py --battle-sandbox general:queen`: you vs
  the sparring AI, fully local. Not reachable from the menus (11.1).

Third-person controls: mouse = facing / camera, WASD = move, SPACE = jump (double jump in the air),
LMB = basic (combo; crossbow: hold to charge), E = special, Q = ultimate, SHIFT = dash,
RMB / TAB = soft target lock-on, mouse wheel = camera distance; walk into a wall to climb it.
Simultaneous attacks trigger Perfect Parry / Deflect. ESC releases the mouse (sandbox: back to the menu).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pyray as rl
from raylib import rl as C

from .. import config
from ..combat.audio import DuelSound
from ..combat.fighter import CHARGE_MAX, Fighter, Intent, State
from ..combat.mathx import add, mul, norm, sub
from ..core.scene import Scene
from ..game.arena import Arena
from ..game.pieces import Kind, Side
from ..render import layout
from ..render import christmas, festive
from ..render.atmosphere import apply_lightning_mood, get_arena_lights, get_atmosphere
from ..render.characters import CombatAssets, FlashLight
from ..render.combat_vfx import Particle, VFXSystem
from ..render.skill_fx import SkillRenderer
from ..render.environment import Env
from ..render.rain import build_arena_splash_mesh, draw_sea_combat_rain, sea_lightning_state
from ..render.snow import draw_sky_combat_snow
from ..render.rain_audio import env_ambience
from ..render.world import draw_void, draw_water, shadow_pass
from ..ui.widgets import C as UIC
from ..ui.widgets import (
    get_display_font,
    INLAY_BRASS,
    TextButton,
    bold_glow_text,
    draw_aero_panel,
    draw_slanted_panel,
    glow_line,
    glow_text,
    text,
    ui_scale,
    wrap_text,
)
from . import data
from .arena_view import HALF, SPOT_HEIGHT, ArenaView
from .barrier_band import barrier_intro_state
from .backdrop_world import (AmbientMotes, draw_arena_light_halos, draw_arena_lights_flames,
                             draw_arena_lights_model, draw_cinematic_sky, draw_colossal_backdrop,
                             draw_sky_pillar_beams, load_arena_lights_model, load_backdrop_bundle)
from .back_emblem import (
    EMBLEM_TRANSITION_END_SEC,
    BackEmblemRenderer,
    back_emblem_flash,
    back_emblem_progress,
    overhead_emblem_dissolve,
)
from .camera import ThirdPersonCamera, crosshair_hits_target, crosshair_target, sample_intent
from .duel import INTRO_CLIP_AT, INTRO_HOLD, RESULT_SEC, ClientDriver, DuelSetup, DuelSim, HostDriver, LocalDriver
from .hud import BattleHUD
from .lava_bubbles import LavaBubbleSystem
from .water import ArenaWater

DEBUG_DAMAGE = 15.0
DEBUG_ULT_POINTS = 25.0
WATER_FADE = (30.0, 46.0)


@dataclass
class BattleConfig:
    """Sandbox configuration (`--battle-sandbox YOU:ENEMY`)."""
    player_kind: Kind = Kind.SOLDIER
    enemy_kind: Kind = Kind.ADVISOR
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

    def setup(self) -> DuelSetup:
        return DuelSetup(self.player_kind, self.enemy_kind, Side.RED, Side.RED, self.board_xy,
                         self.seed if self.seed is not None else random.randrange(2 ** 31),
                         self.env.value if self.env else "")


def _collect_combat_emitters(engine, vfx):
    """Collect active projectiles, waves, weapon trails & slashes as 3D emitters for floor/water/weapon reflections."""
    from ..combat import entities as E
    from ..render.skill_fx import TEAM
    out = []
    # Live weapon swing ribbons
    for key, tr in vfx.trails.items():
        s = list(tr.samples)
        if len(s) < 2:
            continue
        col = key[2] if len(key) > 2 else (1.0, 0.8, 0.5)
        for idx, g in ((-1, 1.85), (-max(2, len(s) // 2), 1.15)):
            t_p, b_p = s[idx]
            mp = ((t_p[0] + b_p[0]) * 0.5, max(0.28, (t_p[1] + b_p[1]) * 0.5), (t_p[2] + b_p[2]) * 0.5)
            out.append(((*mp, 0.36), (col[0], col[1], col[2], g)))
    # Lingering slash residue crescents
    for sl in vfx.slashes:
        center, f, a0, a1, r_in, r_out, h0, h1, age, life, color, gain = sl[:12]
        fade = max(0.0, 1.0 - age / max(life, 1e-4)) * gain
        if fade < 0.08:
            continue
        left = (f[2], 0.0, -f[0])
        r_mid = 0.5 * (r_in + r_out)
        for u in (0.25, 0.60, 0.90):
            ang = math.radians(a0 + (a1 - a0) * u)
            d = add(mul(f, math.cos(ang)), mul(left, math.sin(ang)))
            h = max(0.28, h0 + (h1 - h0) * u)
            out.append(((center[0] + d[0] * r_mid, h, center[2] + d[2] * r_mid, 0.44),
                        (color[0], color[1], color[2], 1.85 * fade)))
    # Spear / sword thrust after-images
    for a, b, width, age, life, color in vfx.stabs:
        fade = max(0.0, 1.0 - age / max(life, 1e-4))
        if fade < 0.08:
            continue
        mid = ((a[0] + b[0]) * 0.5, max(0.28, (a[1] + b[1]) * 0.5), (a[2] + b[2]) * 0.5)
        out.append(((*mid, 0.35), (color[0], color[1], color[2], 1.4 * fade)))
        out.append(((b[0], max(0.28, b[1]), b[2], 0.35), (color[0], color[1], color[2], 1.7 * fade)))
    # General flying dragon wind arcs
    for origin, f, age, life, size, speed in vfx.arcs:
        fade = max(0.0, 1.0 - age / max(life, 1e-4))
        if fade < 0.08:
            continue
        c = add(origin, mul(f, speed * age))
        side = (f[2], 0.0, -f[0])
        spread = (1.0 + 2.2 * (age / max(life, 1e-4))) * size * 0.25
        for lat in (-spread, 0.0, spread):
            p = add(c, mul(side, lat))
            out.append(((p[0], max(0.32, p[1]), p[2], 0.52 * size), (1.0, 0.45, 0.16, 2.0 * fade)))
    # Projectiles (waves, shells, bolts) + mid-trail sample for elongated reflection streak
    for p in vfx.projectiles:
        if p.done:
            continue
        col_f = (p.color[0] / 255.0, p.color[1] / 255.0, p.color[2] / 255.0)
        if p.kind == "wave":
            f = norm(p.vel)
            side = (f[2], 0.0, -f[0])
            for lat in (-0.95 * p.big, 0.0, 0.95 * p.big):
                wp = add(p.pos, mul(side, lat))
                out.append(((wp[0], max(0.30, wp[1]), wp[2], 0.46 * p.big), (*col_f, 1.95)))
        else:
            out.append(((p.pos[0], max(0.25, p.pos[1]), p.pos[2], 0.28 * p.big), (*col_f, 1.85)))
            if len(p.trail) >= 3:
                tp = p.trail[len(p.trail) // 2]
                out.append(((tp[0], max(0.25, tp[1]), tp[2], 0.24 * p.big), (*col_f, 1.05)))
    for e in engine.entities:
        if len(out) >= 32:
            break
        col = TEAM.get(e.owner, (1.0, 0.6, 0.2))
        if e.kind == "bolt":
            ec = (min(1.0, col[0] + 0.3), min(1.0, col[1] + 0.35), min(1.0, col[2] + 0.25)) if e.ult else (1.0, 0.72, 0.24)
            out.append(((e.p[0], max(0.25, e.p[1]), e.p[2], 0.28), (*ec, 2.0 if e.ult else 1.55)))
            if len(e.trail) >= 3:
                tp = e.trail[len(e.trail) // 2]
                out.append(((tp[0], max(0.25, tp[1]), tp[2], 0.22), (*ec, 1.0)))
        elif e.kind == "kunai":
            out.append(((e.p[0], max(0.25, e.p[1]), e.p[2], 0.26), (*col, 1.85)))
            if len(e.trail) >= 3:
                tp = e.trail[len(e.trail) // 2]
                out.append(((tp[0], max(0.25, tp[1]), tp[2], 0.22), (*col, 1.0)))
        elif e.kind == "bomb" and e.age < E.BOMB_DELAY:
            u = e.age / E.BOMB_DELAY
            base_y = engine.terrain.floor_y(e.x, e.z) if engine.terrain is not None else 0.0
            by = base_y + 24.0 * (1.0 - u) ** 1.6 + 0.8
            out.append(((e.x, max(base_y + 0.30, by), e.z, 0.48), (1.0, 0.50, 0.10, 2.3)))
        elif e.kind == "bubble":
            out.append(((e.x, max(0.35, e.y), e.z, 0.55), (*col, 1.9)))
        elif e.kind == "spears":
            for hx, hy, hz, _ in e.heads(engine):
                out.append(((hx, max(0.28, hy), hz, 0.28), (*col, 1.6)))
        elif e.kind == "mmeteor" and e.age < E.MiniMeteor.FALL:
            u = min(1.0, max(0.0, e.age / E.MiniMeteor.FALL))
            base_y = engine.terrain.floor_y(e.x, e.z) if engine.terrain is not None else 0.0
            mp = (e.x - 2.0 * (1 - u), max(base_y + 0.35, base_y + 12.0 * (1 - u) + 0.3), e.z - 1.5 * (1 - u))
            out.append(((mp[0], mp[1], mp[2], 0.45), (1.0, 0.48, 0.12, 2.1)))
    return out[:32]


class SparringAI:
    """Minimal test opponent: closes to weapon reach (the Cannon keeps its
    distance and shoots), attacks on a timer, fires its ultimate when full."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.cooldown = 1.5

    def intent(self, me: Fighter, foe: Fighter, dt: float) -> Intent:
        it = Intent()
        if me.state == State.DEATH or foe.state == State.DEATH:
            return it
        to = sub(foe.position, me.position)
        dist = math.hypot(to[0], to[2])
        d = norm((to[0], 0.0, to[2]))
        self.cooldown -= dt
        it.heavy = self.rng.random() < dt * 0.5          # gated: only fires on a full gauge
        if me.state == State.ULT_TARGET:                 # cannon nuke: aim at the foe, drop after a beat
            it.aim = foe.position
            it.light = me.timer < 4.5
            return it
        if me.state == State.AIM:                        # crossbow: hold for a while, then release
            it.light_held = me.charge < self.rng.uniform(0.4, 1.2)
            return it
        if me.airborne:
            it.light = self.rng.random() < dt * 3.0
            return it
        ranged = me.kit.ranged
        reach = 7.0 if ranged else (2.2 if me.family == "polearm" else 1.8) * me.rig.scale
        if dist > reach:
            it.move = (d[0], d[2])
            it.dash = dist > reach + 4.0 and self.rng.random() < dt
        elif ranged and dist < 4.0:
            it.move = (-d[0], -d[2])                       # don't stand in your own blast
        elif self.cooldown <= 0.0:
            self.cooldown = self.rng.uniform(0.9, 2.0)
            it.light, it.special = (True, False) if self.rng.random() < 0.75 else (False, True)
        return it


class DuelScene(Scene):
    def __init__(self, app, setup: DuelSetup, mode: str = "sandbox", link=None, return_scene=None,
                 sparring_ai: bool = True) -> None:
        super().__init__(app)
        self.setup = setup
        self.mode = mode                     # "sandbox" | "host" | "client"
        self.link = link
        self.return_scene = return_scene
        self.sparring_ai = sparring_ai
        self.show_help = mode == "sandbox"
        self.show_hitboxes = False
        self.flash = FlashLight()
        self.scripted_intent: Intent | None = None      # smoke tour / tools drive the local fighter
        self.scripted_hold: list | None = None           # [Intent, seconds left]: held input (smoke tour)
        self.capture_mouse = True
        self._clashes_seen = 0
        self._ult_was_full = False
        self._ult_ready_t = 0.0
        self._returned = False
        self._nuke_aim = None
        self.overlay: str | None = None
        self.overlay_btns: list[TextButton] = []
        self._pause_t = 0.0
        self._pause_sub: str | None = None

    @property
    def is_boss_battle(self) -> bool:
        """True when either combatant is a General (帥/將), triggering boss-battle BGM."""
        return Kind.GENERAL in (self.setup.attacker_kind, self.setup.defender_kind)

    @property
    def bgm_track(self) -> str | None:
        """Host-synced BGM track key for networked duels (or None for local shuffle)."""
        return self.setup.bgm_track or None

    @classmethod
    def networked(cls, app, link, duel, return_scene) -> "DuelScene":
        b = link.match.board
        attacker = b.get(duel.move.fx, duel.move.fy)
        defender = b.get(duel.move.tx, duel.move.ty)
        setup = DuelSetup(attacker.kind, defender.kind, attacker.side, link.local_side, duel.board_xy, duel.seed,
                          duel.env, bgm_track=getattr(duel, "bgm_track", ""))
        return cls(app, setup, "host" if link.is_authority else "client", link, return_scene)

    @classmethod
    def sandbox(cls, app, cfg: BattleConfig) -> "DuelScene":
        return cls(app, cfg.setup(), "sandbox", sparring_ai=cfg.sparring_ai)

    # -- lifecycle ---------------------------------------------------------------
    def enter(self) -> None:
        a = self.app.assets
        self.env = Env.parse(self.setup.env, self.app.env) if self.setup.env else self.app.env
        self._prev_env = a.env
        a.set_env(self.env)
        a.set_calm_rects([(-HALF, HALF, -HALF, HALF)])       # no wave crests through the slab (15.2)
        a.light.set_center(0.0, 0.0, SPOT_HEIGHT)
        if not rl.is_audio_device_ready():
            # Opened once per run and closed by App.shutdown(): re-opening / closing the
            # Windows audio device around every duel stalled whole processes (16.6).
            rl.init_audio_device()
        if hasattr(self.app, "get_combat_assets"):
            self.combat = self.app.get_combat_assets(preload=False)
            self.combat.ensure_duel_ready((self.setup.attacker_kind, self.setup.defender_kind))
            self._own_combat = False
        else:
            self.combat = CombatAssets(a)
            self._own_combat = True
        self.vfx = VFXSystem(self.combat)
        self.skill = SkillRenderer(self.combat, self.vfx)
        from ..combat import audio
        self._own_sound = audio.bank() is None
        self.sound = audio.bank() or DuelSound()        # (31) the app-wide bank
        self._build()
        self._set_capture(True)

    def _build(self) -> None:
        s = self.setup
        self.sim = DuelSim(self.combat, self.vfx, self.sound, s, authoritative=self.mode != "client")
        if self.mode == "host":
            self.driver = HostDriver(self.sim, self.link)
        elif self.mode == "client":
            self.driver = ClientDriver(self.sim, self.link)
        else:
            self.driver = LocalDriver(self.sim, SparringAI(random.Random(s.seed)) if self.sparring_ai else None)
        st = self.sim.state
        red, black = st.fighters[Side.RED], st.fighters[Side.BLACK]
        self.arena = ArenaView(self.app.assets, self.app.fonts, st.arena.title, Side.RED,
                               (red.stats.glyph(Side.RED), black.stats.glyph(Side.BLACK)),
                               env=self.env, arena=st.arena)
        self.arena.set_terrain(self.sim.terrain)
        if getattr(self.arena, "custom_model", None) is not None:
            self.app.assets.set_calm_rects([(-18.5, 18.5, -18.5, 18.5)])
        # Configure per-(Env, Arena) cinematic atmosphere, directional sun & colossal backdrop
        self._base_mood = get_atmosphere(self.env, st.arena)
        self.mood = self._base_mood
        self.app.cinematic_mood = self.mood
        # Preserve widescreen letterbox bars already slid in during GameScene._duel_intro!
        self._letterbox_t = float(getattr(self.app, "cinematic_letterbox", 0.0))
        self.app.assets.light.set_directional_sun(self.mood, 0.0, 0.0, ortho_half=28.0)
        self.backdrop_bundle = load_backdrop_bundle(self.app.assets, st.arena, env=self.env)
        self.lights_model = load_arena_lights_model(self.app.assets, self.env, st.arena)
        self.motes = AmbientMotes(count=90, seed=s.seed & 0xFFFF)
        if getattr(self, "_arena_rain_splashes", None) is not None:
            self._arena_rain_splashes.unload()
            self._arena_rain_splashes = None
        if getattr(self, "_lava_bubbles", None) is not None:
            self._lava_bubbles.unload()
            self._lava_bubbles = None
        if self.env is Env.SEA:
            self._arena_rain_splashes = build_arena_splash_mesh(self.sim.terrain, count=1200, seed=(s.seed & 0xFFFF) + 71)
        else:
            self._arena_rain_splashes = None
        self._lava_hazard_sites = (
            tuple(self.sim.terrain.lava_hazard_sites())
            if self.sim.terrain is not None
            else ()
        )
        q_tier = int(getattr(self.app.assets, "quality_tier", 2))
        if self.env is Env.LAVA and self._lava_hazard_sites:
            bps = (2, 3, 4, 4)[max(0, min(3, q_tier))]
            self._lava_bubbles = LavaBubbleSystem(self.sim.terrain, bubbles_per_site=bps, quality_tier=q_tier)
        self.camera = ThirdPersonCamera(self.sim.local.yaw)
        self.camera.terrain = self.sim.terrain
        self.hud = BattleHUD(self.app.fonts, st, self.combat)
        if getattr(self, "back_emblems", None) is None:
            self.back_emblems = BackEmblemRenderer(self.app.fonts, assets=self.app.assets)
        self.vfx.clear()
        self.water = ArenaWater()
        self._clashes_seen = 0
        self._ult_was_full = False
        self._ult_ready_t = 0.0
        self._intro_skip = False
        self._emblem_whoosh_played = False
        self._emblem_flash_played = False
        self._materialized = False
        self._intro_burst = False
        self._intro_clips = False
        self._prev_phase = self.driver.phase
        self._fight_t = 0.0
        self._hb_timer = 0.0
        for f in self.sim.fighters.values():
            f.rig.shatter = 1.0
            f.rig.weapon_alpha = 0.0
            f.rig.weapon_target = 1.0
        self.camera.update(0.0, self.sim.local.visual_position, self.sim.local.rig.scale, (0.0, 0.0, 0.0))
        self._apply_intro_camera()
        b_prog, h_alpha = barrier_intro_state(self.driver.phase, self.driver.phase_t, intro_skip=self._intro_skip)
        self.arena.barrier_build_progress = b_prog
        self.arena.barrier_holo_alpha = h_alpha

    def exit(self) -> None:
        a = self.app.assets
        self._set_capture(False)
        self.sim.unload()
        self.arena.unload()
        self.hud.unload()
        if getattr(self, "_arena_rain_splashes", None) is not None:
            self._arena_rain_splashes.unload()
            self._arena_rain_splashes = None
        if getattr(self, "_lava_bubbles", None) is not None:
            self._lava_bubbles.unload()
            self._lava_bubbles = None
        if self.return_scene is None:
            env_ambience.set_env(None, 0.0)
        if getattr(self, "back_emblems", None) is not None:
            self.back_emblems.unload()
            self.back_emblems = None
        self.vfx.unload()
        self.skill.unload()
        self.sound.stop("breath_loop")                  # the Dragon's roar never follows you out of the duel
        if self._own_sound:
            self.sound.unload()
        if getattr(self, "_own_combat", True):
            self.combat.unload()
        self.app.cinematic_mood = None
        self.app.cinematic_letterbox = 0.0
        self.app.cinematic_hit_pulse = 0.0
        a.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        a.set_calm_rects(a.board_calm_rects())
        a.set_sdf_scene()
        for prog in (a.wood, a.water, a.arena_water, a.arena_pbr):
            if prog is not None and prog.valid:
                prog.set_float("u_rainStrength", 0.0)
                prog.set_float("u_lightning", 0.0)
        for prog in (a.wood, a.arena_pbr):
            if prog is not None and prog.valid:
                prog.set_float("u_snowStrength", 0.0)
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            a.arena_pbr.set_int("u_casterCount", 0)
        a.set_env(self._prev_env)

    def restart(self) -> None:
        """Sandbox rematch."""
        self.sim.unload()
        self.arena.unload()
        self.hud.unload()
        self.setup.seed = random.randrange(2 ** 31)
        self._build()

    def open_menu(self) -> None:
        if self.overlay is None:
            self.overlay = "menu"
            self._pause_sub = None
            self._set_capture(False)
            self._build_overlay()

    def _close_overlay(self) -> None:
        self.overlay = None
        self._pause_sub = None
        if self.driver.phase != "result":
            self._set_capture(True)

    def _toggle_pause_controls(self) -> None:
        self._pause_sub = None if self._pause_sub == "controls" else "controls"

    def _leave(self) -> None:
        if self.link is not None:
            self.link.close()
        self.app.go_menu()

    def _build_overlay(self) -> None:
        if self.overlay == "menu":
            online = self.link is not None and getattr(self.link, "online", False)
            leave_label = "FORFEIT & LEAVE" if online else "LEAVE MATCH"
            btns = [
                TextButton("RESUME", self._close_overlay, size=32, accent=config.RED_ACCENT, width=290, align="left"),
                TextButton("CONTROLS", self._toggle_pause_controls, size=30, accent=config.GOLD, width=290, align="left"),
            ]
            if self.mode == "sandbox":
                btns.append(TextButton("RESTART DUEL", self._restart_from_pause, size=30,
                                       accent=config.CYAN_ACCENT, width=290, align="left"))
            btns.append(TextButton(leave_label, self._leave, size=30, accent=(255, 92, 92, 255), width=290, align="left"))
            self.overlay_btns = btns
            self._layout_overlay_btns()

    def _restart_from_pause(self) -> None:
        self.overlay = None
        self._pause_sub = None
        self._pause_t = 0.0
        self.restart()
        self._set_capture(True)

    def _layout_overlay_btns(self) -> None:
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        ease = self._pause_t * self._pause_t * (3.0 - 2.0 * self._pause_t)
        slide_x = (1.0 - ease) * (-64.0 * sc)
        bx = 64.0 * sc + slide_x
        top = h * 0.36
        for i, b in enumerate(self.overlay_btns):
            b.layout(bx, top + i * 62 * sc)

    def handle_escape(self) -> bool:
        from ..ui.widgets import _ui_sfx

        if self.overlay == "menu":
            _ui_sfx("menu_boom")
            self._close_overlay()
            return True
        elif self.overlay is None:
            _ui_sfx("menu_boom")
            self.open_menu()
            return True
        return False

    def _draw_overlay(self, f, w: float, h: float, sc: float) -> None:
        u = max(0.0, min(1.0, self._pause_t))
        if u <= 0.01:
            return
        ease = u * u * (3.0 - 2.0 * u)

        rl.draw_rectangle_gradient_h(0, 0, int(w * 0.56), int(h),
                                     rl.Color(3, 4, 7, int(170 * ease)), rl.Color(3, 4, 7, 0))

        # Layout B: Angled Tactical Slate on the left half
        slide_x = (1.0 - ease) * (-72.0 * sc)
        slate_w = max(390.0 * sc, w * 0.39)
        slant = w * 0.075
        draw_slanted_panel(slide_x, 0.0, slate_w, h, slant, alpha=ease, accent=config.RED_ACCENT)

        lx = 58.0 * sc + slide_x
        st = self.sim.state
        online = self.link is not None and getattr(self.link, "online", False)

        # Header
        hy = h * 0.14
        if online:
            rl.draw_circle_v(rl.Vector2(lx + 5 * sc, hy - 14 * sc), 4.5 * sc, UIC(config.CYAN_ACCENT, ease))
            text(f, "LIVE MATCH", lx + 16 * sc, hy - 20 * sc, 11 * sc, UIC(config.CYAN_ACCENT, ease), spacing=1.5)
        bold_glow_text(get_display_font(), "PAUSED", lx, hy, 46 * sc, UIC(config.TEXT, ease), UIC(config.RED_ACCENT, ease),
                       spacing=4.0, align="left", strength=0.68 * ease)
        sub = f"{st.player.stats.name} · {st.arena.title}"
        text(f, sub, lx + 2 * sc, hy + 54 * sc, 13 * sc, UIC(config.GOLD, ease), spacing=1.0)
        glow_line(lx + 145 * sc, hy + 84 * sc, 290 * sc, config.RED_ACCENT, config.CYAN_ACCENT, 0.8 * ease)

        self._layout_overlay_btns()
        for b in self.overlay_btns:
            b.draw(f, alpha=ease)

        # Optional inline kit & controls card below buttons
        if self._pause_sub == "controls":
            from ..ui.skill_showcase import SHOWCASE_META
            cy = h * 0.36 + len(self.overlay_btns) * 62 * sc + 18 * sc
            cw = min(360.0 * sc, slate_w - 90 * sc)
            ch = min(220.0 * sc, h - cy - 26 * sc)
            if ch > 90 * sc:
                card = rl.Rectangle(lx, cy, cw, ch)
                draw_aero_panel(card, alpha=0.92 * ease, accent=config.GOLD, tint="aqua", roundness=0.10)
                from ..core.inputs import DEFAULT_INPUTS
                binds = getattr(self.app, "inputs", DEFAULT_INPUTS)
                skills = SHOWCASE_META[st.player.stats.kind]["skills"]
                ky = cy + 14 * sc
                for key_tag, sk, col in (
                    (binds.label("combat_basic"), skills[0], config.CYAN_ACCENT),
                    (binds.label("combat_special"), skills[1], config.GOLD),
                    (binds.label("combat_ultimate"), skills[2], config.RED_ACCENT),
                ):
                    text(f, f"[{key_tag}] {sk['title'].upper()}", lx + 14 * sc, ky, 11 * sc,
                         UIC(col, ease), spacing=1.0)
                    ky += 19 * sc
                    for ln in wrap_text(f, sk["metrics"], 9.5 * sc, cw - 28 * sc, 1.0)[:1]:
                        text(f, ln, lx + 14 * sc, ky, 9.5 * sc, UIC(config.TEXT_DIM, ease), spacing=1.0)
                    ky += 24 * sc
                text(f, f"{binds.label('combat_dash')} DASH · {binds.label('combat_jump')} JUMP · {binds.label('combat_lock')} LOCK",
                     lx + 14 * sc, cy + ch - 24 * sc, 9 * sc, UIC(INLAY_BRASS, ease), spacing=1.0)
        elif online:
            text(f, "COMBAT CONTINUES WHILE PAUSED",
                 lx, h - 44 * sc, 10 * sc, UIC(config.TEXT_FAINT, ease), spacing=1.0)

    def _set_capture(self, on: bool) -> None:
        """Mouse capture is for the 3D duel only (16.6); the board always gets it back."""
        self.capture_mouse = on
        if on:
            if self._may_grab():
                rl.disable_cursor()
            self.camera.settle = 3
        else:
            rl.enable_cursor()

    def _may_grab(self) -> bool:
        # Only a focused window may take the cursor; grabbing from a background window
        # (two game windows on one desktop) makes the windows fight over it.
        return rl.is_window_focused() and not getattr(self.app, "no_mouse_capture", False)

    def _keep_captured(self) -> None:
        # A lock can be lost (focus change, window mode, a lock attempted while the
        # window was unfocused). A free cursor would pin at the window edge and stop
        # the turning, so re-lock it whenever we should be aiming.
        self._relock_t = getattr(self, "_relock_t", 0.0) + rl.get_frame_time()
        if self.capture_mouse and self._relock_t > 0.5 and self._may_grab() and not rl.is_cursor_hidden():
            self._relock_t = 0.0                  # at most twice a second
            rl.disable_cursor()
            self.camera.settle = 3

    # -- update --------------------------------------------------------------------
    def update(self, dt: float) -> None:
        dt = min(dt, 1.0 / 20.0)
        d = self.driver

        # Smooth pause camera transition (0 = normal combat, 1 = front-right hero close-up)
        pause_goal = 1.0 if self.overlay == "menu" else 0.0
        self._pause_t += (pause_goal - self._pause_t) * min(1.0, dt * 8.0)
        if abs(self._pause_t - pause_goal) < 0.002:
            self._pause_t = pause_goal

        if self.overlay is not None:
            mouse = rl.get_mouse_position()
            clicked = rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
            font = self.app.font
            self._layout_overlay_btns()
            for b in self.overlay_btns:
                if b.update(font, dt, mouse, clicked):
                    break

        from ..core.inputs import DEFAULT_INPUTS
        binds = getattr(self.app, "inputs", DEFAULT_INPUTS)
        # Keep HUD ability badges synchronized with active custom keybinds
        st_hud = self.sim.state
        st_hud.ult.keybind = binds.label("combat_ultimate")
        if len(st_hud.abilities) >= 3:
            st_hud.abilities[0].keybind = binds.label("combat_basic")
            st_hud.abilities[1].keybind = binds.label("combat_special")
            st_hud.abilities[2].keybind = binds.label("combat_dash")

        regrab = False
        if self.overlay is None and rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT) and not self.capture_mouse:
            self._set_capture(True)
            regrab = True                      # this click only re-captures the mouse
        if self.overlay is None and binds.is_pressed("sys_help"):
            self.show_help = not self.show_help
        if self.overlay is None and rl.is_key_pressed(rl.KEY_G):
            self.show_hitboxes = not self.show_hitboxes
        if (self.overlay is None and d.phase == "fight"
                and (binds.is_pressed("combat_lock") or binds.is_pressed("combat_lock_alt"))):
            self.camera.locked = not self.camera.locked
            if self.sound and hasattr(self.sound, "play"):
                self.sound.play("ui_click", 0.45, pitch=1.28 if self.camera.locked else 0.92)

        if self.overlay is None:
            self._keep_captured()
        if self._prev_phase == "connecting" and d.phase == "fight":
            self._intro_skip = True
        if d.phase == "fight":
            self._fight_t += dt
        else:
            self._fight_t = 0.0
        self._prev_phase = d.phase

        me = self.sim.local
        targeting = me.state == State.ULT_TARGET
        intro_cam_u = self._intro_cam_u()
        intro_locking = (not self._intro_skip) and d.phase in ("connecting", "countdown") and intro_cam_u < 0.92
        self.camera.freeze_look = targeting or (self.overlay is not None) or intro_locking   # pause menu freezes the view
        if targeting and self.overlay is None:            # nuke: the mouse slides the blast circle (20.5)
            if self._nuke_aim is None:
                p = crosshair_target(self.camera, self.sim.remote.rig.hurt_spheres())
                self._nuke_aim = (p[0], p[2])
            md = rl.get_mouse_delta() if self.capture_mouse else rl.Vector2(0, 0)
            f, r = self.camera.forward(), self.camera.right()
            k = 0.03 * binds.mouse_sensitivity_scale()
            # Screen right = camera right, screen up = forward in the bird's-eye view (21.4).
            x = self._nuke_aim[0] + r[0] * md.x * k - f[0] * md.y * k
            z = self._nuke_aim[1] + r[2] * md.x * k - f[2] * md.y * k
            self._nuke_aim = (max(-14.5, min(14.5, x)), max(-14.5, min(14.5, z)))
            self.camera.aerial = self._nuke_aim
        elif not targeting:
            self._nuke_aim = None
            self.camera.aerial = None
        bow_aim = me.state == State.AIM or (me.state == State.SHOOT and me.kit.kit == "crossbow" and me.aimed_shot)
        self.camera.aim_t += ((1.0 if bow_aim else 0.0) - self.camera.aim_t) * min(1.0, dt * (12.0 if bow_aim else 7.5))
        if self.overlay is None and d.phase == "fight" and self.sim.remote.state != State.DEATH:
            self.camera.apply_soft_lock(dt, me.visual_position, self.sim.remote.visual_position)

        if self.overlay is not None:
            intent = Intent(face_yaw=self.camera.yaw)
        else:
            intent = sample_intent(self.camera, self.capture_mouse, inputs=binds)
            if regrab:
                intent.light = False
                intent.light_held = False
            if self.scripted_hold is not None:
                hi, left = self.scripted_hold
                intent = Intent(move=hi.move, light_held=hi.light_held, face_yaw=self.camera.yaw, aim=hi.aim)
                self.scripted_hold[1] = left - dt
                if self.scripted_hold[1] <= 0.0:
                    self.scripted_hold = None
            if self.scripted_intent is not None:
                si = self.scripted_intent
                si.face_yaw = self.camera.yaw if si.face_yaw is None else si.face_yaw
                intent, self.scripted_intent = si, None
            if d.phase != "fight":
                intent = Intent(face_yaw=self.camera.yaw)
            elif targeting and self._nuke_aim is not None:
                ay = self.sim.terrain.floor_y(self._nuke_aim[0], self._nuke_aim[1]) if self.sim.terrain is not None else 0.0
                intent.aim = (self._nuke_aim[0], ay, self._nuke_aim[1])
            elif intent.aim is None:
                intent.aim = crosshair_target(self.camera, self.sim.remote.rig.hurt_spheres())
            for side, f in self.sim.fighters.items():         # HUD: remaining ult buff (17.4)
                self.sim.state.ults[side].active = f.ult_left
            if self.mode == "sandbox":
                self._debug_keys()

        d.update(dt, intent)
        self._update_intro_materialization()
        self._play_intro_clips()
        b_prog, h_alpha = barrier_intro_state(d.phase, d.phase_t, intro_skip=self._intro_skip)
        self.arena.barrier_build_progress = b_prog
        self.arena.barrier_holo_alpha = h_alpha
        if getattr(self, "back_emblems", None) is not None:
            em_prog = self._back_emblem_progress()
            if (not self._intro_skip) and d.phase == "fight" and 0.0 < em_prog < 1.0 and not self._emblem_whoosh_played:
                self._emblem_whoosh_played = True
                if self.sound and hasattr(self.sound, "play"):
                    self.sound.play("dash", 0.52, pitch=0.72)
            if (not self._intro_skip) and d.phase == "fight" and em_prog >= 0.995 and not self._emblem_flash_played:
                self._emblem_flash_played = True
                self.back_emblems.trigger_lock_flash(self.sim.vfx, self.sim.fighters, sound=self.sound)
            self.back_emblems.emit_sand_stream(self.sim.vfx, self.sim.fighters, em_prog, dt * d.slow)
            self.back_emblems.emit_ambient_aura(self.sim.vfx, self.sim.fighters, em_prog, self.app.time, dt * d.slow)
        self.skill.update(dt * d.slow, self.sim.engine)
        self.sim.vfx.update(dt * d.slow, terrain=self.sim.terrain)
        q = getattr(self.app, "quality_preset", None)
        q_tier = q.tier if q is not None else 2
        if getattr(self, "motes", None) is not None and getattr(self, "mood", None) is not None:
            self.motes.update(dt * d.slow, self.mood, ratio=(q.mote_ratio if q is not None else 1.0))
        if self.env is Env.SEA and getattr(self, "_base_mood", None) is not None:
            flash, l_seed, l_id = sea_lightning_state(self.app.time)
            if flash > 0.005:
                if getattr(self, "_last_strike_id", None) != l_id:
                    self._last_strike_id = l_id
                    cp, ct = self.camera.cam.position, self.camera.cam.target
                    cam_az = math.atan2(ct.z - cp.z, ct.x - cp.x)
                    self._strike_az = cam_az + (l_seed - 0.5) * 1.15
                self.mood = apply_lightning_mood(self._base_mood, flash, l_seed, getattr(self, "_strike_az", -1.5708))
            else:
                self.mood = self._base_mood
            self.app.cinematic_mood = self.mood
            env_ambience.set_env(Env.SEA, 0.44, lightning=flash, strike_id=l_id)
        elif self.env is Env.LAVA:
            env_ambience.set_env(Env.LAVA, 0.34)
            self._emit_lava_fire_particles(dt * d.slow)
            if getattr(self, "_lava_bubbles", None) is not None:
                self._lava_bubbles.quality_tier = q_tier
                self._lava_bubbles.update(dt * d.slow, self.sim.vfx)
        else:
            env_ambience.set_env(Env.SKY, 0.32)
        # Smooth widescreen letterbox bars during intro, Ultimate casts & entire K.O. / Victory sequence
        intro_cin = (not self._intro_skip) and d.phase in ("connecting", "countdown") and self._intro_cam_u() < 0.88
        ult_cin = any(f.state is State.ULT_CAST for f in self.sim.fighters.values())
        ko_cin = d.phase in ("result", "done")
        want_lb = 1.0 if intro_cin else (0.72 if ko_cin else (0.55 if ult_cin else 0.0))
        self._letterbox_t += (want_lb - self._letterbox_t) * min(1.0, dt * 6.5)
        self.app.cinematic_letterbox = self._letterbox_t
        self.water.update(dt * d.slow, self.sim.terrain, list(self.sim.fighters.values()), self.sim.engine, self.sim.vfx)
        if self.water.pending_splashes:
            lis_pos = self.sim.local.position
            for sx, sy, sz, s_str in self.water.pending_splashes:
                self.vfx.water_splash((sx, sy, sz), s_str)
                if self.sound and hasattr(self.sound, "play") and s_str >= 0.25:
                    dist = math.dist((sx, sy, sz), lis_pos)
                    vol = min(0.75, 0.22 + 0.35 * s_str) / (1.0 + dist / 6.0)
                    self.sound.play("splash", vol, pitch=random.uniform(0.88, 1.25))
            self.water.pending_splashes.clear()
        for key, ok in d.accepted.items():
            self.hud.notify_pressed(key, ok)
        d.accepted = {}
        for title, sub_ in d.toasts:
            self.hud.toast(title, sub_, config.GOLD, life=1.5)
        d.toasts.clear()
        self._drain_combat_events(dt)
        if self.sim.engine.clash_count != self._clashes_seen:
            self._clashes_seen = self.sim.engine.clash_count
        self._update_low_hp_tension(dt)
        ult = self.sim.state.ult
        ult_ready = bool(ult.ready and ult.active <= 0.0)
        if d.phase == "fight":
            if ult_ready and not self._ult_was_full:
                self._ult_ready_t = 0.0
                if self.sound and hasattr(self.sound, "play"):
                    self.sound.play("ult_ready")
            if ult_ready:
                self._ult_ready_t += dt
            else:
                self._ult_ready_t = 0.0
            self._ult_was_full = ult_ready
        else:
            self._ult_was_full = False
            self._ult_ready_t = 0.0

        fl = self.vfx.active_light()
        if fl:
            self.flash.pos, self.flash.color, self.flash.intensity = fl
        else:
            self.flash.intensity = 0.0
        me = self.sim.local
        self.camera.update(dt, me.visual_position, me.rig.scale, self.sim.shake.update(dt))
        self._apply_intro_camera()
        if self._pause_t > 0.001 and d.phase != "result":
            self.camera.apply_pause_orbit(self._pause_t, me.visual_position, me.yaw, me.rig.scale)
        if d.phase == "result" and (not self.sim.state.player.alive or not self.sim.state.enemy.alive):
            loser = self.sim.remote if not self.sim.state.enemy.alive else self.sim.local
            winner = self.sim.local if loser is self.sim.remote else self.sim.remote
            self.camera.apply_ko_orbit(d.phase_t, loser.visual_position, winner.visual_position)
        self.hud.update(self.sim.state, dt, phase=d.phase, phase_t=self._count_t(), intro_skip=self._intro_skip)

        if d.phase == "result":
            if self.mode == "sandbox":
                if rl.is_key_pressed(rl.KEY_ENTER):
                    self.restart()
            elif d.phase_t >= RESULT_SEC:
                self._return_to_board()

    def _drain_combat_events(self, dt: float) -> None:
        """Bridge CombatEngine events to camera FOV punch, radial post-FX pulse, floating damage numbers & hit arcs."""
        evs = self.sim.engine.combat_events
        if not evs:
            return
        local_side = int(self.sim.setup.local_side)
        me = self.sim.local
        for ev in evs:
            kind = ev.get("kind")
            if kind == "fov_kick":
                roll_sgn = 1.0 if random.random() < 0.5 else -1.0
                self.camera.kick_fov(
                    float(ev.get("delta", 0.0)),
                    boom=float(ev.get("boom", 0.0)),
                    roll_deg=float(ev.get("roll", 0.0)) * roll_sgn,
                    hold=float(ev.get("hold", 0.0)),
                )
            elif kind == "damage_num":
                self.hud.push_damage_number(
                    ev["pos"], ev["amount"],
                    heavy=bool(ev.get("heavy")), crit=bool(ev.get("crit")), burn=bool(ev.get("burn")),
                )
            elif kind == "parry":
                # Purely diegetic parry/deflect feedback (no HUD text!):
                # prominent smooth camera lens snap + Dutch roll + radial steel-prism pulse + glowing weapon sparks!
                roll_sgn = 1.0 if random.random() < 0.5 else -1.0
                self.camera.kick_fov(-9.5, boom=-0.38, roll_deg=3.8 * roll_sgn, hold=0.11)
                self.app.cinematic_hit_pulse = 0.88
                self.app.cinematic_hit_pulse_color = (1.0, 0.88, 0.56)
            elif kind == "hit":
                heavy = bool(ev.get("heavy"))
                crit = bool(ev.get("crit"))
                tgt_side = int(ev.get("target_side", -1))
                roll_sgn = 1.0 if random.random() < 0.5 else -1.0
                if heavy or crit:
                    self.camera.kick_fov(
                        -8.2 if crit else -5.8,
                        boom=-0.30 if crit else -0.22,
                        roll_deg=(3.2 if crit else 2.2) * roll_sgn,
                        hold=0.08 if crit else 0.06,
                    )
                    self.app.cinematic_hit_pulse = max(self.app.cinematic_hit_pulse, 0.78 if crit else 0.50)
                    self.app.cinematic_hit_pulse_color = (1.0, 0.90, 0.62) if crit else (1.0, 0.36, 0.32)
                else:
                    # Subtle, silky contact punch even on normal melee hits so every strike has weight
                    self.camera.kick_fov(-2.6, boom=-0.10, roll_deg=1.0 * roll_sgn, hold=0.03)
                if tgt_side == local_side and ev.get("attacker_pos") is not None:
                    ap = ev["attacker_pos"]
                    dx = ap[0] - me.position[0]
                    dz = ap[2] - me.position[2]
                    if dx * dx + dz * dz > 1e-4:
                        ang_world = math.atan2(dx, dz)
                        # Relative angle to camera facing: 0 = front, +pi/2 = right, -pi/2 = left, pi = behind
                        rel = (self.camera.yaw - ang_world + math.pi) % (2.0 * math.pi) - math.pi
                        self.hud.push_hit_arc(rel, heavy=heavy or crit)
            elif kind == "ko":
                self.camera.kick_fov(-10.5, boom=-0.42, roll_deg=3.5, hold=0.14)
                self.app.cinematic_hit_pulse = 1.10
                self.app.cinematic_hit_pulse_color = (1.0, 0.92, 0.68)
                if hasattr(self.vfx, "clash"):
                    self.vfx.clash(ev["pos"])
                if self.sound and hasattr(self.sound, "play"):
                    self.sound.play("ko_boom", 0.95)
        evs.clear()

    def _update_low_hp_tension(self, dt: float) -> None:
        """Subtle low-HP heartbeat pulse + gentle ambience ducking below 25% HP."""
        st = self.sim.state.player
        if self.driver.phase != "fight" or not st.alive or st.hp_ratio >= 0.25:
            self._hb_timer = 0.0
            return
        # Faster heartbeat as HP drops from 25% toward 1%
        urgency = max(0.0, min(1.0, (0.25 - st.hp_ratio) / 0.25))
        period = 0.92 - 0.34 * urgency
        self._hb_timer += dt
        if self._hb_timer >= period:
            self._hb_timer -= period
            if self.sound and hasattr(self.sound, "play"):
                self.sound.play("heartbeat", 0.38 + 0.35 * urgency, pitch=0.95 + 0.14 * urgency)

    def _intro_yaw(self) -> float:
        return 0.0 if self.sim.setup.local_side is Side.RED else math.pi

    def _intro_cam_u(self) -> float:
        d = self.driver
        if self._intro_skip or d.phase not in ("connecting", "countdown"):
            return 1.0
        if d.phase == "connecting":
            return 0.0
        return min(1.0, max(0.0, d.phase_t - INTRO_HOLD) / 2.55)

    def _count_t(self) -> float:
        """Phase clock for the HUD and the 2-1-START count: it waits for the fighters' intros."""
        d = self.driver
        return max(0.0, d.phase_t - INTRO_HOLD) if d.phase == "countdown" else d.phase_t

    def _play_intro_clips(self) -> None:
        """Signature intros: held on their first pose while the body builds, then into the idle."""
        d = self.driver
        if d.phase == "countdown" and not self._intro_skip:
            t = d.phase_t - INTRO_CLIP_AT
            for f in self.sim.fighters.values():
                rig = f.rig
                if not self._intro_clips and "Anim_Intro" in rig._custom_clips:
                    rig.prev_clip, rig.fade, rig.pose_hold_t = None, 1.0, 0.0
                    rig.clip, rig.clip_time = "Anim_Intro", max(0.0, t)
                if rig.clip == "Anim_Intro":
                    rig.speed = 1.0 if t >= 0.0 else 0.0
                    if rig.clip_done():
                        rig.play("Anim_Idle")
            self._intro_clips = True
        elif d.phase != "connecting" and self._intro_clips:
            self._intro_clips = False
            for f in self.sim.fighters.values():
                if f.rig.clip == "Anim_Intro":
                    f.rig.play("Anim_Idle")

    def _intro_backdrop_fade(self) -> float:
        """Smoothly materialize the arena backdrop & sky elements as Stage 1 descends from the sky handoff."""
        d = self.driver
        if self._intro_skip or d.phase not in ("connecting", "countdown"):
            return 1.0
        if d.phase == "connecting":
            return 0.0
        u = max(0.0, min(1.0, (d.phase_t - 0.08) / 0.80))
        return u * u * (3.0 - 2.0 * u)

    def _apply_intro_camera(self) -> None:
        u = self._intro_cam_u()
        if u >= 1.0:
            self.camera.cam.up = rl.Vector3(0.0, 1.0, 0.0)
            return
        d = self.driver
        t_intro = 0.0 if d.phase == "connecting" else d.phase_t
        hf = layout.handoff_frame((0.0, 14.0, 0.0), self._intro_yaw())
        yaw_sign = 1.0 if self.sim.setup.local_side is Side.RED else -1.0
        local_x = self.sim.local.position[0]

        # Mid-stage wide quarter-side showcase: follows the pieces down onto the field
        # and frames both fighters from the side-front while their bodies construct.
        show_pos = (local_x * 0.45, 3.35, yaw_sign * 7.4)
        show_target = (local_x * 0.25, 1.35, 0.0)
        show_fov = 54.0

        tp_p = self.camera.cam.position
        tp_t = self.camera.cam.target
        tp_fov = float(self.camera.cam.fovy)

        # The side-front seat creeps closer while the fighters play their intros.
        push = max(0.0, min(1.0, (t_intro - 1.2) / (INTRO_HOLD + 0.35)))
        push = push * push * (3.0 - 2.0 * push)
        orbit_pos = (local_x * (0.85 - 0.45 * push), 2.95 - 0.75 * push, yaw_sign * (6.2 - 1.25 * push))
        orbit_tgt = (local_x * (0.35 - 0.20 * push), 1.35, 0.0)
        if t_intro < 0.95:
            # Stage 1 (0.00s -> 0.95s): follow the two falling discs down onto the arena.
            k = min(1.0, t_intro / 0.95)
            e = k * k * (3.0 - 2.0 * k)
            sp, st = hf["cam_pos"], hf["cam_target"]
            pos = tuple(sp[i] + (show_pos[i] - sp[i]) * e for i in range(3))
            # Track the actual falling piece height so both discs stay centered in frame.
            drop_e = min(1.0, t_intro / 0.95)
            drop_e = drop_e * drop_e * (3.0 - 2.0 * drop_e)
            piece_y = 14.0 + (1.0 - 14.0) * drop_e
            tgt = (
                st[0] + (show_target[0] - st[0]) * e,
                piece_y + (show_target[1] - piece_y) * (e * 0.65),
                st[2] + (show_target[2] - st[2]) * e,
            )
            fov = hf["fovy"] + (show_fov - hf["fovy"]) * e
        elif t_intro < 1.55 + INTRO_HOLD:
            # Stage 2 (0.95s -> 3.15s): orbit across the side-front, then stay on the fighters' intros.
            k = min(1.0, (t_intro - 0.95) / 0.60)
            e = k * k * (3.0 - 2.0 * k)
            pos = tuple(show_pos[i] + (orbit_pos[i] - show_pos[i]) * e for i in range(3))
            tgt = tuple(show_target[i] + (orbit_tgt[i] - show_target[i]) * e for i in range(3))
            fov = show_fov + 1.5 * e
        else:
            # Stage 3 (the last second before START): swing behind the local fighter's shoulder.
            k = min(1.0, (t_intro - INTRO_HOLD - 1.55) / 1.00)
            e = k * k * (3.0 - 2.0 * k)
            ep, etg = (tp_p.x, tp_p.y, tp_p.z), (tp_t.x, tp_t.y, tp_t.z)
            pos = tuple(orbit_pos[i] + (ep[i] - orbit_pos[i]) * e for i in range(3))
            tgt = tuple(orbit_tgt[i] + (etg[i] - orbit_tgt[i]) * e for i in range(3))
            fov = (show_fov + 1.5) + (tp_fov - (show_fov + 1.5)) * e

        self.camera.cam.position = rl.Vector3(*pos)
        self.camera.cam.target = rl.Vector3(*tgt)
        self.camera.cam.fovy = fov

    def _update_intro_materialization(self) -> None:
        if self._materialized:
            return
        d = self.driver
        if self._intro_skip or d.phase not in ("connecting", "countdown"):
            for f in self.sim.fighters.values():
                f.rig.shatter = 0.0
                f.rig.weapon_alpha = 1.0
                f.rig.weapon_target = 1.0
            self._materialized = True
            return
        t_mat = 0.0 if d.phase == "connecting" else d.phase_t
        if t_mat >= 0.85 and not self._intro_burst:
            self._intro_burst = True
            for s, f in self.sim.fighters.items():
                col = (255, 42, 75) if s is Side.RED else (0, 229, 255)
                self.vfx.materialize(f.position, col)
        if t_mat < 0.80:
            sh, wa = 1.0, 0.0
        elif t_mat < 1.65:                          # whole before the intro's first big move
            m = (t_mat - 0.80) / 0.85
            sm = m * m * (3.0 - 2.0 * m)
            sh = 1.0 - sm
            wm = max(0.0, min(1.0, (m - 0.30) / 0.70))
            wa = wm * wm * (3.0 - 2.0 * wm)
        else:
            sh, wa = 0.0, 1.0
            self._materialized = True
        for f in self.sim.fighters.values():
            f.rig.shatter = sh
            f.rig.weapon_alpha = wa
            f.rig.weapon_target = 1.0

    def _draw_intro_pieces(self, a) -> None:
        if self._intro_skip or self.driver.phase not in ("connecting", "countdown"):
            return
        t_piece = 0.0 if self.driver.phase == "connecting" else self.driver.phase_t
        if t_piece >= 1.32:
            return
        drop_k = min(1.0, t_piece / 0.95)
        e = drop_k * drop_k * (3.0 - 2.0 * drop_k)
        dissolve_k = max(0.0, (t_piece - 0.72) / 0.60)
        alpha = 1.0 if dissolve_k <= 0.0 else max(0.0, 1.0 - dissolve_k)
        yaw = self._intro_yaw()
        hf = layout.handoff_frame((0.0, 14.0, 0.0), yaw)
        rx, ry, rz = hf["right_xz"]
        local_s = self.sim.setup.local_side
        pairs = (
            (local_s, hf["left_pos"], self.sim.local.position),
            (local_s.opponent, hf["right_pos"], self.sim.remote.position),
        )
        w = a.wood
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        w.set_float("u_time", self.app.time)
        w.set_float("u_causticStrength", 0.0)
        w.set_float("u_boardRimStrength", 0.0)
        w.set_float("u_boardFocusStrength", 0.0)
        w.set_int("u_hdrMode", 1 if getattr(a, "hdr_mode", False) else 0)
        if alpha < 0.999:
            w.set_float("u_alpha", alpha)
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ALPHA)
        ring_positions = []
        for side, p_start, spawn_pos in pairs:
            kind = self.sim.setup.kind_of(side)
            px = p_start[0] + (spawn_pos[0] - p_start[0]) * e
            py = p_start[1] + (1.0 - p_start[1]) * e
            pz = p_start[2] + (spawn_pos[2] - p_start[2]) * e
            col = (1.0, 0.16, 0.29) if side is Side.RED else (0.0, 0.9, 1.0)
            # Keep original carved wood material all the way down; gently illuminate glyph inlay & faint edge surge only at dissolve
            glow_k = 0.28 * (dissolve_k * dissolve_k)
            w.set_float("u_overlayEmissive", 1.10 + 0.65 * dissolve_k)
            w.set_vec("u_emissive", (col[0] * glow_k, col[1] * glow_k, col[2] * glow_k))
            tilt = layout.HANDOFF_TILT * (1.0 - 0.55 * e)
            m = rl.matrix_rotate_y(yaw + e * 1.2)
            m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(rx, ry, rz), tilt))
            m = rl.matrix_multiply(m, rl.matrix_translate(px, py, pz))
            a.draw_piece(kind, side, m)
            ring_positions.append((px, py, pz, side))
        if alpha < 0.999:
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()
            w.set_float("u_alpha", 1.0)
        w.set_float("u_overlayEmissive", 0.55)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))

        # Clean thin outer energy ring around each descending wooden piece (leaves mannequin build-up 100% unobstructed!)
        ring_fade = max(0.0, 1.0 - dissolve_k * 1.35)
        if ring_positions and ring_fade > 0.01 and getattr(a, "ring", None) is not None:
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            a.ring.set_float("u_time", self.app.time)
            for px, py, pz, side in ring_positions:
                col_f = (1.0, 0.16, 0.29) if side is Side.RED else (0.0, 0.9, 1.0)
                a.ring.set_vec("u_ringColor", (col_f[0] * 0.72 * ring_fade, col_f[1] * 0.72 * ring_fade, col_f[2] * 0.72 * ring_fade))
                r_scale = 1.30 - 0.15 * e
                t_ring = rl.matrix_multiply(
                    rl.matrix_scale(r_scale, 1.0, r_scale),
                    rl.matrix_multiply(
                        rl.matrix_rotate_y(self.app.time * (2.2 if side is Side.RED else -2.2)),
                        rl.matrix_translate(px, py + 0.08, pz),
                    ),
                )
                a.quad.draw(a.ring_mat, t_ring)
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()

    def _overhead_emblems(self) -> list[dict]:
        d = self.driver
        if d.phase in ("connecting", "result", "done"):
            return []
        show_fighters = not self._intro_skip
        fighter_alpha = 0.0
        fighter_dissolve = 0.0
        fighter_extra_y = 0.0
        warn_alpha = 0.0
        if d.phase == "countdown":
            if self._count_t() >= 0.85:
                fade_in = min(1.0, (self._count_t() - 0.85) / 0.45)
                fighter_alpha = fade_in if show_fighters else 0.0
                warn_alpha = fade_in
            elif self._intro_skip:
                warn_alpha = 1.0
        elif d.phase == "fight":
            # Lava pit warning signs persist throughout the whole duel.
            warn_alpha = 1.0
            if show_fighters and self._fight_t < EMBLEM_TRANSITION_END_SEC:
                fighter_alpha = 1.0
                fighter_dissolve = overhead_emblem_dissolve(self._fight_t)
                fighter_extra_y = 0.22 * fighter_dissolve
        else:
            return []
        lava_sites = getattr(self, "_lava_hazard_sites", ())
        if fighter_alpha <= 0.005 and (warn_alpha <= 0.005 or not lava_sites):
            return []
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        cp, ct = self.camera.cam.position, self.camera.cam.target
        fwd = norm((ct.x - cp.x, ct.y - cp.y, ct.z - cp.z))
        tan_half_fov = math.tan(math.radians(max(10.0, float(self.camera.cam.fovy)) * 0.5))
        world_size = 1.50
        out = []
        if fighter_alpha > 0.005:
            for side, f in self.sim.fighters.items():
                if f is self.sim.local and self.camera.first_person:
                    continue
                scale = f.rig.scale
                if "Head" in f.rig.bone_index:
                    hx, hy, hz = f.rig.bone_world("Head")
                else:
                    vx, vy, vz = f.visual_position
                    hx, hy, hz = vx, vy + 1.55 * scale, vz
                phase = int(side) * 2.1
                fwd_f = f.rig.forward()
                side_x = -fwd_f[2]
                side_z = fwd_f[0]
                gust_amt = (fighter_dissolve * fighter_dissolve) * 0.34 * scale
                wx = hx + math.sin(self.app.time * 2.1 + phase) * 0.04 + side_x * gust_amt
                wz = hz + side_z * gust_amt
                to_head = (wx - cp.x, hy - cp.y, wz - cp.z)
                depth = fwd[0] * to_head[0] + fwd[1] * to_head[1] + fwd[2] * to_head[2]
                if depth <= 0.3:
                    continue
                px_per_m = h / (2.0 * depth * tan_half_fov)
                quad_sz = world_size * h / (2.0 * max(depth, 1.2) * tan_half_fov)
                quad_sz = max(32.0 * sc, min(680.0 * sc, quad_sz))
                quad_world_h = quad_sz / max(px_per_m, 1e-3)
                wy = hy + 0.14 * scale + 0.25 * quad_world_h + fighter_extra_y + math.cos(self.app.time * 2.6 + phase) * 0.03
                sp = rl.get_world_to_screen(rl.Vector3(wx, wy, wz), self.camera.cam)
                if -quad_sz <= sp.x <= w + quad_sz and -quad_sz <= sp.y <= h + quad_sz:
                    st = self.sim.state.fighters[side].stats
                    out.append({
                        "x": sp.x,
                        "y": sp.y,
                        "size": quad_sz,
                        "glyph": st.glyph(side),
                        "kind": st.kind,
                        "piece_style": getattr(self.app.assets, "piece_style", "text"),
                        "side": side,
                        "alpha": fighter_alpha,
                        "dissolve": fighter_dissolve,
                        "wobble": 1.0,
                    })
        # Steady (non-wobbling) floating hazard warning signs above molten lava pits/holes,
        # persistent throughout the whole match once faded in at countdown.
        if lava_sites and warn_alpha > 0.005:
            warn_world_size = 1.18
            for idx, (px, py, pz) in enumerate(lava_sites):
                wy_base = py + 1.15
                to_pit = (px - cp.x, wy_base - cp.y, pz - cp.z)
                depth = fwd[0] * to_pit[0] + fwd[1] * to_pit[1] + fwd[2] * to_pit[2]
                if depth <= 0.3:
                    continue
                px_per_m = h / (2.0 * depth * tan_half_fov)
                quad_sz = warn_world_size * h / (2.0 * max(depth, 1.5) * tan_half_fov)
                quad_sz = max(28.0 * sc, min(280.0 * sc, quad_sz))
                quad_world_h = quad_sz / max(px_per_m, 1e-3)
                wy = wy_base + 0.25 * quad_world_h
                sp = rl.get_world_to_screen(rl.Vector3(px, wy, pz), self.camera.cam)
                if -quad_sz <= sp.x <= w + quad_sz and -quad_sz <= sp.y <= h + quad_sz:
                    out.append({
                        "x": sp.x,
                        "y": sp.y,
                        "size": quad_sz,
                        "kind_type": "lava_warning",
                        "seed": float(10 + idx),
                        "alpha": warn_alpha,
                        "dissolve": 0.0,
                        "wobble": 0.0,
                    })
        return out

    def _emit_lava_fire_particles(self, dt: float) -> None:
        """Spawn realistic rising fire embers, licking wisps, and heat smoke from lava braziers & pits."""
        q_tier = max(0, min(3, int(getattr(self.app.assets, "quality_tier", 2))))
        q_scale = (0.35, 0.65, 0.90, 1.00)[q_tier]
        p_cap = int(760 * q_scale)
        if dt <= 0.0 or len(self.sim.vfx.particles) >= p_cap:
            return
        l_pos, _l_col = getattr(self, "_frame_arena_lights", None) or get_arena_lights(
            self.env, self.sim.state.arena, self.app.time
        )
        vfx = self.sim.vfx
        dt_q = dt * q_scale
        for lx, ly, lz, _rad in l_pos:
            # Skip non-fire low glow markers if any, or emit warm rising embers from braziers/pyres/censers
            if ly < 1.2:
                continue
            if random.random() < dt_q * 7.5:
                pos = (lx + random.uniform(-0.24, 0.24), ly - random.uniform(0.05, 0.35), lz + random.uniform(-0.24, 0.24))
                vel = (random.uniform(-0.35, 0.35), random.uniform(1.4, 2.8), random.uniform(-0.35, 0.35))
                life = random.uniform(0.55, 1.15)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.022, 0.048),
                             (255, random.randint(120, 215), 34), "ember", grow=-0.015, gravity=-0.25)
                )
            if random.random() < dt_q * 4.5:
                pos = (lx + random.uniform(-0.18, 0.18), ly - 0.15, lz + random.uniform(-0.18, 0.18))
                vel = (random.uniform(-0.22, 0.22), random.uniform(1.1, 2.1), random.uniform(-0.22, 0.22))
                life = random.uniform(0.32, 0.58)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.11, 0.20),
                             (255, random.randint(85, 145), 18), "wisp", grow=0.14, gravity=-0.55)
                )
            if random.random() < dt_q * 1.8:
                pos = (lx + random.uniform(-0.20, 0.20), ly + 0.35, lz + random.uniform(-0.20, 0.20))
                vel = (random.uniform(-0.25, 0.25), random.uniform(0.9, 1.6), random.uniform(-0.25, 0.25))
                life = random.uniform(0.95, 1.65)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.22, 0.38),
                             (52, 34, 28), "smoke", grow=0.28, gravity=-0.20)
                )
        for px, py, pz in getattr(self, "_lava_hazard_sites", ()):
            if random.random() < dt_q * 4.0:
                pos = (px + random.uniform(-1.35, 1.35), py + 0.08, pz + random.uniform(-1.35, 1.35))
                vel = (random.uniform(-0.25, 0.25), random.uniform(0.9, 2.0), random.uniform(-0.25, 0.25))
                life = random.uniform(0.70, 1.35)
                vfx.particles.append(
                    Particle(pos, vel, life, life, random.uniform(0.024, 0.052),
                             (255, random.randint(85, 165), 18), "ember", grow=-0.014, gravity=-0.18)
                )

    def _back_emblem_progress(self) -> float:
        return back_emblem_progress(self.driver.phase, self._fight_t, self._intro_skip)

    def _return_to_board(self) -> None:
        if self._returned:
            return
        self._returned = True
        if self.return_scene is not None:
            if getattr(self, "sound", None) is not None and hasattr(self.sound, "play"):
                self.sound.play("dash", 0.20, pitch=0.45)
            self.app.go(self.return_scene, transition="mist", mist_env=self.env)
        else:
            self.app.go_menu()

    def _debug_keys(self) -> None:
        st = self.sim.state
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
        if rl.is_key_pressed(rl.KEY_B) and isinstance(self.driver, LocalDriver):
            self.driver.ai_enabled = not self.driver.ai_enabled
            self.hud.toast("SPARRING AI " + ("ON" if self.driver.ai_enabled else "OFF"), "", config.CYAN_ACCENT,
                           life=1.2)
        if rl.is_key_pressed(rl.KEY_C):
            self.clash_test()

    def clash_test(self) -> None:
        """Both fighters 1.5 m apart, facing each other, starting the same light attack."""
        me, foe = self.sim.local, self.sim.remote
        mid = mul(add(me.position, foe.position), 0.5)
        me.position = (mid[0] - 0.75, 0.0, mid[2])
        foe.position = (mid[0] + 0.75, 0.0, mid[2])
        me.yaw, foe.yaw = math.pi / 2, -math.pi / 2
        self.camera.yaw = me.yaw
        if self.driver.phase != "fight":
            self.driver._set_phase("fight")
        for f in (me, foe):
            f.velocity = (0.0, 0.0, 0.0)
            f.stun = f.hitstop = 0.0
            f.combo_step, f.combo_timer = -1, 0.0
            f._start_basic()

    # -- rendering -----------------------------------------------------------------
    def _layers(self):
        rigs = [f.rig for f in self.sim.fighters.values()]

        skill, engine, terrain = self.skill, self.sim.engine, self.sim.terrain

        lights_model = getattr(self, "lights_model", None)

        class _Rigs:
            def draw_depth(self_, assets):
                if lights_model is not None:
                    draw_arena_lights_model(assets, lights_model, depth_only=True)
                for r in rigs:
                    r.draw_depth()
                skill.draw_depth(engine, terrain, assets.depth_mat)

        return [self.arena, _Rigs()]

    def prepare_world(self) -> None:
        a = self.app.assets
        if getattr(self, "mood", None) is not None:
            a.light.set_directional_sun(self.mood, 0.0, 0.0, ortho_half=28.0)
        layers = self._layers()
        shadow_pass(a, layers)
        # Static-cached 2x2 depth shadow atlas for up to 4 hero arena point lights (0.0 ms/frame after bake!)
        al_pos, al_col = get_arena_lights(self.env, self.sim.state.arena, self.app.time)
        self._frame_arena_lights = (al_pos, al_col)
        pt_rig = getattr(a, "pt_shadows", None)
        if pt_rig is not None:
            pt_rig.configure(al_pos)
            if pt_rig.count > 0:
                pt_scene_key = (id(self.arena), self.sim.terrain.version)
                if pt_rig.needs_bake(pt_scene_key):
                    arena = self.arena
                    pt_rig.shadow_pass(lambda: arena.draw_depth(a), scene_key=pt_scene_key)

    def _christmas_decor(self):
        """This arena's Christmas decorations, or None when the toggle is off (looks only, no colliders)."""
        if not festive.active(self.env):
            return None
        return christmas.arena_decor(self.app.assets, self.sim.state.arena, self.sim.terrain.surface_y)

    def draw_world(self) -> None:
        self._render()

    def _render(self) -> None:
        """Cinematic 3D Sky -> Colossal World Backdrop -> Arena PBR -> Fighters -> Water/Clouds -> VFX."""
        a = self.app.assets
        t = self.app.time
        light = a.light
        mood = getattr(self, "mood", None)
        view_pos = self.camera.position
        a.camera = self.camera.cam

        # Update camera VP / invVP early so the 3D sky dome rotates accurately in world space!
        rl.begin_mode_3d(self.camera.cam)
        a.capture_camera(view_pos)
        rl.end_mode_3d()

        has_cinematic_sky = (
            mood is not None
            and getattr(a, "cinematic_sky", None) is not None
            and a.cinematic_sky.valid
        )
        if not has_cinematic_sky:
            draw_void(a, t)

        progs = [a.wood, a.water, a.arena_water, a.sky_clouds, a.lava]
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            progs.append(a.arena_pbr)
        q = getattr(self.app, "quality_preset", None)
        q_tier = q.tier if q is not None else 2
        hdr_flag = 1 if getattr(a, "hdr_mode", False) else 0
        rain_str = 1.0 if self.env is Env.SEA else 0.0
        lightning = float(getattr(mood, "lightning_flash", 0.0)) if mood is not None else 0.0
        for prog in progs:
            light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
            prog.set_int("u_quality", q_tier)
            prog.set_int("u_hdrMode", hdr_flag)
        a.water.set_float("u_rainStrength", rain_str)
        a.water.set_float("u_lightning", lightning)
        a.arena_water.set_float("u_rainStrength", rain_str)
        a.arena_water.set_float("u_rainTime", t)
        a.arena_water.set_float("u_lightning", lightning)
        a.wood.set_float("u_rainStrength", rain_str * 0.55)
        a.wood.set_float("u_lightning", lightning)
        if mood is not None and getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            a.arena_pbr.set_vec("u_fogColor", mood.fog_color)
            a.arena_pbr.set_vec("u_fogSunColor", mood.fog_sun_color)
            a.arena_pbr.set_vec("u_fogParams", (mood.fog_density, mood.fog_height_falloff, mood.fog_base_y, mood.fog_max_opacity))
            a.arena_pbr.set_float("u_time", t)
            a.arena_pbr.set_float("u_rainStrength", rain_str)
            a.arena_pbr.set_float("u_snowStrength", 1.0 if self.env is Env.SKY else 0.0)
            a.arena_pbr.set_float("u_lightning", lightning)
        boxes = [
            ((b.x0, 0.0, b.z0, 0.0), (b.x1, b.top, b.z1, 1.0 if (b.x0 + b.x1) < 0 else -1.0))
            for b in self.sim.terrain.boxes[:12]
        ]
        from ..render.characters import TEAM_RGB
        fighter_list = list(self.sim.fighters.values())
        gel_by_id = {}
        gels = []
        for f in fighter_list:
            if not f.rig.visible or f.rig.shatter > 0.85 or f.kit.kit == "queen":
                continue                                  # (25) the gold Dragon is not a glowing gel
            px, py, pz = f.rig.position
            h_top = py + 1.68 * f.rig.scale
            g_entry = ((px, py + 0.12, pz), (px, h_top, pz), TEAM_RGB[f.rig.side])
            gel_by_id[id(f)] = g_entry
            gels.append(g_entry)
        emitters = _collect_combat_emitters(self.sim.engine, self.vfx)
        a.set_sdf_scene(boxes=boxes, flash=self.flash, gels=gels, emitters=emitters)
        self.combat.apply_frame(view_pos, t, self.flash, gels=gels, emitters=emitters)

        # Upload physical arena light fixtures (streetlamps, hanging lanterns, fire braziers) + shadows
        max_ar_l = q.max_arena_lights if q is not None else 14
        max_ch_l = q.max_char_lights if q is not None else 6
        al_pos, al_col = getattr(self, "_frame_arena_lights", None) or get_arena_lights(self.env, self.sim.state.arena, t)
        pt_rig = getattr(a, "pt_shadows", None)
        casters = []
        for f in fighter_list:
            form = max(0.0, min(1.0, 1.0 - f.rig.shatter))
            if not f.rig.visible or form <= 0.01:
                continue
            px, py, pz = f.rig.position
            c_alpha = form * form * (3.0 - 2.0 * form)
            h_top = py + 0.12 + 1.60 * f.rig.scale * (form ** 1.25)
            casters.append(((px, py + 0.08, pz), (px, h_top, pz), c_alpha))

        def _cap_lights(pos_list, col_list, limit):
            if len(pos_list) <= limit:
                return pos_list, col_list
            if limit <= 4 or not fighter_list:
                return pos_list[:limit], col_list[:limit]
            mid_x = sum(f.rig.position[0] for f in fighter_list) / len(fighter_list)
            mid_z = sum(f.rig.position[2] for f in fighter_list) / len(fighter_list)
            rest = sorted(
                range(4, len(pos_list)),
                key=lambda idx: (pos_list[idx][0] - mid_x) ** 2 + (pos_list[idx][2] - mid_z) ** 2,
            )[: limit - 4]
            keep = [0, 1, 2, 3, *rest]
            return [pos_list[idx] for idx in keep], [col_list[idx] for idx in keep]

        ar_pos, ar_col = _cap_lights(al_pos, al_col, max_ar_l)
        if getattr(a, "arena_pbr", None) is not None and a.arena_pbr.valid:
            a.arena_pbr.set_int("u_quality", q_tier)
            a.arena_pbr.set_int("u_casterCount", len(casters))
            for ci, (cb, ct, ca) in enumerate(casters[:2]):
                a.arena_pbr.set_vec(f"u_casterBase[{ci}]", cb)
                a.arena_pbr.set_vec(f"u_casterTop[{ci}]", ct)
                a.arena_pbr.set_float(f"u_casterAlpha[{ci}]", ca)
            a.arena_pbr.set_int("u_arenaLightCount", len(ar_pos))
            if ar_pos:
                a.arena_pbr.set_vec4_array("u_arenaLightPos", ar_pos, 14)
                a.arena_pbr.set_vec4_array("u_arenaLightCol", ar_col, 14)
            if pt_rig is not None:
                pt_rig.apply(a.arena_pbr)
        char_pos, char_col = _cap_lights(al_pos, al_col, max_ch_l)
        for prog in self.combat.lit_programs:
            prog.set_int("u_quality", q_tier)
            prog.set_int("u_arenaLightCount", len(char_pos))
            if char_pos:
                prog.set_vec4_array("u_arenaLightPos", char_pos, 14)
                prog.set_vec4_array("u_arenaLightCol", char_col, 14)
            if pt_rig is not None:
                pt_rig.apply(prog)

        # Pass 1: Colossal outer-world backdrop rendered with extended far clip plane (depth cleared
        # afterwards? No — keep depth test against real distance so near arena sits cleanly in front!)
        backdrop_fade = self._intro_backdrop_fade()
        C.rlSetClipPlanes(0.20, 1600.0)
        rl.begin_mode_3d(self.camera.cam)
        a.capture_camera(view_pos)
        light.bind()
        if pt_rig is not None and pt_rig.count > 0:
            pt_rig.bind()
        if mood is not None and getattr(self, "backdrop_bundle", None) is not None:
            draw_colossal_backdrop(a, self.backdrop_bundle, mood, view_pos, t, fade=backdrop_fade)
        self.arena.draw_opaque(a, t=t)
        if getattr(self, "_lava_bubbles", None) is not None:
            cp, ct = self.camera.cam.position, self.camera.cam.target
            cam_fwd = norm((ct.x - cp.x, ct.y - cp.y, ct.z - cp.z))
            self._lava_bubbles.draw(view_pos, t=t, hdr_mode=bool(getattr(a, "hdr_mode", False)), cam_fwd=cam_fwd)
        if getattr(self, "lights_model", None) is not None:
            draw_arena_lights_model(a, self.lights_model, depth_only=False)
        xmas = self._christmas_decor()
        if xmas is not None:
            christmas.draw_opaque(a, xmas, t, snow=0.42, snow_after=1.0)
        self.skill.draw_opaque(self.sim.engine, self.sim.terrain)
        self.skill.draw_pickups(self.sim.state, t, terrain=self.sim.terrain)
        for f in fighter_list:
            if f is self.sim.local and self.camera.first_person:
                continue                                  # first person: don't render our own head (21.1)
            opp = next((o for o in fighter_list if o is not f), None)
            f.rig.draw(opp_gel=gel_by_id.get(id(opp)) if opp is not None else None)
        self._draw_intro_pieces(a)
        # Draw 3D sky dome AFTER all opaque geometry at z=0.999999 so Hardware Early-Z skips ~65% of pixels!
        if has_cinematic_sky:
            draw_cinematic_sky(a, mood, t, in_3d=True)
        if not getattr(self.arena, "replaces_outer_water", False):
            draw_water(a, t, fade_center=(0.0, 0.0), fade=WATER_FADE)
        rl.rl_disable_depth_mask()
        self.arena.draw_transparent(a, self.sim.state, water=self.water, t=t)
        if getattr(self, "lights_model", None) is not None:
            draw_arena_lights_flames(a, self.lights_model, view_pos, t=t)
        if self.env is Env.SKY and self.sim.state.arena is Arena.IMPERIAL_PALACE:
            draw_sky_pillar_beams(a, t, fade=backdrop_fade)
        self.skill.draw_transparent(self.sim.engine, self.sim.state, list(self.sim.fighters.values()), t)
        rl.rl_disable_depth_mask()
        if ar_pos:
            draw_arena_light_halos(self.camera.cam, a.puff_tex, ar_pos, ar_col, fade=backdrop_fade)
        if xmas is not None:
            christmas.draw_halos(a, self.camera.cam, xmas, t, fade=backdrop_fade)
            rl.rl_disable_depth_mask()
        if getattr(self, "motes", None) is not None and mood is not None:
            self.motes.draw(self.camera.cam, a.puff_tex, mood, ratio=(q.mote_ratio if q is not None else 1.0))
        self.vfx.draw_ghosts()
        self.vfx.set_bow_sigils(fighter_list)
        self.vfx.draw_world(self.camera.cam)
        rl.rl_disable_depth_mask()
        if self.env is Env.SEA and mood is not None:
            # Draw pure-optical additive rain AFTER smoke/fire/VFX and feed active explosion/fire flash
            # into rain lighting so drops refract warm firelight over flames instead of cutting dark bars!
            rain_lpos = list(ar_pos[:6])
            rain_lcol = list(ar_col[:6])
            if self.flash is not None and getattr(self.flash, "intensity", 0.0) > 0.05:
                fpos, fcol, fint = self.flash.pos, self.flash.color, self.flash.intensity
                rain_lpos.append((fpos[0], fpos[1], fpos[2], 9.0))
                rain_lcol.append((fcol[0], fcol[1], fcol[2], min(2.2, fint * 0.14)))
            for ep, ec in emitters[:2]:
                if len(rain_lpos) < 8:
                    rain_lpos.append((ep[0], ep[1], ep[2], 5.5))
                    rain_lcol.append((ec[0], ec[1], ec[2], min(1.8, ec[3])))
            rl.rl_disable_depth_mask()
            draw_sea_combat_rain(
                a, self.camera.cam, mood, t,
                lights_pos=rain_lpos, lights_col=rain_lcol,
                arena_splash_mesh=getattr(self, "_arena_rain_splashes", None),
                quality_tier=q_tier, lightning=lightning, fade=1.0,
            )
        elif self.env is Env.SKY and mood is not None:
            snow_lpos = list(ar_pos[:6])
            snow_lcol = list(ar_col[:6])
            if self.flash is not None and getattr(self.flash, "intensity", 0.0) > 0.05:
                fpos, fcol, fint = self.flash.pos, self.flash.color, self.flash.intensity
                snow_lpos.append((fpos[0], fpos[1], fpos[2], 9.0))
                snow_lcol.append((fcol[0], fcol[1], fcol[2], min(2.2, fint * 0.14)))
            for ep, ec in emitters[:2]:
                if len(snow_lpos) < 8:
                    snow_lpos.append((ep[0], ep[1], ep[2], 5.5))
                    snow_lcol.append((ec[0], ec[1], ec[2], min(1.8, ec[3])))
            rl.rl_disable_depth_mask()
            draw_sky_combat_snow(
                a, self.camera.cam, mood, t,
                lights_pos=snow_lpos, lights_col=snow_lcol,
                quality_tier=q_tier, hdr_mode=bool(getattr(a, "hdr_mode", False)), fade=1.0,
            )
        emblem_form = self._back_emblem_progress()
        if emblem_form > 0.005 and getattr(self, "back_emblems", None) is not None:
            visible_fighters = {
                s: f for s, f in self.sim.fighters.items()
                if not (f is self.sim.local and self.camera.first_person)
            }
            emblem_flash = back_emblem_flash(self.driver.phase, self._fight_t, self._intro_skip)
            self.back_emblems.draw(
                self.sim.state, visible_fighters, t, emblem_form, view_pos=view_pos, flash=emblem_flash,
                piece_style=getattr(self.app.assets, "piece_style", "text"),
                quality_tier=q_tier, hdr_mode=bool(getattr(a, "hdr_mode", False)),
            )
        if self.show_hitboxes:
            self._draw_hitboxes()
        rl.rl_enable_depth_mask()
        rl.end_blend_mode()
        rl.end_mode_3d()
        C.rlSetClipPlanes(0.05, 1000.0)

    def _draw_hitboxes(self) -> None:
        for f in self.sim.fighters.values():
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
        d = self.driver
        from ..music import TrackMetadata, bgm
        now_playing = bgm.current_metadata()
        if now_playing is None:
            now_playing = TrackMetadata(key="combat", path=None)  # graceful placeholder if audio device unavailable
        overlay = {"phase": d.phase, "countdown": d.countdown, "phase_t": self._count_t(), "banner_t": d.phase_t,
                   "waiting": d.waiting, "waiting_text": d.waiting_text,
                   "verdict": d.verdict, "reason": d.verdict_reason, "networked": d.networked,
                   "forfeited": d.forfeited, "fight_t": self._fight_t, "emblems": self._overhead_emblems(),
                   "intro_skip": self._intro_skip, "letterbox": self._letterbox_t,
                   "piece_style": getattr(self.app.assets, "piece_style", "text"),
                   "quality_tier": int(getattr(self.app.assets, "quality_tier", 2)),
                   "now_playing": now_playing}
        me = self.sim.local
        cmax = data.BOW_ULT_CHARGE if me.ult_left > 0.0 else CHARGE_MAX
        foe = self.sim.remote
        on_tgt = (d.phase == "fight" and foe.state != State.DEATH
                  and crosshair_hits_target(self.camera, foe.rig.hurt_spheres()))
        ult = self.sim.state.ult
        ult_ready = bool(ult.ready and ult.active <= 0.0)
        lock_pos = None
        if self.camera.locked and d.phase == "fight" and foe.state != State.DEATH:
            vp = foe.visual_position
            lock_pos = (vp[0], vp[1] + 1.15 * foe.rig.scale, vp[2])
        from ..core.inputs import DEFAULT_INPUTS
        binds = getattr(self.app, "inputs", DEFAULT_INPUTS)
        overlay.update(charge=min(1.0, me.charge / max(1e-3, cmax)) if me.state == State.AIM else 0.0,
                       aiming=me.state == State.AIM, on_target=on_tgt,
                       targeting=me.state == State.ULT_TARGET, target_left=me.timer,
                       basic_key=binds.label("combat_basic"),
                       stun=me.stun_t if me.state == State.STUN else 0.0, burn=me.burn_t, buff=me.buff_t,
                       ult_ready=ult_ready, ult_ready_t=self._ult_ready_t,
                       camera=self.camera.cam, lock_pos=lock_pos)
        if self._pause_t < 0.92:
            self.hud.draw(self.sim.state, self.app.time, overlay)
        w, h = rl.get_screen_width(), rl.get_screen_height()
        sc = ui_scale()
        if not self.capture_mouse and d.phase not in ("result", "done") and self.overlay is None:
            text(self.app.font, "CLICK TO RESUME AIMING" +
                 ("   ·   ESC FOR MENU" if self.mode == "sandbox" else ""),
                 w / 2, h * 0.58, 15 * sc, UIC(config.CYAN_ACCENT), spacing=2, align="center")
        if self.show_help and d.phase not in ("result", "done") and self.overlay is None:
            help_a, _, _, _, _ = self.hud.intro_timings(d.phase, self._count_t(), self._intro_skip, 0)
            if help_a > 0.01:
                mv = f"{binds.label('combat_forward')}{binds.label('combat_left')}{binds.label('combat_back')}{binds.label('combat_right')}"
                lk = f"{binds.label('combat_lock')}/{binds.label('combat_lock_alt')}"
                lines = [f"{mv} move  ·  {binds.label('combat_jump')} jump  ·  {binds.label('combat_dash')} dash  ·  {lk} lock-on  ·  ESC menu"]
                if self.mode == "sandbox":
                    lines.append("1/2 dmg  ·  3/4 heal  ·  U ult  ·  O orb  ·  T -30s")
                    lines.append(f"B sparring  ·  C parry  ·  G hitboxes  ·  {binds.label('sys_help')} hide")
                for i, line in enumerate(lines):
                    text(self.app.font, line, w / 2, h - (38 - i * 12) * sc, 8 * sc,
                         UIC(config.TEXT_FAINT, help_a), spacing=1, align="center")

        if self._pause_t > 0.01:
            self._draw_overlay(self.app.font, w, h, sc)

