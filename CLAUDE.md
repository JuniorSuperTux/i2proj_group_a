# XIANQI: CHAOS

Two-player LAN Chinese chess on two floating wooden plateaus. Every capture becomes a third-person 3D arena duel, and the duel decides whether the capture succeeds. There is no single-player mode in the UI.

This file describes the game **as it is now**. Code is the source of truth for numbers. If this file and the code disagree, trust the code and fix this file.

**Stack:** Python 3.12, `raylib` 6.2.0.0 (through `pyray` and `raylib` cffi), `pyenet` (UDP), NumPy, Pillow, GLSL 330.

---

## 1. Commands

Run from the repository root (Windows paths; use `.venv/bin/python` elsewhere).

```bash
.venv/Scripts/python main.py                                   # the game
.venv/Scripts/python -m unittest discover -s tests -t .        # all tests (~10 s, no window needed)
.venv/Scripts/python -m unittest tests.test_kits               # one module
.venv/Scripts/python main.py --battle-sandbox general:queen --battlefield lava --arena riverside
.venv/Scripts/python main.py --smoke shots/                    # tour of every screen, saves screenshots
.venv/Scripts/python main.py --bench 8 [--profile FILE]        # duel frame time for every piece
.venv/Scripts/python main.py --net-test host DIR --port 47850  # two-process LAN duel test; run a second
.venv/Scripts/python main.py --net-test client DIR --port 47850  # process as the client
```

* **Packaging:** `python tools/package/build.py` (needs `pyinstaller`) writes a ready-to-run download to `dist/`, without `assets/blender`. PyInstaller only builds for the system it runs on: the Windows, Mac and Linux programs come from `.github/workflows/package.yml` and get their assets with `build.py --assemble FILE`. `main.py --check` loads every library and exits.
* Other flags: `--rules`, `--fighters`, `--host`, `--join`, `--name`, `--size 1920x1080`, `-v`.
* Piece keys: `general advisor elephant horse chariot cannon soldier queen`. Arenas: `imperial_palace riverside scarred_land`.
* **Sandbox debug keys:** `1/2` damage you / enemy, `3/4` heal, `U` +25 ult, `O` heal pill, `T` skip 30 s, `B` sparring AI on/off, `C` parry test, `G` hit boxes, `F1` help line, `ENTER` rematch.
* The sandbox is a developer tool. Do not link it from the menus.

---

## 2. Rules for Changing Code

* **Balance numbers** live in two places only: HP and ultimate cost in `game/kits.py`, everything else in `battle/data.py` (`KIT` and the constants around it).
  * The Fighters page text in `ui/skill_showcase.py` (`SHOWCASE_META`) is hand-written. Update it, and the tests that assert balance values, in the same change.
* **`game/` stays pure:** no raylib or network imports.
* **The host decides.** Damage, cooldowns, ultimate cost and results are authoritative on the host only. Guests run the same code for prediction and visuals.
* **Every hit goes through `CombatEngine.damage()`**, so boosts, dash reduction, invulnerability, gauge gain, knockback, stun and burn all apply. The one exception is damage over time (burns, burning ground, lava), which `_floor_damage()` handles.
* **Anything read off the wire is untrusted.** Clean it with the helpers in `net/protocol.py` (`finite`, `clean_*`, `square_or_none`).
* **Keys are rebindable.** Read input through `core/inputs.py` actions and show `binds.label(...)`; never hard-code a key or its name in the UI. Only the sandbox debug keys are fixed.
* **Graphics settings apply to everything.** New effects must respect the quality tier (`u_quality`), `u_hdrMode`, `u_rayTracing` and `render_scale`. The 2D UI always renders at native resolution.
* **No stalls on the main thread.** Decode, synthesize and parse in `CombatPreloader` (`core/app.py`) or in the boot steps, and compile shaders incrementally.
* **Generated assets:** do not hand-edit `assets/anims`, `assets/models/characters`, `assets/models/weapons`, `assets/models/props` or `manifest.json`. Change `tools/blender/` and re-export (Section 9).
* **Clip timing:** the active hit frames in `combat/fighter.py` (`WINDOWS`, `SWORD_WINDOWS`, `CSWORD_WINDOWS`) mirror the Blender scripts. Change both together.

### Pitfalls

* A cffi struct field such as `material.shader` is a **live view**, not a copy. When swapping shaders temporarily, keep the `ShaderProgram` objects and restore from them.
* `raylib.rl` does not expose the `RL_*` macros (e.g. `RL_QUADS`); take them from `pyray`.
* `fonts.glyph` contains only the piece and river characters. Other CJK text drawn with it turns into garbage.
* GLSL: do not name a function `noise1`–`noise4` (reserved, fails on macOS), and avoid non-constant array initializers. `tests/test_graphics_and_audit.py` checks this, and runs `glslangValidator` when it is installed.
* Offscreen passes (shadow maps, render textures) belong in `Scene.prepare_world()`, never inside another render target.
* Windows opens its audio device slowly. It is opened once and closed only in `App.shutdown()`.
* The raylib build plays Ogg **Vorbis**, not Opus.

---

## 3. Code Map

```
main.py               CLI flags; picks the dedicated GPU on hybrid laptops
src/xianqi/
  config.py           palette, board layout, light, ports, per-user config paths
  music.py, volume.py background music; master / music / SFX volumes
  game/               pure rules: pieces, board/FEN, move generation, Match, arena matrix, kits (HP, ult cost)
  net/                protocol (JSON over ENet), Host/Client sessions, LAN discovery, match links
  core/               app shell and post-processing, scene manager, inputs, profile, quality presets, HDR
  scenes/             boot, main_menu, host_lobby, join_lobby, game (board), rules, fighters, settings, licenses
  ui/                 widgets, fonts, title, music HUD, board chat, skill showcase, mini-board, slider
  render/             shared GPU assets, board view, characters, VFX, weather, clocks, transitions, debris
  battle/             duel: data (balance), state (round), duel (sim + drivers), scene, hud, camera, terrain,
                      arena_view, backdrop_world, barrier_band, water, lava_bubbles, back_emblem
  combat/             fighter (state machine + physics), engine (hits, parry, skills), entities (skill objects),
                      verlet, obb, mathx, audio
  tools/              smoke tour, benchmark, two-process net test
tools/blender/        asset pipeline          tools/audio/   sound-effect builders
assets/               shaders, models, anims, textures, fonts, sounds, music, blender sources
tests/                unittest suite
```

`SPECS.md` and `Combat Physics Specs.md` are old design documents, kept for history only.

### Old section numbers in comments

Code comments cite sections of the **previous** version of this file, e.g. `CLAUDE.md 17.2`, `Section 8.2`, `(23)`. They do not match the sections here.

* Numbers up to 19: read them with `git show df02f8a:CLAUDE.md`. Later changes override much of that text.
* Bare numbers from 20 to 34 are later revisions that were never written up; the comment is the only record.
* Do not add new section numbers to comments. Explain the reason instead.

---

## 4. Board Game

### Movement (`game/rules.py`)

The host picks a ruleset. **CHAOS** (default, `unrestricted=True`):

| Piece | Movement |
| --- | --- |
| 帥/將 General | 1 step orthogonally anywhere; may capture the enemy General down an open column |
| 仕/士 Advisor | 1 step diagonally anywhere |
| 相/象 Elephant | 2 steps diagonally, blocked by a piece in between; may cross the river |
| 傌/馬 Horse, 俥/車 Chariot, 炮/包 Cannon | standard Xiangqi |
| 兵/卒 Soldier | 1 step forward, also sideways after the river; promotes on the enemy baseline |
| 龍 Dragon | promoted Soldier; slides any distance in all 8 directions |

* The promoted piece is `Kind.QUEEN` / `"queen"` in code and assets but **Dragon** in the UI.
* **STANDARD** keeps Generals and Advisors in the palace and Elephants on their side, with no promotion and no casting pieces overboard.
* You win by capturing the General. Being in check is legal. A side with no moves loses; 120 plies without a capture is a draw.
* Facing Generals only show a red target ring. Nothing happens until a player makes the capture.

### Input

* Click a piece and then a target, or drag and drop.
* A drop counts only within `SNAP_RADIUS` (0.42) of a legal square; otherwise the piece returns. A reticle shows the landing square.
* **Overboard (CHAOS only):** dropping or clicking outside the board outline casts the piece off and uses the turn. Casting off the General loses the game.

### Move codes

`fxfytxty` = move or won capture, `fxfytxtyL` = the attacker lost the duel, `D<x><y>` = cast overboard. Every change goes through `Match.apply*()`, so both machines replay to the same `state_hash()`.

### Match options

The host chooses battlefield (SEA / SKY / LAVA), ruleset, own side, piece style (Chinese text or icons) and match timer (off, 3, 5, 10, 15, 20 min). SKY also has a CHRISTMAS on/off switch. Joiners receive these in `START`.

* The host owns the chess clock. It runs only while the board is live, not during duels. Low-time warnings play, and running out loses.
* **Board chat** (`T`) exists only on the board. While it is open it takes all keyboard and pointer input. Messages are limited to 180 characters and 6 per 4 s.

---

## 5. Networking

* ENet on UDP **47800** (falls back to +1…+9); LAN discovery beacons on UDP **47777**; or join by `ip[:port]`.
* Channel 0 is reliable (moves, duel events, results, chat). Channel 1 is unreliable (cursor, duel input and snapshots).
* `PROTOCOL_VERSION` is in `net/protocol.py`. Raise it when a change breaks older clients.
* The scene never changes `link.match` directly. It calls `submit_move()`, `submit_drown()` or `resign()` and reads `poll()` events.
* **Board moves:** the guest predicts its own non-capture moves and rolls back if the host rejects them or the state hash differs. Captures are never predicted.

### Duel flow

1. The host validates the capture and sends `d_start` (move, seed, battlefield, music track). Both machines open `DuelScene`.
2. The guest answers `d_ready`, the host sends `d_go`, and both start the intro and countdown together.
3. The host sends `d_end`, then commits the capture as an ordinary `MOVE`. The turn passes whoever won.

### Duel netcode (`battle/duel.py`)

* The host simulates both fighters. Input (`d_in`) and snapshots (`d_snap`) both run at 60 Hz.
* **The guest owns its movement.** It reports position and velocity; the host checks them against terrain and a speed budget. When the host pushes the guest's fighter (knockback, stun, clash), it raises an *authority epoch* and the guest snaps to the host state.
* Button presses are cumulative counters, so lost packets do not lose presses.
* The opponent is drawn from an adaptive jitter buffer. Guest hits are lag-compensated, up to 250 ms.
* The host spawns skill entities and floor marks and sends them as `d_ev`; the guest rebuilds them with `entities.make()`.
* **Disconnects:** 0.75 s of silence freezes the duel, the guest re-dials with its resume token, and after 10 s the silent side loses (the duel if the board link is still open, otherwise the game).

---

## 6. Arena Duels

### Round (`battle/state.py`)

* 3:00 per round. Reducing the opponent to 0 HP wins. **If time runs out, the attacker wins.**
* **Pickups** (at most 2 of each): a heal pill every 20 s (+35 HP), and a soda can every 15 s (7 s of ×1.3 damage dealt, ×0.7 damage taken, ×1.1 speed).

### Arenas (`game/arena.py`, `battle/terrain.py`)

| Capture square | Arena |
| --- | --- |
| Either palace: X 3–5, Y 0–2 or 7–9 | Imperial Palace |
| Rows Y 3–6 | Riverside |
| Everything else | Scarred Land |

* Each arena has a SEA, SKY and LAVA version: nine models, `assets/models/arena_<arena>_<battlefield>.glb`, 32 × 32 m.
* `Terrain.for_arena()` defines each one's collision boxes, height field, water and lava pits. It is **separate from the GLB**, so if you change one, change the other.
* Slopes up to 42° are walkable. Lava pits burn.

### Controls

Defaults; all rebindable.

| Key | Action |
| --- | --- |
| Mouse / wheel | aim and turn / zoom |
| WASD, Space | move, jump (one double jump) |
| LMB | basic combo (Elephant: click to shoot, hold to charge) |
| E / Q | special / ultimate |
| Shift | dash |
| RMB or Tab | target lock-on |
| Esc | release the mouse |

The camera switches to first person when the fighter's back is against a wall. Projectiles fly to the crosshair with no homing.

### Movement (`combat/fighter.py`)

* Gravity is 24 m/s², run speed 4.2 m/s × the kit's `move`.
* **Dash:** 4 m × the kit's `dash` in 0.26 s, 1 s cooldown, one per airtime. While dashing you take half damage and ignore forced movement. Horse dashes are fully immune.
* **Climb** any wall by walking into it. The weapon dissolves while climbing.
* **Feel:** presses are buffered for 0.25 s, ground jumps still work 0.12 s after leaving an edge, and close melee swings steer slightly toward the target.

### Combat rules

* Cooldowns: basic 0.35 s (divided by attack speed), special 6 s, dash 1 s. Horse special is 2 s and Chariot special 3 s. Using a special resets the basic cooldown.
* Basics cycle through a 3-step chain, which restarts after a 0.8 s pause.
* **There is no block.** If both fighters strike within 0.14 s of each other, facing and in reach, the weapons **parry**:
  * The later striker deflects; the other is stunned for 0.36 s.
  * Within 0.045 s it is a mutual parry.
  * Whoever parries gets +25 % on the next hit and extra ultimate points.
* **Ultimate gauge:** 2.5 points/s, +12 per hit landed, +6 per hit taken. After an ultimate ends it is locked for 5 s, even when full (`ULT_LOCK_SEC`).
* Burns do not stack; the strongest one counts.

### Kits

Damage per hit. `4×7` means four stabs of 7.

| Piece | HP | Ult cost | Basic | Special (E) | Ultimate (Q) |
| --- | --- | --- | --- | --- | --- |
| Soldier (dao sabre) | 100 | 100 | 14 / 15 / 15 | Three spiral slashes, 20 each | Pulls in, a 5 m slice for 50, then pushes out |
| Advisor (jian) | 125 | 75 | 17 / 20 / 20 | Three spiral slashes, 15 each | Six floating blades; each LMB throws one for 40 |
| Elephant (bow) | 150 | 100 | 25; 75 fully charged | Net: 1.5 s stun, no damage | 6 s of full draws in 0.3 s |
| Horse (long spear) | 150 | 100 | 15 / 13 / 4×7 | Corkscrew charge, 45 and launch | 3.5 s: +35 % speed, dash cooldown ×0.25, each dash cuts for 35 |
| Chariot (guan dao) | 175 | 75 | 15 / 13 / 4×7 | War chariot sent at the crosshair, 50 | Becomes a steerable missile, 75 and burn |
| Cannon (launcher) | 150 | 100 | 20 centre, 10 outer ring | Three shells with double radius, 45 each | Aims a nuke while invulnerable, 100 and burn |
| General (war spear) | 250 | 100 | 20 / 13 / 4×10 | 200° flaming sweep, 50 and burn | 5 s of aimed meteors, 35 each |
| Dragon (whip-sword) | 250 | 100 | 15 / 17 / 25, 5.75 m reach | Rising spin and wind wave, 40 per hit | 6.5 s flame breath, 25 per second |

* Everyone moves and dashes at ×1.25, except the Soldier, who moves at ×1.5. The Advisor attacks at ×1.25 speed.
* The Cannon can be hurt by its own shells.
* `combat/entities.py` still contains older skills that no kit uses (lasers, bubble, spike wave, boomerang spears, war-chariot lanes, watchtower). Check for a caller before building on one.

### Presentation

* A duel opens with both fighters' intro clips, then a 2-1-START count. A KO plays in slow motion before the verdict.
* The HUD shows HP bars, timer, ultimate, BASIC / SPECIAL / DASH medallions, a reticle, status badges and a Now Playing ribbon.
* Blood and darkness close in from the screen edges as HP falls.

---

## 7. Rendering

* **Scene passes:** `prepare_world()` (shadow maps) → `draw_world()` (3D at `render_scale`, then bloom, god rays, RT and FXAA + ACES) → `draw_ui()` (native resolution).
* **Quality presets** (`core/quality.py`): LOW, MEDIUM, HIGH, ULTRA. They set 3D scale, shadow sizes, light counts, bloom, god rays and particles. The first launch asks the player and preselects the highest.
* **"Global illumination" / RT** is a screen-space ray march (`raytrace.fs`) at half or full resolution. HDR uses 16-bit targets and can switch on the OS HDR mode.
* **Battlefields:** SEA has a storm with rain and lightning, SKY a golden cloud deck with snowfall that settles on the board and is carved by moving pieces, LAVA a molten sea with embers. Each has its own surface, backdrop, 3D chess clock, ambience and overboard animation.
* **Christmas mode** (SKY only, looks only): the flag lives in `render/festive.py` and is set from the profile in menus and from the host's choice (`christmas` in `WELCOME` / `START` / the lobby beacon) in a match. It gives a night sky with aurora, thicker board snow, bigger snowflakes, and the procedural props of `render/christmas.py` (trees instead of the corner lamps, string lights, arena decorations). Props never collide.
* **SKY menu background** (`render/palace_backdrop.py`): the Imperial Palace scenery without the arena, on every menu page. It is rendered to its own texture in `prepare_world()` from its own lower camera, because the board's camera never sees the horizon. At Christmas `render/santa.py` flies Santa and nine reindeer through it.
* The sea stays flat around wooden structures (`set_calm_rects`), so waves never cut through the board.
* **Board pieces and plateaus** use `wood_pbr.fs`; **arenas** use `arena_pbr.fs`; **fighters** use `gel_character.fs` for the body (with cracks as HP drops) and `metal_aniso.fs` for armour and weapons.
* Shattered pieces leave splinters on the plateaus for the rest of the match, batched into one mesh per wood type.
* **Transitions:** the menu dives into the chosen piece and shatters into the next screen (`render/shatter.py`); board ↔ duel uses mist, or burning wood on LAVA.

---

## 8. UI and Audio

* **Style:** text floats over the 3D scene, with translucent lacquered-wood glass panels (`aero_panel.fs`) where a surface is needed. Ivory text, champagne gold, Red team `#FF9E38`, Black team `#00E5FF`. Take colours from `config.py`.
* **Fonts:** Zen Antique (titles), Zen Kaku Gothic (text), Noto Serif CJK (glyphs and CJK artist names).
* Sizes scale with `ui_scale()` (1600 × 900 reference). Submenus share the sidebar helpers in `ui/widgets.py` (`submenu_*`).
* **Main menu:** the board is the menu. Each option is a large piece that lifts on hover and slams down on click.
* **Player settings** are stored outside the repository: `%APPDATA%\XianqiChaos`, `~/.config/xianqi_chaos` or macOS Application Support (`profile.json`, `audio.json`). SKY with Christmas on is the default look; when a default changes, raise `DEFAULTS_REV` in `core/profile.py` to move saved profiles over once.
* **Music** (`assets/music/menu`, `assets/music/combat/{sea,sky,lava}`): files are discovered by folder. Any duel with a General plays that battlefield's `boss_*` track. Set a loudness value in `TRACK_VOL` for new tracks. Title, artist and cover come from the file's tags.
* **Sound effects** are recordings in `assets/sounds`, with synthesized fallbacks in `combat/audio.py`.
* Credit any third-party asset on the Licenses page (`scenes/licenses.py`).

---

## 9. Blender Asset Pipeline (`tools/blender/`)

```bash
blender -b --python tools/blender/run_step.py -- all      # rig | bodies | anims | weapons | export | all
blender -b --factory-startup --python tools/blender/export_bodies.py -- <src_dir> <piece>
```

* `export_bodies.py` rebuilds one piece's body and armour and leaves clips, weapons and the manifest alone. Run **one piece per Blender session**, because a second import renames the materials. `<src_dir>` must contain `character_queen.glb` when exporting the Dragon.
* The same steps can run through the Blender MCP addon by setting `XQ_STEP`. Work happens in the `XQ_Pipeline` scene; leave the user's own scenes alone.
* **Axes:** Blender is Z up with characters facing −Y and their left at +X. In raylib they are Y up and face +Z.
* **Skeleton:** 73 bones shared by every piece: 54 core bones plus 19 `Jig_*` bones for cloth. Clips therefore work on every model that shares the skeleton.
* **Weapons:** grip at the origin, blade along −Y, attached to `WeaponSocket_R` (`_L` for the bow). Melee blades are stretched ×2.2 at runtime.
* **Clip families:**

  | Family | Pieces |
  | --- | --- |
  | `sword` | Soldier, Advisor |
  | `polearm` | Horse, Chariot, General |
  | `bow` | Elephant |
  | `cannon` | Cannon |
  | `csword` | Dragon |
  | `blade`, `chains` | none at present |

* Clips are animation-only GLBs at 60 fps. Each piece also has its own `Anim_Intro` and `Anim_Idle` in `assets/anims/showcase/<piece>/`, used on the Fighters page and in duels.
* Baked clips pass through `xq_smooth.py`, which must not change clip lengths or hit windows.
* `assets/models/manifest.json` is the contract between Blender and the game: bones, clips, pieces, weapons, props and materials.
* Arena models come from `assets/blender/arena_*.blend`, which are edited by hand and not built by `run_step.py`.

---

## 10. Before You Finish

1. Run the full test suite.
2. For visual changes, look at the result in the sandbox or with `--smoke`; the tests do not judge appearance.
3. For duel netcode changes, run `--net-test` as host and client.
4. For shader or per-frame changes, compare `--bench` before and after.
5. Update this file if you changed something it describes.
