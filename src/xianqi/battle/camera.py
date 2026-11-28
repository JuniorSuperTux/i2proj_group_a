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

    def look(self, dx: float, dy: float) -> None:
        if self.freeze_look:
            return
        self.yaw = (self.yaw - dx * MOUSE_SENS + math.pi) % (2 * math.pi) - math.pi
        self.pitch = max(PITCH_MIN, min(PITCH_MAX, self.pitch + dy * MOUSE_SENS))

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
        pivot = (fx + r[0] * shoulder * fighter_scale, fy + (PIVOT_H + 0.09 * a) * fighter_scale,
                 fz + r[2] * shoulder * fighter_scale)
        if self._pivot is None:
            self._pivot = pivot
        # Light smoothing on the pivot keeps hit-stop / bobbing from jolting the view.
        self._pivot = tuple(damp(self._pivot[i], pivot[i], 18.0, dt) for i in range(3))
        aim_dist = min(self.zoom, 0.82)
        want = (self.zoom * (1.0 - a) + aim_dist * a) * fighter_scale
        self._dist = damp(self._dist, want, 12.0 if a > 0.05 else 9.0, dt)
        want_fov = 58.0 - 18.0 * a                        # tight over-the-shoulder zoom on the bow & arrow
        self.cam.fovy = damp(self.cam.fovy, want_fov, 12.0, dt)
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
        self.cam.position = rl.Vector3(cam_pos[0] + shake[0], cam_pos[1] + shake[1], cam_pos[2] + shake[2])
        self.cam.target = rl.Vector3(target[0] + shake[0], target[1] + shake[1], target[2] + shake[2])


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


def sample_intent(cam: ThirdPersonCamera, capture: bool) -> Intent:
    """Read this frame's local controls (CLAUDE.md 15.5):
    mouse = facing, WASD = move, SPACE = jump, LMB = basic, E = special,
    Q = ultimate, SHIFT = dash, RMB = block (reserved)."""
    wheel = rl.get_mouse_wheel_move()
    if wheel:
        step = ZOOM_STEP * (0.55 if cam.zoom < 1.8 else 1.0)
        cam.zoom = max(ZOOM_MIN, min(ZOOM_MAX, cam.zoom - wheel * step))
    if capture:
        d = rl.get_mouse_delta()
        if cam.settle > 0:
            cam.settle -= 1          # DisableCursor() re-centres the cursor: first deltas are bogus
        elif rl.is_window_focused():
            cam.look(d.x, d.y)
    else:
        cam.settle = 3
    it = Intent()
    fwd = (1 if rl.is_key_down(rl.KEY_W) else 0) - (1 if rl.is_key_down(rl.KEY_S) else 0)
    strafe = (1 if rl.is_key_down(rl.KEY_D) else 0) - (1 if rl.is_key_down(rl.KEY_A) else 0)
    f, r = cam.forward(), cam.right()
    mx, mz = f[0] * fwd + r[0] * strafe, f[2] * fwd + r[2] * strafe
    n = math.hypot(mx, mz)
    it.move = (mx / n, mz / n) if n > 1e-6 else (0.0, 0.0)
    it.face_yaw = cam.yaw
    it.jump = rl.is_key_pressed(rl.KEY_SPACE)
    it.light = rl.is_mouse_button_pressed(rl.MOUSE_BUTTON_LEFT)
    it.light_held = rl.is_mouse_button_down(rl.MOUSE_BUTTON_LEFT)
    it.special = rl.is_key_pressed(rl.KEY_E)
    it.heavy = rl.is_key_pressed(rl.KEY_Q)
    it.block = rl.is_mouse_button_down(rl.MOUSE_BUTTON_RIGHT)
    it.dash = rl.is_key_pressed(rl.KEY_LEFT_SHIFT) or rl.is_key_pressed(rl.KEY_RIGHT_SHIFT)
    return it
