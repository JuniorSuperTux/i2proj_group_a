# XIANQI: CHAOS

Two-player LAN Chinese chess on two floating wooden plateaus. Every capture becomes a third-person 3D duel, and the
duel decides whether the capture succeeds.

Developer notes (code map, rules for changes, fighter kits, netcode, asset pipeline) are in [CLAUDE.md](CLAUDE.md).

## Run

Needs Python 3.12.

```bash
py -3.12 -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/python main.py
```

The first launch asks for a graphics preset. You can change it later in Settings.

## Play over LAN

1. One player opens **HOST LOBBY** and picks the battlefield (SEA / SKY / LAVA), ruleset, side, piece style and match timer. SKY also has a CHRISTMAS switch, which only changes the look.
2. The other opens **JOIN LOBBY** and picks the lobby from the list, or types `ip[:port]`.

Allow UDP **47800** (game) and **47777** (lobby discovery) through the firewall. There is no single-player mode.

## Controls

Keys can be changed in Settings → Input.

| Board | |
| --- | --- |
| Left mouse | click a piece then a target, or drag and drop |
| Right mouse (hold) / wheel | orbit / zoom |
| V / R | flip the view / reset the camera |
| T | chat |

| Duel | |
| --- | --- |
| Mouse / WASD / Space | aim / move / jump (twice for a double jump) |
| Left mouse / E / Q | basic attack / special / ultimate |
| Shift | dash |
| Right mouse or Tab | lock on to the opponent |

Esc pauses the board and releases the mouse in a duel. F1 combat help, F2 FXAA, F3 FPS, F4 global illumination, F5 HDR,
F11 fullscreen.

## Rules in short

* **CHAOS** (default): the General, Advisor and Elephant can go anywhere on the board. A Soldier that reaches the far
  edge becomes a **Dragon**, which slides in all 8 directions.
* **STANDARD**: normal Xiangqi movement.
* In CHAOS, dropping a piece off the board throws it away and uses your turn. Throwing away your General loses the game.
* You win by capturing the enemy General. The two Generals may face each other; one can capture the other down an open column.
* A duel lasts up to 3 minutes. If time runs out, the attacker wins. If the attacker loses, the attacking piece is
  destroyed. Either way the turn passes.
* A player who disconnects during a duel has 10 seconds to come back.

## Development

```bash
.venv/Scripts/python -m unittest discover -s tests -t .                          # tests
.venv/Scripts/python main.py --battle-sandbox general:queen --battlefield lava   # duel against the AI
.venv/Scripts/python main.py --smoke shots/                                      # screenshots of every screen
.venv/Scripts/python main.py --bench                                             # duel frame times
```

See [CLAUDE.md](CLAUDE.md) for the other tools and options.
