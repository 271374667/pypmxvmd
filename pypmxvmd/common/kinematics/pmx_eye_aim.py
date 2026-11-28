"""从当前骨架姿态计算可写入眼骨动画的视线旋转。"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin
from typing import Literal

from ..vmd.vmd_frame_codec import Quaternion, Vec3, VmdFrameCodec
from ..vmd.vmd_rotation import VmdRotation
from .pmx_kinematics_math import PmxKinematicsMath as Math
from .pmx_pose_evaluator import PmxPoseResult
from .pmx_skeleton import PmxKinematicsError, PmxSkeleton


@dataclass(frozen=True, slots=True)
class PmxEyeAimOptions:
    """声明视线校准基底、角度上限和目标坐标空间。"""

    forward: Vec3 = (0, 0, -1)
    up: Vec3 = (0, 1, 0)
    yaw_limit_degrees: float = 25.0
    pitch_limit_degrees: float = 15.0
    space: Literal["model", "scene"] = "model"


@dataclass(frozen=True, slots=True)
class PmxEyeAimResult:
    """记录眼骨局部动画旋转及使用的偏航和俯仰角。"""

    bone_index: int
    bone_name: str
    rotation_xyzw: Quaternion
    yaw_degrees: float
    pitch_degrees: float
    limited: bool


class PmxEyeAim:
    """使用已求值眼骨中心与父级坐标计算目标方向。"""

    def __init__(self, skeleton: PmxSkeleton) -> None:
        self._skeleton = skeleton

    def calculate(
        self,
        pose: PmxPoseResult,
        bone_index: int,
        target: Vec3,
        *,
        options: PmxEyeAimOptions | None = None,
    ) -> PmxEyeAimResult:
        """返回可交给眼部控制器的局部旋转。

        Args:
            pose: 包含眼骨及其父级的同帧姿态。
            bone_index: 要瞄准的单眼骨索引。
            target: 目标点。坐标须与选定的姿态空间相同。
            options: 眼骨局部基底、偏航俯仰限制和空间。

        Raises:
            PmxKinematicsError: 依赖缺失或当前眼骨受 IK、物理或者固定轴控制。
        """
        if pose.skeleton_fingerprint != self._skeleton.fingerprint:
            raise PmxKinematicsError("视线请求使用了不同骨架的姿态")
        settings = options or PmxEyeAimOptions()
        if settings.space not in ("model", "scene") or not (
            0 < settings.yaw_limit_degrees < 180
            and 0 < settings.pitch_limit_degrees < 90
        ):
            raise PmxKinematicsError("视线空间或角度上限无效")
        bone = self._skeleton.bone(bone_index)
        local = pose.bone(bone_index)
        if (
            bone.parent_index < 0
            or bone.fixed_axis is not None
            or bone.external_parent_index is not None
            or (
                pose.phase == "after_physics"
                and bone_index in self._skeleton.physics_bones
            )
            or any(
                result.enabled
                and any(
                    link.bone_index == bone_index
                    for link in self._skeleton.bone(result.controller_index).ik_links
                )
                for result in pose.ik_results
            )
        ):
            raise PmxKinematicsError(f"骨骼 {bone_index} 的当前约束不支持直接视线旋转")
        parent = pose.bone(bone.parent_index)
        if settings.space == "model":
            eye_transform, parent_transform = (
                local.model_transform,
                parent.model_transform,
            )
        else:
            eye_transform, parent_transform = (
                local.scene_transform,
                parent.scene_transform,
            )
        if (
            eye_transform is None
            or parent_transform is None
            or local.local_transform is None
        ):
            raise PmxKinematicsError(f"骨骼 {bone_index} 的视线姿态不可用")
        VmdFrameCodec.validate_floats(target, 3, "gaze.target")
        delta = Math.subtract(target, eye_transform.translation)
        if hypot(*delta) <= 1e-8:
            raise PmxKinematicsError("视线目标过于靠近眼球中心")
        direction = Math.rotate(VmdRotation.conjugate(parent_transform.rotation), delta)
        forward = VmdRotation.unit_vector(settings.forward)
        right = VmdRotation.unit_vector(Math.cross(forward, settings.up))
        up = Math.cross(right, forward)
        x, y, z = (
            Math.dot(direction, right),
            Math.dot(direction, up),
            Math.dot(direction, forward),
        )
        yaw = atan2(x, z)
        pitch = atan2(y, hypot(x, z))
        limited_yaw = self._limit(yaw, settings.yaw_limit_degrees)
        limited_pitch = self._limit(pitch, settings.pitch_limit_degrees)
        clamped = Math.add(
            Math.add(
                Math.scale(right, sin(limited_yaw)),
                Math.scale(forward, cos(limited_yaw)),
            ),
            Math.scale(up, sin(limited_pitch) / cos(limited_pitch)),
        )
        desired = VmdRotation.between(forward, clamped)
        # 动画旋转之后的 Morph 和付与分量由当前姿态给出。
        post = Math.multiply(
            VmdRotation.conjugate(local.animation_delta.rotation),
            local.local_transform.rotation,
        )
        result = Math.multiply(desired, VmdRotation.conjugate(post))
        return PmxEyeAimResult(
            bone_index,
            bone.name_jp,
            result,
            degrees(limited_yaw),
            degrees(limited_pitch),
            (limited_yaw, limited_pitch) != (yaw, pitch),
        )

    @staticmethod
    def _limit(angle: float, maximum: float) -> float:
        limit = radians(maximum)
        return min(limit, max(-limit, angle))
