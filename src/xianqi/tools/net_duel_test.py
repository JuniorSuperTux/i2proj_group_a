"""Two-process LAN duel test (`main.py --net-test host|client DIR [--port N]`).

Runs a scripted match over real pyenet on localhost and exercises CLAUDE.md
Section 15 end to end:

  duel 1  host (Red) captures b3 -> b10; both fight; the host knocks the
          defender out -> attacker wins -> MOVE '1219'
  duel 2  guest (Black) captures back; mid-duel the guest drops its connection
          and re-dials with the resume token; the duel resumes; the attacker is
          knocked out -> attacker loses -> MOVE '0919L'
  duel 3  host captures again; the guest vanishes for good -> after 10 s the
          host, whose board channel is gone too, wins the game by forfeit

Each process writes DIR/<role>.json (moves, state hash, timeline) and
screenshots so the two sides can be compared.
"""

from __future__ import annotations

import faulthandler
import json
import logging
import math
import os
import sys

from ..combat.fighter import Intent

log = logging.getLogger("xianqi.nettest")


def install(app, role: str, out_dir: str, port: int) -> None:
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if os.environ.get("XQ_NO_CAPTURE"):
        app.no_mouse_capture = True           # two scripted windows: nobody needs the cursor

    from ..battle.scene import DuelScene
    from ..game import Move, Side
    from ..net import protocol as P
    from ..net.link import ClientLink, HostLink
    from ..net.session import ClientSession, HostSession, NetEvent
    from ..scenes.game import GameScene

    st = {"t": 0.0, "session": None, "link": None, "log": [], "done": False, "scene": None, "duel": 0,
          "phase": None, "phase_t": 0.0, "dropped": False, "waited": set(), "marks": {}}

    def note(msg):
        st["log"].append(f"{st['t']:.2f} {msg}")
        log.info("[%s] %s", role, msg)

    def shot(name):
        app.screenshot_request = os.path.join(out_dir, f"{role}_{name}.png")

    def finish():
        link = st["link"]
        out = {"role": role, "moves": link.match.move_strings() if link else [],
               "hash": link.match.state_hash() if link else "", "status": link.match.status.value if link else "",
               "end_reason": link.match.end_reason if link else "", "log": st["log"]}
        with open(os.path.join(out_dir, f"{role}.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
        faulthandler.cancel_dump_traceback_later()
        st["done"] = True
        app.quit_requested = True

    def once(key) -> bool:
        if key in st["marks"]:
            return False
        st["marks"][key] = st["t"]
        return True

    def since(key) -> float:
        return st["t"] - st["marks"].setdefault(key, st["t"])

    # -- connection (bypasses the lobby UI) -----------------------------------------
    def connect():
        if role == "host":
            if st["session"] is None:
                st["session"] = HostSession("HostBot", port=port, port_tries=1)
                note(f"hosting on UDP {st['session'].port}")
            for ev in st["session"].poll():
                if ev.kind == "connect":
                    names = {Side.RED: "HostBot", Side.BLACK: ev.msg.get("name", "Guest")}
                    st["link"] = HostLink(st["session"], None, names, "sea")
                    app.go(GameScene(app, st["link"]), instant=True)
                    note("guest joined; START sent")
            return
        if st["session"] is None:
            st["session"] = ClientSession("GuestBot", "127.0.0.1", port)
        events = st["session"].poll()
        for i, ev in enumerate(events):
            if ev.kind == "message" and ev.msg.get("t") == P.T.START:
                m = ev.msg
                st["link"] = ClientLink(st["session"], {Side.RED: "HostBot", Side.BLACK: "GuestBot"},
                                        m["start_fen"], m.get("moves", []), m.get("env", "sea"),
                                        token=m.get("token", ""))
                st["link"].feed(events[i + 1:])
                app.go(GameScene(app, st["link"]), instant=True)
                note(f"joined (resume token {'received' if st['link'].token else 'MISSING'})")
                return

    # -- board script --------------------------------------------------------------------
    def board(scene):
        link = st["link"]
        m = link.match
        if m.over:
            if once("over"):
                note(f"GAME OVER: {m.status.value} - {m.end_reason}")
                shot("game_over")
            elif since("over") > 1.5:
                finish()
            return
        if link.duel is not None or link.awaiting_duel or app.scenes.transitioning:
            return
        if role == "host" and m.ply == 0 and st["t"] > 3.0 and once("cap1"):
            note(f"host captures 1219 -> {link.submit_move(Move(1, 2, 1, 9))!r}")
        elif role == "client" and m.ply == 1 and link.can_move(Side.BLACK) and since("ply1") > 1.5 and once("cap2"):
            note(f"guest captures 0919 -> {link.submit_move(Move(0, 9, 1, 9))!r}")
        elif role == "host" and m.ply == 2 and link.can_move(Side.RED) and since("ply2") > 1.5 and once("cap3"):
            note(f"host captures 7279 -> {link.submit_move(Move(7, 2, 7, 9))!r}")

    # -- duel script ---------------------------------------------------------------------
    def duel(scene, dt):
        d = scene.driver
        if scene is not st["scene"]:
            st["scene"], st["duel"] = scene, d.duel_id
            note(f"duel {d.duel_id} opened ({scene.mode}); attacker={scene.setup.attacker_side.label}")
        n = st["duel"]
        if d.phase != st["phase"]:
            st["phase"], st["phase_t"] = d.phase, 0.0
            extra = f" verdict={d.verdict} ({d.verdict_reason})" if d.verdict else ""
            note(f"duel {n} phase -> {d.phase}{extra}")
        st["phase_t"] += dt
        if d.phase == "fight":
            me, foe = scene.sim.local, scene.sim.remote
            dx, dz = foe.position[0] - me.position[0], foe.position[2] - me.position[2]
            dist = math.hypot(dx, dz) or 1.0
            yaw = math.atan2(dx, dz)
            scene.camera.yaw = yaw
            it = Intent(face_yaw=yaw)
            if dist > 1.3:
                it.move = (dx / dist, dz / dist)
            if role == "client" and int(st["phase_t"] * 60) % 70 == 0:
                it.jump = True                       # guest hops: jumps were where its prediction stuttered
            elif n != 2 and int(st["phase_t"] * 10) % 7 == 0:
                it.light = True                      # duel 2 stays passive: it tests the reconnect
            scene.scripted_intent = it
            if 1.5 < st["phase_t"] and once(f"fight{n}"):
                shot(f"duel{n}_fight")
        if role == "host" and d.phase == "fight":
            # The scripted fighters trade real blows; keep both alive so only the
            # scripted knockouts below decide each duel (this tests netcode, not balance).
            for s in scene.sim.state.fighters.values():
                if s.alive:
                    s.hp = float(s.max_hp)
            hp = scene.sim.state.fighters[Side.BLACK]
            if n == 1 and st["phase_t"] > 5.0 and hp.alive:
                note("host: knocking the defender out")
                hp.hp = 0.0
            if n == 2 and st["phase_t"] > 9.0 and hp.alive:
                note("host: knocking the attacker out")
                hp.hp = 0.0
        if role == "client" and n == 2 and d.phase == "fight" and st["phase_t"] > 2.5 and not st["dropped"]:
            st["dropped"] = True
            note("guest: dropping the connection -> redial with resume token")
            st["link"].session.close()
            st["link"].feed([NetEvent("disconnect", {"reason": "test drop"})])
        lost = st["link"].duel_peer_lost_at is not None
        if lost != st.get("lost", False):
            st["lost"] = lost
            note("link: peer connection LOST (holding the duel)" if lost else "link: peer connection RESTORED")
        if d.waiting is not None and d.waiting > 0.3 and n not in st["waited"]:
            st["waited"].add(n)
            note(f"waiting overlay: {d.waiting_text}")
            shot(f"duel{n}_waiting")
        if role == "client" and n == 3 and d.phase in ("countdown", "fight") and once("vanish"):
            note("guest: vanishing for good")
            st["link"].session.close()
            finish()
        if d.phase == "result" and once(f"stats{n}") and hasattr(d, "stats"):
            note(f"guest prediction duel {n}: {d.stats}")
        if d.phase == "result" and 0.6 < st["phase_t"] and once(f"result{n}"):
            shot(f"duel{n}_result")

    def hook(app_, dt):
        # Watchdog: if a frame stalls for > 4 s, dump every thread's stack (hang triage).
        faulthandler.cancel_dump_traceback_later()
        faulthandler.dump_traceback_later(4.0, repeat=False, file=sys.stderr)
        if not app_.booted or st["done"]:
            return
        st["t"] += dt
        if st["link"] is None:
            connect()
            return
        scene = app_.scenes.current
        if isinstance(scene, GameScene):
            board(scene)
        elif isinstance(scene, DuelScene):
            duel(scene, dt)
        if st["t"] > 150.0:
            note("TIMEOUT")
            finish()

    app.frame_hooks.append(hook)
