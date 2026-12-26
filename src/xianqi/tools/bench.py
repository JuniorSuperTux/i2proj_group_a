"""Duel frame-time benchmark (`main.py --bench [SECONDS] [--profile FILE]`).

Plays a scripted duel for every piece against the sparring AI: basics, the
special and the ultimate fire on a schedule so every skill's visuals are on
screen. The frame cap is lifted so the numbers show what one frame costs; it
reports the median / 95th-percentile frame time and FPS per piece.
"""

from __future__ import annotations

import logging
import statistics
import time

import pyray as rl

log = logging.getLogger("xianqi.bench")


def run(app, seconds: float = 8.0, profile: str | None = None) -> None:
    from ..battle.scene import BattleConfig, DuelScene
    from ..combat.fighter import Intent
    from ..game.pieces import Kind

    for _label, fn in app.assets.steps():
        fn()
    app.booted = True
    rl.clear_window_state(rl.FLAG_VSYNC_HINT)
    rl.set_target_fps(0)
    print(f"BENCH quality={getattr(app, 'quality', '?')} rt={getattr(app, 'ray_tracing', '?')} "
          f"rt_half={getattr(app, 'rt_half_res', '?')} hdr={getattr(app, 'hdr', '?')} "
          f"fxaa={getattr(app, 'fxaa', '?')}", flush=True)
    prof = None
    if profile:
        import cProfile
        prof = cProfile.Profile()
    for kind in Kind:
        cfg = BattleConfig.parse(None)
        cfg.player_kind, cfg.enemy_kind, cfg.seed, cfg.sparring_ai = kind, Kind.CHARIOT, 5, True
        scene = DuelScene.sandbox(app, cfg)
        app.go(scene, instant=True)
        scene.show_help = False
        scene.driver.phase_t = 99.0                   # skip the countdown
        frames = []
        t0 = time.perf_counter()
        n = 0
        while time.perf_counter() - t0 < seconds:
            st = scene.sim.state
            st.fighters[scene.setup.attacker_side].hp = st.fighters[scene.setup.attacker_side].max_hp
            st.enemy.hp = st.enemy.max_hp
            st.time_remaining = 170.0
            it = Intent(light=n % 30 == 0, light_held=(n % 30) < 20, move=(0.0, 0.3))
            if n % 240 == 60:
                st.side_abilities[scene.setup.local_side][1].remaining = 0
                it.special = True
            if n % 480 == 200:
                st.ult.add(100)
                st.ult.lock = 0.0
                it.heavy = True
            if n % 480 == 260:
                it.light = True                        # cannon: drop the nuke
            if n % 90 == 45:
                it.dash = True
            scene.scripted_intent = it
            f0 = time.perf_counter()
            if prof:
                prof.enable()
            app.frame(1.0 / 60.0)
            if prof:
                prof.disable()
            frames.append(time.perf_counter() - f0)
            n += 1
        frames = frames[min(30, len(frames) // 2):] or [0.001]
        med = statistics.median(frames) * 1000
        p95 = sorted(frames)[min(len(frames) - 1, int(len(frames) * 0.95))] * 1000
        ents = len(scene.sim.engine.entities)
        parts = len(scene.vfx.particles)
        print(f"{kind.name:9s} median {med:6.2f} ms ({1000 / med:5.0f} fps)   p95 {p95:6.2f} ms "
              f"({1000 / p95:5.0f} fps)   entities {ents:3d} particles {parts:4d}", flush=True)
    if prof:
        prof.dump_stats(profile)
    app.quit_requested = True
