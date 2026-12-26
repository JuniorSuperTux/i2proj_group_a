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
from raylib import ffi
from raylib import rl as C

from . import config, volume

MUSIC_DIR = Path(config.ASSET_DIR) / "music"
BATTLEFIELDS: tuple[str, ...] = ("sea", "sky", "lava")

# Per-track loudness-compensated base volumes (calibrated from EBU R128 LUFS measurements:
# menu tracks target -18.0 LUFS; combat & boss tracks target -17.5 LUFS to sit cleanly under SFX).
TRACK_VOL: dict[str, float] = {
    # Menu (-18.0 LUFS target)
    "menu/merry_christmas_mr_lawrence": 0.72,  # -15.1 LUFS
    "menu/thophia": 0.40,                      # -10.0 LUFS
    "menu/wasureji_no_kotonoha": 0.45,         # -11.1 LUFS
    "menu/lily_tree": 0.52,                    # -12.3 LUFS
    "menu/maboroshi": 0.52,                    # -12.3 LUFS
    # Sea combat & General boss (-17.5 LUFS target)
    "boss/sea/boss_smile_at_my_cursed_dream": 0.44,  # -10.3 LUFS
    "combat/sea/evoking_memories": 0.46,             # -10.8 LUFS
    "combat/sea/first_class_mage": 0.49,          # -11.3 LUFS
    "combat/sea/hero_of_the_south": 0.54,         # -12.2 LUFS
    "combat/sea/raging_impulse": 0.58,            # -12.7 LUFS
    "combat/sea/ready_your_weapon": 0.65,         # -13.8 LUFS
    "combat/sea/operation_start": 0.57,           # -12.6 LUFS
    # Sky combat & General boss (-17.5 LUFS target)
    "boss/sky/boss_credens_justitiam": 0.43,      # -10.1 LUFS
    "combat/sky/discover_the_abyss": 0.41,        #  -9.7 LUFS
    "combat/sky/gallantry_and_recapitulation": 0.65,  # -13.7 LUFS
    "combat/sky/relinquish": 0.52,                # -11.9 LUFS
    "combat/sky/swings_and_roundabouts": 1.00,    # -18.2 LUFS (capped at 1.0)
    "combat/sky/to_the_abyss": 0.55,              # -12.3 LUFS
    # Lava combat & General boss (-17.5 LUFS target)
    "boss/lava/boss_nux_walpurgis": 0.53,         # -12.0 LUFS
    "combat/lava/city_crisis": 0.48,              # -11.1 LUFS
    "combat/lava/numquam_vincar": 0.40,           #  -9.6 LUFS
    "combat/lava/surgam_identidem": 0.45,         # -10.6 LUFS
    "combat/lava/symposium_magarum": 0.49,        # -11.3 LUFS
    "combat/lava/venari_strigas": 0.42,           #  -9.9 LUFS
}
GROUP_VOL: dict[str, float] = {"menu": 0.40, "combat": 0.48, "boss": 0.48}  # fallback for any unlisted track
FADE_IN: dict[str, float] = {"menu": 1.8, "combat": 2.5, "boss": 2.0}       # seconds to fade in
FADE_OUT: dict[str, float] = {"menu": 1.0, "combat": 1.6, "boss": 1.6}      # seconds to fade out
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
# Track Discovery (Menu + Shared/Per-Battlefield Combat + General Boss Pools)
# ---------------------------------------------------------------------------
def _group_of(name: str) -> str:
    if name.startswith("boss"):
        return "boss"
    return "combat" if name.startswith("combat") else "menu"


def _is_boss_stem(stem: str) -> bool:
    """Return True if a filename stem marks a General-only boss battle track."""
    low = stem.strip().lower()
    return (
        low == "boss"
        or low.startswith("boss_")
        or low.startswith("boss-")
        or low.startswith("boss ")
        or low.startswith("bossbattle")
    )


def _normalize_env(env) -> Optional[str]:
    if env is None:
        return None
    val = env.value if hasattr(env, "value") else str(env)
    val = val.strip().lower()
    return val if val in BATTLEFIELDS else None


def discover_music_files(music_dir: Path = MUSIC_DIR) -> list[tuple[str, Path, str, Optional[str]]]:
    """Discover all menu, combat, and General-only boss battle music files.

    Returns sorted tuples of `(track_key, path, group, battlefield)` where `group` is
    one of `"menu"`, `"combat"`, or `"boss"`.
    Supported layouts:
      - Flat legacy/shared: `menu*_bgm.<ext>`, `combat*_bgm.<ext>`, `boss*_bgm.<ext>`
      - Flat per-battlefield: `combat_<bf>*_bgm.<ext>`, `boss_<bf>*_bgm.<ext>`, `combat_<bf>_boss*_bgm.<ext>`
      - Subfolders (recommended):
          `assets/music/menu/*.<ext>`
          `assets/music/combat/*.<ext>` (shared across all battlefields)
          `assets/music/combat/<bf>/*.<ext>` (`boss_*` stems route exclusively to `"boss"`)
          `assets/music/combat/boss/*.<ext>`, `assets/music/combat/<bf>/boss/*.<ext>`
          `assets/music/boss/*.<ext>`, `assets/music/boss/<bf>/*.<ext>`
          `assets/music/<bf>/*.<ext>` (shorthand alias for `combat/<bf>`)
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
            if _is_boss_stem(low):
                grp = "boss"
                for cand_bf in BATTLEFIELDS:
                    if (
                        f"_{cand_bf}" in low
                        or f"-{cand_bf}" in low
                        or low.startswith(f"boss_{cand_bf}")
                        or low.startswith(f"boss-{cand_bf}")
                    ):
                        bf = cand_bf
                        break
            elif low.startswith("combat"):
                grp = "combat"
                rest = low[len("combat"):].lstrip("_- ")
                for cand_bf in BATTLEFIELDS:
                    if low.startswith(f"combat_{cand_bf}") or low.startswith(f"combat-{cand_bf}"):
                        bf = cand_bf
                        rest = low[len("combat_") + len(cand_bf):].lstrip("_- ")
                        break
                if _is_boss_stem(rest):
                    grp = "boss"
            elif low.startswith("menu"):
                grp = "menu"
            else:
                continue
            _register(stem, p, grp, bf)

    # 2. Subfolder layout: menu/, combat/, combat/{sea,sky,lava}/, boss/
    menu_sub = music_dir / "menu"
    if menu_sub.is_dir():
        for ext in EXTS:
            for p in sorted(menu_sub.glob(f"*{ext}")):
                _register(f"menu/{p.stem}", p, "menu", None)

    def _scan_combat_dir(directory: Path, bf: Optional[str], force_boss: bool = False) -> None:
        if not directory.is_dir():
            return
        for ext in EXTS:
            for p in sorted(directory.glob(f"*{ext}")):
                is_boss = force_boss or _is_boss_stem(p.stem)
                grp = "boss" if is_boss else "combat"
                key = f"{grp}/{bf}/{p.stem}" if bf else f"{grp}/{p.stem}"
                _register(key, p, grp, bf)

    combat_sub = music_dir / "combat"
    if combat_sub.is_dir():
        _scan_combat_dir(combat_sub, None, force_boss=False)
        _scan_combat_dir(combat_sub / "boss", None, force_boss=True)
        for bf in BATTLEFIELDS:
            _scan_combat_dir(combat_sub / bf, bf, force_boss=False)
            _scan_combat_dir(combat_sub / bf / "boss", bf, force_boss=True)

    boss_sub = music_dir / "boss"
    if boss_sub.is_dir():
        _scan_combat_dir(boss_sub, None, force_boss=True)
        for bf in BATTLEFIELDS:
            _scan_combat_dir(boss_sub / bf, bf, force_boss=True)

    # Shorthand battlefield folders directly under assets/music/{sea,sky,lava}/
    for bf in BATTLEFIELDS:
        _scan_combat_dir(music_dir / bf, bf, force_boss=False)

    return [(k, v[0], v[1], v[2]) for k, v in sorted(found.items())]


def collect_metadata_chars(music_dir: Path = MUSIC_DIR) -> str:
    """Return unique non-ASCII characters present in discovered track titles/artists for CJK font preloading."""
    chars: set[str] = set()
    for key, path, _grp, bf in discover_music_files(music_dir):
        meta = read_track_metadata(path, key=key, battlefield=bf)
        for field in (meta.title, meta.artist):
            if field:
                for ch in field:
                    if ord(ch) > 127:
                        chars.add(ch)
    return "".join(sorted(chars))


class Bgm:
    def __init__(self) -> None:
        self.streams: dict[str, object] = {}
        self.metadata: dict[str, TrackMetadata] = {}
        self.groups: dict[str, list[str]] = {"menu": [], "combat": [], "boss": []}
        self.combat_by_env: dict[str, list[str]] = {bf: [] for bf in BATTLEFIELDS}
        self.boss_by_env: dict[str, list[str]] = {bf: [] for bf in BATTLEFIELDS}
        self.track_group: dict[str, str] = {}
        self.level: dict[str, float] = {}
        self.playing: dict[str, bool] = {}
        self.target: Optional[str] = None      # loaded track key (e.g. "menu/thophia", "boss/lava/boss_nux_walpurgis")
        self.duck_goal: float = 1.0
        self.duck: float = 1.0
        self.ready: bool = False
        self._active_group: Optional[str] = None
        self._active_env: Optional[str] = None
        self._shufflers: dict[str, PerceptualShuffler] = {}
        self._mem_bufs: list[tuple[bytes, object]] = []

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
            m = C.LoadMusicStream(config.raylib_path(str(p)))
            if not pr.is_music_valid(m):
                try:
                    raw = p.read_bytes()
                    if raw:
                        buf = ffi.from_buffer("unsigned char[]", raw)
                        ext = (p.suffix.lower() or ".ogg").encode("ascii")
                        m = C.LoadMusicStreamFromMemory(ext, buf, len(raw))
                        if pr.is_music_valid(m):
                            self._mem_bufs.append((raw, buf))
                except OSError:
                    pass
            if pr.is_music_valid(m):
                try:
                    m.looping = (grp != "menu")
                except Exception:
                    pass
                self.streams[name] = m
                self.metadata[name] = read_track_metadata(p, key=name, battlefield=bf)
                self.track_group[name] = grp
                if grp == "combat" and bf in self.combat_by_env:
                    self.combat_by_env[bf].append(name)
                elif grp == "boss" and bf in self.boss_by_env:
                    self.boss_by_env[bf].append(name)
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

    def _all_boss_tracks(self) -> list[str]:
        out: list[str] = []
        for bf in BATTLEFIELDS:
            out.extend(self.boss_by_env.get(bf, ()))
        out.extend(self.groups.get("boss", ()))
        return out

    def _pool_for(self, group: str, env: Optional[str] = None) -> tuple[str, list[str]]:
        if group == "boss":
            if env in self.boss_by_env and self.boss_by_env[env]:
                return f"boss:{env}", self.boss_by_env[env]
            if self.groups.get("boss"):
                return "boss", self.groups["boss"]
            # Any battle including a General MUST play a boss theme even on battlefields without
            # a dedicated boss track yet (e.g. Sea): pull from the full cross-battlefield boss pool.
            all_boss = self._all_boss_tracks()
            if all_boss:
                return "boss:all", all_boss
            return self._pool_for("combat", env)
        if group == "combat" and env in self.combat_by_env and self.combat_by_env[env]:
            return f"combat:{env}", self.combat_by_env[env]
        return group, self.groups.get(group, [])

    def _pick(self, group: str, env: Optional[str] = None) -> Optional[str]:
        pool_id, pool = self._pool_for(group, env)
        if not pool:
            return None
        gmap = {k: (self.metadata[k].shuffle_group if k in self.metadata else k) for k in pool}
        return self._shuffler(pool_id).next(pool, gmap)

    def pick_track(self, group: str, env=None, boss: bool = False) -> str:
        """Authoritatively pick a track key for a duel (used by HostLink to sync battle BGM across peers).

        Works both when audio streams are loaded and in headless environments before `_load()`.
        """
        env_key = _normalize_env(env)
        eff_group = "boss" if (group == "combat" and boss) else group
        if self.ready and self.streams:
            return self._pick(eff_group, env_key) or ""
        # Headless / pre-load fallback: discover files on disk and pick via the same PerceptualShuffler
        entries = discover_music_files(MUSIC_DIR)
        by_grp: dict[str, list[str]] = {"menu": [], "combat": [], "boss": []}
        c_env: dict[str, list[str]] = {bf: [] for bf in BATTLEFIELDS}
        b_env: dict[str, list[str]] = {bf: [] for bf in BATTLEFIELDS}
        meta_g: dict[str, str] = {}
        for k, path, grp, bf in entries:
            if grp not in by_grp:
                continue
            if grp == "combat" and bf in c_env:
                c_env[bf].append(k)
            elif grp == "boss" and bf in b_env:
                b_env[bf].append(k)
            else:
                by_grp[grp].append(k)
            meta_g[k] = read_track_metadata(path, key=k, battlefield=bf).shuffle_group
        pool_id: str
        pool: list[str]
        if eff_group == "boss":
            if env_key in b_env and b_env[env_key]:
                pool_id, pool = f"boss:{env_key}", b_env[env_key]
            elif by_grp["boss"]:
                pool_id, pool = "boss", by_grp["boss"]
            else:
                all_b = [k for bf in BATTLEFIELDS for k in b_env[bf]]
                if all_b:
                    pool_id, pool = "boss:all", all_b
                elif env_key in c_env and c_env[env_key]:
                    pool_id, pool = f"combat:{env_key}", c_env[env_key]
                else:
                    pool_id, pool = "combat", by_grp["combat"]
        elif eff_group == "combat" and env_key in c_env and c_env[env_key]:
            pool_id, pool = f"combat:{env_key}", c_env[env_key]
        else:
            pool_id, pool = eff_group, by_grp.get(eff_group, [])
        if not pool:
            return ""
        return self._shuffler(pool_id).next(pool, meta_g) or ""

    def current_metadata(self) -> Optional[TrackMetadata]:
        """Return metadata for the currently targeted/playing track (or None if silent)."""
        if self.target is None:
            return None
        return self.metadata.get(self.target)

    def play(
        self,
        name: Optional[str],
        ducked: bool = False,
        env=None,
        boss: bool = False,
        track: Optional[str] = None,
    ) -> None:
        """Fade smoothly to a track group ('menu', 'combat', 'boss'), specific track key, or None (silence).

        Pass `boss=True` with `name='combat'` (or `name='boss'`) during duels involving a General
        to select exclusively from the General boss-battle pool.
        Pass `track` (from networked DUEL_START) to lock playback to the host-selected track key so
        every player in the lobby hears the exact same battle song from beat 0.
        """
        if not self.ready:
            self._load()
        env_key = _normalize_env(env)
        eff_group = "boss" if (name == "combat" and boss) else name
        prev_target = self.target
        if track and track in self.streams:
            if self.target != track or self._active_group != eff_group or self._active_env != env_key:
                self._active_group = eff_group if eff_group in self.groups else None
                self._active_env = env_key if eff_group in ("combat", "boss") else None
                self.target = track
        elif eff_group in self.groups:
            _pool_id, pool = self._pool_for(eff_group, env_key)
            need_pick = (
                self._active_group != eff_group
                or (eff_group in ("combat", "boss") and self._active_env != env_key)
                or self.target not in pool
            )
            if need_pick:
                self._active_group = eff_group
                self._active_env = env_key if eff_group in ("combat", "boss") else None
                self.target = self._pick(eff_group, env_key)
        else:
            self._active_group = None
            self._active_env = None
            self.target = name if name in self.streams else None

        # When entering a new combat/boss track (synced or solo), reset to beat 0 so peers stay in phase
        if (
            self.target is not None
            and self.target != prev_target
            and eff_group in ("combat", "boss")
            and self.target in self.streams
        ):
            m = self.streams[self.target]
            try:
                if self.playing.get(self.target):
                    pr.stop_music_stream(m)
                    self.playing[self.target] = False
                pr.seek_music_stream(m, 0.0)
            except Exception:
                pass
            self.level[self.target] = 0.0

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
            grp = self.track_group.get(name, _group_of(name))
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
        self._mem_bufs.clear()
        self.metadata.clear()
        self.groups = {"menu": [], "combat": [], "boss": []}
        self.combat_by_env = {bf: [] for bf in BATTLEFIELDS}
        self.boss_by_env = {bf: [] for bf in BATTLEFIELDS}
        self.track_group.clear()
        self.level.clear()
        self.playing.clear()
        self.target = None
        self._active_group = None
        self._active_env = None
        self._shufflers.clear()
        self.ready = False


bgm = Bgm()
