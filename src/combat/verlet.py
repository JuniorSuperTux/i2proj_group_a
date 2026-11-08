"""
Secondary-physics chains (Combat Physics Spec §2.2): Verlet integration with
distance-constraint restoration toward the parent bone / socket.

    x_i(t+dt) = 2 x_i(t) - x_i(t-dt) + a dt^2        (with velocity damping)
    C(x_i, x_j) = |x_i - x_j| - L0 = 0

Node 0 is pinned to its animated anchor each frame. Each behaviour tunes gravity,
damping, stiffness (pull toward rest shape) and extra forces.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from src.combat.mathx import add, length, mul, sub

GRAVITY = (0.0, -9.81, 0.0)


@dataclass(frozen=True)
class ChainBehavior:
    gravity: float = 1.0      # multiplier on g
    damping: float = 0.04     # fraction of velocity lost per step
    stiffness: float = 0.0    # pull toward rest pose (spring), 0..1 per step
    iterations: int = 3
    wind: float = 0.0         # sway amplitude driven by anchor velocity / time
    jitter: float = 0.0       # random wiggle (fuse)


BEHAVIORS = {
    "spring_damper": ChainBehavior(gravity=1.0, damping=0.06, stiffness=0.08),
    "hinge_chain":   ChainBehavior(gravity=1.0, damping=0.02, stiffness=0.0, iterations=4),
    "cloth_trail":   ChainBehavior(gravity=0.6, damping=0.08, stiffness=0.04),
    "wind_sway":     ChainBehavior(gravity=0.4, damping=0.05, stiffness=0.05, wind=1.2),
    "ring_clatter":  ChainBehavior(gravity=1.0, damping=0.015, stiffness=0.25, iterations=2),
    "fuse_wiggle":   ChainBehavior(gravity=-0.1, damping=0.10, stiffness=0.30, jitter=0.6),
    "pendulum":      ChainBehavior(gravity=1.0, damping=0.01, stiffness=0.0, iterations=2),
    "flame":         ChainBehavior(gravity=-0.2, damping=0.2, stiffness=0.6, jitter=0.4),
    "cloth":         ChainBehavior(gravity=0.8, damping=0.07, stiffness=0.06, iterations=4),
    "sash":          ChainBehavior(gravity=0.7, damping=0.05, stiffness=0.04, wind=0.5),
}


class VerletChain:
    def __init__(self, rest_nodes_world, behavior: str, seg: float | None = None) -> None:
        self.behavior_name = behavior
        self.b = BEHAVIORS.get(behavior, BEHAVIORS["spring_damper"])
        self.pos = [tuple(p) for p in rest_nodes_world]
        self.prev = [tuple(p) for p in rest_nodes_world]
        self.rest_len = [length(sub(self.pos[i + 1], self.pos[i])) for i in range(len(self.pos) - 1)]
        self.time = random.random() * 10.0

    def step(self, dt: float, rest_nodes_world, anchor_vel=(0.0, 0.0, 0.0)) -> None:
        """rest_nodes_world: the chain's animated rest shape this frame (node 0 = anchor)."""
        if dt <= 0.0:
            return
        b = self.b
        self.time += dt
        g = mul(GRAVITY, b.gravity)
        n = len(self.pos)
        new_pos = [rest_nodes_world[0]]
        for i in range(1, n):
            p, q = self.pos[i], self.prev[i]
            vel = mul(sub(p, q), 1.0 - b.damping)
            acc = g
            if b.wind:
                sway = math.sin(self.time * 3.1 + i) * b.wind
                acc = add(acc, mul(anchor_vel, -0.6 * b.wind))
                acc = add(acc, (sway, 0.0, math.cos(self.time * 2.3 + i) * b.wind * 0.5))
            if b.jitter:
                acc = add(acc, ((random.random() - 0.5) * 40 * b.jitter, (random.random() - 0.5) * 40 * b.jitter,
                                (random.random() - 0.5) * 40 * b.jitter))
            np_ = add(add(p, vel), mul(acc, dt * dt))
            if b.stiffness:
                np_ = add(np_, mul(sub(rest_nodes_world[i], np_), b.stiffness))
            new_pos.append(np_)
        self.prev = self.pos
        self.pos = new_pos
        # Distance constraint restoration toward the parent (node 0 pinned).
        for _ in range(b.iterations):
            for i in range(n - 1):
                a, c = self.pos[i], self.pos[i + 1]
                d = sub(c, a)
                L = length(d)
                if L < 1e-9:
                    continue
                diff = (L - self.rest_len[i]) / L
                if i == 0:
                    self.pos[i + 1] = sub(c, mul(d, diff))
                else:
                    self.pos[i] = add(a, mul(d, diff * 0.5))
                    self.pos[i + 1] = sub(c, mul(d, diff * 0.5))
        # Keep above the floor.
        self.pos = [(p[0], max(p[1], 0.02), p[2]) for p in self.pos]

    def snap(self, rest_nodes_world) -> None:
        self.pos = [tuple(p) for p in rest_nodes_world]
        self.prev = [tuple(p) for p in rest_nodes_world]
