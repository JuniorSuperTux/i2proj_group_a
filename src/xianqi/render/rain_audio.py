"""Procedural AAA environment ambience & thunder audio for all 3 battlefields (Sea, Lava, Sky).

- SEA  : Velvety steady storm rainfall (pure smooth rainfall + ocean air swell, zero harsh droplet
         plinks) + multi-variant crack-and-roll thunder synced with backdrop lightning strikes.
- LAVA : Deep volcanic magma river churn + viscous molten lava bubbling + warm thermal hiss.
- SKY  : Sweeping high-altitude celestial wind gusts breathing smoothly above the cloud sea.

Vectorized with NumPy (~10 ms cold synthesis instead of ~600+ ms pure Python) and optionally
pre-synthesized on CombatPreloader's background worker pool so first-entry audio startup
never stalls the main render thread.
"""

from __future__ import annotations

import glob
import io
import math
import os
import random
import threading
import wave as _wave
from typing import Optional

import numpy as np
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


def _samples_to_int16_bytes(samples) -> bytes:
    arr = np.asarray(samples, dtype=np.float32)
    peak = max(1e-5, float(np.max(np.abs(arr)))) if arr.size else 1.0
    gain = min(1.0, 0.88 / peak)
    pcm16 = np.clip(arr * gain, -1.0, 1.0)
    return (pcm16 * 32767.0).astype("<i2").tobytes()


def _make_sound(samples):
    arr = np.asarray(samples, dtype=np.float32)
    n = int(arr.size)
    raw = _samples_to_int16_bytes(arr)
    buf = ffi.new("unsigned char[]", raw)
    wave = ffi.new("Wave *")
    wave.frameCount = n
    wave.sampleRate = SAMPLE_RATE
    wave.sampleSize = 16
    wave.channels = 1
    wave.data = ffi.cast("void *", buf)
    return C.LoadSoundFromWave(wave[0]), buf


def _encode_loop_wav(samples, sample_rate: int = SAMPLE_RATE) -> bytes:
    raw = _samples_to_int16_bytes(samples)
    bio = io.BytesIO()
    with _wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(raw)
    return bio.getvalue()


def _load_loop_music_from_wav(data: bytes):
    buf = ffi.new("unsigned char[]", data)            # the stream reads from this: keep it alive
    C.SetAudioStreamBufferSizeDefault(STREAM_BUFFER_FRAMES)
    music = C.LoadMusicStreamFromMemory(b".wav", buf, len(data))
    music.looping = True
    return music, buf


def _make_loop_music(samples, sample_rate: int = SAMPLE_RATE):
    """A seamlessly looping music stream of the samples (an in-memory 16-bit WAV)."""
    return _load_loop_music_from_wav(_encode_loop_wav(samples, sample_rate=sample_rate))


def _crossfade_loop(raw, n: int, xfade: int) -> np.ndarray:
    """Equal-power overlap crossfade across the loop seam for 100% click-free seamless looping."""
    arr = np.asarray(raw, dtype=np.float32)
    out = arr[:n].copy()
    if xfade > 0:
        u = np.arange(xfade, dtype=np.float32) * (math.pi * 0.5 / float(xfade))
        out[:xfade] = arr[:xfade] * np.sin(u) + arr[n:n + xfade] * np.cos(u)
    return out


def _fft_onepole_lp(spec: np.ndarray, freqs: np.ndarray, fc: float) -> np.ndarray:
    """Exact steady-state 1-pole low-pass transfer response in frequency domain (periodic, zero seam)."""
    return spec / (1.0 + 1j * (freqs / max(fc, 1.0)))


def _fft_onepole_hp(spec: np.ndarray, freqs: np.ndarray, fc: float) -> np.ndarray:
    """Exact steady-state 1-pole high-pass transfer response in frequency domain."""
    r = 1j * (freqs / max(fc, 1.0))
    return spec * (r / (1.0 + r))


def _synth_rain_loop(seed: int = 404) -> np.ndarray:
    """High-fidelity 44.1 kHz realistic outdoor storm rainfall: full-spectrum steady rain sheet,
    silky high-frequency drizzle mist, gentle ocean air bed, and dense acoustic micro-droplet
    surface patter (broadband micro-splashes, zero tonal pings)."""
    sr = RAIN_SAMPLE_RATE
    n = int(sr * RAIN_LOOP_SEC)
    rng = np.random.default_rng(seed)

    # Periodic FFT filtering guarantees 100% seamless loop wrap with zero seam discontinuity
    w = rng.uniform(-1.0, 1.0, size=n).astype(np.float32)
    W = np.fft.rfft(w)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr).astype(np.float64)

    # Pink-shaped noise (~1/sqrt(f), DC zeroed) matching Paul Kellet's warm slope
    pink_gain = np.where(freqs > 18.0, np.sqrt(18.0 / np.maximum(freqs, 18.0)), 0.0)
    P = W * pink_gain

    # Layer 1: Warm steady rainfall mid-body (240 Hz .. 1.65 kHz)
    lp_body = np.fft.irfft(_fft_onepole_lp(_fft_onepole_hp(P, freqs, 240.0), freqs, 1650.0), n=n).astype(np.float32)
    # Layer 2: Crisp realistic outdoor rainfall sheet (1.45 kHz .. 6.8 kHz)
    lp_sheet = np.fft.irfft(_fft_onepole_lp(_fft_onepole_hp(W, freqs, 1450.0), freqs, 6800.0), n=n).astype(np.float32)
    # Layer 3: Airy high-frequency drizzle mist & surface sizzle (5.4 kHz .. 13.2 kHz)
    lp_mist = np.fft.irfft(_fft_onepole_lp(_fft_onepole_hp(W, freqs, 5400.0), freqs, 13200.0), n=n).astype(np.float32)
    # Layer 4: Distant dark ocean swell underneath (2-pole <= 220 Hz)
    h_surf = 1.0 / (1.0 + 1j * (freqs / 220.0))
    lp_surf2 = np.fft.irfft(P * (h_surf * h_surf), n=n).astype(np.float32)

    # Subtle natural storm-gust breathing (exact integer cycles over loop period)
    ph = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False, dtype=np.float32)
    sheet_mod = 0.92 + 0.08 * np.sin(ph + 0.3) + 0.04 * np.sin(2.0 * ph + 1.7)
    surf_mod = 0.84 + 0.16 * np.sin(ph + 1.5)
    out = (
        lp_body * 0.62
        + lp_sheet * (0.25 * sheet_mod)
        + lp_mist * (0.11 * sheet_mod)
        + lp_surf2 * (0.32 * surf_mod)
    ).astype(np.float32)

    # Layer 5: Dense acoustic micro-droplet patter (vectorized short broadband impulses wrapped modulo n)
    n_drops = 950
    starts = rng.integers(0, n, size=n_drops)
    durs_s = np.maximum(12, (sr * rng.uniform(0.002, 0.0065, size=n_drops)).astype(np.int32))
    amps = rng.uniform(0.025, 0.095, size=n_drops).astype(np.float32)
    max_d = int(np.max(durs_s))
    k_grid = np.arange(max_d, dtype=np.float32)
    # Pre-shape a shared fast-attack/exponential-decay normalized burst envelope table
    imp_noise = rng.uniform(-1.0, 1.0, size=(n_drops, max_d)).astype(np.float32)
    # Crisp 1-tap high-pass difference + gentle 3-tap smoothing per burst
    hp_d = imp_noise.copy()
    hp_d[:, 1:] -= 0.62 * imp_noise[:, :-1]
    u = k_grid[None, :] / np.maximum(durs_s[:, None] - 1, 1)
    valid = k_grid[None, :] < durs_s[:, None]
    env = np.where(valid, np.sin(math.pi * np.minimum(1.0, u * 4.5)) * np.exp(-u * 4.2), 0.0).astype(np.float32)
    bursts = hp_d * env * amps[:, None]
    idx = (starts[:, None] + np.arange(max_d, dtype=np.int64)[None, :]) % n
    np.add.at(out, idx[valid], bursts[valid])
    return out


def _synth_lava_loop(seed: int = 505) -> np.ndarray:
    """Volcanic molten magma ambience: deep churning liquid lava flow, viscous bubbles & radiant hiss."""
    sr = SAMPLE_RATE
    n = int(sr * LOOP_SEC)
    rng = np.random.default_rng(seed)

    w = rng.uniform(-1.0, 1.0, size=n).astype(np.float32)
    W = np.fft.rfft(w)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr).astype(np.float64)

    h_deep = 1.0 / (1.0 + 1j * (freqs / 115.0))
    lp_deep2 = np.fft.irfft(W * (h_deep * h_deep), n=n).astype(np.float32)
    h_churn = 1.0 / (1.0 + 1j * (freqs / 360.0))
    lp_churn2 = np.fft.irfft(W * (h_churn * h_churn), n=n).astype(np.float32)
    lp_hiss = np.fft.irfft(_fft_onepole_lp(_fft_onepole_hp(W, freqs, 950.0), freqs, 2600.0), n=n).astype(np.float32)

    ph = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False, dtype=np.float32)
    surge = 0.76 + 0.24 * np.sin(ph + 0.6)
    churn_mod = 0.68 + 0.32 * np.sin(2.0 * ph + 2.1)
    out = (lp_deep2 * (1.45 * surge) + lp_churn2 * (0.55 * churn_mod) + lp_hiss * 0.075).astype(np.float32)

    # Thick viscous molten lava bubbles rising & popping (vectorized per bubble, modulo wrapped)
    for _ in range(42):
        start = int(rng.integers(0, n))
        f0 = float(rng.uniform(75.0, 165.0))
        f1 = f0 * float(rng.uniform(1.65, 2.55))
        dur_s = min(int(sr * float(rng.uniform(0.065, 0.165))), n)
        amp = float(rng.uniform(0.14, 0.34))
        u = np.linspace(0.0, 1.0, dur_s, dtype=np.float32)
        f_inst = f0 + (f1 - f0) * (u ** 1.7)
        b_ph = np.cumsum((2.0 * math.pi / sr) * f_inst)
        env = (np.maximum(0.0, np.sin(math.pi * u)) ** 1.3) * np.exp(-u * 1.6)
        pop = rng.uniform(-0.18, 0.18, size=dur_s).astype(np.float32) * np.exp(-((u - 0.78) / 0.08) ** 2)
        sig = (np.sin(b_ph) * 0.85 + np.sin(b_ph * 1.98) * 0.20 + pop) * env * amp
        idx = (start + np.arange(dur_s, dtype=np.int64)) % n
        out[idx] += sig.astype(np.float32)
    return out


def _synth_wind_loop(seed: int = 606) -> np.ndarray:
    """High-altitude celestial wind ambience: two organically sweeping resonant mountain wind currents."""
    sr = SAMPLE_RATE
    n = int(sr * LOOP_SEC)
    rng = np.random.default_rng(seed)

    w = rng.uniform(-1.0, 1.0, size=n).astype(np.float32)
    W = np.fft.rfft(w)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr).astype(np.float64)
    pink_gain = np.where(freqs > 18.0, np.sqrt(18.0 / np.maximum(freqs, 18.0)), 0.0)
    P = W * pink_gain

    # Resonant bandpass helper in frequency domain
    def _res_bp(fc: float, bw: float) -> np.ndarray:
        df = (freqs - fc) / max(bw, 10.0)
        h = 1.0 / (1.0 + df * df)
        return np.fft.irfft(P * h, n=n).astype(np.float32)

    # Crossfade between 3 pitched bands per wind stream to recreate smooth organic sweeping gusts
    ph = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False, dtype=np.float32)
    s1_pos = 0.5 + 0.5 * np.sin(ph)
    w1_lo, w1_mid, w1_hi = _res_bp(215.0, 58.0), _res_bp(305.0, 72.0), _res_bp(415.0, 88.0)
    b1 = (
        w1_lo * np.clip(1.0 - s1_pos * 2.0, 0.0, 1.0)
        + w1_mid * (1.0 - np.abs(s1_pos * 2.0 - 1.0))
        + w1_hi * np.clip(s1_pos * 2.0 - 1.0, 0.0, 1.0)
    )
    g1 = 0.65 + 0.35 * np.sin(ph + 0.4)

    s2_pos = 0.5 + 0.5 * np.sin(ph + 2.3)
    w2_lo, w2_mid, w2_hi = _res_bp(520.0, 115.0), _res_bp(690.0, 140.0), _res_bp(880.0, 170.0)
    b2 = (
        w2_lo * np.clip(1.0 - s2_pos * 2.0, 0.0, 1.0)
        + w2_mid * (1.0 - np.abs(s2_pos * 2.0 - 1.0))
        + w2_hi * np.clip(s2_pos * 2.0 - 1.0, 0.0, 1.0)
    )
    g2 = 0.52 + 0.48 * np.sin(ph + 2.6)

    lp_air = np.fft.irfft(_fft_onepole_lp(P, freqs, 1200.0), n=n).astype(np.float32)
    return (b1 * (0.78 * g1) + b2 * (0.36 * g2) + lp_air * 0.18).astype(np.float32)


def _synth_thunder(seed: int = 707) -> np.ndarray:
    """Cinematic storm thunder: distant lightning crack transient + deep echoing ocean rumble."""
    sr = SAMPLE_RATE
    n = int(sr * THUNDER_SEC)
    rng = np.random.default_rng(seed)

    t = np.arange(n, dtype=np.float32) / float(sr)
    u = np.arange(n, dtype=np.float32) / float(n)
    w = rng.uniform(-1.0, 1.0, size=n).astype(np.float32)
    W = np.fft.rfft(w)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr).astype(np.float64)

    crack_lp = np.fft.irfft(_fft_onepole_lp(W, freqs, 1650.0), n=n).astype(np.float32)
    crack_env = (1.0 - np.exp(-t * 85.0)) * np.exp(-t * 9.5)
    crack = crack_lp * crack_env * 0.72

    # Blend higher-cutoff initial boom into deep low-frequency tail to match decaying cutoff sweep
    h_hi = 1.0 / (1.0 + 1j * (freqs / 280.0))
    h_lo = 1.0 / (1.0 + 1j * (freqs / 95.0))
    rumble_hi = np.fft.irfft(W * (h_hi * h_hi), n=n).astype(np.float32)
    rumble_lo = np.fft.irfft(W * (h_lo * h_lo), n=n).astype(np.float32)
    sweep = np.exp(-t * 1.35)
    lp2 = rumble_lo * (1.0 - sweep) + rumble_hi * sweep

    roll_rate = float(rng.uniform(7.5, 11.5))
    roll_ph = float(rng.uniform(0.0, math.tau))
    rumble_env = (1.0 - np.exp(-t * 8.0)) * np.exp(-t * 0.92)
    echo_swell = (
        0.62
        + 0.24 * np.sin(t * roll_rate + roll_ph + np.sin(t * 2.6) * 1.5)
        + 0.18 * np.exp(-((t - 0.75) / 0.26) ** 2)
        + 0.14 * np.exp(-((t - 1.55) / 0.38) ** 2)
    )
    tail_fade = 1.0 - np.maximum(0.0, (u - 0.86) / 0.14)
    return ((crack + lp2 * 1.45 * rumble_env * echo_swell) * tail_fade).astype(np.float32)


def synthesize_env_wav_cpu(env: Env) -> bytes:
    """Synthesize and encode one environment's looping WAV bytes completely on CPU (thread-safe)."""
    synth = {
        Env.SEA: (_synth_rain_loop, RAIN_SAMPLE_RATE),
        Env.LAVA: (_synth_lava_loop, SAMPLE_RATE),
        Env.SKY: (_synth_wind_loop, SAMPLE_RATE),
    }[env]
    return _encode_loop_wav(synth[0](), sample_rate=synth[1])


class EnvAmbience:
    """Manages smooth crossfaded environment ambience (Sea rain + thunder, Lava magma, Sky wind)."""

    def __init__(self) -> None:
        self._loaded: set[Env] = set()
        self._thunder_loaded: bool = False
        self._snd: dict[Env, object] = {}
        self._prebaked_wav: dict[Env, bytes] = {}
        self._wav_lock = threading.Lock()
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

    def has_env_ready(self, env: Env) -> bool:
        with self._wav_lock:
            return env in self._loaded or env in self._prebaked_wav

    def prewarm_env_cpu(self, env: Env) -> None:
        """Pre-synthesize WAV bytes for `env` on a background worker thread (no Raylib audio calls)."""
        with self._wav_lock:
            if env in self._loaded or env in self._prebaked_wav:
                return
        wav_bytes = synthesize_env_wav_cpu(env)
        with self._wav_lock:
            if env not in self._loaded:
                self._prebaked_wav[env] = wav_bytes

    def _ensure_env(self, env: Env) -> None:
        if env in self._loaded or not C.IsAudioDeviceReady():
            return
        self._loaded.add(env)
        try:
            with self._wav_lock:
                wav_bytes = self._prebaked_wav.pop(env, None)
            if wav_bytes is None:
                wav_bytes = synthesize_env_wav_cpu(env)
            snd, buf = _load_loop_music_from_wav(wav_bytes)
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
                try:
                    with open(path, "rb") as fh:
                        raw = fh.read()
                except OSError:
                    continue
                if not raw:
                    continue
                ext = (os.path.splitext(path)[1].lower() or ".ogg").encode("ascii")
                wav = C.LoadWaveFromMemory(ext, ffi.from_buffer("unsigned char[]", raw), len(raw))
                if wav.frameCount <= 0:
                    C.UnloadWave(wav)
                    continue
                snd = C.LoadSoundFromWave(wav)
                C.UnloadWave(wav)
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
        with self._wav_lock:
            self._prebaked_wav.clear()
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
