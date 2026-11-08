"""
Procedural weapon-clash "clang" (Combat Physics Spec §5: audio clang on clash).

No audio assets yet, so the clang is synthesised once at startup: a few inharmonic
partials with fast exponential decay (bell-like metal hit). Safe no-op when the
audio device is unavailable.
"""

from __future__ import annotations

import math
import random

from raylib import rl as C
from raylib import ffi

SAMPLE_RATE = 44100


class ClashSound:
    def __init__(self) -> None:
        self.ok = bool(C.IsAudioDeviceReady())
        self._sounds = []
        if not self.ok:
            return
        for variant in range(3):
            self._sounds.append(self._make(1.0 + 0.06 * variant))

    def _make(self, pitch: float):
        n = int(SAMPLE_RATE * 0.55)
        data = ffi.new("short[]", n)
        partials = [(820 * pitch, 1.0, 9.0), (1347 * pitch, 0.6, 12.0), (2210 * pitch, 0.45, 16.0),
                    (3480 * pitch, 0.3, 22.0), (5120 * pitch, 0.2, 30.0)]
        for i in range(n):
            t = i / SAMPLE_RATE
            s = sum(a * math.exp(-d * t) * math.sin(2 * math.pi * f * t) for f, a, d in partials)
            s += (random.random() - 0.5) * 0.8 * math.exp(-140 * t)    # initial impact noise
            data[i] = int(max(-1.0, min(1.0, s * 0.35)) * 32767)
        wave = ffi.new("Wave *")
        wave.frameCount = n
        wave.sampleRate = SAMPLE_RATE
        wave.sampleSize = 16
        wave.channels = 1
        wave.data = data
        snd = C.LoadSoundFromWave(wave[0])
        return snd

    def clang(self) -> None:
        if self.ok and self._sounds:
            snd = random.choice(self._sounds)
            C.SetSoundPitch(snd, random.uniform(0.92, 1.08))
            C.PlaySound(snd)

    def unload(self) -> None:
        for s in self._sounds:
            C.UnloadSound(s)
        self._sounds.clear()
