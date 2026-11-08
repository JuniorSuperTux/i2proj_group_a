"""
Font loading + anchored text drawing.

Fonts are searched in order: bundled assets/fonts, then common system fonts.
A separate CJK font is loaded with only the piece glyph codepoints so the HUD can
render 兵/卒/帥/將 etc. Falls back to raylib's default font when nothing is found.
"""

from __future__ import annotations

import os

import pyray as pr
import raylib as rl
from raylib import ffi

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LATIN_FONT_CANDIDATES = [
    os.path.join(_ROOT, "assets", "fonts", "Cinzel-Bold.ttf"),
    os.path.join(_ROOT, "assets", "fonts", "NotoSerif-ExtraBold.ttf"),
    "C:/Windows/Fonts/seguisb.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

CJK_FONT_CANDIDATES = [
    # raylib (stb_truetype) cannot read .ttc collections, so prefer plain .ttf/.otf.
    os.path.join(_ROOT, "assets", "fonts", "NotoSerifTC-Bold.ttf"),
    "C:/Windows/Fonts/NotoSerifSC-VF.ttf",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def _first_existing(paths: list[str]) -> str | None:
    return next((p for p in paths if os.path.isfile(p)), None)


class FontSet:
    """Holds the HUD fonts. Must be created after init_window()."""

    def __init__(self, cjk_glyphs: str = "", base_size: int = 64) -> None:
        default = pr.get_font_default()
        self.latin = default
        self.cjk = default
        self.has_cjk = False
        self._owned: list[pr.Font] = []

        path = _first_existing(LATIN_FONT_CANDIDATES)
        if path:
            # Raw raylib call: pyray's wrapper can't take ffi arrays / NULL for codepoints.
            font = rl.LoadFontEx(path.encode(), base_size, ffi.NULL, 0)
            if font.texture.id not in (0, default.texture.id):
                pr.set_texture_filter(font.texture, pr.TextureFilter.TEXTURE_FILTER_BILINEAR)
                self.latin = font
                self._owned.append(font)

        cjk_path = _first_existing(CJK_FONT_CANDIDATES)
        if cjk_path and cjk_glyphs:
            cps = sorted({ord(c) for c in cjk_glyphs})
            arr = ffi.new("int[]", cps)
            font = rl.LoadFontEx(cjk_path.encode(), base_size, arr, len(cps))
            if font.texture.id not in (0, default.texture.id):
                pr.set_texture_filter(font.texture, pr.TextureFilter.TEXTURE_FILTER_BILINEAR)
                self.cjk = font
                self.has_cjk = True
                self._owned.append(font)

    def unload(self) -> None:
        for f in self._owned:
            pr.unload_font(f)
        self._owned.clear()


def measure(font: pr.Font, text: str, size: float, spacing: float = 1.0) -> tuple[float, float]:
    v = pr.measure_text_ex(font, text, size, spacing)
    return v.x, v.y


def draw_text(font: pr.Font, text: str, x: float, y: float, size: float, color,
              *, anchor: str = "tl", spacing: float = 1.0, shadow: int = 0) -> tuple[float, float]:
    """
    Draw text anchored at (x, y). anchor = vertical {t,m,b} + horizontal {l,c,r},
    e.g. "tl", "mc", "br". Returns the measured (w, h).
    """
    w, h = measure(font, text, size, spacing)
    v, hz = anchor[0], anchor[1]
    if hz == "c":
        x -= w / 2
    elif hz == "r":
        x -= w
    if v == "m":
        y -= h / 2
    elif v == "b":
        y -= h
    if shadow:
        a = color[3] if isinstance(color, tuple) else color.a
        for i in range(1, shadow + 1):
            pr.draw_text_ex(font, text, pr.Vector2(x + i, y + i), size, spacing,
                            (0, 0, 0, int(a * 0.55)))
    pr.draw_text_ex(font, text, pr.Vector2(x, y), size, spacing, color)
    return w, h
