"""RULES screen (Layout B: Left Sidebar + Visual Deck).

Five concise visual chapters covering Arenas (with a live revolving 3D arena
renderer), Xiangqi vs Chaos rulesets, Battlefields (Sea / Sky / Lava),
Remote Play (LAN & Direct IP), and Basics & Controls.
"""

from __future__ import annotations

import math
from typing import Optional

import pyray as rl
from raylib import rl as _C

from .. import config
from ..battle.arena_view import HALF, SPOT_HEIGHT, ArenaView, unload_env_arena_resources
from ..battle.backdrop_world import (
    draw_arena_lights_model,
    draw_cinematic_sky,
    draw_colossal_backdrop,
    load_arena_lights_model,
    load_backdrop_bundle,
)
from ..core.tween import damp
from ..game import Board, Kind, Piece, Side, rules as game_rules
from ..game.arena import Arena, select_arena
from ..game.pieces import GLYPHS
from ..render import layout
from ..render.atmosphere import get_arena_lights, get_atmosphere
from ..render.atmosphere import get_board_atmosphere
from ..render.environment import Env
from ..render.rain import draw_sea_board_rain, sea_lightning_state
from ..render.snow import draw_sky_board_snow
from ..render.world import OrbitCamera, draw_void, draw_water, shadow_pass
from ..ui.miniboard import ARENA_TINT, board_height, draw_mini_board, pick_square
from ..ui.widgets import (
    get_display_font,
    INLAY_BRASS,
    C,
    TextButton,
    _ui_sfx,
    blit_preview_rt,
    bold_glow_text,
    bold_text,
    draw_aero_panel,
    draw_piece_disc_badge,
    draw_submenu_sidebar_frame,
    draw_submenu_tab,
    fit_size,
    glow_line,
    glow_text,
    layout_submenu_back_button,
    measure,
    panel_roundness,
    submenu_frame_layout,
    submenu_sidebar_tab_rects,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene

EMPTY = "9/9/9/9/9/9/9/9/9/9 r"

ARENA_LIST = (Arena.IMPERIAL_PALACE, Arena.RIVERSIDE, Arena.BATTLE_SCARRED_LAND)
ENV_LIST = (Env.SEA, Env.SKY, Env.LAVA)

ARENA_DESC = {
    Arena.IMPERIAL_PALACE: (
        "Files d-f  |  Ranks 0-2 & 7-9",
        "Grand palace hall with raised dais steps, climbable pillars, and enclosed walls.",
    ),
    Arena.RIVERSIDE: (
        "River Banks  |  Ranks 3-6",
        "Sculpted waterway, bridges, and piers. Turns into molten lava channels in Lava.",
    ),
    Arena.BATTLE_SCARRED_LAND: (
        "Outer Flanks & Wings",
        "Open 32m war-torn plateau with rocky ridges and volcanic craters in Lava.",
    ),
}

ENV_ACCENT = {
    Env.SEA: config.CYAN_ACCENT,
    Env.SKY: (185, 224, 255, 255),
    Env.LAVA: (255, 118, 42, 255),
}


def _board(*pieces) -> Board:
    b = Board.from_fen(EMPTY)
    for x, y, ch in pieces:
        b.set(x, y, Piece.from_fen(ch))
    return b


class ArenaOrbitPreview:
    """Renders any live 3D ArenaView with a slowly revolving camera into an offscreen RenderTexture."""

    def __init__(self) -> None:
        self.key: tuple[Arena, Env] | None = None
        self._views: dict[tuple[Arena, Env], ArenaView] = {}
        self.arena_view: Optional[ArenaView] = None
        self.backdrop = None
        self.lights_model = None
        self.mood = None
        self.rt: Optional[rl.RenderTexture2D] = None
        self.rt_size = (0, 0)
        self.yaw = 0.55
        self.pitch = 0.44
        self.dist = 25.5
        self.dragging = False
        self.cam = rl.Camera3D(
            rl.Vector3(0.0, 12.0, 22.0),
            rl.Vector3(0.0, 1.8, 0.0),
            rl.Vector3(0.0, 1.0, 0.0),
            44.0,
            rl.CAMERA_PERSPECTIVE,
        )

    def ensure(self, arena: Arena, env: Env, assets, fonts) -> None:
        want = (arena, env)
        if self.key == want and self.arena_view is not None:
            return
        self.key = want
        av = self._views.get(want)
        if av is None:
            av = ArenaView(assets, fonts, arena.title, Side.RED, ("帥", "將"), env=env, arena=arena)
            self._views[want] = av
        self.arena_view = av
        self.mood = get_atmosphere(env, arena)
        self.backdrop = load_backdrop_bundle(assets, arena, env=env)
        self.lights_model = load_arena_lights_model(assets, env, arena)

    def update(self, dt: float, vp_rect: rl.Rectangle, mouse) -> None:
        if rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT) and rl.check_collision_point_rec(mouse, vp_rect):
            self.dragging = True
        if not rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT):
            self.dragging = False
        if self.dragging:
            md = rl.get_mouse_delta()
            self.yaw -= md.x * 0.0075
            self.pitch = max(0.20, min(1.05, self.pitch + md.y * 0.0055))
        else:
            self.yaw = (self.yaw + dt * 0.19) % math.tau

    def _ensure_rt(self, w: int, h: int, ss: float = 2.0) -> rl.RenderTexture2D:
        rw = max(128, min(2048, int(round(max(128, int(w)) * ss))))
        rh = max(128, min(2048, int(round(max(128, int(h)) * ss))))
        if self.rt is None or self.rt_size != (rw, rh):
            if self.rt is not None:
                rl.unload_render_texture(self.rt)
            self.rt = rl.load_render_texture(rw, rh)
            rl.set_texture_filter(self.rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self.rt.texture, rl.TEXTURE_WRAP_CLAMP)
            self.rt_size = (rw, rh)
        return self.rt

    def render(self, assets, t: float, w: int, h: int, force_ss: float | None = None) -> None:
        if self.arena_view is None or self.key is None:
            return
        arena, env = self.key
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        ss = force_ss if force_ss is not None else (0.75, 0.90, 1.0, 1.25)[tier]
        rt = self._ensure_rt(w, h, ss=ss)
        rw, rh = self.rt_size

        prev_env = assets.env
        prev_hdr = getattr(assets, "hdr_mode", False)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        ty = 1.6
        px = math.sin(self.yaw) * self.dist * cp
        py = ty + self.dist * sp
        pz = math.cos(self.yaw) * self.dist * cp
        self.cam.position = rl.Vector3(px, py, pz)
        self.cam.target = rl.Vector3(0.0, ty, 0.0)
        view_pos = (px, py, pz)

        assets.set_env(env)
        assets.hdr_mode = False
        assets.set_calm_rects([(-18.5, 18.5, -18.5, 18.5)] if getattr(self.arena_view, "custom_model", None) is not None
                              else [(-HALF, HALF, -HALF, HALF)])
        if self.mood is not None:
            assets.light.set_directional_sun(self.mood, 0.0, 0.0, ortho_half=28.0)
        else:
            assets.light.set_center(0.0, 0.0, SPOT_HEIGHT)

        shadow_pass(assets, [self.arena_view])

        rl.begin_texture_mode(rt)
        rl.clear_background(rl.Color(*config.VOID_BG))

        assets.camera = self.cam
        rl.begin_mode_3d(self.cam)
        assets.capture_camera(view_pos)
        rl.end_mode_3d()

        has_sky = self.mood is not None and getattr(assets, "cinematic_sky", None) is not None and assets.cinematic_sky.valid
        if not has_sky:
            draw_void(assets, t, size=(rw, rh))

        progs = [assets.wood, assets.water, assets.arena_water, assets.sky_clouds, assets.lava]
        if getattr(assets, "arena_pbr", None) is not None and assets.arena_pbr.valid:
            progs.append(assets.arena_pbr)
        for prog in progs:
            assets.light.apply(prog)
            prog.set_vec("u_viewPos", view_pos)
            prog.set_int("u_quality", tier)
            prog.set_int("u_hdrMode", 0)
        assets.water.set_float("u_rainStrength", 0.0)
        assets.water.set_float("u_lightning", 0.0)
        assets.arena_water.set_float("u_rainStrength", 0.0)
        assets.arena_water.set_float("u_lightning", 0.0)
        assets.wood.set_float("u_rainStrength", 0.0)
        assets.wood.set_float("u_snowStrength", 0.0)
        assets.wood.set_float("u_lightning", 0.0)
        q_preset = getattr(assets, "quality_preset", None)
        max_ar_l = min(14, q_preset.max_arena_lights) if q_preset is not None else 14
        if self.mood is not None and getattr(assets, "arena_pbr", None) is not None and assets.arena_pbr.valid:
            assets.arena_pbr.set_vec("u_fogColor", self.mood.fog_color)
            assets.arena_pbr.set_vec("u_fogSunColor", self.mood.fog_sun_color)
            assets.arena_pbr.set_vec(
                "u_fogParams",
                (self.mood.fog_density, self.mood.fog_height_falloff, self.mood.fog_base_y, self.mood.fog_max_opacity),
            )
            assets.arena_pbr.set_float("u_time", t)
            assets.arena_pbr.set_float("u_rainStrength", 0.0)
            assets.arena_pbr.set_float("u_snowStrength", 1.0 if env is Env.SKY else 0.0)
            assets.arena_pbr.set_float("u_lightning", 0.0)
            assets.arena_pbr.set_int("u_casterCount", 0)
            assets.arena_pbr.set_int("u_ptShadowCount", 0)
            al_pos, al_col = get_arena_lights(env, arena, t)
            al_pos, al_col = al_pos[:max_ar_l], al_col[:max_ar_l]
            assets.arena_pbr.set_int("u_arenaLightCount", len(al_pos))
            if al_pos:
                assets.arena_pbr.set_vec4_array("u_arenaLightPos", al_pos, 14)
                assets.arena_pbr.set_vec4_array("u_arenaLightCol", al_col, 14)
        assets.set_sdf_scene()

        _C.rlSetClipPlanes(0.25, 1600.0)
        rl.begin_mode_3d(self.cam)
        assets.capture_camera(view_pos)
        assets.light.bind()
        if self.backdrop is not None and self.mood is not None:
            draw_colossal_backdrop(assets, self.backdrop, self.mood, view_pos, t)
        self.arena_view.draw_opaque(assets, t=t)
        if self.lights_model is not None:
            draw_arena_lights_model(assets, self.lights_model, depth_only=False)
        if has_sky:
            draw_cinematic_sky(assets, self.mood, t, in_3d=True)
        if not getattr(self.arena_view, "replaces_outer_water", False):
            draw_water(assets, t, fade=(30.0, 48.0))
        rl.rl_disable_depth_mask()
        self.arena_view.draw_transparent(assets, t=t)
        rl.rl_enable_depth_mask()
        rl.end_blend_mode()
        rl.end_mode_3d()
        _C.rlSetClipPlanes(0.05, 1000.0)
        rl.end_texture_mode()

        # Restore backdrop environment, HDR flag & board light state cleanly
        assets.hdr_mode = prev_hdr
        assets.set_env(prev_env)
        assets.set_calm_rects([])
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)

    def _unload_arena(self) -> None:
        for av in self._views.values():
            av.unload()
        self._views.clear()
        self.arena_view = None
        self.backdrop = None
        self.lights_model = None
        self.mood = None
        self.key = None

    def unload(self) -> None:
        self._unload_arena()
        if self.rt is not None:
            rl.unload_render_texture(self.rt)
            self.rt = None
            self.rt_size = (0, 0)


class BattlefieldBackdropPreview:
    """Renders live animated SEA / SKY / LAVA backdrops directly into offscreen RenderTextures
    for the horizontal Rules -> Battlefields panes, respecting Graphics Quality & HDR settings."""

    def __init__(self) -> None:
        self.rts: dict[Env, rl.RenderTexture2D] = {}
        self.rt_sizes: dict[Env, tuple[int, int]] = {}
        self.cam = OrbitCamera(
            target=(layout.CENTER_X, -0.35, layout.CENTER_Z),
            yaw=0.25,
            pitch=0.62,
            dist=15.5,
            fovy=46.0,
        )

    def _ensure_rt(self, env: Env, w: int, h: int, scale: float) -> rl.RenderTexture2D:
        rw = max(160, min(1920, int(round(max(160, w) * scale))))
        rh = max(90, min(1080, int(round(max(90, h) * scale))))
        cur = self.rts.get(env)
        if cur is None or self.rt_sizes.get(env) != (rw, rh):
            if cur is not None:
                rl.unload_render_texture(cur)
            rt = rl.load_render_texture(rw, rh)
            rl.set_texture_filter(rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(rt.texture, rl.TEXTURE_WRAP_CLAMP)
            self.rts[env] = rt
            self.rt_sizes[env] = (rw, rh)
            return rt
        return cur

    def render_all(self, assets, t: float, w: int, h: int) -> None:
        if not getattr(assets, "ready", False) or w < 20 or h < 20:
            return
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        scale = (0.50, 0.65, 0.75, 0.85)[tier]
        prev_env = assets.env
        prev_hdr = getattr(assets, "hdr_mode", False)
        prev_rt = getattr(assets, "ray_tracing", False)

        self.cam.yaw = 0.25 + math.sin(t * 0.14) * 0.35
        self.cam.pitch = 0.56 + math.sin(t * 0.11) * 0.05
        self.cam.dist = 15.2
        self.cam.goal_yaw = self.cam.yaw
        self.cam.goal_pitch = self.cam.pitch
        self.cam.goal_dist = self.cam.dist
        self.cam.update(0.0)
        view_pos = self.cam.position

        assets.hdr_mode = False
        assets.set_calm_rects([])
        assets.light.set_center(layout.CENTER_X, layout.CENTER_Z)
        # Clear shared shadow map so floating menu-disc shadows do not project onto the clean battlefield panes
        shadow_pass(assets, [])

        for ev in ENV_LIST:
            rt = self._ensure_rt(ev, w, h, scale)
            rw, rh = self.rt_sizes[ev]
            assets.set_env(ev)
            surf_prog = assets.surface_prog[ev]
            assets.light.apply(surf_prog)
            surf_prog.set_vec("u_viewPos", view_pos)
            surf_prog.set_int("u_quality", min(tier, 2))
            surf_prog.set_int("u_hdrMode", 0)
            surf_prog.set_int("u_rayTracing", 0)
            if ev is Env.SEA:
                flash, _seed, _sid = sea_lightning_state(t)
                surf_prog.set_float("u_rainStrength", 0.85)
                surf_prog.set_float("u_lightning", flash * 0.35)
            else:
                flash = 0.0

            rl.begin_texture_mode(rt)
            rl.clear_background(rl.Color(*config.VOID_BG))
            draw_void(assets, t, size=(rw, rh))
            assets.camera = self.cam.cam
            rl.begin_mode_3d(self.cam.cam)
            assets.capture_camera(view_pos)
            draw_water(assets, t, fade=(34.0, 56.0))
            if ev is Env.SEA:
                draw_sea_board_rain(
                    assets, self.cam.cam, get_board_atmosphere(Env.SEA), t,
                    fade=1.0, quality_tier=tier, lightning=flash * 0.45,
                    is_backdrop=True, viewport_size=(rw, rh),
                )
            elif ev is Env.SKY:
                draw_sky_board_snow(
                    assets, self.cam.cam, get_board_atmosphere(Env.SKY), t,
                    fade=0.90, quality_tier=tier, hdr_mode=False,
                    is_backdrop=True, viewport_size=(rw, rh),
                )
            rl.end_mode_3d()
            rl.end_texture_mode()

        assets.hdr_mode = prev_hdr
        for ev in ENV_LIST:
            assets.surface_prog[ev].set_int("u_rayTracing", 1 if prev_rt else 0)
        assets.set_env(prev_env)

    def unload(self) -> None:
        for rt in self.rts.values():
            rl.unload_render_texture(rt)
        self.rts.clear()
        self.rt_sizes.clear()


class RulesScene(BackdropScene):
    TABS = (
        ("arenas", "ARENAS"),
        ("modes", "XIANGQI / CHAOS"),
        ("battlefields", "BATTLEFIELDS"),
        ("remote", "REMOTE PLAY"),
        ("controls", "CONTROLS"),
    )

    def __init__(self, app, page: int = 0) -> None:
        super().__init__(app)
        self.dim = 0.56
        self.tab = page % len(self.TABS)
        self.tab_hover = [0.0] * len(self.TABS)
        self.tab_hot = [False] * len(self.TABS)
        self.tab_rects = [rl.Rectangle(0, 0, 0, 0) for _ in self.TABS]

        self.arena_kind = Arena.IMPERIAL_PALACE
        self.arena_env = app.env
        self.hover_arena: Arena | None = None
        self._last_hover_arena: Arena | None = None
        self.arena_btn_hover: dict[Arena, float] = {ar: 0.0 for ar in ARENA_LIST}
        self._pointing_cursor = False
        self.preview = ArenaOrbitPreview()
        self.bf_preview = BattlefieldBackdropPreview()
        self.bf_hover: dict[Env, float] = {ev: 0.0 for ev in ENV_LIST}
        self._vp_rect = rl.Rectangle(0, 0, 400, 300)
        self._board_rect = rl.Rectangle(0, 0, 200, 220)
        self._arena_btn_rects: list[tuple[rl.Rectangle, Arena]] = []
        self._env_pill_rects: list[tuple[rl.Rectangle, Env]] = []
        self._bf_card_rects: list[tuple[rl.Rectangle, Env]] = []
        self._duel_board = _board((4, 1, "K"), (4, 8, "k"))

        self.back_btn = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=165)
        self._pre_arenas: frozenset[tuple[str, str]] = frozenset()
        self._pre_backdrops: frozenset = frozenset()
        self._pre_lights: frozenset[tuple[str, str]] = frozenset()
        self._preview_envs: list[str] = []
        self._queued_other_envs: bool = False

    def _arena_preloaded(self, arena: Arena, env: Env) -> bool:
        slug = "scarred_land" if arena is Arena.BATTLE_SCARRED_LAND else arena.value
        return (slug, env.value) in getattr(self.app.assets, "_arena_bundles", {})

    def _shatter_active(self) -> bool:
        sh = getattr(self.app, "shatter", None)
        return bool(sh is not None and sh.active)

    def _queue_other_envs_if_ready(self) -> None:
        if self._queued_other_envs or self._shatter_active():
            return
        self._queued_other_envs = True
        cur_slug = "scarred_land" if self.arena_kind is Arena.BATTLE_SCARRED_LAND else self.arena_kind.value
        self._preview_envs = [ev.value for ev in ENV_LIST if ev is not self.app.env]
        if hasattr(self.app, "queue_env_preload"):
            for ev in ENV_LIST:
                if ev is not self.app.env:
                    self.app.queue_env_preload(ev, priority_slug=cur_slug, silent=True)

    def enter(self) -> None:
        super().enter()
        assets = self.app.assets
        self._pre_arenas = frozenset(getattr(assets, "_arena_bundles", {}).keys())
        self._pre_backdrops = frozenset(getattr(assets, "_backdrop_bundles", {}).keys())
        self._pre_lights = frozenset(getattr(assets, "_arena_light_models", {}).keys())
        self._queued_other_envs = False
        if hasattr(self.app, "start_background_preload") and getattr(self.app, "preloader", None) is None:
            self.app.start_background_preload()
        # Never block the shatter transition with synchronous GLB loads or background thread contention!
        self._queue_other_envs_if_ready()
        if self.tab == 0 and (not self._shatter_active() or self._arena_preloaded(self.arena_kind, self.arena_env)):
            self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)

    def exit(self) -> None:
        super().exit()
        if self._pointing_cursor:
            rl.set_mouse_cursor(rl.MOUSE_CURSOR_DEFAULT)
            self._pointing_cursor = False
        self.preview.unload()
        self.bf_preview.unload()
        # Release preview-only non-active environments cleanly so we don't keep extra VRAM during matches.
        active_env = self.app.env.value
        preloader = getattr(self.app, "preloader", None)
        for ev_val in self._preview_envs:
            if ev_val == active_env:
                continue
            if preloader is not None and hasattr(preloader, "cancel_env"):
                preloader.cancel_env(ev_val)
            unload_env_arena_resources(
                self.app.assets,
                ev_val,
                keep_arena_keys=self._pre_arenas,
                keep_backdrop_keys=self._pre_backdrops,
                keep_light_keys=self._pre_lights,
            )
        self._preview_envs = []

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        _ui_sfx("menu_boom")
        self.back()
        return True

    def _layout_metrics(self):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        side_rect, stage_rect, _pad, _gap = submenu_frame_layout(w, h, sc)
        return w, h, sc, side_rect, stage_rect

    def _compute_arena_rects(self, stage: rl.Rectangle, sc: float):
        gap = max(10.0, 12.0 * sc)
        left_w = max(230.0, min(470.0 * sc, stage.width * 0.37))
        left_panel = rl.Rectangle(stage.x, stage.y, left_w, stage.height)
        vp = rl.Rectangle(stage.x + left_w + gap, stage.y, max(140.0, stage.width - left_w - gap), stage.height)

        # Give the 9x10 capture-zone chessboard maximum room above the 3 bold arena selectors
        top_pad = 58.0 * sc
        btns_h = 3 * (44.0 * sc) + 2 * (7.0 * sc) + 20.0 * sc
        avail_h = max(120.0, stage.height - top_pad - btns_h)
        bw = min(left_w - 20.0 * sc, avail_h / board_height(1.0))
        bh = board_height(bw)
        bx = left_panel.x + (left_panel.width - bw) * 0.5
        by = left_panel.y + top_pad + max(0.0, (avail_h - bh) * 0.42)
        board_rect = rl.Rectangle(bx, by, bw, bh)
        return left_panel, board_rect, vp

    def prepare_world(self) -> None:
        shattering = self._shatter_active()
        if not shattering:
            self._queue_other_envs_if_ready()
        if self.tab == 0:
            _, _, sc, _, stage = self._layout_metrics()
            _, _, vp = self._compute_arena_rects(stage, sc)
            if shattering:
                # Render the 3D arena preview once at 1.0x if already preloaded, then reuse the cached
                # RT across the shatter burst instead of running a 2048px shadow+arena pass every frame.
                if self.preview.rt is None and self._arena_preloaded(self.arena_kind, self.arena_env):
                    self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
                    self.preview.render(self.app.assets, self.app.time, int(vp.width), int(vp.height), force_ss=1.0)
            else:
                self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
                self.preview.render(self.app.assets, self.app.time, int(vp.width), int(vp.height))
        elif self.tab == 2 and not shattering:
            _, _, sc, _, stage = self._layout_metrics()
            gap = 10.0 * sc
            row_h = max(90.0, (stage.height - gap * 2.0) / 3.0)
            self.bf_preview.render_all(self.app.assets, self.app.time, int(stage.width), int(row_h))
        # Render backdrop shadow pass AFTER the offscreen preview so the shared shadow map stays valid for draw_world()
        super().prepare_world()

    def update(self, dt: float) -> None:
        super().update(dt)
        w, h, sc, side, stage = self._layout_metrics()
        layout_submenu_back_button(self.back_btn, side, sc)
        self.tab_rects = submenu_sidebar_tab_rects(side, len(self.TABS), sc)

        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()

        for i, r in enumerate(self.tab_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.tab_hot[i]:
                _ui_sfx("ui_hover")
            self.tab_hot[i] = hot
            self.tab_hover[i] = damp(self.tab_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                if self.tab != i:
                    _ui_sfx("ui_click")
                    self.tab = i
                    if self.tab == 0:
                        self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)

        if rl.is_key_pressed(rl.KEY_DOWN):
            _ui_sfx("ui_click")
            self.tab = (self.tab + 1) % len(self.TABS)
            if self.tab == 0:
                self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
        elif rl.is_key_pressed(rl.KEY_UP):
            _ui_sfx("ui_click")
            self.tab = (self.tab - 1) % len(self.TABS)
            if self.tab == 0:
                self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)

        want_hand = False
        if self.tab == 0:
            _, board_rect, vp = self._compute_arena_rects(stage, sc)
            self._board_rect = board_rect
            self._vp_rect = vp

            # Hover detection across both the 9x10 capture-zone board and the 3 arena buttons
            sq_hover = pick_square(board_rect, mouse)
            board_hover_ar = select_arena(*sq_hover) if sq_hover is not None else None
            btn_hover_ar: Arena | None = None
            for r, ar in self._arena_btn_rects:
                is_hot = rl.check_collision_point_rec(mouse, r)
                if is_hot:
                    btn_hover_ar = ar
                self.arena_btn_hover[ar] = damp(self.arena_btn_hover.get(ar, 0.0), 1.0 if is_hot else 0.0, 14.0, dt)
            self.hover_arena = board_hover_ar or btn_hover_ar
            if self.hover_arena is not None and self.hover_arena is not self._last_hover_arena:
                _ui_sfx("ui_hover")
            self._last_hover_arena = self.hover_arena

            env_hover = any(rl.check_collision_point_rec(mouse, r) for r, _ev in self._env_pill_rects)
            want_hand = self.hover_arena is not None or env_hover

            # Check env pill clicks BEFORE orbit drag so clicking SEA/SKY/LAVA doesn't drag the camera
            pill_clicked = False
            for r, ev in self._env_pill_rects:
                if clicked and rl.check_collision_point_rec(mouse, r):
                    _ui_sfx("ui_click")
                    self.arena_env = ev
                    self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
                    pill_clicked = True
                    break
            if not pill_clicked:
                self.preview.update(dt, vp, mouse)
            if clicked:
                if board_hover_ar is not None and board_hover_ar is not self.arena_kind:
                    _ui_sfx("ui_click")
                    self.arena_kind = board_hover_ar
                    self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
                elif btn_hover_ar is not None and btn_hover_ar is not self.arena_kind:
                    _ui_sfx("ui_click")
                    self.arena_kind = btn_hover_ar
                    self.preview.ensure(self.arena_kind, self.arena_env, self.app.assets, self.app.fonts)
        elif self.tab == 2:
            self.hover_arena = None
            self._last_hover_arena = None
            want_hand = False
            for r, ev in self._bf_card_rects:
                is_hot = rl.check_collision_point_rec(mouse, r)
                if is_hot:
                    want_hand = True
                self.bf_hover[ev] = damp(self.bf_hover.get(ev, 0.0), 1.0 if is_hot else 0.0, 14.0, dt)
            if clicked:
                for r, ev in self._bf_card_rects:
                    if rl.check_collision_point_rec(mouse, r) and ev is not self.app.env:
                        _ui_sfx("ui_click")
                        self.app.set_env(ev)
                        break
        else:
            self.hover_arena = None
            self._last_hover_arena = None

        if want_hand != self._pointing_cursor:
            rl.set_mouse_cursor(rl.MOUSE_CURSOR_POINTING_HAND if want_hand else rl.MOUSE_CURSOR_DEFAULT)
            self._pointing_cursor = want_hand

        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        w, h, sc, side, stage = self._layout_metrics()
        f = self.app.font  # the UI font for all English UI (NotoSans strictly for (?) tooltips)

        # Left vertical sidebar (shared widget across Licenses, Settings, Rules & Fighters)
        draw_submenu_sidebar_frame(side, "RULES", sc, glow_accent=config.RED_ACCENT)

        for i, (_key, label) in enumerate(self.TABS):
            draw_submenu_tab(f, self.tab_rects[i], label, i == self.tab, self.tab_hover[i], sc)

        self.back_btn.draw(f)

        tab_key = self.TABS[self.tab][0]
        if tab_key == "arenas":
            self._draw_arenas_tab(stage, sc, f, f)
        elif tab_key == "modes":
            self._draw_modes_tab(stage, sc, f, f)
        elif tab_key == "battlefields":
            self._draw_battlefields_tab(stage, sc, f, f)
        elif tab_key == "remote":
            self._draw_remote_tab(stage, sc, f, f)
        else:
            self._draw_controls_tab(stage, sc, f, f)

    # -- Tab 0: Live Revolving 3D Arenas ------------------------------------
    def _draw_arenas_tab(self, stage: rl.Rectangle, sc: float, hf, bf) -> None:
        left_panel, board_rect, vp = self._compute_arena_rects(stage, sc)

        # Left panel: interactive 9x10 arena zone map
        df = get_display_font()
        draw_aero_panel(left_panel, alpha=0.88, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)
        cz_sz = fit_size(df, "CAPTURE ZONES", 24 * sc, left_panel.width - 20 * sc, 1.5)
        bold_text(df, "CAPTURE ZONES", left_panel.x + left_panel.width * 0.5, left_panel.y + 10 * sc,
                  cz_sz, C(config.GOLD), spacing=1.5, align="center", shadow=True)
        hint_str = "CLICK A ZONE TO PREVIEW"
        hint_sz = fit_size(bf, hint_str, 13.0 * sc, left_panel.width - 20 * sc, 0.9)
        text(bf, hint_str, left_panel.x + left_panel.width * 0.5, left_panel.y + 38 * sc,
             hint_sz, C(config.CYAN_ACCENT, 0.92), spacing=0.9, align="center", shadow=False)
        draw_mini_board(self.app.font, board_rect, None, arena_map=True,
                        highlight_arena=self.arena_kind, hover_arena=self.hover_arena)

        self._arena_btn_rects = []
        btn_h = 44 * sc
        btn_gap = 7 * sc
        btn_stack_h = len(ARENA_LIST) * btn_h + (len(ARENA_LIST) - 1) * btn_gap
        btn_y = max(board_rect.y + board_rect.height + 10 * sc, left_panel.y + left_panel.height - btn_stack_h - 12 * sc)
        btn_w = left_panel.width - 20 * sc
        bx = left_panel.x + 10 * sc
        for i, ar in enumerate(ARENA_LIST):
            r = rl.Rectangle(bx, btn_y + i * (btn_h + btn_gap), btn_w, btn_h)
            self._arena_btn_rects.append((r, ar))
            active = ar is self.arena_kind
            hov = max(self.arena_btn_hover.get(ar, 0.0), 0.75 if self.hover_arena is ar else 0.0)
            tint = ARENA_TINT[ar]
            draw_aero_panel(r, alpha=0.95 if active else (0.64 + 0.28 * hov), accent=tint,
                            tint="aqua" if (active or hov > 0.25) else "wood",
                            radius_px=8.0 * sc, glow=0.85 if active else 0.55 * hov)
            # Color-coded zone swatch on left so each button visually ties to its board zone
            sw_s = max(11.0, 14.0 * sc)
            sw_r = rl.Rectangle(r.x + 12.0 * sc, r.y + (r.height - sw_s) * 0.5, sw_s, sw_s)
            rl.draw_rectangle_rounded(sw_r, 0.30, 4, C(tint, 0.92 if (active or hov > 0.2) else 0.65))
            rl.draw_rectangle_rounded_lines_ex(sw_r, 0.30, 4, 1.0, C((255, 255, 255), 0.55 if active else 0.25))
            # Title centered between swatch and right indicator
            inner_x = sw_r.x + sw_r.width + 10.0 * sc
            inner_w = max(60.0, (r.x + r.width - 26.0 * sc) - inner_x)
            sz = fit_size(hf, ar.title, 16.0 * sc, inner_w, 0.95)
            tm = measure(hf, ar.title, sz, 0.95)
            text(hf, ar.title, inner_x, r.y + (r.height - tm.y) * 0.50, sz,
                 C(tint if active else (config.TEXT if hov > 0.2 else config.TEXT_DIM)),
                 spacing=0.95, shadow=False)
            # Subtle clickable chevron on right
            ch_col = C(tint if active else (config.TEXT if hov > 0.2 else config.TEXT_DIM), 0.95 if (active or hov > 0.2) else 0.45)
            ch_sz = max(12.0, 14.5 * sc)
            ch_m = measure(hf, ">", ch_sz, 0.5)
            text(hf, ">", r.x + r.width - 12.0 * sc, r.y + (r.height - ch_m.y) * 0.50, ch_sz,
                 ch_col, spacing=0.5, shadow=False, align="right")

        # Right viewport: live revolving 3D RenderTexture (supersampled + optional FXAA + rounded clip)
        vp_rad = 12.0 * sc
        if self.preview.rt is not None:
            blit_preview_rt(self.preview.rt, self.preview.rt_size, vp, self.app, radius_px=vp_rad)
        rl.draw_rectangle_rounded_lines_ex(vp, panel_roundness(vp, vp_rad), 12, 1.5, C(INLAY_BRASS, 0.72))

        # Top-right SEA / SKY / LAVA switcher pills (computed first so left plate never overlaps)
        pill_w = 88 * sc
        pill_h = 38 * sc
        pill_gap = 6 * sc
        bar_w = len(ENV_LIST) * pill_w + (len(ENV_LIST) - 1) * pill_gap + 14 * sc
        bar_r = rl.Rectangle(vp.x + vp.width - bar_w - 12 * sc, vp.y + 12 * sc, bar_w, pill_h + 12 * sc)
        draw_aero_panel(bar_r, alpha=0.88, accent=INLAY_BRASS, tint="aqua", radius_px=9.0 * sc)
        self._env_pill_rects = []
        for idx, ev in enumerate(ENV_LIST):
            pr = rl.Rectangle(bar_r.x + 7 * sc + idx * (pill_w + pill_gap), bar_r.y + 6 * sc, pill_w, pill_h)
            self._env_pill_rects.append((pr, ev))
            act = ev is self.arena_env
            ecol = ENV_ACCENT[ev]
            if act:
                pr_rnd = panel_roundness(pr, 6.0 * sc)
                rl.draw_rectangle_rounded(pr, pr_rnd, 6, C(ecol, 0.28))
                rl.draw_rectangle_rounded_lines_ex(pr, pr_rnd, 6, 1.2, C(ecol, 0.9))
            em = measure(hf, ev.title, 14.5 * sc, 1.0)
            text(hf, ev.title, pr.x + pr.width * 0.5, pr.y + (pr.height - em.y) * 0.5, 14.5 * sc,
                 C(ecol if act else config.TEXT_DIM), spacing=1.0, shadow=False, align="center")

        # Top-left arena plate inside viewport
        zone_lbl, desc_txt = ARENA_DESC[self.arena_kind]
        ar_tint = ARENA_TINT[self.arena_kind]
        plate_w = min(440 * sc, max(160.0, vp.width - bar_w - 36 * sc))
        plate = rl.Rectangle(vp.x + 12 * sc, vp.y + 12 * sc, plate_w, 74 * sc)
        draw_aero_panel(plate, alpha=0.88, accent=ar_tint, tint="wood", radius_px=9.0 * sc)
        at_sz = fit_size(df, self.arena_kind.title, 26 * sc, plate.width - 24 * sc, 1.2)
        bold_text(df, self.arena_kind.title, plate.x + 14 * sc, plate.y + 9 * sc, at_sz,
                  C(config.TEXT), spacing=1.2)
        zl_sz = fit_size(bf, zone_lbl.upper(), 13.5 * sc, plate.width - 24 * sc, 0.95)
        text(bf, zone_lbl.upper(), plate.x + 14 * sc, plate.y + 45 * sc, zl_sz, C(ar_tint), spacing=0.95)

        # Bottom caption bar (larger readable copy)
        cap_h = 66 * sc
        cap = rl.Rectangle(vp.x + 12 * sc, vp.y + vp.height - cap_h - 12 * sc, vp.width - 24 * sc, cap_h)
        draw_aero_panel(cap, alpha=0.88, accent=INLAY_BRASS, tint="wood", radius_px=9.0 * sc)
        orbit_str = "DRAG TO ORBIT"
        orbit_sz = 13.0 * sc
        orbit_w = measure(bf, orbit_str, orbit_sz, 1.0).x + 28 * sc
        cap_fs = 16.5 * sc
        cap_lines = wrap_text(bf, desc_txt, cap_fs, max(120.0, cap.width - orbit_w - 22 * sc), 0.85)
        if len(cap_lines) > 2:
            cap_fs = 14.0 * sc
            cap_lines = wrap_text(bf, desc_txt, cap_fs, max(120.0, cap.width - orbit_w - 22 * sc), 0.85)
        lh_c = cap_fs * 1.38
        tot_ch = len(cap_lines[:2]) * lh_c
        cy0 = cap.y + (cap.height - tot_ch) * 0.5
        for ci, cln in enumerate(cap_lines[:2]):
            text(bf, cln, cap.x + 14 * sc, cy0 + ci * lh_c, cap_fs, C(config.TEXT), spacing=0.85, shadow=False)
        orbit_m = measure(bf, orbit_str, orbit_sz, 1.0)
        text(bf, orbit_str, cap.x + cap.width - 14 * sc, cap.y + (cap.height - orbit_m.y) * 0.5, orbit_sz,
             C(config.CYAN_ACCENT, 0.92), spacing=1.0, shadow=False, align="right")

    def _ui_icon(self, kind: Kind):
        texs = getattr(self.app.assets, "ui_icon_tex", None)
        return texs.get(kind) if texs else None

    # -- Tab 1: XIANGQI vs CHAOS --------------------------------------------
    def _draw_modes_tab(self, stage: rl.Rectangle, sc: float, hf, bf) -> None:
        gap = max(10.0, 12.0 * sc)
        right_w = max(230.0, min(465.0 * sc, stage.width * 0.35))
        left_w = max(240.0, stage.width - right_w - gap)

        # Comparison table panel
        tbl = rl.Rectangle(stage.x, stage.y, left_w, stage.height)
        draw_aero_panel(tbl, alpha=0.90, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc)

        df = get_display_font()
        pad = 16 * sc
        head_h = max(52.0, 62.0 * sc)
        tt_sz = fit_size(df, "XIANGQI  vs  CHAOS", 28 * sc, tbl.width - pad * 2, 1.5)
        tt_m = measure(df, "XIANGQI  vs  CHAOS", tt_sz, 1.5)
        bold_glow_text(
            df, "XIANGQI  vs  CHAOS", tbl.x + pad, tbl.y + (head_h - tt_m.y) * 0.5, tt_sz,
            C(config.TEXT), C(config.RED_ACCENT), spacing=1.5, align="left", strength=0.58,
        )
        glow_line(tbl.x + tbl.width * 0.5, tbl.y + head_h - 2.0 * sc, tbl.width - pad * 2,
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.65)

        col1 = tbl.x + pad
        col2 = tbl.x + left_w * 0.29
        col3 = tbl.x + left_w * 0.63
        c1_w = max(80.0, col2 - col1 - 12 * sc)
        c2_w = max(80.0, col3 - col2 - 14 * sc)
        c3_w = max(80.0, (tbl.x + left_w - pad) - col3)

        hy = tbl.y + head_h + 18.0 * sc
        hdr_fs = 16.0 * sc
        text(hf, "PIECE", col1, hy, hdr_fs, C(config.TEXT_DIM), spacing=1.0)
        text(hf, "STANDARD (XIANGQI)", col2, hy, fit_size(hf, "STANDARD (XIANGQI)", hdr_fs, c2_w, 1.0),
             C(config.GOLD), spacing=1.0)
        text(hf, "CHAOS (UNRESTRICTED)", col3, hy, fit_size(hf, "CHAOS (UNRESTRICTED)", hdr_fs, c3_w, 1.0),
             C(config.CYAN_ACCENT), spacing=1.0)

        rows = [
            ("GENERAL", Kind.GENERAL, "Locked inside the 3x3 palace.", "Moves 1 step orthogonally anywhere."),
            ("ADVISOR", Kind.ADVISOR, "Locked inside the 3x3 palace.", "Moves diagonally across the entire board."),
            ("ELEPHANT", Kind.ELEPHANT, "Cannot cross the river.", "Crosses the river freely (eye still blocks)."),
            ("SOLDIER", Kind.SOLDIER, "No promotion at enemy baseline.", "Promotes to Dragon, moving all 8 ways."),
            ("FLYING GENERAL", Kind.GENERAL, "Facing Generals on an open file is forbidden.", "Pulses red - capture across to force a duel."),
        ]
        row_top = hy + 30 * sc
        row_h = (tbl.height - (row_top - tbl.y) - 10 * sc) / len(rows)
        fs = 18.0 * sc
        while fs > 12.0:
            max_lines_h = 0.0
            for _lbl, k, st_t, ch_t in rows:
                lh_need = max(len(wrap_text(bf, st_t, fs, c2_w, 0.85)),
                              len(wrap_text(bf, ch_t, fs, c3_w, 0.85))) * fs * 1.36
                if k is Kind.SOLDIER:
                    lh_need += 44.0 * sc
                max_lines_h = max(max_lines_h, lh_need)
            if max_lines_h <= row_h - 14.0 * sc:
                break
            fs -= 0.75
        disc_r = min(22.0 * sc, (c1_w - 10.0 * sc) / 8.5, (row_h - 42.0 * sc) * 0.44)
        disc_r = max(12.0, disc_r)
        disc_step = disc_r * 2.22

        for i, (piece_lbl, kind, std_txt, chaos_txt) in enumerate(rows):
            ry = row_top + i * row_h
            rl.draw_line(int(col1), int(ry), int(tbl.x + left_w - pad), int(ry), C(INLAY_BRASS, 0.24))
            psz = fit_size(hf, piece_lbl, 18.0 * sc, c1_w, 0.95)
            left_blk_h = psz + 10.0 * sc + disc_r * 2.0
            ly0 = ry + max(8.0 * sc, (row_h - left_blk_h) * 0.5)
            text(hf, piece_lbl, col1, ly0, psz, C(config.TEXT), spacing=0.95)

            # Circular piece badges: BOTH Chinese text discs (Red/Black) AND iconified discs (Red/Black)
            rg, bg = GLYPHS[kind]
            ico = self._ui_icon(kind)
            dcy = ly0 + psz + 10.0 * sc + disc_r
            badges = [
                (True, rg, None),
                (False, bg, None),
                (True, "", ico),
                (False, "", ico),
            ]
            for bi, (is_red, gl, itex) in enumerate(badges):
                dcx = col1 + disc_r + bi * disc_step
                if dcx + disc_r <= col2 - 6 * sc:
                    draw_piece_disc_badge(dcx, dcy, disc_r, is_red, glyph=gl, icon_tex=itex)

            line_step = fs * 1.36
            std_lines = wrap_text(bf, std_txt, fs, c2_w, 0.85)
            std_y0 = ry + max(8.0 * sc, (row_h - len(std_lines) * line_step) * 0.5)
            for j, ln in enumerate(std_lines):
                text(bf, ln, col2, std_y0 + j * line_step, fs, C(config.TEXT_DIM), spacing=0.85)

            chaos_lines = wrap_text(bf, chaos_txt, fs, c3_w, 0.85)
            dr_r = max(12.0, disc_r * 0.92)
            extra_h = (dr_r * 2.0 + 8.0 * sc) if kind is Kind.SOLDIER else 0.0
            ch_y0 = ry + max(8.0 * sc, (row_h - (len(chaos_lines) * line_step + extra_h)) * 0.5)
            for j, ln in enumerate(chaos_lines):
                text(bf, ln, col3, ch_y0 + j * line_step, fs, C(config.TEXT), spacing=0.85)
            # Show Dragon's Chinese + Icon circles right beneath the Soldier promotion line!
            if kind is Kind.SOLDIER:
                dr_y = ch_y0 + len(chaos_lines) * line_step + dr_r + 6.0 * sc
                if dr_y + dr_r < ry + row_h - 4 * sc:
                    q_ico = self._ui_icon(Kind.QUEEN)
                    q_rg, q_bg = GLYPHS[Kind.QUEEN]
                    for bi, (is_red, gl, itex) in enumerate((
                        (True, q_rg, None), (False, q_bg, None), (True, "", q_ico), (False, "", q_ico),
                    )):
                        draw_piece_disc_badge(col3 + dr_r + bi * (dr_r * 2.24), dr_y, dr_r, is_red,
                                              glyph=gl, icon_tex=itex)

        # Right panel: Large Flying General Duel diagram
        rp = rl.Rectangle(stage.x + left_w + gap, stage.y, right_w, stage.height)
        draw_aero_panel(rp, alpha=0.90, accent=config.RED_ACCENT, tint="aqua", radius_px=12.0 * sc)
        fg_sz = fit_size(df, "FLYING GENERAL", 24 * sc, rp.width - 20 * sc, 1.4)
        bold_text(df, "FLYING GENERAL", rp.x + rp.width * 0.5, rp.y + 12 * sc, fg_sz,
                  C(config.RED_ACCENT), spacing=1.4, align="center", shadow=True)
        note_band = 84.0 * sc
        board_top = rp.y + 48.0 * sc
        avail_bh = max(140.0, rp.height - (board_top - rp.y) - note_band)
        bw = min(rp.width - 20 * sc, avail_bh / board_height(1.0))
        bh = board_height(bw)
        brect = rl.Rectangle(rp.x + (rp.width - bw) * 0.5, board_top + max(0.0, (avail_bh - bh) * 0.5), bw, bh)
        moves = [t for t in game_rules.piece_targets(self._duel_board, 4, 1) if self._duel_board.get(*t) is None]
        draw_mini_board(self.app.font, brect, self._duel_board, moves, [(4, 8)], focus=(4, 1))
        cx = brect.x + brect.width * 0.5
        _C.DrawLineEx((cx, brect.y + brect.height * 0.16), (cx, brect.y + brect.height * 0.84),
                      3.5, (255, 110, 60, 165))

        note_fs = 17.0 * sc
        note = "Facing Generals pulse red. Capture across to force a duel."
        note_lines = wrap_text(bf, note, note_fs, rp.width - 24 * sc, 0.85)
        while len(note_lines) * note_fs * 1.38 > note_band - 14.0 * sc and note_fs > 12.0:
            note_fs -= 0.75
            note_lines = wrap_text(bf, note, note_fs, rp.width - 24 * sc, 0.85)
        ny = brect.y + brect.height + max(10.0 * sc, ((rp.y + rp.height - 10.0 * sc) - (brect.y + brect.height) - len(note_lines) * note_fs * 1.38) * 0.5)
        for j, ln in enumerate(note_lines):
            text(bf, ln, rp.x + rp.width * 0.5, ny + j * note_fs * 1.38, note_fs,
                 C(config.TEXT), spacing=0.85, align="center")

    # -- Tab 2: BATTLEFIELDS (SEA / SKY / LAVA) -----------------------------
    def _draw_battlefields_tab(self, stage: rl.Rectangle, sc: float, hf, bf) -> None:
        gap = 10.0 * sc
        row_h = max(110.0, (stage.height - gap * 2.0) / 3.0)
        cards = [
            (Env.SEA, "SEA", config.CYAN_ACCENT, [
                "Stormlit dark ocean with realistic rainfall and lightning.",
                "Overboard pieces splash, ripple, and sink into the depths.",
                "Cool aquatic light reflects across wood, gel, and the shrine clock.",
            ]),
            (Env.SKY, "SKY", (185, 224, 255, 255), [
                "High above a sunlit cloud sea with drifting snowfall and mountain winds.",
                "Overboard pieces plummet through billowing cloud rings.",
                "Bright, crisp visibility with a celestial armillary clock.",
            ]),
            (Env.LAVA, "LAVA", (255, 118, 42, 255), [
                "Churning molten crust, rising embers, and magma hazards.",
                "Overboard pieces ignite, throw sparks, and char on impact.",
                "Riverside and Scarred Land gain live lava hazards & runic dial.",
            ]),
        ]
        self._bf_card_rects = []
        gen_ico = self._ui_icon(Kind.GENERAL)
        rad_px = 12.0 * sc

        for i, (ev, title, col, bullets) in enumerate(cards):
            cr = rl.Rectangle(stage.x, stage.y + i * (row_h + gap), stage.width, row_h)
            self._bf_card_rects.append((cr, ev))
            active = ev is self.app.env
            hov = self.bf_hover.get(ev, 0.0)
            rnd = panel_roundness(cr, rad_px)

            # 1. Render live animated battlefield backdrop directly as the pane background (no aero panel box)
            rt = self.bf_preview.rts.get(ev)
            rt_sz = self.bf_preview.rt_sizes.get(ev)
            if rt is not None and rt_sz is not None:
                blit_preview_rt(rt, rt_sz, cr, self.app, radius_px=rad_px)
            else:
                rl.draw_rectangle_rounded(cr, rnd, 10, C((10, 14, 20), 0.92))

            # 2. Layout B smooth readability scrim: seamless multi-stop S-curve fade to 0 alpha
            #    (no abrupt mid-pane rectangular dim cutoff on bright SKY clouds)
            sc_x = max(0, int(cr.x))
            sc_y = max(0, int(cr.y))
            sc_w = max(1, int(cr.width))
            sc_h = max(1, int(cr.height))
            rl.begin_scissor_mode(sc_x, sc_y, sc_w, sc_h)
            stops = (
                (0.00, 192),
                (0.32, 174),
                (0.48, 132),
                (0.62, 74),
                (0.76, 24),
                (0.88, 0),
            )
            for (f0, a0), (f1, a1) in zip(stops, stops[1:]):
                x0 = int(round(cr.x + cr.width * f0))
                x1 = int(round(cr.x + cr.width * f1))
                if x1 > x0:
                    _C.DrawRectangleGradientH(
                        x0, int(cr.y), x1 - x0, int(cr.height),
                        (5, 7, 11, a0), (5, 7, 11, a1),
                    )
            # Subtle bottom vignette so the right scenic window stays framed cleanly without any seam
            _C.DrawRectangleGradientV(
                int(cr.x), int(cr.y + cr.height * 0.68), int(cr.width), int(cr.height * 0.32),
                (5, 7, 11, 0), (5, 7, 11, 64),
            )
            rl.end_scissor_mode()

            # 3. Crisp outer frame highlight around the live backdrop pane
            if active or hov > 0.05:
                _C.BeginBlendMode(_C.BLEND_ADDITIVE)
                _C.DrawRectangleRounded(
                    (cr.x - 2.5, cr.y - 2.5, cr.width + 5.0, cr.height + 5.0),
                    rnd, 10,
                    (int(col[0]), int(col[1]), int(col[2]), int((36 if active else 22 * hov))),
                )
                _C.EndBlendMode()
            rim_col = C(col, 0.96 if active else (0.52 + 0.36 * hov))
            rl.draw_rectangle_rounded_lines_ex(cr, rnd, 12, 2.2 if active else 1.3, rim_col)

            # 4. Left Text Zone (bigger title + accent bar + generously sized bullet points)
            df = get_display_font()
            pad = 18.0 * sc
            text_w = max(200.0, cr.width * 0.56 - pad)
            t_sz = fit_size(df, title, 34.0 * sc, text_w, 2.0)
            bold_text(df, title, cr.x + pad, cr.y + 12.0 * sc, t_sz, C(col), spacing=2.0, shadow=True)
            line_y = cr.y + 12.0 * sc + t_sz + 6.0 * sc
            glow_line(cr.x + pad + min(260.0 * sc, text_w) * 0.5, line_y,
                      min(260.0 * sc, text_w), col, INLAY_BRASS, 0.78)

            by0 = line_y + 10.0 * sc
            avail_bh = max(48.0, (cr.y + cr.height - 12.0 * sc) - by0)
            fs = 18.0 * sc
            b_gap = 7.0 * sc
            while fs > 11.5:
                tot_h = 0.0
                for b in bullets:
                    tot_h += len(wrap_text(bf, b, fs, text_w - 20.0 * sc, 0.85)[:2]) * fs * 1.36 + b_gap
                if tot_h - b_gap <= avail_bh:
                    break
                fs -= 0.75
            by = by0 + max(0.0, (avail_bh - (sum(len(wrap_text(bf, b, fs, text_w - 20.0 * sc, 0.85)[:2]) * fs * 1.36 + b_gap for b in bullets) - b_gap)) * 0.38)
            for b in bullets:
                if by + fs > cr.y + cr.height - 8.0 * sc:
                    break
                lines = wrap_text(bf, b, fs, text_w - 20.0 * sc, 0.85)
                _C.DrawCircleV((cr.x + pad + 4.5 * sc, by + fs * 0.52), 4.0 * sc, C(col))
                for ln in lines[:2]:
                    if by + fs > cr.y + cr.height - 6.0 * sc:
                        break
                    text(bf, ln, cr.x + pad + 18.0 * sc, by, fs, C(config.TEXT), spacing=0.85)
                    by += fs * 1.36
                by += b_gap

            # 5. Right Scenic Window: Active / Switch Backdrop pill + carved piece discs over live world
            badge_txt = "ACTIVE BACKDROP" if active else "CLICK TO SWITCH BACKDROP"
            badge_col = config.GOLD if active else (col if hov > 0.2 else config.TEXT)
            bsz = fit_size(hf, badge_txt, 14.0 * sc, cr.width * 0.36, 0.9)
            bm = measure(hf, badge_txt, bsz, 0.9)
            bw = bm.x + 22.0 * sc
            bh = max(28.0, bm.y + 14.0 * sc)
            br = rl.Rectangle(cr.x + cr.width - pad - bw, cr.y + 12.0 * sc, bw, bh)
            br_rnd = panel_roundness(br, 8.0 * sc)
            rl.draw_rectangle_rounded(br, br_rnd, 8, C((6, 9, 14), 0.78 if active else (0.58 + 0.18 * hov)))
            rl.draw_rectangle_rounded_lines_ex(br, br_rnd, 8, 1.3 if active else 1.0,
                                               C(badge_col, 0.92 if active else (0.48 + 0.40 * hov)))
            text(hf, badge_txt, br.x + br.width * 0.5, br.y + (br.height - bm.y) * 0.5,
                 bsz, C(badge_col), spacing=0.9, shadow=False, align="center")

            pr = min(34.0 * sc, row_h * 0.24)
            disc_y = cr.y + cr.height - pr - 14.0 * sc
            disc_x = cr.x + cr.width - pad - pr * 2.45
            if disc_x - pr * 1.4 > cr.x + pad + text_w + 10.0 * sc:
                draw_piece_disc_badge(disc_x - pr * 1.25, disc_y, pr, True, glyph="帥", glow=active or hov > 0.2)
                draw_piece_disc_badge(disc_x + pr * 1.25, disc_y, pr, False, icon_tex=gen_ico, glow=active or hov > 0.2)

    # -- Tab 3: REMOTE PLAY -------------------------------------------------
    def _draw_remote_tab(self, stage: rl.Rectangle, sc: float, hf, bf) -> None:
        gap = 12.0 * sc
        top_h = min(176.0 * sc, stage.height * 0.26)
        diag = rl.Rectangle(stage.x, stage.y, stage.width, top_h)
        draw_aero_panel(diag, alpha=0.90, accent=config.CYAN_ACCENT, tint="aqua", radius_px=12.0 * sc)

        cy = diag.y + diag.height * 0.43
        r = min(44.0 * sc, top_h * 0.34, diag.width * 0.065)
        hx = diag.x + max(r + 54 * sc, diag.width * 0.13)
        gx = diag.x + diag.width - max(r + 54 * sc, diag.width * 0.13)
        mid_x = (hx + gx) * 0.5
        mid_w = max(140.0, (gx - hx) - r * 2.6)

        # Connecting glowing beam (bounded strictly between HOST & GUEST circles)
        glow_line(mid_x, cy, max(40.0, mid_w - 16 * sc), config.RED_ACCENT, config.CYAN_ACCENT, 0.9)
        port_txt = f"UDP {config.DISCOVERY_PORT} LAN  |  UDP {config.GAME_PORT} GAME"
        port_sz = fit_size(hf, port_txt, 17.5 * sc, mid_w, 1.0)
        text(hf, port_txt, mid_x, cy - port_sz - 12 * sc, port_sz, C(config.GOLD), spacing=1.0, align="center", shadow=False)

        sync_txt = "Host-authoritative rules, physics, match timers, and live cursor sync"
        sync_fs = fit_size(bf, sync_txt, 15.5 * sc, mid_w, 0.8, min_size=11.0)
        sync_lines = wrap_text(bf, sync_txt, sync_fs, mid_w, 0.8)
        for si, sln in enumerate(sync_lines[:2]):
            text(bf, sln, mid_x, cy + 12 * sc + si * sync_fs * 1.36, sync_fs,
                 C(config.TEXT), spacing=0.8, align="center", shadow=False)

        for cx, col, title, sub in (
            (hx, config.RED_ACCENT, "HOST", "HOST LOBBY"),
            (gx, config.CYAN_ACCENT, "GUEST", "JOIN LOBBY"),
        ):
            _C.DrawCircleV((cx, cy), r, (18, 16, 18, 220))
            _C.DrawRing((cx, cy), r - 3.0 * sc, r, 0, 360, 40, C(col, 0.95))
            tsz = fit_size(hf, title, 18.5 * sc, r * 1.75, 1.0)
            tm = measure(hf, title, tsz, 1.0)
            text(hf, title, cx, cy - tm.y * 0.5, tsz, C(col), spacing=1.0, align="center", shadow=False)
            ssz = fit_size(bf, sub, 14.0 * sc, r * 3.4, 0.8)
            text(bf, sub, cx, cy + r + 8 * sc, ssz, C(config.TEXT_DIM), spacing=0.8, align="center", shadow=False)

        # Bottom 2x2 explanation grid (LAN, Direct IP, Match Settings, Match Timers)
        grid_y = diag.y + diag.height + gap
        grid_h = stage.height - top_h - gap
        cw = (stage.width - gap) * 0.5
        ch = (grid_h - gap) * 0.5
        blocks = [
            ("SAME NETWORK (LAN)", config.RED_ACCENT,
             "The host opens HOST LOBBY and broadcasts automatically. Guests on the same Wi-Fi or LAN see the lobby's battlefield, ruleset, piece style, and timer immediately in JOIN LOBBY."),
            ("REMOTE PLAY (DIRECT IP)", config.CYAN_ACCENT,
             f"Playing across routers, VPN, Tailscale, or ZeroTier? Enter the host's IP address (port {config.GAME_PORT}) into Direct Address and press Enter. Direct Address locks while a LAN lobby is selected."),
            ("MATCH SETTINGS", config.GOLD,
             "The host picks Battlefield, Ruleset (Chaos or Standard), Side, Piece Style, and Match Timer. Settings sync live to joined guests, and either player can trigger an instant rematch."),
            ("MATCH TIMERS & 3D CLOCKS", (255, 180, 92, 255),
             "Choose Disabled or 3/5/10/15/20 min in Host Lobby. Your clock counts down only during your active board turn - pausing during move animations and 3D duels - displays on a battlefield-themed 3D clock, warns at 5 min (>5m timers) and 1 min, and forfeits at 00:00."),
        ]
        df = get_display_font()
        for i, (hdr, col, body) in enumerate(blocks):
            col_i = i % 2
            row_i = i // 2
            cr = rl.Rectangle(stage.x + col_i * (cw + gap), grid_y + row_i * (ch + gap), cw, ch)
            draw_aero_panel(cr, alpha=0.90, accent=col, tint="wood", radius_px=12.0 * sc)
            pad = 16.0 * sc
            inner_w = max(80.0, cr.width - pad * 2.0)
            hsz = fit_size(df, hdr, 21.0 * sc, inner_w, 1.2)
            bold_text(df, hdr, cr.x + pad, cr.y + 12.0 * sc, hsz, C(col), spacing=1.2, shadow=True)
            glow_line(cr.x + cr.width * 0.5, cr.y + 42.0 * sc, inner_w, col, INLAY_BRASS, 0.55)
            body_top = cr.y + 52.0 * sc
            avail_h = max(48.0, (cr.y + cr.height - 12.0 * sc) - body_top)
            fs = 18.0 * sc
            lines = wrap_text(bf, body, fs, inner_w, 0.85)
            while len(lines) * fs * 1.38 > avail_h and fs > 10.5:
                fs -= 0.5
                lines = wrap_text(bf, body, fs, inner_w, 0.85)
            tot_bh = len(lines) * fs * 1.38
            by = body_top + max(0.0, (avail_h - tot_bh) * 0.30)
            for ln in lines:
                if by + fs > cr.y + cr.height - 8.0 * sc:
                    break
                text(bf, ln, cr.x + pad, by, fs, C(config.TEXT), spacing=0.85)
                by += fs * 1.38

    # -- Tab 4: BASICS & CONTROLS -------------------------------------------
    def _draw_controls_tab(self, stage: rl.Rectangle, sc: float, hf, bf) -> None:
        gap = 12.0 * sc
        top_h = min(158.0 * sc, stage.height * 0.23)
        cw = (stage.width - gap * 2) / 3.0
        steps = [
            ("1. COMMAND", config.GOLD, "Move pieces by clicking or drag-and-drop. In Chaos, drop outside the board to cast overboard."),
            ("2. 3D DUEL", config.RED_ACCENT, "Every capture opens a 3-minute 3D arena duel. Simultaneous strikes trigger a Perfect Parry."),
            ("3. PICKUPS", config.CYAN_ACCENT, "Green Heal Pills (+35 HP) and Blue Boost Cans (+30% DMG) spawn during duels. Defeated pieces shatter."),
        ]
        df = get_display_font()
        for i, (hdr, col, body) in enumerate(steps):
            cr = rl.Rectangle(stage.x + i * (cw + gap), stage.y, cw, top_h)
            draw_aero_panel(cr, alpha=0.90, accent=col, tint="wood", radius_px=12.0 * sc)
            pad = 16 * sc
            inner_w = max(80.0, cr.width - pad * 2)
            hsz = fit_size(df, hdr, 20.5 * sc, inner_w, 1.2)
            bold_text(df, hdr, cr.x + pad, cr.y + 12 * sc, hsz, C(col), spacing=1.2, shadow=True)
            glow_line(cr.x + cr.width * 0.5, cr.y + 40 * sc, inner_w, col, INLAY_BRASS, 0.5)
            body_top = cr.y + 48 * sc
            avail_h = max(36.0, (cr.y + cr.height - 10 * sc) - body_top)
            fs = 16.5 * sc
            lines = wrap_text(bf, body, fs, inner_w, 0.85)
            while len(lines) * fs * 1.36 > avail_h and fs > 10.0:
                fs -= 0.5
                lines = wrap_text(bf, body, fs, inner_w, 0.85)
            by = body_top + max(0.0, (avail_h - len(lines) * fs * 1.36) * 0.35)
            for ln in lines:
                if by + fs > cr.y + cr.height - 6 * sc:
                    break
                text(bf, ln, cr.x + pad, by, fs, C(config.TEXT), spacing=0.85)
                by += fs * 1.36

        # Active-keybind live status strip
        banner_h = 36.0 * sc
        banner_y = stage.y + top_h + gap * 0.75
        banner_r = rl.Rectangle(stage.x, banner_y, stage.width, banner_h)
        draw_aero_panel(banner_r, alpha=0.86, accent=config.CYAN_ACCENT, tint="aqua", radius_px=8.0 * sc, glow=0.22)
        kb_note = "SHOWING YOUR ACTIVE KEYBINDS  |  CUSTOMIZE ANY BINDING IN SETTINGS > INPUT"
        kb_sz = fit_size(hf, kb_note, 14.0 * sc, banner_r.width - 28.0 * sc, 1.0)
        kb_m = measure(hf, kb_note, kb_sz, 1.0)
        text(hf, kb_note, banner_r.x + banner_r.width * 0.5, banner_r.y + (banner_r.height - kb_m.y) * 0.5,
             kb_sz, C(config.CYAN_ACCENT), spacing=1.0, shadow=False, align="center")

        # Bottom two-column controls cards reading live from self.app.inputs
        bot_y = banner_y + banner_h + gap * 0.75
        bot_h = stage.height - (bot_y - stage.y)
        half_w = (stage.width - gap) * 0.5

        from ..core.inputs import DEFAULT_INPUTS
        binds = getattr(self.app, "inputs", DEFAULT_INPUTS)
        mv_lbl = f"{binds.label('combat_forward')} {binds.label('combat_left')} {binds.label('combat_back')} {binds.label('combat_right')}"
        board_binds = [
            (binds.label("board_select"), "Select, move, or drag piece"),
            ("DROP OUT", "Cast piece overboard (loses turn)"),
            (f"{binds.label('board_orbit')} + MOVE", "Orbit board camera / cancel"),
            ("WHEEL", "Zoom camera in / out"),
            (f"{binds.label('board_flip')} / {binds.label('board_reset_cam')}", "Flip side view / reset camera"),
            (binds.label("board_chat"), "Open in-match board chat"),
            ("ESC", "Open match menu"),
        ]
        combat_binds = [
            (mv_lbl, "Move relative to camera"),
            ("MOUSE", "Aim & turn fighter"),
            (binds.label("combat_basic"), "Basic combo (Bow: hold to charge)"),
            (f"{binds.label('combat_special')} / {binds.label('combat_ultimate')}", "Special skill / Ultimate skill"),
            (binds.label("combat_dash"), "Combat dash (50% damage reduction)"),
            (f"{binds.label('combat_jump')} x2", "Jump & double-jump / climb walls"),
            (f"{binds.label('combat_lock')} / {binds.label('combat_lock_alt')}", "Toggle soft target lock-on"),
        ]
        for idx, (title, col, bind_rows) in enumerate((
            ("BOARD CONTROLS (ACTIVE)", config.GOLD, board_binds),
            ("COMBAT CONTROLS (ACTIVE)", config.CYAN_ACCENT, combat_binds),
        )):
            pr = rl.Rectangle(stage.x + idx * (half_w + gap), bot_y, half_w, bot_h)
            draw_aero_panel(pr, alpha=0.90, accent=col, tint="aqua" if idx else "wood", radius_px=12.0 * sc)
            pad = 16 * sc
            tsz = fit_size(df, title, 23.0 * sc, pr.width - pad * 2, 1.3)
            bold_text(df, title, pr.x + pad, pr.y + 12 * sc, tsz, C(col), spacing=1.3, shadow=True)
            glow_line(pr.x + pr.width * 0.5, pr.y + 44 * sc, pr.width - pad * 2, col, INLAY_BRASS, 0.55)
            ry0 = pr.y + 52 * sc
            rh = (pr.height - 62 * sc) / len(bind_rows)
            kcap_w = min(168.0 * sc, pr.width * 0.34)
            kcap_h = min(38.0 * sc, max(24.0, rh - 8.0 * sc))
            for j, (key, desc) in enumerate(bind_rows):
                ry = ry0 + j * rh
                if j > 0:
                    rl.draw_line(int(pr.x + pad), int(ry), int(pr.x + pr.width - pad), int(ry), C(INLAY_BRASS, 0.16))
                is_unbound = "UNBOUND" in key
                kcol = config.RED_ACCENT if is_unbound else col
                kcap = rl.Rectangle(pr.x + pad, ry + (rh - kcap_h) * 0.5, kcap_w, kcap_h)
                rl.draw_rectangle_rounded(kcap, 0.25, 6, C((10, 14, 20), 0.85))
                rl.draw_rectangle_rounded_lines_ex(kcap, 0.25, 6, 1.1, C(kcol, 0.74))
                ksz = fit_size(hf, key, 14.5 * sc, kcap.width - 12 * sc, 0.9)
                km = measure(hf, key, ksz, 0.9)
                text(hf, key, kcap.x + kcap.width * 0.5, kcap.y + (kcap.height - km.y) * 0.5,
                     ksz, C(kcol), spacing=0.9, shadow=False, align="center")
                dsz = fit_size(bf, desc, 17.0 * sc, pr.width - pad * 2 - kcap.width - 16 * sc, 0.85)
                dm = measure(bf, desc, dsz, 0.85)
                text(bf, desc, kcap.x + kcap.width + 14 * sc, ry + (rh - dm.y) * 0.5,
                     dsz, C(config.TEXT), spacing=0.85)
