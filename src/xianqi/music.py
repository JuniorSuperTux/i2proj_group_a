"""Menu and battle background music with smooth fades, LUFS-balanced gains, ducking,
per-battlefield combat pools, Spotify-style perceptual shuffle, and metadata/cover extraction."""
from __future__ import annotations

import base64
import math
import random
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pyray as pr

from . import volume

MUSIC_DIR = Path(__file__).resolve().parents[2] / "assets" / "music"
BATTLEFIELDS: tuple[str, ...] = ("sea", "sky", "lava")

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

DEFAULT_TITLE_PLACEHOLDER = "UNTITLED BATTLE THEME"
DEFAULT_ARTIST_PLACEHOLDER = "XIANQI: CHAOS OST"


@dataclass(frozen=True)
class TrackMetadata:
    """Extracted audio track metadata with graceful fallback fields when tags are absent."""

    key: str
    path: Path
    title: Optional[str] = None
    artist: Optional[str] = None
    cover_bytes: Optional[bytes] = None
    battlefield: Optional[str] = None

    @property
    def has_metadata(self) -> bool:
        return bool(self.title or self.artist)

    @property
    def display_title(self) -> str:
        return (self.title or "").strip() or DEFAULT_TITLE_PLACEHOLDER

    @property
    def display_artist(self) -> str:
        return (self.artist or "").strip() or DEFAULT_ARTIST_PLACEHOLDER

    @property
    def shuffle_group(self) -> str:
        """Grouping key for Spotify-style spacing (artist when known, otherwise track key)."""
        a = (self.artist or "").strip().lower()
        return a if a else self.key


# ---------------------------------------------------------------------------
# Pure-Python Audio Metadata & Cover Art Extractor (OGG / FLAC / MP3 / WAV)
# ---------------------------------------------------------------------------
def _parse_flac_picture_block(blob: bytes) -> Optional[bytes]:
    """Decode a standard FLAC METADATA_BLOCK_PICTURE binary block into raw PNG/JPEG bytes."""
    if len(blob) < 32:
        return None
    try:
        pos = 4  # skip picture type (uint32 BE)
        mime_len = struct.unpack_from(">I", blob, pos)[0]
        pos += 4 + mime_len
        if pos + 4 > len(blob):
            return None
        desc_len = struct.unpack_from(">I", blob, pos)[0]
        pos += 4 + desc_len + 16  # skip width, height, depth, indexed colors
        if pos + 4 > len(blob):
            return None
        data_len = struct.unpack_from(">I", blob, pos)[0]
        pos += 4
        if data_len <= 0 or pos + data_len > len(blob):
            return None
        return blob[pos:pos + data_len]
    except (struct.error, ValueError):
        return None


def _parse_vorbis_comment_payload(payload: bytes) -> tuple[Optional[str], Optional[str], Optional[bytes]]:
    title = None
    artist = None
    cover = None
    try:
        if len(payload) < 8:
            return None, None, None
        pos = 0
        vlen = struct.unpack_from("<I", payload, pos)[0]
        pos += 4 + vlen
        if pos + 4 > len(payload):
            return None, None, None
        count = struct.unpack_from("<I", payload, pos)[0]
        pos += 4
        for _ in range(min(count, 256)):
            if pos + 4 > len(payload):
                break
            clen = struct.unpack_from("<I", payload, pos)[0]
            pos += 4
            if pos + clen > len(payload):
                break
            entry = payload[pos:pos + clen]
            pos += clen
            eq = entry.find(b"=")
            if eq <= 0:
                continue
            k = entry[:eq].decode("ascii", "ignore").upper()
            v = entry[eq + 1:]
            if k == "TITLE" and title is None:
                title = v.decode("utf-8", "replace").strip() or None
            elif k in ("ARTIST", "ALBUMARTIST") and artist is None:
                artist = v.decode("utf-8", "replace").strip() or None
            elif k == "METADATA_BLOCK_PICTURE" and cover is None:
                try:
                    raw_pic = base64.b64decode(v)
                    cover = _parse_flac_picture_block(raw_pic)
                except Exception:
                    pass
    except (struct.error, ValueError):
        pass
    return title, artist, cover


def _extract_ogg_metadata(path: Path) -> tuple[Optional[str], Optional[str], Optional[bytes]]:
    """Reassemble the Vorbis comment packet across Ogg pages (handles multi-page embedded cover art)."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(2 * 1024 * 1024)
    except OSError:
        return None, None, None

    pos = 0
    n = len(data)
    packets: list[bytes] = []
    cur_packet = bytearray()
    while pos + 27 <= n and len(packets) < 3:
        if data[pos:pos + 4] != b"OggS":
            nxt = data.find(b"OggS", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        seg_count = data[pos + 26]
        hdr_end = pos + 27 + seg_count
        if hdr_end > n:
            break
        seg_table = data[pos + 27:hdr_end]
        body_pos = hdr_end
        for seg_len in seg_table:
            if body_pos + seg_len > n:
                body_pos = n
                break
            cur_packet.extend(data[body_pos:body_pos + seg_len])
            body_pos += seg_len
            if seg_len < 255:
                packets.append(bytes(cur_packet))
                cur_packet.clear()
                if len(packets) >= 3:
                    break
        pos = body_pos

    for pkt in packets:
        if pkt.startswith(b"\x03vorbis"):
            return _parse_vorbis_comment_payload(pkt[7:])
        if pkt.startswith(b"OpusTags"):
            return _parse_vorbis_comment_payload(pkt[8:])
    return None, None, None


def _extract_flac_metadata(path: Path) -> tuple[Optional[str], Optional[str], Optional[bytes]]:
    title = None
    artist = None
    cover = None
    try:
        with open(path, "rb") as fh:
            if fh.read(4) != b"fLaC":
                return None, None, None
            while True:
                hdr = fh.read(4)
                if len(hdr) < 4:
                    break
                is_last = bool(hdr[0] & 0x80)
                btype = hdr[0] & 0x7F
                blen = (hdr[1] << 16) | (hdr[2] << 8) | hdr[3]
                if blen > 4 * 1024 * 1024:
                    break
                body = fh.read(blen)
                if len(body) < blen:
                    break
                if btype == 4:
                    t, a, c = _parse_vorbis_comment_payload(body)
                    title = title or t
                    artist = artist or a
                    cover = cover or c
                elif btype == 6 and cover is None:
                    cover = _parse_flac_picture_block(body)
                if is_last:
                    break
    except OSError:
        pass
    return title, artist, cover


def _decode_id3_text(raw: bytes) -> Optional[str]:
    if not raw:
        return None
    enc = raw[0]
    body = raw[1:]
    try:
        if enc == 0:
            s = body.decode("latin-1", "replace")
        elif enc == 1:
            s = body.decode("utf-16", "replace")
        elif enc == 2:
            s = body.decode("utf-16-be", "replace")
        elif enc == 3:
            s = body.decode("utf-8", "replace")
        else:
            s = raw.decode("utf-8", "replace")
        s = s.split("\x00", 1)[0].strip()
        return s or None
    except Exception:
        return None


def _decode_id3_apic(raw: bytes) -> Optional[bytes]:
    if len(raw) < 6:
        return None
    enc = raw[0]
    pos = 1
    mime_end = raw.find(b"\x00", pos)
    if mime_end < 0:
        return None
    pos = mime_end + 1  # past mime null
    pos += 1            # skip picture type byte
    if pos >= len(raw):
        return None
    if enc in (1, 2):
        # UTF-16 null terminator (0x00 0x00)
        while pos + 1 < len(raw):
            if raw[pos] == 0 and raw[pos + 1] == 0:
                pos += 2
                break
            pos += 2
    else:
        desc_end = raw.find(b"\x00", pos)
        if desc_end < 0:
            return None
        pos = desc_end + 1
    if pos >= len(raw):
        return None
    return raw[pos:]


def _extract_mp3_metadata(path: Path) -> tuple[Optional[str], Optional[str], Optional[bytes]]:
    title = None
    artist = None
    cover = None
    try:
        with open(path, "rb") as fh:
            hdr = fh.read(10)
            if len(hdr) < 10 or hdr[:3] != b"ID3":
                return None, None, None
            ver = hdr[3]
            tag_size = ((hdr[6] & 0x7F) << 21) | ((hdr[7] & 0x7F) << 14) | ((hdr[8] & 0x7F) << 7) | (hdr[9] & 0x7F)
            tag = fh.read(min(tag_size, 4 * 1024 * 1024))
    except OSError:
        return None, None, None

    pos = 0
    n = len(tag)
    if ver == 2:
        while pos + 6 <= n:
            fid = tag[pos:pos + 3].decode("latin-1", "ignore")
            fsize = (tag[pos + 3] << 16) | (tag[pos + 4] << 8) | tag[pos + 5]
            pos += 6
            if not fid.strip("\x00") or fsize <= 0 or pos + fsize > n:
                break
            body = tag[pos:pos + fsize]
            pos += fsize
            if fid == "TT2" and title is None:
                title = _decode_id3_text(body)
            elif fid == "TP1" and artist is None:
                artist = _decode_id3_text(body)
            elif fid == "PIC" and cover is None and len(body) > 6:
                enc = body[0]
                p = 5  # 1 enc + 3 image format + 1 pic type
                end = body.find(b"\x00\x00" if enc in (1, 2) else b"\x00", p)
                if end >= 0:
                    cover = body[end + (2 if enc in (1, 2) else 1):]
    else:
        while pos + 10 <= n:
            fid = tag[pos:pos + 4].decode("latin-1", "ignore")
            if not fid.strip("\x00"):
                break
            if ver == 4:
                fsize = ((tag[pos + 4] & 0x7F) << 21) | ((tag[pos + 5] & 0x7F) << 14) | ((tag[pos + 6] & 0x7F) << 7) | (tag[pos + 7] & 0x7F)
            else:
                fsize = struct.unpack_from(">I", tag, pos + 4)[0]
            pos += 10
            if fsize <= 0 or pos + fsize > n:
                break
            body = tag[pos:pos + fsize]
            pos += fsize
            if fid == "TIT2" and title is None:
                title = _decode_id3_text(body)
            elif fid in ("TPE1", "TPE2") and artist is None:
                artist = _decode_id3_text(body)
            elif fid == "APIC" and cover is None:
                cover = _decode_id3_apic(body)
    return title, artist, cover


def _extract_wav_metadata(path: Path) -> tuple[Optional[str], Optional[str], Optional[bytes]]:
    title = None
    artist = None
    try:
        with open(path, "rb") as fh:
            hdr = fh.read(12)
            if len(hdr) < 12 or hdr[:4] != b"RIFF" or hdr[8:12] != b"WAVE":
                return None, None, None
            while True:
                ch = fh.read(8)
                if len(ch) < 8:
                    break
                cid = ch[:4]
                csz = struct.unpack("<I", ch[4:8])[0]
                if cid == b"LIST" and csz >= 4 and csz <= 512 * 1024:
                    body = fh.read(csz)
                    if body[:4] == b"INFO":
                        p = 4
                        while p + 8 <= len(body):
                            sub_id = body[p:p + 4]
                            sub_sz = struct.unpack_from("<I", body, p + 4)[0]
                            p += 8
                            val = body[p:p + sub_sz].rstrip(b"\x00").decode("utf-8", "replace").strip()
                            if sub_id == b"INAM" and val and title is None:
                                title = val
                            elif sub_id == b"IART" and val and artist is None:
                                artist = val
                            p += sub_sz + (sub_sz & 1)
                else:
                    fh.seek(csz + (csz & 1), 1)
    except OSError:
        pass
    return title, artist, None


def read_track_metadata(path: Path, key: str = "", battlefield: Optional[str] = None) -> TrackMetadata:
    """Read title, artist, and embedded cover art from an OGG, FLAC, MP3, or WAV track."""
    ext = path.suffix.lower()
    if ext == ".ogg":
        title, artist, cover = _extract_ogg_metadata(path)
    elif ext == ".flac":
        title, artist, cover = _extract_flac_metadata(path)
    elif ext == ".mp3":
        title, artist, cover = _extract_mp3_metadata(path)
    elif ext == ".wav":
        title, artist, cover = _extract_wav_metadata(path)
    else:
        title, artist, cover = None, None, None
    return TrackMetadata(
        key=key or path.stem,
        path=path,
        title=title,
        artist=artist,
        cover_bytes=cover,
        battlefield=battlefield,
    )


# ---------------------------------------------------------------------------
# Spotify-Style Perceptual "Balanced Random" Shuffler
# ---------------------------------------------------------------------------
class PerceptualShuffler:
    """Spotify-inspired balanced shuffle that feels genuinely random to human listeners:

    1. Groups tracks by artist (or track identity when artist tags are missing).
    2. Places each group's tracks at evenly spaced positions across [0, 1] with a
       random phase offset and bounded jitter so tracks by the same artist never clump.
    3. Deals every track in the pool exactly once per cycle (zero starving tracks).
    4. Enforces an anti-repeat guard across cycle boundaries so the first track of a
       new cycle never repeats the previous track (or same artist when avoidable).
    """

    def __init__(self, rng: Optional[random.Random] = None) -> None:
        self._rng = rng or random.Random()
        self._queue: list[str] = []
        self._pool_sig: tuple[str, ...] = ()
        self._history: list[str] = []

    def _build_cycle(self, pool: list[str], groups: dict[str, str]) -> list[str]:
        if len(pool) <= 1:
            return list(pool)

        by_group: dict[str, list[str]] = {}
        for k in pool:
            by_group.setdefault(groups.get(k, k), []).append(k)

        placed: list[tuple[float, str]] = []
        for tracks in by_group.values():
            items = list(tracks)
            self._rng.shuffle(items)
            cnt = len(items)
            # Random starting offset + evenly spaced intervals + bounded jitter (±15% of interval)
            step = 1.0 / cnt
            offset = self._rng.uniform(0.0, step)
            jitter = step * 0.15
            for idx, k in enumerate(items):
                pos = (offset + idx * step + self._rng.uniform(-jitter, jitter)) % 1.0
                placed.append((pos, k))

        placed.sort(key=lambda item: item[0])
        order = [k for _pos, k in placed]

        # Anti-repeat boundary guard against recently played tracks & immediate artist repeat
        if self._history and len(order) > 1:
            last_track = self._history[-1]
            last_group = groups.get(last_track, last_track)
            recent_window = set(self._history[-max(1, min(len(pool) - 1, len(pool) // 2)):])
            # Prefer a first pick that isn't the immediately previous track or artist
            if order[0] == last_track or (groups.get(order[0], order[0]) == last_group and len(by_group) > 1):
                for j in range(1, len(order)):
                    cand = order[j]
                    if cand != last_track and (len(by_group) <= 1 or groups.get(cand, cand) != last_group):
                        if cand not in recent_window or j == len(order) - 1:
                            order[0], order[j] = order[j], order[0]
                            break
                else:
                    for j in range(1, len(order)):
                        if order[j] != last_track:
                            order[0], order[j] = order[j], order[0]
                            break
        return order

    def next(self, pool: list[str], groups: Optional[dict[str, str]] = None) -> Optional[str]:
        if not pool:
            return None
        sig = tuple(sorted(pool))
        gmap = groups or {}
        if sig != self._pool_sig:
            self._pool_sig = sig
            self._queue = []
        if not self._queue:
            self._queue = self._build_cycle(list(pool), gmap)
        pick = self._queue.pop(0)
        self._history.append(pick)
        if len(self._history) > max(8, len(pool) * 2):
            self._history = self._history[-max(8, len(pool) * 2):]
        return pick

    def reset(self) -> None:
        self._queue.clear()
        self._pool_sig = ()
        self._history.clear()


# ---------------------------------------------------------------------------
# Track Discovery (Menu + Shared Combat + Per-Battlefield Combat Infrastructure)
# ---------------------------------------------------------------------------
def _group_of(name: str) -> str:
    return "combat" if name.startswith("combat") else "menu"


def _normalize_env(env) -> Optional[str]:
    if env is None:
        return None
    val = env.value if hasattr(env, "value") else str(env)
    val = val.strip().lower()
    return val if val in BATTLEFIELDS else None


def discover_music_files(music_dir: Path = MUSIC_DIR) -> list[tuple[str, Path, str, Optional[str]]]:
    """Discover all menu, shared combat, and per-battlefield combat music files.

    Returns sorted tuples of `(track_key, path, group, battlefield)`.
    Supported layouts:
      - Flat legacy/shared: `menu*_bgm.<ext>`, `combat*_bgm.<ext>`
      - Flat per-battlefield: `combat_sea*_bgm.<ext>`, `combat_sky*_bgm.<ext>`, `combat_lava*_bgm.<ext>`
      - Subfolders (recommended for future track packs):
          `assets/music/menu/*.<ext>`
          `assets/music/combat/*.<ext>` (shared across all battlefields)
          `assets/music/combat/sea/*.<ext>`, `combat/sky/*.<ext>`, `combat/lava/*.<ext>`
    """
    if not music_dir.is_dir():
        return []

    found: dict[str, tuple[Path, str, Optional[str]]] = {}

    def _register(key: str, path: Path, grp: str, bf: Optional[str]) -> None:
        if key not in found:
            found[key] = (path, grp, bf)

    # 1. Flat files matching *_bgm.<ext> in assets/music/
    for ext in EXTS:
        for p in sorted(music_dir.glob(f"*_bgm{ext}")):
            stem = p.stem[:-4]  # strip "_bgm"
            low = stem.lower()
            bf: Optional[str] = None
            if low.startswith("combat"):
                grp = "combat"
                for cand_bf in BATTLEFIELDS:
                    if low.startswith(f"combat_{cand_bf}") or low.startswith(f"combat-{cand_bf}"):
                        bf = cand_bf
                        break
            elif low.startswith("menu"):
                grp = "menu"
            else:
                continue
            _register(stem, p, grp, bf)

    # 2. Subfolder layout: assets/music/menu/*, assets/music/combat/*, assets/music/combat/{sea,sky,lava}/*
    menu_sub = music_dir / "menu"
    if menu_sub.is_dir():
        for ext in EXTS:
            for p in sorted(menu_sub.glob(f"*{ext}")):
                _register(f"menu/{p.stem}", p, "menu", None)

    combat_sub = music_dir / "combat"
    if combat_sub.is_dir():
        for ext in EXTS:
            for p in sorted(combat_sub.glob(f"*{ext}")):
                _register(f"combat/{p.stem}", p, "combat", None)
        for bf in BATTLEFIELDS:
            bf_dir = combat_sub / bf
            if bf_dir.is_dir():
                for ext in EXTS:
                    for p in sorted(bf_dir.glob(f"*{ext}")):
                        _register(f"combat/{bf}/{p.stem}", p, "combat", bf)

    return [(k, v[0], v[1], v[2]) for k, v in sorted(found.items())]


class Bgm:
    def __init__(self) -> None:
        self.streams: dict[str, object] = {}
        self.metadata: dict[str, TrackMetadata] = {}
        self.groups: dict[str, list[str]] = {"menu": [], "combat": []}
        self.combat_by_env: dict[str, list[str]] = {bf: [] for bf in BATTLEFIELDS}
        self.level: dict[str, float] = {}
        self.playing: dict[str, bool] = {}
        self.target: Optional[str] = None      # loaded track key (e.g. "menu", "combat2") or None
        self.duck_goal: float = 1.0
        self.duck: float = 1.0
        self.ready: bool = False
        self._active_group: Optional[str] = None
        self._active_env: Optional[str] = None
        self._shufflers: dict[str, PerceptualShuffler] = {}

    def _shuffler(self, pool_id: str) -> PerceptualShuffler:
        sh = self._shufflers.get(pool_id)
        if sh is None:
            sh = PerceptualShuffler()
            self._shufflers[pool_id] = sh
        return sh

    def _load(self) -> None:
        if not pr.is_audio_device_ready():
            return
        self.ready = True
        # bigger stream buffers: a frame hitch (loading an arena, entering a duel) no longer
        # starves the music stream, which replays a stale chunk and crackles
        from .render.rain_audio import STREAM_BUFFER_FRAMES
        pr.set_audio_stream_buffer_size_default(STREAM_BUFFER_FRAMES)
        for name, p, grp, bf in discover_music_files(MUSIC_DIR):
            if grp not in self.groups:
                continue
            m = pr.load_music_stream(str(p))
            if pr.is_music_valid(m):
                try:
                    m.looping = (grp != "menu")
                except Exception:
                    pass
                self.streams[name] = m
                self.metadata[name] = read_track_metadata(p, key=name, battlefield=bf)
                if grp == "combat" and bf in self.combat_by_env:
                    self.combat_by_env[bf].append(name)
                else:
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

    def _pool_for(self, group: str, env: Optional[str] = None) -> tuple[str, list[str]]:
        if group == "combat" and env in self.combat_by_env and self.combat_by_env[env]:
            return f"combat:{env}", self.combat_by_env[env]
        return group, self.groups.get(group, [])

    def _pick(self, group: str, env: Optional[str] = None) -> Optional[str]:
        pool_id, pool = self._pool_for(group, env)
        if not pool:
            return None
        gmap = {k: (self.metadata[k].shuffle_group if k in self.metadata else k) for k in pool}
        return self._shuffler(pool_id).next(pool, gmap)

    def current_metadata(self) -> Optional[TrackMetadata]:
        """Return metadata for the currently targeted/playing track (or None if silent)."""
        if self.target is None:
            return None
        return self.metadata.get(self.target)

    def play(self, name: Optional[str], ducked: bool = False, env=None) -> None:
        """Fade smoothly to a track group ('menu', 'combat'), specific track key, or None (silence)."""
        if not self.ready:
            self._load()
        env_key = _normalize_env(env)
        if name in self.groups:
            _pool_id, pool = self._pool_for(name, env_key)
            need_pick = (
                self._active_group != name
                or (name == "combat" and self._active_env != env_key)
                or self.target not in pool
            )
            if need_pick:
                self._active_group = name
                self._active_env = env_key if name == "combat" else None
                self.target = self._pick(name, env_key)
        else:
            self._active_group = None
            self._active_env = None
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
                # Menu tracks do not loop the same song: advance smoothly via perceptual shuffle when finished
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
        self.metadata.clear()
        self.groups = {"menu": [], "combat": []}
        self.combat_by_env = {bf: [] for bf in BATTLEFIELDS}
        self.level.clear()
        self.playing.clear()
        self.target = None
        self._active_group = None
        self._active_env = None
        self._shufflers.clear()
        self.ready = False


bgm = Bgm()
