"""LICENSES scene: matches Settings two-column rail layout with a custom wood-glass Aero scrollbar."""

from __future__ import annotations

import os
from dataclasses import dataclass

import pyray as rl

from .. import config
from ..core.tween import damp
from ..ui.widgets import (
    get_display_font,
    INLAY_BRASS,
    C,
    TextButton,
    _ui_sfx,
    bold_glow_text,
    bold_text,
    draw_aero_panel,
    draw_aero_scrollbar,
    fit_size,
    glow_line,
    glow_text,
    measure,
    text,
    ui_scale,
    wrap_text,
)
from .backdrop import BackdropScene

_REPO_ROOT = os.path.abspath(os.path.join(config.ASSET_DIR, os.pardir))


def _read_text(rel_path: str, fallback: str = "") -> str:
    full = os.path.join(_REPO_ROOT, rel_path)
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read().replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
            return raw.strip()
    except OSError:
        return fallback.strip()


@dataclass(frozen=True)
class LicenseEntry:
    tab_label: str
    title: str
    spdx: str
    subtitle: str
    body: str


_RAYLIB_ZLIB_TEXT = """raylib (https://www.raylib.com/)
Copyright (c) 2013-2025 Ramon Santamaria (@raysan5)

raylib-python-cffi (https://github.com/electronstudio/raylib-python-cffi)
Copyright (c) 2021-2025 Richard Smith and contributors

This software is provided "as-is", without any express or implied warranty. In no event will the authors be held liable for any damages arising from the use of this software.

Permission is granted to anyone to use this software for any purpose, including commercial applications, and to alter it and redistribute it freely, subject to the following restrictions:

1. The origin of this software must not be misrepresented; you must not claim that you wrote the original software. If you use this software in a product, an acknowledgment in the product documentation would be appreciated but is not required.

2. Altered source versions must be plainly marked as such, and must not be misrepresented as being the original software.

3. This notice may not be removed or altered from any source distribution."""


_OFL_11_TEXT = """Bundled Fonts:
- Zen Antique (Copyright 2021 The Zen Antique Project Authors)
- Zen Kaku Gothic New (Copyright 2022 The Zen Kaku Gothic Project Authors)
- Press Start 2P (Copyright 2011 The Press Start 2P Project Authors, Cody "CodeMan38" Boisclair)
- Google Noto Sans & Noto Serif CJK / Noto Sans Mono CJK (Copyright Google LLC)

SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide development of collaborative font projects, to support the font creation efforts of academic and linguistic communities, and to provide a free and open framework in which fonts may be shared and improved in partnership with others.

The OFL allows the licensed fonts to be used, studied, modified and redistributed freely as long as they are not sold by themselves. The fonts, including any derivative works, can be bundled, embedded, redistributed and/or sold with any software provided that any reserved names are not used by derivative works. The fonts and derivatives, however, cannot be released under any other type of license.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining a copy of the Font Software, to use, study, copy, merge, embed, modify, redistribute, and sell modified and unmodified copies of the Font Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components, in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled, redistributed and/or sold with any software, provided that each copy contains the above copyright notice and this license. These can be included either as stand-alone text files, human-readable headers or in the appropriate machine-readable metadata fields within text or binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font Name(s) unless explicit written permission is granted by the corresponding Copyright Holder. This restriction only applies to the primary font name as presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font Software shall not be used to promote, endorse or advertise any Modified Version, except to acknowledge the contributions of the Copyright Holder(s) and the Author(s) or with their explicit written permission.

5) The Font Software, modified or unmodified, in part or in whole, must be distributed entirely under this license, and must not be distributed under any other license.

TERMINATION
This license becomes null and void if any of the above conditions are not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM OTHER DEALINGS IN THE FONT SOFTWARE."""


_PYTHON_PSF_TEXT = """Python Runtime & Standard Library
Copyright (c) 2001-2025 Python Software Foundation. All Rights Reserved.

PSF LICENSE AGREEMENT FOR PYTHON

1. This LICENSE AGREEMENT is between the Python Software Foundation ("PSF"), and the Individual or Organization ("Licensee") accessing and otherwise using Python software in source or binary form and its associated documentation.

2. Subject to the terms and conditions of this License Agreement, PSF hereby grants Licensee a nonexclusive, royalty-free, world-wide license to reproduce, analyze, test, perform and/or display publicly, prepare derivative works, distribute, and otherwise use Python alone or in any derivative version, provided, however, that PSF's License Agreement and PSF's notice of copyright are retained in Python alone or in any derivative version prepared by Licensee.

3. In the event Licensee prepares a derivative work that is based on or incorporates Python or any part thereof, and wants to make the derivative work available to others as provided herein, then Licensee hereby agrees to include in any such work a brief summary of the changes made to Python.

4. PSF is making Python available to Licensee on an "AS IS" basis. PSF MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR IMPLIED. BY WAY OF EXAMPLE, BUT NOT LIMITATION, PSF MAKES NO AND DISCLAIMS ANY REPRESENTATION OR WARRANTY OF MERCHANTABILITY OR FITNESS FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF PYTHON WILL NOT INFRINGE ANY THIRD PARTY RIGHTS.

5. PSF SHALL NOT BE LIABLE TO LICENSEE OR ANY OTHER USERS OF PYTHON FOR ANY INCIDENTAL, SPECIAL, OR CONSEQUENTIAL DAMAGES OR LOSS AS A RESULT OF MODIFYING, DISTRIBUTING, OR OTHERWISE USING PYTHON, OR ANY DERIVATIVE THEREOF, EVEN IF ADVISED OF THE POSSIBILITY THEREOF."""


_GAME_NOTICE_TEXT = """XIANQI: CHAOS
Chinese Chess meets 3D Arena Combat over LAN and Direct IP.

This application incorporates open-source libraries, fonts, and public-domain sound assets listed in the sidebar tabs. Each third-party component remains governed by its respective license agreement.

Select any entry on the left rail to read the full license text and asset attribution notices.

Scroll using the mouse wheel, drag the scrollbar thumb, or press UP / DOWN / PAGE UP / PAGE DOWN."""


def _build_entries() -> list[LicenseEntry]:
    enet_txt = _read_text(
        "pyenet/enet/LICENSE",
        "Copyright (c) 2002-2024 Lee Salzman\nLicensed under the MIT License.",
    )
    pyenet_txt = _read_text(
        "pyenet/LICENSE",
        "Copyright (c) 2003 Scott Robinson; 2009-2010 Andrew Resch\nLicensed under the BSD 3-Clause License.",
    )
    sfx_credits = _read_text(
        "assets/sounds/CREDITS.txt",
        "Sound effects used by XIANQI: CHAOS are public domain (CC0 1.0).",
    )
    kenney_imp = _read_text("assets/sounds/LICENSE_kenney_impact_sounds.txt")
    kenney_ui = _read_text("assets/sounds/LICENSE_kenney_interface_sounds.txt")
    kenney_rpg = _read_text("assets/sounds/LICENSE_kenney_rpg_audio.txt")
    kenney_sci = _read_text("assets/sounds/LICENSE_kenney_sci-fi_sounds.txt")

    audio_parts = [sfx_credits]
    for hdr, txt in (
        ("KENNEY IMPACT SOUNDS", kenney_imp),
        ("KENNEY INTERFACE SOUNDS", kenney_ui),
        ("KENNEY RPG AUDIO", kenney_rpg),
        ("KENNEY SCI-FI SOUNDS", kenney_sci),
    ):
        if txt:
            audio_parts.append(f"--- {hdr} ---\n{txt}")

    return [
        LicenseEntry(
            tab_label="OVERVIEW",
            title="XIANQI: CHAOS NOTICES",
            spdx="THIRD-PARTY",
            subtitle="Open-source software, fonts, and audio attribution",
            body=_GAME_NOTICE_TEXT,
        ),
        LicenseEntry(
            tab_label="RAYLIB",
            title="RAYLIB & PYTHON-CFFI",
            spdx="ZLIB",
            subtitle="3D graphics, windowing, audio, and GLSL pipeline",
            body=_RAYLIB_ZLIB_TEXT,
        ),
        LicenseEntry(
            tab_label="ENET",
            title="ENET NETWORK LIBRARY",
            spdx="MIT",
            subtitle="Reliable UDP transport for LAN & Direct IP play",
            body=enet_txt,
        ),
        LicenseEntry(
            tab_label="PYENET",
            title="PYENET BINDINGS",
            spdx="BSD-3-CLAUSE",
            subtitle="Python bindings for the ENet networking library",
            body=pyenet_txt,
        ),
        LicenseEntry(
            tab_label="FONTS",
            title="ZEN ANTIQUE, ZEN KAKU & NOTO",
            spdx="OFL-1.1",
            subtitle="Title, UI typography & CJK glyphs",
            body=_OFL_11_TEXT,
        ),
        LicenseEntry(
            tab_label="AUDIO & SFX",
            title="SOUND EFFECTS & CREDITS",
            spdx="CC0-1.0",
            subtitle="Kenney, OpenGameArt & Wikimedia public domain SFX",
            body="\n\n".join(audio_parts),
        ),
        LicenseEntry(
            tab_label="PYTHON",
            title="PYTHON RUNTIME",
            spdx="PSF-2.0",
            subtitle="Python Software Foundation License Agreement",
            body=_PYTHON_PSF_TEXT,
        ),
    ]


class LicensesScene(BackdropScene):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.dim = 0.50
        self.entries = _build_entries()
        self.tab = 0
        self.tab_hover = [0.0] * len(self.entries)
        self.tab_hot = [False] * len(self.entries)
        self.tab_rects = [rl.Rectangle(0, 0, 0, 0) for _ in self.entries]
        self.scroll = [0.0] * len(self.entries)
        self.scroll_goal = [0.0] * len(self.entries)
        self._sb_dragging = False
        self._sb_drag_offset = 0.0
        self._sb_hover = 0.0
        self._wrap_cache_key: tuple | None = None
        self._wrap_lines: list[tuple[str, bool]] = []  # (line_text, is_heading)
        self.back_btn = TextButton("BACK", self.back, size=26, accent=config.CYAN_ACCENT, width=165)

    def back(self) -> None:
        self.app.go_menu()

    def handle_escape(self) -> bool:
        _ui_sfx("menu_boom")
        self.back()
        return True

    def _wrapped_lines(self, font, tab_idx: int, body_w: float, fs: float) -> list[tuple[str, bool]]:
        key = (tab_idx, round(body_w, 1), round(fs, 2))
        if self._wrap_cache_key == key:
            return self._wrap_lines
        body = self.entries[tab_idx].body
        out: list[tuple[str, bool]] = []
        for raw_line in body.split("\n"):
            stripped = raw_line.strip()
            if not stripped:
                out.append(("", False))
                continue
            is_hdr = (
                stripped.startswith("--- ")
                or (stripped.isupper() and len(stripped) <= 46 and any(c.isalpha() for c in stripped))
            )
            for wln in wrap_text(font, raw_line.rstrip(), fs, max(80.0, body_w), 0.9):
                out.append((wln, is_hdr))
        self._wrap_cache_key = key
        self._wrap_lines = out
        return out

    def _metrics(self):
        w, h = float(rl.get_screen_width()), float(rl.get_screen_height())
        sc = ui_scale()
        # Exact same two-column outer frame geometry as SettingsScene
        pad = max(14.0, 20.0 * sc)
        frame_w = min(w - pad * 2.0, max(1220.0, 1220.0 * sc))
        frame_h = min(h - pad * 2.0, max(760.0, 760.0 * sc))
        fx = (w - frame_w) * 0.5
        fy = (h - frame_h) * 0.5
        side_w = max(168.0, min(265.0 * sc, frame_w * 0.25))
        side_rect = rl.Rectangle(fx, fy, side_w, frame_h)
        gap = max(12.0, 16.0 * sc)
        stage_x = side_rect.x + side_rect.width + gap
        stage_rect = rl.Rectangle(stage_x, fy, max(180.0, frame_w - side_w - gap), frame_h)

        ox = stage_rect.x + max(18.0, 30.0 * sc)
        sb_reserve = max(24.0, 32.0 * sc)
        ow = max(120.0, stage_rect.width - max(40.0, 62.0 * sc) - sb_reserve)
        top = stage_rect.y + 94.0 * sc
        view_h = max(160.0 * sc, stage_rect.height - 116.0 * sc)

        body_fs = max(10.0, 11.5 * sc)
        line_h = body_fs * 1.72
        lines = self._wrapped_lines(self.app.font, self.tab, ow, body_fs)
        content_h = len(lines) * line_h + 24.0 * sc
        max_scroll = max(0.0, content_h - view_h)
        return (w, h, sc, side_rect, stage_rect, ox, ow, top, view_h,
                body_fs, line_h, lines, content_h, max_scroll)

    def _scrollbar_rects(self, stage: rl.Rectangle, top: float, view_h: float,
                         content_h: float, max_scroll: float, sc: float):
        track_w = max(9.0, 11.0 * sc)
        track_x = stage.x + stage.width - track_w - max(14.0, 18.0 * sc)
        track = rl.Rectangle(track_x, top, track_w, view_h)
        if max_scroll <= 1.0:
            return track, None
        thumb_h = max(42.0 * sc, view_h * (view_h / max(content_h, 1.0)))
        u = max(0.0, min(1.0, self.scroll[self.tab] / max_scroll))
        thumb_y = top + (view_h - thumb_h) * u
        thumb = rl.Rectangle(track_x - 1.0, thumb_y, track_w + 2.0, thumb_h)
        return track, thumb

    def update(self, dt: float) -> None:
        super().update(dt)
        (w, h, sc, side, stage, ox, ow, top, view_h,
         _fs, line_h, _lines, content_h, max_scroll) = self._metrics()
        self.scroll_goal[self.tab] = max(0.0, min(max_scroll, self.scroll_goal[self.tab]))
        self.scroll[self.tab] = damp(self.scroll[self.tab], self.scroll_goal[self.tab], 16.0, dt)
        self.scroll[self.tab] = max(0.0, min(max_scroll, self.scroll[self.tab]))

        self.back_btn.fixed_width = min(165.0, max(100.0, (side.width - 24.0) / max(0.5, sc)))
        self.back_btn.layout(side.x + side.width * 0.5, side.y + side.height - 38 * sc)

        tab_y0 = side.y + 94 * sc
        tab_h = 46.0 * sc
        tab_gap = 10.0 * sc
        n_tabs = len(self.entries)
        avail_h = max(120.0, (side.y + side.height - 76.0 * sc) - tab_y0)
        need_h = n_tabs * tab_h + max(0, n_tabs - 1) * tab_gap
        if need_h > avail_h and need_h > 1.0:
            shrink = avail_h / need_h
            tab_h *= shrink
            tab_gap *= shrink
        for i in range(n_tabs):
            self.tab_rects[i] = rl.Rectangle(
                side.x + 14 * sc,
                tab_y0 + i * (tab_h + tab_gap),
                side.width - 28 * sc,
                tab_h,
            )

        if self.app.scenes.transitioning:
            return
        mouse, clicked = self.mouse()

        for i, r in enumerate(self.tab_rects):
            hot = rl.check_collision_point_rec(mouse, r)
            if hot and not self.tab_hot[i]:
                _ui_sfx("ui_hover")
            self.tab_hot[i] = hot
            self.tab_hover[i] = damp(self.tab_hover[i], 1.0 if hot else 0.0, 14.0, dt)
            if hot and clicked:
                if self.tab != i:
                    _ui_sfx("ui_click")
                    self.tab = i
                    self._sb_dragging = False
                    (_, _, sc, side, stage, ox, ow, top, view_h,
                     _fs, line_h, _lines, content_h, max_scroll) = self._metrics()

        # Keyboard scrolling inside reader + left/right tab switch
        if max_scroll > 1.0:
            if rl.is_key_down(rl.KEY_DOWN):
                self.scroll_goal[self.tab] = min(max_scroll, self.scroll_goal[self.tab] + 340.0 * sc * dt)
            elif rl.is_key_down(rl.KEY_UP):
                self.scroll_goal[self.tab] = max(0.0, self.scroll_goal[self.tab] - 340.0 * sc * dt)
            if rl.is_key_pressed(rl.KEY_PAGE_DOWN):
                self.scroll_goal[self.tab] = min(max_scroll, self.scroll_goal[self.tab] + view_h * 0.85)
            elif rl.is_key_pressed(rl.KEY_PAGE_UP):
                self.scroll_goal[self.tab] = max(0.0, self.scroll_goal[self.tab] - view_h * 0.85)
            elif rl.is_key_pressed(rl.KEY_HOME):
                self.scroll_goal[self.tab] = 0.0
            elif rl.is_key_pressed(rl.KEY_END):
                self.scroll_goal[self.tab] = max_scroll

        track, thumb = self._scrollbar_rects(stage, top, view_h, content_h, max_scroll, sc)
        if max_scroll > 1.0:
            wheel = rl.get_mouse_wheel_move()
            if wheel and rl.check_collision_point_rec(mouse, stage):
                self.scroll_goal[self.tab] = max(
                    0.0, min(max_scroll, self.scroll_goal[self.tab] - wheel * (line_h * 3.4)),
                )
            hit_track = rl.Rectangle(track.x - 10.0, track.y - 4.0, track.width + 20.0, track.height + 8.0)
            sb_hot = rl.check_collision_point_rec(mouse, hit_track) or self._sb_dragging
            self._sb_hover = damp(self._sb_hover, 1.0 if sb_hot else 0.0, 14.0, dt)
            if clicked and thumb is not None and rl.check_collision_point_rec(mouse, hit_track):
                self._sb_dragging = True
                if rl.check_collision_point_rec(
                    mouse, rl.Rectangle(thumb.x - 10.0, thumb.y, thumb.width + 20.0, thumb.height),
                ):
                    self._sb_drag_offset = mouse.y - thumb.y
                else:
                    self._sb_drag_offset = thumb.height * 0.5
            if self._sb_dragging:
                if rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT) and thumb is not None:
                    span = max(1.0, view_h - thumb.height)
                    u = max(0.0, min(1.0, (mouse.y - self._sb_drag_offset - top) / span))
                    self.scroll_goal[self.tab] = u * max_scroll
                    self.scroll[self.tab] = self.scroll_goal[self.tab]
                else:
                    self._sb_dragging = False
        else:
            self._sb_dragging = False
            self._sb_hover = damp(self._sb_hover, 0.0, 14.0, dt)

        self.back_btn.update(self.app.font, dt, mouse, clicked)

    def draw_ui(self) -> None:
        f = self.app.font
        (w, h, sc, side, stage, ox, ow, top, view_h,
         body_fs, line_h, lines, content_h, max_scroll) = self._metrics()
        entry = self.entries[self.tab]

        # Left sidebar rail (identical visual frame to SettingsScene)
        df = get_display_font()
        draw_aero_panel(side, alpha=0.92, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc, corners=True)
        lt_sz = fit_size(df, "LICENSES", 29 * sc, side.width - 36 * sc, 2.0)
        bold_glow_text(df, "LICENSES", side.x + 20 * sc, side.y + 18 * sc, lt_sz,
                       C(config.TEXT), C(config.GOLD), spacing=2.0, align="left", strength=0.65)
        glow_line(side.x + side.width * 0.5, side.y + 66 * sc, side.width - 34 * sc,
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.7)

        for i, ent in enumerate(self.entries):
            r = self.tab_rects[i]
            active = i == self.tab
            g = 1.0 if active else self.tab_hover[i]
            if active or g > 0.03:
                draw_aero_panel(
                    r,
                    alpha=0.95 if active else 0.55 * g,
                    accent=config.GOLD if active else config.CYAN_ACCENT,
                    tint="aqua" if active else "wood",
                    radius_px=8.0 * sc,
                    glow=0.75 if active else 0.35 * g,
                )
            if active:
                rl.draw_rectangle_rounded(
                    rl.Rectangle(r.x + 3 * sc, r.y + 8 * sc, 3.5 * sc, r.height - 16 * sc),
                    1.0, 3, C(config.GOLD),
                )
            lsz = fit_size(f, ent.tab_label, 14.0 * sc, r.width - 26 * sc, 1.0)
            lm = measure(f, ent.tab_label, lsz, 1.0)
            col = C(config.GOLD) if active else C(config.TEXT if g > 0.2 else config.TEXT_DIM)
            text(f, ent.tab_label, r.x + 15 * sc, r.y + (r.height - lm.y) * 0.5, lsz, col, spacing=1.0)

        self.back_btn.draw(f)

        # Right license reader panel
        draw_aero_panel(stage, alpha=0.88, accent=INLAY_BRASS, tint="wood", radius_px=12.0 * sc, corners=True)

        # Header row: license title + SPDX badge + subtitle
        badge_fs = max(9.5, 10.5 * sc)
        bm = measure(f, entry.spdx, badge_fs, 0.8)
        badge_w = bm.x + 18.0 * sc
        badge_h = max(22.0, 24.0 * sc)
        badge_r = rl.Rectangle(stage.x + stage.width - badge_w - max(18.0, 26.0 * sc),
                               stage.y + 22.0 * sc, badge_w, badge_h)
        rl.draw_rectangle_rounded(badge_r, 0.45, 6, C(config.CYAN_ACCENT, 0.18))
        rl.draw_rectangle_rounded_lines_ex(badge_r, 0.45, 6, 1.1, C(config.CYAN_ACCENT, 0.80))
        text(f, entry.spdx, badge_r.x + badge_r.width * 0.5, badge_r.y + (badge_r.height - bm.y) * 0.5,
             badge_fs, C(config.CYAN_ACCENT), spacing=0.8, shadow=False, align="center")

        title_max_w = max(80.0, badge_r.x - ox - 14.0 * sc)
        t_sz = fit_size(df, entry.title, 24.0 * sc, title_max_w, 1.5)
        bold_text(df, entry.title, ox, stage.y + 18.0 * sc, t_sz, C(config.TEXT), spacing=1.5)

        sub_sz = fit_size(f, entry.subtitle, 10.5 * sc, max(80.0, stage.width - 56.0 * sc), 0.9)
        text(f, entry.subtitle, ox, stage.y + 52.0 * sc, sub_sz, C(config.GOLD, 0.88), spacing=0.9, shadow=False)

        div_w = max(80.0, stage.width - max(36.0, 60.0 * sc))
        glow_line(stage.x + stage.width * 0.5, stage.y + 76.0 * sc, div_w,
                  config.RED_ACCENT, config.CYAN_ACCENT, 0.58)

        # Clipped scrollable license prose
        sy = self.scroll[self.tab]
        sc_x = max(0, int(ox - 8))
        sc_y = max(0, int(top))
        sc_w = max(1, int(ow + 16))
        sc_h = max(1, int(view_h))
        rl.begin_scissor_mode(sc_x, sc_y, sc_w, sc_h)
        y0 = top + 6.0 * sc - sy
        for idx, (ln, is_hdr) in enumerate(lines):
            ly = y0 + idx * line_h
            if ly + line_h < top - 4.0:
                continue
            if ly > top + view_h + 4.0:
                break
            if not ln:
                continue
            col = C(config.GOLD) if is_hdr else C(config.TEXT, 0.92)
            text(f, ln, ox, ly, body_fs, col, spacing=0.9, shadow=False)

        # Subtle top/bottom lacquer scroll fade indicators when overflow extends past viewport
        fade_h = int(max(12.0, 22.0 * sc))
        if sy > 2.0:
            rl.draw_rectangle_gradient_v(
                sc_x, sc_y, sc_w, fade_h,
                rl.Color(18, 16, 18, 175), rl.Color(18, 16, 18, 0),
            )
        if sy < max_scroll - 2.0:
            rl.draw_rectangle_gradient_v(
                sc_x, sc_y + sc_h - fade_h, sc_w, fade_h,
                rl.Color(18, 16, 18, 0), rl.Color(18, 16, 18, 175),
            )
        rl.end_scissor_mode()

        # Theme-fitting wood-lacquer & Frutiger Aero glass scrollbar
        track, thumb = self._scrollbar_rects(stage, top, view_h, content_h, max_scroll, sc)
        draw_aero_scrollbar(track, thumb, hover=self._sb_hover, sc=sc, accent=config.CYAN_ACCENT)
