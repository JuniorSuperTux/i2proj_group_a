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

TITLE_CANDIDATES = []

UI_CANDIDATES = [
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

    def unload(self) -> None:
        for f in (self.title, self.ui, self.glyph, self.cjk, self.button):
            if f is not None and f.texture.id != rl.get_font_default().texture.id:
                rl.unload_font(f)


def _load(paths: list[str], size: int, codepoints: list[int], keep: list, pixel: bool = False) -> Optional[object]:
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
        if pixel:
            # Pixel font: nearest sampling keeps the blocky edges sharp (21.3).
            rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_POINT)
        else:
            rl.gen_texture_mipmaps(font.texture)
            rl.set_texture_filter(font.texture, rl.TEXTURE_FILTER_BILINEAR)
        log.info("loaded font %s @%dpx", os.path.basename(path), size)
        return font
    return None


def load_fonts(extra_ui_text: str = "") -> FontSet:
    keep: list = []
    default = rl.get_font_default()
    # Title and big buttons retain the original raylib default font
    title = default
    button = default

    # UI: PressStart2P-Regular for english text outside of big buttons
    ui_cps = list(range(32, 127))
    ui = _load(UI_CANDIDATES, 64, ui_cps, keep, pixel=True) or default

    # CJK: Noto Serif CJK Bold for chinese characters and symbols
    cjk_cps = _codepoints(ALL_GLYPHS + CJK_EXTRA + UI_EXTRA + extra_ui_text, latin=True)
    cjk = _load(CJK_CANDIDATES, 64, cjk_cps, keep) or default

    # Pieces / Glyph: Noto Serif CJK Bold at high resolution (256px) for piece textures
    glyph_cps = _codepoints(ALL_GLYPHS + CJK_EXTRA, latin=False) + [32]
    glyph = _load(GLYPH_CANDIDATES, 256, glyph_cps, keep) or cjk

    font_set = FontSet(title=title, ui=ui, glyph=glyph, cjk=cjk, button=button, _buffers=keep)
    from .widgets import set_cjk_font, set_ui_font
    set_cjk_font(cjk)
    set_ui_font(ui if ui is not default else None)
    return font_set
