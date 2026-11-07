# XIANQI: CHAOS

Chinese Chess on two floating wooden plateaus over a dark river, with LAN multiplayer.
The full design spec is in [CLAUDE.md](CLAUDE.md).

## Run

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # pyenet: pip install ./pyenet if no wheel
.venv/Scripts/python main.py            # main menu
.venv/Scripts/python main.py --local    # straight into a hot-seat board
.venv/Scripts/python main.py --smoke shots/   # automated screen tour + screenshots
.venv/Scripts/python -m unittest discover -s tests -t .
```

Keys: LMB select/move · RMB-drag orbit · wheel zoom · V flip view · R reset view · Esc menu ·
F2 FXAA · F3 FPS · F11 borderless fullscreen.

LAN: **START LOBBY** hosts as Red on UDP 47800 and broadcasts beacons on UDP 47777;
**JOIN LOBBY** lists lobbies found on the network (or type `ip[:port]`). Allow both ports through the firewall.

## Layout

```
main.py                     entry point / CLI flags
assets/shaders/             GLSL 330 shaders (Section 9) + procedural texture bakers
src/xianqi/
  config.py                 spec constants: palette, board layout, light, ports
  game/                     pure rules engine (no raylib/network): pieces, board/FEN, rules, match, arena matrix, kits
  net/                      protocol (JSON over ENet), Host/Client sessions, LAN discovery, match links
  render/                   GL helpers, baked assets + spotlight shadow map, board view, debris, menu disc physics
  ui/                       fonts (TTC-aware loader), frameless widgets, title, rules mini-board
  scenes/                   main menu, host lobby, join lobby, rules & tutorial, game board
  core/                     app loop (MSAA + optional FXAA), scene manager, profile
tests/                      rules + protocol/session/discovery loopback tests
```

### Multiplayer model
The host (Red) owns the authoritative `Match`. The client sends `MOVE_REQ`; the host validates with the
shared rules engine and replies `MOVE` (with a state hash) or `MOVE_REJECT` (full move list for resync).
The client applies its own moves optimistically and rolls back on reject or hash mismatch. Cursor/selection
presence travels on an unreliable channel so it never delays board actions.

### Variant rules implemented (Section 8)
Unbounded General/Advisor, river-crossing Elephant, Soldier → Queen promotion (Queen slides in 8 directions),
Flying General capture down an open file with the red target-ring hint, win by capturing the General.
Captures announce the battle arena from the Section 4 matrix; `Match.apply(resolver=...)` is the hook for
the 3D arena duel, which currently resolves instantly in the attacker's favour.
