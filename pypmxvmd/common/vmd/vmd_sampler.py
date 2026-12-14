"""按显示段各自的曲线与离散规则采样 VMD。"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Generic, Literal, TypeVar

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..io.vmd_layout import VmdSection
from ..models.vmd import VmdMorphFrame
from .vmd_document import VmdDocument
from .vmd_edit_plan import VmdEditConflictError
from .vmd_frame_codec import (
    LINEAR_BONE_INTERPOLATION,
    Vec3,
    VmdBoneKey,
    VmdCameraKey,
    VmdIkKey,
    VmdIkToggle,
    VmdLightKey,
    VmdShadowKey,
)
from .vmd_rotation import VmdRotation
from .vmd_track_operations import VmdSelection

_Key = TypeVar(
    "_Key",
    bound=VmdBoneKey
    | VmdCameraKey
    | VmdLightKey
    | VmdShadowKey
    | VmdMorphFrame
    | VmdIkKey,
)


@dataclass(frozen=True, slots=True)
class VmdSample:
    """保存来源采样时间和在指定整数帧可写出的六类记录。"""

    source_frame: float
    output_frame: int
    bones: tuple[VmdBoneKey, ...]
    morphs: tuple[VmdMorphFrame, ...]
    camera: VmdCameraKey | None
    light: VmdLightKey | None
    shadow: VmdShadowKey | None
    ik: VmdIkKey | None


class _Track(Generic[_Key]):
    """按时间排序并查找唯一的采样区间。"""

    def __init__(self, frames: Iterable[_Key], name: str) -> None:
        self.keys: tuple[_Key, ...] = tuple(
            sorted(frames, key=lambda frame: frame.frame_number)
        )
        self.times: tuple[int, ...] = tuple(frame.frame_number for frame in self.keys)
        if len(set(self.times)) != len(self.times):
            raise VmdEditConflictError(f"{name}：轨道有重复帧，无法插值")

    def sample(
        self, frame: float, output: int, blend: Callable[[_Key, _Key, float, int], _Key]
    ) -> _Key | None:
        """取相邻端点，默认在范围外保持首末值。"""
        if not self.keys:
            return None
        index = bisect_right(self.times, frame)
        if index == 0:
            return blend(self.keys[0], self.keys[0], 0, output)
        left = self.keys[index - 1]
        if index == len(self.keys) or left.frame_number == frame:
            return blend(left, left, 0, output)
        right = self.keys[index]
        ratio = (frame - left.frame_number) / (right.frame_number - left.frame_number)
        return blend(left, right, ratio, output)


class VmdSampler:
    """从原始 VMD 记录采样并烘焙调用者明确给定的时间点。

    Note:
        Bone 默认使用后一个键的 Bézier 控制点。可显式选择前一个键。
        Camera 使用后一个键的控制点。
        Morph、灯光及同模式阴影按数值线性插值。模式和 IK 为离散值。
    """

    def __init__(
        self,
        document: VmdDocument,
        *,
        selection: VmdSelection | None = None,
        bone_curve: Literal["right", "left"] = "right",
    ) -> None:
        if bone_curve not in ("right", "left"):
            raise VmdEncodingError(f"未知骨骼曲线端点: {bone_curve!r}")
        self._bone_curve = bone_curve
        self._source: VmdDocument = document
        select = selection or VmdSelection()
        self._selection: VmdSelection = select
        names = None if select.names is None else frozenset(select.names)
        bones: dict[str, list[VmdBoneKey]] = defaultdict(list)
        morphs: dict[str, list[VmdMorphFrame]] = defaultdict(list)
        if VmdSection.BONE in select.sections:
            for bone in document.read_bone_frames():
                if names is None or bone.bone_name in names:
                    bones[bone.bone_name].append(bone)
        if VmdSection.MORPH in select.sections:
            for morph in document.read_morph_frames():
                if names is None or morph.morph_name in names:
                    morphs[morph.morph_name].append(morph)
        self._bones: tuple[_Track[VmdBoneKey], ...] = tuple(
            _Track(items, f"bone {name!r}") for name, items in bones.items()
        )
        self._morphs: tuple[_Track[VmdMorphFrame], ...] = tuple(
            _Track(items, f"morph {name!r}") for name, items in morphs.items()
        )
        self._camera: _Track[VmdCameraKey] = _Track(
            document.read_camera_frames()
            if VmdSection.CAMERA in select.sections and names is None
            else (),
            "camera",
        )
        self._light: _Track[VmdLightKey] = _Track(
            document.read_light_frames()
            if VmdSection.LIGHT in select.sections and names is None
            else (),
            "light",
        )
        self._shadow: _Track[VmdShadowKey] = _Track(
            document.read_shadow_frames()
            if VmdSection.SHADOW in select.sections and names is None
            else (),
            "shadow",
        )
        self._ik: _Track[VmdIkKey] = _Track(
            document.read_ik_frames() if VmdSection.IK in select.sections else (), "ik"
        )
        toggles: dict[str, list[tuple[int, VmdIkToggle]]] = defaultdict(list)
        for frame in self._ik.keys:
            seen: set[str] = set()
            for item in frame.toggles:
                if item.bone_name in seen:
                    raise VmdEditConflictError(
                        f"ik @ frame {frame.frame_number}：开关名称重复"
                    )
                seen.add(item.bone_name)
                if names is None or item.bone_name in names:
                    toggles[item.bone_name].append((frame.frame_number, item))
        self._toggles: tuple[tuple[tuple[int, ...], tuple[VmdIkToggle, ...]], ...] = (
            tuple(
                (tuple(time for time, _ in group), tuple(item for _, item in group))
                for group in toggles.values()
            )
        )

    def sample(self, source_frame: float, *, output_frame: int) -> VmdSample:
        """求来源任意时点的姿态，使用独立输出帧号。"""
        VmdCodec.validate_frame(output_frame, context="sample")
        if (
            type(source_frame) not in (float, int)
            or not 0 <= source_frame <= VmdCodec.max_frame
        ):
            raise VmdEncodingError(f"VMD 采样时间无效：{source_frame!r}")
        window = self._selection.frame_range
        if window is not None and not window[0] <= source_frame < window[1]:
            raise VmdEncodingError(f"VMD 采样时间 {source_frame!r} 不在选择帧窗")
        bone = tuple(
            key
            for track in self._bones
            if (key := track.sample(source_frame, output_frame, self._bone_blend))
            is not None
        )
        morph = tuple(
            frame
            for track in self._morphs
            if (frame := track.sample(source_frame, output_frame, self._morph_blend))
            is not None
        )
        return VmdSample(
            float(source_frame),
            output_frame,
            bone,
            morph,
            self._camera.sample(source_frame, output_frame, self._camera_blend),
            self._light.sample(source_frame, output_frame, self._light_blend),
            self._shadow.sample(source_frame, output_frame, self._shadow_blend),
            self._sample_ik(source_frame, output_frame),
        )

    def resample(
        self, frame_map: Mapping[int, float], *, model_name: str | None = None
    ) -> VmdDocument:
        """将输出帧到来源时点的显式映射烘焙到新文档。"""
        name = self._source.model_name if model_name is None else model_name
        if name is None:
            raise VmdEncodingError("来源模型名称不可解码，请指定输出模型名")
        samples = tuple(
            self.sample(time, output_frame=number)
            for number, time in sorted(frame_map.items())
        )
        edit = VmdDocument.empty(name).edit()
        plan = (
            edit.replace_bone_frames(
                replace(key, interpolation=self._linear_bone(key))
                for sample in samples
                for key in sample.bones
            )
            .replace_morph_frames(key for sample in samples for key in sample.morphs)
            .replace_camera_frames(
                replace(sample.camera, interpolation=bytes((20, 107, 20, 107)) * 6)
                for sample in samples
                if sample.camera is not None
            )
            .replace_light_frames(
                sample.light for sample in samples if sample.light is not None
            )
            .replace_shadow_frames(
                sample.shadow for sample in samples if sample.shadow is not None
            )
            .replace_ik_frames(sample.ik for sample in samples if sample.ik is not None)
            .plan()
        )
        return VmdDocument.from_bytes(plan.to_bytes())

    def _sample_ik(self, frame: float, output: int) -> VmdIkKey | None:
        if not self._ik.keys:
            return None
        index = bisect_right(self._ik.times, frame)
        display = self._ik.keys[max(index - 1, 0)].display
        states = tuple(
            items[pos - 1]
            for times, items in self._toggles
            if (pos := bisect_right(times, frame)) > 0
        )
        return VmdIkKey(output, display, states)

    def _bone_blend(
        self, left: VmdBoneKey, right: VmdBoneKey, ratio: float, output: int
    ) -> VmdBoneKey:
        if left is right:
            if left.frame_number == output:
                return left
            return replace(left, frame_number=output)
        block = (right if self._bone_curve == "right" else left).interpolation
        curves = (
            (block[x], block[4 + i], block[8 + i], block[12 + i])
            for i, x in enumerate((0, 1, 17, 18))
        )
        x, y, z, rotation = (self._bezier(ratio, *points) for points in curves)
        return VmdBoneKey(
            left.bone_name,
            output,
            self._vector(left.position, right.position, (x, y, z)),
            VmdRotation.slerp(left.rotation_xyzw, right.rotation_xyzw, rotation),
            self._linear_bone(left),
        )

    @staticmethod
    def _linear_bone(key: VmdBoneKey) -> bytes:
        linear = LINEAR_BONE_INTERPOLATION
        markers = key.physics_markers
        if markers in (b"\0\0", key.interpolation[17:19]):
            return linear
        return linear[:2] + b"\x63\x0f" + linear[4:]

    @classmethod
    def _camera_blend(
        cls, left: VmdCameraKey, right: VmdCameraKey, ratio: float, output: int
    ) -> VmdCameraKey:
        if left is right:
            return replace(left, frame_number=output)
        points = right.interpolation
        factors = tuple(
            cls._bezier(ratio, points[i], points[i + 2], points[i + 1], points[i + 3])
            for i in range(0, 24, 4)
        )
        x, y, z, r, d, fov = factors
        return VmdCameraKey(
            output,
            cls._lerp(left.distance, right.distance, d),
            cls._vector(left.position, right.position, (x, y, z)),
            cls._vector(left.rotation_radians, right.rotation_radians, (r, r, r)),
            bytes((20, 107, 20, 107)) * 6,
            round(cls._lerp(left.fov, right.fov, fov)),
            left.perspective_flag,
        )

    @classmethod
    def _morph_blend(
        cls, left: VmdMorphFrame, right: VmdMorphFrame, ratio: float, output: int
    ) -> VmdMorphFrame:
        return VmdMorphFrame(
            left.morph_name, output, cls._lerp(left.weight, right.weight, ratio)
        )

    @classmethod
    def _light_blend(
        cls, left: VmdLightKey, right: VmdLightKey, ratio: float, output: int
    ) -> VmdLightKey:
        return VmdLightKey(
            output,
            cls._vector(left.color, right.color, (ratio, ratio, ratio)),
            cls._vector(left.direction, right.direction, (ratio, ratio, ratio)),
        )

    @classmethod
    def _shadow_blend(
        cls, left: VmdShadowKey, right: VmdShadowKey, ratio: float, output: int
    ) -> VmdShadowKey:
        distance = (
            cls._lerp(left.distance, right.distance, ratio)
            if left.mode == right.mode
            else left.distance
        )
        return VmdShadowKey(output, left.mode, distance)

    @staticmethod
    def _lerp(first: float, second: float, factor: float) -> float:
        return first + (second - first) * factor

    @classmethod
    def _vector(cls, left: Vec3, right: Vec3, factors: Vec3) -> Vec3:
        return (
            cls._lerp(left[0], right[0], factors[0]),
            cls._lerp(left[1], right[1], factors[1]),
            cls._lerp(left[2], right[2], factors[2]),
        )

    @staticmethod
    def _bezier(factor: float, x1: int, y1: int, x2: int, y2: int) -> float:
        if max(x1, y1, x2, y2) > 127:
            raise VmdEncodingError("VMD Bézier 控制点超过 127")
        if (x1, x2) == (y1, y2):
            return factor
        low, high = 0.0, 1.0
        for _ in range(32):
            t = (low + high) / 2
            s = 1 - t
            x = 3 * s * t * (s * x1 + t * x2) / 127 + t**3
            if x < factor:
                low = t
            else:
                high = t
        t = (low + high) / 2
        s = 1 - t
        return 3 * s * t * (s * y1 + t * y2) / 127 + t**3
