"""Shared music HUD visuals: high-res cover art cache, spinning CD emblem, and Main Menu BGM widget."""
from __future__ import annotations

import io
import math
from typing import Optional

import pyray as rl
from raylib import rl as _C

from .. import config
from .widgets import (
    INLAY_BRASS,
    C,
    draw_aero_panel,
    ellipsize,
    fit_size,
    get_body_font,
    measure,
    text,
)


def _build_placeholder_image():
    """Carved rosewood-obsidian & antique brass musical seal placeholder (256x256)."""
    from PIL import Image, ImageDraw

    sz = 512
    img = Image.new("RGBA", (sz, sz), (14, 12, 17, 255))
    d = ImageDraw.Draw(img)
    for r in range(sz // 2, 0, -4):
        u = r / (sz * 0.5)
        c = (int(38 - 24 * u), int(26 - 15 * u), int(24 - 9 * u), 255)
        d.ellipse((sz // 2 - r, sz // 2 - r, sz // 2 + r, sz // 2 + r), fill=c)
    d.ellipse((44, 44, sz - 44, sz - 44), outline=(228, 190, 114, 185), width=8)
    d.ellipse((86, 86, sz - 86, sz - 86), outline=(228, 190, 114, 105), width=4)
    gold = (242, 206, 130, 242)
    d.polygon([(208, 168), (352, 136), (352, 184), (208, 216)], fill=gold)
    d.rectangle((208, 176, 232, 344), fill=gold)
    d.rectangle((328, 144, 352, 312), fill=gold)
    d.ellipse((148, 304, 236, 372), fill=gold)
    d.ellipse((268, 272, 356, 340), fill=gold)
    return img.resize((256, 256), Image.Resampling.LANCZOS)


_CD_IMAGE_CACHE = None


def _build_cd_image():
    """Supersampled (512->256) obsidian-brass CD disc with metallic sheen so rotation reads crisply."""
    global _CD_IMAGE_CACHE
    if _CD_IMAGE_CACHE is not None:
        return _CD_IMAGE_CACHE.copy()

    import numpy as np
    from PIL import Image, ImageDraw

    sz = 512
    cx = cy = sz * 0.5
    coords = np.arange(sz, dtype=np.float32) - cx + 0.5
    dx, dy = np.meshgrid(coords, coords)
    r = np.hypot(dx, dy)
    ang = np.arctan2(dy, dx)

    r_outer = 246.0
    r_rim_in = 232.0
    r_label_out = 104.0
    r_label_in = 84.0
    r_hub_out = 58.0
    r_hole = 34.0

    rgba = np.zeros((sz, sz, 4), dtype=np.float32)
    mask = (r <= r_outer) & (r >= r_hole)
    aa = np.ones_like(r)
    aa = np.where(r > r_outer - 2.0, np.clip((r_outer - r) * 0.5, 0.0, 1.0), aa)
    aa = np.where(r < r_hole + 2.0, np.clip((r - r_hole) * 0.5, 0.0, 1.0), aa)

    # Outer antique brass bevel ring
    m_rim = mask & (r >= r_rim_in)
    shade = 0.78 + 0.22 * np.cos(ang - 0.8)
    rgba[..., 0] = np.where(m_rim, 218.0 * shade, rgba[..., 0])
    rgba[..., 1] = np.where(m_rim, 182.0 * shade, rgba[..., 1])
    rgba[..., 2] = np.where(m_rim, 112.0 * shade, rgba[..., 2])
    rgba[..., 3] = np.where(m_rim, 248.0 * aa, rgba[..., 3])

    # Smoked-obsidian metallic data surface with micro-grooves + iridescent specular wedges
    m_data = mask & (r < r_rim_in) & (r >= r_label_out)
    groove = 0.5 + 0.5 * np.sin(r * 0.62)
    sheen1 = np.maximum(0.0, np.cos(2.0 * (ang - 0.55))) ** 5
    sheen2 = np.maximum(0.0, np.cos(2.0 * (ang + 0.95))) ** 7
    rgba[..., 0] = np.where(m_data, np.minimum(255.0, 22.0 + 10.0 * groove + sheen1 * 155.0 + sheen2 * 52.0), rgba[..., 0])
    rgba[..., 1] = np.where(m_data, np.minimum(255.0, 25.0 + 11.0 * groove + sheen1 * 126.0 + sheen2 * 118.0), rgba[..., 1])
    rgba[..., 2] = np.where(m_data, np.minimum(255.0, 33.0 + 14.0 * groove + sheen1 * 76.0 + sheen2 * 145.0), rgba[..., 2])
    rgba[..., 3] = np.where(m_data, 242.0 * aa, rgba[..., 3])

    # Crimson lacquer & brass inlay inner label collar
    m_lbl = mask & (r < r_label_out) & (r >= r_label_in)
    tick = (np.sin(ang * 12.0) > 0.72) & (r > 89.0) & (r < 99.0)
    lglow = 0.80 + 0.20 * np.cos(ang + 0.4)
    rgba[..., 0] = np.where(m_lbl, np.where(tick, 232.0, 138.0 * lglow), rgba[..., 0])
    rgba[..., 1] = np.where(m_lbl, np.where(tick, 198.0, 34.0 * lglow), rgba[..., 1])
    rgba[..., 2] = np.where(m_lbl, np.where(tick, 126.0, 42.0 * lglow), rgba[..., 2])
    rgba[..., 3] = np.where(m_lbl, 248.0 * aa, rgba[..., 3])

    # Dark translucent polycarbonate clamping ring
    m_hub = mask & (r < r_label_in) & (r >= r_hub_out)
    hsh = 0.75 + 0.25 * np.cos(2.0 * (ang - 0.4))
    rgba[..., 0] = np.where(m_hub, 44.0 * hsh, rgba[..., 0])
    rgba[..., 1] = np.where(m_hub, 48.0 * hsh, rgba[..., 1])
    rgba[..., 2] = np.where(m_hub, 58.0 * hsh, rgba[..., 2])
    rgba[..., 3] = np.where(m_hub, 218.0 * aa, rgba[..., 3])

    # Tarnished brass spindle collar around the center hole
    m_sp = mask & (r < r_hub_out)
    ssh = 0.80 + 0.20 * np.cos(ang - 0.6)
    rgba[..., 0] = np.where(m_sp, 212.0 * ssh, rgba[..., 0])
    rgba[..., 1] = np.where(m_sp, 176.0 * ssh, rgba[..., 1])
    rgba[..., 2] = np.where(m_sp, 106.0 * ssh, rgba[..., 2])
    rgba[..., 3] = np.where(m_sp, 245.0 * aa, rgba[..., 3])

    img = Image.fromarray(np.clip(rgba, 0.0, 255.0).astype(np.uint8), mode="RGBA")
    d = ImageDraw.Draw(img)
    for rad, col, w in (
        (r_label_out, (226, 190, 118, 220), 4),
        (r_label_in, (226, 190, 118, 180), 3),
        (r_hub_out, (210, 178, 116, 155), 2),
        (168.0, (226, 190, 118, 52), 2),
    ):
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=col, width=w)

    _CD_IMAGE_CACHE = img.resize((256, 256), Image.Resampling.LANCZOS)
    return _CD_IMAGE_CACHE.copy()


def get_music_art_cache(app=None) -> "MusicArtCache":
    """Return a persistent app-wide MusicArtCache so textures are never rebuilt on submenu transitions."""
    if app is not None:
        cache = getattr(app, "_music_art_cache", None)
        if cache is None:
            cache = MusicArtCache(cover_size=256)
            app._music_art_cache = cache
        return cache
    return MusicArtCache(cover_size=256)


class MusicArtCache:
    """Lazy GPU texture cache for track cover art, placeholder seal, and spinning CD emblem."""

    def __init__(self, cover_size: int = 256) -> None:
        self._cover_size = cover_size
        self._covers: dict[str, object] = {}
        self._placeholder = None
        self._cd = None

    def cover_tex(self, meta):
        """Return a Raylib texture for embedded song cover art, or the Xianqi placeholder seal."""
        if meta is not None and getattr(meta, "cover_bytes", None):
            k = getattr(meta, "key", "") or "track"
            if k in self._covers:
                tex = self._covers[k]
                if tex is not None:
                    return tex
            else:
                try:
                    from PIL import Image
                    from ..render.assets import _pil_to_texture

                    im = Image.open(io.BytesIO(meta.cover_bytes)).convert("RGBA")
                    side = min(im.width, im.height)
                    left = (im.width - side) // 2
                    top = (im.height - side) // 2
                    im = im.crop((left, top, left + side, top + side)).resize(
                        (self._cover_size, self._cover_size), Image.Resampling.LANCZOS
                    )
                    tex = _pil_to_texture(im, mipmaps=True)
                    self._covers[k] = tex
                    return tex
                except Exception:
                    self._covers[k] = None
        if self._placeholder is None:
            from ..render.assets import _pil_to_texture

            self._placeholder = _pil_to_texture(_build_placeholder_image(), mipmaps=True)
        return self._placeholder

    def cd_tex(self):
        """Return the supersampled obsidian-brass spinning CD disc texture."""
        if self._cd is None:
            from ..render.assets import _pil_to_texture

            self._cd = _pil_to_texture(_build_cd_image(), mipmaps=True)
        return self._cd

    def unload(self) -> None:
        for tex in self._covers.values():
            if tex is not None:
                _C.UnloadTexture(tex)
        self._covers.clear()
        if self._placeholder is not None:
            _C.UnloadTexture(self._placeholder)
            self._placeholder = None
        if self._cd is not None:
            _C.UnloadTexture(self._cd)
            self._cd = None


def marquee_scroll_offset(
    text_w: float,
    max_w: float,
    elapsed: float,
    *,
    speed: float = 32.0,
    pause_sec: float = 2.5,
) -> float:
    """Return horizontal scroll offset in [0, overflow] for a ping-pong title marquee.

    When `text_w > max_w`, the viewport starts at the left edge (offset 0), waits
    `pause_sec` seconds, scrolls left-to-right across the title to the right end
    (offset = overflow), waits `pause_sec` seconds, then scrolls back to the left edge.
    """
    overflow = text_w - max_w
    if overflow <= 1.0 or speed <= 0.0:
        return 0.0
    travel = overflow / speed
    pause = max(0.0, pause_sec)
    cycle = 2.0 * (pause + travel)
    if cycle <= 0.0:
        return 0.0
    u = max(0.0, elapsed) % cycle
    if u < pause:
        return 0.0
    u -= pause
    if u < travel:
        return (u / travel) * overflow
    u -= travel
    if u < pause:
        return overflow
    u -= pause
    return max(0.0, (1.0 - u / travel) * overflow)


def draw_marquee_text(
    font,
    s: str,
    clip_x: float,
    y: float,
    max_w: float,
    size: float,
    color,
    elapsed: float,
    *,
    spacing: float = 1.0,
    shadow: bool = True,
    align_when_fit: str = "left",
    speed: float = 32.0,
    pause_sec: float = 2.5,
    sc: float = 1.0,
) -> float:
    """Draw single-line text clipped to [clip_x, clip_x + max_w] with ping-pong marquee scrolling."""
    if not s or max_w <= 1.0:
        return 0.0
    m = measure(font, s, size, spacing)
    if m.x <= max_w:
        if align_when_fit == "center":
            text(font, s, clip_x + max_w * 0.5, y, size, color, spacing=spacing, shadow=shadow, align="center")
        else:
            text(font, s, clip_x, y, size, color, spacing=spacing, shadow=shadow, align="left")
        return m.x

    offset = marquee_scroll_offset(m.x, max_w, elapsed, speed=speed * max(0.5, sc), pause_sec=pause_sec)
    pad_x = max(2.0, 2.0 * sc)
    top_pad = max(6.0, size * 0.65)
    bot_pad = max(8.0, size * 0.55)
    sx = max(0, int(math.floor(clip_x - pad_x)))
    sw = max(1, int(math.ceil(max_w + pad_x * 2.0)))
    sy = max(0, int(math.floor(y - top_pad)))
    sh = max(1, int(math.ceil(max(m.y, size) + top_pad + bot_pad)))
    rl.begin_scissor_mode(sx, sy, sw, sh)
    text(font, s, clip_x - offset, y, size, color, spacing=spacing, shadow=shadow, align="left")
    rl.end_scissor_mode()
    return max_w


def main_menu_bgm_rect(w: float, sc: float, lic_rect: rl.Rectangle) -> rl.Rectangle:
    """Compute the top-right Main Menu BGM media-player card rect, right-aligned below LICENSES."""
    card_w = max(226.0, 260.0 * sc)
    card_h = max(232.0, 264.0 * sc)
    gap_y = max(10.0, 12.0 * sc)
    rx = lic_rect.x + lic_rect.width - card_w
    ry = lic_rect.y + lic_rect.height + gap_y
    return rl.Rectangle(rx, ry, card_w, card_h)


def draw_main_menu_bgm_indicator(
    ui_font,
    meta,
    art_cache: MusicArtCache,
    w: float,
    sc: float,
    t: float,
    lic_rect: rl.Rectangle,
    alpha: float,
    content_alpha: float = 1.0,
    scroll_t: Optional[float] = None,
) -> Optional[rl.Rectangle]:
    """Render the top-right Main Menu BGM media-player indicator:
      - Big square cover art overlapping a spinning obsidian-brass CD disc protruding from its right edge
      - Track title below cover art (ping-pong marquee when overflowing), artist name below the title
      - Lacquered-wood & antique brass Xianqi styling matching LICENSES
      - Fade-in / fade-out strictly controlled by `alpha` (same `bar_a` as LICENSES)
    """
    if meta is None or alpha <= 0.008:
        return None

    card = main_menu_bgm_rect(w, sc, lic_rect)
    ca = max(0.0, min(1.0, alpha * content_alpha))

    # 1. Lacquered-wood aero panel with antique brass rim & corner ornaments (matches LICENSES)
    draw_aero_panel(
        card,
        alpha=alpha * 0.88,
        accent=INLAY_BRASS,
        tint="wood",
        radius_px=10.0 * sc,
        glow=0.22 * alpha,
        corners=True,
    )

    pad_x = 16.0 * sc
    pad_top = 15.0 * sc
    inner_w = card.width - pad_x * 2.0

    # Big square album cover + spinning CD disc tucked behind it with right edge protruding like a sleeve
    art_sz = min(162.0 * sc, card.height * 0.60)
    cd_sz = art_sz * 0.90
    cd_r = cd_sz * 0.5
    protrude = min(cd_sz * 0.34, max(28.0 * sc, inner_w - art_sz))
    art_sz = min(art_sz, inner_w - protrude)
    cd_sz = art_sz * 0.90
    cd_r = cd_sz * 0.5

    group_w = art_sz + protrude
    art_x = card.x + (card.width - group_w) * 0.5
    art_y = card.y + pad_top

    # 2. Spinning CD disc drawn BEHIND the cover art so its right arc protrudes cleanly from the sleeve
    cd_cx = art_x + art_sz + protrude - cd_r
    cd_cy = art_y + art_sz * 0.5
    _C.DrawCircle(
        int(cd_cx),
        int(cd_cy),
        cd_r * 1.05,
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(22 * alpha)),
    )
    cd_t = art_cache.cd_tex()
    if cd_t is not None:
        spin_deg = (t * 58.0) % 360.0
        _C.DrawTexturePro(
            cd_t,
            (0.0, 0.0, float(cd_t.width), float(cd_t.height)),
            (cd_cx, cd_cy, cd_sz, cd_sz),
            (cd_r, cd_r),
            spin_deg,
            (255, 255, 255, int(248 * alpha)),
        )

    # Tactile sleeve shadow cast by the cover art onto the protruding spinning disc
    shadow_w = max(8, int(14.0 * sc))
    _C.DrawRectangleGradientH(
        int(art_x + art_sz),
        int(art_y + 2.0 * sc),
        shadow_w,
        int(art_sz - 4.0 * sc),
        (2, 3, 6, int(185 * ca)),
        (2, 3, 6, 0),
    )

    # Soft obsidian drop shadow behind the cover art sleeve
    _C.DrawRectangleRec(
        (art_x + 3.0 * sc, art_y + 4.0 * sc, art_sz, art_sz),
        (2, 3, 6, int(145 * ca)),
    )

    # 3. Big cover art ON TOP of the disc + engraved antique brass border
    cover_t = art_cache.cover_tex(meta)
    if cover_t is not None:
        _C.DrawTexturePro(
            cover_t,
            (0.0, 0.0, float(cover_t.width), float(cover_t.height)),
            (art_x, art_y, art_sz, art_sz),
            (0.0, 0.0),
            0.0,
            (255, 255, 255, int(250 * ca)),
        )
    _C.DrawRectangleLinesEx(
        (art_x, art_y, art_sz, art_sz),
        max(1.3, 1.6 * sc),
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(232 * alpha)),
    )

    # 4. Ceremonial antique-brass hairline below cover art & disc
    div_y = art_y + art_sz + 12.0 * sc
    _C.DrawRectangleGradientH(
        int(card.x + pad_x),
        int(div_y),
        int(inner_w * 0.5),
        max(1, int(1.3 * sc)),
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(40 * alpha)),
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(215 * alpha)),
    )
    _C.DrawRectangleGradientH(
        int(card.x + pad_x + inner_w * 0.5),
        int(div_y),
        max(1, int(inner_w * 0.5)),
        max(1, int(1.3 * sc)),
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(215 * alpha)),
        (INLAY_BRASS[0], INLAY_BRASS[1], INLAY_BRASS[2], int(40 * alpha)),
    )

    # 5. Song name below cover art (ping-pong marquee when wider than card) + artist name below
    title = meta.display_title.upper()
    artist = meta.display_artist
    body_f = get_body_font()
    max_tw = inner_w - 4.0 * sc
    clip_x = card.x + pad_x + 2.0 * sc

    t_sz = max(15.0, 17.5 * sc)
    a_sz = fit_size(body_f, artist, max(14.0, 16.5 * sc), max_tw, 0.4, min_size=max(12.0, 13.5 * sc))
    if measure(body_f, artist, a_sz, 0.4).x > max_tw:
        artist = ellipsize(body_f, artist, a_sz, max_tw, 0.4)

    cx = card.x + card.width * 0.5
    title_y = div_y + 11.0 * sc
    draw_marquee_text(
        ui_font,
        title,
        clip_x,
        title_y,
        max_tw,
        t_sz,
        C(config.TEXT, ca),
        t if scroll_t is None else scroll_t,
        spacing=0.8,
        shadow=True,
        align_when_fit="center",
        sc=sc,
    )

    artist_y = title_y + t_sz + 8.0 * sc
    text(body_f, artist, cx, artist_y, a_sz, C(INLAY_BRASS, 0.92 * ca), spacing=0.4, align="center", shadow=False)

    return card
