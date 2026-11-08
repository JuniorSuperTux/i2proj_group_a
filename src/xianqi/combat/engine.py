"""
Combat engine: weapon clash (CLAUDE.md 14.6), hits, launches, piece VFX
hooks (14.7), Queen ground burns (14.7), projectiles and death shatter.

Clash rule: both fighters inside their active hit frames AND any pair of weapon
OBBs intersects (SAT) → instead of damage:
    hit-stop 0.08 s on both · spark flash + flash light · camera shake A=0.12, k=25
    · after the freeze, recoil v = -d_attack·3.5 + up·1.0 and a 0.15 s stun.
"""

from __future__ import annotations

import math
import random
from collections import deque

from ..battle.state import BattleState
from ..game.pieces import Kind, Side
from ..render.combat_vfx import BURN_DPS, BURN_RADIUS, Particle, VFXSystem
from .fighter import ATTACK_STATES, Fighter, State
from .mathx import add, dot, length, mul, norm, rand_unit, sub
from .obb import contact_point, obb_intersect, obb_sphere

HITSTOP_CLASH = 0.08          # 5 frames @ 60 fps
HITSTOP_HIT = 0.045
SHAKE_A, SHAKE_K = 0.12, 25.0
ULT_GAIN_DEAL, ULT_GAIN_TAKE = 12.0, 6.0
ULT_GAIN_SWING = 4.0      # every attack started charges the gauge a little (16.4)
LAG_COMP_MAX = 0.200      # rolling hurtbox history (SPECS 3.3): rewind remote attacks by RTT
SPIKE_DOWN_VY = -12.0
BURN_TIP_HEIGHT = 0.3

TRAIL_COLORS = {
    Kind.GENERAL: (1.0, 0.55, 0.15), Kind.ADVISOR: (0.2, 1.0, 0.7), Kind.ELEPHANT: (0.8, 0.7, 0.55),
    Kind.HORSE: (0.85, 0.95, 1.0), Kind.CHARIOT: (1.0, 0.3, 0.2), Kind.CANNON: (1.0, 0.6, 0.2),
    Kind.SOLDIER: (1.0, 0.95, 0.75), Kind.QUEEN: (1.0, 0.35, 0.05),
}


class CameraShake:
    """p_offset = n_random · A · e^(-k t)."""

    def __init__(self) -> None:
        self.t = 99.0
        self.amp = 0.0

    def kick(self, amp: float = SHAKE_A) -> None:
        self.t = 0.0
        self.amp = max(amp, self.amp * math.exp(-SHAKE_K * self.t))

    def update(self, dt: float):
        self.t += dt
        a = self.amp * math.exp(-SHAKE_K * self.t)
        if a < 1e-4:
            return (0.0, 0.0, 0.0)
        return mul(rand_unit(), a)


class CombatEngine:
    """`authoritative=True` (host / sandbox) resolves clashes, hits, projectiles and
    burns and records them in `net_events` for the client. The client runs it with
    `authoritative=False`: animation-driven VFX only; damage arrives from the host."""

    def __init__(self, state: BattleState, fighters: dict, vfx: VFXSystem, shake: CameraShake, sound=None,
                 authoritative: bool = True) -> None:
        self.state = state
        self.by_side = dict(fighters)
        self.fighters = [fighters[s] for s in sorted(fighters, key=int)]
        self.status = {id(f): state.fighters[side] for side, f in fighters.items()}
        self.side_of = {id(f): side for side, f in fighters.items()}
        self.vfx = vfx
        self.shake = shake
        self.sound = sound
        self.authoritative = authoritative
        self.clash_count = 0
        self._ghost_timer = 0.0
        self._gale_timer = 0.0
        self.log: list[str] = []
        self.net_events: list[dict] = []          # host -> client reliable events
        self.lag_comp: dict[int, float] = {}       # id(attacker) -> seconds to rewind targets
        self._clock = 0.0
        self._hurt_hist: dict[int, deque] = {id(f): deque() for f in self.fighters}

    def ult_of(self, f: Fighter):
        return self.state.ults[self.side_of[id(f)]]

    def opponent(self, f: Fighter) -> Fighter:
        return self.fighters[1] if f is self.fighters[0] else self.fighters[0]

    # ── Per-frame ───────────────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        a, b = self.fighters
        self._clock += dt
        for f in self.fighters:
            self._piece_hooks(f, dt)
            self._trails(f)
            self._record_hurtboxes(f)
        if not self.state.finished and self.authoritative:
            if not self._check_clash(a, b):
                self._check_hit(a, b)
                self._check_hit(b, a)
            self._projectiles()
            self._burns(dt)
        for f in self.fighters:
            st = self.status[id(f)]
            f.rig.hp_ratio = st.hp_ratio
            if not st.alive and f.state != State.DEATH:
                f.die()
            if f.state == State.DEATH:
                self._death(f, dt)

    # ── Clash / hits ────────────────────────────────────────────────────────
    def _check_clash(self, a: Fighter, b: Fighter) -> bool:
        if not (a.active_window() and b.active_window()):
            return False
        if "clash" in a.hit_targets or "clash" in b.hit_targets:
            return False
        for _pa, oa in a.rig.weapon_obbs():
            for _pb, ob in b.rig.weapon_obbs():
                if obb_intersect(oa, ob):
                    p = contact_point(oa, ob)
                    for f, other in ((a, b), (b, a)):
                        f.hitstop = HITSTOP_CLASH
                        f.pending_recoil = f.rig.forward()
                        f.hit_targets.add("clash")
                        f.hit_flash = 0.6
                    self.on_clash(p)
                    self.net_events.append({"e": "clash", "p": [round(v, 3) for v in p]})
                    return True
        return False

    def on_clash(self, p) -> None:
        """Clash feedback (also replayed on the client from the host's event)."""
        self.vfx.clash(p)
        self.shake.kick(SHAKE_A)
        if self.sound:
            self.sound.clang()
        self.clash_count += 1
        self.log.append("WEAPON CLASH")

    def on_hit(self, tgt: Fighter, point, blocked: bool) -> None:
        tgt.hit_flash = 1.0
        self.shake.kick(0.05 if not blocked else 0.03)
        for _ in range(10):
            self.vfx.particles.append(Particle(point, mul(rand_unit(), random.uniform(2, 5)), 0.3, 0.3, 0.03,
                                               (255, 255, 255) if blocked else (255, 120, 140), "spark", gravity=5.0))

    # -- lag compensation (SPECS 3.3) -------------------------------------------
    def _record_hurtboxes(self, f: Fighter) -> None:
        if not self.authoritative or not self.lag_comp:
            return
        h = self._hurt_hist[id(f)]
        h.append((self._clock, f.rig.hurt_spheres()))
        while h and self._clock - h[0][0] > LAG_COMP_MAX + 0.05:
            h.popleft()

    def _target_spheres(self, atk: Fighter, tgt: Fighter):
        rewind = min(self.lag_comp.get(id(atk), 0.0), LAG_COMP_MAX)
        h = self._hurt_hist.get(id(tgt))
        if rewind <= 0.0 or not h:
            return tgt.rig.hurt_spheres()
        when = self._clock - rewind
        best = min(h, key=lambda e: abs(e[0] - when))
        return best[1]

    def _check_hit(self, atk: Fighter, tgt: Fighter) -> None:
        if not atk.active_window() or id(tgt) in atk.hit_targets or tgt.state == State.DEATH:
            return
        spheres = self._target_spheres(atk, tgt)
        for _part, o in atk.rig.weapon_obbs():
            if any(obb_sphere(o, c, r) for c, r in spheres):
                atk.hit_targets.add(id(tgt))
                self._apply_hit(atk, tgt, atk.attack_spec().damage)
                return

    def _apply_hit(self, atk: Fighter, tgt: Fighter, damage: float, launch: bool = True) -> None:
        spec = atk.attack_spec()
        tst = self.status[id(tgt)]
        to_atk = norm(sub(atk.position, tgt.position))
        blocking = tgt.state == State.BLOCK and dot(tgt.rig.forward(), to_atk) > 0.3
        if atk.state == State.HEAVY:
            damage *= 1.5                                    # ultimate-powered heavy (Q)
        if blocking:
            damage *= 1.0 - tgt.stats.block_reduction
        tst.apply_damage(damage)
        atk.hitstop = max(atk.hitstop, HITSTOP_HIT)
        tgt.hitstop = max(tgt.hitstop, HITSTOP_HIT)
        hit_pt = tgt.rig.bone_world("Chest")
        self.on_hit(tgt, hit_pt, blocking)
        self.net_events.append({"e": "hit", "s": int(self.side_of[id(tgt)]), "p": [round(v, 3) for v in hit_pt],
                                "b": bool(blocking)})
        self.ult_of(atk).add(ULT_GAIN_DEAL)
        self.ult_of(tgt).add(ULT_GAIN_TAKE)
        if blocking or not launch or spec is None:
            return
        fwd = atk.rig.forward()
        launches = spec.launch_target > 0 or (atk.state == State.HEAVY and atk.piece in (Kind.GENERAL,
                                                                                            Kind.ELEPHANT))
        if atk.state == State.AIR_ATTACK and tgt.airborne and atk.piece in (Kind.CHARIOT, Kind.ELEPHANT):
            tgt.velocity = (tgt.velocity[0], SPIKE_DOWN_VY, tgt.velocity[2])   # Air Spike Slam / Iron Down-Smash
        elif launches:
            tgt.launch(spec.launch_target or 14.0, mul(fwd, 1.5))
        elif atk.state == State.AIR_ATTACK and atk.piece == Kind.QUEEN:
            tgt.hover_left = max(tgt.hover_left, 0.7)        # Flame Vortex Float
        else:
            tgt.velocity = add(tgt.velocity, mul(fwd, 2.0))

    # ── Piece-specific VFX hooks (CLAUDE.md 14.7) ──────────────────────────────────
    def _socket_parts(self, f: Fighter):
        return [p for p in f.rig.weapons if p.meta["attach_bone"].startswith("WeaponSocket") and p.dropped is None]

    def aim_target(self, f: Fighter, src):
        """Where f's projectiles go: the crosshair point for players (16.5); the AI
        (no crosshair) aims at its opponent's chest."""
        if f.aim_point is not None:
            return f.aim_point
        return self.opponent(f).rig.bone_world("Chest")

    def _piece_hooks(self, f: Fighter, dt: float) -> None:
        opp = self.opponent(f)
        for kind, st in f.events:
            if kind == "enter" and f.piece == Kind.ADVISOR and st in (State.LIGHT_1, State.LIGHT_2):
                self._ghost_timer = 0.0
            if kind == "enter" and st in ATTACK_STATES and self.authoritative:
                self.ult_of(f).add(ULT_GAIN_SWING)
            if kind != "active_start":
                continue
            fwd = f.rig.forward()
            if f.piece == Kind.GENERAL and st in (State.LIGHT_1, State.LIGHT_2, State.HEAVY):
                self.vfx.dragon_arc(add(f.position, (0, 1.1 * f.rig.scale, 0)), fwd)
            elif f.piece == Kind.CANNON:
                part = next((p for p in f.rig.weapons if p.meta.get("muzzle")), None)
                if part is not None:
                    from .mathx import xform_point
                    muzzle = xform_point(part.matrix, part.meta["muzzle"])
                    aim = norm(sub(self.aim_target(f, muzzle), muzzle))
                    self.vfx.muzzle(muzzle, aim)
                    dmg = 35.0 if st == State.AIR_ATTACK else f.attack_spec().damage * 1.4
                    self.vfx.projectile(muzzle, aim, id(f), dmg, "shell")
                    self.shake.kick(0.04)
            elif f.piece == Kind.ELEPHANT and st in (State.HEAVY, State.LAUNCH):
                impact = add(f.position, mul(fwd, 1.3 * f.rig.scale))
                self.vfx.shockwave(impact)
                self.shake.kick(0.09)
                if (self.authoritative and not opp.airborne and length(sub(opp.position, impact)) < 3.0
                        and id(opp) not in f.hit_targets):
                    f.hit_targets.add(id(opp))
                    self._apply_hit(f, opp, f.attack_spec().damage)
            elif f.piece == Kind.ADVISOR and st in (State.AIR_ATTACK, State.LAUNCH):
                bow = next((p for p in f.rig.weapons if p.key.endswith("crossbow")), None)
                if bow is not None:
                    from .mathx import xform_point
                    src = xform_point(bow.matrix, (0.0, 0.05, 0.18))
                    self.vfx.projectile(src, sub(self.aim_target(f, src), src), id(f), 22.0, "bolt")
            elif f.piece == Kind.SOLDIER and st in (State.LIGHT_2, State.LAUNCH):
                spear = next((p for p in f.rig.weapons if p.key.endswith("spear")), None)
                start = spear.tip if spear else f.rig.bone_world("Hand_L")
                self.vfx.focus_cone(start, self.aim_target(f, start))

        attacking = f.state in ATTACK_STATES
        if f.piece == Kind.ADVISOR and f.state in (State.LIGHT_1, State.LIGHT_2):
            self._ghost_timer -= dt
            if self._ghost_timer <= 0.0:
                self._ghost_timer = 0.045
                self.vfx.ghost(f.rig, f.rig.position, f.rig.yaw)
        if f.piece == Kind.HORSE and attacking and f.active_window():
            self._gale_timer -= dt
            if self._gale_timer <= 0.0:
                self._gale_timer = 0.03
                for p in self._socket_parts(f):
                    self.vfx.gale(mul(add(p.tip, p.base), 0.5))
        if f.piece == Kind.QUEEN and attacking:
            for p in self._socket_parts(f):
                if p.tip[1] < BURN_TIP_HEIGHT:                 # vertical raycast: tip → floor
                    self.vfx.burn((p.tip[0], 0.0, p.tip[2]), id(f))
                if random.random() < 0.5:
                    self.vfx.particles.append(Particle(p.tip, (0, 1.0, 0), 0.4, 0.4, 0.06, (255, 140, 30), "ember"))

    def _trails(self, f: Fighter) -> None:
        active = f.state in ATTACK_STATES and f.state_time > 0.05
        color = TRAIL_COLORS[f.piece]
        for p in self._socket_parts(f):
            self.vfx.trail((id(f), p.key, color), p.tip, p.base, active)

    # ── Projectiles & burns ─────────────────────────────────────────────────
    def _projectiles(self) -> None:
        for proj in list(self.vfx.projectiles):
            for f in self.fighters:
                if id(f) == proj.owner or f.state == State.DEATH:
                    continue
                if any(length(sub(c, proj.pos)) < r + proj.radius for c, r in f.rig.hurt_spheres()):
                    atk = next(x for x in self.fighters if id(x) == proj.owner)
                    self.status[id(f)].apply_damage(proj.damage)
                    f.hit_flash = 1.0
                    if proj.kind == "shell":
                        self.vfx.explosion(proj.pos)
                        self.shake.kick(0.06)
                    else:
                        self.vfx.clash(proj.pos)
                        if atk.piece == Kind.ADVISOR:
                            f.hover_left = max(f.hover_left, 1.0)   # Feather Float suspends target
                    self.ult_of(atk).add(ULT_GAIN_DEAL)
                    self.net_events.append({"e": "hit", "s": int(self.side_of[id(f)]),
                                            "p": [round(v, 3) for v in proj.pos], "b": False})
                    self.vfx.projectiles.remove(proj)
                    break

    def _burns(self, dt: float) -> None:
        for burn in self.vfx.burns:
            for f in self.fighters:
                if id(f) == burn.owner or f.state == State.DEATH:
                    continue
                d = math.hypot(f.position[0] - burn.pos[0], f.position[2] - burn.pos[2])
                if d < BURN_RADIUS and f.position[1] < 0.5:
                    self.status[id(f)].apply_damage(BURN_DPS * dt)       # 10 damage / second
                    if random.random() < dt * 30:                          # burning aura
                        p = add(f.position, (random.uniform(-0.3, 0.3), random.uniform(0.2, 1.6), random.uniform(-0.3, 0.3)))
                        self.vfx.particles.append(Particle(p, (0, 1.2, 0), 0.5, 0.5, 0.08, (255, 110, 20), "ember"))

    # ── Death shatter ───────────────────────────────────────────────────────
    def _death(self, f: Fighter, dt: float) -> None:
        rig = f.rig
        if rig.clip_time > 0.5 and rig.shatter == 0.0:
            rig.drop_weapons()
            team = (255, 42, 75) if rig.side is Side.RED else (0, 229, 255)
            center = rig.bone_world("Chest")
            for _ in range(60):
                p = add(center, (random.uniform(-0.3, 0.3), random.uniform(-0.8, 0.5), random.uniform(-0.3, 0.3)))
                v = add(mul(rand_unit(), random.uniform(1.0, 4.0)), (0, random.uniform(2.5, 6.0), 0))
                self.vfx.particles.append(Particle(p, v, 1.6, 1.6, random.uniform(0.04, 0.09), team, "chunk",
                                                   gravity=9.81))
            rig.shatter = 0.01
        if rig.shatter > 0.0:
            rig.shatter = min(1.0, rig.shatter + dt * 1.2)
