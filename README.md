# XIANQI: CHAOS

Chinese Chess on two floating wooden plateaus over a dark river, with LAN multiplayer.
The full design spec is in [CLAUDE.md](CLAUDE.md).

## Run

```bash
py -3.12 -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Python 3.12: pyenet ships wheels for it
.venv/Scripts/python main.py            # main menu
.venv/Scripts/python main.py --smoke shots/   # automated screen tour + screenshots
.venv/Scripts/python main.py --battle-sandbox general:queen --battlefield lava   # dev: 3D arena duel sandbox
.venv/Scripts/python -m unittest discover -s tests -t .
```

Two-player LAN only (no single-player mode). Keys: LMB click-to-select or drag & drop
(a reticle shows where a dragged piece will land; it only moves if released close to a legal move, otherwise
it returns; dropping or clicking off the board casts the piece overboard — the General too, which loses the game) · RMB-drag orbit · wheel zoom · V flip view · R reset view · Esc menu ·
F2 FXAA · F3 FPS · F11 borderless fullscreen.

Battlefields: the host picks **SEA / SKY / LAVA** in START LOBBY (main menu backdrop: click the footer or press B);
each has its own fall animation. Shatter residue stays on the plateaus for the whole round.

LAN: **START LOBBY** hosts as Red on UDP 47800 and broadcasts beacons on UDP 47777;
**JOIN LOBBY** lists lobbies found on the network (or type `ip[:port]`). Allow both ports through the firewall.

Every capture becomes a third-person 3D arena duel (CLAUDE.md 15): mouse aim · WASD move · Space jump · LMB basic ·
E special · Q ultimate · RMB block / Shift dash (reserved) · Esc releases the mouse. The host simulates, the guest
predicts; a dropped guest has 10 s to reconnect before forfeiting.
Developer tools: `--battle-sandbox you:enemy` (vs AI; C clash test, B AI, G hitboxes) and
`--net-test host|client DIR --port N` (scripted two-process LAN duel run).

## Layout

```
main.py                     entry point / CLI flags
assets/shaders/             GLSL 330 shaders (Section 9) + procedural texture bakers
assets/models, assets/anims rigged characters, weapons, animation-only clips + manifest.json (generated)
assets/blender/             generated Blender source scene
tools/blender/              Blender MCP pipeline that generates the character assets (CLAUDE.md 14.1)
src/xianqi/
  config.py                 spec constants: palette, board layout, light, ports
  game/                     pure rules engine (no raylib/network): pieces, board/FEN, rules, match, arena matrix, kits
  battle/                   arena duel: round state, HUD, test arena, duel scene + net drivers, camera (CLAUDE.md 13, 15)
  combat/                   fighters, clash engine (SAT OBBs, hit-stop), Verlet chains (CLAUDE.md 14)
  net/                      protocol (JSON over ENet), Host/Client sessions, LAN discovery, match links
  render/                   GL helpers, baked assets + spotlight shadow map, board view, debris, menu disc physics,
                            skinned characters + combat VFX
  ui/                       fonts (TTC-aware loader), frameless widgets, title, rules mini-board
  scenes/                   boot (shader precompile), main menu, host/join lobby, rules & tutorial, game board
  core/                     app loop (MSAA + optional FXAA), scene manager, profile
tests/                      rules + protocol/session/discovery loopback tests
```

### Multiplayer model
The host (Red) owns the authoritative `Match`. The client sends `MOVE_REQ`; the host validates with the
shared rules engine and replies `MOVE` (with a state hash) or `MOVE_REJECT` (full move list for resync).
The client applies its own moves optimistically and rolls back on reject or hash mismatch. Cursor/selection
presence travels on an unreliable channel so it never delays board actions.

### Variant rules implemented (Section 8)
Unbounded General/Advisor, river-crossing Elephant, sea casts (Section 11.3, wire code `D<x><y>`), Soldier → Queen promotion (Queen slides in 8 directions),
Flying General capture down an open file with the red target-ring hint, win by capturing the General.
Captures announce the battle arena from the Section 4 matrix; `Match.apply(resolver=...)` is the hook for
the 3D arena duel: online, the host answers a capture with DUEL_START, both machines fight it out, and the verdict
comes back as the capture move (`fxfytxtyL` when the attacker lost). The offline `LocalLink` test harness still
resolves captures instantly.
