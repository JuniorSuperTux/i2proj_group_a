"""Wire protocol: compact JSON messages over ENet.

Channel 0 is reliable + ordered (lobby, moves, results). Channel 1 is
unreliable (cursor / hover presence), so it never stalls board actions.

Authority model: the host (Red) owns the canonical `Match`. The client sends
MOVE_REQ; the host validates with the shared rules engine and answers with
MOVE (applied, includes the resulting state hash) or MOVE_REJECT (with a full
SYNC payload so the client can roll back its optimistic prediction).
"""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 2  # v2: sea-cast action codes 'D<x><y>'
GAME_ID = "XQCHAOS"

CH_RELIABLE = 0
CH_UNRELIABLE = 1
CHANNELS = 2

MAX_MESSAGE_BYTES = 64 * 1024
MAX_NAME_LEN = 20


class T:
    """Message type tags."""

    HELLO = "hello"              # c->h {ver, name}
    WELCOME = "welcome"          # h->c {side, host_name}
    REJECT = "reject"            # h->c {reason}
    START = "start"              # h->c {start_fen, moves, env}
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
def hello(name: str) -> dict:
    return {"t": T.HELLO, "ver": PROTOCOL_VERSION, "name": clean_name(name)}


def welcome(side: int, host_name: str) -> dict:
    return {"t": T.WELCOME, "side": side, "host_name": clean_name(host_name)}


def reject(reason: str) -> dict:
    return {"t": T.REJECT, "reason": reason}


BATTLEFIELDS = ("sea", "sky", "lava")


def clean_env(v) -> str:
    v = str(v).lower() if isinstance(v, str) else ""
    return v if v in BATTLEFIELDS else "sea"


def start(start_fen: str, moves: list[str], env: str = "sea") -> dict:
    return {"t": T.START, "start_fen": start_fen, "moves": list(moves), "env": clean_env(env)}


def move_req(mv: str, ply: int) -> dict:
    return {"t": T.MOVE_REQ, "mv": mv, "ply": ply}


def move(mv: str, ply: int, state_hash: str) -> dict:
    return {"t": T.MOVE, "mv": mv, "ply": ply, "hash": state_hash}


def move_reject(reason: str, start_fen: str, moves: list[str]) -> dict:
    return {"t": T.MOVE_REJECT, "reason": reason, "start_fen": start_fen, "moves": list(moves)}


def sync(start_fen: str, moves: list[str]) -> dict:
    return {"t": T.SYNC, "start_fen": start_fen, "moves": list(moves)}


def hover(sel, cur) -> dict:
    return {"t": T.HOVER, "sel": list(sel) if sel else None, "cur": list(cur) if cur else None}


def resign(side: int) -> dict:
    return {"t": T.RESIGN, "side": side}


def simple(tag: str) -> dict:
    return {"t": tag}
