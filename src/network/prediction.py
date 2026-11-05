"""
Client Prediction and Reconciliation engine with lag-compensated hurtbox history.
Compliant with SPECS.md Section 3.3.
"""

import time
import math
from typing import List, Tuple, Dict, Optional
from dataclasses import dataclass
from src.config import RECONCILIATION_POS_THRESHOLD, RECONCILIATION_LERP_ALPHA, LAG_COMPENSATION_BUFFER_MS


@dataclass
class HurtboxSnapshot:
    timestamp_ms: float
    position: Tuple[float, float, float]
    radius: float
    height: float


class LagCompensatedHistory:
    """Rolling ring buffer storing recent hurtbox snapshots for rewinding."""

    def __init__(self, max_history_ms: float = LAG_COMPENSATION_BUFFER_MS):
        self.max_history_ms = max_history_ms
        self.history: List[HurtboxSnapshot] = []

    def record(self, pos: Tuple[float, float, float], radius: float, height: float):
        now_ms = time.time() * 1000.0
        self.history.append(HurtboxSnapshot(now_ms, pos, radius, height))
        # Purge older than max_history_ms
        cutoff = now_ms - self.max_history_ms
        while self.history and self.history[0].timestamp_ms < cutoff:
            self.history.pop(0)

    def sample_at(self, target_time_ms: float) -> Optional[Tuple[float, float, float]]:
        """Interpolate position at past target timestamp."""
        if not self.history:
            return None
        if target_time_ms <= self.history[0].timestamp_ms:
            return self.history[0].position
        if target_time_ms >= self.history[-1].timestamp_ms:
            return self.history[-1].position

        for i in range(len(self.history) - 1):
            s1 = self.history[i]
            s2 = self.history[i + 1]
            if s1.timestamp_ms <= target_time_ms <= s2.timestamp_ms:
                span = s2.timestamp_ms - s1.timestamp_ms
                if span <= 0.0001:
                    return s1.position
                t = (target_time_ms - s1.timestamp_ms) / span
                return (
                    s1.position[0] + (s2.position[0] - s1.position[0]) * t,
                    s1.position[1] + (s2.position[1] - s1.position[1]) * t,
                    s1.position[2] + (s2.position[2] - s1.position[2]) * t,
                )
        return self.history[-1].position


class StateReconciler:
    """Handles client-side smoothing and reconciliation towards host authoritative state."""

    def __init__(self, delta_threshold: float = RECONCILIATION_POS_THRESHOLD, alpha: float = RECONCILIATION_LERP_ALPHA):
        self.threshold = delta_threshold
        self.alpha = alpha
        self.lerp_frames_remaining = 0
        self.target_server_pos: Optional[Tuple[float, float, float]] = None

    def on_server_snapshot(self, client_pos: Tuple[float, float, float], server_pos: Tuple[float, float, float]):
        dx = client_pos[0] - server_pos[0]
        dy = client_pos[1] - server_pos[1]
        dz = client_pos[2] - server_pos[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)

        if dist > self.threshold:
            self.target_server_pos = server_pos
            self.lerp_frames_remaining = 3  # Smooth over 3 frames
        else:
            self.lerp_frames_remaining = 0

    def step_smooth(self, current_pos: Tuple[float, float, float]) -> Tuple[float, float, float]:
        if self.lerp_frames_remaining > 0 and self.target_server_pos:
            self.lerp_frames_remaining -= 1
            sp = self.target_server_pos
            # P_client = (1 - alpha) * P_client + alpha * P_server
            new_pos = (
                (1.0 - self.alpha) * current_pos[0] + self.alpha * sp[0],
                (1.0 - self.alpha) * current_pos[1] + self.alpha * sp[1],
                (1.0 - self.alpha) * current_pos[2] + self.alpha * sp[2],
            )
            return new_pos
        return current_pos
