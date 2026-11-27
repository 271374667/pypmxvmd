"""执行保持输入独立的 VMD 语义轨道变换。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from math import ceil, floor
from typing import Literal, TypeVar, cast

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..io.vmd_layout import VmdSection
from ..models.vmd import (
    VmdBoneFrame,
    VmdCameraFrame,
    VmdIkBone,
    VmdIkFrame,
    VmdLightFrame,
    VmdMorphFrame,
    VmdMotion,
    VmdShadowFrame,
)
from .vmd_edit_plan import VmdEditConflictError

VmdFrame = (
    VmdBoneFrame
    | VmdMorphFrame
    | VmdCameraFrame
    | VmdLightFrame
    | VmdShadowFrame
    | VmdIkFrame
)
VmdConflictPolicy = Literal["error", "keep", "replace"]
VmdRounding = Literal["exact", "floor", "ceil", "nearest"]
_Record = TypeVar("_Record")
_Identity = TypeVar("_Identity", str, tuple[str | None, int])


@dataclass(frozen=True, slots=True)
class VmdSelection:
    """按段、精确的轨道名与半开帧窗限制操作。"""

    sections: tuple[VmdSection, ...] = tuple(VmdSection)
    names: tuple[str, ...] | None = None
    frame_range: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        """整理去重后的段、名称和帧窗。"""
        object.__setattr__(
            self,
            "sections",
            tuple(dict.fromkeys(VmdSection(kind) for kind in self.sections)),
        )
        if self.names is not None:
            names = (
                (self.names,)
                if isinstance(self.names, str)
                else tuple(dict.fromkeys(self.names))
            )
            if any(not isinstance(name, str) for name in names):
                raise VmdEncodingError("VMD 选择的名称必须为字符串")
            object.__setattr__(self, "names", names)
        if self.frame_range is not None:
            start, end = self.frame_range
            if (
                type(start) is not int
                or type(end) is not int
                or not 0 <= start <= end <= VmdCodec.max_frame + 1
            ):
                raise VmdEncodingError(f"VMD 半开帧窗无效：{self.frame_range!r}")
            object.__setattr__(self, "frame_range", (start, end))

    def contains_time(self, section: VmdSection, frame: int) -> bool:
        """检查段和事件时间是否处于选定范围。"""
        return section in self.sections and (
            self.frame_range is None
            or self.frame_range[0] <= frame < self.frame_range[1]
        )


@dataclass(frozen=True, slots=True)
class VmdTrackInfo:
    """记录轨道的最早最晚帧以及来源记录位置。"""

    section: VmdSection
    name: str | None
    frame_range: tuple[int, int]
    record_indices: tuple[int, ...]

    @property
    def count(self) -> int:
        """返回轨道的记录数。"""
        return len(self.record_indices)


class VmdTrackOperations:
    """构造可组合的独立 VmdMotion 查询与变换结果。"""

    @classmethod
    def index(cls, motion: VmdMotion) -> tuple[VmdTrackInfo, ...]:
        """索引命名轨、独立时间线、IK 显示事件及各开关轨道。"""
        result: list[VmdTrackInfo] = []
        for kind in VmdSection:
            tracks: dict[str | None, list[tuple[int, int]]] = {}
            for index, frame in enumerate(cls._frames(motion, kind)):
                names = (cls._name(frame),)
                if isinstance(frame, VmdIkFrame):
                    names += tuple(item.bone_name for item in frame.ik_bones)
                for name in names:
                    tracks.setdefault(name, []).append((index, frame.frame_number))
            for name, frames in tracks.items():
                indices, numbers = zip(*frames, strict=True)
                result.append(
                    VmdTrackInfo(kind, name, (min(numbers), max(numbers) + 1), indices)
                )
        return tuple(result)

    @classmethod
    def select(cls, motion: VmdMotion, selection: VmdSelection) -> VmdMotion:
        """抽取指定关键帧，保持源相对顺序及 IK 显示值。"""
        result = cls._empty_copy(motion)
        for kind in selection.sections:
            selected = [
                entry
                for frame in cls._frames(motion, kind)
                if (entry := cls._select_frame(kind, frame, selection)) is not None
            ]
            cls._assign(result, kind, selected)
        return result

    @classmethod
    def shift(
        cls,
        motion: VmdMotion,
        delta_frames: int,
        *,
        selection: VmdSelection | None = None,
    ) -> VmdMotion:
        """平移选中的整条事件，包括 IK 显示和附属开关。"""
        if type(delta_frames) is not int:
            raise VmdEncodingError("VMD 平移量必须是整数")
        effective = selection or VmdSelection()
        result = cls._empty_copy(motion)
        for kind in VmdSection:
            values: list[tuple[VmdFrame, bool]] = []
            for frame in cls._frames(motion, kind):
                hit = cls._select_frame(kind, frame, effective)
                changed = hit is not None and delta_frames != 0
                output = deepcopy(frame)
                if changed:
                    if (
                        isinstance(frame, VmdIkFrame)
                        and isinstance(hit, VmdIkFrame)
                        and len(frame.ik_bones) != len(hit.ik_bones)
                    ):
                        raise VmdEditConflictError(
                            "ik：平移要求选择完整显示事件及其开关"
                        )
                    output.frame_number += delta_frames
                    VmdCodec.validate_frame(output.frame_number, context=str(kind))
                values.append((output, changed))
            cls._assign(
                result, kind, cls._resolve(values, cls._key, "error", str(kind))
            )
        return result

    @classmethod
    def clip(
        cls,
        motion: VmdMotion,
        start_frame: int,
        end_frame: int,
        *,
        rebase: bool = False,
    ) -> VmdMotion:
        """保留半开范围的既有键，可从第零帧重新计时。"""
        selected = cls.select(
            motion, VmdSelection(frame_range=(start_frame, end_frame))
        )
        if rebase:
            for kind in VmdSection:
                for frame in cls._frames(selected, kind):
                    frame.frame_number -= start_frame
        return selected

    @classmethod
    def remap(
        cls,
        motion: VmdMotion,
        mapping: Mapping[str, str],
        *,
        section: VmdSection,
        on_conflict: VmdConflictPolicy = "error",
    ) -> VmdMotion:
        """在明确的 Bone、Morph 或 IK 开关域中迁移原名。"""
        cls._validate_policy(on_conflict)
        section = VmdSection(section)
        if section not in (VmdSection.BONE, VmdSection.MORPH, VmdSection.IK):
            raise VmdEncodingError(f"{section} 没有命名轨道")
        for name in mapping.values():
            VmdCodec.encode_name(
                name, 20 if section is VmdSection.IK else 15, context=f"{section}.name"
            )
        result = deepcopy(motion)
        frames = cls._frames(result, section)
        named: list[tuple[VmdFrame, bool]] = []
        matched: set[str] = set()
        for frame in frames:
            if isinstance(frame, VmdIkFrame):
                items: list[tuple[VmdIkBone, bool]] = []
                for item in frame.ik_bones:
                    old = item.bone_name
                    if old in mapping:
                        matched.add(old)
                        item.bone_name = mapping[old]
                    items.append((item, item.bone_name != old))
                frame.ik_bones = cls._resolve(
                    items,
                    lambda item: item.bone_name,
                    on_conflict,
                    f"ik @ frame {frame.frame_number}",
                )
            elif isinstance(frame, (VmdBoneFrame, VmdMorphFrame)):
                old = (
                    frame.bone_name
                    if isinstance(frame, VmdBoneFrame)
                    else frame.morph_name
                )
                if old in mapping:
                    matched.add(old)
                    new = mapping[old]
                    if isinstance(frame, VmdBoneFrame):
                        frame.bone_name = new
                    else:
                        frame.morph_name = new
                named.append((frame, old != cls._name(frame)))
        if missing := mapping.keys() - matched:
            raise VmdEditConflictError(
                f"{section} 缺少要迁移的轨道：{sorted(missing)!r}"
            )
        if section is not VmdSection.IK:
            cls._assign(
                result,
                section,
                cls._resolve(named, cls._key, on_conflict, str(section)),
            )
        return result

    @classmethod
    def merge(
        cls,
        base: VmdMotion,
        overlay: VmdMotion,
        *,
        selection: VmdSelection,
        on_conflict: VmdConflictPolicy = "error",
        mode: Literal["keys", "tracks"] = "keys",
    ) -> VmdMotion:
        """合入逐帧键，或按显式选择整体替换轨道。"""
        cls._validate_policy(on_conflict)
        if mode not in ("keys", "tracks"):
            raise VmdEncodingError(f"VMD 合并方式无效：{mode!r}")
        if mode == "tracks" and selection.frame_range is not None:
            raise VmdEncodingError("整轨替换不能同时指定帧窗")
        if selection.names is not None and VmdSection.IK in selection.sections:
            raise VmdEncodingError("IK 合成须显式选择完整显示事件")
        result = deepcopy(base)
        incoming = cls.select(overlay, selection)
        for kind in selection.sections:
            output = cls._frames(result, kind)
            if mode == "tracks":
                output = [
                    frame
                    for frame in output
                    if not cls._name_selected(frame, selection.names)
                ]
            combined = [(frame, False) for frame in output]
            combined.extend((frame, True) for frame in cls._frames(incoming, kind))
            cls._assign(
                result, kind, cls._resolve(combined, cls._key, on_conflict, str(kind))
            )
        return result

    @classmethod
    def retime(
        cls,
        motion: VmdMotion,
        *,
        frame_map: Mapping[int, float] | Callable[[int], float],
        rounding: VmdRounding = "exact",
        on_conflict: VmdConflictPolicy = "error",
    ) -> VmdMotion:
        """按显式映射重计时，nearest 在中点时取偶数。"""
        cls._validate_policy(on_conflict)
        if rounding not in ("exact", "floor", "ceil", "nearest"):
            raise VmdEncodingError(f"VMD 取整方式无效：{rounding!r}")
        result = deepcopy(motion)
        mapped: dict[int, int] = {}
        for kind in VmdSection:
            values: list[tuple[VmdFrame, bool]] = []
            for frame in cls._frames(result, kind):
                original = frame.frame_number
                if original not in mapped:
                    try:
                        target = (
                            frame_map[original]
                            if isinstance(frame_map, Mapping)
                            else frame_map(original)
                        )
                    except KeyError as exc:
                        raise VmdEncodingError(
                            f"VMD 时间映射缺少第 {original} 帧"
                        ) from exc
                    mapped[original] = cls._round(target, rounding)
                frame.frame_number = mapped[original]
                values.append((frame, frame.frame_number != original))
            cls._assign(
                result, kind, cls._resolve(values, cls._key, on_conflict, str(kind))
            )
        return result

    @staticmethod
    def _round(frame: float, rounding: VmdRounding) -> int:
        if type(frame) not in (int, float) or not 0 <= frame <= VmdCodec.max_frame + 1:
            raise VmdEncodingError(f"VMD 映射帧无效：{frame!r}")
        if rounding == "exact":
            if frame != int(frame):
                raise VmdEncodingError(f"VMD 映射帧不是整数：{frame!r}")
            value = int(frame)
        else:
            value = {"floor": floor, "ceil": ceil, "nearest": round}[rounding](frame)
        VmdCodec.validate_frame(value, context="retime")
        return value

    @staticmethod
    def _validate_policy(policy: VmdConflictPolicy) -> None:
        if policy not in ("error", "keep", "replace"):
            raise VmdEncodingError(f"VMD 键冲突策略无效：{policy!r}")

    @staticmethod
    def _resolve(
        values: list[tuple[_Record, bool]],
        identify: Callable[[_Record], _Identity],
        policy: VmdConflictPolicy,
        context: str,
    ) -> list[_Record]:
        output: list[_Record | None] = []
        seen: dict[_Identity, list[int]] = {}
        changed_keys: set[_Identity] = set()
        for entry, changed in values:
            key = identify(entry)
            matches = seen.setdefault(key, [])
            previous_changed = key in changed_keys
            if matches and (changed or previous_changed):
                if policy == "error":
                    raise VmdEditConflictError(f"{context}：键 {key!r} 冲突")
                if (policy == "keep" and (not previous_changed or changed)) or (
                    policy == "replace" and previous_changed and not changed
                ):
                    continue
                for index in matches:
                    output[index] = None
                matches.clear()
            if changed:
                changed_keys.add(key)
            else:
                changed_keys.discard(key)
            matches.append(len(output))
            output.append(entry)
        return [entry for entry in output if entry is not None]

    @classmethod
    def _select_frame(
        cls, kind: VmdSection, frame: VmdFrame, selection: VmdSelection
    ) -> VmdFrame | None:
        if not selection.contains_time(kind, frame.frame_number):
            return None
        if selection.names is None:
            return deepcopy(frame)
        if isinstance(frame, VmdIkFrame):
            items = [
                item for item in frame.ik_bones if item.bone_name in selection.names
            ]
            return (
                VmdIkFrame(frame.frame_number, frame.display, deepcopy(items))
                if items
                else None
            )
        return deepcopy(frame) if cls._name_selected(frame, selection.names) else None

    @classmethod
    def _name_selected(cls, frame: VmdFrame, names: tuple[str, ...] | None) -> bool:
        return names is None or cls._name(frame) in names

    @staticmethod
    def _name(frame: VmdFrame) -> str | None:
        if isinstance(frame, VmdBoneFrame):
            return frame.bone_name
        return frame.morph_name if isinstance(frame, VmdMorphFrame) else None

    @classmethod
    def _key(cls, frame: VmdFrame) -> tuple[str | None, int]:
        return cls._name(frame), frame.frame_number

    @staticmethod
    def _empty_copy(motion: VmdMotion) -> VmdMotion:
        result = VmdMotion()
        result.header = deepcopy(motion.header)
        return result

    @staticmethod
    def _frames(motion: VmdMotion, section: VmdSection) -> Sequence[VmdFrame]:
        return {
            VmdSection.BONE: motion.bone_frames,
            VmdSection.MORPH: motion.morph_frames,
            VmdSection.CAMERA: motion.camera_frames,
            VmdSection.LIGHT: motion.light_frames,
            VmdSection.SHADOW: motion.shadow_frames,
            VmdSection.IK: motion.ik_frames,
        }[section]

    @staticmethod
    def _assign(motion: VmdMotion, section: VmdSection, frames: list[VmdFrame]) -> None:
        match section:
            case VmdSection.BONE:
                motion.bone_frames = cast(list[VmdBoneFrame], frames)
            case VmdSection.MORPH:
                motion.morph_frames = cast(list[VmdMorphFrame], frames)
            case VmdSection.CAMERA:
                motion.camera_frames = cast(list[VmdCameraFrame], frames)
            case VmdSection.LIGHT:
                motion.light_frames = cast(list[VmdLightFrame], frames)
            case VmdSection.SHADOW:
                motion.shadow_frames = cast(list[VmdShadowFrame], frames)
            case VmdSection.IK:
                motion.ik_frames = cast(list[VmdIkFrame], frames)
