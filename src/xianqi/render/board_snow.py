"""Dynamic, accumulating, piece-interactive snow field for the SKY wooden chessboard.

Maintains a lightweight 160x192 GPU height/ridge texture covering both wooden plateaus:
- Falling snow steadily accumulates over exposed wood (shaped by organic wind-drift banks
  along edges/corners while capping thoughtfully so inlaid board grid lines stay readable).
- Resting pieces shelter the wood beneath their circular footprint and gather a fine rim collar.
- Moving, dragging, landing, and capturing pieces physically carve trenches/footprints through
  the snow, pushing displaced snow into raised side ridges and kicking up subtle snow puffs.
- Continued snowfall gradually drifts back into carved tracks over time.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import numpy as np
import pyray as rl
from raylib import ffi
from raylib import rl as C

from . import festive, layout

GRID_W = 160
GRID_H = 192
SNOW_PAD = 0.15
SNOW_X0 = layout.BOUNDS[0] - SNOW_PAD
SNOW_X1 = layout.BOUNDS[1] + SNOW_PAD
SNOW_Z0 = layout.BOUNDS[2] - SNOW_PAD
SNOW_Z1 = layout.BOUNDS[3] + SNOW_PAD
SNOW_BOUNDS = (
    float(SNOW_X0),
    float(SNOW_Z0),
    1.0 / max(SNOW_X1 - SNOW_X0, 1e-4),
    1.0 / max(SNOW_Z1 - SNOW_Z0, 1e-4),
)


@dataclass
class SnowPuff:
    pos: list[float]
    vel: list[float]
    life: float
    max_life: float
    size: float


def _plateau_edge_mask(wx: np.ndarray, wz: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return `(on_wood_mask, edge_bank_01)` across both Red and Black wooden plateaus."""
    on_wood = np.zeros_like(wx, dtype=np.float32)
    edge_bank = np.zeros_like(wx, dtype=np.float32)
    for x0, x1, z0, z1 in (layout.RED_PLATEAU, layout.BLACK_PLATEAU):
        inside = (wx >= x0) & (wx <= x1) & (wz >= z0) & (wz <= z1)
        if not np.any(inside):
            continue
        on_wood[inside] = 1.0
        # Distance inward from nearest plateau border (0 at wood rim -> thicker drifts on borders)
        dx = np.minimum(wx - x0, x1 - wx)
        dz = np.minimum(wz - z0, z1 - wz)
        d_edge = np.minimum(dx, dz)
        # Smooth rim drift bank peaking near borders/corners and tapering gently across inner tiles
        bank = np.clip(1.0 - d_edge / 1.85, 0.0, 1.0) ** 1.45
        edge_bank[inside] = np.maximum(edge_bank[inside], bank[inside])
    return on_wood, edge_bank


class BoardSnowField:
    """Real-time accumulating & piece-carvable snow layer for the SKY chessboard."""

    def __init__(self, seed: int = 1225, deep: bool | None = None) -> None:
        self.deep = festive.enabled() if deep is None else bool(deep)    # Christmas: a thick white blanket
        self.w = GRID_W
        self.h = GRID_H
        self._rng = random.Random(seed)

        # World coordinates at each texel center
        xs = np.linspace(SNOW_X0, SNOW_X1, self.w, dtype=np.float32)
        zs = np.linspace(SNOW_Z0, SNOW_Z1, self.h, dtype=np.float32)
        self._wx, self._wz = np.meshgrid(xs, zs)  # shape (H, W)

        self._on_wood, edge_bank = _plateau_edge_mask(self._wx, self._wz)

        # Multi-octave organic wind-sculpted drift field (wind blowing gently across +X, +Z)
        u = self._wx * 0.86 + self._wz * 0.51
        v = -self._wx * 0.51 + self._wz * 0.86
        n1 = 0.5 + 0.5 * np.sin(u * 0.72 + 1.1) * np.cos(v * 0.64 - 0.7)
        n2 = 0.5 + 0.5 * np.sin(u * 1.65 - v * 1.15 + 2.4)
        n3 = 0.5 + 0.5 * np.cos(self._wx * 2.8 + self._wz * 2.3 + 0.5)
        drift = np.clip(n1 * 0.52 + n2 * 0.32 + n3 * 0.16, 0.0, 1.0).astype(np.float32)

        # Natural patchy cap: outer edges & corners gather lush drifts (up to 0.86), while inner
        # squares hold organic drifted patches (0.18..0.54) so wood grain & gold grid lines breathe!
        patchy = np.clip((drift - 0.18) / 0.82, 0.0, 1.0) ** 1.25
        self.max_cap = np.clip(0.16 + 0.40 * patchy + 0.36 * edge_bank, 0.0, 0.88).astype(np.float32)
        if self.deep:
            self.max_cap = np.clip(0.44 + 0.32 * patchy + 0.34 * edge_bank, 0.0, 1.0).astype(np.float32)
        self.max_cap *= self._on_wood

        # Gentle accumulation rate so falling snow visibly builds up over a multi-minute match
        self._accum_rate = (0.0055 + 0.0075 * drift + 0.007 * edge_bank).astype(np.float32) * self._on_wood
        if self.deep:
            self._accum_rate *= 2.2

        # Live snow state buffers:
        #   depth: 0..1 snow thickness on wood
        #   ridge: 0.5 neutral, >0.5 pushed-up snowbank ridge, <0.5 carved trench wall
        #   fresh: 0..1 recent disturbance highlight (fades as fresh snow settles)
        self.depth = (self.max_cap * (0.86 if self.deep else 0.48)).astype(np.float32)
        self.ridge = np.full((self.h, self.w), 0.5, dtype=np.float32)
        self.fresh = np.zeros((self.h, self.w), dtype=np.float32)

        self._rgba = np.zeros((self.h, self.w, 4), dtype=np.uint8)
        self._rgba[:, :, 3] = 255
        self._tex = None
        self._dirty = True
        self._upload_accum = 0.0
        self._snow_accum_dt = 0.0
        self._prev_pos: dict[int, tuple[float, float, float]] = {}
        self._rest_key: tuple = ()
        self._rest_under_mask: np.ndarray | None = None
        self._rest_collar_mask: np.ndarray | None = None
        self.puffs: list[SnowPuff] = []
        self._seeded = False

    def seed_pieces(self, positions: list[tuple[float, float]]) -> None:
        """Pre-clear footprints under initial pieces and add subtle settled rims around them."""
        for wx, wz in positions:
            self._stamp_resting_footprint(wx, wz)
        self._seeded = True
        self._dirty = True

    def _roi_slice(self, wx: float, wz: float, radius: float) -> tuple[slice, slice] | None:
        inv_w = SNOW_BOUNDS[2]
        inv_h = SNOW_BOUNDS[3]
        cx = (wx - SNOW_X0) * inv_w * (self.w - 1)
        cz = (wz - SNOW_Z0) * inv_h * (self.h - 1)
        rx = radius * inv_w * (self.w - 1) + 2.0
        rz = radius * inv_h * (self.h - 1) + 2.0
        ix0 = max(0, int(math.floor(cx - rx)))
        ix1 = min(self.w, int(math.ceil(cx + rx)) + 1)
        iz0 = max(0, int(math.floor(cz - rz)))
        iz1 = min(self.h, int(math.ceil(cz + rz)) + 1)
        if ix0 >= ix1 or iz0 >= iz1:
            return None
        return (slice(iz0, iz1), slice(ix0, ix1))

    def _stamp_resting_footprint(self, wx: float, wz: float, radius: float = 0.42) -> None:
        roi = self._roi_slice(wx, wz, radius * 1.55)
        if roi is None:
            return
        dx = self._wx[roi] - wx
        dz = self._wz[roi] - wz
        d = np.sqrt(dx * dx + dz * dz)
        wood = self._on_wood[roi]
        # Bare wood circle directly under the piece
        clear = np.clip((radius * 0.96 - d) / 0.09, 0.0, 1.0)
        self.depth[roi] *= (1.0 - clear * 0.92)
        # Subtle settled snow collar around the piece base
        rim = np.exp(-((d - radius * 1.12) / 0.11) ** 2) * wood
        self.depth[roi] = np.minimum(self.max_cap[roi] + 0.10, self.depth[roi] + rim * 0.14)
        self.ridge[roi] = np.clip(self.ridge[roi] + rim * 0.16 - clear * 0.10, 0.0, 1.0)

    def carve_point(
        self,
        wx: float,
        wz: float,
        radius: float = 0.44,
        strength: float = 0.85,
        dir_xz: tuple[float, float] = (0.0, 0.0),
    ) -> float:
        """Carve snow at `(wx, wz)` and push displaced snow into a raised outer ridge.

        Returns the approximate amount of displaced snow (useful for spawning snow puffs).
        """
        if strength <= 0.01:
            return 0.0
        outer_r = radius * 1.65
        roi = self._roi_slice(wx, wz, outer_r)
        if roi is None:
            return 0.0
        wood = self._on_wood[roi]
        if not np.any(wood > 0.5):
            return 0.0

        dx = self._wx[roi] - wx
        dz = self._wz[roi] - wz
        d = np.sqrt(dx * dx + dz * dz)

        # Smooth carved trench profile inside `radius`
        trench = np.clip(1.0 - (d / max(radius, 0.05)) ** 2, 0.0, 1.0) ** 0.75
        trench *= wood
        cur_depth = self.depth[roi]
        removed = cur_depth * trench * min(1.0, strength)
        mean_removed = float(np.mean(removed[trench > 0.2])) if np.any(trench > 0.2) else 0.0
        self.depth[roi] = np.maximum(0.0, cur_depth - removed)

        # Push displaced snow outward into a raised puffy ridge along the edges of the track
        rim = np.exp(-((d - radius * 1.15) / (radius * 0.30)) ** 2) * wood
        # Slightly bias pushed ridge forward/sideways along motion direction if moving
        dir_len = math.hypot(dir_xz[0], dir_xz[1])
        if dir_len > 1e-3:
            ux, uz = dir_xz[0] / dir_len, dir_xz[1] / dir_len
            inv_d = 1.0 / np.maximum(d, 1e-4)
            # Peak snowbanks along perpendicular flanks + leading plow edge, leave wake behind open
            dot_fwd = (dx * ux + dz * uz) * inv_d
            wake_open = np.clip(0.65 + 0.55 * dot_fwd, 0.12, 1.15)
            rim = rim * wake_open

        push = mean_removed * 0.72 * min(1.0, strength)
        if push > 0.002:
            self.depth[roi] = np.minimum(1.0, self.depth[roi] + rim * push * 1.45)
            self.ridge[roi] = np.clip(self.ridge[roi] + rim * (0.28 * min(1.0, push * 2.6 + 0.25)), 0.0, 1.0)

        # Depress ridge inside carved track so lighting carves crisp shadowed walls
        self.ridge[roi] = np.clip(self.ridge[roi] - trench * 0.26 * strength, 0.0, 1.0)
        self.fresh[roi] = np.clip(self.fresh[roi] + np.maximum(trench, rim) * 0.65 * strength, 0.0, 1.0)
        self._dirty = True
        return mean_removed

    def carve_segment(
        self,
        x0: float,
        z0: float,
        x1: float,
        z1: float,
        radius: float = 0.44,
        strength: float = 0.85,
    ) -> float:
        """Continuously carve a smooth furrow from `(x0, z0)` to `(x1, z1)` without gaps."""
        dx, dz = x1 - x0, z1 - z0
        dist = math.hypot(dx, dz)
        if dist < 1e-4:
            return self.carve_point(x1, z1, radius=radius, strength=strength)
        step_len = max(0.09, radius * 0.26)
        steps = max(1, min(28, int(math.ceil(dist / step_len))))
        peak_disp = 0.0
        for i in range(1, steps + 1):
            u = i / steps
            disp = self.carve_point(
                x0 + dx * u,
                z0 + dz * u,
                radius=radius,
                strength=strength,
                dir_xz=(dx, dz),
            )
            if disp > peak_disp:
                peak_disp = disp
        return peak_disp

    def stamp_impact(
        self,
        wx: float,
        wz: float,
        radius: float = 0.56,
        strength: float = 0.95,
        dir_xz: tuple[float, float] = (0.0, 0.0),
        quality_tier: int = 2,
    ) -> None:
        """Stamp a crisp circular landing or capture-shatter crater into the board snow."""
        disp = self.carve_point(wx, wz, radius=radius, strength=strength, dir_xz=dir_xz)
        puff_cap = (4, 8, 14, 18)[max(0, min(3, int(quality_tier)))]
        n_puffs = int(round(puff_cap * min(1.0, 0.45 + disp * 2.2) * min(1.2, radius / 0.46)))
        self._spawn_puffs(wx, wz, count=n_puffs, speed=1.35 * (radius / 0.46), spread=radius * 0.65)

    def debris_contacts(self, contacts, quality_tier: int = 2) -> None:
        """Broken wood hitting the board: every splinter digs its own dent and kicks up powder.

        `contacts` are `(x, z, size, speed, vx, vz)` from DebrisSystem.update()."""
        cap = (6, 10, 16, 20)[max(0, min(3, int(quality_tier)))]
        for x, z, size, speed, vx, vz in sorted(contacts, key=lambda c: -c[2] * c[3])[:cap]:
            hit = min(1.0, speed / 4.5)
            r = min(0.34, 0.09 + size * 0.62)
            disp = self.carve_point(x, z, radius=r, strength=0.35 + 0.55 * hit, dir_xz=(vx, vz))
            if disp > 0.04 and hit > 0.15:
                self._spawn_puffs(x, z, count=1 + int(hit * (1 + quality_tier) * 0.9), speed=0.45 + 0.75 * hit, spread=r)

    def _spawn_puffs(
        self,
        wx: float,
        wz: float,
        count: int,
        speed: float = 1.0,
        spread: float = 0.35,
    ) -> None:
        if count <= 0 or len(self.puffs) > 90:
            return
        for _ in range(count):
            ang = self._rng.uniform(0.0, math.tau)
            r = self._rng.uniform(0.15, 1.0) * spread
            spd = self._rng.uniform(0.45, 1.15) * speed
            ml = self._rng.uniform(0.42, 0.95)
            self.puffs.append(SnowPuff(
                pos=[wx + math.cos(ang) * r, layout.BOARD_TOP + 0.05, wz + math.sin(ang) * r],
                vel=[math.cos(ang) * spd + 0.25, self._rng.uniform(0.45, 1.25), math.sin(ang) * spd + 0.12],
                life=ml,
                max_life=ml,
                size=self._rng.uniform(0.10, 0.24),
            ))

    def _rebuild_resting_masks(self, resting_coords: list[tuple[float, float]]) -> None:
        """Rebuild cached resting-piece shelter & collar masks only when resting piece layout changes."""
        under = np.zeros((self.h, self.w), dtype=bool)
        collar = np.zeros((self.h, self.w), dtype=bool)
        r_under2 = 0.39 * 0.39
        r_c0 = 0.41 * 0.41
        r_c1 = 0.55 * 0.55
        for x, z in resting_coords:
            roi = self._roi_slice(x, z, 0.56)
            if roi is None:
                continue
            dx = self._wx[roi] - x
            dz = self._wz[roi] - z
            d2 = dx * dx + dz * dz
            under[roi] |= (d2 < r_under2)
            collar[roi] |= (d2 >= r_c0) & (d2 <= r_c1) & (self._on_wood[roi] > 0.5)
        self._rest_under_mask = under
        self._rest_collar_mask = collar

    def step(self, dt: float, visuals, quality_tier: int = 2) -> None:
        """Advance live snow accumulation, piece sheltering, movement carving, and snow puffs."""
        dt = min(max(float(dt), 0.0), 0.1)
        if dt <= 0.0:
            return

        if not self._seeded and visuals:
            self.seed_pieces([(v.pos[0], v.pos[2]) for v in visuals if v.sq[0] >= 0])

        # 1. Track every visible piece: instant carving for moving pieces, cached masks for resting pieces
        live_ids: set[int] = set()
        resting: list[tuple[float, float]] = []
        rest_sig: list[tuple[int, int]] = []
        prev_pos = self._prev_pos
        hypot = math.hypot
        for v in visuals:
            vid = id(v)
            live_ids.add(vid)
            x, y, z = float(v.pos[0]), float(v.pos[1]) + float(getattr(v, "lift", 0.0)), float(v.pos[2])
            prev = prev_pos.get(vid)
            prev_pos[vid] = (x, y, z)

            if prev is not None:
                px, py, pz = prev
                move_xz = hypot(x - px, z - pz)
                if move_xz > 0.012 and min(y, py) < 1.25:
                    avg_y = 0.5 * (y + py)
                    prox = max(0.24, min(1.0, 1.0 - avg_y / 1.15))
                    disp = self.carve_segment(px, pz, x, z, radius=0.44, strength=0.92 * prox)
                    if disp > 0.05 and quality_tier >= 1 and self._rng.random() < min(0.85, move_xz * 2.8):
                        self._spawn_puffs(x, z, count=1 if quality_tier == 1 else 2, speed=0.85, spread=0.32)
                    continue
            if y < 0.14 and v.sq[0] >= 0:
                resting.append((x, z))
                rest_sig.append((int(round(x * 100.0)), int(round(z * 100.0))))

        # Clean up removed pieces from tracking map
        if len(prev_pos) > len(live_ids):
            for k in list(prev_pos.keys()):
                if k not in live_ids:
                    del prev_pos[k]

        # 2. Batched snowfall accumulation synced with texture upload cadence (~16 Hz when idle).
        # Avoids recomputing 160x192 NumPy arrays + 64 ROI scans 4x per GPU upload while preserving
        # exact integrated snowfall rate and instant 60 FPS piece carving above.
        self._snow_accum_dt += dt
        cadence = (0.10, 0.08, 0.06, 0.06)[max(0, min(3, int(quality_tier)))]
        if self._snow_accum_dt >= cadence:
            sdt = self._snow_accum_dt
            self._snow_accum_dt = 0.0
            rk = tuple(rest_sig)
            if rk != self._rest_key:
                self._rest_key = rk
                if resting:
                    self._rebuild_resting_masks(resting)
                else:
                    self._rest_under_mask = None
                    self._rest_collar_mask = None

            gap = np.maximum(0.0, self.max_cap - self.depth)
            self.depth += gap * self._accum_rate * sdt
            self.ridge += (0.5 - self.ridge) * (0.025 * sdt)
            self.fresh = np.maximum(0.0, self.fresh - 0.045 * sdt)

            if self._rest_under_mask is not None:
                u_mask = self._rest_under_mask
                self.depth[u_mask] = np.maximum(0.0, self.depth[u_mask] - self._accum_rate[u_mask] * (sdt * 1.15))
                c_mask = self._rest_collar_mask
                self.depth[c_mask] = np.minimum(self.max_cap[c_mask] + 0.12, self.depth[c_mask] + 0.0045 * sdt)
            self._dirty = True

        # 3. Advance airborne snow puffs kicked up by pieces
        if self.puffs:
            alive: list[SnowPuff] = []
            drag = 1.0 - min(1.0, 1.8 * dt)
            for p in self.puffs:
                p.life -= dt
                if p.life <= 0.0:
                    continue
                p.vel[1] -= 2.4 * dt
                p.vel[0] *= drag
                p.vel[2] *= drag
                p.pos[0] += p.vel[0] * dt
                p.pos[1] = max(layout.BOARD_TOP + 0.02, p.pos[1] + p.vel[1] * dt)
                p.pos[2] += p.vel[2] * dt
                alive.append(p)
            self.puffs = alive

        self._upload_accum += dt
        if self._upload_accum >= 0.06:
            self._dirty = True

    def sync_texture(self) -> None:
        """Upload the updated snow field to the GPU texture (throttled when idle, instant on carve)."""
        if self._tex is None:
            img = rl.gen_image_color(self.w, self.h, rl.Color(0, 128, 0, 255))
            self._tex = rl.load_texture_from_image(img)
            rl.unload_image(img)
            rl.set_texture_filter(self._tex, rl.TEXTURE_FILTER_BILINEAR)
            rl.set_texture_wrap(self._tex, rl.TEXTURE_WRAP_CLAMP)
            self._dirty = True
        if not self._dirty:
            return
        self._rgba[:, :, 0] = np.clip(self.depth * 255.0, 0.0, 255.0).astype(np.uint8)
        self._rgba[:, :, 1] = np.clip(self.ridge * 255.0, 0.0, 255.0).astype(np.uint8)
        self._rgba[:, :, 2] = np.clip(self.fresh * 255.0, 0.0, 255.0).astype(np.uint8)
        buf = np.ascontiguousarray(self._rgba)
        C.UpdateTexture(self._tex, ffi.cast("const void *", ffi.from_buffer(buf)))
        self._dirty = False
        self._upload_accum = 0.0

    def bind(self, slot: int) -> bool:
        """Sync and bind the live snow texture to GPU texture unit `slot`."""
        self.sync_texture()
        if self._tex is None or getattr(self._tex, "id", 0) == 0:
            return False
        C.rlActiveTextureSlot(slot)
        C.rlEnableTexture(self._tex.id)
        C.rlActiveTextureSlot(0)
        return True

    def draw_puffs(self, cam, puff_tex) -> None:
        """Render soft white airborne snow puffs kicked up by moving/landing/capturing pieces."""
        if not self.puffs or puff_tex is None:
            return
        rl.rl_draw_render_batch_active()
        rl.rl_disable_depth_mask()
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        for p in self.puffs:
            t = max(0.0, min(1.0, p.life / max(p.max_life, 1e-4)))
            alpha = int(min(220, (t ** 0.7) * 195))
            sz = p.size * (1.0 + (1.0 - t) * 0.95)
            rl.draw_billboard(
                cam, puff_tex, rl.Vector3(p.pos[0], p.pos[1], p.pos[2]), sz,
                rl.Color(242, 248, 255, alpha),
            )
        rl.rl_draw_render_batch_active()
        rl.end_blend_mode()
        rl.rl_enable_depth_mask()

    def unload(self) -> None:
        if self._tex is not None:
            rl.unload_texture(self._tex)
            self._tex = None
        self.puffs.clear()
        self._prev_pos.clear()
