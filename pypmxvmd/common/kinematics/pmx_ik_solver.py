"""在指定的 PMX 链链接上迭代求解受限旋转。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import acos, atan2, hypot, pi
from typing import Literal

from ..vmd.vmd_frame_codec import Quaternion, Vec3
from .pmx_kinematics_math import PmxKinematicsMath as Math
from .pmx_skeleton import PmxBoneSnapshot, PmxIkLinkSnapshot

_EPS = 1e-12
_IDENTITY: Quaternion = (0.0, 0.0, 0.0, 1.0)
_AXES: tuple[Vec3, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass(frozen=True, slots=True)
class PmxIkResult:
    """记录一次 IK 链执行及该链停止时的求解残差。"""

    controller_index: int
    target_index: int
    enabled: bool
    enable_source: str
    iterations: int
    initial_residual: float | None
    final_residual: float | None
    best_residual: float | None
    stop_reason: Literal[
        "disabled",
        "converged",
        "iteration_limit",
        "stalled",
        "unsupported_chain",
        "unavailable_dependencies",
        "deferred",
    ]
    affected_bones: tuple[int, ...]

    @property
    def converged(self) -> bool:
        """返回该链完成时是否达到位置容差。"""
        return self.stop_reason == "converged"


class PmxIkSolver:
    """使用当前局部和模型空间变换执行确定性的 CCD。"""

    def __init__(
        self,
        rotations: dict[int, Quaternion],
        position: Callable[[int], Vec3],
        local_rotation: Callable[[int], Quaternion],
        parent_rotation: Callable[[int], Quaternion],
        update: Callable[[int], None],
    ) -> None:
        self._rotations = rotations
        self._position = position
        self._local_rotation = local_rotation
        self._parent_rotation = parent_rotation
        self._update = update

    def solve(
        self,
        chain: PmxBoneSnapshot,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
    ) -> PmxIkResult:
        """执行链接顺序和每步弧度上限并保留残差最小的合法姿态。"""
        target = chain.ik_target_index
        assert target is not None
        initial = self._distance(chain.index, target)
        angles: dict[int, Vec3] = {}
        for link in chain.ik_links:
            if link.limit_min is None or link.limit_max is None:
                continue
            local = self._local_rotation(link.bone_index)
            bounded = Math.limit_angles(
                local, link.limit_min, link.limit_max, (0.0, 0.0, 0.0)
            )
            angles[link.bone_index] = bounded
            self._apply_local(link.bone_index, local, Math.euler_xyz(bounded))

        best = self._distance(chain.index, target)
        saved = self._snapshot(chain)
        iterations = 0
        tried_fold = False
        seed: int | None = None
        reason: Literal["converged", "iteration_limit", "stalled"] = "iteration_limit"
        step = chain.ik_angle_limit or 0.0
        for _ in range(chain.ik_loop_count or 0):
            if best <= tolerance:
                break
            iterations += 1
            previous = best
            for link in chain.ik_links:
                if link.bone_index == seed:
                    continue
                self._step(chain.index, target, link, step, angles)
                residual = self._distance(chain.index, target)
                if residual < best:
                    best = residual
                    saved = self._snapshot(chain)
                if best <= tolerance:
                    break
            seed = None
            if previous - best <= _EPS:
                if (
                    not tried_fold
                    and iterations < (chain.ik_loop_count or 0)
                    and len(chain.ik_links) > 1
                ):
                    tried_fold = True
                    seed = self._seed_fold(target, chain.ik_links, step, angles)
                    if seed is not None:
                        continue
                reason = "stalled"
                break
        for index, rotation in saved.items():
            self._rotations[index] = rotation
            self._update(index)
        if best <= tolerance:
            reason = "converged"
        return PmxIkResult(
            chain.index,
            target,
            True,
            source,
            iterations,
            initial,
            self._distance(chain.index, target),
            best,
            reason,
            affected,
        )

    def _snapshot(self, chain: PmxBoneSnapshot) -> Mapping[int, Quaternion]:
        return {
            link.bone_index: self._rotations.get(link.bone_index, _IDENTITY)
            for link in chain.ik_links
        }

    def _distance(self, first: int, second: int) -> float:
        return hypot(*Math.subtract(self._position(first), self._position(second)))

    def _apply_local(
        self, index: int, current: Quaternion, desired: Quaternion
    ) -> None:
        increment = Math.multiply(desired, Math.conjugate(current))
        self._rotations[index] = Math.multiply(
            increment, self._rotations.get(index, _IDENTITY)
        )
        self._update(index)

    def _step(
        self,
        controller: int,
        target: int,
        link: PmxIkLinkSnapshot,
        step: float,
        angles: dict[int, Vec3],
    ) -> None:
        if step <= _EPS:
            return
        index = link.bone_index
        pivot = self._position(index)
        inverse = Math.conjugate(self._parent_rotation(index))
        first = Math.rotate(inverse, Math.subtract(self._position(target), pivot))
        second = Math.rotate(inverse, Math.subtract(self._position(controller), pivot))
        if min(hypot(*first), hypot(*second)) <= _EPS:
            return
        current = self._local_rotation(index)
        low, high = link.limit_min, link.limit_max
        if low is not None and high is not None:
            m0 = high[0] - low[0] > _EPS
            m1 = high[1] - low[1] > _EPS
            m2 = high[2] - low[2] > _EPS
            movable_count = m0 + m1 + m2
            if movable_count == 0:
                return
            if movable_count == 1:
                axis = 0 if m0 else (1 if m1 else 2)
                angle = self._hinge(first, second, angles[index], axis, low, high, step)
                angles[index] = angle
                self._apply_local(index, current, Math.euler_xyz(angle))
                return
        rotation = Math.between(first, second)
        angle_size = 2 * acos(min(abs(rotation[3]), 1.0))
        if angle_size <= _EPS:
            return
        fraction = min(1.0, step / angle_size)
        for _ in range(16):
            delta = Math.slerp_identity(rotation, fraction)
            desired = Math.multiply(delta, current)
            if low is not None and high is not None:
                bounded = Math.limit_angles(desired, low, high, angles[index])
                desired = Math.euler_xyz(bounded)
                dot = abs(sum(a * b for a, b in zip(current, desired, strict=True)))
                if 2 * acos(min(dot, 1.0)) > step + 1e-9:
                    fraction /= 2
                    continue
                angles[index] = bounded
            self._apply_local(index, current, desired)
            break

    def _seed_fold(
        self,
        target: int,
        links: tuple[PmxIkLinkSnapshot, ...],
        step: float,
        angles: dict[int, Vec3],
    ) -> int | None:
        """在停滞时尝试一次小角度试弯以脱离共线位置。"""
        if step <= _EPS:
            return None
        for link_index in range(max(0, len(links) - 1)):
            link = links[link_index]
            index = link.bone_index
            current = self._local_rotation(index)
            direction = Math.subtract(self._position(target), self._position(index))
            direction = Math.rotate(
                Math.conjugate(self._parent_rotation(index)), direction
            )
            for axis in sorted(_AXES, key=lambda axis: abs(Math.dot(axis, direction))):
                for sign in (1, -1):
                    change = Math.axis_angle(axis, sign * min(step, 0.2))
                    candidate = Math.multiply(change, current)
                    bounded = None
                    if link.limit_min is not None and link.limit_max is not None:
                        bounded = Math.limit_angles(
                            candidate, link.limit_min, link.limit_max, angles[index]
                        )
                        candidate = Math.euler_xyz(bounded)
                    dot = abs(
                        sum(a * b for a, b in zip(current, candidate, strict=True))
                    )
                    magnitude = 2 * acos(min(1.0, dot))
                    if not 1e-8 < magnitude <= step + 1e-9:
                        continue
                    self._apply_local(index, current, candidate)
                    if bounded is not None:
                        angles[index] = bounded
                    return index
        return None

    @staticmethod
    def _hinge(
        first: Vec3,
        second: Vec3,
        angles: Vec3,
        axis: int,
        low: Vec3,
        high: Vec3,
        step: float,
    ) -> Vec3:
        later: Vec3 = (0, angles[1] if axis == 0 else 0, angles[2] if axis < 2 else 0)
        direction = Math.rotate(Math.euler_xyz(later), _AXES[axis])
        left = Math.subtract(first, Math.scale(direction, Math.dot(first, direction)))
        right = Math.subtract(
            second, Math.scale(direction, Math.dot(second, direction))
        )
        if min(hypot(*left), hypot(*right)) <= _EPS:
            return angles
        delta = atan2(
            Math.dot(direction, Math.cross(left, right)), Math.dot(left, right)
        )
        if Math.dot(left, right) < 0 and abs(abs(delta) - pi) < _EPS:
            delta = (
                abs(delta)
                if high[axis] - angles[axis] >= angles[axis] - low[axis]
                else -abs(delta)
            )
        changed = list(angles)
        changed[axis] = min(
            high[axis], max(low[axis], angles[axis] + min(step, max(-step, delta)))
        )
        return changed[0], changed[1], changed[2]
