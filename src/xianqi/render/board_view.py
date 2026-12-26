"""3D dual-plateau board: plateaus, pieces, move animation, markers & picking.

BoardView is purely presentational. It mirrors a `Board` (via `sync`) and
animates `MoveRecord`s handed to it (via `play`); it never decides legality.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Optional

import pyray as rl

from .. import config
from ..game import Board, Kind, MoveRecord, Piece, Side
from . import layout
from .board_snow import BoardSnowField
from .debris import DebrisSystem
from .splash import SplashSystem
from .environment import Env
from ..core.tween import damp, ease_in_out

H = config.PIECE_HEIGHT
MARK_Y = 0.006


@dataclass
class PieceVisual:
    piece: Piece
    sq: tuple[int, int]
    pos: list
    uv: tuple
    lift: float = 0.0
    glow: float = 0.0
    anim_from: Optional[tuple] = None
    anim_to: Optional[tuple] = None
    anim_t: float = 0.0
    anim_dur: float = 0.0
    hop: float = 0.0
    victim: Optional["PieceVisual"] = None
    victim_hit: bool = False
    promote_to: Optional[Piece] = None
    flash: float = 0.0
    bob_phase: float = field(default_factory=lambda: random.uniform(0, 6.28))

    @property
    def animating(self) -> bool:
        return self.anim_to is not None


@dataclass
class Markers:
    hover: Optional[tuple] = None
    selected: Optional[tuple] = None
    moves: list = field(default_factory=list)       # quiet targets
    captures: list = field(default_factory=list)    # capture targets
    last_move: Optional[tuple] = None               # (src, dst)
    check: Optional[tuple] = None                   # general square in check
    duel_target: Optional[tuple] = None             # Flying General target
    peer_hover: Optional[tuple] = None
    peer_selected: Optional[tuple] = None
    landing: Optional[tuple] = None                 # drag drop would land here (CLAUDE.md 12.3)
    landing_return: bool = False                    # ...and it is the origin (piece returns)
    local_color: tuple = (1.0, 0.78, 0.36)
    peer_color: tuple = (0.0, 0.9, 1.0)


class BoardView:
    def __init__(self, env: Env = Env.SEA) -> None:
        self.env = env
        self.quality_tier = 2
        self.visuals: list[PieceVisual] = []
        self.debris = DebrisSystem(env)
        self.splash = SplashSystem(env)
        self.snow: Optional[BoardSnowField] = BoardSnowField() if env is Env.SKY else None
        self.markers = Markers()
        self.drag: Optional[tuple] = None   # (square, (world x, world z)) while a piece is being dragged
        self.duel_intro: Optional[dict] = None
        self.events: list[tuple] = []   # ("impact"|"landed"|"promoted"|"splash", record)
        self._pending_records: list[tuple] = []   # (record, drop hint)
        self._active: Optional[tuple[PieceVisual, MoveRecord]] = None
        self.time = 0.0

    # -- state mirroring ------------------------------------------------------
    @staticmethod
    def world_pos(sq) -> list:
        x, z = layout.world_xz(*sq)
        return [x, layout.BOARD_TOP, z]

    def set_env(self, env: Env) -> None:
        self.env = self.debris.env = self.splash.env = env
        if env is Env.SKY:
            if self.snow is None:
                self.snow = BoardSnowField()
                if self.visuals:
                    self.snow.seed_pieces([(v.pos[0], v.pos[2]) for v in self.visuals if v.sq[0] >= 0])
        elif self.snow is not None:
            self.snow.unload()
            self.snow = None

    def new_round(self, board: Board) -> None:
        """Fresh match: residue and lingering effects are swept away (12.4)."""
        self.debris.clear_residue()
        self.splash.clear()
        if self.snow is not None:
            self.snow.unload()
            self.snow = BoardSnowField() if self.env is Env.SKY else None
        self.sync(board)

    def sync(self, board: Board) -> None:
        self._pending_records.clear()
        self._active = None
        self.duel_intro = None
        rng = random.Random(7)
        self.visuals = [
            PieceVisual(piece=p, sq=(x, y), pos=self.world_pos((x, y)), uv=(rng.random(), rng.random()))
            for x, y, p in board.pieces()
        ]
        if self.snow is not None and not self.snow._seeded:
            self.snow.seed_pieces([(v.pos[0], v.pos[2]) for v in self.visuals if v.sq[0] >= 0])

    def unload(self) -> None:
        if self.snow is not None:
            self.snow.unload()
            self.snow = None

    def visual_at(self, sq) -> Optional[PieceVisual]:
        for v in self.visuals:
            if v.sq == sq:
                return v
        return None

    def play(self, record: MoveRecord, drop=None) -> None:
        """Queue a move animation (moves play strictly in order). `drop` is the
        world (x, z) where a sea-cast piece was released, if known."""
        self._pending_records.append((record, drop))

    @property
    def busy(self) -> bool:
        return self._active is not None or bool(self._pending_records) or bool(self.splash.fallers)

    def _start(self, rec: MoveRecord, drop=None) -> None:
        mover = self.visual_at(rec.move.src)
        if mover is None:
            return
        if rec.drowned:
            if self.drag is not None and self.drag[0] == rec.move.src:
                self.drag = None
            tx, tz = layout.sea_point(*(drop if drop is not None else (mover.pos[0], mover.pos[2])))
            mover.anim_from = tuple(mover.pos)
            mover.anim_to = (tx, 0.45, tz)
            dist = math.dist((mover.pos[0], mover.pos[2]), (tx, tz))
            mover.anim_dur = 0.22 if dist < 0.6 else min(0.7, 0.3 + 0.05 * dist)
            mover.anim_t = 0.0
            mover.hop = 0.15 if dist < 0.6 else 0.5 + min(0.8, 0.08 * dist)
            mover.victim = None
            mover.promote_to = None
            mover.sq = (-50, -50)
            self._active = (mover, rec)
            return
        victim = self.visual_at(rec.move.dst)
        mover.anim_from = tuple(mover.pos)
        mover.anim_to = tuple(self.world_pos(rec.move.dst))
        dist = math.dist(mover.anim_from, mover.anim_to)
        mover.anim_dur = min(0.85, 0.36 + 0.06 * dist)
        mover.anim_t = 0.0
        mover.hop = 0.35 + min(1.1, 0.12 * dist) + (0.4 if victim else 0.0)
        mover.victim = victim
        mover.victim_hit = False
        mover.promote_to = Piece(Kind.QUEEN, rec.piece.side) if rec.promoted else None
        mover.sq = rec.move.dst
        if victim is not None:
            victim.sq = (-99, -99)  # no longer addressable
        self._active = (mover, rec)

    def _step_anim(self, v: PieceVisual, rec: MoveRecord, dt: float) -> None:
        v.anim_t = min(v.anim_dur, v.anim_t + dt)
        k = v.anim_t / v.anim_dur if v.anim_dur > 0 else 1.0
        e = ease_in_out(k)
        a, b = v.anim_from, v.anim_to
        v.pos = [a[0] + (b[0] - a[0]) * e, a[1] + math.sin(k * math.pi) * v.hop, a[2] + (b[2] - a[2]) * e]
        if v.victim is not None and not v.victim_hit and k >= 0.78:
            v.victim_hit = True
            dx, dz = b[0] - a[0], b[2] - a[2]
            L = math.hypot(dx, dz) or 1.0
            loser = v.victim if rec.captured is not None else v
            self.debris.shatter(loser.pos, (dx / L * 3.0, 0.0, dz / L * 3.0), loser.piece.side,
                                quality_tier=self.quality_tier)
            if self.snow is not None:
                self.snow.stamp_impact(
                    loser.pos[0], loser.pos[2], radius=0.92, strength=1.0,
                    dir_xz=(dx / L, dz / L), quality_tier=self.quality_tier,
                )
            if rec.captured is not None:
                self.visuals.remove(v.victim)
            self.events.append(("impact", rec))
        if k >= 1.0 and rec.drowned:
            dx, dz = b[0] - a[0], b[2] - a[2]
            L = math.hypot(dx, dz) or 1.0
            self.splash.drop(v.piece, b, (dx / L * 1.6, 1.2, dz / L * 1.6), v.uv)
            if v in self.visuals:
                self.visuals.remove(v)
            self.events.append(("splash", rec))
            self._active = None
            return
        if k >= 1.0:
            v.pos = list(b)
            v.anim_from = v.anim_to = None
            if v.victim is not None and rec.captured is None and v in self.visuals:
                self.visuals.remove(v)  # attacker fell in the duel; defender holds
                v.victim.sq = rec.move.dst
            v.victim = None
            if v.promote_to is not None:
                v.piece = v.promote_to
                v.promote_to = None
                v.flash = 1.0
                self.events.append(("promoted", rec))
            if self.snow is not None:
                self.snow.stamp_impact(
                    b[0], b[2], radius=0.50, strength=0.92,
                    quality_tier=self.quality_tier,
                )
            self.events.append(("landed", rec))
            self._active = None

    # -- per-frame --------------------------------------------------------------
    def update(self, dt: float) -> list[tuple]:
        self.time += dt
        if self._active is None and self._pending_records:
            self._start(*self._pending_records.pop(0))
        if self._active is not None:
            # Catch up quickly if several moves are queued (e.g. after a resync burst).
            speed = 1.0 + 1.5 * len(self._pending_records)
            self._step_anim(*self._active, dt * speed)
        sel = self.markers.selected
        dragged = self.drag[0] if self.drag else None
        for v in self.visuals:
            if not v.animating and v.sq[0] >= 0:   # negative squares = doomed victims
                if v.sq == dragged:
                    gx, gz = self.drag[1]
                    goal = (gx, 0.55, gz)
                    rate = 22.0
                else:
                    goal = self.world_pos(v.sq)
                    rate = 12.0
                v.pos = [damp(v.pos[i], goal[i], rate, dt) for i in range(3)]
            target_lift = 0.0 if v.sq == dragged else 0.14 if (sel is not None and v.sq == sel) else (0.05 if v.sq == self.markers.hover else 0.0)
            v.lift = damp(v.lift, target_lift, 14.0, dt)
            v.glow = damp(v.glow, 1.0 if v.sq == sel else 0.0, 10.0, dt)
            v.flash = max(0.0, v.flash - dt * 1.2)
        self.debris.update(dt)
        self.splash.update(dt)
        if self.snow is not None:
            if self.debris.contacts:
                self.snow.debris_contacts(self.debris.contacts, quality_tier=self.quality_tier)
            self.snow.step(dt, self.visuals, quality_tier=self.quality_tier)
        ev, self.events = self.events, []
        return ev

    # -- drawing ----------------------------------------------------------------
    def _intro_state(self) -> tuple[float, Optional[set]]:
        if self.duel_intro is None:
            return 1.0, None
        p = self.duel_intro["progress"]
        u = max(0.0, min(1.0, (p - 0.15) / 0.57))
        fade = 1.0 - u * u * (3.0 - 2.0 * u)
        return fade, set(self.duel_intro["sqs"])

    def _piece_transform(self, v: PieceVisual):
        if self.duel_intro is not None and v.sq in self.duel_intro["sqs"]:
            intro = self.duel_intro
            p = intro["progress"]
            e = ease_in_out(p)
            is_left = (v.sq == intro["left_sq"])
            start = intro["left_start"] if is_left else intro["right_start"]
            goal = intro["left_goal"] if is_left else intro["right_goal"]
            x = start[0] + (goal[0] - start[0]) * e
            y = start[1] + (goal[1] - start[1]) * e + math.sin(p * math.pi) * 0.55
            z = start[2] + (goal[2] - start[2]) * e
            base_rot = math.pi if v.piece.side is Side.BLACK else 0.0
            d_rot = (intro["cam_yaw"] - base_rot + math.pi) % (2.0 * math.pi) - math.pi
            rot = base_rot + d_rot * e
            tilt = layout.HANDOFF_TILT * e
            rx, ry, rz = intro["right_xz"]
            m = rl.matrix_rotate_y(rot)
            m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(rx, ry, rz), tilt))
            return rl.matrix_multiply(m, rl.matrix_translate(x, y, z))
        x, y, z = v.pos
        bob = math.sin(self.time * 1.4 + v.bob_phase) * 0.012 * (v.lift > 0.02)
        rot = math.pi if v.piece.side is Side.BLACK else 0.0
        m = rl.matrix_rotate_y(rot)
        if v.animating:
            tilt = math.sin((v.anim_t / max(v.anim_dur, 1e-3)) * math.pi) * 0.25
            dx = v.anim_to[0] - v.anim_from[0]
            dz = v.anim_to[2] - v.anim_from[2]
            L = math.hypot(dx, dz) or 1.0
            m = rl.matrix_multiply(m, rl.matrix_rotate(rl.Vector3(dz / L, 0.0, -dx / L), -tilt))
        return rl.matrix_multiply(m, rl.matrix_translate(x, y + v.lift + bob, z))

    def draw_depth(self, assets) -> None:
        fade_alpha, duel_sqs = self._intro_state()
        if fade_alpha > 0.02:
            assets.red_plateau.draw(assets.depth_mat, rl.matrix_identity())
            assets.black_plateau.draw(assets.depth_mat, rl.matrix_identity())
        for v in self.visuals:
            if duel_sqs is not None and fade_alpha <= 0.02 and v.sq not in duel_sqs:
                continue
            assets.mesh_for(v.piece.kind).draw(assets.depth_mat, self._piece_transform(v))
        if fade_alpha > 0.02:
            self.debris.draw_depth(assets)
            self.splash.draw_depth(assets)

    def draw_opaque(self, assets) -> None:
        r = config.PIECE_RADIUS
        tier = max(0, min(3, int(getattr(assets, "quality_tier", 2))))
        discs = [
            (v.pos[0], v.pos[1] + v.lift, v.pos[2], r if v.piece.side is Side.RED else -r)
            for v in self.visuals
        ]
        mk = self.markers
        lc, pc = mk.local_color, mk.peer_color
        emitters: list[tuple[tuple[float, float, float, float], tuple[float, float, float, float]]] = []
        fade_alpha, duel_sqs = self._intro_state()

        if getattr(assets, "ray_tracing", False) and duel_sqs is None:
            pulse = 0.72 + 0.28 * math.sin(self.time * 4.5)
            emit_cap = (12, 18, 32, 32)[tier]
            for v in self.visuals:
                if v.glow > 0.02 or v.flash > 0.02:
                    str_g = max(v.glow * pulse * 1.45, v.flash * 1.8)
                    emitters.append((
                        (v.pos[0], v.pos[1] + v.lift + H * 0.55, v.pos[2], 0.44),
                        (lc[0], lc[1], lc[2], str_g),
                    ))
            if mk.peer_selected:
                px, pz = layout.world_xz(*mk.peer_selected)
                emitters.append((
                    (px, layout.BOARD_TOP + H * 0.65, pz, 0.44),
                    (pc[0], pc[1], pc[2], 1.15 * pulse),
                ))
            if mk.landing is not None and not mk.landing_return:
                lx, lz = layout.world_xz(*mk.landing)
                emitters.append((
                    (lx, layout.BOARD_TOP + 0.06, lz, 0.34),
                    (lc[0], lc[1], lc[2], 1.40 * pulse),
                ))
            for sq in mk.captures:
                cx, cz = layout.world_xz(*sq)
                emitters.append((
                    (cx, layout.BOARD_TOP + 0.08, cz, 0.36),
                    (1.0, 0.20, 0.28, 1.35 * pulse),
                ))
            if mk.check:
                kx, kz = layout.world_xz(*mk.check)
                emitters.append((
                    (kx, layout.BOARD_TOP + 0.08, kz, 0.38),
                    (1.0, 0.14, 0.22, 1.50 * pulse),
                ))
            if mk.duel_target:
                dx, dz = layout.world_xz(*mk.duel_target)
                emitters.append((
                    (dx, layout.BOARD_TOP + 0.10, dz, 0.38),
                    (1.0, 0.14, 0.22, 1.45 * pulse),
                ))
            for sq in mk.moves:
                if len(emitters) >= emit_cap:
                    break
                mx, mz = layout.world_xz(*sq)
                emitters.append((
                    (mx, layout.BOARD_TOP + 0.035, mz, 0.16),
                    (lc[0], lc[1], lc[2], 1.30 * pulse),
                ))
            emitters = emitters[:emit_cap]

        assets.set_sdf_scene(discs=[] if fade_alpha <= 0.02 else discs, emitters=emitters)
        w = assets.wood
        ident = rl.matrix_identity()
        w.set_float("u_overlayEmissive", 0.30)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))
        w.set_vec("u_uvScale", (1.0, 1.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))

        if fade_alpha > 0.01:
            fading = fade_alpha < 0.999
            if fading:
                w.set_float("u_alpha", fade_alpha)
                rl.rl_disable_depth_mask()
                rl.begin_blend_mode(rl.BLEND_ALPHA)
            assets.red_plateau.draw(assets.plateau_mat[Side.RED], ident)
            assets.black_plateau.draw(assets.plateau_mat[Side.BLACK], ident)
            # Board self-glow applies strictly to the chessboard plateaus, not the pieces themselves
            w.set_float("u_boardFocusStrength", 0.0)
            for v in self.visuals:
                if duel_sqs is not None and v.sq in duel_sqs:
                    continue
                g = v.glow * (0.65 + 0.35 * math.sin(self.time * 5.0)) * 0.22 + v.flash * 0.85
                w.set_float("u_overlayEmissive", 0.55 + v.glow * 0.42)
                w.set_vec("u_emissive", (lc[0] * g, lc[1] * g * 0.82, lc[2] * g * 0.52))
                w.set_vec("u_uvOffset", v.uv)
                assets.draw_piece(v.piece.kind, v.piece.side, self._piece_transform(v))
            if fading:
                rl.end_blend_mode()
                rl.rl_enable_depth_mask()
                w.set_float("u_alpha", 1.0)

        if duel_sqs is not None:
            w.set_float("u_boardFocusStrength", 0.0)
            p = float(self.duel_intro["progress"])
            charge = p * p
            for v in self.visuals:
                if v.sq not in duel_sqs:
                    continue
                # Preserve authentic carved wood material in mid-air; only softly brighten the engraved glyph inlay
                w.set_float("u_overlayEmissive", 0.55 + 0.55 * charge)
                w.set_vec("u_emissive", (0.0, 0.0, 0.0))
                w.set_vec("u_uvOffset", v.uv)
                assets.draw_piece(v.piece.kind, v.piece.side, self._piece_transform(v))

        w.set_float("u_alpha", 1.0)
        w.set_float("u_overlayEmissive", 0.55)
        w.set_vec("u_emissive", (0.0, 0.0, 0.0))
        w.set_vec("u_uvOffset", (0.0, 0.0))
        if fade_alpha > 0.02:
            self.debris.draw_opaque(assets)
            self.splash.draw_opaque(assets)
            rl.rl_disable_depth_mask()
            self.splash.draw_under_water(assets)
            rl.rl_enable_depth_mask()

    def _mark(self, assets, sq, style: int, color, intensity: float = 1.0, scale: float = 1.0, y: float = MARK_Y) -> None:
        x, z = layout.world_xz(*sq)
        m = assets.marker
        m.set_int("u_style", style)
        m.set_vec("u_color", color)
        m.set_float("u_intensity", intensity)
        t = rl.matrix_multiply(rl.matrix_scale(scale, 1.0, scale), rl.matrix_translate(x, y, z))
        assets.quad.draw(assets.marker_mat, t)

    def _draw_piece_beam(self, assets, x: float, z: float, color, height: float, radius: float, intensity: float) -> None:
        sh = getattr(assets, "light_beam", None)
        mesh = getattr(assets, "sky_beam_mesh", None)
        mat = getattr(assets, "sky_beam_mat", None)
        if sh is None or not sh.valid or mesh is None or mat is None or intensity <= 0.005:
            return
        sh.set_vec("u_viewPos", assets.cam_view_pos)
        sh.set_float("u_time", self.time)
        sh.set_float("u_yMin", 0.0)
        sh.set_float("u_yMax", max(height, 1.0))
        sh.set_int("u_hdrMode", 1 if getattr(assets, "hdr_mode", False) else 0)
        sh.set_vec("u_beamColor", color)
        sh.set_vec("u_coreColor", (1.0, 0.96, 0.86))
        sh.set_float("u_beamIntensity", intensity)
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        rl.rl_disable_backface_culling()
        xf = rl.matrix_multiply(
            rl.matrix_scale(radius / 0.54, height / 190.0, radius / 0.54),
            rl.matrix_translate(x, MARK_Y, z),
        )
        mesh.draw(mat, xf)
        rl.rl_enable_backface_culling()
        rl.end_blend_mode()

    def _draw_intro_charge_fx(self, assets) -> None:
        """Draw crisp rotating outer team-energy rings around the two rising wooden pieces (no obscuring light balls)."""
        intro = self.duel_intro
        if intro is None:
            return
        p = float(intro["progress"])
        charge = p * p
        if charge <= 0.01:
            return
        e = ease_in_out(p)
        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        for v in self.visuals:
            if v.sq not in intro["sqs"]:
                continue
            is_left = (v.sq == intro["left_sq"])
            start = intro["left_start"] if is_left else intro["right_start"]
            goal = intro["left_goal"] if is_left else intro["right_goal"]
            px = start[0] + (goal[0] - start[0]) * e
            py = start[1] + (goal[1] - start[1]) * e + math.sin(p * math.pi) * 0.55
            pz = start[2] + (goal[2] - start[2]) * e
            col_f = (1.0, 0.16, 0.29) if v.piece.side is Side.RED else (0.0, 0.9, 1.0)
            ring = assets.ring
            ring.set_vec("u_ringColor", (col_f[0] * 0.72 * charge, col_f[1] * 0.72 * charge, col_f[2] * 0.72 * charge))
            r_scale = 0.95 + 0.35 * charge
            t_ring = rl.matrix_multiply(
                rl.matrix_scale(r_scale, 1.0, r_scale),
                rl.matrix_multiply(
                    rl.matrix_rotate_y(self.time * (2.2 if v.piece.side is Side.RED else -2.2)),
                    rl.matrix_translate(px, py + 0.08, pz),
                ),
            )
            assets.quad.draw(assets.ring_mat, t_ring)
        rl.end_blend_mode()

    def draw_transparent(self, assets) -> None:
        if self.duel_intro is not None:
            self._draw_intro_charge_fx(assets)
            return
        # River calligraphy floats just above the water (alpha blended).
        rl.begin_blend_mode(rl.BLEND_ALPHA)
        assets.decal.set_vec("u_color", (0.95, 0.80, 0.52))
        assets.decal.set_float("u_intensity", 0.85)
        assets.river_quad.draw(assets.decal_mat, rl.matrix_identity())
        rl.end_blend_mode()

        rl.begin_blend_mode(rl.BLEND_ADDITIVE)
        mk = self.markers
        lc, pc = mk.local_color, mk.peer_color
        if mk.last_move:
            for sq in mk.last_move:
                self._mark(assets, sq, 3, (0.9, 0.7, 0.35), 0.55, 1.05)
        if mk.peer_hover and mk.peer_hover != mk.hover:
            self._mark(assets, mk.peer_hover, 4, pc, 0.7, 0.95)
        if mk.peer_selected:
            self._mark(assets, mk.peer_selected, 2, pc, 0.8, 1.15)
        if mk.hover:
            self._mark(assets, mk.hover, 4, (1.0, 0.95, 0.85), 0.6, 0.95)
        if mk.selected:
            self._mark(assets, mk.selected, 2, lc, 1.15, 1.38)
        if mk.landing is not None:
            if mk.landing_return:
                self._mark(assets, mk.landing, 3, (0.85, 0.85, 0.9), 0.7, 1.05, y=MARK_Y * 3)
            else:
                self._mark(assets, mk.landing, 5, lc, 1.8, 1.3, y=MARK_Y * 3)
        for sq in mk.moves:
            self._mark(assets, sq, 0, lc, 1.1, 0.9)
        for sq in mk.captures:
            self._mark(assets, sq, 1, (1.0, 0.18, 0.26), 1.3, 1.2)
        if mk.check:
            self._mark(assets, mk.check, 2, (1.0, 0.1, 0.18), 1.6, 1.45)
        rl.end_blend_mode()

        # Gentle golden light beam when a piece is selected, plus triumphant beacon on promotion
        if mk.selected and not self.drag:
            sx, sz = layout.world_xz(*mk.selected)
            sel_pulse = 0.16 + 0.05 * math.sin(self.time * 4.2)
            self._draw_piece_beam(assets, sx, sz, lc, height=2.6, radius=0.25, intensity=sel_pulse)
        for v in self.visuals:
            if v.flash > 0.02:
                col_p = (1.0, 0.68, 0.26) if v.piece.side is Side.RED else (0.28, 0.92, 1.0)
                self._draw_piece_beam(assets, v.pos[0], v.pos[2], col_p, height=7.2, radius=0.46, intensity=v.flash * 1.15)

        if mk.duel_target:
            # Section 8.2 / 9.6: pulsing red target ring encircling the enemy General.
            rl.begin_blend_mode(rl.BLEND_ADDITIVE)
            x, z = layout.world_xz(*mk.duel_target)
            ring = assets.ring
            ring.set_vec("u_ringColor", (1.0, 0.12, 0.2))
            for y, s in ((MARK_Y * 2, 1.55), (H + 0.02, 1.05)):
                t = rl.matrix_multiply(rl.matrix_scale(s, 1.0, s),
                                       rl.matrix_multiply(rl.matrix_rotate_y(self.time * 0.6), rl.matrix_translate(x, y, z)))
                assets.quad.draw(assets.ring_mat, t)
            rl.end_blend_mode()
        self.splash.draw_transparent(assets)
        if self.snow is not None and assets.camera is not None:
            self.snow.draw_puffs(assets.camera, getattr(assets, "puff_tex", None))

    # -- picking ----------------------------------------------------------------
    def pick(self, camera, mouse) -> Optional[tuple[int, int]]:
        # First try the piece-top plane (what the player sees), then the board plane.
        for plane in (H * 0.6, layout.BOARD_TOP):
            hit = camera.ray_plane(mouse, plane)
            if hit is None:
                continue
            sq = layout.nearest_square(hit[0], hit[1], 0.48)
            if sq is not None and (plane == layout.BOARD_TOP or self.visual_at(sq) is not None):
                return sq
        return None
