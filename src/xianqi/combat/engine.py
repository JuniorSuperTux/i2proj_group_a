"""
Combat engine: weapon clash (CLAUDE.md 14.6), melee hits, the duel kits'
shells / waves / flames (17), piece VFX hooks (14.7) and death shatter.

Clash rule: both fighters inside their active hit frames AND any pair of weapon
OBBs intersects (SAT) → instead of damage:
    hit-stop 0.08 s on both · spark flash + flash light · camera shake A=0.12, k=25
    · after the freeze, recoil v = -d_attack·3.5 + up·1.0 and a 0.15 s stun.
"""

from __future__ import annotations

import math
import random
from collections import deque

from ..battle import data
from ..battle.state import BattleState
from ..game.pieces import Kind, Side
from ..render.combat_vfx import Particle, VFXSystem
from .fighter import ATTACK_STATES, Fighter, State
from .mathx import add, dot, length, mul, norm, rand_unit, sub, xform_point
from .obb import contact_point, obb_intersect, obb_sphere

HITSTOP_CLASH = 0.08          # 5 frames @ 60 fps
HITSTOP_HIT = 0.045
SHAKE_A, SHAKE_K = 0.12, 25.0
ULT_GAIN_DEAL, ULT_GAIN_TAKE = 12.0, 6.0
ULT_GAIN_SWING = 4.0      # every attack started charges the gauge a little (16.4)
LAG_COMP_MAX = 0.200      # rolling hurtbox history (SPECS 3.3): rewind remote attacks by RTT
SLICES = (State.LIGHT_1, State.LIGHT_2, State.LIGHT_3)
ULT_AURA = {"sword": (190, 240, 255), "cannon": (255, 150, 40), "general": (255, 210, 90),
            "queen": (255, 110, 20)}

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
        self._pending_shots: list[list] = []       # [delay, fighter, special] (cannon ult double shot)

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
        self._delayed_shots(dt)
        if not self.state.finished and self.authoritative:
            if not self._check_clash(a, b):
                self._check_hit(a, b)
                self._check_hit(b, a)
            self._burns(dt)
        self._projectiles()          # VFX everywhere; damage only on the authoritative side
        for f in self.fighters:
            st = self.status[id(f)]
            f.rig.hp_ratio = st.hp_ratio
            if not st.alive and f.state != State.DEATH:
                f.die()
            if f.state == State.DEATH:
                self._death(f, dt)

    # ── Clash / hits ────────────────────────────────────────────────────────
    def _check_clash(self, a: Fighter, b: Fighter) -> bool:
        if not (a.active_window() and b.active_window() and a.melee() and b.melee()):
            return False
        if "clash" in a.hit_targets or "clash" in b.hit_targets:
            return False
        for _pa, oa in a.rig.weapon_obbs(a.hit_scale()):
            for _pb, ob in b.rig.weapon_obbs(b.hit_scale()):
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
        if not atk.active_window() or not atk.melee() or id(tgt) in atk.hit_targets or tgt.state == State.DEATH:
            return
        spheres = self._target_spheres(atk, tgt)
        for _part, o in atk.rig.weapon_obbs(atk.hit_scale()):
            if any(obb_sphere(o, c, r) for c, r in spheres):
                atk.hit_targets.add(id(tgt))
                self._apply_hit(atk, tgt, atk.hit_damage())
                return

    def _hurt(self, tgt: Fighter, damage: float) -> bool:
        """Apply damage unless the target is invulnerable (General ult). True if it landed."""
        if tgt.invulnerable or damage <= 0.0:
            return False
        self.status[id(tgt)].apply_damage(damage)
        return True

    def _hit_event(self, tgt: Fighter, point, blocked: bool = False) -> None:
        self.net_events.append({"e": "hit", "s": int(self.side_of[id(tgt)]), "p": [round(v, 3) for v in point],
                                "b": bool(blocked)})

    def _apply_hit(self, atk: Fighter, tgt: Fighter, damage: float) -> None:
        to_atk = norm(sub(atk.position, tgt.position))
        blocking = tgt.state == State.BLOCK and dot(tgt.rig.forward(), to_atk) > 0.3
        if blocking:
            damage *= 1.0 - tgt.stats.block_reduction
        landed = self._hurt(tgt, damage)
        atk.hitstop = max(atk.hitstop, HITSTOP_HIT)
        tgt.hitstop = max(tgt.hitstop, HITSTOP_HIT)
        hit_pt = tgt.rig.bone_world("Chest")
        shielded = blocking or not landed
        self.on_hit(tgt, hit_pt, shielded)
        self._hit_event(tgt, hit_pt, shielded)
        self.ult_of(atk).add(ULT_GAIN_DEAL)
        if landed:
            self.ult_of(tgt).add(ULT_GAIN_TAKE)
            push = 4.0 if atk.state == State.SPECIAL else 2.0
            tgt.velocity = add(tgt.velocity, mul(atk.rig.forward(), push))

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
        k = f.kit.kit
        for kind, st in f.events:
            if kind == "enter" and f.piece == Kind.ADVISOR and st in (State.LIGHT_1, State.LIGHT_2):
                self._ghost_timer = 0.0
            if kind == "enter" and st in ATTACK_STATES and self.authoritative:
                self.ult_of(f).add(ULT_GAIN_SWING)
            if kind == "ult":
                self._ult_burst(f)
            if kind == "dash":
                self._dash_puff(f)
            if kind != "active_start":
                continue
            fwd = f.rig.forward()
            chest = add(f.position, (0, 1.1 * f.rig.scale, 0))
            if k == "cannon":
                self._fire(f, special=st == State.SPECIAL)
                if f.ult_left > 0.0:                        # ult: every shot fires twice (17.5)
                    self._pending_shots.append([data.CANNON_DOUBLE_SHOT_GAP, f, st == State.SPECIAL])
            elif k == "queen" and st == State.SPECIAL:
                self._fire(f, special=True)                 # the cannon special, from her blade (17.7)
            elif k == "general" and st == State.SPECIAL:
                self.vfx.dragon_arc(chest, fwd, size=1.8, life=0.5)
                src = add(f.position, (fwd[0], 1.0 * f.rig.scale, fwd[2]))
                self.vfx.projectile(src, fwd, id(f), data.WAVE_DAMAGE, "wave",
                                    big=1.0, speed=data.WAVE_SPEED, life=data.WAVE_RANGE / data.WAVE_SPEED)
                self.shake.kick(0.08)
            elif k in ("general", "queen") and st in SLICES:
                self.vfx.dragon_arc(chest, fwd)
            elif k == "sword" and st == State.SPECIAL:
                self.vfx.dragon_arc(chest, fwd, size=1.6, life=0.4, speed=9.0)     # the bigger slice (17.2)
                self.shake.kick(0.06)
                if f.piece == Kind.ELEPHANT:
                    self.vfx.shockwave(add(f.position, mul(fwd, 1.6 * f.rig.scale)))
            if f.piece == Kind.SOLDIER and st in (State.LIGHT_2, State.SPECIAL):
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
            flames = f.ult_left > 0.0 and f.state in SLICES and f.active_window()
            for p in self._socket_parts(f):
                if flames:                                      # ult: slices leave flames (17.7)
                    self.vfx.burn((p.tip[0], 0.0, p.tip[2]), id(f), data.QUEEN_FLAME_SEC, data.QUEEN_FLAME_DPS)
                if random.random() < 0.5:
                    self.vfx.particles.append(Particle(p.tip, (0, 1.0, 0), 0.4, 0.4, 0.06, (255, 140, 30), "ember"))
        if f.ult_left > 0.0 and f.state != State.DEATH and random.random() < dt * 30:
            p = add(f.position, (random.uniform(-0.4, 0.4), random.uniform(0.1, 1.8) * f.rig.scale,
                                 random.uniform(-0.4, 0.4)))
            self.vfx.particles.append(Particle(p, (0, random.uniform(0.6, 1.4), 0), 0.6, 0.6, 0.06,
                                               ULT_AURA[k], "ember"))

    def _ult_burst(self, f: Fighter) -> None:
        center = add(f.position, (0, 1.0 * f.rig.scale, 0))
        self.vfx.flash(center, tuple(c / 255 for c in ULT_AURA[f.kit.kit]), 20.0, 0.25)
        self.vfx.shockwaves.append([(f.position[0], 0.02, f.position[2]), 0.0, 0.6, ULT_AURA[f.kit.kit]])
        for _ in range(30):
            self.vfx.particles.append(Particle(center, mul(rand_unit(), random.uniform(2.0, 5.0)), 0.5, 0.5, 0.06,
                                               ULT_AURA[f.kit.kit], "ember", gravity=2.0))

    def _dash_puff(self, f: Fighter) -> None:
        for _ in range(10):
            p = add(f.position, (random.uniform(-0.3, 0.3), random.uniform(0.05, 0.4), random.uniform(-0.3, 0.3)))
            v = add(mul(f.dash_dir, -random.uniform(1.0, 3.0)), (0, random.uniform(0.2, 0.8), 0))
            self.vfx.particles.append(Particle(p, v, 0.5, 0.5, 0.18, (120, 115, 110), "smoke", grow=0.8))

    # -- shells (cannon basic / special, queen special) ---------------------------
    def _fire(self, f: Fighter, special: bool) -> None:
        if f.kit.kit == "cannon":
            part = next((p for p in f.rig.weapons if p.meta.get("muzzle")), None)
            if part is None:
                return
            src = xform_point(part.matrix, part.meta["muzzle"])
        else:
            blades = self._socket_parts(f)
            if not blades:
                return
            src = blades[0].tip
        aim = norm(sub(self.aim_target(f, src), src))
        r_in, r_out = data.SHELL_INNER_R, data.SHELL_OUTER_R
        d_in, d_out = data.SHELL_INNER_DMG, data.SHELL_OUTER_DMG
        if special:                                       # bigger blast, 1.5x damage (17.5)
            r_in, r_out = r_in * data.SHELL_SPECIAL_RADIUS, r_out * data.SHELL_SPECIAL_RADIUS
            d_in, d_out = d_in * data.SPECIAL_DAMAGE_SCALE, d_out * data.SPECIAL_DAMAGE_SCALE
        self.vfx.muzzle(src, aim)
        self.vfx.projectile(src, aim, id(f), d_in, "shell", blast=(r_in, r_out, d_in, d_out),
                            self_hit=f.kit.kit == "cannon", big=1.6 if special else 1.0)
        self.shake.kick(0.06 if special else 0.04)

    def _delayed_shots(self, dt: float) -> None:
        for s in list(self._pending_shots):
            s[0] -= dt
            if s[0] <= 0.0:
                self._pending_shots.remove(s)
                if s[1].state != State.DEATH:
                    self._fire(s[1], s[2])

    def _trails(self, f: Fighter) -> None:
        active = f.state in ATTACK_STATES and f.state_time > 0.05
        color = TRAIL_COLORS[f.piece]
        for p in self._socket_parts(f):
            self.vfx.trail((id(f), p.key, color), p.tip, p.base, active)

    # ── Projectiles & burns ─────────────────────────────────────────────────
    @property
    def _scoring(self) -> bool:
        return self.authoritative and not self.state.finished

    def _projectiles(self) -> None:
        for proj in list(self.vfx.projectiles):
            owner = next((x for x in self.fighters if id(x) == proj.owner), None)
            if proj.kind == "shell":
                if not proj.done:
                    for f in self.fighters:
                        if id(f) == proj.owner or f.state == State.DEATH:
                            continue
                        if any(length(sub(c, proj.pos)) < r + proj.radius for c, r in f.rig.hurt_spheres()):
                            proj.done = True                     # direct hit: blast right here
                            break
                if proj.done:
                    self.vfx.projectiles.remove(proj)
                    self._detonate(proj, owner)
            elif proj.kind == "wave":
                for f in self.fighters:
                    if id(f) == proj.owner or f.state == State.DEATH or id(f) in proj.hit:
                        continue
                    reach = data.WAVE_RADIUS * proj.big
                    if any(length(sub(c, proj.pos)) < r + reach for c, r in f.rig.hurt_spheres()):
                        proj.hit.add(id(f))                       # passes through, hits each fighter once
                        self.vfx.clash(f.rig.bone_world("Chest"))
                        if self._scoring and self._hurt(f, proj.damage):
                            f.hit_flash = 1.0
                            f.velocity = add(f.velocity, mul(norm(proj.vel), 3.0))
                            self._hit_event(f, f.rig.bone_world("Chest"))
                            if owner is not None:
                                self.ult_of(owner).add(ULT_GAIN_DEAL)
                            self.ult_of(f).add(ULT_GAIN_TAKE)
            else:                                                 # bolt
                for f in self.fighters:
                    if id(f) == proj.owner or f.state == State.DEATH:
                        continue
                    if any(length(sub(c, proj.pos)) < r + proj.radius for c, r in f.rig.hurt_spheres()):
                        self.vfx.clash(proj.pos)
                        if self._scoring and self._hurt(f, proj.damage):
                            f.hit_flash = 1.0
                            self._hit_event(f, proj.pos)
                        self.vfx.projectiles.remove(proj)
                        break

    def _detonate(self, proj, owner) -> None:
        """Shell blast (17.5): inner ring full damage, outer ring half; the Cannon
        is caught by its own blast, the Queen is immune to hers."""
        r_in, r_out, d_in, d_out = proj.blast
        self.vfx.explosion(proj.pos, size=r_out / data.SHELL_OUTER_R * 1.4)
        self.shake.kick(0.06 * proj.big)
        if not self._scoring:
            return
        for f in self.fighters:
            if f.state == State.DEATH or (id(f) == proj.owner and not proj.self_hit):
                continue
            d = max(0.0, min(length(sub(c, proj.pos)) - r for c, r in f.rig.hurt_spheres()))
            dmg = d_in if d <= r_in else (d_out if d <= r_out else 0.0)
            if dmg <= 0.0 or not self._hurt(f, dmg):
                continue
            f.hit_flash = 1.0
            push = norm((f.position[0] - proj.pos[0], 0.0, f.position[2] - proj.pos[2]))
            f.velocity = add(f.velocity, add(mul(push, 3.0), (0.0, 2.0, 0.0)))
            self._hit_event(f, f.rig.bone_world("Chest"))
            if id(f) != proj.owner:
                if owner is not None:
                    self.ult_of(owner).add(ULT_GAIN_DEAL)
                self.ult_of(f).add(ULT_GAIN_TAKE)

    def _burns(self, dt: float) -> None:
        # Overlapping flame patches don't stack: a fighter takes the strongest one (17.7).
        for f in self.fighters:
            if f.state == State.DEATH or f.position[1] >= 0.5:
                continue
            dps = max((b.dps for b in self.vfx.burns if b.owner != id(f)
                       and math.hypot(f.position[0] - b.pos[0], f.position[2] - b.pos[2]) < b.radius), default=0.0)
            if dps > 0.0 and self._hurt(f, dps * dt):
                if random.random() < dt * 30:                              # burning aura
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
