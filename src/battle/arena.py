"""
General empty test arena (CLAUDE.md §11.6).

A flat 32m x 32m plateau floating in the dark cosmic void, used for every
ArenaKind until the Imperial Palace / Riverside / Battle-Scarred Land arenas
are built. Contains no characters: only the floor, boundary, corner pylons,
fighter spawn markers and Jade Healing Orbs.
"""

from __future__ import annotations

import math
import os

import pyray as pr
from raylib import ffi

from src.battle.battle_state import BattleState, JadeOrb
from src.battle.combat_data import Team

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHADER_DIR = os.path.join(_ROOT, "assets", "shaders")

ARENA_SIZE = 32.0
HALF = ARENA_SIZE / 2.0
SPAWN_OFFSET = 2.2   # fighters spawn at x = -/+ 2.2 m (close-quarters duel)

COLOR_FLOOR = (22, 23, 30, 255)
COLOR_FLOOR_EDGE = (12, 12, 17, 255)
COLOR_GRID = (60, 64, 82, 90)
COLOR_GRID_MAJOR = (90, 96, 120, 140)
COLOR_BOUNDARY = (255, 196, 120, 230)
COLOR_JADE = (32, 220, 130, 255)
TEAM_COLORS = {Team.RED: (255, 42, 75, 255), Team.BLACK: (0, 229, 255, 255)}


def _with_alpha(c, a: int):
    return (c[0], c[1], c[2], max(0, min(255, int(a))))


class EmptyArena:
    """Renders the empty arena. Create after init_window()."""

    def __init__(self) -> None:
        self.camera = pr.Camera3D(
            pr.Vector3(0.0, 12.0, 22.0),
            pr.Vector3(0.0, 1.0, 0.0),
            pr.Vector3(0.0, 1.0, 0.0),
            45.0,
            pr.CameraProjection.CAMERA_PERSPECTIVE,
        )
        self.void_shader = pr.load_shader(os.path.join(SHADER_DIR, "base.vs"),
                                          os.path.join(SHADER_DIR, "dark_void.fs"))
        self._loc_time = pr.get_shader_location(self.void_shader, "u_time")
        self._loc_res = pr.get_shader_location(self.void_shader, "u_resolution")
        self._time_buf = ffi.new("float *", 0.0)
        self._res_buf = ffi.new("float[2]", [1.0, 1.0])

    def unload(self) -> None:
        pr.unload_shader(self.void_shader)

    # ── Camera ──────────────────────────────────────────────────────────────
    def update_camera(self, t: float) -> None:
        # Slow cinematic sway (used when no fighters are present).
        sway = math.sin(t * 0.25) * 2.5
        self.camera.position = pr.Vector3(sway, 12.0 + math.sin(t * 0.4) * 0.4, 22.0)
        self.camera.target = pr.Vector3(sway * 0.2, 1.0, 0.0)

    def follow(self, a, b, dt: float, shake=(0.0, 0.0, 0.0)) -> None:
        """Side-on fighting camera framing both fighters, plus clash shake offset."""
        mx, mz = (a[0] + b[0]) * 0.5, (a[2] + b[2]) * 0.5
        my = max(a[1], b[1]) * 0.5
        sep = math.hypot(a[0] - b[0], a[2] - b[2])
        # Camera sits perpendicular to the fighter axis on the +Z side.
        ax, az = (b[0] - a[0]), (b[2] - a[2])
        L = math.hypot(ax, az) or 1.0
        px, pz = -az / L, ax / L
        if pz < 0:
            px, pz = -px, -pz
        dist = 5.2 + sep * 0.75
        want_pos = (mx + px * dist, 2.3 + my + sep * 0.12, mz + pz * dist)
        want_tgt = (mx, 1.05 + my, mz)
        k = min(1.0, dt * 5.0)
        cp, ct = self.camera.position, self.camera.target
        self._cam = getattr(self, "_cam", (want_pos, want_tgt))
        pos = tuple(self._cam[0][i] + (want_pos[i] - self._cam[0][i]) * k for i in range(3))
        tgt = tuple(self._cam[1][i] + (want_tgt[i] - self._cam[1][i]) * k for i in range(3))
        self._cam = (pos, tgt)
        self.camera.position = pr.Vector3(pos[0] + shake[0], pos[1] + shake[1], pos[2] + shake[2])
        self.camera.target = pr.Vector3(tgt[0] + shake[0], tgt[1] + shake[1], tgt[2] + shake[2])

    # ── Drawing ─────────────────────────────────────────────────────────────
    def draw_backdrop(self, t: float) -> None:
        """Full-screen dark-void pass (2D). Call before draw_world()."""
        self._time_buf[0] = t
        self._res_buf[0] = float(pr.get_render_width())
        self._res_buf[1] = float(pr.get_render_height())
        pr.set_shader_value(self.void_shader, self._loc_time, self._time_buf,
                            pr.ShaderUniformDataType.SHADER_UNIFORM_FLOAT)
        pr.set_shader_value(self.void_shader, self._loc_res, self._res_buf,
                            pr.ShaderUniformDataType.SHADER_UNIFORM_VEC2)
        pr.begin_shader_mode(self.void_shader)
        pr.draw_rectangle(0, 0, pr.get_screen_width(), pr.get_screen_height(), pr.WHITE)
        pr.end_shader_mode()

    def draw_world(self, state: BattleState, t: float, end_mode: bool = True) -> None:
        pr.begin_mode_3d(self.camera)
        self._draw_floor()
        self._draw_grid()
        self._draw_boundary(t)
        self._draw_pylons(t)
        self._draw_spawn_marker(-SPAWN_OFFSET, TEAM_COLORS[state.player.team], t)
        self._draw_spawn_marker(+SPAWN_OFFSET, TEAM_COLORS[state.enemy.team], t)
        for orb in state.orbs:
            self._draw_orb(orb, state.elapsed)
        if end_mode:
            pr.end_mode_3d()

    @staticmethod
    def draw_blob_shadow(pos, radius: float) -> None:
        """Soft contact shadow under a fighter (fades as it rises)."""
        h = max(0.0, pos[1])
        a = int(150 / (1.0 + h * 1.5))
        r = radius * (1.0 + h * 0.15)
        for i, (rr, aa) in enumerate(((r, a * 0.45), (r * 0.7, a * 0.6), (r * 0.45, a * 0.8))):
            pr.draw_cylinder(pr.Vector3(pos[0], 0.004 + i * 0.001, pos[2]), rr, rr, 0.001, 28, (0, 0, 0, int(aa)))

    def _draw_floor(self) -> None:
        # Thick slab so the plateau edge is visible against the void.
        pr.draw_cube(pr.Vector3(0.0, -0.6, 0.0), ARENA_SIZE, 1.2, ARENA_SIZE, COLOR_FLOOR_EDGE)
        pr.draw_plane(pr.Vector3(0.0, 0.001, 0.0), pr.Vector2(ARENA_SIZE, ARENA_SIZE), COLOR_FLOOR)
        # Soft centre "spotlight" disc to give depth to the flat floor.
        for i, (r, a) in enumerate(((9.0, 14), (6.0, 14), (3.5, 16))):
            pr.draw_cylinder(pr.Vector3(0.0, 0.002 + i * 0.001, 0.0), r, r, 0.001, 48,
                             (255, 242, 220, a))

    def _draw_grid(self) -> None:
        step = 2.0
        n = int(ARENA_SIZE / step)
        for i in range(n + 1):
            p = -HALF + i * step
            c = COLOR_GRID_MAJOR if i % 4 == 0 else COLOR_GRID
            pr.draw_line_3d(pr.Vector3(p, 0.01, -HALF), pr.Vector3(p, 0.01, HALF), c)
            pr.draw_line_3d(pr.Vector3(-HALF, 0.01, p), pr.Vector3(HALF, 0.01, p), c)

    def _draw_boundary(self, t: float) -> None:
        glow = 160 + int(60 * math.sin(t * 2.0))
        c = _with_alpha(COLOR_BOUNDARY, glow)
        y = 0.03
        corners = [(-HALF, -HALF), (HALF, -HALF), (HALF, HALF), (-HALF, HALF)]
        for k in range(4):
            x0, z0 = corners[k]
            x1, z1 = corners[(k + 1) % 4]
            for dy in (0.0, 0.04, 0.08):
                pr.draw_line_3d(pr.Vector3(x0, y + dy, z0), pr.Vector3(x1, y + dy, z1), c)
        # Midline divides the two spawn halves.
        pr.draw_line_3d(pr.Vector3(0.0, 0.02, -HALF), pr.Vector3(0.0, 0.02, HALF),
                        _with_alpha(COLOR_BOUNDARY, 70))
        pr.draw_circle_3d(pr.Vector3(0.0, 0.02, 0.0), 4.0, pr.Vector3(1, 0, 0), 90.0,
                          _with_alpha(COLOR_BOUNDARY, 90))

    def _draw_pylons(self, t: float) -> None:
        for sx in (-1, 1):
            for sz in (-1, 1):
                base = pr.Vector3(sx * (HALF - 0.6), 0.0, sz * (HALF - 0.6))
                pr.draw_cylinder(base, 0.35, 0.45, 3.2, 24, (34, 30, 30, 255))
                cap = pr.Vector3(base.x, 3.35 + 0.08 * math.sin(t * 2.0 + sx + sz), base.z)
                pr.draw_sphere(cap, 0.22, _with_alpha(COLOR_BOUNDARY, 255))
                pr.draw_sphere(cap, 0.45, _with_alpha(COLOR_BOUNDARY, 50))

    def _draw_spawn_marker(self, x: float, color, t: float) -> None:
        pulse = 0.5 + 0.5 * math.sin(t * 3.0)
        pos = pr.Vector3(x, 0.03, 0.0)
        pr.draw_circle_3d(pos, 1.2, pr.Vector3(1, 0, 0), 90.0, _with_alpha(color, 220))
        pr.draw_circle_3d(pos, 1.35 + 0.15 * pulse, pr.Vector3(1, 0, 0), 90.0,
                          _with_alpha(color, 90 + 80 * pulse))
        pr.draw_cylinder(pr.Vector3(x, 0.02, 0.0), 1.2, 1.2, 0.005, 36, _with_alpha(color, 40))

    def _draw_orb(self, orb: JadeOrb, t: float) -> None:
        age = t - orb.spawned_at
        grow = min(1.0, age / 0.6)
        y = 1.0 + 0.25 * math.sin(t * 2.2 + orb.x)
        pos = pr.Vector3(orb.x, y, orb.z)
        pr.draw_sphere(pos, 0.38 * grow, COLOR_JADE)
        pr.begin_blend_mode(pr.BlendMode.BLEND_ADDITIVE)
        pr.draw_sphere(pos, 0.65 * grow, _with_alpha(COLOR_JADE, 60))
        pr.draw_sphere(pos, 1.0 * grow, _with_alpha(COLOR_JADE, 22))
        pr.end_blend_mode()
        pr.draw_circle_3d(pr.Vector3(orb.x, 0.03, orb.z), 0.9 * grow, pr.Vector3(1, 0, 0), 90.0,
                          _with_alpha(COLOR_JADE, 160))
