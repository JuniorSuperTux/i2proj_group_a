"""Global, music, and sound-effect volume levels, persisted in the XDG/OS config dir."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import config

PATH = Path(config.AUDIO_CONFIG_PATH)


class _State:
    master: float = 1.0
    music: float = 1.0
    sfx: float = 1.0


state = _State()


def _clamp(v) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return 1.0


def set_master(v: float) -> float:
    state.master = _clamp(v)
    return state.master


def set_music(v: float) -> float:
    state.music = _clamp(v)
    return state.music


def set_sfx(v: float) -> float:
    state.sfx = _clamp(v)
    return state.sfx


def effective_music() -> float:
    return state.master * state.music


def effective_sfx() -> float:
    return state.master * state.sfx


def load(path: Path | None = None) -> None:
    target = PATH if path is None else Path(path)
    if str(target) == config.AUDIO_CONFIG_PATH:
        config.migrate_legacy_file(config.LEGACY_AUDIO_CONFIG_PATH, str(target))
    try:
        d = json.loads(target.read_text(encoding="utf-8"))
        state.master = _clamp(d.get("master", 1.0))
        state.music = _clamp(d.get("music", 1.0))
        state.sfx = _clamp(d.get("sfx", 1.0))
    except Exception:
        pass


def save(path: Path | None = None) -> None:
    target = PATH if path is None else Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(
                {
                    "master": round(state.master, 3),
                    "music": round(state.music, 3),
                    "sfx": round(state.sfx, 3),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except OSError:
        pass


load()
