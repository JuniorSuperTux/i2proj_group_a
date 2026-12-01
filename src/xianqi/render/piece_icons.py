"""Minimalist Bauhaus icon graphics loader for every Xianqi piece.

Loads the pre-rendered 4x-supersampled PNG overlays from
``assets/textures/piece_icons/`` for board discs, floating menu/lobby discs,
battle overhead talismans, and 3D battle back emblems.
"""

from __future__ import annotations

import os
from functools import lru_cache

from PIL import Image

from .. import config
from ..game.pieces import Kind, Side

ICON_DIR = os.path.join(config.ASSET_DIR, "textures", "piece_icons")


@lru_cache(maxsize=64)
def _load_rgba(folder: str, filename: str, size: int) -> Image.Image:
    path = os.path.join(ICON_DIR, folder, filename)
    with Image.open(path) as im:
        rgba = im.convert("RGBA")
        if rgba.size != (size, size):
            rgba = rgba.resize((size, size), Image.Resampling.LANCZOS)
        return rgba


def icon_mask(kind: Kind, size: int = 512) -> Image.Image:
    """Return the grayscale alpha mask for `kind` at `size` x `size`."""
    slug = kind.name.lower()
    return _load_rgba("masks", f"{slug}.png", size).getchannel("A")


def build_piece_icon_image(kind: Kind, side: Side, size: int = 512) -> Image.Image:
    """Load the RGBA double-ring inlay overlay image for a piece disc in icon mode."""
    slug = kind.name.lower()
    side_tag = "red" if side is Side.RED else "black"
    return _load_rgba("disc", f"{slug}_{side_tag}.png", size).copy()


def build_overhead_icon_image(kind: Kind, size: int = 256) -> Image.Image:
    """Load the pure-white RGBA icon mask for the battle overhead talisman shader."""
    slug = kind.name.lower()
    return _load_rgba("overhead", f"{slug}.png", size).copy()


def build_back_emblem_icon_image(kind: Kind, size: int = 512) -> Image.Image:
    """Load the pure-white RGBA double-ring + icon mask for the 3D battle back-emblem shader."""
    slug = kind.name.lower()
    return _load_rgba("back_emblem", f"{slug}.png", size).copy()
