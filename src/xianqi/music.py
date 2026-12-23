"""Menu and battle background music with smooth fades, LUFS-balanced gains, and ducking."""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Optional

import pyray as pr

from . import volume

MUSIC_DIR = Path(__file__).resolve().parents[2] / "assets" / "music"
# Per-track loudness-compensated base volumes (calibrated from EBU R128 LUFS measurements:
# menu tracks target -18.0 LUFS; combat tracks target -17.5 LUFS to sit cleanly under SFX).
TRACK_VOL: dict[str, float] = {
    "menu": 0.33,      # original menu_bgm (-8.4 LUFS)
    "menu2": 0.40,     # Thophia (-10.0 LUFS)
    "menu3": 0.52,     # Lily tree feat. Cassie Wei (-12.3 LUFS)
    "combat": 0.44,    # Lady Ethereal (-10.4 LUFS)
    "combat2": 0.76,   # original combat_bgm (-15.1 LUFS)
    "combat3": 0.48,   # original combat2_bgm (-11.1 LUFS)
}
GROUP_VOL: dict[str, float] = {"menu": 0.40, "combat": 0.48}    # fallback for any unlisted track
FADE_IN: dict[str, float] = {"menu": 1.8, "combat": 2.5}        # seconds to fade in
FADE_OUT: dict[str, float] = {"menu": 1.0, "combat": 1.6}       # seconds to fade out
DUCK_LEVEL = 0.45                                               # volume multiplier in sub-menus & pause/quit overlays
DUCK_SPEED = 4.0                                                # exponential easing rate
EXTS = (".ogg", ".mp3", ".wav", ".flac")


def _group_of(name: str) -> str:
    return "combat" if name.startswith("combat") else "menu"


class Bgm:
    def __init__(self) -> None:
        self.streams: dict[str, object] = {}
        self.groups: dict[str, list[str]] = {"menu": [], "combat": []}
        self.level: dict[str, float] = {}
        self.playing: dict[str, bool] = {}
        self.target: Optional[str] = None      # loaded track key (e.g. "menu", "combat2") or None
        self.duck_goal: float = 1.0
        self.duck: float = 1.0
        self.ready: bool = False
        self._active_group: Optional[str] = None
        self._last_pick: dict[str, Optional[str]] = {"menu": None, "combat": None}

    @property
    def master(self) -> float:
        return volume.state.music

    @master.setter
    def master(self, value: float) -> None:
        volume.set_music(value)

    def _load(self) -> None:
        if not pr.is_audio_device_ready():
            return
        self.ready = True
        # bigger stream buffers: a frame hitch (loading an arena, entering a duel) no longer
        # starves the music stream, which replays a stale chunk and crackles
        from .render.rain_audio import STREAM_BUFFER_FRAMES
        pr.set_audio_stream_buffer_size_default(STREAM_BUFFER_FRAMES)
        if not MUSIC_DIR.is_dir():
            return
        by_stem: dict[str, Path] = {}
        for ext in EXTS:
            for p in sorted(MUSIC_DIR.glob(f"*_bgm{ext}")):
                stem = p.stem[:-4]  # strip "_bgm"
                if stem not in by_stem:
                    by_stem[stem] = p
        for name, p in sorted(by_stem.items()):
            grp = _group_of(name)
            if grp not in self.groups:
                continue
            m = pr.load_music_stream(str(p))
            if pr.is_music_valid(m):
                try:
                    m.looping = (grp != "menu")
                except Exception:
                    pass
                self.streams[name] = m
                self.groups[grp].append(name)
                self.level[name] = 0.0
                self.playing[name] = False
        # If there is only a single menu track, fall back to looping it
        if len(self.groups["menu"]) == 1:
            only = self.groups["menu"][0]
            try:
                self.streams[only].looping = True
            except Exception:
                pass

    def _pick(self, group: str) -> Optional[str]:
        pool = self.groups.get(group, [])
        if not pool:
            return None
        last = self._last_pick.get(group)
        choices = [t for t in pool if t != last] if len(pool) > 1 else pool
        pick = random.choice(choices)
        self._last_pick[group] = pick
        return pick

    def play(self, name: Optional[str], ducked: bool = False) -> None:
        """Fade smoothly to a track group ('menu', 'combat'), specific track key, or None (silence)."""
        if not self.ready:
            self._load()
        if name in self.groups:
            if self._active_group != name or self.target not in self.groups[name]:
                self._active_group = name
                self.target = self._pick(name)
        else:
            self._active_group = None
            self.target = name if name in self.streams else None
        self.duck_goal = DUCK_LEVEL if ducked else 1.0

    def update(self, dt: Optional[float] = None) -> None:
        if not self.ready:
            self._load()
            if not self.ready:
                return
        raw_dt = pr.get_frame_time() if dt is None else dt
        step = max(0.0, min(float(raw_dt), 0.1))
        self.duck += (self.duck_goal - self.duck) * (1.0 - math.exp(-step * DUCK_SPEED))
        master = volume.effective_music()
        for name, m in self.streams.items():
            grp = _group_of(name)
            goal = 1.0 if self.target == name else 0.0
            cur = self.level[name]
            if cur < goal:
                cur = min(goal, cur + step / max(0.05, FADE_IN.get(grp, 1.5)))
            elif cur > goal:
                cur = max(goal, cur - step / max(0.05, FADE_OUT.get(grp, 1.0)))
            self.level[name] = cur
            if cur > 0.0:
                just_started = not self.playing[name]
                if just_started:
                    pr.play_music_stream(m)
                    self.playing[name] = True
                base_vol = TRACK_VOL.get(name, GROUP_VOL[grp])
                pr.set_music_volume(m, cur * base_vol * self.duck * master)
                pr.update_music_stream(m)
                # Menu tracks do not loop the same song: advance smoothly to another menu track when finished
                if (not just_started and self._active_group == "menu" and grp == "menu" and self.target == name
                        and len(self.groups["menu"]) > 1):
                    length = pr.get_music_time_length(m)
                    played = pr.get_music_time_played(m)
                    ended = (not pr.is_music_stream_playing(m)) or (length > 1.0 and played >= length - 0.12)
                    if ended:
                        pr.stop_music_stream(m)
                        self.playing[name] = False
                        self.level[name] = 0.0
                        nxt = self._pick("menu")
                        if nxt is not None and nxt in self.streams:
                            self.target = nxt
                            self.level[nxt] = 0.0
                            try:
                                pr.seek_music_stream(self.streams[nxt], 0.0)
                            except Exception:
                                pass
            elif self.playing[name]:
                pr.stop_music_stream(m)
                self.playing[name] = False

    def unload(self) -> None:
        for name, m in list(self.streams.items()):
            if self.playing.get(name):
                pr.stop_music_stream(m)
            pr.unload_music_stream(m)
        self.streams.clear()
        self.groups = {"menu": [], "combat": []}
        self.level.clear()
        self.playing.clear()
        self.target = None
        self._active_group = None
        self._last_pick = {"menu": None, "combat": None}
        self.ready = False


bgm = Bgm()
