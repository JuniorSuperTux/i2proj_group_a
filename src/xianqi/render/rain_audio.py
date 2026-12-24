"""Procedural AAA environment ambience & thunder audio for all 3 battlefields (Sea, Lava, Sky).

- SEA  : Velvety steady storm rainfall (pure smooth rainfall + ocean air swell, zero harsh droplet
         plinks) + multi-variant crack-and-roll thunder synced with backdrop lightning strikes.
- LAVA : Deep volcanic magma river churn + viscous molten lava bubbling + warm thermal hiss.
- SKY  : Sweeping high-altitude celestial wind gusts breathing smoothly above the cloud sea.

Synthesized lazily on first use, crossfaded seamlessly across environments, respects global SFX
volume settings, and degrades to a safe no-op when the audio device is unavailable.
"""

from __future__ import annotations

import glob
import math
import os
import random
from typing import Optional

from raylib import ffi
from raylib import rl as C

from .. import config
from .. import volume as _vol
from .environment import Env

SAMPLE_RATE = 22050
RAIN_SAMPLE_RATE = 44100
LOOP_SEC = 5.0
RAIN_LOOP_SEC = 7.0
THUNDER_SEC = 3.8
# Audio stream buffer (frames). raylib refills streams once per game frame; a larger buffer
# rides out frame hitches instead of looping a stale chunk (heard as crackle / buzz).
STREAM_BUFFER_FRAMES = 16384


def _make_sound(samples: list[float]):
    n = len(samples)
    buf = ffi.new("short[]", n)
    peak = max(1e-5, max(abs(s) for s in samples))
    gain = min(1.0, 0.88 / peak)
    for i, s in enumerate(samples):
        buf[i] = int(max(-1.0, min(1.0, s * gain)) * 32767)
    wave = ffi.new("Wave *")
    wave.frameCount = n
    wave.sampleRate = SAMPLE_RATE
    wave.sampleSize = 16
    wave.channels = 1
    wave.data = buf
    return C.LoadSoundFromWave(wave[0]), buf


def _make_loop_music(samples: list[float], sample_rate: int = SAMPLE_RATE):
    """A seamlessly looping music stream of the samples (an in-memory 16-bit WAV).

    The ambience used to be a one-shot Sound restarted the frame after it ended: a gap
    and a waveform jump every LOOP_SEC, heard as a pop / static crackle all the time.
    A looping stream wraps sample-accurately instead."""
    import io
    import wave as _wave
    peak = max(1e-5, max(abs(s) for s in samples))
    gain = min(1.0, 0.88 / peak)
    pcm = bytearray(2 * len(samples))
    for i, s in enumerate(samples):
        v = int(max(-1.0, min(1.0, s * gain)) * 32767)
        pcm[2 * i] = v & 0xFF
        pcm[2 * i + 1] = (v >> 8) & 0xFF
    bio = io.BytesIO()
    with _wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(bytes(pcm))
    data = bio.getvalue()
    buf = ffi.new("unsigned char[]", data)            # the stream reads from this: keep it alive
    C.SetAudioStreamBufferSizeDefault(STREAM_BUFFER_FRAMES)
    music = C.LoadMusicStreamFromMemory(b".wav", buf, len(data))
    music.looping = True
    return music, buf


def _crossfade_loop(raw: list[float], n: int, xfade: int) -> list[float]:
    """Equal-power overlap crossfade across the loop seam for 100% click-free seamless looping."""
    out = [0.0] * n
    for i in range(n):
        if i < xfade:
            u = i / xfade
            out[i] = raw[i] * math.sin(u * math.pi * 0.5) + raw[n + i] * math.cos(u * math.pi * 0.5)
        else:
            out[i] = raw[i]
    return out


def _synth_rain_loop(seed: int = 404) -> list[float]:
    """High-fidelity 44.1 kHz realistic outdoor storm rainfall: full-spectrum steady rain sheet,
    silky high-frequency drizzle mist, gentle ocean air bed, and dense acoustic micro-droplet
    surface patter (broadband micro-splashes, zero tonal pings)."""
    sr = RAIN_SAMPLE_RATE
    rng = random.Random(seed)
    n = int(sr * RAIN_LOOP_SEC)
    xfade = int(sr * 0.75)
    total = n + xfade

    b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
    hp_body_x = hp_body_y = 0.0
    lp_body = 0.0
    hp_sheet_x = hp_sheet_y = 0.0
    lp_sheet = 0.0
    hp_mist_x = hp_mist_y = 0.0
    lp_mist = 0.0
    lp_surf1 = lp_surf2 = 0.0
    raw = [0.0] * total

    # Natural rainfall spectral bands at 44.1 kHz
    a_hp_body = math.exp(-2.0 * math.pi * 240.0 / sr)
    a_lp_body = 1.0 - math.exp(-2.0 * math.pi * 1650.0 / sr)
    a_hp_sheet = math.exp(-2.0 * math.pi * 1450.0 / sr)
    a_lp_sheet = 1.0 - math.exp(-2.0 * math.pi * 6800.0 / sr)
    a_hp_mist = math.exp(-2.0 * math.pi * 5400.0 / sr)
    a_lp_mist = 1.0 - math.exp(-2.0 * math.pi * 13200.0 / sr)
    a_surf = 1.0 - math.exp(-2.0 * math.pi * 220.0 / sr)

    two_pi_over_loop = 2.0 * math.pi / RAIN_LOOP_SEC

    for i in range(total):
        t = i / sr
        w = rng.uniform(-1.0, 1.0)
        # Paul Kellet pink noise filter for warm rainfall body & ocean swell
        b0 = 0.99886 * b0 + w * 0.0555179
        b1 = 0.99332 * b1 + w * 0.0750759
        b2 = 0.96900 * b2 + w * 0.1538520
        b3 = 0.86650 * b3 + w * 0.3104856
        b4 = 0.55000 * b4 + w * 0.5329522
        b5 = -0.7616 * b5 - w * 0.0168980
        pink = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.11
        b6 = w * 0.115926

        # Layer 1: Warm steady rainfall mid-body (240 Hz .. 1.65 kHz)
        hp_body_y = a_hp_body * (hp_body_y + pink - hp_body_x)
        hp_body_x = pink
        lp_body += (hp_body_y - lp_body) * a_lp_body

        # Layer 2: Crisp realistic outdoor rainfall sheet (1.45 kHz .. 6.8 kHz)
        hp_sheet_y = a_hp_sheet * (hp_sheet_y + w - hp_sheet_x)
        hp_sheet_x = w
        lp_sheet += (hp_sheet_y - lp_sheet) * a_lp_sheet

        # Layer 3: Airy high-frequency drizzle mist & surface sizzle (5.4 kHz .. 13.2 kHz)
        hp_mist_y = a_hp_mist * (hp_mist_y + w - hp_mist_x)
        hp_mist_x = w
        lp_mist += (hp_mist_y - lp_mist) * a_lp_mist

        # Layer 4: Distant dark ocean swell underneath (<= 220 Hz)
        lp_surf1 += (pink - lp_surf1) * a_surf
        lp_surf2 += (lp_surf1 - lp_surf2) * a_surf

        # Subtle natural storm-gust breathing (seamless across loop period)
        ph = two_pi_over_loop * t
        sheet_mod = 0.92 + 0.08 * math.sin(ph + 0.3) + 0.04 * math.sin(2.0 * ph + 1.7)
        surf_mod = 0.84 + 0.16 * math.sin(ph + 1.5)
        raw[i] = (
            lp_body * 0.62
            + lp_sheet * 0.25 * sheet_mod
            + lp_mist * 0.11 * sheet_mod
            + lp_surf2 * 0.32 * surf_mod
        )

    out = _crossfade_loop(raw, n, xfade)

    # Layer 5: Dense acoustic micro-droplet patter on water & wooden deck (broadband micro-splashes,
    # added after crossfade with modulo wrap so droplets stay seamless across the loop boundary).
    for _ in range(950):
        start = rng.randrange(0, n)
        dur_ms = rng.uniform(2.0, 6.5)
        dur_s = max(12, int(sr * dur_ms * 0.001))
        amp = rng.uniform(0.025, 0.095)
        # Band-shaped impulse burst (higher cutoff = closer crisp drop, lower = softer distant splash)
        a_drop = 1.0 - math.exp(-2.0 * math.pi * rng.uniform(2200.0, 8200.0) / sr)
        prev_d = 0.0
        lp_d = 0.0
        for k in range(dur_s):
            u = k / max(dur_s - 1, 1)
            # Fast impact transient + natural short splash tail
            env = math.sin(math.pi * min(1.0, u * 4.5)) * math.exp(-u * 4.2)
            imp = rng.uniform(-1.0, 1.0)
            hp_d = imp - prev_d * 0.62
            prev_d = imp
            lp_d += (hp_d - lp_d) * a_drop
            idx = (start + k) % n
            out[idx] += lp_d * env * amp

    return out


def _synth_lava_loop(seed: int = 505) -> list[float]:
    """Volcanic molten magma ambience: deep churning liquid lava flow, viscous bubbles & radiant hiss."""
    rng = random.Random(seed)
    n = int(SAMPLE_RATE * LOOP_SEC)
    xfade = int(SAMPLE_RATE * 0.55)
    total = n + xfade

    lp_deep1 = lp_deep2 = 0.0
    lp_churn1 = lp_churn2 = 0.0
    hp_hiss = 0.0
    lp_hiss = 0.0
    raw = [0.0] * total

    a_deep = 1.0 - math.exp(-2.0 * math.pi * 115.0 / SAMPLE_RATE)
    a_churn = 1.0 - math.exp(-2.0 * math.pi * 360.0 / SAMPLE_RATE)
    a_hp_hiss = math.exp(-2.0 * math.pi * 950.0 / SAMPLE_RATE)
    a_lp_hiss = 1.0 - math.exp(-2.0 * math.pi * 2600.0 / SAMPLE_RATE)

    for i in range(total):
        t = i / SAMPLE_RATE
        w = rng.uniform(-1.0, 1.0)
        lp_deep1 += (w - lp_deep1) * a_deep
        lp_deep2 += (lp_deep1 - lp_deep2) * a_deep
        lp_churn1 += (w - lp_churn1) * a_churn
        lp_churn2 += (lp_churn1 - lp_churn2) * a_churn

        hp = w - hp_hiss * a_hp_hiss
        hp_hiss = w
        lp_hiss += (hp - lp_hiss) * a_lp_hiss

        # Slow heavy liquid magma surging & viscous flow modulation
        surge = 0.76 + 0.24 * math.sin(2.0 * math.pi * t / LOOP_SEC + 0.6)
        churn_mod = 0.68 + 0.32 * math.sin(2.0 * math.pi * 2.0 * t / LOOP_SEC + 2.1)
        raw[i] = lp_deep2 * 1.45 * surge + lp_churn2 * 0.55 * churn_mod + lp_hiss * 0.075

    out = _crossfade_loop(raw, n, xfade)

    # Thick viscous molten lava bubbles rising & popping (added after crossfade so bubbles
    # wrapping across the loop boundary remain seamless and un-chopped)
    for _ in range(42):
        start = rng.randrange(0, n)
        f0 = rng.uniform(75.0, 165.0)
        f1 = f0 * rng.uniform(1.65, 2.55)
        dur_sec = rng.uniform(0.065, 0.165)
        amp = rng.uniform(0.14, 0.34)
        dur_s = min(int(SAMPLE_RATE * dur_sec), n)
        ph = 0.0
        for k in range(dur_s):
            u = k / max(dur_s - 1, 1)
            f_inst = f0 + (f1 - f0) * (u ** 1.7)
            ph += 2.0 * math.pi * f_inst / SAMPLE_RATE
            env = math.sin(math.pi * u) ** 1.3 * math.exp(-u * 1.6)
            pop = rng.uniform(-0.18, 0.18) * math.exp(-((u - 0.78) / 0.08) ** 2)
            idx = (start + k) % n
            out[idx] += (math.sin(ph) * 0.85 + math.sin(ph * 1.98) * 0.20 + pop) * env * amp

    return out


def _synth_wind_loop(seed: int = 606) -> list[float]:
    """High-altitude celestial wind ambience: two organically sweeping resonant mountain wind currents."""
    rng = random.Random(seed)
    n = int(SAMPLE_RATE * LOOP_SEC)
    xfade = int(SAMPLE_RATE * 0.65)
    total = n + xfade

    # Two resonant 2-pole state-variable bandpass filters for smooth sweeping airy wind gusts
    low1 = band1 = 0.0
    low2 = band2 = 0.0
    lp_air = 0.0
    a_air = 1.0 - math.exp(-2.0 * math.pi * 1200.0 / SAMPLE_RATE)
    b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
    raw = [0.0] * total

    for i in range(total):
        t = i / SAMPLE_RATE
        w = rng.uniform(-1.0, 1.0)
        b0 = 0.99886 * b0 + w * 0.0555179
        b1 = 0.99332 * b1 + w * 0.0750759
        b2 = 0.96900 * b2 + w * 0.1538520
        b3 = 0.86650 * b3 + w * 0.3104856
        b4 = 0.55000 * b4 + w * 0.5329522
        b5 = -0.7616 * b5 - w * 0.0168980
        pink = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.11
        b6 = w * 0.115926

        # Wind stream 1: deep sweeping canyon/cloud-sea breeze (210Hz <-> 420Hz)
        cy1 = 2.0 * math.pi * t / LOOP_SEC
        fc1 = 295.0 + 115.0 * math.sin(cy1) + 42.0 * math.sin(cy1 * 2.0 + 0.9)
        f1 = 2.0 * math.sin(math.pi * fc1 / SAMPLE_RATE)
        q1 = 0.42
        high1 = pink - low1 - q1 * band1
        band1 += f1 * high1
        low1 += f1 * band1
        g1 = 0.65 + 0.35 * math.sin(cy1 + 0.4)

        # Wind stream 2: lighter shimmering high-altitude gust (520Hz <-> 880Hz)
        fc2 = 680.0 + 185.0 * math.sin(cy1 + 2.3) + 60.0 * math.sin(cy1 * 2.0 - 0.7)
        f2 = 2.0 * math.sin(math.pi * fc2 / SAMPLE_RATE)
        q2 = 0.52
        high2 = pink - low2 - q2 * band2
        band2 += f2 * high2
        low2 += f2 * band2
        g2 = 0.52 + 0.48 * math.sin(cy1 + 2.6)

        lp_air += (pink - lp_air) * a_air
        raw[i] = band1 * 0.78 * g1 + band2 * 0.36 * g2 + lp_air * 0.18

    return _crossfade_loop(raw, n, xfade)


def _synth_thunder(seed: int = 707) -> list[float]:
    """Cinematic storm thunder: distant lightning crack transient + deep echoing ocean rumble."""
    rng = random.Random(seed)
    n = int(SAMPLE_RATE * THUNDER_SEC)
    lp1 = lp2 = 0.0
    crack_lp = 0.0
    out = [0.0] * n
    a_crack = 1.0 - math.exp(-2.0 * math.pi * 1650.0 / SAMPLE_RATE)
    roll_rate = rng.uniform(7.5, 11.5)
    roll_ph = rng.uniform(0.0, math.tau)
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / n
        w = rng.uniform(-1.0, 1.0)
        # Initial sharp distant lightning snap/crack (0.0 .. 0.28s)
        crack_env = (1.0 - math.exp(-t * 85.0)) * math.exp(-t * 9.5)
        crack_lp += (w - crack_lp) * a_crack
        crack = crack_lp * crack_env * 0.72

        # Deep chesty rolling thunder boom echoing across the sea (0.05 .. 3.8s)
        rumble_env = (1.0 - math.exp(-t * 8.0)) * math.exp(-t * 0.92)
        echo_swell = (
            0.62
            + 0.24 * math.sin(t * roll_rate + roll_ph + math.sin(t * 2.6) * 1.5)
            + 0.18 * math.exp(-((t - 0.75) / 0.26) ** 2)
            + 0.14 * math.exp(-((t - 1.55) / 0.38) ** 2)
        )
        cutoff = 85.0 + 240.0 * math.exp(-t * 1.35)
        a = 1.0 - math.exp(-2.0 * math.pi * cutoff / SAMPLE_RATE)
        lp1 += (w - lp1) * a
        lp2 += (lp1 - lp2) * a
        tail_fade = 1.0 - max(0.0, (u - 0.86) / 0.14)
        out[i] = (crack + lp2 * 1.45 * rumble_env * echo_swell) * tail_fade
    return out


class EnvAmbience:
    """Manages smooth crossfaded environment ambience (Sea rain + thunder, Lava magma, Sky wind)."""

    def __init__(self) -> None:
        self._loaded: set[Env] = set()
        self._thunder_loaded: bool = False
        self._snd: dict[Env, object] = {}
        self._thunder_snds: list = []
        self._keep: list = []
        self._levels: dict[Env, float] = {e: 0.0 for e in Env}
        self._targets: dict[Env, float] = {e: 0.0 for e in Env}
        self._playing: dict[Env, bool] = {e: False for e in Env}
        self._last_strike_id: Optional[int] = None
        self._last_thunder_idx: int = -1
        self._thunder_queue: list[tuple[float, float]] = []  # [(delay_sec, gain)]
        self._thunder_cd: float = 0.0
        self._prev_flash: float = 0.0

    def _ensure_env(self, env: Env) -> None:
        if env in self._loaded or not C.IsAudioDeviceReady():
            return
        self._loaded.add(env)
        try:
            synth = {
                Env.SEA: (_synth_rain_loop, RAIN_SAMPLE_RATE),
                Env.LAVA: (_synth_lava_loop, SAMPLE_RATE),
                Env.SKY: (_synth_wind_loop, SAMPLE_RATE),
            }[env]
            snd, buf = _make_loop_music(synth[0](), sample_rate=synth[1])
            if snd.frameCount <= 0:
                return
            self._snd[env] = snd
            self._keep.append(buf)
        except Exception:
            pass

    def _ensure_thunder(self) -> None:
        if self._thunder_loaded or not C.IsAudioDeviceReady():
            return
        self._thunder_loaded = True
        try:
            # Prefer real recorded Public Domain thunderclaps (assets/sounds/thunder_*.ogg)
            paths = sorted(glob.glob(os.path.join(config.ASSET_DIR, "sounds", "thunder_*.ogg")))
            for path in paths:
                snd = C.LoadSound(path.encode("utf-8"))
                if snd.frameCount > 0:
                    self._thunder_snds.append(snd)
            if not self._thunder_snds:
                for seed in (707, 811, 919):
                    snd, _buf = _make_sound(_synth_thunder(seed=seed))
                    self._thunder_snds.append(snd)
        except Exception:
            pass

    def set_env(
        self,
        env: Optional[Env],
        level: float,
        lightning: float = 0.0,
        strike_id: Optional[int] = None,
    ) -> None:
        """Crossfade smoothly to the target battlefield's ambient audio (or silence when env=None)."""
        lvl = max(0.0, min(1.0, float(level)))
        for e in Env:
            self._targets[e] = lvl if (env is e and lvl > 0.001) else 0.0

        # Schedule realistic delayed crack-and-roll thunder whenever a Sea lightning bolt strikes!
        if env is Env.SEA and lvl > 0.01:
            new_strike = False
            if strike_id is not None and lightning > 0.35 and strike_id != self._last_strike_id:
                self._last_strike_id = strike_id
                new_strike = True
            elif strike_id is None and lightning > 0.50 and self._prev_flash <= 0.50:
                new_strike = True
            if new_strike and self._thunder_cd <= 0.0:
                # Natural speed-of-sound delay (~0.18 - 0.38s) after the visual sky bolt;
                # balanced cleanly against the continuous high-fidelity rainfall bed.
                delay = random.uniform(0.18, 0.38)
                gain = min(0.62, 0.34 + lvl * 0.56)
                self._thunder_queue.append((delay, gain))
                self._thunder_cd = 10.0
        self._prev_flash = lightning

    def set_target(self, level: float, lightning: float = 0.0) -> None:
        """Backwards-compatible alias targeting Sea rainfall ambience (or silence when level <= 0)."""
        lvl = max(0.0, min(1.0, float(level)))
        self.set_env(Env.SEA if lvl > 0.001 else None, lvl, lightning=lightning)

    def update(self, dt: float) -> None:
        step = max(0.0, min(float(dt), 0.1))
        if self._thunder_cd > 0.0:
            self._thunder_cd = max(0.0, self._thunder_cd - step)

        # Fire any queued thunder claps whose speed-of-sound delay has elapsed
        if self._thunder_queue:
            remaining = []
            for delay, gain in self._thunder_queue:
                delay -= step
                if delay <= 0.0:
                    if self._targets[Env.SEA] > 0.005:
                        self._ensure_thunder()
                        if self._thunder_snds:
                            vol = min(1.0, gain * _vol.effective_sfx())
                            if vol > 0.005:
                                n_th = len(self._thunder_snds)
                                choices = [i for i in range(n_th) if i != self._last_thunder_idx] or [0]
                                pick_idx = random.choice(choices)
                                self._last_thunder_idx = pick_idx
                                snd = self._thunder_snds[pick_idx]
                                C.SetSoundVolume(snd, vol)
                                C.SetSoundPitch(snd, random.uniform(0.92, 1.07))
                                C.PlaySound(snd)
                else:
                    remaining.append((delay, gain))
            self._thunder_queue = remaining

        sfx_master = _vol.effective_sfx()
        for e in Env:
            tgt = self._targets[e]
            cur = self._levels[e]
            if tgt <= 0.001 and cur <= 0.001:
                if self._playing[e] and e in self._snd:
                    C.StopMusicStream(self._snd[e])
                    self._playing[e] = False
                self._levels[e] = 0.0
                continue
            self._ensure_env(e)
            snd = self._snd.get(e)
            if snd is None:
                continue
            speed = 2.2 if tgt > cur else 3.2
            cur += (tgt - cur) * (1.0 - math.exp(-step * speed))
            self._levels[e] = cur
            eff = cur * sfx_master
            if eff <= 0.002:
                if self._playing[e]:
                    C.StopMusicStream(snd)
                    self._playing[e] = False
                continue
            C.SetMusicVolume(snd, min(1.0, eff))
            if not self._playing[e] or not C.IsMusicStreamPlaying(snd):
                C.PlayMusicStream(snd)
                self._playing[e] = True
            C.UpdateMusicStream(snd)                    # refill the looping stream every frame

    def unload(self) -> None:
        for e, snd in list(self._snd.items()):
            if self._playing.get(e):
                C.StopMusicStream(snd)
            C.UnloadMusicStream(snd)
        for snd in self._thunder_snds:
            C.StopSound(snd)
            C.UnloadSound(snd)
        self._snd.clear()
        self._thunder_snds.clear()
        self._keep.clear()
        self._loaded.clear()
        self._thunder_loaded = False
        self._thunder_queue.clear()
        self._last_strike_id = None
        for e in Env:
            self._levels[e] = 0.0
            self._targets[e] = 0.0
            self._playing[e] = False


# Keep both names exported cleanly
RainAmbience = EnvAmbience
env_ambience = EnvAmbience()
rain_audio = env_ambience
