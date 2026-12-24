"""Build the Dragon whip-sword and Elephant bow sounds from the template recordings in
tools/audio/templates/ (supplied for this project), retimed to the game's attacks.

  dragon_lash_0N.wav     the three "composite sword heavy slash" takes. Each is shifted so
                         its peak lands LASH_PEAK s after the sound starts: the sound fires
                         when the blade starts to shoot out and the hit window opens
                         ~7 frames (~0.11 s) later.
  dragon_retract_0N.wav  the "composite sword stance" take, leading silence trimmed and
                         time-compressed (pitch kept) to the blade's slow reel-in
                         (data.DRAGON_RETRACT = 1.3 /s, ~0.77 s from full extension).
  bow_draw_0N.wav        the draw/creak section of the long bow take (everything before its
                         release), stretched (pitch kept) to CHARGE_MAX = 0.9 s.
  bow_shot_0N.wav        quick (click) shot: the release of a template, cut so the string
                         snap is at t = 0 - the sound plays the instant the arrow spawns.
  bow_shot_full_0N.wav   fully charged shot: the long take's release, snap at t = 0.

Run:  .venv/Scripts/python tools/audio/make_kit_sfx.py  [out_dir]
"""

from __future__ import annotations

import os
import sys
import wave

import numpy as np

SR = 44100
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATES = os.path.join(ROOT, "tools", "audio", "templates")
LASH_PEAK = 0.11          # s: blade starts extending -> hit window (game timing)
RETRACT_SEC = 0.80        # s: full reel-in at 1.3 /s plus the lock
DRAW_SEC = 0.92           # s: CHARGE_MAX 0.9 s
RELEASE_PRE = 0.004       # s of lead-in kept before the string snap


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def load(name: str) -> np.ndarray:
    """Decode a template (wav / mp3) to mono float32 at SR with raylib."""
    import raylib as rl
    w = rl.LoadWave(os.path.join(TEMPLATES, name).encode())
    rl.WaveFormat(rl.ffi.addressof(w), SR, 32, 1)
    a = np.frombuffer(rl.ffi.buffer(w.data, w.frameCount * 4), dtype=np.float32).copy()
    rl.UnloadWave(w)
    return a


def envelope(a: np.ndarray, win: float = 0.010) -> np.ndarray:
    n = max(1, int(win * SR))
    return np.sqrt(np.convolve(a * a, np.ones(n) / n, mode="same"))


def onset_before(a: np.ndarray, peak_i: int, frac: float = 0.12) -> int:
    """Last sample before peak_i where the envelope was still below frac * peak."""
    env = envelope(a, 0.003)
    thr = env[peak_i] * frac
    i = peak_i
    while i > 0 and env[i] > thr:
        i -= 1
    return i


def wsola(x: np.ndarray, rate: float, frame: int = 1024, search: int = 256) -> np.ndarray:
    """Time-stretch by 1/rate keeping pitch (waveform-similarity overlap-add).
    rate > 1 shortens, rate < 1 lengthens."""
    hop_out = frame // 4
    hop_in = hop_out * rate
    win = np.hanning(frame)
    n_out = int(len(x) / rate) + frame
    out = np.zeros(n_out + frame)
    norm = np.zeros_like(out)
    xp = np.concatenate([x, np.zeros(frame * 2 + search)])
    pos_in, pos_out = 0.0, 0
    prev = None
    while pos_out + frame < n_out and int(pos_in) + frame + search < len(xp):
        c = int(pos_in)
        if prev is not None:
            best, best_k = -1e9, 0
            seg_ref = prev[hop_out:hop_out + frame // 2]
            for k in range(-search, search + 1, 8):
                s = c + k
                if s < 0:
                    continue
                v = float(np.dot(xp[s:s + frame // 2], seg_ref))
                if v > best:
                    best, best_k = v, k
            c = max(0, c + best_k)
        out[pos_out:pos_out + frame] += xp[c:c + frame] * win
        norm[pos_out:pos_out + frame] += win
        prev = xp[c:c + frame + hop_out]
        pos_in += hop_in
        pos_out += hop_out
    return (out / np.maximum(norm, 1e-3))[:int(len(x) / rate)]


def resample(x: np.ndarray, factor: float) -> np.ndarray:
    """Play `factor` times faster (pitch and speed together) - for small variations."""
    idx = np.arange(0, len(x) - 1, factor)
    return np.interp(idx, np.arange(len(x)), x)


def finish(y, peak=0.89, fade_in=0.002, fade_out=0.03):
    y = np.asarray(y, dtype=np.float64)
    y = y - np.mean(y)
    n = len(y)
    fi, fo = max(1, int(fade_in * SR)), max(1, int(fade_out * SR))
    y[:fi] *= np.linspace(0, 1, fi)
    y[n - fo:] *= np.linspace(1, 0, fo)
    m = np.max(np.abs(y))
    return y * (peak / m) if m > 0 else y


def write_wav(path, y):
    data = (np.clip(y, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def trim_tail(a: np.ndarray, frac: float = 0.01) -> np.ndarray:
    env = envelope(a, 0.02)
    above = np.where(env > env.max() * frac)[0]
    return a[:above[-1] + int(0.02 * SR)] if len(above) else a


# ---------------------------------------------------------------------------
# Dragon (composite / segmented sword)
# ---------------------------------------------------------------------------
def dragon_lash(v: int) -> np.ndarray:
    a = trim_tail(load(f"snd-composite-sword-heavy-slash{v + 1}.mp3"))
    env = envelope(a, 0.02)
    pk = int(np.argmax(env))
    start = int(np.argmax(env > env.max() * 0.03))           # audible onset
    want = int(LASH_PEAK * SR)
    build = a[start:pk]
    if len(build) > want:
        # squeeze the whole build-up (pitch kept) so the peak lands on the hit window
        build = wsola(build, len(build) / want)
    else:
        build = np.concatenate([np.zeros(want - len(build)), build])
    return finish(np.concatenate([build, a[pk:]]), fade_in=0.004)


def dragon_retract(v: int) -> np.ndarray:
    a = load("snd_composite_sword_stance.wav")
    env = envelope(a, 0.02)
    above = np.where(env > env.max() * 0.04)[0]
    a = a[max(0, above[0] - int(0.01 * SR)):above[-1] + int(0.03 * SR)]
    target = RETRACT_SEC * (0.97, 1.0, 1.03)[v]
    return finish(wsola(a, len(a) / (target * SR)), fade_in=0.005)


# ---------------------------------------------------------------------------
# Elephant (bow)
# ---------------------------------------------------------------------------
def _release_at(a: np.ndarray):
    """(onset sample, peak sample) of the release: the loudest transient of the take."""
    env = envelope(a, 0.006)
    pk = int(np.argmax(env))
    return onset_before(a, pk), pk


def bow_draw(v: int) -> np.ndarray:
    a = load("snd-bow-long.mp3")
    on, _ = _release_at(a)
    draw = a[:max(int(0.05 * SR), on - int(0.01 * SR))]
    env = envelope(draw, 0.01)
    draw = draw[int(np.argmax(env > env.max() * 0.03)):]
    y = wsola(draw, len(draw) / (DRAW_SEC * SR))
    if v:
        y = resample(y, (1.0, 0.97, 1.03)[v])
    return finish(y, peak=0.8, fade_in=0.01, fade_out=0.05)


def _shot(name: str, speed: float) -> np.ndarray:
    a = load(name)
    on, _ = _release_at(a)
    y = trim_tail(a[max(0, on - int(RELEASE_PRE * SR)):])
    if speed != 1.0:
        y = resample(y, speed)
    return finish(y, fade_in=0.001)


def bow_shot(v: int) -> np.ndarray:
    return _shot(("snd-bow-fast.mp3", "snd-bow-fast.mp3", "snd-bow-long.mp3")[v], (1.0, 1.05, 1.08)[v])


def bow_shot_full(v: int) -> np.ndarray:
    return _shot(("snd-bow-long.mp3", "snd-bow-long.mp3", "snd-bow-fast.mp3")[v], (1.0, 0.94, 0.90)[v])


# The bow sounds were tried and reverted: the Elephant keeps its original bow_magic_charge /
# crossbow_shot / bow_charged sounds. Only the Dragon's are generated.
SOUNDS = {"dragon_lash": dragon_lash, "dragon_retract": dragon_retract}


def main(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for name, fn in SOUNDS.items():
        for v in range(3):
            y = fn(v)
            p = os.path.join(out_dir, f"{name}_{v + 1:02d}.wav")
            write_wav(p, y)
            pk = int(np.argmax(envelope(y, 0.01))) / SR
            print(f"wrote {os.path.basename(p)}  {len(y) / SR:.2f}s  peak@{pk:.3f}s")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "assets", "sounds"))
