"""Font discovery & loading.

raylib's stb_truetype loader rejects TrueType Collections (.ttc), which is how
Windows ships its CJK fonts, so we extract the first face of a collection into
a standalone TTF buffer in memory before handing it to LoadFontFromMemory.
"""

from __future__ import annotations

import logging
import os
import struct
from dataclasses import dataclass
from typing import Optional

import pyray as rl
from raylib import ffi

from .. import config
from ..game.pieces import ALL_GLYPHS

log = logging.getLogger("xianqi.fonts")

CJK_EXTRA = "楚河漢界將帥兵卒車馬炮包相象仕士俥傌龍立入禁止超越"
UI_EXTRA = "·•—–←→↑↓★◆◇×…“”‘’°‹›"
BARRIER_CJK = "立入禁止"

_WIN = os.environ.get("WINDIR", "C:/Windows")
_FONTS = os.path.join(_WIN, "Fonts")

BODY_CANDIDATES = [
    os.path.join(config.FONT_DIR, "NotoSans-Medium.ttf"),
    os.path.join(config.FONT_DIR, "NotoSans-Regular.ttf"),
    "/usr/share/fonts/noto/NotoSans-Medium.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/TTF/adobe/SourceSansPro-Regular.ttf",
]

# Zen Kaku Gothic New: every English UI text. Press Start 2P stays as the fallback.
UI_CANDIDATES = [
    os.path.join(config.FONT_DIR, "ZenKakuGothicNew-Medium.ttf"),
]
BUTTON_CANDIDATES = [
    os.path.join(config.FONT_DIR, "ZenKakuGothicNew-Bold.ttf"),
]
# Zen Antique: the title, page headings, the round timer and result banners.
DISPLAY_CANDIDATES = [
    os.path.join(config.FONT_DIR, "ZenAntique-Regular.ttf"),
]

PIXEL_CANDIDATES = [
    os.path.join(config.FONT_DIR, "PressStart2P-Regular.ttf"),
    os.path.join(config.FONT_DIR, "PressStart2P.ttf"),
]

CJK_CANDIDATES = [
    os.path.join(config.FONT_DIR, "NotoSerifCJK-Bold.ttc"),
    os.path.join(config.FONT_DIR, "NotoSerifCJK-Bold.otf"),
    os.path.join(config.FONT_DIR, "NotoSerifCJK-Bold.ttf"),
    "/usr/share/fonts/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc",
    os.path.join(_FONTS, "NotoSerifCJK-Bold.ttc"),
]

# Google Noto Sans Mono CJK Bold (face 8 = Noto Sans Mono CJK TC Bold inside NotoSansCJK-Bold.ttc).
MONO_CJK_CANDIDATES: list[tuple[str, int]] = [
    (os.path.join(config.FONT_DIR, "NotoSansMonoCJKtc-Bold.otf"), 0),
    (os.path.join(config.FONT_DIR, "NotoSansMonoCJK-Bold.otf"), 0),
    (os.path.join(config.FONT_DIR, "NotoSansMonoCJK-Bold.ttf"), 0),
    (os.path.join(config.FONT_DIR, "NotoSansCJK-Bold.ttc"), 8),
    ("/usr/share/fonts/noto/NotoSansCJK-Bold.ttc", 8),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 8),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", 8),
    ("/usr/share/fonts/noto/NotoSansCJK-Regular.ttc", 8),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 8),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", 8),
    (os.path.join(_FONTS, "NotoSansCJK-Bold.ttc"), 8),
]

GLYPH_CANDIDATES = CJK_CANDIDATES


def _ttc_to_ttf(data: bytes, index: int = 0) -> bytes:
    if data[:4] != b"ttcf":
        return data
    num = struct.unpack(">I", data[8:12])[0]
    if index >= num:
        index = 0
    off = struct.unpack(">I", data[12 + 4 * index:16 + 4 * index])[0]
    num_tables = struct.unpack(">H", data[off + 4:off + 6])[0]
    header = data[off:off + 12 + 16 * num_tables]
    # Table offsets in a TTC are absolute, so overlaying the face's directory at
    # offset 0 yields a valid single-face font without moving any table data.
    out = bytearray(data)
    out[0:len(header)] = header
    return bytes(out)


def _codepoints(extra: str, latin: bool = True) -> list[int]:
    cps = set()
    if latin:
        cps.update(range(32, 127))
        cps.update(range(160, 256))
    cps.update(ord(c) for c in extra)
    return sorted(cps)


@dataclass
class FontSet:
    title: object
    ui: object
    glyph: object
    cjk: object
    button: object
    _buffers: list
    mono_cjk: object = None
    body: object = None
    heading: object = None

    def unload(self) -> None:
        default_id = rl.get_font_default().texture.id
        seen: set[int] = {default_id}
        for f in (self.title, self.ui, self.glyph, self.cjk, self.button, self.mono_cjk, self.body, self.heading):
            if f is not None and f.texture.id not in seen:
                seen.add(f.texture.id)
                rl.unload_font(f)


def _load(paths, size: int, codepoints: list[int], keep: list, pixel: bool = False) -> Optional[object]:
    cp_arr = ffi.new("int[]", codepoints)
    min_glyphs = min(10, max(1, len(codepoints)))
    for entry in paths:
        if isinstance(entry, tuple):
            path, face_index = entry
        else:
            path, face_index = entry, 0
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                data = _ttc_to_ttf(fh.read(), index=face_index)
        except OSError:
            continue
        buf = ffi.new("unsigned char[]", data)
        font = rl.load_font_from_memory(".ttf", ffi.cast("unsigned char *", buf), len(data), size,
                                        ffi.cast("int *", cp_arr), len(codepoints))
        if font.texture.id == 0 or font.texture.id == rl.get_font_default().texture.id or font.glyphCount < min_glyphs:
            continue
        keep.append(buf)
        if pixel:
            # Pixel font: nearest sampling keeps the blocky edges sharp (21.3).
            rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_POINT)
        else:
            rl.gen_texture_mipmaps(font.texture)
            rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_BILINEAR)
        log.info("loaded font %s (face %d) @%dpx", os.path.basename(path), face_index, size)
        return font
    return None


def _fit_caps(font, cap: float, top: float) -> None:
    """Rescale a loaded font in place so that at draw size S its capitals are `cap * S` tall and start
    `top * S` below the draw position, whatever line height the file declares. The layouts were built
    around pixel fonts whose capitals fill the whole size, so matching them keeps every screen in place.
    Digits also get one common width, so timers and counters do not wobble."""
    n = font.glyphCount
    by_char = {font.glyphs[i].value: i for i in range(n)}
    h = by_char[ord("H")]
    height, offset = float(font.glyphs[h].image.height), font.glyphs[h].offsetY
    base = max(1, round(height / cap))
    shift = round(top * base) - offset
    for i in range(n):
        font.glyphs[i].offsetY += shift
    digits = [by_char[c] for c in range(ord("0"), ord("9") + 1) if c in by_char]
    widest = max((font.glyphs[i].advanceX for i in digits), default=0)
    for i in digits:
        font.glyphs[i].offsetX += (widest - font.glyphs[i].advanceX) // 2
        font.glyphs[i].advanceX = widest
    font.baseSize = base


def _load_fitted(paths, size: int, keep: list, cap: float, top: float) -> Optional[object]:
    font = _load(paths, size, list(range(32, 127)), keep)
    if font is not None:
        rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_TRILINEAR)
        _fit_caps(font, cap, top)
    return font


def load_fonts(extra_ui_text: str = "") -> FontSet:
    keep: list = []
    default = rl.get_font_default()
    latin_cps = _codepoints(UI_EXTRA, latin=True)

    # UI: Zen Kaku Gothic New for all English text, a heavier cut for the big buttons
    ui_cps = list(range(32, 127))
    ui = _load_fitted(UI_CANDIDATES, 128, keep, cap=0.88, top=0.0)
    ui_pixel = ui is None
    if ui is None:
        ui = _load(PIXEL_CANDIDATES, 64, ui_cps, keep, pixel=True) or default
    button = _load_fitted(BUTTON_CANDIDATES, 128, keep, cap=0.80, top=0.08) or default

    # Display: Zen Antique for the title, headings, the round timer and result banners
    title = _load_fitted(DISPLAY_CANDIDATES, 192, keep, cap=0.80, top=0.06) or default
    heading = ui

    # Body: Noto Sans Medium STRICTLY for popup (?) tooltips
    body = _load(BODY_CANDIDATES, 48, latin_cps, keep, pixel=False) or ui

    # CJK: Noto Serif CJK Bold for Chinese characters, symbols, and non-ASCII music tags
    try:
        from ..music import collect_metadata_chars
        music_cjk = collect_metadata_chars()
    except Exception:
        music_cjk = ""
    cjk_cps = _codepoints(ALL_GLYPHS + CJK_EXTRA + UI_EXTRA + extra_ui_text + music_cjk, latin=True)
    cjk = _load(CJK_CANDIDATES, 64, cjk_cps, keep) or default

    # Pieces / Glyph: Noto Serif CJK Bold at high resolution (256px) for piece textures
    glyph_cps = _codepoints(ALL_GLYPHS + CJK_EXTRA, latin=False) + [32]
    glyph = _load(GLYPH_CANDIDATES, 256, glyph_cps, keep) or cjk

    # Google Noto Sans Mono CJK Bold for holographic barrier warning bands ("禁止超越")
    mono_cps = _codepoints(BARRIER_CJK, latin=True)
    mono_cjk = _load(MONO_CJK_CANDIDATES, 112, mono_cps, keep) or cjk

    font_set = FontSet(title=title, ui=ui, glyph=glyph, cjk=cjk, button=button, _buffers=keep,
                       mono_cjk=mono_cjk, body=body, heading=heading)
    from .widgets import set_body_font, set_button_font, set_cjk_font, set_display_font, set_heading_font, set_ui_font
    set_cjk_font(cjk)
    set_ui_font(ui if ui is not default else None, pixel=ui_pixel)
    set_button_font(button)
    set_display_font(title if title is not default else ui)
    set_body_font(body)
    set_heading_font(ui)
    return font_set
