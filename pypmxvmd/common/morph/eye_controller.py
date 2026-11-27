"""将眼皮闭合与经校准的视线写成独立请求。"""

from collections.abc import Mapping
from math import acos, degrees, hypot
from typing import Self

from ..expressions.expression_profile import MorphPose
from ..io.vmd_codec import VmdCodec
from ..io.vmd_layout import VmdReadOptions
from ..vmd.vmd_frame_codec import Quaternion, Vec3, VmdBoneTransform, VmdFrameCodec
from ..vmd.vmd_rotation import VmdRotation
from .morph_control_plan import _ControlRequests
from .morph_rig_profile import (
    IDENTITY_ROTATION,
    BlinkTiming,
    EyeSide,
    GazeReferencePose,
    GazeSpace,
    MorphRigProfile,
    _EyeBone,
)


class EyeController:
    """通过已绑定的眼球骨骼与眼皮轨道控制眼部。"""

    def __init__(
        self,
        requests: _ControlRequests,
        rig: MorphRigProfile,
        eyes: Mapping[str, _EyeBone],
    ) -> None:
        self._requests: _ControlRequests = requests
        self._rig: MorphRigProfile = rig
        self._eyes: Mapping[str, _EyeBone] = eyes

    def set_lid_closure(
        self, *, frame: int, left: float | None = None, right: float | None = None
    ) -> Self:
        """独立调节左右眼皮，None 保持该侧。"""
        VmdCodec.validate_frame(frame, context="eye.lid")
        for pose, factor, label in self._lids(left, right):
            self._requests.morph(pose.scaled(factor), frame, label)
        return self

    def blink(
        self, start_frame: int, *, timing: BlinkTiming, side: EyeSide = "both"
    ) -> Self:
        """按离散帧烘焙闭合、保持和释放端点。"""
        if side not in ("left", "right", "both"):
            raise ValueError(f"眨眼侧别无效：{side!r}")
        VmdCodec.validate_frame(start_frame, context="blink.start")
        hold_end = timing.close_frames + timing.hold_frames
        duration = hold_end + timing.open_frames
        VmdCodec.validate_frame(start_frame + duration, context="blink.end")
        if duration >= VmdReadOptions().max_section_frames:
            raise ValueError("眨眼烘焙超过单段帧数上限")
        left = 1.0 if side in ("left", "both") else None
        right = 1.0 if side in ("right", "both") else None
        bindings = self._lids(left, right)
        if not bindings:
            return self
        for offset in range(duration + 1):
            if offset < timing.close_frames:
                weight = offset / timing.close_frames
            elif offset <= hold_end:
                weight = 1.0
            else:
                weight = (duration - offset) / timing.open_frames
            for pose, _, label in bindings:
                self._requests.morph(
                    pose.scaled(weight), start_frame + offset, f"{label}眨眼"
                )
        return self

    def _lids(
        self, left: float | None, right: float | None
    ) -> tuple[tuple[MorphPose, float, str], ...]:
        left = None if left is None else MorphPose.validate_weight(left)
        right = None if right is None else MorphPose.validate_weight(right)
        if left is not None and left == right and self._rig.both_lids is not None:
            return ((self._rig.both_lids, left, "双眼眼皮"),)
        layers: list[tuple[MorphPose, float, str]] = []
        for value, pose, label in (
            (left, self._rig.left_lid, "左眼眼皮"),
            (right, self._rig.right_lid, "右眼眼皮"),
        ):
            if value is not None:
                if pose is None:
                    self._requests.missing("lid_unbound", f"模型缺少{label}的独立绑定")
                else:
                    layers.append((pose, value, label))
        return tuple(layers)

    def set_rotation(
        self, bone_name: str, rotation_xyzw: Quaternion, *, frame: int
    ) -> Self:
        """在已绑定眼骨上指定精确局部旋转。"""
        VmdCodec.validate_frame(frame, context="eye.rotation")
        eye = self._eyes.get(bone_name)
        if eye is None or not eye.rotateable:
            self._requests.missing(
                "rotation_unbound", f"眼部骨骼 {bone_name!r} 无可旋转绑定"
            )
            return self
        try:
            self._validate_rotation(eye, rotation_xyzw)
        except ValueError as exc:
            self._requests.missing("eye_rotation", str(exc))
        else:
            x, y, z, w = rotation_xyzw
            self._requests.bone(
                VmdBoneTransform(bone_name, frame, rotation_xyzw=(x, y, z, w)),
                "眼骨精确旋转",
            )
        return self

    def set_offset(self, bone_name: str, offset: Vec3, *, frame: int) -> Self:
        """仅在模型和配置都允许平移时排入局部位移。"""
        VmdCodec.validate_frame(frame, context="eye.position")
        VmdFrameCodec.validate_floats(offset, 3, "eye.position")
        eye = self._eyes.get(bone_name)
        if eye is None or not eye.translateable:
            self._requests.missing(
                "translation_unbound", f"眼部骨骼 {bone_name!r} 不允许平移"
            )
        else:
            x, y, z = offset
            self._requests.bone(
                VmdBoneTransform(bone_name, frame, position=(x, y, z)), "眼骨精确位移"
            )
        return self

    def look_at(
        self,
        target: Vec3,
        *,
        frame: int,
        space: GazeSpace = "head_local",
        reference_pose: GazeReferencePose | None = None,
    ) -> Self:
        """将头部局部、模型或世界目标换算为明确的眼球骨骼键。"""
        VmdCodec.validate_frame(frame, context="gaze")
        VmdFrameCodec.validate_floats(target, 3, "gaze.target")
        if space not in ("head_local", "model", "world"):
            raise ValueError(f"视线坐标系无效：{space!r}")
        if reference_pose is not None and (
            reference_pose.frame != frame or reference_pose.space != space
        ):
            self._requests.missing("gaze_reference", "视线参考姿态的帧号或坐标系不匹配")
            return self
        if space != "head_local":
            if reference_pose is None:
                self._requests.missing(
                    "gaze_reference", "模型或世界坐标视线需要当前帧头部姿态"
                )
                return self
            target = VmdRotation.rotate(
                VmdRotation.conjugate(reference_pose.head_rotation_xyzw),
                self._subtract(target, reference_pose.head_position),
            )
        requests = self._rig.gaze_bones
        if not requests:
            self._requests.missing("gaze_unbound", "模型缺少已校准的视线骨骼")
            return self
        if len(requests) > 1 and any(
            eye.calibration.side == "both"
            for name, eye in self._eyes.items()
            if name in requests
        ):
            self._requests.missing(
                "gaze_inheritance", "一次共同转向不能同时给双目控制骨和单眼骨写键"
            )
            return self
        inherited = (
            dict(reference_pose.inherited_rotations)
            if reference_pose is not None
            else {}
        )
        for name in requests:
            eye = self._eyes.get(name)
            if eye is None or eye.center is None or not eye.rotateable:
                self._requests.missing(
                    "gaze_unbound", f"骨骼 {name!r} 缺少眼球旋转或中心绑定"
                )
                continue
            try:
                rotation = self._aim(eye, target, inherited)
                self._validate_rotation(eye, rotation)
            except ValueError as exc:
                self._requests.missing("gaze_calibration", f"{name!r} 视线失败，{exc}")
            else:
                self._requests.bone(
                    VmdBoneTransform(name, frame, rotation_xyzw=rotation), "视线"
                )
        return self

    @classmethod
    def _aim(
        cls, eye: _EyeBone, target: Vec3, inherited: Mapping[str, Quaternion]
    ) -> Quaternion:
        assert eye.center is not None
        basis = eye.calibration.basis_xyzw
        inverse = VmdRotation.conjugate(basis)
        delta = VmdRotation.rotate(inverse, cls._subtract(target, eye.center))
        result = VmdRotation.between(eye.calibration.forward, delta)
        if eye.inherited is not None:
            name, ratio = eye.inherited
            if name not in inherited:
                raise ValueError(f"需要继承骨骼 {name!r} 的当前帧旋转")
            local = VmdRotation.multiply(
                VmdRotation.multiply(inverse, inherited[name]), basis
            )
            effect = VmdRotation.slerp(IDENTITY_ROTATION, local, ratio)
            result = VmdRotation.unit(
                VmdRotation.multiply(VmdRotation.conjugate(effect), result)
            )
        return result

    @staticmethod
    def _validate_rotation(eye: _EyeBone, rotation: Quaternion) -> None:
        x, y, z, w = VmdRotation.unit(rotation)
        turn = 2 * degrees(acos(min(1.0, abs(w))))
        if turn > eye.calibration.max_angle_degrees + 1e-6:
            raise ValueError(
                f"眼球转角 {turn:.3f} 度超过绑定限值 {eye.calibration.max_angle_degrees} 度"
            )
        if eye.fixed_axis is not None and hypot(x, y, z) > 1e-8:
            vx, vy, vz = VmdRotation.unit_vector((x, y, z))
            a, b, c = eye.fixed_axis
            if abs(vx * a + vy * b + vz * c) < 1 - 1e-6:
                raise ValueError("旋转轴违背 PMX 骨骼固定轴")

    @staticmethod
    def _subtract(left: Vec3, right: Vec3) -> Vec3:
        return left[0] - right[0], left[1] - right[1], left[2] - right[2]
