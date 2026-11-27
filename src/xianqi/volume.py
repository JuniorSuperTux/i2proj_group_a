"""Music / effects volume levels, saved to ~/.xianqi_audio.json."""
from __future__ import annotations

import json
from pathlib import Path

PATH = Path.home() / ".xianqi_audio.json"


class _State:
    music = 1.0
    sfx = 1.0


state = _State()


def _clamp(v) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return 1.0


def load() -> None:
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        state.music = _clamp(d.get("music", 1.0))
        state.sfx = _clamp(d.get("sfx", 1.0))
    except Exception:
        pass


def save() -> None:
    try:
        PATH.write_text(json.dumps({"music": round(state.music, 3), "sfx": round(state.sfx, 3)}),
                        encoding="utf-8")
    except Exception:
        pass


load()
