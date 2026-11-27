"""Menu / combat background music with smooth fades and volume ducking."""
from __future__ import annotations

import math
import random
from pathlib import Path

import pyray as pr

MUSIC_DIR = Path(__file__).resolve().parents[2] / "assets" / "music"
TRACKS = {"menu": 0.4, "combat": 0.5, "combat2": 0.5}        # base volume of each track
FADE_IN = {"menu": 2.0, "combat": 3.5, "combat2": 3.5}        # seconds to fade in
FADE_OUT = {"menu": 1.0, "combat": 2.0, "combat2": 2.0}       # seconds to fade out
DUCK_LEVEL = 0.45                             # volume while inside a sub-menu
DUCK_SPEED = 3.0                              # higher = quicker easing
EXTS = (".ogg", ".mp3", ".wav", ".flac")
COMBAT = ("combat", "combat2")             # fight tracks: one is picked at random per fight


class Bgm:
    def __init__(self) -> None:
        self.streams = {}
        self.level = {k: 0.0 for k in TRACKS}
        self.playing = {k: False for k in TRACKS}
        self.target = None      # "menu", "combat" or None (silence)
        self.duck_goal = 1.0
        self.duck = 1.0
        from . import volume as _vol
        self.master = _vol.state.music
        self.ready = False
        self._combat_pick = None

    def _load(self) -> None:
        if not pr.is_audio_device_ready():
            return
        self.ready = True
        for name in TRACKS:
            for ext in EXTS:
                p = MUSIC_DIR / f"{name}_bgm{ext}"
                if p.exists():
                    m = pr.load_music_stream(str(p))
                    try:
                        m.looping = True
                    except Exception:
                        pass
                    self.streams[name] = m
                    break

    def play(self, name, ducked: bool = False) -> None:
        """Fade to this track (None = silence). ducked=True plays it quieter."""
        if name == "combat":                      # pick one fight track once, keep it for the whole fight
            if self._combat_pick is None:
                have = [n for n in COMBAT if any((MUSIC_DIR / f"{n}_bgm{e}").exists() for e in EXTS)]
                self._combat_pick = random.choice(have or ["combat"])
            name = self._combat_pick
        elif name != self._combat_pick:
            self._combat_pick = None              # left the fight: roll again next time
        self.target = name
        self.duck_goal = DUCK_LEVEL if ducked else 1.0

    def update(self, dt=None) -> None:
        if not self.ready:
            self._load()
            if not self.ready:
                return
        dt = pr.get_frame_time() if dt is None else dt
        self.duck += (self.duck_goal - self.duck) * (1.0 - math.exp(-dt * DUCK_SPEED))
        for name, m in self.streams.items():
            goal = 1.0 if self.target == name else 0.0
            cur = self.level[name]
            if cur < goal:
                cur = min(goal, cur + dt / FADE_IN[name])
            elif cur > goal:
                cur = max(goal, cur - dt / FADE_OUT[name])
            self.level[name] = cur
            if cur > 0.0:
                if not self.playing[name]:
                    pr.play_music_stream(m)
                    self.playing[name] = True
                pr.set_music_volume(m, cur * TRACKS[name] * self.duck * self.master)
                pr.update_music_stream(m)
            elif self.playing[name]:
                pr.stop_music_stream(m)
                self.playing[name] = False


bgm = Bgm()