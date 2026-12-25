"""Build the Dragon ultimate's flame breath sounds (synthesised, plus the CC0 fire crackle
already in assets/sounds/lava_sizzle.wav).

  dragon_breath_start_0N.wav  the ignition: a sharp intake, a deep growl and a flame burst
  dragon_breath_loop_0N.wav   the sustained roar. LOOP_PERIOD s apart, neighbouring takes overlap
                              by LOOP_FADE s of equal-power crossfade, so any take follows any other
  dragon_breath_end_0N.wav    the flame dying away

Run:  .venv/Scripts/python tools/audio/make_breath_sfx.py  [out_dir]
"""

from __future__ import annotations

import os
import sys
import wave

import numpy as np

from make_kit_sfx import ROOT, SR, finish, write_wav

LOOP_PERIOD = 2.4         # s between takes (engine.DRAGON_BREATH_LOOP)
LOOP_FADE = 0.25          # s of crossfade at each end


def band(n: int, rng, lo: float, hi: float, tilt: float) -> np.ndarray:
    """Noise between lo and hi Hz falling off as 1/f^tilt, unit RMS."""
    f = np.fft.rfftfreq(n, 1.0 / SR)
    g = np.maximum(f, 20.0) ** -tilt / np.sqrt(1.0 + (lo / np.maximum(f, 1.0)) ** 6) / np.sqrt(1.0 + (f / hi) ** 6)
    y = np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) * g, n)
    return y / np.sqrt(np.mean(y * y))


def flutter(n: int, rng, hz: float, depth: float) -> np.ndarray:
    """Slow random gain around 1: the flame's turbulence."""
    return np.clip(1.0 + depth * band(n, rng, 0.2, hz, 0.0), 0.15, 2.2)


def crackle(n: int, rng) -> np.ndarray:
    with wave.open(os.path.join(ROOT, "assets", "sounds", "lava_sizzle.wav"), "rb") as w:
        sr, ch = w.getframerate(), w.getnchannels()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, ch).mean(1) / 32768.0
    a = np.interp(np.arange(0, len(a) - 1, sr / SR), np.arange(len(a)), a)
    k = int(0.15 * len(a))
    a = a[k:-k]                                               # the evenly loud middle
    out, fade, i = np.zeros(n + len(a)), int(0.08 * SR), 0
    env = np.minimum(1.0, np.minimum(np.arange(len(a)), np.arange(len(a))[::-1]) / fade)
    while i < n:
        out[i:i + len(a)] += a * env
        i += len(a) - fade
    out = np.roll(out[:n], int(rng.integers(n)))
    return out / np.sqrt(np.mean(out * out))


def fire(n: int, rng) -> np.ndarray:
    body = band(n, rng, 70, 520, 0.6) * flutter(n, rng, 9.0, 0.32)
    mid = band(n, rng, 380, 1900, 0.5) * flutter(n, rng, 16.0, 0.42)
    air = band(n, rng, 2200, 7500, 0.3) * flutter(n, rng, 22.0, 0.35)
    return 1.0 * body + 0.62 * mid + 0.16 * air + 0.20 * crackle(n, rng)


def growl(n: int, rng, f0: float, f1: float) -> np.ndarray:
    """A deep throat: a rough pulse train through three broad vowel resonances."""
    f = np.linspace(f0, f1, n) * (1.0 + 0.05 * band(n, rng, 1.0, 24.0, 0.0))
    ph = np.cumsum(f) / SR
    y = (2.0 * (ph % 1.0) - 1.0) + 0.7 * (2.0 * ((ph * 0.5) % 1.0) - 1.0)
    F = np.fft.rfftfreq(n, 1.0 / SR)
    g = sum(a / (1.0 + ((F - c) / w) ** 2) for c, w, a in ((150, 90, 1.0), (420, 130, 0.7), (950, 260, 0.28)))
    y = np.fft.irfft(np.fft.rfft(y) * g, n) * flutter(n, rng, 28.0, 0.3)
    return y / np.sqrt(np.mean(y * y))


def start(v: int) -> np.ndarray:
    rng = np.random.default_rng(100 + v)
    n = int(1.5 * SR)
    t = np.arange(n) / SR
    burst = np.where(t < 0.10, (t / 0.10) ** 2, np.exp(-(t - 0.10) / 0.42))
    y = 1.25 * fire(n, rng) * burst
    y += 0.95 * growl(n, rng, 74 + 4 * v, 46 + 2 * v) * np.minimum(1.0, t / 0.05) * np.exp(-t / 0.55)
    y += 1.5 * np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t / 0.09)) / SR) * np.minimum(1.0, t / 0.02) * np.exp(-t / 0.22)
    return finish(np.tanh(0.55 * y), peak=0.92, fade_in=0.004, fade_out=0.25)


def loop(v: int) -> np.ndarray:
    rng = np.random.default_rng(200 + v)
    n, k = int((LOOP_PERIOD + LOOP_FADE) * SR), int(LOOP_FADE * SR)
    y = fire(n, rng) + 0.42 * growl(n, rng, 52, 52)
    y = np.tanh(0.5 * y)
    y *= 0.21 / np.sqrt(np.mean(y * y))                       # every take equally loud
    r = np.sin(np.linspace(0, np.pi / 2, k))
    y[:k] *= r
    y[-k:] *= r[::-1]
    return y


def end(v: int) -> np.ndarray:
    rng = np.random.default_rng(300 + v)
    n = int(0.95 * SR)
    t = np.arange(n) / SR
    y = fire(n, rng) * np.exp(-t / 0.24) + 0.35 * band(n, rng, 900, 5200, 0.4) * np.exp(-t / 0.36)
    return finish(np.tanh(0.5 * y), peak=0.62, fade_in=0.004, fade_out=0.3)


def main(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for name, fn, count in (("start", start, 2), ("loop", loop, 3), ("end", end, 2)):
        for v in range(count):
            y = fn(v)
            p = os.path.join(out_dir, f"dragon_breath_{name}_{v + 1:02d}.wav")
            write_wav(p, y)
            print(f"wrote {os.path.basename(p)}  {len(y) / SR:.2f}s  peak {np.max(np.abs(y)):.2f}  rms {np.sqrt(np.mean(y * y)):.3f}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "assets", "sounds"))
