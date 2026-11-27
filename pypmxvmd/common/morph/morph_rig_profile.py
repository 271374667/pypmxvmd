"""定义面部门面所需的模型绑定与几何校准。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from ..expressions.expression_profile import MorphPose
from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..models.pmx import PmxBone, PmxModel
from ..vmd.vmd_frame_codec import Quaternion, Vec3, VmdFrameCodec
from ..vmd.vmd_rotation import VmdRotation

EyeSide = Literal["left", "right", "both"]
GazeSpace = Literal["head_local", "model", "world"]
IDENTITY_ROTATION: Quaternion = (0, 0, 0, 1)


@dataclass(frozen=True, slots=True)
class EyeBoneBinding:
    """描述模型原名、视线初始轴、局部基准和能力限制。"""

    bone_name: str
    side: EyeSide
    forward: Vec3 = (0, 0, -1)
    center: Vec3 | None = None
    basis_xyzw: Quaternion = IDENTITY_ROTATION
    max_angle_degrees: float = 60.0
    allow_translation: bool = False

    def __post_init__(self) -> None:
        """验证校准轴、角度和名称编码。"""
        VmdCodec.encode_name(self.bone_name, 15, context="eye.bone.name")
        if self.side not in ("left", "right", "both"):
            raise ValueError(f"眼部侧别无效：{self.side!r}")
        object.__setattr__(self, "forward", VmdRotation.unit_vector(self.forward))
        object.__setattr__(self, "basis_xyzw", VmdRotation.unit(self.basis_xyzw))
        if self.center is not None:
            VmdFrameCodec.validate_floats(self.center, 3, "eye.center")
            object.__setattr__(self, "center", tuple(self.center))
        if not 0 < self.max_angle_degrees <= 180:
            raise ValueError("眼球最大转角须在 (0, 180] 度范围内")


@dataclass(frozen=True, slots=True)
class GazeReferencePose:
    """在指定帧提供从头部局部到目标空间的变换和继承旋转。

    Attributes:
        frame: 参考姿态的 VMD 帧号。
        space: 头部位置与方向所处的目标空间。
        head_position: 头部原点在目标空间的位置。
        head_rotation_xyzw: 头部局部轴在目标空间的旋转。
        inherited_rotations: 继承来源骨骼原名和该帧在头部局部空间的旋转。
    """

    frame: int
    space: GazeSpace
    head_position: Vec3 = (0, 0, 0)
    head_rotation_xyzw: Quaternion = IDENTITY_ROTATION
    inherited_rotations: tuple[tuple[str, Quaternion], ...] = ()

    def __post_init__(self) -> None:
        """验证帧号、空间和引用的数值。"""
        VmdCodec.validate_frame(self.frame, context="gaze.reference")
        if self.space not in ("head_local", "model", "world"):
            raise ValueError(f"视线参考坐标系无效：{self.space!r}")
        VmdFrameCodec.validate_floats(self.head_position, 3, "gaze.head_position")
        object.__setattr__(self, "head_position", tuple(self.head_position))
        object.__setattr__(
            self, "head_rotation_xyzw", VmdRotation.unit(self.head_rotation_xyzw)
        )
        rotations = tuple(
            (name, VmdRotation.unit(rotation))
            for name, rotation in self.inherited_rotations
        )
        if len(dict(rotations)) != len(rotations):
            raise ValueError("视线参考姿态重复指定同一继承骨骼")
        object.__setattr__(self, "inherited_rotations", rotations)


@dataclass(frozen=True, slots=True)
class BlinkTiming:
    """以帧数规定闭合、保持和睁开的时间。"""

    close_frames: int
    hold_frames: int
    open_frames: int

    def __post_init__(self) -> None:
        """拒绝无法产生闭合与释放端点的时序。"""
        if (
            any(
                type(value) is not int
                for value in (self.close_frames, self.hold_frames, self.open_frames)
            )
            or self.close_frames <= 0
            or self.open_frames <= 0
            or self.hold_frames < 0
        ):
            raise ValueError("眨眼闭合和睁开须至少一帧，保持须为非负整数")


@dataclass(frozen=True, slots=True)
class MorphRigProfile:
    """明确绑定眼球、眼皮、张口及口形的模型配置。"""

    head_bone: str | None = None
    eye_bones: tuple[EyeBoneBinding, ...] = ()
    gaze_bones: tuple[str, ...] = ()
    left_lid: MorphPose | None = None
    right_lid: MorphPose | None = None
    both_lids: MorphPose | None = None
    mouth_open: MorphPose | None = None
    mouth_closed: MorphPose | None = None
    visemes: tuple[tuple[str, MorphPose], ...] = ()
    source_sha256: str | None = None

    def __post_init__(self) -> None:
        """快照化明确绑定，并验证重复标识。"""
        bones = tuple(self.eye_bones)
        gaze = tuple(self.gaze_bones)
        visemes = tuple(self.visemes)
        known = {binding.bone_name for binding in bones}
        if len(known) != len(bones) or len(set(gaze)) != len(gaze):
            raise ValueError("面部配置重复指定眼球或视线骨骼")
        if set(gaze) - known:
            raise ValueError("视线骨骼须来自明确的眼球校准")
        if len(dict(visemes)) != len(visemes):
            raise ValueError("面部配置包含重复口形标识")
        if self.source_sha256 is not None and (
            len(self.source_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.source_sha256)
        ):
            raise ValueError("面部配置绑定的 PMX SHA-256 格式无效")
        object.__setattr__(self, "eye_bones", bones)
        object.__setattr__(self, "gaze_bones", gaze)
        object.__setattr__(self, "visemes", visemes)

    @classmethod
    def tda_v4x(cls) -> MorphRigProfile:
        """构造绑定已核对版本的 Tda V4X 配置。"""
        return cls(
            head_bone="頭",
            eye_bones=(
                EyeBoneBinding("両目", "both"),
                EyeBoneBinding("左目", "left"),
                EyeBoneBinding("右目", "right"),
            ),
            gaze_bones=("両目",),
            left_lid=MorphPose({"ウィンク": 1.0}),
            right_lid=MorphPose({"ウィンク右": 1.0}),
            both_lids=MorphPose({"まばたき": 1.0}),
            mouth_open=MorphPose({"あ": 1.0}),
            visemes=tuple(
                (name, MorphPose({name: 1.0}))
                for name in ("あ", "い", "う", "え", "お")
            ),
            source_sha256="a3876a152b456d4d4e99b2b8fbb7d87c5308c0ad0c624b3163a7dc84dcbaca77",
        )

    def _bind(
        self, model: PmxModel, source_sha256: str | None
    ) -> tuple[dict[str, _EyeBone], tuple[str, ...]]:
        if self.source_sha256 is not None and self.source_sha256 != source_sha256:
            raise ValueError("面部配置绑定的 PMX 来源与当前模型不一致")
        by_name: dict[str, list[PmxBone]] = defaultdict(list)
        for bone in model.bones:
            by_name[bone.name_jp].append(bone)
        head = by_name.get(self.head_bone, []) if self.head_bone is not None else []
        eyes: dict[str, _EyeBone] = {}
        issues: list[str] = []
        if self.head_bone is not None and len(head) != 1:
            issues.append(f"头部骨骼 {self.head_bone!r} 有 {len(head)} 个匹配")
        for calibration in self.eye_bones:
            matches = by_name.get(calibration.bone_name, [])
            if len(matches) != 1:
                issues.append(
                    f"眼球骨骼 {calibration.bone_name!r} 有 {len(matches)} 个匹配"
                )
                continue
            bone = matches[0]
            center = calibration.center
            if center is None and len(head) == 1:
                x, y, z = bone.position
                hx, hy, hz = head[0].position
                center = (x - hx, y - hy, z - hz)
            inherited: tuple[str, float] | None = None
            if bone.bone_flags.inherit_rot and bone.inherit_ratio != 0:
                index, ratio = bone.inherit_parent_index, bone.inherit_ratio
                if (
                    index is None
                    or ratio is None
                    or not 0 <= index < len(model.bones)
                    or not isfinite(ratio)
                ):
                    issues.append(f"眼球骨骼 {bone.name_jp!r} 的继承数据无效")
                    continue
                inherited = (model.bones[index].name_jp, ratio)
                if len(by_name[inherited[0]]) != 1:
                    issues.append(f"继承骨骼 {inherited[0]!r} 的名称不唯一")
                    continue
            fixed: Vec3 | None = None
            if bone.fixed_axis is not None:
                try:
                    fx, fy, fz = bone.fixed_axis
                    fixed = VmdRotation.unit_vector((fx, fy, fz))
                except (ValueError, VmdEncodingError) as exc:
                    issues.append(f"眼球骨骼 {bone.name_jp!r} 固定轴无效，{exc}")
                    continue
            eyes[bone.name_jp] = _EyeBone(
                calibration,
                center,
                bone.bone_flags.rotateable,
                calibration.allow_translation and bone.bone_flags.translateable,
                inherited,
                fixed,
            )
        return eyes, tuple(issues)


@dataclass(frozen=True, slots=True)
class _EyeBone:
    """保存从 PMX 和明确校准共同得到的视线控制条件。"""

    calibration: EyeBoneBinding
    center: Vec3 | None
    rotateable: bool
    translateable: bool
    inherited: tuple[str, float] | None
    fixed_axis: Vec3 | None
