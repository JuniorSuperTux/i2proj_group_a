"""Event-driven interactive water wave simulation for Sea combat arenas.

Generates concentric wave impulses only where fighters, footsteps, dashes,
trajectories, or skill impacts interact with water. When nothing disturbs
the water (including a fighter standing still in water), no new waves are
created and active ripples propagate outward and decay to a calm surface.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

MAX_WAVES = 24
MOVE_WAKE_SPEED = 0.65      # m/s below which a fighter in water is treated as standing still
DASH_WAKE_STEP = 0.55       # m traveled between continuous dash/slide wake ripples
PROJ_WAKE_STEP = 0.95       # m traveled between low-skimming wave/arc wake ripples


@dataclass
class WaveImpulse:
    x: float
    z: float
    start_time: float
    amplitude: float
    speed: float
    freq: float
    duration: float
    wake_width: float


class ArenaWater:
    """Tracks discrete water interaction ripples and splash bursts for one duel."""

    def __init__(self) -> None:
        self.time: float = 0.0
        self.waves: deque[WaveImpulse] = deque(maxlen=MAX_WAVES)
        self.pending_splashes: list[tuple[float, float, float, float]] = []
        self._fighters: dict[int, dict] = {}
        self._tracers: dict[int, tuple[float, float, float, float]] = {}
        self._seen_impacts: set[int] = set()

    def clear(self) -> None:
        self.time = 0.0
        self.waves.clear()
        self.pending_splashes.clear()
        self._fighters.clear()
        self._tracers.clear()
        self._seen_impacts.clear()

    def spawn(self, x: float, z: float, *, amplitude: float = 0.05, speed: float = 3.2,
              freq: float = 9.5, duration: float = 2.0, wake_width: float = 0.48) -> None:
        """Append a single expanding wave packet centered at (x, z)."""
        if amplitude <= 1e-4 or duration <= 0.0:
            return
        self.waves.append(WaveImpulse(
            x=float(x),
            z=float(z),
            start_time=self.time,
            amplitude=float(amplitude),
            speed=float(speed),
            freq=float(freq),
            duration=float(duration),
            wake_width=float(wake_width),
        ))

    def _splash(self, x: float, wy: float, z: float, strength: float, *,
                amp: float = 0.06, speed: float = 3.6, freq: float = 9.0,
                duration: float = 2.1, wake_width: float = 0.50, droplets: bool = True) -> None:
        self.spawn(x, z, amplitude=amp, speed=speed, freq=freq, duration=duration, wake_width=wake_width)
        if droplets:
            self.pending_splashes.append((x, wy, z, strength))

    def update(self, dt: float, terrain, fighters, engine=None, vfx=None) -> None:
        """Advance wave clock, prune expired impulses, and detect new water interactions."""
        self.time += dt
        while self.waves and (self.time - self.waves[0].start_time) >= self.waves[0].duration:
            self.waves.popleft()
        # Also remove any out-of-order expired impulses if durations vary.
        if self.waves and any((self.time - w.start_time) >= w.duration for w in self.waves):
            self.waves = deque(
                (w for w in self.waves if (self.time - w.start_time) < w.duration),
                maxlen=MAX_WAVES,
            )

        if terrain is None or terrain.water_fn is None:
            if engine is not None:
                if getattr(engine, "water_steps", None):
                    engine.water_steps.clear()
                if getattr(engine, "water_impacts", None):
                    engine.water_impacts.clear()
            return

        # 1. Footstep events emitted by CombatEngine._audio (only while actively stepping).
        if engine is not None and getattr(engine, "water_steps", None):
            for fx, fy, fz, strength in engine.water_steps:
                wy = terrain.in_water(fx, fy, fz)
                if wy is not None:
                    self._splash(
                        fx, wy, fz, 0.28 * strength,
                        amp=0.044 * max(0.5, strength),
                        speed=3.0,
                        freq=10.5,
                        duration=1.7,
                        wake_width=0.40,
                        droplets=True,
                    )
            engine.water_steps.clear()

        # 2. Explicit combat impact events (shell blasts, meteors, slams, chain tips).
        impact_pts: list[tuple[float, float]] = []
        if engine is not None and getattr(engine, "water_impacts", None):
            for ix, iy, iz, radius, strength in engine.water_impacts:
                wy = terrain.water_level(ix, iz)
                if wy is None or iy > wy + max(0.75, radius * 0.45):
                    continue
                s = max(0.35, min(2.2, strength))
                self._splash(
                    ix, wy, iz, s,
                    amp=min(0.16, 0.065 * s),
                    speed=3.8 + 0.8 * min(s, 1.5),
                    freq=max(6.5, 9.5 - 1.2 * min(s, 2.0)),
                    duration=1.9 + 0.45 * min(s, 2.0),
                    wake_width=0.48 + 0.14 * min(s, 2.0),
                    droplets=True,
                )
                impact_pts.append((ix, iz))
            engine.water_impacts.clear()

        # 3. Fighter water interactions (standing still produces zero new waves).
        self._update_fighters(terrain, fighters)

        # 4. Projectile, entity & skill arc trajectories hitting or skimming water.
        live_ids: set[int] = set()
        if vfx is not None:
            self._update_vfx_trajectories(terrain, vfx, live_ids, impact_pts)
        if engine is not None:
            self._update_entity_trajectories(terrain, engine, live_ids)
        if live_ids or self._tracers:
            self._tracers = {k: v for k, v in self._tracers.items() if k in live_ids}
        if len(self._seen_impacts) > 256:
            self._seen_impacts.clear()

    def _update_fighters(self, terrain, fighters) -> None:
        for f in fighters:
            fid = id(f)
            fx, fy, fz = f.position
            wy_surf = terrain.water_level(fx, fz)
            wy_in = terrain.in_water(fx, fy, fz)
            in_w = wy_in is not None
            vx, vy, vz = f.velocity
            speed = math.hypot(vx, vz)

            st = self._fighters.get(fid)
            if st is None:
                self._fighters[fid] = {
                    "pos": (fx, fy, fz),
                    "in_w": in_w,
                    "air": bool(f.airborne),
                    "vy": vy,
                    "wake": 0.0,
                }
                continue

            px, py, pz = st["pos"]
            horiz_d = math.hypot(fx - px, fz - pz)

            # Plunge / fall through water surface (e.g., landing in pool or trench).
            crossed_surface = (
                wy_surf is not None
                and py > wy_surf + 0.06 >= fy
                and terrain.in_water(fx, min(fy, wy_surf), fz) is not None
            )
            landed_in_water = st["air"] and not f.airborne and in_w

            if crossed_surface or (landed_in_water and st["vy"] < -1.5):
                impact = max(0.45, min(1.6, 0.45 + abs(min(0.0, st["vy"])) * 0.085))
                wy = wy_surf if wy_surf is not None else (wy_in or fy)
                self._splash(
                    fx, wy, fz, impact,
                    amp=0.075 * impact,
                    speed=4.1,
                    freq=8.2,
                    duration=2.3,
                    wake_width=0.55,
                    droplets=True,
                )
                st["wake"] = 0.0
            elif not st["in_w"] and in_w and horiz_d > 0.02:
                # Stepped horizontally into water from dry ground.
                self._splash(
                    fx, wy_in, fz, 0.35,
                    amp=0.045,
                    speed=3.1,
                    freq=10.0,
                    duration=1.8,
                    wake_width=0.42,
                    droplets=True,
                )
                st["wake"] = 0.0
            elif st["in_w"] and not st["air"] and f.airborne and vy > 4.0:
                # Jumped upward out of water.
                wy_prev = terrain.water_level(px, pz) or py
                self._splash(
                    px, wy_prev, pz, 0.55,
                    amp=0.062,
                    speed=3.8,
                    freq=9.0,
                    duration=2.0,
                    wake_width=0.48,
                    droplets=True,
                )
                st["wake"] = 0.0
            elif in_w and not f.airborne and horiz_d > 1e-4 and speed > MOVE_WAKE_SPEED:
                # Continuous wake during dashes/slides/non-locomotion moves; walking/running uses STEP_PHASES.
                clip = getattr(getattr(f, "rig", None), "clip", "")
                state_name = getattr(getattr(f, "state", None), "name", "")
                if state_name in ("DASH", "STUN") or getattr(f, "knock_t", 0.0) > 0.0 or clip not in ("Anim_Run", "Anim_Walk"):
                    st["wake"] += horiz_d
                    if st["wake"] >= DASH_WAKE_STEP:
                        st["wake"] -= DASH_WAKE_STEP
                        self._splash(
                            fx, wy_in, fz, 0.30,
                            amp=0.042,
                            speed=3.2,
                            freq=10.0,
                            duration=1.7,
                            wake_width=0.40,
                            droplets=False,
                        )
            elif speed <= MOVE_WAKE_SPEED or not in_w:
                st["wake"] = 0.0

            st["pos"] = (fx, fy, fz)
            st["in_w"] = in_w
            st["air"] = bool(f.airborne)
            st["vy"] = vy

    def _track_tracer(self, terrain, obj_id: int, x: float, y: float, z: float,
                      *, hit_strength: float = 0.85, skim_height: float = 0.0,
                      skim_strength: float = 0.45) -> None:
        wy = terrain.water_level(x, z)
        prev = self._tracers.get(obj_id)
        if prev is None:
            self._tracers[obj_id] = (x, y, z, 0.0)
            return
        px, py, pz, wake = prev
        if wy is not None:
            if py > wy >= y:
                self._splash(
                    x, wy, z, hit_strength,
                    amp=min(0.14, 0.065 * hit_strength),
                    speed=4.2,
                    freq=8.4,
                    duration=2.2,
                    wake_width=0.52,
                    droplets=True,
                )
                wake = 0.0
            elif skim_height > 0.0 and (wy - 0.25) <= y <= (wy + skim_height):
                hd = math.hypot(x - px, z - pz)
                if hd > 1e-4:
                    wake += hd
                    if wake >= PROJ_WAKE_STEP:
                        wake -= PROJ_WAKE_STEP
                        self._splash(
                            x, wy, z, skim_strength,
                            amp=0.045 * skim_strength,
                            speed=3.3,
                            freq=9.5,
                            duration=1.8,
                            wake_width=0.44,
                            droplets=False,
                        )
        self._tracers[obj_id] = (x, y, z, wake)

    def _update_vfx_trajectories(self, terrain, vfx, live_ids: set[int],
                                 impact_pts: list[tuple[float, float]] | None = None) -> None:
        for pr in vfx.projectiles:
            if pr.done:
                continue
            pid = id(pr)
            live_ids.add(pid)
            x, y, z = pr.pos
            hit_s = (1.35 * pr.big) if pr.kind == "shell" else (0.85 * pr.big)
            skim = 0.85 if pr.kind == "wave" else 0.0
            self._track_tracer(terrain, pid, x, y, z, hit_strength=hit_s,
                               skim_height=skim, skim_strength=0.75 * pr.big)

        for arc in vfx.arcs:
            aid = id(arc)
            live_ids.add(aid)
            origin, fwd, age, _life, size, speed = arc
            cx = origin[0] + fwd[0] * speed * age
            cy = origin[1] + fwd[1] * speed * age
            cz = origin[2] + fwd[2] * speed * age
            self._track_tracer(terrain, aid, cx, cy, cz, hit_strength=0.7 * size,
                               skim_height=0.95, skim_strength=0.65 * size)

        if impact_pts is None:
            impact_pts = []
        for sw in vfx.shockwaves:
            pos, age, size, _rgb = sw
            skey = (round(pos[0], 2), round(pos[2], 2), round(self.time - age, 2))
            if skey in self._seen_impacts:
                continue
            self._seen_impacts.add(skey)
            wy = terrain.water_level(pos[0], pos[2])
            if wy is not None and pos[1] <= wy + 0.65:
                if any((pos[0] - ix) ** 2 + (pos[2] - iz) ** 2 < 1.44 for ix, iz in impact_pts):
                    continue
                impact_pts.append((pos[0], pos[2]))
                s = max(0.6, min(1.8, size))
                self._splash(
                    pos[0], wy, pos[2], s,
                    amp=min(0.14, 0.075 * s),
                    speed=4.4,
                    freq=7.8,
                    duration=2.4,
                    wake_width=0.58,
                    droplets=True,
                )

    def _update_entity_trajectories(self, terrain, engine, live_ids: set[int]) -> None:
        for e in engine.entities:
            eid = id(e)
            kind = getattr(e, "kind", "")
            if kind in ("bolt", "kunai", "net"):
                live_ids.add(eid)
                x, y, z = e.p
                self._track_tracer(terrain, eid, x, y, z, hit_strength=0.75)
            elif kind == "bubble":
                live_ids.add(eid)
                self._track_tracer(terrain, eid, e.x, e.y - 0.35, e.z,
                                   hit_strength=0.55, skim_height=0.55, skim_strength=0.55)
            elif kind in ("chariot", "achariot"):
                if e.age >= getattr(e, "delay_t", 0.0):
                    live_ids.add(eid)
                    px, py, pz = e.pos()
                    self._track_tracer(terrain, eid, px, py, pz,
                                       hit_strength=0.9, skim_height=0.6, skim_strength=0.9)

    def shader_payload(self, max_waves: int = MAX_WAVES) -> tuple[list[tuple[float, float, float, float]], list[tuple[float, float, float, float]]]:
        """Pack active impulses into (u_waveA, u_waveB) lists for arena_water.fs (capped by quality)."""
        cap = max(1, min(MAX_WAVES, int(max_waves)))
        wave_a = []
        wave_b = []
        for w in list(self.waves)[-cap:]:
            if (self.time - w.start_time) < w.duration:
                wave_a.append((w.x, w.z, w.start_time, w.amplitude))
                wave_b.append((w.speed, w.freq, w.duration, w.wake_width))
        return wave_a, wave_b
