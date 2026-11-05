"""
Font Loader and High-Legibility Typography Engine for XIANQI: CHAOS.
Loads system CJK fonts with proper CFFI codepoint buffers, sets bilinear filtering,
and provides crisp text rendering with subtle contrast drop-shadows.
"""

import os
from typing import Optional, List, Tuple
import pyray as pr


# All characters used across UI, piece names, rules, and network displays
GAME_GLYPHS = (
    "帥將仕士相象俥車傌馬炮包兵卒后楚河漢界"
    "拐腳塞眼架戰鬥玩家連線創建加入房間規則說明練習模式退出確定取消延遲狀態局域網"
    "←→•⚡⚔◈◆◇[]():.,-/+=\"'?!~%#*@0123456789"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
)


def get_game_codepoints() -> Tuple[any, int]:
    """Generates an int[] CFFI buffer containing required Unicode codepoints."""
    cps = set(range(32, 127))  # standard printable ASCII
    for char in GAME_GLYPHS:
        cps.add(ord(char))
    sorted_cps = sorted(list(cps))
    c_arr = pr.ffi.new("int[]", sorted_cps)
    return c_arr, len(sorted_cps)


def load_game_font(font_size: int = 40) -> Optional[pr.Font]:
    """
    Attempts to load a high-quality CJK font with bilinear filtering.
    Checks system paths and local assets.
    """
    candidates = [
        "/usr/share/fonts/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/noto/NotoSansCJK-Medium.ttc",
        "/usr/share/fonts/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        os.path.join(os.path.dirname(__file__), "..", "..", "assets", "fonts", "NotoSansSC-Regular.ttf"),
    ]

    chosen_path = None
    for path in candidates:
        if os.path.isfile(path):
            chosen_path = path
            break

    if not chosen_path:
        print("[FontLoader] Warning: No TTF/TTC font candidate found on system. Using Raylib default.")
        return None

    try:
        c_codepoints, count = get_game_codepoints()
        font = pr.load_font_ex(chosen_path.encode("utf-8"), font_size, c_codepoints, count)
        if font.texture.id != 0:
            pr.set_texture_filter(font.texture, pr.TEXTURE_FILTER_BILINEAR)
            print(f"[FontLoader] Successfully loaded {os.path.basename(chosen_path)} at size {font_size} ({count} glyphs).")
            return font
        else:
            print(f"[FontLoader] Failed to build texture atlas for {chosen_path}.")
            return None
    except Exception as e:
        print(f"[FontLoader] Exception loading font: {e}")
        return None


def draw_text_clean(
    font: Optional[pr.Font],
    text: str,
    x: float,
    y: float,
    font_size: float,
    color: pr.Color,
    shadow: bool = True,
    spacing: float = 1.0,
) -> None:
    """
    Renders crisp, highly-legible text with an optional subtle dark drop-shadow
    to guarantee readability on dark void backgrounds and translucent glass panels.
    """
    if font and font.texture.id != 0:
        if shadow:
            # Drop shadow
            shadow_col = pr.Color(0, 0, 0, 220)
            pr.draw_text_ex(font, text, pr.Vector2(x + 1.2, y + 1.2), font_size, spacing, shadow_col)
        pr.draw_text_ex(font, text, pr.Vector2(x, y), font_size, spacing, color)
    else:
        ix, iy, ifs = int(round(x)), int(round(y)), int(round(font_size))
        if shadow:
            pr.draw_text(text, ix + 1, iy + 1, ifs, pr.Color(0, 0, 0, 220))
        pr.draw_text(text, ix, iy, ifs, color)


def measure_text_dim(font: Optional[pr.Font], text: str, font_size: float, spacing: float = 1.0) -> Tuple[float, float]:
    """Measures (width, height) of text with the active font or Raylib default."""
    if font and font.texture.id != 0:
        v = pr.measure_text_ex(font, text, font_size, spacing)
        return float(v.x), float(v.y)
    else:
        w = float(pr.measure_text(text, int(round(font_size))))
        return w, font_size
