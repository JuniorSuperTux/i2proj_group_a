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

CJK_EXTRA = "楚河漢界將帥兵卒車馬炮包相象仕士俥傌王后"
UI_EXTRA = "·•—–←→↑↓★◆◇×…“”‘’°‹›"

_WIN = os.environ.get("WINDIR", "C:/Windows")
_FONTS = os.path.join(_WIN, "Fonts")

TITLE_CANDIDATES = [
    os.path.join(config.FONT_DIR, "Cinzel-Bold.ttf"),
    os.path.join(config.FONT_DIR, "NotoSerif-ExtraBold.ttf"),
    os.path.join(_FONTS, "georgiab.ttf"),
    os.path.join(_FONTS, "palab.ttf"),
    os.path.join(_FONTS, "timesbd.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
]

UI_CANDIDATES = [
    os.path.join(config.FONT_DIR, "NotoSansTC-Bold.ttf"),
    os.path.join(config.FONT_DIR, "NotoSansSC-Bold.ttf"),
    os.path.join(_FONTS, "msjhbd.ttc"),     # Microsoft JhengHei Bold (Traditional)
    os.path.join(_FONTS, "msyhbd.ttc"),     # Microsoft YaHei Bold
    os.path.join(_FONTS, "msjh.ttc"),
    os.path.join(_FONTS, "msyh.ttc"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]

GLYPH_CANDIDATES = [
    os.path.join(config.FONT_DIR, "glyph.ttf"),
    os.path.join(_FONTS, "STKAITI.TTF"),    # calligraphic Kaiti for engraved pieces
    os.path.join(_FONTS, "simkai.ttf"),
    os.path.join(_FONTS, "kaiu.ttf"),
] + UI_CANDIDATES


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
    _buffers: list

    def unload(self) -> None:
        for f in (self.title, self.ui, self.glyph):
            if f is not None and f.texture.id != rl.get_font_default().texture.id:
                rl.unload_font(f)


def _load(paths: list[str], size: int, codepoints: list[int], keep: list) -> Optional[object]:
    cp_arr = ffi.new("int[]", codepoints)
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                data = _ttc_to_ttf(fh.read())
        except OSError:
            continue
        buf = ffi.new("unsigned char[]", data)
        font = rl.load_font_from_memory(".ttf", ffi.cast("unsigned char *", buf), len(data), size,
                                        ffi.cast("int *", cp_arr), len(codepoints))
        if font.texture.id == 0 or font.texture.id == rl.get_font_default().texture.id or font.glyphCount < 10:
            continue
        keep.append(buf)
        rl.gen_texture_mipmaps(font.texture)
        rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_TRILINEAR)
        log.info("loaded font %s @%dpx", os.path.basename(path), size)
        return font
    return None


def load_fonts(extra_ui_text: str = "") -> FontSet:
    keep: list = []
    ui_cps = _codepoints(ALL_GLYPHS + CJK_EXTRA + UI_EXTRA + extra_ui_text)
    title = _load(TITLE_CANDIDATES, 128, _codepoints(""), keep)
    ui = _load(UI_CANDIDATES, 64, ui_cps, keep)
    glyph = _load(GLYPH_CANDIDATES, 256, _codepoints(ALL_GLYPHS + CJK_EXTRA, latin=False) + [32], keep)
    default = rl.get_font_default()
    ui = ui or default
    if title is None:
        log.warning("no serif title font found; using UI font")
    return FontSet(title=title or ui, ui=ui, glyph=glyph or ui, _buffers=keep)
