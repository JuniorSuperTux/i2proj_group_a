"""True 3D Burning Charred-Wood & Ember Transition for Lava combat -> board returns.

Renders ~165 real sculpted 3D burning wood splinters, bark chips, twigs, and broken planks
(exported from Blender into `assets/models/vfx/burning_wood_embers.glb`) flying right -> left
in real 3D perspective space across continuously varying sizes and depths:
  - Every single piece starts strictly outside the right frustum edge at sweep=0.0
    (zero sudden 'nothing -> begin' pop).
  - Pieces span continuous sizes/depths from far splinters to large near-lens burning planks,
    so when one jagged burning wood plank flies right over the camera lens at sweep=0.50
    (covering 100% of the screen for the instant scene swap), it feels completely natural
    and continuous with the rest of the swarm.
"""

from __future__ import annotations

import math
import os
import random

import pyray as rl
from raylib import rl as C

from .. import config

FOVY_DEG = 45.0
TAN_HALF_FOV = math.tan(math.radians(FOVY_DEG * 0.5))


class _WoodPiece:
    __slots__ = (
        "mesh_idx",
        "depth",
        "scale",
        "s_enter",
        "s_exit",
        "y0",
        "y_rise",
        "y_bob_amp",
        "y_bob_freq",
        "rot0",
        "rot_vel",
        "heat",
        "seed",
        "is_hero",
    )

    def __init__(self, mesh_idx, depth, scale, s_enter, s_exit, y0, y_rise,
                 y_bob_amp, y_bob_freq, rot0, rot_vel, heat, seed, is_hero=False):
        self.mesh_idx = mesh_idx
        self.depth = depth
        self.scale = scale
        self.s_enter = s_enter
        self.s_exit = s_exit
        self.y0 = y0
        self.y_rise = y_rise
        self.y_bob_amp = y_bob_amp
        self.y_bob_freq = y_bob_freq
        self.rot0 = rot0
        self.rot_vel = rot_vel
        self.heat = heat
        self.seed = seed
        self.is_hero = is_hero


class _Spark:
    __slots__ = ("depth", "size", "s_enter", "s_exit", "y0", "y_rise", "phase", "col")

    def __init__(self, depth, size, s_enter, s_exit, y0, y_rise, phase, col):
        self.depth = depth
        self.size = size
        self.s_enter = s_enter
        self.s_exit = s_exit
        self.y0 = y0
        self.y_rise = y_rise
        self.phase = phase
        self.col = col


class LavaWoodTransition:
    """Renders 3D tumbling red-burning wood pieces into a transparent offscreen target."""

    def __init__(self, assets) -> None:
        self.assets = assets
        self.model = None
        self._orig_shaders: list[tuple[int, object]] = []
        self._rt = None
        self._rt_size = (0, 0)
        self._loaded = False
        self.pieces: list[_WoodPiece] = []
        self.sparks: list[_Spark] = []
        self._cam = rl.Camera3D(
            rl.Vector3(0.0, 0.0, 0.0),
            rl.Vector3(0.0, 0.0, -1.0),
            rl.Vector3(0.0, 1.0, 0.0),
            FOVY_DEG,
            rl.CAMERA_PERSPECTIVE,
        )
        self._build_swarm()

    def _ensure_model(self) -> bool:
        if self._loaded:
            return self.model is not None
        self._loaded = True
        path = os.path.join(config.ASSET_DIR, "models", "vfx", "burning_wood_embers.glb")
        sh = getattr(self.assets, "burning_wood", None)
        if not os.path.isfile(path) or sh is None or not sh.valid:
            return False
        m = C.LoadModel(config.raylib_path(path))
        if m.meshCount <= 0:
            rl.unload_model(m)
            return False
        self._orig_shaders = []
        for i in range(m.materialCount):
            self._orig_shaders.append((i, m.materials[i].shader))
            m.materials[i].shader = sh.shader
        self.model = m
        return True

    def _ensure_rt(self, w: int, h: int):
        if self._rt is None or self._rt_size != (w, h):
            if self._rt is not None:
                rl.unload_render_texture(self._rt)
            rt = rl.load_render_texture(w, h)
            rl.set_texture_filter(rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            self._rt = rt
            self._rt_size = (w, h)
        return self._rt

    def _build_swarm(self) -> None:
        """Build 165 burning wood pieces with smooth continuous size/depth progression + 90 sparks."""
        rng = random.Random(202611)
        pieces: list[_WoodPiece] = []

        def _add_band(count: int, d_range: tuple[float, float], sc_range: tuple[float, float],
                      dur_range: tuple[float, float], peak_spread: float,
                      meshes: tuple[int, ...], y_edge_bias: float = 0.0) -> None:
            for _ in range(count):
                depth = rng.uniform(*d_range)
                scale = rng.uniform(*sc_range)
                dur = rng.uniform(*dur_range)
                # Center pass times around 0.50 while clamping strictly to [0, 1] so nothing starts/ends on screen!
                t_mid = max(dur * 0.5 + 0.005, min(1.0 - dur * 0.5 - 0.005,
                            0.50 + rng.triangular(-peak_spread, peak_spread, 0.0)))
                s_enter = t_mid - dur * 0.5
                s_exit = t_mid + dur * 0.5
                half_h = depth * TAN_HALF_FOV
                if y_edge_bias > 0.0:
                    # Near-lens grazing planks sweep near top/bottom thirds so they build anticipation naturally
                    sign = 1.0 if rng.random() < 0.5 else -1.0
                    y0 = sign * rng.uniform(0.32, 0.92) * half_h
                else:
                    y0 = rng.uniform(-1.05, 0.95) * half_h
                y_rise = rng.uniform(0.10, 0.42) * half_h
                rot0 = (rng.uniform(0, 6.28), rng.uniform(0, 6.28), rng.uniform(0, 6.28))
                rot_vel = (rng.uniform(-4.5, 4.5), rng.uniform(-5.0, 5.0), rng.uniform(-4.0, 4.0))
                pieces.append(_WoodPiece(
                    mesh_idx=rng.choice(meshes),
                    depth=depth,
                    scale=scale,
                    s_enter=s_enter,
                    s_exit=s_exit,
                    y0=y0,
                    y_rise=y_rise,
                    y_bob_amp=rng.uniform(0.02, 0.09) * half_h,
                    y_bob_freq=rng.uniform(4.0, 10.0),
                    rot0=rot0,
                    rot_vel=rot_vel,
                    heat=rng.uniform(0.70, 1.38),
                    seed=rng.uniform(0.0, 20.0),
                ))

        # Mesh indices: 0=Splinter, 1=Chunk, 2=Bark, 3=Twig, 4=Plank
        # Continuous spectrum from distant flying splinters -> mid chunks -> large close burning planks!
        _add_band(68, (8.5, 19.0), (0.24, 0.62), (0.34, 0.54), 0.42, (0, 2, 3))
        _add_band(54, (3.2, 8.5),  (0.32, 0.88), (0.30, 0.48), 0.36, (0, 1, 2, 3, 4))
        _add_band(34, (1.2, 3.2),  (0.42, 1.08), (0.26, 0.40), 0.28, (0, 1, 2, 4))
        # Very-close dramatic burning wood chunks/planks flying past edges right around the peak
        _add_band(8,  (0.55, 1.15), (0.58, 1.02), (0.22, 0.32), 0.16, (1, 2, 4), y_edge_bias=1.0)

        # HERO CAMERA-PASSING BURNING WOOD PLANK (EmberWood_Plank, mesh 4):
        # Note: glTF maps Blender (X, Y, Z) -> (X, Z, -Y), so rotating +pi/2 around X presents
        # the broad 1.34 x 0.94 charred & glowing-red wood face cleanly toward the camera lens
        # at depth=0.65m (well clear of near clip 0.04m), covering 100% of the screen across 0.475..0.525!
        pieces.append(_WoodPiece(
            mesh_idx=4,
            depth=0.60,
            scale=2.05,
            s_enter=0.35,
            s_exit=0.65,
            y0=-0.04,
            y_rise=0.09,
            y_bob_amp=0.0,
            y_bob_freq=0.0,
            rot0=(math.pi * 0.5 + 0.06, -0.04, -0.10),
            rot_vel=(0.18, -0.14, 0.22),
            heat=1.02,
            seed=7.7,
            is_hero=True,
        ))
        self.pieces = pieces

        # 150 glowing orange-gold ember sparks flying alongside the 3D burning wood pieces
        sparks: list[_Spark] = []
        spark_cols = (
            (255, 108, 24),
            (255, 158, 42),
            (255, 214, 92),
            (255, 76, 18),
        )
        for _ in range(150):
            depth = rng.uniform(1.2, 15.0)
            dur = rng.uniform(0.26, 0.52)
            t_mid = max(dur * 0.5 + 0.004, min(1.0 - dur * 0.5 - 0.004,
                        0.50 + rng.triangular(-0.44, 0.44, 0.0)))
            half_h = depth * TAN_HALF_FOV
            sparks.append(_Spark(
                depth=depth,
                size=rng.uniform(0.065, 0.22) * (0.68 + 0.06 * depth),
                s_enter=t_mid - dur * 0.5,
                s_exit=t_mid + dur * 0.5,
                y0=rng.uniform(-1.05, 0.90) * half_h,
                y_rise=rng.uniform(0.18, 0.55) * half_h,
                phase=rng.uniform(0.0, 6.28),
                col=rng.choice(spark_cols),
            ))
        self.sparks = sparks

    def draw(self, sweep: float, t: float) -> bool:
        """Render the 3D burning wood swarm at `sweep` in [0, 1]. Returns True if drawn."""
        if sweep <= 0.001 or sweep >= 0.999:
            return False
        if not self._ensure_model():
            return False

        sh = self.assets.burning_wood
        sw, sh_scr = rl.get_screen_width(), rl.get_screen_height()
        qp = getattr(self.assets, "quality_preset", None)
        tier = max(0, min(3, int(getattr(self.assets, "quality_tier", 2))))
        rscale = qp.render_scale if qp is not None else 1.0
        rw = max(320, int(round(rl.get_render_width() * rscale)))
        rh = max(180, int(round(rl.get_render_height() * rscale)))
        rt = self._ensure_rt(rw, rh)
        aspect = max(1.0, float(rw) / max(float(rh), 1.0))

        # Render 3D burning wood pieces into clean transparent RT with its own 24-bit depth buffer
        rl.begin_texture_mode(rt)
        rl.clear_background(rl.Color(0, 0, 0, 0))
        C.rlSetClipPlanes(0.04, 60.0)
        rl.begin_mode_3d(self._cam)

        sh.set_vec("u_viewPos", (0.0, 0.0, 0.0))
        sh.set_float("u_time", t)
        sh.set_int("u_quality", tier)
        sh.set_int("u_hdrMode", 1 if getattr(self.assets, "hdr_mode", False) else 0)

        m = self.model
        mc = m.meshCount
        stride = (3, 2, 1, 1)[tier]
        for idx, pc in enumerate(self.pieces):
            if not pc.is_hero and (idx % stride) != 0:
                continue
            if sweep <= pc.s_enter or sweep >= pc.s_exit:
                continue
            u = (sweep - pc.s_enter) / max(pc.s_exit - pc.s_enter, 1e-4)
            # Guaranteed off-screen right start -> off-screen left exit for any aspect ratio!
            half_w = pc.depth * TAN_HALF_FOV * aspect
            margin = pc.scale * (0.90 if pc.is_hero else 0.85) + 0.08
            x_span = half_w + margin
            x = x_span * (1.0 - 2.0 * u)
            y = pc.y0 + pc.y_rise * (u - 0.5)
            if pc.y_bob_amp > 0.0:
                y += math.sin(u * pc.y_bob_freq + pc.seed) * pc.y_bob_amp

            # Hero rotates gently around u=0.5 so it presents broadside across the lens right at swap
            rot_t = (u - 0.5) if pc.is_hero else u
            rx = pc.rot0[0] + pc.rot_vel[0] * rot_t
            ry = pc.rot0[1] + pc.rot_vel[1] * rot_t
            rz = pc.rot0[2] + pc.rot_vel[2] * rot_t

            mat_s = rl.matrix_scale(pc.scale, pc.scale, pc.scale)
            mat_r = rl.matrix_rotate_xyz(rl.Vector3(rx, ry, rz))
            mat_t = rl.matrix_translate(x, y, -pc.depth)
            xf = rl.matrix_multiply(mat_s, rl.matrix_multiply(mat_r, mat_t))

            sh.set_float("u_heat", pc.heat)
            sh.set_float("u_seed", pc.seed)
            mi = pc.mesh_idx % mc
            mat_idx = m.meshMaterial[mi]
            C.DrawMesh(m.meshes[mi], m.materials[mat_idx], xf)

        # Additive 3D glowing ember sparks drifting through the burning wood swarm
        puff = getattr(self.assets, "puff_tex", None)
        if puff is not None:
            rl.rl_disable_depth_mask()
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            for idx, sp in enumerate(self.sparks):
                if (idx % stride) != 0:
                    continue
                if sweep <= sp.s_enter or sweep >= sp.s_exit:
                    continue
                u = (sweep - sp.s_enter) / max(sp.s_exit - sp.s_enter, 1e-4)
                half_w = sp.depth * TAN_HALF_FOV * aspect + sp.size * 2.0
                x = half_w * (1.0 - 2.0 * u)
                y = sp.y0 + sp.y_rise * (u - 0.5) + math.sin(u * 9.0 + sp.phase) * 0.14
                flicker = 0.65 + 0.35 * math.sin(t * 14.0 + sp.phase * 5.0)
                a = int(min(255, 225 * flicker))
                rl.draw_billboard(
                    self._cam, puff, rl.Vector3(x, y, -sp.depth), sp.size,
                    rl.Color(sp.col[0], sp.col[1], sp.col[2], a),
                )
            rl.end_blend_mode()
            rl.rl_enable_depth_mask()

        rl.end_mode_3d()
        C.rlSetClipPlanes(0.05, 1000.0)
        rl.end_texture_mode()

        # Warm glowing ember-heat haze behind the 3D burning wood storm so peak cover feels fiery, never pitch black
        heat_bell = math.sin(max(0.0, min(1.0, sweep)) * math.pi)
        heat_bell = heat_bell * heat_bell
        if heat_bell > 0.01:
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            rl.draw_rectangle_gradient_v(
                0, 0, sw, sh_scr,
                rl.Color(235, 62, 12, int(72 * heat_bell)),
                rl.Color(255, 138, 32, int(115 * heat_bell)),
            )
            rl.end_blend_mode()

        # Composite transparent 3D wood-ember frame cleanly over the live scene
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        rl.draw_texture_pro(
            rt.texture,
            rl.Rectangle(0.0, 0.0, float(rw), -float(rh)),
            rl.Rectangle(0.0, 0.0, float(sw), float(sh_scr)),
            rl.Vector2(0.0, 0.0),
            0.0,
            rl.WHITE,
        )
        rl.end_blend_mode()
        return True

    def unload(self) -> None:
        if self.model is not None:
            for idx, orig_sh in self._orig_shaders:
                self.model.materials[idx].shader = orig_sh
            self._orig_shaders.clear()
            rl.unload_model(self.model)
            self.model = None
        if self._rt is not None:
            rl.unload_render_texture(self._rt)
            self._rt = None
            self._rt_size = (0, 0)
        self._loaded = False
