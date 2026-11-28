"""只读的 PMX/VMD 根节点运动与 IK 诊断。

本模块观察精确的 VMD 到 PMX Bone 名称绑定以及 PMX IK 拓扑。
它绝不修改模型、写入文件或提出修复方案。
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict, deque
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Literal, Mapping, TypeAlias

from pypmxvmd.common.models.pmx import PmxModel
from pypmxvmd.common.models.vmd import VmdBoneFrame, VmdIkBone, VmdMotion
from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.parsers.vmd_parser import VmdParser

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
FindingSeverity: TypeAlias = Literal["info", "warning", "error"]
FindingCategory: TypeAlias = Literal["root_motion", "name_mapping", "ik", "display"]

SCHEMA_VERSION = "pypmxvmd-motion-diagnostic/v1"


def _json_value(value: object) -> JsonValue:
    """将受支持的诊断值转换为确定性的 JSON 数据。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: _json_value(getattr(value, item.name)) for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {
            str(key): _json_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    raise TypeError(f"unsupported diagnostic JSON value: {type(value).__name__}")


class _DiagnosticValue:
    """为不可变的报告值提供确定性的 JSON 转换。"""

    def to_dict(self) -> dict[str, JsonValue]:
        """返回此值的 JSON 兼容表示。"""
        result = _json_value(self)
        if not isinstance(result, dict):
            raise TypeError("diagnostic value must serialize to an object")
        return result


@dataclass(frozen=True, slots=True)
class PmxMotionDiagnosticConfig(_DiagnosticValue):
    """配置标准 MMD 名称与数值活动阈值。

    Attributes:
        position_epsilon: 判定 VMD 关键帧处于活动状态的绝对位置阈值。
        rotation_epsilon: 判定 VMD 关键帧处于活动状态的绝对欧拉角阈值。
        root_bone_names: 被视为根节点运动控制项的 VMD Bone 名称。
        body_anchor_names: 用于证明根控制项能到达身体的后代名称。
        leg_ik_names: 用于极限启发式判断的标准足部 IK 控制器名称。

    Note:
        名称按精确匹配处理。诊断层只报告缺失的绑定，不会静默地为模型意图创建别名或规范化。
    """

    position_epsilon: float = 1.0e-5
    rotation_epsilon: float = 1.0e-5
    root_bone_names: tuple[str, ...] = ("センター", "全ての親", "グルーブ")
    body_anchor_names: tuple[str, ...] = ("腰", "下半身", "上半身")
    leg_ik_names: tuple[str, ...] = ("左足ＩＫ", "右足ＩＫ")

    def __post_init__(self) -> None:
        for field_name, value in (
            ("position_epsilon", self.position_epsilon),
            ("rotation_epsilon", self.rotation_epsilon),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0.0
            ):
                raise ValueError(f"{field_name} must be a finite non-negative number")
        for field_name, names in (
            ("root_bone_names", self.root_bone_names),
            ("body_anchor_names", self.body_anchor_names),
            ("leg_ik_names", self.leg_ik_names),
        ):
            if not isinstance(names, tuple):
                raise ValueError(f"{field_name} must be a tuple")
            if not names or any(
                not isinstance(name, str) or not name for name in names
            ):
                raise ValueError(f"{field_name} must contain non-empty strings")
            if len(set(names)) != len(names):
                raise ValueError(f"{field_name} must not contain duplicates")


@dataclass(frozen=True, slots=True)
class PmxMotionSource(_DiagnosticValue):
    """标识一个 PMX 或 VMD 诊断输入。"""

    file_format: Literal["pmx", "vmd"]
    origin: Literal["path", "memory"]
    name: str
    path: str | None = None
    size: int | None = None
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class PmxBoneReference(_DiagnosticValue):
    """对受检 PMX 中某个 Bone 的稳定索引与名称引用。"""

    index: int
    name_jp: str
    name_en: str


@dataclass(frozen=True, slots=True)
class PmxMotionTrackDiagnostic(_DiagnosticValue):
    """汇总具有相同精确名称的所有 VMD Bone 关键帧。"""

    bone_name: str
    key_count: int
    first_frame: int
    last_frame: int
    active_position_key_count: int
    active_rotation_key_count: int
    position_min: tuple[float, float, float]
    position_max: tuple[float, float, float]
    position_span: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class PmxMotionNameMappingEntry(_DiagnosticValue):
    """描述在 PMX 中对某个 VMD Bone/IK 名称的一次精确查找。"""

    bone_name: str
    model_bones: tuple[PmxBoneReference, ...]
    status: Literal["matched", "missing", "ambiguous"]
    track: PmxMotionTrackDiagnostic | None
    ik_switch_key_count: int


@dataclass(frozen=True, slots=True)
class PmxMotionNameMapping(_DiagnosticValue):
    """收集精确的 VMD 到 PMX Bone 名称映射。"""

    entries: tuple[PmxMotionNameMappingEntry, ...]
    total_motion_names: int
    exact_match_count: int
    missing_names: tuple[str, ...]
    ambiguous_names: tuple[str, ...]
    active_missing_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PmxRootTrackDiagnostic(_DiagnosticValue):
    """描述一条标准 VMD 根轨道及其 PMX 传播路径。"""

    track: PmxMotionTrackDiagnostic
    model_bones: tuple[PmxBoneReference, ...]
    translatable_bones: tuple[PmxBoneReference, ...]
    manipulable_bones: tuple[PmxBoneReference, ...]
    display_frames: tuple[str, ...]
    body_paths: tuple[tuple[PmxBoneReference, ...], ...]
    drives_body_anchor: bool


@dataclass(frozen=True, slots=True)
class PmxRootMotionDiagnostic(_DiagnosticValue):
    """将 VMD 根轨道的存在性与模型绑定及传播区分开。"""

    tracks: tuple[PmxRootTrackDiagnostic, ...]
    active_track_names: tuple[str, ...]
    mapped_active_track_names: tuple[str, ...]
    unmapped_active_track_names: tuple[str, ...]
    body_root_motion_mapped: bool


@dataclass(frozen=True, slots=True)
class PmxIkLinkDiagnostic(_DiagnosticValue):
    """描述一条 IK 链节及其可选的角度限制。"""

    bone: PmxBoneReference | None
    bone_index: int
    has_limits: bool
    limit_min: tuple[float, float, float] | None
    limit_max: tuple[float, float, float] | None


@dataclass(frozen=True, slots=True)
class PmxIkChainDiagnostic(_DiagnosticValue):
    """描述一个 PMX IK 控制器，但不推断修复方案。"""

    controller: PmxBoneReference
    parent: PmxBoneReference | None
    target: PmxBoneReference | None
    target_index: int | None
    links: tuple[PmxIkLinkDiagnostic, ...]
    loop_count: int | None
    angle_limit: float | None
    visible: bool
    manipulable: bool
    inherits_rotation: bool
    inherits_translation: bool
    local_append: bool
    inherit_parent: PmxBoneReference | None
    inherit_ratio: float | None
    display_frames: tuple[str, ...]
    motion_key_count: int
    ik_switch_key_count: int
    ik_switch_states: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class PmxIkSwitchDiagnostic(_DiagnosticValue):
    """汇总某个精确 Bone 名称的 VMD IK 启用/禁用关键帧。"""

    bone_name: str
    key_count: int
    first_frame: int
    last_frame: int
    enabled_key_count: int
    disabled_key_count: int
    states: tuple[bool, ...]
    model_bones: tuple[PmxBoneReference, ...]


@dataclass(frozen=True, slots=True)
class PmxMotionDisplayDiagnostic(_DiagnosticValue):
    """独立于 PMX 帧，汇总 VMD 模型显示与 IK 开关状态。"""

    key_count: int
    first_frame: int | None
    last_frame: int | None
    visible_key_count: int
    hidden_key_count: int
    model_display_states: tuple[bool, ...]
    ik_switches: tuple[PmxIkSwitchDiagnostic, ...]


@dataclass(frozen=True, slots=True)
class PmxMotionFinding(_DiagnosticValue):
    """报告一条可审计的观察结果或被阻止的绑定。"""

    severity: FindingSeverity
    category: FindingCategory
    code: str
    message: str
    field_path: str | None = None
    evidence: tuple[str, ...] = ()
    action_required: bool = False


@dataclass(frozen=True, slots=True)
class PmxMotionDiagnosticReport(_DiagnosticValue):
    """完整的只读 PMX/VMD 绑定与 IK 报告。

    Attributes:
        model_source: PMX 输入的标识；若来自路径则还包含源哈希。
        motion_source: VMD 输入的标识；若来自路径则还包含源哈希。
        root_motion: 根轨道的存在性、绑定情况与向身体传播的证据。
        name_mapping: 精确的 VMD 到 PMX Bone 名称映射。
        ik_chains: PMX 编码的全部 IK 控制器。
        display_state: VMD 模型显示与 IK 开关状态。
        findings: 按序排列的诊断观察结果。
        ready: 仅在发现确定性绑定/拓扑错误时为 False。
        schema_version: 稳定的 JSON schema 标识符。

    Note:
        ``ready`` 是结构性诊断结果，不代表运行时或视觉层面的认可。
    """

    model_source: PmxMotionSource
    motion_source: PmxMotionSource
    root_motion: PmxRootMotionDiagnostic
    name_mapping: PmxMotionNameMapping
    ik_chains: tuple[PmxIkChainDiagnostic, ...]
    display_state: PmxMotionDisplayDiagnostic
    findings: tuple[PmxMotionFinding, ...]
    ready: bool
    schema_version: str = SCHEMA_VERSION


def _file_sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _load_model(value: PmxModel | str | Path) -> tuple[PmxModel, PmxMotionSource]:
    if isinstance(value, PmxModel):
        name = value.header.name_jp or value.header.name_en
        return value, PmxMotionSource("pmx", "memory", name)
    path = Path(value).expanduser().resolve()
    raw = path.read_bytes()
    model = PmxParser().parse_file(
        path,
        implementation="auto",
        strict_eof=True,
    )
    name = model.header.name_jp or model.header.name_en
    return model, PmxMotionSource(
        "pmx", "path", name, str(path), len(raw), _file_sha256(raw)
    )


def _load_motion(
    value: VmdMotion | str | Path,
) -> tuple[VmdMotion, PmxMotionSource]:
    if isinstance(value, VmdMotion):
        return value, PmxMotionSource("vmd", "memory", value.header.model_name)
    path = Path(value).expanduser().resolve()
    raw = path.read_bytes()
    motion = VmdParser().parse_file(path)
    return motion, PmxMotionSource(
        "vmd",
        "path",
        motion.header.model_name,
        str(path),
        len(raw),
        _file_sha256(raw),
    )


def _bone_reference(model: PmxModel, index: int | None) -> PmxBoneReference | None:
    if index is None or not 0 <= index < len(model.bones):
        return None
    bone = model.bones[index]
    return PmxBoneReference(index, bone.name_jp, bone.name_en)


def _group_motion_tracks(
    motion: VmdMotion,
) -> dict[str, list[VmdBoneFrame]]:
    grouped: dict[str, list[VmdBoneFrame]] = defaultdict(list)
    for frame in motion.bone_frames:
        grouped[frame.bone_name].append(frame)
    for frames_for_name in grouped.values():
        frames_for_name.sort(key=lambda frame: frame.frame_number)
    return dict(grouped)


def _group_ik_switches(
    motion: VmdMotion,
) -> dict[str, list[tuple[int, VmdIkBone]]]:
    grouped: dict[str, list[tuple[int, VmdIkBone]]] = defaultdict(list)
    for frame in motion.ik_frames:
        for item in frame.ik_bones:
            grouped[item.bone_name].append((frame.frame_number, item))
    for values in grouped.values():
        values.sort(key=lambda item: item[0])
    return dict(grouped)


def _track_summary(
    name: str,
    frames_for_name: list[VmdBoneFrame],
    config: PmxMotionDiagnosticConfig,
) -> PmxMotionTrackDiagnostic:
    minimum = (
        min(float(frame.position[0]) for frame in frames_for_name),
        min(float(frame.position[1]) for frame in frames_for_name),
        min(float(frame.position[2]) for frame in frames_for_name),
    )
    maximum = (
        max(float(frame.position[0]) for frame in frames_for_name),
        max(float(frame.position[1]) for frame in frames_for_name),
        max(float(frame.position[2]) for frame in frames_for_name),
    )
    span = (
        maximum[0] - minimum[0],
        maximum[1] - minimum[1],
        maximum[2] - minimum[2],
    )
    active_position = sum(
        any(abs(float(value)) > config.position_epsilon for value in frame.position)
        for frame in frames_for_name
    )
    active_rotation = sum(
        any(abs(float(value)) > config.rotation_epsilon for value in frame.rotation)
        for frame in frames_for_name
    )
    return PmxMotionTrackDiagnostic(
        name,
        len(frames_for_name),
        frames_for_name[0].frame_number,
        frames_for_name[-1].frame_number,
        active_position,
        active_rotation,
        minimum,
        maximum,
        span,
    )


def _model_name_index(model: PmxModel) -> dict[str, tuple[int, ...]]:
    grouped: dict[str, list[int]] = defaultdict(list)
    for index, bone in enumerate(model.bones):
        grouped[bone.name_jp].append(index)
    return {name: tuple(indices) for name, indices in grouped.items()}


def _frame_membership(model: PmxModel) -> dict[int, tuple[str, ...]]:
    grouped: dict[int, set[str]] = defaultdict(set)
    for frame in model.frames:
        frame_name = frame.name_jp or frame.name_en
        for item in frame.items:
            if not item.is_morph and 0 <= item.index < len(model.bones):
                grouped[item.index].add(frame_name)
    return {index: tuple(sorted(names)) for index, names in grouped.items()}


def _body_path(
    model: PmxModel,
    start: int,
    anchors: frozenset[str],
) -> tuple[PmxBoneReference, ...]:
    children: dict[int, list[int]] = defaultdict(list)
    for index, bone in enumerate(model.bones):
        if 0 <= bone.parent_index < len(model.bones):
            children[bone.parent_index].append(index)
    queue: deque[tuple[int, tuple[int, ...]]] = deque([(start, (start,))])
    visited = {start}
    while queue:
        index, path = queue.popleft()
        if model.bones[index].name_jp in anchors:
            return tuple(
                reference
                for item in path
                if (reference := _bone_reference(model, item)) is not None
            )
        for child in children.get(index, []):
            if child not in visited:
                visited.add(child)
                queue.append((child, (*path, child)))
    return ()


def _name_mapping(
    model: PmxModel,
    tracks: Mapping[str, list[VmdBoneFrame]],
    switches: Mapping[str, list[tuple[int, VmdIkBone]]],
    model_names: Mapping[str, tuple[int, ...]],
    config: PmxMotionDiagnosticConfig,
) -> PmxMotionNameMapping:
    entries: list[PmxMotionNameMappingEntry] = []
    active_missing: list[str] = []
    for name in sorted(set(tracks) | set(switches)):
        indices = model_names.get(name, ())
        references = tuple(
            reference
            for index in indices
            if (reference := _bone_reference(model, index)) is not None
        )
        summary = _track_summary(name, tracks[name], config) if name in tracks else None
        if (
            not references
            and summary is not None
            and (summary.active_position_key_count or summary.active_rotation_key_count)
        ):
            active_missing.append(name)
        entries.append(
            PmxMotionNameMappingEntry(
                name,
                references,
                (
                    "matched"
                    if len(references) == 1
                    else "missing"
                    if not references
                    else "ambiguous"
                ),
                summary,
                len(switches.get(name, ())),
            )
        )
    return PmxMotionNameMapping(
        tuple(entries),
        len(entries),
        sum(len(entry.model_bones) == 1 for entry in entries),
        tuple(entry.bone_name for entry in entries if not entry.model_bones),
        tuple(entry.bone_name for entry in entries if len(entry.model_bones) > 1),
        tuple(active_missing),
    )


def _root_diagnostic(
    model: PmxModel,
    tracks: Mapping[str, list[VmdBoneFrame]],
    model_names: Mapping[str, tuple[int, ...]],
    memberships: Mapping[int, tuple[str, ...]],
    config: PmxMotionDiagnosticConfig,
    findings: list[PmxMotionFinding],
) -> PmxRootMotionDiagnostic:
    root_tracks: list[PmxRootTrackDiagnostic] = []
    active_names: list[str] = []
    mapped_names: list[str] = []
    unmapped_names: list[str] = []
    anchors = frozenset(config.body_anchor_names)
    body_root_motion_mapped = False
    for name in config.root_bone_names:
        frames_for_name = tracks.get(name)
        if not frames_for_name:
            continue
        summary = _track_summary(name, frames_for_name, config)
        indices = model_names.get(name, ())
        references = tuple(
            reference
            for index in indices
            if (reference := _bone_reference(model, index)) is not None
        )
        translatable = tuple(
            reference
            for index, reference in zip(indices, references)
            if model.bones[index].bone_flags.translatable
        )
        manipulable = tuple(
            reference
            for index, reference in zip(indices, references)
            if model.bones[index].bone_flags.enabled
        )
        display_frames = tuple(
            sorted({frame for index in indices for frame in memberships.get(index, ())})
        )
        paths = tuple(
            path for index in indices if (path := _body_path(model, index, anchors))
        )
        active = summary.active_position_key_count > 0
        drives_body = active and len(references) == 1 and bool(paths)
        root_tracks.append(
            PmxRootTrackDiagnostic(
                summary,
                references,
                translatable,
                manipulable,
                display_frames,
                paths,
                drives_body,
            )
        )
        if not active:
            continue
        active_names.append(name)
        if not references:
            unmapped_names.append(name)
            findings.append(
                PmxMotionFinding(
                    "error",
                    "root_motion",
                    "active_root_track_unmapped",
                    f"active VMD root track {name!r} has no exact PMX Bone match",
                    f"motion.bone_tracks[{name!r}]",
                    (f"active_position_keys={summary.active_position_key_count}",),
                    True,
                )
            )
            continue
        if len(references) > 1:
            unmapped_names.append(name)
            findings.append(
                PmxMotionFinding(
                    "error",
                    "root_motion",
                    "active_root_track_ambiguous",
                    f"active VMD root track {name!r} matches multiple PMX Bones",
                    f"motion.bone_tracks[{name!r}]",
                    tuple(f"bones[{item.index}]" for item in references),
                    True,
                )
            )
            continue
        mapped_names.append(name)
        if not translatable:
            findings.append(
                PmxMotionFinding(
                    "warning",
                    "root_motion",
                    "root_bone_not_translatable",
                    f"PMX Bone {name!r} does not expose the translation control flag",
                    f"bones[{references[0].index}].bone_flags.translateable",
                    action_required=False,
                )
            )
        if not paths:
            findings.append(
                PmxMotionFinding(
                    "error",
                    "root_motion",
                    "root_track_not_connected_to_body_anchor",
                    (
                        f"PMX Bone {name!r} has no descendant with a configured "
                        "body anchor name"
                    ),
                    f"bones[{references[0].index}].parent_index",
                    tuple(config.body_anchor_names),
                    True,
                )
            )
        else:
            body_root_motion_mapped = True
            findings.append(
                PmxMotionFinding(
                    "info",
                    "root_motion",
                    "root_motion_mapped",
                    f"active VMD root track {name!r} reaches a PMX body anchor",
                    f"bones[{references[0].index}]",
                    tuple(" -> ".join(item.name_jp for item in path) for path in paths),
                    False,
                )
            )
    if not active_names:
        findings.append(
            PmxMotionFinding(
                "info",
                "root_motion",
                "no_active_root_motion",
                "the VMD has no non-zero position keys on configured root Bone names",
            )
        )
    return PmxRootMotionDiagnostic(
        tuple(root_tracks),
        tuple(active_names),
        tuple(mapped_names),
        tuple(unmapped_names),
        body_root_motion_mapped,
    )


def _ik_switch_diagnostic(
    model: PmxModel,
    switches: Mapping[str, list[tuple[int, VmdIkBone]]],
    model_names: Mapping[str, tuple[int, ...]],
) -> tuple[PmxIkSwitchDiagnostic, ...]:
    result: list[PmxIkSwitchDiagnostic] = []
    for name in sorted(switches):
        values = switches[name]
        references = tuple(
            reference
            for index in model_names.get(name, ())
            if (reference := _bone_reference(model, index)) is not None
        )
        states = tuple(sorted({item.ik_enabled for _, item in values}))
        result.append(
            PmxIkSwitchDiagnostic(
                name,
                len(values),
                values[0][0],
                values[-1][0],
                sum(item.ik_enabled for _, item in values),
                sum(not item.ik_enabled for _, item in values),
                states,
                references,
            )
        )
    return tuple(result)


def _display_diagnostic(
    model: PmxModel,
    motion: VmdMotion,
    switches: Mapping[str, list[tuple[int, VmdIkBone]]],
    model_names: Mapping[str, tuple[int, ...]],
    findings: list[PmxMotionFinding],
) -> PmxMotionDisplayDiagnostic:
    frames = sorted(motion.ik_frames, key=lambda frame: frame.frame_number)
    switch_diagnostics = _ik_switch_diagnostic(model, switches, model_names)
    hidden_count = sum(not frame.display for frame in frames)
    if hidden_count:
        findings.append(
            PmxMotionFinding(
                "info",
                "display",
                "model_hidden_by_motion",
                "the VMD contains model-display keys that hide the model",
                "motion.ik_frames[*].display",
                (f"hidden_keys={hidden_count}",),
                False,
            )
        )
    for item in switch_diagnostics:
        if not item.model_bones:
            findings.append(
                PmxMotionFinding(
                    "warning",
                    "display",
                    "ik_switch_unmapped",
                    f"VMD IK switch {item.bone_name!r} has no exact PMX Bone match",
                    f"motion.ik_switches[{item.bone_name!r}]",
                    action_required=False,
                )
            )
        elif len(item.model_bones) > 1:
            findings.append(
                PmxMotionFinding(
                    "warning",
                    "display",
                    "ik_switch_ambiguous",
                    f"VMD IK switch {item.bone_name!r} matches multiple PMX Bones",
                    f"motion.ik_switches[{item.bone_name!r}]",
                    action_required=False,
                )
            )
        if item.disabled_key_count:
            findings.append(
                PmxMotionFinding(
                    "info",
                    "display",
                    "ik_disabled_by_motion",
                    f"VMD IK switch {item.bone_name!r} is disabled by at least one key",
                    f"motion.ik_switches[{item.bone_name!r}]",
                    (f"disabled_keys={item.disabled_key_count}",),
                    False,
                )
            )
    states = tuple(sorted({frame.display for frame in frames}))
    return PmxMotionDisplayDiagnostic(
        len(frames),
        frames[0].frame_number if frames else None,
        frames[-1].frame_number if frames else None,
        sum(frame.display for frame in frames),
        hidden_count,
        states,
        switch_diagnostics,
    )


def _ik_chains(
    model: PmxModel,
    tracks: Mapping[str, list[VmdBoneFrame]],
    switches: Mapping[str, list[tuple[int, VmdIkBone]]],
    memberships: Mapping[int, tuple[str, ...]],
    config: PmxMotionDiagnosticConfig,
    findings: list[PmxMotionFinding],
) -> tuple[PmxIkChainDiagnostic, ...]:
    result: list[PmxIkChainDiagnostic] = []
    for index, bone in enumerate(model.bones):
        if not bone.bone_flags.ik:
            continue
        controller = _bone_reference(model, index)
        if controller is None:
            continue
        parent = _bone_reference(model, bone.parent_index)
        target = _bone_reference(model, bone.ik_target_index)
        if target is None:
            findings.append(
                PmxMotionFinding(
                    "error",
                    "ik",
                    "ik_target_invalid",
                    f"IK controller {bone.name_jp!r} has an invalid target index",
                    f"bones[{index}].ik_target_index",
                    (f"target_index={bone.ik_target_index}",),
                    True,
                )
            )
        links: list[PmxIkLinkDiagnostic] = []
        for link_index, link in enumerate(bone.ik_links):
            reference = _bone_reference(model, link.bone_index)
            if reference is None:
                findings.append(
                    PmxMotionFinding(
                        "error",
                        "ik",
                        "ik_link_invalid",
                        f"IK controller {bone.name_jp!r} has an invalid link index",
                        f"bones[{index}].ik_links[{link_index}].bone_index",
                        (f"bone_index={link.bone_index}",),
                        True,
                    )
                )
            minimum = tuple(link.limit_min) if link.limit_min is not None else None
            maximum = tuple(link.limit_max) if link.limit_max is not None else None
            links.append(
                PmxIkLinkDiagnostic(
                    reference,
                    link.bone_index,
                    link.has_limits,
                    minimum,
                    maximum,
                )
            )
            if (
                bone.name_jp in config.leg_ik_names
                and reference is not None
                and reference.name_jp == f"{bone.name_jp[0]}足"
                and link.has_limits
            ):
                findings.append(
                    PmxMotionFinding(
                        "warning",
                        "ik",
                        "leg_ik_upper_leg_link_limited",
                        f"foot IK {bone.name_jp!r} constrains its upper-leg link",
                        f"bones[{index}].ik_links[{link_index}]",
                        (
                            f"limit_min={minimum}",
                            f"limit_max={maximum}",
                        ),
                        False,
                    )
                )
        switch_values = switches.get(bone.name_jp, ())
        switch_states = tuple(sorted({item.ik_enabled for _, item in switch_values}))
        inherit_parent = _bone_reference(model, bone.inherit_parent_index)
        if bone.bone_flags.inherit_rot or bone.bone_flags.inherit_trans:
            findings.append(
                PmxMotionFinding(
                    "warning",
                    "ik",
                    "ik_controller_has_append",
                    f"IK controller {bone.name_jp!r} also has append/inherit enabled",
                    f"bones[{index}].bone_flags",
                    action_required=False,
                )
            )
        if index not in memberships:
            findings.append(
                PmxMotionFinding(
                    "info",
                    "display",
                    "ik_controller_not_in_display_frame",
                    (
                        f"IK controller {bone.name_jp!r} is not listed in a PMX "
                        "Display Frame"
                    ),
                    f"bones[{index}]",
                    action_required=False,
                )
            )
        result.append(
            PmxIkChainDiagnostic(
                controller,
                parent,
                target,
                bone.ik_target_index,
                tuple(links),
                bone.ik_loop_count,
                bone.ik_angle_limit,
                bone.bone_flags.visible,
                bone.bone_flags.enabled,
                bone.bone_flags.inherit_rot,
                bone.bone_flags.inherit_trans,
                bone.bone_flags.local_append,
                inherit_parent,
                bone.inherit_ratio,
                memberships.get(index, ()),
                len(tracks.get(bone.name_jp, ())),
                len(switch_values),
                switch_states,
            )
        )
    return tuple(result)


def _mapping_findings(
    mapping: PmxMotionNameMapping,
    config: PmxMotionDiagnosticConfig,
) -> list[PmxMotionFinding]:
    findings: list[PmxMotionFinding] = []
    root_names = frozenset(config.root_bone_names)
    for name in mapping.active_missing_names:
        if name in root_names:
            continue
        findings.append(
            PmxMotionFinding(
                "warning",
                "name_mapping",
                "active_motion_track_unmapped",
                f"active VMD Bone track {name!r} has no exact PMX Bone match",
                f"motion.bone_tracks[{name!r}]",
                action_required=False,
            )
        )
    for name in mapping.ambiguous_names:
        if name in root_names:
            continue
        findings.append(
            PmxMotionFinding(
                "warning",
                "name_mapping",
                "motion_track_ambiguous",
                f"VMD name {name!r} matches multiple PMX Bones",
                f"motion.names[{name!r}]",
                action_required=False,
            )
        )
    return findings


def diagnose_pmx_motion(
    model_or_path: PmxModel | str | Path,
    motion_or_path: VmdMotion | str | Path,
    config: PmxMotionDiagnosticConfig | None = None,
) -> PmxMotionDiagnosticReport:
    """诊断精确的 VMD Bone 绑定、根节点运动与 PMX IK 拓扑。

    Args:
        model_or_path: 已解析的 PMX 模型，或以严格模式加载的路径。
        motion_or_path: 已解析的 VMD 动作，或未经修改加载的路径。
        config: 可选的标准名称与数值阈值配置。

    Returns:
        不可变且可 JSON 序列化的诊断报告。

    Raises:
        FileNotFoundError: 路径输入不存在。
        TypeError: ``config`` 不是诊断配置对象。
        ValueError: 路径包含无效的 PMX/VMD 数据，或配置无效。

    Note:
        本函数为只读。各项发现仅描述证据，绝不选择或应用修复方案。
        Display Frame 归属以及 PMX 的 visible/manipulable 标志按编辑器状态报告，
        不视为运行时 IK 启用开关。
    """
    if config is None:
        config = PmxMotionDiagnosticConfig()
    elif not isinstance(config, PmxMotionDiagnosticConfig):
        raise TypeError("config must be PmxMotionDiagnosticConfig or None")
    model, model_source = _load_model(model_or_path)
    motion, motion_source = _load_motion(motion_or_path)
    tracks = _group_motion_tracks(motion)
    switches = _group_ik_switches(motion)
    model_names = _model_name_index(model)
    memberships = _frame_membership(model)
    findings: list[PmxMotionFinding] = []
    mapping = _name_mapping(model, tracks, switches, model_names, config)
    findings.extend(_mapping_findings(mapping, config))
    root_motion = _root_diagnostic(
        model,
        tracks,
        model_names,
        memberships,
        config,
        findings,
    )
    ik_chains = _ik_chains(
        model,
        tracks,
        switches,
        memberships,
        config,
        findings,
    )
    display_state = _display_diagnostic(
        model,
        motion,
        switches,
        model_names,
        findings,
    )
    ordered_findings = tuple(
        sorted(
            findings,
            key=lambda item: (
                {"error": 0, "warning": 1, "info": 2}[item.severity],
                item.category,
                item.code,
                item.field_path or "",
            ),
        )
    )
    return PmxMotionDiagnosticReport(
        model_source,
        motion_source,
        root_motion,
        mapping,
        ik_chains,
        display_state,
        ordered_findings,
        not any(item.severity == "error" for item in ordered_findings),
    )


__all__ = [
    "PmxBoneReference",
    "PmxIkChainDiagnostic",
    "PmxIkLinkDiagnostic",
    "PmxIkSwitchDiagnostic",
    "PmxMotionDiagnosticConfig",
    "PmxMotionDiagnosticReport",
    "PmxMotionDisplayDiagnostic",
    "PmxMotionFinding",
    "PmxMotionNameMapping",
    "PmxMotionNameMappingEntry",
    "PmxMotionSource",
    "PmxMotionTrackDiagnostic",
    "PmxRootMotionDiagnostic",
    "PmxRootTrackDiagnostic",
    "diagnose_pmx_motion",
]
