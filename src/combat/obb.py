"""
Oriented bounding boxes + Separating Axis Theorem (Combat Physics Spec §5.1).

OBB = {C, u0, u1, u2, e0, e1, e2}: centre, orthonormal axes, half extents.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.combat.mathx import add, cross, dot, length, mul, norm, sub, xform_dir, xform_point


@dataclass
class OBB:
    center: tuple
    axes: tuple      # (u0, u1, u2)
    extents: tuple   # (e0, e1, e2)

    @classmethod
    def from_local(cls, matrix, center, axis, half_extents, scale: float = 1.0) -> "OBB":
        """
        Build a world OBB from weapon-local data: `axis` is the blade direction
        (u0); u1 / u2 are completed from the weapon's local X (edge) and Z (flat).
        """
        c = xform_point(matrix, center)
        u0 = norm(xform_dir(matrix, axis))
        x = norm(xform_dir(matrix, (1.0, 0.0, 0.0)))
        u1 = norm(sub(x, mul(u0, dot(x, u0))))
        if length(u1) < 1e-6:
            u1 = norm(xform_dir(matrix, (0.0, 1.0, 0.0)))
        u2 = norm(cross(u0, u1))
        e = tuple(h * scale for h in half_extents)
        return cls(c, (u0, u1, u2), e)

    def corners(self):
        out = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    p = self.center
                    p = add(p, mul(self.axes[0], self.extents[0] * sx))
                    p = add(p, mul(self.axes[1], self.extents[1] * sy))
                    p = add(p, mul(self.axes[2], self.extents[2] * sz))
                    out.append(p)
        return out

    def closest_point(self, p):
        d = sub(p, self.center)
        q = self.center
        for i in range(3):
            dist = max(-self.extents[i], min(self.extents[i], dot(d, self.axes[i])))
            q = add(q, mul(self.axes[i], dist))
        return q


def _project_radius(o: OBB, axis) -> float:
    return sum(o.extents[i] * abs(dot(o.axes[i], axis)) for i in range(3))


def obb_intersect(a: OBB, b: OBB) -> bool:
    """SAT test over the 15 candidate separating axes."""
    t = sub(b.center, a.center)
    axes = list(a.axes) + list(b.axes)
    for i in range(3):
        for j in range(3):
            c = cross(a.axes[i], b.axes[j])
            if length(c) > 1e-6:
                axes.append(norm(c))
    for ax in axes:
        if abs(dot(t, ax)) > _project_radius(a, ax) + _project_radius(b, ax):
            return False
    return True


def obb_sphere(o: OBB, center, radius: float) -> bool:
    q = o.closest_point(center)
    return length(sub(q, center)) <= radius


def contact_point(a: OBB, b: OBB):
    """Approximate contact point between two intersecting OBBs."""
    pa = a.closest_point(b.center)
    pb = b.closest_point(a.center)
    return mul(add(pa, pb), 0.5)
