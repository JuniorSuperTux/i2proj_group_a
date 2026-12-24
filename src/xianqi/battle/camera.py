"""Third-person duel camera and mouse-look controls (CLAUDE.md 15.5).

The camera sits behind the local fighter's back, slightly over the right
shoulder, and orbits with the mouse: horizontal mouse motion turns the fighter
(mouse controls facing), vertical motion tilts the view. WASD moves relative to
that facing.
"""

from __future__ import annotations

import math

import pyray as rl

from ..combat.fighter import Intent
from ..core.inputs import DEFAULT_INPUTS
from ..core.tween import damp

MOUSE_SENS = 0.0026          # rad per pixel
PITCH_MIN, PITCH_MAX = -1.15, 1.25   # aim up at the sky / down at the floor (19.1)
BASE_DIST = 2.1              # metres behind a 1.0-scale fighter (closer by default, 21.1)
ZOOM_MIN, ZOOM_MAX = 0.55, 9.0
ZOOM_STEP = 0.4
SHOULDER = 0.45              # over-the-shoulder offset to the right
PIVOT_H = 1.55               # look pivot height (chest / head)
RETICLE_Y = 0.46             # crosshair height as a fraction of the screen (HUD draws it here)
AIM_RANGE = 60.0             # metres: aim point when the crosshair ray hits nothing
EYE_H = 1.62                 # first-person eye height (x fighter scale)
WALL_PAD = 0.18              # keep the third-person camera this far off walls
FP_BLOCKED = 0.55            # third-person boom shorter than this (m) -> switch to first person


class ThirdPersonCamera:
    def __init__(self, yaw: float = 0.0) -> None:
        self.yaw = yaw            # = local fighter facing
        self.pitch = 0.30
        self.settle = 3              # ignore mouse deltas for a few frames after capture
        self.scale = 1.0
        self.cam = rl.Camera3D(rl.Vector3(0, 3, -4), rl.Vector3(0, 1.4, 0), rl.Vector3(0, 1, 0), 58.0,
                               rl.CAMERA_PERSPECTIVE)
        self._pivot = None
        self._dist = BASE_DIST
        self.zoom = BASE_DIST          # mouse wheel adjusts the distance (19.1)
        self.aim_t = 0.0               # 0..1 bow-aim blend: tight over-the-shoulder view (20.3)
        self.aerial = None             # (x, z): cannon nuke targeting looks down from above (20.5)
        self.freeze_look = False
        self._aer = None
        self.terrain = None            # duel terrain: walls behind the fighter switch to first person
        self.fp_t = 0.0                # 0 = third person, 1 = first person (back against a wall)
        self.fov_kick = 0.0            # dynamic FOV spring offset (+ widen on dash/launch, - snap on parry/heavy hit)
        self._fov_vel = 0.0
        self._fov_target = 0.0
        self._fov_hold = 0.0
        self._boom_kick = 0.0          # dynamic boom pullback/push-in spring (m)
        self._boom_vel = 0.0
        self._roll_rad = 0.0           # subtle cinematic camera Dutch roll (rad)
        self._roll_vel = 0.0
        self._prev_fpos: tuple | None = None
        self._vel_lag = (0.0, 0.0, 0.0)
        self.locked = False            # optional soft target lock-on (RMB / TAB)
        self._ko_start_yaw: float | None = None
        self._ko_start_pos: tuple | None = None
        self._ko_start_tgt: tuple | None = None

    def kick_fov(self, delta: float, *, boom: float = 0.0, roll_deg: float = 0.0, hold: float = 0.0) -> None:
        """Apply a prominent, silky 2nd-order spring lens punch:
        - `delta`: FOV change in degrees (+ widen on dash/launch, - zoom snap on parry/heavy hit)
        - `boom`: temporary camera distance push/pull (m)
        - `roll_deg`: subtle cinematic horizon tilt (deg) that springs smoothly back to level
        - `hold`: brief peak-hold (s) so the eye clearly registers the impact breathe."""
        self.fov_kick = max(-11.5, min(12.0, self.fov_kick + float(delta) * 0.45))
        self._fov_target = max(-11.5, min(12.0, float(delta)))
        self._fov_hold = max(self._fov_hold, float(hold))
        self._fov_vel += float(delta) * 4.5
        if abs(boom) > 1e-4:
            self._boom_vel += float(boom) * 6.5
            self._boom_kick = max(-0.55, min(0.75, self._boom_kick + float(boom) * 0.35))
        if abs(roll_deg) > 1e-4:
            r_rad = math.radians(float(roll_deg))
            self._roll_vel += r_rad * 7.5
            self._roll_rad = max(-0.11, min(0.11, self._roll_rad + r_rad * 0.35))

    def apply_soft_lock(self, dt: float, fighter_pos, target_pos) -> None:
        """Gently steer yaw & pitch toward the locked opponent without fighting manual mouse aim."""
        if not self.locked or self.freeze_look or self.aerial is not None:
            return
        dx = target_pos[0] - fighter_pos[0]
        dy = (target_pos[1] + 1.15) - (fighter_pos[1] + 1.45)
        dz = target_pos[2] - fighter_pos[2]
        horiz = math.hypot(dx, dz)
        if horiz < 0.35:
            return
        want_yaw = math.atan2(dx, dz)
        dyaw = (want_yaw - self.yaw + math.pi) % (2.0 * math.pi) - math.pi
        self.yaw = (self.yaw + dyaw * min(1.0, dt * 7.5) + math.pi) % (2.0 * math.pi) - math.pi
        want_pitch = max(PITCH_MIN * 0.7, min(PITCH_MAX * 0.7, -math.atan2(dy, horiz) + 0.14))
        self.pitch = damp(self.pitch, want_pitch, 5.5, dt)

    def apply_ko_orbit(self, ko_t: float, loser_pos, winner_pos) -> None:
        """Cinematic K.O. slow-mo orbital zoom around the final clash & shatter."""
        if self._ko_start_pos is None:
            p, tg = self.cam.position, self.cam.target
            self._ko_start_pos = (p.x, p.y, p.z)
            self._ko_start_tgt = (tg.x, tg.y, tg.z)
            mid_x = 0.65 * loser_pos[0] + 0.35 * winner_pos[0]
            mid_z = 0.65 * loser_pos[2] + 0.35 * winner_pos[2]
            self._ko_start_yaw = math.atan2(p.x - mid_x, p.z - mid_z)
        u = max(0.0, min(1.0, ko_t / 1.45))
        ease = u * u * (3.0 - 2.0 * u)
        mid = (
            0.65 * loser_pos[0] + 0.35 * winner_pos[0],
            0.65 * (loser_pos[1] + 1.05) + 0.35 * (winner_pos[1] + 1.05),
            0.65 * loser_pos[2] + 0.35 * winner_pos[2],
        )
        ang = self._ko_start_yaw + 0.78 * ease
        rad = 3.55 - 0.65 * ease
        ox = mid[0] + math.sin(ang) * rad
        oz = mid[2] + math.cos(ang) * rad
        floor_y = self.terrain.surface_y(ox, oz) if self.terrain is not None else 0.0
        oy = max(floor_y + 0.55, mid[1] + 0.75 + 0.25 * math.sin(ease * math.pi))
        blend = min(1.0, ko_t / 0.32)
        blend = blend * blend * (3.0 - 2.0 * blend)
        sp, st = self._ko_start_pos, self._ko_start_tgt
        pos = (sp[0] + (ox - sp[0]) * blend, sp[1] + (oy - sp[1]) * blend, sp[2] + (oz - sp[2]) * blend)
        tgt = (st[0] + (mid[0] - st[0]) * blend, st[1] + (mid[1] - st[1]) * blend, st[2] + (mid[2] - st[2]) * blend)
        self.cam.position = rl.Vector3(*pos)
        self.cam.target = rl.Vector3(*tgt)
        self.cam.up = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.fovy = 58.0 - 14.0 * ease

    def apply_pause_orbit(self, pause_t: float, fighter_pos, fighter_yaw: float, fighter_scale: float) -> None:
        """Spin around to the front of the local fighter, lower, and zoom close so
        the character faces the screen large on the right half while the pause slate
        occupies the left half."""
        u = max(0.0, min(1.0, float(pause_t)))
        if u <= 1e-4:
            return
        self.fp_t = 0.0
        ease = u * u * (3.0 - 2.0 * u)
        fx, fy, fz = fighter_pos
        s = max(0.7, float(fighter_scale))

        # Orbit smoothly from behind the fighter's back (fighter_yaw + pi) around to a
        # heroic 3/4 front angle (fighter_yaw - 0.24 rad) so the fighter faces the screen.
        start_pos = (self.cam.position.x, self.cam.position.y, self.cam.position.z)
        start_tgt = (self.cam.target.x, self.cam.target.y, self.cam.target.z)
        start_fov = float(self.cam.fovy)

        # Polar arc around fighter center for a genuine cinematic spin + descent + zoom
        cur_dx = start_pos[0] - fx
        cur_dz = start_pos[2] - fz
        start_ang = math.atan2(cur_dx, cur_dz)
        start_rad = max(1.0, math.hypot(cur_dx, cur_dz))
        goal_ang = fighter_yaw - 0.24
        # Always spin cleanly the shortest-plus-heroic direction around the right shoulder
        dang = (goal_ang - start_ang + math.pi) % (2.0 * math.pi) - math.pi
        if abs(dang) < 0.8:
            dang += math.copysign(2.0 * math.pi, dang if dang != 0.0 else 1.0)
        ang = start_ang + dang * ease

        goal_rad = 2.24 * s
        rad = start_rad + (goal_rad - start_rad) * ease
        goal_y = fy + 1.12 * s
        cam_y = start_pos[1] + (goal_y - start_pos[1]) * ease

        # Screen-right vector when looking from front toward fighter: (cos(ang), 0, -sin(ang))
        # Shift look target to camera-left so the fighter sits prominently on the RIGHT half.
        cam_right = (math.cos(ang), 0.0, -math.sin(ang))
        goal_tgt = (
            fx - cam_right[0] * 0.62 * s,
            fy + 1.24 * s,
            fz - cam_right[2] * 0.62 * s,
        )
        cx = fx + math.sin(ang) * rad
        cz = fz + math.cos(ang) * rad
        floor_y = self.terrain.surface_y(cx, cz) if self.terrain is not None else 0.0
        cam_pos = (cx, max(floor_y + 0.35, cam_y), cz)
        if self.terrain is not None:
            pivot = (fx, fy + 1.25 * s, fz)
            hit = self.terrain.segment_hit(pivot, cam_pos, WALL_PAD)
            if hit < 1.0:
                cam_pos = tuple(pivot[i] + (cam_pos[i] - pivot[i]) * max(0.45, hit) for i in range(3))

        tgt = tuple(start_tgt[i] + (goal_tgt[i] - start_tgt[i]) * ease for i in range(3))
        self.cam.position = rl.Vector3(*cam_pos)
        self.cam.target = rl.Vector3(*tgt)
        self.cam.up = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.fovy = start_fov + (42.0 - start_fov) * ease

    @property
    def first_person(self) -> bool:
        """Hide the local fighter's own model once the view is mostly first person."""
        return self.fp_t > 0.55

    @property
    def position(self):
        p = self.cam.position
        return (p.x, p.y, p.z)

    def forward(self):
        return (math.sin(self.yaw), 0.0, math.cos(self.yaw))

    def right(self):
        # forward x up, for forward = (sin y, 0, cos y)
        return (-math.cos(self.yaw), 0.0, math.sin(self.yaw))

    def look(self, dx: float, dy: float, sens_scale: float = 1.0) -> None:
        if self.freeze_look:
            return
        s = MOUSE_SENS * float(sens_scale)
        self.yaw = (self.yaw - dx * s + math.pi) % (2 * math.pi) - math.pi
        self.pitch = max(PITCH_MIN, min(PITCH_MAX, self.pitch + dy * s))

    def update(self, dt: float, fighter_pos, fighter_scale: float, shake=(0.0, 0.0, 0.0)) -> None:
        self.scale = fighter_scale
        fx, fy, fz = fighter_pos
        f, r = self.forward(), self.right()
        a = self.aim_t
        if self.aerial is not None:                      # bird's-eye view over the blast zone
            ax, az = self.aerial
            floor_y = self.terrain.floor_y(ax, az) if self.terrain is not None else 0.0
            want = (ax - f[0] * 3.2, max(floor_y + 8.0, 11.0), az - f[2] * 3.2)
            self._aer = want if self._aer is None else tuple(damp(self._aer[i], want[i], 8.0, dt) for i in range(3))
            self.cam.position = rl.Vector3(*self._aer)
            self.cam.target = rl.Vector3(ax, floor_y, az)
            self.cam.fovy = damp(self.cam.fovy, 55.0, 8.0, dt)
            self._pivot = None
            self.fp_t = 0.0
            return
        self._aer = None
        shoulder = SHOULDER + 0.12 * a
        # Smooth velocity-reactive follow lag so dashes, leaps, and lateral dodges feel fluid & elastic
        if self._prev_fpos is not None and dt > 1e-5:
            vx = max(-18.0, min(18.0, (fx - self._prev_fpos[0]) / dt))
            vy = max(-14.0, min(14.0, (fy - self._prev_fpos[1]) / dt))
            vz = max(-18.0, min(18.0, (fz - self._prev_fpos[2]) / dt))
            want_lag = (-vx * 0.028, -vy * 0.018, -vz * 0.028)
            self._vel_lag = tuple(damp(self._vel_lag[i], want_lag[i], 6.5, dt) for i in range(3))
        self._prev_fpos = (fx, fy, fz)

        pivot = (fx + r[0] * shoulder * fighter_scale + self._vel_lag[0],
                 fy + (PIVOT_H + 0.09 * a) * fighter_scale + self._vel_lag[1],
                 fz + r[2] * shoulder * fighter_scale + self._vel_lag[2])
        if self._pivot is None:
            self._pivot = pivot
        # Silky pivot follow keeps hit-stop / bobbing from jolting the view.
        self._pivot = tuple(damp(self._pivot[i], pivot[i], 14.0, dt) for i in range(3))

        # 2nd-order critically damped springs for FOV punch, boom push/pull, and cinematic roll
        if self._fov_hold > 0.0:
            self._fov_hold = max(0.0, self._fov_hold - dt)
            tgt_fov = self._fov_target
        else:
            self._fov_target = damp(self._fov_target, 0.0, 9.0, dt)
            tgt_fov = self._fov_target
        dt_s = min(dt, 1.0 / 30.0)
        # Spring: x'' = k*(target - x) - c*x'
        self._fov_vel += (48.0 * (tgt_fov - self.fov_kick) - 11.5 * self._fov_vel) * dt_s
        self.fov_kick = max(-12.5, min(13.0, self.fov_kick + self._fov_vel * dt_s))

        self._boom_vel += (-44.0 * self._boom_kick - 11.0 * self._boom_vel) * dt_s
        self._boom_kick = max(-0.60, min(0.85, self._boom_kick + self._boom_vel * dt_s))

        self._roll_vel += (-42.0 * self._roll_rad - 11.0 * self._roll_vel) * dt_s
        self._roll_rad = max(-0.12, min(0.12, self._roll_rad + self._roll_vel * dt_s))

        aim_dist = min(self.zoom, 0.82)
        want = max(0.55, (self.zoom * (1.0 - a) + aim_dist * a + self._boom_kick)) * fighter_scale
        self._dist = damp(self._dist, want, 13.0 if a > 0.05 else 11.0, dt)
        want_fov = max(36.0, min(74.0, 58.0 - 18.0 * a + self.fov_kick))
        self.cam.fovy = damp(self.cam.fovy, want_fov, 22.0, dt)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        px, py, pz = self._pivot
        cam_pos = (px - f[0] * self._dist * cp, py + self._dist * sp, pz - f[2] * self._dist * cp)
        floor_y = self.terrain.surface_y(cam_pos[0], cam_pos[2]) if self.terrain is not None else 0.0
        cam_pos = (cam_pos[0], max(floor_y + 0.35, cam_pos[1]), cam_pos[2])     # never under sloped terrain or floor
        # Back against a wall (21.1): the boom from the pivot to the camera runs into a
        # box. Pull the camera in front of the wall; when there's too little room, blend
        # into a first-person view from the eyes. Facing the wall never triggers this:
        # only the space behind the fighter is tested.
        want_fp = 0.0
        if self.terrain is not None:
            hit = self.terrain.segment_hit(self._pivot, cam_pos, WALL_PAD)
            if hit < 1.0:
                room = self._dist * hit
                cam_pos = tuple(self._pivot[i] + (cam_pos[i] - self._pivot[i]) * hit for i in range(3))
                want_fp = 1.0 if room < FP_BLOCKED * fighter_scale else 0.0
        self.fp_t = damp(self.fp_t, want_fp, 14.0, dt)
        if self.fp_t > 1e-3:
            eye = (fx + f[0] * 0.18 * fighter_scale, fy + EYE_H * fighter_scale, fz + f[2] * 0.18 * fighter_scale)
            k = self.fp_t
            cam_pos = tuple(cam_pos[i] * (1.0 - k) + eye[i] * k for i in range(3))
            px, py, pz = (self._pivot[i] * (1.0 - k) + eye[i] * k for i in range(3))
        # Look along the aim: pitching up looks at the sky, pitching down at the floor.
        target = (px + f[0] * 3.0 * cp, py - sp * 3.0, pz + f[2] * 3.0 * cp)
        # Apply smooth subtle Dutch roll tilt to cam.up (reduces naturally to (0,1,0) when settled)
        if abs(self._roll_rad) > 1e-4:
            sr, cr = math.sin(self._roll_rad), math.cos(self._roll_rad)
            self.cam.up = rl.Vector3(r[0] * sr, cr, r[2] * sr)
        else:
            self.cam.up = rl.Vector3(0.0, 1.0, 0.0)
        self.cam.position = rl.Vector3(cam_pos[0] + shake[0], cam_pos[1] + shake[1], cam_pos[2] + shake[2])
        self.cam.target = rl.Vector3(target[0] + shake[0] * 0.45, target[1] + shake[1] * 0.45, target[2] + shake[2] * 0.45)


def crosshair_target(cam: ThirdPersonCamera, spheres) -> tuple:
    """World point under the crosshair (CLAUDE.md 16.5): the first hit among the
    opponent's hurt spheres and the arena floor, else a point AIM_RANGE away."""
    pt, _ = _crosshair_cast(cam, spheres)
    return pt


def crosshair_hits_target(cam: ThirdPersonCamera, spheres) -> bool:
    """True when the crosshair ray hits an opponent hurt sphere before any wall/floor."""
    _, hit_enemy = _crosshair_cast(cam, spheres)
    return hit_enemy


def _crosshair_cast(cam: ThirdPersonCamera, spheres) -> tuple[tuple, bool]:
    w, h = rl.get_screen_width(), rl.get_screen_height()
    ray = rl.get_screen_to_world_ray(rl.Vector2(w / 2, h * RETICLE_Y), cam.cam)
    o = (ray.position.x, ray.position.y, ray.position.z)
    d = (ray.direction.x, ray.direction.y, ray.direction.z)
    best = AIM_RANGE
    hit_enemy = False
    for c, r in spheres:
        oc = (o[0] - c[0], o[1] - c[1], o[2] - c[2])
        b = oc[0] * d[0] + oc[1] * d[1] + oc[2] * d[2]
        disc = b * b - (oc[0] ** 2 + oc[1] ** 2 + oc[2] ** 2 - r * r)
        if disc >= 0.0:
            t = -b - math.sqrt(disc)
            if 0.5 < t < best:
                best = t
                hit_enemy = True
    if cam.terrain is not None:
        if cam.terrain.height_fn is not None and d[1] < -1e-4:
            t_floor = (-1.0 - o[1]) / d[1]
            if 0.5 < t_floor < best:
                best = t_floor
                hit_enemy = False
        end = (o[0] + d[0] * best, o[1] + d[1] * best, o[2] + d[2] * best)
        hit = cam.terrain.segment_hit(o, end)
        if hit < 1.0 and hit * best > 0.5:
            best = hit * best
            hit_enemy = False
        elif cam.terrain.height_fn is None and d[1] < -1e-4:
            t = -o[1] / d[1]
            if 0.5 < t < best:
                best = t
                hit_enemy = False
    elif d[1] < -1e-4:
        t = -o[1] / d[1]
        if 0.5 < t < best:
            best = t
            hit_enemy = False
    return (o[0] + d[0] * best, o[1] + d[1] * best, o[2] + d[2] * best), hit_enemy


def sample_intent(cam: ThirdPersonCamera, capture: bool, inputs=None) -> Intent:
    """Read this frame's local controls using the active InputBindings (or defaults)."""
    binds = inputs if inputs is not None else DEFAULT_INPUTS
    wheel = rl.get_mouse_wheel_move()
    if wheel:
        step = ZOOM_STEP * (0.55 if cam.zoom < 1.8 else 1.0)
        cam.zoom = max(ZOOM_MIN, min(ZOOM_MAX, cam.zoom - wheel * step))
    if capture:
        d = rl.get_mouse_delta()
        if cam.settle > 0:
            cam.settle -= 1          # DisableCursor() re-centres the cursor: first deltas are bogus
        elif rl.is_window_focused():
            cam.look(d.x, d.y, sens_scale=binds.mouse_sensitivity_scale())
    else:
        cam.settle = 3
    it = Intent()
    fwd = (1 if binds.is_down("combat_forward") else 0) - (1 if binds.is_down("combat_back") else 0)
    strafe = (1 if binds.is_down("combat_right") else 0) - (1 if binds.is_down("combat_left") else 0)
    f, r = cam.forward(), cam.right()
    mx, mz = f[0] * fwd + r[0] * strafe, f[2] * fwd + r[2] * strafe
    n = math.hypot(mx, mz)
    it.move = (mx / n, mz / n) if n > 1e-6 else (0.0, 0.0)
    it.face_yaw = cam.yaw
    it.jump = binds.is_pressed("combat_jump")
    it.light = binds.is_pressed("combat_basic")
    it.light_held = binds.is_down("combat_basic")
    it.special = binds.is_pressed("combat_special")
    it.heavy = binds.is_pressed("combat_ultimate")
    it.dash = binds.is_pressed("combat_dash")
    return it
