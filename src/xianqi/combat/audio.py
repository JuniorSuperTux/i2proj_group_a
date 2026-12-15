"""
Duel sound effects (Combat Physics Spec §5 clang; Revision 30 body sounds).

Recorded effects (assets/sounds, Kenney "Impact Sounds", CC0 - see the LICENSE file there):
footsteps on wood, punch impacts for hits and a soft heavy impact for landings.
They replace the synthesised versions of the same name when the files are present.

The rest is synthesised once when a duel opens:

* clang      weapon clash - inharmonic bell partials with an impact click
* hit        a blade landing on a body - low thud, a wet noise slap and a crack
* hit_heavy  finishers / big hits - deeper, longer thud
* step       footsteps on the wooden arena - short low knock with a soft click
* jump       take-off - push thump and a quick cloth whoosh
* land       landing - heavy thud with a dusty noise tail
* dash       filtered-noise whoosh sweeping up and back down

Each effect has a few variants, each with a couple of sound aliases so the same
effect can overlap itself (two fighters stepping at once). Safe no-op when the
audio device is unavailable.
"""

from __future__ import annotations

import glob
import math
import os
import random
import time

from raylib import rl as C
from raylib import ffi

from .. import config
from .. import volume as _vol

SAMPLE_RATE = 22050
ALIASES = 3


def _wave(samples: list[float]):
    n = len(samples)
    data = ffi.new("short[]", n)
    peak = max(1e-6, max(abs(s) for s in samples))
    g = min(1.0, 0.9 / peak)
    for i, s in enumerate(samples):
        data[i] = int(max(-1.0, min(1.0, s * g)) * 32767)
    wave = ffi.new("Wave *")
    wave.frameCount = n
    wave.sampleRate = SAMPLE_RATE
    wave.sampleSize = 16
    wave.channels = 1
    wave.data = data
    return C.LoadSoundFromWave(wave[0]), data


class _Noise:
    """White noise through a one-pole low-pass (cutoff may change per sample)."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.lp = 0.0
        self.lp2 = 0.0

    def low(self, cutoff: float) -> float:
        a = 1.0 - math.exp(-2.0 * math.pi * cutoff / SAMPLE_RATE)
        self.lp += (self.rng.uniform(-1.0, 1.0) - self.lp) * a
        self.lp2 += (self.lp - self.lp2) * a
        return self.lp2

    def white(self) -> float:
        return self.rng.uniform(-1.0, 1.0)


def _clang(rng, pitch):
    n = int(SAMPLE_RATE * 0.55)
    partials = [(820 * pitch, 1.0, 9.0), (1347 * pitch, 0.6, 12.0), (2210 * pitch, 0.45, 16.0),
                (3480 * pitch, 0.3, 22.0), (5120 * pitch, 0.2, 30.0)]
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        s = sum(a * math.exp(-d * t) * math.sin(2 * math.pi * f * t) for f, a, d in partials)
        s += rng.uniform(-0.4, 0.4) * math.exp(-140 * t)
        out.append(s * 0.35)
    return out


def _hit(rng, pitch, heavy):
    dur = 0.38 if heavy else 0.24
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    f0, f1 = (95.0, 42.0) if heavy else (150.0, 70.0)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        f = (f1 + (f0 - f1) * math.exp(-t * 25.0)) * pitch
        ph += 2 * math.pi * f / SAMPLE_RATE
        thud = math.sin(ph) * math.exp(-t * (11.0 if heavy else 17.0))
        slap = nz.low(1400.0 if heavy else 2200.0) * 3.2 * math.exp(-t * (26.0 if heavy else 36.0))
        crack = nz.white() * 0.55 * math.exp(-t * 170.0)
        out.append(thud * (1.1 if heavy else 0.9) + slap + crack)
    return out


def _step(rng, pitch):
    n = int(SAMPLE_RATE * 0.10)
    nz = _Noise(rng)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        ph += 2 * math.pi * (105.0 * pitch) * (1.0 + 0.6 * math.exp(-t * 60.0)) / SAMPLE_RATE
        knock = math.sin(ph) * math.exp(-t * 48.0)
        click = nz.low(3200.0) * 2.0 * math.exp(-t * 140.0)
        scuff = nz.low(900.0) * 1.2 * math.exp(-t * 35.0)
        out.append(knock * 0.8 + click + scuff * 0.5)
    return out


def _jump(rng, pitch):
    n = int(SAMPLE_RATE * 0.22)
    nz = _Noise(rng)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        ph += 2 * math.pi * 88.0 * pitch / SAMPLE_RATE
        push = math.sin(ph) * math.exp(-t * 34.0)
        cut = 600.0 + 2600.0 * min(1.0, t / 0.08)
        whoosh = nz.low(cut) * 2.4 * math.sin(math.pi * min(1.0, t / 0.22)) ** 2
        out.append(push * 0.9 + whoosh * 0.6)
    return out


def _land(rng, pitch):
    n = int(SAMPLE_RATE * 0.26)
    nz = _Noise(rng)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        ph += 2 * math.pi * (64.0 * pitch) * (1.0 + 0.8 * math.exp(-t * 40.0)) / SAMPLE_RATE
        thud = math.sin(ph) * math.exp(-t * 19.0)
        dust = nz.low(1100.0) * 2.6 * math.exp(-t * 22.0)
        click = nz.low(4000.0) * 1.5 * math.exp(-t * 160.0)
        out.append(thud * 1.1 + dust * 0.55 + click)
    return out


def _dash(rng, pitch):
    dur = 0.34
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    out = []
    for i in range(n):
        u = i / n
        env = math.sin(math.pi * u) ** 1.6
        cut = (500.0 + 4200.0 * math.sin(math.pi * min(1.0, u * 1.15))) * pitch
        out.append(nz.low(cut) * 3.0 * env)
    return out


def _parry_chime(rng, pitch):
    """Dreamy Frutiger Aero crystalline glass-bell parry/deflect chime + metallic sparkle."""
    dur = 0.72
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    # Luminous crystalline chord (E6 + B6 + E7 + shimmering air harmonic)
    partials = [
        (1318.5 * pitch, 1.00, 4.8),
        (1975.5 * pitch, 0.72, 6.2),
        (2637.0 * pitch, 0.52, 8.0),
        (3951.1 * pitch, 0.32, 11.5),
        (5274.0 * pitch, 0.18, 15.0),
    ]
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        # Soft attack (4 ms) + shimmering crystal sustain
        env = min(1.0, t / 0.004)
        s = sum(a * math.exp(-d * t) * math.sin(2.0 * math.pi * f * t) for f, a, d in partials)
        sparkle = nz.low(6200.0) * 0.55 * math.exp(-t * 42.0)
        # Subtle glassy stereo shimmer tremolo
        shimmer = 0.88 + 0.12 * math.sin(2.0 * math.pi * 11.0 * t)
        out.append((s * shimmer * 0.42 + sparkle) * env)
    return out


def _telegraph(rng, pitch, ult: bool):
    """Crisp rising weapon-glint warning sting (pearl-gold heavy vs deep crimson ult)."""
    dur = 0.24 if ult else 0.16
    n = int(SAMPLE_RATE * dur)
    f0, f1 = (540.0, 1680.0) if ult else (1240.0, 2780.0)
    ph, ph2, out = 0.0, 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = t / dur
        f = (f0 + (f1 - f0) * (u ** 1.4)) * pitch
        ph += 2.0 * math.pi * f / SAMPLE_RATE
        ph2 += 2.0 * math.pi * (f * 1.5) / SAMPLE_RATE
        env = math.sin(math.pi * u) ** 1.1
        sub = math.sin(2.0 * math.pi * 110.0 * t) * 0.45 * math.exp(-t * 7.0) if ult else 0.0
        out.append((math.sin(ph) * 0.55 + math.sin(ph2) * 0.28) * env + sub)
    return out


def _armor_hit(rng, pitch):
    """Metallic steel-on-armor plate impact resonance layered on armored targets."""
    dur = 0.28
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    partials = [(460.0 * pitch, 0.9, 18.0), (925.0 * pitch, 0.65, 22.0),
                (1610.0 * pitch, 0.48, 28.0), (2890.0 * pitch, 0.28, 36.0)]
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        ring = sum(a * math.exp(-d * t) * math.sin(2.0 * math.pi * f * t) for f, a, d in partials)
        clack = nz.low(3400.0) * 1.8 * math.exp(-t * 95.0)
        out.append(ring * 0.45 + clack * 0.5)
    return out


def _step_surface(rng, pitch, surface: str):
    """Biome-matched footstep synthesis: wet stone (Sea), volcanic rock (Lava), sky marble (Sky)."""
    dur = 0.13 if surface == "wet" else 0.11
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        if surface == "wet":
            ph += 2.0 * math.pi * (120.0 * pitch) / SAMPLE_RATE
            tap = math.sin(ph) * math.exp(-t * 52.0) * 0.65
            splash = nz.low(4600.0) * 2.4 * math.exp(-t * 32.0) * (0.4 + 0.6 * min(1.0, t / 0.018))
            out.append(tap + splash * 0.55)
        elif surface == "rock":
            ph += 2.0 * math.pi * (88.0 * pitch) * (1.0 + 0.4 * math.exp(-t * 50.0)) / SAMPLE_RATE
            thud = math.sin(ph) * math.exp(-t * 42.0) * 0.85
            grit = nz.low(2100.0) * 2.2 * math.exp(-t * 48.0)
            out.append(thud + grit * 0.55)
        else:  # sky marble: crisp glassy tap with subtle bright overtone
            ph += 2.0 * math.pi * (195.0 * pitch) / SAMPLE_RATE
            tap = math.sin(ph) * math.exp(-t * 60.0) * 0.6
            chime = math.sin(2.0 * math.pi * 1420.0 * pitch * t) * math.exp(-t * 78.0) * 0.28
            click = nz.low(4200.0) * 1.4 * math.exp(-t * 150.0)
            out.append(tap + chime + click * 0.45)
    return out


def _heartbeat(rng, pitch):
    """Low-HP tension double lub-dub heartbeat."""
    dur = 0.48
    n = int(SAMPLE_RATE * dur)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        lub = math.sin(2.0 * math.pi * (54.0 * pitch) * t) * math.exp(-t * 18.0) * min(1.0, t / 0.012)
        t2 = max(0.0, t - 0.16)
        dub = (math.sin(2.0 * math.pi * (44.0 * pitch) * t2) * math.exp(-t2 * 22.0) * min(1.0, t2 / 0.012)
               if t >= 0.16 else 0.0)
        out.append(lub * 0.95 + dub * 0.72)
    return out


def _ko_boom(rng, pitch):
    """Cinematic K.O. slow-mo impact bass drop + airy crystalline shatter ring."""
    dur = 1.05
    n = int(SAMPLE_RATE * dur)
    nz = _Noise(rng)
    ph, out = 0.0, []
    for i in range(n):
        t = i / SAMPLE_RATE
        f = (92.0 - 56.0 * min(1.0, t / 0.55)) * pitch
        ph += 2.0 * math.pi * max(28.0, f) / SAMPLE_RATE
        sub = math.sin(ph) * math.exp(-t * 3.1) * min(1.0, t / 0.008)
        glass = (math.sin(2.0 * math.pi * 1760.0 * pitch * t) * 0.25
                 + math.sin(2.0 * math.pi * 2637.0 * pitch * t) * 0.16) * math.exp(-t * 5.2)
        air = nz.low(1600.0) * 1.4 * math.exp(-t * 9.0)
        out.append(sub * 0.95 + glass + air * 0.35)
    return out


class DuelSound:
    """All duel sound effects. `play(name, volume)` picks a variant and a free alias."""

    RECIPES = {
        "clang": (lambda rng, v: _clang(rng, 1.0 + 0.06 * v), 3),
        "hit": (lambda rng, v: _hit(rng, 1.0 + 0.07 * v, False), 3),
        "hit_heavy": (lambda rng, v: _hit(rng, 1.0 + 0.08 * v, True), 2),
        "step": (lambda rng, v: _step(rng, 1.0 + 0.09 * v), 4),
        "jump": (lambda rng, v: _jump(rng, 1.0 + 0.08 * v), 2),
        "land": (lambda rng, v: _land(rng, 1.0 + 0.1 * v), 2),
        "dash": (lambda rng, v: _dash(rng, 1.0 + 0.1 * v), 2),
        "parry_chime": (lambda rng, v: _parry_chime(rng, 0.97 + 0.05 * v), 3),
        "telegraph": (lambda rng, v: _telegraph(rng, 0.96 + 0.06 * v, False), 2),
        "telegraph_ult": (lambda rng, v: _telegraph(rng, 0.96 + 0.06 * v, True), 2),
        "armor_hit": (lambda rng, v: _armor_hit(rng, 0.94 + 0.07 * v), 3),
        "step_wet": (lambda rng, v: _step_surface(rng, 0.94 + 0.07 * v, "wet"), 3),
        "step_rock": (lambda rng, v: _step_surface(rng, 0.94 + 0.07 * v, "rock"), 3),
        "step_marble": (lambda rng, v: _step_surface(rng, 0.94 + 0.07 * v, "marble"), 3),
        "heartbeat": (lambda rng, v: _heartbeat(rng, 0.98 + 0.04 * v), 2),
        "ko_boom": (lambda rng, v: _ko_boom(rng, 0.97 + 0.05 * v), 2),
    }
    BASE_VOLUME = {
        "clang": 0.9, "hit": 0.85, "hit_heavy": 1.0, "step": 0.30, "jump": 0.45, "land": 0.55, "dash": 0.55,
        "parry_chime": 0.78, "telegraph": 0.45, "telegraph_ult": 0.62, "armor_hit": 0.58,
        "step_wet": 0.34, "step_rock": 0.34, "step_marble": 0.30, "heartbeat": 0.52, "ko_boom": 0.88,
    }
    # (30) recorded samples (file glob in assets/sounds) and their baseline-balanced mix volumes
    FILES = {"step": ("step_dry_0*.wav", 0.45), "hit": ("hit_body_0*.wav", 0.94),
             "hit_heavy": ("hit_heavy_body_0*.wav", 1.0), "land": ("land_thud_0*.wav", 0.95),
             "jump": ("jump_air_0*.wav", 0.75),
             # (31) dash, menu and board sounds (assets/sounds/CREDITS.txt)
             "dash": ("dash_mix_0*.wav", 0.90),
             "bow_charge": ("bow_magic_charge_0*.wav", 0.75),
             "bow_charged": ("bow_charged_0*.wav", 0.85),
             "bow_hold": ("bow_power_01.wav", 0.42),
             # Dragon whip-sword (tools/audio/make_kit_sfx.py)
             "dragon_lash": ("dragon_lash_0*.wav", 0.95),      # blade shoots out + heavy slash
             "dragon_retract": ("dragon_retract_0*.wav", 0.75),  # plates reel back in and lock
             "swing": ("swing_mix_0*.wav", 0.80),             # (32) weapon slices through the air
             # (33) weapon sounds (assets/sounds/CREDITS.txt)
             "swing_sword": ("sword_whoosh_v2_*.wav", 0.95),  # sword blades cutting the air
             "sword_hit": ("sword_swing_metal_0*.wav", 0.90), # sword landing on a body
             "clash": ("sword_clash_0*.wav", 0.68),           # blade meets blade
             "cannon": ("cannon_boom_0*.wav", 0.95),          # hand mortar shot
             "explosion": ("explosion_blast_0*.wav", 0.90),   # shells, meteors, missiles
             "nuke_drop": ("nuke_drop_0*.wav", 0.80),
             "nuke": ("nuke_big_0*.wav", 1.0),                # the big one
             "crossbow": ("crossbow_shot_0*.wav", 0.66),      # crossbow release
             "bolt_fly": ("bolt_flight_0*.wav", 0.18),        # the bolt whistling away
             "kunai": ("kunai_dry_0*.wav", 0.46),             # thrown blades (dry)
             "laser": ("laser_zap_0*.wav", 0.62),             # Chariot beams
             "peril": ("peril_*.wav", 0.0),                   # (34) danger cue when an ultimate starts
             "ult_ready": ("ult_ready_*.ogg", 0.92),          # resonant chime when ultimate reaches 100%
             "ui_hover": ("ui_hover_*.ogg", 0.35), "ui_click": ("ui_soft_click_0*.wav", 0.90),
             "menu_boom": ("menu_boom_*.ogg", 0.58),
             "piece_pick": ("piece_pick_0*.wav", 0.50), "piece_place": ("piece_place_0*.wav", 0.85),
             "piece_break": ("piece_break_0*.wav", 0.40), "piece_crack": ("piece_crack_0*.wav", 0.95),
             # (34) soft, varied water: a splash, a small plop as the droplets fall back, then bubbles
             "splash": ("water_splash_*.wav", 0.42), "plop": ("water_plop_*.wav", 0.30),
             "bubbles": ("water_bubbles_*.wav", 0.28), "lava": ("lava_sizzle.wav", 0.6),
             "cloud": ("impactSoft_medium_*.ogg", 0.45)}
    PITCH = {"dash": (0.97, 1.05), "splash": (0.86, 1.08), "plop": (0.9, 1.3), "bubbles": (0.85, 1.15)}       # (31) the swishes are weapon-length: played lower they read as a body dash

    def __init__(self) -> None:
        self.ok = bool(C.IsAudioDeviceReady())
        self._sets: dict[str, list[list]] = {}
        self._keep: list = []
        self._next: dict[str, int] = {}
        self._hold_last: dict[str, float] = {}
        if not self.ok:
            return
        rng = random.Random(30)
        self.base = dict(self.BASE_VOLUME)
        for name, (pattern, vol) in self.FILES.items():
            group = []
            for path in sorted(glob.glob(os.path.join(config.ASSET_DIR, "sounds", pattern))):
                snd = C.LoadSound(path.encode("utf-8"))
                if snd.frameCount > 0:
                    group.append([snd] + [C.LoadSoundAlias(snd) for _ in range(ALIASES - 1)])
            if group:
                self._sets[name] = group
                self._next[name] = 0
                self.base[name] = vol
        for name, (fn, variants) in self.RECIPES.items():
            if name in self._sets:
                continue                              # a recorded sample exists
            group = []
            for v in range(variants):
                snd, data = _wave(fn(rng, v))
                self._keep.append(data)
                group.append([snd] + [C.LoadSoundAlias(snd) for _ in range(ALIASES - 1)])
            self._sets[name] = group
            self._next[name] = 0

    def play(self, name: str, volume: float = 1.0, pan: float = 0.5, pitch: float | None = None) -> None:
        if not self.ok or name not in self._sets or volume <= 0.01:
            return
        eff = min(1.0, volume * self.base.get(name, 1.0) * _vol.effective_sfx())
        if eff <= 0.001:
            return
        group = random.choice(self._sets[name])
        i = self._next[name] = (self._next[name] + 1) % len(group)
        snd = group[i]
        C.SetSoundVolume(snd, eff)
        lo, hi = self.PITCH.get(name, (0.95, 1.05))
        C.SetSoundPitch(snd, pitch if pitch is not None else random.uniform(lo, hi))
        C.SetSoundPan(snd, max(0.0, min(1.0, pan)))
        C.PlaySound(snd)

    def hold(self, name: str, volume: float = 1.0, period: float = 1.995) -> None:
        """Keep a looping sound going: restart it every `period` s (its file overlap-fades by 30 ms)."""
        now = time.monotonic()
        if now - self._hold_last.get(name, -1e9) >= period:
            self._hold_last[name] = now
            self.play(name, volume, pitch=1.0)

    def stop(self, name: str) -> None:
        """Cut a sound short (e.g. the bow charge-up when the shot is released)."""
        self._hold_last.pop(name, None)
        if not self.ok or name not in self._sets:
            return
        for group in self._sets[name]:
            for snd in group:
                if C.IsSoundPlaying(snd):
                    C.StopSound(snd)

    def clang(self) -> None:
        self.play("clang")

    def unload(self) -> None:
        for group in self._sets.values():
            for snds in group:
                for a in snds[1:]:
                    C.UnloadSoundAlias(a)
                C.UnloadSound(snds[0])
        self._sets.clear()
        self._keep.clear()
        self._hold_last.clear()


ClashSound = DuelSound          # old name (scene.py)


# -- (31) one sound bank for the whole app (menu, board, duel) ------------------------------------
_bank: DuelSound | None = None


def install() -> DuelSound | None:
    """Open the audio device once and build the shared bank (App start). Closed by App.shutdown()."""
    global _bank
    if _bank is None:
        if not C.IsAudioDeviceReady():
            C.InitAudioDevice()
        _bank = DuelSound()
    return _bank


def bank() -> DuelSound | None:
    return _bank


def sfx(name: str, volume: float = 1.0, pitch: float | None = None) -> None:
    """Play a shared sound effect from anywhere (no-op before install / without audio)."""
    if _bank is not None:
        _bank.play(name, volume, pitch=pitch)


def shutdown() -> None:
    global _bank
    if _bank is not None:
        _bank.unload()
        _bank = None
