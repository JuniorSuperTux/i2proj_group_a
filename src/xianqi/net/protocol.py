"""Wire protocol: compact JSON messages over ENet.

Channel 0 is reliable + ordered (lobby, moves, results). Channel 1 is
unreliable (cursor / hover presence), so it never stalls board actions.

Authority model: the host (Red) owns the canonical `Match`. The client sends
MOVE_REQ; the host validates with the shared rules engine and answers with
MOVE (applied, includes the resulting state hash) or MOVE_REJECT (with a full
SYNC payload so the client can roll back its optimistic prediction).

Arena duels (CLAUDE.md Section 15): a capture is not applied straight away.
The host answers it with DUEL_START, both machines fight the duel (host-
authoritative 60 Hz simulation; client inputs DUEL_IN and host snapshots
DUEL_SNAP on the unreliable channel; clashes / hits / the result on the
reliable channel), then the host commits the capture as an ordinary MOVE whose
code carries the outcome ('fxfytxty' = attacker won, 'fxfytxtyL' = attacker
lost). A client that drops mid-duel reconnects with HELLO{resume: token}.
"""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 3  # v2: sea-cast codes 'D<x><y>'; v3: arena duels + resume
GAME_ID = "XQCHAOS"

CH_RELIABLE = 0
CH_UNRELIABLE = 1
CHANNELS = 2

MAX_MESSAGE_BYTES = 64 * 1024
MAX_NAME_LEN = 20
MAX_CHAT_LEN = 180


class T:
    """Message type tags."""

    HELLO = "hello"              # c->h {ver, name, resume?}
    WELCOME = "welcome"          # h->c {side, host_name, resumed?}
    REJECT = "reject"            # h->c {reason}
    START = "start"              # h->c {start_fen, moves, env, token}
    MOVE_REQ = "move_req"        # c->h {mv, ply}
    MOVE = "move"                # h->c {mv, ply, hash}
    MOVE_REJECT = "move_reject"  # h->c {reason, start_fen, moves}
    SYNC_REQ = "sync_req"        # c->h {}
    SYNC = "sync"                # h->c {start_fen, moves}
    HOVER = "hover"              # both {sel, cur}   (unreliable)
    RESIGN = "resign"            # both {side}
    REMATCH_REQ = "rematch_req"  # both {}
    REMATCH_ACCEPT = "rematch_ok"  # both {}
    CHAT = "chat"                # both {text}
    BYE = "bye"                  # both {}
    CLOCK = "clock"              # h->c {r, b, active} (authoritative chess clock sync)
    TIMEOUT = "timeout"          # h->c {loser, r, b}  (reliable timeout loss)
    # Arena duel (CLAUDE.md Section 15)
    DUEL_START = "d_start"       # h->c {id, mv, ply, seed, env}                  reliable
    DUEL_READY = "d_ready"       # c->h {id}                                      reliable (assets loaded)
    DUEL_GO = "d_go"             # h->c {id}                                      reliable (countdown starts)
    DUEL_IN = "d_in"             # c->h {id, q, m, y, c, b, h, a, p, v, e, sk, dl} unreliable, 60 Hz+
    DUEL_SNAP = "d_snap"         # h->c {id, k, ts, tr, el, f, hp, u, o, a, ep, own} unreliable, 60 Hz
    DUEL_EV = "d_ev"             # h->c {id, e, ...}                              reliable (clash / hit / shell / ent_sync)
    DUEL_END = "d_end"           # h->c {id, winner, reason}                      reliable


class ProtocolError(ValueError):
    pass


def encode(msg: dict[str, Any]) -> bytes:
    if "t" not in msg:
        raise ProtocolError("message missing type tag")
    data = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_MESSAGE_BYTES:
        raise ProtocolError("message too large")
    return data


def decode(data: bytes) -> dict[str, Any]:
    if len(data) > MAX_MESSAGE_BYTES:
        raise ProtocolError("message too large")
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"undecodable message: {exc}") from exc
    if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
        raise ProtocolError("message must be an object with a string 't'")
    return msg


def clean_name(name: Any) -> str:
    if not isinstance(name, str):
        return "Player"
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[:MAX_NAME_LEN] or "Player"


def clean_chat(text: Any) -> str:
    """Sanitize a chat message: strip control characters, collapse whitespace runs, clamp length."""
    if not isinstance(text, str):
        return ""
    cleaned = "".join(" " if ch in "\r\n\t" else ch for ch in text if ch.isprintable() or ch in "\r\n\t")
    cleaned = cleaned.strip()
    if len(cleaned) > MAX_CHAT_LEN:
        cleaned = cleaned[:MAX_CHAT_LEN].rstrip()
    return cleaned


def square_or_none(v: Any):
    """Validate an [x, y] board coordinate coming off the wire."""
    if (
        isinstance(v, (list, tuple))
        and len(v) == 2
        and all(isinstance(c, int) and not isinstance(c, bool) for c in v)
        and 0 <= v[0] <= 8
        and 0 <= v[1] <= 9
    ):
        return int(v[0]), int(v[1])
    return None


# -- constructors -----------------------------------------------------------
def hello(name: str, resume: str = "") -> dict:
    msg = {"t": T.HELLO, "ver": PROTOCOL_VERSION, "name": clean_name(name)}
    if resume:
        msg["resume"] = str(resume)[:32]
    return msg


def welcome(side: int, host_name: str, resumed: bool = False, env: str | None = None,
            piece_style: str | None = None, timer_minutes: int | None = None,
            christmas: bool | None = None) -> dict:
    msg = {"t": T.WELCOME, "side": side, "host_name": clean_name(host_name)}
    if resumed:
        msg["resumed"] = True
    if env is not None:
        msg["env"] = clean_env(env)
    if piece_style is not None:
        msg["piece_style"] = clean_piece_style(piece_style)
    if timer_minutes is not None:
        msg["timer_minutes"] = clean_timer_minutes(timer_minutes)
    if christmas is not None:
        msg["christmas"] = bool(christmas)
    return msg


def reject(reason: str) -> dict:
    return {"t": T.REJECT, "reason": reason}


BATTLEFIELDS = ("sea", "sky", "lava")
PIECE_STYLES = ("text", "icon")
TIMER_OPTIONS: tuple[int, ...] = (0, 3, 5, 10, 15, 20)  # minutes; 0 = disabled


def clean_env(v) -> str:
    v = str(v).lower() if isinstance(v, str) else ""
    return v if v in BATTLEFIELDS else "sea"


def clean_piece_style(v) -> str:
    v = str(v).lower() if isinstance(v, str) else ""
    return v if v in PIECE_STYLES else "text"


def clean_timer_minutes(v) -> int:
    if isinstance(v, bool):
        return 0
    try:
        m = int(v)
    except (ValueError, TypeError):
        return 0
    return m if m in TIMER_OPTIONS else 0


def format_timer_label(minutes: int) -> str:
    m = clean_timer_minutes(minutes)
    return "DISABLED" if m <= 0 else f"{m} MIN"


def start(start_fen: str, moves: list[str], env: str = "sea", token: str = "", unrestricted: bool = True,
          guest_side: int = 1, piece_style: str = "text", timer_minutes: int = 0,
          christmas: bool = False) -> dict:
    return {
        "t": T.START,
        "start_fen": start_fen,
        "moves": list(moves),
        "env": clean_env(env),
        "token": token,
        "unrestricted": bool(unrestricted),
        "side": int(guest_side),
        "piece_style": clean_piece_style(piece_style),
        "timer_minutes": clean_timer_minutes(timer_minutes),
        "christmas": bool(christmas),
    }


def move_req(mv: str, ply: int) -> dict:
    return {"t": T.MOVE_REQ, "mv": mv, "ply": ply}


def move(mv: str, ply: int, state_hash: str, clock: tuple[float, float] | None = None) -> dict:
    msg = {"t": T.MOVE, "mv": mv, "ply": ply, "hash": state_hash}
    if clock is not None:
        msg["clock"] = [round(max(0.0, float(clock[0])), 2), round(max(0.0, float(clock[1])), 2)]
    return msg


def move_reject(reason: str, start_fen: str, moves: list[str], clock: tuple[float, float] | None = None) -> dict:
    msg = {"t": T.MOVE_REJECT, "reason": reason, "start_fen": start_fen, "moves": list(moves)}
    if clock is not None:
        msg["clock"] = [round(max(0.0, float(clock[0])), 2), round(max(0.0, float(clock[1])), 2)]
    return msg


def sync(start_fen: str, moves: list[str], clock: tuple[float, float] | None = None) -> dict:
    msg = {"t": T.SYNC, "start_fen": start_fen, "moves": list(moves)}
    if clock is not None:
        msg["clock"] = [round(max(0.0, float(clock[0])), 2), round(max(0.0, float(clock[1])), 2)]
    return msg


def clock_sync(red_s: float, black_s: float, active_side: int) -> dict:
    return {
        "t": T.CLOCK,
        "r": round(max(0.0, float(red_s)), 2),
        "b": round(max(0.0, float(black_s)), 2),
        "active": int(active_side),
    }


def timeout(loser_side: int, red_s: float, black_s: float) -> dict:
    return {
        "t": T.TIMEOUT,
        "loser": int(loser_side),
        "r": round(max(0.0, float(red_s)), 2),
        "b": round(max(0.0, float(black_s)), 2),
    }


def hover(sel, cur) -> dict:
    return {"t": T.HOVER, "sel": list(sel) if sel else None, "cur": list(cur) if cur else None}


def resign(side: int) -> dict:
    return {"t": T.RESIGN, "side": side}


def chat(text: str) -> dict:
    return {"t": T.CHAT, "text": clean_chat(text)}


def simple(tag: str) -> dict:
    return {"t": tag}


# -- arena duel ---------------------------------------------------------------
def clean_bgm(v) -> str:
    """Sanitize a synced BGM track key coming off the wire (e.g. 'combat/lava/city_crisis')."""
    if not isinstance(v, str):
        return ""
    s = v.strip()
    if not s or len(s) > 96 or ".." in s or "\\" in s:
        return ""
    return "".join(ch for ch in s if ch.isprintable() and ch not in "\r\n\t")


def duel_start(duel_id: int, mv: str, ply: int, seed: int, env: str, bgm: str = "") -> dict:
    msg = {"t": T.DUEL_START, "id": duel_id, "mv": mv, "ply": ply, "seed": seed, "env": clean_env(env)}
    track = clean_bgm(bgm)
    if track:
        msg["bgm"] = track
    return msg


def duel_simple(tag: str, duel_id: int) -> dict:
    return {"t": tag, "id": duel_id}


def duel_end(duel_id: int, winner: str, reason: str) -> dict:
    return {"t": T.DUEL_END, "id": duel_id, "winner": "attacker" if winner == "attacker" else "defender",
            "reason": str(reason)[:40]}


def finite(v, default: float = 0.0, lo: float = -1e4, hi: float = 1e4) -> float:
    """Clamp a number coming off the wire (rejects NaN / inf / non-numbers)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    if v != v:  # NaN
        return default
    return max(lo, min(hi, float(v)))
