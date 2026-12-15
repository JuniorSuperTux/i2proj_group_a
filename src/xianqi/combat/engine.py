"""
Combat engine: weapon clash (CLAUDE.md 14.6), melee hits, the kits' skills
(17, 19), statuses, skill entities and death shatter.

Every hit goes through `damage()`: boost / dash multipliers, invulnerability, the
ultimate gauge (only hits that land charge it, 19.1), knockback (ignored while
dashing), stun and burn. Damage only lands on the authoritative side; the guest
runs the same hooks for the visuals.
"""

from __future__ import annotations

import math
import random
from collections import deque

from ..battle import data
from ..battle.state import BattleState
from ..game.pieces import Kind, Side
from ..render.combat_vfx import Particle, VFXSystem
from . import entities as E
from .fighter import ATTACK_STATES, CHARGE_MAX, Fighter, State
from .mathx import add, length, mul, norm, rand_unit, sub, xform_point
from .obb import contact_point, obb_intersect, obb_sphere

HITSTOP_CLASH = 0.115
PARRY_SYNC_WINDOW = 0.14      # s: simultaneous attack timing window for Perfect Parry / Deflect
PARRY_MUTUAL_WINDOW = 0.045   # s: ultra-tight dead-even timing = mutual perfect parry
PARRY_COUNTER_BONUS = 1.25    # +25% counter-attack damage after a Perfect Parry / Deflect
PARRY_DEFLECT_STUN = 0.36     # s: stagger opening on the deflected attacker
HITSTOP_HIT = 0.045
HITSTOP_MAX = 0.12            # (30) hit-stop grows with the damage: 0.05 s light ... 0.12 s heavy
HEAVY_HIT = 30.0              # (30) damage from which a hit plays the heavy thud
# (30) footfalls: where each locomotion cycle plants a foot (fraction of the clip), measured
# from the ankle's lowest point. A step sound plays when the playing cycle crosses one.
STEP_PHASES = {"Anim_Run": (0.04, 0.55), "Anim_Walk": (0.28, 0.75)}
SHAKE_A, SHAKE_K = 0.12, 25.0
ULT_GAIN_DEAL, ULT_GAIN_TAKE = 12.0, 6.0
LAG_COMP_MAX = 0.250
GHOST_TINTS = ((0.1, 1.0, 1.0), (1.0, 0.15, 0.85), (1.0, 0.9, 0.15))   # Sandevistan cyan / magenta / yellow
PLUNGE_TICK, PLUNGE_HITS, PLUNGE_DMG = 0.15, 3, 16.0
HELI_TICK, HELI_DMG, HELI_R = 0.15, 6.0, 2.6

TRAIL_COLORS = {
    Kind.GENERAL: (1.0, 0.55, 0.15), Kind.ADVISOR: (0.95, 0.75, 0.35), Kind.ELEPHANT: (0.8, 0.7, 0.55),
    Kind.HORSE: (0.85, 0.95, 1.0), Kind.CHARIOT: (1.0, 0.3, 0.2), Kind.CANNON: (1.0, 0.6, 0.2),
    Kind.SOLDIER: (1.0, 0.95, 0.75), Kind.QUEEN: (1.0, 0.35, 0.05),
}
TEAM_RGB = {Side.RED: (255, 42, 75), Side.BLACK: (0, 229, 255)}
ULT_AURA = {"gspear": (255, 120, 30), "pawn": (190, 240, 255), "cannon": (255, 150, 40), "chains": (255, 120, 30), "queen": (255, 110, 20),
            "kanabo": (230, 200, 120), "spear": (200, 230, 255), "guandao": (255, 80, 60), "crossbow": (120, 255, 200)}


class CameraShake:
    """Smooth, stutter-free multi-frequency harmonic trauma shake + damped physical recoil.
    Unlike frame-to-frame white noise (which reads as harsh micro-stutter at 60-144 Hz),
    continuous phase-coherent waves modulated by quadratic trauma decay produce weighty,
    fluid AAA camera recoil."""

    def __init__(self) -> None:
        self.t = 99.0
        self.amp = 0.0
        self._phase = 0.0
        self._seed = (0.7, 2.3, 4.1)
        self._cur = (0.0, 0.0, 0.0)

    def kick(self, amp: float = SHAKE_A) -> None:
        # Preserve continuity of current oscillation phase while smoothly boosting trauma
        cur_a = self.amp * math.exp(-7.5 * self.t)
        self.amp = min(0.55, max(amp * 1.35, cur_a + amp * 0.65))
        self.t = 0.0
        self._seed = (
            self._seed[0] + random.uniform(0.6, 1.4),
            self._seed[1] + random.uniform(0.6, 1.4),
            self._seed[2] + random.uniform(0.6, 1.4),
        )

    def update(self, dt: float):
        self.t += dt
        self._phase += dt
        # Slower, silkier decay (rate 7.5 instead of harsh 25.0) so impacts truly register
        env = self.amp * math.exp(-7.5 * self.t)
        if env < 5e-4:
            self._cur = (0.0, 0.0, 0.0)
            return self._cur
        p = self._phase
        sx, sy, sz = self._seed
        # Smooth organic dual-harmonic camera trauma (16-24 rad/s feels weighty, never jittery)
        ox = (0.68 * math.sin(p * 19.0 + sx) + 0.32 * math.sin(p * 31.0 + sx * 1.7)) * env
        oy = (0.72 * math.cos(p * 17.0 + sy) + 0.28 * math.sin(p * 29.0 + sy * 1.3)) * env * 0.85
        oz = (0.65 * math.sin(p * 15.0 + sz) + 0.35 * math.cos(p * 27.0 + sz * 1.5)) * env * 0.70
        # Gentle low-pass follow guarantees zero high-frequency frame-to-frame snapping
        k = 1.0 - math.exp(-26.0 * max(0.0, dt))
        cx, cy, cz = self._cur
        self._cur = (cx + (ox - cx) * k, cy + (oy - cy) * k, cz + (oz - cz) * k)
        return self._cur


class CombatEngine:
    def __init__(self, state: BattleState, fighters: dict, vfx: VFXSystem, shake: CameraShake, sound=None,
                 authoritative: bool = True, terrain=None, env: str = "sea") -> None:
        self.state = state
        self.by_side = dict(fighters)
        self.fighters = [fighters[s] for s in sorted(fighters, key=int)]
        self.status = {id(f): state.fighters[side] for side, f in fighters.items()}
        self.side_of = {id(f): side for side, f in fighters.items()}
        self.vfx = vfx
        self.shake = shake
        self.sound = sound
        self.authoritative = authoritative
        self.terrain = terrain
        self.env = str(env or "sea").lower()
        self.clash_count = 0
        self.last_parry_winner: int = -1               # -1 = mutual perfect parry, else winning Side int
        self.log: list[str] = []
        self.net_events: list[dict] = []
        self.combat_events: list[dict] = []            # local cinematic UI/camera/post-FX event queue
        self.lag_comp: dict[int, float] = {}
        self._clock = 0.0
        self._hurt_hist: dict[int, deque] = {id(f): deque() for f in self.fighters}
        self._blade_prev: dict[int, list] = {}         # last frame's blade segments (swept hits, 22)
        self._waves: list[list] = []                   # Pawn ult wind charges: [f, origin, fwd, r, r_end, hit, smoke_at]
        self._timers: dict = {}                        # per-fighter skill clocks (breath ticks, meteor rain)
        self.entities: list[E.Ent] = []
        self.marks: list[tuple] = []                 # lasting floor decals: (x, z, r, kind, owner)
        self._once: dict = {}
        self._ghost_t: dict[int, float] = {}
        self._cast = 0
        self._chain_burns: dict[int, list] = {}
        self.rng = random.Random(1234)
        self.listener: Fighter | None = None           # (30) the local fighter: sounds are heard from here
        self._snd: dict[int, list] = {}                # per fighter: [airborne, state, stride, vy]
        self.predicted_hit_at = -9.0                    # (30) guest: last locally shown melee hit
        self._predicted_shell_at = -9.0                 # guest: last locally fired predicted shell
        self._swinging: dict[int, bool] = {}            # (32) was the weapon in a hit window last frame
        self._ult_prev: dict[int, tuple] = {}           # (34) (ult time left, state) last frame
        self._blade: dict[int, list] = {}               # Dragon blade: [extend last frame, rising, reeling]
        self.water_steps: list[tuple[float, float, float, float]] = []
        self.water_impacts: list[tuple[float, float, float, float, float]] = []

    # -- lookup helpers -------------------------------------------------------------------
    def ult_of(self, f: Fighter):
        return self.state.ults[self.side_of[id(f)]]

    def opponent(self, f: Fighter) -> Fighter:
        return self.fighters[1] if f is self.fighters[0] else self.fighters[0]

    def fighter_of(self, side) -> Fighter | None:
        return self.by_side.get(Side(int(side)))

    def enemies_of(self, side) -> list[Fighter]:
        return [f for f in self.fighters if int(self.side_of[id(f)]) != int(side) and f.state != State.DEATH]

    def all_fighters(self) -> list[Fighter]:
        return [f for f in self.fighters if f.state != State.DEATH]

    @staticmethod
    def away(p, q):
        d = (q[0] - p[0], 0.0, q[2] - p[2])
        L = math.hypot(d[0], d[2])
        return (d[0] / L, 0.0, d[2] / L) if L > 1e-4 else (1.0, 0.0, 0.0)

    def once(self, key, f: Fighter) -> bool:
        s = self._once.setdefault(key, set())
        if id(f) in s:
            return False
        s.add(id(f))
        return True

    @property
    def scoring(self) -> bool:
        return self.authoritative and not self.state.finished

    def _emit_combat_event(self, ev: dict) -> None:
        evs = getattr(self, "combat_events", None)
        if evs is None:
            evs = self.combat_events = []
        evs.append(ev)
        if len(evs) > 64:
            self.combat_events = evs[-64:]

    def record_damage_number(self, point, amount: float, heavy: bool = False, *,
                             crit: bool = False, burn: bool = False, side: int = 0) -> None:
        if amount < 0.5:
            return
        self._emit_combat_event({
            "kind": "damage_num",
            "pos": tuple(point),
            "amount": float(amount),
            "heavy": bool(heavy),
            "crit": bool(crit),
            "burn": bool(burn),
            "side": int(side),
        })

    # -- damage pipeline (19.3) -----------------------------------------------------------------
    def damage(self, atk: Fighter | None, tgt: Fighter, amount: float, *, point=None, knock=None,
               controls: bool = True, stun: float = 0.0, burn=None, shake: float = 0.05,
               leave_mark: bool = True) -> bool:
        if not self.scoring or tgt.state == State.DEATH or tgt.invulnerable:
            return False
        crit = False
        if atk is not None and atk is not tgt and atk.counter_buff_t > 0.0:
            amount *= PARRY_COUNTER_BONUS
            atk.counter_buff_t = 0.0
            crit = True
        if atk is not None and atk.buff_t > 0.0:
            amount *= data.BOOST_DAMAGE
        if tgt.buff_t > 0.0:
            amount *= data.BOOST_DEFENSE
        if tgt.dashing:
            amount *= data.DASH_DAMAGE_TAKEN
        prev_alive = self.status[id(tgt)].alive
        self.status[id(tgt)].apply_damage(amount)
        tgt.hit_flash = 1.0
        hit_pt = point or tgt.rig.bone_world("Chest")
        heavy = amount >= HEAVY_HIT or crit
        tgt_side = int(self.side_of[id(tgt)])
        atk_pos = atk.position if atk is not None else self.opponent(tgt).position
        self.on_hit(tgt, hit_pt, heavy, leave_mark=leave_mark, amount=amount, crit=crit, atk_pos=atk_pos)
        self.shake.kick(max(shake, 0.09 if crit else shake))
        self.net_events.append({
            "e": "hit", "s": tgt_side, "p": [round(v, 3) for v in hit_pt],
            "h": heavy, "d": round(amount, 1), "cr": crit,
        })
        if prev_alive and not self.status[id(tgt)].alive:
            self._emit_combat_event({
                "kind": "ko",
                "pos": tuple(hit_pt),
                "loser": tgt_side,
                "winner": int(Side(tgt_side).opponent),
            })
        if atk is not None and atk is not tgt:
            atk.landed = True                                     # (28) basic -> special cancel
            self.ult_of(atk).add(ULT_GAIN_DEAL)
        self.ult_of(tgt).add(ULT_GAIN_TAKE)
        if knock is not None:
            tgt.knock(knock, controls)
        if stun > 0.0:
            tgt.apply_stun(stun)
        if burn is not None:
            tgt.apply_burn(burn[0], burn[1], int(self.side_of[id(atk)]) if atk else 0)
        return True

    def damage_side(self, owner, tgt: Fighter, amount: float, **kw) -> bool:
        return self.damage(self.fighter_of(owner), tgt, amount, **kw)

    def knock_side(self, owner, tgt: Fighter, vel) -> None:
        if self.scoring:
            tgt.knock(vel, True)

    # -- entities, marks, impacts ----------------------------------------------------------------
    def spawn(self, ent: E.Ent) -> None:
        self.entities.append(ent)
        if self.authoritative:
            self.net_events.append(ent.net())

    def _store_mark(self, x: float, z: float, r: float, kind: str, owner: int) -> bool:
        for i, (mx, mz, mr, mkind, mowner) in enumerate(self.marks):
            if mkind == kind and mowner == owner and mr >= r - 1e-3:
                thresh = min(r, mr) * 0.45
                if (x - mx) ** 2 + (z - mz) ** 2 <= thresh * thresh:
                    self.marks.append(self.marks.pop(i))
                    return False
        self.marks.append((x, z, r, kind, owner))
        if len(self.marks) > 60:
            self.marks = self.marks[-60:]
        return True

    def add_mark(self, x: float, z: float, r: float, kind: str, owner) -> None:
        own = int(owner)
        if self._store_mark(x, z, r, kind, own) and self.authoritative:
            self.net_events.append({"e": "mark", "a": [round(x, 2), round(z, 2), round(r, 2), kind, own]})

    def export_net_state(self) -> dict:
        """Host: snapshot all live skill entities and floor marks for a reconnecting guest."""
        ents = []
        for ent in self.entities:
            if ent.alive:
                d = ent.net()
                d["age"] = round(ent.age, 3)
                ents.append(d)
        marks = [[round(x, 2), round(z, 2), round(r, 2), kind, own] for x, z, r, kind, own in self.marks]
        return {"e": "ent_sync", "ents": ents, "marks": marks}

    def on_net_event(self, ev: dict) -> None:
        """Guest: rebuild entities / marks / shells the host spawned."""
        from ..net import protocol as P
        kind = ev.get("e")
        if kind == "ent":
            a = ev.get("a")
            if isinstance(a, list):
                ent = E.make(str(ev.get("k")), int(ev.get("o", 0)), a)
                if ent is not None:
                    ent.age = P.finite(ev.get("age"), 0.0, 0.0, 60.0)
                    self.entities.append(ent)
        elif kind == "mark":
            a = ev.get("a")
            if isinstance(a, list) and len(a) == 5:
                self._store_mark(P.finite(a[0], 0, -40, 40), P.finite(a[1], 0, -40, 40),
                                 P.finite(a[2], 0.5, 0.05, 15), str(a[3]), int(P.finite(a[4], 0, 0, 1)))
        elif kind == "ent_sync":
            self.entities.clear()
            ents = ev.get("ents")
            if isinstance(ents, list):
                for item in ents[:64]:
                    if isinstance(item, dict) and isinstance(item.get("a"), list):
                        ent = E.make(str(item.get("k")), int(item.get("o", 0)), item["a"])
                        if ent is not None:
                            ent.age = P.finite(item.get("age"), 0.0, 0.0, 60.0)
                            self.entities.append(ent)
            marks = ev.get("marks")
            if isinstance(marks, list):
                self.marks.clear()
                for a in marks[:60]:
                    if isinstance(a, list) and len(a) == 5:
                        self._store_mark(P.finite(a[0], 0, -40, 40), P.finite(a[1], 0, -40, 40),
                                         P.finite(a[2], 0.5, 0.05, 15), str(a[3]), int(P.finite(a[4], 0, 0, 1)))
        elif kind == "shell":
            self._on_net_shell(ev)

    def _on_net_shell(self, ev: dict) -> None:
        from ..net import protocol as P
        o = ev.get("o")
        p = ev.get("p")
        d = ev.get("d")
        if o not in (0, 1) or not (isinstance(p, list) and len(p) == 3 and isinstance(d, list) and len(d) == 3):
            return
        f = self.fighter_of(o)
        if f is None:
            return
        # If this is our own local fighter and we already spawned the predicted shell, skip duplicate.
        if f is self.listener and self._clock - self._predicted_shell_at < 0.45:
            self._predicted_shell_at = -9.0
            return
        src = (P.finite(p[0], 0, -40, 40), P.finite(p[1], 1, -5, 60), P.finite(p[2], 0, -40, 40))
        aim = norm((P.finite(d[0], 0, -1, 1), P.finite(d[1], 0, -1, 1), P.finite(d[2], 1, -1, 1)))
        special = bool(ev.get("sp"))
        is_cannon = bool(ev.get("c"))
        r_in, r_out = data.SHELL_INNER_R, data.SHELL_OUTER_R
        d_in, d_out = data.SHELL_INNER_DMG, data.SHELL_OUTER_DMG
        if special:
            r_in, r_out = r_in * data.SHELL_SPECIAL_RADIUS, r_out * data.SHELL_SPECIAL_RADIUS
            d_in, d_out = d_in * data.SPECIAL_DAMAGE_SCALE, d_out * data.SPECIAL_DAMAGE_SCALE
        try:
            self.vfx.muzzle(src, aim, backblast=is_cannon, scale=1.35 if special else 1.0)
        except TypeError:
            self.vfx.muzzle(src, aim)
        if is_cannon:
            self._sfx("cannon", f, 1.0 if special else 0.8, pitch=0.9 if special else None)
        else:
            self._sfx("laser", f, 0.7, pitch=0.8)
        self.vfx.projectile(src, aim, id(f), d_in, "shell", blast=(r_in, r_out, d_in, d_out),
                            self_hit=is_cannon, big=1.6 if special else 1.0)
        self.shake.kick(0.06 if special else 0.04)

    def fx_impact(self, p, r: float, kind: str, owner=0) -> None:
        v = self.vfx
        col = TEAM_RGB[Side(int(owner))] if owner in (0, 1) else (255, 160, 60)
        self._impact_sound(p, kind)
        if kind == "meteor":
            v.explosion(p, size=1.5)
            v.shockwaves.append([(p[0], p[1] + 0.02, p[2]), 0.0, 0.8, (255, 140, 40)])
            self.shake.kick(0.08)
        elif kind == "nuke":
            v.nuke(p, r)
            self.shake.kick(0.42)
        elif kind == "bubble":
            for _ in range(26):
                v.particles.append(Particle(p, mul(rand_unit(), random.uniform(1.5, 4.0)), 0.5, 0.5, 0.05, col,
                                            "spark", gravity=3.0))
        elif kind == "field_push":
            v.shockwaves.append([(p[0], p[1] + 0.05, p[2]), 0.0, r / 3.5, col])
            v.flash(add(p, (0.0, 1.0, 0.0)), tuple(c / 255 for c in col), 24.0, 0.25)
            for i in range(32):
                ang = i * (2.0 * math.pi / 32.0) + random.uniform(-0.1, 0.1)
                spd = random.uniform(9.0, 15.0)
                vel = (math.cos(ang) * spd, random.uniform(1.2, 4.2), math.sin(ang) * spd)
                pos = (p[0] + math.cos(ang) * 0.5, p[1] + random.uniform(0.3, 1.2), p[2] + math.sin(ang) * 0.5)
                v.particles.append(Particle(pos, vel, 0.36, 0.36, random.uniform(0.05, 0.09), col, "ember", gravity=4.0))
            self.shake.kick(0.14)
            if self.sound and hasattr(self.sound, "play"):
                self.sound.play("dash", 0.75, pitch=0.72)
        elif kind == "bolt_hit":
            v.clash(p)
        elif kind == "chariot_break":                     # chariot smashes into a wall (24)
            v.explosion(p, size=0.8)
            for _ in range(40):
                v.particles.append(Particle(p, add(mul(rand_unit(), random.uniform(2.0, 7.0)), (0, 3.0, 0)),
                                            1.4, 1.4, random.uniform(0.06, 0.16),
                                            random.choice([(110, 40, 18), (90, 30, 14), (200, 160, 70)]), "chunk",
                                            gravity=9.81))
            for _ in range(12):
                v.particles.append(Particle(p, mul(rand_unit(), 1.2), 1.2, 1.2, 0.5, (120, 105, 90), "smoke", grow=1.0))
            self.shake.kick(0.12)
        elif kind == "riptide_wall":                      # riptide crash (24)
            v.clash(p)
            v.shockwaves.append([(p[0], max(0.02, p[1] - 0.95), p[2]), 0.0, 0.6, col])
            for _ in range(30):
                v.particles.append(Particle(p, mul(rand_unit(), random.uniform(3.0, 8.0)), 0.9, 0.9, 0.08,
                                            (150, 135, 120), "chunk", gravity=9.81))
            for _ in range(18):
                v.particles.append(Particle(p, mul(rand_unit(), 2.0), 0.6, 0.6, 0.3, (190, 230, 255), "smoke", grow=1.2))
            self.shake.kick(0.16)
        elif kind == "missile":                           # chariot missile explosion (24)
            v.explosion(p, size=2.4)
            v.shockwaves.append([(p[0], p[1] + 0.02, p[2]), 0.0, 1.2, (255, 140, 40)])
            v.flash(p, (1.0, 0.6, 0.2), 40.0, 0.25)
            self.shake.kick(0.3)
        elif kind == "net_launch":
            v.flash(p, (1.0, 0.86, 0.38), 18.0, 0.14)
            glow_c = (255, 224, 102) if int(owner) == 0 else (120, 255, 195)
            for _ in range(18):
                v.particles.append(Particle(p, mul(rand_unit(), random.uniform(2.5, 7.0)), 0.30, 0.30, 0.04,
                                            random.choice([(255, 245, 185), glow_c]), "spark", gravity=2.2))
            for _ in range(12):
                v.particles.append(Particle(p, add(mul(rand_unit(), random.uniform(1.0, 3.2)), (0.0, 0.4, 0.0)),
                                            0.42, 0.42, random.uniform(0.035, 0.068),
                                            random.choice([glow_c, (255, 248, 200)]), "glitter", gravity=0.4))
            for _ in range(10):
                v.particles.append(Particle(p, add(mul(rand_unit(), random.uniform(1.2, 3.6)), (0.0, 0.5, 0.0)),
                                            0.34, 0.34, random.uniform(0.05, 0.095), glow_c, "ember", grow=0.12))
        elif kind == "net":
            by = self.terrain.floor_y(p[0], p[2]) if self.terrain is not None else max(0.0, p[1] - 0.9)
            v.shockwaves.append([(p[0], by + 0.05, p[2]), 0.0, 0.62, (255, 205, 95)])
            v.flash(p, (1.0, 0.80, 0.30), 22.0, 0.18)
            self.shake.kick(0.08)
            for _ in range(28):
                vel = add(mul(rand_unit(), random.uniform(2.5, 6.5)), (0.0, random.uniform(0.5, 3.0), 0.0))
                v.particles.append(Particle(p, vel, 0.48, 0.48, 0.05,
                                            random.choice([(255, 225, 130), col, (255, 180, 60)]), "spark", gravity=5.0))
            for _ in range(10):
                ang = random.uniform(0.0, math.tau)
                v.particles.append(Particle((p[0] + math.cos(ang) * 0.72, by + 0.08, p[2] + math.sin(ang) * 0.72),
                                            (math.cos(ang) * 1.8, random.uniform(1.0, 2.8), math.sin(ang) * 1.8),
                                            0.6, 0.6, 0.055, (140, 125, 100), "chunk", gravity=9.81))
        elif kind == "net_break":
            v.flash(p, (1.0, 0.85, 0.45), 14.0, 0.12)
            for _ in range(20):
                vel = add(mul(rand_unit(), random.uniform(2.5, 6.5)), (0.0, random.uniform(1.5, 4.5), 0.0))
                v.particles.append(Particle(p, vel, 0.75, 0.75, random.uniform(0.04, 0.085),
                                            random.choice([(70, 74, 84), (195, 155, 65), (235, 195, 95)]), "chunk", gravity=9.81))
            for _ in range(18):
                v.particles.append(Particle(p, mul(rand_unit(), random.uniform(3.0, 7.0)), 0.35, 0.35, 0.045,
                                            (255, 220, 120), "spark", gravity=4.0))
        impact_strength = {
            "meteor": 1.6, "nuke": 2.2, "bubble": 0.65, "field_push": 1.3,
            "bolt_hit": 0.65, "riptide_wall": 1.2, "missile": 1.8, "net": 0.7,
        }.get(kind)
        if impact_strength is not None:
            self.water_impacts.append((p[0], p[1], p[2], max(0.5, float(r)), impact_strength))
            if len(self.water_impacts) > 64:
                self.water_impacts = self.water_impacts[-64:]

    # -- per frame -----------------------------------------------------------------------------
    def update(self, dt: float) -> None:
        a, b = self.fighters
        self._clock += dt
        for f in self.fighters:
            self._events(f)
            self._telegraph(f)
            self._continuous(f, dt)
            self._trails(f)
            self._record_hurtboxes(f)
            self._audio(f)
        if not self.authoritative and self.listener is not None and not self.state.finished:
            self._predict_hit(self.listener, self.opponent(self.listener))
        if self.scoring:
            if not self._check_clash(a, b):
                self._check_hit(a, b)
                self._check_hit(b, a)
            for f in self.fighters:
                self._kit_contacts(f, dt)
            self._floor_damage(dt)
        self._update_waves(dt)
        for ent in list(self.entities):
            ent.update(dt, self)
            if not ent.alive:
                self.entities.remove(ent)
        self._projectiles()
        for f in self.fighters:                        # blade positions for next frame's swept test
            self._blade_prev[id(f)] = [(p.base, p.tip) for p in self._socket_parts(f) if p.matrix is not None]
        for f in self.fighters:
            st = self.status[id(f)]
            f.rig.hp_ratio = st.hp_ratio
            if not st.alive and f.state != State.DEATH:
                f.die()
            if f.state == State.DEATH:
                self._death(f, dt)

    # -- simultaneous-attack perfect parry / deflect -------------------------------------------------
    def _telegraph(self, f: Fighter) -> None:
        """Emit a crisp ~160 ms weapon-tip glint + subtle cue during heavy / special / ult wind-ups."""
        if f.telegraph_emitted or f.state == State.DEATH:
            return
        tkind = f.telegraph_kind()
        if tkind is None:
            return
        w = f.windows()
        if w and f.frame >= w[0][0]:
            f.telegraph_emitted = True
            return
        parts = self._socket_parts(f)
        if parts and parts[0].matrix is not None:
            pos = parts[0].tip
        else:
            pos = add(f.position, add(mul(f.rig.forward(), 0.75), (0.0, 1.35 * f.rig.scale, 0.0)))
        f.telegraph_emitted = True
        if hasattr(self.vfx, "telegraph_glint"):
            self.vfx.telegraph_glint(pos, kind=tkind)
        self._sfx("telegraph_ult" if tkind == "ult" else "telegraph", f, 0.72 if tkind == "ult" else 0.52)

    def _parry_contact(self, a: Fighter, b: Fighter):
        """Return world clash point if both fighters' simultaneous attacks meet, else None."""
        # 1. Direct weapon OBB intersection (exact blade-on-blade contact)
        if a.melee() and b.melee() and a.kit.kit != "chains" and b.kit.kit != "chains":
            for _pa, oa in a.rig.weapon_obbs(a.hit_scale()):
                for _pb, ob in b.rig.weapon_obbs(b.hit_scale()):
                    if obb_intersect(oa, ob):
                        return contact_point(oa, ob)
        # 2. Simultaneous-attack timing intersection across all melee/zone/spear/dragon/chain kits
        dt_start = abs(a.attack_started_at - b.attack_started_at)
        if dt_start > PARRY_SYNC_WINDOW:
            return None
        if not (a.active_window() or b.active_window()
                or a.state in (State.PLUNGE, State.WHIRL)
                or b.state in (State.PLUNGE, State.WHIRL)):
            return None
        rel_ab = (b.position[0] - a.position[0], b.position[2] - a.position[2])
        dist = math.hypot(*rel_ab)
        dy = abs(b.position[1] - a.position[1])
        reach = max(a.parry_reach(), b.parry_reach()) + 0.55
        if dist > reach or dy > 2.2:
            return None
        if dist > 0.35:
            fa, fb = a.rig.forward(), b.rig.forward()
            dir_ab = (rel_ab[0] / dist, rel_ab[1] / dist)
            facing_a = fa[0] * dir_ab[0] + fa[2] * dir_ab[1]
            facing_b = -(fb[0] * dir_ab[0] + fb[2] * dir_ab[1])
            if facing_a < 0.20 or facing_b < 0.20:
                return None
        pa = add(a.position, (0.0, 1.15 * a.rig.scale, 0.0))
        pb = add(b.position, (0.0, 1.15 * b.rig.scale, 0.0))
        return mul(add(pa, pb), 0.5)

    def _check_clash(self, a: Fighter, b: Fighter) -> bool:
        """Simultaneous-Attack Perfect Parry / Deflect (replaces blocking):
        when both fighters strike at the precise same moment, their weapons clash
        and deflect cleanly with crystalline sparks, freeze-frame hitstop, and a
        counter-attack opening."""
        if not (a.is_parry_strike() and b.is_parry_strike()):
            return False
        if "clash" in a.hit_targets or "clash" in b.hit_targets:
            return False
        p = self._parry_contact(a, b)
        if p is None:
            return False

        delta = a.attack_started_at - b.attack_started_at
        # Ultra-tight dead-even timing -> Mutual Perfect Parry; slightly later reactive strike -> Perfect Deflect!
        if abs(delta) <= PARRY_MUTUAL_WINDOW:
            winner: Fighter | None = None
            winner_side = -1
        elif delta > 0.0:
            winner = a
            winner_side = int(self.side_of[id(a)])
        else:
            winner = b
            winner_side = int(self.side_of[id(b)])

        for f, opp in ((a, b), (b, a)):
            f.hit_targets.add("clash")
            f.hit_targets.add(id(opp))
            f.hit_flash = 0.85
            f.parry_flash_t = 1.0
            if winner is None:
                f.hitstop = HITSTOP_CLASH
                f.pending_recoil = f.rig.forward()
                f.counter_buff_t = max(f.counter_buff_t, 1.5)
                self.ult_of(f).add(14.0)
            elif f is winner:
                f.hitstop = HITSTOP_CLASH * 0.80
                f.pending_recoil = None
                f.counter_buff_t = max(f.counter_buff_t, 1.8)
                self.ult_of(f).add(16.0)
            else:
                f.hitstop = HITSTOP_CLASH
                f.pending_recoil = f.rig.forward()
                f.apply_stun(PARRY_DEFLECT_STUN)

        self.on_clash(p, winner_side=winner_side)
        self.net_events.append({"e": "clash", "p": [round(v, 3) for v in p], "w": winner_side})
        return True

    IMPACT_SOUNDS = {                                  # (33) fx_impact kind -> (sound, volume, pitch)
        "meteor": [("explosion", 0.9, 0.9)],
        "nuke": [("nuke", 1.0, None), ("explosion", 1.0, 0.75)],
        "chariot_break": [("explosion", 0.8, 1.1)],
        "missile": [("explosion", 1.0, 0.85), ("cannon", 0.6, 0.8)],
        "bolt_hit": [("piece_pick", 0.7, 1.35)],
        "riptide_wall": [("clash", 0.6, 0.8)],
        "net_launch": [("dash", 0.65, 1.35)],
        "net": [("clash", 0.85, 0.92), ("clang", 0.55, 1.15)],
        "net_break": [("clang", 0.5, 1.3)],
    }

    def _impact_sound(self, p, kind: str) -> None:
        for name, vol, pitch in self.IMPACT_SOUNDS.get(kind, ()):
            self.sfx_at(name, p, vol, pitch)

    def on_clash(self, p, winner_side: int = -1) -> None:
        self.vfx.clash(p)
        self.shake.kick(SHAKE_A * 1.45)
        for f in self.fighters:
            f.parry_flash_t = max(f.parry_flash_t, 1.0)
            if getattr(f, "rig", None) is not None:
                f.rig.parry_glow = 1.25
                f.rig.parry_color = (1.0, 0.94, 0.72)
        if self.sound and hasattr(self.sound, "play"):
            self.sound.play("clash", 0.95)                 # metal-on-metal impact
            self.sound.play("parry_chime", 0.88)           # crystalline Frutiger Aero glass-bell ring
            self.sound.play("clang", 0.38, pitch=1.18)
        elif self.sound:
            self.sound.clang()
        self.clash_count += 1
        self.last_parry_winner = int(winner_side)
        self.log.append("PERFECT PARRY" if winner_side == -1 else "PERFECT DEFLECT")
        self._emit_combat_event({
            "kind": "parry",
            "pos": tuple(p),
            "winner": int(winner_side),
        })

    def on_hit(self, tgt: Fighter, point, heavy: bool = False, leave_mark: bool = True,
               amount: float = 0.0, crit: bool = False, atk_pos=None) -> None:
        tgt.hit_flash = 1.0
        tgt.rig.flinch(1.45 if (heavy or crit) else 1.0)     # (30) the body snaps back from the blow
        side = self.side_of[id(tgt)]
        team = TEAM_RGB[side]
        opp = self.opponent(tgt)
        src_pos = atk_pos if atk_pos is not None else opp.position
        d = norm((point[0] - src_pos[0], 0.0, point[2] - src_pos[2]))
        if length(d) < 0.5:
            d = rand_unit()
        for _ in range(10 if crit else 6):
            sp_col = (140, 245, 255) if crit else team
            self.vfx.particles.append(Particle(point, mul(rand_unit(), random.uniform(2.5, 6.0 if crit else 5.0)),
                                               0.28, 0.28, 0.036 if crit else 0.03,
                                               sp_col, "spark", gravity=5.0))
        # (30) gel "blood" in the target's team colour: a spray along the blow plus slow drops
        n = 28 if (heavy or crit) else 16
        for _ in range(n):
            sp = random.uniform(2.0, 5.5) * (1.3 if (heavy or crit) else 1.0)
            v = add(mul(d, sp), mul(rand_unit(), random.uniform(0.6, 1.8)))
            v = (v[0], v[1] + random.uniform(0.8, 3.2), v[2])
            life = random.uniform(0.45, 0.85)
            self.vfx.particles.append(Particle(point, v, life, life, random.uniform(0.028, 0.065), team, "blood",
                                               gravity=13.0))
        if leave_mark and self.authoritative and (heavy or random.random() < 0.6):
            ox, oz = d[0] * random.uniform(0.3, 0.9), d[2] * random.uniform(0.3, 0.9)
            self.add_mark(tgt.position[0] + ox, tgt.position[2] + oz,
                          random.uniform(0.18, 0.34) * (1.4 if heavy else 1.0), "stain", int(side))
        # Material-aware hit audio layering: steel-on-armor clang for heavily armored pieces + blade-on-gel slice
        armored = tgt.piece in (Kind.GENERAL, Kind.CHARIOT, Kind.ELEPHANT, Kind.HORSE, Kind.QUEEN)
        if opp.kit.kit in ("pawn", "queen"):
            self._sfx("sword_hit", tgt, 1.0 if heavy else 0.85,
                      pitch=random.uniform(0.82, 0.9) if heavy else random.uniform(0.95, 1.08))
            if armored:
                self._sfx("armor_hit", tgt, 0.62 if heavy else 0.42)
        else:
            self._sfx("hit_heavy" if heavy else "hit", tgt)
            if armored:
                self._sfx("armor_hit", tgt, 0.58 if heavy else 0.36)
        if crit:
            self._sfx("parry_chime", tgt, 0.55, pitch=1.32)
        if amount > 0.0:
            self.record_damage_number(point, amount, heavy, crit=crit, side=int(side))
        self._emit_combat_event({
            "kind": "hit",
            "pos": tuple(point),
            "target_side": int(side),
            "attacker_pos": tuple(src_pos),
            "heavy": bool(heavy),
            "crit": bool(crit),
            "amount": float(amount),
        })

    # -- sounds (30) ----------------------------------------------------------------------------------
    def sfx_at(self, name: str, p, volume: float = 1.0, pitch: float | None = None) -> None:
        """(33) A sound at a world point, quieter the farther it is from the local fighter."""
        if not self.sound or not hasattr(self.sound, "play"):
            return
        lis = self.listener
        if lis is not None:
            volume *= 1.0 / (1.0 + math.dist(p, lis.position) / 9.0)
        self.sound.play(name, volume, pitch=pitch)

    def _sfx(self, name: str, f: Fighter, volume: float = 1.0, pitch: float | None = None) -> None:
        if not self.sound or not hasattr(self.sound, "play"):
            return
        lis = self.listener
        if lis is not None and f is not lis:
            dist = math.dist(f.position, lis.position)
            volume *= 1.0 / (1.0 + dist / 6.0)
        self.sound.play(name, volume, pitch=pitch)

    def _dragon_audio(self, f: Fighter, k: int) -> None:
        """Dragon whip-sword: the lash plays the moment the blade starts shooting out (its
        peak lands on the hit window ~7 frames later), the reel-in when the extended blade
        starts its slow retract (data.DRAGON_RETRACT). Driven by rig.extend, which puppets
        also animate, so the guest hears the opponent's blade the same way."""
        ext = f.rig.extend
        last, rising, reeling = self._blade.get(k, [ext, False, False])
        d = ext - last
        if d > 0.004 and not rising and f.state != State.DEATH:
            rising, reeling = True, False
            self._sfx("dragon_lash", f, 1.0)
        elif d < -0.0005:
            rising = False
            # slow fall from (near) full extension = the reel-in; a fast dip (a new swing
            # taking over) is not
            if not reeling and last > 0.85 and -d < 0.06:
                reeling = True
                self._sfx("dragon_retract", f, 0.9)
        elif ext <= 0.001:
            rising = reeling = False
        self._blade[k] = [ext, rising, reeling]

    def _audio(self, f: Fighter) -> None:
        """Footsteps, jumps, landings and dashes from what each fighter actually does, so the
        puppet on the guest sounds the same as a simulated fighter. A footstep plays the
        moment a foot of the animated body comes down on the floor (30)."""
        k = id(f)
        air = f.airborne
        prev = self._snd.get(k)
        if prev is None:
            self._snd[k] = [air, f.state, None, f.velocity[1], f.position]
            return
        was_air, was_state, feet, was_vy, was_pos = prev
        if f.state == State.DASH and was_state != State.DASH:
            self._sfx("dash", f)
            if f is self.listener:
                self._emit_combat_event({"kind": "fov_kick", "delta": 9.5, "boom": 0.42, "roll": 2.2, "hold": 0.06})
            if hasattr(self.vfx, "biome_step"):
                self.vfx.biome_step(f.position, self.env, strength=1.25, kind="dash")
        if f.kit.kit == "crossbow":                       # bow charge-up: starts on hold, stops on release/cancel
            if f.state == State.AIM and was_state != State.AIM:
                self._sfx("bow_charge", f, 1.0, pitch=1.0)
            elif was_state == State.AIM and f.state != State.AIM:
                if self.sound and hasattr(self.sound, "stop"):
                    self.sound.stop("bow_charge")
                    self.sound.stop("bow_hold")
            if f.state == State.AIM and self.sound and hasattr(self.sound, "hold") and (self.listener is None or f is self.listener):
                if f.charge >= (data.BOW_ULT_CHARGE if f.ult_left > 0.0 else CHARGE_MAX) - 1e-6:
                    self.sound.hold("bow_hold", 1.0)
        if air and not was_air and f.velocity[1] > 5.0 and f.state != State.DEATH:
            self._sfx("jump", f)
        elif air and was_air and f.velocity[1] - was_vy > 2.0 and f.state == State.AIRBORNE and f.knock_t <= 0.0:
            self._sfx("jump", f, 0.5, pitch=1.22)             # double jump: fainter and lighter (31)
        if was_air and not air and was_vy < -3.0 and f.state != State.CLIMB:
            land_str = min(1.0, 0.4 + (-was_vy) / 18.0)
            self._sfx("land", f, land_str)
            if hasattr(self.vfx, "biome_step"):
                self.vfx.biome_step(f.position, self.env, strength=land_str * 1.4, kind="land")
            if land_str >= 0.72 and self.authoritative:
                self.add_mark(f.position[0], f.position[2], 0.55 * land_str,
                              "scorch" if self.env == "lava" else "stain", int(self.side_of[id(f)]))
        # (34) danger cue: an ultimate just started (rising ult timer or an ult state), heard by
        # both players at full volume - it is a warning
        prev_ult, prev_st = self._ult_prev.get(k, (f.ult_left, f.state))
        ult_states = (State.ULT_CAST, State.ULT_TARGET, State.MISSILE)
        if f.state != State.DEATH and ((f.ult_left > prev_ult + 0.5) or (f.state in ult_states and prev_st not in ult_states)):
            if self.sound and hasattr(self.sound, "play"):
                self.sound.play("peril")
        self._ult_prev[k] = (f.ult_left, f.state)
        if f.kit.kit == "queen":
            self._dragon_audio(f, k)
        # (32) slices: a whoosh each time a weapon swing enters a hit window (puppets too);
        # the Dragon's segmented blade has its own lash (_dragon_audio)
        act = f.active_window() and f.kit.kit not in ("cannon", "crossbow", "queen")
        if act and not self._swinging.get(k, False):
            heavy = f.is_finisher() or f.state == State.SPECIAL
            kit = f.kit.kit
            if kit in ("pawn", "queen"):
                # (33) swords: a sharp katana cut, lower for finishers / specials
                self._sfx("swing_sword", f, 1.0 if heavy else 0.8, pitch=random.uniform(0.85, 0.92) if heavy else None)
            else:
                # polearms: the heavier swish, deepest for the Chariot's Guan Dao
                base = 0.78 if kit == "guandao" else 0.92
                self._sfx("swing", f, 0.95 if heavy else 0.75, pitch=base * (0.9 if heavy else 1.0) * random.uniform(0.96, 1.04))
        self._swinging[k] = act
        speed = math.hypot(f.velocity[0], f.velocity[2])
        walking = (not air and speed > 0.6 and f.state not in (State.DASH, State.CLIMB, State.DEATH, State.STUN))
        rig = f.rig
        if rig.leg_w > 0.5 and f.state in ATTACK_STATES:
            clip, t = rig.leg_clip, rig.leg_time               # legs walking under a swing
        else:
            clip, t = rig.clip, rig.clip_time
        cyc = None
        if clip in STEP_PHASES:
            L = rig.clip_length(clip)
            cyc = (clip, (t / L) % 1.0 if L > 0 else 0.0)
        if walking and cyc is not None and feet is not None and feet[0] == cyc[0]:
            a, b = feet[1], cyc[1]
            d = (b - a + 0.5) % 1.0 - 0.5                     # signed: the walk plays backwards too
            lo, hi = (a, a + d) if d >= 0 else (a + d, a)
            for ph in STEP_PHASES[clip]:
                if any(lo < ph + w <= hi for w in (-1.0, 0.0, 1.0)):
                    step_str = 0.5 + min(0.5, speed / 10.0)
                    in_water = (self.terrain is not None and self.terrain.water_level(f.position[0], f.position[2]) is not None)
                    if in_water:
                        self._sfx("splash", f, step_str * 0.65, pitch=random.uniform(1.05, 1.30))
                    elif self.env == "sea":
                        self._sfx("step_wet", f, step_str)
                    elif self.env == "lava":
                        self._sfx("step_rock", f, step_str)
                    else:
                        self._sfx("step_marble", f, step_str)
                    if hasattr(self.vfx, "biome_step"):
                        self.vfx.biome_step(f.position, self.env, strength=step_str * 0.75, kind="step")
                    self.water_steps.append((f.position[0], f.position[1], f.position[2], step_str))
                    if len(self.water_steps) > 64:
                        self.water_steps = self.water_steps[-64:]
                    break
        feet = cyc
        self._snd[k] = [air, f.state, feet, f.velocity[1], f.position]

    # -- guest: show our own melee hits at once (30) ---------------------------------------------------
    def _blade_hits(self, atk: Fighter, tgt: Fighter, spheres) -> bool:
        if atk.kit.kit == "chains":
            return self._whip_arc(atk, tgt) or any(
                math.dist(c, p) < r + pr for c, r in spheres for p, pr in atk.rig.chain_spheres())
        hit = any(obb_sphere(o, c, r) for _part, o in atk.rig.weapon_obbs(atk.hit_scale()) for c, r in spheres)
        return hit or self._swept_hit(atk, spheres)

    def _predict_hit(self, atk: Fighter, tgt: Fighter) -> None:
        """The host decides damage one round trip later; the guest plays the impact (blood,
        thud, flinch, hit-stop) the moment its own blade meets the opponent. The host's
        matching hit event is then skipped (duel.ClientDriver)."""
        if not atk.active_window() or not atk.melee() or id(tgt) in atk.hit_targets or tgt.state == State.DEATH:
            return
        spheres = tgt.rig.hurt_spheres()
        if not self._blade_hits(atk, tgt, spheres):
            return
        atk.hit_targets.add(id(tgt))
        atk.landed = True
        tip = [p.tip for p in self._socket_parts(atk) if p.matrix is not None]
        point = min((c for c, _r in spheres), key=lambda c: math.dist(c, tip[0])) if tip else tgt.rig.bone_world("Chest")
        heavy = atk.hit_damage() >= HEAVY_HIT
        self.on_hit(tgt, point, heavy)
        atk.hitstop = max(atk.hitstop, self._hitstop_for(atk.hit_damage(), atk.is_finisher()))
        self.predicted_hit_at = self._clock

    @staticmethod
    def _hitstop_for(dmg: float, finisher: bool) -> float:
        return min(HITSTOP_MAX, 0.05 + dmg * 0.0012 + (0.02 if finisher else 0.0))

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
        past = min(h, key=lambda e: abs(e[0] - when))[1]
        # Remote attacker (22): accept both where the target was when they swung and where it
        # is now, each a little larger, so hits that clearly connected on their screen count.
        v = math.hypot(tgt.velocity[0], tgt.velocity[2])
        pad = 0.15 + min(0.35, v * rewind)
        return [(c, r + pad) for c, r in past] + [(c, r + pad) for c, r in tgt.rig.hurt_spheres()]

    def _check_hit(self, atk: Fighter, tgt: Fighter) -> None:
        if not atk.active_window() or not atk.melee() or id(tgt) in atk.hit_targets or tgt.state == State.DEATH:
            return
        spheres = self._target_spheres(atk, tgt)
        if self._blade_hits(atk, tgt, spheres):
            atk.hit_targets.add(id(tgt))
            atk.landed = True                                     # (28) also known to the guest's prediction
            self._melee_hit(atk, tgt)

    def _swept_hit(self, atk: Fighter, spheres) -> bool:
        """Fast swings move the blade a metre between frames (22): test the blade at
        in-between positions from last frame's pose to this one so it can't tunnel."""
        prev = self._blade_prev.get(id(atk))
        cur = [(p.base, p.tip) for p in self._socket_parts(atk) if p.matrix is not None]
        if not prev or len(prev) != len(cur):
            return False
        rad = 0.07 * atk.rig.scale * atk.hit_scale()
        for (b0, t0), (b1, t1) in zip(prev, cur):
            for i in range(1, 6):
                u = i / 6
                b = add(mul(b0, 1 - u), mul(b1, u))
                t = add(mul(t0, 1 - u), mul(t1, u))
                seg = sub(t, b)
                L2 = seg[0] ** 2 + seg[1] ** 2 + seg[2] ** 2
                for c, r in spheres:
                    w = sub(c, b)
                    k = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, (w[0] * seg[0] + w[1] * seg[1] + w[2] * seg[2]) / L2))
                    q = add(b, mul(seg, k))
                    if math.dist(q, c) < r + rad:
                        return True
        return False

    @staticmethod
    def _whip_arc(atk: Fighter, tgt: Fighter) -> bool:
        """General basics (20.1): the chains sweep the whole front arc, so anything in
        it is hit - not only what the simulated links happen to touch. The sweep sits
        at waist height: a double jump (feet > 1.6 m up) clears it."""
        rel = (tgt.position[0] - atk.position[0], tgt.position[2] - atk.position[2])
        d = math.hypot(*rel)
        if d > 3.7 * atk.rig.scale or d < 1e-4:
            return False
        f = atk.rig.forward()
        cos = (rel[0] * f[0] + rel[1] * f[2]) / d
        dy = tgt.position[1] - atk.position[1]
        return cos > math.cos(math.radians(80)) and -1.0 < dy < 1.6

    def _melee_hit(self, atk: Fighter, tgt: Fighter) -> None:
        dmg = atk.hit_damage()
        fwd = atk.rig.forward()
        k = atk.kit.kit
        if k == "kanabo" and atk.state == State.SPECIAL:            # upswing: launch + stun (19.5)
            if self.damage(atk, tgt, dmg, knock=(0.0, 13.0, 0.0), stun=1.9, shake=0.08):
                tgt.suspend_t = 1.9                                 # hangs at the apex for the spin (20.2)
        else:
            push = 6.0 if atk.is_finisher() else (4.0 if atk.state == State.SPECIAL else 2.0)
            up = 3.0 if atk.is_finisher() else 0.0
            self.damage(atk, tgt, dmg, knock=(fwd[0] * push, up, fwd[2] * push) if (push > 2.5) else None,
                        shake=0.09 if atk.is_finisher() else 0.05)
            if push <= 2.5:
                tgt.velocity = add(tgt.velocity, mul(fwd, push))
        hs = self._hitstop_for(dmg, atk.is_finisher())        # (30) bigger hits freeze longer
        atk.hitstop = max(atk.hitstop, hs)
        tgt.hitstop = max(tgt.hitstop, hs)

    # -- kit contact skills (authoritative) --------------------------------------------------------------
    def _kit_contacts(self, f: Fighter, dt: float) -> None:
        opp = self.opponent(f)
        if opp.state == State.DEATH:
            return
        if f.state == State.WHIRL:
            if id(opp) not in f.hit_targets and any(
                    math.dist(c, p) < r + pr for c, r in opp.rig.hurt_spheres() for p, pr in f.rig.chain_spheres()):
                f.hit_targets.add(id(opp))
                a = self.away(f.position, opp.position)
                self.damage(f, opp, 16.0, knock=(a[0] * 9.0, 6.0, a[2] * 9.0), stun=1.0, burn=(8.0, 3.0), shake=0.1)
        elif f.state == State.PLUNGE:
            self._plunge(f, opp)
        elif f.state == State.HELI:
            tick = int(f.state_time / HELI_TICK)
            if ("heli", tick) not in f.hit_targets and math.dist(f.position, opp.position) < HELI_R:
                f.hit_targets.add(("heli", tick))
                self.damage(f, opp, HELI_DMG, shake=0.03)
        if f.kit.kit == "chains" and f.state in (State.ATTACK, State.AIR_ATTACK) and f.active_window():
            self._chain_floor_burn(f)

    def _plunge(self, f: Fighter, opp: Fighter) -> None:
        """Horse special "riptide" (23): the spinning launch hits whoever it passes through."""
        if f.kit.kit == "spear":
            if id(opp) in f.hit_targets:
                return
            rel = (opp.position[0] - f.position[0], opp.position[2] - f.position[2])
            if math.hypot(*rel) < 1.5 and -1.2 < opp.position[1] - f.position[1] < 2.2:
                f.hit_targets.add(id(opp))
                d = f.plunge_dir
                self.damage(f, opp, data.RIPTIDE_DMG, knock=(d[0] * 9.0, 6.0, d[2] * 9.0), shake=0.1)
            return
        if "released" in f.hit_targets:
            return
        d = f.plunge_dir
        rel = sub(opp.position, f.position)
        along = rel[0] * d[0] + rel[2] * d[2]
        side = (-d[2], 0.0, d[0])
        lat = rel[0] * side[0] + rel[2] * side[2]
        if opp.position[1] - f.ground > 1.3:                        # double-jumped over the spear
            return
        caught = "pinned" in f.hit_targets
        if not caught and not (0.0 < along < 2.4 and abs(lat) < 0.75):
            return
        f.hit_targets.add("pinned")
        tick = int(f.state_time / PLUNGE_TICK)
        hits = sum(1 for t in f.hit_targets if isinstance(t, tuple) and t[0] == "plunge")
        if ("plunge", tick) not in f.hit_targets and hits < PLUNGE_HITS:
            f.hit_targets.add(("plunge", tick))
            self.damage(f, opp, PLUNGE_DMG, controls=False, shake=0.06)
            if abs(lat) > 0.45:                                     # poor aim: knocked to the side
                s = 1.0 if lat > 0 else -1.0
                opp.knock((side[0] * s * 8.0, 3.0, side[2] * s * 8.0), controls=False)
                f.hit_targets.add("released")
                return
        if opp.state != State.DEATH:                                # carried on the spear point
            opp.position = (f.position[0] + d[0] * 1.6, opp.position[1], f.position[2] + d[2] * 1.6)
            opp.velocity = (d[0] * 18.0, opp.velocity[1], d[2] * 18.0)

    def _chain_floor_burn(self, f: Fighter) -> None:
        """General basics: where the burning chains strike the floor it burns in his colour."""
        lst = self._chain_burns.setdefault(id(f), [])
        if f.state_time < 0.05:
            lst.clear()
        if f.is_finisher() and "slam" not in f.hit_targets:        # overhead slam scorches a line ahead
            f.hit_targets.add("slam")
            fwd = f.rig.forward()
            owner = int(self.side_of[id(f)])
            for dist in (1.4, 2.5, 3.6):
                x, z = f.position[0] + fwd[0] * dist, f.position[2] + fwd[2] * dist
                lst.append((x, z))
                self.spawn(E.Zone(owner, [x, z, 1.1, 12.0, 3.0]))
                self.add_mark(x, z, 0.9, "scorch", owner)
        for tip in f.rig.chain_tips():
            floor_y = self.terrain.floor_y(tip[0], tip[2]) if self.terrain is not None else 0.0
            if tip[1] > floor_y + 0.15:
                continue
            if all(math.hypot(tip[0] - x, tip[2] - z) > 1.1 for x, z in lst):
                lst.append((tip[0], tip[2]))
                owner = int(self.side_of[id(f)])
                self.spawn(E.Zone(owner, [tip[0], tip[2], 1.0, 10.0, 3.0]))
                self.add_mark(tip[0], tip[2], 0.8, "scorch", owner)

    def _floor_damage(self, dt: float) -> None:
        """Burning ground, molten lava pits, and body burns. Overlapping sources don't stack (strongest wins)."""
        for f in self.fighters:
            if f.state == State.DEATH:
                continue
            side = int(self.side_of[id(f)])
            dps = 0.0
            if f.position[1] - f.ground < 0.6:
                for z in self.entities:
                    if z.kind == "zone" and z.owner != side and math.hypot(f.position[0] - z.x, f.position[2] - z.z) < z.r:
                        dps = max(dps, z.dps)
                for b in self.vfx.burns:
                    if b.owner != id(f) and math.hypot(f.position[0] - b.pos[0], f.position[2] - b.pos[2]) < b.radius:
                        dps = max(dps, b.dps)
            if self.terrain is not None:
                lava_y = self.terrain.in_lava(f.position[0], f.position[1], f.position[2])
                if lava_y is not None:
                    dps = max(dps, 16.0)
                    if not f.invulnerable:
                        f.apply_burn(10.0, 1.5, owner=-1)
                    if random.random() < dt * 36.0:
                        p = (
                            f.position[0] + random.uniform(-0.35, 0.35),
                            lava_y + random.uniform(0.05, 0.25),
                            f.position[2] + random.uniform(-0.35, 0.35),
                        )
                        v = (random.uniform(-0.7, 0.7), random.uniform(1.6, 3.4), random.uniform(-0.7, 0.7))
                        self.vfx.particles.append(
                            Particle(p, v, 0.45, 0.45, random.uniform(0.04, 0.09),
                                     (255, random.randint(95, 190), 22), "ember", grow=-0.04, gravity=2.4)
                        )
            if f.burn_t > 0.0:
                dps = max(dps, f.burn_dps)
            if dps > 0.0 and not f.invulnerable:
                mult = data.BOOST_DEFENSE if f.buff_t > 0 else 1.0
                dmg_tick = dps * dt * mult
                self.status[id(f)].apply_damage(dmg_tick)
                burn_acc = getattr(self, "_burn_num_acc", None)
                if burn_acc is None:
                    self._burn_num_acc = burn_acc = {}
                acc = burn_acc.get(id(f), 0.0) + dmg_tick
                if acc >= 4.0:
                    burn_acc[id(f)] = 0.0
                    sc = getattr(getattr(f, "rig", None), "scale", 1.0)
                    self.record_damage_number(add(f.position, (0.0, 1.55 * sc, 0.0)), acc,
                                              False, burn=True, side=side)
                else:
                    burn_acc[id(f)] = acc

    # -- events from the fighters' animations --------------------------------------------------------------
    def aim_target(self, f: Fighter, src):
        if f.aim_point is not None:
            return f.aim_point
        return self.opponent(f).rig.bone_world("Chest")

    def _socket_parts(self, f: Fighter):
        return [p for p in f.rig.weapons if p.meta["attach_bone"].startswith("WeaponSocket") and p.dropped is None
                and f.rig.part_visible(p)]

    def _events(self, f: Fighter) -> None:
        k = f.kit.kit
        owner = int(self.side_of[id(f)])
        opp = self.opponent(f)
        for kind, st, extra in f.events:
            if kind == "blade":
                self._sfx("kunai", f)                                    # (33) thrown blade
            if kind == "ult":
                self._ult_burst(f)
            elif kind == "dash":
                self._ghost_t[id(f)] = 0.0
                self._puff(f, (120, 115, 110))
                if f.horse_buff:
                    self._smoke_burst(f)                  # vanish (24)
            elif kind == "dash_end" and f.horse_buff:
                self._smoke_burst(f)                      # reappear (24)
            elif kind == "plunge" and k == "spear":       # riptide launch (24)
                self.vfx.shockwaves.append([(f.position[0], f.position[1] + 0.05, f.position[2]), 0.0, 0.5,
                                            (170, 225, 255)])
                for _ in range(24):
                    self.vfx.particles.append(Particle(add(f.position, (0, 1.0, 0)), mul(rand_unit(), 4.0), 0.4, 0.4,
                                                       0.05, (200, 240, 255), "spark"))
            elif kind == "riptide_wall":
                self.fx_impact(extra, 1.0, "riptide_wall", owner)
            elif kind == "missile_boom" and self.authoritative:
                self.spawn(E.Blast(owner, list(extra)))
            elif kind == "double_jump":
                self.vfx.shockwaves.append([(f.position[0], f.position[1] + 0.05, f.position[2]), 0.0, 0.35,
                                            (220, 230, 255)])
            elif kind == "enter" and st == State.ULT_CAST and f.piece == Kind.SOLDIER and self.authoritative:
                self.entities = [e for e in self.entities if not (e.kind == "field" and e.owner == owner)]
                self.spawn(E.ForceField(owner, [E.FIELD_ULT_LIFE]))
            elif kind == "climb":
                self._dissolve_sparks(f)
            elif kind == "blade" and self.authoritative:                 # Advisor ult throw (23)
                src = add(f.rig.bone_world("Hand_L"), (0.0, 0.1, 0.0))
                aim = extra or add(src, mul(f.rig.forward(), 10.0))
                d = norm(sub(aim, src))
                src = add(src, mul(d, 0.4))
                self.spawn(E.Kunai(owner, [src[0], src[1], src[2], d[0], d[1], d[2]]))
            elif kind == "release" and self.authoritative:
                aim = extra or f.position
                x, z = max(-14.5, min(14.5, aim[0])), max(-14.5, min(14.5, aim[2]))
                self.spawn(E.Bomb(owner, [x, z]))
            if kind != "active":
                continue
            fwd = f.rig.forward()
            chest = add(f.position, (0, 1.1 * f.rig.scale, 0))
            if k == "cannon" and st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL):
                self._fire(f, special=st == State.SPECIAL)
            elif k == "crossbow" and st == State.SHOOT and self.authoritative:
                self._bolts(f, owner)
            elif k == "pawn" and st in (State.SPECIAL, State.ULT_CAST):
                self._pawn_slice(f, opp, st, extra or 0)          # zone slices (22), visuals on both sides
            elif k == "queen" and st == State.SPECIAL:
                self._pawn_slice(f, opp, State.ULT_CAST, 0)       # Dragon special = the Soldier's ult (22)
            elif k == "queen" and st in (State.ATTACK, State.AIR_ATTACK):
                self._dragon_swing(f, opp)
            elif k in data.SPEAR_KITS and st == State.ATTACK and f.combo_step >= 2:
                self._flurry_stab(f, opp, extra or 0)                     # spear combo 3rd: Dragon Flurry (23)
            elif k == "gspear" and st == State.SPECIAL:
                self._general_sweep(f, opp)
            elif k == "guandao" and st == State.SPECIAL:
                self._launch_chariot(f, owner)                            # (24): the old ult, quicker
            elif st == State.ULT_CAST and self.authoritative:
                self._cast_ult(f, owner, opp)
            elif st == State.SPECIAL and self.authoritative:
                if k == "crossbow":                                      # thrown net (24)
                    src = f.rig.bone_world("Hand_R")
                    aim = f.aim_point or add(src, mul(f.rig.forward(), 8.0))
                    d = norm(sub(aim, src))
                    self.spawn(E.Net(owner, [src[0], src[1], src[2], d[0], d[1], d[2]]))
            if k == "pawn" and st in (State.ATTACK, State.AIR_ATTACK):
                self._pawn_basic_residue(f)
            if st in (State.ATTACK, State.AIR_ATTACK, State.SPECIAL) and f.melee():
                big = f.is_finisher() or st == State.SPECIAL
                self.vfx.dragon_arc(chest, fwd, size=1.6 if big else 1.0, life=0.4 if big else 0.3,
                                    speed=9.0 if big else 14.0)
                if big:
                    self.shake.kick(0.06)
            if k == "guandao" and st == State.SPECIAL:
                self.shake.kick(0.12)

    def _cast_ult(self, f: Fighter, owner: int, opp: Fighter) -> None:
        k = f.kit.kit
        self._cast += 1
        if k == "chains":
            for x, z, delay in E.meteor_shower(opp.position, self.rng):
                self.spawn(E.Meteor(owner, [x, z, delay]))
        elif k == "guandao":                                       # one chariot, aimed (23)
            aim = f.aim_point or add(f.position, mul(f.rig.forward(), 10.0))
            d = norm((aim[0] - f.position[0], 0.0, aim[2] - f.position[2]))
            if length(d) < 0.5:
                d = f.rig.forward()
            ang = math.atan2(d[2], d[0])
            sx, sz = f.position[0] + d[0] * 1.4, f.position[2] + d[2] * 1.4
            self.spawn(E.AimedChariot(owner, [sx, sz, ang, self._cast]))
            self.vfx.flash(add(f.position, (d[0] * 1.6, 1.0, d[2] * 1.6)),
                           tuple(c / 255 for c in TEAM_RGB[self.side_of[id(f)]]), 25.0, 0.3)
        elif k == "kanabo":
            self.spawn(E.SpikeWave(owner, []))
        elif k == "spear":
            self.spawn(E.Spears(owner, [f.yaw]))

    # -- Pawn (22): spiral-cloud slashes and the 200 degree ultimate ------------------------------------
    # (sweep start, sweep end, height start, height end) per slash, angles + = left of the facing
    _SPIRAL = ((-115.0, 90.0, 0.55, 1.75), (100.0, -95.0, 1.75, 0.55), (-120.0, 110.0, 1.15, 1.05))
    _BASIC = ((-95.0, 80.0, 1.45, 0.85), (90.0, -95.0, 1.10, 1.35), (-105.0, 90.0, 1.85, 0.55))

    @staticmethod
    def _in_slice(f: Fighter, tgt: Fighter, reach: float, half: float) -> bool:
        rel = (tgt.position[0] - f.position[0], tgt.position[2] - f.position[2])
        d = math.hypot(*rel)
        if d > reach * f.rig.scale + 0.35 or not -1.2 < tgt.position[1] - f.position[1] < 2.2:
            return False
        if d < 0.6:
            return True
        fw = f.rig.forward()
        return (rel[0] * fw[0] + rel[1] * fw[2]) / d >= math.cos(math.radians(half))

    def _residue_style(self, f: Fighter):
        """(colour, inner-radius share, glow): the Advisor's cuts are thin, bright and razor
        sharp; the Soldier's broad and soft (22)."""
        if f.piece == Kind.ADVISOR:
            return (0.78, 0.95, 1.0), 0.84, 1.7
        return TRAIL_COLORS[f.piece], 0.0, 1.0

    def _pawn_slice(self, f: Fighter, opp: Fighter, st, idx: int) -> None:
        fwd = f.rig.forward()
        ult = st == State.ULT_CAST
        base = (f.position[0], 0.0, f.position[2])
        rgb, sharp, glow = self._residue_style(f)
        if ult:
            reach, half, mult, life = data.PAWN_ULT_REACH, data.PAWN_ULT_HALF, data.PAWN_ULT_MULT, data.RESIDUE_ULT
            a0, a1, h0, h1 = -half, half, 1.15, 1.0
            self.vfx.slash_residue(base, fwd, a0, a1, max(0.9, reach * sharp), reach, h0 + f.position[1],
                                   h1 + f.position[1], life, rgb, smoke=12 if sharp else 36, glow=glow)
            self.vfx.slash_residue(base, fwd, a0, a1, reach * 0.55, reach * 1.06, h0 + 0.12 + f.position[1],
                                   h1 + 0.1 + f.position[1], life * 0.7, (1.0, 1.0, 1.0), smoke=0)
            self.shake.kick(0.16)
            # wind charge leaves the slice's outer edge (22)
            self._waves.append([f, (base[0], f.position[1], base[2]), fwd, reach, reach + data.PAWN_WAVE_RANGE,
                                False, reach])
        else:
            reach, half, mult, life = (data.PAWN_SLICE_REACH, data.PAWN_SLICE_HALF, data.PAWN_SPECIAL_MULT,
                                       data.RESIDUE_SPECIAL)
            a0, a1, h0, h1 = self._SPIRAL[min(idx, 2)]
            self.vfx.slash_residue(base, fwd, a0, a1, max(0.7, reach * sharp), reach, h0 + f.position[1],
                                   h1 + f.position[1], life, rgb, smoke=6 if sharp else 16, glow=glow)
            self.shake.kick(0.07)
        if opp.state != State.DEATH and self._in_slice(f, opp, reach, half):
            a = self.away(f.position, opp.position)
            if ult and f.piece == Kind.SOLDIER:
                # Soldier ult: ForceField delivers the post-cleave outward blast instead of the slice knockback.
                self.damage(f, opp, f.kit.damage * mult, shake=0.12)
            elif ult or idx >= 2:               # the last spiral slash and non-Soldier ults throw the target back
                push = 7.0 if ult else 5.0
                self.damage(f, opp, f.kit.damage * mult, knock=(a[0] * push, 3.5 if ult else 1.5, a[2] * push),
                            shake=0.12 if ult else 0.08)
            else:                               # first two slashes keep the target inside the zone
                if self.damage(f, opp, f.kit.damage * mult, shake=0.06):
                    opp.velocity = add(opp.velocity, mul(a, 0.8))

    def _update_waves(self, dt: float) -> None:
        """Pawn ult wind charge: an expanding smoky arc band (constant arc length)."""
        alive = []
        for w in self._waves:
            f, base, fwd, r, r_end, hit, smoke_at = w
            r += data.PAWN_WAVE_SPEED * dt
            half = min(data.PAWN_ULT_HALF, data.PAWN_ULT_HALF * data.PAWN_ULT_REACH / max(r, 1e-3))
            y = base[1] + 1.05
            while smoke_at + 0.25 <= r:                    # smoke + a fading wind band every 25 cm
                smoke_at += 0.25
                self.vfx.slash_residue(base, fwd, -half, half, smoke_at - data.PAWN_WAVE_BAND * 0.5,
                                       smoke_at + data.PAWN_WAVE_BAND * 0.5, y, y, 0.45, (0.78, 0.82, 0.86),
                                       smoke=9, smoke_rgb=(205, 208, 214))
            opp = self.opponent(f)
            if not hit and opp.state != State.DEATH and self.scoring:
                rel = (opp.position[0] - base[0], opp.position[2] - base[2])
                d = math.hypot(*rel)
                cos = (rel[0] * fwd[0] + rel[1] * fwd[2]) / max(d, 1e-4)
                if (abs(d - r) < data.PAWN_WAVE_BAND * 0.5 + 0.35 and cos >= math.cos(math.radians(half))
                        and -1.2 < opp.position[1] - base[1] < 2.2):
                    hit = True
                    a = self.away(base, opp.position)
                    self.damage(f, opp, f.kit.damage * data.PAWN_WAVE_MULT, knock=(a[0] * 4.0, 1.5, a[2] * 4.0),
                                shake=0.07)
            if r < r_end:
                alive.append([f, base, fwd, r, r_end, hit, smoke_at])
        self._waves = alive

    def _pawn_basic_residue(self, f: Fighter) -> None:
        step = max(0, min(f.combo_step, 2)) if f.state == State.ATTACK else 0
        a0, a1, h0, h1 = self._BASIC[step]
        rgb, sharp, glow = self._residue_style(f)
        y = f.position[1]
        r_out = data.PAWN_SLICE_REACH * 0.9
        self.vfx.slash_residue((f.position[0], 0.0, f.position[2]), f.rig.forward(), a0, a1, max(0.6, r_out * sharp),
                               r_out, h0 + y, h1 + y, data.RESIDUE_BASIC, rgb, smoke=0 if sharp else 4, glow=glow)

    def _dragon_swing(self, f: Fighter, opp: Fighter) -> None:
        """Dragon basic (22): the Soldier's chain, but the gold blade flies out - each swing
        sweeps a long zone in front (horizontal, rising, then a straight overhead slam)."""
        step = max(0, min(f.combo_step, 2)) if f.state == State.ATTACK else 0
        a0, a1, h0, h1, half = data.DRAGON_SWINGS[step]
        reach = data.DRAGON_REACH
        y = f.position[1]
        base = (f.position[0], 0.0, f.position[2])
        if step == 2:                                   # slam: a narrow vertical sheet straight ahead
            a0, a1 = -6.0, 6.0
        self.vfx.slash_residue(base, f.rig.forward(), a0, a1, 1.0, reach, h0 + y, h1 + y, 0.7,
                               (1.0, 0.78, 0.30), smoke=5)
        if step == 2:
            self.shake.kick(0.08)
        if opp.state != State.DEATH and self._in_slice(f, opp, reach, half):
            fw = f.rig.forward()
            push = 6.0 if step == 2 else 2.5
            self.damage(f, opp, f.hit_damage(), knock=(fw[0] * push, 3.0 if step == 2 else 0.0, fw[2] * push),
                        shake=0.09 if step == 2 else 0.05)

    def _flurry_stab(self, f: Fighter, opp: Fighter, idx: int) -> None:
        """Horse "Dragon Flurry" (22): each stab hits whoever is inside the cone; faint spear
        after-images fan across (a little beyond) the cone so its edge can't be read."""
        # (24) Each stab is a real line along the animated stab direction: only a stab that
        # actually reaches the enemy hurts.
        fw = f.rig.forward()
        y = f.position[1] + 1.1 * f.rig.scale
        reach = data.FLURRY_REACH * f.rig.scale
        fan = (0.0, -14.0, 12.0, -6.0)
        ang = math.radians(fan[idx % len(fan)])
        d = (fw[0] * math.cos(ang) + fw[2] * math.sin(ang), 0.0, fw[2] * math.cos(ang) - fw[0] * math.sin(ang))
        s0 = (f.position[0] + d[0] * 0.4, y, f.position[2] + d[2] * 0.4)
        s1 = (f.position[0] + d[0] * reach, y, f.position[2] + d[2] * reach)
        self.vfx.stab_residue(s0, s1, 0.6, TRAIL_COLORS[f.piece], width=0.2)
        if opp.state == State.DEATH:
            return
        seg = sub(s1, s0)
        L2 = seg[0] ** 2 + seg[1] ** 2 + seg[2] ** 2
        for c, r in self._target_spheres(f, opp):
            w = sub(c, s0)
            t = max(0.0, min(1.0, (w[0] * seg[0] + w[1] * seg[1] + w[2] * seg[2]) / L2))
            if math.dist(c, add(s0, mul(seg, t))) < r + 0.25:
                dmg = f.kit.damage * data.FLURRY_COMBO_MULT if f.state == State.ATTACK else data.FLURRY_DMG
                self.damage(f, opp, dmg, point=add(s0, mul(seg, t)), shake=0.03)
                return

    def _launch_chariot(self, f: Fighter, owner: int) -> None:
        """Chariot special (24): one war chariot launched toward the crosshair."""
        self._cast += 1
        aim = f.aim_point or add(f.position, mul(f.rig.forward(), 10.0))
        d = norm((aim[0] - f.position[0], 0.0, aim[2] - f.position[2]))
        if length(d) < 0.5:
            d = f.rig.forward()
        if self.authoritative:
            sx, sz = f.position[0] + d[0] * 1.4, f.position[2] + d[2] * 1.4
            self.spawn(E.AimedChariot(owner, [sx, sz, math.atan2(d[2], d[0]), self._cast]))
        self.vfx.flash(add(f.position, (d[0] * 1.6, 1.0, d[2] * 1.6)),
                       tuple(c / 255 for c in TEAM_RGB[self.side_of[id(f)]]), 25.0, 0.3)

    def _smoke_burst(self, f: Fighter) -> None:
        team = TEAM_RGB[self.side_of[id(f)]]
        for _ in range(26):
            p = add(f.position, (random.uniform(-0.4, 0.4), random.uniform(0.2, 1.8), random.uniform(-0.4, 0.4)))
            self.vfx.particles.append(Particle(p, mul(rand_unit(), random.uniform(0.8, 2.2)), 0.7, 0.7,
                                               random.uniform(0.25, 0.45), team, "smoke", grow=0.8))

    def _general_sweep(self, f: Fighter, opp: Fighter) -> None:
        """General special (23): the Soldier's ult, bigger - a 200 degree flaming sweep."""
        fwd = f.rig.forward()
        base = (f.position[0], 0.0, f.position[2])
        reach, half = data.GENERAL_SPECIAL_REACH, data.GENERAL_SPECIAL_HALF
        y = f.position[1]
        self.vfx.slash_residue(base, fwd, -half, half, 1.0, reach, 1.15 + y, 1.0 + y, data.RESIDUE_ULT,
                               (1.0, 0.45, 0.08), smoke=40, smoke_rgb=(255, 120, 30), glow=1.4)
        self.vfx.slash_residue(base, fwd, -half, half, reach * 0.5, reach * 1.04, 1.25 + y, 1.1 + y,
                               data.RESIDUE_ULT * 0.6, (1.0, 0.85, 0.3), glow=1.2)
        left = (fwd[2], 0.0, -fwd[0])
        for _ in range(60):                            # embers all along the arc
            a = math.radians(random.uniform(-half, half))
            d = add(mul(fwd, math.cos(a)), mul(left, math.sin(a)))
            p = (base[0] + d[0] * random.uniform(1.0, reach), y + random.uniform(0.6, 1.6),
                 base[2] + d[2] * random.uniform(1.0, reach))
            self.vfx.particles.append(Particle(p, (0, random.uniform(0.5, 1.6), 0), 1.4, 1.4, 0.09,
                                               (255, random.randint(90, 170), 20), "ember"))
        self.shake.kick(0.16)
        if opp.state != State.DEATH and self._in_slice(f, opp, reach, half):
            a = self.away(f.position, opp.position)
            self.damage(f, opp, f.kit.damage * data.GENERAL_SPECIAL_MULT, knock=(a[0] * 7.0, 3.5, a[2] * 7.0),
                        burn=(8.0, 3.0), shake=0.12)

    def _chariot_slam(self, f: Fighter, opp: Fighter) -> None:
        """Chariot special (23): a lunging straight up-down slice with a long, narrow reach."""
        fwd = f.rig.forward()
        y = f.position[1]
        reach = data.CHARIOT_SLAM_REACH
        self.vfx.slash_residue((f.position[0], 0.0, f.position[2]), fwd, -5.0, 5.0, 0.8, reach, 2.7 + y, 0.08 + y,
                               1.2, (1.0, 0.3, 0.2), smoke=14, glow=1.3)
        for k in range(1, 7):                          # ground crack along the slam line
            p = add(f.position, mul(fwd, k * reach / 6.5))
            self.vfx.particles.append(Particle((p[0], 0.1, p[2]), (0, random.uniform(1.5, 3.0), 0), 0.8, 0.8, 0.07,
                                               (150, 120, 100), "chunk", gravity=9.81))
        self.shake.kick(0.14)
        if opp.state != State.DEATH and self._in_slice(f, opp, reach, data.CHARIOT_SLAM_HALF):
            self.damage(f, opp, f.kit.damage * data.CHARIOT_SLAM_MULT, knock=(fwd[0] * 4.0, 5.0, fwd[2] * 4.0),
                        shake=0.12)

    def _bolts(self, f: Fighter, owner: int) -> None:
        """Bow arrows (20.3): leave from the bow grip toward the crosshair.
        - Hip-fire combo step 3 (combo_step == 2, not aimed): 3 spread arrows simultaneously.
        - Aimed charged shot: single high-damage arrow + explosive charge burst VFX."""
        part = next((p for p in f.rig.weapons if p.meta.get("muzzle")), None)
        src = xform_point(part.matrix, part.meta["muzzle"]) if part else add(f.position, (0, 1.4, 0))
        src = add(src, mul(f.rig.forward(), 0.25))
        aim = norm(sub(self.aim_target(f, src), src))
        ult = 1 if f.ult_left > 0.0 else 0
        mult = data.BOW_ULT_MULT if ult else 1.0

        if not f.aimed_shot and f.combo_step == 2:
            # 3-hit bow combo finisher: 3 arrows in a tight small triangle (top, bottom-left, bottom-right)
            # No camera shake on normal combo attacks!
            dmg = 11.0 * mult
            ref = (0.0, 1.0, 0.0) if abs(aim[1]) < 0.92 else (1.0, 0.0, 0.0)
            right_b = norm((aim[1] * ref[2] - aim[2] * ref[1],
                            aim[2] * ref[0] - aim[0] * ref[2],
                            aim[0] * ref[1] - aim[1] * ref[0]))
            up_b = norm((right_b[1] * aim[2] - right_b[2] * aim[1],
                         right_b[2] * aim[0] - right_b[0] * aim[2],
                         right_b[0] * aim[1] - right_b[1] * aim[0]))
            # Tiny equilateral triangle layout: (lateral_rad, vertical_rad, lateral_m, vertical_m)
            tri = (
                (0.0, 0.024, 0.0, 0.075),         # top vertex
                (-0.022, -0.014, -0.068, -0.042), # bottom-left vertex
                (0.022, -0.014, 0.068, -0.042),   # bottom-right vertex
            )
            for dx_a, dy_a, ox, oy in tri:
                p_i = add(src, add(mul(right_b, ox), mul(up_b, oy)))
                d_i = norm(add(aim, add(mul(right_b, dx_a), mul(up_b, dy_a))))
                self.spawn(E.Bolt(owner, [p_i[0], p_i[1], p_i[2], d_i[0], d_i[1], d_i[2], dmg, ult]))
            if hasattr(self.vfx, "bow_release"):
                self.vfx.bow_release(src, aim, side=owner, ult=bool(ult), spread=True)
        elif not f.aimed_shot:
            dmg = (14.0 if f.combo_step == 1 else 12.0) * mult
            self.spawn(E.Bolt(owner, [src[0], src[1], src[2], aim[0], aim[1], aim[2], dmg, ult]))
            if hasattr(self.vfx, "bow_release"):
                self.vfx.bow_release(src, aim, side=owner, ult=bool(ult), spread=False)
        else:
            dmg = (12.0 + 36.0 * f.shot_charge) * mult
            self.spawn(E.Bolt(owner, [src[0], src[1], src[2], aim[0], aim[1], aim[2], dmg, ult]))
            if hasattr(self.vfx, "bow_burst") and f.shot_charge >= 0.25:
                self.vfx.bow_burst(src, aim, charge=f.shot_charge, side=owner, ult=bool(ult))
            elif hasattr(self.vfx, "bow_release"):
                self.vfx.bow_release(src, aim, side=owner, ult=bool(ult), spread=False)
            if f.shot_charge >= 0.5:
                self.shake.kick(0.05 + 0.09 * f.shot_charge)
        self._sfx("bow_charged" if (f.aimed_shot and f.shot_charge >= 0.97) else "crossbow", f, 0.75 + 0.25 * f.shot_charge)          # (33) release thwack...
        self._sfx("bolt_fly", f, 0.4 + 0.4 * f.shot_charge)            # ...and the bolt whistling off

    # -- continuous per-frame visuals (both sides) -------------------------------------------------------
    def _phantom_dash(self, f: Fighter) -> None:
        """Horse ult (26): while it vanishes in a dash, it cuts everything along its path.
        One hit per dash; slashes criss-cross the path when it reappears."""
        paths = self.__dict__.setdefault("_dash_from", {})
        key = id(f)
        if f.state == State.DASH and f.horse_buff:
            start = paths.setdefault(key, f.position)
            opp = self.opponent(f)
            if "phantom" not in f.hit_targets and opp is not None and opp.state != State.DEATH:
                s0 = (start[0], start[1] + 1.0, start[2])
                s1 = (f.position[0], f.position[1] + 1.0, f.position[2])
                seg = sub(s1, s0)
                L2 = max(1e-6, seg[0] ** 2 + seg[1] ** 2 + seg[2] ** 2)
                for c, r in self._target_spheres(f, opp):
                    w = sub(c, s0)
                    t = max(0.0, min(1.0, (w[0] * seg[0] + w[1] * seg[1] + w[2] * seg[2]) / L2))
                    if math.dist(c, add(s0, mul(seg, t))) < r + data.PHANTOM_DASH_REACH:
                        f.hit_targets.add("phantom")
                        self.damage(f, opp, f.kit.damage, point=c, shake=0.06)
                        self._phantom_slash(f, (c[0], c[2]), c[1], norm((seg[0], 0.0, seg[2])), big=True)
                        break
            return
        start = paths.pop(key, None)
        if start is None:
            return
        end = f.position
        path = sub(end, start)
        L = math.hypot(path[0], path[2])
        if L < 0.3:
            return
        d = (path[0] / L, 0.0, path[2] / L)
        side = (-d[2], 0.0, d[0])
        team = tuple(x / 255 for x in TEAM_RGB[self.side_of[id(f)]])
        n = max(2, int(L / 0.9))
        for i in range(n):                                    # criss-cross slashes along the path
            u = (i + 0.5) / n
            self._phantom_slash(f, (start[0] + path[0] * u, start[2] + path[2] * u), start[1] + 1.1, d)
        self.vfx.stab_residue((start[0], start[1] + 1.0, start[2]), (end[0], end[1] + 1.0, end[2]), 0.3,
                              team, width=0.06)

    def _phantom_slash(self, f: Fighter, xz, y: float, d, big: bool = False) -> None:
        """One glowing diagonal cut across the dash path (26)."""
        team = tuple(x / 255 for x in TEAM_RGB[self.side_of[id(f)]])
        s = random.choice((-1.0, 1.0))
        side = (-d[2] * s, 0.0, d[0] * s)
        k = 1.4 if big else 1.0
        tilt = random.uniform(0.45, 0.8) * k
        base = (xz[0] - side[0] * 0.9 * k, 0.0, xz[1] - side[2] * 0.9 * k)
        self.vfx.slash_residue(base, side, -28.0, 28.0, 0.4 * k, 1.5 * k, y - tilt, y + tilt,
                               random.uniform(0.4, 0.55), team, smoke=3, glow=1.4)

    def _continuous(self, f: Fighter, dt: float) -> None:
        v = self.vfx
        k = f.kit.kit
        if k == "spear":
            self._phantom_dash(f)
        if f.dashing:                                              # Sandevistan after-images (19.1)
            t = self._ghost_t.get(id(f), 0.0) - dt
            if t <= 0.0:
                t = 0.022
                n = len(v.ghosts)
                v.ghost(f.rig, f.rig.position, f.rig.yaw, GHOST_TINTS[n % 3], life=0.45)
            self._ghost_t[id(f)] = t
        if f.state == State.STUN and random.random() < dt * data.STUN_GLITTER_RATE:
            p = add(f.position, (random.uniform(-0.5, 0.5), random.uniform(0.3, 2.0) * f.rig.scale,
                                 random.uniform(-0.5, 0.5)))
            v.particles.append(Particle(p, (0, 0.4, 0), 0.6, 0.6, 0.05, (255, 240, 150), "glitter"))
        if f.burn_t > 0.0:
            # Refined rising sparks & subtle tight heat-ember wisps hugging the burning mannequin
            if random.random() < dt * 34.0:
                p = add(f.position, (random.uniform(-0.34, 0.34), random.uniform(0.15, 1.75) * f.rig.scale,
                                     random.uniform(-0.34, 0.34)))
                vel = (random.uniform(-0.35, 0.35), random.uniform(1.5, 2.8), random.uniform(-0.35, 0.35))
                v.particles.append(Particle(p, vel, 0.55, 0.55, random.uniform(0.026, 0.055),
                                            (255, random.randint(80, 175), 18), "ember", grow=-0.02, gravity=-0.35))
            if random.random() < dt * 10.0:
                p = add(f.position, (random.uniform(-0.26, 0.26), random.uniform(0.25, 1.55) * f.rig.scale,
                                     random.uniform(-0.26, 0.26)))
                vel = (random.uniform(-0.22, 0.22), random.uniform(1.2, 2.0), random.uniform(-0.22, 0.22))
                v.particles.append(Particle(p, vel, 0.32, 0.32, random.uniform(0.075, 0.125),
                                            (255, random.randint(58, 118), 14), "wisp", grow=0.08, gravity=-0.45))
        if f.buff_t > 0.0 and random.random() < dt * 14:
            p = add(f.position, (random.uniform(-0.5, 0.5), random.uniform(0.1, 1.4), random.uniform(-0.5, 0.5)))
            v.particles.append(Particle(p, (0, 0.9, 0), 0.9, 0.9, 0.09, (80, 170, 255), "plus"))
        # Live sizzling incandescent sparks directly off the parry-charged weapon blade!
        if (f.counter_buff_t > 0.0 or f.parry_flash_t > 0.15) and hasattr(v, "blade_charge_sparks"):
            inten = 1.6 if f.parry_flash_t > 0.25 else 0.9
            for part in self._socket_parts(f):
                if part.matrix is not None:
                    v.blade_charge_sparks(part.base, part.tip, dt, intensity=inten)
        if f.ult_left > 0.0 and f.state != State.DEATH and random.random() < dt * 24:
            p = add(f.position, (random.uniform(-0.4, 0.4), random.uniform(0.1, 1.8) * f.rig.scale,
                                 random.uniform(-0.4, 0.4)))
            v.particles.append(Particle(p, (0, random.uniform(0.6, 1.4), 0), 0.6, 0.6, 0.06,
                                        ULT_AURA.get(k, (255, 220, 120)), "ember"))
        if k == "chains" and f.rig.war_chains and random.random() < dt * 30:
            sim = random.choice(f.rig.war_chains)
            p = random.choice(sim.pos[3:])
            v.particles.append(Particle(p, (0, 0.8, 0), 0.4, 0.4, 0.06, (255, random.randint(110, 170), 30), "ember"))
        if k == "queen" and f.ult_left > 0.0 and f.state != State.DEATH:
            self._dragon_breath(f, dt)
        if k == "gspear" and f.ult_left > 0.0 and f.state != State.DEATH and self.authoritative:
            t = self._timers.get((id(f), "rain"), 0.0) - dt          # aimed meteor rain (23)
            if t <= 0.0:
                t = data.MINI_METEOR_EVERY
                aim = f.aim_point or add(f.position, mul(f.rig.forward(), 6.0))
                x = max(-14.5, min(14.5, aim[0] + random.uniform(-1.3, 1.3)))
                z = max(-14.5, min(14.5, aim[2] + random.uniform(-1.3, 1.3)))
                self.spawn(E.MiniMeteor(int(self.side_of[id(f)]), [x, z]))
            self._timers[(id(f), "rain")] = t
        if k == "guandao" and f.state == State.SPECIAL and f.frame < 11:
            self._chariot_mist(f, dt)
        if f.horse_buff and random.random() < dt * 45 and f.state != State.DASH:
            team = TEAM_RGB[self.side_of[id(f)]]                      # coloured smoke off the body (24)
            p = add(f.position, (random.uniform(-0.3, 0.3), random.uniform(0.2, 1.6), random.uniform(-0.3, 0.3)))
            v.particles.append(Particle(p, (random.uniform(-0.3, 0.3), 0.9, random.uniform(-0.3, 0.3)), 0.9, 0.9,
                                        random.uniform(0.12, 0.22), team, "smoke", grow=0.5))
        if f.state == State.MISSILE and f.state_time < data.MISSILE_MORPH:
            self._missile_morph(f, dt)                                 # team smoke transformation (25)
        elif f.state == State.MISSILE:                                # missile exhaust (24)
            d = f.missile_dir
            tail = add(add(f.position, (0.0, 1.0, 0.0)), mul(d, -1.15 * data.MISSILE_SCALE))
            for _ in range(3):
                v.particles.append(Particle(tail, add(mul(d, -random.uniform(3, 6)), mul(rand_unit(), 1.2)), 0.35, 0.35,
                                            0.2, (255, random.randint(110, 190), 40), "ember", grow=0.6))
            v.particles.append(Particle(tail, mul(d, -1.5), 1.0, 1.0, 0.3, (90, 85, 85), "smoke", grow=1.0))
        if k == "spear" and f.state == State.PLUNGE:
            for _ in range(2):                                        # speed streaks (24)
                p = add(f.position, (random.uniform(-0.6, 0.6), random.uniform(0.4, 1.7), random.uniform(-0.6, 0.6)))
                v.particles.append(Particle(p, mul(f.plunge_dir, -14.0), 0.18, 0.18, 0.05, (220, 245, 255), "spark"))
        if k == "spear" and f.state == State.PLUNGE:
            a = f.state_time * 26.0                                   # riptide swirl
            d = f.plunge_dir
            side = (-d[2], 0.0, d[0])
            for j in range(2):
                ang = a + j * math.pi
                p = add(add(f.position, (0.0, 1.1 + 0.75 * math.sin(ang), 0.0)), mul(side, 0.75 * math.cos(ang)))
                v.particles.append(Particle(p, mul(d, -2.0), 0.45, 0.45, 0.11,
                                            (120, 210, 255) if j else (230, 245, 255), "smoke", grow=0.3))
        if f.state == State.PLUNGE and random.random() < dt * 40:
            self._puff(f, (200, 190, 170), n=1)

    def _missile_morph(self, f: Fighter, dt: float) -> None:
        """Chariot ult (25): team-coloured smoke spirals round the Chariot, then bursts as it
        becomes the rocket."""
        team = TEAM_RGB[self.side_of[id(f)]]
        v = self.vfx
        t = f.state_time
        for j in range(3):
            a = t * 16.0 + j * 2.0944
            r = 0.9 - 0.5 * t / data.MISSILE_MORPH
            p = add(f.position, (math.cos(a) * r, 0.2 + (t * 3.0 + j * 0.5) % 1.8, math.sin(a) * r))
            v.particles.append(Particle(p, (-math.sin(a) * 2.0, 0.6, math.cos(a) * 2.0), 0.6, 0.6,
                                        random.uniform(0.18, 0.3), team, "smoke", grow=0.8))
        if random.random() < dt * 30:
            p = add(f.position, (random.uniform(-0.4, 0.4), random.uniform(0.3, 1.6), random.uniform(-0.4, 0.4)))
            v.particles.append(Particle(p, mul(rand_unit(), 1.5), 0.3, 0.3, 0.05, (255, 255, 255), "spark"))
        key = (id(f), "morph")
        prev = self._timers.get(key, 99.0)
        self._timers[key] = t
        swap = data.MISSILE_MORPH * 0.6
        if prev < swap <= t or (prev > t and t >= swap):
            c = add(f.position, (0.0, 1.0, 0.0))                       # the swap: one big puff
            for _ in range(40):
                v.particles.append(Particle(c, mul(rand_unit(), random.uniform(1.5, 4.0)), 0.9, 0.9,
                                            random.uniform(0.3, 0.5), team, "smoke", grow=1.2))
            v.flash(c, tuple(x / 255 for x in team), 10.0, 0.12)
            self.vfx.shockwaves.append([(f.position[0], f.position[1] + 0.05, f.position[2]), 0.0, 0.5, team])

    def _dragon_breath(self, f: Fighter, dt: float) -> None:
        """Dragon ult (23): a cone of flame from the mouth in the team colour; burns while inside."""
        team = TEAM_RGB[self.side_of[id(f)]]
        mouth = f.rig.point_on_bone("Head", (0.0, 1.69, 0.30))
        aim = f.aim_point
        d = norm(sub(aim, mouth)) if aim is not None else f.rig.forward()
        if length(d) < 0.5:
            d = f.rig.forward()
        d = norm((d[0], max(-0.35, min(0.25, d[1])), d[2]))
        rng = data.DRAGON_BREATH_RANGE
        for _ in range(int(dt * 260) + 1):
            s = math.radians(data.DRAGON_BREATH_HALF) * 0.8
            jit = (random.uniform(-s, s), random.uniform(-s * 0.6, s * 0.6), random.uniform(-s, s))
            vel = mul(norm(add(d, jit)), random.uniform(rng * 1.3, rng * 1.7))
            hot = random.random() < 0.35
            col = (255, 240, 200) if hot else (min(255, team[0] + 40), min(255, team[1] + 40), min(255, team[2] + 40))
            self.vfx.particles.append(Particle(mouth, vel, 0.6, 0.6, 0.12 if hot else 0.2, col, "ember", grow=0.9))
        if random.random() < dt * 30:
            self.vfx.particles.append(Particle(add(mouth, mul(d, rng * 0.8)), (0, 1.0, 0), 0.8, 0.8, 0.35,
                                               (60, 55, 60), "smoke", grow=1.2))
        self.vfx.flash(add(mouth, mul(d, 1.5)), tuple(c / 255 for c in team), 6.0, 0.05)
        key = (id(f), "breath")
        t = self._timers.get(key, 0.0) - dt
        if t <= 0.0:
            t = data.DRAGON_BREATH_TICK
            opp = self.opponent(f)
            if opp.state != State.DEATH:
                c = add(opp.position, (0.0, 1.0 * opp.rig.scale, 0.0))
                rel = sub(c, mouth)
                dist = length(rel)
                if dist < rng + 0.4 and (dist < 0.6 or (rel[0] * d[0] + rel[1] * d[1] + rel[2] * d[2]) / dist
                                          > math.cos(math.radians(data.DRAGON_BREATH_HALF + 6.0))):
                    self.damage(f, opp, data.DRAGON_BREATH_DMG, burn=(6.0, 1.5), shake=0.01)
        self._timers[key] = t

    def _chariot_mist(self, f: Fighter, dt: float) -> None:
        """Chariot ult build-up (23): team-coloured mist swirls in and gathers before release."""
        team = TEAM_RGB[self.side_of[id(f)]]
        fw = f.rig.forward()
        c = add(f.position, (fw[0] * 1.6, 1.0, fw[2] * 1.6))
        for _ in range(int(dt * 160) + 1):
            a = random.uniform(0, 2 * math.pi)
            r = random.uniform(1.6, 2.6)
            p = add(c, (math.cos(a) * r, random.uniform(-0.9, 0.9), math.sin(a) * r))
            vel = mul(sub(c, p), random.uniform(1.6, 2.4))
            vel = add(vel, (-math.sin(a) * 1.5, 0.0, math.cos(a) * 1.5))       # swirl
            self.vfx.particles.append(Particle(p, vel, 0.55, 0.55, random.uniform(0.18, 0.32), team, "smoke",
                                               grow=-0.2))
        if random.random() < dt * 40:
            self.vfx.particles.append(Particle(c, mul(rand_unit(), 0.8), 0.3, 0.3, 0.05, (255, 255, 255), "spark"))

    def _ult_burst(self, f: Fighter) -> None:
        col = ULT_AURA.get(f.kit.kit, (255, 220, 120))
        center = add(f.position, (0, 1.0 * f.rig.scale, 0))
        self.vfx.flash(center, tuple(c / 255 for c in col), 20.0, 0.25)
        self.vfx.shockwaves.append([(f.position[0], f.position[1] + 0.02, f.position[2]), 0.0, 0.6, col])
        for _ in range(30):
            self.vfx.particles.append(Particle(center, mul(rand_unit(), random.uniform(2.0, 5.0)), 0.5, 0.5, 0.06,
                                               col, "ember", gravity=2.0))

    def _puff(self, f: Fighter, col, n: int = 10) -> None:
        for _ in range(n):
            p = add(f.position, (random.uniform(-0.3, 0.3), random.uniform(0.05, 0.4), random.uniform(-0.3, 0.3)))
            v = add(mul(f.dash_dir, -random.uniform(1.0, 3.0)), (0, random.uniform(0.2, 0.8), 0))
            self.vfx.particles.append(Particle(p, v, 0.5, 0.5, 0.18, col, "smoke", grow=0.8))

    def _dissolve_sparks(self, f: Fighter) -> None:
        col = TEAM_RGB[self.side_of[id(f)]]
        for part in f.rig.weapons:
            if part.matrix is None:
                continue
            for i in range(14):
                u = i / 13
                p = add(mul(part.base, 1 - u), mul(part.tip, u))
                self.vfx.particles.append(Particle(p, mul(rand_unit(), random.uniform(0.4, 1.6)), 0.6, 0.6, 0.04,
                                                   col, "glitter"))

    def _trails(self, f: Fighter) -> None:
        active = f.state in ATTACK_STATES and f.state_time > 0.05 and (
            f.melee() or (f.kit.kit == "pawn" and f.state in (State.SPECIAL, State.ULT_CAST))
            or f.kit.kit == "queen" or (f.kit.kit in data.SPEAR_KITS and f.state in (State.ATTACK, State.SPECIAL)))
        color = TRAIL_COLORS[f.piece]
        if f.kit.kit == "queen":
            # Dragon (22): one trail per blade plate, root to tip, so each flown-out plate
            # leaves its own streak instead of one ribbon for the whole chain.
            shown = f.rig.weapon_alpha > 0.5
            for i, (_m, root, tip) in enumerate(f.rig._ext_mats):
                self.vfx.trail((id(f), f"plate{i}", color), tip, root, active and shown)
            # glowing eyes leave a residue trail in the team colour (23)
            team = tuple(c / 255 for c in TEAM_RGB[self.side_of[id(f)]])
            alive = f.state != State.DEATH
            for sx, key in ((0.078, "eyeL"), (-0.078, "eyeR")):
                eye = f.rig.point_on_bone("Head", (sx, 1.752, 0.118))
                self.vfx.trail((id(f), key, team), eye, add(eye, (0.0, 0.03, 0.0)), alive)
            return
        # Every socket part is sampled, hidden ones as inactive: a trail of a part that
        # was put away (the Pawn's second sword) must fade instead of freezing in mid-air.
        for p in f.rig.weapons:
            if not p.meta["attach_bone"].startswith("WeaponSocket") or p.dropped is not None:
                continue
            vis = f.rig.part_visible(p)
            tip = f.rig.ext_tip if f.rig.ext_tip is not None else p.tip
            self.vfx.trail((id(f), p.key, color), tip, p.base, active and vis)

    # -- shells (cannon basic / special, queen special) ------------------------------------------------------
    def _fire(self, f: Fighter, special: bool) -> None:
        if not self.authoritative and f is not self.listener:
            # Remote puppet shells arrive reliably via the host's authoritative "shell" event so
            # narrow animation windows or packet loss never make shells vanish or misfire.
            return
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
        if special:
            r_in, r_out = r_in * data.SHELL_SPECIAL_RADIUS, r_out * data.SHELL_SPECIAL_RADIUS
            d_in, d_out = d_in * data.SPECIAL_DAMAGE_SCALE, d_out * data.SPECIAL_DAMAGE_SCALE
        is_cannon = f.kit.kit == "cannon"
        try:
            self.vfx.muzzle(src, aim, backblast=is_cannon, scale=1.35 if special else 1.0)
        except TypeError:
            self.vfx.muzzle(src, aim)
        if is_cannon:
            self._sfx("cannon", f, 1.0 if special else 0.8, pitch=0.9 if special else None)   # (33) mortar boom
        else:
            self._sfx("laser", f, 0.7, pitch=0.8)                                          # Dragon's blade shot
        self.vfx.projectile(src, aim, id(f), d_in, "shell", blast=(r_in, r_out, d_in, d_out),
                            self_hit=f.kit.kit == "cannon", big=1.6 if special else 1.0)
        self.shake.kick(0.06 if special else 0.04)
        if self.authoritative:
            self.net_events.append({
                "e": "shell",
                "o": int(self.side_of[id(f)]),
                "p": [round(v, 3) for v in src],
                "d": [round(v, 4) for v in aim],
                "sp": bool(special),
                "c": f.kit.kit == "cannon",
            })
        else:
            self._predicted_shell_at = self._clock

    def _projectiles(self) -> None:
        for proj in list(self.vfx.projectiles):
            owner = next((x for x in self.fighters if id(x) == proj.owner), None)
            if proj.kind == "shell":
                if not proj.done:
                    if self.terrain is not None and self.terrain.blocks(proj.pos):
                        proj.done = True
                    for f in self.fighters:
                        if id(f) == proj.owner or f.state == State.DEATH:
                            continue
                        if any(length(sub(c, proj.pos)) < r + proj.radius for c, r in f.rig.hurt_spheres()):
                            proj.done = True
                            break
                if proj.done:
                    self.vfx.projectiles.remove(proj)
                    self._detonate(proj, owner)

    def _detonate(self, proj, owner) -> None:
        r_in, r_out, d_in, d_out = proj.blast
        self.vfx.explosion(proj.pos, size=r_out / data.SHELL_OUTER_R * 1.4)
        self.sfx_at("explosion", proj.pos, 0.65 * proj.big, pitch=1.10 if proj.big <= 1.0 else 0.88)   # (33)
        self.shake.kick(0.08 * proj.big)
        self.water_impacts.append((proj.pos[0], proj.pos[1], proj.pos[2], r_out, 1.35 * proj.big))
        if len(self.water_impacts) > 64:
            self.water_impacts = self.water_impacts[-64:]
        is_cannon_normal = owner is not None and owner.kit.kit == "cannon" and proj.big <= 1.05
        if self.authoritative and owner is not None and not is_cannon_normal:
            self.add_mark(proj.pos[0], proj.pos[2], r_out * 0.62, "scorch", int(self.side_of[id(owner)]))
        if not self.scoring:
            return
        for f in self.fighters:
            if f.state == State.DEATH or (id(f) == proj.owner and not proj.self_hit):
                continue
            d = max(0.0, min(length(sub(c, proj.pos)) - r for c, r in f.rig.hurt_spheres()))
            dmg = d_in if d <= r_in else (d_out if d <= r_out else 0.0)
            if dmg <= 0.0:
                continue
            push = norm((f.position[0] - proj.pos[0], 0.0, f.position[2] - proj.pos[2]))
            self.damage(owner if id(f) != proj.owner else None, f, dmg,
                        knock=add(mul(push, 3.0), (0.0, 2.0, 0.0)))

    # -- death shatter -------------------------------------------------------------------------------------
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
